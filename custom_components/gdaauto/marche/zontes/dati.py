"""Dalle risposte del cloud Zontes allo stato di GdAAuto.

Il cloud risponde con una busta ``{"code": 200, "msg": …, "data": …}``. Lo
stato della moto sta in ``getHomeData``: ``data.myCarData`` con i numeri del
cruscotto e ``data.carLocation`` con la posizione.

Le misure non sono tutte in unità piane, e chi ha studiato l'app le ha
tarate contro moto vere:

- ``voltage`` è in decimi di volt (``132`` → 13,2 V): la batteria a 12 V;
- ``pressureFront`` e ``pressureRear`` valgono metà dei kPa (``90`` → 180 kPa);
- ``speed`` a moto spenta è un numero finto da un milione in su;
- ``oil`` è il serbatoio in percento, ``range`` l'autonomia in km,
  ``odomileages`` i chilometri totali;
- la posizione è nel sistema cinese GCJ-02: dentro la Cina va riportata a
  WGS-84, fuori coincide già.

I nomi dei campi cambiano maiuscole da una versione del cloud all'altra
(``pkecode``, ``pKECode``, ``PKECode``): si leggono tutte.

``lock`` non si legge: le due fonti che lo descrivono dicono l'una il
contrario dell'altra (per una 0 è «chiusa», per l'altra «aperta»), e una
serratura detta al contrario è peggio di una serratura non detta.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone
import math
from typing import Any

from ...vettura import MEZZO_MOTO, StatoVettura, Vettura

ID = "zontes"

#: Sopra questa velocità il numero è il segnaposto del cloud, non una moto.
_VELOCITA_MASSIMA = 400
#: Il cloud scrive l'ora senza fuso: è quella dei suoi server, a Pechino.
_PECHINO = timezone(timedelta(hours=8))
_FORME_ORA = ("%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S")

# GCJ-02: l'ellissoide di Krasovskij, come lo usa la cartografia cinese.
_A = 6378245.0
_EE = 0.00669342162296594323


def primo(voce: Any, *nomi: str) -> Any:
    """Il primo dei nomi che c'è e non è vuoto: il cloud cambia le maiuscole."""
    if not isinstance(voce, dict):
        return None
    for nome in nomi:
        valore = voce.get(nome)
        if valore not in (None, ""):
            return valore
    return None


def _numero(v: Any) -> float | None:
    if v is None or isinstance(v, bool):
        return None
    try:
        n = float(str(v).strip())
    except (TypeError, ValueError):
        return None
    return n if math.isfinite(n) else None


def _positivo(v: Any) -> float | None:
    """Uno zero, qui, è «il sensore non c'è», non una misura."""
    n = _numero(v)
    return n if n is not None and n > 0 else None


def pke_di(voce: Any) -> str:
    """Il codice del modulo della moto: è con quello che il cloud la chiama."""
    return str(primo(voce, "pkecode", "pKECode", "PKECode", "pkeCode") or "").strip()


def vettura_da(voce: Any) -> Vettura | None:
    """Una voce di ``getMyMotorList`` → l'anagrafica di GdAAuto."""
    pke = pke_di(voce)
    if not pke:
        return None
    modello = str(primo(voce, "itemName", "ItemName", "motorTypeName") or "").strip()
    telaio = str(primo(voce, "cheJia", "CheJia", "chejia") or "").strip()
    anno = _numero(primo(voce, "iyear", "IYear"))
    return Vettura(
        vin=telaio or pke,
        marca=ID,
        modello=modello,
        nome=modello or "Zontes",
        anno=int(anno) if anno and 1990 <= anno <= 2100 else None,
        targa=str(primo(voce, "liencePlate", "plateNumber") or "").strip(),
        mezzo=MEZZO_MOTO,
        extra={"pke": pke},
    )


def _fuori_dalla_cina(lat: float, lon: float) -> bool:
    return not (72.004 <= lon <= 137.8347 and 0.8293 <= lat <= 55.8271)


def _scarto_lat(x: float, y: float) -> float:
    r = -100.0 + 2.0 * x + 3.0 * y + 0.2 * y * y + 0.1 * x * y + 0.2 * math.sqrt(abs(x))
    r += (20.0 * math.sin(6.0 * x * math.pi) + 20.0 * math.sin(2.0 * x * math.pi)) * 2.0 / 3.0
    r += (20.0 * math.sin(y * math.pi) + 40.0 * math.sin(y / 3.0 * math.pi)) * 2.0 / 3.0
    r += (160.0 * math.sin(y / 12.0 * math.pi) + 320.0 * math.sin(y * math.pi / 30.0)) * 2.0 / 3.0
    return r


