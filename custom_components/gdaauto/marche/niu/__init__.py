"""NIU: gli scooter elettrici, dal cloud dell'app NIU.

Si entra con l'account dell'app (email e password) e si leggono tutti gli
scooter dell'account: batteria, autonomia, chilometri, ricarica, quadro e
posizione. NIU non apre comandi alle app di terzi: si legge soltanto.

Il cloud tiene i dati che lo scooter gli manda da solo: leggerli non lo
sveglia. Non è stato provato contro un account vero.
"""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from ..base import ACCESSO_CAMPI, Accesso, Campo
from .cliente import ID, NOME, ClienteNiu, comandi_di

ACCESSO = ACCESSO_CAMPI

CAMPI = (
    Campo("email"),
    Campo("password", segreto=True),
)

NOTA = {
    "it": (
        "Le stesse credenziali dell'app NIU. Si leggono tutti gli scooter dell'account: batteria, autonomia, "
        "chilometri, ricarica, quadro e posizione. NIU non apre comandi alle app di terzi: questa marca si "
        "legge soltanto. Serve lo scooter con la SIM attiva, quello che l'app vede anche da lontano."
    ),
    "en": (
        "The same credentials as the NIU app. Every scooter on the account is read: battery, range, odometer, "
        "charging, ignition and location. NIU offers no remote commands to third-party apps: this brand is "
        "read-only. The scooter needs its SIM active, the one the app can see from far away."
    ),
}

VUOLE_PIN = False
SENZA_COMANDI = True
INTERVALLO_MINUTI = 10
#: In marcia o in carica, ogni due minuti: il passo con cui il cloud ne sa di più.
INTERVALLO_IN_MOTO_SECONDI = 120

CONF_EMAIL = "email"
CONF_PASSWORD = "password"
CONF_TOKEN = "token"


async def prova_accesso(hass: HomeAssistant, dati: dict[str, Any]) -> Accesso:
    """Entra davvero ed elenca gli scooter; i token si salvano con le credenziali."""
    email = str(dati[CONF_EMAIL]).strip()
    cliente = ClienteNiu(async_get_clientsession(hass), email, str(dati[CONF_PASSWORD]))
    await cliente.accedi()
    vetture = await cliente.vetture()
    salvati = {**dati, CONF_EMAIL: email, CONF_TOKEN: dict(cliente.token)}
    return Accesso(dati=salvati, vetture=vetture, unique_id=f"{ID}_{email.lower()}", titolo=f"{NOME} · {email}")


async def crea_da_voce(hass: HomeAssistant, entry: ConfigEntry, _cartella: str) -> ClienteNiu:
    @callback
    def salva(token: dict[str, Any]) -> None:
        hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_TOKEN: token})

    return ClienteNiu(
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
    "ClienteNiu",
    "comandi_di",
    "crea_da_voce",
    "prova_accesso",
]
