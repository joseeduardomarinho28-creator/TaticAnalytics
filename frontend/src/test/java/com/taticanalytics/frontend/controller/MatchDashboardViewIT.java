package com.taticanalytics.frontend.controller;

import static com.taticanalytics.frontend.text.UiText.text;

import com.taticanalytics.frontend.text.UiText;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assertions.fail;

import java.io.IOException;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.util.List;
import java.util.concurrent.Callable;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicInteger;

import com.sun.net.httpserver.HttpServer;
import com.taticanalytics.frontend.app.SceneManager;
import com.taticanalytics.frontend.client.AnalyticsApiClient;
import com.taticanalytics.frontend.client.AnalyticsApiConfig;
import com.taticanalytics.frontend.component.DataStateView;
import com.taticanalytics.frontend.concurrent.ApiTasks;
import com.taticanalytics.frontend.model.TrackedEntitySummary;

import javafx.application.Platform;
import javafx.fxml.FXMLLoader;
import javafx.scene.Parent;
import javafx.scene.control.Button;
import javafx.scene.control.ComboBox;
import javafx.scene.control.Label;
import javafx.scene.control.ToggleButton;
import javafx.stage.Stage;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

/** Run alone on a graphical desktop. Optionally include the flow against a disposable Core. */
class MatchDashboardViewIT {
    private static final String BACKEND_PROPERTY = "matchDashboard.test.backend.url";
    private static final String MATCH_ID = "d397f39a-cf9c-4f65-b376-96ce5d0bbfc8";
    private static final String EXPIRED_MESSAGE = text("match.unavailable");
    private static final Duration WAIT = Duration.ofSeconds(10);

    @TempDir
    private Path files;
    private Stage stage;

    @Test
    void keepsEachDashboardOnItsOwnMatch() throws Exception {
        CountDownLatch started = new CountDownLatch(1);
        Platform.startup(() -> {
            Platform.setImplicitExit(false);
            started.countDown();
        });
        try {
            assertTrue(started.await(WAIT.toSeconds(), TimeUnit.SECONDS));
            stage = fx(() -> {
                Stage window = new Stage();
                window.setTitle("TaticAnalytics");
                return window;
            });
            verifySwitchCancelsPlayersQuery();
            verifyDefaultUploadNavigation();
            String backend = System.getProperty(BACKEND_PROPERTY);
            if (backend != null) {
                verifyRealUploadAndEviction(clientConfig(URI.create(backend)));
            }
        } finally {
            fx(() -> {
                if (stage != null) {
                    stage.close();
                }
                ApiTasks.shutdown();
                Platform.exit();
                return null;
            });
        }
    }

    private void verifySwitchCancelsPlayersQuery() throws Exception {
        CountDownLatch requested = new CountDownLatch(1);
        CountDownLatch interrupted = new CountDownLatch(1);
        CountDownLatch release = new CountDownLatch(1);
        var config = clientConfig(URI.create("http://127.0.0.1:1"));
        var uploadedClient = new AnalyticsApiClient(config) {
            @Override
            public List<TrackedEntitySummary> listEntities() {
                requested.countDown();
                try {
                    release.await(WAIT.toSeconds(), TimeUnit.SECONDS);
                } catch (InterruptedException ex) {
                    interrupted.countDown();
                    Thread.currentThread().interrupt();
                }
                return List.of(new TrackedEntitySummary(81, "player", 2, 2));
            }
        };
        var sampleClient = new AnalyticsApiClient(config) {
            @Override
            public AnalyticsApiClient forMatch(String requestedId) {
                if (requestedId == null) {
                    return this;
                }
                assertEquals(MATCH_ID, requestedId);
                return uploadedClient;
            }

            @Override
            public List<TrackedEntitySummary> listEntities() {
                return List.of(new TrackedEntitySummary(17, "player", 1, 2));
            }
        };
        try {
            ComboBox<TrackedEntitySummary> previousSelector = fx(() -> {
                scenesFor(sampleClient).showDashboard(MATCH_ID);
                return players();
            });
            assertTrue(requested.await(WAIT.toSeconds(), TimeUnit.SECONDS));
            fire("#sampleButton");
            assertTrue(interrupted.await(WAIT.toSeconds(), TimeUnit.SECONDS), "The previous query was still running");
            await("sample players", () -> playerIds().equals(List.of(17)));
            fx(() -> {
                assertTrue(previousSelector.getItems().isEmpty());
                assertFalse(button("#sampleButton").isVisible());
                assertEquals(text("match.sample"), labelText("#matchLabel"));
                return null;
            });
        } finally {
            release.countDown();
        }
    }

