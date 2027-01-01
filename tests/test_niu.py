"""NIU: le risposte del cloud, il cliente contro un cloud finto, e Home Assistant."""

from __future__ import annotations

from collections.abc import AsyncGenerator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
import hashlib
from typing import Any
from unittest.mock import patch

import aiohttp
from aiohttp import web
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
import pytest

from custom_components.gdaauto.const import CONF_MARCA, DOMAIN
from custom_components.gdaauto.marche import MARCHE, niu
from custom_components.gdaauto.marche.catalogo import PER_ID
from custom_components.gdaauto.marche.errori import ErroreApi, ErroreCredenziali, ErroreRete
from custom_components.gdaauto.marche.niu import cliente as modulo_cliente
from custom_components.gdaauto.marche.niu.cliente import APP_ID, ClienteNiu
from custom_components.gdaauto.marche.niu.dati import interpreta, vettura_da
from custom_components.gdaauto.vettura import MEZZO_MOTO, StatoRicarica, Vettura

from .niu_campioni import BATTERIE, CONTEGGIO, ELENCO, FERMO, IN_CARICA, SERIALE, SERIALE_DUE

EMAIL = "Guido@Esempio.it"
PASSWORD = "segreta"

# --- l'interpretazione ------------------------------------------------------------


def test_uno_scooter_fermo_con_due_batterie() -> None:
    s = interpreta(FERMO, BATTERIE, CONTEGGIO)
    # Con due batterie la carica è la media.
    assert s.batteria == 79.5
    assert s.autonomia_km == 58
    assert s.odometro_km == 6240.5
    assert s.velocita_kmh == 0
    assert s.quadro_acceso is False
    assert s.stato_ricarica == StatoRicarica.NON_IN_CARICA
    assert s.tempo_ricarica_min is None
    assert s.temperatura_batteria_c == 22
    assert (s.latitudine, s.longitudine) == (41.9, 12.5)
    assert s.letto == datetime.fromtimestamp(1792320000, tz=UTC)
    # Quale numero sia «chiuso» nessuno lo dice: non si legge.
    assert s.chiusa is None


def test_in_carica_con_una_batteria_e_senza_le_altre_due_risposte() -> None:
    s = interpreta(IN_CARICA)
    assert s.batteria == 34
    assert s.stato_ricarica == StatoRicarica.IN_CARICA
    assert s.in_carica is True
    assert s.cavo_collegato is True
    assert s.tempo_ricarica_min == 150
    # Zero e zero non è una posizione.
    assert s.latitudine is None
    assert s.odometro_km is None
    assert s.temperatura_batteria_c is None


def test_l_anagrafica() -> None:
    primo, secondo = (vettura_da(v) for v in ELENCO)
    assert (primo.vin, primo.marca, primo.modello, primo.titolo) == (SERIALE, "niu", "NQi GTS", "Saetta")
    assert primo.mezzo == MEZZO_MOTO
    # Il seriale si scrive in maiuscolo; senza nome vale il modello.
    assert (secondo.vin, secondo.titolo) == (SERIALE_DUE, "MQi+")
    assert vettura_da({"scooter_name": "Saetta"}) is None


def test_il_contratto() -> None:
    assert MARCHE["niu"] is niu
    assert PER_ID["niu"].nativo == "niu"
    assert PER_ID["niu"].mezzo == "moto"
    assert niu.SENZA_COMANDI is True
    assert [c.nome for c in niu.CAMPI] == ["email", "password"]
    assert niu.comandi_di(Vettura(vin=SERIALE, marca="niu", modello="")) == set()


# --- il cloud finto -------------------------------------------------------------------


