<a name="frontend-taticanalytics"></a>

# TaticAnalytics frontend

[Project README](../README.md) · [Documentation index](../docs/README.md)

[Run locally](#run) · [ Packaging for Windows](EMPACOTAMENTO-WINDOWS.md) · [Visual identity](../docs/reference/identidade-visual.md) · [Java core API](../docs/README.md#rest-api)

JavaFX 21 desktop application. The window opens without the backend, but the list of players requires the running API.

<a name="textos-da-interface-e-idiomas"></a>

## Interface text and languages

The UTF-8 catalogs [`ui_pt_BR.properties`](src/main/resources/com/taticanalytics/frontend/text/ui_pt_BR.properties) and [`ui_en.properties`](src/main/resources/com/taticanalytics/frontend/text/ui_en.properties) contain loading, empty, error, validation, and upload messages as well as labels and accessibility text. Brazilian Portuguese is the default. Use **EN** or **PT** in the top bar (`NavBar`) to switch the current screen immediately. The control is disabled during a match upload to avoid canceling it. Switching preserves the selected match, selected player (on Home and analysis), heatmap detail, custom display radius, and selected upload file. Scroll position and manual table sorting are recreated with the screen. The app saves the choice atomically to `preferences.properties` in the user data directory (`%LOCALAPPDATA%\TaticAnalytics` on Windows or `~/.taticanalytics` elsewhere, overridable with `-Dtaticanalytics.preferences.file=...`). The file contains no personal data and the app restores the preference on the next launch. If the file is malformed or unreadable, the app opens in English and keeps the file. If a permission or I/O error prevents saving, the language change still applies to the current session. The app logs the failure and keeps the previous preference for the next launch.

To perform the graphical tests of navigation and language exchange (isolated or together in the same JVM):

```sh
mvn -B -T 1 -f frontend/pom.xml -DforkCount=1 "-Dtest=LanguageSwitchIT,NavBarIT" test
```

1. Look for a key that already expresses the same concept. If you need a new one, add the same descriptive key to `ui_pt_BR.properties` and `ui_en.properties` with the panel or flow prefix.
2. In Java, use `UiText.text("chave")`. For parameters, type the default with `{0}`, `{1}` etc. and pass the arguments in the order of `MessageFormat`. Use `{0,number,0}` for a numerical identifier without a thousand-fold separator and write a literal apostrophe like `''` in parameterized patterns.
3. In FXML, use `%chave` references in the `text`, `promptText`, `accessibleText`, `accessibleHelp` and `title` properties. When you load a FXML directly, pass `UiText.resources()` to the `FXMLLoader`. The included files inherit the catalog from the layout containing them.
4. In the tests, mount the expected value with the key and the expected arguments. `mvn test` checks references, literals, key parity between the two languages and formatting arguments. Update `ui_pt_BR.snapshot.properties` along with intentional writing changes in Portuguese.

The numerical formats and unit symbols follow the `Locale` of the active language (`UiText.locale()` and `UiText.decimalSeparator()`). This includes times, percentages and rounding limits in `TeamPossessionSummary`, measurements in `PlayerStatsController` (`km/h`), legend in `PlayerHeatmapView`, progress in `MatchUploadController` and ordinals (`UiText.formatOrdinal`, such as `1º` / `1st`) and the `m` unit in `RankingText`. The decorative image `images/maos-notebook.png` on the home screen contains a static illustrative capture in Portuguese.

<a name="pré-requisitos"></a>

## Prerequisites

- JDK 17, recommended version and used as project build base. Point `JAVA_HOME` to install JDK and confirm with `mvn -version` that Maven is using Java 17.
- Apache Maven 3.9 available in `PATH`.
- Graphical session to open the window and access to Maven Central in the first build.

Maven downloads JavaFX and the platform's native libraries. Scene Builder is optional and serves to edit FXML screens.

<a name="executar"></a>

## Run

At the root of the repository, run the command below to open the **TacticAnalytics** window.

```sh
cd frontend
mvn clean javafx:run
```

On launch, the Home screen queries `GET /api/v1/analytics/players` in the background and lists only entities of type `player`, such as `Jogador 7 (Time 1)` (or `Jogador 21 (Time não informado)` when the team is null). While loading, it displays `Carregando jogadores…` with the selector and the button disabled. Matches without players show `Nenhum jogador encontrado nesta partida.`, and failures display the error message with **Tentar novamente**.

Select a player and click **Analisar jogador** to open `player-analysis.fxml`. **Jogadores**, in the top bar, opens the same screen without a chosen player: it displays the list and asks for the choice. On the left is the list of players of the match, with each team; click (or use arrows) changes the player. On the right is the header, four cards (approximate distance, maximum speed, time with the ball and position in the distance ranking), the heat map and ball possession per team and per player. Everything loads in the background, and exits the queries. In narrow windows, the panels stack with scrolling.

- **List and ranking** reuse the load of [distance ranking](#distance-ranking), one query at a time, so as not to delay the analysis of the chosen player. The list is reordered by distance when the load ends. No measured distance players show `—` and the situation; partial failures appear above the list in a short line (the full explanation is in the tooltip and accessibility text), with **Carregar ranking**. The distances already answered remain in memory, by departure (the sample and each separate sent match), until the application closes: back to the screen query the list of players and only the missing distances. Failures are not saved.
- **Tempo com a bola** and **Posse de bola** use the API’s default radius. Change the radius in **Posse por jogador**. The interface shows `—` when the API does not list the player in possession.

- **Statistics** queries `GET /api/v1/analytics/player/{id}/stats` and shows **Distância aproximada** (in whole meters, in `pt-BR`, as in the player list and ranking; the order uses the full value) and **Velocidade máxima** (`km/h`), with the “sustentada por 0,5 s” support line. For less than two frames (`frame_count < 2`), displays `—` with insufficient data warning without calling `/stats`. If API returns `null` speed, the screen displays the distance and displays `—` on the speed card, with a warning that a continuous 0.5 s window is missing. A zero measured speed appears as `0,0 km/h`. The ranking uses approximate distance and can classify players with unavailable speed.
- **Heatmap** queries `GET /api/v1/analytics/player/{id}/heatmap` and overlays time accumulated per cell on the pitch. The **Detalhe do mapa** control offers three levels (**Zonas** `4 × 6`, **Médio** `10 × 15` by default, and **Detalhado** `20 × 30`), applied immediately when selecting. The field adjusts to the available height by keeping the `105 × 68 m` ratio to fit without scrolling in a `1000 × 780` window, while smaller windows remain usable with scrolling. A zero-valued grid shows a message that no time on the pitch was recorded.

The panels display loading, content, void and failure states. In case of failure, **Tentar novamente** repeats only the query of that panel. Switching players cancels pending queries and updates the panels to the new selection. **Início**, in the top bar, cancels the queries and reloads the list on the home screen. Close the dialog cancels the queries and closes the execution.

In IDE, import `frontend/pom.xml` as Maven project. Set up the IDE Maven executable to use JDK 17 and run `clean javafx:run` in a Maven configuration of the `frontend` module. The `javafx:run` goal configures JavaFX modules at launch. The **Run** standard of the main class requires this JavaFX configuration to start the application.

<a name="estrutura"></a>

## Structure

Java packages stay in `src/main/java/com/taticanalytics/frontend/`.

| Package | Responsibility |
| --- | --- |
| `app` | JavaFX input, FXML root swap from `Scene` and HTTP client on-demand sharing by `SceneManager`. |
| `controller` | `HomeController` loads and selects players. `MatchUploadController` selects and sends a match file. `PlayerAnalysisController` mounts the player's screen: the list (`PlayerSidebar`), the cards, the heat map and possession (`PossessionOverview`). `PlayerStatsController` query and format approximate distance and maximum speed in `player-stats.fxml`. |
| `client` | HTTP communication with API REST (`AnalyticsApiClient`), outsourced configuration (`AnalyticsApiConfig`) and reportable errors (`ApiClientException` and `ApiErrorResponse`). |
| `ranking` | Component of the distance ranking covered: load (`RankingLoader`), sorting (`DistanceRanking`), text and controller. See [Distance ranking](#distance-ranking). |
| `concurrent` | Running synchronous calls on JavaFX tasks and delivering results on the interface thread. |
| `model` | Types representing the data received from API by the frontend (`TrackedEntitySummary`, `PlayerStats` and `HeatmapGrid`). |
| `component` | The `DataStateView` displays the panel states and the `PlayerHeatmapView` loads and draws the heat map over the `FieldCanvas`. `FieldGeometry` defines the measurements and `FieldTransform` converts meters into pixels. |

The screen files are in `src/main/resources/fxml/` and the default HTTP client configuration is in `src/main/resources/application.properties`, both loaded from classpath.

Pass the path from the root of the classpath, such as `sceneManager.show("/fxml/home.fxml")`. The start bar is optional. `sceneManager.show("fxml/home.fxml")` finds the same file. To navigate to the home screen or analysis, use `showHome()`, `showPlayers()` (no chosen player), `showPlayerAnalysis(id)` or `showPlayerAnalysis(id, players)`.

<a name="base-visual"></a>

## Visual foundation

- `src/main/resources/css/application.css` is the only style sheet: colors (`-ta-*`), typography and reusable classes `screen-title`, `section-title`, `muted`, `error-text`, `glass-panel`, `page-header`, `stat-card` (with `stat-label` and `stat-value`), `pill`, `team-swatch` (with `team1-swatch` or `team2-swatch`) and `primary` for the main button. Unclass buttons are secondary. Brand red is not used in small text and the time color always appears with the name of the time.
- `component/Theme` loads the fonts, applies the sheet to the scene and sets the window icon. `component/NavBar` is the top bar (`<NavBar fx:id="navBar"/>`), connected by `SceneManager`: **Início**, **Jogadores**, **Ranking**, **Posse de bola** (opens possession per team; possession per player remains on the home screen) and **Enviar partida**. When changing screen, the focus goes to the first control of the content (**Cancelar** ranking and **Voltar para a partida de amostra** the panels are left out) or, if none is available, for the current item of the bar; the initial screen of a sent match keeps the focus on the start name. `mvn -f frontend/pom.xml "-Dtest=NavBarIT" test`. `component/Logo` and `component/Icon` They draw the mark and the icons.
- `fonts/` brings static instances of Oswald (600 and 700) and Inter Tight (400, 500, 600 and 700), generated with `fontTools.varLib.instancer` (`updateFontNames=True`) from variable sources of [google/fonts](https://github.com/google/fonts/tree/0563c9ef06e118672be21b6b403b34676762d00a/ofl), with OFL licenses. The 500 and 600 weights are own families in CSS (`"Inter Tight Medium"`, `"Inter Tight SemiBold"`, `"Oswald SemiBold"`).
- The icons are from [Phosphor](https://github.com/phosphor-icons/core) (MIT, `icons/LICENSE-Phosphor.txt`). `images/estadio-escuro.jpg` is the background of the stadium, already blurred and darkened. The image was generated by Canva's IA image tool at the request of the project author, without identifiable marks or people.
- `images/maos-notebook.png` from the home screen brings together two images: the hands holding the notebook, generated by the IA image tool of Canva at the request of the project author, and, in the transparent area of the screen, the approved model of the player's screen (illustrative data). The set was cut and reduced to 1440 × 730. `component/HomeShowcase` draws the image on the watermark and hides it when it lacks height; the tilted cards appear from 1100 px wide.

<a name="componente-do-campo"></a>

## Pitch component

`FieldCanvas` draws a field of 105 × 68 m with contour, middle line, center circle, large and small areas and penalty marks, in the measurements of [IFAB Law 1](https://www.theifab.com/laws/latest/the-field-of-play/). It uses the same scale on both axes, gets centralized and is redesigned when the size changes. The heat map panel uses this component on the player's analysis screen.

```java
FieldCanvas field = new FieldCanvas();
VBox.setVgrow(field, Priority.ALWAYS);
root.getChildren().add(field);
```

To overwrite data, get the current conversion with `field.fieldTransform()` (empty as long as there is no space) and recalcule-a when the component changes in size. The returned coordinates are local to `FieldCanvas`.

| Input | Origin and meaning of y | Method |
| --- | --- | --- |
| Tracking (TA-50 contract) | Top left corner, y down | `fromTracking(x, y)` |
| Heatmap cell | Row 0 at the top, column 0 at the left | `heatmapCell(rows, cols, row, col)` |
| Cartesian (TA-97) | Bottom left corner, y up | `fromCartesian(x, yUp)` |

Tracking and heatmap data should not be inverted before conversion or pass through `fromCartesian`: the result would be mirrored vertically.

```java
field.fieldTransform().ifPresent(transform -> {
    Point2D player = transform.fromTracking(10.0, 5.0);                 // perto do topo
    Rectangle2D cell = transform.heatmapCell(10, 15, 0, 0);             // canto superior esquerdo
    Point2D cartesian = transform.fromCartesian(10.0, 5.0);             // perto da base
});
```

The drawing does not include penalty arcs, corner arcs, central mark or goals. The strokes use nominal coordinates as central axis (approaching presentation in relation to measurement by the external edge of IFAB), and lines and marks maintain minimal thickness in pixels to remain visible in reduced sizes.

To avoid overlapping markings in impracticable sizes without distorting geometry, `FieldCanvas` requires minimum `0.75 px/m` scale (about `103 × 75 px` without inserts, considering the `12 px` margin on each side; below `24 px` on any axis there is no internal useful area). Below this limit, the component paints only the pitch and `fieldTransform()` returns `Optional.empty()`. To crop future layers of overlap to the field, use `transform.fromTracking(FieldGeometry.BOUNDARY)`.

<a name="configuração-do-cliente-http"></a>

## HTTP client configuration

The `AnalyticsApiClient` client reuses a single instance of `java.net.http.HttpClient`, applies explicit timeouts of connection and request and consumes the five REST endpoints in `/api/v1/analytics`:

- `GET /api/v1/analytics/players` (`listEntities()`)
- `GET /api/v1/analytics/player/{id}/stats` (`getPlayerStats(int)`)
- `GET /api/v1/analytics/possession/players` (`getPossessionPerPlayer()` / `getPossessionPerPlayer(Double)`)
- `GET /api/v1/analytics/possession/teams` (`getPossessionPerTeam()` / `getPossessionPerTeam(Double)`)
- `GET /api/v1/analytics/player/{id}/heatmap` (`getPlayerHeatmap(int)` / `getPlayerHeatmap(int, Integer, Integer, Double, Double)`)

Optional query parameters (`radius`, `rows`, `cols`, `fieldWidth` and `fieldHeight`) are only sent when reported (not null). Calls are synchronous and launch `ApiClientException` with error rating (`HTTP_ERROR`, `TIMEOUT`, `CONNECTION_ERROR`, `TRANSPORT_ERROR`, `DESERIALIZATION_ERROR` or `INTERRUPTED`), HTTP status and structured error body (`ApiErrorResponse`) when available.

Default values are in `frontend/src/main/resources/application.properties`:

| Property (`application.properties` / `-D`) | Environment variable | Default | Description |
| --- | --- | --- | --- |
| `taticanalytics.api.base-url` | `TATICANALYTICS_API_BASE_URL` | `http://localhost:8080` | URL server base of API (without `/api/v1/analytics`; end bars are normalized). |
| `taticanalytics.api.connect-timeout-ms` | `TATICANALYTICS_API_CONNECT_TIMEOUT_MS` | `5000` | Timeout of HTTP connection in milliseconds (all positive). |
| `taticanalytics.api.request-timeout-ms` | `TATICANALYTICS_API_REQUEST_TIMEOUT_MS` | `10000` | Timeout of queries (GET) in milliseconds (all positive). |
| `taticanalytics.api.upload-timeout-ms` | `TATICANALYTICS_API_UPLOAD_TIMEOUT_MS` | `60000` | Basic upload deadline, in milliseconds (positive whole). The total deadline, which covers sending, processing in the Core and receiving the response, adds to it 1 s by entire MiB of the file. |

<a name="precedência-de-override"></a>

### Precedence of override

`AnalyticsApiConfig.load()` solves each configuration in this order (from the highest to the lowest priority):

1. System property of JVM (`-Dtaticanalytics.api.base-url=...`).
2. Environment variable (`TATICANALYTICS_API_BASE_URL=...`).
3. `src/main/resources/application.properties` file in classpath.
4. Standard values embedded in `AnalyticsApiConfig`.

Blank values in the system property or environment variable are ignored and fall to the next level. Invalid non-empty values (cheme outside `http` / `https`, URL malformed, explicit port outside the `1..65535` range or timeout less than or equal to zero) immediately fail with `IllegalArgumentException`, indicating in the message the source (`propriedade de sistema`, `variável de ambiente` or `application.properties`). When the port is not informed in URL, the default scheme port (`80` for `http`, `443` for `https`) is preserved.

When running the application with `mvn javafx:run`, use **environment variables** to overwrite the configuration: `javafx-maven-plugin` (`0.0.8`) starts the JavaFX application in a JVM daughter that inherits the environment, but **does not forward** `-Dtaticanalytics.api.*` flags passed to the Maven process (`mvn javafx:run -Dtaticanalytics.api.base-url=...` is ignored by the application JVM).

Playable commands from the repository root to overwrite via environment variable in `mvn javafx:run`:

```powershell
# PowerShell (execute a partir da raiz do repositório)
Push-Location frontend
$env:TATICANALYTICS_API_BASE_URL = "http://localhost:8081"
$env:TATICANALYTICS_API_CONNECT_TIMEOUT_MS = "3000"
$env:TATICANALYTICS_API_REQUEST_TIMEOUT_MS = "8000"
mvn clean javafx:run
Pop-Location
# Opcional: remova o override da sessão atual ao terminar
Remove-Item Env:TATICANALYTICS_API_BASE_URL, Env:TATICANALYTICS_API_CONNECT_TIMEOUT_MS, Env:TATICANALYTICS_API_REQUEST_TIMEOUT_MS
```

```sh
# Bash / zsh (execute a partir da raiz do repositório)
(cd frontend && \
  TATICANALYTICS_API_BASE_URL=http://localhost:8081 \
  TATICANALYTICS_API_CONNECT_TIMEOUT_MS=3000 \
  TATICANALYTICS_API_REQUEST_TIMEOUT_MS=8000 \
  mvn clean javafx:run)
```

System properties (`-Dtaticanalytics.api.base-url=http://localhost:8081`) take precedence over environment variables when passed directly to the JVM of the application (e.g. in direct `java` executions or tests), and it is also possible to construct `AnalyticsApiConfig.of("http://localhost:8081")` programmatically.

<a name="upload-de-partida"></a>

### Match upload

`uploadMatch(Path, UploadProgress)` sends a `.json` file up to 640 MiB (671,088,640 bytes, the default limit per Java Core file) in `POST /api/v1/analytics/matches` and returns `matchId` from the 201 response, which needs to be a UUID in 8-4-4-4-12 format; another value generates `DESERIALIZATION_ERROR`. The call is blocking: execute-a outside JavaFX Application Thread and interrupts the caller thread to cancel. Progress counts the bytes of the file delivered to the HTTP client; reaching 100% does not confirm reception or server processing. Keep the file stable until the method returns.

The file is read in blocks, in validation and in upload, without being loaded whole in memory. The submission deadline is the base term (`upload-timeout-ms`, 60 s by default) plus 1 s by entire MiB file: 700 s for 640 MiB. In connections that do not support this pace, increase the base time. Local validation takes place before the deadline starts.

There is no automatic retry. Timeout, cancellation or failure without **response do not guarantee that the server has stopped registering the** match: it may already have registered it or still register it. Repeating the upload can create a duplicate and remove an older match from the Core storage.

Local Failures Launch `UploadValidationException` (`INVALID_FILE`, `FILE_TOO_LARGE` or `FILE_CHANGED` ). When there is evidence of change or read error during uploading, the original cause is preserved; exceptions of progress callback are propagated as they came. The change detection compares size and modification date before uploading and size during reading, so a rewriting of the same size during uploading may go unnotified. E/S They continue as `ApiClientException`; one `TRANSPORT_ERROR` in the status of the not indicated, or discard, exceed size on the server.

<a name="tela-de-envio-de-partida"></a>

### Match upload screen

**Enviar partida**, on the home screen, opens `match-upload.fxml` (`MatchUploadController`, or `SceneManager.showMatchUpload()`). `FileChooser` filters `*.json`; format and size are validated by the client before any request. Sending runs outside JavaFX Application Thread, with progress of the bytes delivered to the HTTP client and then waits undetermined for confirmation. During uploading, the output is by **Cancelar envio**, which warns that the match can still be logged; close the window or change the scene root also cancels. There is no automatic retraction. In low windows, the screen gains vertical scroll to keep the warnings accessible; the top bar is disabled during upload.

After a valid 201 response, the dashboard automatically opens in the sent match and the selector gets the focus when the players arrive. If the opening fails, **Abrir dashboard** tries to open the confirmed match and **Início** returns to the previous selection. The initial screen, player analysis and the other panels identify the match by the filename. On the home screen, the starting code appears below the name and gets focused by the keyboard. On the other panels, the code is in the tooltip and in the auxiliary accessible text. In the distance ranking, the tooltip also shows the full name when the header abbreviates it. The queries use the `matchId` of the selected match. **Abrir a amostra**, on the home screen, and **Voltar para a partida de amostra**, on the other panels, change the selection and cancel the previous queries. When the sample is already open, **Abrir a amostra** rolls up to the player selector and takes the focus on it. In low windows, the initial screen gains vertical scrolling.

Core keeps up to four games sent in memory. An unknown, deleted or lost match after restarting the server returns HTTP 404. The interface indicates that you need to send the file again or return to the sample. **Posse por jogador**, **Posse por time** and **Ranking de distância** panels are accessible from the home screen via `SceneManager` (`showPlayerPossession()`, `showTeamPossession()` and `showDistanceRanking()`), use the same selected `matchId`, have the upper bar and offer **Voltar para a partida de amostra**.

```sh
mvn -f frontend/pom.xml "-Dtest=MatchUploadViewIT" test
```

The test opens a JavaFX window against a loopback stub; rode-o in a graphical test session, in a Maven's own invocation. Covers navigation, local rejections, progress, repeated shooting, failures, cancellation, already lined results, closing the window and shipping deadline. With `"-Dta101.evidence-dir=<pasta>"`, it saves captures PNG from the screen.

`MatchUploadLayoutIT` (`"-Dtest=MatchUploadLayoutIT"`, under the same conditions) measures the screen with a long file name and the cancellation notice on 320×240, 260×220, 320×300 and 800×600: uncut text and buttons and **Início** reachable.

Run each window class in your own Maven invocation in a graphical test session.

```sh
mvn -f frontend/pom.xml "-Dtest=DashboardNavigationIT" test
mvn -f frontend/pom.xml "-Dtest=MatchDashboardViewIT" test
mvn -f frontend/pom.xml "-Dtest=PanelNavigationIT" test
```

`DashboardNavigationIT` checks the focus, scrolling of the Home and recovery of the HTTP 404 in the Home and analysis. `MatchDashboardViewIT` checks the automatic transition, cancellation, exit with a queued response and recovery of navigation failure against a loopback stub. With `"-DmatchDashboard.test.backend.url=http://127.0.0.1:<porta>"`, it also checks the data of the uploaded match and the return to the sample after eviction. `PanelNavigationIT` checks the navigation of the home screen to **Posse por jogador**, **Posse por time** and **Ranking de distância** (sample, uploaded match, local retry, cancellation on return, HTTP 404 and small windows); with `"-DpanelNavigation.test.backend.url=http://127.0.0.1:<porta>"`, exercise the three panels against a disposable Core. Use a disposable Core instance, because the scenario records additional matches.

<a name="mensagens-de-erro-e-validação-com-o-backend"></a>

### Error and validation messages with backend

Use `ApiErrorTranslator.report(erro)` once at the point where the failure is handled. The method returns the message to the interface and records the status, origin, path without parameter values and the first frames of the exceptions when available. `userMessage(erro)` returns the same text without registering another occurrence. The translator preserves the details of known validations from the backend to HTTP 400 and uses default messages for the other details received.

Run `mvn -f frontend/pom.xml clean test` at the root of the repository with JDK 17 to run tests using stubs. To include opt-in validation against Java core, launch a local instance at another terminal, also from the root.

```sh
mvn -f java_core/pom.xml spring-boot:run "-Dspring-boot.run.arguments=--server.address=127.0.0.1 --server.port=18091"
```

Once Java core starts, turn the frontend suite.

```sh
mvn -f frontend/pom.xml clean test "-Dta91.backend-url=http://127.0.0.1:18091"
```

Real validation covers HTTP 400 for invalid radius, invalid grid, and non-numerical ID, plus HTTP 200 with zero distance and unavailable speed for a non-existent ID in the sample. The case HTTP 404 is exercised by a local stub. Closes the instance of Java core with Ctrl+C after testing.

<a name="ranking-de-distância"></a>

## Distance ranking

`src/main/resources/fxml/ranking/distance-ranking.fxml` (`com.taticanalytics.frontend.ranking.DistanceRankingController` controller) is a reusable panel, either directly loaded or by `fx:include` and accessible by the dashboard on `distance-ranking-screen.fxml` (`SceneManager.showDistanceRanking()`). When used alone, nothing is consulted until the user clicks on **Carregar ranking** or the host calls `load()`; by the dashboard screen, the load starts by displaying the screen using the client of the selected match. Cancel, hide the panel or close the window discards the pending load.

The distance is approximate (Core softens the positions in 0.2 s), and the interface warns this on the player's card, player list, and ranking.

The table is within `DataStateView` `rankingState`, and the controller defines the action of **Tentar novamente** in Java with `setOnRetry`:

| Situation | Displayed state |
| --- | --- |
| Before first charge or after cancel | Content, empty table. |
| List or statistics in progress | Charging, with the progress bar above and without the spinning indicator. |
| List without players | Empty. |
| Player list failed (except HTTP 404 uploaded match) | Failed, with **Tentar novamente**, which reloads the ranking. |
| Partial or all statistics failed (except HTTP 404 for an uploaded match) | Content: The affected players appear as `Falha ao carregar` and no position. The summary informs the amount and the first cause (it is only registered on the console), and **Carregar ranking** repeats the entire load. |
| Uploaded match unavailable (HTTP 404 in the list or any statistics) | Failed, without **Tentar novamente**, clean table and **Carregar ranking** disabled; pending statistics are interrupted. |

When the height is insufficient, the panel gains vertical scrolling. In the failure state, it rolls the necessary to display the message and, when present, **Tentar novamente**.

The window test uses a local loopback server. Rode-o from the clone root, in a graphical test session and in a Maven's own invocation. Add `"-Dta99.snapshot-dir=<pasta temporária>"` to save PNGs. The opening of this FXML in the Scene Builder was not verified.

```sh
mvn -f frontend/pom.xml "-Dtest=DistanceRankingViewIT" test
```

<a name="abrir-o-fxml-no-scene-builder"></a>

## Open the FXML in Scene Builder

1. Use [ Gluon Scene Builder 21.0.0](https://github.com/gluonhq/scenebuilder/releases/tag/21.0.0), the version tested with the frontend FXML.
2. Select **File → Open** and open `frontend/src/main/resources/fxml/home.fxml` (or `player-analysis.fxml` for the analysis screen).
3. In the **Document** panel, expand **Controller** and check out the `com.taticanalytics.frontend.controller.HomeController` class.
4. Select `ComboBox` and check out `playerSelector` in the inspector's **field fx:id** section **Code**.
5. Select the **Analisar jogador** button and check out the **On Action** link with `handleAnalyze` in the same section. In FXML, this link appears as `onAction="#handleAnalyze"`.
6. On the home screen, check out the `DataStateView` `playersState`, which involves the selector and the **Analisar jogador** button. The controller sets up **Tentar novamente** to recharge the player list. In `player-analysis.fxml`, check out `PlayerAnalysisController`, `playerLabel`, `sidebar` (`PlayerSidebar`), `possession` (`PossessionOverview`), `statusLabel`, the `navBar` (`NavBar`) bar, the panel included `player-stats.fxml` and `playerHeatmap` (`PlayerHeatmapView`, defined in `player-heatmap.fxml`).
7. Check out `statsState`, `distanceValue`, `speedValue` and `statsNote` in `player-stats.fxml`. `statsState` and the state of heatmap (`heatmapDataState` in CSS) are `DataStateView` controls. The panels link **Tentar novamente** in Java with `setOnRetry`. Opening of the own controls in Scene Builder has not been verified. If the classes are not resolved, build the frontend JAR and try to import it into **JAR/FXML Manager**.

<a name="verificar-a-consulta-em-segundo-plano"></a>

## Check background query

Run from the clone root with JDK 17 and Maven. The commands with `-Dtest=…IT` open JavaFX windows and must run on a graphical test session to preserve the focus of the work session.

```sh
mvn -version
mvn -f frontend/pom.xml clean test
mvn -f frontend/pom.xml "-Dtest=HomeQueryIT" test
mvn -f frontend/pom.xml "-Dtest=PlayerStatsPanelIT" test
mvn -f frontend/pom.xml "-Dtest=PlayerHeatmapViewIT" test
mvn -f frontend/pom.xml "-Dtest=PlayerScreenIT" test
```

Turn a Maven invocation window test class.

`HomeQueryIT` uses loopback ports chosen by the system. Covers invalid configuration with new attempt after correction, unavailable server with message line break, HTTP 503 with new attempt, timeout response with recovery in new attempt, match without players (empty list or no entities) `player`), filtering and labeling in `ComboBox`, preservation of the prompt by re-showing the Home after selection, selection, navigation for analysis and return reusing the customer HTTP Do not `SceneManager`, Statistical panel in analysis (formatting in `pt-BR` of `m` and `km/h`, player exchange with time label, insufficient data with `frame_count < 2`, warning of ambiguous zero, new attempt after HTTP 503, cancellation when changing players or returning and readability in narrow and low windows), cancellation of pending query when closing the window or changing screen, and discard of callbacks already lined up (success and error) after cancellation.

Add `"-DqueryState.test.evidence.dir=<pasta temporária>"` when running `HomeQueryIT` to capture the four states or `DashboardNavigationIT` to capture the unavailable starting error in small windows and the **Tentar novamente** action after a HTTP 503 in 320 × 240.

The `PlayerStatsPanelIT` covers the loading, data, empty and failed states of the statistics panel, the new attempt that repeats only the statistical query, the focus of the keyboard, the 300 px width failure, the cancellation while hiding the window and discarding obsolete responses.Add `"-DplayerStats.test.evidence.dir=<pasta temporária>"` to save a PNG from each state.

`PlayerHeatmapViewIT` covers the map states, player swapping with the selector, grid change, rendering, and captioning, the new independent attempt at statistics and deletion of queries. Use `"-Dheatmap.test.evidence.dir=<pasta temporária>"` to save PNGs and `"-Dheatmap.test.backend.url=http://127.0.0.1:18091"` to include the scenario with Java core and sample data.

<a name="gerar-o-jar"></a>

## Build the JAR

In `frontend`, run `mvn package` to generate `target/frontend-1.0-SNAPSHOT.jar`. This thin JAR contains the classes and FXML resources of the project and is generated without JavaFX dependencies, native components and the `Main-Class` entry in the manifest.

To distribute and execute the frontend on Windows x64 without depending on installed JDK or Maven (decision adopted in TA-105 for the presentation), build the `app-image` with Java 17 runtime and JavaFX embedded following [EMPACOTAMENTO-WINDOWS.md](EMPACOTAMENTO-WINDOWS.md).
