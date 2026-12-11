package com.taticanalytics.frontend.controller;

import static com.taticanalytics.frontend.text.UiText.text;

import com.taticanalytics.frontend.text.UiText;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.awt.image.BufferedImage;
import java.io.IOException;
import java.net.ServerSocket;
import java.net.Socket;
import java.net.SocketTimeoutException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.logging.Handler;
import java.util.logging.LogRecord;
import java.util.logging.Logger;

import javax.imageio.ImageIO;

import com.taticanalytics.frontend.app.SceneManager;
import com.taticanalytics.frontend.client.AnalyticsApiClient;
import com.taticanalytics.frontend.client.ApiErrorTranslator;
import com.taticanalytics.frontend.component.DataStateView;
import com.taticanalytics.frontend.component.DataStateView.State;
import com.taticanalytics.frontend.model.HeatmapGrid;
import com.taticanalytics.frontend.model.PlayerStats;
import com.taticanalytics.frontend.model.TrackedEntitySummary;

import javafx.application.Platform;
import javafx.concurrent.Task;
import javafx.css.PseudoClass;
import javafx.geometry.Insets;
import javafx.fxml.FXMLLoader;
import javafx.scene.Node;
import javafx.scene.Parent;
import javafx.scene.Scene;
import javafx.scene.control.Button;
import javafx.scene.control.Label;
import javafx.scene.control.ListView;
import javafx.scene.image.WritableImage;
import org.junit.jupiter.api.Test;

/**
 * Opt-in window test of the four states of the player statistics panel against a loopback stub.
 * Add {@code "-DplayerStats.test.evidence.dir=<temporary folder>"} to save a PNG of each state.
 */
class PlayerStatsPanelIT extends TeamPossessionPanelSupport {
    private static final String ROUTE = "/api/v1/analytics/player/";
    private static final String NORMAL = """
            {"totalDistance":1234.5,"maxSpeed":5,"maxSpeedKmh":21.8}
            """;
    private static final String UNAVAILABLE_SPEED = """
            {"totalDistance":12.5,"maxSpeed":null,"maxSpeedKmh":null}
            """;
    private static final String UNAVAILABLE = "503 Service Unavailable";
    // The first FX action also loads the FXML classes and opens the first window of a cold JVM. It once
    // exceeded the 5 s of onFx right after the machine resumed, and then finished before the teardown.
    private static final int FIRST_WINDOW_WAIT_SECONDS = 30;

    private final List<LogRecord> failures = new CopyOnWriteArrayList<>();
    private Parent root;
    private PlayerStatsController controller;

    @Test
    void panelShowsFourStatesRetriesOnlyItsCallAndDiscardsStaleResults() throws Exception {
        Logger logger = Logger.getLogger(ApiErrorTranslator.class.getName());
        Handler recorder = new Handler() {
            @Override
            public void publish(LogRecord record) {
                failures.add(record);
            }

            @Override
            public void flush() {
            }

            @Override
            public void close() {
            }
        };
        logger.addHandler(recorder);
        try (ServerSocket server = bindLoopbackServer()) {
            usePort(server.getLocalPort());
            verifyStatesAndRetry(server);
            verifyCancellationOnHide(server);
            verifyQueuedResultDiscarded(server, "200 OK");
            verifyQueuedResultDiscarded(server, UNAVAILABLE);
            assertNoRequest(server);
            assertEquals(1, failures.size(), "Cancelled and stale failures must not be logged");
        } finally {
            logger.removeHandler(recorder);
        }
    }

