package com.taticanalytics.controller;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;
import com.taticanalytics.io.JsonFrameParser;
import com.taticanalytics.service.FileMatchLibrary;
import com.taticanalytics.service.MatchLibrary.Metadata;
import com.taticanalytics.service.MatchLibrary.SourceVideo;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.client.TestRestTemplate;
import org.springframework.boot.test.web.server.LocalServerPort;
import org.springframework.core.io.ByteArrayResource;
import org.springframework.http.*;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.springframework.util.LinkedMultiValueMap;

import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Instant;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.Callable;
import java.util.concurrent.Executors;
import java.util.stream.Stream;

import static org.junit.jupiter.api.Assertions.*;
import static org.junit.jupiter.api.Assumptions.assumeTrue;

@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT, properties = {
        "server.address=127.0.0.1", "spring.servlet.multipart.max-file-size=64KB"
})
class MatchLibraryIntegrationTest {
    private static final String BASE = "/api/v1/analytics";
    private static final String LIBRARY = BASE + "/library";
    private static final String TRACKING = "{\"frames\":[]}";
    private static final String METADATA = "{\"homeTeam\":\" Home \",\"awayTeam\":\"Away\"}";
    private static final String MAPPED_METADATA = "{\"homeTeam\":\" Home \",\"awayTeam\":\"Away\",\"homeTeamId\":2}";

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

    @LocalServerPort
    int port;

    @Test
    void returnsVideoTimingFromTrackingContract() {
        String tracking = """
                {"frames":[
                  {"frame_id":51,"timestamp":2.04,"entities":[]},
                  {"frame_id":100,"timestamp":4,"entities":[]}
                ],"match_info":{"frame_rate":25}}
                """;
        var saved = upload(LIBRARY, tracking, METADATA);
        assertEquals(HttpStatus.CREATED, saved.getStatusCode());
        String id = saved.getBody().path("entry").path("id").asText();
        try {
            var response = http.postForEntity(LIBRARY + "/" + id + "/open", null, JsonNode.class);
            assertEquals(HttpStatus.CREATED, response.getStatusCode());
            assertEquals(25.0, response.getBody().path("fps").asDouble());
            assertEquals(51, response.getBody().path("firstFrame").asInt());
            assertEquals(100, response.getBody().path("lastFrame").asInt());
        } finally {
            http.delete(LIBRARY + "/" + id);
        }
    }

