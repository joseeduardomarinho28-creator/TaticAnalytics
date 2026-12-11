package com.taticanalytics.frontend.client;

import static com.taticanalytics.frontend.text.UiText.text;
import static com.taticanalytics.frontend.client.ApiClientException.ErrorKind.CONNECTION_ERROR;
import static com.taticanalytics.frontend.client.ApiClientException.ErrorKind.DESERIALIZATION_ERROR;
import static com.taticanalytics.frontend.client.ApiClientException.ErrorKind.HTTP_ERROR;
import static com.taticanalytics.frontend.client.ApiClientException.ErrorKind.INTERRUPTED;
import static com.taticanalytics.frontend.client.ApiClientException.ErrorKind.TIMEOUT;
import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertInstanceOf;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.IOException;
import java.net.ConnectException;
import java.net.InetSocketAddress;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpTimeoutException;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.Arrays;
import java.util.List;
import java.util.Map;
import java.util.OptionalInt;
import java.util.concurrent.ConcurrentLinkedQueue;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.FutureTask;
import java.util.concurrent.ThreadFactory;
import java.util.concurrent.TimeUnit;

import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;

import com.fasterxml.jackson.core.JsonParser;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpHandler;
import com.sun.net.httpserver.HttpServer;
import com.taticanalytics.frontend.model.HeatmapGrid;
import com.taticanalytics.frontend.model.PlayerStats;
import com.taticanalytics.frontend.model.TrackedEntitySummary;

@Timeout(10)
class AnalyticsApiClientTest {
    private static final String API_PREFIX = "/api/v1/analytics";
    private static final String HEATMAP_JSON = """
            {"rows":2,"cols":3,"grid":[[0,0.5,1],[0.25,0,0.75]]}
            """;
    private static final long WAIT_SECONDS = 5;

    private static ExecutorService httpClientExecutor;
    private static HttpClient sharedHttpClient;

    private final ConcurrentLinkedQueue<ReceivedRequest> requests = new ConcurrentLinkedQueue<>();
    private ExecutorService serverExecutor;
    private HttpServer server;
    private URI baseUrl;
    private AnalyticsApiClient client;

    @BeforeAll
    static void createSharedHttpClient() {
        httpClientExecutor = Executors.newCachedThreadPool(daemonThreads("test-http-client"));
        sharedHttpClient = HttpClient.newBuilder()
                .connectTimeout(Duration.ofSeconds(5))
                .executor(httpClientExecutor)
                .build();
    }

    @AfterAll
    static void shutDownSharedHttpClient() throws InterruptedException {
        shutDown(httpClientExecutor);
    }

    @BeforeEach
    void startServer() throws IOException {
        server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        serverExecutor = Executors.newCachedThreadPool(daemonThreads("test-http-server"));
        server.setExecutor(serverExecutor);
        server.start();
        baseUrl = URI.create("http://127.0.0.1:" + server.getAddress().getPort());
        client = clientWithTimeouts(Duration.ofSeconds(5), Duration.ofSeconds(5));
    }

    @AfterEach
    void stopServer() throws InterruptedException {
        if (server != null) {
            server.stop(0);
        }
        if (serverExecutor != null) {
            shutDown(serverExecutor);
        }
    }

    @Test
    void worksWithTheDefaultHttpClient() {
        respondWithJson(200, "[]");
        AnalyticsApiClient defaultClient = new AnalyticsApiClient(
                new AnalyticsApiConfig(baseUrl, Duration.ofSeconds(5), Duration.ofSeconds(5)));

        assertEquals(List.of(), defaultClient.listEntities());
        assertRequest("/players");
    }

