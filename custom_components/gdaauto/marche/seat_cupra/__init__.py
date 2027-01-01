"""SEAT e CUPRA: Born, Tavascan, Raval, e le ibride plug-in (Formentor, Leon, Terramar e-HYBRID), dal cloud dell'app.

Il cloud è «OLA» (``ola.prod.code.seat.cloud.vwgroup.com``), lo stesso per
le app My CUPRA e My SEAT, in Europa. Il marchio scelto nel catalogo
(``cupra`` o ``seat``) dice quale app imitare: il suo client OAuth,
l'indirizzo di ritorno (``cupra://`` o ``seat://``) e le intestazioni.

**Come si entra.** Dal browser: GdAAuto apre il login del gruppo Volkswagen
(``identity.vwgroup.io``) per l'app giusta, con una sfida PKCE; chi configura
entra lì con email e password, che GdAAuto non vede. Alla fine il login
rimanda a ``cupra://oauth-callback?code=…`` (o ``seat://…``), che il browser
non sa aprire: quell'indirizzo, o solo il codice, si incolla in GdAAuto.
I token che ne escono ruotano a ogni rinnovo, e si salvano nella voce senza
ricaricarla. Se OLA rifiuta il codice, l'app CUPRA ha una seconda strada:
lo stesso scambio sul login del gruppo, col segreto dell'app (come pycupra).
L'S-PIN dell'app, facoltativo, serve solo a chiudere e aprire.

Si legge tutto quello che il cloud dà (batteria, autonomie, ricarica, limite,
clima, serrature, portiere, finestrini, posizione, chilometri, consumo
medio); si comandano chiusura e apertura (con l'S-PIN), clima, ricarica,
limite di ricarica, clacson e luci, e la destinazione.

**Rischio noto.** Dall'8 giugno 2026 il cloud OLA chiede alle app un gettone
Firebase App Check, che un client non ufficiale non sa produrre: molti
indirizzi possono rispondere 403. GdAAuto lo dice con un messaggio chiaro
(``ErroreApi``), senza chiedere di rientrare.

**La seconda strada: il portale dati europeo.** Finché quel blocco resta,
quella che funziona è il portale dell'EU Data Act del gruppo Volkswagen
(``eu-data-act.vwgroup-datahub.com``): consegna i dati dell'auto in un file
ogni 15 minuti, e si legge soltanto (niente comandi). Chi configura sceglie
scrivendo o no l'email: **con email e password** si entra nel portale (e
GdAAuto le tiene, perché il portale è un sito con la sua sessione e non c'è
altro modo di restarci collegati); **senza**, si apre il login nel browser
del cloud dell'app, come prima. Vedi ``portale_accesso.py``,
``portale_cliente.py`` e ``portale_dati.py``.

Le costanti dell'app e gli indirizzi vengono da
tillsteinbach/CarConnectivity-connector-seatcupra (MIT) e da WulfgarW/pycupra
(Apache 2.0): vedi ``cliente.py`` e RINGRAZIAMENTI.md.
"""

from __future__ import annotations

import logging
import secrets
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_create_clientsession, async_get_clientsession

from ...vettura import Vettura
from ..base import ACCESSO_CAMPI, ACCESSO_CODICE_BROWSER, Accesso, Campo, Dispositivo
from ..errori import CodiceSbagliato, ErroreApi, ErroreCredenziali, ErroreRete
from .app import APP, AppMarchio
from .cliente import ID, MESSAGGIO_APP_CHECK, NOME, ClienteSeatCupra, comandi_di as _comandi_dell_app
from .login import indirizzo_login, leggi_incollato, pkce
from .portale_cliente import ClientePortale

_LOGGER = logging.getLogger(__name__)

ACCESSO = ACCESSO_CODICE_BROWSER

CONF_MARCHIO = "marchio"
CONF_PIN = "pin"
CONF_TOKEN = "token"
CONF_EMAIL = "email"
CONF_PASSWORD = "password"
#: Da dove si legge l'auto: manca nelle voci del cloud dell'app, vale ``portale`` in quelle del portale dati.
CONF_STRADA = "strada"
STRADA_PORTALE = "portale"

