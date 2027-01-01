"""Dalle risposte del cloud NIU allo stato di GdAAuto.

Tre risposte per ogni scooter, tutte dentro ``{"status": 0, "data": …}``:

- ``index_info``: quello che l'app mostra in prima pagina. La carica di ogni
  batteria (``batteries.compartmentA`` e, su chi ne ha due, ``compartmentB``),
  l'autonomia (``estimatedMileage``), la velocità, se è in carica e quanto
  manca (``leftTime``, in ore), il quadro (``isAccOn``), la posizione
  (``postion``: il cloud lo scrive proprio così) e l'ora (``infoTimestamp``,
  in millisecondi);
- ``battery_info``: la temperatura delle batterie;
- ``overallTally``: i chilometri totali.

``lockStatus`` non si legge: nessuna delle fonti dice quale dei due numeri
sia «chiuso».
"""

from __future__ import annotations

from datetime import UTC, datetime
import math
from typing import Any

from ...vettura import MEZZO_MOTO, StatoRicarica, StatoVettura, Vettura

ID = "niu"


def _numero(v: Any) -> float | None:
    if v is None or isinstance(v, bool):
        return None
    try:
        n = float(str(v).strip())
    except (TypeError, ValueError):
        return None
    return n if math.isfinite(n) else None


def _acceso(v: Any) -> bool | None:
    """NIU dice sì e no un po' con i numeri e un po' con ``true``/``false``."""
    if isinstance(v, bool):
        return v
    n = _numero(v)
    return None if n is None else n > 0


def _vani(dati: dict[str, Any]) -> list[dict[str, Any]]:
    """Le batterie montate: una o due, secondo lo scooter."""
    batterie = dati.get("batteries")
    if not isinstance(batterie, dict):
        return []
    return [v for nome in ("compartmentA", "compartmentB") if isinstance(v := batterie.get(nome), dict)]


def vettura_da(voce: Any) -> Vettura | None:
    """Una voce di ``/v5/scooter/list`` → l'anagrafica di GdAAuto."""
    if not isinstance(voce, dict) or not voce.get("sn_id"):
        return None
    modello = str(voce.get("sku_name") or voce.get("scooter_type") or voce.get("product_type") or "").strip()
    nome = str(voce.get("scooter_name") or "").strip()
    return Vettura(
        vin=str(voce["sn_id"]).strip().upper(),
        marca=ID,
        modello=modello,
        nome=nome or modello or "NIU",
        mezzo=MEZZO_MOTO,
    )


def _ora(millisecondi: Any) -> datetime | None:
    n = _numero(millisecondi)
    if n is None or n <= 0:
        return None
    try:
        return datetime.fromtimestamp(n / 1000, tz=UTC)
    except (OverflowError, OSError, ValueError):
        return None


def interpreta(
    indice: Any, batterie: Any = None, conteggio: Any = None, grezzo: dict[str, Any] | None = None
) -> StatoVettura:
    """Le tre risposte (la seconda e la terza possono mancare) → lo stato dello scooter."""
    indice = indice if isinstance(indice, dict) else {}
    stato = StatoVettura(grezzo=grezzo if grezzo is not None else {"index_info": indice})

    cariche = [c for vano in _vani(indice) if (c := _numero(vano.get("batteryCharging"))) is not None]
    if cariche:
        # Con due batterie lo scooter le scarica insieme: la carica è la media.
        stato.batteria = round(sum(cariche) / len(cariche), 1)
    autonomia = _numero(indice.get("estimatedMileage"))
    if autonomia is not None and autonomia >= 0:
        stato.autonomia_km = autonomia
    velocita = _numero(indice.get("nowSpeed"))
    if velocita is not None and velocita >= 0:
        stato.velocita_kmh = velocita
    stato.quadro_acceso = _acceso(indice.get("isAccOn"))

    in_carica = _acceso(indice.get("isCharging"))
    if in_carica is not None:
        stato.stato_ricarica = StatoRicarica.IN_CARICA if in_carica else StatoRicarica.NON_IN_CARICA
        stato.cavo_collegato = True if in_carica else None
    ore = _numero(indice.get("leftTime"))
    if in_carica and ore is not None and ore > 0:
        stato.tempo_ricarica_min = round(ore * 60)

    posizione = indice.get("postion") or indice.get("position")
    if isinstance(posizione, dict):
        lat, lon = _numero(posizione.get("lat")), _numero(posizione.get("lng"))
        if lat is not None and lon is not None and (lat or lon) and abs(lat) <= 90 and abs(lon) <= 180:
            stato.latitudine, stato.longitudine = lat, lon
            stato.posizione_con_segno = True
    stato.letto = _ora(indice.get("infoTimestamp")) or _ora(indice.get("gpsTimestamp"))

    if isinstance(batterie, dict):
        gradi = [t for vano in _vani(batterie) if (t := _numero(vano.get("temperature"))) is not None]
        if gradi:
            stato.temperatura_batteria_c = max(gradi)
    if isinstance(conteggio, dict):
        km = _numero(conteggio.get("totalMileage"))
        if km is not None and km > 0:
            stato.odometro_km = km
    return stato


__all__ = ["ID", "interpreta", "vettura_da"]
