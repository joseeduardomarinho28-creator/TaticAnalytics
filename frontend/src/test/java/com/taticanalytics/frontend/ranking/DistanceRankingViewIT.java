package com.taticanalytics.frontend.ranking;

import static com.taticanalytics.frontend.text.UiText.text;

import com.taticanalytics.frontend.text.UiText;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.awt.image.BufferedImage;
import java.io.BufferedReader;
import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.io.InputStreamReader;
import java.net.InetAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.net.SocketException;
import java.net.SocketTimeoutException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.Callable;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;
import java.util.function.BooleanSupplier;
import java.util.function.Consumer;
import java.util.logging.Handler;
import java.util.logging.LogRecord;
import java.util.logging.Logger;

import javax.imageio.ImageIO;

import com.taticanalytics.frontend.client.AnalyticsApiClient;
import com.taticanalytics.frontend.client.AnalyticsApiConfig;
import com.taticanalytics.frontend.client.ApiErrorTranslator;
import com.taticanalytics.frontend.component.DataStateView;
import com.taticanalytics.frontend.component.DataStateView.State;
import com.taticanalytics.frontend.concurrent.ApiTasks;
import com.taticanalytics.frontend.model.PlayerStats;
import com.taticanalytics.frontend.model.TrackedEntitySummary;

import javafx.application.Platform;
import javafx.css.PseudoClass;
import javafx.geometry.Bounds;
import javafx.fxml.FXML;
import javafx.fxml.FXMLLoader;
import javafx.scene.Node;
import javafx.scene.Parent;
import javafx.scene.Scene;
import javafx.scene.control.Button;
import javafx.scene.control.Label;
import javafx.scene.control.ProgressBar;
import javafx.scene.control.ScrollPane;
import javafx.scene.control.TableRow;
import javafx.scene.control.TableView;
import javafx.scene.image.PixelReader;
import javafx.scene.image.WritableImage;
import javafx.scene.layout.StackPane;
import javafx.stage.Stage;
import org.junit.jupiter.api.Test;

/**
 * Opt-in test that opens a JavaFX window and answers its requests from a loopback server.
 * Set {@code -Dta99.snapshot-dir=<directory>} to also save images of the component.
 */
class DistanceRankingViewIT {
    private static final String BASE_URL = AnalyticsApiConfig.BASE_URL_PROPERTY;
    private static final String REQUEST_TIMEOUT = AnalyticsApiConfig.REQUEST_TIMEOUT_PROPERTY;
    private static final String SNAPSHOT_DIR = "ta99.snapshot-dir";
    private static final int WAIT_MS = 5000;
    private static final int QUIET_MS = 500;
    private static final String REPEAT = text("ranking.repeatHint", text("ranking.load"));
    private static final String LIST_PATH = "/api/v1/analytics/players";
    private static final String PLAYERS = """
            [{"id":0,"type":"ball","team_id":null,"frame_count":30},
             {"id":1,"type":"player","team_id":1,"frame_count":30},
             {"id":2,"type":"player","team_id":2,"frame_count":30},
             {"id":3,"type":"player","team_id":null,"frame_count":30},
             {"id":4,"type":"player","team_id":1,"frame_count":30},
             {"id":5,"type":"player","team_id":2,"frame_count":1},
             {"id":6,"type":"player","team_id":1,"frame_count":30}]
            """;

    /** One record for each failure the application logs through {@link ApiErrorTranslator#report}. */
    private static final List<LogRecord> LOGGED = new CopyOnWriteArrayList<>();

    @Test
    void loadsTheRankingWithoutBlockingAndCancelsPendingRequests() throws Exception {
        String previousBaseUrl = System.getProperty(BASE_URL);
        String previousTimeout = System.getProperty(REQUEST_TIMEOUT);
        CountDownLatch started = new CountDownLatch(1);
        Platform.startup(() -> {
            Platform.setImplicitExit(false);
            started.countDown();
        });
        assertTrue(started.await(WAIT_MS, TimeUnit.MILLISECONDS));
        Stage stage = onFx(Stage::new);
        Logger logger = Logger.getLogger(ApiErrorTranslator.class.getName());
        Handler recorder = new Handler() {
            @Override
            public void publish(LogRecord record) {
                LOGGED.add(record);
            }

            @Override
            public void flush() {
            }

            @Override
            public void close() {
            }
        };
        logger.addHandler(recorder);

        try (ServerSocket server = new ServerSocket(0, 50, InetAddress.getLoopbackAddress())) {
            System.setProperty(BASE_URL,
                    "http://" + InetAddress.getLoopbackAddress().getHostAddress() + ":" + server.getLocalPort());
            System.setProperty(REQUEST_TIMEOUT, "30000");

            verifyRanking(stage, server);
            verifyUnconfirmedZeroGetsNoPodiumOrPosition(stage, server);
            verifyEmptyAndListFailure(stage, server);
            verifyTotalStatisticsFailureKeepsTheRows(stage, server);
            verifyUnavailableMatchAfterEarlierStatsFailureAbortsRemainingRequests(stage, server);
            verifySmallScene(stage, server, 200);
            verifySmallScene(stage, server, 300);
            LOGGED.clear();
            verifyCancellation(stage, server, "the cancel button",
                    view -> button(view, "#cancelButton").fire(), text("ranking.cancelled"));
            verifyCancellation(stage, server, "closing the window",
                    view -> stage.close(), text("ranking.idle"));
            verifyCancellation(stage, server, "removing the component",
                    view -> stage.getScene().setRoot(new StackPane()), text("ranking.idle"));
            verifyCancellation(stage, server, "hiding the attached component",
                    view -> {
                        view.setVisible(false);
                        view.setManaged(false);
                    }, text("ranking.idle"));
            verifyAncestorHideCancellation(stage, server);
            verifyHideDiscardsQueuedCallbacksAndReloadsPredictably(stage);
            verifyFxIncludeHideAndReloadOverHttp(stage, server);
            assertTrue(LOGGED.isEmpty(), "Cancelled and discarded calls must not be logged");
        } finally {
            logger.removeHandler(recorder);
            try {
                onFx(() -> {
                    stage.close();
                    ApiTasks.shutdown();
                    Platform.exit();
                    return null;
                });
            } finally {
                restoreProperty(BASE_URL, previousBaseUrl);
                restoreProperty(REQUEST_TIMEOUT, previousTimeout);
            }
        }
    }

