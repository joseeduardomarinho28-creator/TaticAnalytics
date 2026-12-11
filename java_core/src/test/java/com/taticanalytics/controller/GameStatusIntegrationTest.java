package com.taticanalytics.controller;

import com.fasterxml.jackson.databind.JsonNode;
import com.taticanalytics.Application;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;
import org.springframework.boot.builder.SpringApplicationBuilder;
import org.springframework.boot.test.web.client.TestRestTemplate;
import org.springframework.boot.web.servlet.context.ServletWebServerApplicationContext;
import org.springframework.core.io.ByteArrayResource;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.util.LinkedMultiValueMap;

import java.nio.charset.StandardCharsets;
import java.util.stream.Collectors;
import java.util.stream.IntStream;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

class GameStatusIntegrationTest {
    @ParameterizedTest
    @CsvSource({"false, 4.0, 4.125", "true, 0.5, 0.5"})
    void appliesConfiguredInferenceToUploadedMatchMetrics(boolean enabled, double seconds, double distance) {
        String[] configuration = enabled ? new String[]{"--taticanalytics.game-status.inference-enabled=true"}
                : new String[0];
        try (var context = (ServletWebServerApplicationContext) new SpringApplicationBuilder(Application.class)
                .properties("server.address=127.0.0.1", "server.port=0").run(configuration)) {
            String api = "http://127.0.0.1:" + context.getWebServer().getPort() + "/api/v1/analytics";
            TestRestTemplate http = new TestRestTemplate();
            var multipart = new LinkedMultiValueMap<String, Object>();
            multipart.add("file", new ByteArrayResource(trackingJson().getBytes(StandardCharsets.UTF_8)) {
                @Override
                public String getFilename() {
                    return "tracking.json";
                }
            });
            ResponseEntity<JsonNode> upload = http.postForEntity(api + "/matches", multipart, JsonNode.class);
            assertEquals(HttpStatus.CREATED, upload.getStatusCode(), upload::toString);
            String selection = "?matchId=" + upload.getBody().path("matchId").asText();

            assertEquals(seconds, getOk(http, api + "/ball-in-play" + selection).path("ballInPlaySeconds").asDouble());
            JsonNode stats = getOk(http, api + "/player/81/stats" + selection);
            assertEquals(distance, stats.path("totalDistance").asDouble());
            if (enabled) {
                assertTrue(stats.path("maxSpeed").isNull());
                assertTrue(stats.path("maxSpeedKmh").isNull());
            } else {
                assertEquals(1.25, stats.path("maxSpeed").asDouble());
                assertEquals(4.5, stats.path("maxSpeedKmh").asDouble());
            }
            assertEquals(seconds, getOk(http, api + "/player/81/heatmap" + selection + "&rows=1&cols=1")
                    .path("grid").path(0).path(0).asDouble());
            // With inference enabled, each remaining in-play window is 0.25 s (< 0.3 s default), so default
            // possession confirms only when inference is disabled; confirmationSeconds=0 reproduces immediate totals.
            double expectedDefaultPossession = enabled ? 0.0 : seconds;
            assertEquals(expectedDefaultPossession,
                    getOk(http, api + "/possession/players" + selection + "&radius=9").path("81").asDouble());
            assertEquals(expectedDefaultPossession,
                    getOk(http, api + "/possession/teams" + selection + "&radius=9").path("1").asDouble());
            assertEquals(seconds, getOk(http, api + "/possession/players" + selection + "&radius=9&confirmationSeconds=0")
                    .path("81").asDouble());
            assertEquals(seconds, getOk(http, api + "/possession/teams" + selection + "&radius=9&confirmationSeconds=0")
                    .path("1").asDouble());
        }
    }

    private static JsonNode getOk(TestRestTemplate http, String url) {
        ResponseEntity<JsonNode> response = http.getForEntity(url, JsonNode.class);
        assertEquals(HttpStatus.OK, response.getStatusCode(), response::toString);
        return response.getBody();
    }

    private static String trackingJson() {
        return IntStream.rangeClosed(1, 17).mapToObj(id -> {
            double ballX = id >= 3 && id <= 15 ? 0.25 : 1.0;
            double playerX = 4.0 + id * 0.25 + (id >= 8 ? 0.125 : 0.0);
            return """
                    {"frame_id":%s,"timestamp":%s,"entities":[
                        {"id":0,"type":"ball","x":%s,"y":34},
                        {"id":81,"type":"player","x":%s,"y":34,"team_id":1},
                        {"id":82,"type":"player","x":10,"y":34,"team_id":2}
                    ]}
                    """.formatted(id, id * 0.25, ballX, playerX);
        }).collect(Collectors.joining(",", "{\"frames\":[", "]}"));
    }
}
