"""Il filo col cloud dell'app Silence (Silence S01, S02, e la Seat MÓ).

- **Entrare**: l'app usa gli account di Google Identity Toolkit (Firebase).
  ``POST identitytoolkit…/verifyPassword?key=…`` con email e password dà un
  ``idToken`` che dura un'ora e un ``refreshToken``.
- **Rinnovare**: ``POST securetoken.googleapis.com/v1/token?key=…`` con
  ``grant_type=refresh_token``; se è rifiutato si rientra con la password.
- **Leggere**: ``GET api.connectivity.silence.eco/api/v1/me/scooters`` con
  ``Authorization: Bearer``. Una risposta sola elenca gli scooter e ne dice
  lo stato: la si tiene qualche secondo, così due scooter costano una
  richiesta.

La chiave nell'indirizzo è quella pubblica dell'app (sta dentro l'app di
tutti): non è un segreto di nessuno.

L'indirizzo, la chiave e i nomi dei campi vengono, solo come fatti, da
lorenzo-deluca/homeassistant-silence (AGPL-3.0): vedi RINGRAZIAMENTI.md. Il
codice è scritto da capo per ``aiohttp``. Non è stato provato contro un
account vero.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
import json
import logging
import time
from typing import Any

import aiohttp

from ...vettura import StatoVettura, Vettura
from ..errori import ErroreApi, ErroreCredenziali, ErroreRete
from .dati import ID, interpreta, telaio_di, vettura_da

_LOGGER = logging.getLogger(__name__)

NOME = "Silence"

CHIAVE = "AIzaSyAVnxe4u3oKETFWGiWcSb-43IsBunDDSVI"
ACCESSO_URL = "https://www.googleapis.com/identitytoolkit/v3/relyingparty/verifyPassword"
RINNOVO_URL = "https://securetoken.googleapis.com/v1/token"
API = "https://api.connectivity.silence.eco/api/v1"

P_SCOOTER = "/me/scooters"
_PARAMETRI = {"details": "true", "dynamic": "true", "pollIfNecessary": "true"}

_TIMEOUT = aiohttp.ClientTimeout(total=30)
_MARGINE = timedelta(minutes=5)
#: Per quanti secondi una risposta vale per tutti gli scooter dell'account.
_FRESCA = 20

#: I rifiuti di Google che vogliono dire «email o password sbagliate».
_NON_SEI_TU = ("INVALID_PASSWORD", "EMAIL_NOT_FOUND", "INVALID_LOGIN_CREDENTIALS", "USER_DISABLED", "INVALID_EMAIL")


def comandi_di(_v: Vettura) -> set[str]:
    """I comandi dell'app (sella, accensione) qui non si danno: si legge soltanto."""
    return set()


class _Rifiutato(Exception):
    """Google ha detto di no: il motivo è il suo codice (``INVALID_PASSWORD``…)."""