    private static void verifyRanking(Stage stage, ServerSocket server) throws Exception {
        Parent view = show(stage);
        fire(view, "#loadButton");

        try (Request list = accept(server, LIST_PATH)) {
            onFx(() -> {
                assertEquals(text("players.loading"), status(view));
                assertState(view, State.LOADING, text("players.loading"));
                assertFalse(view.lookup(".data-state-indicator").isVisible(), "The progress bar replaces the spinner");
                assertTrue(button(view, "#loadButton").isDisabled());
                return null;
            });
            list.respond("200 OK", PLAYERS);
        }
        awaitStatus(view, text("ranking.progress", 0, 5));
        onFx(() -> {
            assertState(view, State.LOADING, text("ranking.progress", 0, 5));
            return null;
        });

        List<Request> window = new ArrayList<>(List.of(accept(server), accept(server)));
        assertNoRequest(server);
        snapshot(view, "loading.png");

        int completed = 0;
        while (!window.isEmpty()) {
            try (Request request = window.remove(0)) {
                respondWithStats(request);
            }
            completed++;
            if (completed < 5) {
                awaitStatus(view, text("ranking.progress", completed, 5));
                double expected = completed / 5.0;
                assertEquals(expected, onFx(() -> ((ProgressBar) view.lookup("#progressBar")).getProgress()), 1e-9);
            }
            if (completed + window.size() < 5) {
                window.add(accept(server));
            }
        }

        await(view, () -> !button(view, "#loadButton").isDisabled(), "load button enabled");
        onFx(() -> {
            view.applyCss();
            view.layout();
            TableView<RankingEntry> table = table(view);
            assertEquals(List.of(2, 1, 3, 4, 6, 5),
                    table.getItems().stream().map(RankingEntry::playerId).toList());
            assertEquals(List.of(1, 2, 3, 0, 0, 0),
                    table.getItems().stream().map(RankingEntry::position).toList());
            assertEquals(text("ranking.partial") + text("ranking.failureSummary", 1, 5, text("ranking.note.unconfirmed", 1), text("ranking.note.insufficient", 1),
                        text("api.http.serverError", text("api.http.code", 500)), REPEAT), status(view));
            assertTrue(hasRowState(view, 2, "first"));
            assertTrue(hasRowState(view, 1, "second"));
            assertTrue(hasRowState(view, 3, "third"));
            assertContentState(view);
            assertEquals(1, LOGGED.size(), "A partial failure is logged once");
            for (String state : List.of("first", "second", "third")) {
                assertFalse(hasRowState(view, 4, state));
                assertFalse(hasRowState(view, 5, state));
                assertFalse(hasRowState(view, 6, state));
            }
            assertEquals(text("value.unavailable"), table.getColumns().get(0).getCellData(3));
            assertEquals("0,00 m", table.getColumns().get(3).getCellData(3));
            assertEquals(text("ranking.status.unconfirmedZero"), table.getColumns().get(5).getCellData(3));
            assertEquals(text("table.team.unknown"), table.getColumns().get(2).getCellData(2));
            assertEquals(text("ranking.status.failed"), table.getColumns().get(5).getCellData(4));
            assertEquals(text("ranking.status.insufficient"), table.getColumns().get(5).getCellData(5));
            return null;
        });
        snapshot(view, "ranking.png");
    }

