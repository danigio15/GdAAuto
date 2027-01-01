"""Il filo col cloud dell'app Zontes (le moto col modulo 4G).

Il cloud è quello dell'app per il mercato cinese, che è dove le Zontes escono
col modulo 4G acceso: un servizio REST con una busta ``{"code", "msg",
"data"}``.

- **Entrare**: ``POST /auth/oauth2/token`` con un modulo (``usercode``,
  ``password`` in chiaro dentro il TLS, ``grant_type=password``, ``sys=209``,
  ``lang``, ``brand``). Risponde ``accessToken`` e ``refreshToken``.
- **Rinnovare**: lo stesso indirizzo con ``grant_type=refresh_token``. Zontes
  tiene **una sessione sola per account**: rientrare con la password butta
  fuori l'app sul telefono, quindi qui si rinnova finché si può e si rientra
  solo quando il rinnovo è rifiutato.
- **Leggere**: ``GET`` con l'intestazione ``X-Token``. ``getMyMotorList``
  elenca le moto, ``getHomeData`` dice il cruscotto e la posizione.

Chiudere e aprire passano da un altro canale (una porta TCP con chiavi che
stanno dentro l'app e cambiano con le versioni): GdAAuto non lo parla, e
Zontes si legge soltanto.

Gli indirizzi, i nomi dei campi e le tarature vengono dalla documentazione
di evoking6/zontes-app (licenza MIT) e, solo come fatti, da
cdcp998/Zontes_Motorcycle-ha (GPL-3.0) e shiqixiaoyao/ZontesRider: vedi
RINGRAZIAMENTI.md. Il codice è scritto da capo per ``aiohttp``.

**Non è stato provato contro un account vero.** Chi ha studiato l'app più
nuova dice che l'accesso si sta spostando su un'altra porta (un gateway
firmato): se il cloud rifiuta questo accesso, GdAAuto lo dice per quello che
è, e non come una password sbagliata.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import json
import logging
from typing import Any

import aiohttp

from ...vettura import StatoVettura, Vettura
from ..errori import ErroreApi, ErroreCredenziali, ErroreRete
from .dati import ID, interpreta, vettura_da

_LOGGER = logging.getLogger(__name__)

NOME = "Zontes"

#: La porta 8081 è quella giusta: sulla 443 questo servizio non risponde.
BASE = "https://www.ifino.com:8081/zontespkeapp/api"

P_TOKEN = "/auth/oauth2/token"
P_MOTO = "/pkeapp/motor/getMyMotorList"
P_STATO = "/pkeapp/gx/pke/carData/getHomeData"

#: Quello che l'app dice di sé a ogni accesso.
_SISTEMA = "209"
_LINGUA = "CH"
_MARCHIO = "升仕"
_INTESTAZIONI = {"User-Agent": "okhttp/4.9.3", "Accept": "application/json"}

_TIMEOUT = aiohttp.ClientTimeout(total=30)

#: Pezzi dei messaggi con cui il cloud dice «account o password sbagliati».
_NON_SEI_TU = ("密码", "未注册", "不存在", "账号", "用户名")
#: E quelli con cui dice «questo token non vale più».
_TOKEN_SCADUTO = ("token", "过期", "重新登录", "未登录")
#: «Richiesta non ammessa»: il cloud non accetta più l'accesso da questa porta.
_PORTA_CHIUSA = "非法请求"


def comandi_di(_v: Vettura) -> set[str]:
    """Chiudere e aprire passano da un canale che GdAAuto non parla."""
    return set()


class _Rifiutato(Exception):
    """Il cloud ha detto di no a un token: per il rinnovo vuol dire «rientra»."""


class ClienteZontes:
    def __init__(
        self,
        sessione_http: aiohttp.ClientSession,
        utente: str,
        password: str,
        token: dict[str, Any] | None = None,
        salva: Callable[[dict[str, Any]], None] | None = None,
        *,
        base: str | None = None,
    ) -> None:
        self._http = sessione_http
        self.utente = utente.strip()
        self._password = password
        self.token: dict[str, Any] = dict(token or {})
        self._salva = salva
        self.base = (base or BASE).rstrip("/")
        self._serratura = asyncio.Lock()

    # --- entrare ----------------------------------------------------------------

    async def _modulo_token(self, campi: dict[str, str]) -> dict[str, Any]:
        """Un giro sull'indirizzo dei token: la busta, già letta."""
        dati = {**campi, "sys": _SISTEMA, "lang": _LINGUA, "brand": _MARCHIO}
        try:
            async with self._http.post(
                f"{self.base}{P_TOKEN}", data=dati, headers=_INTESTAZIONI, timeout=_TIMEOUT
            ) as r:
                http = r.status
                testo = await r.text()
        except (aiohttp.ClientError, TimeoutError, OSError) as err:
            raise ErroreRete(f"Zontes non risponde: {err}") from err
        if http >= 500:
            raise ErroreRete(f"L'accesso a Zontes ha un guasto: HTTP {http}")
        try:
            busta = json.loads(testo) if testo else {}
        except ValueError:
            busta = {}
        if not isinstance(busta, dict):
            busta = {}
        return {"http": http, **busta}

    def _prendi_token(self, busta: dict[str, Any]) -> bool:
        dati = busta.get("data")
        if not isinstance(dati, dict) or not dati.get("accessToken"):
            return False
        self.token = {
            "access_token": str(dati["accessToken"]),
            "refresh_token": str(dati.get("refreshToken") or self.token.get("refresh_token") or ""),
        }
        if self._salva:
            self._salva(dict(self.token))
        return True

    async def _entra(self) -> None:
        """Da capo, con l'account e la password. Butta fuori l'app sul telefono."""
        busta = await self._modulo_token(
            {"usercode": self.utente, "password": self._password, "grant_type": "password"}
        )
        if self._prendi_token(busta):
            return
        http, codice = busta["http"], busta.get("code")
        messaggio = str(busta.get("msg") or busta.get("message") or "")
        if _PORTA_CHIUSA in messaggio or str(codice) == "4000":
            raise ErroreApi(
                "accesso a Zontes",
                codice,
                "il cloud non accetta più l'accesso da qui: l'app nuova entra da un'altra porta",
                http,
            )
        if any(pezzo in messaggio for pezzo in _NON_SEI_TU) or http in (401, 403):
            raise ErroreCredenziali(f"Zontes rifiuta l'account o la password: {messaggio or f'HTTP {http}'}")
        raise ErroreApi("accesso a Zontes", codice, messaggio or "nessun token nella risposta", http)

    async def _rinnova(self) -> None:
        """Col refresh token, che non disturba il telefono; se non vale più, si rientra."""
        if self.token.get("refresh_token"):
            busta = await self._modulo_token(
                {"grant_type": "refresh_token", "refresh_token": str(self.token["refresh_token"])}
            )
            if self._prendi_token(busta):
                return
            _LOGGER.debug("Il refresh token di Zontes non vale più (%s): si rientra", busta.get("msg"))
        await self._entra()

    async def _token_valido(self) -> str:
        async with self._serratura:
            if not self.token.get("access_token"):
                await self._entra()
            return str(self.token["access_token"])

    # --- leggere ------------------------------------------------------------------

    async def _chiedi(self, cosa: str, percorso: str, parametri: dict[str, str], ripeti: bool = True) -> Any:
        intestazioni = {**_INTESTAZIONI, "X-Token": await self._token_valido()}
        try:
            async with self._http.get(
                f"{self.base}{percorso}", params=parametri, headers=intestazioni, timeout=_TIMEOUT
            ) as r:
                http = r.status
                testo = await r.text()
        except (aiohttp.ClientError, TimeoutError, OSError) as err:
            raise ErroreRete(f"{cosa}: Zontes non risponde: {err}") from err
        if http >= 500:
            raise ErroreRete(f"{cosa}: Zontes ha un guasto: HTTP {http}")
        try:
            busta = json.loads(testo) if testo else {}
        except ValueError as err:
            if http not in (401, 403):
                raise ErroreRete(f"{cosa}: la risposta di Zontes non si capisce") from err
            busta = {}
        if not isinstance(busta, dict):
            raise ErroreRete(f"{cosa}: la risposta di Zontes non si capisce")
        codice = busta.get("code")
        messaggio = str(busta.get("msg") or busta.get("message") or "")
        scaduto = (
            http in (401, 403)
            or str(codice) in ("401", "403")
            or (str(codice) != "200" and any(pezzo in messaggio.lower() for pezzo in _TOKEN_SCADUTO))
        )
        if scaduto:
            if not ripeti:
                raise ErroreCredenziali(f"{cosa}: Zontes rifiuta il token")
            # Una sessione sola per account: l'app sul telefono è rientrata e ha
            # chiuso la nostra. Si rinnova (o si rientra) e si riprova una volta.
            async with self._serratura:
                await self._rinnova()
            return await self._chiedi(cosa, percorso, parametri, ripeti=False)
        if http >= 400 or str(codice) != "200":
            raise ErroreApi(cosa, codice, messaggio or testo[:200], http)
        return busta.get("data")

    async def accedi(self) -> None:
        await self._token_valido()

    async def vetture(self) -> list[Vettura]:
        elenco = await self._chiedi("elenco delle moto", P_MOTO, {"source": "myList"})
        if not isinstance(elenco, list):
            return []
        viste: dict[str, Vettura] = {}
        for voce in elenco:
            if (v := vettura_da(voce)) and v.vin not in viste:
                viste[v.vin] = v
        return list(viste.values())

    async def stato(self, v: Vettura) -> StatoVettura:
        pke = str(v.extra.get("pke") or v.vin)
        # Il cloud ha letto questo nome scritto in due modi: si mandano tutti e due.
        dati = await self._chiedi("stato della moto", P_STATO, {"pkecode": pke, "pkeCode": pke})
        return interpreta(dati)


__all__ = ["BASE", "ID", "NOME", "ClienteZontes", "comandi_di"]
