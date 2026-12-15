# Changelog

Tutte le modifiche degne di nota di questo progetto.

Il formato segue [Keep a Changelog](https://keepachangelog.com/it/1.1.0/) e il
progetto usa il [Versionamento Semantico](https://semver.org/lang/it/).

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