class ClienteSilence:
    def __init__(
        self,
        sessione_http: aiohttp.ClientSession,
        email: str,
        password: str,
        token: dict[str, Any] | None = None,
        salva: Callable[[dict[str, Any]], None] | None = None,
        *,
        accesso: str | None = None,
        rinnovo: str | None = None,
        api: str | None = None,
    ) -> None:
        self._http = sessione_http
        self.email = email.strip()
        self._password = password
        self.token: dict[str, Any] = dict(token or {})
        self._salva = salva
        self.accesso = accesso or ACCESSO_URL
        self.rinnovo = rinnovo or RINNOVO_URL
        self.api = (api or API).rstrip("/")
        self._serratura = asyncio.Lock()
        self._ultima: tuple[float, list[Any]] | None = None

    # --- entrare ----------------------------------------------------------------

    async def _google(self, url: str, **kw: Any) -> dict[str, Any]:
        try:
            async with self._http.post(url, params={"key": CHIAVE}, timeout=_TIMEOUT, **kw) as r:
                http = r.status
                testo = await r.text()
        except (aiohttp.ClientError, TimeoutError, OSError) as err:
            raise ErroreRete(f"L'accesso a Silence non risponde: {err}") from err
        if http >= 500 or http == 429:
            raise ErroreRete(f"L'accesso a Silence ha un guasto: HTTP {http}")
        try:
            corpo = json.loads(testo) if testo else {}
        except ValueError:
            corpo = {}
        if not isinstance(corpo, dict):
            corpo = {}
        if http >= 400:
            errore = corpo.get("error")
            motivo = str(errore.get("message") if isinstance(errore, dict) else errore or f"HTTP {http}")
            if motivo.startswith("TOO_MANY_ATTEMPTS"):
                raise ErroreRete("Silence chiede di aspettare: troppi tentativi d'accesso")
            raise _Rifiutato(motivo)
        return corpo

    def _conserva(self, token: Any, refresh: Any, durata: Any) -> None:
        try:
            secondi = int(durata)
        except (TypeError, ValueError):
            secondi = 3600
        self.token = {
            "access_token": str(token),
            "refresh_token": str(refresh or self.token.get("refresh_token") or ""),
            "scade": (datetime.now(UTC) + timedelta(seconds=secondi)).isoformat(),
        }
        if self._salva:
            self._salva(dict(self.token))

    async def _entra(self) -> None:
        """Da capo, con l'email e la password."""
        corpo = {"email": self.email, "password": self._password, "returnSecureToken": True}
        try:
            r = await self._google(self.accesso, json=corpo)
        except _Rifiutato as err:
            if any(str(err).startswith(pezzo) for pezzo in _NON_SEI_TU):
                raise ErroreCredenziali("Silence rifiuta l'email o la password") from err
            raise ErroreApi("accesso a Silence", str(err), "l'accesso è stato rifiutato") from err
        if not r.get("idToken"):
            raise ErroreApi("accesso a Silence", None, "nessun token nella risposta")
        self._conserva(r["idToken"], r.get("refreshToken"), r.get("expiresIn"))

    async def _rinnova(self) -> None:
        if self.token.get("refresh_token"):
            modulo = {"grant_type": "refresh_token", "refresh_token": str(self.token["refresh_token"])}
            try:
                r = await self._google(self.rinnovo, data=modulo)
            except _Rifiutato as err:
                _LOGGER.debug("Il refresh token di Silence non vale più (%s): si rientra", err)
            else:
                if r.get("id_token"):
                    self._conserva(r["id_token"], r.get("refresh_token"), r.get("expires_in"))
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

    async def _scooter(self, ripeti: bool = True) -> list[Any]:
        if self._ultima and time.monotonic() - self._ultima[0] < _FRESCA:
            return self._ultima[1]
        intestazioni = {"Authorization": f"Bearer {await self._token_valido()}", "Accept": "application/json"}
        try:
            async with self._http.get(
                f"{self.api}{P_SCOOTER}", params=_PARAMETRI, headers=intestazioni, timeout=_TIMEOUT
            ) as r:
                http = r.status
                testo = await r.text()
        except (aiohttp.ClientError, TimeoutError, OSError) as err:
            raise ErroreRete(f"Silence non risponde: {err}") from err
        if http >= 500 or http == 429:
            raise ErroreRete(f"Silence ha un guasto: HTTP {http}")
        if http in (401, 403):
            if not ripeti:
                raise ErroreCredenziali("Silence rifiuta il token")
            async with self._serratura:
                await self._rinnova()
            return await self._scooter(ripeti=False)
        if http >= 400:
            raise ErroreApi("elenco degli scooter", None, testo[:200], http)
        try:
            corpo = json.loads(testo) if testo else []
        except ValueError as err:
            raise ErroreRete("La risposta di Silence non si capisce") from err
        elenco = corpo if isinstance(corpo, list) else []
        self._ultima = (time.monotonic(), elenco)
        return elenco

    async def accedi(self) -> None:
        await self._token_valido()

    async def vetture(self) -> list[Vettura]:
        return [v for voce in await self._scooter() if (v := vettura_da(voce))]

    async def stato(self, v: Vettura) -> StatoVettura:
        for voce in await self._scooter():
            if telaio_di(voce) == v.vin:
                return interpreta(voce)
        raise ErroreApi("stato dello scooter", None, "lo scooter non è più nell'account")


__all__ = ["ACCESSO_URL", "API", "CHIAVE", "ID", "NOME", "RINNOVO_URL", "ClienteSilence", "comandi_di"]
