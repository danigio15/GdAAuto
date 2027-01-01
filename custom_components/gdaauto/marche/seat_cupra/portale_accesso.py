"""Entrare nel portale dati europeo (EU Data Act) del gruppo Volkswagen.

Il portale (``eu-data-act.vwgroup-datahub.com``) è un sito, non un'API con i
token: ci si entra come dal browser, e poi vale la sessione (i biscotti). Non
c'è un indirizzo di ritorno da copiare né un token da rinnovare: per restare
collegati GdAAuto rifà l'accesso da solo quando la sessione scade, e per
questo **tiene email e password** dell'account (in Home Assistant, con la
voce). È l'unica marca per cui lo fa, ed è l'unica strada che oggi funziona
per SEAT e CUPRA.

I passi, come li fa il browser:

1. il portale dice dove si entra: ``/services/redirect/authentication?brand=…``
   rimanda al login del gruppo, quello di sempre (``identity.vwgroup.io``, con
   la pagina dell'email e poi quella della password) o quello nuovo
   (``group.identity.vwgroup.io``, con un modulo solo);
2. si compila il modulo che la pagina mostra, coi suoi campi nascosti;
3. si seguono i rimandi fino a tornare sul portale (``…/login?code=…``), che
   consegna i biscotti della sessione.

Se il login si ferma su una pagina che vuole una risposta da una persona
(condizioni d'uso nuove, un consenso), GdAAuto lo dice e non prova a
rispondere al posto di nessuno.

I passi e gli indirizzi vengono da WulfgarW/ha_get_euda_data e
WulfgarW/pycupra (Apache 2.0): vedi RINGRAZIAMENTI.md. Il codice è scritto da
capo, asincrono, su ``aiohttp`` e con la libreria standard (niente
BeautifulSoup). **Non è stato provato contro il portale vero.**
"""

from __future__ import annotations

from dataclasses import dataclass, field
from html.parser import HTMLParser
import json
import logging
import re
from typing import Any
from urllib.parse import parse_qs, unquote, urljoin, urlsplit

import aiohttp

from ..errori import ErroreApi, ErroreCredenziali, ErroreRete

_LOGGER = logging.getLogger(__name__)

#: Il portale, e dove il login ci riporta.
PORTALE = "https://eu-data-act.vwgroup-datahub.com"
#: Il client del portale per SEAT e CUPRA: serve solo a comporre l'indirizzo della password, se la pagina non lo dice.
CLIENT_ID = "f85e5b69-e3b2-43aa-9c0d-1b7d0e0b576f@apps_vw-dilab_com"

#: Il portale si aspetta un browser.
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:156.0) Gecko/20100101 Firefox/156.0"
_INTESTAZIONI = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.8",
    "User-Agent": USER_AGENT,
}
_TIMEOUT = aiohttp.ClientTimeout(total=30)
#: Quanti rimandi si seguono prima di dire che il login gira in tondo.
_RIMANDI = 25
#: Le credenziali si scrivono una volta sola per accesso: se dopo il login torna un'altra pagina, non si insiste
#: (ogni tentativo in più avvicina il blocco dell'account).
_MODULI = 1

_CLIENT_NELL_INDIRIZZO = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}@apps_vw-dilab_com")

CONDIZIONI = (
    "Il gruppo Volkswagen chiede di accettare le condizioni d'uso aggiornate: entra una volta dal browser su "
    "eu-data-act.vwgroup-datahub.com (o nell'app), accettale, e poi riprova qui"
)
CONSENSO = (
    "Il login chiede una risposta sul consenso al marketing: entra una volta dal browser su "
    "eu-data-act.vwgroup-datahub.com (o nell'app), rispondi, e poi riprova qui"
)
PAGINA_DA_CONFERMARE = (
    "Il login si è fermato su una pagina che aspetta una conferma da te (condizioni, consenso all'accesso ai "
    "dati): entra una volta dal browser su eu-data-act.vwgroup-datahub.com, conferma fino a vedere la tua auto, "
    "e poi riprova qui"
)


# --- le pagine -----------------------------------------------------------------------


