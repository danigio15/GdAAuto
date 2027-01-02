"""I dati che solo qualche marca dà: cofano, tagliando, l'ultimo viaggio…

Stanno in ``StatoVettura.altri``, chiave dell'entità → valore. Un'entità nasce
solo quando la sua auto manda quel dato, come tutte le altre: una marca che
non li dice non vede niente di nuovo.
"""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.binary_sensor import BinarySensorDeviceClass
from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.const import (
    DEGREE,
    PERCENTAGE,
    UnitOfEnergy,
    UnitOfLength,
    UnitOfSpeed,
    UnitOfTemperature,
    UnitOfTime,
)

KWH_100KM = "kWh/100 km"
L_100KM = "L/100 km"
MILLIOHM = "mΩ"

#: Tutto quello che la marca manda e GdAAuto non ha un'entità per dirlo: nome → valore.
TUTTI = "altri_dati"


@dataclass(frozen=True)
class Altro:
    chiave: str
    unita: str | None = None
    classe: SensorDeviceClass | None = None
    #: un numero che si può mettere in un grafico
    misura: bool = True
    cifre: int | None = None


def _viaggio(prefisso: str) -> tuple[Altro, ...]:
    """Le cinque cifre di un viaggio: quanta strada, quanto tempo, a che velocità, con che consumi."""
    return (
        Altro(f"{prefisso}_distanza", UnitOfLength.KILOMETERS, SensorDeviceClass.DISTANCE, cifre=0),
        Altro(f"{prefisso}_durata", UnitOfTime.MINUTES, SensorDeviceClass.DURATION, cifre=0),
        Altro(f"{prefisso}_velocita_media", UnitOfSpeed.KILOMETERS_PER_HOUR, SensorDeviceClass.SPEED, cifre=0),
        Altro(f"{prefisso}_consumo", KWH_100KM, cifre=1),
        Altro(f"{prefisso}_consumo_carburante", L_100KM, cifre=1),
    )


NUMERI: tuple[Altro, ...] = (
    Altro("altitudine", UnitOfLength.METERS, cifre=0),
    Altro("direzione", DEGREE, cifre=0),
    Altro("olio", PERCENTAGE, cifre=0),
    Altro("tagliando_distanza", UnitOfLength.KILOMETERS, SensorDeviceClass.DISTANCE, cifre=0),
    Altro("tagliando_giorni", UnitOfTime.DAYS, SensorDeviceClass.DURATION, cifre=0),
    Altro("cambio_olio_distanza", UnitOfLength.KILOMETERS, SensorDeviceClass.DISTANCE, cifre=0),
    Altro("cambio_olio_giorni", UnitOfTime.DAYS, SensorDeviceClass.DURATION, cifre=0),
    Altro("autonomia_adblue", UnitOfLength.KILOMETERS, SensorDeviceClass.DISTANCE, cifre=0),
    Altro("consumo_medio_carburante", L_100KM, cifre=1),
    Altro("velocita_media", UnitOfSpeed.KILOMETERS_PER_HOUR, SensorDeviceClass.SPEED, cifre=0),
    Altro("lungo_periodo_distanza", UnitOfLength.KILOMETERS, SensorDeviceClass.DISTANCE, cifre=0),
    Altro("lungo_periodo_durata", UnitOfTime.MINUTES, SensorDeviceClass.DURATION, cifre=0),
    *_viaggio("ultimo_viaggio"),
    *_viaggio("rifornimento"),
    Altro("temperatura_batteria_minima", UnitOfTemperature.CELSIUS, SensorDeviceClass.TEMPERATURE, cifre=1),
    Altro("temperatura_batteria_massima", UnitOfTemperature.CELSIUS, SensorDeviceClass.TEMPERATURE, cifre=1),
    Altro("batteria_servizio_carica", PERCENTAGE, SensorDeviceClass.BATTERY, cifre=0),
    Altro("umidita_esterna", PERCENTAGE, SensorDeviceClass.HUMIDITY, cifre=0),
    Altro("carica_obiettivo", PERCENTAGE, cifre=0),
    Altro("energia_caricata", UnitOfEnergy.KILO_WATT_HOUR, cifre=1),
    Altro("velocita_ricarica", UnitOfSpeed.KILOMETERS_PER_HOUR, cifre=0),
    Altro("modo_ricarica", misura=False),
    # Ricavati da GdAAuto, per chi manda volt e ampere del pacco: vedi ``salute_batteria``.
    # Questi nascono subito, «sconosciuti» finché le ricariche non bastano: vedi ``Auto.in_arrivo``.
    Altro("capacita_stimata", UnitOfEnergy.KILO_WATT_HOUR, SensorDeviceClass.ENERGY_STORAGE, cifre=1),
    Altro("salute_batteria", PERCENTAGE, cifre=1),
    Altro("resistenza_batteria", MILLIOHM, cifre=0),
)

#: chiave → classe, per i sì e no
SI_NO: tuple[tuple[str, BinarySensorDeviceClass], ...] = (
    ("cofano", BinarySensorDeviceClass.OPENING),
    ("tetto", BinarySensorDeviceClass.WINDOW),
    ("luci_posizione", BinarySensorDeviceClass.LIGHT),
)
