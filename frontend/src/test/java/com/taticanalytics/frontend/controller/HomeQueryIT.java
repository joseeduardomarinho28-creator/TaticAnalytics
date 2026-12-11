package com.taticanalytics.frontend.controller;

import static com.taticanalytics.frontend.text.UiText.text;

import com.taticanalytics.frontend.text.UiText;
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
import java.util.concurrent.ExecutionException;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;

import com.taticanalytics.frontend.app.SceneManager;
import com.taticanalytics.frontend.app.TaticAnalyticsApplication;
import com.taticanalytics.frontend.client.AnalyticsApiClient;
import com.taticanalytics.frontend.client.AnalyticsApiConfig;
import com.taticanalytics.frontend.component.DataStateView;
import com.taticanalytics.frontend.model.TrackedEntitySummary;

import javafx.application.Platform;
import javafx.concurrent.Task;
import javafx.concurrent.Worker;
import javafx.fxml.FXMLLoader;
import javafx.scene.Parent;
import javafx.scene.control.Button;
import javafx.scene.control.ComboBox;
import javafx.scene.control.Label;
import javafx.scene.control.ListView;
import javafx.scene.control.ScrollPane;
import javafx.scene.text.Text;
import javafx.stage.Stage;
import org.junit.jupiter.api.Test;

/** Opt-in integration test that opens a JavaFX window against a local HTTP fixture. */
class HomeQueryIT {
    private static final String BASE_URL = AnalyticsApiConfig.BASE_URL_PROPERTY;
    private static final String REQUEST_TIMEOUT = AnalyticsApiConfig.REQUEST_TIMEOUT_PROPERTY;
    private static final int WAIT_MS = 5000;
    private static final String PROMPT = text("home.players.prompt");
    private static final String LOADING = text("players.loading");
    private static final String EMPTY = text("home.players.empty");
    private static final String INVALID_CONFIG =
            text("api.configuration");
    private static final String CONNECTION_FAILURE = text("api.connection");
    private static final String SERVER_FAILURE =
            text("api.http.serverError", text("api.http.code", 503));
    private static final String RESPONSE_TIMEOUT =
            text("api.timeout.response");
    private static final String HOME_MESSAGE = "#playersState .data-state-message";
    private static final String HOME_RETRY = "#playersState .data-state-retry";
    private static final String STATS_MESSAGE = "#statsState .data-state-message";
    private static final String STATS_RETRY = "#statsState .data-state-retry";
    private static final String STATS_LOADING = text("stats.loading");
    private static final String STATS_INSUFFICIENT =
            text("stats.insufficient");
    private static final String STATS_SPEED_UNAVAILABLE =
            text("stats.speedUnavailable");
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
              {"id":7,"type":"player","team_id":1,"frame_count":2},
              {"id":7,"type":"referee","team_id":null,"frame_count":1},
              {"id":21,"type":"player","team_id":null,"frame_count":4}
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
        SceneManager scenes = new SceneManager(stage) {
            @Override
            public AnalyticsApiClient overviewClient(String matchId) {
                return new OverviewStub(List.of(
                        new TrackedEntitySummary(3, "player", 0, 1),
                        new TrackedEntitySummary(7, "player", 1, 100),
                        new TrackedEntitySummary(21, "player", null, 50)));
            }
        };

