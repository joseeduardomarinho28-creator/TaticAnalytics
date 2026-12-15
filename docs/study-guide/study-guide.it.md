# Guida allo studio di TaticAnalytics

**Lingua:** [English](study-guide.en.md) · [Português (Brasil)](study-guide.pt-BR.md) · [Español](study-guide.es.md) · Italiano · [Deutsch](study-guide.de.md) · [Français](study-guide.fr.md) · [العربية](study-guide.ar.md) · [Tutte le lingue](README.md)

[Indice della documentazione](../README.md) · [README del progetto](../../README.md)

TaticAnalytics usa i dati di tracciamento calcistico per calcolare la distanza percorsa e la velocità massima dei giocatori, il possesso palla e le heatmap, mappe che mostrano il tempo trascorso in ogni cella del campo di gioco. Questa guida lo usa come progetto di riferimento per imparare. Ti indica dove studiare, come studiare e come iniziare a costruire un progetto simile.

## Indice

- [A chi si rivolge questa guida](#a-chi-si-rivolge-questa-guida)
- [Parte 1 — Dove studiare](#parte-1--dove-studiare)
  - [Le tre parti](#le-tre-parti)
  - [Come fluiscono i dati](#come-fluiscono-i-dati)
  - [Mappa del core Java](#mappa-del-core-java)
  - [Mappa del frontend](#mappa-del-frontend)
  - [Mappa della pipeline di visione artificiale](#mappa-della-pipeline-di-visione-artificiale)
  - [Dove trovare gli argomenti in docs/README.md](#dove-trovare-gli-argomenti-in-docsreadmemd)
- [Parte 2 — Come studiare](#parte-2--come-studiare)
  - [Tappa 0 — Esegui il progetto](#tappa-0--esegui-il-progetto)
  - [Tappa 1 — Il contratto JSON di tracciamento v1](#tappa-1--il-contratto-json-di-tracciamento-v1)
  - [Tappa 2 — Il modello di dominio e l'immutabilità](#tappa-2--il-modello-di-dominio-e-limmutabilità)
  - [Tappa 3 — Lettura e convalida dei dati in ingresso](#tappa-3--lettura-e-convalida-dei-dati-in-ingresso)
  - [Tappa 4 — Una prima metrica e la regola di continuità](#tappa-4--una-prima-metrica-e-la-regola-di-continuità)
  - [Tappa 5 — Il pattern Strategy](#tappa-5--il-pattern-strategy)
  - [Tappa 6 — Il pattern Observer](#tappa-6--il-pattern-observer)
  - [Tappa 7 — L'API REST, l'iniezione delle dipendenze e la gestione degli errori](#tappa-7--lapi-rest-liniezione-delle-dipendenze-e-la-gestione-degli-errori)
  - [Tappa 8 — Caricamenti, concorrenza e partite congelate](#tappa-8--caricamenti-concorrenza-e-partite-congelate)
  - [Tappa 9 — Test e integrazione continua](#tappa-9--test-e-integrazione-continua)
  - [Tappa 10 — Il core come JAR](#tappa-10--il-core-come-jar)
  - [Tappa 11 — La pipeline di visione artificiale](#tappa-11--la-pipeline-di-visione-artificiale)
  - [Tappa 12 — Il frontend JavaFX e il suo client HTTP](#tappa-12--il-frontend-javafx-e-il-suo-client-http)
  - [Tappa 13 — Caricamento con avanzamento e stati dei pannelli](#tappa-13--caricamento-con-avanzamento-e-stati-dei-pannelli)
- [Parte 3 — Come iniziare a costruire](#parte-3--come-iniziare-a-costruire)
  - [Traguardi](#traguardi)
  - [Decisioni da riprendere](#decisioni-da-riprendere)
  - [Errori comuni](#errori-comuni)
- [Glossario](#glossario)
- [Riferimenti ufficiali](#riferimenti-ufficiali)
- [Cosa manca ancora nel progetto](#cosa-manca-ancora-nel-progetto)

## A chi si rivolge questa guida

Vuoi imparare leggendo ed eseguendo un piccolo progetto reale scritto in più linguaggi, per poi costruirne una tua versione.

**Cosa devi sapere:**

- Nozioni di base di Java, tra cui classi, interfacce, generics, collezioni e record. Il progetto usa Java 17 come versione di riferimento.
- Nozioni di base di Python, tra cui funzioni, moduli ed esecuzione di uno script.
- Git, in particolare clonazione, branch (rami) e commit.
- Nozioni di base di HTTP e JSON, tra cui richieste, codici di stato e oggetti JSON.

**Cosa non serve sapere:**

- Analisi calcistica o visione artificiale. Il core Java e il frontend lavorano con valori espressi in metri e la guida spiega ogni termine quando lo introduce.
- Spring o JavaFX in anticipo. La guida rimanda alle righe di codice pertinenti e alla documentazione ufficiale.
- Apprendimento automatico. La guida presenta la pipeline di visione artificiale, cioè la sequenza di elaborazione, come produttore di JSON. Puoi studiare il resto senza eseguirla.

**Strumenti.** Ti servono JDK 17, Maven 3.9, Git e Python 3.12. Installa Python prima di iniziare, perché lo userai nelle [tappe 1](#tappa-1--il-contratto-json-di-tracciamento-v1), [4](#tappa-4--una-prima-metrica-e-la-regola-di-continuità), [9](#tappa-9--test-e-integrazione-continua) e [11](#tappa-11--la-pipeline-di-visione-artificiale). Le tappe che aprono finestre JavaFX richiedono una sessione grafica.

**Come usare la guida.** Leggi una volta la [Parte 1](#parte-1--dove-studiare), poi segui in ordine le tappe della [Parte 2](#parte-2--come-studiare). Ogni tappa ha la stessa struttura, con un obiettivo, le letture, gli aspetti da osservare, un esercizio e una verifica, ossia un comando da eseguire. Passa alla Parte 3 quando vuoi iniziare a costruire.

**Convenzioni per i comandi**

- Esegui ogni comando dalla radice del repository, salvo quando il testo prima del blocco indica un'altra cartella. I comandi Maven usano `-f` con il percorso di un file `pom.xml`, quindi puoi restare nella stessa cartella.
- Gli esempi usano la sintassi di PowerShell e riportano il comando per macOS e Linux quando è diverso.
- Racchiudi tra virgolette gli argomenti Maven `-D`, come nella documentazione del progetto, in modo che PowerShell li passi intatti.
- Gli esempi usano il comando `python`. Su Windows, se `python` non è disponibile, avvia Python 3.12 con `py -3.12`. Su macOS e Linux, usa `python3`.
- In alcune tappe servono due terminali. Nel terminale A avvia l'API e lascialo aperto. Nel terminale B esegui gli altri comandi. Ferma l'API con Ctrl+C quando la tappa lo indica.

La guida descrive lo stato attuale del repository. Rimanda alla documentazione del progetto senza copiarla, quindi tieni aperto [`docs/README.md`](../README.md) mentre leggi.

---

## Parte 1 — Dove studiare

### Le tre parti

| Parte | Linguaggio | Cartella | Funzione |
| --- | --- | --- | --- |
| Pipeline di visione artificiale | Python 3.12 | [`cv_pipeline/`](../../cv_pipeline/) | Esamina il video, calibra il campo di gioco (da pixel a metri), rileva gli oggetti in un fotogramma, esporta e convalida il JSON di tracciamento. |
| Core Java | Java 17, Spring Boot | [`java_core/`](../../java_core/) | Legge il JSON di tracciamento, calcola le metriche e le espone tramite un'API REST. Ha anche un punto di ingresso per la console. |
| Frontend | Java 17, JavaFX 21 | [`frontend/`](../../frontend/) | Client desktop dell'API REST con elenco dei giocatori, statistiche, heatmap e caricamento delle partite. |

Ogni parte è un progetto separato e ha un proprio processo di build. Le parti condividono soltanto il contratto JSON e l'API HTTP. La [decisione sull'architettura del frontend](../README.md#frontend-architecture-decision-ta-87) ne documenta il motivo.

### Come fluiscono i dati

```mermaid
flowchart LR
    V[Video] --> CV["cv_pipeline (Python): calibrazione e rilevamento in un fotogramma"]
    CV -. "osservazioni preparate a mano, in metri" .-> OBS["Osservazioni"]
    OBS --> EXP["exporter.py e validate_output.py"]
    EXP --> J["JSON di tracciamento v1"]
    J --> P["JsonFrameParser"]
    subgraph core ["java_core"]
        P --> F["Elenco di FrameData"]
        F --> A["AnalyticsService + strategie"]
        A --> C["AnalyticsController (REST)"]
    end
    C -->|HTTP e JSON| UI["frontend (JavaFX)"]
    UI -->|"caricamento (multipart)"| C
```

Oggi il flusso dal video al JSON è automatizzato solo in parte. La freccia tratteggiata indica la fase manuale. La pipeline di visione artificiale può calibrare il campo di gioco e rilevare gli oggetti in un singolo fotogramma. Può anche esportare e convalidare il JSON a partire dalle osservazioni che prepari tu. Il tracciamento tra fotogrammi e la classificazione delle squadre sono ancora da implementare (vedi i [limiti](#cosa-manca-ancora-nel-progetto)). Il repository include una [partita di esempio](../../java_core/src/main/resources/tracking_sample.json), con cui puoi studiare tutte le fasi successive anche senza un video. Trovi il flusso dettagliato nelle sezioni in inglese [Data Flow](../README.md#data-flow) e [Architecture](../README.md#architecture).

### Mappa del core Java

I package si trovano in [`java_core/src/main/java/com/taticanalytics/`](../../java_core/src/main/java/com/taticanalytics/). Le loro funzioni sono descritte nella sezione in inglese [Class Guide](../README.md#class-guide).

| Package | Da dove iniziare | Perché |
| --- | --- | --- |
| `model` | [`Entity`](../../java_core/src/main/java/com/taticanalytics/model/Entity.java), [`Player`](../../java_core/src/main/java/com/taticanalytics/model/Player.java), [`Ball`](../../java_core/src/main/java/com/taticanalytics/model/Ball.java), [`Referee`](../../java_core/src/main/java/com/taticanalytics/model/Referee.java), [`FrameData`](../../java_core/src/main/java/com/taticanalytics/model/FrameData.java), [`GameStatus`](../../java_core/src/main/java/com/taticanalytics/model/GameStatus.java) | Il vocabolario dell'intero progetto. Include anche le classi dei risultati [`PlayerStats`](../../java_core/src/main/java/com/taticanalytics/model/PlayerStats.java), [`HeatmapGrid`](../../java_core/src/main/java/com/taticanalytics/model/HeatmapGrid.java) e [`TrackedEntitySummary`](../../java_core/src/main/java/com/taticanalytics/model/TrackedEntitySummary.java). |
| `io` e `io.dto` | [`JsonFrameParser`](../../java_core/src/main/java/com/taticanalytics/io/JsonFrameParser.java), [`TrackingFileDTO`](../../java_core/src/main/java/com/taticanalytics/io/dto/TrackingFileDTO.java), [`FrameDataDTO`](../../java_core/src/main/java/com/taticanalytics/io/dto/FrameDataDTO.java), [`EntityDTO`](../../java_core/src/main/java/com/taticanalytics/io/dto/EntityDTO.java), [`InvalidTrackingDataException`](../../java_core/src/main/java/com/taticanalytics/io/InvalidTrackingDataException.java) | L'unico lettore del JSON di tracciamento, usato dalla console e dall'API. Vedi anche [`GameStatusClassifier`](../../java_core/src/main/java/com/taticanalytics/io/GameStatusClassifier.java) e [`ExportService`](../../java_core/src/main/java/com/taticanalytics/io/ExportService.java). |
| `validation` | [`CoordinateValidator`](../../java_core/src/main/java/com/taticanalytics/validation/CoordinateValidator.java), [`CoordinateSanitizer`](../../java_core/src/main/java/com/taticanalytics/validation/CoordinateSanitizer.java), [`FrameIntegrityChecker`](../../java_core/src/main/java/com/taticanalytics/validation/FrameIntegrityChecker.java), [`CoordinateStatus`](../../java_core/src/main/java/com/taticanalytics/validation/CoordinateStatus.java) | Come il core tratta i dati in ingresso non validi, ossia quando li conserva, riporta le coordinate entro i limiti o scarta le entità. |
| `service` | [`AnalyticsService`](../../java_core/src/main/java/com/taticanalytics/service/AnalyticsService.java), [`MatchStore`](../../java_core/src/main/java/com/taticanalytics/service/MatchStore.java) | La facade, ossia la classe che offre metodi semplici a console e API nascondendo le classi con cui collabora, e l'archivio in memoria delle partite. |
| `service.strategy` | [`MetricCalculationStrategy`](../../java_core/src/main/java/com/taticanalytics/service/strategy/MetricCalculationStrategy.java), [`MetricParams`](../../java_core/src/main/java/com/taticanalytics/service/strategy/MetricParams.java), [`DistanceSpeedStrategy`](../../java_core/src/main/java/com/taticanalytics/service/strategy/DistanceSpeedStrategy.java), [`PossessionStrategy`](../../java_core/src/main/java/com/taticanalytics/service/strategy/PossessionStrategy.java), [`HeatmapStrategy`](../../java_core/src/main/java/com/taticanalytics/service/strategy/HeatmapStrategy.java) | Gli algoritmi per calcolare le metriche. |
| `service.event` | [`PossessionObserver`](../../java_core/src/main/java/com/taticanalytics/service/event/PossessionObserver.java), [`PossessionChangeEvent`](../../java_core/src/main/java/com/taticanalytics/service/event/PossessionChangeEvent.java), [`PossessionTimelineObserver`](../../java_core/src/main/java/com/taticanalytics/service/event/PossessionTimelineObserver.java) | Il pattern Observer, in cui un soggetto notifica gli eventi agli iscritti. |
| `controller`, `config`, `exception` | [`AnalyticsController`](../../java_core/src/main/java/com/taticanalytics/controller/AnalyticsController.java), [`WebConfig`](../../java_core/src/main/java/com/taticanalytics/config/WebConfig.java), [`GlobalExceptionHandler`](../../java_core/src/main/java/com/taticanalytics/exception/GlobalExceptionHandler.java) | L'interfaccia HTTP, CORS (la regola del browser che limita le richieste da altre origini) e le risposte di errore. |
| `util` | [`MatchConstants`](../../java_core/src/main/java/com/taticanalytics/util/MatchConstants.java), [`LogSanitizer`](../../java_core/src/main/java/com/taticanalytics/util/LogSanitizer.java) | Le dimensioni del campo di gioco e le soglie raccolte in un unico punto, oltre alla registrazione sicura di testo non attendibile nei log. |
| Radice | [`Main`](../../java_core/src/main/java/com/taticanalytics/Main.java), [`Application`](../../java_core/src/main/java/com/taticanalytics/Application.java) | I punti di ingresso della console e di Spring Boot. |

I test riprendono la struttura dei package in [`java_core/src/test/java/com/taticanalytics/`](../../java_core/src/test/java/com/taticanalytics/).

### Mappa del frontend

I package si trovano in [`frontend/src/main/java/com/taticanalytics/frontend/`](../../frontend/src/main/java/com/taticanalytics/frontend/). Il [README del frontend](../../frontend/README.md) è in portoghese. La tabella lo riassume in italiano.

| Package | Da dove iniziare | Perché |
| --- | --- | --- |
| `app` | [`TaticAnalyticsApplication`](../../frontend/src/main/java/com/taticanalytics/frontend/app/TaticAnalyticsApplication.java), [`SceneManager`](../../frontend/src/main/java/com/taticanalytics/frontend/app/SceneManager.java) | Il punto di ingresso di JavaFX e l'oggetto che cambia la schermata FXML e gestisce il client HTTP condiviso. |
| `client` | [`AnalyticsApiClient`](../../frontend/src/main/java/com/taticanalytics/frontend/client/AnalyticsApiClient.java), [`AnalyticsApiConfig`](../../frontend/src/main/java/com/taticanalytics/frontend/client/AnalyticsApiConfig.java), [`ApiClientException`](../../frontend/src/main/java/com/taticanalytics/frontend/client/ApiClientException.java), [`ApiErrorTranslator`](../../frontend/src/main/java/com/taticanalytics/frontend/client/ApiErrorTranslator.java) | Il client HTTP, la sua configurazione e la conversione degli errori in messaggi per l'utente. |
| `client` (caricamento) | [`MatchUploadBody`](../../frontend/src/main/java/com/taticanalytics/frontend/client/MatchUploadBody.java), [`TrackingFileValidator`](../../frontend/src/main/java/com/taticanalytics/frontend/client/TrackingFileValidator.java), [`UploadProgress`](../../frontend/src/main/java/com/taticanalytics/frontend/client/UploadProgress.java), [`UploadValidationException`](../../frontend/src/main/java/com/taticanalytics/frontend/client/UploadValidationException.java) | La convalida locale del file prima dell'invio e il suo trasferimento in streaming con indicazione dell'avanzamento. |
| `concurrent` | [`ApiTasks`](../../frontend/src/main/java/com/taticanalytics/frontend/concurrent/ApiTasks.java) | Esegue le chiamate HTTP bloccanti fuori dal thread di JavaFX e riconsegna i risultati a quel thread. |
| `controller` | [`HomeController`](../../frontend/src/main/java/com/taticanalytics/frontend/controller/HomeController.java), [`PlayerAnalysisController`](../../frontend/src/main/java/com/taticanalytics/frontend/controller/PlayerAnalysisController.java), [`PlayerStatsController`](../../frontend/src/main/java/com/taticanalytics/frontend/controller/PlayerStatsController.java), [`MatchUploadController`](../../frontend/src/main/java/com/taticanalytics/frontend/controller/MatchUploadController.java) | Un controller per schermata o pannello. |
| `component` | [`DataStateView`](../../frontend/src/main/java/com/taticanalytics/frontend/component/DataStateView.java), [`FieldCanvas`](../../frontend/src/main/java/com/taticanalytics/frontend/component/FieldCanvas.java), [`FieldTransform`](../../frontend/src/main/java/com/taticanalytics/frontend/component/FieldTransform.java), [`PlayerHeatmapView`](../../frontend/src/main/java/com/taticanalytics/frontend/component/PlayerHeatmapView.java) | Gli stati di caricamento, contenuto, assenza di dati ed errore, il disegno del campo di gioco e la conversione da metri a pixel. |
| `model` | [`PlayerStats`](../../frontend/src/main/java/com/taticanalytics/frontend/model/PlayerStats.java), [`HeatmapGrid`](../../frontend/src/main/java/com/taticanalytics/frontend/model/HeatmapGrid.java) | Le rappresentazioni delle risposte dell'API definite nel frontend. |
| `ranking` | [`DistanceRanking`](../../frontend/src/main/java/com/taticanalytics/frontend/ranking/DistanceRanking.java), [`RankingLoader`](../../frontend/src/main/java/com/taticanalytics/frontend/ranking/RankingLoader.java) | Un pannello riutilizzabile ancora privo di un accesso dalla navigazione. |

Le schermate sono file FXML in [`frontend/src/main/resources/fxml/`](../../frontend/src/main/resources/fxml/), come [`home.fxml`](../../frontend/src/main/resources/fxml/home.fxml) e [`match-upload.fxml`](../../frontend/src/main/resources/fxml/match-upload.fxml). Il testo mostrato all'utente è in portoghese brasiliano.

### Mappa della pipeline di visione artificiale

I file sorgente si trovano in [`cv_pipeline/src/`](../../cv_pipeline/src/). Il [README della pipeline di visione artificiale](../../cv_pipeline/README.md) è in portoghese.

| File | Funzione |
| --- | --- |
| [`main.py`](../../cv_pipeline/src/main.py) | Esamina il video e i suoi metadati. |
| [`field_model.py`](../../cv_pipeline/src/field_model.py), [`calibration.py`](../../cv_pipeline/src/calibration.py), [`calibrate_click.py`](../../cv_pipeline/src/calibrate_click.py) | Il modello del campo di gioco con i nomi dei punti di riferimento, la trasformazione da pixel a metri e lo strumento che la costruisce a partire dai clic. |
| [`detect_frame.py`](../../cv_pipeline/src/detect_frame.py), [`compare_models.py`](../../cv_pipeline/src/compare_models.py) | Il rilevamento degli oggetti in un singolo fotogramma e il confronto tra modelli di rilevamento. |
| [`exporter.py`](../../cv_pipeline/src/exporter.py) | Scrive il JSON di tracciamento. È il punto di raccordo con il core Java. |
| [`validate_output.py`](../../cv_pipeline/src/validate_output.py) | Verifica che un file JSON rispetti il contratto dal lato del produttore. |

I test si trovano in [`cv_pipeline/tests/`](../../cv_pipeline/tests/).

### Dove trovare gli argomenti in docs/README.md

| Argomento | Sezione in inglese |
| --- | --- |
| Il formato del file in ingresso | [Tracking JSON v1 contract](../README.md#tracking-json-v1-contract) |
| Coordinate espresse sempre in metri | [Coordinate units](../README.md#coordinate-units-ta-43) |
| I dati che il lettore accetta, riporta entro i limiti o scarta | [Validation on load](../README.md#validation-on-load-ta-76) |
| Quali coppie di fotogrammi contribuiscono ai totali | [Frame continuity rule](../README.md#frame-continuity-rule) |
| Gioco in corso e gioco fermo | [Game status inference](../README.md#game-status-inference-ta-84) |
| Strategy, il pattern che raccoglie algoritmi intercambiabili dietro un'interfaccia comune, e Observer, con diagrammi | [Strategy](../README.md#design-pattern-strategy-ta-77), [Observer](../README.md#observer-pattern-ta-78) |
| Altri pattern | [DTO](../README.md#data-transfer-object-dto) (oggetti di trasferimento che rispecchiano la struttura dei dati in ingresso), [factory informale](../README.md#entity-selection-informal-factory), [oggetti immutabili](../README.md#immutable-objects), [iniezione delle dipendenze](../README.md#dependency-injection), [gestione centralizzata degli errori](../README.md#centralized-error-handling) |
| Classi del dominio | [Domain Model](../README.md#domain-model) e [`FrameData`](../README.md#framedata) |
| Endpoint, parametri e tabella degli errori | [REST API](../README.md#rest-api) |
| Archiviazione dei file caricati e concorrenza | [`MatchStore`](../README.md#matchstore-ta-81) e [Observing possession](../README.md#observing-possession-ta-83) |
| Comandi e test | [Running the Project](../README.md#running-the-project) e [Tests](../README.md#tests) |
| Formule delle metriche | [Algorithms / Implementation Notes](../README.md#algorithms--implementation-notes) |
| Limiti noti | [Current Limitations](../README.md#current-limitations) |

---

## Parte 2 — Come studiare

Segui le tappe in ordine e svolgi tutte le verifiche, perché ti dicono se hai capito la tappa. Se un comando fallisce, leggi il messaggio prima di cambiare qualcosa. Diversi test indicano la regola violata.

### Tappa 0 — Esegui il progetto

**Obiettivo.** Guarda il core Java in funzione prima di leggerne il codice.

**Letture.** Consulta le sezioni Getting Started e Usage del [README del progetto](../../README.md) e la sezione [Running the Project](../README.md#running-the-project).

**Osserva.** L'output della console elenca i fotogrammi, le statistiche per giocatore, i totali del possesso e la cronologia del possesso. L'API espone lo stesso motore tramite HTTP.

**Esercizio.** Esegui l'applicazione da console, poi avvia l'API e richiedi le statistiche di un giocatore. Esegui la console dalla radice del repository:

```powershell
mvn -f java_core/pom.xml test
mvn -f java_core/pom.xml compile exec:java "-Dexec.mainClass=com.taticanalytics.Main"
```

Poi avvia l'API nel terminale A e lasciala in esecuzione:

```powershell
mvn -f java_core/pom.xml spring-boot:run "-Dspring-boot.run.arguments=--server.address=127.0.0.1 --server.port=18081"
```

Apri il terminale B nella radice del repository e interroga l'API. In PowerShell usa `curl.exe`, perché `curl` è un alias di un altro comando. Su macOS e Linux, usa `curl`.

```powershell
curl.exe http://127.0.0.1:18081/api/v1/analytics/player/7/stats
```

Lascia aperto il terminale A per le tappe successive. Ferma l'API con Ctrl+C alla fine della [Tappa 8](#tappa-8--caricamenti-concorrenza-e-partite-congelate), oppure prima se una tappa ti chiede di riavviarla.

**Verifica.** `mvn test` termina con `BUILD SUCCESS` e la richiesta restituisce un oggetto JSON con `totalDistance` (metri), `maxSpeed` (m/s) e `maxSpeedKmh`, i campi di [`PlayerStats`](../../java_core/src/main/java/com/taticanalytics/model/PlayerStats.java). Per il giocatore 7 dell'esempio, `totalDistance` vale circa `1.993929`.

### Tappa 1 — Il contratto JSON di tracciamento v1

**Obiettivo.** Impara il formato dei dati in ingresso fino a saper scrivere a mano un file valido.

**Letture.** Leggi la sezione [Tracking JSON v1 contract](../README.md#tracking-json-v1-contract) in `docs/README.md`, l'[accordo sul formato e le questioni aperte](../reference/tracking-json-v1.md#tracking-json-v1-contract), più dettagliati nel README della radice, e il file [`tracking_sample.json`](../../java_core/src/main/resources/tracking_sample.json) incluso nel progetto.

**Osserva.**

- Le coordinate sono in metri su un campo di gioco di 105 per 68 m, con l'origine nell'angolo in alto a sinistra e `y` crescente verso il basso.
- `frame_id` parte da 1 e avanza senza salti. `timestamp` è `round(frame_id / frame_rate, 3)`, in secondi.
- L'identificativo della palla è 0, quelli dei giocatori partono da 1 e quelli degli arbitri da 1000. `team_id` vale 1 o 2 per i giocatori e `null` per le altre entità.
- Il formato prevede che un'entità non visibile sia omessa dal fotogramma. Il produttore non deve ripetere né interpolare la posizione dell'entità. Se un'entità ripete la posizione precedente in due fotogrammi consecutivi, il validatore Python lo segnala con un avviso, senza generare un errore.

**Esercizio.** Crea una copia dell'esempio con una `x` espressa in pixel ed esegui il validatore Python su entrambi i file. Prima salva questo script come `edit_sample.py` in una cartella temporanea fuori dal repository. Ti servirà anche per la [Tappa 4](#tappa-4--una-prima-metrica-e-la-regola-di-continuità).

```python
import json
import sys

mode, source, target = sys.argv[1], sys.argv[2], sys.argv[3]
with open(source, encoding="utf-8") as f:
    data = json.load(f)

if mode == "pixel":
    # Step 1: the first player of the first frame gets a pixel-scale x.
    for entity in data["frames"][0]["entities"]:
        if entity["type"] == "player":
            entity["x"] = 960.0
            break
elif mode == "gap":
    # Step 4: player 7 is missing from frame 14.
    for frame in data["frames"]:
        if frame["frame_id"] == 14:
            frame["entities"] = [e for e in frame["entities"] if e["id"] != 7]
else:
    sys.exit("mode must be pixel or gap")

with open(target, "w", encoding="utf-8") as f:
    json.dump(data, f)
```

Lo script scrive in UTF-8 senza marcatore dell'ordine dei byte (BOM), come richiesto dal validatore. Poi esegui questi comandi dalla radice del repository. In PowerShell:

```powershell
$work = Join-Path ([System.IO.Path]::GetTempPath()) "tatic-study"
New-Item -ItemType Directory -Force $work | Out-Null
# Save edit_sample.py in $work, then:
python "$work/edit_sample.py" pixel java_core/src/main/resources/tracking_sample.json "$work/pixel.json"
python cv_pipeline/src/validate_output.py java_core/src/main/resources/tracking_sample.json
python cv_pipeline/src/validate_output.py "$work/pixel.json"
```

Su macOS e Linux, usa `python3`:

```bash
work="${TMPDIR:-/tmp}/tatic-study"
mkdir -p "$work"
# Save edit_sample.py in "$work", then:
python3 "$work/edit_sample.py" pixel java_core/src/main/resources/tracking_sample.json "$work/pixel.json"
python3 cv_pipeline/src/validate_output.py java_core/src/main/resources/tracking_sample.json
python3 cv_pipeline/src/validate_output.py "$work/pixel.json"
```

**Verifica.** Con il file di esempio il validatore stampa `Tracking JSON validation: VALID`, con un avviso `quality.repeated_position`, e termina con codice `0`. Con la copia modificata stampa `Tracking JSON validation: INVALID`, segnala `entity.x_bounds` e termina con codice `1`. Leggi il codice di uscita con `$LASTEXITCODE` in PowerShell o con `$?` su macOS e Linux. Nella [Tappa 3](#tappa-3--lettura-e-convalida-dei-dati-in-ingresso) scoprirai perché il lettore Java tratta lo stesso file in modo diverso.

### Tappa 2 — Il modello di dominio e l'immutabilità

**Obiettivo.** Comprendi le classi i cui oggetti vengono passati tra tutte le altre classi.

**Letture.** Leggi [Domain Model](../README.md#domain-model), poi [`Entity`](../../java_core/src/main/java/com/taticanalytics/model/Entity.java), [`Player`](../../java_core/src/main/java/com/taticanalytics/model/Player.java), [`FrameData`](../../java_core/src/main/java/com/taticanalytics/model/FrameData.java) e [`HeatmapGrid`](../../java_core/src/main/java/com/taticanalytics/model/HeatmapGrid.java). Prosegui con [Immutable objects](../README.md#immutable-objects) e le [note su `FrameData`](../README.md#framedata).

**Osserva.**

- `Entity` è astratta. `Player`, `Ball` e `Referee` la estendono.
- Dopo la costruzione, un oggetto `FrameData` viene congelato con `freeze()`, cioè reso di sola lettura insieme alle sue entità. Da quel momento i setter di `FrameData`, `Entity` e `Player` lanciano `UnsupportedOperationException`. Il congelamento non sincronizza i thread. Occorre anche pubblicare il fotogramma in modo sicuro per gli altri thread, come fa `MatchStore` nella [Tappa 8](#tappa-8--caricamenti-concorrenza-e-partite-congelate).
- `getEntities()` restituisce una vista di sola lettura e `HeatmapGrid.getGrid()` restituisce una copia profonda.
- L'immutabilità riguarda solo una parte del modello. Durante la costruzione di un fotogramma puoi usare i setter.

**Esercizio.** Scrivi un test temporaneo e salvalo come `java_core/src/test/java/com/taticanalytics/Step2ExerciseTest.java`. Il test costruisce un `FrameData`, aggiunge un `Player`, chiama `freeze()` e verifica che `setX` fallisca.

```java
package com.taticanalytics;

import static org.junit.jupiter.api.Assertions.assertThrows;

import org.junit.jupiter.api.Test;

import com.taticanalytics.model.FrameData;
import com.taticanalytics.model.Player;

class Step2ExerciseTest {

    @Test
    void setterFailsAfterFreeze() {
        FrameData frame = new FrameData(1, 0.04);
        Player player = new Player(7, 60.0, 48.0, 1);
        frame.addEntity(player);
        frame.freeze();

        assertThrows(UnsupportedOperationException.class, () -> player.setX(1.0));
    }
}
```

```powershell
mvn -f java_core/pom.xml "-Dtest=Step2ExerciseTest" test
```

Deve essere eseguito un test, con esito `BUILD SUCCESS`. Alla fine elimina il file, che non fa parte del progetto. Poi annota quali classi di `model` sono immutabili e quali sono modificabili.

**Verifica.**

```powershell
mvn -f java_core/pom.xml "-Dtest=FrameDataTest,HeatmapGridTest" test
```

I test di entrambe le classi passano. Sai spiegare perché `getGrid()` copia ogni riga singolarmente invece di chiamare `clone()` sull'array esterno.

### Tappa 3 — Lettura e convalida dei dati in ingresso

**Obiettivo.** Segui la trasformazione di un JSON non attendibile in oggetti di dominio attendibili.

**Letture.** Leggi [`JsonFrameParser`](../../java_core/src/main/java/com/taticanalytics/io/JsonFrameParser.java) insieme ai tre record in [`io/dto`](../../java_core/src/main/java/com/taticanalytics/io/dto/), poi [`CoordinateValidator`](../../java_core/src/main/java/com/taticanalytics/validation/CoordinateValidator.java), [`CoordinateSanitizer`](../../java_core/src/main/java/com/taticanalytics/validation/CoordinateSanitizer.java), [`FrameIntegrityChecker`](../../java_core/src/main/java/com/taticanalytics/validation/FrameIntegrityChecker.java) e [`MatchConstants`](../../java_core/src/main/java/com/taticanalytics/util/MatchConstants.java). La documentazione è nelle sezioni [Validation on load](../README.md#validation-on-load-ta-76), [DTO](../README.md#data-transfer-object-dto) e [factory informale](../README.md#entity-selection-informal-factory).

**Osserva.**

- I DTO usano tipi wrapper, cioè tipi involucro come `Integer` e `Double`. Un valore mancante rimane quindi `null`, senza trasformarsi silenziosamente in zero.
- Una posizione può essere conservata, riportata entro i limiti (se dista al massimo 2 m dal campo di gioco) oppure comportare lo scarto dell'entità (se è più lontana). Se manca un campo richiesto dal lettore Java, viene rifiutato l'intero file.
- Il lettore Java richiede meno del contratto per i produttori. Per esempio, `match_info` ed `entities` sono obbligatori per il contratto e per il validatore Python, ma il lettore Java accetta un file in cui mancano. È una tolleranza mantenuta per i file più vecchi, non una regola da imitare.
- `CoordinateSanitizer` e `FrameIntegrityChecker` mantengono contatori, quindi il parser ne crea nuove istanze per ogni lettura. Queste classi non sono bean di Spring, ossia oggetti creati e collegati da Spring.
- Il lettore Java è volutamente più tollerante del validatore Python. Trovi l'elenco delle eccezioni in [Preserved legacy tolerances](../README.md#validation-on-load-ta-76).

**Esercizio.** Trova lo `switch` in `mapEntity`. Prevedi che cosa succede a un'entità con `"type": "coach"`, poi controlla in [`JsonFrameParserTest`](../../java_core/src/test/java/com/taticanalytics/io/JsonFrameParserTest.java).

**Verifica.**

```powershell
mvn -f java_core/pom.xml "-Dtest=JsonFrameParserTest,CoordinateValidatorTest,CoordinateSanitizerTest,FrameIntegrityCheckerTest" test
```

### Tappa 4 — Una prima metrica e la regola di continuità

**Obiettivo.** Leggi un algoritmo completo e impara la regola comune a tutte le metriche.

**Letture.** Leggi [`DistanceSpeedStrategy`](../../java_core/src/main/java/com/taticanalytics/service/strategy/DistanceSpeedStrategy.java), poi [Frame continuity rule](../README.md#frame-continuity-rule), [Distance](../README.md#distance) e [Speed](../README.md#speed). Per il gioco in corso, leggi [`GameStatusClassifier`](../../java_core/src/main/java/com/taticanalytics/io/GameStatusClassifier.java) e [Game status inference](../README.md#game-status-inference-ta-84). L'inferenza dello stato di gioco è disattivata per impostazione predefinita.

**Osserva.**

- La distanza è la somma dei tratti rettilinei tra fotogrammi consecutivi. Un tratto conta solo se gli identificativi dei fotogrammi sono consecutivi, entrambi i fotogrammi sono `IN_PLAY` e il giocatore compare in entrambi. La distanza è approssimata: prima di sommare i tratti, ogni posizione viene mediata con quelle vicine fino a 0,1 s prima e dopo, per ridurre il rumore del tracciamento. Questo smussamento non attraversa lacune né interruzioni di gioco, e la velocità non lo usa.
- Per ogni fotogramma iniziale, la finestra di velocità termina al primo fotogramma che raggiunge 0,5 s, con una tolleranza di 1 ms per l’arrotondamento dei riferimenti temporali. Il giocatore deve comparire in tutti i fotogrammi della finestra, che devono avere identificativi consecutivi ed essere `IN_PLAY`. Dividi lo spostamento in linea retta tra gli estremi per il tempo effettivamente trascorso. La velocità massima è il maggiore di questi valori e vale `null` se nessuna finestra soddisfa le condizioni.
- L'abbinamento usa `instanceof Player`. Un arbitro o la palla con lo stesso identificativo non vengono mai conteggiati come giocatori ([abbinamento delle entità](../README.md#entity-matching-ta-107)).

**Esercizio.** Rimuovi il giocatore 7 dal fotogramma 14 di una copia dell'esempio e prevedi la nuova distanza totale prima di eseguire i comandi. Il fotogramma resta nel file e scompare soltanto il giocatore. I tratti dal fotogramma 13 al 14 e dal 14 al 15 non contribuiscono più al totale. I fotogrammi 13 e 15 rimangono separati nel calcolo. Usa `edit_sample.py` della [Tappa 1](#tappa-1--il-contratto-json-di-tracciamento-v1) e l'API della [Tappa 0](#tappa-0--esegui-il-progetto) (terminale A). Nel terminale B, esegui questi comandi in PowerShell:

```powershell
$work = Join-Path ([System.IO.Path]::GetTempPath()) "tatic-study"
$api = "http://127.0.0.1:18081/api/v1/analytics"
python "$work/edit_sample.py" gap java_core/src/main/resources/tracking_sample.json "$work/gap.json"
$gapMatch = (curl.exe --fail-with-body -sS -F "file=@$work/gap.json" "$api/matches" | ConvertFrom-Json).matchId
curl.exe "$api/player/7/stats?matchId=$gapMatch"
```

Per macOS e Linux, usa questi comandi:

```bash
work="${TMPDIR:-/tmp}/tatic-study"
api=http://127.0.0.1:18081/api/v1/analytics
python3 "$work/edit_sample.py" gap java_core/src/main/resources/tracking_sample.json "$work/gap.json"
match_id=$(curl --fail-with-body -sS -F "file=@$work/gap.json" "$api/matches" | sed -E 's/.*"matchId":"([^"]+)".*/\1/')
curl "$api/player/7/stats?matchId=$match_id"
```

Il valore atteso di `totalDistance` è circa `1.923502`, a fronte di `1.993929` per l'esempio completo. La differenza, circa `0.070427` m, dipende dai due tratti rimossi e dallo smussamento, che ora si ferma alla lacuna. La lacuna interrompe le finestre di 0,5 s e riduce `maxSpeed` da circa 2,705 a 0,715 m/s. Il caso di test `shouldIgnoreDistanceCalculationWhenFrameGapIsGreaterThanOne` in [`AnalyticsServiceTest`](../../java_core/src/test/java/com/taticanalytics/service/AnalyticsServiceTest.java) copre l'altro caso previsto dalla regola, quello in cui manca l'identificativo di un fotogramma.

**Verifica.**

```powershell
mvn -f java_core/pom.xml "-Dtest=AnalyticsServiceTest,GameStatusClassifierTest" test
```

### Tappa 5 — Il pattern Strategy

**Obiettivo.** Comprendi perché gli algoritmi sono classi distinte dietro un'unica interfaccia.

**Letture.** Consulta la [sezione Strategy](../README.md#design-pattern-strategy-ta-77) e il relativo diagramma. Poi leggi [`MetricCalculationStrategy`](../../java_core/src/main/java/com/taticanalytics/service/strategy/MetricCalculationStrategy.java), [`MetricParams`](../../java_core/src/main/java/com/taticanalytics/service/strategy/MetricParams.java), [`PossessionStrategy`](../../java_core/src/main/java/com/taticanalytics/service/strategy/PossessionStrategy.java) e i costruttori di [`AnalyticsService`](../../java_core/src/main/java/com/taticanalytics/service/AnalyticsService.java).

**Osserva.**

- Un'unica interfaccia generica restituisce tre tipi di risultato diversi, ossia `PlayerStats`, una mappa dei secondi e una `HeatmapGrid`.
- `PossessionStrategy.perPlayer()` e `perTeam()` usano lo stesso algoritmo e differiscono solo per la funzione che sceglie la chiave.
- `MetricParams` è un record con metodi factory statici (`forPlayer`, `forPossession`, `forHeatmap`), così chi li chiama evita di scambiare gli argomenti posizionali.
- La documentazione descrive i costi di questa scelta. Ci sono più tipi da consultare e `MetricParams` espone tutti i campi a ogni algoritmo.

**Esercizio.** Scrivi una nuova strategia che conti i fotogrammi in cui compare un giocatore. Lascia intatto `AnalyticsService`. Salva il test temporaneo come `java_core/src/test/java/com/taticanalytics/Step5ExerciseTest.java`. Il test qui sotto contiene una possibile implementazione. Scrivi prima la tua, poi confrontale.

```java
package com.taticanalytics;

import static org.junit.jupiter.api.Assertions.assertEquals;

import java.io.IOException;
import java.util.List;

import org.junit.jupiter.api.Test;

import com.taticanalytics.io.JsonFrameParser;
import com.taticanalytics.model.Entity;
import com.taticanalytics.model.FrameData;
import com.taticanalytics.model.Player;
import com.taticanalytics.service.strategy.MetricCalculationStrategy;
import com.taticanalytics.service.strategy.MetricParams;

class Step5ExerciseTest {

    static class FramesWithPlayerStrategy implements MetricCalculationStrategy<Integer> {
        @Override
        public Integer calculate(List<FrameData> frames, MetricParams params) {
            int count = 0;
            for (FrameData frame : frames) {
                for (Entity entity : frame.getEntities()) {
                    if (entity instanceof Player && entity.getId() == params.entityId()) {
                        count++;
                        break;
                    }
                }
            }
            return count;
        }
    }

    @Test
    void player7AppearsInEveryFrameOfTheSample() throws IOException {
        List<FrameData> frames = new JsonFrameParser().loadSampleData();

        int count = new FramesWithPlayerStrategy().calculate(frames, MetricParams.forPlayer(7));

        assertEquals(30, count);
    }
}
```

```powershell
mvn -f java_core/pom.xml "-Dtest=Step5ExerciseTest" test
```

Deve essere eseguito un test, con esito `BUILD SUCCESS`. Il giocatore 7 compare in tutti e 30 i fotogrammi dell'esempio. Alla fine elimina il file. Poi elenca le modifiche che faresti per esporre la strategia tramite il servizio e conta i file da modificare.

**Verifica.**

```powershell
mvn -f java_core/pom.xml "-Dtest=AnalyticsServiceTest,AnalyticsServiceHeatmapTest" test
```

I test esistenti verificano che il servizio continui a funzionare con le strategie già disponibili. La tua strategia resta fuori da questa verifica.

### Tappa 6 — Il pattern Observer

**Obiettivo.** Guarda come un calcolo può pubblicare eventi senza cambiare il tipo restituito.

**Letture.** Consulta la [sezione Observer](../README.md#observer-pattern-ta-78) e [Observing possession](../README.md#observing-possession-ta-83). Poi leggi [`PossessionObserver`](../../java_core/src/main/java/com/taticanalytics/service/event/PossessionObserver.java), [`PossessionChangeEvent`](../../java_core/src/main/java/com/taticanalytics/service/event/PossessionChangeEvent.java), [`PossessionTimelineObserver`](../../java_core/src/main/java/com/taticanalytics/service/event/PossessionTimelineObserver.java) e i punti in cui `PossessionStrategy` chiama gli osservatori. Cerca come [`Main`](../../java_core/src/main/java/com/taticanalytics/Main.java) usa una cronologia del possesso.

**Osserva.**

- Gli eventi vengono consegnati in modo sincrono, sul thread che esegue il calcolo. Un osservatore lento rallenta il calcolo, mentre un osservatore che fallisce lo interrompe.
- Un osservatore passato a una singola chiamata vede solo quella chiamata. Un osservatore iscritto alla strategia condivisa vede ogni calcolo per giocatore. Riutilizzare la stessa cronologia mescola eventi di calcoli diversi.
- L'osservazione è fuori dall'interfaccia `MetricCalculationStrategy`. Una strategia personalizzata di un'altra classe non può quindi pubblicare eventi tramite il servizio. La documentazione indica questo limite del progetto.

**Esercizio.** Scrivi un osservatore che conti i cambi di possesso e passalo a `calculatePossessionTimePerPlayer` per l'esempio. Usa il raggio predefinito `MatchConstants.BALL_CONTROL_RADIUS` (2 m), lo stesso usato da `Main`. Con il tempo di conferma predefinito di 0,3 s, nell'esempio si verificano tre eventi. Il giocatore 1 ottiene il possesso al fotogramma 10, nessun giocatore ha più il possesso al fotogramma 15 e il giocatore 5 lo ottiene al fotogramma 25. Il conteggio include la prima acquisizione e il passaggio all'assenza di possesso. Con un altro raggio il conteggio può cambiare. Salva il test temporaneo come `java_core/src/test/java/com/taticanalytics/Step6ExerciseTest.java`. Scrivi prima il tuo, poi confrontalo con questo.

```java
package com.taticanalytics;

import static org.junit.jupiter.api.Assertions.assertEquals;

import java.io.IOException;
import java.util.List;

import org.junit.jupiter.api.Test;

import com.taticanalytics.io.JsonFrameParser;
import com.taticanalytics.model.FrameData;
import com.taticanalytics.service.AnalyticsService;
import com.taticanalytics.util.MatchConstants;

class Step6ExerciseTest {

    @Test
    void countsThreePossessionEventsInTheSample() throws IOException {
        List<FrameData> frames = new JsonFrameParser().loadSampleData();
        int[] changes = {0};

        new AnalyticsService().calculatePossessionTimePerPlayer(
                frames, MatchConstants.BALL_CONTROL_RADIUS, event -> changes[0]++);

        assertEquals(3, changes[0]);
    }
}
```

```powershell
mvn -f java_core/pom.xml "-Dtest=Step6ExerciseTest" test
mvn -f java_core/pom.xml compile exec:java "-Dexec.mainClass=com.taticanalytics.Main"
```

Deve essere eseguito un test, con esito `BUILD SUCCESS`. Confronta i tre eventi della cronologia nell'output della console con il tuo conteggio. Alla fine elimina il file del test.

**Verifica.**

```powershell
mvn -f java_core/pom.xml "-Dtest=AnalyticsServicePossessionObserverTest,PossessionTimelineObserverTest" test
```

### Tappa 7 — L'API REST, l'iniezione delle dipendenze e la gestione degli errori

**Obiettivo.** Osserva lo stesso motore dietro l'interfaccia HTTP e impara come Spring collega le classi.

**Letture.** Leggi [REST API](../README.md#rest-api), con gli endpoint, gli intervalli dei parametri e la tabella degli errori. Poi leggi [`AnalyticsController`](../../java_core/src/main/java/com/taticanalytics/controller/AnalyticsController.java), [`GlobalExceptionHandler`](../../java_core/src/main/java/com/taticanalytics/exception/GlobalExceptionHandler.java) e [`WebConfig`](../../java_core/src/main/java/com/taticanalytics/config/WebConfig.java). Trovi i pattern in [Dependency injection](../README.md#dependency-injection) e [Centralized error handling](../README.md#centralized-error-handling).

**Osserva.**

- Il controller riceve `AnalyticsService` e `MatchStore` tramite il costruttore. I test possono passare istanze proprie o sostituire i bean con `@MockBean`.
- Una sola classe `@ControllerAdvice` definisce la struttura JSON degli errori (`timestamp`, `status`, `error`, `message`) e le regole di registrazione nei log.
- Se la convalida dei parametri di query (`radius`, `rows`, `cols`, `fieldWidth`, `fieldHeight`) fallisce, la risposta è `400` e il messaggio indica il parametro. Alcuni messaggi di errore dell'API sono in portoghese.
- Una richiesta per un identificativo di giocatore inesistente restituisce `200` con valori pari a zero al posto di `404` ([regola sugli identificativi dei giocatori](../README.md#rest-api)). Il frontend deve gestire questo caso.
- `GET /players` elenca i giocatori, la palla e gli arbitri di una partita. Il frontend conserva solo le voci il cui `type` è `player`.
- CORS consente solo le origini specificate esplicitamente e l'API è priva di autenticazione. Per l'uso locale, falla ascoltare su `127.0.0.1`.

**Esercizio.** Con l'API in esecuzione (terminale A della [Tappa 0](#tappa-0--esegui-il-progetto)), esegui queste richieste nel terminale B e associa ogni risposta alla riga corrispondente della [tabella degli errori](../README.md#rest-api). La tabella contiene dieci condizioni. Le prime quattro richieste ne coprono quattro, tre con `400` e una con `404`. La Tappa 8 e i test coprono le righe relative ai caricamenti. La quinta richiesta non è nella tabella: segue la regola sugli identificativi dei giocatori, descritta nella sezione REST API.

```powershell
curl.exe -i "http://127.0.0.1:18081/api/v1/analytics/possession/teams?radius=50"
curl.exe -i http://127.0.0.1:18081/api/v1/analytics/player/abc/stats
curl.exe -i "http://127.0.0.1:18081/api/v1/analytics/player/7/heatmap?rows=1.5"
curl.exe -i "http://127.0.0.1:18081/api/v1/analytics/players?matchId=unknown"
curl.exe -i http://127.0.0.1:18081/api/v1/analytics/player/9999/stats
```

Le prime tre richieste restituiscono `400`, la quarta `404` e la quinta `200` con valori pari a zero.

**Verifica.**

```powershell
mvn -f java_core/pom.xml "-Dtest=AnalyticsControllerTest,AnalyticsEntityListingTest,WebConfigTest" test
```

### Tappa 8 — Caricamenti, concorrenza e partite congelate

**Obiettivo.** Comprendi come l'API conserva più partite e le rende disponibili in sicurezza a chi le legge in contemporanea.

**Letture.** Leggi la voce [`MatchStore`](../README.md#matchstore-ta-81) nella guida alle classi e il sorgente [`MatchStore.java`](../../java_core/src/main/java/com/taticanalytics/service/MatchStore.java), il metodo di caricamento di `AnalyticsController` e le [note sul congelamento di `FrameData`](../README.md#framedata).

**Osserva.**

- L'archivio conserva l'esempio incluso e i 4 caricamenti più recenti. Un nuovo caricamento valido rimuove il più vecchio. Un caricamento rifiutato lascia intatto l'archivio.
- I fotogrammi vengono congelati prima di essere disponibili in lettura. Le richieste concorrenti condividono così dati di sola lettura e possono accedere ai fotogrammi senza lock.
- I caricamenti avvengono uno alla volta. Durante un caricamento lento, la lettura delle partite già caricate prosegue.
- Chi ha già ottenuto una partita poi rimossa dall'archivio può terminare il calcolo.
- Il congelamento è sicuro perché a ogni caricamento il parser crea oggetti nuovi e nessun altro ne ha un riferimento. Il resto del codice non rischia quindi di ritrovarsi con oggetti diventati di sola lettura.

**Esercizio.** Riavvia l'API nel terminale A (Ctrl+C, poi il comando della [Tappa 0](#tappa-0--esegui-il-progetto)) per ripartire senza i caricamenti delle tappe precedenti. Nel terminale B, carica il file di test e usa il `matchId` restituito. Poi carica lo stesso file altre quattro volte (cinque in tutto) e ripeti la richiesta per il primo `matchId`. Ottieni `404` perché il quinto caricamento ha causato la rimozione del primo. In PowerShell:

```powershell
$api = "http://127.0.0.1:18081/api/v1/analytics"
$upload = curl.exe --fail-with-body -sS -F "file=@java_core/src/test/resources/tracking_upload.json" "$api/matches"
$matchId = ($upload | ConvertFrom-Json).matchId
curl.exe "$api/player/81/stats?matchId=$matchId"
1..4 | ForEach-Object { curl.exe --fail-with-body -sS -F "file=@java_core/src/test/resources/tracking_upload.json" "$api/matches" }
curl.exe -i "$api/player/81/stats?matchId=$matchId"
```

Per macOS e Linux, usa questi comandi:

```bash
api=http://127.0.0.1:18081/api/v1/analytics
match_id=$(curl --fail-with-body -sS -F "file=@java_core/src/test/resources/tracking_upload.json" "$api/matches" | sed -E 's/.*"matchId":"([^"]+)".*/\1/')
curl "$api/player/81/stats?matchId=$match_id"
for i in 1 2 3 4; do curl --fail-with-body -sS -F "file=@java_core/src/test/resources/tracking_upload.json" "$api/matches"; echo; done
curl -i "$api/player/81/stats?matchId=$match_id"
```

La prima richiesta restituisce `totalDistance` pari a `1.5` per il giocatore 81. L'ultima restituisce `404`. Poi ferma l'API nel terminale A con Ctrl+C.

**Verifica.**

```powershell
mvn -f java_core/pom.xml "-Dtest=MatchStoreConcurrencyTest,AnalyticsServiceConcurrencyTest,MatchUploadIntegrationTest" test
```

Per verificare la concorrenza, i test sospendono un'operazione in un punto noto e fanno a meno di affidarsi ai tempi di esecuzione. Leggi come fanno. È la tecnica che rende ripetibili i test di concorrenza.

### Tappa 9 — Test e integrazione continua

**Obiettivo.** Scopri come il progetto verifica il suo comportamento ed esegui tutti i controlli che il progetto prevede.

**Letture.** Consulta la sezione [Tests](../README.md#tests) e il workflow [`.github/workflows/test.yml`](../../.github/workflows/test.yml).

**Osserva.**

- I test unitari costruiscono i fotogrammi nel codice. I test del livello web usano `@WebMvcTest` e `MockMvc`. `MatchUploadIntegrationTest` avvia il server integrato su una porta libera.
- La CI (integrazione continua) esegue automaticamente i controlli sulle pull request, ossia le proposte di modifica, dirette a `main`. Il workflow ha due job indipendenti. Il job del core esegue `mvn -B test` in `java_core`, poi crea i JAR ed esegue le verifiche sul JAR del core. Il job del frontend esegue `mvn -B test` in `frontend`. Nessun job aspetta l'altro. Il workflow non include i test Python, che puoi eseguire come controllo locale aggiuntivo.
- I test del frontend con nome `*IT` aprono finestre JavaFX. Serve una sessione grafica. Come indica il README del frontend, esegui ciascun test in un'invocazione Maven separata.
- I test Python generano video e dati sintetici, quindi puoi eseguirli senza filmati reali.

**Esercizio.** Trova un test per ogni livello (modello, parser, strategia, controller, integrazione) e scrivi una frase su che cosa può rilevare ciascuno che sfuggirebbe agli altri.

**Verifica.** Esegui le suite che funzionano senza aprire una finestra. Parti dalla radice del repository:

```powershell
mvn -f java_core/pom.xml -B test
mvn -f frontend/pom.xml -B test
python -m unittest discover -s cv_pipeline/tests -p "test_exporter.py"
python -m unittest discover -s cv_pipeline/tests -p "test_validate_output.py"
```

I due file Python qui sopra verificano l'esportatore e il validatore e richiedono solo la libreria standard di Python. Il resto della suite Python richiede l'ambiente della [Tappa 11](#tappa-11--la-pipeline-di-visione-artificiale).

### Tappa 10 — Il core come JAR

**Obiettivo.** Scopri come un unico modulo Maven produce sia un'applicazione sia una piccola libreria.

**Letture.** Leggi [Núcleo como biblioteca (TA-86)](../../java_core/README.md#núcleo-como-biblioteca-ta-86) nel README del core Java, in portoghese, il blocco `maven-jar-plugin` di [`java_core/pom.xml`](../../java_core/pom.xml) e i due esempi [`VerifyCoreJar.java`](../../java_core/examples/core-consumer/VerifyCoreJar.java) e [`CoreConsumer.java`](../../java_core/examples/core-consumer/CoreConsumer.java).

**Osserva.**

- `mvn package` produce `java_core-1.0-SNAPSHOT.jar` (l'applicazione Spring Boot) e `java_core-1.0-SNAPSHOT-core.jar` (le sole classi di analisi).
- Un elenco di inclusioni nel POM definisce cosa entra nella libreria. Il compilatore non fa rispettare questo confine, perciò la CI usa un verificatore che ispeziona il JAR e si serve di `jdeps`.
- Il programma che usa la libreria costruisce il proprio elenco di `FrameData`, quindi la convalida del parser in quel caso non viene eseguita.
- Il progetto ha valutato la suddivisione del modulo e per ora l'ha scartata. Il README ne spiega il motivo.

**Esercizio.** Genera i JAR ed esegui il programma indipendente con il solo JAR del core nel classpath. Parti dalla radice del repository:

```powershell
mvn -f java_core/pom.xml clean package
java java_core/examples/core-consumer/VerifyCoreJar.java java_core/target/java_core-1.0-SNAPSHOT-core.jar java_core/target/java_core-1.0-SNAPSHOT.jar
java -cp java_core/target/java_core-1.0-SNAPSHOT-core.jar java_core/examples/core-consumer/CoreConsumer.java
```

**Verifica.** Il programma termina con `Core JAR consumer: OK`. Il compilatore può segnalare che manca una classe di annotazione di Jackson, perché il programma viene compilato senza Jackson. Questi avvisi non fanno fallire l'esecuzione.

### Tappa 11 — La pipeline di visione artificiale

**Obiettivo.** Comprendi come si passa da pixel a metri e come viene scritto il JSON, anche senza eseguire un rilevatore.

**Letture.** Nel [README della pipeline di visione artificiale](../../cv_pipeline/README.md), in portoghese, leggi le sezioni su installazione pulita, calibrazione del campo di gioco, test, esportazione e convalida del JSON. Poi leggi [`calibration.py`](../../cv_pipeline/src/calibration.py), [`exporter.py`](../../cv_pipeline/src/exporter.py) e [`validate_output.py`](../../cv_pipeline/src/validate_output.py).

**Osserva.**

- La calibrazione calcola una trasformazione dai punti in pixel ai punti noti del campo di gioco. Per un giocatore si converte sempre il punto di appoggio, al centro del bordo inferiore del riquadro, al posto del centro del riquadro.
- L'esportatore genera `frame_id` e `timestamp` e rifiuta di scrivere un file che non supera la convalida.
- Il lato Python è più rigoroso del lato Java. Per esempio, una velocità tra due fotogrammi oltre 40 km/h per un giocatore o un arbitro, oppure oltre 100 km/h per la palla, è un errore. Le [questioni aperte](../reference/tracking-json-v1.md#tracking-json-v1-contract) nel README della radice elencano le conseguenze.
- Il [filtro sperimentale per la palla ferma](../../cv_pipeline/README.md#filtro-opcional-de-bola-parada-ta-141) è disattivato per impostazione predefinita. Se attivo, può scartare la palla quasi immobile quando chi deve riprendere il gioco attende a più di 3 m.
- Per convertire le classi delle squadre `0` e `1` negli identificativi di squadra `1` e `2`, devi indicare esplicitamente l'opzione `--team-ids-zero-based`. Il progetto è privo di un classificatore delle squadre. L'opzione si limita a convertire gli identificativi prodotti dal classificatore che fornisci tu.

**Esercizio.** Esegui prima i test dell'esportatore e del validatore, che non richiedono installazione. Parti dalla radice del repository:

```powershell
python -m unittest discover -s cv_pipeline/tests -p "test_exporter.py" -v
python -m unittest discover -s cv_pipeline/tests -p "test_validate_output.py" -v
```

Poi configura l'ambiente completo, che scarica pacchetti di grandi dimensioni, tra cui PyTorch e Ultralytics. Questi comandi partono dalla radice del repository, entrano in `cv_pipeline` e alla fine tornano alla radice. In Windows PowerShell:

```powershell
cd cv_pipeline
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python scripts/check_environment.py
python -m unittest discover -s tests -v
cd ..
```

Se PowerShell blocca lo script di attivazione, esegui questo comando una volta nella sessione corrente, come indicato nel README della pipeline di visione artificiale:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
```

Per macOS e Linux, usa questi comandi:

```bash
cd cv_pipeline
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python scripts/check_environment.py
python -m unittest discover -s tests -v
cd ..
```

Se `python3.12` non è disponibile, installa prima Python 3.12. Riattiva l'ambiente virtuale in ogni nuovo terminale.

**Verifica.** I due file di test rapidi passano. Dopo la configurazione completa, il controllo dell'ambiente stampa `Environment is ready.` e l'intera suite passa.

### Tappa 12 — Il frontend JavaFX e il suo client HTTP

**Obiettivo.** Scopri come un client desktop comunica con l'API senza condividere codice con essa.

**Letture.** Leggi il [README del frontend](../../frontend/README.md), in portoghese, [`SceneManager`](../../frontend/src/main/java/com/taticanalytics/frontend/app/SceneManager.java), [`HomeController`](../../frontend/src/main/java/com/taticanalytics/frontend/controller/HomeController.java) con [`home.fxml`](../../frontend/src/main/resources/fxml/home.fxml), [`AnalyticsApiClient`](../../frontend/src/main/java/com/taticanalytics/frontend/client/AnalyticsApiClient.java), [`AnalyticsApiConfig`](../../frontend/src/main/java/com/taticanalytics/frontend/client/AnalyticsApiConfig.java) e [`ApiTasks`](../../frontend/src/main/java/com/taticanalytics/frontend/concurrent/ApiTasks.java).

**Osserva.**

- `AnalyticsApiClient` riutilizza un solo `java.net.http.HttpClient`, imposta esplicitamente i timeout e lancia `ApiClientException` con una categoria di errore (`HTTP_ERROR`, `TIMEOUT`, `CONNECTION_ERROR` e altre).
- L'ordine di precedenza della configurazione è proprietà della JVM, variabile d'ambiente, `application.properties` e valore predefinito incorporato. Con `mvn javafx:run`, usa le variabili d'ambiente, perché il plugin non inoltra le opzioni `-D` alla JVM dell'applicazione.
- Le chiamate del client sono bloccanti. `ApiTasks` le esegue in un piccolo pool di thread daemon e consegna i risultati sul thread di JavaFX. I controller ignorano i risultati che arrivano quando la schermata o la richiesta non è più quella corrente.
- Ogni schermata è descritta in FXML e ha la propria classe controller. `SceneManager` sostituisce la radice di un'unica `Scene`.
- Il frontend riproduce le strutture delle risposte nel proprio package `model`, così può fare a meno di dipendere dal core.
- In `home.fxml`, il pulsante per riprovare è inizialmente nascosto (`visible="false"`). `HomeController` lo mostra solo se la richiesta dell'elenco dei giocatori fallisce e lo nasconde di nuovo all'avvio di una nuova richiesta.

**Esercizio.** Avvia l'API sulla porta 8080 (quella predefinita del client) nel terminale A, dalla radice del repository:

```powershell
mvn -f java_core/pom.xml spring-boot:run "-Dspring-boot.run.arguments=--server.address=127.0.0.1"
```

Nel terminale B, avvia la finestra dalla cartella `frontend`:

```powershell
cd frontend
mvn clean javafx:run
```

Poi riproduci l'errore seguendo queste istruzioni in ordine:

1. Attendi che si carichi l'elenco dei giocatori. Seleziona un giocatore e fai clic su **Analisar jogador**. Si apre la schermata di analisi.
2. Ferma l'API nel terminale A con Ctrl+C.
3. Fai clic su **Voltar** per tornare alla schermata principale. La schermata avvia una nuova richiesta. La richiesta fallisce e la schermata mostra un messaggio di connessione che inizia con "Não foi possível conectar ao servidor de análises" e il pulsante **Tentar novamente**.
4. Avvia di nuovo l'API nel terminale A. Fai clic su **Tentar novamente**. L'elenco dei giocatori si carica e il pulsante scompare.

Le etichette riportate sopra sono quelle in portoghese mostrate dalla schermata. Per cambiare l'indirizzo dell'API, usa la variabile d'ambiente `TATICANALYTICS_API_BASE_URL`. Quando hai finito, chiudi la finestra e ferma l'API. Torna alla radice del repository con `cd ..`.

**Verifica.** Parti dalla radice del repository:

```powershell
mvn -f frontend/pom.xml -B "-Dtest=AnalyticsApiClientTest,ApiErrorTranslatorTest,FieldTransformTest" test
```

### Tappa 13 — Caricamento con avanzamento e stati dei pannelli

**Obiettivo.** Studia la parte più complessa del codice del client, ossia l'invio di un file in streaming con indicazione dell'avanzamento e possibilità di annullarlo.

**Letture.** Leggi [`MatchUploadController`](../../frontend/src/main/java/com/taticanalytics/frontend/controller/MatchUploadController.java), `uploadMatch` in [`AnalyticsApiClient`](../../frontend/src/main/java/com/taticanalytics/frontend/client/AnalyticsApiClient.java), [`MatchUploadBody`](../../frontend/src/main/java/com/taticanalytics/frontend/client/MatchUploadBody.java), [`TrackingFileValidator`](../../frontend/src/main/java/com/taticanalytics/frontend/client/TrackingFileValidator.java) e [`DataStateView`](../../frontend/src/main/java/com/taticanalytics/frontend/component/DataStateView.java). Il README del frontend descrive il comportamento in "Upload de partida" e "Tela de envio de partida".

```mermaid
sequenceDiagram
    participant U as MatchUploadController
    participant T as ApiTasks (thread in background)
    participant C as AnalyticsApiClient
    participant S as API del core
    U->>T: submit(uploadMatch(file, progress))
    T->>C: uploadMatch
    C->>C: convalida locale del file (estensione, dimensione, sintassi JSON, struttura al livello radice)
    C->>S: POST /matches (multipart, in streaming tramite MatchUploadBody)
    C-->>U: callback di avanzamento (byte consegnati al client)
    S->>S: lettura e convalida dei dati v1
    S-->>C: 201 con matchId
    C-->>T: matchId
    T-->>U: esito positivo sul thread di JavaFX
    U->>U: apertura della dashboard per matchId
```

**Osserva.**

- Prima di ogni richiesta, `TrackingFileValidator` verifica che il file abbia estensione `.json`, sia un file regolare e non superi 640 MiB. Controlla la sintassi JSON e la struttura al livello radice, che deve essere un oggetto con un array `frames`. Il controllo dei fotogrammi e delle entità spetta al server. Il validatore confronta anche la dimensione e la data di modifica del file prima e dopo il controllo.
- Quando il client HTTP apre lo stream, `MatchUploadBody` controlla di nuovo che il file sia rimasto invariato. Verifica anche il numero di byte letti durante l'invio.
- L'avanzamento misura i byte consegnati al client HTTP. Raggiungere il 100% non significa che il server abbia ricevuto o elaborato il file.
- Il client non riprova automaticamente. Dopo un timeout o un annullamento, il server potrebbe comunque registrare la partita. Un nuovo tentativo può creare un duplicato e causare la rimozione di una partita precedente.
- `DataStateView` ha quattro stati (`LOADING`, `CONTENT`, `EMPTY`, `ERROR`) e un'azione per riprovare. I pannelli lo usano per mostrare gli errori in modo uniforme.
- Il controllo della dimensione serve perché `HttpClient` di JDK 17 può lanciare `IOException` prima di leggere una risposta `413` ([REST API](../README.md#rest-api)).

**Esercizio.** Leggi i test del client che usano un server locale a risposte predefinite (`MatchUploadClientTest`, `MatchUploadFailureCasesTest`, `MatchUploadLocalFailureTest`) ed elenca i casi di errore. Poi, in una sessione grafica, esegui il test della finestra di caricamento.

**Verifica.**

```powershell
mvn -f frontend/pom.xml -B "-Dtest=MatchUploadBodyTest,TrackingFileValidatorTest,MatchUploadClientTest,MatchUploadFailureCasesTest,MatchUploadLocalFailureTest" test
mvn -f frontend/pom.xml "-Dtest=MatchUploadViewIT" test
```

Il secondo comando apre una finestra che comunica con un server locale a risposte predefinite. Eseguilo da solo in una sessione grafica.

---

## Parte 3 — Come iniziare a costruire

Questo percorso ti guida nella costruzione di un progetto simile per piccoli passi. A ogni traguardo il progetto compila e si conclude con un test che scrivi tu. Crea un tuo repository vuoto. Per ogni traguardo, scrivi prima la tua versione, poi confrontala con i file indicati nell'ultima colonna. Usa il repository come soluzione di riferimento e leggi i file prima di copiarli.

**Configurazione del progetto.** Prima del traguardo 1 scegli tu come configurare la build. Usa un progetto Maven con `src/main/java` per il codice e `src/test/java` per i test, Java 17, JUnit 5 e una versione del plugin Maven Surefire che esegua i test JUnit 5. [`java_core/pom.xml`](../../java_core/pom.xml) mostra una configurazione funzionante. Conserva la partita di esempio come risorsa di test, in modo da poterla caricare a ogni traguardo. Esegui `mvn test` alla fine di ogni traguardo. Aggiungi ogni volta almeno un test che verifichi il passaggio tra i componenti appena collegati, per esempio dal testo JSON ai fotogrammi o da HTTP al servizio.

### Traguardi

| # | Da costruire | Come verificare | Confronta con |
| --- | --- | --- | --- |
| 1 | Il progetto Maven con la configurazione indicata sopra. Un modello con `Entity`, `Player`, `Ball` e `FrameData`. | Un test che costruisce a mano un fotogramma e poi lo rilegge. | [`FrameDataTest`](../../java_core/src/test/java/com/taticanalytics/model/FrameDataTest.java) |
| 2 | Un parser che converte una stringa JSON di tracciamento in un elenco di fotogrammi, passando per i record DTO. Parti dall'[esempio valido](../reference/tracking-json-v1.md#valid-example) del contratto v1. | Un test che legge l'esempio con il parser e controlla il conteggio delle entità. | [`JsonFrameParser`](../../java_core/src/main/java/com/taticanalytics/io/JsonFrameParser.java), [`JsonFrameParserTest`](../../java_core/src/test/java/com/taticanalytics/io/JsonFrameParserTest.java) |
| 3 | Convalida dei dati in ingresso. Rifiuta il file se manca un campo obbligatorio, scarta le entità che si trovano molto fuori dal campo di gioco e riporta entro i limiti le coordinate che li superano di poco. | Un test per ogni regola in [Validation on load](../README.md#validation-on-load-ta-76). | [`CoordinateSanitizerTest`](../../java_core/src/test/java/com/taticanalytics/validation/CoordinateSanitizerTest.java) |
| 4 | Una prima metrica, la distanza totale di un giocatore, implementata direttamente in una classe di servizio. Applica da subito la regola di continuità. | Un test con una partita di due fotogrammi e una distanza nota, e un secondo test con un salto negli identificativi dei fotogrammi. | [`AnalyticsServiceTest`](../../java_core/src/test/java/com/taticanalytics/service/AnalyticsServiceTest.java) |
| 5 | Strategy. Estrai il calcolo della metrica dietro un'interfaccia, poi aggiungi come strategie la velocità massima, la heatmap e il possesso. Il possesso per giocatore e per squadra dovrebbe usare la stessa classe. | Verifica che i vecchi test passino senza modifiche e che i nuovi chiamino direttamente ciascuna strategia. | [`service.strategy`](../../java_core/src/main/java/com/taticanalytics/service/strategy/) |
| 6 | Observer. Pubblica i cambi di possesso senza modificare il tipo restituito dal calcolo. | Un test con un osservatore che registra gli eventi di una partita con un cambio di possesso noto. | [`AnalyticsServicePossessionObserverTest`](../../java_core/src/test/java/com/taticanalytics/service/AnalyticsServicePossessionObserverTest.java) |
| 7 | Un'API Spring Boot con endpoint `GET` per le metriche, parametri di query convalidati e un solo gestore degli errori. Includi un endpoint di elenco come `GET /players`, che restituisce i giocatori, la palla e gli arbitri di una partita. Il client può quindi tenere solo le voci di tipo `player`. | Test `@WebMvcTest` con `MockMvc`, inclusi un caso `400` e l'endpoint di elenco. | [`AnalyticsControllerTest`](../../java_core/src/test/java/com/taticanalytics/controller/AnalyticsControllerTest.java), [`AnalyticsEntityListingTest`](../../java_core/src/test/java/com/taticanalytics/controller/AnalyticsEntityListingTest.java) |
| 8 | Caricamento tramite un endpoint multipart, con un archivio in memoria a capacità fissa, fotogrammi congelati e un parametro `matchId`. | Un test di integrazione su una porta libera e un test di concorrenza che sospende un lettore in un punto noto. | [`MatchUploadIntegrationTest`](../../java_core/src/test/java/com/taticanalytics/controller/MatchUploadIntegrationTest.java), [`MatchStoreConcurrencyTest`](../../java_core/src/test/java/com/taticanalytics/service/MatchStoreConcurrencyTest.java) |
| 9 | CI. Un workflow che esegue i test sulle pull request. Puoi aggiungerlo dopo il traguardo 1 ed estenderlo man mano che aggiungi nuovi moduli. Il progetto usa job indipendenti per il core e il frontend. | Una pull request il cui controllo fallisce quando un test fallisce. | [`test.yml`](../../.github/workflows/test.yml) |
| 10 | Una finestra JavaFX minimale con un client HTTP. All'avvio, chiama l'endpoint di elenco del traguardo 7 fuori dal thread dell'interfaccia e mostra le voci di tipo `player`. | Un test del client contro un server locale a risposte predefinite che restituisce un elenco con un giocatore, la palla e un arbitro, più una prova manuale con la tua API. | [`AnalyticsApiClientTest`](../../frontend/src/test/java/com/taticanalytics/frontend/client/AnalyticsApiClientTest.java), [`HomeController`](../../frontend/src/main/java/com/taticanalytics/frontend/controller/HomeController.java) |
| 11 | Un pannello delle statistiche e uno della heatmap, che chiamano i rispettivi endpoint, con il disegno del campo di gioco e una trasformazione da metri a pixel. | Un test unitario della trasformazione che controlla gli angoli del campo di gioco e test del client contro un server locale a risposte predefinite che verificano il percorso e i parametri di query delle chiamate di ciascun pannello. | [`FieldTransformTest`](../../frontend/src/test/java/com/taticanalytics/frontend/component/FieldTransformTest.java) |
| 12 | Caricamento dalla finestra, con controlli locali, avanzamento e possibilità di annullamento. | Test per ogni errore locale (tipo o dimensione del file, JSON non valido, file modificato), per una risposta HTTP di errore e per un caricamento annullato. | [`TrackingFileValidatorTest`](../../frontend/src/test/java/com/taticanalytics/frontend/client/TrackingFileValidatorTest.java), [`MatchUploadBodyTest`](../../frontend/src/test/java/com/taticanalytics/frontend/client/MatchUploadBodyTest.java), [`MatchUploadClientTest`](../../frontend/src/test/java/com/taticanalytics/frontend/client/MatchUploadClientTest.java) |
| 13 | Gli stati dei pannelli riuniti in un solo componente riutilizzabile, ossia caricamento, contenuto, assenza di dati ed errore con possibilità di riprovare. | Un test della finestra che attiva ogni stato. | [`DataStateViewIT`](../../frontend/src/test/java/com/taticanalytics/frontend/component/DataStateViewIT.java) |
| 14 (facoltativo) | Un produttore Python. Definisci la calibrazione, esporta il JSON, convalidalo con uno script e passalo al tuo core. | Test unitari con dati sintetici e un'esecuzione del validatore sul file esportato. | [`exporter.py`](../../cv_pipeline/src/exporter.py), [`validate_output.py`](../../cv_pipeline/src/validate_output.py) |
| 15 (facoltativo) | Un secondo JAR contenente le classi di analisi e un controllo in CI su quali classi include. | Un programma che usa la libreria e funziona con quel solo JAR nel classpath. | [`CoreConsumer.java`](../../java_core/examples/core-consumer/CoreConsumer.java) |

Costruisci l'API solo dopo aver scritto i test delle metriche e il frontend solo quando l'API funziona. Così puoi verificare ogni livello rispetto a quello sottostante. Scrivi il contratto (traguardo 2) prima di implementare la parte di visione artificiale e usa JSON scritti a mano finché non hai un produttore. In questo modo puoi sviluppare le parti Java e Python in modo indipendente.

### Decisioni da riprendere

Per ogni decisione trovi la sezione della documentazione che ne descrive le ragioni e i costi.

- **Scrivi prima il contratto dei dati.** L'accordo sul JSON v1 ha permesso alle parti Python e Java di procedere indipendentemente. Vedi il [contratto](../README.md#tracking-json-v1-contract).
- **Leggi il JSON nei DTO, poi convertili nel modello.** Evita che un valore JSON mancante diventi zero. Vedi [DTO](../README.md#data-transfer-object-dto).
- **Scarta la singola entità con misure errate.** Una lettura errata non dovrebbe compromettere una partita. La mancanza di un campo obbligatorio viola il contratto e causa il rifiuto del file. Vedi [perché scartare l'entità](../README.md#validation-on-load-ta-76).
- **Usa una facade per più strategie.** Aggiungere una metrica significa aggiungere una classe. Vedi [Strategy](../README.md#design-pattern-strategy-ta-77).
- **Attribuisci il tempo di possesso a chi aveva la palla prima.** Eviti così di assegnare quel tempo a un giocatore che ha ottenuto la palla solo dopo. Vedi [Temporal state](../README.md#temporal-state-avoiding-retroactive-attribution).
- **Pubblica dati immutabili per chi legge in contemporanea.** Prima costruisci i dati, poi congelali e condividili. Vedi [`FrameData`](../README.md#framedata).
- **Raccogli le costanti in un'unica classe.** Le dimensioni del campo di gioco, il raggio di possesso e le tolleranze sono in `MatchConstants`.
- **Mantieni il client indipendente dal codice del server.** Il frontend comunica tramite HTTP e usa tipi propri per le risposte, così l'implementazione del server può cambiare.
- **Metti la decisione per iscritto.** Il README del core Java e la sezione sull'architettura spiegano perché il modulo è rimasto unico e quando rivedere la scelta.

### Errori comuni

| Errore | Che cosa è successo | Letture |
| --- | --- | --- |
| Coordinate in pixel al posto dei metri | Una prima versione dell'esempio usava coordinate in pixel. La heatmap risultava vuota e le distanze erano errate, senza alcuna segnalazione di errore. | [Coordinate units](../README.md#coordinate-units-ta-43) |
| Entità assenti | Un giocatore coperto da un ostacolo o uscito dall'inquadratura è assente dal fotogramma. Non ripetere né interpolare le posizioni e non interpretare un'interruzione come uno spostamento nullo. | [Contratto](../README.md#tracking-json-v1-contract), [continuità](../README.md#frame-continuity-rule) |
| Fotogrammi non consecutivi | I totali si accumulano solo tra fotogrammi con identificativi consecutivi in cui il gioco è in corso. Un salto riduce i totali. | [Regola di continuità](../README.md#frame-continuity-rule) |
| Identificativi | Quello della palla è 0, quelli dei giocatori partono da 1 e quelli degli arbitri da 1000. Se l'identificativo di un giocatore arriva a 1000, può entrare in conflitto con quello di un arbitro e l'esportatore interrompe l'esecuzione. Il riutilizzo di un identificativo dopo un'interruzione fa confluire due traiettorie nelle metriche di un solo giocatore. | [Questioni aperte](../reference/tracking-json-v1.md#open-gaps-in-the-v1-agreement-ta-50) |
| Assenza di reidentificazione | Il contratto non definisce una regola per riunire le traiettorie. Se un produttore che traccia gli oggetti ne perde uno, al suo ritorno gli assegna un nuovo identificativo e le metriche delle due traiettorie restano separate. In questo repository il tracciamento tra fotogrammi è ancora da implementare. | [Contratto](../README.md#tracking-json-v1-contract) |
| Numerazione errata delle squadre | Un classificatore può produrre 0 e 1, mentre il contratto richiede 1 e 2. La conversione è esplicita (`--team-ids-zero-based`). | [Accordo sul formato](../reference/tracking-json-v1.md#format-agreement-ta-50) |
| Limiti di velocità solo in Python | Il validatore Python rifiuta velocità superiori a 40 km/h per giocatori e arbitri e a 100 km/h per la palla (valore predefinito), quindi un tiro molto forte blocca un'esportazione diretta. | [Questioni aperte](../reference/tracking-json-v1.md#open-gaps-in-the-v1-agreement-ta-50) |
| Bordi della heatmap | Una posizione esattamente sul bordo più lontano veniva scartata e un piccolo valore negativo finiva nella colonna 0, perché la conversione a `int` tronca verso zero. | [`HeatmapGrid`](../README.md#heatmapgrid) |
| Valori predefiniti dei tipi primitivi | Se manca un numero e la lettura usa un tipo primitivo, il valore diventa zero senza segnalazioni. Usa tipi wrapper per i dati in ingresso. | [DTO](../README.md#data-transfer-object-dto) |
| Stato mutabile condiviso | Un osservatore iscritto a una strategia condivisa riceve gli eventi di tutti i calcoli, che finiscono mescolati nella cronologia. Passa un nuovo osservatore a una singola chiamata. | [Observing possession](../README.md#observing-possession-ta-83) |
| Verso dell'asse | Nei dati di tracciamento, `y` cresce verso il basso. L'asse cartesiano `y` cresce verso l'alto. Se li confondi, il disegno risulta ribaltato in verticale. | `FieldTransform` nel [README del frontend](../../frontend/README.md) (sezione "Componente do campo") |
| File troppo grandi da caricare | Il server può chiudere la connessione dopo aver scritto `413` e `HttpClient` di JDK 17 può lanciare `IOException` prima di leggere la risposta. Controlla la dimensione in locale. | [REST API](../README.md#rest-api) |
| Blocco del thread dell'interfaccia | Le chiamate del client sono bloccanti. Eseguile con attività in background e ignora i risultati che non sono più pertinenti. | [`ApiTasks`](../../frontend/src/main/java/com/taticanalytics/frontend/concurrent/ApiTasks.java) |
| Nuovo tentativo di caricamento | Un timeout non garantisce che il server abbia ignorato il file, quindi un nuovo tentativo automatico potrebbe registrarlo due volte. | README del frontend, "Upload de partida" |
| BOM nel JSON | Il validatore rifiuta UTF-8 con BOM. In Windows PowerShell 5.1, `Set-Content -Encoding utf8` aggiunge il BOM. | [Come convalidare l'esempio](../reference/tracking-json-v1.md#how-to-validate-the-example) |

---

## Glossario

Il glossario è anche il riferimento terminologico per le traduzioni. La terza colonna indica come trattare ogni termine. **Mantieni** indica un identificatore, un nome di file, un valore, il nome di un prodotto o un testo mostrato dal software. La traduzione lo conserva così com'è. **Traduci** indica che la traduzione usa ovunque lo stesso equivalente. **Mantieni e spiega** indica che il termine inglese è di uso comune nel settore. La traduzione lo conserva e lo spiega una volta, alla prima occorrenza. Codice, comandi, nomi dei file, chiavi JSON, formule, messaggi dei test e testi in portoghese dell'interfaccia restano invariati.

| Termine | Significato in questa guida | Traduzione |
| --- | --- | --- |
| Dati di tracciamento | Le posizioni della palla, dei giocatori e degli arbitri, fotogramma per fotogramma. | Traduci |
| Fotogramma | Lo stato del campo di gioco in un istante, con un `frame_id`, un `timestamp` e le entità visibili. | Traduci |
| Entità | Qualsiasi elemento con un identificativo e una posizione, come un `Player`, un `Referee` o una `Ball`. | Traduci nel testo. Mantieni il nome di classe `Entity`. |
| Identificativo | Il numero che identifica un'entità o un fotogramma. Si scrive `id` solo nel codice e nel JSON. | Traduci |
| Campo di gioco | La superficie su cui si gioca a calcio. La guida usa sempre "campo di gioco" per l'inglese "pitch" e riserva "field" agli identificatori del campo di gioco, come `FieldCanvas`. | Traduci |
| Coordinate del campo di gioco | `x` lungo la lunghezza (da 0 a 105 m) e `y` lungo la larghezza (da 0 a 68 m), con l'origine in alto a sinistra. | Traduci |
| Calibrazione | Una trasformazione dai pixel del video ai metri del campo di gioco, ricavata da punti di riferimento noti. | Traduci |
| Omografia | La matrice 3 per 3 che mette in corrispondenza i punti di due viste di un piano, per esempio un'immagine e il campo di gioco. | Traduci |
| Punto di appoggio | Il centro del bordo inferiore del riquadro di rilevamento, usato come posizione del giocatore. | Traduci |
| Rilevamento | L'individuazione di oggetti in un singolo fotogramma video. | Traduci |
| Traiettoria | La sequenza delle posizioni di un oggetto nei fotogrammi. | Traduci |
| Reidentificazione | Il riconoscimento di un oggetto già visto in una nuova traiettoria. | Traduci |
| Osservazione | Un record preparato per l'esportatore, riferito a un oggetto in un fotogramma e con coordinate in metri. | Traduci |
| Produttore | Un programma che scrive il JSON di tracciamento, come la pipeline di visione artificiale. | Traduci |
| Possesso | Il possesso viene assegnato al giocatore più vicino alla palla entro un dato raggio. Il tempo viene attribuito al giocatore che aveva la palla prima. | Traduci |
| Heatmap | Una griglia con il tempo totale trascorso in ogni cella del campo di gioco. | Mantieni e spiega |
| Regola di continuità | Le metriche si accumulano solo tra fotogrammi consecutivi in cui il gioco è in corso. | Traduci |
| Metrica | Un valore calcolato a partire dai fotogrammi, come distanza, velocità, possesso o heatmap. | Traduci |
| `IN_PLAY`, `OUT_OF_PLAY`, `HALF_TIME` | Valori di `GameStatus` per un fotogramma. | Mantieni |
| Strategy | Un pattern che riunisce algoritmi intercambiabili dietro un'unica interfaccia. | Mantieni e spiega |
| Observer | Un pattern in cui un soggetto notifica gli eventi agli iscritti. | Mantieni e spiega |
| DTO | Un semplice oggetto che rispecchia la struttura dei dati in ingresso prima della conversione in un oggetto di dominio. | Mantieni e spiega |
| Facade | Un'unica classe (`AnalyticsService`) che offre metodi semplici dietro cui nasconde le classi con cui collabora. | Mantieni e spiega |
| Congelamento | Rendere un fotogramma e le sue entità di sola lettura prima di condividerli tra thread. | Traduci nel testo. Mantieni `freeze()`. |
| Caricamento | L'invio di un file di tracciamento all'API. | Traduci |
| Rimozione | L'eliminazione dall'archivio della partita caricata meno di recente quando lo spazio è esaurito. | Traduci |
| `matchId` | L'UUID che l'API restituisce per una partita caricata. | Mantieni |
| Multipart | Il formato del corpo HTTP usato per caricare un file. | Mantieni e spiega |
| FXML | Un formato XML per descrivere le schermate JavaFX. | Mantieni |
| Schermata e pannello | Una schermata occupa l'intera vista della finestra. Un pannello è una parte della schermata. | Traduci |
| Verifica | Il comando alla fine di una tappa che ti permette di verificare se l'hai capita. | Traduci |
| Traguardo | Una fase del percorso di costruzione della Parte 3. | Traduci |
| Test temporaneo | Un file di test che crei per un esercizio e poi elimini. | Traduci |
| Server a risposte predefinite | Un piccolo server locale che restituisce risposte fisse, usato nei test del client. | Traduci |
| JavaFX Application Thread | L'unico thread che può modificare l'interfaccia visibile. | Mantieni |
| Bean | Un oggetto creato e collegato da Spring. | Mantieni e spiega |
| CORS | La regola del browser che limita quali pagine possono chiamare un'API da un'altra origine. | Mantieni e spiega |
| CI | L'integrazione continua, con esecuzione automatica dei test a ogni pull request. | Mantieni e spiega |

## Riferimenti ufficiali

L'elenco contiene solo fonti ufficiali. Per i progetti con molte versioni, il link rimanda alla pagina principale del progetto.

**Java e build**

- [Documentazione di Java SE 17](https://docs.oracle.com/en/java/javase/17/) e [dev.java](https://dev.java/)
- [Apache Maven](https://maven.apache.org/guides/)
- [Guida di JUnit 5.10.2](https://docs.junit.org/5.10.2/user-guide/), la versione usata dal frontend
- [Jackson](https://github.com/FasterXML/jackson)

**Spring e web**

- [Spring Boot](https://spring.io/projects/spring-boot)
- [Semantica di HTTP (RFC 9110)](https://www.rfc-editor.org/rfc/rfc9110.html)
- [JSON (RFC 8259)](https://www.rfc-editor.org/rfc/rfc8259)

**JavaFX**

- [OpenJFX](https://openjfx.io/)
- [Scene Builder](https://gluonhq.com/products/scene-builder/)

**Python e visione artificiale**

- [Documentazione di Python](https://docs.python.org/3/), incluso il [modulo `unittest`](https://docs.python.org/3/library/unittest.html)
- [Documentazione di OpenCV](https://docs.opencv.org/)
- [Documentazione di Ultralytics](https://docs.ultralytics.com/)

**Strumenti**

- [Documentazione di Git](https://git-scm.com/doc)
- [Documentazione di GitHub Actions](https://docs.github.com/en/actions)
- [Mermaid](https://mermaid.js.org/)

**Calcio**

- [Regole del gioco IFAB, il campo di gioco](https://www.theifab.com/laws/latest/the-field-of-play/), riferimento usato dal frontend per disegnare il campo di gioco.

## Cosa manca ancora nel progetto

La guida non promette funzionalità ulteriori rispetto a questo elenco. Per gli aggiornamenti, consulta le sezioni [Current Limitations](../README.md#current-limitations) e [Roadmap](../README.md#roadmap).

- **Dal video al JSON il flusso è parziale.** La pipeline di visione artificiale ancora non traccia le entità tra fotogrammi e non classifica le squadre. Il rilevamento funziona su un singolo fotogramma e l'esportatore riceve le osservazioni che prepari tu. Il rilevamento su filmati reali presenta limiti noti, come giocatori non rilevati e rilevamenti fuori dal campo di gioco.
- **La telecamera in movimento è ancora da gestire.** La calibrazione si ricava da un fotogramma chiave. È previsto il supporto per seguire il movimento della telecamera.
- **L'API è priva di autenticazione e persistenza.** Le partite caricate restano in memoria (4 per istanza) e spariscono al riavvio. Esegui l'API su `127.0.0.1`.
- **Il download tramite API è assente.** L'esportazione in CSV è disponibile solo nell'applicazione da console.
- **L'intervallo non si può caricare.** Lo schema v1 non può rappresentare `HALF_TIME`. L'inferenza del gioco fermo è approssimativa e disattivata per impostazione predefinita.
- **La libreria è disponibile solo in locale.** Il JAR del core è una `1.0-SNAPSHOT`, senza garanzie di compatibilità né un repository remoto.
- **Il frontend è parziale.** I pannelli del possesso e la classifica delle distanze esistono come componenti ma sono ancora inaccessibili dalla navigazione. Le schermate mostrano testi in portoghese e i test delle finestre richiedono una sessione grafica.
- **Il contratto v1 ha questioni aperte.** Alcuni esempi sono il limite di velocità della palla, le collisioni tra identificativi, i giocatori di squadra sconosciuta e il riutilizzo di un identificativo dopo un'interruzione.
- **Tracciamento e reidentificazione sono ancora da implementare.** Gli oggetti non vengono seguiti tra fotogrammi. Se un produttore fornisce le traiettorie e perde un oggetto, al suo ritorno gli assegna un nuovo identificativo.
- **Il rilevamento degli eventi della partita è assente.** Il progetto non rileva passaggi, tiri o altri eventi nei video. L'Observer segnala i cambi di possesso che il core calcola a partire dalle posizioni. L'inferenza del gioco fermo è facoltativa e approssimativa.
- **Le traduzioni seguono il testo inglese.** Le versioni in portoghese brasiliano, spagnolo, italiano, tedesco, francese e arabo sono traduzioni della versione inglese. In caso di differenze, fa fede il testo inglese.