    private static void verifyUnconfirmedZeroGetsNoPodiumOrPosition(Stage stage, ServerSocket server) throws Exception {
        String mixedPlayers = """
                [{"id":10,"type":"player","team_id":1,"frame_count":2},
                 {"id":11,"type":"player","team_id":1,"frame_count":2},
                 {"id":1,"type":"player","team_id":2,"frame_count":2},
                 {"id":2,"type":"player","team_id":2,"frame_count":2},
                 {"id":3,"type":"player","team_id":2,"frame_count":1}]
                """;
        Parent view = show(stage);
        fire(view, "#loadButton");
        try (Request list = accept(server, LIST_PATH)) {
            list.respond("200 OK", mixedPlayers);
        }
        answerAll(server, 4, Map.of(
                "/api/v1/analytics/player/10/stats", 12.0,
                "/api/v1/analytics/player/11/stats", 5.0,
                "/api/v1/analytics/player/1/stats", 0.0,
                "/api/v1/analytics/player/2/stats", 0.0));
        await(view, () -> !button(view, "#loadButton").isDisabled(), "mixed zero load finished");
        onFx(() -> {
            view.applyCss();
            view.layout();
            TableView<RankingEntry> table = table(view);
            assertEquals(List.of(10, 11, 1, 2, 3),
                    table.getItems().stream().map(RankingEntry::playerId).toList());
            assertEquals(List.of(1, 2, 0, 0, 0),
                    table.getItems().stream().map(RankingEntry::position).toList());
            assertTrue(hasRowState(view, 10, "first"));
            assertTrue(hasRowState(view, 11, "second"));
            for (String state : List.of("first", "second", "third")) {
                assertFalse(hasRowState(view, 1, state));
                assertFalse(hasRowState(view, 2, state));
                assertFalse(hasRowState(view, 3, state));
            }
            assertEquals("0,00 m", table.getColumns().get(3).getCellData(2));
            assertEquals(text("ranking.status.unconfirmedZero"), table.getColumns().get(5).getCellData(2));
            assertEquals("0,00 m", table.getColumns().get(3).getCellData(3));
            assertEquals(text("ranking.status.unconfirmedZero"), table.getColumns().get(5).getCellData(3));
            assertEquals(text("value.unavailable"), table.getColumns().get(3).getCellData(4));
            assertEquals(text("ranking.status.insufficient"), table.getColumns().get(5).getCellData(4));
            assertEquals(text("ranking.loaded", 2) + text("ranking.note.unconfirmed", 2) + text("ranking.note.insufficient", 1), status(view));
            return null;
        });

        String onlyZerosPlayers = """
                [{"id":1,"type":"player","team_id":1,"frame_count":2},
                 {"id":2,"type":"player","team_id":2,"frame_count":2},
                 {"id":3,"type":"player","team_id":2,"frame_count":1}]
                """;
        fire(view, "#loadButton");
        try (Request list = accept(server, LIST_PATH)) {
            list.respond("200 OK", onlyZerosPlayers);
        }
        answerAll(server, 2, Map.of(
                "/api/v1/analytics/player/1/stats", 0.0,
                "/api/v1/analytics/player/2/stats", 0.0));
        await(view, () -> !button(view, "#loadButton").isDisabled(), "all-zero load finished");
        onFx(() -> {
            view.applyCss();
            view.layout();
            TableView<RankingEntry> table = table(view);
            assertEquals(List.of(0, 0, 0),
                    table.getItems().stream().map(RankingEntry::position).toList());
            for (int id : List.of(1, 2, 3)) {
                for (String state : List.of("first", "second", "third")) {
                    assertFalse(hasRowState(view, id, state));
                }
            }
            assertEquals(text("ranking.empty.unconfirmed") + text("ranking.note.unconfirmed", 2) + text("ranking.note.insufficient", 1), status(view));
            return null;
        });
    }

    private static void answerAll(ServerSocket server, int count, Map<String, Double> distances) throws IOException {
        for (int index = 0; index < count; index++) {
            try (Request request = accept(server)) {
                Double distance = distances.get(request.path);
                assertNotNull(distance, "Unexpected request: " + request.path);
                request.respond("200 OK", "{\"totalDistance\":" + distance + ",\"maxSpeed\":null,\"maxSpeedKmh\":null}");
            }
        }
    }

    private static void respondWithStats(Request request) throws IOException {
        if (request.path.endsWith("/player/6/stats")) {
            request.respond("500 Internal Server Error", """
                    {"message":"private backend detail"}
                    """);
            return;
        }
        double distance = switch (request.path) {
            case "/api/v1/analytics/player/1/stats" -> 812.4;
            case "/api/v1/analytics/player/2/stats" -> 1530.25;
            case "/api/v1/analytics/player/3/stats" -> 40.0;
            case "/api/v1/analytics/player/4/stats" -> 0.0;
            default -> throw new AssertionError("Unexpected request: " + request.path);
        };
        request.respond("200 OK", "{\"totalDistance\":" + distance + ",\"maxSpeed\":null,\"maxSpeedKmh\":null}");
    }

