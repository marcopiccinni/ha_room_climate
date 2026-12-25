# Room Climate per Home Assistant

Integrazione custom (HACS) che, **per ogni stanza**, raggruppa tutti i sensori
ambientali (temperatura, umidità, CO2, PM2.5, PM10, VOC, pressione,
luminosità), ne espone la **media** e calcola i **valori derivati** (punto di
rugiada, umidità assoluta, temperatura percepita, rischio muffa).

Con tre o più sensori della stessa misura riconosce **live** quelli che si
discostano dagli altri, li **esclude dalla media** e lo segnala con un sensore
binario, un evento e una segnalazione in *Impostazioni → Riparazioni*.

- Dominio: `ha_room_climate`
- Piattaforme: `sensor`, `binary_sensor`
- Configurabile solo da interfaccia; tutte le stanze sono raggruppate sotto
  la scheda **Room Climate** in *Integrazioni*
- Una voce di configurazione **per stanza**

## Perché non il gruppo o `min_max`?

Gli helper nativi *Gruppo* e *Min/Max* fanno già media e mediana di una lista
fissa di entità. Room Climate in più:

- **trova da solo i sensori dell'Area**, compresi quelli aggiunti in seguito,
  per tutte le misure ambientali;
- **esclude i sensori anomali** con un metodo robusto, solo se l'anomalia
  persiste, e li reinserisce quando rientrano;
- **segnala** il problema (sensore binario, evento, Riparazioni);
- calcola i **valori derivati** e li confronta con quelli misurati dai
  dispositivi;
- gestisce **calibrazione e peso** per sensore;
- può impostare le medie come **sensori di temperatura e umidità dell'Area**,
  così le mostrano le card di area e gli assistenti vocali.

## Installazione

1. HACS → *Integrazioni* → menu ⋮ → *Repository personalizzati* →
   `https://github.com/marcopiccinni/ha_room_climate`, categoria *Integrazione*.
2. Installa **Room Climate** e riavvia Home Assistant.
3. *Impostazioni → Dispositivi e servizi → Aggiungi integrazione → Room Climate*.
   Per altre stanze: scheda **Room Climate** → *Aggiungi voce*.

Richiede Home Assistant 2026.10 o successivo.

## Configurazione

Alla creazione scegli:

