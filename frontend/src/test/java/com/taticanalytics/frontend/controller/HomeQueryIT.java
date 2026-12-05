package com.taticanalytics.frontend.controller;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNotSame;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStreamReader;
import java.net.InetSocketAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.nio.charset.StandardCharsets;
import java.util.List;
import java.util.concurrent.Callable;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;

import com.taticanalytics.frontend.app.SceneManager;
import com.taticanalytics.frontend.app.TaticAnalyticsApplication;
import com.taticanalytics.frontend.client.AnalyticsApiConfig;
import com.taticanalytics.frontend.model.TrackedEntitySummary;

import javafx.application.Platform;
import javafx.scene.control.Button;
import javafx.scene.control.ComboBox;
import javafx.scene.control.Label;
import javafx.scene.control.Labeled;
import javafx.stage.Stage;
import org.junit.jupiter.api.Test;

/** Opt-in integration test that opens a JavaFX window against a local HTTP fixture. */
class HomeQueryIT {
    private static final String BASE_URL = AnalyticsApiConfig.BASE_URL_PROPERTY;
    private static final String REQUEST_TIMEOUT = AnalyticsApiConfig.REQUEST_TIMEOUT_PROPERTY;
    private static final int WAIT_MS = 5000;
    private static final String LOADING = "Carregando jogadores…";
    private static final String EMPTY = "Nenhum jogador encontrado nesta partida.";
    private static final String INVALID_CONFIG =
            "A configuração da API de análises é inválida. Revise o endereço e os tempos limite.";
    private static final String CONNECTION_FAILURE = "Não foi possível conectar ao servidor de análises. "
            + "Verifique se o servidor está em execução e se o endereço configurado está correto.";
    private static final String SERVER_FAILURE =
            "O servidor de análises encontrou um erro (HTTP 503). Tente novamente em instantes.";
    private static final String NON_PLAYERS = """
            [
              {"id":0,"type":"ball","team_id":null,"frame_count":1},
              {"id":7,"type":"referee","team_id":null,"frame_count":1}
            ]
            """;
    private static final String MIXED_ENTITIES = """
            [
              {"id":0,"type":"ball","team_id":null,"frame_count":1},
              {"id":3,"type":"player","team_id":0,"frame_count":1},
              {"id":7,"type":"player","team_id":1,"frame_count":1},
              {"id":7,"type":"referee","team_id":null,"frame_count":1},
              {"id":21,"type":"player","team_id":null,"frame_count":1}
            ]
            """;

    @Test
    void homeLoadsPlayersRetriesAndNavigatesWithoutBlockingTheWindow() throws Exception {
        String previousBaseUrl = System.getProperty(BASE_URL);
        String previousTimeout = System.getProperty(REQUEST_TIMEOUT);
        TaticAnalyticsApplication app = new TaticAnalyticsApplication();
        CountDownLatch started = new CountDownLatch(1);
        Platform.startup(() -> {
            Platform.setImplicitExit(false);
            started.countDown();
        });
        assertTrue(started.await(WAIT_MS, TimeUnit.MILLISECONDS));
        Stage stage = onFx(Stage::new);
        SceneManager scenes = new SceneManager(stage);

        try {
            System.setProperty(REQUEST_TIMEOUT, "30000");
            verifyOfflineStartup(app, stage);
            try (ServerSocket server = new ServerSocket()) {
                server.bind(new InetSocketAddress("127.0.0.1", 0));
                server.setSoTimeout(WAIT_MS);
                usePort(server.getLocalPort());
                verifyRetryAndEmptyResults(stage, scenes, server);
                verifyPlayerNavigation(stage, scenes, server);
                verifyCancellationOnClose(stage, server);
                verifyCancellationOnReplacement(stage, scenes, server);
            }
        } finally {
            try {
                onFx(() -> {
                    stage.close();
                    app.stop();
                    Platform.exit();
                    return null;
                });
            } finally {
                restoreProperty(BASE_URL, previousBaseUrl);
                restoreProperty(REQUEST_TIMEOUT, previousTimeout);
            }
        }
    }

