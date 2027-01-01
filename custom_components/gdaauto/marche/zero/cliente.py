"""Il filo col cloud delle Zero Motorcycles.

Il cloud delle Zero (quello dell'app, ``mongol.brono.com``) è un indirizzo
solo, senza token: a ogni richiesta si mandano l'utente e la password
dell'app nei parametri, dentro il TLS, con il comando che si vuole.

- ``commandname=get_units``: le moto dell'account;
- ``commandname=get_last_transmit&unitnumber=…``: l'ultima trasmissione.

Sono letture del cloud: la moto non si sveglia. Comandi non ce ne sono.

L'indirizzo, i comandi e i nomi dei campi vengono da evcc-io/evcc (MIT) e da
hanscappelle/zero-motorcycles-integration (MIT): vedi RINGRAZIAMENTI.md. Il
codice è scritto da capo per ``aiohttp``. Non è stato provato contro un
account vero.
"""

from __future__ import annotations

import json
from typing import Any

import aiohttp

from ...vettura import StatoVettura, Vettura
from ..errori import ErroreApi, ErroreCredenziali, ErroreRete
from .dati import ID, interpreta, vettura_da

NOME = "Zero Motorcycles"

API = "https://mongol.brono.com/mongol/api.php"

_TIMEOUT = aiohttp.ClientTimeout(total=30)


def comandi_di(_v: Vettura) -> set[str]:
    """Il cloud delle Zero si legge soltanto."""
    return set()


class ClienteZero:
    def __init__(
        self,
        sessione_http: aiohttp.ClientSession,
        utente: str,
        password: str,
        *,
        api: str | None = None,
    ) -> None:
        self._http = sessione_http
        self.utente = utente.strip()
        self._password = password
        self.api = api or API

    async def _chiedi(self, cosa: str, comando: str, **altri: str) -> list[Any]:
        parametri = {
            "commandname": comando,
            "format": "json",
            "user": self.utente,
            "pass": self._password,
            **altri,
        }
        try:
            async with self._http.get(self.api, params=parametri, timeout=_TIMEOUT) as r:
                http = r.status
                testo = await r.text()
        except (aiohttp.ClientError, TimeoutError, OSError) as err:
            # Nell'errore di aiohttp c'è l'indirizzo, e nell'indirizzo la password:
            # si dice solo che tipo di errore è.
            raise ErroreRete(f"{cosa}: il cloud delle Zero non risponde ({type(err).__name__})") from None
        if http >= 500:
            raise ErroreRete(f"{cosa}: il cloud delle Zero ha un guasto: HTTP {http}")
        if http in (401, 403):
            raise ErroreCredenziali("Il cloud delle Zero rifiuta l'utente o la password")
        try:
            corpo = json.loads(testo) if testo.strip() else []
        except ValueError as err:
            raise ErroreRete(f"{cosa}: la risposta del cloud delle Zero non si capisce") from err
        if isinstance(corpo, dict):
            # Un oggetto al posto della lista è un rifiuto: ``{"error": "…"}``.
            errore = str(corpo.get("error") or corpo.get("Error") or "")
            if errore:
                raise ErroreCredenziali(f"Il cloud delle Zero rifiuta l'accesso: {errore}")
            raise ErroreApi(cosa, None, testo[:200], http)
        if http >= 400 or not isinstance(corpo, list):
            raise ErroreApi(cosa, None, testo[:200], http)
        return corpo

    async def accedi(self) -> None:
        await self._chiedi("accesso", "get_units")

    async def vetture(self) -> list[Vettura]:
        elenco = await self._chiedi("elenco delle moto", "get_units")
        return [v for voce in elenco if (v := vettura_da(voce, sola=len(elenco) == 1))]

    async def stato(self, v: Vettura) -> StatoVettura:
        unita = str(v.extra.get("unita") or v.vin)
        voci = await self._chiedi("stato della moto", "get_last_transmit", unitnumber=unita)
        return interpreta(voci[0] if voci else {})


__all__ = ["API", "ID", "NOME", "ClienteZero", "comandi_di"]
