"""SEAT e CUPRA dal portale dati europeo: i file, il login contro un portale finto, e il flusso in HA."""

from __future__ import annotations

import base64
from collections.abc import AsyncGenerator, Iterator
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
import io
import json
from typing import Any
from unittest.mock import patch
from urllib.parse import quote
import zipfile

import aiohttp
from aiohttp import web
from homeassistant import config_entries
from homeassistant.components.diagnostics import REDACTED
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.gdaauto import diagnostics
from custom_components.gdaauto.altri_dati import TUTTI
from custom_components.gdaauto.const import CONF_FONTE, CONF_MARCA, CONF_MARCHIO, DOMAIN, FONTE_CLOUD
from custom_components.gdaauto.marche import seat_cupra
from custom_components.gdaauto.marche.base import ACCESSO_CAMPI, ACCESSO_CODICE_BROWSER
from custom_components.gdaauto.marche.catalogo import PER_ID
from custom_components.gdaauto.marche.errori import ErroreApi, ErroreCredenziali, ErroreRete
from custom_components.gdaauto.marche.seat_cupra import (
    portale_accesso as modulo_accesso,
    portale_cliente as modulo_cliente,
    portale_dati as D,
)
from custom_components.gdaauto.marche.seat_cupra.portale_accesso import (
    CLIENT_ID,
    AccessoPortale,
    controlla_rimando,
    leggi_pagina,
    modello_della_pagina,
)
from custom_components.gdaauto.marche.seat_cupra.portale_cliente import ClientePortale
from custom_components.gdaauto.marche.seat_cupra.portale_dati import (
    consegna_da,
    in_ordine,
    interpreta,
    quando_da_nome,
    si_puo_leggere,
    vettura_da,
)
from custom_components.gdaauto.vettura import StatoRicarica, Vettura

EMAIL = "Guido@Esempio.it"
PASSWORD = "segreta"
TELAIO = "VSSZZZK10PP000001"
ALTRO_TELAIO = "VSSZZZK10PP000002"

# --- i file, come li consegna il portale ---------------------------------------------


def _voce(chiave: str, valore: Any, nome: str = "") -> dict[str, Any]:
    return {"key": chiave, "value": str(valore), "dataFieldName": nome, "timestampUtc": "2026-10-30T08:14:50Z"}


