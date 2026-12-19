package com.taticanalytics.controller;

// LEARNING NOTE: `import static`
// A normal `import` brings in a CLASS. An `import static` brings in a single static METHOD
// of a class, so we can call it directly: `when(...)` instead of `Mockito.when(...)`.
// Python analogy: it works like `from module import function`.
import static org.hamcrest.Matchers.hasSize;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyDouble;
import static org.mockito.ArgumentMatchers.anyInt;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.multipart;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

// LIBRARY: Java Collections Framework
// `List` is the interface (the "type" of the list) and `ArrayList` is the concrete implementation.
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;

// LIBRARY: JUnit 5 and Spring Boot Test
// `@Test` comes from JUnit (the same one used in `AnalyticsServiceTest`). The other imports come
// from `spring-boot-starter-test`, which is already declared in the `pom.xml` with test scope.
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;
import org.junit.jupiter.params.provider.ValueSource;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.WebMvcTest;
import org.springframework.boot.test.mock.mockito.MockBean;
import org.springframework.test.web.servlet.MockMvc;

// Classes from our own project that this test uses.
import ch.qos.logback.classic.Level;
import ch.qos.logback.classic.Logger;
import ch.qos.logback.classic.spi.ILoggingEvent;
import ch.qos.logback.core.read.ListAppender;
import com.taticanalytics.exception.GlobalExceptionHandler;
import com.taticanalytics.io.JsonFrameParser;
import com.taticanalytics.model.FrameData;
import com.taticanalytics.model.HeatmapGrid;
import com.taticanalytics.model.PlayerStats;
import com.taticanalytics.service.AnalyticsService;
import com.taticanalytics.service.MatchStore;
import com.taticanalytics.util.MatchConstants;
import org.slf4j.LoggerFactory;
import org.springframework.mock.web.MockMultipartFile;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;

// PURPOSE:
// This class tests the WEB LAYER of the application: the `AnalyticsController` (routes, URL
// parameters, HTTP status codes and the JSON that goes back to the client).
// It does NOT test the business logic (distance, possession, heatmap). That is already covered by
// `AnalyticsServiceTest` and `AnalyticsServiceHeatmapTest`. Here the service is replaced by a fake.
//
// SPRING ANNOTATION: `@WebMvcTest`
// Normally, starting the application creates EVERYTHING (the server, every service, every parser).
// `@WebMvcTest` tells Spring: "For this test, start only the web layer": the controller we name,
// the `@ControllerAdvice` (`GlobalExceptionHandler`), `WebConfig`, and the machinery that converts
// URL parameters and Java objects to JSON. No real server and no file reading, so it runs fast.
//
// SYNTAX: `AnalyticsController.class`
// This is a reference to the class itself (not to an object). It means "the controller called
// AnalyticsController is the one under test".
@WebMvcTest(AnalyticsController.class)
public class AnalyticsControllerTest {

    // SPRING ANNOTATION: `@Autowired`
    // Tells Spring: "Fill this field with the matching object from your container of beans."
    // We never write `new MockMvc(...)`: `@WebMvcTest` creates one for us.
    //
    // LEARNING NOTE: `MockMvc`
    // It is a "fake browser". `mockMvc.perform(get("/some/route"))` sends an HTTP request straight
    // to the controller, with no network and no real server, and lets us inspect the response.
    @Autowired
    private MockMvc mockMvc;

    // SPRING CONCEPT: Beans and `@MockBean`
    // A "bean" is an object created and managed by Spring (like `AnalyticsService`, marked with
    // `@Service`). The `AnalyticsController` receives its dependencies through its constructor,
    // and Spring fetches them from its container.
    // But `@WebMvcTest` loads ONLY the web layer, so the real `AnalyticsService` and
    // `MatchStore` are NOT in the container, and the controller could not be created.
    // `@MockBean` solves this: it creates a MOCK (a stand-in object with the same methods as the
    // real class, but that does nothing real) and puts it in the container in place of the real one.
    //
    // Why mock them? Isolation (if this test fails, the problem is in the controller, not in the
    // math), no dependency on `tracking_sample.json`, and control (we choose what they answer).
    @MockBean
    private AnalyticsService analyticsService;

    @MockBean
    private MatchStore matches;

    // ANNOTATION: `@Test`
    // Marks the method as a test case. Without it, JUnit would ignore the method.
    //
    // SYNTAX: `throws Exception`
    // `matches.sample()` and `mockMvc.perform(...)` declare that they may throw
    // checked exceptions. Instead of catching them, the test just passes them up: if one is
    // thrown, the test fails.
    @Test
    public void shouldReturnPlayerStatsAsJson() throws Exception {

        // TESTING: "Arrange, Act, Assert" Pattern (AAA)
        // STEP 1: ARRANGE - Teach the mocks what to answer.
        //
        // The list can be empty: the service is fake and will not calculate anything with it.
        // We reuse the same variable below so it is clear that it is the same list on both sides.
        List<FrameData> frames = new ArrayList<>();

        // LEARNING NOTE: `when(...).thenReturn(...)`
        // Read it as a sentence: "WHEN this method is called on the mock, THEN return this value."
        // The controller retrieves the sample from the match store before calculating stats.
        when(matches.sample()).thenReturn(frames);

        // Same idea for the service: "when it is called with these frames and player id 7, return
        // stats with a total distance of 12.5 and a max speed of 5.0".
        when(analyticsService.calculatePlayerStats(frames, 7)).thenReturn(new PlayerStats(12.5, 5.0));

        // STEP 2: ACT - Send the fake HTTP request.
        // The path is the junction of two annotations in the controller:
        // `@RequestMapping("/api/v1/analytics")` on the class + `@GetMapping("/player/{id}/stats")`
        // on the method, where `{id}` becomes 7.
        mockMvc.perform(get("/api/v1/analytics/player/7/stats"))

                // STEP 3: ASSERT - Verify the response.
                // SYNTAX: Method chaining
                // Each `.andExpect(...)` is one check, and they are chained with dots (the line
                // breaks are only formatting). If any check fails, the test fails and the message
                // says which one.
                //
                // `status().isOk()` checks that the HTTP status code is 200.
                .andExpect(status().isOk())

                // LEARNING NOTE: `jsonPath`
                // `$` is the root of the JSON, and `.totalDistance` is a field inside it.
                // The field names come from the getters of `PlayerStats`: Jackson removes the
                // `get` and lowercases the first letter (`getTotalDistance()` -> `totalDistance`).
                .andExpect(jsonPath("$.totalDistance").value(12.5))
                .andExpect(jsonPath("$.maxSpeed").value(5.0))

                // 5.0 m/s * 3.6 = 18.0 km/h (the conversion done by `getMaxSpeedKmh()`).
                .andExpect(jsonPath("$.maxSpeedKmh").value(18.0));
    }

