package com.taticanalytics.frontend.controller;

import static com.taticanalytics.frontend.text.UiText.text;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assertions.fail;

import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.List;
import java.util.concurrent.Callable;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;

import com.sun.net.httpserver.HttpServer;
import com.taticanalytics.frontend.app.SceneManager;
import com.taticanalytics.frontend.client.AnalyticsApiClient;
import com.taticanalytics.frontend.client.AnalyticsApiConfig;
import com.taticanalytics.frontend.component.DataStateView;
import com.taticanalytics.frontend.concurrent.ApiTasks;
import com.taticanalytics.frontend.model.PlayerPossessionRow;
import com.taticanalytics.frontend.model.TrackedEntitySummary;

import javafx.application.Platform;
import javafx.geometry.Bounds;
import javafx.scene.Node;
import javafx.scene.Scene;
import javafx.scene.control.Button;
import javafx.scene.control.ComboBox;
import javafx.scene.control.Label;
import javafx.scene.control.ScrollPane;
import javafx.scene.control.TableView;
import javafx.scene.layout.Pane;
import javafx.stage.Stage;
import org.junit.jupiter.api.Test;

/** Run alone on a graphical desktop. Stubs the Core API on loopback. */
class PanelNavigationIT {
    private static final String MATCH_ID = "d397f39a-cf9c-4f65-b376-96ce5d0bbfc8";
    private static final String MATCH_LABEL = text("match.uploaded", MATCH_ID);
    private static final String EXPIRED = text("match.unavailable");
    private static final Duration WAIT = Duration.ofSeconds(10);

    private final AtomicBoolean expired = new AtomicBoolean();
    private final AtomicBoolean failServer = new AtomicBoolean();
    private final List<String> requests = new CopyOnWriteArrayList<>();
    private volatile CountDownLatch holdStarted;
    private volatile CountDownLatch releaseHold;
    private Stage stage;