    private void verifyDefaultUploadNavigation() throws Exception {
        var firstPost = new CountDownLatch(1);
        var releaseFirstPost = new CountDownLatch(1);
        var posts = new AtomicInteger();
        var server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        var executor = Executors.newCachedThreadPool();
        server.setExecutor(executor);
        server.createContext("/api/v1/analytics/matches", exchange -> {
            try (exchange) {
                exchange.getRequestBody().transferTo(OutputStream.nullOutputStream());
                if (posts.incrementAndGet() == 1) {
                    firstPost.countDown();
                    if (!releaseFirstPost.await(WAIT.toSeconds(), TimeUnit.SECONDS)) {
                        throw new IOException("Timed out holding the first upload");
                    }
                }
                byte[] body = ("{\"matchId\":\"" + MATCH_ID + "\"}").getBytes(StandardCharsets.UTF_8);
                exchange.sendResponseHeaders(201, body.length);
                exchange.getResponseBody().write(body);
            } catch (InterruptedException ex) {
                Thread.currentThread().interrupt();
            }
        });
        server.createContext("/api/v1/analytics/players", exchange -> {
            try (exchange) {
                String id = exchange.getRequestURI().getRawQuery() == null ? "17" : "81";
                byte[] body = ("[{\"id\":" + id + ",\"type\":\"player\",\"team_id\":2,\"frame_count\":2}]")
                        .getBytes(StandardCharsets.UTF_8);
                exchange.sendResponseHeaders(200, body.length);
                exchange.getResponseBody().write(body);
            }
        });
        server.start();
        try {
            var client = new AnalyticsApiClient(clientConfig(URI.create("http://127.0.0.1:"
                    + server.getAddress().getPort())));
            var failedOpen = new AtomicBoolean();
            var attempts = new AtomicInteger();
            var scenes = new SceneManager(stage) {
                @Override
                public AnalyticsApiClient apiClient() {
                    return client;
                }

                @Override
                public void showDashboard(String matchId, String matchName) throws IOException {
                    if (matchId != null) {
                        attempts.incrementAndGet();
                        assertEquals(MATCH_ID, matchId);
                        assertEquals("stub.json", matchName);
                        if (failedOpen.get()) {
                            throw new IOException("Test failure opening dashboard");
                        }
                    }
                    super.showDashboard(matchId, matchName);
                }
            };
            Path file = Files.writeString(files.resolve("stub.json"), "{\"frames\":[]}");
            fx(() -> openUpload(scenes, file));
            assertTrue(firstPost.await(WAIT.toSeconds(), TimeUnit.SECONDS));
            fire("#cancelButton");
            releaseFirstPost.countDown();
            assertEquals(text("upload.cancelled") + text("upload.unconfirmedNote"), fx(() -> labelText("#statusLabel")));
            assertEquals(0, attempts.get());

            fx(() -> {
                var upload = openUpload(scenes, file);
                // Keep the FX thread here until the 201 has queued its callback, then leave.
                assertEquals(MATCH_ID, upload.pendingUpload().get(WAIT.toSeconds(), TimeUnit.SECONDS));
                scenes.showHome();
                return null;
            });
            await("sample after leaving upload", () -> playerIds().equals(List.of(17)));
            assertEquals(0, attempts.get());

            fx(() -> openUpload(scenes, file));
            await("automatic dashboard against stub", () -> playerIds().equals(List.of(81)));
            fx(() -> {
                Label matchLabel = (Label) stage.getScene().lookup("#matchLabel");
                assertEquals(text("match.uploaded", "stub.json"), matchLabel.getText());
                assertNotNull(matchLabel.getTooltip());
                assertEquals(text("match.code", MATCH_ID), matchLabel.getTooltip().getText());
                assertEquals(text("match.code", MATCH_ID), matchLabel.getAccessibleHelp());
                assertSame(players(), stage.getScene().getFocusOwner());
                return null;
            });
            assertEquals(1, attempts.get());

            fire("#sampleButton");
            await("sample before the next upload", () -> playerIds().equals(List.of(17)));
            failedOpen.set(true);
            fx(() -> openUpload(scenes, file));
            await("dashboard retry button", () -> button("#dashboardButton").isVisible());
            assertTrue(fx(() -> labelText("#statusLabel").endsWith(MATCH_ID)));
            fire("#dashboardButton");
            assertEquals(3, attempts.get());
            assertEquals(4, posts.get(), "Opening the dashboard again must not repeat the POST");
            assertEquals(text("action.back"), fx(() -> button("#backButton").getText()));
            fire("#backButton");
            await("previous dashboard after persistent failure", () -> playerIds().equals(List.of(17)));
            assertEquals(3, attempts.get());
        } finally {
            releaseFirstPost.countDown();
            server.stop(0);
            executor.shutdownNow();
        }
    }

