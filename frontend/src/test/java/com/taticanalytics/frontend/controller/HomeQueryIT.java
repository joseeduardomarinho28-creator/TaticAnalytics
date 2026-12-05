package com.taticanalytics.frontend.controller;

import static org.junit.jupiter.api.Assertions.assertAll;
import static org.junit.jupiter.api.Assertions.assertDoesNotThrow;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNotSame;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStreamReader;
import java.net.InetSocketAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.Callable;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;

import com.taticanalytics.frontend.app.SceneManager;
import com.taticanalytics.frontend.app.TaticAnalyticsApplication;
import com.taticanalytics.frontend.client.AnalyticsApiConfig;

import javafx.application.Platform;
import javafx.scene.control.Button;
import javafx.scene.control.Label;
import javafx.scene.layout.VBox;
import javafx.stage.Stage;
import org.junit.jupiter.api.Test;

/** Opt-in smoke test that opens a JavaFX window. */
class HomeQueryIT {
    private static final String HOME = "/fxml/home.fxml";
    private static final String BASE_URL = AnalyticsApiConfig.BASE_URL_PROPERTY;
    private static final String REQUEST_TIMEOUT = AnalyticsApiConfig.REQUEST_TIMEOUT_PROPERTY;
    private static final int SOCKET_WAIT_MS = 5000;
    private static final String IDLE = "Aguardando a consulta.";
    private static final String LOADING = "Consultando a API…";
    private static final String INVALID_CONFIG =
            "A configuração da API de análises é inválida. Revise o endereço e os tempos limite.";
    private static final String CONNECTION_FAILURE = "Não foi possível conectar ao servidor de análises. "
            + "Verifique se o servidor está em execução e se o endereço configurado está correto.";
    private static final String SERVER_FAILURE =
            "O servidor de análises encontrou um erro (HTTP 503). Tente novamente em instantes.";
    private static final String SUCCESS = "Entidades encontradas: 1";