#: Il marchio arriva dal catalogo. Email e password sono per il portale dati (la strada che funziona);
#: vuote, si passa dal login nel browser del cloud dell'app, a cui serve solo l'S-PIN, facoltativo.
CAMPI: tuple[Campo, ...] = (
    Campo(CONF_EMAIL, obbligatorio=False),
    Campo(CONF_PASSWORD, obbligatorio=False, segreto=True),
    Campo(CONF_PIN, obbligatorio=False, segreto=True),
)

#: Nel modulo delle credenziali il perché di un rifiuto si dice per esteso: col portale i motivi sono
#: tanti (condizioni da accettare, richiesta dei dati mai creata), e senza saperli non si sa cosa fare.
DICE_IL_MOTIVO = True

_PORTALE = "eu-data-act.vwgroup-datahub.com"
#: In ``hass.data``: i fili col portale già aperti, per marchio e account.
_FILI = "gdaauto_seat_cupra_portale"

NOTA = {
    "it": (
        "Da giugno 2026 il cloud delle app My CUPRA e My SEAT blocca chi non è l'app ufficiale. La strada che "
        "funziona è il **portale dati europeo** del gruppo Volkswagen (EU Data Act): consegna i dati dell'auto "
        "ogni 15 minuti. Si legge soltanto, niente comandi.\n\n"
        "**Prima, una volta sola, dal browser:**\n"
        f"1. Apri [{_PORTALE}](https://{_PORTALE}), premi **Log in**, scegli il marchio ed entra con "
        "l'account dell'app. Accetta quello che ti chiede.\n"
        "2. Apri **Vehicle details** della tua auto.\n"
        "3. In **Get customised data** premi **Request customised data**: scegli tutti i gruppi di dati, "
        "intervallo 15 minuti, durata illimitata, e dagli un nome.\n"
        "4. Aspetta i primi file: arrivano dopo qualche ora, a volte un giorno. Puoi configurare GdAAuto "
        "anche subito: riprova da solo finché non arrivano.\n\n"
        "**Poi scrivi qui email e password** dell'account. GdAAuto entra nel portale da solo e le tiene in "
        "Home Assistant: il portale è un sito, e non dà altro modo di restare collegati.\n\n"
        "**Vuoi provare lo stesso il cloud dell'app?** Lascia vuote email e password e premi Invia: si apre "
        "il login nel browser. Il PIN (l'S-PIN dell'app) serve solo lì, per chiudere e aprire."
    ),
    "en": (
        "Since June 2026 the My CUPRA and My SEAT app cloud blocks anything that is not the official app. "
        "What works is the Volkswagen group **European data portal** (EU Data Act): it delivers the car's "
        "data every 15 minutes. Read only, no commands.\n\n"
        "**First, once, from your browser:**\n"
        f"1. Open [{_PORTALE}](https://{_PORTALE}), press **Log in**, pick the brand and sign in with "
        "your app account. Accept what it asks.\n"
        "2. Open **Vehicle details** of your car.\n"
        "3. Under **Get customised data** press **Request customised data**: pick every data cluster, a "
        "15 minute interval, unlimited duration, and give it a name.\n"
        "4. Wait for the first files: they show up after a few hours, sometimes a day. You can set up "
        "GdAAuto right away: it keeps retrying until they arrive.\n\n"
        "**Then type the account email and password here.** GdAAuto signs in to the portal on its own and "
        "keeps them in Home Assistant: the portal is a website and offers no other way to stay signed in.\n\n"
        "**Want to try the app cloud anyway?** Leave email and password empty and press Submit: the browser "
        "sign-in opens. The PIN (the app S-PIN) is only needed there, to lock and unlock."
    ),
}

