# TaticAnalytics Study Guide

**Language:** English · [Português (Brasil)](study-guide.pt-BR.md) · [Español](study-guide.es.md) · [Italiano](study-guide.it.md) · [Deutsch](study-guide.de.md) · [Français](study-guide.fr.md) · [العربية](study-guide.ar.md) · [All languages](README.md)

[Documentation index](../README.md) · [Project README](../../README.md)

TaticAnalytics turns football tracking data into player distance and top speed, ball possession, and heatmaps. This guide uses it as a reference project for learning. It tells you where to study, how to study, and how to start building a project like it.

## Table of Contents

- [Who this guide is for](#who-this-guide-is-for)
- [Part 1: Where to study](#part-1-where-to-study)
  - [The three parts](#the-three-parts)
  - [How data flows](#how-data-flows)
  - [Java core map](#java-core-map)
  - [Frontend map](#frontend-map)
  - [CV pipeline map](#cv-pipeline-map)
  - [Where each topic lives in docs/README.md](#where-each-topic-lives-in-docsreadmemd)
- [Part 2: How to study](#part-2-how-to-study)
  - [Step 0: Run it](#step-0-run-it)
  - [Step 1: The tracking JSON v1 contract](#step-1-the-tracking-json-v1-contract)
  - [Step 2: The domain model and immutability](#step-2-the-domain-model-and-immutability)
  - [Step 3: Loading and validating input](#step-3-loading-and-validating-input)
  - [Step 4: A first metric and the continuity rule](#step-4-a-first-metric-and-the-continuity-rule)
  - [Step 5: The Strategy pattern](#step-5-the-strategy-pattern)
  - [Step 6: The Observer pattern](#step-6-the-observer-pattern)
  - [Step 7: The REST API, dependency injection, and error handling](#step-7-the-rest-api-dependency-injection-and-error-handling)
  - [Step 8: Uploads, concurrency, and frozen matches](#step-8-uploads-concurrency-and-frozen-matches)
  - [Step 9: Tests and continuous integration](#step-9-tests-and-continuous-integration)
  - [Step 10: The core as a JAR](#step-10-the-core-as-a-jar)
  - [Step 11: The CV pipeline](#step-11-the-cv-pipeline)
  - [Step 12: The JavaFX frontend and its HTTP client](#step-12-the-javafx-frontend-and-its-http-client)
  - [Step 13: Upload with progress and panel states](#step-13-upload-with-progress-and-panel-states)
- [Part 3: How to start building](#part-3-how-to-start-building)
  - [Milestones](#milestones)
  - [Decisions worth copying](#decisions-worth-copying)
  - [Common pitfalls](#common-pitfalls)
- [Glossary](#glossary)
- [Official references](#official-references)
- [What the project does not do yet](#what-the-project-does-not-do-yet)

## Who this guide is for

You want to learn by reading and running a real, small, multi-language project, and then build your own version.

**You should know:**

- Basic Java: classes, interfaces, generics, collections, and records. Java 17 is the project baseline.
- Basic Python: functions, modules, and running a script.
- Git: clone, branch, and commit.
- What HTTP and JSON are: a request, a status code, and a JSON object.

**You do not need to know:**

- Football analytics or computer vision. The Java core and the frontend work on numbers in meters, and the guide explains each term as it appears.
- Spring or JavaFX beforehand. The guide points to the relevant lines and to the official documentation.
- Machine learning. The CV pipeline is covered as a producer of JSON, and you can study the rest without running it.

**Tools:** JDK 17, Maven 3.9, Git, and Python 3.12. Python is used in [Step 1](#step-1-the-tracking-json-v1-contract), [Step 4](#step-4-a-first-metric-and-the-continuity-rule), [Step 9](#step-9-tests-and-continuous-integration), and [Step 11](#step-11-the-cv-pipeline), so install it before you start. Steps that open JavaFX windows need a graphical session.

**How to use it.** Do [Part 1](#part-1-where-to-study) once, then follow the steps of [Part 2](#part-2-how-to-study) in order. Each step has the same shape: a goal, what to read, what to observe, an exercise, and a checkpoint, which is a command you run. Part 3 is for when you want to build.

**Conventions for commands:**

- Run every command from the repository root, unless the text before the block names another directory. Maven commands use `-f` with the path of a `pom.xml` file, so you do not need to change directory.
- Examples use PowerShell syntax and give the macOS and Linux command where it differs.
- Quote Maven `-D` arguments, as the project documentation does, so PowerShell passes them intact.
- The Python command is `python` in the examples. On Windows, `py -3.12` starts Python 3.12 if `python` is not available. On macOS and Linux, use `python3`.
- Some steps use two terminals. Terminal A runs the API and stays open. Terminal B runs the other commands. Stop the API with Ctrl+C when a step says so.

The guide describes the repository as it is. It cites the project documentation instead of copying it, so keep [`docs/README.md`](../README.md) open while you read.

---

## Part 1: Where to study

### The three parts

| Part | Language | Folder | What it does |
| --- | --- | --- | --- |
| CV pipeline | Python 3.12 | [`cv_pipeline/`](../../cv_pipeline/) | Inspects video, calibrates the pitch (pixels to meters), detects objects in one frame, exports and validates tracking JSON. |
| Java core | Java 17, Spring Boot | [`java_core/`](../../java_core/) | Reads tracking JSON, calculates the metrics, and serves them over a REST API. It also has a console entry point. |
| Frontend | Java 17, JavaFX 21 | [`frontend/`](../../frontend/) | Desktop client of the REST API: player list, stats, heatmap, and match upload. |

Each part is a separate project with its own build. The only things they share are the JSON contract and the HTTP API. The reason is recorded in the [frontend architecture decision](../README.md#frontend-architecture-decision-ta-87).

### How data flows

```mermaid
flowchart LR
    V[Video] --> CV["cv_pipeline (Python): calibration and detection in one frame"]
    CV -. "observations prepared manually, in meters" .-> OBS["Observations"]
    OBS --> EXP["exporter.py and validate_output.py"]
    EXP --> J["Tracking JSON v1"]
    J --> P["JsonFrameParser"]
    subgraph core ["java_core"]
        P --> F["List of FrameData"]
        F --> A["AnalyticsService + strategies"]
        A --> C["AnalyticsController (REST)"]
    end
    C -->|HTTP and JSON| UI["frontend (JavaFX)"]
    UI -->|"upload (multipart)"| C
```

The path from video to JSON is only partly automated today, and the dotted arrow in the diagram marks the manual step. The CV pipeline can calibrate the pitch and detect objects in a single frame. It can export and validate JSON, but from observations that you prepare yourself. Tracking across frames and team classification are not built yet (see [the limits](#what-the-project-does-not-do-yet)). The repository ships a [sample match](../../java_core/src/main/resources/tracking_sample.json) so you can study everything downstream without any video. The detailed flow is in [Data Flow](../README.md#data-flow) and the [Architecture](../README.md#architecture) section.

### Java core map

Packages are under [`java_core/src/main/java/com/taticanalytics/`](../../java_core/src/main/java/com/taticanalytics/). The package roles are in the [Class Guide](../README.md#class-guide).

| Package | Start with | Why |
| --- | --- | --- |
| `model` | [`Entity`](../../java_core/src/main/java/com/taticanalytics/model/Entity.java), [`Player`](../../java_core/src/main/java/com/taticanalytics/model/Player.java), [`Ball`](../../java_core/src/main/java/com/taticanalytics/model/Ball.java), [`Referee`](../../java_core/src/main/java/com/taticanalytics/model/Referee.java), [`FrameData`](../../java_core/src/main/java/com/taticanalytics/model/FrameData.java), [`GameStatus`](../../java_core/src/main/java/com/taticanalytics/model/GameStatus.java) | The vocabulary of the whole project. Also the outputs [`PlayerStats`](../../java_core/src/main/java/com/taticanalytics/model/PlayerStats.java), [`HeatmapGrid`](../../java_core/src/main/java/com/taticanalytics/model/HeatmapGrid.java), and [`TrackedEntitySummary`](../../java_core/src/main/java/com/taticanalytics/model/TrackedEntitySummary.java). |
| `io` and `io.dto` | [`JsonFrameParser`](../../java_core/src/main/java/com/taticanalytics/io/JsonFrameParser.java), [`TrackingFileDTO`](../../java_core/src/main/java/com/taticanalytics/io/dto/TrackingFileDTO.java), [`FrameDataDTO`](../../java_core/src/main/java/com/taticanalytics/io/dto/FrameDataDTO.java), [`EntityDTO`](../../java_core/src/main/java/com/taticanalytics/io/dto/EntityDTO.java), [`InvalidTrackingDataException`](../../java_core/src/main/java/com/taticanalytics/io/InvalidTrackingDataException.java) | The one reader of tracking JSON, used by the console and the API. Also [`GameStatusClassifier`](../../java_core/src/main/java/com/taticanalytics/io/GameStatusClassifier.java) and [`ExportService`](../../java_core/src/main/java/com/taticanalytics/io/ExportService.java). |
| `validation` | [`CoordinateValidator`](../../java_core/src/main/java/com/taticanalytics/validation/CoordinateValidator.java), [`CoordinateSanitizer`](../../java_core/src/main/java/com/taticanalytics/validation/CoordinateSanitizer.java), [`FrameIntegrityChecker`](../../java_core/src/main/java/com/taticanalytics/validation/FrameIntegrityChecker.java), [`CoordinateStatus`](../../java_core/src/main/java/com/taticanalytics/validation/CoordinateStatus.java) | What the core does with bad input: keep, clamp, or discard. |
| `service` | [`AnalyticsService`](../../java_core/src/main/java/com/taticanalytics/service/AnalyticsService.java), [`MatchStore`](../../java_core/src/main/java/com/taticanalytics/service/MatchStore.java) | The facade that the console and the API call, and the in-memory store of matches. |
| `service.strategy` | [`MetricCalculationStrategy`](../../java_core/src/main/java/com/taticanalytics/service/strategy/MetricCalculationStrategy.java), [`MetricParams`](../../java_core/src/main/java/com/taticanalytics/service/strategy/MetricParams.java), [`DistanceSpeedStrategy`](../../java_core/src/main/java/com/taticanalytics/service/strategy/DistanceSpeedStrategy.java), [`PossessionStrategy`](../../java_core/src/main/java/com/taticanalytics/service/strategy/PossessionStrategy.java), [`HeatmapStrategy`](../../java_core/src/main/java/com/taticanalytics/service/strategy/HeatmapStrategy.java) | The metric algorithms. |
| `service.event` | [`PossessionObserver`](../../java_core/src/main/java/com/taticanalytics/service/event/PossessionObserver.java), [`PossessionChangeEvent`](../../java_core/src/main/java/com/taticanalytics/service/event/PossessionChangeEvent.java), [`PossessionTimelineObserver`](../../java_core/src/main/java/com/taticanalytics/service/event/PossessionTimelineObserver.java) | The Observer pattern. |
| `controller`, `config`, `exception` | [`AnalyticsController`](../../java_core/src/main/java/com/taticanalytics/controller/AnalyticsController.java), [`WebConfig`](../../java_core/src/main/java/com/taticanalytics/config/WebConfig.java), [`GlobalExceptionHandler`](../../java_core/src/main/java/com/taticanalytics/exception/GlobalExceptionHandler.java) | The HTTP surface, CORS, and error responses. |
| `util` | [`MatchConstants`](../../java_core/src/main/java/com/taticanalytics/util/MatchConstants.java), [`LogSanitizer`](../../java_core/src/main/java/com/taticanalytics/util/LogSanitizer.java) | Pitch size and thresholds in one place, and safe logging of untrusted text. |
| root | [`Main`](../../java_core/src/main/java/com/taticanalytics/Main.java), [`Application`](../../java_core/src/main/java/com/taticanalytics/Application.java) | The console entry point and the Spring Boot entry point. |

Tests mirror these packages under [`java_core/src/test/java/com/taticanalytics/`](../../java_core/src/test/java/com/taticanalytics/).

### Frontend map

Packages are under [`frontend/src/main/java/com/taticanalytics/frontend/`](../../frontend/src/main/java/com/taticanalytics/frontend/). The [frontend README](../../frontend/README.md) is in Portuguese; this table is the English summary.

| Package | Start with | Why |
| --- | --- | --- |
| `app` | [`TaticAnalyticsApplication`](../../frontend/src/main/java/com/taticanalytics/frontend/app/TaticAnalyticsApplication.java), [`SceneManager`](../../frontend/src/main/java/com/taticanalytics/frontend/app/SceneManager.java) | The JavaFX entry point, and the object that swaps the FXML screen and owns the shared HTTP client. |
| `client` | [`AnalyticsApiClient`](../../frontend/src/main/java/com/taticanalytics/frontend/client/AnalyticsApiClient.java), [`AnalyticsApiConfig`](../../frontend/src/main/java/com/taticanalytics/frontend/client/AnalyticsApiConfig.java), [`ApiClientException`](../../frontend/src/main/java/com/taticanalytics/frontend/client/ApiClientException.java), [`ApiErrorTranslator`](../../frontend/src/main/java/com/taticanalytics/frontend/client/ApiErrorTranslator.java) | The HTTP client, its configuration, and how failures become user messages. |
| `client` (upload) | [`MatchUploadBody`](../../frontend/src/main/java/com/taticanalytics/frontend/client/MatchUploadBody.java), [`TrackingFileValidator`](../../frontend/src/main/java/com/taticanalytics/frontend/client/TrackingFileValidator.java), [`UploadProgress`](../../frontend/src/main/java/com/taticanalytics/frontend/client/UploadProgress.java), [`UploadValidationException`](../../frontend/src/main/java/com/taticanalytics/frontend/client/UploadValidationException.java) | Streaming a file with progress, and checking it locally first. |
| `concurrent` | [`ApiTasks`](../../frontend/src/main/java/com/taticanalytics/frontend/concurrent/ApiTasks.java) | Runs blocking HTTP calls off the JavaFX thread and delivers results back on it. |
| `controller` | [`HomeController`](../../frontend/src/main/java/com/taticanalytics/frontend/controller/HomeController.java), [`PlayerAnalysisController`](../../frontend/src/main/java/com/taticanalytics/frontend/controller/PlayerAnalysisController.java), [`PlayerStatsController`](../../frontend/src/main/java/com/taticanalytics/frontend/controller/PlayerStatsController.java), [`MatchUploadController`](../../frontend/src/main/java/com/taticanalytics/frontend/controller/MatchUploadController.java) | One controller per screen or panel. |
| `component` | [`DataStateView`](../../frontend/src/main/java/com/taticanalytics/frontend/component/DataStateView.java), [`FieldCanvas`](../../frontend/src/main/java/com/taticanalytics/frontend/component/FieldCanvas.java), [`FieldTransform`](../../frontend/src/main/java/com/taticanalytics/frontend/component/FieldTransform.java), [`PlayerHeatmapView`](../../frontend/src/main/java/com/taticanalytics/frontend/component/PlayerHeatmapView.java) | Loading, content, empty, and error states; the pitch drawing; and the meters-to-pixels conversion. |
| `model` | [`PlayerStats`](../../frontend/src/main/java/com/taticanalytics/frontend/model/PlayerStats.java), [`HeatmapGrid`](../../frontend/src/main/java/com/taticanalytics/frontend/model/HeatmapGrid.java) | The frontend's own copies of the API's response shapes. |
| `ranking` | [`DistanceRanking`](../../frontend/src/main/java/com/taticanalytics/frontend/ranking/DistanceRanking.java), [`RankingLoader`](../../frontend/src/main/java/com/taticanalytics/frontend/ranking/RankingLoader.java) | A reusable panel that is not reachable from the navigation yet. |

Screens are FXML files in [`frontend/src/main/resources/fxml/`](../../frontend/src/main/resources/fxml/), for example [`home.fxml`](../../frontend/src/main/resources/fxml/home.fxml) and [`match-upload.fxml`](../../frontend/src/main/resources/fxml/match-upload.fxml). The text shown to the user is in Portuguese (Brazil).

### CV pipeline map

Source files are in [`cv_pipeline/src/`](../../cv_pipeline/src/). The [CV pipeline README](../../cv_pipeline/README.md) is in Portuguese.

| File | Role |
| --- | --- |
| [`main.py`](../../cv_pipeline/src/main.py) | Inspects a video and its metadata. |
| [`field_model.py`](../../cv_pipeline/src/field_model.py), [`calibration.py`](../../cv_pipeline/src/calibration.py), [`calibrate_click.py`](../../cv_pipeline/src/calibrate_click.py) | The pitch model with named reference points, the pixel-to-meter transform, and the click tool that builds it. |
| [`detect_frame.py`](../../cv_pipeline/src/detect_frame.py), [`compare_models.py`](../../cv_pipeline/src/compare_models.py) | Object detection on a single frame, and a comparison of detection models. |
| [`exporter.py`](../../cv_pipeline/src/exporter.py) | Writes the tracking JSON. This is the boundary with the Java core. |
| [`validate_output.py`](../../cv_pipeline/src/validate_output.py) | Checks a JSON file against the producer side of the contract. |

Tests are in [`cv_pipeline/tests/`](../../cv_pipeline/tests/).

### Where each topic lives in docs/README.md

| Topic | Section |
| --- | --- |
| The input file format | [Tracking JSON v1 contract](../README.md#tracking-json-v1-contract) |
| Meters, never pixels | [Coordinate units](../README.md#coordinate-units-ta-43) |
| What the loader accepts, clamps, and discards | [Validation on load](../README.md#validation-on-load-ta-76) |
| Which frame pairs count in the totals | [Frame continuity rule](../README.md#frame-continuity-rule) |
| In play and out of play | [Game status inference](../README.md#game-status-inference-ta-84) |
| Strategy and Observer, with diagrams | [Strategy](../README.md#design-pattern-strategy-ta-77), [Observer](../README.md#observer-pattern-ta-78) |
| Other patterns | [DTO](../README.md#data-transfer-object-dto), [informal factory](../README.md#entity-selection-informal-factory), [immutable objects](../README.md#immutable-objects), [dependency injection](../README.md#dependency-injection), [centralized error handling](../README.md#centralized-error-handling) |
| Domain classes | [Domain Model](../README.md#domain-model) and [`FrameData`](../README.md#framedata) |
| Endpoints, parameters, and error table | [REST API](../README.md#rest-api) |
| Upload storage and concurrency | [`MatchStore`](../README.md#matchstore-ta-81) and [Observing possession](../README.md#observing-possession-ta-83) |
| Commands and tests | [Running the Project](../README.md#running-the-project) and [Tests](../README.md#tests) |
| Metric formulas | [Algorithms / Implementation Notes](../README.md#algorithms--implementation-notes) |
| Known limits | [Current Limitations](../README.md#current-limitations) |

---

## Part 2: How to study

Work through the steps in order. Do not skip the checkpoints: they are what shows you understood the step. If a command fails, read the failure before changing anything, because several tests print the rule that was broken.

### Step 0: Run it

**Goal:** see the Java core work before reading it.

**Read:** the [project README](../../README.md) sections Getting Started and Usage, and [Running the Project](../README.md#running-the-project).

**Observe:** the console output lists frames, per-player stats, possession totals, and a possession timeline. The API serves the same engine over HTTP.

**Exercise:** run the console application, then start the API and ask for one player's stats. Console, from the repository root:

```powershell
mvn -f java_core/pom.xml test
mvn -f java_core/pom.xml compile exec:java "-Dexec.mainClass=com.taticanalytics.Main"
```

Then start the API in terminal A and leave it running:

```powershell
mvn -f java_core/pom.xml spring-boot:run "-Dspring-boot.run.arguments=--server.address=127.0.0.1 --server.port=18081"
```

Open terminal B at the repository root and query the API. Use `curl.exe` on PowerShell, because plain `curl` is an alias of another command there. On macOS and Linux, use `curl`.

```powershell
curl.exe http://127.0.0.1:18081/api/v1/analytics/player/7/stats
```

Keep terminal A open for the next steps. Stop it with Ctrl+C at the end of [Step 8](#step-8-uploads-concurrency-and-frozen-matches), or earlier if a step tells you to restart it.

**Checkpoint:** `mvn test` ends with `BUILD SUCCESS`, and the request returns a JSON object with `totalDistance` (meters), `maxSpeed` (m/s), and `maxSpeedKmh`, the fields of [`PlayerStats`](../../java_core/src/main/java/com/taticanalytics/model/PlayerStats.java). For player 7 of the sample, `totalDistance` is about `1.993929`.

### Step 1: The tracking JSON v1 contract

**Goal:** know the input format well enough to write a valid file by hand.

**Read:** the [Tracking JSON v1 contract](../README.md#tracking-json-v1-contract) in `docs/README.md`, the longer [format agreement and open gaps](../reference/tracking-json-v1.md#tracking-json-v1-contract) in the root README, and the bundled [`tracking_sample.json`](../../java_core/src/main/resources/tracking_sample.json).

**Observe:**

- Coordinates are in meters on a 105 by 68 m pitch, with the origin at the top-left corner and `y` growing downward.
- `frame_id` starts at 1 and has no gaps, and `timestamp` is `round(frame_id / frame_rate, 3)` in seconds.
- The ball ID is 0, player IDs start at 1, referee IDs start at 1000, and `team_id` is 1 or 2 for players and `null` otherwise.
- Format rule: an entity that is not seen is left out of the frame. A producer must not repeat or interpolate its position. The Python validator reports a warning, not an error, when an entity repeats its previous position in consecutive frames.

**Exercise:** make a copy of the sample with a pixel-scale `x`, and run the Python validator on both files. First save this script as `edit_sample.py` in a temporary folder outside the repository. It also serves [Step 4](#step-4-a-first-metric-and-the-continuity-rule).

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

The script writes UTF-8 without a byte order mark, which the validator requires. Then run these commands from the repository root. PowerShell:

```powershell
$work = Join-Path ([System.IO.Path]::GetTempPath()) "tatic-study"
New-Item -ItemType Directory -Force $work | Out-Null
# Save edit_sample.py in $work, then:
python "$work/edit_sample.py" pixel java_core/src/main/resources/tracking_sample.json "$work/pixel.json"
python cv_pipeline/src/validate_output.py java_core/src/main/resources/tracking_sample.json
python cv_pipeline/src/validate_output.py "$work/pixel.json"
```

On macOS and Linux, use `python3`:

```bash
work="${TMPDIR:-/tmp}/tatic-study"
mkdir -p "$work"
# Save edit_sample.py in "$work", then:
python3 "$work/edit_sample.py" pixel java_core/src/main/resources/tracking_sample.json "$work/pixel.json"
python3 cv_pipeline/src/validate_output.py java_core/src/main/resources/tracking_sample.json
python3 cv_pipeline/src/validate_output.py "$work/pixel.json"
```

**Checkpoint:** the sample prints `Tracking JSON validation: VALID` (with one `quality.repeated_position` warning) and exits with code `0`. Your edited copy prints `Tracking JSON validation: INVALID`, reports `entity.x_bounds`, and exits with code `1`. Read the exit code with `$LASTEXITCODE` on PowerShell or `$?` on macOS and Linux. Now read why the Java side behaves differently with the same file in [Step 3](#step-3-loading-and-validating-input).

### Step 2: The domain model and immutability

**Goal:** understand the classes every other class passes around.

**Read:** [Domain Model](../README.md#domain-model), then [`Entity`](../../java_core/src/main/java/com/taticanalytics/model/Entity.java), [`Player`](../../java_core/src/main/java/com/taticanalytics/model/Player.java), [`FrameData`](../../java_core/src/main/java/com/taticanalytics/model/FrameData.java), and [`HeatmapGrid`](../../java_core/src/main/java/com/taticanalytics/model/HeatmapGrid.java). Then read [Immutable objects](../README.md#immutable-objects) and the [`FrameData` notes](../README.md#framedata).

**Observe:**

- `Entity` is abstract, and `Player`, `Ball`, and `Referee` extend it.
- A `FrameData` is built, then frozen with `freeze()`. After that, the setters of `FrameData`, `Entity`, and `Player` throw `UnsupportedOperationException`. Freezing does not synchronize threads: the frame must also be published to other threads in a safe way, as `MatchStore` does in [Step 8](#step-8-uploads-concurrency-and-frozen-matches).
- `getEntities()` returns a read-only view, and `HeatmapGrid.getGrid()` returns a deep copy.
- Immutability is not general: the model has setters while a frame is being built.

**Exercise:** write a temporary test. Save it as `java_core/src/test/java/com/taticanalytics/Step2ExerciseTest.java`. It builds a `FrameData`, adds a `Player`, calls `freeze()`, and checks that `setX` fails.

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

The expected result is one test run and `BUILD SUCCESS`. Delete the file when you are done, because it is not part of the project. Then write down which classes in `model` are immutable and which are not.

**Checkpoint:**

```powershell
mvn -f java_core/pom.xml "-Dtest=FrameDataTest,HeatmapGridTest" test
```

Both classes pass, and you can explain why `getGrid()` copies each row instead of calling `clone()` on the outer array.

### Step 3: Loading and validating input

**Goal:** see how untrusted JSON becomes trusted domain objects.

**Read:** [`JsonFrameParser`](../../java_core/src/main/java/com/taticanalytics/io/JsonFrameParser.java) with the three records in [`io/dto`](../../java_core/src/main/java/com/taticanalytics/io/dto/), then [`CoordinateValidator`](../../java_core/src/main/java/com/taticanalytics/validation/CoordinateValidator.java), [`CoordinateSanitizer`](../../java_core/src/main/java/com/taticanalytics/validation/CoordinateSanitizer.java), [`FrameIntegrityChecker`](../../java_core/src/main/java/com/taticanalytics/validation/FrameIntegrityChecker.java), and [`MatchConstants`](../../java_core/src/main/java/com/taticanalytics/util/MatchConstants.java). The documentation is in [Validation on load](../README.md#validation-on-load-ta-76), [DTO](../README.md#data-transfer-object-dto), and [informal factory](../README.md#entity-selection-informal-factory).

**Observe:**

- The DTOs use wrapper types such as `Integer` and `Double`, so a missing value is `null` and cannot silently become zero.
- Three outcomes exist for a position: keep it, clamp it (at most 2 m outside the pitch), or discard the entity (farther out). A missing field that the Java reader requires rejects the whole file.
- The Java reader requires less than the producer contract. For example, `match_info` and `entities` are required by the contract and by the Python validator, but the Java reader accepts a file where they are missing. This is a tolerance kept for older files, not a rule to copy.
- `CoordinateSanitizer` and `FrameIntegrityChecker` hold counters, so the parser creates new ones for each parse. They are not Spring beans.
- The Java reader is more tolerant than the Python validator on purpose. The list is under [Preserved legacy tolerances](../README.md#validation-on-load-ta-76).

**Exercise:** find the `switch` in `mapEntity`. Predict what happens to an entity with `"type": "coach"`, then confirm it in [`JsonFrameParserTest`](../../java_core/src/test/java/com/taticanalytics/io/JsonFrameParserTest.java).

**Checkpoint:**

```powershell
mvn -f java_core/pom.xml "-Dtest=JsonFrameParserTest,CoordinateValidatorTest,CoordinateSanitizerTest,FrameIntegrityCheckerTest" test
```

### Step 4: A first metric and the continuity rule

**Goal:** read one complete algorithm and learn the rule that all metrics share.

**Read:** [`DistanceSpeedStrategy`](../../java_core/src/main/java/com/taticanalytics/service/strategy/DistanceSpeedStrategy.java), then the [Frame continuity rule](../README.md#frame-continuity-rule), [Distance](../README.md#distance), and [Speed](../README.md#speed). For the in-play part, read [`GameStatusClassifier`](../../java_core/src/main/java/com/taticanalytics/io/GameStatusClassifier.java) and [Game status inference](../README.md#game-status-inference-ta-84). Inference is off by default.

**Observe:**

- Distance is the sum of straight-line steps between consecutive frames. A step counts only if the frame IDs are consecutive, both frames are `IN_PLAY`, and the player is in both. The distance is approximate: before the steps are added, each position is averaged with its neighbors within 0.1 s on each side, to reduce tracking noise. This smoothing does not cross a gap or a stoppage, and speed does not use it.
- For each starting frame, the speed window ends at the first frame that reaches 0.5 s, with a 1 ms tolerance for timestamp rounding. The player must appear in every frame of the window, with consecutive frame IDs and `IN_PLAY` status throughout. Divide the straight-line displacement between the endpoints by the actual elapsed time. Maximum speed is the highest of these values and is `null` if no window qualifies.
- Matching uses `instanceof Player`, so a referee or the ball with the same ID is never counted as a player ([entity matching](../README.md#entity-matching-ta-107)).

**Exercise:** remove player 7 from frame 14 of a copy of the sample, and predict the new total distance before you run anything. The frame stays in the file, only the player is missing. The steps from frame 13 to 14 and from 14 to 15 no longer count, and frame 13 is not joined to frame 15. Use `edit_sample.py` from [Step 1](#step-1-the-tracking-json-v1-contract) and the API from [Step 0](#step-0-run-it) (terminal A). In terminal B, PowerShell:

```powershell
$work = Join-Path ([System.IO.Path]::GetTempPath()) "tatic-study"
$api = "http://127.0.0.1:18081/api/v1/analytics"
python "$work/edit_sample.py" gap java_core/src/main/resources/tracking_sample.json "$work/gap.json"
$gapMatch = (curl.exe --fail-with-body -sS -F "file=@$work/gap.json" "$api/matches" | ConvertFrom-Json).matchId
curl.exe "$api/player/7/stats?matchId=$gapMatch"
```

On macOS and Linux:

```bash
work="${TMPDIR:-/tmp}/tatic-study"
api=http://127.0.0.1:18081/api/v1/analytics
python3 "$work/edit_sample.py" gap java_core/src/main/resources/tracking_sample.json "$work/gap.json"
match_id=$(curl --fail-with-body -sS -F "file=@$work/gap.json" "$api/matches" | sed -E 's/.*"matchId":"([^"]+)".*/\1/')
curl "$api/player/7/stats?matchId=$match_id"
```

The expected `totalDistance` is about `1.923502`, compared with `1.993929` for the full sample. The difference, about `0.070427` m, comes from the two removed steps and from the smoothing, which now stops at the gap. The gap interrupts the 0.5 s windows, reducing `maxSpeed` from about 2.705 to 0.715 m/s. The existing test case `shouldIgnoreDistanceCalculationWhenFrameGapIsGreaterThanOne` in [`AnalyticsServiceTest`](../../java_core/src/test/java/com/taticanalytics/service/AnalyticsServiceTest.java) checks the other side of the rule: a missing frame ID.

**Checkpoint:**

```powershell
mvn -f java_core/pom.xml "-Dtest=AnalyticsServiceTest,GameStatusClassifierTest" test
```

### Step 5: The Strategy pattern

**Goal:** understand why the algorithms are separate classes behind one interface.

**Read:** the [Strategy section](../README.md#design-pattern-strategy-ta-77) and its diagram. Then read [`MetricCalculationStrategy`](../../java_core/src/main/java/com/taticanalytics/service/strategy/MetricCalculationStrategy.java), [`MetricParams`](../../java_core/src/main/java/com/taticanalytics/service/strategy/MetricParams.java), [`PossessionStrategy`](../../java_core/src/main/java/com/taticanalytics/service/strategy/PossessionStrategy.java), and the constructors of [`AnalyticsService`](../../java_core/src/main/java/com/taticanalytics/service/AnalyticsService.java).

**Observe:**

- One generic interface returns three different result types: `PlayerStats`, a map of seconds, and a `HeatmapGrid`.
- `PossessionStrategy.perPlayer()` and `perTeam()` share one algorithm and differ only in the function that picks the key.
- `MetricParams` is a record with static factories (`forPlayer`, `forPossession`, `forHeatmap`) so callers do not mix up positional arguments.
- The documentation lists the costs: more types to navigate, and `MetricParams` offers every field to every algorithm.

**Exercise:** write a new strategy that counts the frames in which a player appears. Do not edit `AnalyticsService`. Save this temporary test as `java_core/src/test/java/com/taticanalytics/Step5ExerciseTest.java`. It contains one possible implementation. Write your own first, then compare.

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

The expected result is one test run and `BUILD SUCCESS`: player 7 appears in all 30 frames of the sample. Delete the file when you are done. Then list what you would change to expose the strategy through the service, and count how many files you would change.

**Checkpoint:**

```powershell
mvn -f java_core/pom.xml "-Dtest=AnalyticsServiceTest,AnalyticsServiceHeatmapTest" test
```

These existing tests do not load your strategy. They show that the service still works with the strategies it already has.

### Step 6: The Observer pattern

**Goal:** see how a calculation can publish events without changing its return type.

**Read:** the [Observer section](../README.md#observer-pattern-ta-78) and [Observing possession](../README.md#observing-possession-ta-83). Then read [`PossessionObserver`](../../java_core/src/main/java/com/taticanalytics/service/event/PossessionObserver.java), [`PossessionChangeEvent`](../../java_core/src/main/java/com/taticanalytics/service/event/PossessionChangeEvent.java), [`PossessionTimelineObserver`](../../java_core/src/main/java/com/taticanalytics/service/event/PossessionTimelineObserver.java), and the places in `PossessionStrategy` that call observers. Find how [`Main`](../../java_core/src/main/java/com/taticanalytics/Main.java) uses a timeline.

**Observe:**

- Events are delivered synchronously, on the thread that runs the calculation. A slow or failing observer slows or aborts it.
- An observer passed to one call sees only that call. A subscribed observer sees every per-player calculation on the shared strategy, and a reused timeline mixes calculations.
- Observation is not part of `MetricCalculationStrategy`, so a custom strategy of another class cannot publish through the service. This is a real limit of the design, and the documentation says so.

**Exercise:** write an observer that counts how many times possession changes, and pass it to `calculatePossessionTimePerPlayer` for the sample. Use the default radius, `MatchConstants.BALL_CONTROL_RADIUS` (2 m), which is the radius that `Main` uses. With the default 0.3 s confirmation time, the sample produces three events: player 1 gains possession at frame 10, possession clears (no player) at frame 15, and player 5 gains it at frame 25. The count includes the first gain and the change to no player. Another radius can give another count. Save this temporary test as `java_core/src/test/java/com/taticanalytics/Step6ExerciseTest.java`. Write your own first, then compare.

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

The expected result of the test is one test run and `BUILD SUCCESS`. In the console output, compare the three events of the timeline with your count. Delete the test file when you are done.

**Checkpoint:**

```powershell
mvn -f java_core/pom.xml "-Dtest=AnalyticsServicePossessionObserverTest,PossessionTimelineObserverTest" test
```

### Step 7: The REST API, dependency injection, and error handling

**Goal:** see the same engine behind HTTP, and learn how Spring connects the classes.

**Read:** [REST API](../README.md#rest-api) (endpoints, parameter ranges, and the error table), then [`AnalyticsController`](../../java_core/src/main/java/com/taticanalytics/controller/AnalyticsController.java), [`GlobalExceptionHandler`](../../java_core/src/main/java/com/taticanalytics/exception/GlobalExceptionHandler.java), and [`WebConfig`](../../java_core/src/main/java/com/taticanalytics/config/WebConfig.java). The patterns are in [Dependency injection](../README.md#dependency-injection) and [Centralized error handling](../README.md#centralized-error-handling).

**Observe:**

- The controller receives `AnalyticsService` and `MatchStore` through its constructor. Tests can pass their own instances, or replace beans with `@MockBean`.
- One `@ControllerAdvice` class owns the JSON error shape (`timestamp`, `status`, `error`, `message`) and the logging rules.
- Validation of query parameters (`radius`, `rows`, `cols`, `fieldWidth`, `fieldHeight`) returns `400` with a message that names the parameter. Some of the API's error messages are in Portuguese.
- Asking for a player ID that does not exist returns `200` with zeros, not `404` ([player ID rule](../README.md#rest-api)). The frontend has to handle that case.
- `GET /players` lists the players, the ball, and the referees of a match. The frontend keeps only the entries whose `type` is `player`.
- CORS is restricted to explicit origins, and the API has no authentication. Bind it to `127.0.0.1` for local use.

**Exercise:** with the API running (terminal A from [Step 0](#step-0-run-it)), run these requests in terminal B and match each response with its row in the [error table](../README.md#rest-api). The table has ten conditions. The first four requests cover four of them (three `400` and one `404`). The upload rows are covered in Step 8 and by the tests. The fifth request is not in the table: it is the player ID rule described in the REST API section as the player ID rule.

```powershell
curl.exe -i "http://127.0.0.1:18081/api/v1/analytics/possession/teams?radius=50"
curl.exe -i http://127.0.0.1:18081/api/v1/analytics/player/abc/stats
curl.exe -i "http://127.0.0.1:18081/api/v1/analytics/player/7/heatmap?rows=1.5"
curl.exe -i "http://127.0.0.1:18081/api/v1/analytics/players?matchId=unknown"
curl.exe -i http://127.0.0.1:18081/api/v1/analytics/player/9999/stats
```

The first three return `400`, the fourth returns `404`, and the fifth returns `200` with zeros.

**Checkpoint:**

```powershell
mvn -f java_core/pom.xml "-Dtest=AnalyticsControllerTest,AnalyticsEntityListingTest,WebConfigTest" test
```

### Step 8: Uploads, concurrency, and frozen matches

**Goal:** understand how the API keeps several matches and serves them safely to concurrent readers.

**Read:** [`MatchStore`](../README.md#matchstore-ta-81) in the class guide and in [`MatchStore.java`](../../java_core/src/main/java/com/taticanalytics/service/MatchStore.java), the upload method of `AnalyticsController`, and the [freezing notes in `FrameData`](../README.md#framedata).

**Observe:**

- The store keeps the bundled sample plus the 4 most recent uploads. A new valid upload evicts the oldest, and a rejected upload evicts nothing.
- Frames are frozen before any reader can get them, so concurrent requests share read-only data and need no locks on the frames.
- Uploads are serialized, and reads of already-loaded matches continue during a slow upload.
- A reader that already holds an evicted match can finish its calculation.
- Freezing is safe here because the parser creates new objects on every load and nothing else holds them. Other code cannot be surprised by read-only objects.

**Exercise:** restart the API in terminal A (Ctrl+C, then the command from [Step 0](#step-0-run-it)), so that the uploads of earlier steps do not count. In terminal B, upload the test fixture and use the returned `matchId`. Then upload the same file four more times (five uploads in total), and request the first `matchId` again. It returns `404`, because the fifth upload evicted the first one. PowerShell:

```powershell
$api = "http://127.0.0.1:18081/api/v1/analytics"
$upload = curl.exe --fail-with-body -sS -F "file=@java_core/src/test/resources/tracking_upload.json" "$api/matches"
$matchId = ($upload | ConvertFrom-Json).matchId
curl.exe "$api/player/81/stats?matchId=$matchId"
1..4 | ForEach-Object { curl.exe --fail-with-body -sS -F "file=@java_core/src/test/resources/tracking_upload.json" "$api/matches" }
curl.exe -i "$api/player/81/stats?matchId=$matchId"
```

On macOS and Linux:

```bash
api=http://127.0.0.1:18081/api/v1/analytics
match_id=$(curl --fail-with-body -sS -F "file=@java_core/src/test/resources/tracking_upload.json" "$api/matches" | sed -E 's/.*"matchId":"([^"]+)".*/\1/')
curl "$api/player/81/stats?matchId=$match_id"
for i in 1 2 3 4; do curl --fail-with-body -sS -F "file=@java_core/src/test/resources/tracking_upload.json" "$api/matches"; echo; done
curl -i "$api/player/81/stats?matchId=$match_id"
```

The first query returns `totalDistance` `1.5` for player 81. The last request returns `404`. Then stop the API in terminal A with Ctrl+C.

**Checkpoint:**

```powershell
mvn -f java_core/pom.xml "-Dtest=MatchStoreConcurrencyTest,AnalyticsServiceConcurrencyTest,MatchUploadIntegrationTest" test
```

The concurrency tests pause one operation at a known point instead of relying on timing. Read how they do it, because it is the technique that makes concurrent tests repeatable.

### Step 9: Tests and continuous integration

**Goal:** know how the project proves its behavior, and run everything it runs.

**Read:** the [Tests](../README.md#tests) section, and the workflow [`.github/workflows/test.yml`](../../.github/workflows/test.yml).

**Observe:**

- Unit tests build frames in code. Web-layer tests use `@WebMvcTest` and `MockMvc`. `MatchUploadIntegrationTest` starts the embedded server on a free port.
- CI runs on pull requests to `main`, in two independent jobs. The core job runs `mvn -B test` in `java_core`, and then packages the JARs and runs the core JAR checks. The frontend job runs `mvn -B test` in `frontend`. Neither job waits for the other. The Python tests are not part of this workflow, so running them is an additional local check.
- Frontend tests named `*IT` open JavaFX windows. They need a graphical session, and the frontend README tells you to run each one in its own Maven invocation.
- The Python tests create synthetic videos and data, so they need no real video.

**Exercise:** find one test for each layer (model, parser, strategy, controller, integration) and write one sentence on what each would catch that the others would not.

**Checkpoint:** run the suites that do not need a window. From the repository root:

```powershell
mvn -f java_core/pom.xml -B test
mvn -f frontend/pom.xml -B test
python -m unittest discover -s cv_pipeline/tests -p "test_exporter.py"
python -m unittest discover -s cv_pipeline/tests -p "test_validate_output.py"
```

The two Python files above test the exporter and the validator and need only the Python standard library. The rest of the Python suite needs the environment from [Step 11](#step-11-the-cv-pipeline).

### Step 10: The core as a JAR

**Goal:** see how one Maven module produces both an application and a small library.

**Read:** [Núcleo como biblioteca (TA-86)](../../java_core/README.md#núcleo-como-biblioteca-ta-86) in the Java core README (in Portuguese), the `maven-jar-plugin` block of [`java_core/pom.xml`](../../java_core/pom.xml), and the two examples [`VerifyCoreJar.java`](../../java_core/examples/core-consumer/VerifyCoreJar.java) and [`CoreConsumer.java`](../../java_core/examples/core-consumer/CoreConsumer.java).

**Observe:**

- `mvn package` produces `java_core-1.0-SNAPSHOT.jar` (the Spring Boot application) and `java_core-1.0-SNAPSHOT-core.jar` (only the analytics classes).
- The boundary is a list of includes in the POM. The compiler does not enforce it, so CI runs a verifier that inspects the JAR and uses `jdeps`.
- The consumer builds its own `FrameData` list, so the parser's validation does not run in it.
- The module split was considered and rejected for now, and the README records why.

**Exercise:** build the JARs and run the independent consumer with only the core JAR on the classpath. From the repository root:

```powershell
mvn -f java_core/pom.xml clean package
java java_core/examples/core-consumer/VerifyCoreJar.java java_core/target/java_core-1.0-SNAPSHOT-core.jar java_core/target/java_core-1.0-SNAPSHOT.jar
java -cp java_core/target/java_core-1.0-SNAPSHOT-core.jar java_core/examples/core-consumer/CoreConsumer.java
```

**Checkpoint:** the consumer ends with `Core JAR consumer: OK`. The compiler may print warnings about a missing Jackson annotation class, because the consumer compiles without Jackson. They do not fail the run.

### Step 11: The CV pipeline

**Goal:** understand how pixels become meters and how the JSON is written, even if you never run a detector.

**Read:** the [CV pipeline README](../../cv_pipeline/README.md) (in Portuguese) sections on clean installation, pitch calibration, tests, and JSON export and validation. Then read [`calibration.py`](../../cv_pipeline/src/calibration.py), [`exporter.py`](../../cv_pipeline/src/exporter.py), and [`validate_output.py`](../../cv_pipeline/src/validate_output.py).

**Observe:**

- Calibration computes a transform from pixel points to known pitch points. For a player, the foot point (bottom center of the box) is converted, never the box center.
- The exporter generates `frame_id` and `timestamp` itself and refuses to write a file that fails its own validator.
- The Python side is stricter than the Java side, for example a speed between frames above 40 km/h for a player or referee, or above 100 km/h for the ball, is an error. The [open gaps](../reference/tracking-json-v1.md#tracking-json-v1-contract) in the root README list the consequences.
- The [experimental stationary-ball filter](../../cv_pipeline/README.md#filtro-opcional-de-bola-parada-ta-141) is off by default. When enabled, a nearly still ball can disappear while a restart taker waits more than 3 m away.
- Conversion from team classes `0` and `1` to team IDs `1` and `2` is not automatic. It needs the explicit option `--team-ids-zero-based`. The project has no team classifier: the option only converts IDs produced by a classifier that you provide.

**Exercise:** first run the exporter and validator tests, which need no installation. From the repository root:

```powershell
python -m unittest discover -s cv_pipeline/tests -p "test_exporter.py" -v
python -m unittest discover -s cv_pipeline/tests -p "test_validate_output.py" -v
```

Then set up the full environment. It downloads large packages (PyTorch and Ultralytics among them). These commands start in the repository root, enter `cv_pipeline`, and return to the root at the end. On Windows PowerShell:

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

If PowerShell blocks the activation script, run this once in the current session, as the CV pipeline README says:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
```

On macOS and Linux:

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

If `python3.12` does not exist, install Python 3.12 first. Activate the virtual environment again in every new terminal.

**Checkpoint:** the two quick test files pass, and, after the full setup, the environment check prints `Environment is ready.` and the whole suite passes.

### Step 12: The JavaFX frontend and its HTTP client

**Goal:** see how a desktop client talks to the API without sharing any code with it.

**Read:** the [frontend README](../../frontend/README.md) (in Portuguese), [`SceneManager`](../../frontend/src/main/java/com/taticanalytics/frontend/app/SceneManager.java), [`HomeController`](../../frontend/src/main/java/com/taticanalytics/frontend/controller/HomeController.java) with [`home.fxml`](../../frontend/src/main/resources/fxml/home.fxml), [`AnalyticsApiClient`](../../frontend/src/main/java/com/taticanalytics/frontend/client/AnalyticsApiClient.java), [`AnalyticsApiConfig`](../../frontend/src/main/java/com/taticanalytics/frontend/client/AnalyticsApiConfig.java), and [`ApiTasks`](../../frontend/src/main/java/com/taticanalytics/frontend/concurrent/ApiTasks.java).

**Observe:**

- `AnalyticsApiClient` reuses one `java.net.http.HttpClient`, sets explicit timeouts, and throws `ApiClientException` with a classification (`HTTP_ERROR`, `TIMEOUT`, `CONNECTION_ERROR`, and others).
- Settings resolve in this order: JVM property, environment variable, `application.properties`, built-in default. With `mvn javafx:run`, use environment variables, because the plugin does not forward `-D` flags to the application's JVM.
- The client's calls block, so `ApiTasks` runs them on a small daemon thread pool and delivers results on the JavaFX thread. Controllers guard against results that arrive after the screen or request is no longer current.
- Screens are FXML with a controller class each, and `SceneManager` swaps the root of one `Scene`.
- The frontend copies the response shapes into its own `model` package instead of depending on the core.
- In `home.fxml`, the retry button starts hidden (`visible="false"`). `HomeController` shows it only when the query for the player list fails, and hides it again when a new query starts.

**Exercise:** start the API on port 8080 (the client default) in terminal A, from the repository root:

```powershell
mvn -f java_core/pom.xml spring-boot:run "-Dspring-boot.run.arguments=--server.address=127.0.0.1"
```

In terminal B, start the window from the `frontend` directory:

```powershell
cd frontend
mvn clean javafx:run
```

Then follow the failure path, in this order:

1. Wait until the player list loads. Select a player and click **Analisar jogador**. The analysis screen opens.
2. Stop the API in terminal A with Ctrl+C.
3. Click **Voltar** to return to the main screen. The screen starts a new query. It fails, shows a connection message that starts with "Não foi possível conectar ao servidor de análises", and shows the button **Tentar novamente**.
4. Start the API again in terminal A. Click **Tentar novamente**. The player list loads, and the button disappears.

The labels above are the Portuguese texts of the screen. Change the API address with the environment variable `TATICANALYTICS_API_BASE_URL`. When you finish, close the window and stop the API. Return to the repository root with `cd ..`.

**Checkpoint:** from the repository root:

```powershell
mvn -f frontend/pom.xml -B "-Dtest=AnalyticsApiClientTest,ApiErrorTranslatorTest,FieldTransformTest" test
```

### Step 13: Upload with progress and panel states

**Goal:** study the most complex client code in the project: streaming a file, reporting progress, and cancelling.

**Read:** [`MatchUploadController`](../../frontend/src/main/java/com/taticanalytics/frontend/controller/MatchUploadController.java), `uploadMatch` in [`AnalyticsApiClient`](../../frontend/src/main/java/com/taticanalytics/frontend/client/AnalyticsApiClient.java), [`MatchUploadBody`](../../frontend/src/main/java/com/taticanalytics/frontend/client/MatchUploadBody.java), [`TrackingFileValidator`](../../frontend/src/main/java/com/taticanalytics/frontend/client/TrackingFileValidator.java), and [`DataStateView`](../../frontend/src/main/java/com/taticanalytics/frontend/component/DataStateView.java). The behavior is described under "Upload de partida" and "Tela de envio de partida" in the frontend README.

```mermaid
sequenceDiagram
    participant U as MatchUploadController
    participant T as ApiTasks (background thread)
    participant C as AnalyticsApiClient
    participant S as Core API
    U->>T: submit(uploadMatch(file, progress))
    T->>C: uploadMatch
    C->>C: validate the file locally (extension, size, JSON syntax, top-level structure)
    C->>S: POST /matches (multipart, streamed by MatchUploadBody)
    C-->>U: progress callbacks (bytes handed to the client)
    S->>S: parse and validate the v1 data
    S-->>C: 201 with matchId
    C-->>T: matchId
    T-->>U: success on the JavaFX thread
    U->>U: open the dashboard for matchId
```

**Observe:**

- Before any request, `TrackingFileValidator` checks that the file has the extension `.json`, is a regular file, and is at most 640 MiB. It reads the JSON syntax and the top-level structure: an object that has a `frames` array. It does not check the frames or the entities, because the server does that. It also compares the size and the modification time before and after this check.
- When the HTTP client opens the stream, `MatchUploadBody` checks again that the file did not change. It also checks the number of bytes read during sending.
- Progress counts bytes handed to the HTTP client. Reaching 100% does not mean the server received or processed the file.
- There is no automatic retry. After a timeout or a cancel, the server may still register the match, and a repeat can create a duplicate and evict an older match.
- `DataStateView` has four states (`LOADING`, `CONTENT`, `EMPTY`, `ERROR`) and a retry action, and panels use it so they all show failures the same way.
- The size check exists because JDK 17's `HttpClient` can fail with an `IOException` before it reads a `413` response ([REST API](../README.md#rest-api)).

**Exercise:** read the client tests that use a local stub server (`MatchUploadClientTest`, `MatchUploadFailureCasesTest`, `MatchUploadLocalFailureTest`) and list the failure cases. Then, in a graphical session, run the window test for the upload screen.

**Checkpoint:**

```powershell
mvn -f frontend/pom.xml -B "-Dtest=MatchUploadBodyTest,TrackingFileValidatorTest,MatchUploadClientTest,MatchUploadFailureCasesTest,MatchUploadLocalFailureTest" test
mvn -f frontend/pom.xml "-Dtest=MatchUploadViewIT" test
```

The second command opens a window against a local stub. Run it alone, in a graphical session.

---

## Part 3: How to start building

This roadmap rebuilds a similar project in small steps. Each milestone compiles and ends with a test you write. Create your own empty repository. Write your own version of each milestone first, then compare it with the files named in the last column. Use the repository as a reference solution, and do not copy files without reading them.

**Project setup.** Before milestone 1, choose the build configuration yourself: a Maven project with `src/main/java` for the code and `src/test/java` for the tests, Java release 17, JUnit 5, and a version of the Maven Surefire plugin that runs JUnit 5 tests. [`java_core/pom.xml`](../../java_core/pom.xml) shows one working choice. Keep the sample match as a test resource, so that every milestone can load it. Run `mvn test` at the end of each milestone. Each milestone adds at least one test that crosses the new boundary (for example, from JSON text to frames, or from HTTP to the service).

### Milestones

| # | Build | Verify with | Compare with |
| --- | --- | --- | --- |
| 1 | The Maven project from the setup above. A model with `Entity`, `Player`, `Ball`, and `FrameData`. | A test that builds a frame by hand and reads it back. | [`FrameDataTest`](../../java_core/src/test/java/com/taticanalytics/model/FrameDataTest.java) |
| 2 | A parser from a tracking JSON string to a list of frames, through DTO records. Start with the [valid example](../reference/tracking-json-v1.md#valid-example) of the v1 contract. | A test that parses the example and checks the entity counts. | [`JsonFrameParser`](../../java_core/src/main/java/com/taticanalytics/io/JsonFrameParser.java), [`JsonFrameParserTest`](../../java_core/src/test/java/com/taticanalytics/io/JsonFrameParserTest.java) |
| 3 | Input validation: reject a missing required field, discard an entity far outside the pitch, and clamp small overshoots. | One test per rule in [Validation on load](../README.md#validation-on-load-ta-76). | [`CoordinateSanitizerTest`](../../java_core/src/test/java/com/taticanalytics/validation/CoordinateSanitizerTest.java) |
| 4 | A first metric: total distance of one player, written directly in a service class. Apply the continuity rule from the start. | A test with a two-frame match and a known distance, and a second test with a gap in frame IDs. | [`AnalyticsServiceTest`](../../java_core/src/test/java/com/taticanalytics/service/AnalyticsServiceTest.java) |
| 5 | Strategy. Extract the metric behind an interface, then add maximum speed, heatmap, and possession as strategies. Possession per player and per team should share one class. | The old tests still pass unchanged, and new tests call each strategy directly. | [`service.strategy`](../../java_core/src/main/java/com/taticanalytics/service/strategy/) |
| 6 | Observer. Publish possession changes without changing the return type of the calculation. | A test with a recording observer on a match with a known possession change. | [`AnalyticsServicePossessionObserverTest`](../../java_core/src/test/java/com/taticanalytics/service/AnalyticsServicePossessionObserverTest.java) |
| 7 | A Spring Boot API with `GET` endpoints for the metrics, validated query parameters, and one error handler. Include a list endpoint like `GET /players`, which returns the players, the ball, and the referees of a match. A client can then keep only the entries whose type is `player`. | `@WebMvcTest` tests with `MockMvc`, including a `400` case and the list endpoint. | [`AnalyticsControllerTest`](../../java_core/src/test/java/com/taticanalytics/controller/AnalyticsControllerTest.java), [`AnalyticsEntityListingTest`](../../java_core/src/test/java/com/taticanalytics/controller/AnalyticsEntityListingTest.java) |
| 8 | Upload: a multipart endpoint, an in-memory store with a fixed capacity, frozen frames, and a `matchId` parameter. | An integration test on a free port, and a concurrency test that pauses a reader at a known point. | [`MatchUploadIntegrationTest`](../../java_core/src/test/java/com/taticanalytics/controller/MatchUploadIntegrationTest.java), [`MatchStoreConcurrencyTest`](../../java_core/src/test/java/com/taticanalytics/service/MatchStoreConcurrencyTest.java) |
| 9 | CI: one workflow that runs the tests on pull requests. You can add it after milestone 1 and extend it with each module. The project uses independent jobs for the core and the frontend. | A pull request that fails when a test fails. | [`test.yml`](../../.github/workflows/test.yml) |
| 10 | A minimal JavaFX window with an HTTP client: on startup, call the list endpoint from milestone 7 off the UI thread, and show the entries whose type is `player`. | A client test against a stub server that returns a list with a player, the ball, and a referee, and a manual run against your API. | [`AnalyticsApiClientTest`](../../frontend/src/test/java/com/taticanalytics/frontend/client/AnalyticsApiClientTest.java), [`HomeController`](../../frontend/src/main/java/com/taticanalytics/frontend/controller/HomeController.java) |
| 11 | A stats panel and a heatmap panel that call the stats and heatmap endpoints, with a pitch drawing and a meters-to-pixels transform. | A unit test of the transform, checking the corners of the pitch, and client tests against a stub server that check the path and the query parameters of each panel call. | [`FieldTransformTest`](../../frontend/src/test/java/com/taticanalytics/frontend/component/FieldTransformTest.java) |
| 12 | Upload from the window, with local checks, progress, and cancel. | Tests for each local failure (file type, size, invalid JSON, changed file), for an HTTP error response, and for a cancelled upload. | [`TrackingFileValidatorTest`](../../frontend/src/test/java/com/taticanalytics/frontend/client/TrackingFileValidatorTest.java), [`MatchUploadBodyTest`](../../frontend/src/test/java/com/taticanalytics/frontend/client/MatchUploadBodyTest.java), [`MatchUploadClientTest`](../../frontend/src/test/java/com/taticanalytics/frontend/client/MatchUploadClientTest.java) |
| 13 | Panel states: loading, content, empty, and error with retry, in one reusable component. | A window test that drives each state. | [`DataStateViewIT`](../../frontend/src/test/java/com/taticanalytics/frontend/component/DataStateViewIT.java) |
| 14 (optional) | A Python producer. Define the calibration, export the JSON, and validate it with a script, then feed it to your core. | Unit tests with synthetic data, and a validator run on the exported file. | [`exporter.py`](../../cv_pipeline/src/exporter.py), [`validate_output.py`](../../cv_pipeline/src/validate_output.py) |
| 15 (optional) | Package the analytics classes as a second JAR and check the boundary in CI. | A consumer that runs with only that JAR on the classpath. | [`CoreConsumer.java`](../../java_core/examples/core-consumer/CoreConsumer.java) |

Do not build the frontend before the API works, and do not build the API before the metrics have tests. Each layer is then checked against the one below it. Write the contract (milestone 2) before the CV side exists, and use hand-written JSON until a producer exists. This lets the Java and Python parts be developed independently.

### Decisions worth copying

Each decision has the documentation section that records its reasons and costs.

- **Write the data contract first.** The v1 JSON agreement is what let the Python and Java parts move independently. See the [contract](../README.md#tracking-json-v1-contract).
- **Parse into DTOs, then map to the model.** A missing JSON value must not turn into zero. See [DTO](../README.md#data-transfer-object-dto).
- **Discard a bad entity, not the file.** One bad reading should not ruin a match, but a missing required field is a broken contract and rejects the file. See [why discard](../README.md#validation-on-load-ta-76).
- **One facade, many strategies.** Adding a metric means adding a class. See [Strategy](../README.md#design-pattern-strategy-ta-77).
- **Credit possession to the previous possessor.** This avoids giving time to a player who only gained the ball afterward. See [Temporal state](../README.md#temporal-state-avoiding-retroactive-attribution).
- **Publish immutable data to concurrent readers.** Build, freeze, then share. See [`FrameData`](../README.md#framedata).
- **Keep constants in one class.** Pitch size, possession radius, and tolerances are in `MatchConstants`.
- **Keep the client independent of the server code.** The frontend talks HTTP and keeps its own response types, so the server can change internally.
- **Write the decision down.** The Java core README and the architecture section record why the module was not split, and when to revisit that.

### Common pitfalls

| Pitfall | What happened | Read |
| --- | --- | --- |
| Pixels instead of meters | An early sample had pixel coordinates. The heatmap silently came back empty and distances were wrong without any error. | [Coordinate units](../README.md#coordinate-units-ta-43) |
| Absent entities | A player that is occluded or leaves the view is missing from the frame. Do not repeat or interpolate positions, and do not treat a gap as zero movement. | [Contract](../README.md#tracking-json-v1-contract), [continuity](../README.md#frame-continuity-rule) |
| Frames that are not consecutive | Totals accumulate only between consecutive frame IDs that are both in play. A gap lowers the totals. | [Continuity rule](../README.md#frame-continuity-rule) |
| IDs | The ball is 0, players start at 1, referees start at 1000. A player ID that reaches 1000 can collide with a referee, and the exporter aborts. An ID reused after a gap adds two tracks into one player. | [Open gaps](../reference/tracking-json-v1.md#open-gaps-in-the-v1-agreement-ta-50) |
| No re-identification | The contract has no rule to join tracks. If a producer that tracks objects loses one, the object gets a new ID on return, and the metrics of the two tracks stay separate. This repository does not track objects across frames yet. | [Contract](../README.md#tracking-json-v1-contract) |
| Wrong team numbering | A team classifier may produce 0 and 1, and the contract requires 1 and 2. The conversion is explicit (`--team-ids-zero-based`). | [Format agreement](../reference/tracking-json-v1.md#format-agreement-ta-50) |
| Speed limits only in Python | The Python validator rejects more than 40 km/h for players and referees and more than 100 km/h for the ball (by default), so a very hard shot blocks a direct export. | [Open gaps](../reference/tracking-json-v1.md#open-gaps-in-the-v1-agreement-ta-50) |
| Heatmap edges | A position exactly on the far edge was dropped, and a small negative value landed in column 0 because casting to `int` truncates toward zero. | [`HeatmapGrid`](../README.md#heatmapgrid) |
| Primitive defaults | A missing number read into a primitive type becomes zero silently. Use wrapper types for input. | [DTO](../README.md#data-transfer-object-dto) |
| Shared mutable state | An observer subscribed to a shared strategy receives events of every calculation, so the timeline mixes calculations. Pass a new observer to one call instead. | [Observing possession](../README.md#observing-possession-ta-83) |
| Axis direction | The tracking `y` grows downward. A Cartesian `y` grows upward. Mixing them mirrors the picture vertically. | `FieldTransform` in the [frontend README](../../frontend/README.md) (section "Componente do campo") |
| Oversized uploads | The server may close the connection after writing `413`, and the JDK 17 `HttpClient` can raise an `IOException` before it reads it. Check the size locally. | [REST API](../README.md#rest-api) |
| Blocking the UI thread | The client calls block. Run them in background tasks and ignore stale results. | [`ApiTasks`](../../frontend/src/main/java/com/taticanalytics/frontend/concurrent/ApiTasks.java) |
| Retrying an upload | A timeout does not prove the server skipped the file, so an automatic retry could register it twice. | Frontend README, "Upload de partida" |
| BOM in JSON | The validator rejects UTF-8 with a BOM, and Windows PowerShell 5.1 `Set-Content -Encoding utf8` writes one. | [How to validate the example](../reference/tracking-json-v1.md#how-to-validate-the-example) |

---

## Glossary

This glossary is also the term reference for translations. The third column says what a translation does with each term. **Keep** means the term is an identifier, a file name, a value, a product name, or a text shown by the software. A translation keeps it as written. **Translate** means a translation uses one fixed equivalent for the term everywhere. **Keep and explain** means the English name is common in the field: a translation keeps it and explains it once, at its first use. A translation does not change code, commands, file names, JSON keys, formulas, test messages, or the Portuguese texts of the interface.

| Term | Meaning here | Translation |
| --- | --- | --- |
| Tracking data | Positions of the ball, players, and referees, frame by frame. | Translate |
| Frame | The state of the pitch at one instant: a `frame_id`, a `timestamp`, and the entities seen. | Translate |
| Entity | Anything with an ID and a position: a `Player`, `Referee`, or `Ball`. | Translate in prose. Keep `Entity` as a class name. |
| ID | The number that identifies an entity or a frame. Written `id` only inside code and JSON. | Translate |
| Pitch | The football field of play. The guide always says "pitch" in prose and uses "field" only inside identifiers such as `FieldCanvas`. | Translate |
| Pitch coordinates | `x` along the length (0 to 105 m) and `y` across the width (0 to 68 m), origin at the top-left. | Translate |
| Calibration | A transform from video pixels to pitch meters, built from known reference points. | Translate |
| Homography | The 3 by 3 matrix that maps points between two views of a plane, such as an image and the pitch. | Translate |
| Foot point | The bottom center of a detection box, used as the position of a player. | Translate |
| Detection | Finding objects in one video frame. | Translate |
| Track | The sequence of positions of one object across frames. | Translate |
| Re-identification | Recognizing that a new track is an object that was seen before. | Translate |
| Observation | One prepared record of an object in a frame, in meters, given to the exporter. | Translate |
| Producer | A program that writes tracking JSON, such as the CV pipeline. | Translate |
| Possession | Credit to the player closest to the ball, within a radius, with time credited to the previous possessor. | Translate |
| Heatmap | A grid of accumulated time spent in each cell of the pitch. | Keep and explain |
| Continuity rule | Metrics add up only across consecutive frames that are both in play. | Translate |
| Metric | A value calculated from frames, such as distance, speed, possession, or a heatmap. | Translate |
| `IN_PLAY`, `OUT_OF_PLAY`, `HALF_TIME` | Values of `GameStatus` for a frame. | Keep |
| Strategy | A pattern that puts interchangeable algorithms behind one interface. | Keep and explain |
| Observer | A pattern where a subject notifies subscribers of events. | Keep and explain |
| DTO | A plain object that mirrors the shape of input data before it becomes a domain object. | Keep and explain |
| Facade | One class (`AnalyticsService`) that hides a set of collaborators behind simple methods. | Keep and explain |
| Freeze | Making a frame and its entities read-only before sharing them between threads. | Translate in prose. Keep `freeze()`. |
| Upload | Sending a tracking file to the API. | Translate |
| Eviction | Removing the oldest uploaded match when the store is full. | Translate |
| `matchId` | The UUID the API returns for an uploaded match. | Keep |
| Multipart | The HTTP body format used to upload a file. | Keep and explain |
| FXML | An XML format for describing JavaFX screens. | Keep |
| Screen and panel | A screen is a full window view. A panel is a part of a screen. | Translate |
| Checkpoint | The command at the end of a step that checks your understanding. | Translate |
| Milestone | One stage of the build roadmap in Part 3. | Translate |
| Temporary test | A test file that you create for an exercise and delete afterwards. | Translate |
| Stub server | A small local server that answers fixed responses, used in client tests. | Translate |
| JavaFX Application Thread | The only thread that may change the visible interface. | Keep |
| Bean | An object created and connected by Spring. | Keep and explain |
| CORS | The browser rule that limits which pages may call an API from another origin. | Keep and explain |
| CI | Continuous integration: tests run automatically on every pull request. | Keep and explain |

## Official references

Only official sources. Pages for projects with many versions are given as the main project page.

**Java and build**

- [Java SE 17 documentation](https://docs.oracle.com/en/java/javase/17/) and [dev.java](https://dev.java/)
- [Apache Maven](https://maven.apache.org/guides/)
- [JUnit 5.10.2 user guide](https://docs.junit.org/5.10.2/user-guide/), the version used by the frontend
- [Jackson](https://github.com/FasterXML/jackson)

**Spring and web**

- [Spring Boot](https://spring.io/projects/spring-boot)
- [HTTP semantics (RFC 9110)](https://www.rfc-editor.org/rfc/rfc9110.html)
- [JSON (RFC 8259)](https://www.rfc-editor.org/rfc/rfc8259)

**JavaFX**

- [OpenJFX](https://openjfx.io/)
- [Scene Builder](https://gluonhq.com/products/scene-builder/)

**Python and computer vision**

- [Python documentation](https://docs.python.org/3/), including the [`unittest` module](https://docs.python.org/3/library/unittest.html)
- [OpenCV documentation](https://docs.opencv.org/)
- [Ultralytics documentation](https://docs.ultralytics.com/)

**Tools**

- [Git documentation](https://git-scm.com/doc)
- [GitHub Actions documentation](https://docs.github.com/en/actions)
- [Mermaid](https://mermaid.js.org/)

**Football**

- [IFAB Laws of the Game, the field of play](https://www.theifab.com/laws/latest/the-field-of-play/), used by the frontend for the pitch drawing.

## What the project does not do yet

This guide does not promise anything beyond this list. Check the [Current Limitations](../README.md#current-limitations) and [Roadmap](../README.md#roadmap) sections for updates.

- **No end-to-end video to JSON.** The CV pipeline does not track entities across frames or classify teams yet. Detection works on one frame, and the exporter takes observations you prepare. Detection quality on real footage has known gaps, such as missed players and detections outside the pitch.
- **A moving camera is not handled.** Calibration is made from a keyframe. Following camera movement is planned.
- **No authentication and no persistence.** Uploaded matches live in memory (4 per instance) and disappear on restart. Run the API on `127.0.0.1`.
- **No download endpoint.** CSV export exists in the console app only.
- **Half time cannot be uploaded.** The v1 schema has no way to carry `HALF_TIME`, and out-of-play inference is off by default and approximate.
- **Not published as a library.** The core JAR is a `1.0-SNAPSHOT` with no compatibility promise and no remote repository.
- **The frontend is partial.** The possession panels and the distance ranking exist as components but are not reachable from the navigation. The screens show Portuguese text, and the window tests need a graphical session.
- **The v1 contract has open gaps.** Examples are the speed limit on the ball, ID collisions, players with an unknown team, and reuse of an ID after a gap.
- **No tracking and no re-identification.** Objects are not followed across frames. If a producer supplies tracks and loses one, the object returns with a new ID.
- **No detection of match events.** The project does not detect passes, shots, or other events from video. The Observer reports possession changes that the core computes from positions, and out-of-play inference is optional and approximate.
- **The translations follow the English text.** The Portuguese (Brazil), Spanish, Italian, German, French, and Arabic versions are translations of this English version. If they differ, the English text is the reference.
