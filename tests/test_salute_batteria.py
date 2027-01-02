"""La salute della batteria ricavata dalle letture: capacità dalle ricariche, resistenza dai salti di corrente."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from custom_components.gdaauto.const import INTERVALLO_IN_MOTO_PREDEFINITO, INTERVALLO_MINIMO
from custom_components.gdaauto.marche import leapmotor
from custom_components.gdaauto.salute_batteria import (
    CAPACITA,
    PASSO_MASSIMO_S,
    RESISTENZA,
    RESISTENZE_PER_DIRLA,
    SALUTE,
    SaluteBatteria,
)
from custom_components.gdaauto.vettura import StatoRicarica, StatoVettura

ALBA = datetime(2026, 10, 30, 6, 0, tzinfo=UTC)


def _lettura(
    secondi: float,
    carica: float,
    ampere: float,
    volt: float = 400.0,
    gradi: float | None = 20.0,
    in_carica: bool = True,
) -> StatoVettura:
    return StatoVettura(
        letto=ALBA + timedelta(seconds=secondi),
        batteria=carica,
        tensione_v=volt,
        corrente_a=ampere,
        temperatura_batteria_c=gradi,
        stato_ricarica=StatoRicarica.IN_CARICA if in_carica else StatoRicarica.NON_IN_CARICA,
    )


def _ricarica(
    conto: SaluteBatteria,
    da: float,
    a: float,
    inizio: float = 0.0,
    kwh_al_cento: float = 60.0,
    conta: bool = True,
    **altro: float | None,
) -> float:
    """Una ricarica a 10 kW (400 V, 25 A) letta ogni minuto, su un pacco che al 100 % vale ``kwh_al_cento``."""
    minuti = round((a - da) / 100 * kwh_al_cento / 10 * 60)
    conto.passa(_lettura(inizio - 60, da, 0.0, in_carica=False, **altro))
    for m in range(minuti + 1):
        conto.passa(_lettura(inizio + m * 60, da + (a - da) * m / minuti, -25.0, **altro))
    fine = inizio + (minuti + 1) * 60
    assert conto.passa(_lettura(fine, a, 0.0, in_carica=False, **altro)) is conta
    return fine + 3600


def test_la_capacita_viene_dalle_ricariche() -> None:
    conto = SaluteBatteria()
    assert conto.valori() == {}
    # Dal 40 al 60 %: 12 kWh entrati per 20 punti. Ma 20 punti sono pochi per dirlo.
    poi = _ricarica(conto, 40, 60)
    assert conto.ricariche[0]["kwh"] == 12.0 and conto.ricariche[0]["punti"] == 20.0
    assert conto.capacita_kwh is None
    # Con la seconda i punti sono 50: 30 kWh su 50 punti, 60 kWh al 100 %.
    _ricarica(conto, 30, 60, inizio=poi)
    assert conto.capacita_kwh == 60.0
    assert conto.valori() == {CAPACITA: 60.0}
    # Contro il valore da nuova, la salute in percento.
    assert conto.valori(65.0) == {CAPACITA: 60.0, SALUTE: 92.3}


def test_sopra_il_95_i_punti_non_si_contano() -> None:
    conto = SaluteBatteria()
    _ricarica(conto, 55, 100)
    (r,) = conto.ricariche
    # Dal 55 al 95 fanno 40 punti e 24 kWh: quello che entra dopo non si conta, né da una parte né dall'altra.
    assert r["punti"] == 40.0 and r["kwh"] == 24.0
    assert conto.capacita_kwh == 60.0


def test_le_ricariche_che_non_fanno_testo() -> None:
    conto = SaluteBatteria()
    # Pochi punti.
    poi = _ricarica(conto, 50, 56, conta=False)
    # Partita a batteria quasi vuota.
    poi = _ricarica(conto, 3, 40, inizio=poi, conta=False)
    assert conto.ricariche == []
    # Al freddo si tiene, ma non entra nel conto.
    poi = _ricarica(conto, 20, 60, inizio=poi, gradi=2.0)
    assert len(conto.ricariche) == 1 and conto.capacita_kwh is None
    # Un buco di mezz'ora tra due letture: l'energia in mezzo non si sa.
    conto.passa(_lettura(poi, 20, -25.0))
    conto.passa(_lettura(poi + 60, 21, -25.0))
    conto.passa(_lettura(poi + 1860, 50, -25.0))
    assert conto.passa(_lettura(poi + 1920, 50, 0.0, in_carica=False)) is False
    assert len(conto.ricariche) == 1
    # La stessa lettura ripetuta (l'auto dorme) e una senza i volt non contano.
    assert conto.passa(_lettura(poi + 1920, 50, 0.0, in_carica=False)) is False
    assert conto.passa(StatoVettura(letto=ALBA + timedelta(days=1), batteria=50)) is False


def test_la_resistenza_dai_salti_di_corrente() -> None:
    conto = SaluteBatteria()
    # Ferma a 400 V, poi 50 A che escono e la tensione scende di 4 V: 80 mΩ.
    conto.passa(_lettura(0, 70.0, 0.0, 400.0, in_carica=False))
    assert conto.passa(_lettura(15, 70.0, 50.0, 396.0, in_carica=False)) is True
    assert conto.resistenze == [{"mohm": 80.0, "gradi": 20.0}]
    # Una sola non basta a dirla.
    assert conto.resistenza_mohm is None
    # Un salto piccolo, due letture lontane, una tensione che va dalla parte sbagliata: niente.
    assert conto.passa(_lettura(30, 70.0, 55.0, 395.5, in_carica=False)) is False
    assert conto.passa(_lettura(130, 70.0, 0.0, 400.0, in_carica=False)) is False
    assert conto.passa(_lettura(145, 70.0, 50.0, 401.0, in_carica=False)) is False
    # Anche la corrente che entra va bene: la tensione sale.
    t = 300.0
    for milliohm in (78, 82, 90, 80):
        conto.passa(_lettura(t, 70.0, 0.0, 400.0, in_carica=False))
        conto.passa(_lettura(t + 15, 70.0, -50.0, 400.0 + 50 * milliohm / 1000, in_carica=False))
        t += 200
    assert [r["mohm"] for r in conto.resistenze] == [80.0, 78.0, 82.0, 90.0, 80.0]
    assert conto.resistenza_mohm == 80.0 and conto.valori() == {RESISTENZA: 80.0}


def test_la_resistenza_si_trova_col_ritmo_vero_delle_letture() -> None:
    """L'auto in carica si legge ogni minuto: il salto di quando la corrente parte deve bastare."""
    passo = INTERVALLO_IN_MOTO_PREDEFINITO
    assert INTERVALLO_MINIMO.total_seconds() < passo < PASSO_MASSIMO_S
    conto = SaluteBatteria()
    for volta in range(RESISTENZE_PER_DIRLA):
        inizio = volta * 86400.0
        conto.passa(_lettura(inizio, 50.0, 0.0, 400.0, in_carica=False))
        conto.passa(_lettura(inizio + passo, 50.1, -25.0, 402.0))
    assert conto.resistenza_mohm == 80.0
    # Se in mezzo la carica si è mossa, la tensione è cambiata anche per quello: non si conta.
    conto.passa(_lettura(10 * 86400.0, 50.0, 0.0, 400.0, in_carica=False))
    assert conto.passa(_lettura(10 * 86400.0 + passo, 50.5, -25.0, 402.0)) is False


