"""Silence: le risposte del cloud, il cliente contro un cloud finto, e Home Assistant."""

from __future__ import annotations

from collections.abc import AsyncGenerator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import patch

import aiohttp
from aiohttp import web
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
import pytest

from custom_components.gdaauto.const import CONF_MARCA, DOMAIN
from custom_components.gdaauto.marche import MARCHE, silence
from custom_components.gdaauto.marche.catalogo import PER_ID
from custom_components.gdaauto.marche.errori import ErroreApi, ErroreCredenziali, ErroreRete
from custom_components.gdaauto.marche.silence import cliente as modulo_cliente
from custom_components.gdaauto.marche.silence.cliente import CHIAVE, ClienteSilence
from custom_components.gdaauto.marche.silence.dati import interpreta, vettura_da
from custom_components.gdaauto.vettura import MEZZO_MOTO, StatoRicarica, Vettura

from .silence_campioni import FERMO, IN_CARICA, IN_MARCIA, TELAIO, TELAIO_DUE

EMAIL = "Guido@Esempio.it"
PASSWORD = "segreta"


def test_uno_scooter_fermo() -> None:
    s = interpreta(FERMO)
    assert (s.batteria, s.autonomia_km, s.odometro_km, s.velocita_kmh) == (84, 96, 5120, 0)
    assert s.antifurto is True
    assert s.quadro_acceso is False
    assert s.stato_ricarica == StatoRicarica.NON_IN_CARICA
    # A scooter fermo la temperatura è uno zero che non vuol dire niente.
    assert s.temperatura_batteria_c is None
    assert (s.latitudine, s.longitudine) == (41.9, 12.5)
    assert s.letto == datetime(2026, 10, 30, 16, 23, 9, tzinfo=UTC)


def test_in_marcia_e_in_carica() -> None:
    s = interpreta(IN_MARCIA)
    assert (s.quadro_acceso, s.velocita_kmh, s.temperatura_batteria_c) == (True, 46, 27)
    assert s.antifurto is False
    assert s.latitudine is None
    # Senza l'ora della lettura vale quella della posizione.
    assert s.letto == datetime(2026, 10, 30, 9, 15, tzinfo=UTC)
    c = interpreta(IN_CARICA)
    assert c.stato_ricarica == StatoRicarica.IN_CARICA
    assert c.cavo_collegato is True
    assert c.quadro_acceso is False
    assert interpreta(None).batteria is None


def test_l_anagrafica() -> None:
    v = vettura_da(FERMO)
    assert (v.vin, v.marca, v.modello, v.titolo, v.colore, v.mezzo) == (
        TELAIO,
        "silence",
        "S01",
        "Saetta",
        "Grey",
        MEZZO_MOTO,
    )
    # Senza nome vale il modello.
    assert vettura_da(IN_MARCIA).titolo == "S02"
    assert vettura_da({"name": "Saetta"}) is None


def test_il_contratto() -> None:
    assert MARCHE["silence"] is silence
    assert (PER_ID["silence"].nativo, PER_ID["silence"].mezzo) == ("silence", "moto")
    assert silence.SENZA_COMANDI is True
    assert [c.nome for c in silence.CAMPI] == ["email", "password"]
    assert silence.comandi_di(Vettura(vin=TELAIO, marca="silence", modello="")) == set()


@dataclass
class FintoSilence:
    """L'accesso di Google e l'API di Silence, quanto basta per le prove."""

    guasto: bool = False
    troppi: bool = False
    validi: set[str] = field(default_factory=set)
    login: int = 0
    rinnovi: int = 0
    letture: int = 0

    def app(self) -> web.Application:
        app = web.Application()
        app.router.add_post("/accesso", self._accesso)
        app.router.add_post("/rinnovo", self._rinnovo)
        app.router.add_get("/api/v1/me/scooters", self._scooter)
        return app

    async def _accesso(self, r: web.Request) -> web.Response:
        if self.guasto:
            return web.Response(status=503, text="Service Unavailable")
        assert r.query["key"] == CHIAVE
        corpo = await r.json()
        assert corpo["returnSecureToken"] is True
        if self.troppi:
            motivo = "TOO_MANY_ATTEMPTS_TRY_LATER : Access to this account has been temporarily disabled."
            return web.json_response({"error": {"code": 400, "message": motivo}}, status=400)
        if corpo["email"] != EMAIL:
            return web.json_response({"error": {"code": 400, "message": "EMAIL_NOT_FOUND"}}, status=400)
        if corpo["password"] != PASSWORD:
            return web.json_response({"error": {"code": 400, "message": "INVALID_LOGIN_CREDENTIALS"}}, status=400)
        self.login += 1
        self.validi = {f"L{self.login}"}
        return web.json_response({"idToken": f"L{self.login}", "refreshToken": "R1", "expiresIn": "3600"})

    async def _rinnovo(self, r: web.Request) -> web.Response:
        if self.guasto:
            return web.Response(status=503, text="Service Unavailable")
        modulo = await r.post()
        assert (r.query["key"], modulo["grant_type"]) == (CHIAVE, "refresh_token")
        if modulo["refresh_token"] != f"R{self.rinnovi + 1}":
            return web.json_response({"error": {"code": 400, "message": "INVALID_REFRESH_TOKEN"}}, status=400)
        self.rinnovi += 1
        self.validi = {f"A{self.rinnovi}"}
        risposta = {"id_token": f"A{self.rinnovi}", "refresh_token": f"R{self.rinnovi + 1}", "expires_in": "3600"}
        return web.json_response(risposta)

    async def _scooter(self, r: web.Request) -> web.Response:
        if self.guasto:
            return web.Response(status=502, text="bad gateway")
        if r.headers.get("Authorization", "").removeprefix("Bearer ") not in self.validi:
            return web.json_response({"message": "Unauthorized"}, status=401)
        assert (r.query["details"], r.query["dynamic"], r.query["pollIfNecessary"]) == ("true", "true", "true")
        self.letture += 1
        return web.json_response([FERMO, IN_MARCIA])


