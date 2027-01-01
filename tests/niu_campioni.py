"""Le risposte del cloud NIU, nella forma dell'app. I valori sono inventati."""

from __future__ import annotations

SERIALE = "N1SCOOTER0000001"
SERIALE_DUE = "N1SCOOTER0000002"

#: ``data.items`` di ``/v5/scooter/list``.
ELENCO = [
    {"sn_id": SERIALE, "scooter_name": "Saetta", "sku_name": "NQi GTS"},
    {"sn_id": "n1scooter0000002", "scooter_name": "", "sku_name": "MQi+"},
]

#: ``data`` di ``index_info``: fermo, due batterie.
FERMO = {
    "isCharging": 0,
    "lockStatus": 0,
    "isAccOn": 0,
    "isConnected": True,
    "nowSpeed": 0,
    "estimatedMileage": 58,
    "centreCtrlBattery": 100,
    "leftTime": "0.0",
    "infoTimestamp": 1792320000000,
    "gpsTimestamp": 1792319990000,
    "postion": {"lat": 41.9, "lng": 12.5},
    "batteries": {
        "compartmentA": {"bmsId": "BMS-A", "isConnected": True, "batteryCharging": 81, "gradeBattery": "97.5"},
        "compartmentB": {"bmsId": "BMS-B", "isConnected": True, "batteryCharging": 78, "gradeBattery": "97.1"},
    },
}

#: In carica, una batteria sola, mancano due ore e mezza.
IN_CARICA = {
    "isCharging": 1,
    "isAccOn": 0,
    "nowSpeed": 0,
    "estimatedMileage": 21,
    "leftTime": "2.5",
    "infoTimestamp": 1792323600000,
    "postion": {"lat": 0, "lng": 0},
    "batteries": {"compartmentA": {"batteryCharging": 34}},
}

#: ``data`` di ``battery_info``.
BATTERIE = {
    "batteries": {
        "compartmentA": {"batteryCharging": 81, "temperature": 19, "chargedTimes": "112"},
        "compartmentB": {"batteryCharging": 78, "temperature": 22, "chargedTimes": "110"},
    },
    "isCharging": 0,
}

#: ``data`` di ``overallTally``.
CONTEGGIO = {"bindDaysCount": 412, "totalMileage": 6240.5}