    private static void verifyEmptyAndListFailure(Stage stage, ServerSocket server) throws Exception {
        Parent view = show(stage);
        onFx(() -> {
            assertContentState(view);
            return null;
        });
        snapshot(view, "idle.png");
        fire(view, "#loadButton");
        try (Request list = accept(server, LIST_PATH)) {
            list.respond("200 OK", "[]");
        }
        awaitStatus(view, text("ranking.empty.players"));
        onFx(() -> {
            assertState(view, State.EMPTY, text("ranking.empty.players"));
            assertFalse(retry(view).isVisible());
            return null;
        });
        snapshot(view, "empty.png");
        assertTrue(onFx(() -> table(view).getItems().isEmpty()));

        LOGGED.clear();
        String failure = text("api.http.serverError", text("api.http.code", 503));
        fire(view, "#loadButton");
        try (Request list = accept(server, LIST_PATH)) {
            list.respond("503 Service Unavailable", "{}");
        }
        awaitStatus(view, failure);
        onFx(() -> {
            assertState(view, State.ERROR, failure);
            assertTrue(retry(view).isVisible());
            assertTrue(!button(view, "#loadButton").isDisabled());
            assertTrue(button(view, "#cancelButton").isDisabled());
            assertEquals(1, LOGGED.size(), "The list failure is logged once");
            return null;
        });
        snapshot(view, "failure.png");

        double chrome = onFx(() -> stage.getWidth() - stage.getScene().getWidth());
        onFx(() -> {
            stage.setWidth(300 + chrome);
            return null;
        });
        await(view, () -> Math.abs(stage.getScene().getWidth() - 300) <= 1, "narrow window");
        onFx(() -> {
            view.applyCss();
            view.layout();
            for (Node node : List.of(retry(view), view.lookup(".data-state-message"), button(view, "#loadButton"))) {
                Bounds bounds = node.localToScene(node.getBoundsInLocal());
                assertTrue(bounds.getMinX() >= 0 && bounds.getMaxX() <= 301
                        && bounds.getMaxY() <= stage.getScene().getHeight(), node + " " + bounds);
            }
            return null;
        });
        snapshot(view, "failure-narrow.png");

        onFx(() -> {
            retry(view).requestFocus();
            retry(view).fire();
            assertState(view, State.LOADING, text("players.loading"));
            assertSame(view.lookup("#rankingState"), view.getScene().getFocusOwner(), "Focus stays in the panel");
            return null;
        });
        try (Request list = accept(server, LIST_PATH)) {
            assertNoRequest(server);
            list.respond("200 OK", "[{\"id\":7,\"type\":\"player\",\"team_id\":1,\"frame_count\":4}]");
        }
        answerAll(server, 1, Map.of("/api/v1/analytics/player/7/stats", 42.5));
        await(view, () -> !button(view, "#loadButton").isDisabled(), "retry finished");
        assertNoRequest(server);
        onFx(() -> {
            assertContentState(view);
            assertEquals(text("ranking.loaded", 1), status(view));
            assertEquals(1, LOGGED.size(), "A successful retry logs nothing");
            return null;
        });
        snapshot(view, "retry.png");
    }

    private static void verifyTotalStatisticsFailureKeepsTheRows(Stage stage, ServerSocket server) throws Exception {
        LOGGED.clear();
        Parent view = show(stage);
        fire(view, "#loadButton");
        try (Request list = accept(server, LIST_PATH)) {
            list.respond("200 OK", """
                    [{"id":1,"type":"player","team_id":1,"frame_count":2},
                     {"id":2,"type":"player","team_id":2,"frame_count":2}]
                    """);
        }
        for (int index = 0; index < 2; index++) {
            try (Request request = accept(server)) {
                request.respond("503 Service Unavailable", "{}");
            }
        }
        await(view, () -> !button(view, "#loadButton").isDisabled(), "failed statistics settled");
        onFx(() -> {
            assertContentState(view);
            assertEquals(2, table(view).getItems().size());
            assertTrue(status(view).startsWith((text("ranking.failed") + text("ranking.failureSummary", 2, 2, "", "", "", "")).stripTrailing()));
            assertTrue(status(view).endsWith(REPEAT));
            assertEquals(List.of(0, 0), table(view).getItems().stream().map(RankingEntry::position).toList());
            assertEquals(List.of(RankingEntry.Status.LOAD_FAILED, RankingEntry.Status.LOAD_FAILED),
                    table(view).getItems().stream().map(RankingEntry::status).toList());
            assertEquals(1, LOGGED.size(), "Only the first failure is logged");
            return null;
        });
        snapshot(view, "all-statistics-failed.png");

        // The button named by the status repeats the whole load, starting with the list.
        fire(view, "#loadButton");
        try (Request list = accept(server, LIST_PATH)) {
            list.respond("200 OK", "[{\"id\":7,\"type\":\"player\",\"team_id\":1,\"frame_count\":4}]");
        }
        answerAll(server, 1, Map.of("/api/v1/analytics/player/7/stats", 42.5));
        await(view, () -> !button(view, "#loadButton").isDisabled(), "repeated load finished");
        onFx(() -> {
            assertEquals(text("ranking.loaded", 1), status(view));
            return null;
        });
    }