    private static void verifyOfflineStartup(TaticAnalyticsApplication app, Stage stage) throws Exception {
        System.setProperty(BASE_URL, "invalid-api-url-with-private-value");
        onFx(() -> {
            app.start(stage);
            return null;
        });
        awaitStatus(stage, INVALID_CONFIG);

        try (Socket reserved = new Socket()) {
            reserved.bind(new InetSocketAddress("127.0.0.1", 0));
            usePort(reserved.getLocalPort());
            onFx(() -> {
                verifyUnavailable(stage);
                assertTrue(button(stage, "#retryButton").isVisible());
                button(stage, "#retryButton").fire();
                return null;
            });
            awaitStatus(stage, CONNECTION_FAILURE);
            onFx(() -> {
                verifyUnavailable(stage);
                assertTrue(button(stage, "#retryButton").isVisible());
                var root = stage.getScene().getRoot();
                root.applyCss();
                root.layout();
                Label status = label(stage, "#statusLabel");
                assertTrue(status.prefHeight(status.getWidth()) > status.prefHeight(Double.MAX_VALUE),
                        "The connection error should wrap within the Home layout");
                return null;
            });
        }
    }

    private static void verifyRetryAndEmptyResults(Stage stage, SceneManager scenes, ServerSocket server)
            throws Exception {
        showHome(scenes);
        try (Socket connection = acceptRequest(server)) {
            verifyLoading(stage);
            writeJsonResponse(connection, "503 Service Unavailable", """
                    {"message":"private backend detail"}
                    """);
        }
        awaitStatus(stage, SERVER_FAILURE);
        onFx(() -> {
            verifyUnavailable(stage);
            assertTrue(button(stage, "#retryButton").isVisible());
            button(stage, "#retryButton").fire();
            return null;
        });

        try (Socket connection = acceptRequest(server)) {
            verifyLoading(stage);
            writeJsonResponse(connection, "200 OK", NON_PLAYERS);
        }
        verifyEmpty(stage);

        showHome(scenes);
        try (Socket connection = acceptRequest(server)) {
            writeJsonResponse(connection, "200 OK", "[]");
        }
        verifyEmpty(stage);
    }

    private static void verifyPlayerNavigation(Stage stage, SceneManager scenes, ServerSocket server)
            throws Exception {
        showHome(scenes);
        try (Socket connection = acceptRequest(server)) {
            verifyLoading(stage);
            writeJsonResponse(connection, "200 OK", MIXED_ENTITIES);
        }
        awaitStatus(stage, "");
        onFx(() -> {
            var scene = stage.getScene();
            var home = scene.getRoot();
            ComboBox<TrackedEntitySummary> selector = playerSelector(stage);
            assertFalse(selector.isDisabled());
            assertNull(selector.getValue());
            assertTrue(button(stage, "#analyzeButton").isDisabled());
            assertEquals(List.of(3, 7, 21), selector.getItems().stream().map(TrackedEntitySummary::id).toList());
            assertEquals("Jogador 7 (Time 1)", selector.getConverter().toString(selector.getItems().get(1)));
            assertEquals("Jogador 21 (Time não informado)",
                    selector.getConverter().toString(selector.getItems().get(2)));

            selector.getSelectionModel().select(1);
            home.applyCss();
            assertEquals("Jogador 7 (Time 1)", ((Labeled) selector.lookup(".list-cell")).getText());
            assertFalse(button(stage, "#analyzeButton").isDisabled());
            button(stage, "#analyzeButton").fire();
            assertSame(scene, stage.getScene());
            assertNotSame(home, scene.getRoot());
            assertEquals("Jogador 7", label(stage, "#playerLabel").getText());

            button(stage, "#backButton").fire();
            assertSame(scene, stage.getScene());
            assertNotSame(home, scene.getRoot());
            return null;
        });
        try (Socket connection = acceptRequest(server)) {
            verifyLoading(stage);
            writeJsonResponse(connection, "200 OK", MIXED_ENTITIES);
        }
        awaitStatus(stage, "");
        onFx(() -> {
            assertNull(playerSelector(stage).getValue());
            assertTrue(button(stage, "#analyzeButton").isDisabled());
            return null;
        });
    }

    private static void verifyCancellationOnClose(Stage stage, ServerSocket server) throws Exception {
        onFx(() -> {
            stage.hide();
            stage.show();
            return null;
        });
        try (Socket connection = server.accept()) {
            BufferedReader request = readRequest(connection);
            verifyLoading(stage);
            onFx(() -> {
                stage.close();
                assertFalse(stage.isShowing());
                assertEquals("", label(stage, "#statusLabel").getText());
                return null;
            });
            assertEquals(-1, request.read(), "Closing the window should end the pending request");
        }
        onFx(() -> {
            stage.show();
            return null;
        });
        try (Socket connection = acceptRequest(server)) {
            verifyLoading(stage);
            writeJsonResponse(connection, "200 OK", "[]");
        }
        verifyEmpty(stage);
    }