    @Test
    void homeStaysResponsiveAndCancelsPendingQueriesWhenClosedOrReplaced() throws Exception {
        String previousBaseUrl = System.getProperty(BASE_URL);
        String previousTimeout = System.getProperty(REQUEST_TIMEOUT);
        TaticAnalyticsApplication app = new TaticAnalyticsApplication();
        CountDownLatch started = new CountDownLatch(1);
        Platform.startup(() -> {
            Platform.setImplicitExit(false);
            started.countDown();
        });
        assertTrue(started.await(5, TimeUnit.SECONDS));
        Stage stage = onFx(Stage::new);

        try {
            // A request timeout must outlast the server's wait for client cancellation.
            System.setProperty(REQUEST_TIMEOUT, "30000");
            System.setProperty(BASE_URL, "invalid-api-url-with-private-value");
            onFx(() -> {
                app.start(stage);
                return null;
            });
            verifyFailedQuery(stage, INVALID_CONFIG);

            try (Socket socket = new Socket()) {
                socket.bind(new InetSocketAddress("127.0.0.1", 0));
                usePort(socket.getLocalPort());
                // Retry on the same Home after correcting the invalid configuration.
                verifyFailedQuery(stage, CONNECTION_FAILURE);
                onFx(() -> {
                    var root = stage.getScene().getRoot();
                    root.applyCss();
                    root.layout();
                    Label status = queryStatus(stage);
                    assertTrue(status.prefHeight(status.getWidth()) > status.prefHeight(Double.MAX_VALUE),
                            "The long connection error should wrap within the Home layout");
                    return null;
                });
            }

            verifyServerFailure(stage);
            verifyDelayedSuccess(stage);
            assertAll("Leaving Home with a pending request",
                    () -> verifyCancellation(stage, "closing the stage", () -> {
                        stage.close();
                        assertFalse(stage.isShowing());
                        return null;
                    }),
                    () -> verifyCancellation(stage, "replacing the Home root", () -> {
                        var oldRoot = stage.getScene().getRoot();
                        new SceneManager(stage).show(HOME);
                        assertNotSame(oldRoot, stage.getScene().getRoot());
                        assertTrue(stage.isShowing());
                        return null;
                    }));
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

    private static void verifyFailedQuery(Stage stage, String expected) throws Exception {
        CountDownLatch failure = observeStatus(stage, expected);
        fireQuery(stage);
        assertTrue(failure.await(5, TimeUnit.SECONDS), "Failed query should show a friendly error");
        assertFalse(onFx(() -> queryButton(stage).isDisabled()));
    }

    private static void verifyServerFailure(Stage stage) throws Exception {
        try (ServerSocket server = new ServerSocket()) {
            showHomeWithServer(stage, server);
            CountDownLatch failure = observeStatus(stage, SERVER_FAILURE);
            fireQuery(stage);
            try (Socket connection = server.accept()) {
                readRequest(connection);
                writeJsonResponse(connection, "503 Service Unavailable", """
                        {"message":"private backend detail"}
                        """);
                assertTrue(failure.await(5, TimeUnit.SECONDS), "Home should show the translated HTTP 503 message");
                assertFalse(onFx(() -> queryButton(stage).isDisabled()));
            }
        }
    }

    private static void verifyDelayedSuccess(Stage stage) throws Exception {
        try (ServerSocket server = new ServerSocket()) {
            showHomeWithServer(stage, server);
            CountDownLatch success = observeStatus(stage, SUCCESS);
            fireQuery(stage);
            try (Socket connection = server.accept()) {
                readRequest(connection);
                onFx(() -> {
                    assertEquals(LOADING, queryStatus(stage).getText());
                    assertTrue(queryButton(stage).isDisabled());
                    queryButton(stage).fire();
                    VBox root = (VBox) stage.getScene().getRoot();
                    ((Button) root.getChildren().get(1)).fire();
                    assertEquals("Botão acionado pelo controller.", ((Label) root.lookup("#statusLabel")).getText());
                    return null;
                });
                writeJsonResponse(connection, "200 OK", """
                        [{"id":1,"type":"player","team_id":1,"frame_count":1}]
                        """);
                assertTrue(success.await(5, TimeUnit.SECONDS));
                assertFalse(onFx(() -> queryButton(stage).isDisabled()));
            }
        }
    }

    private static void writeJsonResponse(Socket connection, String status, String json) throws IOException {
        byte[] body = json.getBytes(StandardCharsets.UTF_8);
        String headers = "HTTP/1.1 " + status + "\r\nContent-Type: application/json\r\nContent-Length: "
                + body.length + "\r\nConnection: close\r\n\r\n";
        connection.getOutputStream().write(headers.getBytes(StandardCharsets.US_ASCII));
        connection.getOutputStream().write(body);
    }

    private static void verifyCancellation(Stage stage, String action, Callable<Void> leaveHome) throws Exception {
        try (ServerSocket server = new ServerSocket()) {
            showHomeWithServer(stage, server);
            Label oldStatus = onFx(() -> queryStatus(stage));
            Button oldButton = onFx(() -> queryButton(stage));
            fireQuery(stage);
            try (Socket connection = server.accept()) {
                BufferedReader request = readRequest(connection);
                onFx(leaveHome);

                // The server keeps the socket open and sends nothing. Only the client can end this request.
                int nextByte = assertDoesNotThrow(() -> request.read(), "Client should disconnect after " + action);
                assertEquals(-1, nextByte, "Client should close the pending connection after " + action);
                onFx(() -> {
                    assertEquals(IDLE, oldStatus.getText());
                    assertFalse(oldButton.isDisabled());
                    return null;
                });
            }
        }
    }

    private static void showHomeWithServer(Stage stage, ServerSocket server) throws Exception {
        server.bind(new InetSocketAddress("127.0.0.1", 0));
        server.setSoTimeout(SOCKET_WAIT_MS);
        usePort(server.getLocalPort());
        showHome(stage);
    }

    private static BufferedReader readRequest(Socket connection) throws IOException {
        connection.setSoTimeout(SOCKET_WAIT_MS);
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

    private static void showHome(Stage stage) throws Exception {
        onFx(() -> {
            new SceneManager(stage).show(HOME);
            return null;
        });
    }

    private static void fireQuery(Stage stage) throws Exception {
        onFx(() -> {
            queryButton(stage).fire();
            return null;
        });
    }

    private static CountDownLatch observeStatus(Stage stage, String expected) throws Exception {
        return onFx(() -> {
            CountDownLatch changed = new CountDownLatch(1);
            queryStatus(stage).textProperty().addListener((observable, oldValue, newValue) -> {
                if (expected.equals(newValue)) {
                    changed.countDown();
                }
            });
            return changed;
        });
    }

    private static Label queryStatus(Stage stage) {
        return (Label) stage.getScene().lookup("#queryStatusLabel");
    }

    private static Button queryButton(Stage stage) {
        return (Button) stage.getScene().lookup("#queryButton");
    }

    private static <T> T onFx(Callable<T> action) throws Exception {
        FutureTask<T> task = new FutureTask<>(action);
        Platform.runLater(task);
        return task.get(5, TimeUnit.SECONDS);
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