    private static void verifyUnavailableMatchAfterEarlierStatsFailureAbortsRemainingRequests(
            Stage stage, ServerSocket server) throws Exception {
        LOGGED.clear();
        String matchId = "d397f39a-cf9c-4f65-b376-96ce5d0bbfc8";
        String baseUrl = "http://" + InetAddress.getLoopbackAddress().getHostAddress() + ":" + server.getLocalPort();
        AnalyticsApiClient matchClient = new AnalyticsApiClient(AnalyticsApiConfig.of(baseUrl)).forMatch(matchId);

        Parent view = onFx(() -> {
            FXMLLoader loader = new FXMLLoader(
                    DistanceRankingViewIT.class.getResource("/fxml/ranking/distance-ranking.fxml"), UiText.resources());
            Parent loaded = loader.load();
            DistanceRankingController controller = loader.getController();
            controller.setApiClient(matchClient);
            stage.setScene(new Scene(loaded, 800, 600));
            stage.show();
            return loaded;
        });
        fire(view, "#loadButton");
        try (Request list = accept(server, LIST_PATH + "?matchId=" + matchId)) {
            list.respond("200 OK", """
                    [{"id":1,"type":"player","team_id":1,"frame_count":4},
                     {"id":2,"type":"player","team_id":2,"frame_count":4},
                     {"id":3,"type":"player","team_id":1,"frame_count":4},
                     {"id":4,"type":"player","team_id":2,"frame_count":4}]
                    """);
        }
        try (Request first = accept(server); Request second = accept(server)) {
            assertTrue(first.path.contains("matchId=" + matchId), first.path);
            assertTrue(second.path.contains("matchId=" + matchId), second.path);
            first.respond("503 Service Unavailable", "{}");
            try (Request third = accept(server)) {
                assertTrue(third.path.contains("matchId=" + matchId), third.path);
                second.respond("404 Not Found", "{}");
                third.assertClosedByClient("unavailable match 404 on statistics");
            }
        }
        assertNoRequest(server);
        awaitStatus(view, text("match.unavailable"));
        onFx(() -> {
            assertState(view, State.ERROR, text("match.unavailable"));
            assertFalse(retry(view).isVisible());
            assertTrue(button(view, "#loadButton").isDisabled());
            assertTrue(button(view, "#cancelButton").isDisabled());
            assertTrue(table(view).getItems().isEmpty());
            assertEquals(1, LOGGED.size(), "Unavailable match is logged once");
            return null;
        });
    }

    /** A failed list in a 300 px wide scene: the retry needs no manual scrolling and the note is reachable. */
    private static void verifySmallScene(Stage stage, ServerSocket server, int height) throws Exception {
        Parent view = onFx(() -> {
            Parent loaded = FXMLLoader.load(
                    DistanceRankingViewIT.class.getResource("/fxml/ranking/distance-ranking.fxml"), UiText.resources());
            // A visible stage keeps its size when the scene is replaced, so size it anew.
            stage.hide();
            stage.setScene(new Scene(loaded, 300, height));
            stage.sizeToScene();
            stage.show();
            return loaded;
        });
        await(view, () -> Math.abs(stage.getScene().getWidth() - 300) <= 1
                && Math.abs(stage.getScene().getHeight() - height) <= 1, "300x" + height + " window");
        fire(view, "#loadButton");
        try (Request list = accept(server, LIST_PATH)) {
            list.respond("503 Service Unavailable", "{}");
        }
        await(view, () -> !button(view, "#loadButton").isDisabled(), "list failure at 300x" + height);
        // The reveal runs after a layout pulse.
        await(view, () -> isInsideScene(retry(view)), "retry visible at 300x" + height);
        assertNoRequest(server);
        snapshot(view, "failure-300x" + height + ".png");
        onFx(() -> {
            view.applyCss();
            view.layout();
            assertState(view, State.ERROR,
                    text("api.http.serverError", text("api.http.code", 503)));
            assertInsideScene(retry(view));
            assertInsideScene(view.lookup(".data-state-message"));
            assertInsideScene(button(view, "#loadButton"));
            ScrollPane scroll = (ScrollPane) view;
            if (height >= 300) {
                assertEquals(0, scroll.getVvalue(), 1e-9);
                assertInsideScene(view.lookup(".ranking-note"));
            } else {
                scroll.setVvalue(scroll.getVmax());
                view.layout();
                assertInsideScene(view.lookup(".ranking-note"));
            }
            return null;
        });
        snapshot(view, "failure-300x" + height + "-end.png");

        onFx(() -> {
            retry(view).fire();
            assertEquals(0, ((ScrollPane) view).getVvalue(), 1e-9, "A new load starts at the top");
            return null;
        });
        try (Request list = accept(server, LIST_PATH)) {
            list.respond("200 OK", "[]");
        }
        await(view, () -> !button(view, "#loadButton").isDisabled(), "retry at 300x" + height);
    }

    private static void assertInsideScene(Node node) {
        assertTrue(isInsideScene(node), node + " " + node.localToScene(node.getBoundsInLocal())
                + " in " + node.getScene().getWidth() + "x" + node.getScene().getHeight());
    }

    private static boolean isInsideScene(Node node) {
        Bounds bounds = node.localToScene(node.getBoundsInLocal());
        Scene scene = node.getScene();
        return bounds.getMinX() >= 0 && bounds.getMaxX() <= scene.getWidth() + 1
                && bounds.getMinY() >= 0 && bounds.getMaxY() <= scene.getHeight() + 0.5;
    }