@dataclass
class Modulo:
    """Un ``<form>`` della pagina: dove manda, i suoi campi, e quelli nascosti col loro valore."""

    id: str = ""
    azione: str = ""
    principale: bool = False
    campi: list[str] = field(default_factory=list)
    nascosti: dict[str, str] = field(default_factory=dict)


class _Pagina(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.moduli: list[Modulo] = []
        self.script: list[str] = []
        self._modulo: Modulo | None = None
        self._in_script = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k: (v or "") for k, v in attrs}
        if tag == "form":
            self._modulo = Modulo(id=a.get("id", ""), azione=a.get("action", ""), principale="data-form-primary" in a)
            self.moduli.append(self._modulo)
        elif tag == "input" and self._modulo is not None and a.get("name"):
            self._modulo.campi.append(a["name"])
            if a.get("type", "").lower() == "hidden":
                self._modulo.nascosti[a["name"]] = a.get("value", "")
        elif tag == "script" and "src" not in a:
            self._in_script = True
            self.script.append("")

    def handle_endtag(self, tag: str) -> None:
        if tag == "form":
            self._modulo = None
        elif tag == "script":
            self._in_script = False

    def handle_data(self, data: str) -> None:
        if self._in_script:
            self.script[-1] += data


def leggi_pagina(html: str) -> tuple[list[Modulo], list[str]]:
    """I moduli di una pagina e i suoi script scritti dentro (non quelli caricati da fuori)."""
    pagina = _Pagina()
    try:
        pagina.feed(html or "")
        pagina.close()
    except (ValueError, AssertionError):
        pass
    return pagina.moduli, pagina.script


def modello_della_pagina(script: list[str]) -> dict[str, Any] | None:
    """Il ``templateModel`` che la pagina della password porta dentro uno script, quando non ha un modulo."""
    for testo in script:
        posto = testo.find("templateModel")
        if posto < 0:
            continue
        inizio = testo.find("{", posto)
        if inizio < 0:
            continue
        try:
            modello, _ = json.JSONDecoder().raw_decode(testo, inizio)
        except ValueError:
            continue
        if isinstance(modello, dict):
            return modello
    return None


def _origine(url: str) -> str:
    parti = urlsplit(url)
    return f"{parti.scheme}://{parti.netloc}"


def _dove(url: str) -> str:
    """Un indirizzo per i log: chi e quale pagina, senza la domanda (che porta codici e stati)."""
    parti = urlsplit(url)
    return f"{parti.netloc}{parti.path}"


def controlla_rimando(url: str) -> None:
    """Un rimando che è già una risposta: password sbagliata, account fermo, condizioni da accettare."""
    parti = urlsplit(url)
    domanda = {**parse_qs(parti.fragment), **parse_qs(parti.query)}
    errore = (domanda.get("error") or [""])[0]
    if errore:
        descrizione = (domanda.get("error_description") or [""])[0]
        basso = errore.lower()
        if "throttled" in basso:
            secondi = (domanda.get("enableNextButtonAfterSeconds") or ["qualche"])[0]
            raise ErroreApi(
                "login del portale dati",
                errore,
                f"troppi tentativi: l'account è fermo per altri {secondi} secondi. Aspetta e riprova",
            )
        if any(pezzo in basso for pezzo in ("password", "email", "credential", "user")):
            raise ErroreCredenziali("Il login del gruppo Volkswagen rifiuta l'email o la password")
        raise ErroreApi("login del portale dati", errore, descrizione or "il login è tornato con un errore")
    percorso = parti.path.lower()
    if "terms-and-conditions" in percorso:
        raise ErroreCredenziali(CONDIZIONI)
    if "consent/marketing" in percorso:
        raise ErroreCredenziali(CONSENSO)


# --- il login ------------------------------------------------------------------------


@dataclass
class _Risposta:
    http: int
    url: str
    rimando: str
    testo: str
    biscotti: dict[str, str]


