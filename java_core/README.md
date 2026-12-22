# Java Core

[Project README](../README.md) · [Documentation index](../docs/README.md) · [Architecture](../docs/README.md#architecture) · [REST API](../docs/README.md#rest-api) · [Tracking JSON v1 contract](../docs/reference/tracking-json-v1.md)

The module runs with JDK 17 and Maven. In the `java_core` folder, run the tests and start the API in loopback.

```powershell
mvn test
mvn spring-boot:run "-Dspring-boot.run.arguments=--server.address=127.0.0.1 --server.port=18081"
```

To perform only HTTP integration, use `mvn "-Dtest=MatchUploadIntegrationTest" test`. The test climbs the server into a loopback-free port and covers queries, multipart limits and concurrent uploads. Closes the API manually started with Ctrl+C.

In [ Application image for Windows](../frontend/EMPACOTAMENTO-WINDOWS.md), the frontend starts the executable JAR with the runtime included and restricts API to `127.0.0.1:8080`. The image uses a standard input channel to link the server duration to the application process. Manual execution of JAR or via Maven uses the usual Spring Boot lifecycle.

<a name="uso-local-e-política-cors"></a>

### Local use and CORS policy

For local development and presentations, run API in loopback with `--server.address=127.0.0.1` as in the command above. Without this argument, Spring Boot listens to all network interfaces. JavaFX uses the native HTTP client and works without CORS configuration.

In a browser, the CORS policy controls the access of pages from another source to routes in `/api/v1/analytics/`. By default, it accepts `http://localhost:3000` and `http://127.0.0.1:3000` for development web tools, with `GET` for queries and `POST` for multipart upload. Spring responds to the `OPTIONS` prelight for these methods and accepts the `Accept` and `Content-Type` headers without enabling CORS credentials.

To use another source in the browser, overwrite `taticanalytics.cors.allowed-origins` with a comma-separated list. Use the schema, host and, when not default, the page port, no path, end bar or wildcards; explicit default ports (`:80` in `http` and `:443` in `https`) are automatically normalized to the format sent by browsers. An empty value disables CORS permissions to other sources. The list replaces the defaults and can be adjusted without recompiling.

```powershell
mvn spring-boot:run "-Dspring-boot.run.arguments=--server.address=127.0.0.1 --server.port=18081 --taticanalytics.cors.allowed-origins=http://localhost:5173,http://127.0.0.1:5173"
```

Unlisted origins, different methods of `GET` / `POST` or headers outside `Accept` / `Content-Type` in the prelight receive `403 Forbidden` without `Access-Control-Allow-Origin`, even before the multipart parsing. For permitted origins, the CORS filter in `/api/v1/analytics/*` preserves the CORS headers also in the `413` and `415` responses (subject to early closing of connection by Tomcat in uploads far above `max-swallow-size`).

CORS acts on browser-based requests. Bind restricts which interfaces receive connections, while authentication and authorization control who can use API. The upload endpoint remains accessible without authentication to HTTP customers that reach the backend, including JavaFX and `curl`. Keep API in loopback for local use.

The [local match library](../docs/README.md#local-match-library-ta-179) uses the same origin allowlist and permits CORS `PUT` and `DELETE` for library items.

<a name="enviar-e-selecionar-uma-partida"></a>

## Upload and select a match

API receives [JSON tracking v1](../docs/README.md#tracking-json-v1-contract) in the `file` multipart field. The client can switch from departure without restarting API or sharing a directory with the file producer. The server saves the multipart file to temporary disk and the `JsonFrameParser` converts one frame at a time to domain objects. `MatchStore` publishes the match after validating the entire document and saves the frames for the following queries.

The parser rejects a second `frames` field in the root object, even if the two arrays are valid. Each frame is deserialized and validated before moving to the next one, and the diagnosis records the first fatal error detected in that reading order. For example, a timestamp missing in a frame is reported before an invalid property in the following table. API maintains the same `400 Bad Request` and records the diagnosis on the server.

In another PowerShell terminal, still in the `java_core` folder, send a file in the `file` field. The example uses a synthetic two frame match.

```powershell
$api = "http://127.0.0.1:18081/api/v1/analytics"
$upload = curl.exe --fail-with-body -sS -F "file=@src/test/resources/tracking_upload.json" "$api/matches"
$matchId = ($upload | ConvertFrom-Json).matchId

curl.exe "$api/players"
curl.exe "$api/players?matchId=$matchId"
curl.exe "$api/player/81/stats?matchId=$matchId"
curl.exe "$api/possession/players?matchId=$matchId&radius=1"
curl.exe "$api/possession/teams?matchId=$matchId"
curl.exe "$api/player/81/heatmap?matchId=$matchId&rows=1&cols=1"
curl.exe "$api/ball-in-play?matchId=$matchId"
```

`POST /api/v1/analytics/matches` answers `201 Created` with an object `{"matchId":"<UUID>"}`. The six queries accept `matchId` as an optional parameter. By omitting the parameter, the query uses the sample included in the module. In the synthetic match, the player 81 runs 1.5 m, retains possession for 0.5 s and `/ball-in-play` returns `{"ballInPlaySeconds":0.5}`.

| HTTP | When it occurs |
| --- | --- |
| `400 Bad Request` | The file contains invalid JSON or parser validation fails (with client-friendly response and sanitized diagnosis registered in `WARN` on the server), or the multipart field `file` is missing. |
| `404 Not Found` | `matchId` is empty, unknown or matches a game already removed. |
| `413 Payload Too Large` | The file or request exceeds the set limit. |
| `415 Unsupported Media Type` | The type of upload content differs from `multipart/form-data`. |
| `500 Internal Server Error` | Internal I/O failure occurs when reading the upload or other unexpected error on the server (registered in `ERROR`). |

The default limit is **640 MiB per file** and **641 MiB by multipart request**. To adjust these limits, configure `spring.servlet.multipart.max-file-size` and `spring.servlet.multipart.max-request-size` (e.g. `640MB` and `641MB` in Spring Boot properties). Reserve space for headers and other fields at the request limit. With `spring.servlet.multipart.file-size-threshold=0B`, the server saves disk parts during multipart reception before `MatchStore` starts reading JSON.

`MatchStore` processes a JSON at a time, but the server can receive multiple multipart uploads at the same time. Size the temporary directory (`spring.servlet.multipart.location`) for the files on reception and those awaiting processing. Six uploads of the synthetic 486.84 MiB match about 2.85 GiB only in files. Book about 3.1 GiB for this free scenario, or more than 3.75 GiB for six files within the 640 MiB limit.

API maintains the four games sent more recently by instance, in addition to the sample. Upon reaching capacity, the next valid upload removes the game registered longer. During the reading of a new file, the frames under construction coexist with the previously published matches. Ongoing queries can also maintain a reference to a deleted match. A rejected upload preserves the already registered matches. Upload IDs last until the match is removed or the instance is restarted.

To maintain four 90 minutes matches with a similar profile to the test below, set at least **1.5 GiB from heap** (`-Xmx1536m`). Use **2 GiB** (`-Xmx2g`) to take off during new uploads and queries. Multipart limits restrict incoming bytes and `MatchStore` limits the number of matches, without a heap ceiling for objects under construction or held by query. Files with more frames or entities may require more heap. The `-XX:+ExitOnOutOfMemoryError` option closes the JVM if memory runs out. When restarts, API starts without previous uploads.

The JavaFX client accepts `.json` files up to 640 MiB. Your progress counts the bytes of the file delivered to the HTTP client, and the upload deadline, which includes the sending and response of the server, is the base time of 60 s plus 1 s by entire MiB file.

<a name="estatísticas-por-jogador"></a>

### Statistics per player

`GET /api/v1/analytics/player/{id}/stats` returns `totalDistance` in meters, `maxSpeed` in m/s, `maxSpeedKmh` in km/h, `sprintCount`, `maxAcceleration` in m/s², `maxDeceleration` in m/s² (positive magnitude), `accelerationCount`, `decelerationCount`, `highIntensityDistance` in meters and `discardedAccelerationSamples`.

The distance is approximate. Before adding the steps, each position turns the average of the positions to 0.1 s before and after it (7 frames to 30 fps). The window does not cross `frame_id` gaps or stops and shrinks at the edges of each stretch. Maximum speed, possession and heat map use the observed positions.

The maximum sustained speed is the highest straight-line offset value divided by the time between the timestamps. For each initial frame, the first observation that reaches 0.5 s closes the window. The 1 ms tolerance compensates for the rounding of the tracking timestamps. All frames in the window need to have consecutive IDs, be `IN_PLAY` and contain the same player.

When there is no full window, the two speed fields come as `null` and the distance remains available. A full window with zero offset can result in `0` speed. CSV leaves the `maxSpeed` cell empty when the measurement is unavailable, and the console displays `unavailable`.

#### Sprint count (TA-159)

A sprint is a run where the player's smoothed speed (computed in a single pass by `PlayerSpeedSeries` using the same centered 0.2 s window, reusable by downstream metrics such as acceleration) is at least `sprintSpeedThreshold` (default `7.0` m/s) for at least `sprintMinDuration` (default `1.0` s) of **measured** `IN_PLAY` frames.

- **Optional query parameters:** `GET /api/v1/analytics/player/{id}/stats` accepts `sprintSpeedThreshold` (finite, `>= 0.1` m/s, default `7.0` m/s), `sprintMinDuration` (finite, `>= 0.05` s, default `1.0` s) and `sprintMaxGap` (finite, `>= 0` s, default `0.5` s). Values below these minimums, negative, or non-finite return `400 Bad Request`.
- **Gaps and missing frames:** Interruptions between two high-speed segments (missing frames or brief dips below the speed threshold) are bridged into one sprint effort when the gap is at most `sprintMaxGap`. Unmeasured or below-threshold time never counts toward the minimum duration. Longer gaps and stoppages (`OUT_OF_PLAY`, `HALF_TIME`) separate distinct efforts.
- **Irregular-FPS smoothing limit:** `PlayerSpeedSeries` uses an equal-weight moving average over samples within the centered 0.2 s window (matching the distance smoothing). For all normal frame rates (windows up to 64 samples), the window is summed left-to-right from scratch so smoothed speeds are bit-identical to the previous per-center window loop of `PlayerSpeedSeries`; only abnormally dense timestamps (windows above 64 samples in 0.2 s) switch to the O(n) compensated prefix-sum path, whose small floating-point differences can change a sprint count when a sample sits exactly at the speed threshold. `maxSpeed` is still computed by `DistanceSpeedStrategy` (0.5 s sustained window, TA-140) and passed through unchanged. With strongly irregular frame intervals, sample-count averaging can distort constant-speed segments; the optional time-weighted smoothing (`taticanalytics.speed.time-weighted=true`) averages the interpolated trajectory over time for distance and speed-derived metrics. It defaults to `false` and uses the original arithmetic for uniform timestamps, including millisecond rounding. The option uses the timestamps supplied by the input. See [TA-192 measurements](docs/ta192-suavizacao-ponderada.md).
- **Tracking quality limit:** Sprint count is computed per tracked player ID. When the CV pipeline fragments a player's track into multiple IDs during a run, a single real sprint can be split across IDs and undercounted (or missed if neither fragment reaches `sprintMinDuration`).

#### Acceleration, deceleration and high-intensity distance (TA-190)

Acceleration and high-intensity running metrics reuse the single-pass smoothed speed series (`PlayerSpeedSeries`) without adding a second smoothing pass and without altering `totalDistance`, `maxSpeed` (TA-140) or `sprintCount` (TA-159).

- **Derivative definition (`PlayerAccelerationSeries`):** Within each contiguous stretch of `IN_PLAY` speed samples (never crossing missing-frame gaps, `OUT_OF_PLAY` or `HALF_TIME`), acceleration is computed by centered finite difference over real timestamps spanning at most `0.2` s (`±0.1` s half-window, with 1 ms timestamp rounding tolerance). At stretch boundaries or sparse stretches where the half-window has no neighbor, the adjacent backward or forward difference is used only if its span is also at most `0.2` s; wider spans are skipped rather than differentiated across long gaps.
- **Metrics and sign convention:**
  - `maxAcceleration` (m/s²): highest plausible positive acceleration (`>= 0`, or `null` when no plausible acceleration sample exists).
  - `maxDeceleration` (m/s²): highest plausible deceleration reported as a **positive magnitude** (`>= 0`, or `null` when no plausible sample exists).
  - `accelerationCount` / `decelerationCount`: number of efforts at or above `accelerationThreshold` / `decelerationThreshold` sustained for at least `accelerationMinDuration` of measured `IN_PLAY` frames. Gaps up to `accelerationMaxGap` are bridged without adding unmeasured time; stoppages (`OUT_OF_PLAY`, `HALF_TIME`) always end the current effort.
  - `highIntensityDistance` (m): sum of smoothed step distances (`speed * dt`) over measured `IN_PLAY` frames where smoothed speed is at least `highIntensitySpeedThreshold`.
- **Plausibility guard:** Differentiating amplifies tracking jitter (TA-133, TA-158/TA-191). Any derived acceleration sample with `|a| > 12.0` m/s² (or non-finite) is discarded and counted in `discardedAccelerationSamples` rather than silently hidden.
- **Defaults and literature context:**
  - `accelerationThreshold = 3.0` m/s² and `decelerationThreshold = 3.0` m/s² (magnitude): our default choices, placed inside the ranges used in the literature below. The sources provide context for these cut-offs and do not establish them as a consensus default: Osgnach et al. (2010), *Energy cost and metabolic power in elite soccer: a new match analysis approach*, Medicine & Science in Sports & Exercise, 42(1), 170–178, use `3` m/s² as the boundary between their high and maximal acceleration categories; Harper, Carling & Kiely (2019), *High-Intensity Acceleration and Deceleration Demands in Elite Team Sports Competitive Match Play: A Systematic Review and Meta-Analysis of Observational Studies*, Sports Medicine, 49(12), 1923–1947, use strict thresholds `> 2.5` m/s² and `> 3.5` m/s² in their published criterion (not `3.0` m/s²). Exact numerical tables were not verified against the full PDFs during this implementation.
  - `highIntensitySpeedThreshold = 5.5` m/s (`19.8` km/h): our default choice, placed inside the ranges used in the literature below. The sources provide context for this cut-off and do not establish it as a consensus default: Bradley et al. (2009), *High-intensity running in English FA Premier League soccer matches*, Journal of Sports Sciences, 27(2), 159–168, and Rampinini et al. (2007), *Variation in top level soccer match performance*, International Journal of Sports Medicine, 28(12), 1018–1024, place `19.8` km/h (`5.5` m/s) in their most intense speed category (not verified against the full PDFs during this implementation).
  - `accelerationMinDuration = 0.5` s, `accelerationMaxGap = 0.3` s, centered derivative span `<= 0.2` s (`±0.1` s), and plausibility ceiling `12.0` m/s²: **unverified engineering defaults** chosen to balance responsiveness against broadcast/CV tracking noise.
- **Optional query parameters:** `GET /api/v1/analytics/player/{id}/stats` accepts `accelerationThreshold` (`[0.1, 12.0]` m/s², default `3.0`), `decelerationThreshold` (`[0.1, 12.0]` m/s², default `3.0`), `accelerationMinDuration` (`[0.05, 60.0]` s, default `0.5`), `accelerationMaxGap` (`(0, 10.0]` s, strictly positive, default `0.3`) and `highIntensitySpeedThreshold` (`[0.1, 20.0]` m/s, default `5.5`). Values outside these bounds, negative, zero or non-finite return `400 Bad Request`.
- **Uncertainty and limitations:** Acceleration is highly sensitive to tracking noise, track-ID fragmentation, and the upstream 0.2 s position smoothing window. Irregular frame intervals distort equal-weight position smoothing and therefore affect derived acceleration (tracked separately in TA-192).

<a name="limites-de-upload-e-clientes-http11-java-17"></a>

### Upload limits and HTTP/1.1 clients (Java 17)

When the request uses `Transfer-Encoding: chunked`, the total size is unknown at first. The server only detects the excess during reading, when exceeding the limit of the file or request. To this point, upload can consume band and occupy temporary space near the limit.

The server maintains the multipart limits and the limited disposal standard of the Tomcat (`max-swallow-size`) to not drain unlimited bodies after rejecting a large upload. Therefore, by rejecting a file far above the limit in HTTP/1.1, the server can close the connection immediately after sending `413 Payload Too Large`. In local loopback, `curl.exe` and `http.client` (Python) consistently read `413`, but `java.net.http.HttpClient` of JDK 17 can receive `IOException` (with or without `expectContinue(true)`) before reading `413` status.

HTTP clients, especially Java 17 clients, should follow these steps.

1. **Validate the file size before sending**, locally rejecting files above the limit set on the server with clear message to the user.
2. **Treat `IOException` while uploading** considering that an early termination of the connection may represent server size rejection, avoiding relying solely on receiving `413` status or using `expectContinue(true)` as an outline.

<a name="partida-de-90-minutos-ta-126"></a>

### 90-minute match (TA-126)

The local test used 162,000 frames to 30 fps, 22 players and one ball per frame. Eleven tracks of the 2 team were replaced every minute, exercising dense IDs up to 1001 in the TA-125 range. The pipeline validator approved the v1 file without errors or warnings. The indent JSON occupied 486.84 MiB (510,492,334 bytes).

| Operation | Previous time | Previous peak | Streaming read time | Streaming read peak |
| --- | ---: | ---: | ---: | ---: |
| Reading, validation and registration | 9.34 s | 776 MiB | 8.28 s | 279 MiB |
| Possession per player | 0.250 s | 207 MiB | 0.243 s | 208 MiB |
| Distance of player 1 | 0.106 s | 195 MiB | 0.103 s | 195 MiB |
| 1 Player Heat Map | 0.103 s | 195 MiB | 0.107 s | 195 MiB |

These measurements used `MatchStore.register` and `AnalyticsService` directly, without HTTP transfer, with JDK 17.0.20.1 on Windows, G1, `-Xms128m -Xmx2g` and stoppage inference disabled. Each version was measured in a new JVM. The absolute peak of heap was sampled with `Runtime.totalMemory() - Runtime.freeMemory()` at 1 ms intervals. With the loaded start, the heap used after GC was about 186 MiB in both versions. Possession and the heatmap totaled 5,399.967 s and the distance was 1,619.99 m in both versions.

In loopback, with the default multipart limits and `-Xmx2g`, five sequential uploads of this file returned `201` in 17.81 to 19.56 s each, including the transfer and registration. The first ID returned `404` after the fifth upload. The remaining four matches returned the same results in the HTTP queries, with 737 MiB of heap in use after GC in the server process.

- **Larger limit and flow reading.** Keeps the JSON v1 and the existing multipart. Avoids maintaining the DTOs of all frames simultaneously and holds the synthetic departure with clearance at the 640 MiB limit.
- **Gzip.** Synthetic file dropped to 13.69 MiB with Gzip level 6. Gain varies according to data and is limited to storage and transfer. Accepting gzip on API would also require a limit of bytes after decompressing, in addition to the multipart limit, and support for format in the client. The current API receives simple JSON.
- **Compact JSON.** Removing spaces and line breaks preserves v1 and reduced this file to 203.34 MiB. The file still exceeds the original limit of 20 MiB. Removing fields or representing frames otherwise would require reviewing the contract with the producer and consumers.

The limit in bytes controls the size of the upload. The required heap varies with the density of frames and entities. If the retention of the frames becomes a problem in machines with less memory or in instances with more departures, the alternative is to store the disk frames in blocks and calculate the queries on demand, preserving the state between blocks for possession and distance.

<a name="confirmação-de-posse-ta-127"></a>

### Possession confirmation (TA-127)

To avoid counting deflections and low passes as changes in possession, `PossessionStrategy` requires a player (or team, in possession per team) to accumulate a minimum time with the ball within the control radius (`MatchConstants.POSSESSION_CONFIRMATION_SECONDS`, provisional standard of `0.3` s, to be calibrated with the real clip).

- **Configurable parameter:** both `/possession/players` and `/possession/teams` accept the optional parameter `confirmationSeconds` (finite number `>= 0`; negative or non-finite values return `400 Bad Request`). In Java, `AnalyticsService` offers overloads with `confirmationSeconds` and `MetricParams.forPossession(radiusMeters, confirmationSeconds)`. The value `0` reproduces exactly the immediate exchange per frame.
- **Time during confirmation:** while a candidate accumulates consecutive time (`frameId - previousFrameId == 1`, `Δt > 0`, `IN_PLAY`), the interval is held in buffer (nor the previous owner nor the unconfirmed candidate gets that time). If the candidate reaches `confirmationSeconds`, the possession changes, the retained time is credited to the new owner and the event is issued in the timeline in the confirmation frame. If it does not reach, the pending time is discarded without inventing ownership.
- **Possession per team:** count uses `teamId`, so a direct pass between colleagues on the same team does not restart the pending countdown or interrupt a confirmed team possession.
- **Absent ball.** In play, the candidate and the confirmed possession are preserved by up to `MatchConstants.POSSESSION_MISSING_BALL_TOLERANCE_SECONDS` (0.2 s) since the last detection, including in the frame where the ball reappears. Breaks starting or ending without ball stay out of totals and confirmation. The first frame above tolerance clears the state. Set the constant as `0` restores cleaning in the first absence. With `confirmationSeconds = 0`, it is worth the immediate cleaning of the original logic.
- **Loose Ball.** If the ball is visible and no player is in the radius, possession and candidate are cleaned immediately. The valid range until this frame is credited to the owner confirmed if there was no pending candidate.
- **Game stopped and discontinuities.** With confirmation enabled, the state is clean and the interval is discarded when the game leaves `IN_PLAY`, there is a `frameId` gap or the timestamp delta is negative or not finite. A repeated timestamp preserves continuity and adds zero seconds. With `confirmationSeconds = 0`, a player in the radius can take possession immediately in the first frame after a gap.
- **Note per time.** Those who use `PossessionStrategy.perTeam().addObserver(...)` receive events with Player IDs. Once the team has been confirmed, exchange between colleagues is reported immediately. Individual confirmation of the recipient is applied in player mode.
- **Effect on the bundled sample (`tracking_sample.json`):** Over 30 frames (0.967 s total), player 1 stays within the possession radius for 0.434 s (frames 1–14, before losing the ball in frame 15), and player 5 does so for 0.467 s (frames 16–30). With the default `0.3` s confirmation window, both confirm possession (player 1 at frame 10 / `0.333` s, loss at frame 15 / `0.500` s, and player 5 at frame 25 / `0.833` s). Each player and each team retains `0.467` s in total. `?confirmationSeconds=0` reproduces the immediate timeline transitions at frames 1, 15, and 16.

<a name="inferência-de-paradas-ta-84"></a>

### Stoppage inference (TA-84)

The inference is disabled by default. To activate it in API, add `--taticanalytics.game-status.inference-enabled=true` to Spring Boot arguments. In the console, use the same name as JVM property. In Java code with parser access, use `new JsonFrameParser(true)`.

```powershell
mvn compile exec:java "-Dexec.mainClass=com.taticanalytics.Main" "-Dtaticanalytics.game-status.inference-enabled=true"
```

`ballInPlaySeconds` adds only positive and finite intervals between consecutive frames in play. The input and output transitions of a stop are also out of the sum. Heuristics can mark false stops with static detection or lose stops with intermittent detections. JSON v1 does not receive interval markings between times (`HALF_TIME`) by API. [ Rules and limitations of inference](../docs/README.md#game-status-inference-ta-84)

<a name="núcleo-como-biblioteca-ta-86"></a>

## Core as a library (TA-86)

`mvn package` generates, in addition to API, a common JAR (`plain JAR`) with only the core of analysis.

| `target/` artifact | Content |
| --- | --- |
| `java_core-1.0-SNAPSHOT.jar` | API Executable Spring Boot (`java -jar`), the main artifact, as before. |
| `java_core-1.0-SNAPSHOT-core.jar` | Only `.class` of `model.*`, `AnalyticsService` (and its internal classes), `service.event.*`, `service.strategy.*` and `util.MatchConstants`, in addition to the Maven standard metadata in `META-INF/`. |

They are outside the JAR core `Application`, `Main`, the controller, the web configuration, the treatment of exceptions, `MatchStore`, the reading and export of files (`io.*`), `validation.*`, `util.LogSanitizer`, the application resources (`application.properties`, `tracking_sample.json`) and the packaging of Spring Boot (`BOOT-INF/`, nested dependencies, `Start-Class` and `Main-Class`). Whoever consumes the library mounts the very list of `FrameData`; the validations that the parser applies in reading are not executed.

The stop inference is outside the JAR of the core. Frames start at `IN_PLAY`, and metrics respect explicit marking via `FrameData.setGameStatus` before freezing.

<a name="decisão"></a>

### Decision

The build attaches the artifact using an extra execution of `maven-jar-plugin` in the same module. Practical gain today is small, because the frontend consumes API by HTTP. Gain is academic: the artifact demonstrates that the analysis engine runs without API, and verification in CI proves the JAR border (classes included, API/Spring exclusion Boot/recursos and external dependencies via `jdeps`) in addition to running the independent consumer. Cost is one block in `pom.xml`, two exemplo/verifica files outside `src/`, one step in CI and a JAR of about 28 KB in `mvn package`. `mvn test` does not change.

The separation into Maven modules was discarded for the time being, as it would require a parent POM and changes in paths and CI. Consequences of maintaining a module:

- The compiler does not impose the border. A new core dependency outside the `includes` list of the `pom.xml` needs to be added there (and the `VerifyCoreJar.java` check on the CI fails if the core bytecode references a class outside the border).
- The two JARs share the same POM, so the Maven coordinates of the core bring the dependencies of the API, unless the consumer excludes them.

Review the decision when there is a second real library consumer.

<a name="gerar-e-testar"></a>

### Build and test

Run the following command from `java_core`.

```powershell
mvn clean package
java examples/core-consumer/VerifyCoreJar.java target/java_core-1.0-SNAPSHOT-core.jar target/java_core-1.0-SNAPSHOT.jar
java -cp target/java_core-1.0-SNAPSHOT-core.jar examples/core-consumer/CoreConsumer.java
```

The [ border checker](examples/core-consumer/VerifyCoreJar.java) provides the inventory of JAR `core` entries, validates with `jdeps` that bytecode depends only on `java.base`, core itself classes and documented optional annotations, and ensures that the main JAR maintains `Start-Class: com.taticanalytics.Application`, `JarLauncher`, API resources and identical core classes.

The [consumer example](examples/core-consumer/CoreConsumer.java) calls `AnalyticsService` with a list of `FrameData` objects constructed in code and prints `Core JAR consumer: OK`. It runs with only the core JAR on the classpath, either directly (`java -cp ... CoreConsumer.java`) or compiled (`javac -cp target/java_core-1.0-SNAPSHOT-core.jar ...`). Because `TrackedEntitySummary` uses Jackson annotations, `javac` may report `unknown enum constant Include.ALWAYS`. Add `jackson-annotations` to the classpath to suppress the warning and `jackson-databind` to serialize the record with the names `team_id` and `frame_count`. Without Spring, the JVM ignores `@Service`. In a Spring consumer, explicitly register `AnalyticsService` in the application context.

<a name="consumir-pelo-maven"></a>

### Use from Maven

Install the artifacts in the local repository with `mvn install` and declare the `core` classifier in the consumer project. The `<exclusions>` block removes the transitive dependencies of API (`spring-boot-starter-web`, Spring MVC, Tomcat), but Maven still reads the POM shared from `java_core` and resolves its POM parent (`spring-boot-starter-parent:3.2.5`) during dependency resolution.

```xml
<dependency>
  <groupId>com.taticanalytics</groupId>
  <artifactId>java_core</artifactId>
  <version>1.0-SNAPSHOT</version>
  <classifier>core</classifier>
  <exclusions>
    <exclusion>
      <groupId>*</groupId>
      <artifactId>*</artifactId>
    </exclusion>
  </exclusions>
</dependency>
<dependency>
  <groupId>com.fasterxml.jackson.core</groupId>
  <artifactId>jackson-annotations</artifactId>
  <version>2.15.4</version>
</dependency>
```

<a name="contrato-e-compatibilidade"></a>

### Contract and compatibility

The `core` classifier delivers the classes listed in the table above, compiled for Java 17, for those who mount the `FrameData` in code.

- **Consumer-Exercited CI:** `AnalyticsService` with the builder without arguments, statistics of distance and speed, possession per player and per team with the standard radius, registration and removal of a `PossessionTimelineObserver`, heat map of a player and entity listing. Entries are `FrameData` with `Player`, `Ball` and `Referee`.
- **Included, but not exercised against JAR:** the other public members, such as the builder with their own strategies, lightning overloads and the direct use of `service.strategy.*`. The module tests cover the code, but not the consumption by the classifier.
- **Not supported:** extend `Entity` out of the project or access its `protected` fields. Read the data by `getId()`, `getX()` and `getY()`. `AnalyticsService.listEntities` recognizes only `Player`, `Ball` and `Referee`.
- **No guarantee:** the version is `1.0-SNAPSHOT`, without binary or source compatibility between builds. There is no promise about concurrent use of shared instances or JDKs other than 17. The validations of `io.*` and `validation.*` are out, and the artifact is not published in a remote repository.