@pytest.fixture
async def cloud(socket_enabled: None) -> AsyncGenerator[tuple[FintoSilence, str]]:
    finto = FintoSilence()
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
    email: str = EMAIL,
    password: str = PASSWORD,
) -> ClienteSilence:
    salva = salvati.append if salvati is not None else None
    return ClienteSilence(
        s, email, password, token, salva, accesso=f"{url}/accesso", rinnovo=f"{url}/rinnovo", api=f"{url}/api/v1"
    )


def _token(access: str, refresh: str, tra: timedelta) -> dict[str, Any]:
    return {"access_token": access, "refresh_token": refresh, "scade": (datetime.now(UTC) + tra).isoformat()}


async def test_dal_login_allo_stato_con_una_lettura_sola(cloud) -> None:
    finto, url = cloud
    salvati: list[dict[str, Any]] = []
    async with aiohttp.ClientSession() as s:
        c = _cliente(s, url, salvati=salvati)
        await c.accedi()
        vetture = await c.vetture()
        assert [v.vin for v in vetture] == [TELAIO, TELAIO_DUE]
        primo = await c.stato(vetture[0])
        secondo = await c.stato(vetture[1])
        # Uno scooter che l'account non ha più si dice, non si inventa vuoto.
        with pytest.raises(ErroreApi):
            await c.stato(Vettura(vin="ALTRO", marca="silence", modello=""))
    assert finto.login == 1
    assert (salvati[-1]["access_token"], salvati[-1]["refresh_token"]) == ("L1", "R1")
    assert (primo.batteria, secondo.batteria) == (84, 41)
    # L'elenco porta già lo stato di tutti: una chiamata basta per tutti e due.
    assert finto.letture == 1


async def test_un_token_in_scadenza_si_rinnova_e_uno_rifiutato_pure(cloud) -> None:
    finto, url = cloud
    salvati: list[dict[str, Any]] = []
    async with aiohttp.ClientSession() as s:
        c = _cliente(s, url, _token("VECCHIO", "R1", timedelta(minutes=1)), salvati)
        assert len(await c.vetture()) == 2
        assert (finto.rinnovi, finto.login) == (1, 0)
        assert (salvati[-1]["access_token"], salvati[-1]["refresh_token"]) == ("A1", "R2")
        c = _cliente(s, url, _token("REVOCATO", "R2", timedelta(hours=1)))
        assert len(await c.vetture()) == 2
        assert (finto.rinnovi, finto.login) == (2, 0)


async def test_un_rinnovo_rifiutato_rientra_con_la_password(cloud) -> None:
    finto, url = cloud
    async with aiohttp.ClientSession() as s:
        c = _cliente(s, url, _token("VECCHIO", "R-REVOCATO", timedelta(minutes=-5)))
        assert len(await c.vetture()) == 2
    assert (finto.rinnovi, finto.login) == (0, 1)


async def test_chi_non_sei_tu_chi_deve_aspettare_e_il_cloud_spento(cloud) -> None:
    finto, url = cloud
    async with aiohttp.ClientSession() as s:
        with pytest.raises(ErroreCredenziali):
            await _cliente(s, url, password="no").accedi()
        with pytest.raises(ErroreCredenziali):
            await _cliente(s, url, email="altro@esempio.it").accedi()
        # Troppi tentativi non è una password sbagliata: si riprova dopo.
        finto.troppi = True
        with pytest.raises(ErroreRete) as errore:
            await _cliente(s, url).accedi()
        assert not isinstance(errore.value, ErroreApi)
        finto.troppi = False
        c = _cliente(s, url)
        await c.accedi()
        finto.guasto = True
        with pytest.raises(ErroreRete):
            await c.vetture()
        with pytest.raises(ErroreRete):
            await _cliente(s, url).accedi()
        with pytest.raises(ErroreRete):
            await _cliente(s, "http://127.0.0.1:9").accedi()


async def test_configurare_silence_dal_catalogo(hass: HomeAssistant, cloud) -> None:
    finto, url = cloud
    with (
        patch.object(modulo_cliente, "ACCESSO_URL", f"{url}/accesso"),
        patch.object(modulo_cliente, "RINNOVO_URL", f"{url}/rinnovo"),
        patch.object(modulo_cliente, "API", f"{url}/api/v1"),
    ):
        r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"marchio_scelto": "silence"})
        assert r["step_id"] == "credenziali"
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"email": EMAIL, "password": "no"})
        assert r["errors"] == {"base": "credenziali"}
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"email": EMAIL, "password": PASSWORD})
        await hass.async_block_till_done()
        assert r["type"] is FlowResultType.CREATE_ENTRY
        assert r["title"] == f"Silence · {EMAIL}"
        assert r["result"].unique_id == "silence_guido@esempio.it"
        assert r["data"][CONF_MARCA] == "silence"

        batteria = hass.states.get("sensor.saetta_batteria")
        assert batteria.state == "84"
        assert batteria.attributes["mezzo"] == "moto"
        assert hass.states.get("sensor.saetta_autonomia").state == "96"
        assert hass.states.get("sensor.s02_batteria").state == "41"
        assert hass.states.get("binary_sensor.saetta_in_carica").state == "off"
        assert hass.states.get("lock.saetta_serratura") is None
    assert finto.login == 1
