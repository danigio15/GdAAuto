"""Il portale dati europeo (EU Data Act) del gruppo Volkswagen: leggere quello che consegna.

Il portale non risponde a domande: a intervalli (di solito ogni 15 minuti)
mette a disposizione un file, zippato o no, fatto così::

    {"Data": [{"key": "ae0294b4-…", "dataFieldName": "state_of_charge",
               "value": "72", "timestampUtc": "2026-10-30T08:15:00Z"}, …]}

Ogni campo ha una chiave fissa (un UUID), uguale per tutti i marchi del
gruppo. Qui c'è la tabella delle chiavi che GdAAuto sa leggere e come
diventano uno ``StatoVettura``. Un file non porta sempre tutti i campi (quelli
della ricarica ci sono solo col cavo): quello che dura (chilometri, batteria,
serrature, posizione) si prende dall'ultimo file che lo dice, entro un giorno
dal più nuovo; quello che cambia in fretta (la ricarica) solo dal più nuovo.

Le chiavi, le unità e il senso dei valori vengono da WulfgarW/ha_get_euda_data
e WulfgarW/pycupra (Apache 2.0): vedi RINGRAZIAMENTI.md. Il codice è scritto
da capo, con la libreria standard.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
import io
import json
import re
from typing import Any
import zipfile

from ...vettura import StatoRicarica, StatoVettura, Vettura

#: Quanto indietro si va a cercare un campo che il file più nuovo non porta.
TENUTA = timedelta(hours=24)
#: Un file del portale pesa pochi kB: oltre questo non è un file suo.
PESO_MASSIMO = 8 * 1024 * 1024

# --- le chiavi -------------------------------------------------------------------

K_BATTERIA = "ae0294b4-1286-3e98-a818-1485b8d88430"
K_AUTONOMIA_ELETTRICA = "0ca40e18-0564-3eda-bcc0-7aee9ef44f04"
K_AUTONOMIA_TOTALE = "153e8c40-4c6c-3c17-a11b-0ecc35d55b81"
K_AUTONOMIA_PRIMO_MOTORE = "55e0d40b-38ed-3cb5-9dcd-6193df6fc493"
K_AUTONOMIA_SECONDO_MOTORE = "3dedefab-8ded-3f5a-907f-d5e9970720bf"
#: L'unità delle distanze del file: ``KM`` o ``MILES``.
K_UNITA_DISTANZA = "aefcb497-c0eb-39d0-8a91-2b728fcb2b47"
#: I chilometri hanno più nomi, secondo il modello e la centralina che li manda.
K_CHILOMETRI = (
    "41c0805c-43e5-313e-9dfb-356cb8d20f7c",
    "30cc36fd-71ca-3c09-9296-e94ebd47bd2b",
    "75d65f00-5fa8-334a-826d-e73e91fe5c8d",
    "69d437d3-7baa-38bc-b842-f5baf99ddade",
    "0199b88a-3c9e-7f41-ac22-d009bf607e57",
)
#: Quelli che hanno l'unità a parte (gli altri sono già in km).
_CON_UNITA = {
    K_AUTONOMIA_ELETTRICA,
    K_AUTONOMIA_TOTALE,
    K_AUTONOMIA_PRIMO_MOTORE,
    K_AUTONOMIA_SECONDO_MOTORE,
    "30cc36fd-71ca-3c09-9296-e94ebd47bd2b",
    "75d65f00-5fa8-334a-826d-e73e91fe5c8d",
    "69d437d3-7baa-38bc-b842-f5baf99ddade",
}
K_SERBATOIO = (
    "1503760b-5570-3001-8ffc-1bb6f464948e",
    "3ba7c870-d2a7-3383-8a17-e4048a57a583",
    "c129d05d-de28-3490-a74a-27811b5e8e2e",
)
#: La temperatura fuori: in decimi di kelvin, in gradi, in kelvin.
K_FUORI_DECIMI_KELVIN = "6810b781-e54a-35e8-af98-fcdefb54bac6"
K_FUORI_GRADI = ("b871c390-5325-377d-a91f-ea09bc0eff92", "b6ea5ae8-53ff-386d-8415-1baa0602bbb6")
K_FUORI_KELVIN = "0199b88a-3c9f-7e8e-9943-76deb3fbbe2b"
K_BATTERIA_12V = "c5b624db-6a07-3957-9127-98cee0be6c98"
K_FRENO = "f8bbe94d-06e1-3311-bf8f-c0c99cc67d48"
K_LATITUDINE = "f49e8e53-8302-35cd-b5d7-01aa67a58008"
K_LONGITUDINE = "38b17340-4eae-3a41-b07b-811b3ba49f43"
K_CHIUSA = ("60bc0937-f5a7-3809-9535-9a7942e5dd94", "bd917b58-82bd-3c34-a006-747ca5aec03d")
K_SERRATURE = (
    "db6919e8-430a-35dc-a930-14d289be6985",
    "fc0dab76-59ca-31bd-8845-e4b39d485b71",
    "21e084ad-51bf-3461-a521-49a544720c91",
    "6e36232f-4c55-3688-9948-a3a6ae056db1",
)
K_PORTIERE = (
    "bc9bbc65-8461-30eb-88db-f94148552a20",
    "bf62dd10-b184-3425-a64c-c50b09420bc3",
    "0bb971a6-12ef-3382-9b99-5ed0a52f18e9",
    "60c81e02-4825-3aab-8da8-b8b07f251623",
)
K_BAGAGLIAIO = "dbb8f3b1-2bc9-3afc-a1d5-61f1eb04d1c4"
K_FINESTRINI = (
    "60a4f436-5534-32f4-b4cc-b5a88a9d4b91",
    "5fb120bb-ab59-38fc-8e03-9ae197c7a1ae",
    "5fcf7d27-6b76-3de0-9ce9-f207370cdaff",
    "3ef13c1d-7e08-3cf4-b501-a8bda80cff78",
    "cff28415-8084-34e0-ad91-db191e5ff3b6",
)
K_RICARICA = "9da735bb-c5d5-39f8-bf53-0fa2a367aa8f"
K_POTENZA_RICARICA = "978be4ed-2f7f-32c0-8644-18e7b0dde741"
K_TEMPO_RICARICA = "cf28f7d9-6201-30b8-82e5-a461968d30dc"
K_CAVO = ("c111830c-f959-30d2-859a-ea996190d864", "37d8c0c0-9677-3823-8b32-d0a5001cb0d0")
#: Il consumo medio «di lungo periodo» del computer di bordo, in decimi di kWh/100 km.
K_CONSUMO_MEDIO = "79f1709e-028d-3b3a-936e-bbef63b92969"

_LETTE = {
    K_BATTERIA,
    K_AUTONOMIA_ELETTRICA,
    K_AUTONOMIA_TOTALE,
    K_AUTONOMIA_PRIMO_MOTORE,
    K_AUTONOMIA_SECONDO_MOTORE,
    K_UNITA_DISTANZA,
    *K_CHILOMETRI,
    *K_SERBATOIO,
    K_FUORI_DECIMI_KELVIN,
    *K_FUORI_GRADI,
    K_FUORI_KELVIN,
    K_BATTERIA_12V,
    K_FRENO,
    K_LATITUDINE,
    K_LONGITUDINE,
    *K_CHIUSA,
    *K_SERRATURE,
    *K_PORTIERE,
    K_BAGAGLIAIO,
    *K_FINESTRINI,
    K_RICARICA,
    K_POTENZA_RICARICA,
    K_TEMPO_RICARICA,
    *K_CAVO,
    K_CONSUMO_MEDIO,
}

_IN_CARICA = {"charging", "charginghvbattery"}
_CARICA_FINITA = {"chargepurposereachedandnotconservationcharging", "chargepurposereachedandconservation"}
_CARICA_FERMA = {"off", "readyforcharging", "notreadyforcharging", "conservation", "discharging"}
_SI = {"true", "on", "yes", "locked", "connected"}
_NO = {"false", "off", "no", "unlocked", "disconnected"}

_ORA_NEL_NOME = re.compile(r"(?<!\d)(20\d{12})(?!\d)")
_MIGLIO = 1.609344


# --- un file consegnato ------------------------------------------------------------


@dataclass(frozen=True)
class Consegna:
    """Un file del portale, già aperto: quando è stato fatto e i suoi campi per chiave."""

    nome: str
    quando: datetime | None
    campi: dict[str, dict[str, Any]] = field(default_factory=dict)


def quando_da_nome(nome: str) -> datetime | None:
    """L'ora (UTC) che il portale scrive nel nome del file, prima o dopo il telaio."""
    trovata = _ORA_NEL_NOME.search(nome or "")
    if not trovata:
        return None
    try:
        return datetime.strptime(trovata.group(1), "%Y%m%d%H%M%S").replace(tzinfo=UTC)
    except ValueError:
        return None