def _file(*voci: dict[str, Any], zippato: bool = True, dentro: str = "") -> bytes:
    testo = json.dumps({"Data": list(voci)}).encode()
    if not zippato:
        return testo
    pacco = io.BytesIO()
    with zipfile.ZipFile(pacco, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(dentro or "dati.json", testo)
    return pacco.getvalue()


def _nome(ora: str, telaio: str = TELAIO) -> str:
    return f"{telaio}_{ora}.zip"


#: Un'elettrica ferma in garage, chiusa, col cavo staccato.
FERMA = (
    _voce(D.K_BATTERIA, 72, "state_of_charge"),
    _voce(D.K_AUTONOMIA_ELETTRICA, 310, "cruising_range_electric"),
    _voce(D.K_AUTONOMIA_PRIMO_MOTORE, 310, "cruising_range_primary_engine"),
    _voce(D.K_UNITA_DISTANZA, "KM", "unit"),
    _voce(D.K_CHILOMETRI[0], 18432, "mileage"),
    _voce(D.K_FUORI_DECIMI_KELVIN, 2855, "outside_temperature"),
    _voce(D.K_BATTERIA_12V, "12.4", "boardnetBatteryVoltageIndication"),
    _voce(D.K_FRENO, "1", "parking_brake"),
    _voce(D.K_LATITUDINE, 41900000, "latitude"),
    _voce(D.K_LONGITUDINE, 12500000, "longitude"),
    _voce(D.K_CHIUSA[1], "true", "locked"),
    _voce(D.K_PORTIERE[0], "3", "open_state_front_left_door"),
    _voce(D.K_PORTIERE[1], "0", "open_state_rear_left_door"),
    _voce(D.K_BAGAGLIAIO, "3", "open_state_tailgate"),
    _voce(D.K_FINESTRINI[0], "3", "state_front_left_door_window_lifter"),
    _voce(D.K_FINESTRINI[4], "0", "state_sunroof_motor_hood_1"),
    _voce(D.K_RICARICA, "readyForCharging", "charging_state"),
    _voce(D.K_CAVO[0], "disconnected", "plug_state"),
    _voce(D.K_CONSUMO_MEDIO, 168, "long_term_data_average_electr_engine_consumption"),
    _voce(D.K_COFANO, "3", "open_state_bonnet"),
    _voce(D.K_TAGLIANDO_KM, "-12000", "maintenance_interval_distance_to_inspection"),
    _voce("00000000-aaaa-bbbb-cccc-000000000001", "7", "campo_che_non_conosciamo"),
)

#: La stessa, un quarto d'ora dopo, in carica: il file porta solo quello che è cambiato.
IN_CARICA = (
    _voce(D.K_BATTERIA, 74, "state_of_charge"),
    _voce(D.K_RICARICA, "charging", "charging_state"),
    _voce(D.K_POTENZA_RICARICA, 110, "charging_power"),
    _voce(D.K_TEMPO_RICARICA, 95, "remaining_charging_time"),
    _voce(D.K_CAVO[0], "connected", "plug_state"),
    _voce("00000000-aaaa-bbbb-cccc-000000000009", "manuale", "qualcosa_in_piu"),
)

#: Un'ibrida alla spina, con le distanze in miglia e una portiera aperta.
IBRIDA = (
    _voce(D.K_BATTERIA, 40),
    _voce(D.K_SERBATOIO[0], 55, "fuel_level_current_level"),
    _voce(D.K_AUTONOMIA_PRIMO_MOTORE, 300),
    _voce(D.K_AUTONOMIA_SECONDO_MOTORE, 20),
    _voce(D.K_AUTONOMIA_TOTALE, 320),
    _voce(D.K_UNITA_DISTANZA, "MILES"),
    _voce(D.K_CHILOMETRI[1], 10000, "mileage_value"),
    _voce(D.K_FUORI_GRADI[0], "-3.5"),
    _voce(D.K_SERRATURE[0], "2"),
    _voce(D.K_SERRATURE[1], "3"),
    _voce(D.K_PORTIERE[0], "3"),
    _voce(D.K_PORTIERE[2], "2"),
    _voce(D.K_FINESTRINI[0], "3"),
    _voce(D.K_FINESTRINI[1], "2"),
    _voce(D.K_TEMPO_RICARICA, 65535),
)


def _consegna(voci: tuple[dict[str, Any], ...], ora: str = "20261030081500") -> D.Consegna:
    consegna = consegna_da(_nome(ora), _file(*voci))
    assert consegna is not None
    return consegna


def test_un_elettrica_ferma_in_garage() -> None:
    s = interpreta([_consegna(FERMA)])
    assert (s.batteria, s.autonomia_km, s.odometro_km) == (72, 310, 18432)
    # Decimi di kelvin: 285,5 K sono 12,35 °C, arrotondati a un decimale.
    assert s.temperatura_esterna_c == 12.4
    assert s.batteria_servizio_v == 12.4
    assert s.freno_stazionamento is True
    assert (s.latitudine, s.longitudine, s.posizione_con_segno) == (41.9, 12.5, True)
    assert s.chiusa is True
    # «3» è chiuso; «0» e «1» sono «non c'è» e «non si sa», e non contano.
    assert s.portiere_aperte is False and s.bagagliaio_aperto is False and s.finestrini_aperti is False
    assert s.stato_ricarica == StatoRicarica.NON_IN_CARICA and s.cavo_collegato is False
    assert s.potenza_ricarica_diretta_kw is None and s.tempo_ricarica_min is None
    assert s.consumo_medio_kwh_100km == 16.8
    # L'ora è quella del nome del file, in UTC.
    assert s.letto == datetime(2026, 10, 30, 8, 15, tzinfo=UTC)
    # Non è un'ibrida: niente serbatoio.
    assert s.carburante_percento is None and s.autonomia_carburante_km is None
    # Dei campi che non si leggono restano i nomi, non i valori.
    assert s.grezzo == {"portale": {"campi": len(FERMA), "altri": ["campo_che_non_conosciamo"]}}


def test_quello_che_dura_si_tiene_quello_che_cambia_no() -> None:
    prima, dopo = _consegna(FERMA, "20261030081500"), _consegna(IN_CARICA, "20261030083000")
    s = interpreta([dopo, prima])
    assert s.letto == datetime(2026, 10, 30, 8, 30, tzinfo=UTC)
    # La batteria è quella nuova; chilometri, posizione e serratura vengono dal file di prima.
    assert (s.batteria, s.odometro_km, s.latitudine, s.chiusa) == (74, 18432, 41.9, True)
    assert s.stato_ricarica == StatoRicarica.IN_CARICA and s.cavo_collegato is True
    assert (s.potenza_ricarica_diretta_kw, s.tempo_ricarica_min) == (11.0, 95)
    # All'incontrario: la ricarica di un file vecchio non vale per quello nuovo.
    s = interpreta([_consegna(FERMA[:5], "20261030090000"), dopo])
    assert s.stato_ricarica is None and s.cavo_collegato is None and s.potenza_ricarica_diretta_kw is None
    assert s.batteria == 72
    # E un file di più di un giorno prima non dice più niente.
    s = interpreta([_consegna(IN_CARICA, "20261101083000"), prima])
    assert s.batteria == 74 and s.odometro_km is None and s.latitudine is None


def test_un_ibrida_in_miglia_con_una_portiera_aperta() -> None:
    s = interpreta([_consegna(IBRIDA)])
    assert (s.batteria, s.carburante_percento) == (40, 55)
    # Il primo motore è quello a benzina, il secondo l'elettrico; le miglia diventano km.
    assert s.autonomia_carburante_km == 482.8 and s.autonomia_km == 32.2 and s.autonomia_totale_km == 515.0
    assert s.odometro_km == 16093.4
    assert s.temperatura_esterna_c == -3.5
    # Una serratura su due è aperta: l'auto non è chiusa.
    assert s.chiusa is False
    # Una portiera e un finestrino a «2» bastano: sono aperti.
    assert s.portiere_aperte is True and s.finestrini_aperti is True and s.bagagliaio_aperto is None
    # 65535 è «non si sa», e senza ricarica in corso il tempo non c'è.
    assert s.tempo_ricarica_min is None and s.stato_ricarica is None
    assert s.latitudine is None and s.posizione_con_segno is False


def test_un_auto_tutta_chiusa_non_risulta_aperta() -> None:
    """«Bagagliaio, portiere e finestrini sono chiusi»: per il portale chiuso è «3», aperto «2»."""
    chiusa = (
        *(_voce(k, "3") for k in D.K_PORTIERE),
        _voce(D.K_BAGAGLIAIO, "3", "open_state_tailgate"),
        *(_voce(k, "3") for k in D.K_FINESTRINI),
        *(_voce(k, "2") for k in D.K_SERRATURE),
    )
    s = interpreta([_consegna(chiusa)])
    assert (s.portiere_aperte, s.bagagliaio_aperto, s.finestrini_aperti) == (False, False, False)
    assert s.chiusa is True
    aperta = (_voce(D.K_BAGAGLIAIO, "2"), _voce(D.K_PORTIERE[3], "2"), _voce(D.K_FINESTRINI[4], "2"))
    s = interpreta([_consegna(aperta)])
    assert (s.portiere_aperte, s.bagagliaio_aperto, s.finestrini_aperti) == (True, True, True)
    # Una parola che non è né l'uno né l'altro resta «non si sa».
    s = interpreta([_consegna((_voce(D.K_BAGAGLIAIO, "true"), _voce(D.K_PORTIERE[0], "1")))])
    assert s.bagagliaio_aperto is None and s.portiere_aperte is None


def _scatola(**parametri: Any) -> str:
    """Un rapporto della centralina come lo mette il portale dentro un campo: JSON in base64."""
    rapporto = {
        "DiagnosticData": [
            {
                "DiagNodeStatus": "Success",
                "DataObjects": [
                    {
                        "Result": "Success",
                        "Values": [
                            {
                                "ParamShortName": "Param_DataRecor",
                                "Structure": [{"ParamShortName": k, "Value": str(v)} for k, v in parametri.items()],
                            }
                        ],
                    }
                ],
            }
        ]
    }
    return base64.b64encode(json.dumps(rapporto).encode()).decode()


def test_tutto_quello_che_il_portale_dice_in_piu() -> None:
    """«Ce ne sono molti di più»: cofano, tagliando, viaggi, la batteria da vicino, e il resto così com'è."""
    numeri = {nome: chiave for chiave, (nome, _, _, _) in D._NUMERI.items()}
    voci = (
        _voce(D.K_COFANO, "3", "open_state_bonnet"),
        _voce(D.K_TETTO, "2", "state_sunroof_motor_hood_1"),
        _voce(D.K_LUCI_POSIZIONE[0], "2", "parking_lights_state"),
        _voce(D.K_LUCI_POSIZIONE[1], "4", "parking_lights_left"),
        _voce(D.K_TAGLIANDO_KM, "-12000"),
        _voce(D.K_TAGLIANDO_GIORNI, "-210"),
        _voce(D.K_OLIO_KM, "-8000"),
        _voce(D.K_OLIO_GIORNI, "15"),
        _voce(numeri["ultimo_viaggio_distanza"], 24),
        _voce(numeri["ultimo_viaggio_durata"], 31),
        _voce(numeri["ultimo_viaggio_velocita_media"], 46),
        _voce(numeri["ultimo_viaggio_consumo"], 172),
        _voce(numeri["ultimo_viaggio_consumo_carburante"], 48),
        _voce(numeri["rifornimento_distanza"], 410),
        _voce(numeri["lungo_periodo_distanza"], 5300),
        _voce(numeri["consumo_medio_carburante"], 51),
        _voce(numeri["velocita_media"], 999),
        _voce(numeri["altitudine"], 120),
        _voce(numeri["direzione"], 270),
        _voce(numeri["olio"], "62.5"),
        _voce(numeri["autonomia_adblue"], 4200),
        _voce(numeri["temperatura_batteria_minima"], "18.5"),
        _voce(numeri["temperatura_batteria_massima"], "21"),
        _voce(numeri["carica_obiettivo"], 80),
        _voce(numeri["energia_caricata"], "6.4"),
        _voce(D.K_MODO_RICARICA[1], "manual"),
        _voce(D.K_TENSIONE, "352400 Unit_MilliVolt"),
        _voce(D.K_CORRENTE, "-12.5 Unit_Amper"),
        _voce(D.K_CAPACITA, 770),
        _voce(D.K_ENERGIA_RESIDUA, 385),
        _voce(D.K_BATTERIA_ALTRE[0], 50, "state_of_charge_2"),
        _voce(D.K_SCATOLA_12V, _scatola(Param_BatteStateOfCharg=86, Param_BatteVolta="12.6") + " Unit_None"),
        _voce(D.K_SCATOLA_ARIA, _scatola(Param_RelatHumid="64.0")),
        _voce("00000000-aaaa-bbbb-cccc-000000000001", "7", "campo_che_non_conosciamo"),
        _voce("00000000-aaaa-bbbb-cccc-000000000002", "acceso", "stato_di_qualcosa"),
        _voce("00000000-aaaa-bbbb-cccc-000000000003", "41900000", "last_known_latitude"),
        _voce("00000000-aaaa-bbbb-cccc-000000000004", "x" * 200, "una_scatola_che_non_si_apre"),
    )
    s = interpreta([_consegna(voci)])
    a = s.altri
    assert (a["cofano"], a["tetto"], a["luci_posizione"]) == (False, True, True)
    # Il portale li manda col segno meno finché mancano; uno già scaduto resta negativo.
    assert (a["tagliando_distanza"], a["tagliando_giorni"]) == (12000, 210)
    assert (a["cambio_olio_distanza"], a["cambio_olio_giorni"]) == (8000, -15)
    assert (a["ultimo_viaggio_distanza"], a["ultimo_viaggio_durata"], a["ultimo_viaggio_velocita_media"]) == (
        24,
        31,
        46,
    )
    # I consumi arrivano in decimi.
    assert (a["ultimo_viaggio_consumo"], a["ultimo_viaggio_consumo_carburante"]) == (17.2, 4.8)
    assert (a["rifornimento_distanza"], a["lungo_periodo_distanza"], a["consumo_medio_carburante"]) == (410, 5300, 5.1)
    # 999 km/h non è una velocità: non si dice.
    assert "velocita_media" not in a
    assert (a["altitudine"], a["direzione"], a["olio"], a["autonomia_adblue"]) == (120, 270, 62.5, 4200)
    assert (a["temperatura_batteria_minima"], a["temperatura_batteria_massima"]) == (18.5, 21)
    assert (a["carica_obiettivo"], a["energia_caricata"], a["modo_ricarica"]) == (80, 6.4, "manual")
    # La batteria da vicino va nei campi di sempre: millivolt in volt, decimi di kWh in kWh.
    assert (s.tensione_v, s.corrente_a) == (352.4, -12.5)
    assert (s.capacita_batteria_kwh, s.energia_residua_kwh) == (77.0, 38.5)
    # Senza una temperatura sua, quella della batteria è del modulo più freddo; e la carica ha più nomi.
    assert s.temperatura_batteria_c == 18.5 and s.batteria == 50
    # Dentro le scatole: la batteria a 12 V e l'umidità.
    assert (a["batteria_servizio_carica"], a["umidita_esterna"], s.batteria_servizio_v) == (86, 64, 12.6)
    # Il resto c'è tutto, col suo nome: meno la posizione e quello che non è un valore da leggere.
    assert a[TUTTI] == {"campo_che_non_conosciamo": "7", "stato_di_qualcosa": "acceso"}


def test_la_ricarica_detta_negli_altri_modi() -> None:
    voci = (
        _voce(D.K_RICARICA, "charging"),
        _voce(D.K_POTENZA_RICARICA_KW, "7.2"),
        _voce(D.K_TEMPO_RICARICA, 65535),
        _voce(D.K_TEMPO_RICARICA_ALTRI[0], "5400s"),
    )
    s = interpreta([_consegna(voci)])
    assert (s.potenza_ricarica_diretta_kw, s.tempo_ricarica_min) == (7.2, 90)
    s = interpreta([_consegna((_voce(D.K_RICARICA, "charging"), _voce(D.K_TEMPO_RICARICA_ALTRI[1], "45 min")))])
    assert s.tempo_ricarica_min == 45
    # Una scatola rotta, o di una centralina che non ha risposto, non dice niente e non rompe niente.
    rotta = (_voce(D.K_SCATOLA_12V, "non è base64"), _voce(D.K_SCATOLA_ARIA, base64.b64encode(b"[1, 2]").decode()))
    assert interpreta([_consegna(rotta)]).altri == {}
    # Chi non manda niente in più non vede niente di nuovo.
    assert interpreta([_consegna(IN_CARICA[:5])]).altri == {}


def test_i_valori_che_non_sono_valori() -> None:
    s = interpreta(
        [
            _consegna(
                (
                    _voce(D.K_BATTERIA, 255),
                    _voce(D.K_CHILOMETRI[0], ""),
                    _voce(D.K_CHILOMETRI[4], "21000 km"),
                    _voce(D.K_LATITUDINE, 0),
                    _voce(D.K_LONGITUDINE, 0),
                    _voce(D.K_FUORI_KELVIN, "293.15"),
                    _voce(D.K_BATTERIA_12V, "non so"),
                    _voce(D.K_RICARICA, "chargePurposeReachedAndConservation"),
                    _voce(D.K_CAVO[1], "connected"),
                )
            )
        ]
    )
    assert s.batteria is None and s.odometro_km == 21000 and s.latitudine is None
    assert s.temperatura_esterna_c == 20.0 and s.batteria_servizio_v is None
    assert s.stato_ricarica == StatoRicarica.COMPLETATA and s.cavo_collegato is True
    assert interpreta([]).batteria is None


def test_i_file_zippati_e_no_e_quelli_rotti() -> None:
    zippato = consegna_da("x.zip", _file(*FERMA, dentro=f"{TELAIO}_20261030101500.json"))
    # Dentro lo zip il nome dice l'ora: vale quella.
    assert zippato is not None and zippato.quando == datetime(2026, 10, 30, 10, 15, tzinfo=UTC)
    liscio = consegna_da(f"20261030120000_{TELAIO}.json", _file(*FERMA, zippato=False))
    assert liscio is not None and liscio.quando == datetime(2026, 10, 30, 12, 0, tzinfo=UTC)
    assert liscio.campi[D.K_BATTERIA]["value"] == "72"
    # Senza l'ora nel nome resta quella dei campi.
    senza = consegna_da("dati.json", _file(*FERMA, zippato=False))
    assert senza is not None and senza.quando == datetime(2026, 10, 30, 8, 14, 50, tzinfo=UTC)
    for rotto in (b"", b"PK\x03\x04rotto", b"<html>Login</html>", b'{"Data": []}', b'{"altro": 1}', b"[1, 2]"):
        assert consegna_da("x.zip", rotto) is None
    assert consegna_da("x.zip", b"x" * (D.PESO_MASSIMO + 1)) is None


def test_i_nomi_dei_file_in_ordine() -> None:
    assert quando_da_nome(_nome("20261030081500")) == datetime(2026, 10, 30, 8, 15, tzinfo=UTC)
    assert quando_da_nome("niente.zip") is None and quando_da_nome(f"{TELAIO}_20269999999999.zip") is None
    nomi = [
        _nome("20261030081500"),
        _nome("20261030084500"),
        f"{TELAIO}_20261030090000_error.json",
        _nome("20261030083000"),
    ]
    assert in_ordine(nomi) == [_nome("20261030084500"), _nome("20261030083000"), _nome("20261030081500")]
    # Senza ore nei nomi si tiene l'ordine del portale, dal più vecchio.
    assert in_ordine(["a.zip", "b.zip", ""]) == ["b.zip", "a.zip"]


def test_l_anagrafica() -> None:
    v = vettura_da({"vin": TELAIO.lower(), "nickName": "CUPRA Born"}, "cupra")
    assert v is not None
    assert (v.vin, v.marca, v.modello, v.titolo, v.extra) == (TELAIO, "cupra", "Born", "CUPRA Born", {"portale": True})
    assert vettura_da({"vin": TELAIO, "nickName": "Saetta"}, "seat").modello == "Saetta"
    assert vettura_da({"vin": TELAIO}, "seat").modello == "SEAT"
    assert vettura_da({"nickName": "Saetta"}, "cupra") is None and vettura_da("no", "cupra") is None
    assert si_puo_leggere({"role": "PRIMARY_USER", "enrollmentStatus": "COMPLETED"}) and si_puo_leggere({})
    assert not si_puo_leggere({"role": "GUEST_USER", "enrollmentStatus": "COMPLETED"})
    assert not si_puo_leggere({"role": "PRIMARY_USER", "enrollmentStatus": "STARTED"})
    # Dal portale si legge soltanto, dal cloud dell'app no.
    assert seat_cupra.comandi_di(v) == set()
    assert "chiudi" in seat_cupra.comandi_di(Vettura(vin=TELAIO, marca="cupra", modello="Born"))


def test_il_contratto_delle_due_strade() -> None:
    assert seat_cupra.ACCESSO == ACCESSO_CODICE_BROWSER
    assert [(c.nome, c.obbligatorio, c.segreto) for c in seat_cupra.CAMPI] == [
        ("email", False, False),
        ("password", False, True),
        ("pin", False, True),
    ]
    assert seat_cupra.accesso_per({"marchio": "cupra"}) == ACCESSO_CODICE_BROWSER
    assert seat_cupra.accesso_per({"marchio": "cupra", "pin": "1234"}) == ACCESSO_CODICE_BROWSER
    assert seat_cupra.accesso_per({"email": EMAIL, "password": PASSWORD}) == ACCESSO_CAMPI
    # Anche a metà: l'errore lo dice poi l'accesso, non si apre il browser per sbaglio.
    assert seat_cupra.accesso_per({"email": EMAIL}) == ACCESSO_CAMPI
    assert seat_cupra.accesso_per({"strada": "portale"}) == ACCESSO_CAMPI
    assert seat_cupra.DICE_IL_MOTIVO is True
    for lingua in ("it", "en"):
        assert "eu-data-act.vwgroup-datahub.com" in seat_cupra.NOTA[lingua]
        assert "oauth-callback" in seat_cupra.NOTA_BROWSER[lingua] and "oauth-callback" not in seat_cupra.NOTA[lingua]


# --- le pagine del login ---------------------------------------------------------------


def test_i_moduli_e_il_modello_della_pagina() -> None:
    moduli, script = leggi_pagina(
        '<html><script src="a.js"></script><form id="emailPasswordForm" action="/x/login/identifier">'
        '<input type="hidden" name="_csrf" value="C&amp;1"><input type="HIDDEN" name="hmac" value="H1">'
        '<input name="email" type="email"></form>'
        "<script>window._IDK = {\n templateModel: "
        '{"hmac":"H2","postAction":"login/authenticate","testo":"a, b"},\n csrf_token: \'c\'\n}</script></html>'
    )
    assert [(m.id, m.azione, m.principale) for m in moduli] == [("emailPasswordForm", "/x/login/identifier", False)]
    assert moduli[0].nascosti == {"_csrf": "C&1", "hmac": "H1"} and moduli[0].campi == ["_csrf", "hmac", "email"]
    assert modello_della_pagina(script) == {"hmac": "H2", "postAction": "login/authenticate", "testo": "a, b"}
    moduli, script = leggi_pagina('<form method="POST" data-form-primary="true"><input name="username"></form>')
    assert moduli[0].principale and moduli[0].azione == "" and modello_della_pagina(script) is None
    assert leggi_pagina("") == ([], []) and modello_della_pagina(["templateModel: non json"]) is None


def test_i_rimandi_che_sono_gia_una_risposta() -> None:
    controlla_rimando("https://identity.esempio.it/oidc/v1/oauth/sso?code=abc&state=x")
    with pytest.raises(ErroreCredenziali, match="email o la password"):
        controlla_rimando("https://identity.esempio.it/login?error=login.errors.password_invalid")
    with pytest.raises(ErroreApi, match="120 secondi") as fermo:
        controlla_rimando("https://identity.esempio.it/l?error=login.error.throttled&enableNextButtonAfterSeconds=120")
    assert not isinstance(fermo.value, ErroreCredenziali)
    with pytest.raises(ErroreApi, match="consent_required"):
        controlla_rimando("https://portale.esempio.it/login?error=consent_required")
    with pytest.raises(ErroreCredenziali, match="condizioni"):
        controlla_rimando("https://identity.esempio.it/signin-service/v1/x/terms-and-conditions?relayState=1")
    with pytest.raises(ErroreCredenziali, match="marketing"):
        controlla_rimando("https://identity.esempio.it/signin-service/v1/x/consent/marketing/1")


# --- il portale finto, col suo login ---------------------------------------------------


@dataclass
class FintoPortale:
    """Il portale dei dati e il login del gruppo, quanto basta per le prove: due siti, come quelli veri."""

    url: str = ""
    identita: str = ""
    #: il login nuovo del gruppo (un modulo solo) invece di quello di sempre (email, poi password)
    login_nuovo: bool = False
    condizioni: bool = False
    fermo: bool = False
    pagina_da_confermare: bool = False
    guasto: int = 0
    #: quante volte ancora l'elenco dei file, la richiesta e un file tornano vuoti, come ogni tanto fa il portale
    elenchi_vuoti: int = 0
    richieste_vuote: int = 0
    file_vuoti: int = 0
    #: i percorsi che il portale rifiuta (403) anche a chi è appena entrato
    vietati: set[str] = field(default_factory=set)
    auto: list[dict[str, Any]] = field(default_factory=list)
    #: telaio → identificativo della richiesta personalizzata
    richieste: dict[str, str] = field(default_factory=dict)
    #: telaio → nome → contenuto
    file: dict[str, dict[str, bytes]] = field(default_factory=dict)
    sessioni: set[str] = field(default_factory=set)
    codici: set[str] = field(default_factory=set)
    entrate: int = 0
    tentativi: int = 0
    chiamate: list[str] = field(default_factory=list)
    scaricati: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.auto = [
            {"vin": TELAIO, "nickName": "CUPRA Born", "role": "PRIMARY_USER", "enrollmentStatus": "COMPLETED"},
            {"vin": ALTRO_TELAIO, "nickName": "Grande", "role": "PRIMARY_USER", "enrollmentStatus": "COMPLETED"},
            {
                "vin": "VSSZZZK10PP000003",
                "nickName": "In prestito",
                "role": "GUEST_USER",
                "enrollmentStatus": "COMPLETED",
            },
        ]
        self.richieste = {TELAIO: "RICH-1"}
        self.file = {
            TELAIO: {
                _nome("20261030080000"): _file(*FERMA),
                _nome("20261030081500"): _file(*FERMA),
                _nome("20261030083000"): _file(*IN_CARICA),
                f"{TELAIO}_20261030083100_error.json": b'{"error": "x"}',
            }
        }

    # --- il portale --------------------------------------------------------------------

    def portale(self) -> web.Application:
        app = web.Application()
        app.router.add_get("/services/redirect/authentication", self._dove_si_entra)
        app.router.add_get("/login", self._ritorno)
        app.router.add_get("/de/en/user.html", self._pagina_utente)
        app.router.add_get("/proxy_api/consent/me/vehicles", self._auto)
        app.router.add_get("/proxy_api/euda-apim/datarequest/vehicles/{vin}/metadata/{tipo}", self._richiesta)
        app.router.add_get("/proxy_api/euda-apim/datadelivery/vehicles/{vin}/{id}/list", self._elenco)
        app.router.add_get("/proxy_api/euda-apim/datadelivery/vehicles/{vin}/{id}/download", self._scarica)
        return app

    async def _dove_si_entra(self, r: web.Request) -> web.Response:
        assert r.query["brand"] in ("CUPRA", "SEAT") and r.query["method"] == "login"
        assert "Firefox" in r.headers["User-Agent"]
        login = f"{self.identita}/oidc/v1/authorize?client_id={CLIENT_ID}&redirect_uri={self.url}/login&state=ST"
        raise web.HTTPFound(f"{self.url}/content/leaving.html?redirect={quote(login, safe='')}")

    async def _ritorno(self, r: web.Request) -> web.Response:
        if r.query.get("code") not in self.codici:
            raise web.HTTPFound(f"{self.url}/de/en/login.html?error=invalid_code")
        self.codici.discard(r.query["code"])
        self.entrate += 1
        sessione = f"AT-{self.entrate}"
        self.sessioni.add(sessione)
        risposta = web.HTTPFound("/de/en/user.html")
        risposta.set_cookie("access_token", sessione, path="/")
        risposta.set_cookie("altro", "x", path="/")
        raise risposta

    async def _pagina_utente(self, _r: web.Request) -> web.Response:
        return web.Response(text="<html>My vehicles</html>", content_type="text/html")

    def _dentro(self, r: web.Request) -> None:
        self.chiamate.append(r.path)
        if self.guasto:
            raise web.HTTPServiceUnavailable
        if r.cookies.get("access_token") not in self.sessioni:
            raise web.HTTPUnauthorized
        if any(pezzo in r.path for pezzo in self.vietati):
            raise web.HTTPForbidden

    async def _auto(self, r: web.Request) -> web.Response:
        self._dentro(r)
        assert r.query["viewPosition"] == "FRONT_LEFT"
        return web.json_response(self.auto)

    async def _richiesta(self, r: web.Request) -> web.Response:
        self._dentro(r)
        assert r.match_info["tipo"] == "partial"
        if self.richieste_vuote:
            self.richieste_vuote -= 1
            raise web.HTTPNotFound
        identificativo = self.richieste.get(r.match_info["vin"])
        if not identificativo:
            raise web.HTTPNotFound
        return web.json_response({"Name": "Tutto, ogni 15 minuti", "Identifier": identificativo})

    async def _elenco(self, r: web.Request) -> web.Response:
        self._dentro(r)
        assert r.headers["type"] == "partial"
        if self.richieste.get(r.match_info["vin"]) != r.match_info["id"]:
            raise web.HTTPNotFound
        if self.elenchi_vuoti:
            self.elenchi_vuoti -= 1
            return web.json_response([])
        return web.json_response(
            [{"name": n, "size": len(c)} for n, c in self.file.get(r.match_info["vin"], {}).items()]
        )

    async def _scarica(self, r: web.Request) -> web.Response:
        self._dentro(r)
        assert r.headers["type"] == "partial"
        nome = r.headers["filename"]
        if self.file_vuoti:
            self.file_vuoti -= 1
            return web.Response(body=b"")
        self.scaricati.append(nome)
        # Il portale non è preciso sul tipo del contenuto: conta quello che c'è dentro.
        return web.Response(body=self.file[r.match_info["vin"]][nome], content_type="text/html")

    # --- il login del gruppo -----------------------------------------------------------

    def login(self) -> web.Application:
        app = web.Application()
        app.router.add_get("/oidc/v1/authorize", self._autorizza)
        app.router.add_get("/signin-service/v1/signin/{client}", self._pagina_email)
        app.router.add_post("/signin-service/v1/{client}/login/identifier", self._email)
        app.router.add_get("/signin-service/v1/{client}/login/authenticate", self._pagina_password)
        app.router.add_post("/signin-service/v1/{client}/login/authenticate", self._password)
        app.router.add_get("/signin-service/v1/{client}/terms-and-conditions", self._ferma)
        app.router.add_get("/oidc/v1/oauth/sso", self._sso)
        app.router.add_get("/signin-service/v1/consent/{resto:.*}", self._consenso)
        app.router.add_get("/u/login", self._pagina_nuova)
        app.router.add_post("/u/login", self._login_nuovo)
        app.router.add_get("/authorize/resume", self._riprendi)
        return app

    def _codice(self) -> str:
        codice = f"CODICE-{len(self.codici) + self.entrate + 1}"
        self.codici.add(codice)
        return f"{self.url}/login?code={codice}&state=ST"

    async def _autorizza(self, r: web.Request) -> web.Response:
        assert r.query["client_id"] == CLIENT_ID and r.query["redirect_uri"] == f"{self.url}/login"
        dove = "/u/login?state=LS" if self.login_nuovo else f"/signin-service/v1/signin/{CLIENT_ID}?relayState=RS"
        risposta = web.HTTPFound(dove)
        risposta.set_cookie("SESSION", "s1", path="/")
        raise risposta

    def _con_la_sessione(self, r: web.Request) -> None:
        assert r.cookies.get("SESSION") == "s1"
        # I biscotti del portale non vanno al login, e viceversa.
        assert "access_token" not in r.cookies

    async def _pagina_email(self, r: web.Request) -> web.Response:
        self._con_la_sessione(r)
        assert r.query["relayState"] == "RS"
        return web.Response(
            content_type="text/html",
            text=(
                f'<html><body><form id="emailPasswordForm" method="POST" '
                f'action="/signin-service/v1/{CLIENT_ID}/login/identifier">'
                '<input type="hidden" name="_csrf" value="C1"><input type="hidden" name="relayState" value="RS">'
                '<input type="hidden" name="hmac" value="H1"><input type="email" name="email"></form></body></html>'
            ),
        )

    async def _email(self, r: web.Request) -> web.Response:
        self._con_la_sessione(r)
        modulo = await r.post()
        assert (modulo["_csrf"], modulo["relayState"], modulo["hmac"]) == ("C1", "RS", "H1")
        assert r.headers["Origin"] == self.identita
        raise web.HTTPSeeOther(
            f"/signin-service/v1/{CLIENT_ID}/login/authenticate?relayState=RS&email={quote(str(modulo['email']))}"
        )

    async def _pagina_password(self, r: web.Request) -> web.Response:
        self._con_la_sessione(r)
        modello: dict[str, Any] = {"hmac": "H2", "postAction": "login/authenticate", "relayState": "RS"}
        if r.query["email"].lower() != EMAIL.lower():
            modello = {"error": "user_not_found"}
        return web.Response(
            content_type="text/html",
            text=f"<html><script>window._IDK = {{\n templateModel: {json.dumps(modello)},\n x: 1\n}}</script></html>",
        )

    async def _password(self, r: web.Request) -> web.Response:
        self._con_la_sessione(r)
        modulo = await r.post()
        self.tentativi += 1
        assert (modulo["_csrf"], modulo["relayState"], modulo["hmac"]) == ("C1", "RS", "H2")
        assert modulo["email"].lower() == EMAIL.lower()
        base = f"/signin-service/v1/{CLIENT_ID}"
        if self.fermo:
            raise web.HTTPFound(f"{base}/login/x?error=login.error.throttled&enableNextButtonAfterSeconds=120")
        if modulo["password"] != PASSWORD:
            raise web.HTTPFound(f"{base}/login/x?error=login.errors.password_invalid")
        if self.condizioni:
            raise web.HTTPFound(f"{base}/terms-and-conditions?relayState=RS")
        raise web.HTTPFound("/oidc/v1/oauth/sso?x=1")

    async def _sso(self, r: web.Request) -> web.Response:
        self._con_la_sessione(r)
        raise web.HTTPFound(f"/signin-service/v1/consent/users/u1/{CLIENT_ID}?user_id=u1")

    async def _consenso(self, r: web.Request) -> web.Response:
        self._con_la_sessione(r)
        if self.pagina_da_confermare:
            return web.Response(text="<html><button>Allow</button></html>", content_type="text/html")
        raise web.HTTPFound(self._codice())

    async def _ferma(self, _r: web.Request) -> web.Response:
        raise AssertionError("la pagina delle condizioni non va aperta: basta il rimando")

    async def _pagina_nuova(self, r: web.Request) -> web.Response:
        self._con_la_sessione(r)
        return web.Response(
            content_type="text/html",
            text=(
                '<html><form method="POST" data-form-primary="true"><input type="hidden" name="state" value="LS">'
                '<input name="username"><input name="password" type="password"></form></html>'
            ),
        )

    async def _login_nuovo(self, r: web.Request) -> web.Response:
        self._con_la_sessione(r)
        modulo = await r.post()
        self.tentativi += 1
        assert r.query["state"] == "LS" and modulo["state"] == "LS"
        if (str(modulo["username"]).lower(), modulo["password"]) != (EMAIL.lower(), PASSWORD):
            return web.Response(status=400, text="<html>Wrong email or password</html>", content_type="text/html")
        raise web.HTTPFound("/authorize/resume?state=LS")

    async def _riprendi(self, r: web.Request) -> web.Response:
        self._con_la_sessione(r)
        raise web.HTTPFound(self._codice())


@pytest.fixture
async def portale(socket_enabled: None) -> AsyncGenerator[FintoPortale]:
    finto = FintoPortale()
    avviati = []
    for quale in ("portale", "login"):
        runner = web.AppRunner(getattr(finto, quale)())
        await runner.setup()
        await web.TCPSite(runner, "127.0.0.1", 0).start()
        avviati.append(runner)
    finto.url = f"http://127.0.0.1:{avviati[0].addresses[0][1]}"
    # Un altro nome per lo stesso posto: per i biscotti sono due siti diversi, come quelli veri.
    finto.identita = f"http://localhost:{avviati[1].addresses[0][1]}"
    with patch.object(modulo_accesso, "PORTALE", finto.url), patch.object(modulo_cliente, "PORTALE", finto.url):
        yield finto
    for runner in avviati:
        await runner.cleanup()


@pytest.fixture(autouse=True)
def senza_attese() -> Iterator[None]:
    """Nelle prove non si aspetta fra un tentativo e l'altro, e un «non c'è niente» non si tiene a mente."""
    with (
        patch.object(modulo_cliente, "PAUSA_FRA_I_TENTATIVI", 0),
        patch.object(modulo_cliente, "RIPOSO_SE_VUOTO", 0),
        patch.object(modulo_cliente, "RIPOSO_DELLE_AUTO", 0),
    ):
        yield


def _sessione() -> aiohttp.ClientSession:
    """Come quella che Home Assistant crea per il portale, ma che tiene i biscotti anche di un indirizzo a numeri."""
    return aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar(unsafe=True))