#: Le istruzioni del login nel browser, per chi ha lasciato vuote email e password.
NOTA_BROWSER = {
    "it": (
        "Si entra con l'account dell'app **My CUPRA** o **My SEAT**: email e password le scrivi sul sito "
        "del gruppo Volkswagen, GdAAuto non le vede.\n\n"
        "**Cosa fare, meglio da un computer (Chrome, Edge o Firefox):**\n"
        "1. Qui sopra c'è **il link per entrare**. Tieni aperta questa finestra di GdAAuto fino alla fine.\n"
        "2. Apri il link in una scheda nuova e, **prima di entrare**, premi **F12** "
        "(su Mac Cmd+Opzione+I) e scegli la scheda **Rete** (Network).\n"
        "3. Entra con email e password dell'app e accetta, se te lo chiede.\n"
        "4. Alla fine la pagina resta bianca o dice che non può aprire l'indirizzo: è giusto così. "
        "In **Rete** cerca la riga che contiene `oauth-callback` (scrivilo nel filtro), aprila e copia "
        "l'indirizzo intero, quello che inizia con `cupra://oauth-callback?code=` (o `seat://`).\n"
        "5. Torna su GdAAuto e incollalo, **subito**: il codice vale una volta sola e per pochi minuti. "
        "Va bene anche solo la parte dopo `code=`.\n\n"
        "Se dice che il codice non va: riapri il link della **stessa** finestra di GdAAuto e rifai dal punto 2 "
        "(un link vecchio o di un'altra prova non vale). Dal telefono è difficile, perché Safari e Chrome "
        "non mostrano la scheda Rete: usa un computer.\n\n"
        "Da giugno 2026 il cloud di SEAT e CUPRA può bloccare le app non ufficiali (Firebase App Check). "
        "Se GdAAuto dice «App Check», il login è giusto ma il cloud non risponde: torna indietro e usa il "
        "portale dati, con email e password."
    ),
    "en": (
        "You sign in with your **My CUPRA** or **My SEAT** app account: you type email and password on the "
        "Volkswagen group site, GdAAuto never sees them.\n\n"
        "**What to do, best from a computer (Chrome, Edge or Firefox):**\n"
        "1. **The sign-in link** is above. Keep this GdAAuto window open until the end.\n"
        "2. Open the link in a new tab and, **before signing in**, press **F12** "
        "(Cmd+Option+I on Mac) and pick the **Network** tab.\n"
        "3. Sign in with the app email and password and accept, if asked.\n"
        "4. In the end the page stays blank or says it cannot open the address: that is expected. "
        "In **Network** look for the row containing `oauth-callback` (type it in the filter), open it and copy "
        "the whole address, the one starting with `cupra://oauth-callback?code=` (or `seat://`).\n"
        "5. Go back to GdAAuto and paste it **right away**: the code works only once and for a few minutes. "
        "The part after `code=` alone is fine too.\n\n"
        "If it says the code does not work: open the link of the **same** GdAAuto window again and redo from "
        "step 2 (an old link, or one from another attempt, does not work). From a phone it is hard, because "
        "Safari and Chrome do not show the Network tab: use a computer.\n\n"
        "Since June 2026 the SEAT and CUPRA cloud may block unofficial apps (Firebase App Check). "
        "If GdAAuto says «App Check», the login is right but the cloud does not answer: go back and use the "
        "data portal, with email and password."
    ),
}

VUOLE_PIN = True
#: Una lettura costa sei chiamate (più quattro o cinque lente ogni mezz'ora): piano, il cloud conta.
INTERVALLO_MINUTI = 10
#: In marcia o in carica l'auto manda dati più spesso, ma non ogni minuto.
INTERVALLO_IN_MOTO_SECONDI = 300


def _app(dati: dict[str, Any]) -> AppMarchio:
    marchio = str(dati.get(CONF_MARCHIO) or "cupra").strip().lower()
    if marchio not in APP:
        raise ErroreApi("marchio", marchio, f"Marchio sconosciuto per SEAT · CUPRA: {marchio}")
    return APP[marchio]


def comandi_di(v: Vettura) -> set[str]:
    """Dal portale dati si legge soltanto; dal cloud dell'app, quello che il cloud dà a quell'auto."""
    return set() if v.extra.get(STRADA_PORTALE) else _comandi_dell_app(v)