def _ora(testo: Any) -> datetime | None:
    if not isinstance(testo, str) or not testo:
        return None
    try:
        quando = datetime.fromisoformat(testo)
    except ValueError:
        return None
    return quando if quando.tzinfo else quando.replace(tzinfo=UTC)


def _apri(contenuto: bytes) -> tuple[bytes, str]:
    """Il file dentro lo zip (il primo), o il contenuto com'è; e il nome di quello dentro."""
    if not contenuto.startswith(b"PK"):
        return contenuto, ""
    with zipfile.ZipFile(io.BytesIO(contenuto)) as pacco:
        for voce in pacco.infolist():
            if voce.is_dir():
                continue
            if voce.file_size > PESO_MASSIMO:
                raise ValueError("il file dentro lo zip è troppo grande")
            return pacco.read(voce), voce.filename
    return b"", ""


def consegna_da(nome: str, contenuto: bytes) -> Consegna | None:
    """Da quello che il portale fa scaricare a una ``Consegna``; ``None`` se non si legge o è vuoto."""
    if not contenuto or len(contenuto) > PESO_MASSIMO:
        return None
    try:
        testo, nome_dentro = _apri(contenuto)
        dati = json.loads(testo.decode("utf-8-sig")) if testo else None
    except (ValueError, OSError, zipfile.BadZipFile, UnicodeDecodeError):
        return None
    elenco = dati.get("Data", dati.get("data")) if isinstance(dati, dict) else None
    if not isinstance(elenco, list):
        return None
    campi: dict[str, dict[str, Any]] = {}
    ultima: datetime | None = None
    for voce in elenco:
        if not isinstance(voce, dict) or "value" not in voce:
            continue
        chiave = str(voce.get("key") or "").strip().lower()
        if not chiave:
            continue
        campi[chiave] = voce
        quando = _ora(voce.get("timestampUtc"))
        if quando and (ultima is None or quando > ultima):
            ultima = quando
    if not campi:
        return None
    return Consegna(nome=nome, quando=quando_da_nome(nome_dentro) or quando_da_nome(nome) or ultima, campi=campi)