# --- il cliente contro il portale finto ------------------------------------------------


async def test_dal_login_di_sempre_allo_stato(portale: FintoPortale) -> None:
    async with _sessione() as s:
        c = ClientePortale(s, "cupra", f"  {EMAIL} ", PASSWORD)
        vetture = await c.vetture()
        # Solo l'auto che ha la richiesta dei dati; non quella senza, né quella in prestito.
        assert [(v.vin, v.modello, v.titolo) for v in vetture] == [(TELAIO, "Born", "CUPRA Born")]
        assert c.utente == EMAIL.lower()
        stato = await c.stato(vetture[0])
        assert (stato.batteria, stato.odometro_km, stato.stato_ricarica) == (74, 18432, StatoRicarica.IN_CARICA)
        assert stato.potenza_ricarica_diretta_kw == 11.0 and stato.chiusa is True
        assert stato.letto == datetime(2026, 10, 30, 8, 30, tzinfo=UTC)
        assert portale.entrate == 1 and portale.tentativi == 1
        # Il file «errore» non si scarica; gli altri dal più nuovo.
        assert portale.scaricati == [_nome("20261030083000"), _nome("20261030081500"), _nome("20261030080000")]

        # Un quarto d'ora dopo c'è un file in più: si scarica solo quello.
        portale.file[TELAIO][_nome("20261030084500")] = _file(_voce(D.K_BATTERIA, 77), _voce(D.K_RICARICA, "charging"))
        portale.file[TELAIO][_nome("20261030090000")] = _file(_voce(D.K_BATTERIA, 80))
        portale.scaricati.clear()
        stato = await c.stato(vetture[0])
        assert portale.scaricati == [_nome("20261030090000"), _nome("20261030084500")]
        assert stato.batteria == 80 and stato.stato_ricarica is None and stato.odometro_km == 18432
        # A mente restano gli ultimi quattro.
        assert len(c._a_mente[TELAIO]) == 4 and _nome("20261030080000") not in c._a_mente[TELAIO]
        portale.scaricati.clear()
        await c.stato(vetture[0])
        assert portale.scaricati == [] and portale.entrate == 1