class AccessoPortale:
    """Un accesso al portale, dall'inizio alla fine. Non ricorda niente: i biscotti li consegna a chi lo chiama."""

    def __init__(
        self,
        sessione_http: aiohttp.ClientSession,
        marchio: str,
        email: str,
        password: str,
        *,
        portale: str | None = None,
    ) -> None:
        self._http = sessione_http
        self._marchio = marchio
        self._email = email
        self._password = password
        # Letto adesso, non nella firma: le prove cambiano l'indirizzo del modulo.
        self._portale = (portale or PORTALE).rstrip("/")
        self._ritorno = f"{self._portale}/login"

    async def _vai(
        self,
        metodo: str,
        url: str,
        *,
        dati: dict[str, str] | None = None,
        intestazioni: dict[str, str] | None = None,
        segui: bool = False,
    ) -> _Risposta:
        testa = {**_INTESTAZIONI, **(intestazioni or {})}
        if dati is not None:
            testa["Content-Type"] = "application/x-www-form-urlencoded"
        try:
            async with self._http.request(
                metodo, url, data=dati, headers=testa, timeout=_TIMEOUT, allow_redirects=segui
            ) as r:
                testo = await r.text(errors="replace") if r.status < 300 or r.status >= 400 else ""
                biscotti = {nome: fetta.value for nome, fetta in r.cookies.items()}
                return _Risposta(r.status, str(r.url), r.headers.get("Location", ""), testo, biscotti)
        except (aiohttp.ClientError, TimeoutError, OSError) as err:
            raise ErroreRete(f"Il login del portale dati non risponde ({_dove(url)}): {type(err).__name__}") from err

    async def entra(self) -> dict[str, str]:
        """Fa tutto il login e restituisce i biscotti del portale (nome → valore)."""
        if not self._email or not self._password:
            raise ErroreCredenziali("Per il portale dati servono l'email e la password dell'account")
        # Si riparte puliti, come fa il portale a ogni login: i biscotti di una sessione scaduta confondono.
        self._http.cookie_jar.clear()
        inizio = f"{self._portale}/services/redirect/authentication?brand={self._marchio.upper()}&method=login"
        r = await self._vai("GET", inizio, intestazioni={"Referer": f"{self._portale}/de/en/login.html"})
        if r.http >= 400 or not r.rimando:
            raise ErroreRete(f"Il portale dati non ha aperto il login (HTTP {r.http})")
        prossimo = urljoin(inizio, r.rimando)
        # Il portale passa dal suo «stai uscendo» e mette il login vero dentro ``?redirect=``.
        if "?redirect=" in prossimo:
            prossimo = unquote(prossimo.split("?redirect=", 1)[1])

        compilati = 0
        for _ in range(_RIMANDI):
            controlla_rimando(prossimo)
            if prossimo.startswith(self._ritorno):
                return await self._torna_sul_portale(prossimo)
            r = await self._vai("GET", prossimo)
            if r.rimando:
                prossimo = urljoin(prossimo, r.rimando)
                continue
            if r.http != 200:
                raise ErroreRete(f"Il login del portale dati ha risposto HTTP {r.http} ({_dove(prossimo)})")
            compilati += 1
            if compilati > _MODULI:
                raise ErroreCredenziali(PAGINA_DA_CONFERMARE)
            prossimo = urljoin(prossimo, await self._compila(r, prossimo))
        raise ErroreRete("Il login del portale dati gira in tondo: troppi rimandi")

    async def _compila(self, pagina: _Risposta, url: str) -> str:
        """Compila il modulo che la pagina mostra; restituisce il rimando che ne esce."""
        moduli, script = leggi_pagina(pagina.testo)
        vecchio = next((m for m in moduli if m.id == "emailPasswordForm"), None) or next(
            (m for m in moduli if "email" in m.campi and "password" not in m.campi), None
        )
        if vecchio is not None:
            return await self._login_di_sempre(vecchio, url)
        nuovo = next((m for m in moduli if m.principale), None) or next(
            (m for m in moduli if "password" in m.campi or "username" in m.campi), None
        )
        if nuovo is not None:
            return await self._login_nuovo(nuovo, url)
        _LOGGER.debug("Login del portale dati: pagina senza un modulo da compilare (%s)", _dove(url))
        percorso = urlsplit(url).path
        if modello_della_pagina(script) is None or "consent" in percorso or "terms" in percorso:
            # Una pagina che chiede solo un «va bene» (un consenso, un avviso): la conferma chi ha l'account.
            raise ErroreCredenziali(PAGINA_DA_CONFERMARE)
        raise ErroreApi("login del portale dati", "pagina", "la pagina del login non è quella che GdAAuto conosce")

    async def _login_nuovo(self, modulo: Modulo, url: str) -> str:
        """Il login nuovo del gruppo: un modulo solo, che torna sulla sua stessa pagina."""
        dati = {**modulo.nascosti, "username": self._email, "password": self._password}
        origine = _origine(url)
        r = await self._vai(
            "POST",
            urljoin(url, modulo.azione) if modulo.azione else url,
            dati=dati,
            intestazioni={"Referer": url, "Origin": origine},
        )
        if r.rimando:
            return r.rimando
        if r.http in (200, 400, 401):
            # La stessa pagina di nuovo, senza rimando: non ci ha creduti.
            raise ErroreCredenziali("Il login del gruppo Volkswagen rifiuta l'email o la password")
        raise ErroreRete(f"Il login del portale dati ha risposto HTTP {r.http} alla password")

    async def _login_di_sempre(self, modulo: Modulo, url: str) -> str:
        """Il login di sempre del gruppo: prima l'email, poi, in un'altra pagina, la password."""
        origine = _origine(url)
        dati = {**modulo.nascosti, "email": self._email}
        indirizzo_email = urljoin(url, modulo.azione) if modulo.azione else url
        r = await self._vai(
            "POST", indirizzo_email, dati=dati, intestazioni={"Referer": url, "Origin": origine}, segui=True
        )
        if r.http != 200:
            raise ErroreRete(f"Il login del portale dati ha risposto HTTP {r.http} all'email")
        controlla_rimando(r.url)
        moduli, script = leggi_pagina(r.testo)
        credenziali = next((m for m in moduli if m.id == "credentialsForm"), None)
        if credenziali is not None:
            dati = dict(credenziali.nascosti)
            dati.setdefault("email", self._email)
            azione = credenziali.azione
        else:
            modello = modello_della_pagina(script)
            if modello is None:
                raise ErroreApi("login del portale dati", "pagina", "la pagina della password non si riconosce")
            if modello.get("error"):
                # Di solito è l'email: un account che non esiste, o non ancora confermato.
                raise ErroreCredenziali(
                    f"Il login del gruppo Volkswagen non accetta questo account: {modello['error']}"
                )
            if not modello.get("hmac") or not modello.get("postAction"):
                raise ErroreApi("login del portale dati", "pagina", "alla pagina della password mancano i suoi dati")
            dati["hmac"] = str(modello["hmac"])
            azione = str(modello["postAction"])
        dati["password"] = self._password

        client = _CLIENT_NELL_INDIRIZZO.search(r.url) or _CLIENT_NELL_INDIRIZZO.search(url)
        client_id = client.group(0) if client else CLIENT_ID
        indirizzo = f"{origine}/{azione.lstrip('/')}"
        if "signin-service" not in indirizzo or client_id not in indirizzo:
            indirizzo = f"{origine}/signin-service/v1/{client_id}/{azione.lstrip('/')}"
        r = await self._vai("POST", indirizzo, dati=dati, intestazioni={"Referer": indirizzo_email, "Origin": origine})
        if r.rimando:
            return urljoin(indirizzo, r.rimando)
        if r.http in (200, 400, 401):
            raise ErroreCredenziali("Il login del gruppo Volkswagen rifiuta l'email o la password")
        raise ErroreRete(f"Il login del portale dati ha risposto HTTP {r.http} alla password")

    async def _torna_sul_portale(self, ritorno: str) -> dict[str, str]:
        """Il portale riceve il codice del login e consegna i biscotti, in due o tre rimandi."""
        biscotti: dict[str, str] = {}
        prossimo = ritorno
        for _ in range(8):
            r = await self._vai("GET", prossimo)
            if prossimo.startswith(self._portale):
                biscotti.update(r.biscotti)
            if r.rimando:
                prossimo = urljoin(prossimo, r.rimando)
                controlla_rimando(prossimo)
                continue
            if r.http != 200:
                raise ErroreRete(f"Il portale dati non ha accettato il login (HTTP {r.http})")
            _LOGGER.debug("Entrati nel portale dati (%s biscotti)", len(biscotti))
            return biscotti
        raise ErroreRete("Il portale dati gira in tondo dopo il login: troppi rimandi")
