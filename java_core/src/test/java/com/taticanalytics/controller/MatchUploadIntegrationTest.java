package com.taticanalytics.controller;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.client.TestRestTemplate;
import org.springframework.boot.test.web.server.LocalServerPort;
import org.springframework.core.io.ByteArrayResource;
import org.springframework.core.io.ClassPathResource;
import org.springframework.http.HttpEntity;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.test.annotation.DirtiesContext;
import org.springframework.util.LinkedMultiValueMap;
import org.springframework.util.MultiValueMap;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.concurrent.Callable;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import java.util.zip.GZIPOutputStream;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT, properties = {
        "server.address=127.0.0.1",
        "spring.servlet.multipart.max-file-size=64KB",
        "spring.servlet.multipart.max-request-size=96KB"
})
@DirtiesContext
class MatchUploadIntegrationTest {
    private static final String BASE = "/api/v1/analytics";
    private static final List<String> ROUTES = List.of(
            "/players", "/player/81/stats", "/possession/players", "/possession/teams", "/player/81/heatmap",
            "/ball-in-play");

    @Autowired
    private TestRestTemplate http;

    @LocalServerPort
    private int port;

    @Test
    void selectsUploadedMatchOnEveryRouteAndKeepsSampleAsDefault() throws IOException {
        List<JsonNode> sample = ROUTES.stream().map(this::getOk).toList();
        assertTrue(sample.get(0).size() > 2);
        String matchId = uploadMatch(fixture());
        String selection = "?matchId=" + matchId;

        JsonNode entities = getOk("/players" + selection);
        assertEquals(2, entities.size());
        assertEquals(0, entities.get(0).path("id").asInt());
        assertEquals(81, entities.get(1).path("id").asInt());
        assertEquals(2, entities.get(1).path("frame_count").asInt());
        assertEquals(1.5, getOk("/player/81/stats" + selection).path("totalDistance").asDouble());
        assertEquals(0.5, getOk("/possession/players" + selection + "&radius=1").path("81").asDouble());
        assertEquals(0.5, getOk("/possession/teams" + selection).path("2").asDouble());
        JsonNode heatmap = getOk("/player/81/heatmap" + selection + "&rows=1&cols=1");
        assertEquals(0.5, heatmap.path("grid").path(0).path(0).asDouble());
        assertEquals(0.5, getOk("/ball-in-play" + selection).path("ballInPlaySeconds").asDouble());
        assertEquals(0.967, getOk("/ball-in-play").path("ballInPlaySeconds").asDouble(), 1e-9);
        assertEquals(sample, ROUTES.stream().map(this::getOk).toList());
    }

    @Test
    void reportsUnavailableSpeedForTwoConsecutiveSampleFrames() throws IOException {
        JsonNode frames = new ObjectMapper()
                .readTree(new ClassPathResource("tracking_sample.json").getContentAsString(StandardCharsets.UTF_8))
                .path("frames");
        String clip = "{\"frames\":[" + frames.get(0) + "," + frames.get(1) + "]}";
        JsonNode stats = getOk("/player/1/stats?matchId=" + uploadMatch(clip));

        assertTrue(stats.path("totalDistance").asDouble() > 0);
        assertTrue(stats.path("maxSpeed").isNull());
        assertTrue(stats.path("maxSpeedKmh").isNull());
    }

    @Test
    void reportsMalformedUploadsAndUnknownMatchIds() throws IOException {
        assertError(upload("{"), HttpStatus.BAD_REQUEST, "JSON");
        assertError(upload("{\"frames\":[{\"frame_id\":1}]}"), HttpStatus.BAD_REQUEST, "JSON");
        assertError(upload("{\"frames\":[],\"frames\":[]}"), HttpStatus.BAD_REQUEST, "JSON");
        assertError(upload(fixture() + " {}"), HttpStatus.BAD_REQUEST, "JSON");
        assertError(upload(""), HttpStatus.BAD_REQUEST, "JSON");
        assertError(uploadBytes(new byte[] {'{', (byte) 0xFF, (byte) 0xFE, '}'}), HttpStatus.BAD_REQUEST, "JSON");

        MultiValueMap<String, Object> parts = new LinkedMultiValueMap<>();
        parts.add("other", "value");
        assertError(postMultipart(parts), HttpStatus.BAD_REQUEST, "file");

        HttpHeaders headers = new HttpHeaders();
        headers.setContentType(MediaType.APPLICATION_JSON);
        assertError(http.postForEntity(BASE + "/matches", new HttpEntity<>("{}", headers), JsonNode.class),
                HttpStatus.UNSUPPORTED_MEDIA_TYPE, "multipart/form-data");

        for (String route : ROUTES) {
            assertError(get(route + "?matchId=desconhecido"), HttpStatus.NOT_FOUND, "Partida");
        }
        assertError(get("/players?matchId="), HttpStatus.NOT_FOUND, "Partida");
    }