async def test_il_login_nuovo_del_gruppo(portale: FintoPortale) -> None:
    portale.login_nuovo = True
    async with _sessione() as s:
        c = ClientePortale(s, "seat", EMAIL, PASSWORD)
        vetture = await c.vetture()
        assert [v.marca for v in vetture] == ["seat"]
        assert (await c.stato(vetture[0])).batteria == 74
        assert portale.entrate == 1
    async with _sessione() as s:
        with pytest.raises(ErroreCredenziali, match="email o la password"):
            await ClientePortale(s, "seat", EMAIL, "sbagliata").accedi()


async def test_la_password_sbagliata_e_non_si_insiste(portale: FintoPortale) -> None:
    async with _sessione() as s:
        c = ClientePortale(s, "cupra", EMAIL, "sbagliata")
        with pytest.raises(ErroreCredenziali, match="email o la password"):
            await c.accedi()
        assert portale.tentativi == 1
        # Subito dopo non si riprova: troppi tentativi fermano l'account.
        with pytest.raises(ErroreCredenziali):
            await c.vetture()
        assert portale.tentativi == 1
        # Passata la pausa, sì.
        with patch.object(modulo_cliente, "PAUSA_DOPO_UN_RIFIUTO", 0), pytest.raises(ErroreCredenziali):
            await c.accedi()
        assert portale.tentativi == 2
    async with _sessione() as s:
        with pytest.raises(ErroreCredenziali, match="non accetta questo account: user_not_found"):
            await ClientePortale(s, "cupra", "altro@esempio.it", PASSWORD).accedi()
        with pytest.raises(ErroreCredenziali, match="servono"):
            await AccessoPortale(s, "cupra", "", PASSWORD).entra()