    private void verifyStatesAndRetry(ServerSocket server) throws Exception {
        AtomicInteger heatmapCalls = new AtomicInteger();
        AnalyticsApiClient client = new AnalyticsApiClient() {
            @Override
            public HeatmapGrid getPlayerHeatmap(int id, Integer rows, Integer cols, Double width, Double height) {
                heatmapCalls.incrementAndGet();
                return new HeatmapGrid(rows, cols, new double[rows][cols]);
            }
        };
        FutureTask<Void> firstWindow = new FutureTask<>(() -> {
            FXMLLoader loader = new FXMLLoader(getClass().getResource("/fxml/player-analysis.fxml"), UiText.resources());
            root = loader.load();
            PlayerAnalysisController analysis = loader.getController();
            stage.setScene(new Scene(root, 520, 480));
            stage.show();
            List<TrackedEntitySummary> players = List.of(
                    new TrackedEntitySummary(7, "player", 0, 100),
                    new TrackedEntitySummary(3, "player", 1, 1),
                    new TrackedEntitySummary(21, "player", null, 50));
            analysis.configure(new SceneManager(stage) {
                @Override
                public AnalyticsApiClient apiClient() {
                    return client;
                }

                @Override
                public AnalyticsApiClient overviewClient(String matchId) {
                    return new OverviewStub(players);
                }
            }, 7, players);
            controller = (PlayerStatsController) loader.getNamespace().get("playerStatsController");
            return null;
        });
        Platform.runLater(firstWindow);
        firstWindow.get(FIRST_WINDOW_WAIT_SECONDS, TimeUnit.SECONDS);

        // The FX thread keeps answering while the stub holds the response.
        try (Socket request = server.accept()) {
            readRequest(request, ROUTE + "7/stats");
            onFx(() -> {
                assertState(State.LOADING, text("stats.loading"));
                assertTrue(view().lookup(".data-state-indicator").isVisible());
                assertFalse(view().getContent().isVisible());
                return null;
            });
            capture("1-carregando");
            writeJsonResponse(request, "200 OK", NORMAL);
        }
        await(State.CONTENT);
        onFx(() -> {
            assertValues("1,23 km", "21,8 km/h");
            assertTrue(view().getContent().isVisible());
            assertFalse(label("#statsNote").isManaged());
            return null;
        });
        capture("2-dados");

        select(3);
        onFx(() -> {
            assertState(State.EMPTY, text("stats.insufficient"));
            assertFalse(retry().isVisible());
            assertSame(selector(), root.getScene().getFocusOwner(), "The selector should keep the focus");
            return null;
        });
        capture("3-vazio");

        select(21);
        respond(server, ROUTE + "21/stats", UNAVAILABLE, "{}");
        await(State.ERROR);
        Label heatmapMessage = onFx(() -> (Label) root.lookup("#heatmapDataState .data-state-message"));
        assertTrue(observeText(heatmapMessage, text("heatmap.empty", 21))
                .await(SOCKET_WAIT_MS, TimeUnit.MILLISECONDS));
        int callsBeforeRetry = heatmapCalls.get();
        onFx(() -> {
            assertState(State.ERROR,
                    text("api.http.serverError", text("api.http.code", 503)));
            assertTrue(retry().isVisible());
            assertEquals(1, failures.size(), "The failure should be logged exactly once");
            return null;
        });
        capture("4-falha");
        double[] chrome = onFx(() -> new double[] {stage.getWidth() - root.getScene().getWidth(), stage.getWidth()});
        onFx(() -> {
            stage.setWidth(300 + chrome[0]);
            return null;
        });
        awaitWidth(300);
        onFx(() -> {
            root.applyCss();
            root.layout();
            for (Node node : List.of(retry(), label(".data-state-message"), selector())) {
                assertTrue(node.localToScene(node.getBoundsInLocal()).getMaxX() <= 301, node.toString());
            }
            return null;
        });
        capture("5-falha-estreita");
        onFx(() -> {
            stage.setWidth(chrome[1]);
            retry().requestFocus();
            retry().fire();
            assertState(State.LOADING, text("stats.loading"));
            assertSame(view(), root.getScene().getFocusOwner(), "The panel should retain the retry focus");
            return null;
        });
        try (Socket request = server.accept()) {
            readRequest(request, ROUTE + "21/stats");
            assertNoRequest(server);
            writeJsonResponse(request, "200 OK", UNAVAILABLE_SPEED);
        }
        await(State.CONTENT);
        onFx(() -> {
            assertEquals(callsBeforeRetry, heatmapCalls.get(), "Statistics retry must not reload the heatmap");
            assertEquals(text("heatmap.empty", 21), heatmapMessage.getText());
            assertValues("12,50 m", text("value.unavailable"));
            assertEquals(text("stats.speedUnavailable"), label("#statsNote").getText());
            assertTrue(label("#statsNote").isManaged());
            assertSame(view(), root.getScene().getFocusOwner(), "The panel keeps the focus over its content");
            // The isolated test desktop may not focus the window, so the style state is set by hand.
            assertOutline(true);
            return null;
        });
        capture("6-nova-tentativa-velocidade-indisponivel");
        onFx(() -> {
            assertOutline(false);
            return null;
        });
    }

    private void verifyCancellationOnHide(ServerSocket server) throws Exception {
        select(7);
        try (Socket request = server.accept()) {
            var reader = readRequest(request, ROUTE + "7/stats");
            onFx(() -> {
                stage.hide();
                return null;
            });
            assertEquals(-1, reader.read(), "Hiding the window should cancel the request");
        }
        onFx(() -> {
            stage.show();
            assertState(State.LOADING, text("stats.loading"));
            return null;
        });
        respond(server, ROUTE + "7/stats", "200 OK", NORMAL);
        await(State.CONTENT);
    }