def accesso_per(dati: dict[str, Any]) -> str:
    """Con l'email (o la password) si entra nel portale dati; senza, dal browser nel cloud dell'app."""
    del_portale = dati.get(CONF_STRADA) == STRADA_PORTALE
    scritto = str(dati.get(CONF_EMAIL) or "").strip() or str(dati.get(CONF_PASSWORD) or "")
    return ACCESSO_CAMPI if del_portale or scritto else ACCESSO


def _sessione_del_portale(hass: HomeAssistant) -> Any:
    """Il portale è un sito coi suoi biscotti: una sessione HTTP sua, non quella di tutta Home Assistant."""
    return async_create_clientsession(hass)


async def _tieni_il_filo(hass: HomeAssistant, filo: ClientePortale) -> None:
    fili: dict[tuple[str, str], ClientePortale] = hass.data.setdefault(_FILI, {})
    vecchio = fili.get((filo.marchio, filo.utente))
    fili[(filo.marchio, filo.utente)] = filo
    if vecchio is not None and vecchio is not filo:
        await vecchio.lascia()


async def _filo_del_portale(hass: HomeAssistant, marchio: str, email: str, password: str) -> ClientePortale:
    """Il filo già aperto per quell'account, o uno nuovo.

    Home Assistant riprova l'avvio di una voce anche ogni minuto (mentre si aspettano i primi file, per dire):
    col filo tenuto da parte non si rifà il login a ogni tentativo, e resta a mente anche un login rifiutato.
    """
    fili: dict[tuple[str, str], ClientePortale] = hass.data.setdefault(_FILI, {})
    filo = fili.get((marchio, email.strip().lower()))
    if filo is not None and filo.e_di(marchio, email, password) and not filo.chiuso:
        return filo
    filo = ClientePortale(_sessione_del_portale(hass), marchio, email, password)
    await _tieni_il_filo(hass, filo)
    return filo


async def prova_accesso(hass: HomeAssistant, dati: dict[str, Any]) -> Accesso:
    """Entra nel portale dati ed elenca le auto che hanno una richiesta di dati."""
    app = _app(dati)
    email = str(dati.get(CONF_EMAIL) or "").strip()
    password = str(dati.get(CONF_PASSWORD) or "")
    if not email or not password:
        raise ErroreCredenziali(
            "Per il portale dati servono sia l'email sia la password dell'account. "
            "Per provare il cloud dell'app lasciale vuote tutte e due"
        )
    # Chi configura vuole una prova vera, adesso: un filo nuovo, che non ricorda i rifiuti di prima.
    cliente = ClientePortale(_sessione_del_portale(hass), app.marchio, email, password)
    try:
        await cliente.accedi()
        vetture = await cliente.vetture()
    except BaseException:
        await cliente.lascia()
        raise
    # La voce che sta per partire usa questo stesso filo, già entrato: un login solo.
    await _tieni_il_filo(hass, cliente)
    salvati = {k: v for k, v in dati.items() if k not in ("codice", CONF_TOKEN)}
    salvati.update({CONF_MARCHIO: app.marchio, CONF_EMAIL: email, CONF_PASSWORD: password, CONF_STRADA: STRADA_PORTALE})
    nomi = ", ".join(dict.fromkeys(v.modello or v.titolo for v in vetture)) or "nessuna auto"
    return Accesso(
        dati=salvati,
        vetture=vetture,
        # Il portale e il cloud dell'app sono due voci diverse, anche per lo stesso account.
        unique_id=f"{ID}_{STRADA_PORTALE}_{app.marchio}_{cliente.utente}",
        titolo=f"{app.nome} · portale dati · {nomi}",
    )