async def test_l_account_fermo_le_condizioni_e_la_pagina_da_confermare(portale: FintoPortale) -> None:
    portale.fermo = True
    async with _sessione() as s:
        with pytest.raises(ErroreApi, match="120 secondi") as fermo:
            await ClientePortale(s, "cupra", EMAIL, PASSWORD).accedi()
        assert not isinstance(fermo.value, ErroreCredenziali)
    portale.fermo, portale.condizioni = False, True
    async with _sessione() as s:
        with pytest.raises(ErroreCredenziali, match="condizioni d'uso"):
            await ClientePortale(s, "cupra", EMAIL, PASSWORD).accedi()
    portale.condizioni, portale.pagina_da_confermare = False, True
    async with _sessione() as s:
        with pytest.raises(ErroreCredenziali, match="aspetta una conferma"):
            await ClientePortale(s, "cupra", EMAIL, PASSWORD).accedi()
    assert portale.entrate == 0


async def test_la_sessione_scaduta_si_rifa_da_sola(portale: FintoPortale) -> None:
    async with _sessione() as s:
        c = ClientePortale(s, "cupra", EMAIL, PASSWORD)
        vetture = await c.vetture()
        portale.sessioni.clear()
        assert (await c.stato(vetture[0])).batteria == 74
        assert portale.entrate == 2
        # Un guasto del portale non è una sessione scaduta: non si rientra.
        portale.guasto = 1
        with pytest.raises(ErroreRete, match="guasto"):
            await c.stato(vetture[0])
        assert portale.entrate == 2