    @Test
    void returnsJsonForBothMultipartLimits() throws IOException {
        String json = "{\"frames\": [{\"frame_id\": 1, \"timestamp\": 0.033}]}";
        String atFileLimit = json + " ".repeat(64 * 1024 - json.length());
        assertEquals(0, getOk("/players?matchId=" + uploadMatch(atFileLimit)).size());
        assertError(upload(atFileLimit + " "), HttpStatus.PAYLOAD_TOO_LARGE, "limite");

        MultiValueMap<String, Object> parts = new LinkedMultiValueMap<>();
        parts.add("file", file("x".repeat(50 * 1024)));
        parts.add("attachment", file("x".repeat(50 * 1024)));
        assertError(postMultipart(parts), HttpStatus.PAYLOAD_TOO_LARGE, "limite");
    }

    @Test
    void rejectsCompressedJsonParts() throws IOException {
        ByteArrayOutputStream bytes = new ByteArrayOutputStream();
        try (GZIPOutputStream gzip = new GZIPOutputStream(bytes)) {
            gzip.write(fixture().getBytes(StandardCharsets.UTF_8));
        }
        assertError(uploadBytes(bytes.toByteArray()), HttpStatus.BAD_REQUEST, "JSON");
    }

    @Test
    void appliesCorsPolicyToOversizedAndUnsupportedUploads() throws Exception {
        String allowed = "http://localhost:3000";
        String blocked = "https://example.test";
        URI matchesUri = URI.create("http://127.0.0.1:" + port + BASE + "/matches");
        HttpClient client = HttpClient.newHttpClient();

        String boundary = "----tatic-cors-boundary";
        String multipartBody = "--" + boundary + "\r\n"
                + "Content-Disposition: form-data; name=\"file\"; filename=\"tracking.json\"\r\n"
                + "Content-Type: application/json\r\n\r\n"
                + "x".repeat(65 * 1024) + "\r\n--" + boundary + "--\r\n";

        HttpResponse<String> allowedTooLarge = client.send(HttpRequest.newBuilder(matchesUri)
                .header(HttpHeaders.ORIGIN, allowed)
                .header(HttpHeaders.CONTENT_TYPE, "multipart/form-data; boundary=" + boundary)
                .POST(HttpRequest.BodyPublishers.ofString(multipartBody))
                .build(), HttpResponse.BodyHandlers.ofString());
        assertEquals(413, allowedTooLarge.statusCode(), allowedTooLarge::body);
        assertEquals(allowed, allowedTooLarge.headers().firstValue(HttpHeaders.ACCESS_CONTROL_ALLOW_ORIGIN).orElse(null));
        assertTrue(allowedTooLarge.body().contains("limite"), allowedTooLarge::body);

        HttpResponse<String> blockedTooLarge = client.send(HttpRequest.newBuilder(matchesUri)
                .header(HttpHeaders.ORIGIN, blocked)
                .header(HttpHeaders.CONTENT_TYPE, "multipart/form-data; boundary=" + boundary)
                .POST(HttpRequest.BodyPublishers.ofString(multipartBody))
                .build(), HttpResponse.BodyHandlers.ofString());
        assertEquals(403, blockedTooLarge.statusCode(), blockedTooLarge::body);
        assertTrue(blockedTooLarge.headers().firstValue(HttpHeaders.ACCESS_CONTROL_ALLOW_ORIGIN).isEmpty());

        HttpResponse<String> allowedUnsupported = client.send(HttpRequest.newBuilder(matchesUri)
                .header(HttpHeaders.ORIGIN, allowed)
                .header(HttpHeaders.CONTENT_TYPE, MediaType.APPLICATION_JSON_VALUE)
                .POST(HttpRequest.BodyPublishers.ofString("{}"))
                .build(), HttpResponse.BodyHandlers.ofString());
        assertEquals(415, allowedUnsupported.statusCode(), allowedUnsupported::body);
        assertEquals(allowed, allowedUnsupported.headers().firstValue(HttpHeaders.ACCESS_CONTROL_ALLOW_ORIGIN).orElse(null));
        assertTrue(allowedUnsupported.body().contains("multipart/form-data"), allowedUnsupported::body);
    }

