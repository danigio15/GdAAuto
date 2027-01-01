"""Le risposte del cloud delle Zero. I valori sono inventati."""

from __future__ import annotations

UNITA = "123456"
TELAIO = "538ZZZZ00ZZZ00001"

#: ``get_units``.
UNITA_ELENCO = [{"unitnumber": UNITA, "name": TELAIO, "unitmodel": "6"}]

#: ``get_last_transmit``: in carica, col cavo.
IN_CARICA = [
    {
        "unitnumber": UNITA,
        "name": TELAIO,
        "mileage": "4382.46",
        "latitude": 41.9,
        "longitude": 12.5,
        "gps_valid": "1",
        "velocity": "0",
        "ignition": "0",
        "main_voltage": 13.08,
        "lock": "0",
        "datetime_utc": "20261030162309",
        "datetime_actual": "20261030162311",
        "soc": 91,
        "charging": 1,
        "chargecomplete": 0,
        "pluggedin": 1,
        "chargingtimeleft": 35,
        "tipover": 0,
    }
]

#: Carica finita, cavo ancora dentro, senza posizione.
PIENA = [
    {
        "unitnumber": UNITA,
        "mileage": "4382.46",
        "latitude": 0,
        "longitude": 0,
        "ignition": "1",
        "velocity": "42",
        "main_voltage": "12.6",
        "datetime_utc": "",
        "soc": 100,
        "charging": 0,
        "chargecomplete": 1,
        "pluggedin": 1,
        "chargingtimeleft": 0,
    }
]
