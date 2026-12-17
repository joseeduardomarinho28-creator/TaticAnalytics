package com.taticanalytics.controller;

import com.fasterxml.jackson.databind.JsonNode;
import com.taticanalytics.io.JsonFrameParser;
import com.taticanalytics.service.FileMatchLibrary;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.client.TestRestTemplate;
import org.springframework.core.io.ByteArrayResource;
import org.springframework.http.*;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.springframework.util.LinkedMultiValueMap;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.Callable;
import java.util.concurrent.Executors;

import static org.junit.jupiter.api.Assertions.*;

@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT, properties = {
        "server.address=127.0.0.1", "spring.servlet.multipart.max-file-size=64KB"
})
class MatchLibraryIntegrationTest {
    private static final String BASE = "/api/v1/analytics";
    private static final String LIBRARY = BASE + "/library";
    private static final String TRACKING = "{\"frames\":[]}";
    private static final String METADATA = "{\"homeTeam\":\" Home \",\"awayTeam\":\"Away\"}";

    @TempDir
    static Path directory;

    @DynamicPropertySource
    static void configure(DynamicPropertyRegistry registry) {
        registry.add("taticanalytics.library.directory", () -> directory.toString());
    }

    @Autowired
    TestRestTemplate http;

    @Autowired
    JsonFrameParser parser;

    @Test
    void persistsDeduplicatesEditsOpensAfterEvictionAndDeletes() throws Exception {
        assertEquals(HttpStatus.CREATED, upload(BASE + "/matches", TRACKING, null).getStatusCode());
        assertEquals(0, list().size());

        assertEquals(HttpStatus.BAD_REQUEST, upload(LIBRARY, TRACKING + " {}", METADATA).getStatusCode());
        assertEquals(HttpStatus.BAD_REQUEST, upload(LIBRARY, "{\"frames\":[{\"frame_id\":1}]}", METADATA).getStatusCode());
        assertEquals(HttpStatus.BAD_REQUEST, upload(LIBRARY, TRACKING, "{\"homeTeam\":\"A\"}").getStatusCode());
        assertEquals(HttpStatus.BAD_REQUEST, upload(LIBRARY, TRACKING,
                "{\"homeTeam\":\" \",\"awayTeam\":\"B\"}").getStatusCode());
        assertEquals(HttpStatus.PAYLOAD_TOO_LARGE, upload(LIBRARY, TRACKING + " ".repeat(65536), METADATA).getStatusCode());
        assertEquals(0, list().size());

        var pool = Executors.newFixedThreadPool(2);
        String id;
        try {
            var results = pool.invokeAll(List.<Callable<ResponseEntity<JsonNode>>>of(
                    () -> upload(LIBRARY, TRACKING, METADATA),
                    () -> upload(LIBRARY, TRACKING, METADATA)));
            ResponseEntity<JsonNode> first = results.get(0).get();
            ResponseEntity<JsonNode> second = results.get(1).get();
            assertEquals(List.of(200, 201), List.of(first.getStatusCode().value(),
                    second.getStatusCode().value()).stream().sorted().toList());
            assertNotEquals(first.getBody().path("created"), second.getBody().path("created"));
            id = first.getBody().path("entry").path("id").asText();
            assertEquals(id, second.getBody().path("entry").path("id").asText());
        } finally {
            pool.shutdownNow();
        }

        Path stored = directory.resolve(id).resolve("tracking.json");
        assertEquals(TRACKING, Files.readString(stored));
        Path partial = Files.createDirectory(directory.resolve(UUID.randomUUID().toString()));
        Files.writeString(partial.resolve("tracking.json"), TRACKING);
        Path corrupt = Files.createDirectory(directory.resolve(UUID.randomUUID().toString()));
        Files.writeString(corrupt.resolve("tracking.json"), TRACKING);
        Files.writeString(corrupt.resolve("metadata.json"), "{");
        Files.createDirectory(directory.resolve(".save-interrupted"));

        assertEquals(1, list().size());
        assertEquals("Home", list().get(0).path("metadata").path("homeTeam").asText());
        String url = LIBRARY + "/" + id;
        assertEquals(HttpStatus.BAD_REQUEST, edit(url, "{\"homeTeam\":\"A\",\"awayTeam\":\"B\",\"competition\":\" \"}")
                .getStatusCode());
        assertEquals(HttpStatus.BAD_REQUEST, edit(url, "{\"homeTeam\":\"" + "x".repeat(121) + "\",\"awayTeam\":\"B\"}")
                .getStatusCode());
        assertEquals(HttpStatus.OK, edit(url, "{\"homeTeam\":\"New\",\"awayTeam\":\"Visitor\",\"competition\":\"Cup\"}")
                .getStatusCode());
        var reopenedStorage = new FileMatchLibrary(directory, parser);
        assertEquals("Cup", reopenedStorage.list().get(0).metadata().competition());
        assertEquals(HttpStatus.OK, edit(url, METADATA).getStatusCode());
        assertNull(reopenedStorage.list().get(0).metadata().competition());
        assertEquals(TRACKING, Files.readString(stored));

        String firstMatch = open(url);
        assertEquals(HttpStatus.OK, players(firstMatch));
        Files.writeString(stored, " ".repeat(TRACKING.length()));
        assertEquals(HttpStatus.CONFLICT, http.postForEntity(url + "/open", null, JsonNode.class).getStatusCode());
        assertEquals(HttpStatus.OK, players(firstMatch));
        Files.writeString(stored, TRACKING);
        for (int i = 0; i < 4; i++) {
            open(url);
        }
        assertEquals(HttpStatus.NOT_FOUND, players(firstMatch));
        String reopenedMatch = open(url);
        assertEquals(HttpStatus.OK, players(reopenedMatch));
        assertEquals(HttpStatus.NOT_FOUND, http.exchange(LIBRARY + "/not-a-uuid", HttpMethod.DELETE,
                HttpEntity.EMPTY, Void.class).getStatusCode());
        assertFalse(reopenedStorage.delete("../" + id));
        assertEquals(HttpStatus.NO_CONTENT, http.exchange(url, HttpMethod.DELETE,
                HttpEntity.EMPTY, Void.class).getStatusCode());
        assertFalse(Files.exists(stored));
        assertEquals(HttpStatus.NOT_FOUND, http.postForEntity(url + "/open", null, JsonNode.class).getStatusCode());
        assertEquals(HttpStatus.OK, players(reopenedMatch));
        assertEquals(0, list().size());
    }

