"""Zontes: le moto col modulo 4G, dal cloud dell'app.

Si entra con l'account dell'app Zontes e si leggono tutte le moto
dell'account: serbatoio, autonomia, chilometri, batteria a 12 V, pressione
delle gomme e posizione. Chiudere e aprire restano all'app.

Vale solo per le moto che l'app vede **anche da lontano**: quelle col modulo
4G montato e acceso. Una Zontes che parla con l'app solo col Bluetooth, da
vicino, non manda niente a nessun cloud, e qui non arriva niente.

Il protocollo viene da chi ha studiato l'app (vedi RINGRAZIAMENTI.md) e non è
stato provato contro un account vero.
"""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from ..base import ACCESSO_CAMPI, Accesso, Campo
from .cliente import ID, NOME, ClienteZontes, comandi_di

ACCESSO = ACCESSO_CAMPI

CAMPI = (
    Campo("username"),
    Campo("password", segreto=True),
)

NOTA = {
    "it": (
        "L'account dell'app Zontes (di solito il numero di telefono) e la sua password. Funziona solo con le "
        "moto che l'app vede anche da lontano, col modulo 4G acceso: se la tua parla con l'app solo da vicino, "
        "col Bluetooth, qui non arriva niente. Si leggono serbatoio, autonomia, chilometri, batteria a 12 V, "
        "gomme e posizione; chiudere e aprire restano all'app. Zontes tiene una sessione sola per account: "
        "entrando da qui l'app sul telefono può chiederti di rientrare. Meglio un secondo account a cui, "
        "dall'app, hai dato la moto in uso."
    ),
    "en": (
        "Your Zontes app account (usually the phone number) and its password. It only works with bikes the "
        "app can see from far away, with the 4G module active: if yours talks to the app only nearby, over "
        "Bluetooth, nothing arrives here. Fuel, range, odometer, 12 V battery, tyres and location are read; "
        "locking and unlocking stay in the app. Zontes keeps a single session per account: signing in here "
        "may make the phone app ask you to sign in again. A second account you shared the bike with, from "
        "the app, is the better choice."
    ),
}

VUOLE_PIN = False
#: Si legge soltanto: nelle opzioni non c'è niente da accendere.
SENZA_COMANDI = True
#: Una moto ferma in garage non cambia: ogni dieci minuti basta.
INTERVALLO_MINUTI = 10
#: In marcia il cloud riceve la posizione più spesso.
INTERVALLO_IN_MOTO_SECONDI = 60

CONF_UTENTE = "username"
CONF_PASSWORD = "password"
CONF_TOKEN = "token"


async def prova_accesso(hass: HomeAssistant, dati: dict[str, Any]) -> Accesso:
    """Entra davvero ed elenca le moto; i token si salvano con le credenziali."""
    utente = str(dati[CONF_UTENTE]).strip()
    cliente = ClienteZontes(async_get_clientsession(hass), utente, str(dati[CONF_PASSWORD]))
    await cliente.accedi()
    vetture = await cliente.vetture()
    salvati = {**dati, CONF_UTENTE: utente, CONF_TOKEN: dict(cliente.token)}
    return Accesso(dati=salvati, vetture=vetture, unique_id=f"{ID}_{utente.lower()}", titolo=f"{NOME} · {utente}")


async def crea_da_voce(hass: HomeAssistant, entry: ConfigEntry, _cartella: str) -> ClienteZontes:
    @callback
    def salva(token: dict[str, Any]) -> None:
        hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_TOKEN: token})

    return ClienteZontes(
        async_get_clientsession(hass),
        entry.data[CONF_UTENTE],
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
    "ClienteZontes",
    "comandi_di",
    "crea_da_voce",
    "prova_accesso",
]
