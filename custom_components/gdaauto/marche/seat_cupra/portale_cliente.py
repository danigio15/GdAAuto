"""Il filo col portale dati europeo (EU Data Act) del gruppo Volkswagen, per SEAT e CUPRA.

Dall'8 giugno 2026 il cloud delle app My CUPRA e My SEAT vuole un gettone
(Firebase App Check) che solo l'app ufficiale sa produrre, e a tutti gli
altri risponde 403. Il portale dei dati è la strada che la legge europea
(Data Act) obbliga il costruttore a lasciare aperta al proprietario: non è
in tempo reale e **si legge soltanto**, ma funziona.

Come va:

- chi ha l'auto crea una volta, dal browser, una «richiesta di dati
  personalizzata» per la sua auto (tutti i gruppi di dati, ogni 15 minuti,
  senza scadenza);
- da allora il portale mette a disposizione un file a ogni intervallo;
- GdAAuto entra (``portale_accesso.py``), chiede l'elenco dei file, scarica
  quelli nuovi e li legge (``portale_dati.py``).

Gli indirizzi:

- ``/proxy_api/consent/me/vehicles``: le auto dell'account;
- ``/proxy_api/euda-apim/datarequest/vehicles/{vin}/metadata/partial``: la
  richiesta personalizzata di quell'auto, col suo ``Identifier``; 404 se non
  è mai stata creata;
- ``/proxy_api/euda-apim/datadelivery/vehicles/{vin}/{id}/list``: i file
  pronti (intestazione ``type: partial``);
- ``…/{id}/download``: un file (intestazioni ``type`` e ``filename``).

La sessione è quella del sito: quando scade il portale risponde 401 o 403, e
GdAAuto rientra da solo, una volta. Se anche il login va male non insiste:
riprova dopo mezz'ora, perché troppi tentativi fermano l'account.

Il portale ogni tanto risponde vuoto anche quando i dati ci sono: le letture
che tornano vuote si ripetono fino a tre volte, a un paio di secondi l'una
dall'altra. E quando davvero non c'è niente (la richiesta non è stata creata,
i primi file non sono arrivati) la risposta si tiene per qualche minuto:
Home Assistant riprova l'avvio più spesso di quanto al portale serva sentirsi
chiedere la stessa cosa.

Indirizzi e intestazioni vengono da WulfgarW/ha_get_euda_data e
WulfgarW/pycupra (Apache 2.0): vedi RINGRAZIAMENTI.md. Il codice è scritto da
capo per ``aiohttp``. **Non è stato provato contro il portale vero.**
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any
from urllib.parse import urljoin, urlsplit

import aiohttp

from ...vettura import StatoVettura, Vettura
from ..errori import ErroreApi, ErroreMarca, ErroreRete
from .portale_accesso import PORTALE, USER_AGENT, AccessoPortale
from .portale_dati import Consegna, consegna_da, in_ordine, interpreta, si_puo_leggere, vettura_da

_LOGGER = logging.getLogger(__name__)

P_AUTO = "/proxy_api/consent/me/vehicles?viewPosition=FRONT_LEFT"
P_RICHIESTA = "/proxy_api/euda-apim/datarequest/vehicles/{vin}/metadata/partial"
P_ELENCO = "/proxy_api/euda-apim/datadelivery/vehicles/{vin}/{id}/list"
P_FILE = "/proxy_api/euda-apim/datadelivery/vehicles/{vin}/{id}/download"

#: Il tipo della richiesta personalizzata, come lo chiama il portale.
TIPO = "partial"
#: Quanti file si tengono a mente per auto: il più nuovo e i tre prima, un'ora a intervalli di 15 minuti.
FILE_A_MENTE = 4
#: Dopo un login andato male (non per la rete) non si riprova prima di questo tempo.
PAUSA_DOPO_UN_RIFIUTO = 30 * 60
#: Quante volte si ripete una lettura tornata vuota, e quanto si aspetta fra l'una e l'altra.
TENTATIVI = 3
PAUSA_FRA_I_TENTATIVI = 2.0
#: Per quanto si tiene per buono un «non c'è niente» (nessuna richiesta, nessun file) senza richiederlo.
RIPOSO_SE_VUOTO = 4 * 60
#: E per quanto si tiene l'elenco delle auto.
RIPOSO_DELLE_AUTO = 10 * 60

_TIMEOUT = aiohttp.ClientTimeout(total=45)
_RIMANDI = 3
#: Come il sito chiede i dati al suo stesso portale.
_INTESTAZIONI = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Charset": "UTF-8",
    "Accept-Language": "en-US,en;q=0.8",
    "Content-Type": "application/json",
    "User-Agent": USER_AGENT,
}
#: E come si prende un file da un indirizzo che non è del portale: senza dire chi si è.
_PER_UN_FILE = {"Accept": "*/*", "User-Agent": USER_AGENT}

SENZA_RICHIESTA = (
    "sul portale dati non c'è ancora una richiesta di dati per quest'auto. Entra dal browser su "
    "eu-data-act.vwgroup-datahub.com, apri «Vehicle details» della tua auto e, in «Get customised data», crea "
    "la richiesta (tutti i gruppi di dati, ogni 15 minuti, senza scadenza). Poi riprova"
)
SENZA_FILE = (
    "il portale dati non ha ancora consegnato file per quest'auto. Dopo aver creato la richiesta i primi arrivano "
    "in qualche ora (a volte un giorno): GdAAuto riprova da solo"
)


def _da_poco(quando: float | None, entro: float) -> bool:
    return quando is not None and time.monotonic() - quando < entro


class ClientePortale:
    """Le auto di un account SEAT o CUPRA, lette dal portale dei dati. Non comanda niente."""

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
        self.marchio = marchio
        self._email = email.strip()
        self._password = password
        # Letto adesso, non nella firma: le prove cambiano l'indirizzo del modulo.
        self.portale = (portale or PORTALE).rstrip("/")
        self._biscotti: dict[str, str] = {}
        self._serratura = asyncio.Lock()
        #: l'ultimo login andato male e quando, per non insistere
        self._rifiuto: tuple[float, ErroreMarca] | None = None
        #: quando si è rientrati per niente: il portale ha rifiutato anche la sessione nuova
        self._rientrato_invano: float | None = None
        #: l'elenco delle auto, e quando è stato letto
        self._auto: tuple[float, list[Vettura]] | None = None
        #: vin → quando il portale ha detto «nessuna richiesta», e quando «nessun file»
        self._senza_richiesta: dict[str, float] = {}
        self._senza_file: dict[str, float] = {}
        #: vin → l'identificativo della sua richiesta personalizzata
        self._richieste: dict[str, str] = {}
        #: vin → nome del file → la consegna (``None`` se non si è letta)
        self._a_mente: dict[str, dict[str, Consegna | None]] = {}

    @property
    def utente(self) -> str:
        return self._email.lower()

    def e_di(self, marchio: str, email: str, password: str) -> bool:
        """Se questo filo è di quell'account, con quella password: così si può riusare invece di rientrare."""
        return (self.marchio, self.utente, self._password) == (marchio, email.strip().lower(), password)

    @property
    def chiuso(self) -> bool:
        return bool(self._http.closed)

    async def lascia(self) -> None:
        """Chiude la sessione HTTP: questo filo non si usa più."""
        self._biscotti = {}
        await self._http.close()

    # --- entrare ----------------------------------------------------------------------

    async def accedi(self) -> None:
        async with self._serratura:
            if not self._biscotti:
                await self._entra()

    async def _entra(self) -> None:
        if self._rifiuto and time.monotonic() - self._rifiuto[0] < PAUSA_DOPO_UN_RIFIUTO:
            raise self._rifiuto[1]
        accesso = AccessoPortale(self._http, self.marchio, self._email, self._password, portale=self.portale)
        try:
            self._biscotti = await accesso.entra()
        except ErroreRete:
            raise
        except ErroreMarca as err:
            self._rifiuto = (time.monotonic(), err)
            raise
        self._rifiuto = None

    async def _rientra(self, vecchi: dict[str, str]) -> None:
        """La sessione è scaduta: si rientra, ma una volta sola anche se lo chiedono in tanti."""
        async with self._serratura:
            if self._biscotti is vecchi or not self._biscotti:
                self._biscotti = {}
                await self._entra()

    # --- chiedere -----------------------------------------------------------------------

    async def _una(self, url: str, testa: dict[str, str], biscotti: dict[str, str] | None) -> tuple[int, bytes, str]:
        """Una richiesta sola, senza seguire i rimandi: stato, corpo, rimando."""
        async with self._http.get(url, headers=testa, cookies=biscotti, timeout=_TIMEOUT, allow_redirects=False) as r:
            corpo = await r.read() if r.status < 300 else b""
            if biscotti is not None:
                for nome, fetta in r.cookies.items():
                    biscotti[nome] = fetta.value
            return r.status, corpo, r.headers.get("Location", "")

    async def _chiedi(
        self, cosa: str, percorso: str, intestazioni: dict[str, str] | None = None, *, grezzo: bool = False
    ) -> tuple[int, Any]:
        """Una lettura dal portale: lo stato HTTP e il JSON (o i byte, con ``grezzo``). Rientra una volta, se serve."""
        await self.accedi()
        testa = {**_INTESTAZIONI, "Referer": f"{self.portale}/de/en/user.html", **(intestazioni or {})}
        for giro in (1, 2):
            biscotti = self._biscotti
            url = f"{self.portale}{percorso}"
            try:
                http, corpo, rimando = await self._una(url, testa, biscotti)
                # I rimandi si seguono a mano: i biscotti del portale non vanno a nessun altro.
                for _ in range(_RIMANDI):
                    if not 300 <= http < 400 or not rimando:
                        break
                    url = urljoin(url, rimando)
                    suo = url.startswith(self.portale + "/")
                    if suo and "login" in urlsplit(url).path.lower():
                        break
                    if not suo and not grezzo:
                        break
                    http, corpo, rimando = await self._una(
                        url, testa if suo else _PER_UN_FILE, biscotti if suo else None
                    )
            except (aiohttp.ClientError, TimeoutError, OSError) as err:
                raise ErroreRete(f"{cosa}: il portale dati non risponde: {type(err).__name__}") from err
            # Un 401, un rimando al login o la pagina del login al posto dei dati: la sessione è scaduta.
            # (Si guarda il contenuto, non il tipo dichiarato: il portale non è preciso su quello.)
            pagina = http < 300 and corpo.lstrip(b"\xef\xbb\xbf \t\r\n")[:1] == b"<"
            if http in (401, 403) or 300 <= http < 400 or pagina:
                invano = self._rientrato_invano
                if giro == 1 and (invano is None or time.monotonic() - invano >= PAUSA_DOPO_UN_RIFIUTO):
                    _LOGGER.debug("%s: il portale dati non riconosce più la sessione (HTTP %s), si rientra", cosa, http)
                    await self._rientra(biscotti)
                    continue
                # Rientrare non è servito: non si rifà il login a ogni lettura, si aspetta.
                if giro == 2:
                    self._rientrato_invano = time.monotonic()
                raise ErroreApi(cosa, "sessione", "il portale dati rifiuta la sessione anche appena entrati", http)
            self._rientrato_invano = None
            if http >= 500:
                raise ErroreRete(f"{cosa}: il portale dati ha un guasto: HTTP {http}")
            if http >= 300 or grezzo:
                return http, corpo
            try:
                return http, json.loads(corpo.decode("utf-8-sig")) if corpo.strip() else None
            except (ValueError, UnicodeDecodeError) as err:
                raise ErroreRete(f"{cosa}: la risposta del portale dati non si capisce") from err
        raise ErroreRete(f"{cosa}: il portale dati non risponde")

    # --- le auto ------------------------------------------------------------------------

    async def _richiesta_di(self, vin: str) -> str | None:
        """L'identificativo della richiesta personalizzata di quell'auto; ``None`` se non l'hanno creata."""
        if vin in self._richieste:
            return self._richieste[vin]
        if _da_poco(self._senza_richiesta.get(vin), RIPOSO_SE_VUOTO):
            return None
        for tentativo in range(TENTATIVI):
            if tentativo:
                await asyncio.sleep(PAUSA_FRA_I_TENTATIVI)
            http, r = await self._chiedi("richiesta dei dati", P_RICHIESTA.format(vin=vin))
            if http != 404 and (http >= 300 or not isinstance(r, dict)):
                raise ErroreApi(
                    "richiesta dei dati", "risposta", "il portale dati non dice la richiesta dell'auto", http
                )
            identificativo = str(r.get("Identifier") or r.get("identifier") or "").strip() if http < 300 else ""
            if identificativo:
                self._senza_richiesta.pop(vin, None)
                self._richieste[vin] = identificativo
                return identificativo
        self._senza_richiesta[vin] = time.monotonic()
        return None

    async def vetture(self) -> list[Vettura]:
        """Le auto dell'account che hanno una richiesta di dati: le sole che il portale fa leggere."""
        if self._auto is not None and _da_poco(self._auto[0], RIPOSO_DELLE_AUTO):
            tutte = self._auto[1]
        else:
            http, r = await self._chiedi("elenco delle auto", P_AUTO)
            if http >= 300:
                raise ErroreApi("elenco delle auto", "risposta", "il portale dati non dà l'elenco delle auto", http)
            elenco = r if isinstance(r, list) else (r.get("vehicles") if isinstance(r, dict) else None) or []
            tutte = [
                v
                for voce in elenco
                if isinstance(voce, dict) and si_puo_leggere(voce)
                if (v := vettura_da(voce, self.marchio))
            ]
            if tutte:
                self._auto = (time.monotonic(), tutte)
        if not tutte:
            return []
        pronte = [v for v in tutte if await self._richiesta_di(v.vin)]
        if not pronte:
            raise ErroreApi("richiesta dei dati", "nessuna_richiesta", SENZA_RICHIESTA, 404)
        return pronte

    async def _elenco(self, vin: str, identificativo: str) -> list[str] | None:
        """I nomi dei file pronti, dal più nuovo; ``None`` se il portale non conosce più quella richiesta."""
        http, r = await self._chiedi("elenco dei file", P_ELENCO.format(vin=vin, id=identificativo), {"type": TIPO})
        if http == 404:
            return None
        if http >= 300:
            raise ErroreApi("elenco dei file", "risposta", "il portale dati non dà l'elenco dei file", http)
        voci = r if isinstance(r, list) else []
        nomi = [str(v.get("name") or v.get("fileName") or "") if isinstance(v, dict) else str(v) for v in voci]
        return in_ordine([n for n in nomi if n])

    async def _file_pronti(self, vin: str, identificativo: str, *, insisti: bool) -> list[str]:
        """L'elenco dei file, ripetuto se torna vuoto (solo quando non si sa ancora niente dell'auto)."""
        if _da_poco(self._senza_file.get(vin), RIPOSO_SE_VUOTO):
            return []
        for tentativo in range(TENTATIVI if insisti else 1):
            if tentativo:
                await asyncio.sleep(PAUSA_FRA_I_TENTATIVI)
            nomi = await self._elenco(vin, identificativo)
            if nomi is None:
                # La richiesta è stata tolta o rifatta: la prossima volta si richiede qual è.
                self._richieste.pop(vin, None)
                break
            if nomi:
                self._senza_file.pop(vin, None)
                return nomi
        self._senza_file[vin] = time.monotonic()
        return []

    async def _scarica(self, vin: str, identificativo: str, nome: str) -> bytes | None:
        """Un file; ``None`` se il portale non lo dà nemmeno riprovando."""
        for tentativo in range(TENTATIVI):
            if tentativo:
                await asyncio.sleep(PAUSA_FRA_I_TENTATIVI / 2)
            http, corpo = await self._chiedi(
                "file dei dati",
                P_FILE.format(vin=vin, id=identificativo),
                {"type": TIPO, "filename": nome},
                grezzo=True,
            )
            if http < 300 and isinstance(corpo, bytes) and corpo:
                return corpo
            _LOGGER.debug("Portale dati: un file non è arrivato (HTTP %s), tentativo %s", http, tentativo + 1)
        return None

    async def stato(self, vettura: Vettura) -> StatoVettura:
        vin = vettura.vin
        identificativo = await self._richiesta_di(vin)
        if not identificativo:
            raise ErroreApi("richiesta dei dati", "nessuna_richiesta", SENZA_RICHIESTA, 404)
        a_mente = self._a_mente.setdefault(vin, {})
        recenti = (await self._file_pronti(vin, identificativo, insisti=not a_mente))[:FILE_A_MENTE]
        if not recenti and not a_mente:
            raise ErroreApi("elenco dei file", "nessun_file", SENZA_FILE)
        for nome in recenti:
            if nome in a_mente:
                continue
            corpo = await self._scarica(vin, identificativo, nome)
            if corpo is None:
                # Non è arrivato: non lo si dà per letto, si riprova al prossimo giro.
                continue
            a_mente[nome] = consegna_da(nome, corpo)
            if a_mente[nome] is None:
                _LOGGER.debug("Portale dati: un file non si è letto (%s byte)", len(corpo))
        if recenti:
            # Si tengono solo gli ultimi: il portale ne aggiunge uno a ogni intervallo.
            for nome in [n for n in a_mente if n not in recenti]:
                del a_mente[nome]
        ordine = recenti or in_ordine(list(a_mente))
        consegne = [c for nome in ordine if (c := a_mente.get(nome)) is not None]
        if not consegne:
            raise ErroreApi("file dei dati", "illeggibili", "i file del portale dati non si leggono o sono vuoti")
        return interpreta(consegne)


__all__ = ["SENZA_FILE", "SENZA_RICHIESTA", "ClientePortale"]
