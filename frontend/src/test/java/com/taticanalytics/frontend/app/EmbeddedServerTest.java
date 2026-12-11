package com.taticanalytics.frontend.app;

import static com.taticanalytics.frontend.app.EmbeddedServer.PortStatus.AVAILABLE;
import static com.taticanalytics.frontend.app.EmbeddedServer.PortStatus.COMPATIBLE;
import static com.taticanalytics.frontend.app.EmbeddedServer.PortStatus.OCCUPIED;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.time.Duration;

import org.junit.jupiter.api.Test;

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
        assertFalse(EmbeddedServer.isEnabled(true, "", null));
        assertFalse(EmbeddedServer.isEnabled(true, null, "http://localhost:8080"));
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