async def test_senza_la_richiesta_e_senza_file(portale: FintoPortale) -> None:
    async with _sessione() as s:
        c = ClientePortale(s, "cupra", EMAIL, PASSWORD)
        vetture = await c.vetture()
        portale.file[TELAIO] = {}
        with pytest.raises(ErroreApi, match="non ha ancora consegnato file") as senza_file:
            await c.stato(vetture[0])
        assert senza_file.value.codice == "nessun_file"
        # I file arrivano: la lettura dopo va.
        portale.file[TELAIO] = {_nome("20261030100000"): _file(*FERMA, zippato=False)}
        assert (await c.stato(vetture[0])).batteria == 72
        # Un elenco che per una volta torna vuoto non butta via quello che si sa.
        portale.file[TELAIO] = {}
        assert (await c.stato(vetture[0])).batteria == 72
        portale.file[TELAIO] = {_nome("20261030101500"): b"<html>Login</html>"}
    portale.richieste.clear()
    async with _sessione() as s:
        c = ClientePortale(s, "cupra", EMAIL, PASSWORD)
        with pytest.raises(ErroreApi, match="non c'è ancora una richiesta di dati") as senza:
            await c.vetture()
        assert senza.value.codice == "nessuna_richiesta"
        with pytest.raises(ErroreApi, match="richiesta di dati"):
            await c.stato(Vettura(vin=TELAIO, marca="cupra", modello="Born"))
    portale.auto = []
    async with _sessione() as s:
        assert await ClientePortale(s, "cupra", EMAIL, PASSWORD).vetture() == []