    private void verifyRealUploadAndEviction(AnalyticsApiConfig config) throws Exception {
        var client = new AnalyticsApiClient(config);
        SceneManager scenes = scenesFor(client);
        Path file = Files.writeString(files.resolve("partida-sintetica.json"), """
                {
                  "match_info": {"video_name":"teste.mp4","frame_rate":2,"resolution":{"width":640,"height":360}},
                  "frames": [
                    {"frame_id":1,"timestamp":0.5,"entities":[
                      {"id":81,"type":"player","team_id":2,"x":10,"y":10},
                      {"id":0,"type":"ball","team_id":null,"x":10.5,"y":10}]},
                    {"frame_id":2,"timestamp":1.0,"entities":[
                      {"id":81,"type":"player","team_id":2,"x":11.5,"y":10},
                      {"id":0,"type":"ball","team_id":null,"x":12,"y":10}]}
                  ]
                }
                """);
        fx(() -> {
            scenes.showHome();
            return null;
        });
        await("initial sample players", () -> !playerIds().isEmpty());
        List<Integer> samplePlayers = fx(this::playerIds);
        assertNotEquals(List.of(81), samplePlayers);

        fx(() -> openUpload(scenes, file));
        String expectedMatchLabel = text("match.uploaded", "partida-sintetica.json");
        await("automatic transition to the uploaded players", () ->
                stage.getScene().lookup("#matchLabel") instanceof Label label
                        && expectedMatchLabel.equals(label.getText()) && playerIds().equals(List.of(81)));
        String matchLabel = fx(() -> {
            Label label = (Label) stage.getScene().lookup("#matchLabel");
            assertNotNull(label.getTooltip());
            assertTrue(label.getTooltip().getText().startsWith(text("match.code", "")));
            assertEquals(label.getTooltip().getText(), label.getAccessibleHelp());
            return label.getText();
        });
        String matchCode = fx(() -> ((Label) stage.getScene().lookup("#matchLabel")).getTooltip().getText());
        fx(() -> {
            players().getSelectionModel().selectFirst();
            button("#analyzeButton").fire();
            Label analysisMatch = (Label) stage.getScene().lookup("#matchLabel");
            assertEquals(matchLabel, analysisMatch.getText());
            assertNotNull(analysisMatch.getTooltip());
            assertEquals(matchCode, analysisMatch.getTooltip().getText());
            assertEquals(matchCode, analysisMatch.getAccessibleHelp());
            return null;
        });
        await("uploaded stats and heatmap", () ->
                "1,5 m".equals(labelText("#distanceValue")) && "0,5 s".equals(labelText("#heatmapMaximum"))
                        && heatmap().getState() == DataStateView.State.CONTENT);

        fire("#backButton");
        await("Home still showing the uploaded match", () ->
                matchLabel.equals(labelText("#matchLabel")) && playerIds().equals(List.of(81)));
        fx(() -> {
            players().getSelectionModel().selectFirst();
            button("#analyzeButton").fire();
            return null;
        });
        await("uploaded heatmap", () -> heatmap().getState() == DataStateView.State.CONTENT);
        // Register four newer matches to evict the one currently on screen.
        for (int i = 0; i < 4; i++) {
            client.uploadMatch(file, (bytes, total) -> { });
        }
        fx(() -> {
            ((ToggleButton) stage.getScene().lookup("#heatmapDetailZones")).fire();
            return null;
        });
        await("evicted heatmap error", () -> heatmap().getState() == DataStateView.State.ERROR
                && ((Label) heatmap().lookup(".data-state-message")).getText().startsWith(EXPIRED_MESSAGE));
        fire("#backButton");
        await("evicted match error", () -> labelText("#playersState .data-state-message").startsWith(EXPIRED_MESSAGE));
        fx(() -> {
            assertEquals(matchLabel, labelText("#matchLabel"));
            assertTrue(playerIds().isEmpty());
            assertTrue(button("#analyzeButton").isDisabled());
            return null;
        });
        fire("#sampleButton");
        await("return to sample players", () -> samplePlayers.equals(playerIds()));
        fx(() -> {
            Label sampleMatch = (Label) stage.getScene().lookup("#matchLabel");
            assertEquals(text("match.sample"), sampleMatch.getText());
            assertNull(sampleMatch.getTooltip());
            assertNull(sampleMatch.getAccessibleHelp());
            return null;
        });
        System.out.println(matchLabel + " | jogador 81 | 1,5 m | mapa 0,5 s | HTTP 404 após expulsão | amostra restaurada");
    }