    @Test
    void evictsTheOldestUploadOnlyAfterASuccessfulImport() throws IOException {
        String fixture = fixture();
        List<String> matchIds = new ArrayList<>();
        for (int index = 0; index < 4; index++) {
            matchIds.add(uploadMatch(fixture));
        }
        assertError(upload(fixture().replaceFirst("}\\s*$", ", \"unexpected\": true}")),
                HttpStatus.BAD_REQUEST, "JSON");
        for (String matchId : matchIds) {
            assertEquals(81, getOk("/players?matchId=" + matchId).get(1).path("id").asInt());
        }
        String newest = uploadMatch(fixture);
        assertError(get("/players?matchId=" + matchIds.get(0)), HttpStatus.NOT_FOUND, "Partida");
        for (String matchId : matchIds.subList(1, matchIds.size())) {
            assertEquals(81, getOk("/players?matchId=" + matchId).get(1).path("id").asInt());
        }
        assertEquals(81, getOk("/players?matchId=" + newest).get(1).path("id").asInt());
        assertTrue(getOk("/players").size() > 2);
    }

    @Test
    void concurrentUploadsKeepDistinctIdsAndExactlyFourCompleteMatches() throws Exception {
        String fixture = fixture();
        List<Callable<String>> uploads = new ArrayList<>();
        for (int playerId = 81; playerId < 89; playerId++) {
            int expectedPlayerId = playerId;
            uploads.add(() -> {
                String matchId = uploadMatch(fixture.replace("\"id\": 81", "\"id\": " + expectedPlayerId));
                checkConcurrentLookup(matchId, expectedPlayerId);
                return matchId;
            });
        }
        ExecutorService clients = Executors.newFixedThreadPool(8);
        try {
            List<Future<String>> results = clients.invokeAll(uploads, 30, TimeUnit.SECONDS);
            HashSet<String> ids = new HashSet<>();
            int retained = 0;
            for (int index = 0; index < results.size(); index++) {
                String matchId = results.get(index).get();
                assertTrue(ids.add(matchId));
                if (checkConcurrentLookup(matchId, 81 + index)) {
                    retained++;
                }
            }
            assertEquals(4, retained);
        } finally {
            clients.shutdownNow();
        }
    }

    private boolean checkConcurrentLookup(String matchId, int playerId) {
        ResponseEntity<JsonNode> response = get("/players?matchId=" + matchId);
        if (response.getStatusCode().equals(HttpStatus.OK)) {
            JsonNode entities = response.getBody();
            assertNotNull(entities);
            assertEquals(playerId, entities.path(1).path("id").asInt());
            assertEquals(2, entities.path(1).path("frame_count").asInt());
            return true;
        }
        assertError(response, HttpStatus.NOT_FOUND, "Partida");
        return false;
    }

    private static String fixture() throws IOException {
        return new ClassPathResource("tracking_upload.json").getContentAsString(StandardCharsets.UTF_8);
    }

    private String uploadMatch(String json) {
        ResponseEntity<JsonNode> response = upload(json);
        assertEquals(HttpStatus.CREATED, response.getStatusCode(), () -> String.valueOf(response.getBody()));
        JsonNode body = response.getBody();
        assertNotNull(body);
        String id = body.path("matchId").asText();
        assertFalse(id.isBlank());
        return id;
    }

    private ResponseEntity<JsonNode> upload(String json) {
        return uploadBytes(json.getBytes(StandardCharsets.UTF_8));
    }

    private ResponseEntity<JsonNode> uploadBytes(byte[] bytes) {
        MultiValueMap<String, Object> parts = new LinkedMultiValueMap<>();
        parts.add("file", file(bytes));
        return postMultipart(parts);
    }

    private static ByteArrayResource file(String json) {
        return file(json.getBytes(StandardCharsets.UTF_8));
    }

    private static ByteArrayResource file(byte[] bytes) {
        return new ByteArrayResource(bytes) {
            @Override
            public String getFilename() {
                return "tracking.json";
            }
        };
    }

    private ResponseEntity<JsonNode> postMultipart(MultiValueMap<String, Object> parts) {
        HttpHeaders headers = new HttpHeaders();
        headers.setContentType(MediaType.MULTIPART_FORM_DATA);
        return http.postForEntity(BASE + "/matches", new HttpEntity<>(parts, headers), JsonNode.class);
    }

    private ResponseEntity<JsonNode> get(String path) {
        return http.getForEntity(BASE + path, JsonNode.class);
    }

    private JsonNode getOk(String path) {
        ResponseEntity<JsonNode> response = get(path);
        assertEquals(HttpStatus.OK, response.getStatusCode());
        return response.getBody();
    }

    private static void assertError(ResponseEntity<JsonNode> response, HttpStatus status, String message) {
        assertEquals(status, response.getStatusCode(), () -> String.valueOf(response.getBody()));
        JsonNode body = response.getBody();
        assertNotNull(body);
        assertEquals(status.value(), body.path("status").asInt());
        assertTrue(body.path("message").asText().contains(message), body::toString);
    }
}