async def test_il_portale_che_ogni_tanto_risponde_vuoto(portale: FintoPortale) -> None:
    # La richiesta e l'elenco tornano vuoti due volte, un file una: si riprova, e alla fine si legge tutto.
    portale.richieste_vuote, portale.elenchi_vuoti, portale.file_vuoti = 2, 2, 1
    async with _sessione() as s:
        c = ClientePortale(s, "cupra", EMAIL, PASSWORD)
        vetture = await c.vetture()
        assert [v.vin for v in vetture] == [TELAIO]
        assert (await c.stato(vetture[0])).batteria == 74
        assert len(portale.scaricati) == 3

        # Un file che proprio non arriva non si dà per letto: al giro dopo si richiede.
        portale.file[TELAIO][_nome("20261030090000")] = _file(_voce(D.K_BATTERIA, 80))
        portale.file_vuoti = 3
        assert (await c.stato(vetture[0])).batteria == 74
        assert (await c.stato(vetture[0])).batteria == 80


async def test_un_niente_non_si_richiede_ogni_minuto(portale: FintoPortale) -> None:
    portale.file[TELAIO] = {}
    async with _sessione() as s:
        c = ClientePortale(s, "cupra", EMAIL, PASSWORD)
        with (
            patch.object(modulo_cliente, "RIPOSO_SE_VUOTO", 240),
            patch.object(modulo_cliente, "RIPOSO_DELLE_AUTO", 600),
        ):
            vetture = await c.vetture()
            with pytest.raises(ErroreApi, match="non ha ancora consegnato file"):
                await c.stato(vetture[0])
            # Senza sapere niente dell'auto l'elenco si chiede tre volte; poi basta, per qualche minuto.
            assert portale.chiamate.count(f"/proxy_api/euda-apim/datadelivery/vehicles/{TELAIO}/RICH-1/list") == 3
            fatte = len(portale.chiamate)
            # Home Assistant riprova l'avvio: stesse domande, nessuna chiamata in più e nessun login in più.
            assert await c.vetture() == vetture
            with pytest.raises(ErroreApi, match="non ha ancora consegnato file"):
                await c.stato(vetture[0])
            assert len(portale.chiamate) == fatte and portale.entrate == 1
        # Passato il riposo si richiede, e i file sono arrivati.
        portale.file[TELAIO] = {_nome("20261030100000"): _file(*FERMA)}
        assert (await c.stato(vetture[0])).batteria == 72


async def test_la_richiesta_rifatta_sul_portale(portale: FintoPortale) -> None:
    async with _sessione() as s:
        c = ClientePortale(s, "cupra", EMAIL, PASSWORD)
        vetture = await c.vetture()
        assert (await c.stato(vetture[0])).batteria == 74
        # Chi ha l'auto toglie la richiesta e ne crea un'altra: l'identificativo cambia.
        portale.richieste[TELAIO] = "RICH-2"
        portale.file[TELAIO] = {_nome("20261030120000"): _file(_voce(D.K_BATTERIA, 55))}
        # Il primo giro trova l'elenco sparito e tiene quello che sa; il secondo chiede la richiesta nuova.
        assert (await c.stato(vetture[0])).batteria == 74
        assert (await c.stato(vetture[0])).batteria == 55


async def test_un_rifiuto_che_il_login_non_cura_non_fa_rientrare_a_ogni_lettura(portale: FintoPortale) -> None:
    async with _sessione() as s:
        c = ClientePortale(s, "cupra", EMAIL, PASSWORD)
        vetture = await c.vetture()
        portale.vietati.add("/datadelivery/")
        with pytest.raises(ErroreApi, match="rifiuta la sessione") as rifiuto:
            await c.stato(vetture[0])
        assert rifiuto.value.codice == "sessione" and not isinstance(rifiuto.value, ErroreCredenziali)
        # Si è rientrati una volta, per niente: alle letture dopo non si rifà il login.
        assert portale.entrate == 2
        for _ in range(3):
            with pytest.raises(ErroreApi, match="rifiuta la sessione"):
                await c.stato(vetture[0])
        assert portale.entrate == 2
        # Quando il portale torna a rispondere, si legge senza altro.
        portale.vietati.clear()
        assert (await c.stato(vetture[0])).batteria == 74 and portale.entrate == 2


async def test_un_portale_che_non_c_e(socket_enabled: None) -> None:
    async with _sessione() as s:
        with pytest.raises(ErroreRete, match="non risponde"):
            await ClientePortale(s, "cupra", EMAIL, PASSWORD, portale="http://127.0.0.1:9").accedi()


# --- in Home Assistant -------------------------------------------------------------------


@pytest.fixture
def catalogo() -> Iterator[None]:
    nuovi = {m: replace(PER_ID[m], nativo="seat_cupra", preimpostati={"marchio": m}) for m in ("cupra", "seat")}
    with patch.dict(PER_ID, nuovi):
        yield


@pytest.fixture
async def sessione_del_portale() -> AsyncGenerator[None]:
    """In Home Assistant il portale ha una sessione sua; qui una che accetta anche un indirizzo a numeri."""
    aperte: list[aiohttp.ClientSession] = []

    def crea(_hass: HomeAssistant) -> aiohttp.ClientSession:
        aperte.append(_sessione())
        return aperte[-1]

    with patch.object(seat_cupra, "_sessione_del_portale", crea):
        yield
    for s in aperte:
        await s.close()