    @Test
    void queriesAnUploadedMatchWithoutChangingTheSampleClient() {
        String matchId = "9a88bd82-86a1-472a-854a-931cbd92c2d7";
        String query = "matchId=" + matchId;
        AnalyticsApiClient uploaded = client.forMatch(matchId);

        serve(exchange -> send(exchange, 200, "application/json", switch (exchange.getRequestURI().getPath()) {
            case API_PREFIX + "/players" -> "[]";
            case API_PREFIX + "/player/7/stats" -> """
                    {"totalDistance":124.5,"maxSpeed":7.4}
                    """;
            case API_PREFIX + "/player/7/heatmap" -> HEATMAP_JSON;
            default -> "{\"1\":2}";
        }));
        uploaded.listEntities();
        assertRequest("/players", query);
        client.listEntities();
        assertRequest("/players");
        uploaded.forMatch(null).listEntities();
        assertRequest("/players");

        uploaded.getPlayerStats(7);
        assertRequest("/player/7/stats", query);

        uploaded.getPlayerHeatmap(7, 2, 3, null, null);
        assertRequest("/player/7/heatmap", "rows=2", "cols=3", query);

        uploaded.getPossessionPerPlayer();
        assertRequest("/possession/players", query);
        uploaded.getPossessionPerTeam(3.25);
        assertRequest("/possession/teams", "radius=3.25", query);
    }

    @Test
    void reportsMissingUploadedMatchWithoutFallingBackToSample() {
        respondWithJson(404, "{}");
        AnalyticsApiClient uploaded = client.forMatch("9a88bd82-86a1-472a-854a-931cbd92c2d7");

        ApiClientException failure = assertThrows(ApiClientException.class, uploaded::listEntities);

        assertEquals(OptionalInt.of(404), failure.getStatusCode());
        assertEquals(text("match.unavailable"), ApiErrorTranslator.userMessage(failure));
        assertRequest("/players", "matchId=9a88bd82-86a1-472a-854a-931cbd92c2d7");
        assertTrue(requests.isEmpty());
    }

    @Test
    void listsTrackedEntitiesWithNullableTeamAndIgnoresUnknownFields() {
        respondWithJson(200, """
                [
                  {"id":7,"type":"player","team_id":1,"frame_count":240,"label":"Jogador"},
                  {"id":99,"type":"ball","team_id":null,"frame_count":180}
                ]
                """);

        List<TrackedEntitySummary> entities = client.listEntities();

        assertEquals(List.of(
                new TrackedEntitySummary(7, "player", 1, 240),
                new TrackedEntitySummary(99, "ball", null, 180)), entities);
        assertThrows(UnsupportedOperationException.class, () -> entities.remove(0));
        assertRequest("/players");
    }

    @Test
    void readsPlayerStatsIncludingSpeedReportedByBackend() {
        respondWithJson(200, """
                {"totalDistance":124.5,"maxSpeed":7.4,"maxSpeedKmh":26.6}
                """);

        assertEquals(new PlayerStats(124.5, 7.4, 26.6), client.getPlayerStats(7));
        assertRequest("/player/7/stats");
    }

    @Test
    void calculatesSpeedInKmhWhenBackendOmitsIt() {
        respondWithJson(200, """
                {"totalDistance":124.5,"maxSpeed":7.5}
                """);

        assertEquals(new PlayerStats(124.5, 7.5, 27.0), client.getPlayerStats(7));
        assertRequest("/player/7/stats");
    }

    @Test
    void readsPossessionPerPlayerWithAndWithoutRadius() {
        respondWithJson(200, """
                {"7":12.5,"21":8}
                """);

        Map<Integer, Double> expected = Map.of(7, 12.5, 21, 8.0);
        Map<Integer, Double> possession = client.getPossessionPerPlayer();
        assertEquals(expected, possession);
        assertThrows(UnsupportedOperationException.class, () -> possession.put(7, 0.0));
        assertRequest("/possession/players");

        assertEquals(expected, client.getPossessionPerPlayer(2.5));
        assertRequest("/possession/players", "radius=2.5");
    }

