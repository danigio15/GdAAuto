"""Le risposte del cloud Silence. I valori sono inventati."""

from __future__ import annotations

TELAIO = "VRZ00000000000001"
TELAIO_DUE = "VRZ00000000000002"

#: Fermo in garage, antifurto inserito.
FERMO = {
    "id": "00000000-0000-4000-8000-000000000001",
    "frameNo": TELAIO,
    "name": "Saetta",
    "model": "S01",
    "color": "Grey",
    "imei": "000000000000001",
    "batterySoc": 84,
    "range": 96,
    "odometer": 5120,
    "velocity": 0,
    "status": 0,
    "charging": False,
    "alarmActivated": True,
    "batteryOut": False,
    "batteryTemperature": 0,
    "motorTemperature": 0,
    "lastReportTime": "2026-10-30T16:23:09Z",
    "lastLocation": {"latitude": 41.9, "longitude": 12.5, "time": "2026-10-30T16:20:00Z"},
}

#: In marcia in Eco: la temperatura della batteria adesso vale.
IN_MARCIA = {
    "frameNo": TELAIO_DUE,
    "name": "",
    "model": "S02",
    "batterySoc": 41,
    "range": 37,
    "odometer": 812,
    "velocity": 46,
    "status": 3,
    "charging": False,
    "alarmActivated": False,
    "batteryTemperature": 27,
    "lastReportTime": "",
    "lastLocation": {"latitude": 0, "longitude": 0, "time": "2026-10-30T09:15:00+00:00"},
}

#: In carica: lo dice lo ``status`` anche quando ``charging`` tace.
IN_CARICA = {"frameNo": TELAIO, "batterySoc": 55, "status": 6, "batteryTemperature": 0}