    // TESTING: Error path (unhappy path)
    // The first test covered the "everything goes well" scenario. A good test suite also checks
    // what happens when the client sends something invalid. Here the id in the URL is "abc"
    // instead of a number, but the controller expects an `int`.
    //
    // What happens: Spring tries to convert "abc" to `int`, fails and throws a
    // `MethodArgumentTypeMismatchException` BEFORE the controller method even runs. The
    // `GlobalExceptionHandler` (a `@ControllerAdvice`, loaded by `@WebMvcTest`) catches it and
    // builds the 400 JSON. So this test checks the controller and the exception handler together.
    @Test
    public void shouldReturnBadRequestWhenPlayerIdIsNotANumber() throws Exception {

        // No ARRANGE step here: the request is rejected before the controller calls the parser or
        // the service, so there is nothing to teach the mocks with `when(...)`.

        // ACT: Send the invalid request ("abc" where a number is expected).
        mockMvc.perform(get("/api/v1/analytics/player/abc/stats"))

                // ASSERT: `isBadRequest()` checks that the HTTP status code is 400.
                .andExpect(status().isBadRequest())

                // The JSON body is built by `handleTypeMismatch` in `GlobalExceptionHandler`.
                // We check the three fixed fields: the numeric status, the error title and the
                // message that names the wrong parameter and the expected type.
                // LEARNING NOTE: We do NOT check `$.timestamp`, because it changes at every run
                // (`LocalDateTime.now()`) and the test would fail randomly.
                .andExpect(jsonPath("$.status").value(400))
                .andExpect(jsonPath("$.error").value("Invalid Parameter Type"))
                .andExpect(jsonPath("$.message").value("Parameter 'id' should be of type int"));

        // LEARNING NOTE: `verify(mock, never())`
        // `when(...)` teaches a mock what to answer; `verify(...)` asks it afterwards: "were you
        // called?". With `never()` we assert that the service was NOT called, which proves that
        // the invalid request was blocked before reaching the business logic.
        //
        // `any()` and `anyInt()` are wildcards ("any list", "any int"). We use them because we do
        // not care WHICH arguments would have been used, only that there was no call at all.
        // MOCKITO RULE: if one argument is a wildcard, all of them must be (no mixing with `7`).
        verify(analyticsService, never()).calculatePlayerStats(any(), anyInt());
    }

    // =====================================================================
    // POSSESSION PER TEAM (`/possession/teams`)
    // =====================================================================

