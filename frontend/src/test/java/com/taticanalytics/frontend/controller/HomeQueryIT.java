package com.taticanalytics.frontend.controller;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.Callable;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;

import com.sun.net.httpserver.HttpServer;
import com.taticanalytics.frontend.app.SceneManager;
import com.taticanalytics.frontend.app.TaticAnalyticsApplication;

import javafx.application.Platform;
import javafx.scene.control.Button;
import javafx.scene.control.Label;
import javafx.scene.layout.VBox;
import javafx.stage.Stage;
import org.junit.jupiter.api.Test;

/** Opt-in smoke test that opens a JavaFX window. */
class HomeQueryIT {
    private static final String BASE_URL = "taticanalytics.api.base-url";
    private static final String REQUEST_TIMEOUT = "taticanalytics.api.request-timeout-ms";
    private static final String IDLE = "Aguardando a consulta.";
    private static final String LOADING = "Consultando a API…";
    private static final String FAILURE = "Não foi possível consultar a API.";
    private static final String SUCCESS = "Entidades encontradas: 1";

    @Test
    void homeStaysResponsiveAndDiscardsAQueryWhenHidden() throws Exception {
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
            System.setProperty(REQUEST_TIMEOUT, "15000");
            try (Socket socket = new Socket()) {
                socket.bind(new InetSocketAddress("127.0.0.1", 0));
                usePort(socket.getLocalPort());
                onFx(() -> {
                    app.start(stage);
                    return null;
                });
                CountDownLatch failure = observeStatus(stage, FAILURE);
                onFx(() -> {
                    queryButton(stage).fire();
                    return null;
                });
                assertTrue(failure.await(5, TimeUnit.SECONDS), "Offline query should show a friendly error");
                assertFalse(onFx(() -> queryButton(stage).isDisabled()));
            }

            verifyDelayedQueries(stage);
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

    private static void verifyDelayedQueries(Stage stage) throws Exception {
        HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        CountDownLatch firstReceived = new CountDownLatch(1);
        CountDownLatch releaseFirst = new CountDownLatch(1);
        CountDownLatch secondReceived = new CountDownLatch(1);
        CountDownLatch releaseSecond = new CountDownLatch(1);
        CountDownLatch secondFinished = new CountDownLatch(1);
        AtomicInteger requests = new AtomicInteger();
        server.createContext("/api/v1/analytics/players", exchange -> {
            int request = requests.incrementAndGet();
            try (exchange) {
                CountDownLatch received = request == 1 ? firstReceived : secondReceived;
                CountDownLatch release = request == 1 ? releaseFirst : releaseSecond;
                received.countDown();
                if (release.await(10, TimeUnit.SECONDS)) {
                    byte[] body = """
                            [{"id":1,"type":"player","team_id":1,"frame_count":1}]
                            """.getBytes(StandardCharsets.UTF_8);
                    exchange.sendResponseHeaders(200, body.length);
                    exchange.getResponseBody().write(body);
                }
            } catch (InterruptedException error) {
                Thread.currentThread().interrupt();
            } catch (IOException error) {
                if (request == 1) {
                    throw error;
                }
            } finally {
                if (request == 2) {
                    secondFinished.countDown();
                }
            }
        });
        server.start();

        try {
            usePort(server.getAddress().getPort());
            onFx(() -> {
                new SceneManager(stage).show("/fxml/home.fxml");
                return null;
            });
            CountDownLatch success = observeStatus(stage, SUCCESS);
            onFx(() -> {
                queryButton(stage).fire();
                return null;
            });
            assertTrue(firstReceived.await(5, TimeUnit.SECONDS));
            onFx(() -> {
                assertEquals(LOADING, queryStatus(stage).getText());
                assertTrue(queryButton(stage).isDisabled());
                queryButton(stage).fire();
                VBox root = (VBox) stage.getScene().getRoot();
                ((Button) root.getChildren().get(1)).fire();
                assertEquals("Botão acionado pelo controller.", ((Label) root.lookup("#statusLabel")).getText());
                return null;
            });
            releaseFirst.countDown();
            assertTrue(success.await(5, TimeUnit.SECONDS));
            onFx(() -> {
                assertFalse(queryButton(stage).isDisabled());
                queryButton(stage).fire();
                return null;
            });
            assertTrue(secondReceived.await(5, TimeUnit.SECONDS));
            onFx(() -> {
                stage.hide();
                return null;
            });
            releaseSecond.countDown();
            assertTrue(secondFinished.await(5, TimeUnit.SECONDS));
            onFx(() -> {
                assertEquals(IDLE, queryStatus(stage).getText());
                assertFalse(queryButton(stage).isDisabled());
                return null;
            });
            assertEquals(2, requests.get());
        } finally {
            releaseFirst.countDown();
            releaseSecond.countDown();
            server.stop(0);
        }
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