| Campo | Descrizione |
| --- | --- |
| Nome stanza | Facoltativo: se vuoto usa il nome dell'area |
| Area | Tutti i sensori ambientali dell'area (dell'entità o del suo dispositivo) |
| Sensori aggiuntivi | Entità fuori dall'area da usare comunque |
| Sensori esclusi | Entità dell'area da non usare mai |
| Termostati e climatizzatori | **Separati** (default), **Nella media** o **Ignorati**: vedi [Termostati](#termostati) |

Vengono ignorati in automatico: sensori **diagnostici** (es. temperatura interna
di una presa), sensori disabilitati o nascosti, sensori che sono già aggregati
(`group`, `min_max`, `statistics`, `template`, `filter`, `mold_indicator`, …) e
lo **stesso dispositivo esposto due volte** (es. tramite due bridge). Un sensore
aggiunto a mano viene sempre usato.

Dalle **opzioni** (menu *Configura*):

- **Sorgenti** – area, sensori aggiunti/esclusi, modalità dei termostati.
- **Rilevamento anomalie** – sensibilità `k`, sensori minimi, persistenza,
  dopo quanto aprire una riparazione, dopo quanto ignorare un sensore muto.
- **Scostamento minimo per misura** – sotto questa distanza dalla mediana un
  sensore non è mai anomalo (default: 1,5 °C, 8 %, 250 ppm CO2, 10 µg/m³ PM2.5,
  3 hPa, …).
- **Calibrazione e peso per sensore** – correzione da sommare e peso nella
  media (0 = usato solo per rilevare anomalie).
- **Valori derivati e area** – modalità di combinazione dei derivati, peso del
  valore calcolato, imposta le medie come sensori dell'area.

## Cosa crea

Per ogni stanza un dispositivo assegnato all'area. Se la stanza ha lo stesso nome
dell'area il dispositivo si chiama *Clima*, quindi gli id sono del tipo
`sensor.soggiorno_clima_temperatura_media`; altrimenti al posto di `clima` c'è
il nome della stanza.

| Entità | Descrizione |
| --- | --- |
| `sensor.<area>_clima_temperatura_media` | Media della temperatura |
| `sensor.<area>_clima_umidita_media` | Media dell'umidità |
| `sensor.<area>_clima_co2_media`, `…_pm2_5_medio`, `…_pm10_medio`, `…_voc_medio`, `…_pressione_media`, `…_luminosita_media` | Create solo se nella stanza c'è almeno un sensore di quel tipo |
| `sensor.<area>_clima_punto_di_rugiada` | Calcolato e/o misurato |
| `sensor.<area>_clima_umidita_assoluta` | g/m³ |
| `sensor.<area>_clima_temperatura_percepita` | Formula di Steadman senza vento (interni) |
| `sensor.<area>_clima_rischio_muffa` | Basso / Medio / Alto (UR ≥ 60 % medio, ≥ 70 % alto) |
| `binary_sensor.<area>_clima_sensore_anomalo` | Classe *problema*: acceso se una sorgente è esclusa o i sensori non concordano |
| `sensor.<area>_clima_sorgenti_attive` | Diagnostico: **dispositivi** usati, con il dettaglio delle sorgenti (vedi sotto) |
| `sensor.<area>_clima_sorgenti_temperatura`, `…_sorgenti_umidita`, `…_sorgenti_co2`, … | Diagnostici: **nomi dei dispositivi** usati per ogni misura (vedi sotto) |
| `sensor.<area>_clima_temperatura_impostata_<termostato>` | Temperatura impostata sul termostato |
| `sensor.<area>_clima_scostamento_<termostato>` | Temperatura del termostato − media della stanza |
| `sensor.<area>_clima_distanza_dal_setpoint_<termostato>` | Temperatura impostata − media della stanza |

Attributi dei sensori medi: `sources`, `used`, `excluded` (con valore e
scostamento), `invalid` (motivo: `unavailable`, `stale`, `unit`, …), `median`,
`min`, `max`, `spread`, `threshold`, `disagreement`; per i derivati anche
`computed` e `computed_vs_measured_delta`. Questi attributi **non vengono
salvati nello storico**, per non appesantire il database.

## Come funziona il rilevamento anomalie

Per ogni misura:

1. Si scartano le sorgenti `unavailable`/`unknown`, non numeriche, con unità
   sconosciute o **mute** da più del tempo impostato. Conta l'ultimo *invio*
   (`last_reported`), non l'ultimo cambio di valore: un sensore Zigbee stabile
   non viene scartato.
2. Le unità vengono convertite (°F → °C, inHg/Pa → hPa, …) e si applica la
   calibrazione.
3. **Con 2 sensori** non si può sapere chi sbaglia: nessuno viene escluso, ma
   se differiscono di più del doppio dello scostamento minimo per più del tempo
   di persistenza la stanza viene segnalata come *disaccordo*.
4. **Con 3 o più** si calcolano mediana e MAD (deviazione assoluta mediana).
   Una sorgente è candidata se dista dalla mediana più di `k × 1,4826 × MAD`
   **e** più dello scostamento minimo.
5. Viene **esclusa** solo se resta candidata per tutta la *persistenza*
   (default 10 minuti): così accensione del riscaldamento, una doccia o sensori
   più lenti non causano falsi allarmi. **Rientra** quando torna sotto il 70 %
   della soglia (isteresi).
6. La media è pesata con i pesi impostati.

### Valori derivati misurati

Se un dispositivo misura già il punto di rugiada (riconosciuto dal nome o dalla
`translation_key`, es. *dew point*, *rugiada*), la temperatura percepita o
l'umidità assoluta, viene raggruppato con le altre sorgenti di quel tipo.
Modalità:

- **Combinato** (default): il valore calcolato dalle medie è una sorgente in più
  e passa negli stessi controlli. Un derivato misurato che si discosta troppo
  dal calcolato viene escluso e segnalato.
- **Solo calcolato**: lo stato è sempre il valore calcolato; i misurati servono
  solo per il confronto (e per le segnalazioni).
- **Preferisci misurato**: si usa la media dei misurati; il calcolato solo se
  mancano.

## Sorgenti attive

Lo stato è il numero di **dispositivi fisici** che contribuiscono alle medie:
un sensore che misura temperatura e umidità conta 1. Gli attributi spiegano il
dettaglio:

- `devices` – nomi dei dispositivi usati;
- `by_device` – per ogni dispositivo usato, le misure che fornisce
  (`measurements`) e le sue entità (`entities`);
- `entities_used` / `entities_total` – entità usate e trovate;
- `excluded` – letture escluse come anomale;
- `by_measurement` – per ogni misura, una riga per sorgente con `entity_id`,
  `name`, `device`, `value`, `status` (`used`, `candidate`, `excluded`,
  `invalid`, `compared`, `not_used`) e `reason` se non valida (`unavailable`,
  `stale`, `unit`, …) o non usata (`thermostat`). `compared` indica una sorgente
  solo confrontata con le altre (peso 0, o misurata in modalità *Solo
  calcolato*). `manual: true` indica una sorgente aggiunta a mano. Per i termostati c'è anche `attribute` (`current_temperature` o
  `current_humidity`).

### Elenco per tipo di dato

Per ogni misura c'è un sensore diagnostico – *Sorgenti temperatura*, *Sorgenti
umidità*, *Sorgenti CO2*, … – il cui stato è l'elenco dei dispositivi usati nella
media, ad esempio `Aqara studio, Sonoff finestra`. Attributi: `count`, `used` e
`not_used` (escluse, non valide o del termostato, con stato e motivo).

Per vedere tutto in una card *Markdown*:

```yaml
type: markdown
title: Sorgenti soggiorno
content: |
  {% set s = 'sensor.soggiorno_clima_sorgenti_attive' %}
  {% for d in state_attr(s, 'by_device') or [] %}
  - **{{ d.device }}** {% for m in d.measurements %}`{{ m }}` {% endfor %}
  {% endfor %}
  {% for misura, righe in (state_attr(s, 'by_measurement') or {}).items() %}
  **{{ misura }}**
  {% for r in righe %}
  - {{ '✅' if r.status in ['used', 'candidate'] else '🚫' }} {{ r.name }}{{ ': ' ~ r.value if r.value is defined }}{{ ' (' ~ (r.reason or r.status) ~ ')' if r.status != 'used' }}
  {% endfor %}
  {% endfor %}
```

## Termostati

Per le entità `climate` dell'area (o aggiunte a mano) si legge sempre la
temperatura **misurata** (`current_temperature`), mai quella impostata, per la
media. La modalità si sceglie in configurazione e nelle opzioni *Sorgenti*:

- **Separati** (default) – il termostato **non entra nella media** ma viene
  confrontato con essa. È la scelta consigliata: il sensore del termostato è
  spesso in un punto poco rappresentativo (a parete, vicino al termosifone per
  le valvole) e un riferimento indipendente serve per correggere il setpoint.
- **Nella media** – temperatura e umidità attuali del termostato contano come
  un sensore, con il rilevamento anomalie.
- **Ignorati** – nessuna entità per i termostati.

La modalità vale anche per i **sensori esposti dallo stesso dispositivo** del
termostato (es. `sensor.termostato_temperatura`): in *Separati* e *Ignorati* non
entrano nella media e non vengono segnalati come anomali; in *Nella media* la
stessa lettura conta una volta sola. Per usarne uno comunque, aggiungilo ai
*Sensori aggiuntivi*.

Un termostato è riconosciuto se il dispositivo ha un'entità `climate` (anche
disattivata) oppure se il suo **nome o modello** contiene *termostat*,
*thermostat* o *TRV*; per i sensori senza dispositivo vale il nome dell'entità.
Se il tuo ha un altro nome e nessuna entità `climate`, aggiungilo ai *Sensori
esclusi*.

Nelle prime due modalità, per ogni termostato:

| Entità | Significato |
| --- | --- |
| Temperatura impostata | `temperature`; in `heat_cool` la media di `target_temp_low` e `target_temp_high` (anche come attributi) |
| Scostamento | termostato − stanza. Positivo = il termostato legge più caldo della stanza |
| Distanza dal setpoint | impostata − stanza. Positivo = la stanza è sotto la temperatura richiesta |

La "stanza" è sempre la media **degli altri sensori**: anche in modalità *Nella
media* il termostato non viene confrontato con se stesso. Attributi:
`thermostat_temperature`, `room_temperature`, `hvac_mode`, `hvac_action`,
`in_average`. Il sensore *Temperatura media* ha inoltre l'attributo
`thermostats` con il riepilogo.

Esempio: termostato a 23 °C, altri sensori in media a 20,5 °C, impostata 21,5
°C → scostamento **+2,5**, distanza dal setpoint **+1,0**: la stanza è un grado
sotto il richiesto mentre il termostato crede di averlo superato.

## Segnalazioni

- **Sensore binario** `…_sensore_anomalo`: immediato (dopo la persistenza),
  con attributo `problems`.
- **Riparazione** in *Impostazioni → Riparazioni* quando l'esclusione dura più
  del tempo impostato (default 30 minuti); si chiude da sola al rientro.
- **Evento** `ha_room_climate_outlier` con `room`, `area_id`, `measurement`,
  `kind` (`detected`, `cleared`, `disagreement`, `agreement`), `entity_id`,
  `value`, `median`, `deviation`.

Esempio di automazione per una notifica push:

```yaml
alias: Sensore climatico anomalo
triggers:
  - trigger: event
    event_type: ha_room_climate_outlier
    event_data:
      kind: detected
actions:
  - action: notify.mobile_app_telefono
    data:
      title: "{{ trigger.event.data.room }}"
      message: >
        {{ state_attr(trigger.event.data.entity_id, 'friendly_name') }}
        segna {{ trigger.event.data.value }}, mediana
        {{ trigger.event.data.median }}: escluso dalla media.
```

## Sviluppo

```bash
uv venv --python 3.14 .venv
uv pip install --python .venv/bin/python -r requirements_test.txt ruff
# Allinea le dipendenze alle versioni fissate da Home Assistant
uv pip install --python .venv/bin/python -r requirements_test.txt ruff \
  -c .venv/lib/python3.14/site-packages/homeassistant/package_constraints.txt
.venv/bin/ruff check custom_components tests
.venv/bin/python -m pytest -q
```

La logica (`measurements.py`, `aggregator.py`, `derived.py`) non dipende da Home
Assistant ed è testata a parte; i test in `tests/ha/` usano
`pytest-homeassistant-custom-component`.

## Licenza

MIT
