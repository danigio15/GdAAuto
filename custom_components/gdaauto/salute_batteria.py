"""La salute della batteria, ricavata da quello che l'auto già dice.

Nessun cloud manda la salute della batteria né le singole celle: restano nella
centralina. Ma volt, ampere e carica del pacco bastano per misurare due cose
vere, lettura dopo lettura:

* **la capacità**: a ogni ricarica, l'energia entrata nel pacco (volt per
  ampere, sommati nel tempo) divisa per i punti di carica guadagnati dice
  quanti kWh vale il 100 %. Si mettono insieme le ultime ricariche, e il
  numero che ne esce scende piano con gli anni;
* **la resistenza interna**: quando la corrente cambia di colpo tra due
  letture vicine, la tensione si sposta di conseguenza. Il rapporto è la
  resistenza del pacco, che sale quando le celle invecchiano.

Sono stime fatte sul pacco intero, non misure di laboratorio e non cella per
cella. Valgono per il loro andamento nei mesi più che per la singola cifra.

Che ci si fermi al 95 %, e che si scartino le ricariche al freddo o partite a
batteria quasi vuota, lo ha trovato per primo ProtossBlaster/leapmotor-mate: di
lì viene il metodo, il codice è scritto qui.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import hashlib
from statistics import median
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import DOMAIN
from .vettura import StatoVettura

#: Sopra, una batteria al litio-ferro rimette a posto il suo conto della carica: i punti non valgono più.
TETTO = 95.0
#: Una ricarica conta se ha guadagnato almeno tanti punti…
PUNTI_MINIMI = 10.0
#: …e la capacità si dice quando le ricariche buone ne hanno messi insieme almeno tanti.
PUNTI_PER_DIRLA = 30.0
#: Partita a batteria quasi vuota, la carica letta in basso non è affidabile.
INIZIO_MINIMO = 5.0
#: Sotto, la batteria accetta meno di quello che ha: la ricarica non fa testo.
FREDDO = 10.0
#: Tra due letture in carica più lontane di così, l'energia in mezzo non si sa.
BUCO_MASSIMO_S = 900.0
RICARICHE_TENUTE = 30
RICARICHE_CONTATE = 12

#: Per la resistenza: due letture vicine, con un bel salto di corrente e la carica quasi ferma.
#: «Vicine» deve starci un giro di letture: in marcia e in carica l'auto si legge ogni minuto, mai
#: più spesso di trenta secondi, e con un limite di trenta la resistenza non si trovava mai. Che in
#: mezzo la batteria non si sia mossa lo dice ``CARICA_FERMA``, non l'orologio.
PASSO_MASSIMO_S = 90.0
SALTO_MINIMO_A = 20.0
CARICA_FERMA = 0.2
RESISTENZE_TENUTE = 60
RESISTENZE_PER_DIRLA = 5

CAPACITA = "capacita_stimata"
SALUTE = "salute_batteria"
RESISTENZA = "resistenza_batteria"

_SALVA_DOPO_S = 60


@dataclass(frozen=True)
class _Lettura:
    quando: datetime
    volt: float
    ampere: float
    carica: float
    gradi: float | None
    in_carica: bool


class SaluteBatteria:
    """Il conto di un'auto: le ricariche misurate e i salti di corrente visti."""

    def __init__(self, dati: dict[str, Any] | None = None) -> None:
        dati = dati if isinstance(dati, dict) else {}
        self.ricariche: list[dict[str, Any]] = [r for r in dati.get("ricariche") or [] if _buona(r, "kwh", "punti")]
        self.resistenze: list[dict[str, Any]] = [r for r in dati.get("resistenze") or [] if _buona(r, "mohm")]
        self._prima: _Lettura | None = None
        self._in_corso: dict[str, Any] | None = None

    def da_salvare(self) -> dict[str, Any]:
        return {"ricariche": self.ricariche, "resistenze": self.resistenze}

    # --- una lettura dopo l'altra -------------------------------------------

    def passa(self, s: StatoVettura) -> bool:
        """Guarda una lettura. Vero se c'è qualcosa di nuovo da salvare."""
        if s.letto is None or s.tensione_v is None or s.corrente_a is None or s.batteria is None:
            return False
        if not 50 <= s.tensione_v <= 1200 or not 0 <= s.batteria <= 100:
            return False
        prima = self._prima
        # La stessa lettura di prima (l'auto dorme e il cloud ripete) non dice niente.
        if prima is not None and s.letto <= prima.quando:
            return False
        ora = _Lettura(
            quando=s.letto,
            volt=float(s.tensione_v),
            ampere=float(s.corrente_a),
            carica=float(s.batteria),
            gradi=s.temperatura_batteria_c,
            # Negativa quando entra: in carica davvero, non solo con la spina dentro.
            in_carica=bool(s.in_carica) and s.corrente_a < 0,
        )
        self._prima = ora
        nuova = self._resistenza(prima, ora) if prima is not None else False
        return self._ricarica(prima, ora) or nuova

    def _ricarica(self, prima: _Lettura | None, ora: _Lettura) -> bool:
        c = self._in_corso
        if ora.in_carica:
            if c is None:
                c = self._in_corso = {
                    "inizio": ora.quando.isoformat(timespec="seconds"),
                    "da": ora.carica,
                    "a": ora.carica,
                    "wh": 0.0,
                    "gradi": 0.0,
                    "letture": 0,
                    "buco": False,
                }
            elif prima is not None:
                passo = (ora.quando - prima.quando).total_seconds()
                if passo > BUCO_MASSIMO_S:
                    c["buco"] = True
                elif ora.carica <= TETTO:
                    # La media delle due potenze, per il tempo passato tra l'una e l'altra.
                    c["wh"] += (prima.volt * abs(prima.ampere) + ora.volt * abs(ora.ampere)) / 2 * passo / 3600
                    c["a"] = ora.carica
            if ora.gradi is not None:
                c["gradi"] += ora.gradi
                c["letture"] += 1
            return False
        if c is None:
            return False
        self._in_corso = None
        punti = c["a"] - c["da"]
        if c["buco"] or punti < PUNTI_MINIMI or c["da"] < INIZIO_MINIMO or c["wh"] <= 0:
            return False
        kwh = c["wh"] / 1000
        if not 5 <= kwh / punti * 100 <= 250:
            return False
        self.ricariche.append(
            {
                "quando": c["inizio"],
                "kwh": round(kwh, 3),
                "punti": round(punti, 1),
                "gradi": round(c["gradi"] / c["letture"], 1) if c["letture"] else None,
            }
        )
        del self.ricariche[:-RICARICHE_TENUTE]
        return True

    def _resistenza(self, prima: _Lettura, ora: _Lettura) -> bool:
        passo = (ora.quando - prima.quando).total_seconds()
        salto = ora.ampere - prima.ampere
        if passo > PASSO_MASSIMO_S or abs(salto) < SALTO_MINIMO_A or abs(ora.carica - prima.carica) > CARICA_FERMA:
            return False
        # Più corrente esce, più la tensione scende: il rapporto, cambiato di segno, è la resistenza.
        ohm = -(ora.volt - prima.volt) / salto
        if not 0.005 <= ohm <= 1.0:
            return False
        self.resistenze.append({"mohm": round(ohm * 1000, 1), "gradi": ora.gradi})
        del self.resistenze[:-RESISTENZE_TENUTE]
        return True

    # --- quello che se ne ricava --------------------------------------------

    @property
    def capacita_kwh(self) -> float | None:
        """Quanti kWh vale il 100 %, dalle ultime ricariche buone messe insieme."""
        buone = [r for r in self.ricariche if _tiepida(r)][-RICARICHE_CONTATE:]
        punti = sum(r["punti"] for r in buone)
        if punti < PUNTI_PER_DIRLA:
            return None
        return round(sum(r["kwh"] for r in buone) / punti * 100, 1)

    @property
    def resistenza_mohm(self) -> float | None:
        """La resistenza del pacco: la mediana dei salti visti, meglio se a batteria non fredda."""
        tiepide = [r["mohm"] for r in self.resistenze if _tiepida(r)]
        tutte = tiepide if len(tiepide) >= RESISTENZE_PER_DIRLA else [r["mohm"] for r in self.resistenze]
        return round(median(tutte), 1) if len(tutte) >= RESISTENZE_PER_DIRLA else None

    def valori(self, da_nuova_kwh: float | None = None) -> dict[str, float]:
        """Le chiavi delle entità → il valore, solo per quello che si sa già dire."""
        valori: dict[str, float] = {}
        capacita = self.capacita_kwh
        if capacita is not None:
            valori[CAPACITA] = capacita
            if da_nuova_kwh:
                valori[SALUTE] = round(capacita / da_nuova_kwh * 100, 1)
        resistenza = self.resistenza_mohm
        if resistenza is not None:
            valori[RESISTENZA] = resistenza
        return valori


