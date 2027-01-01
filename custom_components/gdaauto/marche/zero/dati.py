"""Dalle risposte del cloud delle Zero allo stato di GdAAuto.

Il cloud risponde con liste piane, e quasi tutti i numeri arrivano come
testo (``"mileage": "4382.46"``, ``"ignition": "0"``):

- ``get_units``: le moto dell'account, ``unitnumber`` (il numero del modulo)
  e ``name`` (il numero di telaio);
- ``get_last_transmit``: l'ultima trasmissione della moto. ``soc`` la carica,
  ``mileage`` i chilometri, ``charging``, ``pluggedin``, ``chargecomplete``,
  ``chargingtimeleft`` (minuti), ``main_voltage`` (la batteria a 12 V),
  ``ignition``, ``velocity``, ``latitude``/``longitude`` e l'ora
  ``datetime_utc`` scritta ``AAAAMMGGhhmmss``.

L'autonomia il cloud non la dice: resta vuota.
"""

from __future__ import annotations

from datetime import UTC, datetime
import math
from typing import Any

from ...vettura import MEZZO_MOTO, StatoRicarica, StatoVettura, Vettura

ID = "zero"


def _numero(v: Any) -> float | None:
    if v is None or isinstance(v, bool):
        return None
    try:
        n = float(str(v).strip())
    except (TypeError, ValueError):
        return None
    return n if math.isfinite(n) else None


def _acceso(v: Any) -> bool | None:
    n = _numero(v)
    return None if n is None else n > 0


def vettura_da(voce: Any, sola: bool = True) -> Vettura | None:
    """Una voce di ``get_units`` → l'anagrafica di GdAAuto."""
    if not isinstance(voce, dict):
        return None
    unita = str(voce.get("unitnumber") or "").strip()
    if not unita:
        return None
    telaio = str(voce.get("name") or "").strip()
    return Vettura(
        vin=telaio or unita,
        marca=ID,
        modello="",
        # Il cloud non sa il modello: con una moto sola basta «Zero».
        nome="Zero" if sola else f"Zero {unita}",
        mezzo=MEZZO_MOTO,
        extra={"unita": unita},
    )


def _ora(testo: Any) -> datetime | None:
    try:
        return datetime.strptime(str(testo).strip(), "%Y%m%d%H%M%S").replace(tzinfo=UTC)
    except (TypeError, ValueError):
        return None


def interpreta(voce: Any) -> StatoVettura:
    """L'ultima trasmissione della moto → il suo stato."""
    voce = voce if isinstance(voce, dict) else {}
    stato = StatoVettura(grezzo=voce)

    carica = _numero(voce.get("soc"))
    if carica is not None and 0 <= carica <= 100:
        stato.batteria = carica
    km = _numero(voce.get("mileage"))
    if km is not None and km > 0:
        stato.odometro_km = round(km, 1)
    velocita = _numero(voce.get("velocity"))
    if velocita is not None and velocita >= 0:
        stato.velocita_kmh = velocita
    stato.quadro_acceso = _acceso(voce.get("ignition"))
    volt = _numero(voce.get("main_voltage"))
    if volt is not None and volt > 0:
        stato.batteria_servizio_v = round(volt, 2)

    in_carica, piena = _acceso(voce.get("charging")), _acceso(voce.get("chargecomplete"))
    if in_carica is not None or piena is not None:
        if in_carica:
            stato.stato_ricarica = StatoRicarica.IN_CARICA
        elif piena:
            stato.stato_ricarica = StatoRicarica.COMPLETATA
        else:
            stato.stato_ricarica = StatoRicarica.NON_IN_CARICA
    stato.cavo_collegato = _acceso(voce.get("pluggedin"))
    minuti = _numero(voce.get("chargingtimeleft"))
    if in_carica and minuti is not None and minuti > 0:
        stato.tempo_ricarica_min = round(minuti)

    lat, lon = _numero(voce.get("latitude")), _numero(voce.get("longitude"))
    if lat is not None and lon is not None and (lat or lon) and abs(lat) <= 90 and abs(lon) <= 180:
        stato.latitudine, stato.longitudine = lat, lon
        stato.posizione_con_segno = True
    stato.letto = _ora(voce.get("datetime_utc"))
    return stato


__all__ = ["ID", "interpreta", "vettura_da"]
