"""Le risposte del cloud Zontes, nella forma descritta da chi ha studiato l'app.

I valori sono inventati: nessuno viene da una moto vera.
"""

from __future__ import annotations

PKE = "PKE0000000001"
TELAIO = "LZT00000000000001"

#: Una voce di ``getMyMotorList``.
MOTO = {
    "pkecode": PKE,
    "itemName": "368G",
    "cheJia": TELAIO,
    "liencePlate": "AA00000",
    "iyear": "2025",
    "mcuid": "00112233445566778899aabbccddeeff",
    "versionCode": "V1.0.8",
}

#: La stessa moto come la scrive un'altra versione del cloud.
MOTO_ALTRE_MAIUSCOLE = {"pKECode": "PKE0000000002", "ItemName": "703F", "CheJia": "", "liencePlate": None}

#: Il ``data`` di ``getHomeData``: ferma in garage, fuori dalla Cina.
FERMA = {
    "istate": 1,
    "freezingMode": "0",
    "carLocation": {"latitude": 41.9, "longitude": 12.5},
    "myCarData": {
        "oil": 62,
        "range": 214,
        "odomileages": 3127,
        "voltage": 132,
        "speed": 1000000,
        "pressureFront": 90,
        "pressureRear": 108,
        "waterTemp": 21,
        "lock": 0,
        "gsmrssi": 23,
        "satelliteNum": 9,
        "faultCode": "",
        "changeTime": "2026-10-30 18:04:11",
    },
}

#: In marcia, con i nomi scritti nell'altro modo e una posizione cinese.
IN_MARCIA = {
    "carLocation": {"latitude": 28.5546066895, "longitude": 107.4507038528},
    "myCarData": {
        "Oil": "41",
        "range": "128",
        "oDOMileages": "11240",
        "Voltage": "141",
        "speed": 74,
        "pressureFront": 0,
        "pressureRear": "",
        "changeTime": "2026/10/30 09:15:00",
    },
}
