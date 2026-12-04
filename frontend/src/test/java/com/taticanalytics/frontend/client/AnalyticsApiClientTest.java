package com.taticanalytics.frontend.client;

import static com.taticanalytics.frontend.client.ApiClientException.ErrorKind.DESERIALIZATION_ERROR;
import static com.taticanalytics.frontend.client.ApiClientException.ErrorKind.HTTP_ERROR;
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
import java.net.InetSocketAddress;
import java.net.URI;
import java.net.http.HttpTimeoutException;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.Arrays;
import java.util.List;
import java.util.Map;
import java.util.OptionalInt;
import java.util.concurrent.ConcurrentLinkedQueue;
import java.util.concurrent.CountDownLatch;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;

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

    private final ConcurrentLinkedQueue<ReceivedRequest> requests = new ConcurrentLinkedQueue<>();
    private HttpServer server;
    private URI baseUrl;
    private AnalyticsApiClient client;

    @BeforeEach
    void startServer() throws IOException {
        server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.start();
        baseUrl = URI.create("http://127.0.0.1:" + server.getAddress().getPort());
        client = new AnalyticsApiClient(new AnalyticsApiConfig(baseUrl, Duration.ofSeconds(3), Duration.ofSeconds(3)));
    }

    @AfterEach
    void stopServer() {
        if (server != null) {
            server.stop(0);
        }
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

    @Test
    void reportsRequestTimeoutWhileServerWithholdsResponseHeaders() {
        CountDownLatch requestFinished = new CountDownLatch(1);
        serve(exchange -> {
            try {
                // Keep the connection open without sending headers until the client returns.
                requestFinished.await();
            } catch (InterruptedException ex) {
                Thread.currentThread().interrupt();
            }
        });
        AnalyticsApiClient shortTimeoutClient = new AnalyticsApiClient(
                new AnalyticsApiConfig(baseUrl, Duration.ofSeconds(3), Duration.ofMillis(750)));

        try {
            ApiClientException error = assertThrows(ApiClientException.class, shortTimeoutClient::listEntities);

            assertEquals(TIMEOUT, error.getKind());
            assertInstanceOf(HttpTimeoutException.class, error.getCause());
            assertTrue(error.getStatusCode().isEmpty());
            assertEquals(baseUrl.resolve(API_PREFIX + "/players"), error.getRequestUri());
            assertRequest("/players");
        } finally {
            requestFinished.countDown();
        }
    }

    @ParameterizedTest
    @ValueSource(strings = {"null", "[null]"})
    void rejectsNullEntityListOrElement(String body) {
        respondWithJson(200, body);

        assertInvalidResponse(body, client::listEntities);
    }

    @ParameterizedTest
    @ValueSource(strings = {
            "{\"totalDistance\":12.5}",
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
            "{\"rows\":1,\"cols\":2,\"grid\":[[1]]}",
            "{\"rows\":1,\"cols\":2,\"grid\":[[1,null]]}"
    })
    void rejectsHeatmapWithWrongDimensionsOrNullCells(String body) {
        respondWithJson(200, body);

        assertInvalidResponse(body, () -> client.getPlayerHeatmap(7));
    }

    private void respondWithJson(int status, String body) {
        respond(status, "application/json", body);
    }

    private void respond(int status, String contentType, String body) {
        byte[] bytes = body.getBytes(StandardCharsets.UTF_8);
        serve(exchange -> {
            exchange.getResponseHeaders().set("Content-Type", contentType);
            exchange.sendResponseHeaders(status, bytes.length);
            exchange.getResponseBody().write(bytes);
        });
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
    }

    private static void assertInvalidResponse(String body, Runnable request) {
        ApiClientException error = assertThrows(ApiClientException.class, request::run);
        assertEquals(DESERIALIZATION_ERROR, error.getKind());
        assertEquals(body, error.getResponseBody().orElseThrow());
    }

    private record ReceivedRequest(String method, URI uri, String accept) {
    }
}