    @Test
    void persistsDeduplicatesEditsOpensAfterEvictionAndDeletes() throws Exception {
        assertEquals(HttpStatus.CREATED, upload(BASE + "/matches", TRACKING, null).getStatusCode());
        assertEquals(0, list().size());

        assertEquals(HttpStatus.BAD_REQUEST, upload(LIBRARY, TRACKING + " {}", METADATA).getStatusCode());
        assertEquals(HttpStatus.BAD_REQUEST, upload(LIBRARY, "{\"frames\":[{\"frame_id\":1}]}", METADATA).getStatusCode());
        assertEquals(HttpStatus.BAD_REQUEST, upload(LIBRARY, TRACKING, "{\"homeTeam\":\"A\"}").getStatusCode());
        assertEquals(HttpStatus.BAD_REQUEST, upload(LIBRARY, TRACKING,
                "{\"homeTeam\":\"A\",\"awayTeam\":\"B\",\"homeTeamId\":3}").getStatusCode());
        assertEquals(HttpStatus.BAD_REQUEST, upload(LIBRARY, TRACKING,
                "{\"homeTeam\":\" \",\"awayTeam\":\"B\"}").getStatusCode());
        assertEquals(HttpStatus.PAYLOAD_TOO_LARGE, upload(LIBRARY, TRACKING + " ".repeat(65536), METADATA).getStatusCode());
        assertEquals(0, list().size());

        var pool = Executors.newFixedThreadPool(2);
        String id;
        Instant savedAt;
        Instant beforeSave = Instant.now();
        try {
            var results = pool.invokeAll(List.<Callable<ResponseEntity<JsonNode>>>of(
                    () -> upload(LIBRARY, TRACKING, MAPPED_METADATA),
                    () -> upload(LIBRARY, TRACKING, MAPPED_METADATA)));
            ResponseEntity<JsonNode> first = results.get(0).get();
            ResponseEntity<JsonNode> second = results.get(1).get();
            assertEquals(List.of(200, 201), List.of(first.getStatusCode().value(),
                    second.getStatusCode().value()).stream().sorted().toList());
            assertNotEquals(first.getBody().path("created"), second.getBody().path("created"));
            id = first.getBody().path("entry").path("id").asText();
            assertEquals(id, second.getBody().path("entry").path("id").asText());
            assertEquals(2, first.getBody().path("entry").path("metadata").path("homeTeamId").asInt());
            assertEquals(2, second.getBody().path("entry").path("metadata").path("homeTeamId").asInt());
            savedAt = Instant.parse(first.getBody().path("entry").path("savedAt").asText());
            assertFalse(savedAt.isBefore(beforeSave));
            assertFalse(savedAt.isAfter(Instant.now()));
            assertEquals(first.getBody().path("entry").path("savedAt"), second.getBody().path("entry").path("savedAt"));
        } finally {
            pool.shutdownNow();
        }

        Path stored = directory.resolve(id).resolve("tracking.json");
        assertEquals(TRACKING, Files.readString(stored));
        var duplicate = upload(LIBRARY, TRACKING, MAPPED_METADATA.replace("\"homeTeamId\":2", "\"homeTeamId\":1"));
        assertEquals(HttpStatus.OK, duplicate.getStatusCode());
        assertEquals(2, duplicate.getBody().path("entry").path("metadata").path("homeTeamId").asInt());
        Path partial = Files.createDirectory(directory.resolve(UUID.randomUUID().toString()));
        Files.writeString(partial.resolve("tracking.json"), TRACKING);
        Path corrupt = Files.createDirectory(directory.resolve(UUID.randomUUID().toString()));
        Files.writeString(corrupt.resolve("tracking.json"), TRACKING);
        Files.writeString(corrupt.resolve("metadata.json"), "{");
        Files.createDirectory(directory.resolve(".save-interrupted"));

        assertEquals(1, list().size());
        assertEquals(savedAt, Instant.parse(list().get(0).path("savedAt").asText()));
        assertEquals("Home", list().get(0).path("metadata").path("homeTeam").asText());
        String url = LIBRARY + "/" + id;
        for (String invalidId : List.of("0", "3", "1.5", "\"1\"")) {
            assertEquals(HttpStatus.BAD_REQUEST, edit(url, "{\"homeTeam\":\"A\",\"awayTeam\":\"B\",\"homeTeamId\":"
                    + invalidId + "}").getStatusCode());
        }
        assertEquals(2, list().get(0).path("metadata").path("homeTeamId").asInt());
        assertEquals(HttpStatus.BAD_REQUEST, edit(url, "{\"homeTeam\":\"A\",\"awayTeam\":\"B\",\"competition\":\" \"}")
                .getStatusCode());
        assertEquals(HttpStatus.BAD_REQUEST, edit(url, "{\"homeTeam\":\"" + "x".repeat(121) + "\",\"awayTeam\":\"B\"}")
                .getStatusCode());
        var updated = edit(url, "{\"homeTeam\":\"New\",\"awayTeam\":\"Visitor\",\"competition\":\"Cup\",\"homeTeamId\":1}");
        assertEquals(HttpStatus.OK, updated.getStatusCode());
        assertEquals(savedAt, Instant.parse(updated.getBody().path("savedAt").asText()));
        var reopenedStorage = new FileMatchLibrary(directory, parser);
        assertEquals(savedAt, reopenedStorage.list().get(0).savedAt());
        assertEquals("Cup", reopenedStorage.list().get(0).metadata().competition());
        assertEquals(1, reopenedStorage.list().get(0).metadata().homeTeamId());
        assertEquals(HttpStatus.OK, edit(url, METADATA).getStatusCode());
        assertNull(reopenedStorage.list().get(0).metadata().competition());
        assertNull(reopenedStorage.list().get(0).metadata().homeTeamId());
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

    @Test
    void repeatedExportsAreDeduplicatedAndReplacementKeepsMetadata(@TempDir Path root) throws IOException {
        FileMatchLibrary library = new FileMatchLibrary(root, parser);
        Metadata original = new Metadata("Home", "Away", "League", 2);
        Metadata edited = new Metadata("Export home", "Export away", null);
        SourceVideo source = new SourceVideo("match.mp4", 123L, null);
        byte[] initial = TRACKING.getBytes(StandardCharsets.UTF_8);
        byte[] latest = (TRACKING + "\n").getBytes(StandardCharsets.UTF_8);

        var first = library.save(new ByteArrayInputStream(initial), original, source, null, null, null);
        var duplicate = library.save(new ByteArrayInputStream(initial), edited, source, null, null, null);
        assertTrue(first.created());
        assertFalse(duplicate.created());
        assertEquals(first.entry(), duplicate.entry());
        assertThrows(IllegalArgumentException.class, () ->
                library.save(new ByteArrayInputStream(latest), edited, source, "bad hash", null, null));

        var replaced = library.save(new ByteArrayInputStream(latest), edited, source, null,
                first.entry().id(), first.entry().trackingSha256());
        assertTrue(replaced.replaced());
        assertEquals(first.entry().id(), replaced.entry().id());
        assertEquals(original, replaced.entry().metadata());
        assertArrayEquals(latest, library.readTracking(first.entry().id(), java.io.InputStream::readAllBytes)
                .orElseThrow());
        assertFalse(library.save(new ByteArrayInputStream(initial), edited).created());
        assertFalse(library.save(new ByteArrayInputStream(latest), edited).created());
        assertEquals(List.of(replaced.entry()), library.list());
    }

    @Test
    void keepsLegacyEntriesWithoutASaveDate(@TempDir Path root) throws IOException {
        var storage = new FileMatchLibrary(root, parser);
        var metadata = new Metadata("Home", "Away", null);
        var entry = storage.save(new ByteArrayInputStream(TRACKING.getBytes(StandardCharsets.UTF_8)), metadata).entry();
        Path metadataFile = root.resolve(entry.id()).resolve("metadata.json");
        var mapper = new ObjectMapper();
        var legacy = (ObjectNode) mapper.readTree(metadataFile.toFile());
        legacy.remove("savedAt");
        ((ObjectNode) legacy.path("metadata")).remove("homeTeamId");
        mapper.writeValue(metadataFile.toFile(), legacy);

        assertNull(storage.list().get(0).savedAt());
        assertNull(storage.list().get(0).metadata().homeTeamId());
        assertNull(storage.edit(entry.id(), metadata).orElseThrow().savedAt());
        assertTrue(storage.readTracking(entry.id(), input -> input.readAllBytes()).isPresent());
    }

    @Test
    void treatsMissingAndBlankIdsAsNotFound(@TempDir Path root) throws IOException {
        var library = new FileMatchLibrary(root, parser);
        for (String id : new String[] {null, "", " \t"}) {
            assertFalse(library.delete(id));
            assertTrue(library.edit(id, new Metadata("Home", "Away", null)).isEmpty());
            assertTrue(library.readTracking(id, input -> fail("Unexpected tracking read")).isEmpty());
        }
    }

    @Test
    void deletesUnexpectedNestedFiles(@TempDir Path root) throws IOException {
        var library = new FileMatchLibrary(root, parser);
        String id = UUID.randomUUID().toString();
        Path entry = root.resolve(id);
        Path nested = Files.createDirectories(entry.resolve("extras").resolve("nested"));
        Files.writeString(nested.resolve("extra.txt"), "unexpected");
        assertTrue(library.delete(id));
        try (Stream<Path> remaining = Files.list(root)) {
            assertEquals(List.of(".lock"), remaining.map(path -> path.getFileName().toString()).toList());
        }
    }

    @Test
    void deletesLinksWithoutDeletingTheirTargets(@TempDir Path root, @TempDir Path outside) throws Exception {
        var library = new FileMatchLibrary(root, parser);
        String id = UUID.randomUUID().toString();
        Path entry = Files.createDirectory(root.resolve(id));
        Path target = Files.writeString(outside.resolve("keep.txt"), "outside");
        Path link = entry.resolve("link");
        if (System.getProperty("os.name").startsWith("Windows")) {
            Process process = new ProcessBuilder("cmd.exe", "/c", "mklink", "/J",
                    link.toString(), outside.toString()).redirectErrorStream(true).start();
            String output = new String(process.getInputStream().readAllBytes(), StandardCharsets.UTF_8);
            assertEquals(0, process.waitFor(), output);
        } else {
            try {
                Files.createSymbolicLink(link, outside);
            } catch (IOException | UnsupportedOperationException ex) {
                assumeTrue(false, "Cannot create symbolic link: " + ex.getMessage());
            }
        }
        assertTrue(library.delete(id));
        assertFalse(Files.exists(entry));
        assertEquals("outside", Files.readString(target));
    }

    @Test
    void rejectsActualRequestsFromDisallowedOriginWithoutChangingLibraryOrEvictingMatches() throws Exception {
        var saved = upload(LIBRARY, TRACKING, METADATA);
        assertEquals(HttpStatus.CREATED, saved.getStatusCode());
        String id = saved.getBody().path("entry").path("id").asText();
        String item = LIBRARY + "/" + id;
        try {
            JsonNode before = list();
            byte[] trackingBefore = Files.readAllBytes(directory.resolve(id).resolve("tracking.json"));
            byte[] metadataBefore = Files.readAllBytes(directory.resolve(id).resolve("metadata.json"));
            List<String> matchIds = Stream.generate(() -> open(item)).limit(4).toList();
            HttpClient client = HttpClient.newHttpClient();
            String multipart = "--test\r\nContent-Disposition: form-data; name=\"file\"; filename=\"match.json\"\r\n"
                    + "Content-Type: application/json\r\n\r\n" + TRACKING + " \r\n"
                    + "--test\r\nContent-Disposition: form-data; name=\"metadata\"\r\n"
                    + "Content-Type: application/json\r\n\r\n" + METADATA + "\r\n--test--\r\n";
            List<HttpRequest> attempts = List.of(
                    crossOriginRequest(LIBRARY).header("Content-Type", "multipart/form-data; boundary=test")
                            .POST(HttpRequest.BodyPublishers.ofString(multipart)).build(),
                    crossOriginRequest(item).header("Content-Type", "application/json")
                            .PUT(HttpRequest.BodyPublishers.ofString("{\"homeTeam\":\"Changed\",\"awayTeam\":\"Away\"}"))
                            .build(),
                    crossOriginRequest(item).DELETE().build(),
                    crossOriginRequest(item + "/open").POST(HttpRequest.BodyPublishers.noBody()).build());
            for (HttpRequest request : attempts) {
                var response = client.send(request, HttpResponse.BodyHandlers.discarding());
                assertEquals(403, response.statusCode(), request::toString);
                assertTrue(response.headers().firstValue("Access-Control-Allow-Origin").isEmpty());
            }
            assertEquals(before, list());
            assertArrayEquals(trackingBefore, Files.readAllBytes(directory.resolve(id).resolve("tracking.json")));
            assertArrayEquals(metadataBefore, Files.readAllBytes(directory.resolve(id).resolve("metadata.json")));
            matchIds.forEach(matchId -> assertEquals(HttpStatus.OK, players(matchId)));
        } finally {
            assertEquals(HttpStatus.NO_CONTENT, http.exchange(item, HttpMethod.DELETE,
                    HttpEntity.EMPTY, Void.class).getStatusCode());
        }
    }

    private HttpRequest.Builder crossOriginRequest(String path) {
        return HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + port + path))
                .header("Origin", "https://example.test");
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