    /** Holds the FX thread until the task finishes, then changes player before its callback runs. */
    private void verifyQueuedResultDiscarded(ServerSocket server, String status) throws Exception {
        select(3);
        select(21);
        Task<PlayerStats> query = onFx(() -> controller.pendingQuery());
        assertNotNull(query);
        CountDownLatch blocked = new CountDownLatch(1);
        CountDownLatch completed = new CountDownLatch(1);
        FutureTask<Void> replace = new FutureTask<>(() -> {
            blocked.countDown();
            assertTrue(completed.await(SOCKET_WAIT_MS, TimeUnit.MILLISECONDS));
            choose(3);
            return null;
        });
        try (Socket request = server.accept()) {
            readRequest(request, ROUTE + "21/stats");
            Platform.runLater(replace);
            assertTrue(blocked.await(SOCKET_WAIT_MS, TimeUnit.MILLISECONDS));
            writeJsonResponse(request, status, NORMAL);
        }
        try {
            if (status.startsWith("200")) {
                query.get(SOCKET_WAIT_MS, TimeUnit.MILLISECONDS);
            } else {
                assertThrows(ExecutionException.class, () -> query.get(SOCKET_WAIT_MS, TimeUnit.MILLISECONDS));
            }
        } finally {
            completed.countDown();
        }
        replace.get(SOCKET_WAIT_MS, TimeUnit.MILLISECONDS);
        onFx(() -> {
            assertState(State.EMPTY, text("stats.insufficient"));
            assertValues(text("value.unavailable"), text("value.unavailable"));
            return null;
        });
    }

    private void select(int id) throws Exception {
        onFx(() -> {
            selector().requestFocus();
            choose(id);
            return null;
        });
    }

    private void await(State expected) throws Exception {
        CountDownLatch reached = onFx(() -> {
            CountDownLatch latch = new CountDownLatch(1);
            if (view().getState() == expected) {
                latch.countDown();
            }
            view().stateProperty().addListener((observable, previous, next) -> {
                if (next == expected) {
                    latch.countDown();
                }
            });
            return latch;
        });
        assertTrue(reached.await(SOCKET_WAIT_MS, TimeUnit.MILLISECONDS), () -> "Expected state " + expected);
    }

    private void awaitWidth(double width) throws Exception {
        CountDownLatch resized = onFx(() -> {
            CountDownLatch latch = new CountDownLatch(1);
            root.getScene().widthProperty().addListener((observable, previous, next) -> {
                if (Math.abs(next.doubleValue() - width) <= 1) {
                    latch.countDown();
                }
            });
            if (Math.abs(root.getScene().getWidth() - width) <= 1) {
                latch.countDown();
            }
            return latch;
        });
        assertTrue(resized.await(SOCKET_WAIT_MS, TimeUnit.MILLISECONDS), "Scene should resize");
    }

    private static void assertNoRequest(ServerSocket server) throws IOException {
        server.setSoTimeout(400);
        try {
            assertThrows(SocketTimeoutException.class, () -> server.accept().close());
        } finally {
            server.setSoTimeout(SOCKET_WAIT_MS);
        }
    }

    /** The outline of a focused view over content must not take layout space. */
    private void assertOutline(boolean focused) {
        view().pseudoClassStateChanged(PseudoClass.getPseudoClass("focused"), focused);
        view().applyCss();
        if (focused) {
            assertNotNull(view().getBorder(), "The retained focus should be visible");
        } else {
            assertNull(view().getBorder());
        }
        assertEquals(Insets.EMPTY, view().getInsets());
    }

    private void assertState(State state, String message) {
        assertEquals(state, view().getState());
        assertEquals(message, label(".data-state-message").getText());
    }

    private void assertValues(String distance, String speed) {
        assertEquals(distance, label("#distanceValue").getText());
        assertEquals(speed, label("#speedValue").getText());
    }

    private DataStateView view() {
        return (DataStateView) root.lookup("#statsState");
    }

    private Label label(String selector) {
        return (Label) view().lookup(selector);
    }

    private Button retry() {
        return (Button) view().lookup(".data-state-retry");
    }

    @SuppressWarnings("unchecked")
    private ListView<Integer> selector() {
        return (ListView<Integer>) root.lookup("#playerList");
    }

    private void choose(int id) {
        selector().getSelectionModel().select(Integer.valueOf(id));
    }

    private void capture(String name) throws Exception {
        String directory = System.getProperty("playerStats.test.evidence.dir");
        if (directory == null) {
            return;
        }
        WritableImage image = onFx(() -> {
            root.applyCss();
            root.layout();
            return root.getScene().snapshot(null);
        });
        BufferedImage output = new BufferedImage(
                (int) image.getWidth(), (int) image.getHeight(), BufferedImage.TYPE_INT_ARGB);
        for (int y = 0; y < output.getHeight(); y++) {
            for (int x = 0; x < output.getWidth(); x++) {
                output.setRGB(x, y, image.getPixelReader().getArgb(x, y));
            }
        }
        Path target = Files.createDirectories(Path.of(directory)).resolve(name + ".png");
        ImageIO.write(output, "png", target.toFile());
    }
}