    private static void verifyCancellation(Stage stage, ServerSocket server, String action,
            Consumer<Parent> leave, String expectedStatus) throws Exception {
        Parent view = show(stage);
        fire(view, "#loadButton");
        try (Request list = accept(server, LIST_PATH)) {
            list.respond("200 OK", PLAYERS);
        }
        try (Request first = accept(server); Request second = accept(server)) {
            onFx(() -> {
                leave.accept(view);
                return null;
            });
            first.assertClosedByClient(action);
            second.assertClosedByClient(action);
        }
        assertNoRequest(server);
        onFx(() -> {
            assertEquals(expectedStatus, status(view));
            assertTrue(!button(view, "#loadButton").isDisabled());
            assertTrue(button(view, "#cancelButton").isDisabled());
            assertTrue(table(view).getItems().isEmpty());
            assertContentState(view);
            return null;
        });
    }

    private static void verifyAncestorHideCancellation(Stage stage, ServerSocket server) throws Exception {
        StackPane container = onFx(() -> {
            Parent view = FXMLLoader.load(
                    DistanceRankingViewIT.class.getResource("/fxml/ranking/distance-ranking.fxml"), UiText.resources());
            StackPane wrapper = new StackPane(view);
            stage.setScene(new Scene(new StackPane(wrapper), 800, 600));
            stage.show();
            return wrapper;
        });
        Parent view = (Parent) container.getChildren().get(0);
        fire(view, "#loadButton");
        try (Request list = accept(server, LIST_PATH)) {
            list.respond("200 OK", PLAYERS);
        }
        try (Request first = accept(server); Request second = accept(server)) {
            onFx(() -> {
                container.setVisible(false);
                container.setManaged(false);
                return null;
            });
            first.assertClosedByClient("hiding an ancestor container");
            second.assertClosedByClient("hiding an ancestor container");
        }
        assertNoRequest(server);
        onFx(() -> {
            assertEquals(text("ranking.idle"), status(view));
            assertFalse(button(view, "#loadButton").isDisabled());
            assertTrue(button(view, "#cancelButton").isDisabled());
            assertTrue(table(view).getItems().isEmpty());
            return null;
        });
    }

    private static void verifyHideDiscardsQueuedCallbacksAndReloadsPredictably(Stage stage) throws Exception {
        FakeSource source = new FakeSource();
        source.entities = List.of(
                new TrackedEntitySummary(1, "player", 1, 5),
                new TrackedEntitySummary(2, "player", 2, 5),
                new TrackedEntitySummary(3, "player", 2, 2));
        source.distances.putAll(Map.of(1, 20.0, 2, 10.0, 3, 0.0));
        ManualRunner runner = new ManualRunner();

        onFx(() -> {
            FXMLLoader loader = new FXMLLoader(
                    DistanceRankingViewIT.class.getResource("/fxml/ranking/distance-ranking.fxml"), UiText.resources());
            loader.setControllerFactory(type -> new DistanceRankingController(source, runner));
            Parent view = loader.load();
            DistanceRankingController controller = loader.getController();
            StackPane container = new StackPane(view);
            stage.setScene(new Scene(new StackPane(container), 800, 600));
            stage.show();

            controller.load();
            ManualCall listCall = runner.calls.get(0);
            listCall.complete();
            assertEquals(3, runner.calls.size());
            ManualCall firstStats = runner.calls.get(1);
            ManualCall secondStats = runner.calls.get(2);

            // Hide the attached component itself while two requests are in flight.
            view.setVisible(false);
            view.setManaged(false);

            assertTrue(firstStats.cancelled);
            assertTrue(secondStats.cancelled);
            assertEquals(text("ranking.idle"), status(view));
            assertFalse(button(view, "#loadButton").isDisabled());
            assertTrue(button(view, "#cancelButton").isDisabled());
            assertFalse(view.lookup("#progressBar").isVisible());

            // Simulate callbacks that were already queued on the FX thread before hide.
            firstStats.complete();
            secondStats.complete();
            listCall.complete();
            assertEquals(3, runner.calls.size(), "Discarded callbacks must not queue new calls");
            assertTrue(table(view).getItems().isEmpty());
            assertEquals(text("ranking.idle"), status(view));

            // Show again: stays idle until explicitly loaded, then reloads cleanly.
            view.setVisible(true);
            view.setManaged(true);
            assertEquals(3, runner.calls.size());
            assertEquals(text("ranking.idle"), status(view));

            controller.load();
            runner.completePending();
            assertEquals(List.of(1, 2, 3),
                    table(view).getItems().stream().map(RankingEntry::playerId).toList());
            assertEquals(List.of(1, 2, 0),
                    table(view).getItems().stream().map(RankingEntry::position).toList());

            controller.load();
            ManualCall queuedList = runner.calls.get(runner.calls.size() - 1);
            controller.cancel();
            source.listFailure = new IllegalStateException("queued list failure");
            queuedList.complete();
            assertContentState(view);
            assertEquals(text("ranking.cancelled"), status(view));
            source.listFailure = null;
            controller.load();
            runner.completePending();

            // Hiding an idle component preserves already-loaded rows when shown again.
            container.setVisible(false);
            container.setVisible(true);
            assertEquals(List.of(1, 2, 3),
                    table(view).getItems().stream().map(RankingEntry::playerId).toList());
            return null;
        });
    }