    private JsonNode list() {
        var response = http.getForEntity(LIBRARY, JsonNode.class);
        assertEquals(HttpStatus.OK, response.getStatusCode());
        return response.getBody();
    }

    private String open(String url) {
        var response = http.postForEntity(url + "/open", null, JsonNode.class);
        assertEquals(HttpStatus.CREATED, response.getStatusCode());
        return response.getBody().path("matchId").asText();
    }

    private HttpStatusCode players(String matchId) {
        return http.getForEntity(BASE + "/players?matchId=" + matchId, JsonNode.class).getStatusCode();
    }

    private ResponseEntity<JsonNode> edit(String url, String metadata) {
        return http.exchange(url, HttpMethod.PUT, json(metadata), JsonNode.class);
    }

    private ResponseEntity<JsonNode> upload(String url, String content, String metadata) {
        var parts = new LinkedMultiValueMap<String, Object>();
        parts.add("file", new ByteArrayResource(content.getBytes(StandardCharsets.UTF_8)) {
            @Override
            public String getFilename() {
                return "../../tracking.json";
            }
        });
        if (metadata != null) {
            parts.add("metadata", json(metadata));
        }
        HttpHeaders headers = new HttpHeaders();
        headers.setContentType(MediaType.MULTIPART_FORM_DATA);
        return http.postForEntity(url, new HttpEntity<>(parts, headers), JsonNode.class);
    }

    private static HttpEntity<String> json(String body) {
        HttpHeaders headers = new HttpHeaders();
        headers.setContentType(MediaType.APPLICATION_JSON);
        return new HttpEntity<>(body, headers);
    }
}