def _scarto_lon(x: float, y: float) -> float:
    r = 300.0 + x + 2.0 * y + 0.1 * x * x + 0.1 * x * y + 0.1 * math.sqrt(abs(x))
    r += (20.0 * math.sin(6.0 * x * math.pi) + 20.0 * math.sin(2.0 * x * math.pi)) * 2.0 / 3.0
    r += (20.0 * math.sin(x * math.pi) + 40.0 * math.sin(x / 3.0 * math.pi)) * 2.0 / 3.0
    r += (150.0 * math.sin(x / 12.0 * math.pi) + 300.0 * math.sin(x / 30.0 * math.pi)) * 2.0 / 3.0
    return r


def gcj02_a_wgs84(lat: float, lon: float) -> tuple[float, float]:
    """La posizione cinese riportata a quella di tutti. Fuori dalla Cina
    GCJ-02 non sposta niente, e non si tocca."""
    if _fuori_dalla_cina(lat, lon):
        return lat, lon
    d_lat = _scarto_lat(lon - 105.0, lat - 35.0)
    d_lon = _scarto_lon(lon - 105.0, lat - 35.0)
    rad = lat / 180.0 * math.pi
    magia = 1 - _EE * math.sin(rad) ** 2
    radice = math.sqrt(magia)
    d_lat = (d_lat * 180.0) / ((_A * (1 - _EE)) / (magia * radice) * math.pi)
    d_lon = (d_lon * 180.0) / (_A / radice * math.cos(rad) * math.pi)
    return lat - d_lat, lon - d_lon


def _ora(testo: Any) -> datetime | None:
    if not testo:
        return None
    for forma in _FORME_ORA:
        try:
            quando = datetime.strptime(str(testo).strip(), forma).replace(tzinfo=_PECHINO).astimezone(UTC)
        except ValueError:
            continue
        # Un'ora nel futuro vuol dire che il fuso non era quello: meglio niente.
        return quando if quando <= datetime.now(UTC) + timedelta(minutes=5) else None
    return None


def interpreta(dati: Any) -> StatoVettura:
    """Il ``data`` di ``getHomeData`` → lo stato della moto."""
    dati = dati if isinstance(dati, dict) else {}
    cruscotto = dati.get("myCarData")
    cruscotto = cruscotto if isinstance(cruscotto, dict) else {}

    stato = StatoVettura(grezzo=dati)

    serbatoio = _numero(primo(cruscotto, "oil", "Oil", "oilPercent"))
    if serbatoio is not None and 0 <= serbatoio <= 100:
        stato.carburante_percento = serbatoio
    autonomia = _numero(primo(cruscotto, "range", "Range"))
    if autonomia is not None and autonomia >= 0:
        stato.autonomia_carburante_km = autonomia
    stato.odometro_km = _positivo(primo(cruscotto, "odomileages", "oDOMileages", "ODOMileages", "totalMileage"))

    if (decimi := _positivo(primo(cruscotto, "voltage", "Voltage"))) is not None:
        stato.batteria_servizio_v = round(decimi / 10, 1)

    velocita = _numero(primo(cruscotto, "speed", "Speed"))
    if velocita is not None and 0 <= velocita <= _VELOCITA_MASSIMA:
        stato.velocita_kmh = velocita

    gomme = {
        "anteriore_sinistro": _positivo(primo(cruscotto, "pressureFront", "pressurefront")),
        "posteriore_sinistro": _positivo(primo(cruscotto, "pressureRear", "pressurerear")),
    }
    stato.pneumatici_kpa = {ruota: mezzi * 2 for ruota, mezzi in gomme.items() if mezzi is not None}

    posizione = dati.get("carLocation")
    posizione = posizione if isinstance(posizione, dict) else cruscotto
    lat, lon = _numero(posizione.get("latitude")), _numero(posizione.get("longitude"))
    if lat is not None and lon is not None and (lat or lon) and abs(lat) <= 90 and abs(lon) <= 180:
        stato.latitudine, stato.longitudine = gcj02_a_wgs84(lat, lon)
        stato.posizione_con_segno = True

    stato.letto = _ora(primo(cruscotto, "changeTime", "ChangeTime"))
    return stato


__all__ = ["ID", "gcj02_a_wgs84", "interpreta", "pke_di", "primo", "vettura_da"]