    private static void verifyFxIncludeHideAndReloadOverHttp(Stage stage, ServerSocket server) throws Exception {
        String hostFxml = """
                <?xml version="1.0" encoding="UTF-8"?>
                <?import javafx.scene.layout.StackPane?>
                <StackPane xmlns="http://javafx.com/javafx/21" xmlns:fx="http://javafx.com/fxml/1"
                           fx:controller="com.taticanalytics.frontend.ranking.DistanceRankingViewIT$IncludeHost">
                    <fx:include fx:id="ranking" source="/fxml/ranking/distance-ranking.fxml"/>
                </StackPane>
                """;
        IncludeHost host = onFx(() -> {
            FXMLLoader loader = new FXMLLoader(null, UiText.resources());
            Parent root = loader.load(new ByteArrayInputStream(hostFxml.getBytes(StandardCharsets.UTF_8)));
            IncludeHost controller = loader.getController();
            stage.setScene(new Scene(root, 800, 600));
            stage.show();
            return controller;
        });

        onFx(() -> {
            assertNotNull(host.ranking);
            assertNotNull(host.rankingController);
            host.rankingController.load();
            return null;
        });
        try (Request list = accept(server, LIST_PATH)) {
            list.respond("200 OK", PLAYERS);
        }
        try (Request first = accept(server); Request second = accept(server)) {
            onFx(() -> {
                host.ranking.setVisible(false);
                host.ranking.setManaged(false);
                return null;
            });
            first.assertClosedByClient("hiding an fx:include component");
            second.assertClosedByClient("hiding an fx:include component");
        }
        assertNoRequest(server);
        onFx(() -> {
            assertEquals(text("ranking.idle"), status(host.ranking));
            assertFalse(button(host.ranking, "#loadButton").isDisabled());
            assertTrue(button(host.ranking, "#cancelButton").isDisabled());
            host.ranking.setVisible(true);
            host.ranking.setManaged(true);
            host.rankingController.load();
            return null;
        });
        try (Request list = accept(server, LIST_PATH)) {
            list.respond("200 OK", "[{\"id\":7,\"type\":\"player\",\"team_id\":1,\"frame_count\":4}]");
        }
        answerAll(server, 1, Map.of("/api/v1/analytics/player/7/stats", 42.5));
        await(host.ranking, () -> !button(host.ranking, "#loadButton").isDisabled(), "fx:include reload finished");
        onFx(() -> {
            assertEquals(List.of(7), table(host.ranking).getItems().stream().map(RankingEntry::playerId).toList());
            assertEquals(List.of(1), table(host.ranking).getItems().stream().map(RankingEntry::position).toList());
            assertEquals(text("ranking.loaded", 1), status(host.ranking));
            return null;
        });
    }

    public static final class IncludeHost {
        @FXML
        private Parent ranking;
        @FXML
        private DistanceRankingController rankingController;
    }

    private static final class FakeSource implements RankingLoader.PlayerSource {
        private List<TrackedEntitySummary> entities = List.of();
        private final Map<Integer, Double> distances = new HashMap<>();
        private RuntimeException listFailure;

        @Override
        public List<TrackedEntitySummary> listEntities() {
            if (listFailure != null) {
                throw listFailure;
            }
            return entities;
        }

        @Override
        public PlayerStats getPlayerStats(int playerId) {
            return new PlayerStats(distances.get(playerId), null, null);
        }
    }

    private static final class ManualRunner implements RankingLoader.CallRunner {
        private final List<ManualCall> calls = new ArrayList<>();

        @Override
        public <T> Runnable submit(Callable<T> action, Consumer<? super T> onSuccess,
                Consumer<? super Throwable> onFailure) {
            ManualCall call = new ManualCall();
            call.delivery = () -> {
                T value;
                try {
                    value = action.call();
                } catch (Exception error) {
                    onFailure.accept(error);
                    return;
                }
                onSuccess.accept(value);
            };
            calls.add(call);
            return () -> call.cancelled = true;
        }

        private void completePending() {
            for (int index = 0; index < calls.size(); index++) {
                ManualCall call = calls.get(index);
                if (!call.settled && !call.cancelled) {
                    call.complete();
                }
            }
        }
    }

    private static final class ManualCall {
        private Runnable delivery;
        private boolean settled;
        private boolean cancelled;

        private void complete() {
            settled = true;
            delivery.run();
        }
    }

    private static Parent show(Stage stage) throws Exception {
        return onFx(() -> {
            Parent view = FXMLLoader.load(
                    DistanceRankingViewIT.class.getResource("/fxml/ranking/distance-ranking.fxml"), UiText.resources());
            stage.setScene(new Scene(view, 800, 600));
            stage.show();
            return view;
        });
    }

    private static Request accept(ServerSocket server, String expectedPath) throws IOException {
        Request request = accept(server);
        assertEquals(expectedPath, request.path);
        return request;
    }

