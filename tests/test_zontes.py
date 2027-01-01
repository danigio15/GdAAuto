"""Zontes: le risposte del cloud, il cliente contro un cloud finto, e Home Assistant."""

from __future__ import annotations

from collections.abc import AsyncGenerator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from unittest.mock import patch

import aiohttp
from aiohttp import web
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
import pytest

from custom_components.gdaauto.const import CONF_MARCA, DOMAIN
from custom_components.gdaauto.marche import MARCHE, zontes
from custom_components.gdaauto.marche.catalogo import PER_ID
from custom_components.gdaauto.marche.errori import ErroreApi, ErroreCredenziali, ErroreRete
from custom_components.gdaauto.marche.zontes import cliente as modulo_cliente
from custom_components.gdaauto.marche.zontes.cliente import ClienteZontes
from custom_components.gdaauto.marche.zontes.dati import gcj02_a_wgs84, interpreta, vettura_da
from custom_components.gdaauto.vettura import MEZZO_MOTO, Vettura

from .zontes_campioni import FERMA, IN_MARCIA, MOTO, MOTO_ALTRE_MAIUSCOLE, PKE, TELAIO

UTENTE = "3330000000"
PASSWORD = "segreta"

# --- l'interpretazione ------------------------------------------------------------


def test_una_moto_ferma_in_garage() -> None:
    s = interpreta(FERMA)
    assert s.carburante_percento == 62
    assert s.autonomia_carburante_km == 214
    assert s.odometro_km == 3127
    # La tensione arriva in decimi di volt, le pressioni valgono metà dei kPa.
    assert s.batteria_servizio_v == 13.2
    assert s.pneumatici_kpa == {"anteriore_sinistro": 180, "posteriore_sinistro": 216}
    # Il milione è il segnaposto del cloud a moto spenta, non una velocità.
    assert s.velocita_kmh is None
    # Fuori dalla Cina la posizione è già quella di tutti.
    assert (s.latitudine, s.longitudine) == (41.9, 12.5)
    # L'ora del cloud è quella di Pechino.
    assert s.letto == datetime(2026, 10, 30, 10, 4, 11, tzinfo=UTC)
    # Le fonti non sono d'accordo su quale numero sia «chiusa»: non si dice.
    assert s.chiusa is None
    # Non è un'auto elettrica: niente batteria di trazione.
    assert s.batteria is None and s.autonomia_km is None


def test_i_nomi_scritti_nell_altro_modo_e_i_sensori_che_mancano() -> None:
    s = interpreta(IN_MARCIA)
    assert (s.carburante_percento, s.autonomia_carburante_km, s.odometro_km) == (41, 128, 11240)
    assert s.batteria_servizio_v == 14.1
    assert s.velocita_kmh == 74
    assert s.in_marcia is True
    # Zero e vuoto sono «il sensore non c'è», non una gomma a terra.
    assert s.pneumatici_kpa == {}
    assert s.letto == datetime(2026, 10, 30, 1, 15, tzinfo=UTC)


def test_in_cina_la_posizione_si_riporta_a_quella_di_tutti() -> None:
    s = interpreta(IN_MARCIA)
    # GCJ-02 sposta di qualche centinaio di metri: poco, ma non niente.
    assert 0.0005 < abs(s.latitudine - 28.5546066895) < 0.01
    assert 0.0005 < abs(s.longitudine - 107.4507038528) < 0.01
    assert gcj02_a_wgs84(41.9, 12.5) == (41.9, 12.5)


def test_un_ora_nel_futuro_o_illeggibile_non_e_un_ora() -> None:
    assert interpreta({"myCarData": {"changeTime": "2999-01-01 00:00:00"}}).letto is None
    assert interpreta({"myCarData": {"changeTime": "ieri"}}).letto is None
    assert interpreta(None).letto is None
    assert interpreta({"carLocation": {"latitude": 0, "longitude": 0}}).latitudine is None


def test_l_anagrafica() -> None:
    v = vettura_da(MOTO)
    assert v is not None
    assert (v.vin, v.marca, v.modello, v.titolo, v.targa, v.anno) == (TELAIO, "zontes", "368G", "368G", "AA00000", 2025)
    assert v.mezzo == MEZZO_MOTO
    assert v.extra == {"pke": PKE}
    # Senza il telaio la moto si chiama col codice del suo modulo.
    altra = vettura_da(MOTO_ALTRE_MAIUSCOLE)
    assert altra is not None
    assert (altra.vin, altra.modello, altra.targa) == ("PKE0000000002", "703F", "")
    assert vettura_da({"itemName": "368G"}) is None


def test_il_contratto() -> None:
    assert MARCHE["zontes"] is zontes
    assert PER_ID["zontes"].nativo == "zontes"
    assert PER_ID["zontes"].mezzo == "moto"
    assert zontes.SENZA_COMANDI is True
    assert [c.nome for c in zontes.CAMPI] == ["username", "password"]
    assert zontes.comandi_di(Vettura(vin=TELAIO, marca="zontes", modello="368G")) == set()