def in_ordine(nomi: list[str]) -> list[str]:
    """I nomi dei file dal più nuovo al più vecchio, senza quelli che il portale chiama «errore».

    L'ora è nel nome; se il nome non la dice si tiene l'ordine del portale,
    che li elenca dal più vecchio.
    """
    buoni = [n for n in nomi if n and "_error" not in n.lower()]
    con_ora = [(quando_da_nome(n), i, n) for i, n in enumerate(buoni)]
    if all(q is None for q, _, _ in con_ora):
        return list(reversed(buoni))
    minima = datetime.min.replace(tzinfo=UTC)
    return [n for _, _, n in sorted(con_ora, key=lambda v: (v[0] or minima, v[1]), reverse=True)]


# --- i valori ----------------------------------------------------------------------


def _testo(voce: dict[str, Any] | None) -> str:
    if voce is None:
        return ""
    valore = voce.get("value")
    if isinstance(valore, bool):
        return "true" if valore else "false"
    return "" if valore is None else str(valore).strip()


def _numero(voce: dict[str, Any] | None) -> float | None:
    """Il numero di un campo; alcuni arrivano col nome dell'unità dopo uno spazio."""
    testo = _testo(voce)
    if not testo:
        return None
    try:
        numero = float(testo.split()[0].replace(",", "."))
    except ValueError:
        return None
    return numero if numero == numero and abs(numero) != float("inf") else None


def _bool(voce: dict[str, Any] | None) -> bool | None:
    testo = _testo(voce).lower()
    if testo in _SI or testo == "1":
        return True
    if testo in _NO or testo == "0":
        return False
    return None


def _chiusa_a_chiave(voce: dict[str, Any] | None) -> bool | None:
    """Una serratura: ``2`` è chiusa a chiave. ``0`` e ``1`` sono «non c'è» e «non si sa»."""
    testo = _testo(voce).lower()
    if not testo or testo in ("0", "1", "unsupported", "invalid"):
        return None
    if testo in ("true", "false"):
        return testo == "true"
    return testo in ("2", "locked")