def _buona(riga: Any, *campi: str) -> bool:
    return isinstance(riga, dict) and all(isinstance(riga.get(c), int | float) and riga[c] > 0 for c in campi)


def _tiepida(riga: dict[str, Any]) -> bool:
    gradi = riga.get("gradi")
    return not isinstance(gradi, int | float) or gradi >= FREDDO


class Magazzino:
    """I conti delle auto di una voce, tenuti tra un riavvio e l'altro."""

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.salute.{entry_id}")
        self._conti: dict[str, SaluteBatteria] = {}
        self._salvati: dict[str, Any] = {}

    async def carica(self) -> None:
        dati = await self._store.async_load()
        self._salvati = dati if isinstance(dati, dict) else {}

    def di(self, vin: str) -> SaluteBatteria:
        # Nel file il telaio non ci va: basta un'impronta per ritrovare la stessa auto.
        chiave = hashlib.sha256(vin.encode()).hexdigest()[:16]
        if chiave not in self._conti:
            self._conti[chiave] = SaluteBatteria(self._salvati.get(chiave))
        return self._conti[chiave]

    def salva(self) -> None:
        self._store.async_delay_save(lambda: {k: c.da_salvare() for k, c in self._conti.items()}, _SALVA_DOPO_S)

    async def togli(self) -> None:
        await self._store.async_remove()
