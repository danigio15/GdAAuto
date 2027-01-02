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
#: Tra due letture in carica più lontane di così, l'energia in mezzo non si sa…
BUCO_MASSIMO_S = 900.0
#: …a meno che la carica sia rimasta lì: allora in mezzo non è entrato niente, era una pausa.
PAUSA_FERMA = 0.5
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
        #: la ricarica che si sta seguendo: si salva anche lei, per ritrovarla dopo un riavvio
        corso = dati.get("in_corso")
        self._in_corso: dict[str, Any] | None = dict(corso) if _intera(corso) else None

    def da_salvare(self) -> dict[str, Any]:
        corso = dict(self._in_corso) if self._in_corso is not None else None
        return {"ricariche": self.ricariche, "resistenze": self.resistenze, "in_corso": corso}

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
        """Segue la ricarica in corso. Vero se il conto è cambiato, anche solo di un passo.

        Una ricarica ha le sue pause: la colonnina che aspetta il sole, l'auto che si ferma un
        momento, Home Assistant che riparte. Finché la carica non si muove è sempre la stessa. Se
        invece si è mossa mentre non si guardava, quello misurato fin lì vale, e da qui si ricomincia.
        """
        c = self._in_corso
        nuova = False
        if c is not None and ora.carica < c["ultima"] - PAUSA_FERMA:
            # La carica è scesa: l'auto è stata usata.
            nuova, c = self._chiudi(), None
        if not ora.in_carica:
            return nuova
        passo = (ora.quando - prima.quando).total_seconds() if prima is not None and prima.in_carica else None
        di_seguito = passo is not None and passo <= BUCO_MASSIMO_S
        if c is not None and not di_seguito and ora.carica > c["ultima"] + PAUSA_FERMA:
            nuova, c = self._chiudi() or nuova, None
        if c is None:
            self._in_corso = {
                "inizio": ora.quando.isoformat(timespec="seconds"),
                "da": ora.carica,
                "a": ora.carica,
                "ultima": ora.carica,
                "wh": 0.0,
                "gradi": 0.0,
                "letture": 0,
            }
            c = self._in_corso
        elif di_seguito and prima is not None and passo is not None and ora.carica <= TETTO:
            # La media delle due potenze, per il tempo passato tra l'una e l'altra.
            c["wh"] += (prima.volt * abs(prima.ampere) + ora.volt * abs(ora.ampere)) / 2 * passo / 3600
            c["a"] = ora.carica
        elif not di_seguito and ora.carica <= TETTO:
            # Riprende dopo una pausa: il mezzo punto che si è mosso intanto non è energia misurata.
            c["da"] += ora.carica - c["ultima"]
            c["a"] = ora.carica
        c["ultima"] = ora.carica
        if ora.gradi is not None:
            c["gradi"] += ora.gradi
            c["letture"] += 1
        return True

    def _chiudi(self) -> bool:
        """Mette via la ricarica finita, se fa testo."""
        riga = self._misurata()
        self._in_corso = None
        if riga is None:
            return False
        self.ricariche.append(riga)
        del self.ricariche[:-RICARICHE_TENUTE]
        return True

    def _misurata(self) -> dict[str, Any] | None:
        """La ricarica in corso come riga del conto, se ha già abbastanza punti per fare testo."""
        c = self._in_corso
        if c is None:
            return None
        punti = c["a"] - c["da"]
        if punti < PUNTI_MINIMI or c["da"] < INIZIO_MINIMO or c["wh"] <= 0:
            return None
        kwh = c["wh"] / 1000
        if not 5 <= kwh / punti * 100 <= 250:
            return None
        return {
            "quando": c["inizio"],
            "kwh": round(kwh, 3),
            "punti": round(punti, 1),
            "gradi": round(c["gradi"] / c["letture"], 1) if c["letture"] else None,
        }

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
        buone = self._buone()
        punti = sum(r["punti"] for r in buone)
        if punti < PUNTI_PER_DIRLA:
            return None
        return round(sum(r["kwh"] for r in buone) / punti * 100, 1)

    def _buone(self) -> list[dict[str, Any]]:
        # Anche quella in corso, appena basta: non c'è da aspettare che stacchi.
        adesso = self._misurata()
        tutte = [*self.ricariche, adesso] if adesso is not None else self.ricariche
        return [r for r in tutte if _tiepida(r)][-RICARICHE_CONTATE:]

    @property
    def punti_misurati(self) -> int:
        """Quanti punti di carica si sono già misurati, dei ``PUNTI_PER_DIRLA`` che servono."""
        punti = sum(r["punti"] for r in self._buone())
        c = self._in_corso
        if c is not None and self._misurata() is None and c["da"] >= INIZIO_MINIMO:
            punti += max(0.0, c["a"] - c["da"])
        return int(min(punti, PUNTI_PER_DIRLA))

    def a_che_punto(self, chiave: str) -> dict[str, int] | None:
        """Per un'entità che non ha ancora il suo numero: quanto si è misurato, e quanto serve."""
        if chiave in (CAPACITA, SALUTE):
            return {"misurati": self.punti_misurati, "necessari": int(PUNTI_PER_DIRLA)}
        if chiave == RESISTENZA:
            return {"misurati": min(len(self.resistenze), RESISTENZE_PER_DIRLA), "necessari": RESISTENZE_PER_DIRLA}
        return None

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


def _intera(corso: Any) -> bool:
    campi = ("da", "a", "ultima", "wh", "gradi", "letture")
    return (
        isinstance(corso, dict)
        and isinstance(corso.get("inizio"), str)
        and all(isinstance(corso.get(c), int | float) for c in campi)
    )


def _tiepida(riga: dict[str, Any]) -> bool:
    gradi = riga.get("gradi")
    return not isinstance(gradi, int | float) or gradi >= FREDDO


class Magazzino:
    """I conti delle auto di una voce, tenuti tra un riavvio e l'altro."""

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.salute.{entry_id}")
        self._conti: dict[str, SaluteBatteria] = {}
        self._salvati: dict[str, Any] = {}
        self._in_attesa = False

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
        # In carica c'è qualcosa di nuovo a ogni lettura: chi sta già per scrivere non si rimanda, se no
        # non scriverebbe mai.
        if not self._in_attesa:
            self._in_attesa = True
            self._store.async_delay_save(self._tutto, _SALVA_DOPO_S)

    def _tutto(self) -> dict[str, Any]:
        self._in_attesa = False
        return {k: c.da_salvare() for k, c in self._conti.items()}

    async def scrivi_ora(self) -> None:
        """Quando la voce si chiude: quello che manca si scrive subito, così chi riapre lo trova."""
        if self._in_attesa:
            await self._store.async_save(self._tutto())

    async def togli(self) -> None:
        await self._store.async_remove()