    private static void verifyCancellationOnReplacement(Stage stage, SceneManager scenes, ServerSocket server)
            throws Exception {
        showHome(scenes);
        try (Socket connection = server.accept()) {
            BufferedReader request = readRequest(connection);
            verifyLoading(stage);
            Label oldStatus = onFx(() -> label(stage, "#statusLabel"));
            showHome(scenes);
            assertEquals(-1, request.read(), "Replacing the Home root should end its pending request");

            try (Socket replacement = acceptRequest(server)) {
                verifyLoading(stage);
                writeJsonResponse(replacement, "200 OK", MIXED_ENTITIES);
            }
            awaitStatus(stage, "");
            onFx(() -> {
                assertEquals("", oldStatus.getText());
                assertEquals(3, playerSelector(stage).getItems().size());
                return null;
            });
        }
    }

    private static Socket acceptRequest(ServerSocket server) throws IOException {
        Socket connection = server.accept();
        try {
            readRequest(connection);
            return connection;
        } catch (IOException | RuntimeException | AssertionError error) {
            connection.close();
            throw error;
        }
    }

    private static BufferedReader readRequest(Socket connection) throws IOException {
        connection.setSoTimeout(WAIT_MS);
        BufferedReader request = new BufferedReader(
                new InputStreamReader(connection.getInputStream(), StandardCharsets.US_ASCII));
        assertEquals("GET /api/v1/analytics/players HTTP/1.1", request.readLine());
        String header;
        do {
            header = request.readLine();
            assertNotNull(header, "Client should send complete HTTP request headers");
        } while (!header.isEmpty());
        return request;
    }

    private static void writeJsonResponse(Socket connection, String status, String json) throws IOException {
        byte[] body = json.getBytes(StandardCharsets.UTF_8);
        String headers = "HTTP/1.1 " + status + "\r\nContent-Type: application/json\r\nContent-Length: "
                + body.length + "\r\nConnection: close\r\n\r\n";
        connection.getOutputStream().write(headers.getBytes(StandardCharsets.US_ASCII));
        connection.getOutputStream().write(body);
    }

    private static void showHome(SceneManager scenes) throws Exception {
        onFx(() -> {
            scenes.showHome();
            return null;
        });
    }

    private static void verifyLoading(Stage stage) throws Exception {
        onFx(() -> {
            assertEquals(LOADING, label(stage, "#statusLabel").getText());
            verifyUnavailable(stage);
            assertFalse(button(stage, "#retryButton").isVisible());
            return null;
        });
    }

    private static void verifyEmpty(Stage stage) throws Exception {
        awaitStatus(stage, EMPTY);
        onFx(() -> {
            verifyUnavailable(stage);
            assertFalse(button(stage, "#retryButton").isVisible());
            return null;
        });
    }

    private static void verifyUnavailable(Stage stage) {
        assertTrue(playerSelector(stage).getItems().isEmpty());
        assertTrue(playerSelector(stage).isDisabled());
        assertTrue(button(stage, "#analyzeButton").isDisabled());
    }

    private static void awaitStatus(Stage stage, String expected) throws Exception {
        CountDownLatch matched = onFx(() -> {
            Label status = label(stage, "#statusLabel");
            CountDownLatch changed = new CountDownLatch(1);
            if (expected.equals(status.getText())) {
                changed.countDown();
            }
            status.textProperty().addListener((observable, oldValue, newValue) -> {
                if (expected.equals(newValue)) {
                    changed.countDown();
                }
            });
            return changed;
        });
        assertTrue(matched.await(WAIT_MS, TimeUnit.MILLISECONDS),
                () -> "The Home should display status: " + expected);
    }

    @SuppressWarnings("unchecked")
    private static ComboBox<TrackedEntitySummary> playerSelector(Stage stage) {
        return (ComboBox<TrackedEntitySummary>) stage.getScene().lookup("#playerSelector");
    }

    private static Label label(Stage stage, String id) {
        return (Label) stage.getScene().lookup(id);
    }

    private static Button button(Stage stage, String id) {
        return (Button) stage.getScene().lookup(id);
    }

    private static <T> T onFx(Callable<T> action) throws Exception {
        FutureTask<T> task = new FutureTask<>(action);
        Platform.runLater(task);
        return task.get(WAIT_MS, TimeUnit.MILLISECONDS);
    }

    private static void usePort(int port) {
        System.setProperty(BASE_URL, "http://127.0.0.1:" + port);
    }

    private static void restoreProperty(String property, String previousValue) {
        if (previousValue == null) {
            System.clearProperty(property);
        } else {
            System.setProperty(property, previousValue);
        }
    }
}