@dataclass
class FintoNiu:
    """L'accesso e l'API di NIU, quanto basta per le prove."""

    guasto: bool = False
    senza_extra: bool = False
    validi: set[str] = field(default_factory=set)
    login: int = 0
    rinnovi: int = 0
    chiamate: list[str] = field(default_factory=list)

    def app(self) -> web.Application:
        app = web.Application()
        app.router.add_post("/v3/api/oauth2/token", self._token)
        app.router.add_get("/v5/scooter/list", self._elenco)
        app.router.add_get("/v5/scooter/motor_data/index_info", self._indice)
        app.router.add_get("/v3/motor_data/battery_info", self._batterie)
        app.router.add_post("/motoinfo/overallTally", self._conteggio)
        return app

    async def _token(self, r: web.Request) -> web.Response:
        if self.guasto:
            return web.Response(status=502, text="bad gateway")
        modulo = await r.post()
        assert modulo["app_id"] == APP_ID
        scade = int((datetime.now(UTC) + timedelta(hours=1)).timestamp())
        if modulo["grant_type"] == "password":
            assert modulo["scope"] == "base"
            # La password parte già in MD5, come dall'app.
            if modulo["account"] != EMAIL or modulo["password"] != hashlib.md5(PASSWORD.encode()).hexdigest():
                return web.json_response({"status": 1131, "desc": "password error", "data": ""})
            self.login += 1
            self.validi = {f"L{self.login}"}
            token = {"access_token": f"L{self.login}", "refresh_token": "R1", "token_expires_in": scade}
            return web.json_response({"status": 0, "desc": "成功", "data": {"token": token}})
        if modulo["grant_type"] == "refresh_token":
            if modulo["refresh_token"] != f"R{self.rinnovi + 1}":
                return web.json_response({"status": 1132, "desc": "invalid refresh token", "data": ""})
            self.rinnovi += 1
            self.validi = {f"A{self.rinnovi}"}
            token = {"access_token": f"A{self.rinnovi}", "refresh_token": f"R{self.rinnovi + 1}", "expires_in": 3600}
            return web.json_response({"status": 0, "data": {"token": token}})
        return web.json_response({"status": 1, "desc": "?"})

    def _entra(self, r: web.Request) -> web.Response | None:
        self.chiamate.append(r.path.rsplit("/", 1)[-1])
        if self.guasto:
            return web.Response(status=503, text="Service Unavailable")
        if r.headers.get("token") not in self.validi:
            return web.json_response({"status": 1131, "desc": "token invalid"}, status=401)
        assert "clientIdentifier=Overseas" in r.headers["User-Agent"]
        return None

    async def _elenco(self, r: web.Request) -> web.Response:
        return self._entra(r) or web.json_response({"status": 0, "data": {"items": ELENCO}})

    async def _indice(self, r: web.Request) -> web.Response:
        if no := self._entra(r):
            return no
        dati = {SERIALE: FERMO, SERIALE_DUE: IN_CARICA}.get(r.query["sn"])
        if dati is None:
            return web.json_response({"status": 1202, "desc": "scooter not found"})
        return web.json_response({"status": 0, "data": dati})

    async def _batterie(self, r: web.Request) -> web.Response:
        if no := self._entra(r):
            return no
        if self.senza_extra or r.query["sn"] != SERIALE:
            return web.json_response({"status": 1203, "desc": "no data"})
        return web.json_response({"status": 0, "data": BATTERIE})

    async def _conteggio(self, r: web.Request) -> web.Response:
        if no := self._entra(r):
            return no
        modulo = await r.post()
        if self.senza_extra or modulo["sn"] != SERIALE:
            return web.json_response({"status": 1203, "desc": "no data"})
        return web.json_response({"status": 0, "data": CONTEGGIO})


@pytest.fixture
async def cloud(socket_enabled: None) -> AsyncGenerator[tuple[FintoNiu, str]]:
    finto = FintoNiu()
    runner = web.AppRunner(finto.app())
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", 0).start()
    yield finto, f"http://127.0.0.1:{runner.addresses[0][1]}"
    await runner.cleanup()


def _cliente(
    s: aiohttp.ClientSession,
    url: str,
    token: dict[str, Any] | None = None,
    salvati: list[dict[str, Any]] | None = None,
    password: str = PASSWORD,
) -> ClienteNiu:
    return ClienteNiu(s, EMAIL, password, token, salvati.append if salvati is not None else None, account=url, api=url)


def _token(access: str, refresh: str, tra: timedelta) -> dict[str, Any]:
    return {"access_token": access, "refresh_token": refresh, "scade": (datetime.now(UTC) + tra).isoformat()}