    @Test
    void readsPossessionPerTeamWithAndWithoutRadius() {
        respondWithJson(200, """
                {"1":20.5,"2":16}
                """);

        Map<Integer, Double> expected = Map.of(1, 20.5, 2, 16.0);
        assertEquals(expected, client.getPossessionPerTeam());
        assertRequest("/possession/teams");

        assertEquals(expected, client.getPossessionPerTeam(3.25));
        assertRequest("/possession/teams", "radius=3.25");
    }

    @Test
    void readsHeatmapWithoutOptionalParameters() {
        respondWithJson(200, HEATMAP_JSON);

        HeatmapGrid heatmap = client.getPlayerHeatmap(7);

        assertEquals(2, heatmap.getRows());
        assertEquals(3, heatmap.getCols());
        double[][] grid = heatmap.getGrid();
        assertArrayEquals(new double[]{0, 0.5, 1}, grid[0]);
        assertArrayEquals(new double[]{0.25, 0, 0.75}, grid[1]);
        grid[0][0] = 99;
        assertEquals(0.0, heatmap.getGrid()[0][0]);
        assertRequest("/player/7/heatmap");
    }

    @Test
    void sendsAllSuppliedHeatmapParameters() {
        respondWithJson(200, HEATMAP_JSON);

        client.getPlayerHeatmap(7, 2, 3, 105.5, 68.25);

        assertRequest("/player/7/heatmap", "rows=2", "cols=3", "fieldWidth=105.5", "fieldHeight=68.25");
    }

    @Test
    void omitsIndividualHeatmapParametersThatAreNull() {
        respondWithJson(200, HEATMAP_JSON);

        client.getPlayerHeatmap(7, null, 3, null, 68.25);

        assertRequest("/player/7/heatmap", "cols=3", "fieldHeight=68.25");

        client.getPlayerHeatmap(7, 2, null, 105.5, null);

        assertRequest("/player/7/heatmap", "rows=2", "fieldWidth=105.5");
    }

    @Test
    void exposesBackendMessageAndBodyForBadRequest() {
        String message = "Parameter 'radius' must be a finite number strictly between 0 and 50 meters";
        String body = """
                {"timestamp":"2026-01-01T00:00:00","status":400,"error":"Bad Request","message":"%s"}
                """.formatted(message);
        respondWithJson(400, body);

        ApiClientException error = assertThrows(ApiClientException.class, () -> client.getPossessionPerPlayer(0.0));

        assertEquals(HTTP_ERROR, error.getKind());
        assertEquals(OptionalInt.of(400), error.getStatusCode());
        assertTrue(error.isClientError());
        assertFalse(error.isServerError());
        assertEquals(new ApiErrorResponse("2026-01-01T00:00:00", 400, "Bad Request", message),
                error.getApiError().orElseThrow());
        assertTrue(error.getMessage().contains(message));
        assertEquals(body, error.getResponseBody().orElseThrow());
        assertEquals(baseUrl.resolve(API_PREFIX + "/possession/players?radius=0.0"), error.getRequestUri());
        assertRequest("/possession/players", "radius=0.0");
    }

    @Test
    void preservesServerErrorWithPlainTextBody() {
        String body = "Falha ao carregar os dados da sessão";
        respond(500, "text/plain; charset=UTF-8", body);

        ApiClientException error = assertThrows(ApiClientException.class, client::listEntities);

        assertEquals(HTTP_ERROR, error.getKind());
        assertEquals(OptionalInt.of(500), error.getStatusCode());
        assertTrue(error.isServerError());
        assertFalse(error.isClientError());
        assertTrue(error.getApiError().isEmpty());
        assertEquals(body, error.getResponseBody().orElseThrow());
        assertRequest("/players");
    }

    @ParameterizedTest
    @ValueSource(strings = {"", "{}"})
    void leavesApiErrorEmptyWhenErrorBodyHasNoDetails(String body) {
        respondWithJson(500, body);

        ApiClientException error = assertThrows(ApiClientException.class, client::listEntities);

        assertEquals(HTTP_ERROR, error.getKind());
        assertEquals(OptionalInt.of(500), error.getStatusCode());
        assertTrue(error.getApiError().isEmpty());
        assertEquals(body, error.getResponseBody().orElseThrow());
        assertRequest("/players");
    }

