# Changelog

Tutte le modifiche degne di nota di questo progetto.

Il formato segue [Keep a Changelog](https://keepachangelog.com/it/1.1.0/) e il
progetto usa il [Versionamento Semantico](https://semver.org/lang/it/).

## [0.2.1] - 2026-12-16

### Modificato

- Room Climate compare ora in **Integrazioni** (tipo `service`) invece che tra
  gli Helper: tutte le stanze sono raggruppate nella sua scheda e si aggiungono
  da *Aggiungi integrazione* o *Aggiungi voce*. Le stanze esistenti restano
  configurate e funzionanti.

## [0.2.0] - 2026-12-15

### Aggiunto

- **Termostati**: nuova opzione con tre modalità – *Separati* (default, fuori
  dalla media), *Nella media*, *Ignorati*. Per ogni termostato: temperatura
  impostata (anche `heat_cool`), scostamento termostato − stanza e distanza
  dal setpoint, sempre calcolati contro la media degli altri sensori.
- Attributo `thermostats` sul sensore *Temperatura media*.
- Diagnostica con termostati e dettaglio delle sorgenti.

### Modificato

- **Sorgenti attive** ora conta i **dispositivi fisici** (prima le letture per
  misura) e mostra il dettaglio per misura: nome, dispositivo, valore, stato e
  motivo.
- L'opzione booleana *Usa termostati* è sostituita dalla modalità; le stanze
  esistenti vengono migrate (attiva → *Nella media*, disattiva → *Separati*).
  Un'entità `climate` aggiunta a mano segue ora la modalità scelta.

## [0.1.0] - 2026-12-15

### Aggiunto

- Prima versione: una voce per stanza, sorgenti da Area HA più sensori
  aggiunti/esclusi a mano, entità `climate` opzionali.
- Medie di temperatura, umidità, CO2, PM2.5, PM10, VOC, pressione e luminosità.
- Esclusione live dei sensori anomali (mediana + MAD, scostamento minimo,
  persistenza, isteresi); disaccordo segnalato con due soli sensori.
- Valori derivati: punto di rugiada, umidità assoluta, temperatura percepita,
  rischio muffa; raggruppamento dei derivati già misurati con modalità
  combinato / solo calcolato / preferisci misurato.
- Calibrazione (correzione) e peso per sensore.
- Segnalazioni: sensore binario *problema*, evento
  `ha_room_climate_outlier`, Riparazioni.
- Opzione per impostare le medie come sensori di temperatura e umidità
  dell'Area.
- Diagnostica scaricabile, traduzioni italiano e inglese, icona brand.