async def avvia_browser(_hass: HomeAssistant, dati: dict[str, Any]) -> Dispositivo:
    """Il login del gruppo per l'app del marchio; nello stato il verifier PKCE e lo ``state`` del ritorno."""
    app = _app(dati)
    verifier, sfida = pkce()
    stato = secrets.token_urlsafe(16)
    return Dispositivo(
        link=indirizzo_login(app, sfida, stato, secrets.token_urlsafe(16)),
        codice_utente="",
        stato={"verifier": verifier, "state": stato, CONF_MARCHIO: app.marchio},
    )


async def completa_browser(
    hass: HomeAssistant, dati: dict[str, Any], dispositivo: Dispositivo, incollato: str
) -> Accesso:
    """Dall'indirizzo finale (o dal solo codice) ai token, e poi le auto dell'account."""
    app = APP.get(str(dispositivo.stato.get(CONF_MARCHIO) or "")) or _app(dati)
    codice, stato = leggi_incollato(incollato)
    if stato is not None and stato != dispositivo.stato.get("state"):
        raise CodiceSbagliato("Questo indirizzo è di un altro login: riapri il link e riprova")
    cliente = ClienteSeatCupra(async_get_clientsession(hass), app.marchio, lingua=_lingua(hass))
    await cliente.scambia_codice(codice, str(dispositivo.stato["verifier"]))
    vetture = await cliente.vetture()
    if (pin := str(dati.get(CONF_PIN) or "").strip()) and any("chiudi" in comandi_di(v) for v in vetture):
        # Un S-PIN sbagliato si dice adesso, non al primo «chiudi»; un blocco o un guasto no:
        # il PIN è facoltativo, e si riprova al primo comando.
        try:
            await cliente.verifica_pin(pin)
        except (ErroreApi, ErroreRete) as err:
            _LOGGER.debug("S-PIN di %s non provato: %s", app.nome, err)
    salvati = {k: v for k, v in dati.items() if k not in ("codice", CONF_TOKEN)}
    salvati.update({CONF_MARCHIO: app.marchio, CONF_TOKEN: dict(cliente.sessione)})
    nomi = ", ".join(dict.fromkeys(v.modello or v.titolo for v in vetture)) or "nessuna auto"
    chi = str(cliente.sessione.get("chi") or nomi)
    return Accesso(
        dati=salvati,
        vetture=vetture,
        # Lo stesso account può entrare con tutte e due le app: una voce per app.
        unique_id=f"{ID}_{app.marchio}_{cliente.utente.lower()}",
        titolo=f"{app.nome} · {chi}",
    )


def _lingua(hass: HomeAssistant | None) -> str:
    return str(getattr(getattr(hass, "config", None), "language", None) or "en")


async def crea_da_voce(hass: HomeAssistant, entry: ConfigEntry, _cartella: str) -> ClienteSeatCupra | ClientePortale:
    if entry.data.get(CONF_STRADA) == STRADA_PORTALE:
        return await _filo_del_portale(
            hass,
            str(entry.data.get(CONF_MARCHIO) or "cupra"),
            str(entry.data.get(CONF_EMAIL) or ""),
            str(entry.data.get(CONF_PASSWORD) or ""),
        )

    @callback
    def salva(token: dict[str, Any]) -> None:
        # Il refresh token ruota: cambiano i dati, non le opzioni, e non si ricarica.
        hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_TOKEN: token})

    return ClienteSeatCupra(
        async_get_clientsession(hass),
        str(entry.data.get(CONF_MARCHIO) or "cupra"),
        entry.data.get(CONF_TOKEN) or {},
        salva,
        lingua=_lingua(hass),
    )


__all__ = [
    "ACCESSO",
    "CAMPI",
    "DICE_IL_MOTIVO",
    "ID",
    "INTERVALLO_IN_MOTO_SECONDI",
    "INTERVALLO_MINUTI",
    "MESSAGGIO_APP_CHECK",
    "NOME",
    "NOTA",
    "NOTA_BROWSER",
    "VUOLE_PIN",
    "ClientePortale",
    "ClienteSeatCupra",
    "accesso_per",
    "avvia_browser",
    "comandi_di",
    "completa_browser",
    "crea_da_voce",
    "prova_accesso",
]