    @Test
    @Timeout(8)
    void appliesRequestTimeoutWhileServerWithholdsResponseHeaders() throws InterruptedException {
        CountDownLatch requestReceived = new CountDownLatch(1);
        CountDownLatch releaseResponse = new CountDownLatch(1);
        serve(exchange -> {
            if (exchange.getRequestURI().getPath().endsWith("/players")) {
                requestReceived.countDown();
                // No headers are sent until the client has given up.
                awaitRelease(releaseResponse);
            } else {
                send(exchange, 200, "application/json", HEATMAP_JSON);
            }
        });
        // Warm up the shared HttpClient so its startup cost stays outside the measured window.
        client.getPlayerHeatmap(7);
        assertRequest("/player/7/heatmap");
        // The connect timeout is deliberately far from the request timeout, so swapping them is detected.
        AnalyticsApiClient shortTimeoutClient = clientWithTimeouts(Duration.ofSeconds(20), Duration.ofSeconds(1));

        try {
            long startedAt = System.nanoTime();
            ApiClientException error = assertThrows(ApiClientException.class, shortTimeoutClient::listEntities);
            Duration elapsed = Duration.ofNanos(System.nanoTime() - startedAt);

            assertEquals(TIMEOUT, error.getKind());
            assertInstanceOf(HttpTimeoutException.class, error.getCause());
            assertEquals(text("api.timeout.response"),
                    ApiErrorTranslator.userMessage(error));
            assertTrue(error.getStatusCode().isEmpty());
            assertEquals(baseUrl.resolve(API_PREFIX + "/players"), error.getRequestUri());
            // The window around the configured 1 s leaves 2 s of slack for a busy CI runner.
            assertTrue(elapsed.compareTo(Duration.ofMillis(900)) >= 0
                            && elapsed.compareTo(Duration.ofSeconds(3)) < 0,
                    () -> "Expected the 1 s request timeout, but the call took " + elapsed.toMillis() + " ms");
            assertTrue(requestReceived.await(WAIT_SECONDS, TimeUnit.SECONDS), "The request never arrived");
            assertRequest("/players");
        } finally {
            releaseResponse.countDown();
        }
    }

    @Test
    @Timeout(20)
    void reportsConnectionErrorWhenNothingListensOnThePort() {
        server.stop(0);
        // Generous limits keep a slow connection refusal from being reported as a timeout.
        AnalyticsApiClient patientClient = clientWithTimeouts(Duration.ofSeconds(10), Duration.ofSeconds(10));

        ApiClientException error = assertThrows(ApiClientException.class, patientClient::listEntities);

        assertEquals(CONNECTION_ERROR, error.getKind());
        assertInstanceOf(ConnectException.class, error.getCause());
        assertTrue(error.getStatusCode().isEmpty());
        assertEquals(baseUrl.resolve(API_PREFIX + "/players"), error.getRequestUri());
    }

    @Test
    void reportsInterruptionAndRestoresTheThreadInterruptFlag() throws Exception {
        CountDownLatch requestReceived = new CountDownLatch(1);
        CountDownLatch releaseResponse = new CountDownLatch(1);
        serve(exchange -> {
            requestReceived.countDown();
            awaitRelease(releaseResponse);
        });
        AnalyticsApiClient patientClient = clientWithTimeouts(Duration.ofSeconds(20), Duration.ofSeconds(20));
        FutureTask<InterruptedCall> call = new FutureTask<>(() -> {
            ApiClientException error = assertThrows(ApiClientException.class, patientClient::listEntities);
            return new InterruptedCall(error, Thread.currentThread().isInterrupted());
        });
        Thread caller = daemonThreads("test-interrupted-caller").newThread(call);

        try {
            caller.start();
            assertTrue(requestReceived.await(WAIT_SECONDS, TimeUnit.SECONDS), "The request never arrived");
            caller.interrupt();
            InterruptedCall result = call.get(WAIT_SECONDS, TimeUnit.SECONDS);

            assertEquals(INTERRUPTED, result.error().getKind());
            assertInstanceOf(InterruptedException.class, result.error().getCause());
            assertTrue(result.interruptFlag(), "The interrupt flag was not restored");
            assertRequest("/players");
        } finally {
            releaseResponse.countDown();
            caller.interrupt();
            caller.join(TimeUnit.SECONDS.toMillis(WAIT_SECONDS));
        }
    }