        try {
            System.setProperty(REQUEST_TIMEOUT, "30000");
            verifyOfflineStartup(app, stage);
            try (ServerSocket server = new ServerSocket()) {
                server.bind(new InetSocketAddress("127.0.0.1", 0));
                server.setSoTimeout(WAIT_MS);
                usePort(server.getLocalPort());
                verifyRetryAndEmptyResults(stage, scenes, server);
                verifyPlayerNavigation(stage, scenes, server);
                verifyPromptPreservedOnReshow(stage, server);
                verifyCancellationOnClose(stage, server);
                verifyCancellationOnReplacement(stage, scenes, server);
                verifyQueuedCallbacksDiscarded(stage, scenes, server);
                verifyResponseTimeout(stage, server);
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
                assertTrue(button(stage, HOME_RETRY).isVisible());
                button(stage, HOME_RETRY).fire();
                return null;
            });
            awaitStatus(stage, CONNECTION_FAILURE);
            onFx(() -> {
                verifyUnavailable(stage);
                assertTrue(button(stage, HOME_RETRY).isVisible());
                var root = stage.getScene().getRoot();
                root.applyCss();
                root.layout();
                Label status = label(stage, HOME_MESSAGE);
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
            onFx(() -> {
                QueryStateEvidence.capture(stage.getScene(), "home-01-loading");
                return null;
            });
            writeJsonResponse(connection, "503 Service Unavailable", """
                    {"message":"private backend detail"}
                    """);
        }
        awaitStatus(stage, SERVER_FAILURE);
        onFx(() -> {
            verifyUnavailable(stage);
            assertEquals(DataStateView.State.ERROR, homeState(stage).getState());
            QueryStateEvidence.capture(stage.getScene(), "home-02-error");
            assertTrue(button(stage, HOME_RETRY).isVisible());
            button(stage, HOME_RETRY).fire();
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
        AnalyticsApiClient sharedClient = scenes.apiClient();
        var analysisScene = onFx(() -> {
            var scene = stage.getScene();
            assertEquals(DataStateView.State.CONTENT, homeState(stage).getState());
            var home = scene.getRoot();
            home.applyCss();
            ComboBox<TrackedEntitySummary> selector = playerSelector(stage);
            assertFalse(selector.isDisabled());
            assertNull(selector.getValue());
            assertEquals(PROMPT, buttonCellText(selector));
            assertTrue(button(stage, "#analyzeButton").isDisabled());
            assertEquals(List.of(3, 7, 21), selector.getItems().stream().map(TrackedEntitySummary::id).toList());
            assertEquals(text("player.withTeam", text("player.id", 7), text("team.id", 1)), selector.getConverter().toString(selector.getItems().get(1)));
            assertEquals(text("player.withTeam", text("player.id", 21), text("team.unknown")),
                    selector.getConverter().toString(selector.getItems().get(2)));

            selector.getSelectionModel().select(1);
            home.applyCss();
            assertEquals(text("player.withTeam", text("player.id", 7), text("team.id", 1)), buttonCellText(selector));
            QueryStateEvidence.capture(scene, "home-03-content");
            assertFalse(button(stage, "#analyzeButton").isDisabled());
            button(stage, "#analyzeButton").fire();
            assertSame(scene, stage.getScene());
            assertNotSame(home, scene.getRoot());
            assertEquals(text("player.id", 7), label(stage, "#playerLabel").getText());
            return scene;
        });

        verifyPlayerStats(stage, server);

        selectAnalysisPlayer(stage, 7);
        try (Socket outdated = acceptAnalysisStats(server, 7)) {
            onFx(() -> {
                var analysis = analysisScene.getRoot();
                button(stage, "#navHome").fire();
                assertSame(analysisScene, stage.getScene());
                assertNotSame(analysis, analysisScene.getRoot());
                return null;
            });
            assertEquals(-1, outdated.getInputStream().read(), "Leaving the analysis should cancel the pending request");
        }
        try (Socket connection = acceptRequest(server)) {
            verifyLoading(stage);
            writeJsonResponse(connection, "200 OK", MIXED_ENTITIES);
        }
        awaitStatus(stage, "");
        assertSame(sharedClient, scenes.apiClient(),
                "Navigating back to Home should reuse the SceneManager API client");
        onFx(() -> {
            var root = stage.getScene().getRoot();
            root.applyCss();
            ComboBox<TrackedEntitySummary> selector = playerSelector(stage);
            assertNull(selector.getValue());
            assertEquals(PROMPT, buttonCellText(selector));
            assertTrue(button(stage, "#analyzeButton").isDisabled());
            return null;
        });
    }

    private static void verifyPlayerStats(Stage stage, ServerSocket server) throws Exception {
        try (Socket request = acceptAnalysisStats(server, 7)) {
            assertStats(stage, text("value.unavailable"), text("value.unavailable"), STATS_LOADING);
            writeJsonResponse(request, "200 OK", """
                    {"totalDistance":1234.5,"maxSpeed":5,"maxSpeedKmh":21.8}
                    """);
        }
        awaitStats(stage, "");
        assertStats(stage, "1,23 km", "21,8 km/h", "");
        onFx(() -> {
            assertEquals(text("team.id", 1), label(stage, "#teamLabel").getText());
            Label analysisStatus = label(stage, "#statusLabel");
            assertFalse(analysisStatus.isVisible());
            assertFalse(analysisStatus.isManaged());
            return null;
        });
        assertNotTruncatedAtSize(stage, 360, 600, "#distanceValue", "#speedValue");
        assertNotTruncatedAtSize(stage, 300, 600, "#distanceValue", "#speedValue");

        var analysis = onFx(() -> stage.getScene().getRoot());
        selectAnalysisPlayer(stage, 3);
        respondEmptyHeatmap(server, heatmapRoute(3));
        assertStats(stage, text("value.unavailable"), text("value.unavailable"), STATS_INSUFFICIENT);
        // The empty message is drawn over the hidden cards, which keep their space, so the page
        // only needs to scroll below 320 px.
        assertNotTruncatedAtSize(stage, 800, 280, STATS_MESSAGE);

        selectAnalysisPlayer(stage, 21);
        try (Socket request = acceptAnalysisStats(server, 21)) {
            writeJsonResponse(request, "503 Service Unavailable", "{}");
        }
        awaitStats(stage, SERVER_FAILURE);
        assertStats(stage, text("value.unavailable"), text("value.unavailable"), SERVER_FAILURE);
        assertNotTruncatedAtSize(stage, 800, 320, STATS_MESSAGE);
        onFx(() -> {
            assertSame(analysis, stage.getScene().getRoot());
            Button retry = button(stage, STATS_RETRY);
            assertTrue(retry.isVisible());
            retry.fire();
            return null;
        });
        try (Socket request = acceptRequest(server, "/player/21/stats")) {
            writeJsonResponse(request, "200 OK", """
                    {"totalDistance":0,"maxSpeed":null,"maxSpeedKmh":null}
                    """);
        }
        awaitStats(stage, STATS_SPEED_UNAVAILABLE);
        assertStats(stage, "0,00 m", text("value.unavailable"), STATS_SPEED_UNAVAILABLE);
        assertNotTruncatedAtSize(stage, 800, 320, "#statsNote");
        assertNotTruncatedAtSize(stage, 300, 382, "#distanceValue", "#speedValue", "#statsNote");

        selectAnalysisPlayer(stage, 7);
        try (Socket outdated = acceptAnalysisStats(server, 7)) {
            selectAnalysisPlayer(stage, 21);
            assertEquals(-1, outdated.getInputStream().read(), "Changing player should cancel the previous request");
            try (Socket current = acceptAnalysisStats(server, 21)) {
                assertStats(stage, text("value.unavailable"), text("value.unavailable"), STATS_LOADING);
                writeJsonResponse(current, "200 OK", """
                        {"totalDistance":1000,"maxSpeed":0,"maxSpeedKmh":0}
                        """);
            }
        }
        awaitStats(stage, "");
        assertStats(stage, "1000,00 m", "0,0 km/h", "");
        assertNotTruncatedAtSize(stage, 300, 600, "#distanceValue", "#speedValue");
    }

    private static void assertNotTruncatedAtSize(Stage stage, double width, double height, String... labelIds)
            throws Exception {
        double[] previous = onFx(() -> new double[] {
                stage.getWidth(),
                stage.getHeight(),
                stage.getScene().getWidth(),
                stage.getScene().getHeight()
        });
        double chromeWidth = previous[0] - previous[2];
        double chromeHeight = previous[1] - previous[3];
        try {
            resizeScene(stage, width, height, chromeWidth, chromeHeight);
            onFx(() -> {
                Parent root = stage.getScene().getRoot();
                root.applyCss();
                root.layout();
                if (root instanceof ScrollPane scrollPane && scrollPane.getContent() instanceof Parent content) {
                    content.applyCss();
                    content.layout();
                    root.layout();
                }
                assertEquals(width, stage.getScene().getWidth(), 2.0, "Scene should resize to target width");
                assertEquals(height, stage.getScene().getHeight(), 2.0, "Scene should resize to target height");
                for (String id : labelIds) {
                    Label target = label(stage, id);
                    Text rendered = (Text) target.lookup(".text");
                    assertNotNull(rendered, "Expected rendered text node for " + id);
                    assertEquals(target.getText(), rendered.getText(),
                            "Label " + id + " should not be truncated at " + width + "x" + height);
                    assertTrue(target.getHeight() >= target.prefHeight(target.getWidth()) - 1.0,
                            "Label " + id + " should preserve full wrapped height at " + width + "x" + height);
                    assertTrue(target.localToScene(target.getBoundsInLocal()).getMaxX() <= width + 1.0,
                            "Label " + id + " should fit inside narrow viewport at " + width + "x" + height);
                }
                if (height <= 382 && root instanceof ScrollPane scrollPane && scrollPane.getContent() != null) {
                    assertTrue(scrollPane.getContent().getBoundsInLocal().getHeight()
                                    > scrollPane.getViewportBounds().getHeight(),
                            "Short viewport should preserve full content height and enable scrolling");
                    scrollPane.setVvalue(1.0);
                    root.layout();
                    Button back = button(stage, "#navHome");
                    assertTrue(back.getHeight() >= back.prefHeight(-1) - 1.0,
                            "Back button should preserve full height at " + width + "x" + height);
                    scrollPane.setVvalue(0.0);
                }
                return null;
            });
        } finally {
            resizeScene(stage, previous[2], previous[3], chromeWidth, chromeHeight);
        }
    }

    private static void resizeScene(Stage stage, double width, double height, double chromeWidth, double chromeHeight)
            throws Exception {
        CountDownLatch resized = onFx(() -> {
            var scene = stage.getScene();
            CountDownLatch latch = new CountDownLatch(1);
            Runnable check = () -> {
                if (Math.abs(scene.getWidth() - width) <= 2.0 && Math.abs(scene.getHeight() - height) <= 2.0) {
                    latch.countDown();
                }
            };
            scene.widthProperty().addListener((obs, oldVal, newVal) -> check.run());
            scene.heightProperty().addListener((obs, oldVal, newVal) -> check.run());
            stage.setWidth(width + chromeWidth);
            stage.setHeight(height + chromeHeight);
            check.run();
            return latch;
        });
        assertTrue(resized.await(WAIT_MS, TimeUnit.MILLISECONDS),
                () -> "Timed out waiting for scene resize to " + width + "x" + height);
        onFx(() -> {
            stage.getScene().getRoot().applyCss();
            stage.getScene().getRoot().layout();
            return null;
        });
    }

    @SuppressWarnings("unchecked")
    private static void selectAnalysisPlayer(Stage stage, int id) throws Exception {
        onFx(() -> {
            var selector = (ListView<Integer>) stage.getScene().lookup("#playerList");
            selector.getSelectionModel().select(Integer.valueOf(id));
            assertEquals(text("player.id", id), label(stage, "#playerLabel").getText());
            return null;
        });
    }

    private static void assertStats(Stage stage, String distance, String speed, String status) throws Exception {
        onFx(() -> {
            assertEquals(distance, label(stage, "#distanceValue").getText());
            assertEquals(speed, label(stage, "#speedValue").getText());
            assertEquals(status, statsText(stage));
            return null;
        });
    }

    private static DataStateView statsView(Stage stage) {
        return (DataStateView) stage.getScene().lookup("#statsState");
    }

    private static String statsText(Stage stage) {
        return label(stage, statsView(stage).getState() == DataStateView.State.CONTENT ? "#statsNote" : STATS_MESSAGE)
                .getText();
    }

    private static void awaitStats(Stage stage, String expected) throws Exception {
        CountDownLatch matched = onFx(() -> {
            CountDownLatch changed = new CountDownLatch(1);
            if (expected.equals(statsText(stage))) {
                changed.countDown();
            }
            statsView(stage).stateProperty().addListener((observable, oldState, newState) -> {
                if (expected.equals(statsText(stage))) {
                    changed.countDown();
                }
            });
            return changed;
        });
        assertTrue(matched.await(WAIT_MS, TimeUnit.MILLISECONDS),
                () -> "Expected the statistics panel to display: " + expected);
    }

    private static void verifyPromptPreservedOnReshow(Stage stage, ServerSocket server) throws Exception {
        onFx(() -> {
            var root = stage.getScene().getRoot();
            ComboBox<TrackedEntitySummary> selector = playerSelector(stage);
            selector.getSelectionModel().select(1);
            root.applyCss();
            assertEquals(text("player.withTeam", text("player.id", 7), text("team.id", 1)), buttonCellText(selector));
            assertFalse(button(stage, "#analyzeButton").isDisabled());
            stage.hide();
            stage.show();
            return null;
        });
        try (Socket connection = acceptRequest(server)) {
            verifyLoading(stage);
            onFx(() -> {
                stage.getScene().getRoot().applyCss();
                assertEquals(PROMPT, buttonCellText(playerSelector(stage)));
                return null;
            });
            writeJsonResponse(connection, "200 OK", MIXED_ENTITIES);
        }
        awaitStatus(stage, "");
        onFx(() -> {
            var root = stage.getScene().getRoot();
            root.applyCss();
            root.layout();
            ComboBox<TrackedEntitySummary> selector = playerSelector(stage);
            assertNull(selector.getValue());
            assertTrue(button(stage, "#analyzeButton").isDisabled());
            assertTrue(selector.getChildrenUnmodifiable().contains(selector.getButtonCell()),
                    "ComboBox should display its custom buttonCell");
            assertEquals(PROMPT, buttonCellText(selector));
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
                assertEquals(DataStateView.State.LOADING, homeState(stage).getState());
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
            DataStateView oldState = onFx(() -> homeState(stage));
            showHome(scenes);
            assertEquals(-1, request.read(), "Replacing the Home root should end its pending request");

            try (Socket replacement = acceptRequest(server)) {
                verifyLoading(stage);
                writeJsonResponse(replacement, "200 OK", MIXED_ENTITIES);
            }
            awaitStatus(stage, "");
            onFx(() -> {
                assertEquals(DataStateView.State.LOADING, oldState.getState());
                assertEquals(3, playerSelector(stage).getItems().size());
                return null;
            });
        }
    }

    private static void verifyQueuedCallbacksDiscarded(Stage stage, SceneManager scenes, ServerSocket server)
            throws Exception {
        String errorBody = """
                {"message":"private backend detail"}
                """;
        verifyQueuedCallbackDiscarded(stage, scenes, server, "200 OK", MIXED_ENTITIES, true);
        verifyQueuedCallbackDiscarded(stage, scenes, server, "503 Service Unavailable", errorBody, true);
        verifyQueuedCallbackDiscarded(stage, scenes, server, "200 OK", MIXED_ENTITIES, false);
        verifyQueuedCallbackDiscarded(stage, scenes, server, "503 Service Unavailable", errorBody, false);
    }

    private static void verifyQueuedCallbackDiscarded(
            Stage stage,
            SceneManager scenes,
            ServerSocket server,
            String status,
            String body,
            boolean replaceRoot) throws Exception {
        record LoadedHome(
                ComboBox<TrackedEntitySummary> selector,
                DataStateView state,
                Button retryButton,
                Task<List<TrackedEntitySummary>> query) {
        }

        LoadedHome loaded = onFx(() -> {
            FXMLLoader loader = new FXMLLoader(HomeController.class.getResource("/fxml/home.fxml"), UiText.resources());
            Parent root = loader.load();
            HomeController controller = loader.getController();
            controller.setSceneManager(scenes);
            stage.getScene().setRoot(root);
            if (!stage.isShowing()) {
                stage.show();
            }
            Task<List<TrackedEntitySummary>> query = controller.pendingQuery();
            assertNotNull(query, "Showing Home should start a background query");
            root.applyCss();
            return new LoadedHome(
                    playerSelector(stage),
                    homeState(stage),
                    button(stage, HOME_RETRY),
                    query);
        });

        CountDownLatch fxBlocked = new CountDownLatch(1);
        CountDownLatch taskCompleted = new CountDownLatch(1);
        FutureTask<Void> cancelWhileQueued = new FutureTask<>(() -> {
            fxBlocked.countDown();
            assertTrue(taskCompleted.await(WAIT_MS, TimeUnit.MILLISECONDS),
                    "Timed out waiting for background task to enqueue its FX callback");
            if (replaceRoot) {
                scenes.showHome();
            } else {
                stage.close();
            }
            return null;
        });

        try (Socket connection = acceptRequest(server)) {
            Platform.runLater(cancelWhileQueued);
            assertTrue(fxBlocked.await(WAIT_MS, TimeUnit.MILLISECONDS),
                    "Timed out waiting to pause the FX thread");
            writeJsonResponse(connection, status, body);
        } catch (Exception | AssertionError error) {
            taskCompleted.countDown();
            throw error;
        }

        try {
            try {
                loaded.query().get(WAIT_MS, TimeUnit.MILLISECONDS);
                assertTrue(status.startsWith("200"), "Expected non-200 response to fail the task");
            } catch (ExecutionException expected) {
                assertFalse(status.startsWith("200"),
                        "Expected 200 response to succeed: " + expected.getCause());
            }
        } finally {
            taskCompleted.countDown();
        }

        cancelWhileQueued.get(WAIT_MS, TimeUnit.MILLISECONDS);

        if (replaceRoot) {
            try (Socket replacement = acceptRequest(server)) {
                writeJsonResponse(replacement, "200 OK", MIXED_ENTITIES);
            }
            awaitStatus(stage, "");
        }

        Worker.State expectedState = status.startsWith("200") ? Worker.State.SUCCEEDED : Worker.State.FAILED;
        onFx(() -> {
            assertEquals(expectedState, loaded.query().getState(),
                    "The already-queued completion callback should have run on the FX thread");
            assertTrue(loaded.selector().getItems().isEmpty(),
                    "Stale callback should not populate the cancelled Home selector");
            assertEquals(DataStateView.State.LOADING, loaded.state().getState(),
                    "Stale callback should not update the cancelled Home status");
            assertFalse(loaded.retryButton().isVisible(),
                    "Stale callback should not show retry on the cancelled Home");
            return null;
        });
    }

    private static void verifyResponseTimeout(Stage stage, ServerSocket server) throws Exception {
        System.setProperty(REQUEST_TIMEOUT, "800");
        try {
            SceneManager timeoutScenes = new SceneManager(stage);
            showHome(timeoutScenes);
            try (Socket stalled = acceptRequest(server)) {
                awaitStatus(stage, RESPONSE_TIMEOUT);
            }
            onFx(() -> {
                verifyUnavailable(stage);
                assertTrue(button(stage, HOME_RETRY).isVisible());
                button(stage, HOME_RETRY).fire();
                return null;
            });
            try (Socket retry = acceptRequest(server)) {
                writeJsonResponse(retry, "200 OK", MIXED_ENTITIES);
            }
            awaitStatus(stage, "");
            onFx(() -> {
                assertEquals(3, playerSelector(stage).getItems().size());
                assertFalse(button(stage, HOME_RETRY).isVisible());
                return null;
            });
        } finally {
            System.setProperty(REQUEST_TIMEOUT, "30000");
        }
    }

    private static Socket acceptRequest(ServerSocket server) throws IOException {
        return acceptRequest(server, "/players");
    }

    private static Socket acceptRequest(ServerSocket server, String route) throws IOException {
        Socket connection = server.accept();
        try {
            readRequest(connection, route);
            return connection;
        } catch (IOException | RuntimeException | AssertionError error) {
            connection.close();
            throw error;
        }
    }

    private static Socket acceptAnalysisStats(ServerSocket server, int id) throws IOException {
        String stats = "/player/" + id + "/stats";
        String heatmap = heatmapRoute(id);
        Socket first = server.accept();
        try {
            BufferedReader request = requestReader(first);
            String line = request.readLine();
            if (requestLine(heatmap).equals(line)) {
                try (first) {
                    readHeaders(request);
                    writeEmptyHeatmap(first);
                }
                return acceptRequest(server, stats);
            }
            assertEquals(requestLine(stats), line);
            readHeaders(request);
            respondEmptyHeatmap(server, heatmap);
            return first;
        } catch (IOException | RuntimeException | AssertionError error) {
            first.close();
            throw error;
        }
    }

    private static String heatmapRoute(int id) {
        return "/player/" + id + "/heatmap?rows=10&cols=15";
    }

    private static void respondEmptyHeatmap(ServerSocket server, String route) throws IOException {
        try (Socket connection = acceptRequest(server, route)) {
            writeEmptyHeatmap(connection);
        }
    }

    private static void writeEmptyHeatmap(Socket connection) throws IOException {
        String row = "[" + "0,".repeat(14) + "0]";
        String grid = (row + ",").repeat(9) + row;
        writeJsonResponse(connection, "200 OK", "{\"rows\":10,\"cols\":15,\"grid\":[" + grid + "]}");
    }

    private static BufferedReader readRequest(Socket connection) throws IOException {
        return readRequest(connection, "/players");
    }

    private static BufferedReader readRequest(Socket connection, String route) throws IOException {
        BufferedReader request = requestReader(connection);
        assertEquals(requestLine(route), request.readLine());
        readHeaders(request);
        return request;
    }

    private static String requestLine(String route) {
        return "GET /api/v1/analytics" + route + " HTTP/1.1";
    }

    private static BufferedReader requestReader(Socket connection) throws IOException {
        connection.setSoTimeout(WAIT_MS);
        return new BufferedReader(new InputStreamReader(connection.getInputStream(), StandardCharsets.US_ASCII));
    }

    private static void readHeaders(BufferedReader request) throws IOException {
        String header;
        do {
            header = request.readLine();
            assertNotNull(header, "Client should send complete HTTP request headers");
        } while (!header.isEmpty());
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
            assertEquals(LOADING, label(stage, HOME_MESSAGE).getText());
            assertEquals(DataStateView.State.LOADING, homeState(stage).getState());
            verifyUnavailable(stage);
            assertFalse(button(stage, HOME_RETRY).isVisible());
            return null;
        });
    }

    private static void verifyEmpty(Stage stage) throws Exception {
        awaitStatus(stage, EMPTY);
        onFx(() -> {
            verifyUnavailable(stage);
            assertEquals(DataStateView.State.EMPTY, homeState(stage).getState());
            QueryStateEvidence.capture(stage.getScene(), "home-04-empty");
            assertFalse(button(stage, HOME_RETRY).isVisible());
            return null;
        });
    }

    private static void verifyUnavailable(Stage stage) {
        assertTrue(playerSelector(stage).getItems().isEmpty());
        assertTrue(playerSelector(stage).isDisabled());
        assertFalse(homeState(stage).getContent().isVisible());
        assertTrue(button(stage, "#analyzeButton").isDisabled());
    }

    private static void awaitStatus(Stage stage, String expected) throws Exception {
        awaitStatus(stage, HOME_MESSAGE, expected);
    }

    private static void awaitStatus(Stage stage, String selector, String expected) throws Exception {
        CountDownLatch matched = onFx(() -> {
            Label status = label(stage, selector);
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
                () -> "Expected " + selector + " to display: " + expected);
    }

    private static DataStateView homeState(Stage stage) {
        return (DataStateView) stage.getScene().lookup("#playersState");
    }

    @SuppressWarnings("unchecked")
    private static ComboBox<TrackedEntitySummary> playerSelector(Stage stage) {
        return (ComboBox<TrackedEntitySummary>) stage.getScene().lookup("#playerSelector");
    }

    private static String buttonCellText(ComboBox<TrackedEntitySummary> selector) {
        assertNotNull(selector.getButtonCell(), "ComboBox should use a custom buttonCell");
        return selector.getButtonCell().getText();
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
