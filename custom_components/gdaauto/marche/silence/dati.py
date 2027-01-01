"""Dalle risposte del cloud Silence allo stato di GdAAuto.

Il cloud risponde con una lista: una voce per scooter, con dentro sia
l'anagrafica (``frameNo``, ``name``, ``model``, ``color``) sia lo stato:
``batterySoc``, ``range``, ``odometer``, ``charging``, ``velocity``,
``alarmActivated``, ``lastLocation`` (``latitude``, ``longitude``, ``time``)
e ``lastReportTime``.

``status`` dice cosa sta facendo: 0 fermo, 2 City, 3 Eco, 4 Sport, 6 in
carica. La temperatura della batteria vale solo a scooter acceso: da fermo
il cloud ripete l'ultima, che non dice più niente.
"""

from __future__ import annotations

from datetime import UTC, datetime
import math
from typing import Any

from ...vettura import MEZZO_MOTO, StatoRicarica, StatoVettura, Vettura

ID = "silence"

#: Gli ``status`` con lo scooter acceso: City, Eco, Sport.
_IN_MARCIA = (2, 3, 4)
_IN_CARICA = 6


def _numero(v: Any) -> float | None:
    if v is None or isinstance(v, bool):
        return None
    try:
        n = float(str(v).strip())
    except (TypeError, ValueError):
        return None
    return n if math.isfinite(n) else None


def _si(v: Any) -> bool | None:
    if isinstance(v, bool):
        return v
    if isinstance(v, str) and v.strip().lower() in ("true", "false"):
        return v.strip().lower() == "true"
    n = _numero(v)
    return None if n is None else n > 0


def telaio_di(voce: Any) -> str:
    if not isinstance(voce, dict):
        return ""
    return str(voce.get("frameNo") or voce.get("id") or voce.get("imei") or "").strip()


def vettura_da(voce: Any) -> Vettura | None:
    """Una voce di ``me/scooters`` → l'anagrafica di GdAAuto."""
    telaio = telaio_di(voce)
    if not telaio:
        return None
    modello = str(voce.get("model") or "").strip()
    return Vettura(
        vin=telaio,
        marca=ID,
        modello=modello,
        nome=str(voce.get("name") or "").strip() or modello or "Silence",
        colore=str(voce.get("color") or "").strip(),
        mezzo=MEZZO_MOTO,
    )


def _ora(v: Any) -> datetime | None:
    """ISO 8601, o i secondi (o i millisecondi) dal 1970."""
    if v in (None, ""):
        return None
    n = _numero(v)
    try:
        if n is not None:
            return datetime.fromtimestamp(n / 1000 if n > 100_000_000_000 else n, tz=UTC)
        quando = datetime.fromisoformat(str(v).strip())
    except (OverflowError, OSError, ValueError):
        return None
    return quando if quando.tzinfo else quando.replace(tzinfo=UTC)


def interpreta(voce: Any) -> StatoVettura:
    """La voce dello scooter → il suo stato."""
    voce = voce if isinstance(voce, dict) else {}
    stato = StatoVettura(grezzo=voce)

    carica = _numero(voce.get("batterySoc"))
    if carica is not None and 0 <= carica <= 100:
        stato.batteria = carica
    autonomia = _numero(voce.get("range"))
    if autonomia is not None and autonomia >= 0:
        stato.autonomia_km = autonomia
    km = _numero(voce.get("odometer"))
    if km is not None and km > 0:
        stato.odometro_km = km
    velocita = _numero(voce.get("velocity"))
    if velocita is not None and velocita >= 0:
        stato.velocita_kmh = velocita
    stato.antifurto = _si(voce.get("alarmActivated"))

    modo = _numero(voce.get("status"))
    in_carica = _si(voce.get("charging"))
    if modo == _IN_CARICA:
        in_carica = True
    if in_carica is not None:
        stato.stato_ricarica = StatoRicarica.IN_CARICA if in_carica else StatoRicarica.NON_IN_CARICA
        stato.cavo_collegato = True if in_carica else None
    if modo is not None:
        stato.quadro_acceso = modo in _IN_MARCIA
        if modo in _IN_MARCIA:
            stato.temperatura_batteria_c = _numero(voce.get("batteryTemperature"))

    posizione = voce.get("lastLocation")
    if isinstance(posizione, dict):
        lat, lon = _numero(posizione.get("latitude")), _numero(posizione.get("longitude"))
        if lat is not None and lon is not None and (lat or lon) and abs(lat) <= 90 and abs(lon) <= 180:
            stato.latitudine, stato.longitudine = lat, lon
            stato.posizione_con_segno = True
    stato.letto = _ora(voce.get("lastReportTime")) or _ora((posizione or {}).get("time") if posizione else None)
    return stato


__all__ = ["ID", "interpreta", "telaio_di", "vettura_da"]
