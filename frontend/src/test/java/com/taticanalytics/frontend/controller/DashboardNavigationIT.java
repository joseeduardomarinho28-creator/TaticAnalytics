package com.taticanalytics.frontend.controller;

import static com.taticanalytics.frontend.text.UiText.text;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assertions.fail;

import java.net.InetSocketAddress;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.List;
import java.util.concurrent.Callable;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;

import com.sun.net.httpserver.HttpServer;
import com.taticanalytics.frontend.app.SceneManager;
import com.taticanalytics.frontend.client.AnalyticsApiClient;
import com.taticanalytics.frontend.client.AnalyticsApiConfig;
import com.taticanalytics.frontend.client.ApiClientException;
import com.taticanalytics.frontend.client.ApiErrorTranslator;
import com.taticanalytics.frontend.component.DataStateView;
import com.taticanalytics.frontend.concurrent.ApiTasks;
import com.taticanalytics.frontend.model.TrackedEntitySummary;

import javafx.application.Platform;
import javafx.event.Event;
import javafx.geometry.Bounds;
import javafx.scene.Scene;
import javafx.scene.control.Button;
import javafx.scene.control.ComboBox;
import javafx.scene.control.Label;
import javafx.scene.control.ScrollPane;
import javafx.scene.input.KeyCode;
import javafx.scene.input.KeyEvent;
import javafx.scene.layout.Pane;
import javafx.stage.Stage;
import org.junit.jupiter.api.Test;

/** Run alone on a graphical desktop. The Core API is stubbed on loopback. */
class DashboardNavigationIT {
    private static final String MATCH_ID = "d397f39a-cf9c-4f65-b376-96ce5d0bbfc8";
    private static final String MATCH_NAME = "final-campeonato-sub20.json";
    private static final String MATCH_LABEL = text("match.uploaded", MATCH_NAME);
    private static final String MATCH_CODE = text("match.code", MATCH_ID);
    private static final String EXPIRED = text("match.unavailable");
    private static final String HOME_MESSAGE = "#playersState .data-state-message";
    private static final Duration WAIT = Duration.ofSeconds(10);

    private final AtomicBoolean expired = new AtomicBoolean();
    private final AtomicBoolean unavailable = new AtomicBoolean();
    private Stage stage;

