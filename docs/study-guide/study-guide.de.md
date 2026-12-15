# TaticAnalytics-Lernleitfaden

**Sprache:** [English](study-guide.en.md) · [Português (Brasil)](study-guide.pt-BR.md) · [Español](study-guide.es.md) · [Italiano](study-guide.it.md) · Deutsch · [Français](study-guide.fr.md) · [العربية](study-guide.ar.md) · [Alle Sprachen](README.md)

[Dokumentationsindex](../README.md) · [Projekt-README](../../README.md)

TaticAnalytics verwandelt Tracking-Daten aus dem Fußball in die zurückgelegte Distanz und die Höchstgeschwindigkeit der Spieler, in den Ballbesitz und in Heatmaps, also Karten, die zeigen, wie viel Zeit in jeder Zelle des Spielfelds verbracht wurde. Dieser Leitfaden nutzt das Projekt als Referenz zum Lernen. Er zeigt dir, wo du den Lernstoff findest, wie du lernst und wie du ein ähnliches Projekt selbst aufbaust.

## Inhaltsverzeichnis

- [Für wen dieser Leitfaden gedacht ist](#für-wen-dieser-leitfaden-gedacht-ist)
- [Teil 1: Wo du den Lernstoff im Repository findest](#teil-1-wo-du-den-lernstoff-im-repository-findest)
  - [Die drei Bestandteile](#die-drei-bestandteile)
  - [Wie die Daten fließen](#wie-die-daten-fließen)
  - [Karte des Java-Cores](#karte-des-java-cores)
  - [Karte des Frontends](#karte-des-frontends)
  - [Karte der CV-Pipeline](#karte-der-cv-pipeline)
  - [Wo jedes Thema in docs/README.md steht](#wo-jedes-thema-in-docsreadmemd-steht)
- [Teil 2: Wie du lernst](#teil-2-wie-du-lernst)
  - [Schritt 0: Ausführen](#schritt-0-ausführen)
  - [Schritt 1: Der Vertrag des Tracking-JSON v1](#schritt-1-der-vertrag-des-tracking-json-v1)
  - [Schritt 2: Das Domänenmodell und Unveränderlichkeit](#schritt-2-das-domänenmodell-und-unveränderlichkeit)
  - [Schritt 3: Eingaben laden und validieren](#schritt-3-eingaben-laden-und-validieren)
  - [Schritt 4: Eine erste Metrik und die Kontinuitätsregel](#schritt-4-eine-erste-metrik-und-die-kontinuitätsregel)
  - [Schritt 5: Das Strategy-Muster](#schritt-5-das-strategy-muster)
  - [Schritt 6: Das Observer-Muster](#schritt-6-das-observer-muster)
  - [Schritt 7: Die REST-API, Dependency Injection und Fehlerbehandlung](#schritt-7-die-rest-api-dependency-injection-und-fehlerbehandlung)
  - [Schritt 8: Uploads, Nebenläufigkeit und eingefrorene Partien](#schritt-8-uploads-nebenläufigkeit-und-eingefrorene-partien)
  - [Schritt 9: Tests und Continuous Integration](#schritt-9-tests-und-continuous-integration)
  - [Schritt 10: Der Core als JAR](#schritt-10-der-core-als-jar)
  - [Schritt 11: Die CV-Pipeline](#schritt-11-die-cv-pipeline)
  - [Schritt 12: Das JavaFX-Frontend und sein HTTP-Client](#schritt-12-das-javafx-frontend-und-sein-http-client)
  - [Schritt 13: Upload mit Fortschritt und Panel-Zustände](#schritt-13-upload-mit-fortschritt-und-panel-zustände)
- [Teil 3: Wie du dein eigenes Projekt beginnst](#teil-3-wie-du-dein-eigenes-projekt-beginnst)
  - [Meilensteine](#meilensteine)
  - [Entscheidungen, die du übernehmen solltest](#entscheidungen-die-du-übernehmen-solltest)
  - [Häufige Stolperfallen](#häufige-stolperfallen)
- [Glossar](#glossar)
- [Offizielle Referenzen](#offizielle-referenzen)
- [Was das Projekt noch nicht leistet](#was-das-projekt-noch-nicht-leistet)

## Für wen dieser Leitfaden gedacht ist

Du willst lernen, indem du den Quellcode eines kleinen, realen Projekts mit mehreren Programmiersprachen liest und das Projekt ausführst, und danach deine eigene Version bauen.

**Du solltest Folgendes kennen:**

- Grundlagen von Java: Klassen, Interfaces, Generics, Collections und Records. Java 17 ist die Basisversion des Projekts.
- Grundlagen von Python: Funktionen, Module und das Ausführen eines Skripts.
- Git: klonen, Branch anlegen und committen.
- Was HTTP und JSON sind: eine Anfrage, ein Statuscode und ein JSON-Objekt.

**Du musst Folgendes nicht kennen:**

- Fußballanalyse oder Computer Vision. Der Java-Core und das Frontend arbeiten mit Zahlen in Metern, und der Leitfaden erklärt jeden Begriff, sobald er vorkommt.
- Vorkenntnisse in Spring oder JavaFX. Der Leitfaden verweist auf die relevanten Zeilen und auf die offizielle Dokumentation.
- Machine Learning. Die CV-Pipeline wird als Erzeuger von JSON behandelt, und den Rest kannst du lernen, ohne sie auszuführen.

**Werkzeuge:** JDK 17, Maven 3.9, Git und Python 3.12. Python wird in [Schritt 1](#schritt-1-der-vertrag-des-tracking-json-v1), [Schritt 4](#schritt-4-eine-erste-metrik-und-die-kontinuitätsregel), [Schritt 9](#schritt-9-tests-und-continuous-integration) und [Schritt 11](#schritt-11-die-cv-pipeline) verwendet, installiere es also vor dem Start. Schritte, die JavaFX-Fenster öffnen, brauchen eine grafische Sitzung.

**So nutzt du ihn.** Gehe [Teil 1](#teil-1-wo-du-den-lernstoff-im-repository-findest) einmal durch und folge dann den Schritten von [Teil 2](#teil-2-wie-du-lernst) der Reihe nach. Jeder Schritt hat dieselbe Form: ein Ziel, was du liest, was du beobachtest, eine Übung und einen Kontrollpunkt, also einen Befehl, den du ausführst. Teil 3 ist für den Moment, in dem du bauen willst.

**Konventionen für Befehle:**

- Führe jeden Befehl im Stammverzeichnis des Repositorys aus, außer der Text vor dem Block nennt ein anderes Verzeichnis. Maven-Befehle verwenden `-f` mit dem Pfad einer `pom.xml`-Datei, du musst also nicht das Verzeichnis wechseln.
- Die Beispiele verwenden die PowerShell-Syntax und geben den Befehl für macOS und Linux an, wo er sich unterscheidet.
- Setze Maven-Argumente mit `-D` in Anführungszeichen, wie es die Projektdokumentation tut, damit PowerShell sie unverändert weitergibt.
- Der Python-Befehl lautet in den Beispielen `python`. Unter Windows startet `py -3.12` Python 3.12, wenn `python` nicht verfügbar ist. Unter macOS und Linux verwendest du `python3`.
- Manche Schritte nutzen zwei Terminals. Terminal A führt die API aus und bleibt geöffnet. Terminal B führt die übrigen Befehle aus. Beende die API mit Strg+C, wenn ein Schritt es verlangt.

Der Leitfaden beschreibt das Repository, wie es ist. Er verweist auf die Projektdokumentation, statt sie zu kopieren. Halte also [`docs/README.md`](../README.md) beim Lesen geöffnet.

---

## Teil 1: Wo du den Lernstoff im Repository findest

### Die drei Bestandteile

| Bestandteil | Sprache | Ordner | Was er tut |
| --- | --- | --- | --- |
| CV-Pipeline (Computer Vision) | Python 3.12 | [`cv_pipeline/`](../../cv_pipeline/) | Untersucht ein Video, kalibriert das Spielfeld (Pixel zu Metern), erkennt Objekte in einem einzelnen Frame (einem Einzelbild des Videos), exportiert und validiert Tracking-JSON. |
| Java-Core | Java 17, Spring Boot | [`java_core/`](../../java_core/) | Liest Tracking-JSON, berechnet die Metriken und stellt sie über eine REST-API bereit. Er hat außerdem einen Konsolen-Einstiegspunkt. |
| Frontend | Java 17, JavaFX 21 | [`frontend/`](../../frontend/) | Desktop-Client der REST-API: Spielerliste, Statistiken, Heatmap und Upload einer Partie. |

Jeder Bestandteil ist ein eigenes Projekt mit eigenem Build. Sie teilen nur den JSON-Vertrag und die HTTP-API. Der Grund steht in der [Architekturentscheidung zum Frontend](../README.md#frontend-architecture-decision-ta-87).

### Wie die Daten fließen

```mermaid
flowchart LR
    V[Video] --> CV["cv_pipeline (Python): Kalibrierung und Erkennung in einem Frame"]
    CV -. "manuell vorbereitete Beobachtungen, in Metern" .-> OBS["Beobachtungen"]
    OBS --> EXP["exporter.py und validate_output.py"]
    EXP --> J["Tracking-JSON v1"]
    J --> P["JsonFrameParser"]
    subgraph core ["java_core"]
        P --> F["Liste von FrameData"]
        F --> A["AnalyticsService + Strategien"]
        A --> C["AnalyticsController (REST)"]
    end
    C -->|HTTP und JSON| UI["frontend (JavaFX)"]
    UI -->|"Upload (multipart)"| C
```

Der Weg vom Video zum JSON ist heute nur teilweise automatisiert, und der gepunktete Pfeil im Diagramm markiert den manuellen Schritt. Die CV-Pipeline kann das Spielfeld kalibrieren und Objekte in einem einzelnen Frame erkennen. Sie kann JSON exportieren und validieren, aber aus Beobachtungen, die du selbst vorbereitest. Das Tracking über mehrere Frames und die Teamklassifikation sind noch nicht implementiert (siehe [die Grenzen](#was-das-projekt-noch-nicht-leistet)). Das Repository enthält eine [Beispieldatei](../../java_core/src/main/resources/tracking_sample.json), damit du alles, was danach kommt, ganz ohne Video lernen kannst. Den detaillierten Ablauf findest du in den Abschnitten [Data Flow](../README.md#data-flow) und [Architecture](../README.md#architecture).

### Karte des Java-Cores

Die Pakete liegen unter [`java_core/src/main/java/com/taticanalytics/`](../../java_core/src/main/java/com/taticanalytics/). Die Rollen der Pakete stehen im [Class Guide](../README.md#class-guide).

| Paket | Beginne mit | Warum |
| --- | --- | --- |
| `model` | [`Entity`](../../java_core/src/main/java/com/taticanalytics/model/Entity.java), [`Player`](../../java_core/src/main/java/com/taticanalytics/model/Player.java), [`Ball`](../../java_core/src/main/java/com/taticanalytics/model/Ball.java), [`Referee`](../../java_core/src/main/java/com/taticanalytics/model/Referee.java), [`FrameData`](../../java_core/src/main/java/com/taticanalytics/model/FrameData.java), [`GameStatus`](../../java_core/src/main/java/com/taticanalytics/model/GameStatus.java) | Das Vokabular des gesamten Projekts. Dazu die Ausgaben [`PlayerStats`](../../java_core/src/main/java/com/taticanalytics/model/PlayerStats.java), [`HeatmapGrid`](../../java_core/src/main/java/com/taticanalytics/model/HeatmapGrid.java) und [`TrackedEntitySummary`](../../java_core/src/main/java/com/taticanalytics/model/TrackedEntitySummary.java). |
| `io` und `io.dto` | [`JsonFrameParser`](../../java_core/src/main/java/com/taticanalytics/io/JsonFrameParser.java), [`TrackingFileDTO`](../../java_core/src/main/java/com/taticanalytics/io/dto/TrackingFileDTO.java), [`FrameDataDTO`](../../java_core/src/main/java/com/taticanalytics/io/dto/FrameDataDTO.java), [`EntityDTO`](../../java_core/src/main/java/com/taticanalytics/io/dto/EntityDTO.java), [`InvalidTrackingDataException`](../../java_core/src/main/java/com/taticanalytics/io/InvalidTrackingDataException.java) | Der einzige Parser für Tracking-JSON (die DTOs sind einfache Objekte, die die Form der Eingabedaten spiegeln), verwendet von der Konsole und der API. Dazu [`GameStatusClassifier`](../../java_core/src/main/java/com/taticanalytics/io/GameStatusClassifier.java) und [`ExportService`](../../java_core/src/main/java/com/taticanalytics/io/ExportService.java). |
| `validation` | [`CoordinateValidator`](../../java_core/src/main/java/com/taticanalytics/validation/CoordinateValidator.java), [`CoordinateSanitizer`](../../java_core/src/main/java/com/taticanalytics/validation/CoordinateSanitizer.java), [`FrameIntegrityChecker`](../../java_core/src/main/java/com/taticanalytics/validation/FrameIntegrityChecker.java), [`CoordinateStatus`](../../java_core/src/main/java/com/taticanalytics/validation/CoordinateStatus.java) | Was der Core mit fehlerhaften Eingaben macht: behalten, begrenzen oder verwerfen. |
| `service` | [`AnalyticsService`](../../java_core/src/main/java/com/taticanalytics/service/AnalyticsService.java), [`MatchStore`](../../java_core/src/main/java/com/taticanalytics/service/MatchStore.java) | Die Facade (eine Klasse, die mehrere zusammenarbeitende Komponenten hinter einfachen Methoden verbirgt), die die Konsole und die API aufrufen, und der In-Memory-Speicher der Partien. |
| `service.strategy` | [`MetricCalculationStrategy`](../../java_core/src/main/java/com/taticanalytics/service/strategy/MetricCalculationStrategy.java), [`MetricParams`](../../java_core/src/main/java/com/taticanalytics/service/strategy/MetricParams.java), [`DistanceSpeedStrategy`](../../java_core/src/main/java/com/taticanalytics/service/strategy/DistanceSpeedStrategy.java), [`PossessionStrategy`](../../java_core/src/main/java/com/taticanalytics/service/strategy/PossessionStrategy.java), [`HeatmapStrategy`](../../java_core/src/main/java/com/taticanalytics/service/strategy/HeatmapStrategy.java) | Die Algorithmen der Metriken (Strategy-Muster: austauschbare Algorithmen hinter einem Interface). |
| `service.event` | [`PossessionObserver`](../../java_core/src/main/java/com/taticanalytics/service/event/PossessionObserver.java), [`PossessionChangeEvent`](../../java_core/src/main/java/com/taticanalytics/service/event/PossessionChangeEvent.java), [`PossessionTimelineObserver`](../../java_core/src/main/java/com/taticanalytics/service/event/PossessionTimelineObserver.java) | Das Observer-Muster (ein Subjekt benachrichtigt Abonnenten über Ereignisse). |
| `controller`, `config`, `exception` | [`AnalyticsController`](../../java_core/src/main/java/com/taticanalytics/controller/AnalyticsController.java), [`WebConfig`](../../java_core/src/main/java/com/taticanalytics/config/WebConfig.java), [`GlobalExceptionHandler`](../../java_core/src/main/java/com/taticanalytics/exception/GlobalExceptionHandler.java) | Die HTTP-Schnittstelle, CORS (die Browserregel, welche Seiten eine API von einer anderen Origin aus aufrufen dürfen) und die Fehlerantworten. |
| `util` | [`MatchConstants`](../../java_core/src/main/java/com/taticanalytics/util/MatchConstants.java), [`LogSanitizer`](../../java_core/src/main/java/com/taticanalytics/util/LogSanitizer.java) | Spielfeldgröße und Schwellenwerte an einer Stelle sowie sicheres Logging von nicht vertrauenswürdigem Text. |
| Wurzelpaket | [`Main`](../../java_core/src/main/java/com/taticanalytics/Main.java), [`Application`](../../java_core/src/main/java/com/taticanalytics/Application.java) | Der Konsolen-Einstiegspunkt und der Spring-Boot-Einstiegspunkt. |

Die Tests spiegeln diese Pakete unter [`java_core/src/test/java/com/taticanalytics/`](../../java_core/src/test/java/com/taticanalytics/).

### Karte des Frontends

Die Pakete liegen unter [`frontend/src/main/java/com/taticanalytics/frontend/`](../../frontend/src/main/java/com/taticanalytics/frontend/). Das [Frontend-README](../../frontend/README.md) ist auf Portugiesisch; diese Tabelle ist die deutsche Zusammenfassung.

| Paket | Beginne mit | Warum |
| --- | --- | --- |
| `app` | [`TaticAnalyticsApplication`](../../frontend/src/main/java/com/taticanalytics/frontend/app/TaticAnalyticsApplication.java), [`SceneManager`](../../frontend/src/main/java/com/taticanalytics/frontend/app/SceneManager.java) | Der JavaFX-Einstiegspunkt und das Objekt, das die FXML-Ansicht austauscht und den gemeinsamen HTTP-Client besitzt. |
| `client` | [`AnalyticsApiClient`](../../frontend/src/main/java/com/taticanalytics/frontend/client/AnalyticsApiClient.java), [`AnalyticsApiConfig`](../../frontend/src/main/java/com/taticanalytics/frontend/client/AnalyticsApiConfig.java), [`ApiClientException`](../../frontend/src/main/java/com/taticanalytics/frontend/client/ApiClientException.java), [`ApiErrorTranslator`](../../frontend/src/main/java/com/taticanalytics/frontend/client/ApiErrorTranslator.java) | Der HTTP-Client, seine Konfiguration und wie aus Fehlern Meldungen für die Nutzer werden. |
| `client` (Upload) | [`MatchUploadBody`](../../frontend/src/main/java/com/taticanalytics/frontend/client/MatchUploadBody.java), [`TrackingFileValidator`](../../frontend/src/main/java/com/taticanalytics/frontend/client/TrackingFileValidator.java), [`UploadProgress`](../../frontend/src/main/java/com/taticanalytics/frontend/client/UploadProgress.java), [`UploadValidationException`](../../frontend/src/main/java/com/taticanalytics/frontend/client/UploadValidationException.java) | Eine Datei mit Fortschritt streamen und sie vorher lokal prüfen. |
| `concurrent` | [`ApiTasks`](../../frontend/src/main/java/com/taticanalytics/frontend/concurrent/ApiTasks.java) | Führt blockierende HTTP-Aufrufe außerhalb des JavaFX-Threads aus und übergibt die Ergebnisse wieder auf dem JavaFX-Thread. |
| `controller` | [`HomeController`](../../frontend/src/main/java/com/taticanalytics/frontend/controller/HomeController.java), [`PlayerAnalysisController`](../../frontend/src/main/java/com/taticanalytics/frontend/controller/PlayerAnalysisController.java), [`PlayerStatsController`](../../frontend/src/main/java/com/taticanalytics/frontend/controller/PlayerStatsController.java), [`MatchUploadController`](../../frontend/src/main/java/com/taticanalytics/frontend/controller/MatchUploadController.java) | Ein Controller pro Ansicht oder Panel. |
| `component` | [`DataStateView`](../../frontend/src/main/java/com/taticanalytics/frontend/component/DataStateView.java), [`FieldCanvas`](../../frontend/src/main/java/com/taticanalytics/frontend/component/FieldCanvas.java), [`FieldTransform`](../../frontend/src/main/java/com/taticanalytics/frontend/component/FieldTransform.java), [`PlayerHeatmapView`](../../frontend/src/main/java/com/taticanalytics/frontend/component/PlayerHeatmapView.java) | Die Zustände Ladevorgang, Inhalt, kein Inhalt und Fehler, die Zeichnung des Spielfelds und die Umrechnung von Metern in Pixel. |
| `model` | [`PlayerStats`](../../frontend/src/main/java/com/taticanalytics/frontend/model/PlayerStats.java), [`HeatmapGrid`](../../frontend/src/main/java/com/taticanalytics/frontend/model/HeatmapGrid.java) | Die eigenen Kopien der Antwortformate der API im Frontend. |
| `ranking` | [`DistanceRanking`](../../frontend/src/main/java/com/taticanalytics/frontend/ranking/DistanceRanking.java), [`RankingLoader`](../../frontend/src/main/java/com/taticanalytics/frontend/ranking/RankingLoader.java) | Ein wiederverwendbares Panel, das über die Navigation noch nicht erreichbar ist. |

Die Ansichten sind FXML-Dateien in [`frontend/src/main/resources/fxml/`](../../frontend/src/main/resources/fxml/), zum Beispiel [`home.fxml`](../../frontend/src/main/resources/fxml/home.fxml) und [`match-upload.fxml`](../../frontend/src/main/resources/fxml/match-upload.fxml). Der Text, den die Nutzer sehen, ist auf Portugiesisch (Brasilien).

### Karte der CV-Pipeline

Die Quelldateien liegen in [`cv_pipeline/src/`](../../cv_pipeline/src/). Das [README der CV-Pipeline](../../cv_pipeline/README.md) ist auf Portugiesisch.

| Datei | Rolle |
| --- | --- |
| [`main.py`](../../cv_pipeline/src/main.py) | Untersucht ein Video und seine Metadaten. |
| [`field_model.py`](../../cv_pipeline/src/field_model.py), [`calibration.py`](../../cv_pipeline/src/calibration.py), [`calibrate_click.py`](../../cv_pipeline/src/calibrate_click.py) | Das Spielfeldmodell mit benannten Referenzpunkten, die Transformation von Pixeln in Meter und das Werkzeug, mit dem du die Referenzpunkte anklickst und so die Transformation bestimmst. |
| [`detect_frame.py`](../../cv_pipeline/src/detect_frame.py), [`compare_models.py`](../../cv_pipeline/src/compare_models.py) | Objekterkennung in einem einzelnen Frame und ein Vergleich von Erkennungsmodellen. |
| [`exporter.py`](../../cv_pipeline/src/exporter.py) | Schreibt das Tracking-JSON. Das ist die Grenze zum Java-Core. |
| [`validate_output.py`](../../cv_pipeline/src/validate_output.py) | Prüft eine JSON-Datei anhand der Vorgaben des Datenvertrags für Erzeuger. |

Die Tests liegen in [`cv_pipeline/tests/`](../../cv_pipeline/tests/).

### Wo jedes Thema in docs/README.md steht

| Thema | Abschnitt |
| --- | --- |
| Das Format der Eingabedatei | [Tracking JSON v1 contract](../README.md#tracking-json-v1-contract) |
| Meter, niemals Pixel | [Coordinate units](../README.md#coordinate-units-ta-43) |
| Was der Parser akzeptiert, begrenzt und verwirft | [Validation on load](../README.md#validation-on-load-ta-76) |
| Welche Frame-Paare in die Summen eingehen | [Frame continuity rule](../README.md#frame-continuity-rule) |
| Ball im Spiel und Ball nicht im Spiel | [Game status inference](../README.md#game-status-inference-ta-84) |
| Strategy und Observer, mit Diagrammen | [Strategy](../README.md#design-pattern-strategy-ta-77), [Observer](../README.md#observer-pattern-ta-78) |
| Weitere Muster | [DTO](../README.md#data-transfer-object-dto), [informal factory](../README.md#entity-selection-informal-factory), [immutable objects](../README.md#immutable-objects), [dependency injection](../README.md#dependency-injection), [centralized error handling](../README.md#centralized-error-handling) |
| Domänenklassen | [Domain Model](../README.md#domain-model) und [`FrameData`](../README.md#framedata) |
| Endpunkte, Parameter und Fehlertabelle | [REST API](../README.md#rest-api) |
| Speicherung von Uploads und Nebenläufigkeit | [`MatchStore`](../README.md#matchstore-ta-81) und [Observing possession](../README.md#observing-possession-ta-83) |
| Befehle und Tests | [Running the Project](../README.md#running-the-project) und [Tests](../README.md#tests) |
| Formeln der Metriken | [Algorithms / Implementation Notes](../README.md#algorithms--implementation-notes) |
| Bekannte Grenzen | [Current Limitations](../README.md#current-limitations) |

---

## Teil 2: Wie du lernst

Arbeite die Schritte der Reihe nach durch. Überspringe die Kontrollpunkte nicht: Sie zeigen dir, dass du den Schritt verstanden hast. Wenn ein Befehl fehlschlägt, lies zuerst den Fehler, bevor du etwas änderst, denn mehrere Tests geben die verletzte Regel aus.

### Schritt 0: Ausführen

**Ziel:** den Java-Core in Aktion sehen, bevor du ihn liest.

**Lies:** die Abschnitte Getting Started und Usage im [Projekt-README](../../README.md) und [Running the Project](../README.md#running-the-project).

**Beobachte:** Die Konsolenausgabe listet Frames, Statistiken pro Spieler, Summen des Ballbesitzes und eine Zeitleiste des Ballbesitzes auf. Die API stellt dieselbe Engine über HTTP bereit.

**Übung:** Führe die Konsolenanwendung aus, starte dann die API und frage die Statistiken eines Spielers ab. Konsole, vom Stammverzeichnis des Repositorys aus:

```powershell
mvn -f java_core/pom.xml test
mvn -f java_core/pom.xml compile exec:java "-Dexec.mainClass=com.taticanalytics.Main"
```

Starte dann die API in Terminal A und lass sie laufen:

```powershell
mvn -f java_core/pom.xml spring-boot:run "-Dspring-boot.run.arguments=--server.address=127.0.0.1 --server.port=18081"
```

Öffne Terminal B im Stammverzeichnis des Repositorys und frage die API ab. Verwende in PowerShell `curl.exe`, weil dort das einfache `curl` ein Alias eines anderen Befehls ist. Unter macOS und Linux verwendest du `curl`.

```powershell
curl.exe http://127.0.0.1:18081/api/v1/analytics/player/7/stats
```

Lass Terminal A für die nächsten Schritte geöffnet. Beende die API in Terminal A mit Strg+C am Ende von [Schritt 8](#schritt-8-uploads-nebenläufigkeit-und-eingefrorene-partien) oder früher, wenn ein Schritt dich auffordert, neu zu starten.

**Kontrollpunkt:** `mvn test` endet mit `BUILD SUCCESS`, und die Anfrage liefert ein JSON-Objekt mit `totalDistance` (Meter), `maxSpeed` (m/s) und `maxSpeedKmh`, den Feldern von [`PlayerStats`](../../java_core/src/main/java/com/taticanalytics/model/PlayerStats.java). Für Spieler 7 der Beispielpartie ist `totalDistance` ungefähr `1.993929`.

### Schritt 1: Der Vertrag des Tracking-JSON v1

**Ziel:** das Eingabeformat so gut kennen, dass du von Hand eine gültige Datei schreiben kannst.

**Lies:** den [Tracking JSON v1 contract](../README.md#tracking-json-v1-contract) in `docs/README.md`, die ausführlichere [Formatvereinbarung und offene Lücken](../reference/tracking-json-v1.md#tracking-json-v1-contract) im README im Wurzelverzeichnis und die mitgelieferte Datei [`tracking_sample.json`](../../java_core/src/main/resources/tracking_sample.json).

**Beobachte:**

- Die Koordinaten sind in Metern auf einem Spielfeld von 105 mal 68 m angegeben, mit dem Ursprung in der linken oberen Ecke und `y` nach unten wachsend.
- `frame_id` beginnt bei 1 und hat keine Lücken, und `timestamp` ist `round(frame_id / frame_rate, 3)` in Sekunden.
- Die ID des Balls ist 0, die IDs der Spieler beginnen bei 1, die IDs der Schiedsrichter beginnen bei 1000, und `team_id` ist 1 oder 2 für Spieler und sonst `null`.
- Formatregel: Eine Entität, die nicht gesehen wird, fehlt im Frame. Ein Erzeuger darf ihre Position weder wiederholen noch interpolieren. Der Python-Validator meldet eine Warnung, keinen Fehler, wenn eine Entität in aufeinanderfolgenden Frames ihre vorherige Position wiederholt.

**Übung:** Erstelle eine Kopie der Beispieldatei mit einem `x` im Pixelmaßstab und führe den Python-Validator auf beiden Dateien aus. Speichere zuerst dieses Skript als `edit_sample.py` in einem temporären Ordner außerhalb des Repositorys. Es dient auch für [Schritt 4](#schritt-4-eine-erste-metrik-und-die-kontinuitätsregel).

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

Das Skript schreibt UTF-8 ohne Byte-Reihenfolgemarkierung (BOM), was der Validator verlangt. Führe dann diese Befehle im Stammverzeichnis des Repositorys aus. PowerShell:

```powershell
$work = Join-Path ([System.IO.Path]::GetTempPath()) "tatic-study"
New-Item -ItemType Directory -Force $work | Out-Null
# Save edit_sample.py in $work, then:
python "$work/edit_sample.py" pixel java_core/src/main/resources/tracking_sample.json "$work/pixel.json"
python cv_pipeline/src/validate_output.py java_core/src/main/resources/tracking_sample.json
python cv_pipeline/src/validate_output.py "$work/pixel.json"
```

Unter macOS und Linux verwendest du `python3`:

```bash
work="${TMPDIR:-/tmp}/tatic-study"
mkdir -p "$work"
# Save edit_sample.py in "$work", then:
python3 "$work/edit_sample.py" pixel java_core/src/main/resources/tracking_sample.json "$work/pixel.json"
python3 cv_pipeline/src/validate_output.py java_core/src/main/resources/tracking_sample.json
python3 cv_pipeline/src/validate_output.py "$work/pixel.json"
```

**Kontrollpunkt:** Für die Beispieldatei gibt der Validator `Tracking JSON validation: VALID` aus (mit einer Warnung `quality.repeated_position`) und endet mit dem Exit-Code `0`. Für deine bearbeitete Kopie gibt der Validator `Tracking JSON validation: INVALID` aus, meldet `entity.x_bounds` und endet mit dem Exit-Code `1`. Den Exit-Code liest du in PowerShell mit `$LASTEXITCODE` und unter macOS und Linux mit `$?`. Lies jetzt in [Schritt 3](#schritt-3-eingaben-laden-und-validieren), warum sich die Java-Seite mit derselben Datei anders verhält.

### Schritt 2: Das Domänenmodell und Unveränderlichkeit

**Ziel:** die Klassen verstehen, die alle anderen Klassen herumreichen.

**Lies:** [Domain Model](../README.md#domain-model), dann [`Entity`](../../java_core/src/main/java/com/taticanalytics/model/Entity.java), [`Player`](../../java_core/src/main/java/com/taticanalytics/model/Player.java), [`FrameData`](../../java_core/src/main/java/com/taticanalytics/model/FrameData.java) und [`HeatmapGrid`](../../java_core/src/main/java/com/taticanalytics/model/HeatmapGrid.java). Lies danach [Immutable objects](../README.md#immutable-objects) und die [Hinweise zu `FrameData`](../README.md#framedata).

**Beobachte:**

- `Entity` ist abstrakt, und `Player`, `Ball` und `Referee` erben von dieser Klasse.
- Ein `FrameData` wird aufgebaut und dann mit `freeze()` eingefroren. Danach werfen die Setter von `FrameData`, `Entity` und `Player` eine `UnsupportedOperationException`. Das Einfrieren synchronisiert keine Threads: Der Frame muss außerdem anderen Threads sicher zugänglich gemacht werden, wie es `MatchStore` in [Schritt 8](#schritt-8-uploads-nebenläufigkeit-und-eingefrorene-partien) tut.
- `getEntities()` gibt eine schreibgeschützte Sicht zurück, und `HeatmapGrid.getGrid()` gibt eine vollständige Kopie einschließlich der einzelnen Zeilen zurück.
- Die Unveränderlichkeit ist nicht durchgängig: Das Modell hat Setter, solange ein Frame aufgebaut wird.

**Übung:** Schreibe einen temporären Test. Speichere ihn als `java_core/src/test/java/com/taticanalytics/Step2ExerciseTest.java`. Er baut ein `FrameData`, fügt einen `Player` hinzu, ruft `freeze()` auf und prüft, dass `setX` fehlschlägt.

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

Das erwartete Ergebnis ist ein ausgeführter Test und `BUILD SUCCESS`. Lösche die Datei, wenn du fertig bist, denn sie gehört nicht zum Projekt. Notiere dann, welche Klassen in `model` unveränderlich sind und welche nicht.

**Kontrollpunkt:**

```powershell
mvn -f java_core/pom.xml "-Dtest=FrameDataTest,HeatmapGridTest" test
```

Die Tests beider Klassen sind erfolgreich, und du kannst erklären, warum `getGrid()` jede Zeile kopiert, statt `clone()` auf dem äußeren Array aufzurufen.

### Schritt 3: Eingaben laden und validieren

**Ziel:** sehen, wie aus nicht vertrauenswürdigem JSON vertrauenswürdige Domänenobjekte werden.

**Lies:** [`JsonFrameParser`](../../java_core/src/main/java/com/taticanalytics/io/JsonFrameParser.java) mit den drei Records in [`io/dto`](../../java_core/src/main/java/com/taticanalytics/io/dto/), dann [`CoordinateValidator`](../../java_core/src/main/java/com/taticanalytics/validation/CoordinateValidator.java), [`CoordinateSanitizer`](../../java_core/src/main/java/com/taticanalytics/validation/CoordinateSanitizer.java), [`FrameIntegrityChecker`](../../java_core/src/main/java/com/taticanalytics/validation/FrameIntegrityChecker.java) und [`MatchConstants`](../../java_core/src/main/java/com/taticanalytics/util/MatchConstants.java). Die Dokumentation steht in [Validation on load](../README.md#validation-on-load-ta-76), [DTO](../README.md#data-transfer-object-dto) und [informal factory](../README.md#entity-selection-informal-factory).

**Beobachte:**

- Die DTOs verwenden Wrapper-Typen wie `Integer` und `Double`, sodass ein fehlender Wert `null` ist und nicht stillschweigend zu null werden kann.
- Für eine Position gibt es drei Ergebnisse: behalten, begrenzen (höchstens 2 m außerhalb des Spielfelds) oder die Entität verwerfen (weiter draußen). Fehlt ein vom Java-Parser benötigtes Feld, weist der Parser die gesamte Datei zurück.
- Der Java-Leser verlangt weniger als der Vertrag des Erzeugers. Zum Beispiel sind `match_info` und `entities` laut Vertrag und laut Python-Validator Pflicht, aber der Java-Leser akzeptiert eine Datei, in der sie fehlen. Das ist eine Toleranz für ältere Dateien, keine Regel, die du übernehmen solltest.
- `CoordinateSanitizer` und `FrameIntegrityChecker` halten Zähler, deshalb erzeugt der Parser für jeden Lesevorgang neue. Sie sind keine Spring-Beans (von Spring erzeugte und verbundene Objekte).
- Der Java-Leser ist absichtlich toleranter als der Python-Validator. Die Liste steht unter [Preserved legacy tolerances](../README.md#validation-on-load-ta-76).

**Übung:** Finde das `switch` in `mapEntity`. Sage voraus, was mit einer Entität mit `"type": "coach"` passiert, und bestätige es dann in [`JsonFrameParserTest`](../../java_core/src/test/java/com/taticanalytics/io/JsonFrameParserTest.java).

**Kontrollpunkt:**

```powershell
mvn -f java_core/pom.xml "-Dtest=JsonFrameParserTest,CoordinateValidatorTest,CoordinateSanitizerTest,FrameIntegrityCheckerTest" test
```

### Schritt 4: Eine erste Metrik und die Kontinuitätsregel

**Ziel:** einen vollständigen Algorithmus lesen und die Regel lernen, die alle Metriken teilen.

**Lies:** [`DistanceSpeedStrategy`](../../java_core/src/main/java/com/taticanalytics/service/strategy/DistanceSpeedStrategy.java), dann die [Frame continuity rule](../README.md#frame-continuity-rule), [Distance](../README.md#distance) und [Speed](../README.md#speed). Für den Teil „Ball im Spiel“ lies [`GameStatusClassifier`](../../java_core/src/main/java/com/taticanalytics/io/GameStatusClassifier.java) und [Game status inference](../README.md#game-status-inference-ta-84). Die Inferenz ist standardmäßig ausgeschaltet.

**Beobachte:**

- Die Distanz ist die Summe der geradlinigen Teilstrecken zwischen aufeinanderfolgenden Frames. Eine Teilstrecke zählt nur, wenn die Frame-IDs aufeinanderfolgen, beide Frames `IN_PLAY` sind und der Spieler in beiden vorkommt. Die Distanz ist ein Näherungswert: Vor dem Addieren wird jede Position mit den Nachbarpositionen bis 0,1 s davor und danach gemittelt, um das Rauschen des Trackings zu verringern. Diese Glättung überschreitet weder eine Lücke noch eine Spielunterbrechung, und die Geschwindigkeit verwendet sie nicht.
- Für jeden Startframe endet das Geschwindigkeitsfenster beim ersten Frame, der 0,5 s erreicht. Für gerundete Zeitstempel gilt eine Toleranz von 1 ms. Der Spieler muss in jedem Frame des Fensters vorkommen, die Frame-IDs müssen aufeinanderfolgen und alle Frames müssen `IN_PLAY` sein. Teile den geradlinigen Abstand zwischen Start- und Endposition durch die tatsächlich verstrichene Zeit. Die Höchstgeschwindigkeit ist der größte dieser Werte und bleibt `null`, wenn kein Fenster die Bedingungen erfüllt.
- Der Abgleich verwendet `instanceof Player`, sodass ein Schiedsrichter oder der Ball mit derselben ID nie als Spieler gezählt wird ([entity matching](../README.md#entity-matching-ta-107)).

**Übung:** Entferne Spieler 7 aus Frame 14 einer Kopie der Beispieldatei und sage die neue Gesamtdistanz voraus, bevor du etwas ausführst. Der Frame bleibt in der Datei, nur der Spieler fehlt. Die Teilstrecken von Frame 13 zu 14 und von 14 zu 15 zählen nicht mehr, und Frame 13 wird nicht mit Frame 15 verbunden. Verwende `edit_sample.py` aus [Schritt 1](#schritt-1-der-vertrag-des-tracking-json-v1) und die API aus [Schritt 0](#schritt-0-ausführen) (Terminal A). In Terminal B, PowerShell:

```powershell
$work = Join-Path ([System.IO.Path]::GetTempPath()) "tatic-study"
$api = "http://127.0.0.1:18081/api/v1/analytics"
python "$work/edit_sample.py" gap java_core/src/main/resources/tracking_sample.json "$work/gap.json"
$gapMatch = (curl.exe --fail-with-body -sS -F "file=@$work/gap.json" "$api/matches" | ConvertFrom-Json).matchId
curl.exe "$api/player/7/stats?matchId=$gapMatch"
```

Unter macOS und Linux:

```bash
work="${TMPDIR:-/tmp}/tatic-study"
api=http://127.0.0.1:18081/api/v1/analytics
python3 "$work/edit_sample.py" gap java_core/src/main/resources/tracking_sample.json "$work/gap.json"
match_id=$(curl --fail-with-body -sS -F "file=@$work/gap.json" "$api/matches" | sed -E 's/.*"matchId":"([^"]+)".*/\1/')
curl "$api/player/7/stats?matchId=$match_id"
```

Die erwartete `totalDistance` beträgt ungefähr `1.923502`, verglichen mit `1.993929` für die vollständige Beispielpartie. Die Differenz von etwa `0.070427` m entsteht durch die beiden entfernten Teilstrecken und durch die Glättung, die jetzt an der Lücke endet. Durch die Lücke sinkt `maxSpeed` von etwa 2,705 auf 0,715 m/s, weil die Halbsekundenfenster an der Lücke enden. Der vorhandene Testfall `shouldIgnoreDistanceCalculationWhenFrameGapIsGreaterThanOne` in [`AnalyticsServiceTest`](../../java_core/src/test/java/com/taticanalytics/service/AnalyticsServiceTest.java) prüft die andere Seite der Regel: eine fehlende Frame-ID.

**Kontrollpunkt:**

```powershell
mvn -f java_core/pom.xml "-Dtest=AnalyticsServiceTest,GameStatusClassifierTest" test
```

### Schritt 5: Das Strategy-Muster

**Ziel:** verstehen, warum die Algorithmen eigene Klassen hinter einem Interface sind.

**Lies:** den [Strategy-Abschnitt](../README.md#design-pattern-strategy-ta-77) und sein Diagramm. Lies dann [`MetricCalculationStrategy`](../../java_core/src/main/java/com/taticanalytics/service/strategy/MetricCalculationStrategy.java), [`MetricParams`](../../java_core/src/main/java/com/taticanalytics/service/strategy/MetricParams.java), [`PossessionStrategy`](../../java_core/src/main/java/com/taticanalytics/service/strategy/PossessionStrategy.java) und die Konstruktoren von [`AnalyticsService`](../../java_core/src/main/java/com/taticanalytics/service/AnalyticsService.java).

**Beobachte:**

- Ein generisches Interface liefert drei verschiedene Ergebnistypen: `PlayerStats`, eine Map mit Zeitwerten in Sekunden und ein `HeatmapGrid`.
- `PossessionStrategy.perPlayer()` und `perTeam()` teilen sich einen Algorithmus und unterscheiden sich nur in der Funktion, die den Schlüssel wählt.
- `MetricParams` ist ein Record mit statischen Fabrikmethoden (`forPlayer`, `forPossession`, `forHeatmap`), damit Aufrufer positionsabhängige Argumente nicht verwechseln.
- Die Dokumentation listet die Kosten auf: mehr Typen, in denen man sich zurechtfinden muss, und `MetricParams` bietet jeden Parameter jedem Algorithmus an.

**Übung:** Schreibe eine neue Strategie, die die Frames zählt, in denen ein Spieler vorkommt. Bearbeite `AnalyticsService` nicht. Speichere diesen temporären Test als `java_core/src/test/java/com/taticanalytics/Step5ExerciseTest.java`. Er enthält eine mögliche Implementierung. Schreibe zuerst deine eigene und vergleiche dann.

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

Das erwartete Ergebnis ist ein ausgeführter Test und `BUILD SUCCESS`: Spieler 7 kommt in allen 30 Frames der Beispielpartie vor. Lösche die Datei, wenn du fertig bist. Liste dann auf, was du ändern würdest, um die Strategie über den Service verfügbar zu machen, und zähle, wie viele Dateien du ändern würdest.

**Kontrollpunkt:**

```powershell
mvn -f java_core/pom.xml "-Dtest=AnalyticsServiceTest,AnalyticsServiceHeatmapTest" test
```

Diese vorhandenen Tests laden deine Strategie nicht. Sie zeigen, dass der Service mit den vorhandenen Strategien, weiterhin funktioniert.

### Schritt 6: Das Observer-Muster

**Ziel:** sehen, wie eine Berechnung Ereignisse veröffentlichen kann, ohne ihren Rückgabetyp zu ändern.

**Lies:** den [Observer-Abschnitt](../README.md#observer-pattern-ta-78) und [Observing possession](../README.md#observing-possession-ta-83). Lies dann [`PossessionObserver`](../../java_core/src/main/java/com/taticanalytics/service/event/PossessionObserver.java), [`PossessionChangeEvent`](../../java_core/src/main/java/com/taticanalytics/service/event/PossessionChangeEvent.java), [`PossessionTimelineObserver`](../../java_core/src/main/java/com/taticanalytics/service/event/PossessionTimelineObserver.java) und die Stellen in `PossessionStrategy`, die Observer aufrufen. Finde heraus, wie [`Main`](../../java_core/src/main/java/com/taticanalytics/Main.java) eine Zeitleiste verwendet.

**Beobachte:**

- Ereignisse werden synchron zugestellt, auf dem Thread, der die Berechnung ausführt. Ein langsamer Observer verzögert die Berechnung. Schlägt er fehl, bricht die Berechnung ab.
- Ein Observer, der an einen Aufruf übergeben wird, sieht nur diesen Aufruf. Ein registrierter Observer sieht jede Berechnung pro Spieler auf der gemeinsamen Strategie, und eine wiederverwendete Zeitleiste vermischt Berechnungen.
- Die Beobachtung ist nicht Teil von `MetricCalculationStrategy`, daher kann eine eigene Strategie einer anderen Klasse nicht über den Service veröffentlichen. Das ist eine echte Grenze des Entwurfs, und die Dokumentation sagt es.

**Übung:** Schreibe einen Observer, der zählt, wie oft der Ballbesitz wechselt, und übergib ihn für die Beispielpartie an `calculatePossessionTimePerPlayer`. Verwende den Standardradius `MatchConstants.BALL_CONTROL_RADIUS` (2 m), den auch `Main` verwendet. Mit der standardmäßigen Bestätigungszeit von 0,3 s gibt es in der Beispielpartie drei Ereignisse: Spieler 1 übernimmt den Ballbesitz in Frame 10, der Ballbesitz endet (kein Spieler) in Frame 15, und Spieler 5 übernimmt ihn in Frame 25. Die Zählung enthält die erste Übernahme und den Übergang zu einem Zustand ohne Ballbesitzer. Ein anderer Radius kann eine andere Zahl ergeben. Speichere diesen temporären Test als `java_core/src/test/java/com/taticanalytics/Step6ExerciseTest.java`. Schreibe zuerst deinen eigenen und vergleiche dann.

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

Das erwartete Ergebnis des Tests ist ein ausgeführter Test und `BUILD SUCCESS`. Vergleiche in der Konsolenausgabe die drei Ereignisse der Zeitleiste mit deiner Zählung. Lösche die Testdatei, wenn du fertig bist.

**Kontrollpunkt:**

```powershell
mvn -f java_core/pom.xml "-Dtest=AnalyticsServicePossessionObserverTest,PossessionTimelineObserverTest" test
```

### Schritt 7: Die REST-API, Dependency Injection und Fehlerbehandlung

**Ziel:** dieselbe Engine hinter HTTP sehen und lernen, wie Spring die Klassen verbindet.

**Lies:** [REST API](../README.md#rest-api) (Endpunkte, Parameterbereiche und die Fehlertabelle), dann [`AnalyticsController`](../../java_core/src/main/java/com/taticanalytics/controller/AnalyticsController.java), [`GlobalExceptionHandler`](../../java_core/src/main/java/com/taticanalytics/exception/GlobalExceptionHandler.java) und [`WebConfig`](../../java_core/src/main/java/com/taticanalytics/config/WebConfig.java). Die Muster stehen in [Dependency injection](../README.md#dependency-injection) und [Centralized error handling](../README.md#centralized-error-handling).

**Beobachte:**

- Der Controller erhält `AnalyticsService` und `MatchStore` über seinen Konstruktor. Tests können eigene Instanzen übergeben oder Beans mit `@MockBean` ersetzen.
- Eine einzige `@ControllerAdvice`-Klasse legt das JSON-Format der Fehler (`timestamp`, `status`, `error`, `message`) und die Logging-Regeln fest.
- Die Validierung der Query-Parameter (`radius`, `rows`, `cols`, `fieldWidth`, `fieldHeight`) liefert `400` mit einer Meldung, die den Parameter nennt. Einige Fehlermeldungen der API sind auf Portugiesisch.
- Die Anfrage nach einer Spieler-ID, die nicht existiert, liefert `200` mit Nullwerten, nicht `404` ([Regel zur Spieler-ID](../README.md#rest-api)). Das Frontend muss diesen Fall behandeln.
- `GET /players` listet die Spieler, den Ball und die Schiedsrichter einer Partie auf. Das Frontend behält nur die Einträge, deren `type` `player` ist.
- CORS ist auf ausdrücklich genannte Origins beschränkt, und die API hat keine Authentifizierung. Binde sie für die lokale Nutzung an `127.0.0.1`.

**Übung:** Führe bei laufender API (Terminal A aus [Schritt 0](#schritt-0-ausführen)) diese Anfragen in Terminal B aus und ordne jede Antwort ihrer Zeile in der [Fehlertabelle](../README.md#rest-api) zu. Die Tabelle hat zehn Bedingungen. Die ersten vier Anfragen decken vier davon ab (dreimal `400` und einmal `404`). Die Zeilen zum Upload werden in Schritt 8 und von den Tests abgedeckt. Die fünfte Anfrage steht nicht in der Tabelle. Sie veranschaulicht die im Abschnitt REST API beschriebene Regel für Spieler-IDs.

```powershell
curl.exe -i "http://127.0.0.1:18081/api/v1/analytics/possession/teams?radius=50"
curl.exe -i http://127.0.0.1:18081/api/v1/analytics/player/abc/stats
curl.exe -i "http://127.0.0.1:18081/api/v1/analytics/player/7/heatmap?rows=1.5"
curl.exe -i "http://127.0.0.1:18081/api/v1/analytics/players?matchId=unknown"
curl.exe -i http://127.0.0.1:18081/api/v1/analytics/player/9999/stats
```

Die ersten drei liefern `400`, die vierte liefert `404`, und die fünfte liefert `200` mit Nullwerten.

**Kontrollpunkt:**

```powershell
mvn -f java_core/pom.xml "-Dtest=AnalyticsControllerTest,AnalyticsEntityListingTest,WebConfigTest" test
```

### Schritt 8: Uploads, Nebenläufigkeit und eingefrorene Partien

**Ziel:** verstehen, wie die API mehrere Partien hält und sie bei nebenläufigen Lesezugriffen sicher bereitstellt.

**Lies:** [`MatchStore`](../README.md#matchstore-ta-81) im Class Guide und in [`MatchStore.java`](../../java_core/src/main/java/com/taticanalytics/service/MatchStore.java), die Upload-Methode von `AnalyticsController` und die [Hinweise zum Einfrieren in `FrameData`](../README.md#framedata).

**Beobachte:**

- Der Speicher hält die mitgelieferte Beispielpartie plus die 4 jüngsten Uploads. Ein neuer gültiger Upload verdrängt den ältesten, und ein abgelehnter Upload verdrängt nichts.
- Frames werden eingefroren, bevor ein Leser sie bekommen kann. Gleichzeitige Anfragen teilen sich daher schreibgeschützte Daten und brauchen keine Sperren auf den Frames.
- Uploads werden nacheinander verarbeitet, und Lesezugriffe auf bereits geladene Partien laufen während eines langsamen Uploads weiter.
- Ein Leser, der bereits eine Referenz auf die verdrängte Partie hat, kann seine Berechnung beenden.
- Das Einfrieren ist hier sicher, weil der Parser bei jedem Laden neue Objekte erzeugt und niemand sonst sie hält. Anderer Code kann von schreibgeschützten Objekten nicht überrascht werden.

**Übung:** Starte die API in Terminal A neu (Strg+C, dann der Befehl aus [Schritt 0](#schritt-0-ausführen)), damit die Uploads früherer Schritte nicht mitzählen. Lade in Terminal B die Testdatei hoch und verwende die zurückgegebene `matchId`. Lade dann dieselbe Datei noch viermal hoch (insgesamt fünf Uploads) und frage die Partie mit der ersten `matchId` erneut ab. Die Anfrage liefert `404`, weil der fünfte Upload die erste Partie verdrängt hat. PowerShell:

```powershell
$api = "http://127.0.0.1:18081/api/v1/analytics"
$upload = curl.exe --fail-with-body -sS -F "file=@java_core/src/test/resources/tracking_upload.json" "$api/matches"
$matchId = ($upload | ConvertFrom-Json).matchId
curl.exe "$api/player/81/stats?matchId=$matchId"
1..4 | ForEach-Object { curl.exe --fail-with-body -sS -F "file=@java_core/src/test/resources/tracking_upload.json" "$api/matches" }
curl.exe -i "$api/player/81/stats?matchId=$matchId"
```

Unter macOS und Linux:

```bash
api=http://127.0.0.1:18081/api/v1/analytics
match_id=$(curl --fail-with-body -sS -F "file=@java_core/src/test/resources/tracking_upload.json" "$api/matches" | sed -E 's/.*"matchId":"([^"]+)".*/\1/')
curl "$api/player/81/stats?matchId=$match_id"
for i in 1 2 3 4; do curl --fail-with-body -sS -F "file=@java_core/src/test/resources/tracking_upload.json" "$api/matches"; echo; done
curl -i "$api/player/81/stats?matchId=$match_id"
```

Die erste Abfrage liefert `totalDistance` `1.5` für Spieler 81. Die letzte Anfrage liefert `404`. Beende dann die API in Terminal A mit Strg+C.

**Kontrollpunkt:**

```powershell
mvn -f java_core/pom.xml "-Dtest=MatchStoreConcurrencyTest,AnalyticsServiceConcurrencyTest,MatchUploadIntegrationTest" test
```

Die Nebenläufigkeitstests halten eine Operation an einem bekannten Punkt an, statt sich auf das Timing zu verlassen. Lies, wie sie das machen, denn das ist die Technik, die nebenläufige Tests wiederholbar macht.

### Schritt 9: Tests und Continuous Integration

**Ziel:** wissen, wie das Projekt sein Verhalten belegt, und alles ausführen, was es ausführt.

**Lies:** den Abschnitt [Tests](../README.md#tests) und den Workflow [`.github/workflows/test.yml`](../../.github/workflows/test.yml).

**Beobachte:**

- Unit-Tests bauen Frames im Code. Tests der Web-Schicht verwenden `@WebMvcTest` und `MockMvc`. `MatchUploadIntegrationTest` startet den eingebetteten Server auf einem freien Port.
- CI läuft bei Pull Requests auf `main`, in zwei unabhängigen Jobs. Der Core-Job führt `mvn -B test` in `java_core` aus, paketiert dann die JARs und führt die Prüfungen des Core-JARs aus. Der Frontend-Job führt `mvn -B test` in `frontend` aus. Keiner der Jobs wartet auf den anderen. Die Python-Tests sind nicht Teil dieses Workflows, ihre Ausführung ist also eine zusätzliche lokale Prüfung.
- Frontend-Tests, deren Namen auf `IT` enden, öffnen JavaFX-Fenster. Sie brauchen eine grafische Sitzung, und das Frontend-README sagt, dass du jeden in einem eigenen Maven-Aufruf ausführen sollst.
- Die Python-Tests erzeugen synthetische Videos und Daten, brauchen also kein echtes Video.

**Übung:** Finde für jede Schicht (Modell, Parser, Strategie, Controller, Integration) einen Test und schreibe einen Satz dazu, was er findet, was die anderen nicht finden würden.

**Kontrollpunkt:** Führe die Testreihen aus, die kein Fenster brauchen. Vom Stammverzeichnis des Repositorys aus:

```powershell
mvn -f java_core/pom.xml -B test
mvn -f frontend/pom.xml -B test
python -m unittest discover -s cv_pipeline/tests -p "test_exporter.py"
python -m unittest discover -s cv_pipeline/tests -p "test_validate_output.py"
```

Die beiden obigen Python-Dateien testen den Exporter und den Validator und brauchen nur die Python-Standardbibliothek. Der Rest der Python-Suite braucht die Umgebung aus [Schritt 11](#schritt-11-die-cv-pipeline).

### Schritt 10: Der Core als JAR

**Ziel:** sehen, wie ein Maven-Modul sowohl eine Anwendung als auch eine kleine Bibliothek erzeugt.

**Lies:** [Núcleo como biblioteca (TA-86)](../../java_core/README.md#núcleo-como-biblioteca-ta-86) im README des Java-Cores (auf Portugiesisch), den Block `maven-jar-plugin` in [`java_core/pom.xml`](../../java_core/pom.xml) und die beiden Beispiele [`VerifyCoreJar.java`](../../java_core/examples/core-consumer/VerifyCoreJar.java) und [`CoreConsumer.java`](../../java_core/examples/core-consumer/CoreConsumer.java).

**Beobachte:**

- `mvn package` erzeugt `java_core-1.0-SNAPSHOT.jar` (die Spring-Boot-Anwendung) und `java_core-1.0-SNAPSHOT-core.jar` (nur die Analyseklassen).
- Die Grenze ist eine Liste von Includes im POM. Der Compiler erzwingt sie nicht, deshalb führt CI ein Prüfprogramm aus, der das JAR untersucht und `jdeps` verwendet.
- Der Consumer baut seine eigene `FrameData`-Liste auf, deshalb läuft die Validierung des Parsers in ihm nicht.
- Die Aufteilung in Module wurde erwogen und vorerst verworfen, und das README hält fest, warum.

**Übung:** Baue die JARs und führe den unabhängigen Consumer aus, mit nur dem Core-JAR im Classpath. Vom Stammverzeichnis des Repositorys aus:

```powershell
mvn -f java_core/pom.xml clean package
java java_core/examples/core-consumer/VerifyCoreJar.java java_core/target/java_core-1.0-SNAPSHOT-core.jar java_core/target/java_core-1.0-SNAPSHOT.jar
java -cp java_core/target/java_core-1.0-SNAPSHOT-core.jar java_core/examples/core-consumer/CoreConsumer.java
```

**Kontrollpunkt:** Der Consumer endet mit `Core JAR consumer: OK`. Der Compiler gibt möglicherweise Warnungen über eine fehlende Jackson-Annotationsklasse aus, weil der Consumer ohne Jackson kompiliert wird. Sie lassen den Lauf nicht fehlschlagen.

### Schritt 11: Die CV-Pipeline

**Ziel:** verstehen, wie aus Pixeln Meter werden und wie das JSON geschrieben wird, auch wenn du nie einen Detektor ausführst.

**Lies:** im [README der CV-Pipeline](../../cv_pipeline/README.md) (auf Portugiesisch) die Abschnitte zur sauberen Installation, zur Kalibrierung des Spielfelds, zu den Tests und zum Export und zur Validierung von JSON. Lies dann [`calibration.py`](../../cv_pipeline/src/calibration.py), [`exporter.py`](../../cv_pipeline/src/exporter.py) und [`validate_output.py`](../../cv_pipeline/src/validate_output.py).

**Beobachte:**

- Die Kalibrierung berechnet eine Transformation von Pixelpunkten auf bekannte Spielfeldpunkte. Bei einem Spieler wird der Fußpunkt (Mitte der Unterkante des Erkennungsrahmens) umgerechnet, nie die Mitte der Box.
- Der Exporter erzeugt `frame_id` und `timestamp` selbst und weigert sich, eine Datei zu schreiben, die seinen eigenen Validator nicht besteht.
- Die Python-Seite ist strenger als die Java-Seite: Zum Beispiel ist eine Geschwindigkeit zwischen Frames über 40 km/h bei Spielern oder Schiedsrichtern oder über 100 km/h beim Ball ein Fehler. Die [offenen Lücken](../reference/tracking-json-v1.md#tracking-json-v1-contract) im README im Wurzelverzeichnis listen die Folgen auf.
- Der [experimentelle Filter für ruhende Bälle](../../cv_pipeline/README.md#filtro-opcional-de-bola-parada-ta-141) ist standardmäßig deaktiviert. Ist er aktiv, kann ein fast ruhender Ball verschwinden, wenn die ausführende Person bei einer Spielfortsetzung mehr als 3 m entfernt wartet.
- Die Umwandlung der Teamklassen `0` und `1` in die Team-IDs `1` und `2` ist nicht automatisch. Sie braucht die ausdrückliche Option `--team-ids-zero-based`. Das Projekt hat keinen Teamklassifikator: Die Option wandelt nur IDs um, die ein Klassifikator liefert, den du bereitstellst.

**Übung:** Führe zuerst die Tests des Exporters und des Validators aus, die keine Installation brauchen. Vom Stammverzeichnis des Repositorys aus:

```powershell
python -m unittest discover -s cv_pipeline/tests -p "test_exporter.py" -v
python -m unittest discover -s cv_pipeline/tests -p "test_validate_output.py" -v
```

Richte dann die vollständige Umgebung ein. Sie lädt große Pakete herunter (unter anderem PyTorch und Ultralytics). Diese Befehle starten im Stammverzeichnis des Repositorys, wechseln nach `cv_pipeline` und kehren am Ende ins Stammverzeichnis zurück. Unter Windows PowerShell:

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

Wenn PowerShell das Aktivierungsskript blockiert, führe dies einmal in der aktuellen Sitzung aus, wie es das README der CV-Pipeline sagt:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
```

Unter macOS und Linux:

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

Wenn `python3.12` nicht existiert, installiere zuerst Python 3.12. Aktiviere die virtuelle Umgebung in jedem neuen Terminal erneut.

**Kontrollpunkt:** Die Tests in beiden schnellen Testdateien sind erfolgreich. Nach der vollständigen Einrichtung gibt die Prüfung der Umgebung `Environment is ready.` aus, und alle Tests sind erfolgreich.

### Schritt 12: Das JavaFX-Frontend und sein HTTP-Client

**Ziel:** sehen, wie ein Desktop-Client mit der API spricht, ohne Code mit ihr zu teilen.

**Lies:** das [Frontend-README](../../frontend/README.md) (auf Portugiesisch), [`SceneManager`](../../frontend/src/main/java/com/taticanalytics/frontend/app/SceneManager.java), [`HomeController`](../../frontend/src/main/java/com/taticanalytics/frontend/controller/HomeController.java) mit [`home.fxml`](../../frontend/src/main/resources/fxml/home.fxml), [`AnalyticsApiClient`](../../frontend/src/main/java/com/taticanalytics/frontend/client/AnalyticsApiClient.java), [`AnalyticsApiConfig`](../../frontend/src/main/java/com/taticanalytics/frontend/client/AnalyticsApiConfig.java) und [`ApiTasks`](../../frontend/src/main/java/com/taticanalytics/frontend/concurrent/ApiTasks.java).

**Beobachte:**

- `AnalyticsApiClient` verwendet einen einzigen `java.net.http.HttpClient` wieder, setzt ausdrückliche Timeouts und wirft `ApiClientException` mit einer Klassifikation (`HTTP_ERROR`, `TIMEOUT`, `CONNECTION_ERROR` und weitere).
- Die Einstellungen werden in dieser Reihenfolge aufgelöst: JVM-Property, Umgebungsvariable, `application.properties`, eingebauter Standardwert. Verwende mit `mvn javafx:run` Umgebungsvariablen, weil das Plugin `-D`-Flags nicht an die JVM der Anwendung weitergibt.
- Die Aufrufe des Clients blockieren, deshalb führt `ApiTasks` sie in einem kleinen Daemon-Thread-Pool aus und liefert die Ergebnisse auf dem JavaFX-Thread zurück. Die Controller ignorieren Ergebnisse, wenn die zugehörige Ansicht oder Anfrage nicht mehr aktuell ist.
- Jede Ansicht ist in FXML definiert und hat eine eigene Controller-Klasse. `SceneManager` tauscht die Wurzel einer einzigen `Scene` aus.
- Das Frontend kopiert die Antwortformate in sein eigenes Paket `model`, statt vom Core abzuhängen.
- In `home.fxml` ist der Button zum Wiederholen anfangs ausgeblendet (`visible="false"`). `HomeController` zeigt ihn nur, wenn die Abfrage der Spielerliste fehlschlägt, und blendet ihn wieder aus, wenn eine neue Abfrage beginnt.

**Übung:** Starte die API auf Port 8080 (dem Standard des Clients) in Terminal A, vom Stammverzeichnis des Repositorys aus:

```powershell
mvn -f java_core/pom.xml spring-boot:run "-Dspring-boot.run.arguments=--server.address=127.0.0.1"
```

Starte in Terminal B das Fenster aus dem Verzeichnis `frontend`:

```powershell
cd frontend
mvn clean javafx:run
```

Folge dann dem Fehlerpfad, in dieser Reihenfolge:

1. Warte, bis die Spielerliste geladen ist. Wähle einen Spieler aus und klicke auf **Analisar jogador**. Die Analyseansicht öffnet sich.
2. Beende die API in Terminal A mit Strg+C.
3. Klicke auf **Voltar**, um zur Hauptansicht zurückzukehren. Die Ansicht startet eine neue Abfrage. Sie schlägt fehl, zeigt eine Meldung zum Verbindungsfehler, die mit „Não foi possível conectar ao servidor de análises“ beginnt, und zeigt den Button **Tentar novamente**.
4. Starte die API in Terminal A erneut. Klicke auf **Tentar novamente**. Die Spielerliste wird geladen, und der Button verschwindet.

Die obigen Beschriftungen sind die portugiesischen Texte der Ansicht. Ändere die Adresse der API mit der Umgebungsvariablen `TATICANALYTICS_API_BASE_URL`. Schließe am Ende das Fenster und beende die API. Kehre mit `cd ..` ins Stammverzeichnis des Repositorys zurück.

**Kontrollpunkt:** vom Stammverzeichnis des Repositorys aus:

```powershell
mvn -f frontend/pom.xml -B "-Dtest=AnalyticsApiClientTest,ApiErrorTranslatorTest,FieldTransformTest" test
```

### Schritt 13: Upload mit Fortschritt und Panel-Zustände

**Ziel:** den komplexesten Client-Code des Projekts nachvollziehen: eine Datei streamen, den Fortschritt melden und abbrechen.

**Lies:** [`MatchUploadController`](../../frontend/src/main/java/com/taticanalytics/frontend/controller/MatchUploadController.java), `uploadMatch` in [`AnalyticsApiClient`](../../frontend/src/main/java/com/taticanalytics/frontend/client/AnalyticsApiClient.java), [`MatchUploadBody`](../../frontend/src/main/java/com/taticanalytics/frontend/client/MatchUploadBody.java), [`TrackingFileValidator`](../../frontend/src/main/java/com/taticanalytics/frontend/client/TrackingFileValidator.java) und [`DataStateView`](../../frontend/src/main/java/com/taticanalytics/frontend/component/DataStateView.java). Das Verhalten ist im Frontend-README unter „Upload de partida“ und „Tela de envio de partida“ beschrieben.

```mermaid
sequenceDiagram
    participant U as MatchUploadController
    participant T as ApiTasks (Hintergrund-Thread)
    participant C as AnalyticsApiClient
    participant S as Core-API
    U->>T: submit(uploadMatch(file, progress))
    T->>C: uploadMatch
    C->>C: Datei lokal prüfen (Endung, Größe, JSON-Syntax, Struktur der obersten Ebene)
    C->>S: POST /matches (multipart, gestreamt durch MatchUploadBody)
    C-->>U: Fortschritts-Callbacks (an den Client übergebene Bytes)
    S->>S: v1-Daten parsen und validieren
    S-->>C: 201 mit matchId
    C-->>T: matchId
    T-->>U: Erfolg auf dem JavaFX-Thread
    U->>U: Dashboard für matchId öffnen
```

**Beobachte:**

- Vor jeder Anfrage prüft `TrackingFileValidator`, dass die Datei die Endung `.json` hat, eine reguläre Datei ist und höchstens 640 MiB groß ist. Er liest die JSON-Syntax und die Struktur der obersten Ebene: ein Objekt, das ein Array `frames` hat. Die Frames und die Entitäten prüft er nicht, denn das erledigt der Server. Er vergleicht außerdem Größe und Änderungszeit vor und nach dieser Prüfung.
- Wenn der HTTP-Client den Stream öffnet, prüft `MatchUploadBody` erneut, dass sich die Datei nicht geändert hat. Außerdem prüft er die Anzahl der Bytes, die beim Senden gelesen wurden.
- Der Fortschritt ergibt sich aus der Anzahl der Bytes, die an den HTTP-Client übergeben wurden. Das Erreichen von 100 % bedeutet nicht, dass der Server die Datei empfangen oder verarbeitet hat.
- Es gibt keine automatische Wiederholung. Nach einem Timeout oder einem Abbruch kann der Server die Partie trotzdem noch registrieren, und eine Wiederholung kann ein Duplikat erzeugen und eine ältere Partie verdrängen.
- `DataStateView` hat vier Zustände (`LOADING`, `CONTENT`, `EMPTY`, `ERROR`) und eine Aktion zum erneuten Laden. Die Panels verwenden die Komponente, um Fehler einheitlich anzuzeigen.
- Die Größenprüfung existiert, weil der `HttpClient` von JDK 17 mit einer `IOException` fehlschlagen kann, bevor er eine `413`-Antwort liest ([REST API](../README.md#rest-api)).

**Übung:** Lies die Client-Tests, die einen lokalen Stub-Server verwenden (`MatchUploadClientTest`, `MatchUploadFailureCasesTest`, `MatchUploadLocalFailureTest`), und liste die Fehlerfälle auf. Führe dann in einer grafischen Sitzung den Fenstertest der Upload-Ansicht aus.

**Kontrollpunkt:**

```powershell
mvn -f frontend/pom.xml -B "-Dtest=MatchUploadBodyTest,TrackingFileValidatorTest,MatchUploadClientTest,MatchUploadFailureCasesTest,MatchUploadLocalFailureTest" test
mvn -f frontend/pom.xml "-Dtest=MatchUploadViewIT" test
```

Der zweite Befehl öffnet ein Fenster gegen einen lokalen Stub. Führe ihn allein in einer grafischen Sitzung aus.

---

## Teil 3: Wie du dein eigenes Projekt beginnst

Mit diesem Plan baust du ein ähnliches Projekt in kleinen Schritten nach. Jeder Meilenstein lässt sich kompilieren und endet mit einem Test, den du selbst schreibst. Lege dein eigenes leeres Repository an. Schreibe zuerst deine eigene Version jedes Meilensteins und vergleiche sie dann mit den Dateien in der letzten Spalte. Nutze das Repository als Referenzlösung und kopiere keine Dateien, ohne sie zu lesen.

**Projekteinrichtung.** Wähle vor Meilenstein 1 die Build-Konfiguration selbst: ein Maven-Projekt mit `src/main/java` für den Code und `src/test/java` für die Tests, Java Release 17, JUnit 5 und eine Version des Maven-Surefire-Plugins, die JUnit-5-Tests ausführt. [`java_core/pom.xml`](../../java_core/pom.xml) zeigt eine funktionierende Wahl. Behalte die Beispielpartie als Testressource, damit jeder Meilenstein sie laden kann. Führe am Ende jedes Meilensteins `mvn test` aus. Jeder Meilenstein fügt mindestens einen Test hinzu, der die neue Grenze überquert (zum Beispiel von JSON-Text zu Frames oder von HTTP zum Service).

### Meilensteine

| # | Baue | Prüfe mit | Vergleiche mit |
| --- | --- | --- | --- |
| 1 | Das Maven-Projekt aus der obigen Einrichtung. Ein Modell mit `Entity`, `Player`, `Ball` und `FrameData`. | Ein Test, der einen Frame von Hand aufbaut und wieder ausliest. | [`FrameDataTest`](../../java_core/src/test/java/com/taticanalytics/model/FrameDataTest.java) |
| 2 | Ein Parser von einem Tracking-JSON-String zu einer Liste von Frames, über DTO-Records. Beginne mit dem [gültigen Beispiel](../reference/tracking-json-v1.md#valid-example) des v1-Vertrags. | Ein Test, der das Beispiel parst und die Anzahl der Entitäten prüft. | [`JsonFrameParser`](../../java_core/src/main/java/com/taticanalytics/io/JsonFrameParser.java), [`JsonFrameParserTest`](../../java_core/src/test/java/com/taticanalytics/io/JsonFrameParserTest.java) |
| 3 | Eingabevalidierung: ein fehlendes Pflichtfeld ablehnen, eine Entität weit außerhalb des Spielfelds verwerfen und kleine Überschreitungen begrenzen. | Ein Test pro Regel in [Validation on load](../README.md#validation-on-load-ta-76). | [`CoordinateSanitizerTest`](../../java_core/src/test/java/com/taticanalytics/validation/CoordinateSanitizerTest.java) |
| 4 | Eine erste Metrik: die Gesamtdistanz eines Spielers, direkt in einer Service-Klasse geschrieben. Wende die Kontinuitätsregel von Anfang an an. | Ein Test mit einer Partie aus zwei Frames und bekannter Distanz und ein zweiter Test mit einer Lücke in den Frame-IDs. | [`AnalyticsServiceTest`](../../java_core/src/test/java/com/taticanalytics/service/AnalyticsServiceTest.java) |
| 5 | Strategy. Lagere die Berechnung der Metrik so aus, dass der Aufruf über ein Interface erfolgt. Füge dann Höchstgeschwindigkeit, Heatmap und Ballbesitz als Strategien hinzu. Ballbesitz pro Spieler und pro Team sollen eine Klasse teilen. | Die alten Tests bestehen unverändert, und neue Tests rufen jede Strategie direkt auf. | [`service.strategy`](../../java_core/src/main/java/com/taticanalytics/service/strategy/) |
| 6 | Observer. Veröffentliche Wechsel des Ballbesitzes, ohne den Rückgabetyp der Berechnung zu ändern. | Ein Test mit einem aufzeichnenden Observer auf einer Partie mit bekanntem Wechsel des Ballbesitzes. | [`AnalyticsServicePossessionObserverTest`](../../java_core/src/test/java/com/taticanalytics/service/AnalyticsServicePossessionObserverTest.java) |
| 7 | Eine Spring-Boot-API mit `GET`-Endpunkten für die Metriken, validierten Query-Parametern und einem Fehler-Handler. Nimm einen Listen-Endpunkt wie `GET /players` auf, der die Spieler, den Ball und die Schiedsrichter einer Partie liefert. Ein Client kann dann nur die Einträge behalten, deren Typ `player` ist. | `@WebMvcTest`-Tests mit `MockMvc`, einschließlich eines `400`-Falls und des Listen-Endpunkts. | [`AnalyticsControllerTest`](../../java_core/src/test/java/com/taticanalytics/controller/AnalyticsControllerTest.java), [`AnalyticsEntityListingTest`](../../java_core/src/test/java/com/taticanalytics/controller/AnalyticsEntityListingTest.java) |
| 8 | Upload: ein Multipart-Endpunkt (Multipart ist das Format des HTTP-Bodys für den Datei-Upload), ein In-Memory-Speicher mit fester Kapazität, eingefrorene Frames und ein Parameter `matchId`. | Ein Integrationstest auf einem freien Port und ein Nebenläufigkeitstest, der einen Leser an einem bekannten Punkt anhält. | [`MatchUploadIntegrationTest`](../../java_core/src/test/java/com/taticanalytics/controller/MatchUploadIntegrationTest.java), [`MatchStoreConcurrencyTest`](../../java_core/src/test/java/com/taticanalytics/service/MatchStoreConcurrencyTest.java) |
| 9 | CI: ein Workflow, der die Tests bei Pull Requests ausführt. Du kannst ihn nach Meilenstein 1 hinzufügen und mit jedem Modul erweitern. Das Projekt verwendet unabhängige Jobs für den Core und das Frontend. | Ein Pull Request, der fehlschlägt, wenn ein Test fehlschlägt. | [`test.yml`](../../.github/workflows/test.yml) |
| 10 | Ein minimales JavaFX-Fenster mit einem HTTP-Client: Rufe beim Start den Listen-Endpunkt aus Meilenstein 7 außerhalb des UI-Threads auf und zeige die Einträge, deren Typ `player` ist. | Ein Client-Test gegen einen Stub-Server, der eine Liste mit einem Spieler, dem Ball und einem Schiedsrichter liefert, und ein manueller Lauf gegen deine API. | [`AnalyticsApiClientTest`](../../frontend/src/test/java/com/taticanalytics/frontend/client/AnalyticsApiClientTest.java), [`HomeController`](../../frontend/src/main/java/com/taticanalytics/frontend/controller/HomeController.java) |
| 11 | Ein Statistik-Panel und ein Heatmap-Panel, die die Endpunkte für Statistiken und Heatmap aufrufen, mit einer Zeichnung des Spielfelds und einer Transformation von Metern in Pixel. | Ein Unit-Test der Transformation, der die Ecken des Spielfelds prüft, und Client-Tests gegen einen Stub-Server, die den Pfad und die Query-Parameter jedes Panel-Aufrufs prüfen. | [`FieldTransformTest`](../../frontend/src/test/java/com/taticanalytics/frontend/component/FieldTransformTest.java) |
| 12 | Upload aus dem Fenster, mit lokalen Prüfungen, Fortschritt und Abbruch. | Tests für jeden lokalen Fehler (Dateityp, Größe, ungültiges JSON, geänderte Datei), für eine HTTP-Fehlerantwort und für einen abgebrochenen Upload. | [`TrackingFileValidatorTest`](../../frontend/src/test/java/com/taticanalytics/frontend/client/TrackingFileValidatorTest.java), [`MatchUploadBodyTest`](../../frontend/src/test/java/com/taticanalytics/frontend/client/MatchUploadBodyTest.java), [`MatchUploadClientTest`](../../frontend/src/test/java/com/taticanalytics/frontend/client/MatchUploadClientTest.java) |
| 13 | Zustände der Panels: Ladevorgang, Inhalt, kein Inhalt und Fehler mit erneuter Abfrage, in einer wiederverwendbaren Komponente. | Ein Fenstertest, der jeden Zustand durchläuft. | [`DataStateViewIT`](../../frontend/src/test/java/com/taticanalytics/frontend/component/DataStateViewIT.java) |
| 14 (optional) | Ein Python-Erzeuger. Definiere die Kalibrierung, exportiere das JSON und validiere es mit einem Skript, und gib es dann an deinen Core. | Unit-Tests mit synthetischen Daten und ein Lauf des Validators auf der exportierten Datei. | [`exporter.py`](../../cv_pipeline/src/exporter.py), [`validate_output.py`](../../cv_pipeline/src/validate_output.py) |
| 15 (optional) | Die Analyseklassen als zweites JAR paketieren und die Grenze in CI prüfen. | Ein Consumer, der nur mit diesem JAR im Classpath läuft. | [`CoreConsumer.java`](../../java_core/examples/core-consumer/CoreConsumer.java) |

Baue das Frontend nicht, bevor die API funktioniert, und baue die API nicht, bevor die Metriken Tests haben. So wird jede Schicht gegen die darunterliegende geprüft. Schreibe den Vertrag (Meilenstein 2), bevor die CV-Seite existiert, und verwende von Hand geschriebenes JSON, bis es einen Erzeuger gibt. So lassen sich der Java-Teil und der Python-Teil unabhängig voneinander entwickeln.

### Entscheidungen, die du übernehmen solltest

Zu jeder Entscheidung gibt es den Abschnitt der Dokumentation, der ihre Gründe und Kosten festhält.

- **Schreibe zuerst den Datenvertrag.** Die v1-Vereinbarung für das JSON hat es ermöglicht, dass sich der Python-Teil und der Java-Teil unabhängig bewegen. Siehe den [Vertrag](../README.md#tracking-json-v1-contract).
- **Lies das JSON in DTOs ein und überführe diese dann ins Domänenmodell.** Ein fehlender JSON-Wert darf nicht als Zahl null behandelt werden. Siehe [DTO](../README.md#data-transfer-object-dto).
- **Verwirf eine fehlerhafte Entität, nicht die Datei.** Eine einzelne fehlerhafte Messung sollte keine Partie ruinieren. Fehlt ein Pflichtfeld, ist der Datenvertrag verletzt und die Datei wird abgelehnt. Siehe [why discard](../README.md#validation-on-load-ta-76).
- **Eine Facade, viele Strategien.** Eine Metrik hinzuzufügen heißt, eine Klasse hinzuzufügen. Siehe [Strategy](../README.md#design-pattern-strategy-ta-77).
- **Rechne die Ballbesitzzeit dem vorherigen Ballbesitzer zu.** So vermeidest du, Zeit einem Spieler zu geben, der den Ball erst danach erhalten hat. Siehe [Temporal state](../README.md#temporal-state-avoiding-retroactive-attribution).
- **Veröffentliche unveränderliche Daten an gleichzeitige Leser.** Bauen, einfrieren, dann teilen. Siehe [`FrameData`](../README.md#framedata).
- **Halte Konstanten in einer Klasse.** Spielfeldgröße, Ballkontrollradius und Toleranzen stehen in `MatchConstants`.
- **Halte den Client unabhängig vom Servercode.** Das Frontend spricht HTTP und behält seine eigenen Antworttypen, sodass sich der Server intern ändern kann.
- **Schreibe die Entscheidung auf.** Das README des Java-Cores und der Architekturabschnitt halten fest, warum das Modul nicht aufgeteilt wurde und wann das erneut zu prüfen ist.

### Häufige Stolperfallen

| Stolperfalle | Was passiert ist | Lies |
| --- | --- | --- |
| Pixel statt Meter | Eine frühe Beispielpartie hatte Pixelkoordinaten. Die Heatmap blieb leer, und die Distanzen waren falsch. Es gab keine Fehlermeldung. | [Coordinate units](../README.md#coordinate-units-ta-43) |
| Fehlende Entitäten | Ein Spieler, der verdeckt ist oder das Bild verlässt, fehlt im Frame. Wiederhole oder interpoliere keine Positionen und behandle eine Lücke nicht als Stillstand. | [Contract](../README.md#tracking-json-v1-contract), [continuity](../README.md#frame-continuity-rule) |
| Frames, die nicht aufeinanderfolgen | In die Summen gehen nur Intervalle zwischen aufeinanderfolgenden Frame-IDs ein, wenn beide Frames den Status `IN_PLAY` haben. Eine Lücke senkt die Summen. | [Continuity rule](../README.md#frame-continuity-rule) |
| IDs | Der Ball hat 0, Spieler beginnen bei 1, Schiedsrichter beginnen bei 1000. Eine Spieler-ID, die 1000 erreicht, kann mit einem Schiedsrichter kollidieren, und der Exporter bricht ab. Eine nach einer Lücke wiederverwendete ID fügt zwei Spuren zu einem Spieler zusammen. | [Open gaps](../reference/tracking-json-v1.md#open-gaps-in-the-v1-agreement-ta-50) |
| Keine Re-Identifikation | Der Vertrag hat keine Regel, um Spuren zu verbinden. Wenn ein Erzeuger, der Objekte verfolgt, eines verliert, erhält das Objekt bei der Rückkehr eine neue ID, und die Metriken der beiden Spuren bleiben getrennt. Dieses Repository verfolgt Objekte noch nicht über Frames hinweg. | [Contract](../README.md#tracking-json-v1-contract) |
| Falsche Teamnummerierung | Ein Teamklassifikator kann 0 und 1 liefern, und der Vertrag verlangt 1 und 2. Die Umwandlung ist ausdrücklich (`--team-ids-zero-based`). | [Format agreement](../reference/tracking-json-v1.md#format-agreement-ta-50) |
| Geschwindigkeitsgrenzen nur in Python | Der Python-Validator lehnt mehr als 40 km/h für Spieler und Schiedsrichter und mehr als 100 km/h für den Ball (Standardwert) ab, sodass ein sehr harter Schuss einen direkten Export blockiert. | [Open gaps](../reference/tracking-json-v1.md#open-gaps-in-the-v1-agreement-ta-50) |
| Ränder der Heatmap | Eine Position genau auf dem fernen Rand wurde verworfen, und ein kleiner negativer Wert landete in Spalte 0, weil die Umwandlung in `int` zur Null hin abschneidet. | [`HeatmapGrid`](../README.md#heatmapgrid) |
| Standardwerte primitiver Typen | Eine fehlende Zahl, die in einen primitiven Typ gelesen wird, wird stillschweigend zu null. Verwende für Eingaben Wrapper-Typen. | [DTO](../README.md#data-transfer-object-dto) |
| Gemeinsamer veränderlicher Zustand | Ein Observer, der an einer gemeinsamen Strategie registriert ist, erhält die Ereignisse jeder Berechnung, sodass die Zeitleiste Berechnungen vermischt. Übergib stattdessen einen neuen Observer an einen Aufruf. | [Observing possession](../README.md#observing-possession-ta-83) |
| Richtung der Achsen | In den Tracking-Daten nimmt `y` nach unten hin zu. Ein kartesisches `y` wächst nach oben. Vermischst du sie, wird das Bild vertikal gespiegelt. | `FieldTransform` im [Frontend-README](../../frontend/README.md) (Abschnitt „Componente do campo“) |
| Zu große Uploads | Der Server kann die Verbindung nach dem Schreiben von `413` schließen, und der `HttpClient` von JDK 17 kann eine `IOException` auslösen, bevor er sie liest. Prüfe die Größe lokal. | [REST API](../README.md#rest-api) |
| Den UI-Thread blockieren | Die Aufrufe des Clients blockieren. Führe sie in Hintergrundaufgaben aus und ignoriere veraltete Ergebnisse. | [`ApiTasks`](../../frontend/src/main/java/com/taticanalytics/frontend/concurrent/ApiTasks.java) |
| Einen Upload wiederholen | Ein Timeout beweist nicht, dass der Server die Datei übersprungen hat, sodass eine automatische Wiederholung sie doppelt registrieren könnte. | Frontend-README, „Upload de partida“ |
| BOM im JSON | Der Validator lehnt UTF-8 mit BOM ab, und `Set-Content -Encoding utf8` in Windows PowerShell 5.1 schreibt eines. | [How to validate the example](../reference/tracking-json-v1.md#how-to-validate-the-example) |

---

## Glossar

Dieses Glossar ist auch die Begriffsreferenz für Übersetzungen. Die dritte Spalte sagt, was eine Übersetzung mit jedem Begriff macht. **Beibehalten** bedeutet, dass der Begriff ein Bezeichner, ein Dateiname, ein Wert, ein Produktname oder ein von der Software angezeigter Text ist. Eine Übersetzung behält ihn wie geschrieben. **Übersetzen** bedeutet, dass eine Übersetzung überall dieselbe feste Entsprechung für den Begriff verwendet. **Beibehalten und erklären** bedeutet, dass der englische Name im Fachgebiet üblich ist: Eine Übersetzung behält ihn und erklärt ihn einmal bei der ersten Verwendung. Eine Übersetzung ändert weder Code noch Befehle, Dateinamen, JSON-Schlüssel, Formeln, Testmeldungen oder die portugiesischen Texte der Oberfläche.

| Begriff | Bedeutung hier | Übersetzung |
| --- | --- | --- |
| Tracking-Daten (tracking data) | Positionen des Balls, der Spieler und der Schiedsrichter, Frame für Frame. | Übersetzen |
| Frame | Der Zustand des Spielfelds in einem Augenblick: eine `frame_id`, ein `timestamp` und die gesehenen Entitäten. | Übersetzen |
| Entität (entity) | Alles, was eine ID und eine Position hat: ein `Player`, `Referee` oder `Ball`. | In der Prosa übersetzen. `Entity` bleibt als Klassenname erhalten. |
| ID | Die Nummer, die eine Entität oder einen Frame identifiziert. Nur in Code und JSON als `id` geschrieben. | Übersetzen |
| Spielfeld (pitch) | Das Fußballfeld. Der Leitfaden sagt in der Prosa immer „Spielfeld“ und verwendet „Feld“ (field) nur in Bezeichnern wie `FieldCanvas`. | Übersetzen |
| Spielfeldkoordinaten (pitch coordinates) | `x` entlang der Länge (0 bis 105 m) und `y` entlang der Breite (0 bis 68 m), Ursprung links oben. | Übersetzen |
| Kalibrierung (calibration) | Eine Transformation von Videopixeln in Spielfeldmeter, aufgebaut aus bekannten Referenzpunkten. | Übersetzen |
| Homographie (homography) | Die 3×3-Matrix, die Punkte zwischen zwei Ansichten einer Ebene abbildet, etwa einem Bild und dem Spielfeld. | Übersetzen |
| Fußpunkt (foot point) | Die untere Mitte einer Erkennungsbox, verwendet als Position eines Spielers. | Übersetzen |
| Erkennung (detection) | Objekte in einem Video-Frame finden. | Übersetzen |
| Spur (track) | Die Folge der Positionen eines Objekts über Frames hinweg. | Übersetzen |
| Re-Identifikation (re-identification) | Erkennen, dass eine neue Spur zu einem bereits erfassten Objekt gehört. | Übersetzen |
| Beobachtung (observation) | Ein vorbereiteter Datensatz eines Objekts in einem Frame, in Metern, der dem Exporter übergeben wird. | Übersetzen |
| Erzeuger (producer) | Ein Programm, das Tracking-JSON schreibt, etwa die CV-Pipeline. | Übersetzen |
| Ballbesitz (possession) | Als Ballbesitzer gilt der Spieler, der dem Ball innerhalb des vorgegebenen Radius am nächsten ist. Die Zeit wird dem vorherigen Ballbesitzer zugerechnet. | Übersetzen |
| Heatmap | Ein Raster der aufsummierten Zeit, die in jeder Zelle des Spielfelds verbracht wurde. | Beibehalten und erklären |
| Kontinuitätsregel (continuity rule) | Metriken werden nur über aufeinanderfolgende Frames summiert, wenn beide den Status `IN_PLAY` haben. | Übersetzen |
| Metrik (metric) | Ein aus Frames berechneter Wert, etwa Distanz, Geschwindigkeit, Ballbesitz oder eine Heatmap. | Übersetzen |
| `IN_PLAY`, `OUT_OF_PLAY`, `HALF_TIME` | Werte von `GameStatus` für einen Frame. | Beibehalten |
| Strategy | Ein Muster, das austauschbare Algorithmen hinter ein Interface stellt. | Beibehalten und erklären |
| Observer | Ein Muster, bei dem ein Subjekt Abonnenten über Ereignisse benachrichtigt. | Beibehalten und erklären |
| DTO | Ein einfaches Objekt, das die Form der Eingabedaten spiegelt, bevor sie zu einem Domänenobjekt werden. | Beibehalten und erklären |
| Facade | Eine Klasse (`AnalyticsService`), die mehrere zusammenarbeitende Komponenten hinter einfachen Methoden verbirgt. | Beibehalten und erklären |
| Einfrieren (freeze) | Einen Frame und seine Entitäten schreibgeschützt machen, bevor sie zwischen Threads geteilt werden. | In der Prosa übersetzen. `freeze()` bleibt erhalten. |
| Upload / hochladen | Eine Tracking-Datei an die API senden. | Übersetzen |
| Verdrängung (eviction) | Die älteste hochgeladene Partie entfernen, wenn der Speicher voll ist. | Übersetzen |
| `matchId` | Die UUID, die die API für eine hochgeladene Partie zurückgibt. | Beibehalten |
| Multipart | Das Format des HTTP-Bodys, das für den Upload einer Datei verwendet wird. | Beibehalten und erklären |
| FXML | Ein XML-Format zur Beschreibung von JavaFX-Ansichten. | Beibehalten |
| Ansicht und Panel (screen and panel) | Eine Ansicht füllt das gesamte Fenster aus. Ein Panel ist ein Teil einer Ansicht. | Übersetzen |
| Kontrollpunkt (checkpoint) | Der Befehl am Ende eines Schritts, der prüft, ob du ihn verstanden hast. | Übersetzen |
| Meilenstein (milestone) | Eine Etappe der Build-Roadmap in Teil 3. | Übersetzen |
| Temporärer Test (temporary test) | Eine Testdatei, die du für eine Übung anlegst und danach löschst. | Übersetzen |
| Stub-Server (stub server) | Ein kleiner lokaler Server, der feste Antworten gibt und in Client-Tests verwendet wird. | Übersetzen |
| JavaFX Application Thread | Der einzige Thread, der die sichtbare Oberfläche ändern darf. | Beibehalten |
| Bean | Ein Objekt, das Spring erzeugt und verbindet. | Beibehalten und erklären |
| CORS | Die Browserregel, die begrenzt, welche Seiten eine API von einer anderen Origin aus aufrufen dürfen. | Beibehalten und erklären |
| CI | Continuous Integration: Tests laufen bei jedem Pull Request automatisch. | Beibehalten und erklären |

## Offizielle Referenzen

Nur offizielle Quellen. Seiten von Projekten mit vielen Versionen sind als Hauptseite des Projekts angegeben.

**Java und Build**

- [Java-SE-17-Dokumentation](https://docs.oracle.com/en/java/javase/17/) und [dev.java](https://dev.java/)
- [Apache Maven](https://maven.apache.org/guides/)
- [Benutzerhandbuch von JUnit 5.10.2](https://docs.junit.org/5.10.2/user-guide/), die vom Frontend verwendete Version
- [Jackson](https://github.com/FasterXML/jackson)

**Spring und Web**

- [Spring Boot](https://spring.io/projects/spring-boot)
- [HTTP-Semantik (RFC 9110)](https://www.rfc-editor.org/rfc/rfc9110.html)
- [JSON (RFC 8259)](https://www.rfc-editor.org/rfc/rfc8259)

**JavaFX**

- [OpenJFX](https://openjfx.io/)
- [Scene Builder](https://gluonhq.com/products/scene-builder/)

**Python und Computer Vision**

- [Python-Dokumentation](https://docs.python.org/3/), einschließlich des [Moduls `unittest`](https://docs.python.org/3/library/unittest.html)
- [OpenCV-Dokumentation](https://docs.opencv.org/)
- [Ultralytics-Dokumentation](https://docs.ultralytics.com/)

**Werkzeuge**

- [Git-Dokumentation](https://git-scm.com/doc)
- [GitHub-Actions-Dokumentation](https://docs.github.com/en/actions)
- [Mermaid](https://mermaid.js.org/)

**Fußball**

- [IFAB Laws of the Game, das Spielfeld](https://www.theifab.com/laws/latest/the-field-of-play/), vom Frontend für die Zeichnung des Spielfelds verwendet.

## Was das Projekt noch nicht leistet

Dieser Leitfaden verspricht nichts, was über diese Liste hinausgeht. Prüfe die Abschnitte [Current Limitations](../README.md#current-limitations) und [Roadmap](../README.md#roadmap) auf Aktualisierungen.

- **Kein durchgängiger Weg von Video zu JSON.** Die CV-Pipeline verfolgt noch keine Entitäten über Frames hinweg und klassifiziert noch keine Teams. Die Erkennung arbeitet auf einem einzelnen Frame, und der Exporter nimmt Beobachtungen, die du vorbereitest. Die Qualität der Erkennung auf echtem Material hat bekannte Lücken, etwa übersehene Spieler und Erkennungen außerhalb des Spielfelds.
- **Kamerabewegungen werden nicht berücksichtigt.** Die Kalibrierung wird aus einem Keyframe erstellt. Das Verfolgen der Kamerabewegung ist geplant.
- **Keine Authentifizierung und keine Persistenz.** Hochgeladene Partien liegen im Speicher (4 pro Instanz) und verschwinden beim Neustart. Führe die API auf `127.0.0.1` aus.
- **Kein Endpunkt zum Herunterladen.** Der CSV-Export existiert nur in der Konsolenanwendung.
- **Der Halbzeitstatus kann im Upload nicht übermittelt werden.** Das v1-Schema hat keine Möglichkeit, `HALF_TIME` zu übermitteln, und die Erkennung des Zustands „Ball nicht im Spiel“ arbeitet nur näherungsweise und ist standardmäßig ausgeschaltet.
- **Nicht als Bibliothek veröffentlicht.** Das Core-JAR ist ein `1.0-SNAPSHOT` ohne Kompatibilitätsversprechen und ohne Remote-Repository.
- **Das Frontend ist unvollständig.** Die Panels zum Ballbesitz und das Distanzranking existieren als Komponenten, sind aber über die Navigation nicht erreichbar. Die Ansichten zeigen portugiesischen Text, und die Fenstertests brauchen eine grafische Sitzung.
- **Der v1-Vertrag hat offene Lücken.** Beispiele sind die Geschwindigkeitsgrenze für den Ball, ID-Kollisionen, Spieler mit unbekanntem Team und die Wiederverwendung einer ID nach einer Lücke.
- **Kein Tracking und keine Re-Identifikation.** Objekte werden nicht über Frames hinweg verfolgt. Wenn ein Erzeuger Spuren liefert und eine verliert, kehrt das Objekt mit einer neuen ID zurück.
- **Keine Erkennung von Spielereignissen.** Das Projekt erkennt keine Pässe, Schüsse oder andere Ereignisse aus dem Video. Der Observer meldet Wechsel des Ballbesitzes, die der Core aus Positionen berechnet, und die Erkennung des Zustands „Ball nicht im Spiel“ ist optional und arbeitet nur näherungsweise.
- **Die Übersetzungen folgen dem englischen Text.** Die Fassungen auf Portugiesisch (Brasilien), Spanisch, Italienisch, Deutsch, Französisch und Arabisch sind Übersetzungen dieser englischen Fassung. Wenn sie abweichen, ist der englische Text die Referenz.
