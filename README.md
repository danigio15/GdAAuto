<p align="center">
  <img src="docs/logo/icona_512.png" alt="GdAAuto" width="220">
</p>

<h3 align="center">Tutte le auto elettriche in Home Assistant, con la stessa faccia. E le moto.<br>E dentro GdAHome e gdanav da sole.</h3>

<p align="center">
  53 marchi: 30 letti direttamente dal loro cloud, gli altri da Home Assistant
</p>

---

## Cos'è

GdAAuto è un'integrazione per Home Assistant. Prende la tua auto elettrica,
di qualunque marca, e la fa diventare **un dispositivo sempre uguale**: la
batteria si chiama `sensor.<auto>_batteria`, il cavo
`binary_sensor.<auto>_cavo_collegato`, la serratura `lock.<auto>_serratura`,
con le stesse unità e le stesse classi per tutte.

Per questo **la plancia di GdAHome e gdanav la riconoscono da sole**: scegli
il dispositivo GdAAuto e tutte le caselle si riempiono, senza scrivere un
`entity_id`. Una prova automatica lo controlla col codice vero di tutte e due
a ogni modifica.

## Si comincia dal marchio

Aggiungi GdAAuto e **scegli il marchio** della tua auto. Da lì parte la sua
strada:

- **Il marchio è nativo**: GdAAuto parla direttamente col cloud del
  costruttore, e chiede quello che serve a quella marca (email e password,
  un codice da confermare sul sito, l'accesso col browser…).
- **Il marchio non è in elenco**: scegli «Un'altra marca» e prendi l'auto
  da qualunque integrazione già presente in Home Assistant.

Tutto quello che è nativo è **gratis**: usa gli stessi servizi dell'app del
costruttore, senza abbonamenti in più. L'unica eccezione è Tesla, vedi sotto.

## I marchi nativi

| Marchio | Si entra con | Legge | Comanda |
| --- | --- | :---: | --- |
| **Leapmotor** (T03, B05, B10, C10, C16) | account condiviso; il certificato dell'app si scarica da solo | ✓ | chiudi e apri, clima, ricarica, limite, trova, destinazione (col PIN dell'auto) |
| **Tesla** | app sviluppatore Tesla (Fleet API) | ✓ | chiudi e apri, clima, ricarica, limite, trova, destinazione |
| **Peugeot, Citroën, DS, Opel, Vauxhall** | login nel browser, codice incollato | ✓ | nessuno, per ora |
| **Fiat, Abarth, Jeep, Alfa Romeo, Lancia, Maserati** | email e password dell'app (Uconnect) | ✓ | chiudi e apri, clima, ricarica, trova (col PIN dell'app) |
| **Renault, Dacia, Alpine** | email e password, codice per email se chiesto | ✓ | clima, ricarica, limite, trova (secondo il modello) |
| **Kia, Hyundai, Genesis** (auto europee) | email e password dell'app | ✓ | chiudi e apri, clima, ricarica, limite, destinazione, trova sulle auto recenti (col PIN dell'app) |
| **BMW, Mini** | codice da confermare sul sito MyBMW (CarData) | ✓ | nessuno: BMW CarData è solo lettura |
| **Mercedes-Benz** | email e password di un account invitato | ✓ | chiudi e apri, clima, limite, trova (apri col PIN) |
| **Toyota, Lexus** | email e password di MyToyota / Lexus Link+ | ✓ | chiudi e apri, clima (secondo l'auto) |
| **MG** | email e password di un account secondario | ✓ | chiudi e apri, clima, ricarica, limite, trova |
| **Polestar** | Polestar ID | ✓ | nessuno: Polestar non li apre a terzi |
| **Zontes** (moto col modulo 4G) | account e password dell'app Zontes | ✓ | nessuno: chiudere e aprire restano all'app |
| **NIU** (scooter) | email e password dell'app NIU | ✓ | nessuno: NIU non li apre a terzi |
| **Zero Motorcycles** | utente e password dell'app Zero | ✓ | nessuno: il cloud si legge soltanto |
| **Silence** (S01, S02, Seat MÓ) | email e password dell'app Silence | ✓ | nessuno: restano all'app |
| **Volkswagen** (ID.3/4/5/7, ID.Buzz, e-Golf, e-up!, plug-in) | login nel browser, indirizzo finale incollato | ✓ | chiudi e apri (S-PIN), clima, ricarica, limite, trova |
| **Audi** (e-tron, TFSI e) | codice da confermare (Europa, Canada) o login nel browser (Stati Uniti) | ✓ | chiudi e apri (S-PIN), clima, ricarica, limite, trova |
| **Škoda** (Enyaq, Elroq, plug-in iV) | login nel browser, indirizzo finale incollato | ✓ | chiudi e apri (S-PIN), clima, ricarica, limite, trova |
| **Seat, Cupra** (Born, Tavascan, Raval, e-HYBRID) | email e password dell'account, dal portale dati europeo; oppure login nel browser (cloud dell'app, oggi chiuso ai terzi) | ✓ | dal portale nessuno: si legge soltanto. Dal cloud dell'app: chiudi e apri (S-PIN), clima, ricarica, limite, trova, destinazione |
| **Porsche** (Taycan, Macan Electric, E-Hybrid) | login nel browser, indirizzo finale incollato | ✓ | chiudi e apri (PIN), clima, ricarica, limite, trova |
| **Volvo** (EX30, EX40, EX90, plug-in) | applicazione sviluppatore Volvo, poi login nel browser | ✓ | chiudi e apri, clima, trova |
| **Ford** (Mustang Mach-E, Explorer, Capri, Puma Gen-E, plug-in) | login nel browser, indirizzo finale incollato | ✓ | chiudi e apri, clima, ricarica, limite, trova |
| **Jaguar, Land Rover** | email e password di InControl | ✓ | chiudi e apri, clima, ricarica, limite, trova (secondo l'abbonamento) |
| **Nissan** (Ariya, Leaf, Micra) | login nel browser; email e password per le Leaf 2011-2019 | ✓ | clima, ricarica, trova (secondo l'auto) |
| **BYD** | email e password di un account dedicato; i dati dell'app si scaricano da soli | ✓ | chiudi e apri, clima, ricarica, trova (col PIN) |
| **smart** (#1, #3, #5) | login nel browser, indirizzo finale incollato | ✓ | chiudi e apri, clima, ricarica, limite, trova, destinazione |
| **Lynk & Co** (01, 02, 08) | login nel browser, indirizzo finale incollato | ✓ | chiudi e apri, clima, ricarica, limite, trova |
| **Zeekr** (001, 7X, X) | email e password + le chiavi dell'app | ✓ | chiudi e apri, clima, ricarica, limite, luci, destinazione |
| **Honda** (e, e:Ny1, e:HEV) | email e password; la prima volta il link per email | ✓ | chiudi e apri, clima, ricarica, limite, trova (secondo l'auto) |
| **Mazda 6e** | email e password; la prima volta il codice per email | ✓ | chiudi e apri (PIN), clima, limite, trova |
| **NIO** (ET5, ET7, EL6, EL7, EL8) | applicazione personale NIO, poi login nel browser | ✓ | nessuno: l'API ufficiale è solo lettura |
| **Xpeng** (G6, G9, P7) | applicazione Enode, poi collegamento dell'account | ✓ | avvio e arresto della ricarica |
| **Rivian** (R1T, R1S, R2) | email e password, codice per SMS | ✓ | chiudi e apri, clima, ricarica, limite, trova (con la chiave di un telefono abbinato) |
| **Subaru** (Stati Uniti, Canada) | email e password, codice di verifica la prima volta | ✓ | chiudi e apri, clima, ricarica, trova (col PIN) |

Un comando compare solo se la tua auto lo accetta: GdAAuto lo chiede al cloud,
o lo sa dal modello. Nessuna di queste marche vede la tua password quando il
login è «nel browser»: entri sul sito del costruttore e incolli l'indirizzo
dove finisci.

**Quanto spesso legge**, se non scegli tu nelle opzioni:

| Marchio | Da ferma | In marcia o in carica |
| --- | --- | --- |
| Leapmotor | 1 min | 15 s |
| BYD, Ford | 5 min | 1 min |
| Stellantis | 5 min | 1 min |
| Volvo, Rivian, smart, Zeekr, Mazda 6e, NIO | 5 min | 2 min |
| Subaru, Xpeng | 5 min | 3 min |
| Tesla, Polestar, NIU, Zero Motorcycles | 10 min | 2 min |
| Zontes | 10 min | 1 min |
| Volkswagen | 10 min | 3 min |
| Kia, Hyundai, Genesis, Mercedes, Renault, Uconnect, Jaguar, Land Rover, Nissan, Honda, Seat, Cupra | 10 min | 5 min |
| Lynk & Co, Silence | 15 min | 2 min |
| Audi, Škoda, Porsche | 15 min | 5 min |
| Toyota | 15 min | 10 min |
| MG | 30 min | 5 min |
| BMW | 30 min | 30 min (50 letture al giorno per account) |

## Le altre auto

Le Mazda di MyMazda (MX-30, CX-60, CX-80) non si leggono: il loro cloud vuole
una protezione anti-bot che GdAAuto non aggira. La Mazda 6e invece è nativa.

Per un'auto qualunque che ha già un'integrazione in Home Assistant c'è
«Un'altra marca»: GdAAuto guarda le entità del dispositivo dell'auto e
**propone da solo** quale è la batteria, quale l'autonomia, quale la
serratura. Tu controlli e confermi. I comandi passano per le entità vere
dell'auto.

## Cosa c'è nel dispositivo

| | Entità |
| --- | --- |
| **Batteria e strada** | batteria, autonomia, contachilometri, velocità, potenza, energia residua, marcia |
| **Ricarica** | in carica, cavo collegato, stato della ricarica, potenza di ricarica, tempo alla fine, limite di ricarica |
| **L'auto** | serratura, portiere, bagagliaio, finestrini, quadro acceso, clima, sentinella, posizione |
| **Diagnostica** | pressione delle quattro gomme, ultimo aggiornamento, pulsante «Aggiorna» |
| **Comandi** | chiudi e apri, clima, avvia e ferma la ricarica, limite di ricarica, trova l'auto (clacson e luci), manda una destinazione al navigatore dell'auto |

Un'entità nasce solo se la tua auto quel dato lo dice: una T03 non ha la
temperatura della batteria, e non avrai un sensore sempre «sconosciuto». Se il
dato arriva più tardi, per esempio alla prima ricarica, l'entità nasce allora.

## Leapmotor

1. **Un account dedicato.** Il cloud Leapmotor tiene una sola sessione per
   account: con lo stesso account l'app sul telefono verrebbe disconnessa.
   Crea un secondo account e, dall'app ufficiale, **condividi l'auto** con lui.
2. **Il certificato dell'app.** Il cloud vuole anche il certificato e la
   chiave dell'app Leapmotor, uguali per tutti. **Puoi lasciare vuoti i due
   campi**: GdAAuto li scarica da sola dal repository pubblico
   [markoceri/leapmotor-certs](https://github.com/markoceri/leapmotor-certs),
   controlla che siano quelli dell'app, validi e appaiati, e li salva nella
   configurazione. GdAAuto non li contiene: sono di Leapmotor. Se preferisci
   i tuoi, caricali dal dispositivo (PEM, DER o un `.p12` senza password),
   incollane il testo, o mettili in `/config/gdaauto/` come `app_cert.pem` e
   `app_key.pem`.
3. **Il PIN dei comandi** dell'app si scrive già nella configurazione (o
   dopo, nelle opzioni): GdAAuto lo prova subito e dice se è sbagliato. Senza
   PIN si legge tutto e non si comanda niente; la destinazione al navigatore
   va anche senza.

**Quanto spesso legge.** Leggere il cloud Leapmotor non sveglia l'auto e non
la scarica, quindi GdAAuto legge spesso: **ogni 15 secondi in marcia o in
carica**, ogni minuto da ferma. Così GdAHome e gdanav vedono subito una
ricarica che parte o un viaggio che comincia. Si cambia nelle opzioni (non
meno di 10 secondi). Quando qualcuno preme «Aggiorna», o gdanav in viaggio
chiede dati freschi, si legge subito: una lettura sola anche se la chiedono
in tanti, mai più di una ogni 30 secondi.

## Tesla

GdAAuto usa la **Fleet API**, l'API ufficiale di Tesla. Serve un'app
sviluppatore Tesla:

1. **L'app su [developer.tesla.com](https://developer.tesla.com).** Indirizzo
   di ritorno `https://my.home-assistant.io/redirect/oauth`, permessi su dati,
   posizione, comandi e ricarica dell'auto. L'app va registrata nella regione
   dell'auto, con la chiave pubblica pubblicata sul tuo dominio: è lo stesso
   passo che fa l'integrazione Tesla Fleet di Home Assistant. **Se usi già
   Tesla Fleet, l'app ce l'hai: va bene la stessa.**
2. **Le credenziali in Home Assistant.** Impostazioni → Dispositivi e servizi
   → Credenziali applicative → aggiungi, integrazione **GdAAuto**, con il
   Client ID e il Client Secret dell'app.
3. **Aggiungi GdAAuto → Tesla**, ed entra col tuo account Tesla. La regione
   la capisce da sola.

**Quanto costa.** La Fleet API si paga a consumo, ma Tesla regala a ogni
account sviluppatore un credito di 10 $ al mese. Una lettura completa costa
0,002 $, e chiedere se l'auto è sveglia non costa niente: con una o due auto
e il ritmo di GdAAuto si resta dentro il credito, quindi in pratica è
gratis. Chi non vuole un'app sviluppatore può usare un'integrazione Tesla
via Bluetooth (per esempio `ha-tesla-ble`, o un ESP32) e prendere l'auto
con «Un'altra marca».

**L'auto che dorme non si sveglia per leggerla**: ogni lettura e ogni
sveglia costano a chi ha l'app sviluppatore. Da addormentata restano gli
ultimi dati, con l'entità «In sonno» accesa; si sveglia solo per un comando.
Da ferma si legge ogni 10 minuti.

**I comandi firmati.** Le Tesla dal 2021 vogliono i comandi firmati con la
chiave dell'app (Vehicle Command Protocol). Indica nelle opzioni l'indirizzo
del proxy ufficiale di Tesla, `tesla-http-proxy`, che li firma: GdAAuto
manda lì i comandi e continua a leggere dalla Fleet API. Senza proxy i
comandi vanno solo sulle auto più vecchie, e GdAAuto dice perché quando
non passano.

## Stellantis

Peugeot, Citroën, DS, Opel e Vauxhall, elettriche e ibride plug-in, col
cloud dell'app del marchio (MyPeugeot, MyCitroën, MyDS, MyOpel, MyVauxhall).
Fiat, Abarth, Jeep, Alfa Romeo, Lancia e Maserati usano un altro cloud,
Uconnect, che è nativo anche lui.

1. **Aggiungi GdAAuto** e scegli il marchio: l'app giusta è già scelta,
   resta il paese.
2. **Entra nel browser di un computer**, col link che GdAAuto ti mostra e gli
   strumenti per sviluppatori aperti (F12, scheda Rete).
3. Alla fine il browser prova ad aprire un indirizzo come
   `mymap://oauth2redirect/it?code=…` e non ci riesce: **copialo e incollalo**
   in GdAAuto. Va bene anche solo il codice.

Email e password restano nel tuo browser: GdAAuto non le vede e non le
manda a nessuno. Il token si rinnova da solo; se un giorno non va più, Home
Assistant chiede di rifare il login.

## Le altre marche native

Basta scegliere il marchio: il modulo chiede solo quello che serve e spiega
in due righe cosa preparare. Le cose da sapere prima:

- **Un account dedicato** per Leapmotor, MG e Mercedes: con lo stesso
  account l'app sul telefono verrebbe disconnessa. Crea un secondo account e
  condividi (o invita) l'auto dall'account principale.
- **BMW e Mini** si collegano con CarData: nel portale MyBMW crei un Client
  ID, lo incolli in GdAAuto e confermi il codice sul sito. BMW concede 50
  letture al giorno per account, e GdAAuto rallenta da sola se le auto sono
  più di una.
- **Renault, Dacia e Alpine** a volte chiedono un codice per email: scrivilo
  nel campo «codice» e conferma di nuovo. GdAAuto tiene il token, non la
  password.
- **Kia, Hyundai, Genesis, Toyota, Lexus e Uconnect** danno i dati che l'auto ha mandato l'ultima
  volta: GdAAuto non la sveglia per leggerla. MG invece si sveglia a ogni
  lettura, per questo legge ogni mezz'ora.
- **Polestar** e **BMW** si leggono soltanto: i costruttori non aprono i
  comandi alle app di terzi.
- **Seat e Cupra** hanno due strade. Da giugno 2026 il cloud delle app My
  SEAT e My CUPRA risponde solo all'app ufficiale (Firebase App Check), e a
  GdAAuto dice 403. La strada che resta è il **portale dati europeo** (EU
  Data Act) del gruppo Volkswagen, che la legge obbliga a tenere aperto a
  chi ha l'auto:
  1. entra dal browser su `eu-data-act.vwgroup-datahub.com` con l'account
     dell'app e accetta quello che chiede;
  2. apri «Vehicle details» della tua auto e, in «Get customised data»,
     crea la richiesta: tutti i gruppi di dati, ogni 15 minuti, senza
     scadenza;
  3. in GdAAuto scegli Seat o Cupra e scrivi **email e password**
     dell'account.

  I primi file arrivano dopo qualche ora (a volte un giorno): nel frattempo
  GdAAuto dice che sta aspettando e riprova da solo. Da lì i dati si
  aggiornano a ogni file, cioè ogni quarto d'ora circa, e **si leggono
  soltanto**: batteria, autonomia, chilometri, ricarica, cavo, posizione,
  serrature, porte e finestrini, temperatura esterna, batteria a 12 V.
  Niente comandi. Il portale è un sito e non dà un token da rinnovare: per
  rientrare quando la sessione scade **GdAAuto tiene email e password in
  Home Assistant**, insieme alla voce (non escono da lì, e nella diagnostica
  sono coperte). È l'unica marca per cui lo fa. Questa strada è scritta su
  quello che ha documentato chi ha studiato il portale e **non è stata
  provata contro un account vero**. Lasciando vuote email e password si usa
  ancora il login nel browser del cloud dell'app, per quando (e se) tornerà
  a rispondere.
- **Le moto e gli scooter** (Zontes, NIU, Zero Motorcycles, Silence) si
  leggono soltanto, e solo quelli che l'app della marca vede **anche da
  lontano**: serve il modulo cellulare montato e acceso. Una moto che parla
  con l'app solo col Bluetooth, da vicino, non manda niente a nessun cloud.
  Queste quattro marche sono scritte sui protocolli descritti da chi ha
  studiato le app, e **non sono state provate contro un account vero**: se la
  tua non entra, apri una segnalazione con la diagnostica.
- **Zontes** tiene una sessione sola per account: entrando da GdAAuto l'app
  sul telefono può chiederti di rientrare. Meglio un secondo account a cui,
  dall'app, hai dato la moto in uso. Il cloud è quello delle moto col modulo
  4G: per una Zontes venduta in Europa bisogna che il modulo ci sia e che
  l'app la veda da lontano.

## La sicurezza dei comandi

- **Aprire l'auto da lontano è spento** finché non lo accendi nelle opzioni.
  Chiudere si può sempre.
- Ogni comando si accende o si spegne a parte, nelle opzioni.
- Il PIN, la password, i token e i certificati non escono mai da Home
  Assistant. I certificati stanno in `.storage/gdaauto`, leggibili solo da
  Home Assistant.
- La diagnostica toglie email, password, PIN, token, VIN, targa e posizione.

## Come arriva a GdAHome e a gdanav

- **GdAHome.** Nella plancia, quando aggiungi l'auto scegliendo integrazione
  e dispositivo, scegli **GdAAuto** e la tua auto. Batteria, autonomia, cavo,
  potenza, limite, serratura, finestrini, gomme e posizione si riempiono da
  soli.
- **gdanav.** Impostazioni → Dispositivi e servizi → Aggiungi integrazione →
  **gdanav**, e come dispositivo scegli quello **GdAAuto**. gdanav riconosce
  batteria, autonomia, ricarica, potenza, velocità, contachilometri,
  temperatura della batteria e posizione. In viaggio, quando gdanav chiede
  dati freschi, GdAAuto rilegge l'auto.

## Gli stessi dati in GdAAuto, gdanav e GdAHome

Ogni dato ha un nome solo nelle tre: l'elenco, con le unità e la casella
di GdAHome e il campo di gdanav per ciascuno, è in
[docs/DATI-AUTO.md](docs/DATI-AUTO.md). gdanav e GdAHome riconoscono le
entità di GdAAuto dalla chiave, non dal nome, quindi non si confondono
l'autonomia con quella di omologazione o il consumo con l'ultimo viaggio.

## Installare

1. **HACS** → i tre puntini → **Repository personalizzati**: incolla
   `https://github.com/danigio15/GdAAuto`, categoria **Integrazione**.
2. Cerca **GdAAuto**, installalo e **riavvia** Home Assistant.
3. **Impostazioni → Dispositivi e servizi → Aggiungi integrazione → GdAAuto**,
   e scegli il marchio dell'auto.

Serve Home Assistant 2025.3 o più nuovo. Va su ogni installazione, anche
Container e Core: è un'integrazione, non un add-on.

## Servizi

| Servizio | Cosa fa |
| --- | --- |
| `gdaauto.invia_destinazione` | manda nome, latitudine e longitudine al navigatore dell'auto |
| `gdaauto.aggiorna` | rilegge l'auto adesso |

## Rispetto alle integrazioni Leapmotor che ci sono già

GdAAuto nasce guardando [kerniger/leapmotor-ha](https://github.com/kerniger/leapmotor-ha),
[markoceri/leapmotor-api](https://github.com/markoceri/leapmotor-api),
[helix-git/ha-leapmotor-gateway](https://github.com/helix-git/ha-leapmotor-gateway)
e [leapmotor-mate](https://github.com/ProtossBlaster/leapmotor-mate). Cosa fa
di diverso:

- **Più marche, una faccia.** Le altre sono solo Leapmotor; GdAAuto mette
  26 marchi nativi e le auto di Home Assistant sotto le stesse entità.
- **Asincrona davvero.** Il TLS reciproco col cloud lo fa `aiohttp`; non si
  lancia `curl` in un processo a parte per ogni richiesta.
- **Il ritmo segue l'auto**: più spesso in marcia e in carica, meno da chiusa.
- **Aprire da lontano è spento di base.**
- **Provata contro un cloud finto col TLS reciproco vero**: login, firme,
  rinnovo del token, ripiego sulla C10, comandi col PIN.

Cosa ha preso da loro, e con quale licenza, è in
[RINGRAZIAMENTI.md](RINGRAZIAMENTI.md).

## Per chi sviluppa

Come aggiungere una marca: [docs/AGGIUNGERE-UNA-MARCA.md](docs/AGGIUNGERE-UNA-MARCA.md).

    pip install -r requirements_test.txt ruff
    ruff check custom_components tests && ruff format --check custom_components tests
    pytest

Le prove di `tests/test_sorelle.py` cercano gdanav e gdahomeapp accanto a
questa cartella, oppure in `GDANAV_DIR` e `GDAHOME_DIR`; senza, si saltano.
Il logo si rifà da `docs/logo/logo.svg` con `node docs/logo/rendi.mjs`.

## Avvertenze

GdAAuto non è prodotto né sostenuto da nessuno dei costruttori citati. Tranne
Tesla Fleet e BMW CarData, i cloud delle marche non sono documentati
pubblicamente: possono cambiare senza preavviso, e l'uso resta sotto le loro
condizioni. I comandi agiscono su
un'auto vera.

## Licenza

Licenza d'uso di GdAAuto 1.0 ([LICENSE](LICENSE)): il codice è pubblico per
essere letto, ma non è open source. Titolare Giovanni d'Aniello, distributore
CRV Immobiliare S.r.l.
