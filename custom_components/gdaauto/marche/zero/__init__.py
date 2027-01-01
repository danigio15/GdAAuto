"""Zero Motorcycles: le moto elettriche Zero, dal cloud della loro app.

Si entra con l'utente e la password dell'app Zero e si leggono tutte le moto
dell'account: batteria, chilometri, ricarica, batteria a 12 V, quadro e
posizione. Il cloud non dà l'autonomia e non ha comandi.

Non è stato provato contro un account vero.
"""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from ..base import ACCESSO_CAMPI, Accesso, Campo
from .cliente import ID, NOME, ClienteZero, comandi_di

ACCESSO = ACCESSO_CAMPI

CAMPI = (
    Campo("username"),
    Campo("password", segreto=True),
)

NOTA = {
    "it": (
        "L'utente e la password dell'app Zero Motorcycles. Si leggono tutte le moto dell'account: batteria, "
        "chilometri, ricarica, batteria a 12 V, quadro e posizione. Il cloud delle Zero non dice l'autonomia "
        "e non ha comandi: questa marca si legge soltanto. Serve la moto col modulo cellulare attivo."
    ),
    "en": (
        "Your Zero Motorcycles app username and password. Every bike on the account is read: battery, "
        "odometer, charging, 12 V battery, ignition and location. The Zero cloud reports no range and has "
        "no commands: this brand is read-only. The bike needs its cellular module active."
    ),
}

VUOLE_PIN = False
SENZA_COMANDI = True
INTERVALLO_MINUTI = 10
INTERVALLO_IN_MOTO_SECONDI = 120

CONF_UTENTE = "username"
CONF_PASSWORD = "password"


async def prova_accesso(hass: HomeAssistant, dati: dict[str, Any]) -> Accesso:
    """Entra davvero ed elenca le moto."""
    utente = str(dati[CONF_UTENTE]).strip()
    cliente = ClienteZero(async_get_clientsession(hass), utente, str(dati[CONF_PASSWORD]))
    vetture = await cliente.vetture()
    salvati = {**dati, CONF_UTENTE: utente}
    return Accesso(dati=salvati, vetture=vetture, unique_id=f"{ID}_{utente.lower()}", titolo=f"{NOME} · {utente}")


async def crea_da_voce(hass: HomeAssistant, entry: ConfigEntry, _cartella: str) -> ClienteZero:
    return ClienteZero(async_get_clientsession(hass), entry.data[CONF_UTENTE], entry.data[CONF_PASSWORD])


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
    "ClienteZero",
    "comandi_di",
    "crea_da_voce",
    "prova_accesso",
]