    @Test
    void dashboardControlsRemainReachableAndRecoverFromMissingMatch() throws Exception {
        HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/", exchange -> {
            try (exchange) {
                String query = exchange.getRequestURI().getRawQuery();
                boolean scoped = query != null && List.of(query.split("&")).contains("matchId=" + MATCH_ID);
                boolean players = exchange.getRequestURI().getPath().endsWith("/players");
                int status = scoped && expired.get() ? 404 : !players ? 500
                        : scoped && unavailable.get() ? 503 : 200;
                String id = scoped ? "81" : "17";
                byte[] body = (status == 200
                        ? "[{\"id\":" + id + ",\"type\":\"player\",\"team_id\":2,\"frame_count\":2}]" : "{}")
                        .getBytes(StandardCharsets.UTF_8);
                exchange.sendResponseHeaders(status, body.length);
                exchange.getResponseBody().write(body);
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
            for (int[] size : List.of(new int[] {480, 360}, new int[] {360, 420}, new int[] {400, 300},
                    new int[] {320, 300}, new int[] {320, 240})) {
                verifyHomeAtSize(client, size[0], size[1]);
            }
        } finally {
            server.stop(0);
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

    private void verifyHomeAtSize(AnalyticsApiClient client, int width, int height) throws Exception {
        expired.set(false);
        SceneManager scenes = fx(() -> {
            stage = new Stage();
            stage.setScene(new Scene(new Pane(), width, height));
            var manager = new SceneManager(stage) {
                @Override
                public AnalyticsApiClient apiClient() {
                    return client;
                }
            };
            manager.showDashboard(MATCH_ID, MATCH_NAME);
            return manager;
        });
        await(() -> playerIds().equals(List.of(81)));
        fx(() -> {
            assertUploadedMatchLabel();
            assertSame(players(), stage.getScene().getFocusOwner());
            // The focus that moves once the players arrive must not land below the fold.
            assertInViewport("#playerSelector");
            assertFullLabel("#matchLabel", 0);
            expired.set(true);
            players().getSelectionModel().selectFirst();
            button("#analyzeButton").fire();
            return null;
        });
        await(() -> expiredPanel("#statsState") && expiredPanel("#heatmapDataState"));
        fx(() -> {
            assertUploadedMatchLabel();
            button("#sampleButton").fire();
            return null;
        });
        await(() -> text("match.sample").equals(label("#matchLabel").getText())
                && playerIds().equals(List.of(17)));
        fx(() -> {
            assertNull(label("#matchLabel").getTooltip());
            assertNull(label("#matchLabel").getAccessibleHelp());
            assertFalse(label("#matchCodeLabel").isVisible());
            scenes.showDashboard(MATCH_ID, MATCH_NAME);
            return null;
        });
        await(() -> label(HOME_MESSAGE).getText().startsWith(EXPIRED));
        fx(() -> {
            assertEquals(width, stage.getScene().getWidth(), 1);
            assertEquals(height, stage.getScene().getHeight(), 1);
            assertFalse(button("#playersState .data-state-retry").isVisible());
            assertFullLabel("#matchLabel", 0);
            assertFullLabel(HOME_MESSAGE, 1);
            // The sample button sits under the title, above the match and its message.
            scrollTo("#sampleButton");
            assertInViewport("#sampleButton");
            QueryStateEvidence.capture(stage.getScene(), "home-05-unavailable-" + width + "x" + height);
            button("#sampleButton").fire();
            return null;
        });
        await(() -> text("match.sample").equals(label("#matchLabel").getText())
                && playerIds().equals(List.of(17)));
        if (width == 320 && height == 240) {
            verifyRetryAtSmallestSize(scenes);
            fx(() -> {
                assertMatchCodeReachable(MATCH_ID);
                String otherMatchId = "b34722d3-4934-400f-a131-a8b46e656bde";
                scenes.showDashboard(otherMatchId, MATCH_NAME);
                assertMatchCodeReachable(otherMatchId);
                return null;
            });
        }
        fx(() -> {
            stage.close();
            return null;
        });
        System.out.printf("Home %dx%d: identificador, mensagem 404 e retorno à amostra acessíveis%n", width, height);
    }

    private void verifyRetryAtSmallestSize(SceneManager scenes) throws Exception {
        String retrySelector = "#playersState .data-state-retry";
        expired.set(false);
        unavailable.set(true);
        fx(() -> {
            scenes.showDashboard(MATCH_ID, MATCH_NAME);
            return null;
        });
        String failure = ApiErrorTranslator.userMessage(ApiClientException.httpError(null, 503, null, "{}"));
        await(() -> failure.equals(label(HOME_MESSAGE).getText()));
        fx(() -> {
            ScrollPane scroll = (ScrollPane) stage.getScene().getRoot();
            assertEquals(320, stage.getScene().getWidth(), 1);
            assertEquals(240, stage.getScene().getHeight(), 1);
            assertSame(stage.getScene().lookup("#playersState"), stage.getScene().getFocusOwner());
            assertInViewport("#playersState");
            scroll.setVvalue(0);
            scroll.applyCss();
            scroll.layout();
            Button retry = button(retrySelector);
            assertTrue(retry.isVisible() && !retry.isDisabled());
            assertTrue(retry.localToScene(retry.getLayoutBounds()).getMaxY() > viewportBounds().getMaxY());
            assertFullLabel(HOME_MESSAGE, 1);
            assertInViewport(retrySelector);
            retry.requestFocus();
            assertSame(retry, stage.getScene().getFocusOwner());
            QueryStateEvidence.capture(stage.getScene(), "home-06-retry-320x240");
            unavailable.set(false);
            retry.fire();
            return null;
        });
        await(() -> playerIds().equals(List.of(81)));
        fx(() -> {
            assertSame(players(), stage.getScene().getFocusOwner());
            return null;
        });
    }

    private void assertUploadedMatchLabel() {
        Label match = label("#matchLabel");
        assertEquals(MATCH_LABEL, match.getText());
        assertNotNull(match.getTooltip());
        assertEquals(MATCH_CODE, match.getTooltip().getText());
        assertEquals(MATCH_CODE, match.getAccessibleHelp());
    }

    private void assertMatchCodeReachable(String matchId) {
        Button navigation = button("#playerPossessionButton");
        navigation.requestFocus();
        Event.fireEvent(navigation, new KeyEvent(KeyEvent.KEY_PRESSED, "", "", KeyCode.TAB,
                true, false, false, false));
        Label code = label("#matchCodeLabel");
        assertSame(code, stage.getScene().getFocusOwner());
        assertEquals(MATCH_LABEL, label("#matchLabel").getText());
        assertEquals(text("match.code", matchId), code.getText());
        // The navigation bar takes the top of the window, so the code is one short scroll away.
        assertFullLabel("#matchCodeLabel", 0.25);
    }

    private boolean expiredPanel(String selector) {
        var panel = (DataStateView) stage.getScene().lookup(selector);
        return panel.getState() == DataStateView.State.ERROR
                && ((Label) panel.lookup(".data-state-message")).getText().startsWith(EXPIRED)
                && !panel.lookup(".data-state-retry").isVisible();
    }

    private void assertFullLabel(String selector, double scrollPosition) {
        ScrollPane scroll = (ScrollPane) stage.getScene().getRoot();
        scroll.setVvalue(scrollPosition);
        scroll.applyCss();
        scroll.layout();
        Label label = label(selector);
        assertTrue(label.getHeight() >= label.prefHeight(label.getWidth()) - 1, label.getText());
        assertInViewport(selector);
    }

    private void scrollTo(String selector) {
        ScrollPane scroll = (ScrollPane) stage.getScene().getRoot();
        var content = scroll.getContent();
        var node = scroll.lookup(selector);
        double hidden = content.getLayoutBounds().getHeight() - viewportBounds().getHeight();
        double top = content.sceneToLocal(node.localToScene(node.getLayoutBounds())).getMinY();
        scroll.setVvalue(hidden > 0 ? Math.max(0, Math.min(1, top / hidden)) : 0);
        scroll.applyCss();
        scroll.layout();
    }

    private void assertInViewport(String selector) {
        var root = stage.getScene().getRoot();
        var node = root.lookup(selector);
        Bounds limits = viewportBounds();
        Bounds bounds = node.localToScene(node.getLayoutBounds());
        assertTrue(bounds.getMinY() >= limits.getMinY() - 1 && bounds.getMaxY() <= limits.getMaxY() + 1
                        && bounds.getMinX() >= limits.getMinX() - 1 && bounds.getMaxX() <= limits.getMaxX() + 1,
                () -> selector + ": " + bounds + " outside " + limits);
    }

    private Bounds viewportBounds() {
        var viewport = stage.getScene().getRoot().lookup(".viewport");
        return viewport.localToScene(viewport.getLayoutBounds());
    }

    @SuppressWarnings("unchecked")
    private ComboBox<TrackedEntitySummary> players() {
        return (ComboBox<TrackedEntitySummary>) stage.getScene().lookup("#playerSelector");
    }

    private List<Integer> playerIds() {
        return players().getItems().stream().map(TrackedEntitySummary::id).toList();
    }

    private Button button(String selector) {
        return (Button) stage.getScene().lookup(selector);
    }

    private Label label(String selector) {
        return (Label) stage.getScene().lookup(selector);
    }

    private static void await(Callable<Boolean> condition) throws Exception {
        long deadline = System.nanoTime() + WAIT.toNanos();
        while (System.nanoTime() < deadline) {
            if (fx(condition)) {
                return;
            }
            Thread.sleep(25);
        }
        fail("Timed out waiting for dashboard");
    }

    private static <T> T fx(Callable<T> action) throws Exception {
        var task = new FutureTask<>(action);
        Platform.runLater(task);
        return task.get(WAIT.toSeconds(), TimeUnit.SECONDS);
    }
}
