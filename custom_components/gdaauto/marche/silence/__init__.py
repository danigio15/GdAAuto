"""Silence: gli scooter elettrici Silence (e la Seat MÓ), dal cloud dell'app.

Si entra con l'account dell'app Silence (email e password) e si leggono tutti
gli scooter dell'account: batteria, autonomia, chilometri, ricarica,
antifurto e posizione. I comandi restano all'app.

Non è stato provato contro un account vero.
"""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from ..base import ACCESSO_CAMPI, Accesso, Campo
from .cliente import ID, NOME, ClienteSilence, comandi_di

ACCESSO = ACCESSO_CAMPI

CAMPI = (
    Campo("email"),
    Campo("password", segreto=True),
)

NOTA = {
    "it": (
        "Le stesse credenziali dell'app Silence (vale anche per la Seat MÓ). Si leggono tutti gli scooter "
        "dell'account: batteria, autonomia, chilometri, ricarica, antifurto e posizione. I comandi restano "
        "all'app: questa marca si legge soltanto. Serve il servizio di connettività dello scooter attivo."
    ),
    "en": (
        "The same credentials as the Silence app (it also covers the Seat MÓ). Every scooter on the account "
        "is read: battery, range, odometer, charging, alarm and location. Commands stay in the app: this "
        "brand is read-only. The scooter's connectivity service must be active."
    ),
}

VUOLE_PIN = False
SENZA_COMANDI = True
#: Ogni lettura può chiedere allo scooter dati freschi: un quarto d'ora basta.
INTERVALLO_MINUTI = 15
INTERVALLO_IN_MOTO_SECONDI = 120

CONF_EMAIL = "email"
CONF_PASSWORD = "password"
CONF_TOKEN = "token"


async def prova_accesso(hass: HomeAssistant, dati: dict[str, Any]) -> Accesso:
    """Entra davvero ed elenca gli scooter; i token si salvano con le credenziali."""
    email = str(dati[CONF_EMAIL]).strip()
    cliente = ClienteSilence(async_get_clientsession(hass), email, str(dati[CONF_PASSWORD]))
    await cliente.accedi()
    vetture = await cliente.vetture()
    salvati = {**dati, CONF_EMAIL: email, CONF_TOKEN: dict(cliente.token)}
    return Accesso(dati=salvati, vetture=vetture, unique_id=f"{ID}_{email.lower()}", titolo=f"{NOME} · {email}")


async def crea_da_voce(hass: HomeAssistant, entry: ConfigEntry, _cartella: str) -> ClienteSilence:
    @callback
    def salva(token: dict[str, Any]) -> None:
        hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_TOKEN: token})

    return ClienteSilence(
        async_get_clientsession(hass),
        entry.data[CONF_EMAIL],
        entry.data[CONF_PASSWORD],
        entry.data.get(CONF_TOKEN) or {},
        salva,
    )


__all__ = [
    "ACCESSO",
    "CAMPI",
    "ID",
    "INTERVALLO_IN_MOTO_SECONDI",
    "INTERVALLO_MINUTI",
    "NOME",
    "NOTA",
    "SENZA_COMANDI",
    "VUOLE_PIN",
    "ClienteSilence",
    "comandi_di",
    "crea_da_voce",
    "prova_accesso",
]