    @ParameterizedTest
    @ValueSource(strings = {"", "   ", "[", "null", "[null]"})
    void rejectsBlankMalformedOrNullEntityList(String body) {
        respondWithJson(200, body);

        assertInvalidResponse(body, client::listEntities);
    }

    @ParameterizedTest
    @ValueSource(strings = {
            "[{\"id\":7.5,\"type\":\"player\",\"team_id\":1,\"frame_count\":240}]",
            "[{\"id\":7,\"type\":123,\"team_id\":1,\"frame_count\":240}]",
            "[{\"id\":7,\"type\":1.5,\"team_id\":1,\"frame_count\":240}]",
            "[{\"id\":7,\"type\":true,\"team_id\":1,\"frame_count\":240}]"
    })
    void rejectsEntityFieldsWithCoercedJsonTypes(String body) {
        respondWithJson(200, body);

        assertInvalidResponse(body, client::listEntities);
    }

    @Test
    void acceptsUnavailableSpeedWithMeasuredDistance() throws Exception {
        respondWithJson(200, """
                {"totalDistance":12.5,"maxSpeed":null,"maxSpeedKmh":null}
                """);

        assertEquals(new PlayerStats(12.5, null, null), client.getPlayerStats(7));
    }

    @ParameterizedTest
    @ValueSource(strings = {
            "{\"totalDistance\":12.5}",
            "{\"totalDistance\":12.5,\"maxSpeed\":null,\"maxSpeedKmh\":7}",
            "{\"totalDistance\":\"12.5\",\"maxSpeed\":7}",
            "{\"totalDistance\":12.5,\"maxSpeed\":7} {}"
    })
    void rejectsInvalidPlayerStats(String body) {
        respondWithJson(200, body);

        assertInvalidResponse(body, () -> client.getPlayerStats(7));
    }

    @ParameterizedTest
    @ValueSource(strings = {"{\"player\":1}", "{\"7\":null}", "{\"7\":1e309}"})
    void rejectsInvalidPossessionKeysAndValues(String body) {
        respondWithJson(200, body);

        assertInvalidResponse(body, client::getPossessionPerPlayer);
    }

    @ParameterizedTest
    @ValueSource(strings = {
            "{\"1\":10,\"1\":20}",
            "{\"1\":10,\"01\":20}",
            "{\"01\":20}",
            "{\"+1\":10}",
            "{\"-0\":10}",
            "{\" 1\":10}"
    })
    void rejectsDuplicateAndNonCanonicalPossessionKeysForPlayersAndTeams(String body) {
        respondWithJson(200, body);
        AnalyticsApiClient uploaded = client.forMatch("9a88bd82-86a1-472a-854a-931cbd92c2d7");

        assertInvalidResponse(body, client::getPossessionPerPlayer);
        assertInvalidResponse(body, client::getPossessionPerTeam);
        assertInvalidResponse(body, uploaded::getPossessionPerPlayer);
        assertInvalidResponse(body, uploaded::getPossessionPerTeam);
    }

    @Test
    void enforcesCanonicalPossessionKeysWithoutMutatingInjectedObjectMapper() {
        String duplicateJson = "{\"1\":10,\"01\":20}";
        respondWithJson(200, duplicateJson);
        ObjectMapper customMapper = AnalyticsApiClient.createDefaultObjectMapper();
        AnalyticsApiClient customClient = new AnalyticsApiClient(
                new AnalyticsApiConfig(baseUrl, Duration.ofSeconds(5), Duration.ofSeconds(5)),
                sharedHttpClient,
                customMapper);

        assertInvalidResponse(duplicateJson, customClient::getPossessionPerTeam);
        assertFalse(customMapper.isEnabled(JsonParser.Feature.STRICT_DUPLICATE_DETECTION));
    }

