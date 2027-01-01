"""Il filo col cloud dell'app NIU (gli scooter elettrici).

- **Entrare**: ``POST account-fk.niu.com/v3/api/oauth2/token`` con un modulo:
  ``account``, ``password`` (l'MD5 della password, come fa l'app),
  ``grant_type=password``, ``scope=base``, ``app_id``. Risponde
  ``data.token`` con ``access_token`` e ``refresh_token``.
- **Rinnovare**: lo stesso indirizzo con ``grant_type=refresh_token``; se il
  rinnovo è rifiutato si rientra con la password.
- **Leggere**: ``app-api-fk.niu.com`` con l'intestazione ``token``. L'elenco
  è ``/v5/scooter/list``; lo stato è ``index_info``, con la temperatura delle
  batterie da ``battery_info`` e i chilometri da ``overallTally``.

Il cloud riceve i dati dallo scooter da solo: leggerli non lo sveglia. L'app
NIU non apre comandi a chi non è l'app, quindi NIU si legge soltanto.

Gli indirizzi, l'``app_id`` e i nomi dei campi vengono da
marcelwestrahome/home-assistant-niu-component (Apache-2.0) e da evcc-io/evcc
(MIT): vedi RINGRAZIAMENTI.md. Il codice è scritto da capo per ``aiohttp``.
Non è stato provato contro un account vero.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
import hashlib
import json
import logging
from typing import Any

import aiohttp

from ...vettura import StatoVettura, Vettura
from ..errori import ErroreApi, ErroreCredenziali, ErroreMarca, ErroreRete
from .dati import ID, interpreta, vettura_da

_LOGGER = logging.getLogger(__name__)

NOME = "NIU"

ACCOUNT = "https://account-fk.niu.com"
API = "https://app-api-fk.niu.com"
APP_ID = "niu_ktdrr960"

P_TOKEN = "/v3/api/oauth2/token"
P_ELENCO = "/v5/scooter/list"
P_INDICE = "/v5/scooter/motor_data/index_info"
P_BATTERIE = "/v3/motor_data/battery_info"
P_CONTEGGIO = "/motoinfo/overallTally"

_UTENTE_AGENTE = (
    "manager/4.10.4 (android; IN2020 11);lang=en-US;clientIdentifier=Overseas;"
    "timezone=UTC;model=IN2020;deviceName=IN2020;ostype=android"
)
_TIMEOUT = aiohttp.ClientTimeout(total=30)
#: Il token si rinnova cinque minuti prima che scada.
_MARGINE = timedelta(minutes=5)
#: Se il cloud non dice quanto dura, lo si rinnova dopo ventidue ore.
_DURATA = timedelta(hours=22)


def comandi_di(_v: Vettura) -> set[str]:
    """NIU non apre comandi a chi non è la sua app: si legge soltanto."""
    return set()


class _Rifiutato(Exception):
    """Il server dei token ha detto di no: per il rinnovo vuol dire «rientra»."""


def _scadenza(token: dict[str, Any]) -> datetime:
    """Quando scade: NIU lo dice ora come data (``token_expires_in``, secondi
    dal 1970), ora come durata (``expires_in``)."""
    adesso = datetime.now(UTC)
    for nome in ("token_expires_in", "expires_in"):
        try:
            n = float(token.get(nome))
        except (TypeError, ValueError):
            continue
        if n > 1_000_000_000:  # una data
            return datetime.fromtimestamp(n, tz=UTC)
        if n > 0:  # una durata
            return adesso + timedelta(seconds=n)
    return adesso + _DURATA


class ClienteNiu:
    def __init__(
        self,
        sessione_http: aiohttp.ClientSession,
        email: str,
        password: str,
        token: dict[str, Any] | None = None,
        salva: Callable[[dict[str, Any]], None] | None = None,
        *,
        account: str | None = None,
        api: str | None = None,
    ) -> None:
        self._http = sessione_http
        self.email = email.strip()
        self._password = password
        self.token: dict[str, Any] = dict(token or {})
        self._salva = salva
        self.account = (account or ACCOUNT).rstrip("/")
        self.api = (api or API).rstrip("/")
        self._serratura = asyncio.Lock()

    # --- entrare ----------------------------------------------------------------

    async def _token(self, campi: dict[str, str]) -> None:
        try:
            async with self._http.post(
                f"{self.account}{P_TOKEN}", data={**campi, "app_id": APP_ID}, timeout=_TIMEOUT
            ) as r:
                http = r.status
                testo = await r.text()
        except (aiohttp.ClientError, TimeoutError, OSError) as err:
            raise ErroreRete(f"NIU non risponde: {err}") from err
        if http >= 500 or http == 429:
            raise ErroreRete(f"L'accesso a NIU ha un guasto: HTTP {http}")
        try:
            corpo = json.loads(testo) if testo else {}
        except ValueError:
            corpo = {}
        dati = corpo.get("data") if isinstance(corpo, dict) else None
        token = dati.get("token") if isinstance(dati, dict) else None
        if http >= 400 or not isinstance(token, dict) or not token.get("access_token"):
            descrizione = corpo.get("desc") if isinstance(corpo, dict) else ""
            raise _Rifiutato(str(descrizione or f"HTTP {http}"))
        self.token = {
            "access_token": str(token["access_token"]),
            "refresh_token": str(token.get("refresh_token") or self.token.get("refresh_token") or ""),
            "scade": _scadenza(token).isoformat(),
        }
        if self._salva:
            self._salva(dict(self.token))

    async def _entra(self) -> None:
        """Da capo, con l'email e la password (che parte già in MD5, come dall'app)."""
        impronta = hashlib.md5(self._password.encode()).hexdigest()
        try:
            await self._token({"account": self.email, "password": impronta, "grant_type": "password", "scope": "base"})
        except _Rifiutato as err:
            raise ErroreCredenziali(f"NIU rifiuta l'email o la password: {err}") from err

    async def _rinnova(self) -> None:
        if self.token.get("refresh_token"):
            try:
                await self._token({"grant_type": "refresh_token", "refresh_token": str(self.token["refresh_token"])})
            except _Rifiutato as err:
                _LOGGER.debug("Il refresh token di NIU non vale più (%s): si rientra", err)
            else:
                return
        await self._entra()

    async def _token_valido(self) -> str:
        async with self._serratura:
            scade = self.token.get("scade")
            if not self.token.get("access_token"):
                await self._entra()
            elif not scade or datetime.fromisoformat(scade) - _MARGINE < datetime.now(UTC):
                await self._rinnova()
            return str(self.token["access_token"])

    # --- leggere ------------------------------------------------------------------

    async def _chiedi(self, cosa: str, metodo: str, percorso: str, *, ripeti: bool = True, **kw: Any) -> dict[str, Any]:
        intestazioni = {
            "token": await self._token_valido(),
            "Accept-Language": "en-US",
            "User-Agent": _UTENTE_AGENTE,
        }
        try:
            async with self._http.request(
                metodo, f"{self.api}{percorso}", headers=intestazioni, timeout=_TIMEOUT, **kw
            ) as r:
                http = r.status
                testo = await r.text()
        except (aiohttp.ClientError, TimeoutError, OSError) as err:
            raise ErroreRete(f"{cosa}: NIU non risponde: {err}") from err
        if http >= 500 or http == 429:
            raise ErroreRete(f"{cosa}: NIU ha un guasto: HTTP {http}")
        if http == 401:
            if not ripeti:
                raise ErroreCredenziali(f"{cosa}: NIU rifiuta il token")
            async with self._serratura:
                await self._rinnova()
            return await self._chiedi(cosa, metodo, percorso, ripeti=False, **kw)
        try:
            corpo = json.loads(testo) if testo else {}
        except ValueError as err:
            raise ErroreRete(f"{cosa}: la risposta di NIU non si capisce") from err
        if not isinstance(corpo, dict):
            raise ErroreRete(f"{cosa}: la risposta di NIU non si capisce")
        esito = corpo.get("status", 0)
        if http >= 400 or esito not in (0, "0"):
            raise ErroreApi(cosa, esito, str(corpo.get("desc") or testo[:200]), http)
        dati = corpo.get("data")
        return dati if isinstance(dati, dict) else {}

    async def accedi(self) -> None:
        await self._token_valido()

    async def vetture(self) -> list[Vettura]:
        dati = await self._chiedi("elenco degli scooter", "GET", P_ELENCO)
        elenco = dati.get("items")
        return [v for voce in elenco if (v := vettura_da(voce))] if isinstance(elenco, list) else []

    async def _se_c_e(self, cosa: str, metodo: str, percorso: str, **kw: Any) -> dict[str, Any] | None:
        """Un dato in più: se manca, lo scooter si legge lo stesso."""
        try:
            return await self._chiedi(cosa, metodo, percorso, **kw)
        except ErroreCredenziali:
            raise
        except ErroreMarca as err:
            _LOGGER.debug("%s: NIU non lo dà (%s)", cosa, err)
            return None

    async def stato(self, v: Vettura) -> StatoVettura:
        seriale = {"sn": v.vin}
        indice = await self._chiedi("stato dello scooter", "GET", P_INDICE, params=seriale)
        batterie = await self._se_c_e("batterie dello scooter", "GET", P_BATTERIE, params=seriale)
        conteggio = await self._se_c_e("chilometri dello scooter", "POST", P_CONTEGGIO, data=seriale)
        grezzo = {"index_info": indice, "battery_info": batterie, "overallTally": conteggio}
        return interpreta(indice, batterie, conteggio, grezzo)


__all__ = ["ACCOUNT", "API", "APP_ID", "ID", "NOME", "ClienteNiu", "comandi_di"]