async def test_dal_login_allo_stato(cloud) -> None:
    finto, url = cloud
    salvati: list[dict[str, Any]] = []
    async with aiohttp.ClientSession() as s:
        c = _cliente(s, url, salvati=salvati)
        await c.accedi()
        vetture = await c.vetture()
        assert [v.vin for v in vetture] == [SERIALE, SERIALE_DUE]
        stato = await c.stato(vetture[0])
    assert finto.login == 1
    assert (salvati[-1]["access_token"], salvati[-1]["refresh_token"]) == ("L1", "R1")
    # La scadenza arriva come data: manca circa un'ora.
    manca = datetime.fromisoformat(salvati[-1]["scade"]) - datetime.now(UTC)
    assert timedelta(minutes=55) < manca <= timedelta(hours=1)
    assert (stato.batteria, stato.odometro_km, stato.temperatura_batteria_c) == (79.5, 6240.5, 22)
    assert finto.chiamate == ["list", "index_info", "battery_info", "overallTally"]


async def test_senza_batterie_e_chilometri_lo_scooter_si_legge_lo_stesso(cloud) -> None:
    finto, url = cloud
    finto.senza_extra = True
    async with aiohttp.ClientSession() as s:
        stato = await _cliente(s, url).stato(Vettura(vin=SERIALE, marca="niu", modello=""))
    assert stato.batteria == 79.5
    assert stato.odometro_km is None


async def test_un_token_in_scadenza_si_rinnova(cloud) -> None:
    finto, url = cloud
    salvati: list[dict[str, Any]] = []
    async with aiohttp.ClientSession() as s:
        c = _cliente(s, url, _token("VECCHIO", "R1", timedelta(minutes=2)), salvati)
        assert len(await c.vetture()) == 2
    assert (finto.rinnovi, finto.login) == (1, 0)
    assert (salvati[-1]["access_token"], salvati[-1]["refresh_token"]) == ("A1", "R2")


async def test_un_token_rifiutato_si_rinnova_e_un_rinnovo_rifiutato_rientra(cloud) -> None:
    finto, url = cloud
    async with aiohttp.ClientSession() as s:
        c = _cliente(s, url, _token("REVOCATO", "R1", timedelta(hours=1)))
        assert len(await c.vetture()) == 2
        assert (finto.rinnovi, finto.login) == (1, 0)
        c = _cliente(s, url, _token("VECCHIO", "R-REVOCATO", timedelta(minutes=-1)))
        assert len(await c.vetture()) == 2
    assert finto.login == 1


async def test_password_sbagliata_guasto_e_scooter_che_non_c_e(cloud) -> None:
    finto, url = cloud
    async with aiohttp.ClientSession() as s:
        with pytest.raises(ErroreCredenziali):
            await _cliente(s, url, password="no").accedi()
        c = _cliente(s, url)
        with pytest.raises(ErroreApi):
            await c.stato(Vettura(vin="ALTRO", marca="niu", modello=""))
        finto.guasto = True
        with pytest.raises(ErroreRete):
            await c.vetture()
        with pytest.raises(ErroreRete):
            await _cliente(s, url).accedi()
        with pytest.raises(ErroreRete):
            await _cliente(s, "http://127.0.0.1:9").accedi()


# --- dentro Home Assistant -------------------------------------------------------------


async def test_configurare_niu_dal_catalogo(hass: HomeAssistant, cloud) -> None:
    finto, url = cloud
    with patch.object(modulo_cliente, "ACCOUNT", url), patch.object(modulo_cliente, "API", url):
        r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"marchio_scelto": "niu"})
        assert r["step_id"] == "credenziali"
        assert {str(k) for k in r["data_schema"].schema} == {"email", "password"}
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"email": EMAIL, "password": "no"})
        assert r["errors"] == {"base": "credenziali"}
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"email": EMAIL, "password": PASSWORD})
        await hass.async_block_till_done()
        assert r["type"] is FlowResultType.CREATE_ENTRY
        assert r["title"] == f"NIU · {EMAIL}"
        assert r["result"].unique_id == "niu_guido@esempio.it"
        assert r["data"][CONF_MARCA] == "niu"

        batteria = hass.states.get("sensor.saetta_batteria")
        assert batteria.state == "79.5"
        assert batteria.attributes["mezzo"] == "moto"
        assert hass.states.get("sensor.saetta_autonomia").state == "58"
        assert hass.states.get("sensor.saetta_odometro").state == "6240.5"
        assert hass.states.get("binary_sensor.saetta_in_carica").state == "off"
        assert hass.states.get("binary_sensor.mqi_in_carica").state == "on"
        assert hass.states.get("lock.saetta_serratura") is None
    assert finto.login == 1