# --- il cloud finto -------------------------------------------------------------------


@dataclass
class FintoZontes:
    """Il cloud dell'app Zontes, quanto basta per le prove."""

    guasto: bool = False
    porta_chiusa: bool = False
    validi: set[str] = field(default_factory=set)
    login: int = 0
    rinnovi: int = 0
    chiamate: list[str] = field(default_factory=list)

    def app(self) -> web.Application:
        app = web.Application()
        app.router.add_post("/zontespkeapp/api/auth/oauth2/token", self._token)
        app.router.add_get("/zontespkeapp/api/pkeapp/motor/getMyMotorList", self._moto)
        app.router.add_get("/zontespkeapp/api/pkeapp/gx/pke/carData/getHomeData", self._stato)
        return app

    async def _token(self, r: web.Request) -> web.Response:
        if self.guasto:
            return web.Response(status=502, text="bad gateway")
        modulo = await r.post()
        assert (modulo["sys"], modulo["lang"], modulo["brand"]) == ("209", "CH", "升仕")
        if self.porta_chiusa:
            return web.json_response({"code": 4000, "msg": "非法请求"}, status=400)
        if modulo["grant_type"] == "password":
            if modulo["usercode"] != UTENTE or modulo["password"] != PASSWORD:
                return web.json_response({"code": 500, "msg": "账号或密码错误"})
            self.login += 1
            self.validi = {f"L{self.login}"}
            dati = {"accessToken": f"L{self.login}", "refreshToken": "R1", "user": {"code": "Z000001"}}
            return web.json_response({"code": 200, "msg": "ok", "data": dati})
        if modulo["grant_type"] == "refresh_token":
            if modulo["refresh_token"] != f"R{self.rinnovi + 1}":
                return web.json_response({"code": 401, "msg": "refresh token 过期"})
            self.rinnovi += 1
            self.validi = {f"A{self.rinnovi}"}
            dati = {"accessToken": f"A{self.rinnovi}", "refreshToken": f"R{self.rinnovi + 1}"}
            return web.json_response({"code": 200, "msg": "ok", "data": dati})
        return web.json_response({"code": 500, "msg": "?"})

    def _entra(self, r: web.Request) -> web.Response | None:
        self.chiamate.append(r.path.rsplit("/", 1)[-1])
        if self.guasto:
            return web.Response(status=503, text="Service Unavailable")
        if r.headers.get("X-Token") not in self.validi:
            return web.json_response({"code": 401, "msg": "token 已过期，请重新登录"})
        return None

    async def _moto(self, r: web.Request) -> web.Response:
        if no := self._entra(r):
            return no
        assert r.query["source"] == "myList"
        return web.json_response({"code": 200, "msg": "ok", "data": [MOTO, MOTO_ALTRE_MAIUSCOLE]})

    async def _stato(self, r: web.Request) -> web.Response:
        if no := self._entra(r):
            return no
        assert r.query["pkecode"] == r.query["pkeCode"]
        stati = {PKE: FERMA, "PKE0000000002": IN_MARCIA}
        if r.query["pkecode"] not in stati:
            return web.json_response({"code": 500, "msg": "车辆不存在"})
        return web.json_response({"code": 200, "msg": "ok", "data": stati[r.query["pkecode"]]})


@pytest.fixture
async def cloud(socket_enabled: None) -> AsyncGenerator[tuple[FintoZontes, str]]:
    finto = FintoZontes()
    runner = web.AppRunner(finto.app())
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", 0).start()
    yield finto, f"http://127.0.0.1:{runner.addresses[0][1]}/zontespkeapp/api"
    await runner.cleanup()


def _cliente(
    s: aiohttp.ClientSession,
    url: str,
    token: dict[str, Any] | None = None,
    salvati: list[dict[str, Any]] | None = None,
    password: str = PASSWORD,
) -> ClienteZontes:
    return ClienteZontes(s, UTENTE, password, token, salvati.append if salvati is not None else None, base=url)


async def test_dal_login_allo_stato(cloud) -> None:
    finto, url = cloud
    salvati: list[dict[str, Any]] = []
    async with aiohttp.ClientSession() as s:
        c = _cliente(s, url, salvati=salvati)
        await c.accedi()
        vetture = await c.vetture()
        assert [v.vin for v in vetture] == [TELAIO, "PKE0000000002"]
        stato = await c.stato(vetture[0])
    assert finto.login == 1
    assert salvati[-1] == {"access_token": "L1", "refresh_token": "R1"}
    assert stato.carburante_percento == 62
    assert stato.batteria_servizio_v == 13.2
    assert finto.chiamate == ["getMyMotorList", "getHomeData"]