    // TESTING: Testing a branch of the controller
    // `getPossessionPerTeam` has an `if (radius != null)`. That means TWO paths exist, and each one
    // needs its own test. This is the path where the client sends NO radius.
    //
    // Expected behavior: the controller calls the overloaded service method WITHOUT a radius
    // (`calculatePossessionTimePerTeam(frames)`), so the service uses its default constant.
    @Test
    public void shouldUseDefaultRadiusWhenRadiusIsNotProvidedForTeams() throws Exception {

        // ARRANGE: Teach the mocks. Team 10 held the ball for 2.0s and team 20 for 3.0s.
        List<FrameData> frames = new ArrayList<>();
        when(matches.sample()).thenReturn(frames);
        when(analyticsService.calculatePossessionTimePerTeam(frames))
                .thenReturn(Map.of(10, 2.0, 20, 3.0));

        // ACT + ASSERT: No `?radius=...` in the URL.
        // LEARNING NOTE: Map keys become JSON TEXT
        // A Java `Map<Integer, Double>` is serialized as `{"10": 2.0, "20": 3.0}`: JSON keys are
        // always strings. That is why we use the bracket notation `$['10']` instead of `$.10`.
        mockMvc.perform(get("/api/v1/analytics/possession/teams"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$['10']").value(2.0))
                .andExpect(jsonPath("$['20']").value(3.0));

        // VERIFY: The one-argument overload was used, and the two-argument one was NOT.
        // `anyDouble()` is the wildcard for a `double` argument (like `anyInt()` for an `int`).
        verify(analyticsService).calculatePossessionTimePerTeam(frames);
        verify(analyticsService, never()).calculatePossessionTimePerTeam(any(), anyDouble());
    }

    // A supplied radius, including values near either bound, reaches the two-argument method.
    @ParameterizedTest
    @ValueSource(doubles = {0.001, 3.5, 49.999})
    public void shouldUseCustomRadiusWhenRadiusIsProvidedForTeams(double radius) throws Exception {

        // ARRANGE: Stub the two-argument method for the requested radius.
        List<FrameData> frames = new ArrayList<>();
        when(matches.sample()).thenReturn(frames);
        when(analyticsService.calculatePossessionTimePerTeam(frames, radius))
                .thenReturn(Map.of(10, 4.0));

        mockMvc.perform(get("/api/v1/analytics/possession/teams").queryParam("radius", Double.toString(radius)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$['10']").value(4.0));

        verify(analyticsService).calculatePossessionTimePerTeam(frames, radius);
        verify(analyticsService, never()).calculatePossessionTimePerTeam(any());
        verify(analyticsService, never()).calculatePossessionTimePerTeam(any(), anyDouble(), anyDouble());
    }

    @ParameterizedTest
    @ValueSource(doubles = {0.0, 0.5, 2.5})
    void shouldUseDefaultRadiusWhenOnlyConfirmationSecondsIsProvidedForTeams(double confirmationSeconds)
            throws Exception {
        List<FrameData> frames = new ArrayList<>();
        when(matches.sample()).thenReturn(frames);
        when(analyticsService.calculatePossessionTimePerTeam(
                frames, MatchConstants.BALL_CONTROL_RADIUS, confirmationSeconds))
                .thenReturn(Map.of(10, 4.0));

        mockMvc.perform(get("/api/v1/analytics/possession/teams")
                        .queryParam("confirmationSeconds", Double.toString(confirmationSeconds)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$['10']").value(4.0));

        verify(analyticsService).calculatePossessionTimePerTeam(
                frames, MatchConstants.BALL_CONTROL_RADIUS, confirmationSeconds);
        verify(analyticsService, never()).calculatePossessionTimePerTeam(any());
        verify(analyticsService, never()).calculatePossessionTimePerTeam(any(), anyDouble());
    }

    @Test
    void shouldForwardRadiusAndConfirmationSecondsWhenBothAreProvidedForTeams() throws Exception {
        List<FrameData> frames = new ArrayList<>();
        when(matches.sample()).thenReturn(frames);
        when(analyticsService.calculatePossessionTimePerTeam(frames, 3.5, 0.75))
                .thenReturn(Map.of(10, 5.0));

        mockMvc.perform(get("/api/v1/analytics/possession/teams")
                        .queryParam("radius", "3.5")
                        .queryParam("confirmationSeconds", "0.75"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$['10']").value(5.0));

        verify(analyticsService).calculatePossessionTimePerTeam(frames, 3.5, 0.75);
        verify(analyticsService, never()).calculatePossessionTimePerTeam(any());
        verify(analyticsService, never()).calculatePossessionTimePerTeam(any(), anyDouble());
    }

    // =====================================================================
    // POSSESSION PER PLAYER (`/possession/players`)
    // =====================================================================

    // Same two paths as the teams endpoint, now for `getPossessionPerPlayer`.
    // The keys of the JSON are player ids instead of team ids.
    @Test
    public void shouldUseDefaultRadiusWhenRadiusIsNotProvidedForPlayers() throws Exception {

        // ARRANGE: Player 1 held the ball for 4.5s and player 2 for 1.5s.
        List<FrameData> frames = new ArrayList<>();
        when(matches.sample()).thenReturn(frames);
        when(analyticsService.calculatePossessionTimePerPlayer(frames))
                .thenReturn(Map.of(1, 4.5, 2, 1.5));

        // ACT + ASSERT
        mockMvc.perform(get("/api/v1/analytics/possession/players"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$['1']").value(4.5))
                .andExpect(jsonPath("$['2']").value(1.5));

        // VERIFY: Default overload used, custom-radius method untouched.
        verify(analyticsService).calculatePossessionTimePerPlayer(frames);
        verify(analyticsService, never()).calculatePossessionTimePerPlayer(any(), anyDouble());
    }

    @ParameterizedTest
    @ValueSource(doubles = {0.001, 3.5, 49.999})
    public void shouldUseCustomRadiusWhenRadiusIsProvidedForPlayers(double radius) throws Exception {

        List<FrameData> frames = new ArrayList<>();
        when(matches.sample()).thenReturn(frames);
        when(analyticsService.calculatePossessionTimePerPlayer(frames, radius))
                .thenReturn(Map.of(1, 6.0));

        mockMvc.perform(get("/api/v1/analytics/possession/players").queryParam("radius", Double.toString(radius)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$['1']").value(6.0));

        verify(analyticsService).calculatePossessionTimePerPlayer(frames, radius);
        verify(analyticsService, never()).calculatePossessionTimePerPlayer(any());
        verify(analyticsService, never()).calculatePossessionTimePerPlayer(any(), anyDouble(), anyDouble());
    }

    @ParameterizedTest
    @ValueSource(doubles = {0.0, 0.5, 2.5})
    void shouldUseDefaultRadiusWhenOnlyConfirmationSecondsIsProvidedForPlayers(double confirmationSeconds)
            throws Exception {
        List<FrameData> frames = new ArrayList<>();
        when(matches.sample()).thenReturn(frames);
        when(analyticsService.calculatePossessionTimePerPlayer(
                frames, MatchConstants.BALL_CONTROL_RADIUS, confirmationSeconds))
                .thenReturn(Map.of(1, 6.0));

        mockMvc.perform(get("/api/v1/analytics/possession/players")
                        .queryParam("confirmationSeconds", Double.toString(confirmationSeconds)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$['1']").value(6.0));

        verify(analyticsService).calculatePossessionTimePerPlayer(
                frames, MatchConstants.BALL_CONTROL_RADIUS, confirmationSeconds);
        verify(analyticsService, never()).calculatePossessionTimePerPlayer(any());
        verify(analyticsService, never()).calculatePossessionTimePerPlayer(any(), anyDouble());
    }

    @Test
    void shouldForwardRadiusAndConfirmationSecondsWhenBothAreProvidedForPlayers() throws Exception {
        List<FrameData> frames = new ArrayList<>();
        when(matches.sample()).thenReturn(frames);
        when(analyticsService.calculatePossessionTimePerPlayer(frames, 3.5, 0.75))
                .thenReturn(Map.of(1, 7.0));

        mockMvc.perform(get("/api/v1/analytics/possession/players")
                        .queryParam("radius", "3.5")
                        .queryParam("confirmationSeconds", "0.75"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$['1']").value(7.0));

        verify(analyticsService).calculatePossessionTimePerPlayer(frames, 3.5, 0.75);
        verify(analyticsService, never()).calculatePossessionTimePerPlayer(any());
        verify(analyticsService, never()).calculatePossessionTimePerPlayer(any(), anyDouble());
    }

    // =====================================================================
    // PLAYER HEATMAP (`/player/{id}/heatmap`)
    // =====================================================================

    // The heatmap endpoint has the most complex branching: 4 optional parameters (`rows`, `cols`,
    // `fieldWidth`, `fieldHeight`). The rule in the controller is:
    //   - NO parameter at all -> the simple overload `generatePlayerHeatmap(frames, id)`.
    //   - ANY parameter       -> the full method, filling the missing ones with `MatchConstants`.
    // The tests below cover requests with none, some, or all of the parameters.

    // Path 1: no query parameters.
    @Test
    public void shouldUseDefaultHeatmapWhenNoParametersAreProvided() throws Exception {

        // ARRANGE: The fake service returns a tiny 2x3 grid, enough to check the JSON structure.
        // LEARNING NOTE: We build a REAL `HeatmapGrid` here (it is just a data holder, not a
        // service), so it is fine to use it instead of mocking it.
        List<FrameData> frames = new ArrayList<>();
        when(matches.sample()).thenReturn(frames);
        when(analyticsService.generatePlayerHeatmap(frames, 7))
                .thenReturn(new HeatmapGrid(2, 3, 105.0, 68.0));

        // ACT + ASSERT
        // The JSON fields come from the getters of `HeatmapGrid`: `getRows()` -> `rows`,
        // `getCols()` -> `cols` and `getGrid()` -> `grid`.
        //
        // LEARNING NOTE: `hasSize(2)` (Hamcrest matcher)
        // `jsonPath` accepts either a plain value or a "matcher". `hasSize(2)` means "this JSON
        // array has exactly 2 elements". The grid has one inner array per row, so 2 rows = size 2.
        // Hamcrest comes bundled with `spring-boot-starter-test`.
        mockMvc.perform(get("/api/v1/analytics/player/7/heatmap"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.rows").value(2))
                .andExpect(jsonPath("$.cols").value(3))
                .andExpect(jsonPath("$.grid", hasSize(2)));

        // VERIFY: Simple overload used, full method never called.
        // The full method has 6 parameters, so the wildcard needs 6 as well:
        // (list, id, rows, cols, fieldWidth, fieldHeight).
        verify(analyticsService).generatePlayerHeatmap(frames, 7);
        verify(analyticsService, never())
                .generatePlayerHeatmap(any(), anyInt(), anyInt(), anyInt(), anyDouble(), anyDouble());
    }

    // Path 2: only ONE parameter (`rows=20`). The controller must fill the other three with the
    // constants from `MatchConstants`. This is the "graceful fallback" logic with ternary operators.
    @Test
    public void shouldFillMissingHeatmapParametersWithDefaultsWhenOnlyRowsIsProvided() throws Exception {

        // ARRANGE: We stub the FULL method with exactly the values we EXPECT the controller to
        // build: rows = 20 (from the URL) and the other three taken from `MatchConstants`.
        // If the controller used a different fallback, the stub would not match and the response
        // would be empty, so the test would fail.
        List<FrameData> frames = new ArrayList<>();
        when(matches.sample()).thenReturn(frames);
        when(analyticsService.generatePlayerHeatmap(frames, 7, 20,
                MatchConstants.DEFAULT_GRID_COLS, MatchConstants.FIELD_LENGTH, MatchConstants.FIELD_WIDTH))
                .thenReturn(new HeatmapGrid(20, MatchConstants.DEFAULT_GRID_COLS,
                        MatchConstants.FIELD_LENGTH, MatchConstants.FIELD_WIDTH));

        // ACT + ASSERT: The URL has only `rows`. The columns must come back as the default (15).
        mockMvc.perform(get("/api/v1/analytics/player/7/heatmap?rows=20"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.rows").value(20))
                .andExpect(jsonPath("$.cols").value(MatchConstants.DEFAULT_GRID_COLS));

        // VERIFY: The full method received the mixed values, and the simple overload was skipped.
        verify(analyticsService).generatePlayerHeatmap(frames, 7, 20,
                MatchConstants.DEFAULT_GRID_COLS, MatchConstants.FIELD_LENGTH, MatchConstants.FIELD_WIDTH);
        verify(analyticsService, never()).generatePlayerHeatmap(any(), anyInt());
    }

    @Test
    void shouldFillMissingHeatmapParametersWithDefaultsWhenOnlyFieldWidthIsProvided() throws Exception {
        List<FrameData> frames = List.of();
        when(matches.sample()).thenReturn(frames);
        HeatmapGrid heatmap = new HeatmapGrid(MatchConstants.DEFAULT_GRID_ROWS, MatchConstants.DEFAULT_GRID_COLS,
                100.0, MatchConstants.FIELD_WIDTH);
        when(analyticsService.generatePlayerHeatmap(frames, 7, MatchConstants.DEFAULT_GRID_ROWS,
                MatchConstants.DEFAULT_GRID_COLS, 100.0, MatchConstants.FIELD_WIDTH)).thenReturn(heatmap);

        mockMvc.perform(get("/api/v1/analytics/player/7/heatmap").queryParam("fieldWidth", "100.0"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.rows").value(MatchConstants.DEFAULT_GRID_ROWS))
                .andExpect(jsonPath("$.cols").value(MatchConstants.DEFAULT_GRID_COLS));

        verify(analyticsService).generatePlayerHeatmap(frames, 7, MatchConstants.DEFAULT_GRID_ROWS,
                MatchConstants.DEFAULT_GRID_COLS, 100.0, MatchConstants.FIELD_WIDTH);
        verify(analyticsService, never()).generatePlayerHeatmap(any(), anyInt());
    }

    // Path 3: ALL four parameters. Nothing should fall back to the constants, every value comes
    // from the URL. This also proves that `fieldWidth` and `fieldHeight` are bound correctly.
    @ParameterizedTest
    @CsvSource({"5, 8", "1, 100", "100, 1"})
    public void shouldForwardAllHeatmapParametersWhenAllAreProvided(int rows, int cols) throws Exception {

        // ARRANGE
        List<FrameData> frames = new ArrayList<>();
        when(matches.sample()).thenReturn(frames);
        when(analyticsService.generatePlayerHeatmap(frames, 7, rows, cols, 100.0, 60.0))
                .thenReturn(new HeatmapGrid(rows, cols, 100.0, 60.0));

        // ACT + ASSERT
        mockMvc.perform(get("/api/v1/analytics/player/7/heatmap")
                        .queryParam("rows", Integer.toString(rows))
                        .queryParam("cols", Integer.toString(cols))
                        .queryParam("fieldWidth", "100.0")
                        .queryParam("fieldHeight", "60.0"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.rows").value(rows))
                .andExpect(jsonPath("$.cols").value(cols))
                .andExpect(jsonPath("$.grid", hasSize(rows)));

        // VERIFY: Every value from the URL reached the service.
        verify(analyticsService).generatePlayerHeatmap(frames, 7, rows, cols, 100.0, 60.0);
    }

    @ParameterizedTest
    @CsvSource({"rows, 0", "rows, -1", "rows, 101", "cols, 0", "cols, -1", "cols, 101"})
    void shouldRejectGridSizesOutsideInclusiveBounds(String parameter, String value) throws Exception {
        mockMvc.perform(get("/api/v1/analytics/player/7/heatmap").queryParam(parameter, value))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.status").value(400))
                .andExpect(jsonPath("$.error").value("Bad Request"))
                .andExpect(jsonPath("$.message")
                        .value("Parameter '" + parameter + "' must be an integer between 1 and 100 inclusive"));

        verifyNoInteractions(matches, analyticsService);
    }

    @ParameterizedTest
    @CsvSource({
            "fieldWidth, 0", "fieldWidth, -1", "fieldWidth, NaN", "fieldWidth, Infinity", "fieldWidth, -Infinity",
            "fieldHeight, 0", "fieldHeight, -1", "fieldHeight, NaN", "fieldHeight, Infinity", "fieldHeight, -Infinity"
    })
    void shouldRejectNonPositiveOrNonFiniteFieldDimensions(String parameter, String value) throws Exception {
        mockMvc.perform(get("/api/v1/analytics/player/7/heatmap").queryParam(parameter, value))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.status").value(400))
                .andExpect(jsonPath("$.error").value("Bad Request"))
                .andExpect(jsonPath("$.message")
                        .value("Parameter '" + parameter + "' must be a finite number greater than 0"));

        verifyNoInteractions(matches, analyticsService);
    }

    @Test
    void shouldRejectInvalidFieldHeightWhenRowsIsValid() throws Exception {
        mockMvc.perform(get("/api/v1/analytics/player/7/heatmap")
                        .queryParam("rows", "20")
                        .queryParam("fieldHeight", "-1"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.status").value(400))
                .andExpect(jsonPath("$.error").value("Bad Request"))
                .andExpect(jsonPath("$.message").value("Parameter 'fieldHeight' must be a finite number greater than 0"));

        verifyNoInteractions(matches, analyticsService);
    }

    @ParameterizedTest
    @ValueSource(strings = {"0", "-1", "50", "51", "NaN", "Infinity", "-Infinity"})
    void shouldRejectInvalidRadiusForPlayersAndTeams(String radius) throws Exception {
        for (String endpoint : List.of("players", "teams")) {
            mockMvc.perform(get("/api/v1/analytics/possession/{endpoint}", endpoint).queryParam("radius", radius))
                    .andExpect(status().isBadRequest())
                    .andExpect(jsonPath("$.status").value(400))
                    .andExpect(jsonPath("$.error").value("Bad Request"))
                    .andExpect(jsonPath("$.message")
                            .value("Parameter 'radius' must be a finite number strictly between 0 and 50 meters"));
        }

        verifyNoInteractions(matches, analyticsService);
    }

    @ParameterizedTest
    @ValueSource(strings = {"-0.001", "-1", "NaN", "Infinity", "-Infinity"})
    void shouldRejectInvalidConfirmationSecondsForPlayersAndTeams(String confirmationSeconds) throws Exception {
        for (String endpoint : List.of("players", "teams")) {
            mockMvc.perform(get("/api/v1/analytics/possession/{endpoint}", endpoint)
                            .queryParam("confirmationSeconds", confirmationSeconds))
                    .andExpect(status().isBadRequest())
                    .andExpect(jsonPath("$.status").value(400))
                    .andExpect(jsonPath("$.error").value("Bad Request"))
                    .andExpect(jsonPath("$.message").value(
                            "Parameter 'confirmationSeconds' must be a finite number greater than or equal to 0"));
        }

        verifyNoInteractions(matches, analyticsService);
    }

    @ParameterizedTest
    @CsvSource({
            "/player/7/heatmap, rows, abc, Integer",
            "/player/7/heatmap, rows, 2.5, Integer",
            "/player/7/heatmap, cols, abc, Integer",
            "/player/7/heatmap, cols, 2.5, Integer",
            "/player/7/heatmap, fieldWidth, abc, Double",
            "/player/7/heatmap, fieldHeight, abc, Double",
            "/possession/players, radius, abc, Double",
            "/possession/teams, radius, abc, Double",
            "/possession/players, confirmationSeconds, abc, Double",
            "/possession/teams, confirmationSeconds, abc, Double"
    })
    void shouldKeepTypeMismatchResponseForUnconvertibleParameters(
            String endpoint, String parameter, String value, String type) throws Exception {
        mockMvc.perform(get("/api/v1/analytics" + endpoint).queryParam(parameter, value))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.status").value(400))
                .andExpect(jsonPath("$.error").value("Invalid Parameter Type"))
                .andExpect(jsonPath("$.message").value("Parameter '" + parameter + "' should be of type " + type));

        verifyNoInteractions(matches, analyticsService);
    }

    // =====================================================================
    // INTERNAL ERROR (500)
    // =====================================================================

    // TESTING: Simulating a failure with `thenThrow`
    // `when(...).thenReturn(...)` teaches a mock to answer normally. `when(...).thenThrow(...)`
    // teaches it to FAIL. Here we simulate the sample file being unreadable (for example, missing
    // from disk), which makes `matches.sample()` throw an `IOException`.
    //
    // The controller does not catch it (it just declares `throws IOException`), so the exception
    // goes up to the catch-all `handleGeneralException` in `GlobalExceptionHandler`, which must
    // answer HTTP 500 with a generic message.
    //
    // LEARNING NOTE: The test output will show an ERROR log with a stack trace for this test.
    // That is expected: the handler logs unexpected errors with `logger.error` (TA-67), and this
    // test deliberately triggers one. It does not mean the test failed.
    @ParameterizedTest
    @ValueSource(strings = {"/api/v1/analytics/player/7/stats", "/api/v1/analytics/players"})
    public void shouldReturnInternalServerErrorWhenSampleDataCannotBeLoaded(String path) throws Exception {

        // ARRANGE: Make sample loading fail.
        // Mockito only accepts a checked exception here if the real method declares it
        // (`sample() throws IOException`), which protects us from impossible scenarios.
        when(matches.sample()).thenThrow(new IOException("sample file not found"));

        // ACT + ASSERT: `isInternalServerError()` checks that the HTTP status code is 500.
        // SECURITY NOTE: The message is the generic text from the handler. We also prove that the
        // real reason ("sample file not found") is NOT leaked to the client.
        mockMvc.perform(get(path))
                .andExpect(status().isInternalServerError())
                .andExpect(jsonPath("$.status").value(500))
                .andExpect(jsonPath("$.error").value("Internal Server Error"))
                .andExpect(jsonPath("$.message")
                        .value("An internal error occurred while processing the analytics request."));

        // VERIFY: The parser failed before the service could be reached.
        verifyNoInteractions(analyticsService);
    }

    @Test
    public void shouldLogErrorOnlyOnceAndReturnGeneric500WhenRealParserFails() throws Exception {
        JsonFrameParser failingRealParser = new JsonFrameParser() {
            @Override
            public List<FrameData> loadSampleData() throws IOException {
                return loadFromClasspath("missing_in_api.json");
            }
        };
        MockMvc realMvc = MockMvcBuilders
                .standaloneSetup(new AnalyticsController(new AnalyticsService(), new MatchStore(failingRealParser)))
                .setControllerAdvice(new GlobalExceptionHandler())
                .build();

        Logger parserLogger = (Logger) LoggerFactory.getLogger(JsonFrameParser.class);
        Logger handlerLogger = (Logger) LoggerFactory.getLogger(GlobalExceptionHandler.class);
        ListAppender<ILoggingEvent> parserAppender = new ListAppender<>();
        ListAppender<ILoggingEvent> handlerAppender = new ListAppender<>();
        parserAppender.start();
        handlerAppender.start();
        parserLogger.addAppender(parserAppender);
        handlerLogger.addAppender(handlerAppender);

        try {
            realMvc.perform(get("/api/v1/analytics/player/1/stats"))
                    .andExpect(status().isInternalServerError())
                    .andExpect(jsonPath("$.status").value(500))
                    .andExpect(jsonPath("$.error").value("Internal Server Error"))
                    .andExpect(jsonPath("$.message")
                            .value("An internal error occurred while processing the analytics request."));

            long parserErrors = parserAppender.list.stream()
                    .filter(event -> event.getLevel() == Level.ERROR)
                    .count();
            long handlerErrors = handlerAppender.list.stream()
                    .filter(event -> event.getLevel() == Level.ERROR)
                    .count();

            assertEquals(0, parserErrors, "JsonFrameParser must not duplicate ERROR logs");
            assertEquals(1, handlerErrors, "GlobalExceptionHandler must log the failure once at ERROR level");
        } finally {
            parserLogger.detachAppender(parserAppender);
            handlerLogger.detachAppender(handlerAppender);
            parserAppender.stop();
            handlerAppender.stop();
        }
    }

    @Test
    public void shouldMatchCliAnalyticsResultsWhenUsingRealParserAndService() throws Exception {
        JsonFrameParser realParser = new JsonFrameParser();
        AnalyticsService realService = new AnalyticsService();
        List<FrameData> cliFrames = realParser.loadSampleData();
        PlayerStats expectedStats = realService.calculatePlayerStats(cliFrames, 1);
        Map<Integer, Double> expectedPlayerPossession = realService.calculatePossessionTimePerPlayer(cliFrames);
        Map<Integer, Double> expectedTeamPossession = realService.calculatePossessionTimePerTeam(cliFrames);
        Map<Integer, Double> expectedImmediatePlayerPossession = realService.calculatePossessionTimePerPlayer(
                cliFrames, MatchConstants.BALL_CONTROL_RADIUS, 0.0);
        Map<Integer, Double> expectedImmediateTeamPossession = realService.calculatePossessionTimePerTeam(
                cliFrames, MatchConstants.BALL_CONTROL_RADIUS, 0.0);
        int expectedEntityCount = realService.listEntities(cliFrames).size();

        MockMvc realMvc = MockMvcBuilders
                .standaloneSetup(new AnalyticsController(realService, new MatchStore(realParser)))
                .setControllerAdvice(new GlobalExceptionHandler())
                .build();

        realMvc.perform(get("/api/v1/analytics/player/1/stats"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.totalDistance").value(expectedStats.getTotalDistance()))
                .andExpect(jsonPath("$.maxSpeed").value(expectedStats.getMaxSpeed()))
                .andExpect(jsonPath("$.maxSpeedKmh").value(expectedStats.getMaxSpeedKmh()));

        // With the 0.3 s default confirmation threshold, both stints in tracking_sample.json confirm
        // (0.434 s for player 1 and 0.467 s for player 5), matching the CLI totals under both default and 0 s.
        realMvc.perform(get("/api/v1/analytics/possession/players"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$['1']").value(expectedPlayerPossession.get(1)))
                .andExpect(jsonPath("$['5']").value(expectedPlayerPossession.get(5)));

        realMvc.perform(get("/api/v1/analytics/possession/teams"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$['1']").value(expectedTeamPossession.get(1)))
                .andExpect(jsonPath("$['2']").value(expectedTeamPossession.get(2)));

        realMvc.perform(get("/api/v1/analytics/possession/players").queryParam("confirmationSeconds", "0"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$['1']").value(expectedImmediatePlayerPossession.get(1)))
                .andExpect(jsonPath("$['5']").value(expectedImmediatePlayerPossession.get(5)));

        realMvc.perform(get("/api/v1/analytics/possession/teams").queryParam("confirmationSeconds", "0"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$['1']").value(expectedImmediateTeamPossession.get(1)))
                .andExpect(jsonPath("$['2']").value(expectedImmediateTeamPossession.get(2)));

        realMvc.perform(get("/api/v1/analytics/players"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$", hasSize(expectedEntityCount)));
    }

    @Test
    public void shouldReturnFriendly400AndLogSanitizedDiagnosticWhenUploadedJsonIsInvalid() throws Exception {
        MockMvc realMvc = MockMvcBuilders
                .standaloneSetup(new AnalyticsController(new AnalyticsService(), new MatchStore(new JsonFrameParser())))
                .setControllerAdvice(new GlobalExceptionHandler())
                .build();

        Logger handlerLogger = (Logger) LoggerFactory.getLogger(GlobalExceptionHandler.class);
        ListAppender<ILoggingEvent> handlerAppender = new ListAppender<>();
        handlerAppender.start();
        handlerLogger.addAppender(handlerAppender);

        try {
            MockMultipartFile missingTimestamp = new MockMultipartFile(
                    "file", "missing_ts.json", "application/json",
                    "{\"frames\":[{\"frame_id\":1}]}".getBytes(StandardCharsets.UTF_8));
            realMvc.perform(multipart("/api/v1/analytics/matches").file(missingTimestamp))
                    .andExpect(status().isBadRequest())
                    .andExpect(jsonPath("$.status").value(400))
                    .andExpect(jsonPath("$.message")
                            .value("Arquivo de rastreamento inválido. Envie um documento JSON no formato v1."));

            List<String> firstWarns = handlerAppender.list.stream()
                    .filter(event -> event.getLevel() == Level.WARN)
                    .map(ILoggingEvent::getFormattedMessage)
                    .toList();
            assertEquals(1, firstWarns.size());
            assertTrue(firstWarns.get(0).contains("\"timestamp\""));
            assertTrue(firstWarns.get(0).contains("frame_id=1"));

            handlerAppender.list.clear();
            MockMultipartFile forgedField = new MockMultipartFile(
                    "file", "forged.json", "application/json",
                    "{\"bad\\n2099-01-01 ERROR FORGED\":1,\"frames\":[]}".getBytes(StandardCharsets.UTF_8));
            realMvc.perform(multipart("/api/v1/analytics/matches").file(forgedField))
                    .andExpect(status().isBadRequest())
                    .andExpect(jsonPath("$.message")
                            .value("Arquivo de rastreamento inválido. Envie um documento JSON no formato v1."));

            List<String> secondWarns = handlerAppender.list.stream()
                    .filter(event -> event.getLevel() == Level.WARN)
                    .map(ILoggingEvent::getFormattedMessage)
                    .toList();
            assertEquals(1, secondWarns.size());
            assertFalse(secondWarns.get(0).contains("\n"));
            assertFalse(secondWarns.get(0).contains("\r"));
            assertTrue(secondWarns.get(0).contains("bad\\n2099-01-01 ERROR FORGED"));

            long errors = handlerAppender.list.stream()
                    .filter(event -> event.getLevel() == Level.ERROR)
                    .count();
            assertEquals(0, errors);
        } finally {
            handlerLogger.detachAppender(handlerAppender);
            handlerAppender.stop();
        }
    }

    @Test
    public void shouldReturn500AndLogErrorWhenUploadFailsWithInternalIoException() throws Exception {
        MockMvc realMvc = MockMvcBuilders
                .standaloneSetup(new AnalyticsController(new AnalyticsService(), new MatchStore(new JsonFrameParser())))
                .setControllerAdvice(new GlobalExceptionHandler())
                .build();

        Logger handlerLogger = (Logger) LoggerFactory.getLogger(GlobalExceptionHandler.class);
        ListAppender<ILoggingEvent> handlerAppender = new ListAppender<>();
        handlerAppender.start();
        handlerLogger.addAppender(handlerAppender);

        try {
            byte[] prefix = "{\"frames\":[".getBytes(StandardCharsets.UTF_8);
            MockMultipartFile failingUpload = new MockMultipartFile("file", "broken_io.json", "application/json", prefix) {
                @Override
                public InputStream getInputStream() {
                    return new InputStream() {
                        private int offset = 0;

                        @Override
                        public int read() throws IOException {
                            if (offset < prefix.length) {
                                return prefix[offset++] & 0xFF;
                            }
                            throw new IOException("simulated temp storage read failure");
                        }
                    };
                }
            };

            realMvc.perform(multipart("/api/v1/analytics/matches").file(failingUpload))
                    .andExpect(status().isInternalServerError())
                    .andExpect(jsonPath("$.status").value(500))
                    .andExpect(jsonPath("$.error").value("Internal Server Error"))
                    .andExpect(jsonPath("$.message")
                            .value("An internal error occurred while processing the analytics request."));

            long errors = handlerAppender.list.stream()
                    .filter(event -> event.getLevel() == Level.ERROR)
                    .count();
            assertEquals(1, errors);
        } finally {
            handlerLogger.detachAppender(handlerAppender);
            handlerAppender.stop();
        }
    }

    @Test
    public void shouldReturnSprintCountInPlayerStatsWithCustomParameters() throws Exception {
        List<FrameData> frames = List.of();
        when(matches.sample()).thenReturn(frames);
        when(analyticsService.calculatePlayerStats(frames, 10, 6.5, 0.8, 0.3))
                .thenReturn(new PlayerStats(420.0, 8.2, 4));

        mockMvc.perform(get("/api/v1/analytics/player/10/stats")
                        .param("sprintSpeedThreshold", "6.5")
                        .param("sprintMinDuration", "0.8")
                        .param("sprintMaxGap", "0.3"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.totalDistance").value(420.0))
                .andExpect(jsonPath("$.maxSpeed").value(8.2))
                .andExpect(jsonPath("$.sprintCount").value(4));

        verify(analyticsService).calculatePlayerStats(frames, 10, 6.5, 0.8, 0.3);
    }

    @ParameterizedTest
    @CsvSource({
            "sprintSpeedThreshold, 0",
            "sprintSpeedThreshold, -1",
            "sprintSpeedThreshold, 1e-13",
            "sprintSpeedThreshold, 0.05",
            "sprintSpeedThreshold, 0.0999",
            "sprintSpeedThreshold, NaN",
            "sprintSpeedThreshold, Infinity",
            "sprintSpeedThreshold, -Infinity",
            "sprintMinDuration, 0",
            "sprintMinDuration, -0.5",
            "sprintMinDuration, 0.01",
            "sprintMinDuration, 0.0499",
            "sprintMinDuration, NaN",
            "sprintMinDuration, Infinity",
            "sprintMaxGap, -0.1",
            "sprintMaxGap, NaN",
            "sprintMaxGap, Infinity",
            "sprintMaxGap, -Infinity"
    })
    public void shouldRejectInvalidSprintParametersWith400(String param, String value) throws Exception {
        mockMvc.perform(get("/api/v1/analytics/player/10/stats").param(param, value))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.status").value(400));

        verifyNoInteractions(analyticsService);
    }

    @Test
    public void shouldAcceptHugeFiniteSprintParameters() throws Exception {
        List<FrameData> frames = List.of();
        when(matches.sample()).thenReturn(frames);
        when(analyticsService.calculatePlayerStats(frames, 10, 1e9, 1e9, 1e9))
                .thenReturn(new PlayerStats(100.0, 5.0, 0));

        mockMvc.perform(get("/api/v1/analytics/player/10/stats")
                        .param("sprintSpeedThreshold", "1e9")
                        .param("sprintMinDuration", "1e9")
                        .param("sprintMaxGap", "1e9"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.sprintCount").value(0));

        verify(analyticsService).calculatePlayerStats(frames, 10, 1e9, 1e9, 1e9);
    }

    @Test
    public void shouldAcceptInclusiveMinimumSprintParameters() throws Exception {
        List<FrameData> frames = List.of();
        when(matches.sample()).thenReturn(frames);
        when(analyticsService.calculatePlayerStats(frames, 10, 0.1, 0.05, 0.0))
                .thenReturn(new PlayerStats(100.0, 5.0, 2));

        mockMvc.perform(get("/api/v1/analytics/player/10/stats")
                        .param("sprintSpeedThreshold", "0.1")
                        .param("sprintMinDuration", "0.05")
                        .param("sprintMaxGap", "0"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.sprintCount").value(2));

        verify(analyticsService).calculatePlayerStats(frames, 10, 0.1, 0.05, 0.0);
    }

    @Test
    public void shouldReturnAccelerationAndHighIntensityStatsWithCustomParameters() throws Exception {
        List<FrameData> frames = List.of();
        when(matches.sample()).thenReturn(frames);
        when(analyticsService.calculatePlayerStats(frames, 10, 7.0, 1.0, 0.5, 2.5, 3.5, 0.4, 0.2, 5.0))
                .thenReturn(new PlayerStats(420.0, 8.2, 4, 4.1, 4.9, 3, 2, 115.5, 1));

        mockMvc.perform(get("/api/v1/analytics/player/10/stats")
                        .param("accelerationThreshold", "2.5")
                        .param("decelerationThreshold", "3.5")
                        .param("accelerationMinDuration", "0.4")
                        .param("accelerationMaxGap", "0.2")
                        .param("highIntensitySpeedThreshold", "5.0"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.totalDistance").value(420.0))
                .andExpect(jsonPath("$.maxSpeed").value(8.2))
                .andExpect(jsonPath("$.sprintCount").value(4))
                .andExpect(jsonPath("$.maxAcceleration").value(4.1))
                .andExpect(jsonPath("$.maxDeceleration").value(4.9))
                .andExpect(jsonPath("$.accelerationCount").value(3))
                .andExpect(jsonPath("$.decelerationCount").value(2))
                .andExpect(jsonPath("$.highIntensityDistance").value(115.5))
                .andExpect(jsonPath("$.discardedAccelerationSamples").value(1));

        verify(analyticsService).calculatePlayerStats(frames, 10, 7.0, 1.0, 0.5, 2.5, 3.5, 0.4, 0.2, 5.0);
    }

    @ParameterizedTest
    @CsvSource({
            "accelerationThreshold, 0",
            "accelerationThreshold, -1",
            "accelerationThreshold, 0.05",
            "accelerationThreshold, 12.1",
            "accelerationThreshold, 1e9",
            "accelerationThreshold, NaN",
            "accelerationThreshold, Infinity",
            "accelerationThreshold, -Infinity",
            "decelerationThreshold, 0",
            "decelerationThreshold, -2",
            "decelerationThreshold, 12.5",
            "decelerationThreshold, NaN",
            "decelerationThreshold, Infinity",
            "accelerationMinDuration, 0",
            "accelerationMinDuration, -0.5",
            "accelerationMinDuration, 0.01",
            "accelerationMinDuration, 60.1",
            "accelerationMinDuration, NaN",
            "accelerationMinDuration, Infinity",
            "accelerationMaxGap, 0",
            "accelerationMaxGap, -0.1",
            "accelerationMaxGap, 10.1",
            "accelerationMaxGap, NaN",
            "accelerationMaxGap, Infinity",
            "highIntensitySpeedThreshold, 0",
            "highIntensitySpeedThreshold, -1",
            "highIntensitySpeedThreshold, 0.05",
            "highIntensitySpeedThreshold, 20.1",
            "highIntensitySpeedThreshold, 1e9",
            "highIntensitySpeedThreshold, NaN",
            "highIntensitySpeedThreshold, Infinity"
    })
    public void shouldRejectInvalidAccelerationAndHighIntensityParametersWith400(String param, String value) throws Exception {
        mockMvc.perform(get("/api/v1/analytics/player/10/stats").param(param, value))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.status").value(400));

        verifyNoInteractions(analyticsService);
    }

    @Test
    public void shouldPreservePlayerStatsJsonKeyOrder() throws Exception {
        List<FrameData> frames = List.of();
        when(matches.sample()).thenReturn(frames);
        when(analyticsService.calculatePlayerStats(frames, 10))
                .thenReturn(new PlayerStats(420.0, 8.2, 4, 4.1, 4.9, 3, 2, 115.5, 1));

        String json = mockMvc.perform(get("/api/v1/analytics/player/10/stats"))
                .andExpect(status().isOk())
                .andReturn()
                .getResponse()
                .getContentAsString();

        var fieldNames = new java.util.ArrayList<String>();
        new com.fasterxml.jackson.databind.ObjectMapper().readTree(json).fieldNames().forEachRemaining(fieldNames::add);
        org.junit.jupiter.api.Assertions.assertEquals(
                List.of(
                        "totalDistance",
                        "maxSpeed",
                        "sprintCount",
                        "maxSpeedKmh",
                        "maxAcceleration",
                        "maxDeceleration",
                        "accelerationCount",
                        "decelerationCount",
                        "highIntensityDistance",
                        "discardedAccelerationSamples"),
                fieldNames);
    }
}
