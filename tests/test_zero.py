"""Zero Motorcycles: le risposte del cloud, il cliente contro un cloud finto, e Home Assistant."""

from __future__ import annotations

from collections.abc import AsyncGenerator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from unittest.mock import patch

import aiohttp
from aiohttp import web
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
import pytest

from custom_components.gdaauto.const import CONF_MARCA, DOMAIN
from custom_components.gdaauto.marche import MARCHE, zero
from custom_components.gdaauto.marche.catalogo import PER_ID
from custom_components.gdaauto.marche.errori import ErroreCredenziali, ErroreRete
from custom_components.gdaauto.marche.zero import cliente as modulo_cliente
from custom_components.gdaauto.marche.zero.cliente import ClienteZero
from custom_components.gdaauto.marche.zero.dati import interpreta, vettura_da
from custom_components.gdaauto.vettura import MEZZO_MOTO, StatoRicarica, Vettura

from .zero_campioni import IN_CARICA, PIENA, TELAIO, UNITA, UNITA_ELENCO

UTENTE = "guido"
PASSWORD = "segreta"


def test_una_zero_in_carica() -> None:
    s = interpreta(IN_CARICA[0])
    assert s.batteria == 91
    assert s.odometro_km == 4382.5
    assert s.stato_ricarica == StatoRicarica.IN_CARICA
    assert s.cavo_collegato is True
    assert s.tempo_ricarica_min == 35
    assert s.batteria_servizio_v == 13.08
    assert s.quadro_acceso is False
    assert (s.latitudine, s.longitudine) == (41.9, 12.5)
    assert s.letto == datetime(2026, 10, 30, 16, 23, 9, tzinfo=UTC)
    # Il cloud delle Zero non dice l'autonomia.
    assert s.autonomia_km is None


def test_carica_finita_e_in_marcia() -> None:
    s = interpreta(PIENA[0])
    assert s.stato_ricarica == StatoRicarica.COMPLETATA
    assert s.tempo_ricarica_min is None
    assert (s.quadro_acceso, s.velocita_kmh, s.batteria_servizio_v) == (True, 42, 12.6)
    assert s.latitudine is None
    assert s.letto is None
    assert interpreta(None).batteria is None


def test_l_anagrafica() -> None:
    v = vettura_da(UNITA_ELENCO[0])
    assert (v.vin, v.marca, v.titolo, v.mezzo, v.extra) == (TELAIO, "zero", "Zero", MEZZO_MOTO, {"unita": UNITA})
    # Con più moto il numero del modulo le distingue.
    assert vettura_da({"unitnumber": "7"}, sola=False).titolo == "Zero 7"
    assert vettura_da({"name": TELAIO}) is None


def test_il_contratto() -> None:
    assert MARCHE["zero"] is zero
    assert (PER_ID["zero"].nativo, PER_ID["zero"].mezzo) == ("zero", "moto")
    assert zero.SENZA_COMANDI is True
    assert [c.nome for c in zero.CAMPI] == ["username", "password"]
    assert zero.comandi_di(Vettura(vin=TELAIO, marca="zero", modello="")) == set()


@dataclass
class FintoZero:
    guasto: bool = False
    comandi: list[str] = field(default_factory=list)

    def app(self) -> web.Application:
        app = web.Application()
        app.router.add_get("/mongol/api.php", self._api)
        return app

    async def _api(self, r: web.Request) -> web.Response:
        if self.guasto:
            return web.Response(status=503, text="Service Unavailable")
        q = r.query
        assert q["format"] == "json"
        self.comandi.append(q["commandname"])
        if q["user"] != UTENTE or q["pass"] != PASSWORD:
            return web.json_response({"error": "Invalid user or password"})
        if q["commandname"] == "get_units":
            return web.json_response(UNITA_ELENCO)
        if q["commandname"] == "get_last_transmit":
            return web.json_response(IN_CARICA if q["unitnumber"] == UNITA else [])
        return web.Response(text="?")


@pytest.fixture
async def cloud(socket_enabled: None) -> AsyncGenerator[tuple[FintoZero, str]]:
    finto = FintoZero()
    runner = web.AppRunner(finto.app())
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", 0).start()
    yield finto, f"http://127.0.0.1:{runner.addresses[0][1]}/mongol/api.php"
    await runner.cleanup()


async def test_dalle_moto_allo_stato(cloud) -> None:
    finto, url = cloud
    async with aiohttp.ClientSession() as s:
        c = ClienteZero(s, UTENTE, PASSWORD, api=url)
        await c.accedi()
        vetture = await c.vetture()
        assert [v.vin for v in vetture] == [TELAIO]
        stato = await c.stato(vetture[0])
        # Una moto di cui il cloud non ha trasmissioni non è un errore: è vuota.
        vuoto = await c.stato(Vettura(vin="X", marca="zero", modello="", extra={"unita": "999"}))
    assert (stato.batteria, stato.tempo_ricarica_min) == (91, 35)
    assert vuoto.batteria is None
    assert finto.comandi == ["get_units", "get_units", "get_last_transmit", "get_last_transmit"]


async def test_password_sbagliata_guasto_e_cloud_spento(cloud) -> None:
    finto, url = cloud
    async with aiohttp.ClientSession() as s:
        with pytest.raises(ErroreCredenziali):
            await ClienteZero(s, UTENTE, "no", api=url).accedi()
        finto.guasto = True
        with pytest.raises(ErroreRete):
            await ClienteZero(s, UTENTE, PASSWORD, api=url).vetture()
        with pytest.raises(ErroreRete) as errore:
            await ClienteZero(s, UTENTE, PASSWORD, api="http://127.0.0.1:9/mongol/api.php").accedi()
    # La password viaggia nell'indirizzo: nell'errore non deve finirci.
    assert PASSWORD not in str(errore.value)


async def test_configurare_zero_dal_catalogo(hass: HomeAssistant, cloud) -> None:
    _finto, url = cloud
    with patch.object(modulo_cliente, "API", url):
        r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"marchio_scelto": "zero"})
        assert r["step_id"] == "credenziali"
        assert {str(k) for k in r["data_schema"].schema} == {"username", "password"}
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"username": UTENTE, "password": "no"})
        assert r["errors"] == {"base": "credenziali"}
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"username": UTENTE, "password": PASSWORD})
        await hass.async_block_till_done()
        assert r["type"] is FlowResultType.CREATE_ENTRY
        assert r["title"] == f"Zero Motorcycles · {UTENTE}"
        assert r["data"][CONF_MARCA] == "zero"

        batteria = hass.states.get("sensor.zero_batteria")
        assert batteria.state == "91"
        assert batteria.attributes["mezzo"] == "moto"
        assert hass.states.get("sensor.zero_batteria_servizio").state == "13.08"
        assert hass.states.get("binary_sensor.zero_in_carica").state == "on"
        assert hass.states.get("sensor.zero_autonomia") is None