def test_quello_che_si_salva_si_rilegge() -> None:
    conto = SaluteBatteria()
    _ricarica(conto, 20, 80)
    dopo = SaluteBatteria(conto.da_salvare())
    assert dopo.capacita_kwh == conto.capacita_kwh == 60.0
    # Un file rovinato non rompe niente.
    assert (
        SaluteBatteria({"ricariche": [None, {"kwh": "x"}, {"kwh": 1, "punti": 0}], "resistenze": "no"}).valori() == {}
    )
    assert SaluteBatteria("rotto").valori() == {}  # type: ignore[arg-type]


def test_il_valore_da_nuova_si_riconosce_dal_pacco() -> None:
    piccola = SimpleNamespace(modello="B10", extra={})
    grande = SimpleNamespace(modello="B10", extra={})
    # 361 km a batteria piena il pacco piccolo, 434 il grande: qui al 50 %.
    assert leapmotor.capacita_da_nuova(piccola, StatoVettura(batteria=50, autonomia_nominale_km=180)) == 55.0
    assert leapmotor.capacita_da_nuova(grande, StatoVettura(batteria=50, autonomia_nominale_km=217)) == 65.0
    # A batteria bassa non si rifà il conto: vale quello di prima.
    assert leapmotor.capacita_da_nuova(grande, StatoVettura(batteria=8, autonomia_nominale_km=20)) == 65.0
    assert leapmotor.capacita_da_nuova(SimpleNamespace(modello="B10", extra={}), StatoVettura(batteria=8)) is None
    assert leapmotor.capacita_da_nuova(SimpleNamespace(modello="T03", extra={}), StatoVettura()) == 36.0
    assert leapmotor.capacita_da_nuova(SimpleNamespace(modello="C10", extra={}), StatoVettura(batteria=80)) is None