def _aperto(voce: dict[str, Any] | None) -> bool | None:
    """Portiere, bagagliaio e finestrini: ``3`` è chiuso, ``2`` aperto.

    È il contrario delle serrature, dove ``2`` è «chiusa a chiave». ``0`` e
    ``1`` sono «non c'è» e «non si sa». Un numero che non è ``3`` vuol dire
    che chiuso non è: per un'auto è meglio dire «aperto» una volta di troppo
    che «chiuso» quando non lo è.
    """
    testo = _testo(voce).lower()
    if not testo or testo in ("0", "1", "unsupported", "invalid"):
        return None
    if testo in ("3", "closed"):
        return False
    if testo in ("2", "open") or testo.isdigit():
        return True
    return None


def _tutte(voci: list[bool | None]) -> bool | None:
    """Vero se tutte quelle che si conoscono lo sono, falso se una non lo è, ``None`` se non se ne sa nessuna."""
    note = [v for v in voci if v is not None]
    if not note:
        return None
    return all(note)


def _una(voci: list[bool | None]) -> bool | None:
    note = [v for v in voci if v is not None]
    if not note:
        return None
    return any(note)


class _Letture:
    """I campi delle ultime consegne: ``adesso`` guarda solo la più nuova, ``dura`` anche le precedenti."""

    def __init__(self, consegne: list[Consegna]) -> None:
        self._consegne = consegne
        nuova = consegne[0].quando if consegne else None
        self._valide = [
            c for c in consegne if nuova is None or c.quando is None or nuova - c.quando <= TENUTA or c is consegne[0]
        ]

    def adesso(self, chiave: str) -> dict[str, Any] | None:
        return self._consegne[0].campi.get(chiave) if self._consegne else None

    def dura(self, *chiavi: str) -> dict[str, Any] | None:
        for consegna in self._valide:
            for chiave in chiavi:
                voce = consegna.campi.get(chiave)
                if voce is not None and _testo(voce) != "":
                    return voce
        return None

    def km(self, chiave: str) -> float | None:
        """Una distanza, riportata in km se il file dice che è in miglia."""
        voce = self.dura(chiave)
        numero = _numero(voce)
        if numero is None or numero < 0 or numero >= 65535:
            return None
        if chiave in _CON_UNITA and _testo(self.dura(K_UNITA_DISTANZA)).upper().startswith("MILE"):
            numero *= _MIGLIO
        return round(numero, 1)