async def test_configurare_una_cupra_dal_portale(
    hass: HomeAssistant, portale: FintoPortale, catalogo: None, sessione_del_portale: None
) -> None:
    r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {"marchio_scelto": "cupra"})
    assert r["step_id"] == "credenziali"
    assert {str(k) for k in r["data_schema"].schema} == {"email", "password", "pin"}
    assert "eu-data-act.vwgroup-datahub.com" in r["description_placeholders"]["nota"]
    assert r["description_placeholders"]["motivo"] == ""

    # L'email senza la password: non si apre il browser, si dice cosa manca.
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {"email": EMAIL})
    assert r["step_id"] == "credenziali" and r["errors"] == {"base": "credenziali"}
    assert "sia l'email sia la password" in r["description_placeholders"]["motivo"]
    # La password sbagliata.
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {"email": EMAIL, "password": "sbagliata"})
    assert r["errors"] == {"base": "credenziali"}
    assert r["description_placeholders"]["motivo"].startswith("⚠️ Il login del gruppo Volkswagen rifiuta")
    # La richiesta dei dati mai creata: il portale risponde, ma non c'è niente da leggere, e si dice cosa fare.
    richieste, portale.richieste = portale.richieste, {}
    with patch.object(modulo_cliente, "PAUSA_DOPO_UN_RIFIUTO", 0):
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"email": EMAIL, "password": PASSWORD})
    assert r["errors"] == {"base": "rete"}
    assert "Get customised data" in r["description_placeholders"]["motivo"]
    assert "codice" not in r["description_placeholders"]["motivo"]
    portale.richieste = richieste

    r = await hass.config_entries.flow.async_configure(r["flow_id"], {"email": EMAIL, "password": PASSWORD})
    await hass.async_block_till_done()
    assert r["type"] is FlowResultType.CREATE_ENTRY
    assert r["title"] == "CUPRA · portale dati · Born"
    voce = r["result"]
    assert voce.unique_id == f"seat_cupra_portale_cupra_{EMAIL.lower()}"
    assert r["data"] == {
        CONF_FONTE: FONTE_CLOUD,
        CONF_MARCA: "seat_cupra",
        CONF_MARCHIO: "cupra",
        "marchio": "cupra",
        "email": EMAIL,
        "password": PASSWORD,
        "strada": "portale",
    }
    assert hass.states.get("sensor.cupra_born_batteria").state == "74"
    assert hass.states.get("sensor.cupra_born_odometro").state == "18432"
    # Due login in tutto: quello del tentativo senza la richiesta, e quello buono. L'avvio della voce non ne
    # aggiunge: usa il filo già entrato di chi ha configurato.
    assert portale.entrate == 2
    assert hass.states.get("binary_sensor.cupra_born_in_carica").state == "on"
    # Quello che il portale dice in più ha le sue entità: il cofano chiuso, i chilometri al tagliando.
    assert hass.states.get("binary_sensor.cupra_born_cofano").state == "off"
    assert hass.states.get("sensor.cupra_born_tagliando_distanza").state == "12000"
    # E quello che non dice non ne ha.
    assert hass.states.get("sensor.cupra_born_olio") is None
    # Il resto del file si vede tutto in un'entità sola: quanti sono, e negli attributi uno per uno.
    altri = hass.states.get("sensor.cupra_born_altri_dati")
    assert altri.state == "1" and altri.attributes["qualcosa_in_piu"] == "manuale"
    # Si legge soltanto: niente serratura da comandare, niente clima.
    assert hass.states.get("lock.cupra_born_serratura") is None
    assert hass.states.get("switch.cupra_born_clima") is None
    assert voce.runtime_data.auto[0].comandi_possibili == set()

    # Nella diagnostica non ci sono né l'email né la password.
    diagnosi = await diagnostics.async_get_config_entry_diagnostics(hass, voce)
    testo = json.dumps(diagnosi, default=str)
    assert PASSWORD not in testo and EMAIL not in testo and TELAIO not in testo
    assert diagnosi["dati"]["password"] == REDACTED and diagnosi["dati"]["email"] == REDACTED
    assert diagnosi["dati"]["strada"] == "portale" and diagnosi["auto"][0]["comandi"] == []
    assert diagnosi["auto"][0]["stato"]["grezzo"] == {"portale": {"campi": 6, "altri": ["qualcosa_in_piu"]}}

    # La stessa auto due volte no.
    r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {"marchio_scelto": "cupra"})
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {"email": EMAIL.upper(), "password": PASSWORD})
    assert r["type"] is FlowResultType.ABORT and r["reason"] == "already_configured"
    await hass.config_entries.async_unload(voce.entry_id)
    await hass.async_block_till_done()


async def test_senza_file_la_voce_aspetta_e_dice_perche(
    hass: HomeAssistant, portale: FintoPortale, sessione_del_portale: None, caplog: pytest.LogCaptureFixture
) -> None:
    portale.file[TELAIO] = {}
    voce = MockConfigEntry(
        domain=DOMAIN,
        unique_id=f"seat_cupra_portale_cupra_{EMAIL.lower()}",
        data={
            CONF_FONTE: FONTE_CLOUD,
            CONF_MARCA: "seat_cupra",
            CONF_MARCHIO: "cupra",
            "marchio": "cupra",
            "email": EMAIL,
            "password": PASSWORD,
            "strada": "portale",
        },
    )
    voce.add_to_hass(hass)
    await hass.config_entries.async_setup(voce.entry_id)
    await hass.async_block_till_done()
    # Non è un errore di credenziali: Home Assistant riprova da solo, e non chiede di rientrare.
    assert voce.state is config_entries.ConfigEntryState.SETUP_RETRY
    assert "non ha ancora consegnato file" in (voce.reason or "")
    # Home Assistant riprova l'avvio, anche ogni minuto: col filo tenuto da parte non si rifà il login.
    for _ in range(3):
        await hass.config_entries.async_reload(voce.entry_id)
        await hass.async_block_till_done()
    assert voce.state is config_entries.ConfigEntryState.SETUP_RETRY and portale.entrate == 1
    # Arrivati i file, il tentativo dopo parte.
    portale.file[TELAIO] = {_nome("20261030100000"): _file(*FERMA)}
    await hass.config_entries.async_reload(voce.entry_id)
    await hass.async_block_till_done()
    assert voce.state is config_entries.ConfigEntryState.LOADED and portale.entrate == 1
    assert hass.states.get("sensor.cupra_born_batteria").state == "72"
    assert not [f for f in hass.config_entries.flow.async_progress() if f["context"]["source"] == "reauth"]
    # Nei registri (quelli di GdAAuto e di Home Assistant, non quelli del portale finto) niente account.
    nostri = "\n".join(r.getMessage() for r in caplog.records if r.name != "aiohttp.access")
    assert "portale dati" in nostri
    assert PASSWORD not in nostri and EMAIL not in nostri and EMAIL.lower() not in nostri and TELAIO not in nostri
    await hass.config_entries.async_unload(voce.entry_id)
    await hass.async_block_till_done()


async def test_la_password_cambiata_chiede_di_rientrare(
    hass: HomeAssistant, portale: FintoPortale, catalogo: None, sessione_del_portale: None
) -> None:
    voce = MockConfigEntry(
        domain=DOMAIN,
        unique_id=f"seat_cupra_portale_cupra_{EMAIL.lower()}",
        data={
            CONF_FONTE: FONTE_CLOUD,
            CONF_MARCA: "seat_cupra",
            CONF_MARCHIO: "cupra",
            "marchio": "cupra",
            "email": EMAIL,
            "password": "vecchia",
            "strada": "portale",
        },
    )
    voce.add_to_hass(hass)
    await hass.config_entries.async_setup(voce.entry_id)
    await hass.async_block_till_done()
    flussi = hass.config_entries.flow.async_progress()
    reauth = next(f for f in flussi if f["context"]["source"] == config_entries.SOURCE_REAUTH)
    # Una voce del portale rientra dal modulo delle credenziali, non dal browser.
    assert reauth["step_id"] == "credenziali"
    with patch.object(modulo_cliente, "PAUSA_DOPO_UN_RIFIUTO", 0):
        r = await hass.config_entries.flow.async_configure(reauth["flow_id"], {"password": PASSWORD})
    await hass.async_block_till_done()
    assert r["type"] is FlowResultType.ABORT and r["reason"] == "reauth_successful"
    assert voce.data["password"] == PASSWORD and voce.data["strada"] == "portale" and voce.data["email"] == EMAIL
    assert hass.states.get("sensor.cupra_born_batteria").state == "74"
    await hass.config_entries.async_unload(voce.entry_id)
    await hass.async_block_till_done()