    @Test
    void navigatesToDashboardPanelsWithSelectedMatchRecoveryAndSmallWindowSupport() throws Exception {
        HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        var executor = Executors.newCachedThreadPool();
        server.setExecutor(executor);
        server.createContext("/", exchange -> {
            try (exchange) {
                String path = exchange.getRequestURI().getPath();
                String query = exchange.getRequestURI().getRawQuery();
                requests.add(query == null ? path : path + "?" + query);
                boolean scoped = query != null && List.of(query.split("&")).contains("matchId=" + MATCH_ID);
                if (holdStarted != null && (path.equals("/api/v1/analytics/possession/players")
                        || path.equals("/api/v1/analytics/possession/teams"))) {
                    holdStarted.countDown();
                    try {
                        releaseHold.await(WAIT.toSeconds(), TimeUnit.SECONDS);
                    } catch (InterruptedException ex) {
                        Thread.currentThread().interrupt();
                    }
                }
                int status;
                String json;
                if (scoped && expired.get()) {
                    status = 404;
                    json = "{}";
                } else if (failServer.get() && !path.equals("/api/v1/analytics/players")) {
                    status = 503;
                    json = "{}";
                } else if (path.equals("/api/v1/analytics/possession/players")) {
                    status = 200;
                    json = scoped ? "{\"81\":42.0}" : "{\"17\":18.0}";
                } else if (path.equals("/api/v1/analytics/possession/teams")) {
                    status = 200;
                    json = scoped ? "{\"1\":25.0,\"2\":75.0}" : "{\"1\":60.0,\"2\":40.0}";
                } else if (path.equals("/api/v1/analytics/players")) {
                    status = 200;
                    json = scoped
                            ? "[{\"id\":81,\"type\":\"player\",\"team_id\":2,\"frame_count\":4}]"
                            : "[{\"id\":17,\"type\":\"player\",\"team_id\":1,\"frame_count\":4}]";
                } else {
                    status = 404;
                    json = "{}";
                }
                byte[] body = json.getBytes(StandardCharsets.UTF_8);
                exchange.sendResponseHeaders(status, body.length);
                exchange.getResponseBody().write(body);
            } catch (IOException ignored) {
                // Client disconnected after cancelling a pending request.
            }
        });
        server.start();
        CountDownLatch started = new CountDownLatch(1);
        Platform.startup(() -> {
            Platform.setImplicitExit(false);
            started.countDown();
        });
        try {
            assertTrue(started.await(WAIT.toSeconds(), TimeUnit.SECONDS));
            URI base = URI.create("http://127.0.0.1:" + server.getAddress().getPort());
            var client = new AnalyticsApiClient(new AnalyticsApiConfig(base, WAIT, WAIT));
            SceneManager scenes = openStage(client, 800, 600);
            verifyPlayerPossessionNavigation(scenes);
            verifyTeamPossessionNavigation(scenes);
            verifySmallWindows(client);
        } finally {
            server.stop(0);
            executor.shutdownNow();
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

    private void verifyPlayerPossessionNavigation(SceneManager scenes) throws Exception {
        // 1. Sample match: navigate to Posse por jogador and return.
        fx(() -> {
            scenes.showDashboard(null);
            return null;
        });
        await("sample home", () -> playerIds().equals(List.of(17)));
        requests.clear();
        fire("#playerPossessionButton");
        await("sample player possession", () -> state("#possessionState") == DataStateView.State.CONTENT
                && possessionPlayerIds().equals(List.of(17)));
        fx(() -> {
            assertEquals(text("match.sample"), label("#matchLabel").getText());
            assertFalse(button("#sampleButton").isVisible());
            QueryStateEvidence.capture(stage.getScene(), "ta120-player-possession-sample");
            return null;
        });
        assertTrue(requests.stream().noneMatch(req -> req.contains("matchId=")), requests.toString());
        fire("#backButton");
        await("back to sample home", () -> playerIds().equals(List.of(17)));

        // 2. Uploaded match: matchId propagated to both routes, 503 local retry, cancellation on back, and 404.
        fx(() -> {
            scenes.showDashboard(MATCH_ID);
            return null;
        });
        await("uploaded home", () -> playerIds().equals(List.of(81)));
        requests.clear();
        failServer.set(true);
        fire("#playerPossessionButton");
        await("player possession 503", () -> state("#possessionState") == DataStateView.State.ERROR
                && button("#possessionState .data-state-retry").isVisible());
        assertTrue(requests.stream().allMatch(req -> req.contains("matchId=" + MATCH_ID)), requests.toString());

        failServer.set(false);
        fire("#possessionState .data-state-retry");
        await("uploaded player possession", () -> state("#possessionState") == DataStateView.State.CONTENT
                && possessionPlayerIds().equals(List.of(81)));
        fx(() -> {
            assertEquals(MATCH_LABEL, label("#matchLabel").getText());
            assertTrue(button("#sampleButton").isVisible());
            QueryStateEvidence.capture(stage.getScene(), "ta120-player-possession-uploaded");
            return null;
        });
        assertTrue(requests.stream().allMatch(req -> req.contains("matchId=" + MATCH_ID)), requests.toString());

        // Cancel pending request when going back to Home.
        holdStarted = new CountDownLatch(1);
        releaseHold = new CountDownLatch(1);
        try {
            fire("#possessionRefresh");
            assertTrue(holdStarted.await(WAIT.toSeconds(), TimeUnit.SECONDS));
            fire("#backButton");
            await("home after cancelling player possession", () -> playerIds().equals(List.of(81)));
            assertEquals(MATCH_LABEL, fx(() -> label("#matchLabel").getText()));
        } finally {
            releaseHold.countDown();
            holdStarted = null;
            releaseHold = null;
        }

        // Unavailable uploaded match (404) shows standard message, hides retry, and allows return to sample.
        expired.set(true);
        fire("#playerPossessionButton");
        await("player possession 404", () -> state("#possessionState") == DataStateView.State.ERROR
                && label("#possessionState .data-state-message").getText().equals(EXPIRED));
        fx(() -> {
            assertFalse(button("#possessionState .data-state-retry").isVisible());
            assertTrue(button("#possessionRefresh").isDisabled());
            assertTrue(button("#sampleButton").isVisible());
            QueryStateEvidence.capture(stage.getScene(), "ta120-player-possession-404");
            button("#sampleButton").fire();
            return null;
        });
        expired.set(false);
        await("sample home after player possession 404", () -> text("match.sample").equals(label("#matchLabel").getText())
                && playerIds().equals(List.of(17)));
    }

    private void verifyTeamPossessionNavigation(SceneManager scenes) throws Exception {
        // 1. Sample match: navigate to Posse por time and return.
        fx(() -> {
            scenes.showDashboard(null);
            return null;
        });
        await("sample home for team possession", () -> playerIds().equals(List.of(17)));
        requests.clear();
        fire("#teamPossessionButton");
        await("sample team possession", () -> state("#possessionState") == DataStateView.State.CONTENT
                && "60,0%".equals(label("#team1PercentageLabel").getText()));
        fx(() -> {
            assertEquals(text("match.sample"), label("#matchLabel").getText());
            assertFalse(button("#sampleButton").isVisible());
            QueryStateEvidence.capture(stage.getScene(), "ta120-team-possession-sample");
            return null;
        });
        assertTrue(requests.stream().noneMatch(req -> req.contains("matchId=")), requests.toString());
        fire("#backButton");
        await("back to sample home from team possession", () -> playerIds().equals(List.of(17)));

        // 2. Uploaded match: matchId propagated, 503 local retry, cancellation on back, and 404 recovery.
        fx(() -> {
            scenes.showDashboard(MATCH_ID);
            return null;
        });
        await("uploaded home for team possession", () -> playerIds().equals(List.of(81)));
        requests.clear();
        failServer.set(true);
        fire("#teamPossessionButton");
        await("team possession 503", () -> state("#possessionState") == DataStateView.State.ERROR
                && button("#possessionState .data-state-retry").isVisible());
        assertTrue(requests.stream().allMatch(req -> req.contains("matchId=" + MATCH_ID)), requests.toString());

        failServer.set(false);
        fire("#possessionState .data-state-retry");
        await("uploaded team possession", () -> state("#possessionState") == DataStateView.State.CONTENT
                && "25,0%".equals(label("#team1PercentageLabel").getText()));
        fx(() -> {
            assertEquals(MATCH_LABEL, label("#matchLabel").getText());
            assertTrue(button("#sampleButton").isVisible());
            QueryStateEvidence.capture(stage.getScene(), "ta120-team-possession-uploaded");
            return null;
        });
        assertTrue(requests.stream().allMatch(req -> req.contains("matchId=" + MATCH_ID)), requests.toString());

        holdStarted = new CountDownLatch(1);
        releaseHold = new CountDownLatch(1);
        try {
            fire("#refreshButton");
            assertTrue(holdStarted.await(WAIT.toSeconds(), TimeUnit.SECONDS));
            fire("#backButton");
            await("home after cancelling team possession", () -> playerIds().equals(List.of(81)));
            assertEquals(MATCH_LABEL, fx(() -> label("#matchLabel").getText()));
        } finally {
            releaseHold.countDown();
            holdStarted = null;
            releaseHold = null;
        }

        expired.set(true);
        fire("#teamPossessionButton");
        await("team possession 404", () -> state("#possessionState") == DataStateView.State.ERROR
                && label("#possessionState .data-state-message").getText().equals(EXPIRED));
        fx(() -> {
            assertFalse(button("#possessionState .data-state-retry").isVisible());
            assertTrue(button("#refreshButton").isDisabled());
            assertTrue(button("#sampleButton").isVisible());
            QueryStateEvidence.capture(stage.getScene(), "ta120-team-possession-404");
            button("#sampleButton").fire();
            return null;
        });
        expired.set(false);
        await("sample home after team possession 404", () -> text("match.sample").equals(label("#matchLabel").getText())
                && playerIds().equals(List.of(17)));
    }

    private void verifySmallWindows(AnalyticsApiClient client) throws Exception {
        for (int[] size : List.of(new int[] {360, 300}, new int[] {320, 240})) {
            expired.set(true);
            SceneManager scenes = openStage(client, size[0], size[1]);
            fx(() -> {
                scenes.showDashboard(MATCH_ID);
                return null;
            });
            await("home 404 at " + size[0] + "x" + size[1], () -> state("#playersState") == DataStateView.State.ERROR);
            fire("#playerPossessionButton");
            await("player possession 404 at " + size[0] + "x" + size[1],
                    () -> state("#possessionState") == DataStateView.State.ERROR
                            && label("#possessionState .data-state-message").getText().equals(EXPIRED));
            fx(() -> {
                ScrollPane scroll = (ScrollPane) stage.getScene().getRoot();
                assertScrollableReachable(scroll, "#matchLabel", 0);
                assertScrollableReachable(scroll, "#backButton", 0);
                assertScrollableReachable(scroll, "#sampleButton", 0);
                assertScrollableReachable(scroll, "#possessionState .data-state-message", 1);
                QueryStateEvidence.capture(stage.getScene(),
                        "ta120-player-possession-404-" + size[0] + "x" + size[1]);
                button("#backButton").fire();
                return null;
            });
            await("home 404 before team possession at " + size[0] + "x" + size[1],
                    () -> state("#playersState") == DataStateView.State.ERROR);
            fire("#teamPossessionButton");
            await("team possession 404 at " + size[0] + "x" + size[1],
                    () -> state("#possessionState") == DataStateView.State.ERROR
                            && label("#possessionState .data-state-message").getText().equals(EXPIRED));
            fx(() -> {
                ScrollPane scroll = (ScrollPane) stage.getScene().getRoot();
                assertScrollableReachable(scroll, "#matchLabel", 0);
                assertScrollableReachable(scroll, "#backButton", 0);
                assertScrollableReachable(scroll, "#sampleButton", 0);
                assertScrollableReachable(scroll, "#possessionState .data-state-message", 0.7);
                QueryStateEvidence.capture(stage.getScene(),
                        "ta120-team-possession-404-" + size[0] + "x" + size[1]);
                return null;
            });
            expired.set(false);
        }
    }

    private SceneManager openStage(AnalyticsApiClient client, int width, int height) throws Exception {
        return fx(() -> {
            if (stage != null) {
                stage.close();
            }
            stage = new Stage();
            stage.setScene(new Scene(new Pane(), width, height));
            return new SceneManager(stage) {
                @Override
                public AnalyticsApiClient apiClient() {
                    return client;
                }
            };
        });
    }

    private void assertScrollableReachable(ScrollPane scroll, String selector, double vvalue) {
        scroll.setVvalue(vvalue);
        scroll.applyCss();
        scroll.layout();
        Node node = stage.getScene().lookup(selector);
        Node viewport = scroll.lookup(".viewport");
        Bounds limits = viewport.localToScene(viewport.getLayoutBounds());
        Bounds bounds = node.localToScene(node.getLayoutBounds());
        if (node instanceof Label label) {
            assertTrue(label.getHeight() >= label.prefHeight(label.getWidth()) - 1, label.getText());
        }
        assertTrue(bounds.getMinX() >= limits.getMinX() - 1 && bounds.getMaxX() <= limits.getMaxX() + 1
                        && bounds.getMinY() >= limits.getMinY() - 1 && bounds.getMaxY() <= limits.getMaxY() + 1,
                () -> selector + ": " + bounds + " outside " + limits);
    }

    private DataStateView.State state(String selector) {
        var view = (DataStateView) stage.getScene().lookup(selector);
        return view == null ? null : view.getState();
    }

    @SuppressWarnings("unchecked")
    private List<Integer> playerIds() {
        var selector = (ComboBox<TrackedEntitySummary>) stage.getScene().lookup("#playerSelector");
        return selector == null ? List.of() : selector.getItems().stream().map(TrackedEntitySummary::id).toList();
    }

    @SuppressWarnings("unchecked")
    private List<Integer> possessionPlayerIds() {
        var table = (TableView<PlayerPossessionRow>) stage.getScene().lookup("#possessionTable");
        return table == null ? List.of() : table.getItems().stream().map(PlayerPossessionRow::playerId).toList();
    }

    private Button button(String selector) {
        return (Button) stage.getScene().lookup(selector);
    }

    private Label label(String selector) {
        return (Label) stage.getScene().lookup(selector);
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
        var task = new FutureTask<>(action);
        Platform.runLater(task);
        return task.get(WAIT.toSeconds(), TimeUnit.SECONDS);
    }
}