    @ParameterizedTest
    @ValueSource(strings = {
            "{\"rows\":1,\"cols\":2,\"grid\":[[1]]}",
            "{\"rows\":1,\"cols\":2,\"grid\":[[1,null]]}",
            "{\"rows\":1.5,\"cols\":1,\"grid\":[[1]]}"
    })
    void rejectsInvalidHeatmapDimensionsOrCells(String body) {
        respondWithJson(200, body);

        assertInvalidResponse(body, () -> client.getPlayerHeatmap(7));
    }

    private void respondWithJson(int status, String body) {
        respond(status, "application/json", body);
    }

    private void respond(int status, String contentType, String body) {
        serve(exchange -> send(exchange, status, contentType, body));
    }

    private static void send(HttpExchange exchange, int status, String contentType, String body) throws IOException {
        byte[] bytes = body.getBytes(StandardCharsets.UTF_8);
        exchange.getResponseHeaders().set("Content-Type", contentType);
        // HttpServer treats a length of 0 as chunked; -1 declares that there is no body.
        exchange.sendResponseHeaders(status, bytes.length == 0 ? -1 : bytes.length);
        if (bytes.length > 0) {
            exchange.getResponseBody().write(bytes);
        }
    }

    private AnalyticsApiClient clientWithTimeouts(Duration connectTimeout, Duration requestTimeout) {
        return new AnalyticsApiClient(
                new AnalyticsApiConfig(baseUrl, connectTimeout, requestTimeout), sharedHttpClient);
    }

    private static void awaitRelease(CountDownLatch release) {
        try {
            release.await(10, TimeUnit.SECONDS);
        } catch (InterruptedException ex) {
            Thread.currentThread().interrupt();
        }
    }

    private static ThreadFactory daemonThreads(String name) {
        return task -> {
            Thread thread = new Thread(task, name);
            thread.setDaemon(true);
            return thread;
        };
    }

    private static void shutDown(ExecutorService executor) throws InterruptedException {
        executor.shutdownNow();
        assertTrue(executor.awaitTermination(WAIT_SECONDS, TimeUnit.SECONDS), "Test executor did not terminate");
    }

    private void serve(HttpHandler handler) {
        server.createContext("/", exchange -> {
            try (exchange) {
                requests.add(new ReceivedRequest(exchange.getRequestMethod(), exchange.getRequestURI(),
                        exchange.getRequestHeaders().getFirst("Accept")));
                handler.handle(exchange);
            }
        });
    }

    private void assertRequest(String path, String... queryParameters) {
        ReceivedRequest request = requests.poll();
        assertNotNull(request, "No HTTP request reached the local server");
        assertEquals("GET", request.method());
        assertEquals("application/json", request.accept());
        assertEquals(API_PREFIX + path, request.uri().getRawPath());
        String query = request.uri().getRawQuery();
        if (queryParameters.length == 0) {
            assertNull(query);
        } else {
            assertNotNull(query);
            assertEquals(Arrays.stream(queryParameters).sorted().toList(),
                    Arrays.stream(query.split("&", -1)).sorted().toList());
        }
        assertTrue(requests.isEmpty(), () -> "Unexpected extra HTTP requests: " + requests);
    }

    private static void assertInvalidResponse(String body, Runnable request) {
        ApiClientException error = assertThrows(ApiClientException.class, request::run);
        assertEquals(DESERIALIZATION_ERROR, error.getKind());
        assertEquals(body, error.getResponseBody().orElseThrow());
    }

    private record ReceivedRequest(String method, URI uri, String accept) {
    }

    private record InterruptedCall(ApiClientException error, boolean interruptFlag) {
    }
}
