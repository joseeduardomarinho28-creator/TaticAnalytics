package com.taticanalytics.frontend.app;

import static com.taticanalytics.frontend.app.EmbeddedServer.PortStatus.AVAILABLE;
import static com.taticanalytics.frontend.app.EmbeddedServer.PortStatus.COMPATIBLE;
import static com.taticanalytics.frontend.app.EmbeddedServer.PortStatus.OCCUPIED;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import com.taticanalytics.frontend.client.AnalyticsApiClient;
import com.taticanalytics.frontend.client.AnalyticsApiConfig;

class EmbeddedServerTest {
    @Test
    void enablesServerOnlyForThePackagedAppWithoutAnEndpointOverride() {
        assertTrue(EmbeddedServer.isEnabled(true, null, null));
        assertFalse(EmbeddedServer.isEnabled(false, null, null));
        assertFalse(EmbeddedServer.isEnabled(true, "https://example.test", null));
        assertTrue(EmbeddedServer.isEnabled(true, "", null));
        assertTrue(EmbeddedServer.isEnabled(true, "  ", " "));
        assertFalse(EmbeddedServer.isEnabled(true, null, "http://localhost:8080"));
    }

    @Test
    void rejectsASecondDesktopUntilTheFirstCloses(@TempDir Path appData) throws Exception {
        Path logs = appData.resolve("logs");
        try (EmbeddedServer second = new EmbeddedServer(appData, logs)) {
            try (EmbeddedServer first = new EmbeddedServer(appData, logs)) {
                first.acquireDesktopLock();
                first.acquireDesktopLock();
                assertThrows(EmbeddedServer.AlreadyRunning.class, second::ensureReady);
            }
            second.acquireDesktopLock();
        }
    }

    @Test
    void recreatesThePrivateTempDirectoryWithoutTouchingOtherAppData(@TempDir Path appData) throws IOException {
        Path directory = appData.resolve("server-tmp");
        EmbeddedServer.prepareTempDirectory(directory);
        Path tomcat = Files.createDirectory(directory.resolve("tomcat.8080.1"));
        Files.writeString(tomcat.resolve("upload_partial.tmp"), "partial upload");
        Path log = Files.writeString(appData.resolve("server.log"), "keep this");

        EmbeddedServer.prepareTempDirectory(directory);

        try (var entries = Files.list(directory)) {
            assertEquals(0, entries.count());
        }
        assertEquals("keep this", Files.readString(log));
    }

    @Test
    void distinguishesACompatibleServerFromAnUnrelatedEndpointAndAnAvailablePort() throws Exception {
        HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        URI baseUrl = URI.create("http://127.0.0.1:" + server.getAddress().getPort());
        AnalyticsApiClient probe = EmbeddedServer.newProbe(baseUrl);
        server.createContext("/api/v1/analytics/players", request -> respond(request, "[]"));
        server.start();
        try {
            assertEquals(OCCUPIED, EmbeddedServer.probePort(baseUrl, probe));
            server.createContext("/api/v1/analytics/ball-in-play",
                    request -> respond(request, "{\"ballInPlaySeconds\":0.5}"));
            assertEquals(COMPATIBLE, EmbeddedServer.probePort(baseUrl, probe));
        } finally {
            server.stop(0);
        }
        assertEquals(AVAILABLE, EmbeddedServer.probePort(baseUrl, probe));
    }

    @Test
    void treatsAListenerThatNeverCompletesItsResponseAsOccupied() throws Exception {
        HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        URI baseUrl = URI.create("http://127.0.0.1:" + server.getAddress().getPort());
        Duration deadline = Duration.ofMillis(500);
        AnalyticsApiClient probe = new AnalyticsApiClient(new AnalyticsApiConfig(baseUrl, deadline, deadline));
        // Send just the headers. Only stopping the server closes this response.
        server.createContext("/api/v1/analytics/players", request -> request.sendResponseHeaders(200, 2));
        server.start();
        try {
            assertEquals(OCCUPIED, EmbeddedServer.probePort(baseUrl, probe));
        } finally {
            server.stop(0);
        }
    }

    private static void respond(HttpExchange request, String json) throws IOException {
        try (request) {
            byte[] bytes = json.getBytes(StandardCharsets.UTF_8);
            request.sendResponseHeaders(200, bytes.length);
            request.getResponseBody().write(bytes);
        }
    }
}