def interpreta(consegne: list[Consegna]) -> StatoVettura:
    """Dalle ultime consegne (la più nuova per prima) a quello che GdAAuto sa dell'auto."""
    s = StatoVettura()
    if not consegne:
        return s
    c = _Letture(consegne)
    s.letto = consegne[0].quando

    batteria = _numero(c.dura(K_BATTERIA))
    if batteria is not None and 0 <= batteria <= 100:
        s.batteria = batteria
    for chiave in K_SERBATOIO:
        livello = _numero(c.dura(chiave))
        if livello is not None and 0 <= livello <= 100:
            s.carburante_percento = livello
            break

    # Le autonomie: in un'elettrica il «primo motore» è quello elettrico, in
    # un'ibrida è quello a benzina e l'elettrico è il secondo.
    elettrica = c.km(K_AUTONOMIA_ELETTRICA)
    primo, secondo = c.km(K_AUTONOMIA_PRIMO_MOTORE), c.km(K_AUTONOMIA_SECONDO_MOTORE)
    if s.carburante_percento is not None:
        s.autonomia_carburante_km = primo
        s.autonomia_km = elettrica if elettrica is not None else secondo
    else:
        s.autonomia_km = elettrica if elettrica is not None else primo
    s.autonomia_totale_km = c.km(K_AUTONOMIA_TOTALE)

    for chiave in K_CHILOMETRI:
        km = c.km(chiave)
        if km:
            s.odometro_km = km
            break

    decimi = _numero(c.dura(K_FUORI_DECIMI_KELVIN))
    gradi = _numero(c.dura(*K_FUORI_GRADI))
    kelvin = _numero(c.dura(K_FUORI_KELVIN))
    if decimi is not None and decimi > 0:
        s.temperatura_esterna_c = round(decimi / 10 - 273.15, 1)
    elif gradi is not None:
        s.temperatura_esterna_c = round(gradi, 1)
    elif kelvin is not None and kelvin > 0:
        s.temperatura_esterna_c = round(kelvin - 273.15, 1)
    if s.temperatura_esterna_c is not None and not -60 <= s.temperatura_esterna_c <= 70:
        s.temperatura_esterna_c = None

    volt = _numero(c.dura(K_BATTERIA_12V))
    if volt is not None and 0 < volt < 30:
        s.batteria_servizio_v = round(volt, 2)
    s.freno_stazionamento = _bool(c.dura(K_FRENO))

    lat, lon = _numero(c.dura(K_LATITUDINE)), _numero(c.dura(K_LONGITUDINE))
    if lat is not None and lon is not None and (lat or lon):
        # Arrivano in milionesimi di grado, col segno.
        lat, lon = lat / 1_000_000, lon / 1_000_000
        if -90 <= lat <= 90 and -180 <= lon <= 180:
            s.latitudine, s.longitudine = round(lat, 6), round(lon, 6)
            s.posizione_con_segno = True

    s.chiusa = _bool(c.dura(*K_CHIUSA))
    if s.chiusa is None:
        s.chiusa = _tutte([_chiusa_a_chiave(c.dura(k)) for k in K_SERRATURE])
    s.portiere_aperte = _una([_aperto(c.dura(k)) for k in K_PORTIERE])
    s.bagagliaio_aperto = _aperto(c.dura(K_BAGAGLIAIO))
    s.finestrini_aperti = _una([_aperto(c.dura(k)) for k in K_FINESTRINI])

    # La ricarica cambia in fretta: vale solo quella del file più nuovo.
    ricarica = _testo(c.adesso(K_RICARICA)).lower()
    if ricarica in _IN_CARICA:
        s.stato_ricarica = StatoRicarica.IN_CARICA
    elif ricarica in _CARICA_FINITA:
        s.stato_ricarica = StatoRicarica.COMPLETATA
    elif ricarica in _CARICA_FERMA:
        s.stato_ricarica = StatoRicarica.NON_IN_CARICA
    elif ricarica == "error":
        s.stato_ricarica = StatoRicarica.ERRORE
    for chiave in K_CAVO:
        cavo = _bool(c.adesso(chiave))
        if cavo is not None:
            s.cavo_collegato = cavo
            break
    if s.stato_ricarica == StatoRicarica.IN_CARICA:
        potenza = _numero(c.adesso(K_POTENZA_RICARICA))
        if potenza is not None and 0 <= potenza < 5000:
            s.potenza_ricarica_diretta_kw = round(potenza / 10, 1)
        minuti = _numero(c.adesso(K_TEMPO_RICARICA))
        if minuti is not None and 0 <= minuti < 65535:
            s.tempo_ricarica_min = int(minuti)
        if s.cavo_collegato is None:
            s.cavo_collegato = True

    consumo = _numero(c.dura(K_CONSUMO_MEDIO))
    if consumo is not None and 0 < consumo < 1000:
        s.consumo_medio_kwh_100km = round(consumo / 10, 1)

    # Per la diagnostica: quanti campi, e i nomi (non i valori) di quelli che GdAAuto non legge ancora.
    nuova = consegne[0]
    altri = sorted(
        {str(v.get("dataFieldName") or k) for k, v in nuova.campi.items() if k not in _LETTE and "^" not in k}
    )
    s.grezzo = {"portale": {"campi": len(nuova.campi), "altri": altri[:200]}}
    return s


# --- l'anagrafica -------------------------------------------------------------------


def si_puo_leggere(voce: dict[str, Any]) -> bool:
    """Il portale dà i dati solo a chi è l'utente principale di un'auto registrata fino in fondo."""
    ruolo = str(voce.get("role") or "").upper()
    registrata = str(voce.get("enrollmentStatus") or "").upper()
    return ruolo in ("", "PRIMARY_USER") and registrata in ("", "COMPLETED")


def vettura_da(voce: Any, marchio: str) -> Vettura | None:
    """Un'auto dell'elenco del portale. Il modello è nel nome («CUPRA Born» → «Born»)."""
    if not isinstance(voce, dict):
        return None
    vin = str(voce.get("vin") or "").strip().upper()
    if not vin:
        return None
    nome = str(voce.get("nickName") or voce.get("nickname") or "").strip()
    modello = str(voce.get("modelName") or voce.get("model") or "").strip()
    if not modello:
        parole = nome.split(None, 1)
        modello = parole[1] if len(parole) > 1 and parole[0].lower() in ("cupra", "seat") else nome
    return Vettura(
        vin=vin,
        marca=marchio,
        modello=modello or marchio.upper(),
        nome=nome,
        extra={"portale": True},
    )