    private static Request accept(ServerSocket server) throws IOException {
        server.setSoTimeout(WAIT_MS);
        Socket socket = server.accept();
        socket.setSoTimeout(WAIT_MS);
        BufferedReader reader =
                new BufferedReader(new InputStreamReader(socket.getInputStream(), StandardCharsets.US_ASCII));
        String[] requestLine = reader.readLine().split(" ");
        String header;
        do {
            header = reader.readLine();
        } while (header != null && !header.isEmpty());
        return new Request(socket, reader, requestLine[1]);
    }

    private static void assertNoRequest(ServerSocket server) throws IOException {
        server.setSoTimeout(QUIET_MS);
        try (Socket unexpected = server.accept()) {
            throw new AssertionError("No further request was expected");
        } catch (SocketTimeoutException expected) {
            // Nothing arrived, as intended.
        }
    }

    private record Request(Socket socket, BufferedReader reader, String path) implements AutoCloseable {

        private void respond(String status, String json) throws IOException {
            byte[] body = json.getBytes(StandardCharsets.UTF_8);
            String headers = "HTTP/1.1 " + status + "\r\nContent-Type: application/json\r\nContent-Length: "
                    + body.length + "\r\nConnection: close\r\n\r\n";
            socket.getOutputStream().write(headers.getBytes(StandardCharsets.US_ASCII));
            socket.getOutputStream().write(body);
        }

        private void assertClosedByClient(String action) throws IOException {
            try {
                assertEquals(-1, reader.read(), "Client should disconnect after " + action);
            } catch (SocketException reset) {
                // A reset also proves that the client gave up on the request.
            }
        }

        @Override
        public void close() throws IOException {
            socket.close();
        }
    }

    private static boolean hasRowState(Parent view, int playerId, String state) {
        PseudoClass pseudoClass = PseudoClass.getPseudoClass(state);
        return view.lookupAll(".table-row-cell").stream()
                .map(node -> (TableRow<?>) node)
                .filter(row -> row.getItem() instanceof RankingEntry entry && entry.playerId() == playerId)
                .findFirst()
                .orElseThrow()
                .getPseudoClassStates()
                .contains(pseudoClass);
    }

    private static void snapshot(Parent view, String fileName) throws Exception {
        String directory = System.getProperty(SNAPSHOT_DIR);
        if (directory == null) {
            return;
        }
        BufferedImage image = onFx(() -> {
            WritableImage source = view.getScene().snapshot(null);
            PixelReader pixels = source.getPixelReader();
            BufferedImage copy = new BufferedImage(
                    (int) source.getWidth(), (int) source.getHeight(), BufferedImage.TYPE_INT_ARGB);
            for (int y = 0; y < copy.getHeight(); y++) {
                for (int x = 0; x < copy.getWidth(); x++) {
                    copy.setRGB(x, y, pixels.getArgb(x, y));
                }
            }
            return copy;
        });
        Path target = Files.createDirectories(Path.of(directory)).resolve(fileName);
        ImageIO.write(image, "png", target.toFile());
    }

    private static void fire(Parent view, String id) throws Exception {
        onFx(() -> {
            button(view, id).fire();
            return null;
        });
    }

    private static void awaitStatus(Parent view, String expected) throws Exception {
        await(view, () -> expected.equals(status(view)), expected);
    }

    private static void await(Parent view, BooleanSupplier condition, String description) throws Exception {
        long deadline = System.nanoTime() + TimeUnit.MILLISECONDS.toNanos(WAIT_MS);
        while (!onFx(condition::getAsBoolean)) {
            assertTrue(System.nanoTime() < deadline,
                    "Timed out waiting for: " + description + "; status was: " + onFx(() -> status(view)));
            Thread.sleep(20);
        }
    }

    /** Outside the content state the view carries the text and the table and status label are hidden. */
    private static void assertState(Parent view, State state, String message) {
        DataStateView panel = (DataStateView) view.lookup("#rankingState");
        assertEquals(state, panel.getState());
        assertEquals(message, ((Label) panel.lookup(".data-state-message")).getText());
        assertFalse(panel.getContent().isVisible());
        assertFalse(view.lookup("#statusLabel").isVisible());
    }

    private static void assertContentState(Parent view) {
        DataStateView panel = (DataStateView) view.lookup("#rankingState");
        assertEquals(State.CONTENT, panel.getState());
        assertTrue(panel.getContent().isVisible());
        assertTrue(view.lookup("#statusLabel").isVisible());
    }

    private static Button retry(Parent view) {
        return (Button) view.lookup(".data-state-retry");
    }

    private static String status(Parent view) {
        return ((Label) view.lookup("#statusLabel")).getText();
    }

    private static Button button(Parent view, String id) {
        return (Button) view.lookup(id);
    }

    @SuppressWarnings("unchecked")
    private static TableView<RankingEntry> table(Parent view) {
        return (TableView<RankingEntry>) view.lookup("#table");
    }

    private static <T> T onFx(Callable<T> action) throws Exception {
        FutureTask<T> task = new FutureTask<>(action);
        Platform.runLater(task);
        return task.get(WAIT_MS, TimeUnit.MILLISECONDS);
    }

    private static void restoreProperty(String property, String previousValue) {
        if (previousValue == null) {
            System.clearProperty(property);
        } else {
            System.setProperty(property, previousValue);
        }
    }
}