    @Test
    void roundTripsAndValidatesTeamColors(@TempDir Path root) throws IOException {
        var storage = new FileMatchLibrary(root, parser);
        var withColors = new Metadata("Home", "Away", "Cup", 1, "#AbC", "rgb(10, 20, 30)");
        assertEquals("#aabbcc", withColors.homeTeamColor());
        assertEquals("#0a141e", withColors.awayTeamColor());

        var saved = storage.save(new ByteArrayInputStream(TRACKING.getBytes(StandardCharsets.UTF_8)), withColors).entry();
        assertEquals("#aabbcc", storage.list().get(0).metadata().homeTeamColor());
        assertEquals("#0a141e", storage.list().get(0).metadata().awayTeamColor());

        var spaceRgb = new Metadata("Updated Home", "Away", "Cup", 1, "rgb(255 0 128)", null);
        assertEquals("#ff0080", spaceRgb.homeTeamColor());
        assertNull(spaceRgb.awayTeamColor());
        var edited = storage.edit(saved.id(), spaceRgb).orElseThrow();
        assertEquals("#ff0080", edited.metadata().homeTeamColor());
        assertNull(edited.metadata().awayTeamColor());

        // Old file without color fields reads cleanly
        Path metadataFile = root.resolve(saved.id()).resolve("metadata.json");
        var mapper = new ObjectMapper();
        var legacy = (ObjectNode) mapper.readTree(metadataFile.toFile());
        assertFalse(legacy.path("metadata").has("homeTeamColor"));
        assertFalse(legacy.path("metadata").has("awayTeamColor"));
        Files.delete(root.resolve(saved.id()).resolve("team-colors.json"));
        assertNull(storage.list().get(0).metadata().homeTeamColor());
        assertNull(storage.list().get(0).metadata().awayTeamColor());

        // Reject invalid colors via API with 400
        var uploaded = upload(LIBRARY, TRACKING,
                "{\"homeTeam\":\"Home\",\"awayTeam\":\"Away\",\"homeTeamColor\":\"#112233\",\"awayTeamColor\":\"rgb(0, 128, 255)\"}");
        assertEquals(HttpStatus.CREATED, uploaded.getStatusCode());
        String id = uploaded.getBody().path("entry").path("id").asText();
        String url = LIBRARY + "/" + id;
        try {
            assertEquals("#112233", uploaded.getBody().path("entry").path("metadata").path("homeTeamColor").asText());
            assertEquals("#0080ff", uploaded.getBody().path("entry").path("metadata").path("awayTeamColor").asText());

            var cleared = edit(url, """
                    {"homeTeam":"Home","awayTeam":"Away","homeTeamColor":"","awayTeamColor":"  \t "}
                    """.replace("\t", "\\t"));
            assertEquals(HttpStatus.OK, cleared.getStatusCode());
            assertFalse(cleared.getBody().path("metadata").has("homeTeamColor"));
            assertFalse(cleared.getBody().path("metadata").has("awayTeamColor"));

            for (String bad : List.of(
                    "123",
                    "{}",
                    "\"red\"",
                    "\"#12345\"",
                    "\"rgb(256, 0, 0)\"",
                    "\"red; background:url(x)\"",
                    "\"javascript:alert(1)\"",
                    "\"#fff\\u0000\"",
                    "\"#ffffff" + "0".repeat(40) + "\"",
                    "\"#ff00ff\\u202e\"")) {
                var badEdit = edit(url, "{\"homeTeam\":\"Home\",\"awayTeam\":\"Away\",\"homeTeamColor\":" + bad + "}");
                assertEquals(HttpStatus.BAD_REQUEST, badEdit.getStatusCode(), "Should reject " + bad);
                var badUpload = upload(LIBRARY, TRACKING + " ",
                        "{\"homeTeam\":\"Home\",\"awayTeam\":\"Away\",\"awayTeamColor\":" + bad + "}");
                assertEquals(HttpStatus.BAD_REQUEST, badUpload.getStatusCode(), "Should reject upload " + bad);
            }
        } finally {
            http.delete(url);
        }
    }