async def test_un_token_scaduto_si_rinnova_senza_buttare_fuori_il_telefono(cloud) -> None:
    """Zontes tiene una sessione sola: rientrare con la password è l'ultima strada."""
    finto, url = cloud
    salvati: list[dict[str, Any]] = []
    async with aiohttp.ClientSession() as s:
        c = _cliente(s, url, {"access_token": "VECCHIO", "refresh_token": "R1"}, salvati)
        assert len(await c.vetture()) == 2
    assert (finto.rinnovi, finto.login) == (1, 0)
    assert salvati[-1] == {"access_token": "A1", "refresh_token": "R2"}
    assert finto.chiamate == ["getMyMotorList", "getMyMotorList"]


async def test_un_rinnovo_rifiutato_rientra_con_la_password(cloud) -> None:
    finto, url = cloud
    async with aiohttp.ClientSession() as s:
        c = _cliente(s, url, {"access_token": "VECCHIO", "refresh_token": "R-REVOCATO"})
        assert len(await c.vetture()) == 2
    assert (finto.rinnovi, finto.login) == (0, 1)


async def test_una_password_sbagliata(cloud) -> None:
    _finto, url = cloud
    async with aiohttp.ClientSession() as s:
        with pytest.raises(ErroreCredenziali):
            await _cliente(s, url, password="no").accedi()


async def test_la_porta_chiusa_non_e_una_password_sbagliata(cloud) -> None:
    """Se il cloud non accetta più questo accesso lo si dice per quello che è."""
    finto, url = cloud
    finto.porta_chiusa = True
    async with aiohttp.ClientSession() as s:
        with pytest.raises(ErroreApi) as errore:
            await _cliente(s, url).accedi()
    assert not isinstance(errore.value, ErroreCredenziali)
    assert "un'altra porta" in str(errore.value)


async def test_un_guasto_e_un_cloud_spento(cloud) -> None:
    finto, url = cloud
    async with aiohttp.ClientSession() as s:
        c = _cliente(s, url)
        await c.accedi()
        finto.guasto = True
        with pytest.raises(ErroreRete):
            await c.vetture()
        with pytest.raises(ErroreRete):
            await _cliente(s, url).accedi()
        with pytest.raises(ErroreRete):
            await _cliente(s, "http://127.0.0.1:9").accedi()


async def test_una_moto_che_non_c_e_e_un_errore_api(cloud) -> None:
    _finto, url = cloud
    async with aiohttp.ClientSession() as s:
        c = _cliente(s, url)
        with pytest.raises(ErroreApi):
            await c.stato(Vettura(vin="X", marca="zontes", modello="", extra={"pke": "ALTRA"}))


# --- dentro Home Assistant -------------------------------------------------------------


async def test_configurare_zontes_dal_catalogo(hass: HomeAssistant, cloud) -> None:
    finto, url = cloud
    with patch.object(modulo_cliente, "BASE", url):
        r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"marchio_scelto": "zontes"})
        assert r["step_id"] == "credenziali"
        assert {str(k) for k in r["data_schema"].schema} == {"username", "password"}
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"username": UTENTE, "password": "no"})
        assert r["errors"] == {"base": "credenziali"}
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"username": UTENTE, "password": PASSWORD})
        await hass.async_block_till_done()
        assert r["type"] is FlowResultType.CREATE_ENTRY
        assert r["title"] == f"Zontes · {UTENTE}"
        assert r["result"].unique_id == f"zontes_{UTENTE}"
        assert r["data"][CONF_MARCA] == "zontes"
        assert r["data"]["token"] == {"access_token": "L1", "refresh_token": "R1"}

        serbatoio = hass.states.get("sensor.368g_carburante")
        assert serbatoio.state == "62"
        # Ogni entità di una moto dice che è una moto: la plancia lo legge da qui.
        assert serbatoio.attributes["mezzo"] == "moto"
        assert hass.states.get("sensor.368g_autonomia_carburante").state == "214"
        assert hass.states.get("sensor.368g_odometro").state == "3127"
        assert hass.states.get("sensor.368g_batteria_servizio").state == "13.2"
        assert float(hass.states.get("sensor.368g_pneumatici_ant_sx").state) == pytest.approx(1.8)
        assert float(hass.states.get("sensor.368g_pneumatici_post_sx").state) == pytest.approx(2.16)
        assert hass.states.get("device_tracker.368g_posizione").attributes["latitude"] == 41.9
        # Non è elettrica, e si legge soltanto.
        assert hass.states.get("sensor.368g_batteria") is None
        assert hass.states.get("lock.368g_serratura") is None
        # La seconda moto dell'account, quella in marcia.
        assert hass.states.get("sensor.703f_carburante").state == "41"
        assert hass.states.get("sensor.703f_velocita").state == "74"
    assert finto.login == 1  # il setup riusa il token del login, non rientra