    private MatchUploadController openUpload(SceneManager scenes, Path file) throws IOException {
        FXMLLoader loader = new FXMLLoader(getClass().getResource("/fxml/match-upload.fxml"), UiText.resources());
        Parent root = loader.load();
        MatchUploadController upload = loader.getController();
        upload.setSceneManager(scenes);
        upload.setFileDialog(window -> file.toFile());
        stage.getScene().setRoot(root);
        root.applyCss();
        button("#chooseButton").fire();
        button("#sendButton").fire();
        return upload;
    }

    private SceneManager scenesFor(AnalyticsApiClient client) {
        return new SceneManager(stage) {
            @Override
            public AnalyticsApiClient apiClient() {
                return client;
            }
        };
    }

    private static AnalyticsApiConfig clientConfig(URI base) {
        return new AnalyticsApiConfig(base, WAIT, WAIT);
    }

    private Button button(String selector) {
        return (Button) stage.getScene().lookup(selector);
    }

    private String labelText(String selector) {
        return ((Label) stage.getScene().lookup(selector)).getText();
    }

    @SuppressWarnings("unchecked")
    private ComboBox<TrackedEntitySummary> players() {
        return (ComboBox<TrackedEntitySummary>) stage.getScene().lookup("#playerSelector");
    }

    private List<Integer> playerIds() {
        var selector = players();
        return selector == null ? List.of() : selector.getItems().stream().map(TrackedEntitySummary::id).toList();
    }

    private DataStateView heatmap() {
        return (DataStateView) stage.getScene().lookup("#heatmapDataState");
    }

    private void fire(String selector) throws Exception {
        fx(() -> {
            button(selector).fire();
            return null;
        });
    }

    private static void await(String description, Callable<Boolean> condition) throws Exception {
        long deadline = System.nanoTime() + WAIT.toNanos();
        while (System.nanoTime() < deadline) {
            if (fx(condition)) {
                return;
            }
            Thread.sleep(25);
        }
        fail("Timed out waiting for " + description);
    }

    private static <T> T fx(Callable<T> action) throws Exception {
        FutureTask<T> task = new FutureTask<>(action);
        Platform.runLater(task);
        return task.get(WAIT.toSeconds(), TimeUnit.SECONDS);
    }
}