    @Test
    void optionalSidecarFailuresLeaveTheMatchReadable(@TempDir Path root) throws IOException {
        var storage = new FileMatchLibrary(root, parser);
        var metadata = new Metadata("Home", "Away", null, 2, "#abc", "#123");
        var saved = storage.save(new ByteArrayInputStream(TRACKING.getBytes(StandardCharsets.UTF_8)), metadata).entry();
        Path sidecar = root.resolve(saved.id()).resolve("team-colors.json");
        String good = Files.readString(sidecar);

        for (String invalid : List.of("{", good + " ".repeat(8192), good.replace("#aabbcc", "invalid"))) {
            Files.writeString(sidecar, invalid);
            var entry = storage.list().get(0);
            assertEquals(saved.id(), entry.id());
            assertEquals(new Metadata("Home", "Away", null, 2), entry.metadata());
        }

        Files.delete(sidecar);
        Path external = root.resolve("external-colors.json");
        Files.writeString(external, good);
        try {
            Files.createSymbolicLink(sidecar, external);
        } catch (IOException | UnsupportedOperationException unavailable) {
            return;
        }
        assertNull(storage.list().get(0).metadata().homeTeamColor());
    }

    @Test
    void colorOnlyEditsPreserveTheLegacyFileAndSurviveTrackingReplacement(@TempDir Path root) throws IOException {
        var storage = new FileMatchLibrary(root, parser);
        var metadata = new Metadata("Home", "Away", null, 2);
        var saved = storage.save(new ByteArrayInputStream(TRACKING.getBytes(StandardCharsets.UTF_8)), metadata).entry();
        Path folder = root.resolve(saved.id());
        byte[] legacy = Files.readAllBytes(folder.resolve("metadata.json"));
        var colors = new Metadata("Home", "Away", null, 2, "#abc", "#123");

        storage.edit(saved.id(), colors).orElseThrow();
        assertArrayEquals(legacy, Files.readAllBytes(folder.resolve("metadata.json")));
        assertEquals(colors, storage.list().get(0).metadata());

        var replacement = new ByteArrayInputStream((TRACKING + " ").getBytes(StandardCharsets.UTF_8));
        assertTrue(storage.save(replacement, metadata, null, null, saved.id(), saved.trackingSha256()).replaced());
        assertEquals(colors, storage.list().get(0).metadata());

        assertTrue(storage.delete(saved.id()));
        assertFalse(Files.exists(folder.resolve("team-colors.json")));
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
