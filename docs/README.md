# TaticAnalytics Documentation

[Project README](../README.md)

## Installation and use

- [Windows installation and first run](../README.md#getting-started-on-windows) covers opening the sample match and importing your own tracking data. See [Windows packaging and troubleshooting](../frontend/EMPACOTAMENTO-WINDOWS.md) for distribution details.
- [CV pipeline setup](../cv_pipeline/README.md#clean-installation) and [end-to-end commands](../cv_pipeline/README.md#end-to-end-pipeline-ta-63) cover local video processing. [Kaggle GPU workflow](../cv_pipeline/docs/guides/kaggle.md) covers a hosted run.
- [Console and CSV usage](#running-the-project) covers running the Java analytics engine with the bundled sample.

## Development, architecture, and contracts

- [Java core](../java_core/README.md) covers starting the backend, running tests, and building the library. This guide's [architecture](#architecture) and [REST API](#rest-api) sections explain how the analytics engine and its HTTP endpoints work.
- [JavaFX frontend](../frontend/README.md) covers running and developing the desktop client. [Visual identity](reference/identidade-visual.md) documents its design decisions.
- [CV pipeline](../cv_pipeline/README.md) covers calibration, detection, tracking, export, and [Python tests](../cv_pipeline/README.md#tests). See [development inputs and licenses](../cv_pipeline/docs/inputs.md), the [ball annotation tool](../cv_pipeline/docs/guides/annotation-tool.md), and [identity evaluation](../cv_pipeline/docs/guides/identity-evaluation.md) for those workflows.
- [Tracking JSON v1 contract](reference/tracking-json-v1.md) defines the exchange format between the Python exporter and Java importer.
- [Tracking JSON v2 contract (TA-160, TA-198)](reference/tracking-json-v2.md) freezes `schema_version: 2` with per-frame calibration provenance, per-entity coordinate-quality signals, and compatibility rules. It is planned, not implemented. The [original proposal](reference/tracking-json-v2-proposal.md) is kept for history.
- [Local inbox format v1 (TA-181)](reference/inbox-format-v1.md) defines the `match.json` descriptor and atomic publishing layout for finished pipeline runs.
- [Contributing](#contributing) covers where to start in the Java code and how to maintain the docs. The [multilingual study guide](study-guide/README.md) walks through the code and data flow.

## Research and reports

- **CV literature and research** — [Identity tracking (TA-143)](../cv_pipeline/docs/research/literature-id-tracking.md), [ball detection and tracking (TA-144)](../cv_pipeline/docs/research/literature-ball-detection.md), [pass detection (TA-145)](../cv_pipeline/docs/research/literature-pass-detection.md), [transformer models and comparison plan (TA-219, in Portuguese)](../cv_pipeline/docs/research/ta219-transformers.md), [transformers for ball and player tracking (TA-219, in Portuguese)](../cv_pipeline/docs/research/ta219-transformers-rastreamento.md), [super-resolution before detection (TA-220, in Portuguese)](../cv_pipeline/docs/research/ta220-super-resolucao.md), [football datasets for testing (TA-223, in Portuguese)](../cv_pipeline/docs/research/ta223-datasets.md), and [video data trust](research/video-data-trust-exploration.md).
- **CV experiments and validation** — [Detector comparison (TA-54)](../cv_pipeline/docs/research/ta54/REPORT.md), [ground-flow calibration (TA-59)](../cv_pipeline/docs/research/ta59-ground-flow.md), [absence and occlusion (TA-60)](../cv_pipeline/docs/research/ta60-validation.md), [camera-motion validation (TA-109)](../cv_pipeline/docs/research/camera-motion-ta109.md), [where the correct ball is lost (TA-155, in Portuguese)](../cv_pipeline/docs/research/ta155-detector-bola.md), [ball selector comparison (TA-156, in Portuguese)](../cv_pipeline/docs/research/ta156-seletor-bola.md), and [processing costs](../cv_pipeline/docs/research/custo-de-processamento.md). The [pipeline README](../cv_pipeline/README.md) also records experiments alongside their commands.
- **Frontend and visualization explorations** — [Frontend alternatives (TA-142)](research/frontend-alternatives-ta142.md), [pitch replay (TA-150)](research/pitch-replay-exploration.md), and [SoccerMap (TA-167)](research/soccermap-exploration.md).

## Table of Contents

Reference sections for the Java analytics core and its tracking input.

- [Overview](#overview)
- [Features](#features)
- [Architecture](#architecture)
  - [Frontend architecture decision (TA-87)](#frontend-architecture-decision-ta-87)
- [Design Patterns](#design-patterns)
  - [Design pattern: Strategy (TA-77)](#design-pattern-strategy-ta-77)
  - [Observer pattern (TA-78)](#observer-pattern-ta-78)
  - [Data Transfer Object (DTO)](#data-transfer-object-dto)
  - [Entity selection (informal factory)](#entity-selection-informal-factory)
  - [Immutable objects](#immutable-objects)
  - [Dependency injection](#dependency-injection)
  - [Centralized error handling](#centralized-error-handling)
- [Data Flow](#data-flow)
- [Domain Model](#domain-model)
- [Class Guide](#class-guide)
- [Core API (Java)](#core-api-java)
- [REST API](#rest-api)
- [Input Data](#input-data)
  - [Tracking JSON v1 contract](#tracking-json-v1-contract)
- [Usage](#usage)
- [Running the Project](#running-the-project)
- [Tests](#tests)
- [Algorithms / Implementation Notes](#algorithms--implementation-notes)
- [Current Limitations](#current-limitations)
- [Project Structure](#project-structure)
- [Evolution into a Java Library](#evolution-into-a-java-library)
- [Contributing](#contributing)
  - [Maintaining the Documentation](#maintaining-the-documentation)
- [Roadmap](#roadmap)

---

## Overview

**TaticAnalytics Core** is the Java backend responsible for turning raw tracking data extracted from football match videos into analytical game metrics.

The input data consists of `X, Y` coordinates of players, the referee, and the ball, typically generated by a computer-vision tracking pipeline. The role of this module is to process that data frame by frame and calculate spatial and temporal statistics such as distance covered, maximum speed, ball possession, and spatial heatmaps.

The project has two entry points today:

- A **standalone console application** (`Main`), the original MVP, used for quick verification and batch inspection of tracking data.
- A **Spring Boot REST API** (`Application`), which exposes the same analytics engine (`AnalyticsService`) over HTTP endpoints.

Its internal design separates domain modeling, data loading, and analytical logic. The Python CV tools can export compatible JSON from calibrated observations. The console entry point uses the bundled sample, the REST API serves the bundled sample by default and accepts uploaded tracking JSON files via `POST /api/v1/analytics/matches` (TA-81), and Java callers can load an external tracking file directly via `JsonFrameParser.loadFromFile(Path)`.

---

## Features

- **Unified tracking data loading (TA-80)**: `JsonFrameParser` (`com.taticanalytics.io`) is the single DTO-based JSON reader used by both the console app and the REST API, supporting raw JSON strings, disk files (`Path`), and classpath resources through one shared validation and mapping pipeline.
- **Validation of the tracking data on load (TA-76)**: coordinates slightly outside the pitch are clamped, entities far outside it (e.g. in pixel scale) are discarded, required root/frame/entity fields are enforced without silent zero defaults, unexpected extra fields are rejected per the v1 contract, unknown entity types are logged as `WARN` and ignored, and the team/ball/id rules of each frame are checked. See [Validation on load](#validation-on-load-ta-76).
- Calculation of **total distance covered** by a player.
- Calculation of **maximum speed** reached by a player.
- Calculation of **ball possession per team**, with a minimum confirmation time and tolerance for short gaps in ball detection.
- Calculation of **ball possession per player**, using the same possession state machine.
- **Spatial heatmap generation** per player (`HeatmapGrid`), with configurable grid resolution and field dimensions.
- **Strategy pattern in the analytics (TA-77)**: each metric algorithm (distance/speed, possession, heatmap) lives in its own class behind the `MetricCalculationStrategy<T>` interface. `AnalyticsService` delegates metric calculations to these strategies. See [Design pattern: Strategy](#design-pattern-strategy-ta-77).
- **Observer pattern for possession (TA-78).** Java callers can subscribe to changes of possessor. The console prints a timeline for the bundled match. See [Observer pattern](#observer-pattern-ta-78).
- A **Spring Boot REST API** (`AnalyticsController` + `MatchStore`) exposing tracked entities, player stats, possession (per player/team), heatmaps, and multipart match uploads (`POST /api/v1/analytics/matches`) with optional `matchId` selection and bounded in-memory retention (TA-81).
- **Global exception handling** (`GlobalExceptionHandler`) returning standardized JSON error responses (`400`, `404`, `413`, `415`, `500`) instead of raw stack traces while logging sanitized diagnostics server-side.
- **CORS configuration (TA-83)** (`WebConfig`) restricting cross-origin browser requests on `/api/v1/analytics/**` to an explicit, configurable list of origins (`taticanalytics.cors.allowed-origins`) with `GET` and `POST` only.
- An **export service** (`ExportService`, a Spring `@Service`) that writes results to JSON and CSV files. The console app uses it to export player stats to CSV when given an output path. See [Running the Project](#running-the-project).

---

## Architecture

```text
                    Tracking JSON (tracking_sample.json)
                                 │
                                 ▼
                         JsonFrameParser
                  (DTO-based, console & REST API)
                                 │
                                 ▼
                Domain Model (FrameData, Entity, Player, Referee, Ball)
                                 │
                                 ▼
                  AnalyticsService (facade, delegates to strategies)
                                 │
                 ┌───────────────┼───────────────┐
                 ▼               ▼               ▼
          PlayerStats     Possession maps   HeatmapGrid
                 │               │               │
                 ▼               ▼               ▼
        Main (console output)        AnalyticsController (JSON over HTTP)
```

- **`model`** — domain entities representing the state of the field at a given moment, plus output objects (`TrackedEntitySummary`, `PlayerStats`, `HeatmapGrid`).
- **`service`** — `AnalyticsService` (the analytics facade) and `MatchStore` (lazy cache for the bundled sample plus bounded FIFO in-memory store for uploaded matches).
- **`service.strategy`** — the analytics algorithms themselves (kinematic calculations, possession state machine, heatmap generation), one class per algorithm behind a common interface (TA-77).
- **`service.event`** — the possession event, observer contract, and timeline collector (TA-78).
- **`io`** — the unified DTO-based JSON parser used by both the console app and the REST API (`JsonFrameParser`, `io.dto.*`) and the export service (`ExportService`).
- **`validation`** — shared coordinate sanitization and per-frame integrity checks.
- **`controller`** — the REST API surface (`AnalyticsController`).
- **`config`** — Spring web configuration (`WebConfig`, CORS).
- **`exception`** — centralized error handling (`GlobalExceptionHandler`).
- **`util`** — shared constants (`MatchConstants`) and log text sanitization (`LogSanitizer`).
- **root (`Main`, `Application`)** — the two entry points: console app and Spring Boot web app.

`AnalyticsService` operates entirely on domain objects and has no dependency on how the tracking data was loaded — `JsonFrameParser` handles ingestion for both `Main` and `AnalyticsController`.

The patterns applied inside these packages, with their classes and trade-offs, are described in [Design Patterns](#design-patterns).

### Frontend architecture decision (TA-87)

The confirmed frontend decision (Linear TA-87) uses JavaFX 21 for the desktop client. FXML defines the layouts, Scene Builder supports visual editing, and the client calls the TaticAnalytics REST API over HTTP. [GitHub issue #47](https://github.com/joseeduardomarinho28-creator/TaticAnalytics/issues/47)

- JavaFX 21 supports JDK 17, which matches the Java core and its CI build. [JavaFX 21 release notes](https://gluonhq.com/products/javafx/openjfx-21-release-notes/)
- FXML keeps layout separate from controller logic. Scene Builder lets the team edit those layouts visually.
- HTTP keeps the desktop client independent of the Java core's classes. The client needs a running API and depends on its endpoints, response formats, and error handling. Another client can use the same API.

José Eduardo owns the frontend and will reduce its scope if the deadline gets tight. The client is a standalone Maven module in [`frontend/`](../frontend/), started under [TA-88](https://github.com/joseeduardomarinho28-creator/TaticAnalytics/issues/48). Its [README](../frontend/README.md) explains how to run and package it.

---

## Design Patterns

| Pattern | Main classes | Package (under `com.taticanalytics`) | Problem it solves here |
| --- | --- | --- | --- |
| [Strategy](#design-pattern-strategy-ta-77) | `MetricCalculationStrategy<T>` and three implementations | `service.strategy` | Keeps each metric algorithm apart from the `AnalyticsService` facade. |
| [Observer](#observer-pattern-ta-78) | `PossessionObserver`, `PossessionTimelineObserver`, `PossessionStrategy` | `service.event`, `service.strategy` | Builds a possession timeline during the calculation. |
| [Data Transfer Object](#data-transfer-object-dto) | `TrackingFileDTO`, `FrameDataDTO`, `EntityDTO` | `io.dto` | Reads untrusted JSON before any domain object exists. |
| [Informal factory](#entity-selection-informal-factory) | `JsonFrameParser.mapEntity` | `io` | Turns the `type` string into a `Player`, `Ball`, or `Referee`. |
| [Immutable objects](#immutable-objects) | `PossessionChangeEvent`, `MetricParams`, `PlayerStats` | `service.event`, `service.strategy`, `model` | Hands out values that receivers cannot reassign. |
| [Dependency injection](#dependency-injection) | `AnalyticsController`, `MatchStore` | `controller`, `service` | Receives collaborators instead of building them. |
| [Centralized error handling](#centralized-error-handling) | `GlobalExceptionHandler` | `exception` | Maps exceptions to HTTP responses in one place. |

Strategy and Observer are Gang of Four patterns. The others are common Java and Spring techniques.

### Design pattern: Strategy (TA-77)

Before TA-77, `AnalyticsService` held every algorithm (about 250 lines), including two almost identical copies of the possession logic (one keyed by player id, one keyed by team id). Each algorithm now lives in its own class in `service.strategy`, all implementing the same interface, and `AnalyticsService` only packs the inputs into a `MetricParams` and delegates.

```mermaid
classDiagram
    class AnalyticsService {
        +calculatePlayerStats(frames, entityId) PlayerStats
        +calculatePossessionTimePerPlayer(frames, radiusMeters)
        +calculatePossessionTimePerTeam(frames, radiusMeters)
        +generatePlayerHeatmap(frames, entityId)
    }
    class MetricCalculationStrategy~T~ {
        <<interface>>
        +calculate(frames, params) T
    }
    class MetricParams {
        <<record>>
    }
    class DistanceSpeedStrategy {
        T = PlayerStats
    }
    class PossessionStrategy {
        T = map from key to seconds
        -keyExtractor
        +perPlayer()$ PossessionStrategy
        +perTeam()$ PossessionStrategy
    }
    class HeatmapStrategy {
        T = HeatmapGrid
    }

    AnalyticsService --> "4" MetricCalculationStrategy : delegates to
    AnalyticsService ..> MetricParams : creates
    MetricCalculationStrategy ..> MetricParams : receives
    MetricCalculationStrategy <|.. DistanceSpeedStrategy
    MetricCalculationStrategy <|.. PossessionStrategy
    MetricCalculationStrategy <|.. HeatmapStrategy
```

The four strategy fields are one `DistanceSpeedStrategy`, two `PossessionStrategy` instances (per player and per team), and one `HeatmapStrategy`.

- **One interface, three result types:** the generic `<T>` lets the same contract return a `PlayerStats`, a `Map<Integer, Double>` or a `HeatmapGrid`.
- **`MetricParams`** (a Parameter Object, implemented as a `record`) carries every possible input (entity id, radius, grid size, field size). Static factories (`forPlayer`, `forPossession`, `forHeatmap`) fill the fields a metric does not use with neutral defaults.
- **No duplication in the possession logic:** `PossessionStrategy` receives a `Function<Player, Integer>` that extracts the key under which the time is credited. `perPlayer()` passes `Player::getId` and `perTeam()` passes `Player::getTeamId`; the algorithm is the same.
- **Analytics facade.** `new AnalyticsService()` builds the default strategies. A second constructor accepts other strategies, so a Java caller can substitute an algorithm.

**Why not keep private methods or a `switch` on a metric name?** Private methods would leave every algorithm in the service, and a `switch` would need one return type and a new branch for each metric. Separate classes can be read and replaced one at a time.

**Trade-offs:** there are more types to navigate, and `MetricParams` offers every field to every algorithm, so the compiler does not show which ones a strategy reads. Spring creates `AnalyticsService` through its no-argument constructor, and the strategies are not beans. Replacing one is a choice made in Java code, not in configuration or over HTTP. `listEntities` is not a metric strategy and stays in the service.

### Observer pattern (TA-78)

`PossessionStrategy` publishes an immutable `PossessionChangeEvent` synchronously to its subscribers and to an observer passed to the call. The per-player strategy reports a new possessor at the confirmation frame and reports loss when active possession clears. During a tolerated gap in ball detection, it keeps the prior state and emits no event. Each event carries `frameId`, `timestamp` in seconds, `previousPlayerId`, `newPlayerId`, and the new possessor's `teamId`. A null player ID means nobody held possession, and `teamId` is null when `newPlayerId` is null.

`AnalyticsService` exposes observation for the per-player strategy through a call-specific observer or a subscription that covers every per-player calculation on the same strategy instance until removed (TA-83). `Main` passes a new `PossessionTimelineObserver` to print the timeline. Direct callers of `PossessionStrategy.perTeam()` can also use `addObserver`. That strategy confirms by team, so after a team has confirmed, it reports a pass to a teammate immediately, even if the receiving player has held the ball for less than the confirmation time. The per-player strategy confirms each receiving player individually. The HTTP endpoints return aggregate metrics. [Limits of observation](#observing-possession-ta-83) · [TA-78 implementation](https://github.com/joseeduardomarinho28-creator/TaticAnalytics/pull/90)

```mermaid
sequenceDiagram
    participant M as Main
    participant S as AnalyticsService
    participant P as PossessionStrategy (per player)
    participant T as PossessionTimelineObserver

    M->>T: new
    M->>S: calculatePossessionTimePerPlayer(frames, radius, timeline)
    S->>P: calculate(frames, params, timeline)
    loop each frame
        opt confirmed player ID changes or possession clears
            P->>T: onPossessionChange(event)
        end
    end
    P-->>S: seconds per player id
    S-->>M: seconds per player id
    M->>T: getEvents()
    T-->>M: copy of the event list
```

**Why not return the events with the result, or scan the frames again?** Returning them would change the `Map<Integer, Double>` contract shared by both possession strategies, including for callers that want only totals. A second pass would repeat the possession state machine. With an observer, the timeline comes out of the same pass, and `PossessionStrategy` knows only the `PossessionObserver` interface.

**Trade-offs:**

- Delivery runs on the calculating thread. A slow observer slows the calculation, and an exception from an observer aborts it.
- Subscriptions stay on the `PossessionStrategy` instance. In the Spring application `AnalyticsService` is a shared singleton bean, so a subscriber added to it receives events from every per-player calculation on its strategy, including concurrent ones, and the events do not say which calculation produced them. The same happens when separate `AnalyticsService` instances share one `PossessionStrategy`. `CopyOnWriteArrayList` protects the subscription list, and the methods of `PossessionTimelineObserver` are synchronized, but a timeline that is subscribed or reused keeps appending and mixes calculations. For a timeline of one calculation, pass a new collector to that call, as `Main` does ([Observing possession](#observing-possession-ta-83)).
- Observation is not part of `MetricCalculationStrategy`. `addPossessionObserver` requires an `instanceof PossessionStrategy`, and the overload that takes an observer requires that exact class, so a substitute per-player strategy of another class cannot publish through the service.

### Data Transfer Object (DTO)

**Where:** the records `TrackingFileDTO`, `FrameDataDTO`, and `EntityDTO` in `com.taticanalytics.io.dto`, consumed by `JsonFrameParser` (`com.taticanalytics.io`).

**Problem:** the file uses names such as `frame_id` and `team_id`, may omit values, and must be checked before it reaches the calculations. Jackson fills the DTOs before any domain object exists. `JsonFrameParser` then checks required fields, entity type, and coordinates before instantiating `FrameData` and `Entity`, and runs `FrameIntegrityChecker` on each instantiated `Entity` (valid `team_id`, single ball, unique `id`) before adding it to `FrameData`. Wrapper types such as `Integer` and `Double` keep a missing value visible as `null`.

**Why not deserialize straight into the domain classes?** The model would carry Jackson input rules, and a missing primitive could silently become zero. **Trade-off:** fields are declared twice and mapped by hand, so a contract change touches the DTOs, the parser, and possibly the model. The DTOs cover input only. The REST API serializes `PlayerStats`, `HeatmapGrid`, and `TrackedEntitySummary` as they are.

### Entity selection (informal factory)

**Where:** the private method `mapEntity` of `JsonFrameParser` (`com.taticanalytics.io`). After checking required fields, rejecting unknown types, and sanitizing the position, a `switch` on the lowercased `type` instantiates a `Player`, `Ball`, or `Referee` before frame integrity is checked. An unknown type or a discarded position yields `null`, and the parser skips that entity; for a non-null `Entity`, `convertToDomain` then calls `FrameIntegrityChecker.accept(frameId, entity)` and discards the already-instantiated entity if it breaks a frame integrity rule (`team_id`, single ball, or unique `id`) instead of adding it to `FrameData`. This is a simple factory method, not the Gang of Four Factory Method or Abstract Factory.

**Why not Jackson polymorphic deserialization (`@JsonTypeInfo`) or a factory hierarchy?** The explicit `switch` keeps validation order, per-entity discards, and unknown-type warnings visible in one method, and three subtypes do not justify more classes. **Trade-off:** a new entity type requires editing the type check and the `switch` in the parser, plus the code that distinguishes subtypes, such as `AnalyticsService.listEntities`.

### Immutable objects

**Where:**

- `PossessionChangeEvent` (`service.event`) is a record, so one observer cannot alter what the next one receives.
- `MetricParams` (`service.strategy`) is a record that carries the inputs of one calculation.
- `PlayerStats` (`model`) has `final` fields and no setters.
- `TrackedEntitySummary` (`model`) is a record returned by the entity listing.

**Why not JavaBeans with setters?** These objects represent finished facts or inputs, and nothing needs to change them after construction. **Trade-off:** a different value requires a new object.

Immutability is not general in the model. `Entity` has `setX` and `setY`, `Player` has `setTeamId`, and `HeatmapGrid.addTime` accumulates values. The entity setters and `FrameData.addEntity` work while a frame is being built and throw `UnsupportedOperationException` after `FrameData.freeze()` ([limits](#framedata)). `MatchStore` applies `List.copyOf` to the frame list and freezes every frame before publishing it, so the sample and the uploads it returns are read-only. Frames taken directly from `JsonFrameParser`, as in `Main`, stay editable. `FrameData.getEntities()` returns a read-only view and `HeatmapGrid.getGrid()` returns a copy. Records are shallow: `FrameDataDTO` and `TrackingFileDTO` hold a list or a `JsonNode`.

### Dependency injection

**Where:** `AnalyticsController` (`controller`) receives `AnalyticsService` and `MatchStore` in its constructor, and `MatchStore` (`service`) receives `JsonFrameParser`. Spring creates these beans (`@RestController`, `@Service`, `@Component`) and passes them in.

**Why not call `new` inside the controller or inject into fields?** Constructor parameters make dependencies explicit and allow `final` fields. Tests can pass their own instances, and the web tests replace beans with `@MockBean`. **Trade-off:** the wiring is resolved by Spring at startup and is less visible than a direct `new`. `Main` runs without Spring and builds its objects itself, and `AnalyticsService` builds its default strategies as described under [Strategy](#design-pattern-strategy-ta-77).

### Centralized error handling

**Where:** `GlobalExceptionHandler` (`com.taticanalytics.exception`), a `@ControllerAdvice` with `@ExceptionHandler` methods. The [REST API](#rest-api) section lists the responses.

**Why not a `try`/`catch` in each endpoint?** One class keeps the JSON error shape and the logging rules consistent, and endpoints stay focused on the request. `AnalyticsController.uploadMatch` still catches `InvalidTrackingDataException`, because only that endpoint knows the failure means a bad upload. It rethrows it as a `ResponseStatusException` for the handler.

**Trade-offs:** the mapping is far from the code that throws. Any `IllegalArgumentException` raised during a request becomes a 400 with its message, even if it comes from a programming error, and an exception without a more specific handler method ends in the generic 500. The console app is outside this mechanism and handles its own failures.

---

## Data Flow

```mermaid
flowchart TD
    A[tracking_sample.json] --> B[JsonFrameParser]
    B --> C["List&lt;FrameData&gt;"]
    C --> D1[Main]
    C --> D2[AnalyticsController]
    D1 --> E[AnalyticsService]
    D2 --> E
    E --> F["PlayerStats / Map&lt;Integer, Double&gt; / HeatmapGrid"]
    F --> G1["Console output"]
    F --> G2["JSON HTTP response"]
    D1 --> G3["Optional player stats CSV via ExportService"]
    E --> G4["Possession change events observed by Main"]
```

`Main` calls `JsonFrameParser.loadSampleData()` directly, while `AnalyticsController` resolves frames through `MatchStore`, which lazily caches the bundled sample and stores up to four uploaded tracking files parsed via `JsonFrameParser.parseUpload(InputStream)`. The parser produces a list of `FrameData` objects populated with domain entities (`Player`, `Referee`, `Ball`). The caller passes the frames to `AnalyticsService` for kinematics, possession, and heatmaps. `Main` prints the results and possession timeline, and can export player stats as CSV. `AnalyticsController` serializes its results as JSON over HTTP.

---

## Domain Model

```mermaid
classDiagram
    class Entity {
        <<abstract>>
        -int id
        -double x
        -double y
    }
    class Player {
        -int teamId
    }
    class Referee
    class Ball
    class FrameData {
        -int frameId
        -double timestamp
        -List~Entity~ entities
    }
    class PlayerStats {
        -double totalDistance
        -Double maxSpeed
    }
    class HeatmapGrid {
        -int rows
        -int cols
        -double fieldWidth
        -double fieldHeight
        -double[][] grid
    }

    Entity <|-- Player
    Entity <|-- Referee
    Entity <|-- Ball
    FrameData "1" --> "*" Entity
```

- **`Entity`** *(abstract)* — base contract for any physical object on the field: an identifier (`id`) and coordinates (`x`, `y`).
- **`Player`** *(extends `Entity`)* — represents an athlete on the field; adds a `teamId` attribute associating the player with a team.
- **`Referee`** *(extends `Entity`)* — represents the match referee, which `Main` prints when listing frame entities.
- **`Ball`** *(extends `Entity`)* — represents the ball; used to identify ball-related entities during possession calculations.
- **`FrameData`** — represents the state of the field at a single instant `T`: a `frameId`, a `timestamp`, and the list of `Entity` objects present in that frame (exposed as a read-only view). `freeze()` makes the frame and its entities read-only.
- **`PlayerStats`** — output object encapsulating the kinematic results calculated for a player, exposing `getTotalDistance()`, `getMaxSpeed()`, and `getMaxSpeedKmh()`.
- **`HeatmapGrid`** — output object encapsulating a spatial grid of accumulated time-on-cell values for a player, exposing `getGrid()` (a deep copy), `getRows()`, and `getCols()`.

---

## Class Guide

### `AnalyticsService`

**Package:** `com.taticanalytics.service`

**Responsibility:** summarizes tracked entities and delegates metric calculations to the configured strategies using `MetricParams`. Per-calculation state is local in the default strategies. An observer passed to one calculation is not retained; the per-player possession strategy retains subscriptions until callers remove them.

**Main methods:** `listEntities(...)`, `calculatePlayerStats(...)`, `calculatePossessionTimePerTeam(...)`, `calculatePossessionTimePerPlayer(...)`, `generatePlayerHeatmap(...)`.

**Relationships:** consumes `List<FrameData>` produced by `JsonFrameParser`; delegates to `DistanceSpeedStrategy`, `PossessionStrategy` (twice: per player and per team) and `HeatmapStrategy`; consumed by `Main` and `AnalyticsController`. It has a no-arg constructor (default strategies) and a constructor that receives the strategies.

**Role in the architecture:** main candidate to become the public facade should the project evolve into a library.

### `MetricCalculationStrategy<T>` / `MetricParams` (TA-77)

**Package:** `com.taticanalytics.service.strategy`

**Responsibility:** `MetricCalculationStrategy<T>` is the common contract of the analytics algorithms: `T calculate(List<FrameData> frames, MetricParams params)`. `MetricParams` is the `record` that carries every possible input (entity id, possession radius, confirmation time in seconds, grid rows/cols, field width/height), with the factories `forPlayer`, `forPossession` and `forHeatmap`.

**Relationships:** implemented by the three strategies below; used by `AnalyticsService`; `MetricParams` takes its defaults from `MatchConstants`.

### `DistanceSpeedStrategy` / `PossessionStrategy` / `HeatmapStrategy` (TA-77)

**Package:** `com.taticanalytics.service.strategy`

**Responsibility:** the algorithms that used to live inside `AnalyticsService`. `DistanceSpeedStrategy` returns a `PlayerStats` (total distance and maximum speed). `PossessionStrategy` returns the possession time per key; `PossessionStrategy.perPlayer()` and `PossessionStrategy.perTeam()` differ only in the function that extracts the key. `HeatmapStrategy` returns a `HeatmapGrid`.

**Relationships:** consume `List<FrameData>` and distinguish `Player` and `Ball`; chosen and called by `AnalyticsService`.

### `PossessionChangeEvent` / `PossessionObserver` / `PossessionTimelineObserver` (TA-78)

**Package:** `com.taticanalytics.service.event`

- `PossessionChangeEvent` is the immutable event record.
- `PossessionObserver` defines `onPossessionChange(PossessionChangeEvent event)`.
- `PossessionTimelineObserver` collects events in arrival order and returns an immutable snapshot from `getEvents()`. Its methods are synchronized, but a timeline shared by several calculations mixes their events. `Main` creates one and passes it to its possession calculation.

### `MatchStore` (TA-81)

**Package:** `com.taticanalytics.service`

**Responsibility:** lazily caches the bundled sample (`sample()`) and keeps the 4 most recently uploaded matches in memory (`register(InputStream)`, `find(String)`). Upload parsing is serialized per instance while readers continue querying already-loaded matches. When full, the oldest upload is evicted only after a new upload parses cleanly; rejected uploads leave cached matches untouched. Uploaded match IDs live until evicted or until the instance restarts.

**Publication (TA-83):** the sample and every upload are [frozen](#framedata) before readers can get them, so concurrent requests share read-only lists, frames, and entities. The store can freeze them because the parser creates new objects on each load and nothing else holds them (exclusive ownership). A reader that already holds an evicted match can finish its calculation, and that match stays in memory while the reader holds it. A slow upload delays other uploads, not reads of loaded matches.

**Relationships:** uses `JsonFrameParser`; consumed by `AnalyticsController`.

### `JsonFrameParser`

**Package:** `com.taticanalytics.io`

**Responsibility:** unified Spring `@Component` (also instantiable directly in plain Java) used by both the console app (`Main`) and the REST API (`AnalyticsController` via `MatchStore`). It deserializes tracking JSON from raw strings, disk files (`Path`), classpath resources, or uploaded streams (`parseUpload(InputStream)`) with Jackson and maps the DTOs into the domain model through one pipeline. Per-frame progress is logged at `DEBUG` level, unknown entity types are sanitized, capped per parse, logged at `WARN` level, and ignored, unexpected extra fields are rejected per the v1 contract, invalid JSON or contract violations throw `InvalidTrackingDataException` (a subclass of `IOException`), and stream/filesystem failures throw `IOException` (or `FileNotFoundException` for a missing classpath resource) with diagnostic context. See [Validation on load](#validation-on-load-ta-76).

**Main methods:** `parseUpload(InputStream inputStream)`, `parseJsonString(String jsonContent)`, `loadFromFile(Path filePath)`, `loadFromClasspath(String resourceName)`, `loadSampleData()`.

**Relationships:** produces `List<FrameData>`; consumed by `Main` and `MatchStore`; uses `CoordinateSanitizer`, `FrameIntegrityChecker`, and `LogSanitizer`.

### `TrackingFileDTO` / `FrameDataDTO` / `EntityDTO`

**Package:** `com.taticanalytics.io.dto`

**Responsibility:** Java records that mirror the root, frame, and entity objects before `JsonFrameParser` maps them into the domain model. Frame `frameId` and `timestamp` (TA-80) and entity `id`, `teamId`, `x`, and `y` (TA-76) use wrapper types so missing or `null` values are detected instead of silently defaulting to zero. Unexpected extra properties fail deserialization per the v1 contract, while the root DTO retains `match_info` as optional metadata on the Java side.

### `CoordinateStatus` / `CoordinateValidator` (TA-76)

**Package:** `com.taticanalytics.validation`

**Responsibility:** `CoordinateStatus` is an enum with the three possible answers for a position: `INSIDE`, `WITHIN_MARGIN` and `OUT_OF_RANGE`. `CoordinateValidator` is a stateless utility class that answers the question: `classify(x, y)` says in which zone a point is (`NaN` counts as out of range) and `clamp(value, max)` pushes a value into `[0, max]`. It only classifies; what to do with each answer is decided by the caller.

**Relationships:** uses `MatchConstants` (`FIELD_LENGTH`, `FIELD_WIDTH`, `COORDINATE_MARGIN`); used by `CoordinateSanitizer`.

### `CoordinateSanitizer` (TA-76)

**Package:** `com.taticanalytics.validation`

**Responsibility:** applies the coordinate policy to every entity reading of ONE tracking file (keep, clamp, or discard) and counts what it did. At the end of the load it logs one summary line and, if more than `COORDINATE_ALERT_RATIO` (5%) of the readings needed correction, an extra alert. It holds counters, so it is NOT a Spring bean: `JsonFrameParser` creates a new one per parse.

**Main methods:** `sanitize(int entityId, double x, double y)` (returns an `Optional<Position>`, empty when the entity must be discarded), `logSummary()`, `getCorrectedRatio()`.

**Relationships:** used by `JsonFrameParser`; uses `CoordinateValidator`.

### `FrameIntegrityChecker` (TA-76)

**Package:** `com.taticanalytics.validation`

**Responsibility:** checks the structure of the entities of each frame: a player's `team_id` must be 1 or 2, there is at most one ball per frame, and ids are unique across players, ball and referees. An entity that breaks a rule is discarded with a `WARN` (the first one wins), and the frame is kept. Like the sanitizer, it holds state (the ids already seen in the current frame), so `JsonFrameParser` creates a new one per parse.

**Main methods:** `startFrame()` (must be called at the start of every frame), `accept(int frameId, Entity entity)`, `logSummary()`.

**Relationships:** used by `JsonFrameParser`.

### `ExportService`

**Package:** `com.taticanalytics.io`

**Responsibility:** exports arbitrary data (stats, heatmaps) to JSON and CSV files on disk. It is a Spring bean (`@Service`) and is used by `Main`, which builds one row per player (`playerId`, `teamId`, `totalDistance`, `maxSpeed`) and calls `exportPlayerStatsToCsv`. The output path is always a parameter, never a constant inside the class, and missing parent folders are created automatically. It is not called from the REST API yet.

**Main methods:** `exportToJson(T data, String filePath)`, `exportPlayerStatsToCsv(...)`, `exportHeatmapToCsv(...)`.

### `AnalyticsController`

**Package:** `com.taticanalytics.controller`

**Responsibility:** exposes `AnalyticsService`'s capabilities and multipart match uploads as a REST API under `/api/v1/analytics`. See [REST API](#rest-api) for the endpoint list.

**Relationships:** depends on `AnalyticsService` and `MatchStore` via constructor injection.

### `WebConfig`

**Package:** `com.taticanalytics.config`

**Responsibility:** registers a `CorsFilter` scoped to `/api/v1/analytics/*` (`/api/v1/analytics/**`) using explicit HTTP(S) origins from `taticanalytics.cors.allowed-origins` (defaulting to `http://localhost:3000` and `http://127.0.0.1:3000`). Normalizes explicit default ports (`:80` for `http`, `:443` for `https`), rejects wildcards, paths, or malformed entries at startup, and permits only `GET` and `POST` with `Accept` and `Content-Type` headers without credentials. Running before `DispatcherServlet` preserves CORS headers on `413`/`415` responses for allowed origins and rejects blocked origins with `403` before multipart parsing.

### `GlobalExceptionHandler`

**Package:** `com.taticanalytics.exception`

**Responsibility:** maps parameter type mismatches, `IllegalArgumentException`, and invalid multipart requests to HTTP 400; `ResponseStatusException` to its HTTP status (400 for invalid uploaded tracking JSON with a friendly client message and a sanitized `WARN` diagnostic server-side, 404 for unknown/evicted `matchId`); `MaxUploadSizeExceededException` to HTTP 413; and `HttpMediaTypeNotSupportedException` to HTTP 415. For unexpected exceptions (including internal `IOException` failures while reading the sample or an upload stream) it logs the underlying exception server-side at `ERROR` (TA-67) and returns a generic HTTP 500 JSON response.

### `Entity` *(abstract)*

**Package:** `com.taticanalytics.model`

**Responsibility:** base contract guaranteeing that every physical object on the field has an identifier and coordinates. `setX` and `setY` (and `Player.setTeamId`) work while a frame is being built and throw `UnsupportedOperationException` after its `freeze()`.

**Public API change (TA-83):** `id`, `x`, and `y` changed from `protected` to `private`, and `id` is now `final`. A subclass outside this project that accessed those fields no longer compiles, and one compiled against the earlier classes fails with `IllegalAccessError` when it reaches the access. It has to use `getId()`, `getX()`, `getY()`, and `setX`/`setY` before the frame is frozen. Writable fields would let a subclass change a published entity, so the incompatibility is accepted.

**Relationships:** superclass of `Player`, `Referee`, and `Ball`; aggregated by `FrameData`.

### `Player` *(extends `Entity`)*

**Package:** `com.taticanalytics.model`

**Responsibility:** represents an athlete on the field; adds `teamId`.

**Relationships:** used by `DistanceSpeedStrategy`, `PossessionStrategy` and `HeatmapStrategy`; `AnalyticsService.listEntities` also reads it.

### `Referee` *(extends `Entity`)*

**Package:** `com.taticanalytics.model`

**Responsibility:** represents the match referee.

**Relationships:** handled explicitly by `Main`.

### `Ball` *(extends `Entity`)*

**Package:** `com.taticanalytics.model`

**Responsibility:** represents the ball on the field.

**Relationships:** used by `PossessionStrategy` to find the possessor; `AnalyticsService.listEntities` also summarizes it.

### `FrameData`

**Package:** `com.taticanalytics.model`

**Responsibility:** groups all objects on the field at a single instant `T`.

**Encapsulation (TA-73):** `getEntities()` returns a read-only view of the internal list, so `add`, `remove` and `clear` on it throw `UnsupportedOperationException`. The only way to add an entity is `addEntity(Entity)`. While the frame is being built, its entities can still be changed through their own methods.

**Freezing (TA-83):** `freeze()` ends the building phase and cannot be undone. Afterwards `addEntity`, `setX`, `setY`, and `setTeamId` throw `UnsupportedOperationException`. Its limits:

- **Exclusive ownership is the caller's duty.** An entity instance shared with another frame becomes read-only there too. The method does not detect sharing.
- **Only the state of `FrameData`, `Entity`, and `Player` is covered.** Fields added by a subclass written elsewhere stay as that class defines them.
- **No synchronization of its own.** Freeze first, then hand the frame to other threads through a lock or a concurrent collection, as `MatchStore` does.

Frames returned directly by `JsonFrameParser` (as in `Main`) or built by a Java caller are not frozen unless the caller freezes them.

**Relationships:** contains `Entity` objects; consumed by `AnalyticsService` and produced by `JsonFrameParser`.

### `PlayerStats`

**Package:** `com.taticanalytics.model`

**Responsibility:** output object encapsulating a player's kinematic results.

**Main methods:** `getTotalDistance()`, `getMaxSpeed()`, `getMaxSpeedKmh()`.

**Relationships:** produced by `DistanceSpeedStrategy` and returned through `AnalyticsService`; consumed by `Main` and `AnalyticsController`.

### `HeatmapGrid`

**Package:** `com.taticanalytics.model`

**Responsibility:** output object encapsulating a spatial grid of accumulated time per cell for a player.

**Main methods:** `addTime(double x, double y, double deltaTime)`, `getGrid()`, `getRows()`, `getCols()`.

**Encapsulation (TA-73):** `getGrid()` returns a deep copy of the matrix (each row is copied; a plain `grid.clone()` would be a shallow copy that still shares the rows), so changing the returned matrix never changes the heatmap. The copy is made on every call, which is irrelevant for the default 10x15 grid.

**Edge behavior (TA-76):** a position exactly on the far edge of the pitch (`x = 105.0` or `y = 68.0`) is valid and counts in the last column/row; before, its index was one past the end and the time was silently dropped. A position outside the pitch (including `NaN`) is ignored; before, a small negative value such as `x = -0.5` was wrongly counted in column 0 because casting to `int` truncates toward zero.

**Relationships:** produced by `HeatmapStrategy` and returned through `AnalyticsService`; consumed by `Main` and `AnalyticsController`.

### `MatchConstants`

**Package:** `com.taticanalytics.util`

**Responsibility:** central holder for fixed configuration values (field dimensions, possession radius, possession confirmation threshold `POSSESSION_CONFIRMATION_SECONDS`, default heatmap grid resolution, and, since TA-76, the coordinate tolerance `COORDINATE_MARGIN` and the alert threshold `COORDINATE_ALERT_RATIO`), avoiding magic numbers scattered through the business logic.

### `Main`

**Package:** `com.taticanalytics` (root)

**Responsibility:** loads tracking frames through `JsonFrameParser` and prints frames, kinematic stats, possession totals and timeline, and a heatmap. An output path as the first argument enables CSV export for all players. If the tracking file cannot be loaded (`IOException`), `Main` reports the error to `System.err` and exits with code `1`.

### `Application`

**Package:** `com.taticanalytics` (root)

**Responsibility:** entry point of the Spring Boot web application; bootstraps the embedded server and the whole `@RestController` / `@Service` / `@Component` ecosystem.

---

## Core API (Java)

### `AnalyticsService`

| Method | Returns | Description |
| --- | --- | --- |
| `listEntities(List<FrameData> frames)` | `List<TrackedEntitySummary>` | Summarizes each tracked entity by ID and type across the provided frames. |
| `calculatePossessionTimePerPlayer(List<FrameData> frames, double radiusMeters, double confirmationSeconds, PossessionObserver observer)` | `Map<Integer, Double>` | Same totals with explicit confirmation time, reporting confirmed changes of this call to `observer` (not null). See [Observing possession](#observing-possession-ta-83). |
| `calculatePossessionTimePerPlayer(List<FrameData> frames, double radiusMeters, PossessionObserver observer)` | `Map<Integer, Double>` | Uses `MatchConstants.POSSESSION_CONFIRMATION_SECONDS` and reports confirmed changes of this call to `observer` (not null). |
| `calculatePlayerStats(List<FrameData> frames, int entityId)` | `PlayerStats` | Calculates total distance covered and maximum speed for the given entity across the provided frames. |
| `calculatePossessionTimePerTeam(List<FrameData> frames, double radiusMeters, double confirmationSeconds)` | `Map<Integer, Double>` | Calculates ball possession time (in seconds) per `teamId` with explicit confirmation time (`0` for immediate switching). |
| `calculatePossessionTimePerTeam(List<FrameData> frames, double radiusMeters)` | `Map<Integer, Double>` | Calculates ball possession time (in seconds) per `teamId` using `MatchConstants.POSSESSION_CONFIRMATION_SECONDS`. |
| `calculatePossessionTimePerPlayer(List<FrameData> frames, double radiusMeters, double confirmationSeconds)` | `Map<Integer, Double>` | Calculates ball possession time (in seconds) per `playerId` with explicit confirmation time (`0` for immediate switching). |
| `calculatePossessionTimePerPlayer(List<FrameData> frames, double radiusMeters)` | `Map<Integer, Double>` | Calculates ball possession time (in seconds) per `playerId` using `MatchConstants.POSSESSION_CONFIRMATION_SECONDS`. |
| `generatePlayerHeatmap(List<FrameData> frames, int entityId, int rows, int cols, double fieldWidth, double fieldHeight)` | `HeatmapGrid` | Generates a spatial time-on-cell heatmap for the given entity, with custom grid resolution and field dimensions. |
| `addPossessionObserver(PossessionObserver observer)` | `void` | Subscribes to changes during per-player possession calculations only (the facade does not expose observers for `calculatePossessionTimePerTeam`, though `PossessionStrategy.perTeam()` accepts direct `addObserver` subscriptions and emits player IDs). Throws `UnsupportedOperationException` if the configured per-player strategy does not support events. |
| `removePossessionObserver(PossessionObserver observer)` | `void` | Removes the subscription from the per-player possession strategy. |

Overloaded variants of `calculatePossessionTimePerTeam`, `calculatePossessionTimePerPlayer`, and `generatePlayerHeatmap` exist that fall back to `MatchConstants` defaults.

`new AnalyticsService()` uses the default strategies. A second constructor, `AnalyticsService(distanceSpeedStrategy, playerPossessionStrategy, teamPossessionStrategy, heatmapStrategy)`, accepts other implementations of `MetricCalculationStrategy` (TA-77).

#### Observing possession (TA-83)

For a timeline of one calculation, pass a new `PossessionTimelineObserver` to that call, as the console app does:

```java
PossessionTimelineObserver timeline = new PossessionTimelineObserver();
analytics.calculatePossessionTimePerPlayer(frames, MatchConstants.BALL_CONTROL_RADIUS, timeline);
```

- Subscriptions belong to the strategy instance. Subscribers also receive the events of calls that pass their own observer; only that observer is limited to its call. Remove a temporary subscription in a `finally` block.
- An instance that is both subscribed and passed to the call receives each event once.
- Delivery runs on the calculating thread, subscribers first. An exception from a receiver aborts the calculation, and later receivers, including the one passed to the call, miss that event.
- The overload with an observer throws `UnsupportedOperationException` for other `MetricCalculationStrategy` implementations and for subclasses of `PossessionStrategy`, so a custom `calculate(frames, params)` is never skipped. The other overloads keep calling it. `addPossessionObserver` still accepts a subclass; whether events are published then depends on that subclass.

### `PlayerStats`

| Method | Returns | Description |
| --- | --- | --- |
| `getTotalDistance()` | `double` | Approximate distance covered by the player, in meters. See [Distance](#distance). |
| `getMaxSpeed()` | `Double` | Maximum speed over a 0.5 s window in m/s, or `null` if unavailable. |
| `getMaxSpeedKmh()` | `Double` | Maximum speed over a 0.5 s window in km/h, or `null` if unavailable. |

### `HeatmapGrid`

| Method | Returns | Description |
| --- | --- | --- |
| `getGrid()` | `double[][]` | A deep copy of the accumulated time-per-cell matrix. Changing it does not change the heatmap. |
| `getRows()` | `int` | Number of grid rows. |
| `getCols()` | `int` | Number of grid columns. |

### `JsonFrameParser`

| Method | Returns | Description |
| --- | --- | --- |
| `parseUpload(InputStream inputStream)` | `List<FrameData>` | Parses a complete uploaded tracking JSON stream (rejecting trailing tokens) through the unified validation pipeline. Throws `InvalidTrackingDataException` (subclass of `IOException`) on malformed JSON, invalid UTF-8, extra properties, or contract violations, and plain `IOException` on underlying stream read failures. |
| `parseJsonString(String jsonContent)` | `List<FrameData>` | Deserializes a JSON string into DTOs, validates contract/TA-76 rules, and maps it into the domain model. Throws `InvalidTrackingDataException` (subclass of `IOException`) on malformed JSON, extra properties, or missing required fields. |
| `loadFromFile(Path filePath)` | `List<FrameData>` | Loads and parses a tracking JSON file from disk. Throws `FileNotFoundException` if missing, `InvalidTrackingDataException` for invalid JSON/contract data, or `IOException` for filesystem errors, with the file path in the message and the underlying cause chained. |
| `loadFromClasspath(String resourceName)` | `List<FrameData>` | Reads a bundled classpath resource (relative to `src/main/resources`) and parses it. Throws `FileNotFoundException` with the resource name if missing, or `IOException` (`InvalidTrackingDataException` for invalid JSON/contract data) with the resource name and cause if reading/parsing fails. |
| `loadSampleData()` | `List<FrameData>` | Convenience method that loads and parses the bundled `tracking_sample.json` from the classpath. |

---

## REST API

Clients can upload a v1 tracking JSON file with `POST /api/v1/analytics/matches` and pass the returned `matchId` to any analytics `GET` endpoint under `/api/v1/analytics`. When `matchId` is omitted, each endpoint uses the bundled sample dataset (`tracking_sample.json`).

| Method | Path | Query Params / Body | Description |
| --- | --- | --- | --- |
| `POST` | `/matches` | `multipart/form-data` part `file` | Parses and registers an uploaded tracking JSON v1 document; returns `201 Created` with `{"matchId": "<UUID>"}`. |
| `GET` | `/players` | `matchId` (optional) | Lists the distinct players, referees, and ball observed in the match. |
| `GET` | `/player/{id}/stats` | `matchId` (optional) | Returns `PlayerStats` for the given player `id`. Both speed fields are `null` when no complete 0.5 s window is available. |
| `GET` | `/possession/players` | `radius`, `confirmationSeconds`, `matchId` (optional) | Returns possession time per player (`Map<Integer, Double>`). |
| `GET` | `/possession/teams` | `radius`, `confirmationSeconds`, `matchId` (optional) | Returns possession time per team (`Map<Integer, Double>`). |
| `GET` | `/ball-in-play` | `matchId` (optional) | Returns the estimated time in play in seconds as `{"ballInPlaySeconds": 0.967}` for the bundled sample. |
| `GET` | `/player/{id}/heatmap` | `rows`, `cols`, `fieldWidth`, `fieldHeight`, `matchId` (optional) | Returns a `HeatmapGrid` for the given player `id`. |

**Match uploads and retention (TA-81).** `POST /api/v1/analytics/matches` parses the `file` multipart field through `JsonFrameParser.parseUpload(InputStream)` (rejecting trailing JSON tokens, extra properties, duplicate root `frames` fields, invalid UTF-8, and missing required v1 fields). Each API instance keeps the **4 most recently uploaded matches** in memory alongside the bundled sample. Once full, the next valid upload evicts the oldest uploaded match; a rejected upload never evicts existing matches. Uploaded `matchId` values remain valid until evicted or until the API restarts.

Default multipart limits are **640 MiB per file** and **641 MiB per request**, configurable via `spring.servlet.multipart.max-file-size` and `spring.servlet.multipart.max-request-size`. With `spring.servlet.multipart.file-size-threshold=0B`, the server writes multipart parts to temporary disk before the parser reads the JSON one frame at a time. The JavaFX client accepts `.json` files up to the same **640 MiB** (671,088,640 bytes) and streams them from disk. Its upload deadline covers the transfer, server processing and response: 60 seconds by default (`taticanalytics.api.upload-timeout-ms`) plus one second per whole MiB of the file. The client limit is fixed, so raising the server limits does not raise it. To send a request directly, use for example `curl.exe --fail-with-body -F "file=@match.json;type=application/json" "http://127.0.0.1:18081/api/v1/analytics/matches"`.

**Concurrent uploads and disk capacity (TA-126).** `MatchStore` parses one upload at a time, while the server can receive multiple multipart bodies in parallel. Size the temporary directory (`spring.servlet.multipart.location`) for parts still arriving and parts waiting to be processed. Six simultaneous copies of the [486.84 MiB synthetic match](../java_core/README.md#90-minute-match-ta-126) use about 2.85 GiB for the files alone. Allow about 3.1 GiB with headroom for that workload, or more than 3.75 GiB for six uploads at the 640 MiB file limit.

**Heap sizing (TA-126).** For four 90-minute matches similar to the benchmark, provision at least **1.5 GiB of Java heap** (`-Xmx1536m`). Use **2 GiB** (`-Xmx2g`) for headroom during new uploads and concurrent reads. The fifth match is built while the four cached matches are still live, and active queries can retain evicted matches. Multipart limits bound incoming bytes, and `MatchStore` caps the retained match count. Heap usage depends on the number of frames and entities, and there is no heap budget enforced for parsed objects. With `-XX:+ExitOnOutOfMemoryError`, the JVM exits if it runs out of memory. After a restart, previously uploaded matches must be uploaded again.

`GET /api/v1/analytics/players` returns `200 OK` with a JSON array sorted by ascending `id`, then alphabetically by `type`. Each `(id, type)` pair has one entry. The player selector filters the response to entries where `type == "player"`. JSON object properties can appear in any order.

`frame_count` counts the frames in which the entity appears, once per frame. For a player, `team_id` is the valid team (`1` or `2`) observed most often across those appearances. A tie or no valid team observations yields `null`. The ball and referees also have `team_id` set to `null`. A match with no entities returns `200 OK` with `[]`.

Example response for a match with three tracked entities.

```json
[
  {"id": 0, "type": "ball", "team_id": null, "frame_count": 30},
  {"id": 1, "type": "player", "team_id": 1, "frame_count": 30},
  {"id": 1000, "type": "referee", "team_id": null, "frame_count": 30}
]
```

**Player ids (TA-107).** The stats and heatmap endpoints match an id only to a `Player`. A request for an id with no matching player returns `200 OK` with zero-valued stats or a heatmap whose cells are all zero. The bundled sample has player ids `1` through `8`.

Each query parameter is optional and uses its own default when omitted. [TA-68 implementation](https://github.com/joseeduardomarinho28-creator/TaticAnalytics/pull/91)

| Query parameter | Accepted value | Default |
| --- | --- | --- |
| `matchId` (all analytics `GET` endpoints) | UUID returned by `POST /api/v1/analytics/matches` | Bundled sample (`tracking_sample.json`) |
| `radius` (both possession endpoints) | Finite number in meters, strictly between 0 and 50 | 2 m |
| `confirmationSeconds` (both possession endpoints) | Finite number in seconds, greater than or equal to 0 (`0` = immediate switch) | 0.3 s |
| `rows` | Integer from 1 through 100, inclusive | 10 |
| `cols` | Integer from 1 through 100, inclusive | 15 |
| `fieldWidth` (x-axis extent) | Finite number in meters, strictly greater than 0 | 105 m |
| `fieldHeight` (y-axis extent) | Finite number in meters, strictly greater than 0 | 68 m |

`GlobalExceptionHandler` returns JSON with `timestamp`, `status`, `error`, and `message`.

| Request / condition (relative to the API base path) | HTTP | `error` | `message` |
| --- | --- | --- | --- |
| `/player/abc/stats` | `400` | `Invalid Parameter Type` | `Parameter 'id' should be of type int` |
| `/player/7/heatmap?rows=1.5` | `400` | `Invalid Parameter Type` | `Parameter 'rows' should be of type Integer` |
| `/possession/players?radius=-1` or `/possession/teams?radius=50` | `400` | `Bad Request` | `Parameter 'radius' must be a finite number strictly between 0 and 50 meters` |
| `/possession/players?confirmationSeconds=-0.1` or `/possession/teams?confirmationSeconds=NaN` | `400` | `Bad Request` | `Parameter 'confirmationSeconds' must be a finite number greater than or equal to 0` |
| `/player/7/heatmap?rows=-1` | `400` | `Bad Request` | `Parameter 'rows' must be an integer between 1 and 100 inclusive` |
| `/player/7/heatmap?fieldHeight=Infinity` | `400` | `Bad Request` | `Parameter 'fieldHeight' must be a finite number greater than 0` |
| `POST /matches` with invalid JSON, invalid UTF-8, or v1 parser validation error | `400` | `Bad Request` | `Arquivo de rastreamento inválido. Envie um documento JSON no formato v1.` |
| `POST /matches` missing multipart part `file` or malformed multipart body | `400` | `Bad Request` | `Envie o arquivo de rastreamento no campo 'file' de uma requisição multipart.` |
| Any `GET` endpoint with empty, unknown, or evicted `matchId` | `404` | `Not Found` | `Partida não encontrada. Confira o matchId ou envie o arquivo novamente.` |
| `POST /matches` exceeding `max-file-size` or `max-request-size` | `413` | `Payload Too Large` | `O arquivo ou a requisição excede o limite de tamanho permitido para upload.` |
| `POST /matches` with `Content-Type` other than `multipart/form-data` | `415` | `Unsupported Media Type` | `Envie o arquivo de rastreamento com Content-Type multipart/form-data.` |

For `400` upload rejections, the API preserves the friendly client message while logging a sanitized, length-bounded parser diagnostic (field/line/column) at `WARN` level server-side. Genuine internal I/O failures while reading the sample or an upload stream, as well as other unexpected exceptions, return HTTP `500` with `error` set to `Internal Server Error` and a generic message, and are logged once at `ERROR` level.

**Oversized uploads (`413`) and HTTP/1.1 clients (Java 17).** For requests using `Transfer-Encoding: chunked`, the server can only detect an oversized upload after reading past the file or request limit. By then, it can have received and spooled data close to the limit. Tomcat's bounded `max-swallow-size` limits how much of the rejected body it reads. When an upload exceeds the limit by more than the swallow buffer over HTTP/1.1, Tomcat may close the TCP connection right after writing the `413` response. In loopback verification, `curl.exe` and Python `http.client` reliably receive `413`, whereas JDK 17's `java.net.http.HttpClient` can raise an `IOException` before reading the `413` status (both with and without `expectContinue(true)`). Clients should check their file size against the configured server limit (640 MiB by default) before uploading and handle an `IOException` as a possible early close after size rejection.

**Local loopback vs. exposing the API (TA-83).** `WebConfig` restricts browser CORS on `/api/v1/analytics/**` to the explicit origins in `taticanalytics.cors.allowed-origins` (default: `http://localhost:3000,http://127.0.0.1:3000`), allowing `GET` and `POST`, headers `Accept` and `Content-Type`, and no credentials. Explicit default ports (`:80` for `http`, `:443` for `https`) are normalized to match browser `Origin` headers, and setting an empty value disables cross-origin browser access. Unlisted origins, disallowed methods, or disallowed preflight headers receive HTTP `403 Forbidden` without `Access-Control-Allow-Origin` (rejected before multipart parsing), while allowed origins preserve CORS headers on `413`/`415` upload errors (subject to Tomcat's early connection close under `max-swallow-size` above). Native HTTP clients (JavaFX, `curl`) and same-origin requests do not require CORS. However, `POST /api/v1/analytics/matches` still has no authentication: omitting `--server.address=127.0.0.1` binds to all network interfaces (`0.0.0.0`), allowing any reachable non-browser client—or a page served from an allowed origin—to upload four files and evict cached matches. Keep the server bound to `127.0.0.1` for local development and do not expose it directly on external networks without authentication and a reverse proxy. See [`java_core/README.md`](../java_core/README.md#local-use-and-cors-policy) and [WebConfig](../java_core/src/main/java/com/taticanalytics/config/WebConfig.java).

---

### Local match library (TA-179)

The library persists a copy of each saved tracking JSON v1 file, with editable metadata in a separate file. The default directory is `<user home>/.taticanalytics/library`. Set `taticanalytics.library.directory` to use another directory. Saving to the library is explicit. Existing `POST /matches` uploads, including JavaFX uploads, still register matches only in memory.

All paths below are relative to `/api/v1/analytics`.

| Method | Path | Request | Successful response |
| --- | --- | --- | --- |
| `POST` | `/library` | Multipart `file` with the tracking JSON and `metadata` with Content-Type `application/json` | `201 Created` with `{"entry": {"id": "<UUID>", "metadata": {...}, "savedAt": "2026-12-17T12:00:00Z"}, "created": true}`. Byte-for-byte duplicates return `200 OK` with the existing entry and `"created": false`. |
| `GET` | `/library` | None | `200 OK` with an array of entries. |
| `PUT` | `/library/{id}` | JSON metadata replacing the previous values | `200 OK` with the updated entry and its original `savedAt`. |
| `DELETE` | `/library/{id}` | None | `204 No Content` after deleting the stored copy. |
| `POST` | `/library/{id}/open` | None | `201 Created` with `{"matchId": "<UUID>"}` for the analytics endpoints. |

Metadata requires `homeTeam` and `awayTeam`. Omit `competition` or supply `null` to clear it. Each supplied field must contain 1 to 120 UTF-16 code units after trimming surrounding whitespace. Invalid metadata or tracking data returns `400` on save, and multipart size limits are shared with `POST /matches`. Missing entries return `404`. Entries with missing files, invalid metadata or a tracking file size that differs from its saved size are skipped in the list. If an entry's stored tracking JSON fails validation on open, the API returns `409`.

The optional metadata field `homeTeamId` is the tracking `team_id` of the home team. It accepts the integer `1` or `2` from the v1 tracking contract. The other ID is the away team. Omit the field or send `null` when the assignment is unknown or to clear it during an edit. Existing entries without the field return `null`. Editing saves the assignment alongside the names and competition. Duplicate uploads return the existing assignment.

`savedAt` is a server-generated ISO 8601 UTC timestamp for when the tracking file was first added to the library. It appears on entries returned by save, list and edit. Edits and duplicate imports preserve the original timestamp. Entries created before this field was added return `null`.

Each successful open registers a fresh `matchId` in the same four-match memory store used by uploads. If an analytics request returns `404` after eviction or a restart, open the library entry again. Deletion removes the persistent entry, and IDs already registered in memory follow the usual retention rules.

The existing origin allowlist applies to library routes. CORS permits `PUT` and `DELETE` on library item paths, along with the existing `GET` and `POST` policy on the collection and open paths. Run the server on loopback for local use.

## Input Data

Both Java entry points load the [bundled sample](../java_core/src/main/resources/tracking_sample.json) from the classpath (TA-70), using the resource name `tracking_sample.json`. The [copy at the repository root](../tracking_sample.json) is available for tools that read files directly. To load an external file in Java, use `JsonFrameParser.loadFromFile(Path filePath)`.

### Tracking JSON v1 contract

The [Python exporter](../cv_pipeline/src/exporter.py) writes files for the Java core. The [Python validator](../cv_pipeline/src/validate_output.py) checks the producer contract before ingestion. The [full v1 contract](reference/tracking-json-v1.md) records the format agreement, a worked example, and the differences between exporter, validator, and reader behavior.

| Object | Fields and rules |
| --- | --- |
| Root | `match_info` and `frames`. The validator requires a non-empty array of frames. |
| `match_info` | Non-empty `video_name`, positive finite `frame_rate` in frames per second, and `resolution` with positive integer `width` and `height` in pixels. The Java analytics use the timestamps in the frames. |
| Frame | `frame_id` starts at 1 and increases by one for every decoded frame. `timestamp` is in seconds, increases strictly, and is written as `round(frame_id / frame_rate, 3)`. The validator checks it within 0.002 seconds. Use `entities: []` for a frame with no usable observations. |
| Entity | `id`, `type`, `team_id`, `x`, and `y`. Ids are integers unique within a frame and must keep a single `type` across the entire file. Players have `id >= 1` and `team_id` 1 or 2. The ball uses id 0. The producer emits dense player ids in `1..999_999` and dense referee ids from `1_000_000` upward (TA-125); for v1 backwards compatibility, the validator still accepts referee ids from `1000` upward as long as no id is used for two different types anywhere in the file. Ball and referee team ids are `null`. The corresponding types are `player`, `ball`, and `referee`. |

The Java reader requires exactly one root `frames` field. A second occurrence is invalid even if both values are valid arrays. The reader deserializes and validates each frame before continuing through the document, so the diagnostic reports the first fatal error detected in that order. For example, a missing timestamp in the first frame is reported before an unexpected field in a later frame. The API returns the same generic `400 Bad Request` and logs the parser diagnostic server-side.

A frame can contain up to 22 players and one ball. Coordinates are finite, in meters and within the pitch bounds. The exporter rounds them to two decimal places. The validator warns about excess precision, empty frames, and repeated positions. It rejects schema violations, a change in entity type for the same id anywhere in the file, and movement between adjacent frames exceeding 40 km/h for a player or referee, or 100 km/h for the ball (see `--max-ball-speed-kmh`).

From the repository root, validate the bundled sample with:

```bash
python cv_pipeline/src/validate_output.py java_core/src/main/resources/tracking_sample.json
```

Exit code `1` indicates errors. Warnings can accompany exit code `0`. See the [CV export instructions](../cv_pipeline/README.md#json-export-and-validation-ta-61-and-ta-62) for exporting prepared observations. `JsonFrameParser` applies the ingestion checks below.

### Producer export rules (TA-122, TA-125)

`cv_pipeline/src/export_rules.py` runs before the exporter so that its output satisfies the v1 limits. The v1 contract stays backwards-compatible, nothing is interpolated, movement and per-frame limits come from `validate_output.py`, and the producer id ranges (`1..999_999` for players, `1_000_000+` for referees) come from `exporter.EXPORT_REFEREE_ID_BASE`. Frames must be numbered 1, 2, 3, ..., and invalid arguments or tracker ids raise `ValueError`.

The rules apply in this order:

| Case | Rule |
|---|---|
| A person alternates between player and referee | One type for the whole sequence: the majority of that tracker id's observations (tie: player). A referee observation turned into a player takes the track's most frequent team. |
| Outside the field beyond the clamp tolerance | The position is omitted and never used as a reference. |
| Short player track | Player tracks with fewer than `export.min_player_trail_frames` positions inside the field (default 15) are omitted and get no id. Referees and the ball are not filtered. |
| Ball faster than `export.max_ball_speed_kmh` (default 100 km/h, TA-129) | Compared only with the ball detected in the immediately previous frame, whether or not that one was exported. Without a detection there, the position is accepted. |
| Almost stationary ball (TA-141, experimental, off by default) | With `export.stationary_ball_min_seconds` set to 6, a ball position within 0.5 m of observations in at least six one-second intervals is omitted when people are detected but none is within 3 m in that frame. A real ball can disappear while the taker waits farther away. See the [experimental filter and its evaluation limits](../cv_pipeline/README.md#optional-stationary-ball-filter-ta-141). |
| Player or referee faster than 40 km/h | The position is omitted. Each one is compared with the last exported position of the same identity over the elapsed time, so one error does not remove the trail. |
| Wrong first observation (players, referees) | The first reference is the earliest position that one of the next two observations agrees with; earlier ones are omitted. If none is confirmed, the first is kept. Positions out by the player limit take no part in this choice. |
| More than 22 players in a frame | The limit applies to the players that pass the speed and start rules: the lowest confidence ones are omitted (ties: higher tracker id). Such a position is never a reference and is counted as `player_limit`, even if it also precedes the start. A referee observation turned into a player may lack a confidence, which counts as 0; an invalid value still raises `ValueError`. |
| Player and referee ids | Players are renumbered densely from `1` by first export, up to `999_999` (`MAX_PLAYER_ID`, TA-125). A tracker id keeps its number, also when it returns after a gap. Ids are never recycled: needing a 1,000,000th player id raises `PlayerIdRangeError` and nothing is returned. Referees are renumbered densely from `0` by first export (also never recycled) and exported from `1_000_000` upward (`EXPORT_REFEREE_ID_BASE`). |

Omissions are listed per frame in `FrameResult.discarded` (original tracker id, reason and entity type) and counted by reason and entity type in `ExportRulesReport`, which also records `player_ids` (original tracker id to `1..999_999`), `referee_ids` (original tracker id to exported referee id from `1_000_000`), and `retyped` (observations whose type changed).

#### Why 15 frames

In the TA-55 BoT-SORT run on the 41.6 s clip, 59 of 331 person tracks lasted one or two frames, and the tracker already withholds unconfirmed ones. Of the 272 confirmed tracks, 216 were seen in at least 15 frames, and those under 15 held about 2% of the person observations (3.7% with ByteTrack). The threshold counts positions that reach this step, which excludes the tentative frames, so it omits somewhat more tracks than these figures show.

#### Known limits

- Ball flights above 100 km/h (by default) are missing from the output; the ball returns as soon as it slows down. One wrong ball detection also costs the following frame. A ball seen after a frame without detection is accepted anywhere on the field.
- Two wrong positions that agree with each other within the first three observations of a player or referee are taken as the reference, even with a correct one between them.
- A tracker id that moves to a distant person is omitted until the elapsed time makes the distance possible. One reused for a person of the other type is merged into the majority type.
- Tracks that the tracker splits into pieces shorter than the threshold disappear, and a clip shorter than the threshold exports no players.
- The `1..999_999` player id range (TA-125) holds a full 90-minute match without hitting `PlayerIdRangeError` (projecting ~26k player tracks on detector A or ~6k on detector C + cross-class NMS), while `validate_output.py` remains backwards-compatible with legacy v1 files (`referee >= 1000`) and enforces global type uniqueness per id. Track fragmentation itself is not merged at this stage.
- The type vote does not cover a tracker id that alternates between person and ball.

### Coordinate units (TA-43)

`x`/`y` on every entity are **meters** on the pitch (0–105 for `x`, 0–68 for `y`, matching `MatchConstants.FIELD_LENGTH`/`FIELD_WIDTH`), never pixels. An earlier version of `tracking_sample.json` had them in pixel space (e.g. the ball sitting at `x:960.5, y:540.0`, exactly the center of a 1920×1080 frame), which silently broke `HeatmapGrid` — coordinates that large mapped to grid cells far outside its bounds, so the boundary check in `HeatmapGrid.addTime` discarded every update without ever throwing, and the heatmap came back essentially empty. Distance and speed were wrong in the same way, just less visibly (large numbers instead of an obviously-empty result).

`match_info.resolution` (e.g. `{"width": 1920, "height": 1080}`) is kept as legitimate metadata about the **source video** the tracking data was extracted from — it has no relationship to the `x`/`y` scale and is not read by any calculation. Don't use it to infer units.

The sample was also regenerated with 30 frames and 8 players (4 per team, plus the ball and the referee) instead of 2 frames and 3 entities, with a short possession change from one player to another, so it's actually enough to exercise possession switching, a heatmap that spans more than one cell, and a ranking across several players — not just confirm that parsing doesn't crash. Frame-to-frame displacements were kept physically plausible for 30 fps footage (a few m/s of jogging for most players, a single faster stretch of a few m/s more for a firm pass).

### Validation on load (TA-76)

`JsonFrameParser` (unified in TA-80 for both console and REST API) enforces the v1 contract shape and applies the coordinate and frame integrity checks below:

| Situation | What happens |
|---|---|
| Position inside the pitch (`x` in [0, 105], `y` in [0, 68]) | Kept as it came. |
| Each coordinate at most **2 m** outside its pitch limit (`COORDINATE_MARGIN`) | Treated as measurement noise and **clamped** to the pitch boundary. |
| Parsed coordinate more than 2 m outside (for example `x: 960` in pixels), or a non-finite coordinate | The entity is **discarded** from that frame, with a `WARN`. The frame itself is kept. |
| Missing required field (`frames`, `frame_id`, `timestamp`, entity `type`/`id`/`x`/`y`, or player `team_id`), null frame/entity entry, or non-finite `timestamp` | The **whole load is rejected** with an `IOException` and a concise message distinguishing 1-based entry position from `frame_id`, instead of silently defaulting to zero. |
| Unexpected extra property at root, frame, or entity level | The **whole load is rejected** with an `IOException` across `parseJsonString`, `loadFromFile`, and `loadFromClasspath`, chaining Jackson's `UnrecognizedPropertyException` as its cause (`match_info` remains optional metadata). |
| Unknown entity `type` (not `player`, `ball`, or `referee`) | Sanitized (control characters escaped, length truncated), capped per parse (first 10 detailed + aggregated count), logged at `WARN` level, and **ignored** without failing the file or polluting coordinate counters. |
| Player whose `team_id` is not 1 or 2 | The entity is discarded, with a `WARN`. |
| A second ball in the same frame | The extra ball is discarded, with a `WARN` (the first one wins). |
| An `id` already used by another entity in the same frame | The later entity is discarded, with a `WARN` (the first one wins). |

**Error contract across input paths:** `loadFromClasspath`, `loadFromFile`, and `parseJsonString` share the same validation and error-formatting rules:

- **Missing file or classpath resource:** throws `FileNotFoundException` (a subclass of `IOException`), naming the missing path or resource once (chaining `NoSuchFileException` for missing disk files, and `null` cause when a classpath lookup finds nothing).
- **Null, empty, or whitespace-only inputs (paths, resource names, or JSON content):** throws `IOException` with a clear message across all three entry points.
- **Directories:** passing a directory path on disk or a classpath directory (including inside a packaged JAR when directory entries exist) throws `IOException` identifying it as a directory instead of failing as malformed JSON.
- **Malformed JSON, invalid UTF-8, invalid field types, or unexpected properties:** throws `InvalidTrackingDataException` (a subclass of `IOException`) with a concise, single-line, sanitized message (without duplicating paths or leaking internal Java class names) and chains the underlying Jackson or charset exception (`JsonParseException`, `InvalidFormatException`, `MismatchedInputException`, `UnrecognizedPropertyException`, `CharConversionException`) as its cause. Underlying stream or disk read failures remain plain `IOException`, allowing the REST layer to return HTTP `500` instead of `400`.
- **Logging boundary:** `JsonFrameParser` logs sanitized, bounded entity-level `WARN` messages and per-load summaries, but does not log `ERROR` on load failures. `GlobalExceptionHandler` logs sanitized `WARN` diagnostics for rejected uploads (`400`/`404`/`413`/`415`), logs once at `ERROR` for unexpected or internal I/O failures (`500`), and `Main` logs the failure and prints the concise error message to `stderr`.

**Preserved legacy tolerances (versus `validate_output.py`):** While `cv_pipeline/src/validate_output.py` enforces the full producer contract, `JsonFrameParser` preserves these legacy tolerances so existing fixtures and valid payloads continue to load:

- `match_info` is optional and is not schema-validated.
- `frames: []` and omitted or `null` `entities` are accepted as an empty match or empty frame.
- Entity `type` matching is case-insensitive (`PLAYER`, `Ball`, `Referee`).
- A non-null `team_id` on a `ball` or `referee` is ignored rather than rejected.
- Default Jackson numeric coercions (for example numeric strings, and string `"NaN"`/`"Infinity"` coordinates which `CoordinateSanitizer` discards per entity) remain enabled, and producer-side sequence/ID-range/22-player/speed checks remain the responsibility of `validate_output.py`.

At the end of each load, one line summarizes how many readings were checked, clamped and discarded. If more than **5%** of the readings needed correction (`COORDINATE_ALERT_RATIO`), an extra alert is logged: that rate is a sign of a systematic problem, such as a wrong camera calibration in the CV pipeline, and not of random noise. To avoid flooding the log, only the first 10 discards are logged one by one; the rest are only counted in the summary.

**Why discard instead of rejecting the file?** The three options considered were rejecting the whole file, discarding only the affected entity, or accepting everything and just logging. Rejecting makes one bad frame ruin a whole match, and accepting everything lets wrong data into the calculations. Discarding the entity (and only that entity) is the middle ground and matches the rule that an absent entity in a frame is acceptable. The exception is a missing required field, which is a broken contract rather than a noisy value.

---

### Game status inference (TA-84)

`JsonFrameParser` defaults to leaving every parsed frame `IN_PLAY`, preserving the existing analytics results. To opt in, start the API with `--taticanalytics.game-status.inference-enabled=true`, pass `-Dtaticanalytics.game-status.inference-enabled=true` to the console JVM, or construct `new JsonFrameParser(true)` in Java. The parser infers status before `MatchStore` freezes the frames. The analytics core honors status assigned explicitly by Java callers, even with inference disabled.

The classifier marks an entire run `OUT_OF_PLAY` once it observes at least 3 seconds of consecutive frame IDs with positive timestamp steps up to 0.25 seconds. Throughout that run, the same ball ID must stay within 0.5 m of a pitch boundary and within 0.3 m of its first position. A rounding tolerance of 10⁻⁹ applies to the 0.25 s step and 0.3 m motion limits. Each frame must show players from both teams, all more than 2 m from the ball (`BALL_CONTROL_RADIUS`). A missing, discarded, or clamped ball interrupts the run, as do a discontinuity, motion outside the tolerance, or a player approaching the ball. Ball coordinates clamped by the sanitizer still participate in regular analytics when the frame is in play.

A live ball moving slowly near a line, a spare ball, or a static false detection can trigger a false stoppage. Occlusion or rejected player readings can hide a nearby player. Short stoppages, balls away from the lines, restarts with a nearby player, and runs interrupted by missing or corrected readings can be missed. Detections less frequent than 4 fps also break the required continuity. The tracking JSON v1 schema carries observations only, so `HALF_TIME` is unavailable via API uploads. Java callers can assign it before freezing when they have independent evidence of a break.

## Usage

### Java (embedding the core directly)

```java
JsonFrameParser parser = new JsonFrameParser();
List<FrameData> frames = parser.loadSampleData(); // or parser.loadFromFile(Path.of("tracking.json"))

AnalyticsService analytics = new AnalyticsService();
double ballInPlaySeconds = analytics.calculateBallInPlaySeconds(frames);

// Kinematic statistics for a specific player
PlayerStats stats = analytics.calculatePlayerStats(frames, /* entityId */ 7);
double distance = stats.getTotalDistance();
Double maxSpeedKmh = stats.getMaxSpeedKmh();

// Ball possession per team
Map<Integer, Double> possessionPerTeam =
    analytics.calculatePossessionTimePerTeam(frames, /* radiusMeters */ 2.0);

// Ball possession per player
Map<Integer, Double> possessionPerPlayer =
    analytics.calculatePossessionTimePerPlayer(frames, /* radiusMeters */ 2.0);

// Spatial heatmap for a player
HeatmapGrid heatmap = analytics.generatePlayerHeatmap(frames, /* entityId */ 7);
```

> The `radiusMeters` value above is illustrative; adjust it to match your desired possession-detection tolerance.

### REST API (via HTTP)

Query the bundled sample (default when `matchId` is omitted):

```bash
curl http://127.0.0.1:18081/api/v1/analytics/players
curl http://127.0.0.1:18081/api/v1/analytics/player/7/stats
curl "http://127.0.0.1:18081/api/v1/analytics/possession/players?radius=3.5"
curl http://127.0.0.1:18081/api/v1/analytics/possession/teams
curl "http://127.0.0.1:18081/api/v1/analytics/player/7/heatmap?rows=5&cols=8"
curl -i "http://127.0.0.1:18081/api/v1/analytics/possession/teams?radius=50"
```

Upload a tracking JSON v1 file from `java_core/` and query the uploaded match (in PowerShell, use `curl.exe` and `ConvertFrom-Json`; see [`java_core/README.md`](../java_core/README.md#upload-and-select-a-match)):

```bash
MATCH_ID=$(curl --fail-with-body -sS \
  -F "file=@src/test/resources/tracking_upload.json" \
  http://127.0.0.1:18081/api/v1/analytics/matches | sed -E 's/.*"matchId":"([^"]+)".*/\1/')

curl "http://127.0.0.1:18081/api/v1/analytics/players?matchId=${MATCH_ID}"
curl "http://127.0.0.1:18081/api/v1/analytics/player/81/stats?matchId=${MATCH_ID}"
curl "http://127.0.0.1:18081/api/v1/analytics/possession/players?matchId=${MATCH_ID}&radius=1"
curl "http://127.0.0.1:18081/api/v1/analytics/possession/teams?matchId=${MATCH_ID}"
curl "http://127.0.0.1:18081/api/v1/analytics/player/81/heatmap?matchId=${MATCH_ID}&rows=1&cols=1"
```

In the synthetic fixture (`tracking_upload.json`), player 81 covers `1.5` m and holds possession for `0.5` s. The invalid-radius request above shows the HTTP `400` JSON response.

---

## Running the Project

Use JDK 17 or newer and Maven. Run the Maven commands in this guide from [`java_core/`](../java_core/), where [`pom.xml`](../java_core/pom.xml) lives. The quoted Maven arguments below work in PowerShell as well.

**Build:**

```bash
mvn clean compile
```

**Run the console app:**

```bash
mvn compile exec:java "-Dexec.mainClass=com.taticanalytics.Main"
```

`Main` loads the sample tracking data and prints the analytics results and possession changes to the console. In the 0.967 s bundled sample, player 1 stays within radius for 0.434 s (frames 1–14, before the loose ball at frame 15) and player 5 for 0.467 s (frames 16–30). With the provisional `0.3 s` default confirmation time, player 1 confirms at frame 10 (`0.333 s`), possession clears at frame 15 (`0.500 s`), and player 5 confirms at frame 25 (`0.833 s`), preserving `0.467 s` for each player and team; passing `confirmationSeconds = 0` reproduces the immediate timeline (frames 1, 15, and 16).

**Export the stats of all players to CSV:**

Pass the output path as the first argument. The folder is created if it does not exist.

```bash
mvn compile exec:java "-Dexec.mainClass=com.taticanalytics.Main" "-Dexec.args=output/players.csv"
```

The file has one line per player, ordered by id, with decimal numbers written with a dot regardless of the computer's language settings:

```csv
playerId,teamId,totalDistance,maxSpeed
1,1,2.901204131732961,2.922054072052743
2,1,2.2129528019386364,2.7963547700533264
```

Distance is approximate, in meters, and max speed is in m/s. An empty `maxSpeed` cell means no complete 0.5 s window was available. If the file cannot be written, `Main` prints a clear message to the error stream and exits with code `1`. The `java_core/output/` folder is ignored by Git.

**Run the REST API (local loopback):**

```bash
mvn spring-boot:run "-Dspring-boot.run.arguments=--server.address=127.0.0.1 --server.port=18081"
```

This starts the embedded Tomcat server bound to loopback (`127.0.0.1:18081`) and exposes the endpoints documented in [REST API](#rest-api). Override `taticanalytics.cors.allowed-origins` with `--taticanalytics.cors.allowed-origins=...` when serving a browser client from another origin (or pass an empty value to disable cross-origin browser requests). Running `mvn spring-boot:run` without `--server.address` binds to all interfaces on port `8080`; because authentication is not implemented yet, avoid exposing the API beyond loopback.

---

## Tests

From `java_core/`:

```bash
mvn test
```

At the TA-68 merge (`669d049`), Maven ran 116 tests, including 49 controller cases. The Python suite ran 51 tests against the same revision.

- `AnalyticsServiceTest` — covers entity summaries (frame counts and team votes), the ball-possession state machine (per team and per player), and kinematic calculations (distance/speed).
- `PossessionConfirmationTest` (TA-127) — covers the minimum confirmation time, teammate passes, short and long gaps in ball detection, stoppages, frame gaps, repeated and invalid timestamp steps, parameter validation, and legacy behavior at `confirmationSeconds = 0` (including `tracking_sample.json`).
- `AnalyticsServicePossessionObserverTest` — covers event sequences, unsubscription, custom strategies and subclasses, single delivery to an observer both subscribed and passed to a call, and player ids in events when time is grouped by team.
- `AnalyticsServiceConcurrencyTest` and `MatchStoreConcurrencyTest` (TA-83) — pause one operation at a known point to cover separate timelines and heatmaps, reads during an upload, a calculation on a match evicted halfway, and a single sample load. They also check that published frames are read-only.
- `PossessionTimelineObserverTest` — checks that a null event is rejected and the collected timeline still contains the preceding event.
- `AnalyticsServiceHeatmapTest` — covers heatmap cell accumulation, frame-gap handling, non-existent players, and default-dimension fallbacks.
- `AnalyticsControllerTest` covers the REST layer with `@WebMvcTest` and `MockMvc`. It tests stats, both possession endpoints, and heatmaps with default and custom parameters. It also checks boundary values, HTTP 400 responses for invalid types and out-of-range or non-finite parameters, sanitized `WARN` diagnostics for invalid uploaded JSON, and HTTP 500 on sample load or internal upload I/O failures.
- `AnalyticsEntityListingTest` checks the JSON returned by the entity listing route for populated and empty matches.
- `MatchUploadIntegrationTest` starts the embedded server on an ephemeral loopback port (`@SpringBootTest`) and covers multipart uploads, `matchId` selection across all six routes while preserving the bundled sample, `400`/`404`/`413`/`415` error handling (including invalid UTF-8 and both multipart limits), FIFO eviction of the 4-match cache, and concurrent uploads.
- `WebConfigTest` covers the TA-83 CORS policy on `/api/v1/analytics/**`: default and overridden `taticanalytics.cors.allowed-origins`, empty-value disabling, default-port (`:80`/`:443`) normalization, startup validation rejecting wildcards/paths/malformed values, `GET`/`POST` preflight and actual requests, `403` rejections for unlisted origins/methods/headers, native and same-origin bypass, and CORS header preservation on `415` responses (with `413` covered in `MatchUploadIntegrationTest`).
- `JsonFrameParserTest` — covers the unified DTO-based tracking reader across JSON strings, disk files (`Path` with `@TempDir`), classpath resources (including packaged JARs), and upload streams (`parseUpload`): I/O vs invalid-data exception separation (`InvalidTrackingDataException` vs `IOException`), error-formatting paths (missing file/resource, null/empty/blank inputs, directories vs malformed JSON, concise messages with chained causes and no duplicate `ERROR` logs), v1 contract enforcement, sanitized and per-parse capped unknown-type `WARN` logs, preserved legacy tolerances, and TA-76 coordinate/frame integrity rules.
- `LogSanitizerTest` — covers control-character escaping and length truncation for untrusted log inputs.
- `ExportServiceTest` — covers `ExportService` being picked up by Spring as a bean and the CSV output (header, rows, decimal dot, header-only file for an empty list, creation of missing parent folders, heatmap grid), all written to a temporary folder (`@TempDir`).
- `FrameDataTest` — covers the encapsulation of `FrameData`: the list returned by `getEntities()` cannot be changed from outside (`UnsupportedOperationException`), `addEntity` still works, and `freeze()` also blocks an entity shared with another frame.
- `HeatmapGridTest` — covers the encapsulation of `HeatmapGrid`: changing the matrix returned by `getGrid()` does not change the heatmap (deep copy), and, since TA-76, a position on the far edge counts in the last cell while positions outside the pitch are ignored.
- `CoordinateValidatorTest` — covers the boundaries of the three coordinate zones (corner of the pitch, exactly 2 m outside, just past 2 m, `NaN`) and `clamp` (TA-76).
- `CoordinateSanitizerTest` — covers keep/clamp/discard, the counters and the share of corrected readings used by the 5% alert (TA-76).
- `FrameIntegrityCheckerTest` — covers the `team_id`, single-ball and unique-id rules, and that the checker forgets its memory when a new frame starts (TA-76).

The [GitHub Actions workflow](../.github/workflows/test.yml) runs Maven tests on JDK 17 for pull requests to `main`. The [CV pipeline tests](../cv_pipeline/README.md#tests) run separately.

---

## Algorithms / Implementation Notes

### Distance

Distance covered is the sum of the Euclidean distances between the player's smoothed positions in consecutive frames. It is an approximation (TA-133).

Tracked positions tremble from frame to frame, and adding every tremble inflates the total. Before adding the steps, each position is replaced by the centered moving average of the observations within 0.1 s before and after it (7 frames at 30 fps), with a 1 ms tolerance for rounded timestamps.

- **Stretches.** Smoothing runs separately on each uninterrupted run of consecutive `IN_PLAY` frame IDs containing the player. It never crosses a gap or a stoppage.
- **Edges.** The window shrinks equally on both sides near the start and end of a stretch, so the first and last positions stay as observed. It also stops at timestamps that do not increase.
- **Scope.** Only distance uses smoothed positions. Maximum speed, possession, and heatmaps use the observed positions.
- **Limits.** Smoothing also cuts real curves, and movement during gaps is not counted. No correction factor is applied.

### Speed

```text
speed = straight-line displacement between window endpoints / actual elapsed time
```

For each starting frame, the strategy uses the first end frame that reaches 0.5 s, with a 1 ms tolerance for rounded timestamps. Each window follows the same player through consecutive `IN_PLAY` frame IDs. The result is the highest speed across those windows. Both speed fields are `null` if no window qualifies.

### Ball possession

Implemented once, in `PossessionStrategy`; the per-player and per-team results differ only in the key function (`Player::getId` or `Player::getTeamId`). For every `IN_PLAY` frame with a visible ball, the system identifies which player is closest to the ball within `radiusMeters`. On an exact distance tie, the first equally close player in the frame wins.

**Minimum confirmation time (TA-127).** To filter out deflections and grazing passes, a candidate key (player ID in per-player mode, team ID in per-team mode) acquires or takes over confirmed possession after accumulating at least `confirmationSeconds` with the ball within `radiusMeters`. Confirmation counts positive steps between consecutive `IN_PLAY` frames with a detected ball and the same candidate. The provisional default is `MatchConstants.POSSESSION_CONFIRMATION_SECONDS` (0.3 s), to be tuned on the real clip. Setting `confirmationSeconds = 0` reproduces immediate single-frame switching.

- **Time during confirmation:** while a candidate is pending, elapsed intervals are buffered rather than credited to the previous possessor or immediately to the candidate. Once the candidate reaches `confirmationSeconds`, possession transfers, the buffered window is credited to the newly confirmed key, and a `PossessionChangeEvent` is emitted at the confirmation frame/timestamp. If the candidate loses the ball before reaching `confirmationSeconds`, the buffered time is discarded so possession is never invented; if the previous confirmed possessor regains the ball directly, it continues holding possession without interruption or spurious events.
- **Teammate passes in per-team mode:** because confirmation tracks `keyExtractor.apply(player)` (`teamId` in `perTeam()`), a direct pass between teammates neither resets a pending team confirmation nor interrupts an already-confirmed team possession.
- **Missing ball.** During play, a gap in ball detection preserves the candidate and confirmed possession for up to `MatchConstants.POSSESSION_MISSING_BALL_TOLERANCE_SECONDS` (0.2 s) from the last visible ball, including the frame where it reappears. Any interval that starts or ends with a missing ball contributes zero time to confirmation and possession totals. The first frame beyond the limit clears both states. Set the constant to `0` to clear possession on the first missing frame. The same immediate reset applies when `confirmationSeconds = 0`. Both positive thresholds allow rounding at the boundary.
- **Loose ball.** When the ball is visible and every player is outside `radiusMeters`, the strategy clears both states immediately. It credits a valid interval ending at that frame to the confirmed possessor if no candidate was pending.
- **Stoppages and discontinuities.** A status other than `IN_PLAY` (`OUT_OF_PLAY`, `HALF_TIME`), a frame ID gap, or a negative or non-finite timestamp delta clears both states and skips the interval when confirmation is enabled. A repeated timestamp contributes zero time and preserves continuity. With `confirmationSeconds = 0`, a player within range on the post-gap frame can take possession immediately.
- **Timeline events.** `PossessionObserver` callbacks report changes in the player ID associated with the confirmed key. With `perTeam()`, that includes immediate passes within the confirmed team.

### Temporal state (avoiding retroactive attribution)

Instead of crediting each time interval to whoever is closest to the ball *in the current frame*, the system keeps track of the current possessor and credits the elapsed time to that previous possessor before updating the state. This avoids retroactively crediting possession time to a player who only gained possession after the interval in question.

### Heatmap

The pitch is divided into a `rows × cols` grid. For each pair of consecutive frames in which the target entity appears, the elapsed time (`Δt`) is credited to the grid cell the entity occupied *during* that interval (i.e. its position in the earlier of the two frames), based on its `(x, y)` coordinates and the configured field dimensions.

### Entity matching (TA-107)

`DistanceSpeedStrategy` and `HeatmapStrategy` find the requested player with `entity instanceof Player player && player.getId() == entityId`. `JsonFrameParser` enforces id uniqueness across entity types within each frame. Type checking also protects metrics when a Java caller supplies frames directly or an id belongs to a different type in another frame.

### Frame continuity rule

Distance, possession, and heatmaps accumulate only across consecutive frame IDs with both frames marked `IN_PLAY`. Distance and heatmaps also require the target player in both frames. Possession and heatmaps require positive elapsed time. Speed requires the target player in every frame of a continuous 0.5 s window. Possession additionally requires a detected ball in both frames. A tolerated detection gap can preserve the possession state across these uncredited intervals. A stoppage closes active possession at its first frame.

`ballInPlaySeconds` measures time classified as in play, including intervals with missing detections. It sums positive, finite elapsed time between consecutive frame IDs when both frames are `IN_PLAY`. The console prints the same estimate. [Game status inference](#game-status-inference-ta-84)

---

## Current Limitations

- Uploaded matches are kept in a bounded in-memory cache (4 matches per instance) without persistence across restarts or authentication; keep the API bound to loopback (`127.0.0.1`) for local use.
- The console app exports CSV and `ExportService` writes to disk. A REST download endpoint remains planned.
- Frame gaps can reduce metric totals when observations are missing. [Validation against real CV output](https://github.com/joseeduardomarinho28-creator/TaticAnalytics/issues/42) is planned.
- `WebConfig` restricts browser CORS on `/api/v1/analytics/**` to explicit origins configured in `taticanalytics.cors.allowed-origins` (TA-83), but the API still has no authentication; any reachable non-browser client or page on an allowed origin can upload matches.

---

## Project Structure

| Path | Contents |
| --- | --- |
| [`java_core/`](../java_core/) | Maven module with the Java analytics engine, console entry point (`Main`), and Spring Boot entry point (`Application`). |
| [`java_core/src/main/java/com/taticanalytics/`](../java_core/src/main/java/com/taticanalytics/) | Domain models, tracking I/O (`JsonFrameParser` and `ExportService`), strategies, validation, and HTTP adapters. See the [Class Guide](#class-guide). |
| [`java_core/src/test/java/com/taticanalytics/`](../java_core/src/test/java/com/taticanalytics/) | Java unit and web-layer tests. |
| [`frontend/`](../frontend/) | JavaFX desktop client of the REST API, with its own Maven build and [README](../frontend/README.md). |
| [`cv_pipeline/`](../cv_pipeline/) | Python tools for video inspection, calibration, detection, and tracking JSON export and validation. |
| [`cv_pipeline/configs/`](../cv_pipeline/configs/) | Reproducible configuration for the TA-53 single-frame detection experiment. |
| [`cv_pipeline/tests/`](../cv_pipeline/tests/) | Python tests, including synthetic video and contract fixtures. |
| [`docs/`](./) | Versioned technical documentation. |

---

## Evolution into a Java Library

`TaticAnalytics Core` is structured so that its evolution into a reusable library is architecturally viable, even though that separation is not implemented as a distinct module today.

**Why this separation is viable:**

- `AnalyticsService` depends only on domain objects (`FrameData`, `Entity`, `Player`, `Referee`, `Ball`) — it has no knowledge of how the data was loaded.
- This decoupling allows `JsonFrameParser` to feed both the console app and the REST API today, and would allow feeding `AnalyticsService` with data from other sources in the future (WebSocket, REST API, database, or directly from a computer-vision pipeline) without changing its internal logic.

**Main candidates in an eventual split:**

- **Library core (public):** `AnalyticsService` as the main facade; `model.*` as the exposed domain types.
- **Internal components (non-public):** `Main`, `Application`, and `JsonFrameParser` would move to samples/adapter modules, not part of the public analytics API.

---

## Contributing

Suggested path for anyone contributing to the project:

1. **Start with the models** (`com.taticanalytics.model`) — understand the `Entity` inheritance, the composition of `FrameData`, and the `HeatmapGrid` structure.
2. **Read `AnalyticsService` and the `service.strategy` package** — `AnalyticsService` is the facade and the strategies hold the business logic. Pay special attention to the possession state machine in `PossessionStrategy`, how it avoids retroactive attribution, and the frame-continuity rule shared by distance/possession/heatmap calculations.
3. **Understand data loading** in `JsonFrameParser` (shared by both the console app and the REST API). See the [v1 contract](#tracking-json-v1-contract) and [Validation on load](#validation-on-load-ta-76).
4. **Read `AnalyticsController`** to see how the same engine is exposed over HTTP, and `GlobalExceptionHandler` to see how errors are standardized.
5. **Run `Main`** to see the console end-to-end flow, and `mvn spring-boot:run` to see the REST API end-to-end flow.
6. **Read the test suites** (`AnalyticsServiceTest`, `AnalyticsServiceHeatmapTest`, `JsonFrameParserTest`) to understand the covered edge cases (occlusion, contested ball, retroactive bias, frame gaps, non-existent players/entities).

### Maintaining the Documentation

Update the affected documentation in the same pull request as the code that changes it.

- Update this guide for Java entry points, packages, API parameters and responses, metric rules, or Maven commands. Use the controller, strategies, and tests to check the documented behavior.
- Update the [CV pipeline guide](../cv_pipeline/README.md) for Python setup, commands, calibration, and model workflows. When tracking data changes, update the [v1 contract](#tracking-json-v1-contract) against the exporter, validator, Java parser, and sample files.
- Update the root [README](../README.md) when the project overview, quick start, or roadmap changes. Keep detailed examples here or in the CV guide.
- Run the affected examples from the stated directory, run the relevant tests, and check relative links and heading anchors. Record the verification in the pull request.

---

## Roadmap

- **Merged.** The REST API validates [query parameters](#rest-api) for both possession endpoints and the heatmap endpoint. [TA-68 implementation](https://github.com/joseeduardomarinho28-creator/TaticAnalytics/pull/91)
- **Implemented (TA-81).** The REST API accepts uploaded tracking JSON files via `POST /api/v1/analytics/matches` and serves analytics for an uploaded match via `matchId`, while keeping the bundled sample as the default. [Issue #41](https://github.com/joseeduardomarinho28-creator/TaticAnalytics/issues/41)
- **Implemented (TA-88).** The [JavaFX desktop module](../frontend/README.md) calls the REST API. [Issue #48](https://github.com/joseeduardomarinho28-creator/TaticAnalytics/issues/48)
- **Planned.** [Filter out-of-play and half-time intervals](https://github.com/joseeduardomarinho28-creator/TaticAnalytics/issues/44) and [package the core as a reusable Java library](https://github.com/joseeduardomarinho28-creator/TaticAnalytics/issues/46).
- **Planned.** Add a REST CSV download.
