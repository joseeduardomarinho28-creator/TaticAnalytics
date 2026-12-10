package com.taticanalytics.frontend.component;

import static com.taticanalytics.frontend.text.UiText.text;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assumptions.assumeTrue;

import java.awt.image.BufferedImage;
import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStreamReader;
import java.net.InetSocketAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.net.SocketTimeoutException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Arrays;
import java.util.List;
import java.util.concurrent.Callable;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;

import javax.imageio.ImageIO;

import com.taticanalytics.frontend.app.SceneManager;
import com.taticanalytics.frontend.controller.OverviewStub;
import com.taticanalytics.frontend.client.AnalyticsApiClient;
import com.taticanalytics.frontend.client.AnalyticsApiConfig;
import com.taticanalytics.frontend.component.DataStateView.State;
import com.taticanalytics.frontend.model.HeatmapGrid;
import com.taticanalytics.frontend.model.TrackedEntitySummary;

import javafx.application.Platform;
import javafx.beans.value.ChangeListener;
import javafx.concurrent.Task;
import javafx.css.PseudoClass;
import javafx.event.Event;
import javafx.geometry.Bounds;
import javafx.geometry.Rectangle2D;
import javafx.scene.Node;
import javafx.scene.Scene;
import javafx.scene.control.Button;
import javafx.scene.control.Label;
import javafx.scene.control.ListView;
import javafx.scene.control.ScrollPane;
import javafx.scene.control.ToggleButton;
import javafx.scene.image.PixelFormat;
import javafx.scene.image.PixelReader;
import javafx.scene.input.KeyCode;
import javafx.scene.input.KeyEvent;
import javafx.scene.layout.Pane;
import javafx.scene.layout.VBox;
import javafx.scene.paint.Color;
import javafx.stage.Stage;
import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;

/** Opt-in window tests. Run this class on its own in a JavaFX-capable desktop. */
class PlayerHeatmapViewIT {
    private static final int WAIT_SECONDS = 10;
    private static final String ASYMMETRIC = """
            {"rows":4,"cols":6,"grid":[[0,0,0,0,0,4],[0,0,0,0,0,0],[0,0,0,0,0,0],[1,0,0,0,0,0]]}
            """;
    private static final String ZERO = """
            {"rows":4,"cols":6,"grid":[[0,0,0,0,0,0],[0,0,0,0,0,0],[0,0,0,0,0,0],[0,0,0,0,0,0]]}
            """;
    private static final String INVALID =
            text("api.deserialization");
    private static final String UNAVAILABLE =
            text("api.http.serverError", text("api.http.code", 503));
    private static final Color HOT = Color.web("#ffbc37");

    @BeforeAll
    static void startJavaFx() throws Exception {
        CountDownLatch started = new CountDownLatch(1);
        Platform.startup(() -> {
            Platform.setImplicitExit(false);
            started.countDown();
        });
        assertTrue(started.await(WAIT_SECONDS, TimeUnit.SECONDS));
    }

    @Test
    void analysisRetriesOnlyTheHeatmapSwitchesPlayersAndCancelsOnBack() throws Exception {
        try (ServerSocket server = new ServerSocket()) {
            server.bind(new InetSocketAddress("127.0.0.1", 0));
            server.setSoTimeout(WAIT_SECONDS * 1000);
            AnalyticsApiClient client = client("http://127.0.0.1:" + server.getLocalPort());
            Stage stage = onFx(() -> {
                Stage window = new Stage();
                SceneManager scenes = new SceneManager(window) {
                    @Override
                    public AnalyticsApiClient apiClient() {
                        return client;
                    }

                    @Override
                    public AnalyticsApiClient overviewClient(String matchId) {
                        return new OverviewStub(List.of(
                                new TrackedEntitySummary(7, "player", 1, 10),
                                new TrackedEntitySummary(8, "player", 1, 1)));
                    }
                };
                scenes.showPlayerAnalysis(7, List.of(
                        new TrackedEntitySummary(7, "player", 1, 10),
                        new TrackedEntitySummary(8, "player", 1, 1)));
                return window;
            });
            try {
                CountDownLatch statsLoaded = new CountDownLatch(1);
                Label distance = onFx(() -> {
                    Label label = (Label) stage.getScene().lookup("#distanceValue");
                    label.textProperty().addListener((observable, previous, current) -> {
                        if ("1,23 km".equals(current)) {
                            statsLoaded.countDown();
                        }
                    });
                    return label;
                });
                // The two panels load concurrently, so either connection may arrive first.
                try (Socket first = server.accept(); Socket second = server.accept()) {
                    String firstLine = readRequestLine(first);
                    String secondLine = readRequestLine(second);
                    String heatmapRoute = requestLine(7, 10, 15);
                    boolean heatmapFirst = firstLine.equals(heatmapRoute);
                    assertEquals(heatmapRoute, heatmapFirst ? firstLine : secondLine);
                    assertEquals("GET /api/v1/analytics/player/7/stats HTTP/1.1",
                            heatmapFirst ? secondLine : firstLine);
                    respond(heatmapFirst ? second : first, 200,
                            """
                            {"totalDistance":1234.5,"maxSpeed":5,"maxSpeedKmh":21.8}
                            """);
                    assertTrue(statsLoaded.await(WAIT_SECONDS, TimeUnit.SECONDS));
                    awaitStatus(stage, UNAVAILABLE, () -> respond(heatmapFirst ? first : second, 503, "{}"));
                }
                runOnFx(() -> {
                    retry(stage).requestFocus();
                    retry(stage).fire();
                });
                try (Socket current = server.accept()) {
                    readRequest(current, 7, 10, 15);
                    awaitStatus(stage, text("heatmap.loaded", 7), () -> respond(current, 200, grid(10, 15, 4)));
                }
                assertEquals("1,23 km", onFx(distance::getText));
                runOnFx(() -> {
                    DataStateView heatmapState = state(view(stage));
                    assertEquals(heatmapState, stage.getScene().getFocusOwner());
                    // The isolated desktop may not grant window focus.
                    var focused = PseudoClass.getPseudoClass("focused");
                    heatmapState.pseudoClassStateChanged(focused, true);
                    heatmapState.applyCss();
                    assertNotNull(heatmapState.getBorder(), "The retained focus should be visible");
                    heatmapState.pseudoClassStateChanged(focused, false);
                });
                server.setSoTimeout(250);
                assertThrows(SocketTimeoutException.class, () -> server.accept().close(),
                        "Retry should only request the heatmap");
                server.setSoTimeout(WAIT_SECONDS * 1000);
                runOnFx(() -> {
                    @SuppressWarnings("unchecked")
                    var selector = (ListView<Integer>) stage.getScene().lookup("#playerList");
                    selector.getSelectionModel().select(Integer.valueOf(8));
                });
                try (Socket current = server.accept()) {
                    readRequest(current, 8, 10, 15);
                    awaitStatus(stage, text("heatmap.loaded", 8), () -> respond(current, 200, grid(10, 15, 2)));
                }
                assertEquals("2 s", onFx(() -> ((Label) stage.getScene().lookup("#heatmapMaximum")).getText()));
                runOnFx(() -> detailToggle(stage, "#heatmapDetailDetailed").fire());
                try (Socket current = server.accept()) {
                    var request = readRequest(current, 8, 20, 30);
                    runOnFx(() -> {
                        Button back = (Button) stage.getScene().lookup("#navHome");
                        stage.getScene().getRoot().layout();
                        assertTrue(back.localToScene(back.getBoundsInLocal()).getMaxY() <= stage.getScene().getHeight(),
                                "Back should be visible when analysis opens");
                        back.fire();
                    });
                    assertEquals(-1, request.read(), "Returning to Home should cancel the heatmap");
                }
                try (Socket home = server.accept()) {
                    assertEquals("GET /api/v1/analytics/players HTTP/1.1", readRequestLine(home));
                    respond(home, 200, "[]");
                }
            } finally {
                runOnFx(() -> closeView(stage));
            }
        }
    }

    @AfterAll
    static void stopJavaFx() {
        Platform.exit();
    }

    @Test
    void updatesResolutionAndRendersAsymmetricAndZeroGrids() throws Exception {
        try (ServerSocket server = new ServerSocket()) {
            server.bind(new InetSocketAddress("127.0.0.1", 0));
            server.setSoTimeout(WAIT_SECONDS * 1000);
            Stage stage = openView(client("http://127.0.0.1:" + server.getLocalPort()));
            try {
                runOnFx(() -> {
                    assertNull(stage.getScene().lookup("#heatmapRows"));
                    assertNull(stage.getScene().lookup("#heatmapCols"));
                    assertNull(stage.getScene().lookup("#heatmapRefresh"));
                    assertTrue(detailToggle(stage, "#heatmapDetailMedium").isSelected());
                    assertEquals(PlayerHeatmapView.DetailLevel.MEDIUM, view(stage).getDetailLevel());
                    view(stage).setPlayerId(7);
                });
                try (Socket previous = server.accept()) {
                    var request = readRequest(previous, 7, 10, 15);
                    runOnFx(() -> {
                        assertEquals(State.LOADING, state(view(stage)).getState());
                        assertEquals(text("heatmap.loading", 7), message(view(stage)));
                        assertFalse(detailToggle(stage, "#heatmapDetailZones").isDisabled());
                        assertFalse(detailToggle(stage, "#heatmapDetailMedium").isDisabled());
                        assertFalse(detailToggle(stage, "#heatmapDetailDetailed").isDisabled());
                        detailToggle(stage, "#heatmapDetailDetailed").fire();
                    });
                    assertEquals(-1, request.read(), "The superseded request should be disconnected");
                }
                try (Socket previous = server.accept()) {
                    var request = readRequest(previous, 7, 20, 30);
                    runOnFx(() -> {
                        ToggleButton zones = detailToggle(stage, "#heatmapDetailZones");
                        zones.requestFocus();
                        pressKey(zones, KeyCode.SPACE);
                    });
                    assertEquals(-1, request.read(), "Switching to Zones should supersede the Detailed request");
                }
                try (Socket current = server.accept()) {
                    readRequest(current, 7, 4, 6);
                    saveEvidence(stage, "01-carregando");
                    awaitStatus(stage, text("heatmap.loaded", 7), () -> respond(current, 200, ASYMMETRIC));
                }
                saveEvidence(stage, "02-conteudo");
                runOnFx(() -> {
                    assertEquals(State.CONTENT, state(view(stage)).getState());
                    assertEquals(PlayerHeatmapView.DetailLevel.ZONES, view(stage).getDetailLevel());
                    assertEquals("4 s", ((Label) stage.getScene().lookup("#heatmapMaximum")).getText());
                    assertTrue(stage.getScene().lookup("#heatmapLegend").isVisible());
                    verifyAsymmetricRendering(stage);
                    // Clicking the already selected detail keeps it active without reloading.
                    detailToggle(stage, "#heatmapDetailZones").fire();
                    assertTrue(detailToggle(stage, "#heatmapDetailZones").isSelected());
                });
                server.setSoTimeout(250);
                assertThrows(SocketTimeoutException.class, () -> server.accept().close(),
                        "Re-selecting the active detail level must not trigger another request");
                server.setSoTimeout(WAIT_SECONDS * 1000);

                CountDownLatch resized = new CountDownLatch(1);
                double previousScale = onFx(() -> field(stage).fieldTransform().orElseThrow().scale());
                runOnFx(() -> {
                    stage.getScene().widthProperty().addListener((observable, oldValue, newValue) -> resized.countDown());
                    stage.setWidth(stage.getWidth() - 230);
                });
                assertTrue(resized.await(WAIT_SECONDS, TimeUnit.SECONDS), "The scene should resize");
                runOnFx(() -> {
                    view(stage).layout();
                    assertTrue(field(stage).fieldTransform().orElseThrow().scale() < previousScale);
                    verifyAsymmetricRendering(stage);
                });

                runOnFx(() -> view(stage).setPlayerId(8));
                try (Socket current = server.accept()) {
                    readRequest(current, 8, 4, 6);
                    awaitStatus(stage, text("heatmap.empty", 8),
                            () -> respond(current, 200, ZERO));
                }
                runOnFx(() -> {
                    assertEquals(State.EMPTY, state(view(stage)).getState());
                    assertFalse(stage.getScene().lookup("#heatmapLegend").isVisible());
                    CanvasSample sample = sample(stage);
                    for (int row = 0; row < 4; row++) {
                        for (int col = 0; col < 6; col++) {
                            assertColor(FieldCanvas.GRASS, sample.cell(4, 6, row, col));
                        }
                    }
                });
                saveEvidence(stage, "03-vazio");

                runOnFx(() -> {
                    ToggleButton zones = detailToggle(stage, "#heatmapDetailZones");
                    ToggleButton medium = detailToggle(stage, "#heatmapDetailMedium");
                    zones.requestFocus();
                    pressKey(zones, KeyCode.RIGHT);
                    assertSame(medium, stage.getScene().getFocusOwner(),
                            "Right arrow should move to the Medium detail toggle");
                    pressKey(medium, KeyCode.SPACE);
                });
                try (Socket current = server.accept()) {
                    readRequest(current, 8, 10, 15);
                    awaitStatus(stage, UNAVAILABLE, () -> respond(current, 503, "{}"));
                }
                runOnFx(() -> {
                    assertEquals(State.ERROR, state(view(stage)).getState());
                    assertFalse(detailToggle(stage, "#heatmapDetailMedium").isDisabled());
                    assertFalse(stage.getScene().lookup("#heatmapLegend").isVisible());
                    assertTrue(retry(stage).isVisible());
                    resizeView(stage, 220, 300);
                    assertWhole((Label) state(view(stage)).lookup(".data-state-message"));
                    assertTrue(retry(stage).localToScene(retry(stage).getBoundsInLocal()).getMaxY() <= 300);
                });
                saveEvidence(stage, "04-erro-estreito");
                runOnFx(() -> retry(stage).fire());
                try (Socket current = server.accept()) {
                    readRequest(current, 8, 10, 15);
                    runOnFx(() -> {
                        assertEquals(State.LOADING, state(view(stage)).getState());
                        assertFalse(retry(stage).isVisible());
                    });
                    awaitStatus(stage, text("heatmap.loaded", 8), () -> respond(current, 200, grid(10, 15, 4)));
                }
                saveEvidence(stage, "05-recuperado");
                runOnFx(() -> detailToggle(stage, "#heatmapDetailZones").fire());
                try (Socket current = server.accept()) {
                    var request = readRequest(current, 8, 4, 6);
                    runOnFx(() -> view(stage).setPlayerId(null));
                    assertEquals(-1, request.read(), "Clearing the selection should disconnect the request");
                    assertEquals(text("heatmap.noPlayer"), onFx(() -> message(view(stage))));
                }
            } finally {
                runOnFx(() -> closeView(stage));
            }
        }
    }

    @Test
    void cancelsWhileHiddenOrDetachedAndReloadsWhenShownAgain() throws Exception {
        try (ServerSocket server = new ServerSocket()) {
            server.bind(new InetSocketAddress("127.0.0.1", 0));
            server.setSoTimeout(WAIT_SECONDS * 1000);
            AnalyticsApiClient client = client("http://127.0.0.1:" + server.getLocalPort());
            PlayerHeatmapView view = onFx(() -> new PlayerHeatmapView(client));
            String deferred = text("heatmap.pendingDisplay", 7);

            // Selecting before the view is attached defers the request.
            runOnFx(() -> {
                view.setPlayerId(7);
                assertNull(pending(view));
                assertEquals(deferred, message(view));
            });
            Stage stage = onFx(() -> {
                Stage window = new Stage();
                window.setScene(new Scene(view, 700, 500));
                assertNull(pending(view), "A hidden window must not start requests");
                window.show();
                return window;
            });
            try {
                // Replacing the scene root, as SceneManager does.
                try (Socket held = server.accept()) {
                    var request = readRequest(held, 7, 10, 15);
                    runOnFx(() -> stage.getScene().setRoot(new VBox()));
                    assertEquals(-1, request.read(), "Replacing the root should disconnect the request");
                    runOnFx(() -> {
                        assertNull(pending(view));
                        assertEquals(deferred, message(view));
                    });
                }
                runOnFx(() -> stage.getScene().setRoot(view));

                // Closing the window.
                try (Socket held = server.accept()) {
                    var request = readRequest(held, 7, 10, 15);
                    runOnFx(stage::close);
                    assertEquals(-1, request.read(), "Closing the window should disconnect the request");
                    runOnFx(() -> assertNull(pending(view)));
                }
                runOnFx(stage::show);
                try (Socket current = server.accept()) {
                    readRequest(current, 7, 10, 15);
                    awaitStatus(stage, text("heatmap.loaded", 7), () -> respond(current, 200, grid(10, 15, 4)));
                }

                // A finished load is reused.
                runOnFx(() -> {
                    stage.close();
                    stage.show();
                    stage.getScene().setRoot(new VBox());
                    stage.getScene().setRoot(view);
                    assertNull(pending(view), "A loaded heatmap should not be requested again");
                    assertEquals(text("heatmap.loaded", 7), message(view));
                    assertTrue(stage.getScene().lookup("#heatmapLegend").isVisible());
                });
            } finally {
                runOnFx(() -> closeView(stage));
            }
        }
    }

    @Test
    void discardsResultsOfASupersededPlayerAndRejectsInvalidGrids() throws Exception {
        try (ServerSocket server = new ServerSocket()) {
            server.bind(new InetSocketAddress("127.0.0.1", 0));
            server.setSoTimeout(WAIT_SECONDS * 1000);
            Stage stage = openView(client("http://127.0.0.1:" + server.getLocalPort()));
            try {
                // Switching players while the server holds the response.
                runOnFx(() -> view(stage).setPlayerId(7));
                try (Socket held = server.accept()) {
                    var request = readRequest(held, 7, 10, 15);
                    runOnFx(() -> view(stage).setPlayerId(8));
                    assertEquals(-1, request.read(), "Switching players should disconnect the request");
                }

                // The result for player 8 completes, but its callback is still queued behind this
                // FX event when player 9 is selected.
                try (Socket completed = server.accept()) {
                    readRequest(completed, 8, 10, 15);
                    runOnFx(() -> {
                        Task<?> task = pending(view(stage));
                        try {
                            respond(completed, 200, grid(10, 15, 4));
                            task.get(WAIT_SECONDS, TimeUnit.SECONDS);
                        } catch (Exception exception) {
                            throw new AssertionError(exception);
                        }
                        view(stage).setPlayerId(9);
                    });
                }
                try (Socket current = server.accept()) {
                    readRequest(current, 9, 10, 15);
                    runOnFx(() -> {
                        assertEquals(text("heatmap.loading", 9), message(view(stage)));
                        assertFalse(stage.getScene().lookup("#heatmapLegend").isVisible());
                        assertNotNull(pending(view(stage)));
                        assertColor(FieldCanvas.GRASS, sample(stage).cell(10, 15, 0, 0));
                    });
                    awaitStatus(stage, INVALID, () -> respond(current, 200, ASYMMETRIC));
                }

                runOnFx(() -> detailToggle(stage, "#heatmapDetailZones").fire());
                try (Socket current = server.accept()) {
                    readRequest(current, 9, 4, 6);
                    awaitStatus(stage, INVALID, () -> respond(current, 200, grid(4, 6, -1)));
                }
                runOnFx(() -> {
                    assertFalse(detailToggle(stage, "#heatmapDetailZones").isDisabled());
                    assertTrue(retry(stage).isVisible());
                    assertFalse(stage.getScene().lookup("#heatmapLegend").isVisible());
                });
            } finally {
                runOnFx(() -> closeView(stage));
            }
        }
    }

    @Test
    void keepsLayoutStableAndTextWholeAcrossLoadsAndSmallSizes() throws Exception {
        try (ServerSocket server = new ServerSocket()) {
            server.bind(new InetSocketAddress("127.0.0.1", 0));
            server.setSoTimeout(WAIT_SECONDS * 1000);
            Stage stage = openView(client("http://127.0.0.1:" + server.getLocalPort()));
            try {
                double initial = onFx(() -> laidOut(stage).getHeight());
                runOnFx(() -> view(stage).setPlayerId(7));
                try (Socket current = server.accept()) {
                    readRequest(current, 7, 10, 15);
                    assertEquals(initial, onFx(() -> laidOut(stage).getHeight()), 0.01);
                    awaitStatus(stage, text("heatmap.loaded", 7), () -> respond(current, 200, grid(10, 15, 4)));
                }
                assertEquals(initial, onFx(() -> laidOut(stage).getHeight()), 0.01);

                runOnFx(() -> {
                    resizeView(stage, 220, 300);
                    assertWhole(status(stage));
                    assertTrue(stage.getScene().lookup("#heatmapLegend").isVisible());
                    resizeView(stage, 126, 182);
                    assertTrue(field(stage).fieldTransform().isEmpty());
                    assertFalse(stage.getScene().lookup("#heatmapLegend").isVisible());
                    resizeView(stage, 700, 500);
                    assertTrue(stage.getScene().lookup("#heatmapLegend").isVisible());
                });
            } finally {
                runOnFx(() -> closeView(stage));
            }
        }
    }

    @Test
    void fitsEntireHeatmapWithoutScrollingAt1000x780AndRemainsUsableInSmallWindows() throws Exception {
        String matchId = "d397f39a-cf9c-4f65-b376-96ce5d0bbfc8";
        String matchFile = "final-sub20.json";
        try (ServerSocket server = new ServerSocket()) {
            server.bind(new InetSocketAddress("127.0.0.1", 0));
            server.setSoTimeout(WAIT_SECONDS * 1000);
            AnalyticsApiClient client = client("http://127.0.0.1:" + server.getLocalPort());
            Stage stage = onFx(() -> {
                Stage window = new Stage();
                window.setScene(new Scene(new Pane(), 1000, 780));
                SceneManager scenes = new SceneManager(window) {
                    @Override
                    public AnalyticsApiClient apiClient() {
                        return client;
                    }

                    @Override
                    public AnalyticsApiClient overviewClient(String id) {
                        return new OverviewStub(List.of(
                                new TrackedEntitySummary(7, "player", 1, 10),
                                new TrackedEntitySummary(8, "player", 2, 10)));
                    }
                };
                scenes.showDashboard(matchId, matchFile);
                return window;
            });
            try {
                try (Socket players = server.accept()) {
                    assertEquals("GET /api/v1/analytics/players?matchId=" + matchId + " HTTP/1.1",
                            readRequestLine(players));
                    respond(players, 200, """
                            [
                              {"id":7,"type":"player","team_id":1,"frame_count":10},
                              {"id":8,"type":"player","team_id":2,"frame_count":10}
                            ]
                            """);
                }
                awaitMatchPlayersLoaded(stage);
                runOnFx(() -> {
                    @SuppressWarnings("unchecked")
                    var selector = (javafx.scene.control.ComboBox<TrackedEntitySummary>) stage.getScene()
                            .lookup("#playerSelector");
                    selector.getSelectionModel().selectFirst();
                    ((Button) stage.getScene().lookup("#analyzeButton")).fire();
                });

                CountDownLatch statsLoaded = new CountDownLatch(1);
                runOnFx(() -> {
                    Label distance = (Label) stage.getScene().lookup("#distanceValue");
                    distance.textProperty().addListener((obs, oldVal, newVal) -> {
                        if ("1,23 km".equals(newVal)) {
                            statsLoaded.countDown();
                        }
                    });
                });
                try (Socket first = server.accept(); Socket second = server.accept()) {
                    String firstLine = readRequestLine(first);
                    String secondLine = readRequestLine(second);
                    String heatmapRoute = "GET /api/v1/analytics/player/7/heatmap?rows=10&cols=15&matchId="
                            + matchId + " HTTP/1.1";
                    String statsRoute = "GET /api/v1/analytics/player/7/stats?matchId=" + matchId + " HTTP/1.1";
                    boolean heatmapFirst = firstLine.equals(heatmapRoute);
                    assertEquals(heatmapRoute, heatmapFirst ? firstLine : secondLine);
                    assertEquals(statsRoute, heatmapFirst ? secondLine : firstLine);
                    respond(heatmapFirst ? second : first, 200,
                            "{\"totalDistance\":1234.5,\"maxSpeed\":5,\"maxSpeedKmh\":21.8}");
                    assertTrue(statsLoaded.await(WAIT_SECONDS, TimeUnit.SECONDS));
                    awaitStatus(stage, text("heatmap.loaded", 7),
                            () -> respond(heatmapFirst ? first : second, 200, grid(10, 15, 4)));
                }

                runOnFx(() -> {
                    Label match = (Label) stage.getScene().lookup("#matchLabel");
                    assertEquals(text("match.uploaded", matchFile), match.getText());
                    assertFalse(match.getText().contains(matchId), "UUID should not be the primary match label");
                    assertNotNull(match.getTooltip());
                    assertEquals(text("match.code", matchId), match.getTooltip().getText());
                    assertEquals(text("match.code", matchId), match.getAccessibleHelp());

                    ScrollPane scroll = (ScrollPane) stage.getScene().getRoot();
                    scroll.applyCss();
                    scroll.layout();
                    assertEquals(1000, stage.getScene().getWidth(), 1.0);
                    assertEquals(780, stage.getScene().getHeight(), 1.0);
                    assertTrue(scroll.getContent().getBoundsInLocal().getHeight()
                                    <= scroll.getViewportBounds().getHeight() + 0.5,
                            "Player analysis should fit in 1000x780 without vertical scroll");
                    Node vbar = scroll.lookup(".scroll-bar:vertical");
                    if (vbar != null) {
                        assertFalse(vbar.isVisible(), "Vertical scrollbar should not be visible in 1000x780");
                    }

                    Bounds viewport = scroll.lookup(".viewport").localToScene(
                            scroll.lookup(".viewport").getLayoutBounds());
                    FieldCanvas canvas = field(stage);
                    FieldTransform transform = canvas.fieldTransform().orElseThrow();
                    Rectangle2D pitch = transform.fromTracking(FieldGeometry.BOUNDARY);
                    assertEquals(pitch.getWidth() / FieldGeometry.LENGTH,
                            pitch.getHeight() / FieldGeometry.WIDTH, 1e-6,
                            "Pitch should preserve exact 105:68 aspect ratio");
                    Bounds fieldInScene = canvas.localToScene(canvas.getBoundsInLocal());
                    assertTrue(fieldInScene.getMinY() + pitch.getMinY() >= viewport.getMinY() - 0.5,
                            "Top of pitch should be visible without scrolling");
                    assertTrue(fieldInScene.getMinY() + pitch.getMaxY() <= viewport.getMaxY() + 0.5,
                            "Bottom of pitch should be visible without scrolling");
                    Bounds legendBounds = stage.getScene().lookup("#heatmapLegend")
                            .localToScene(stage.getScene().lookup("#heatmapLegend").getBoundsInLocal());
                    assertTrue(legendBounds.getMaxY() <= viewport.getMaxY() + 0.5,
                            "Heatmap legend should be visible without scrolling in 1000x780");
                    Bounds statusBounds = status(stage).localToScene(status(stage).getBoundsInLocal());
                    assertTrue(statusBounds.getMaxY() <= viewport.getMaxY() + 0.5,
                            "Heatmap status should be visible without scrolling in 1000x780");
                });
                saveSceneEvidence(stage, "06-analise-1000x780-medio");

                // Switch detail level using keyboard Tab + Arrow without a Refresh button.
                runOnFx(() -> {
                    Node selector = stage.getScene().lookup("#playerList");
                    selector.requestFocus();
                    pressKey(selector, KeyCode.TAB);
                    ToggleButton medium = detailToggle(stage, "#heatmapDetailMedium");
                    assertSame(medium, stage.getScene().getFocusOwner(),
                            "Tab from player selector should reach the active detail toggle");
                    pressKey(medium, KeyCode.LEFT);
                    ToggleButton zones = detailToggle(stage, "#heatmapDetailZones");
                    assertSame(zones, stage.getScene().getFocusOwner(),
                            "Left arrow should reach and select the Zones detail toggle");
                    assertTrue(zones.isSelected());
                });
                try (Socket current = server.accept()) {
                    assertEquals("GET /api/v1/analytics/player/7/heatmap?rows=4&cols=6&matchId="
                            + matchId + " HTTP/1.1", readRequestLine(current));
                    awaitStatus(stage, text("heatmap.loaded", 7), () -> respond(current, 200, ASYMMETRIC));
                }
                saveSceneEvidence(stage, "07-analise-1000x780-zonas");

                // Arrow right moves through Medium and then Detailed, applying each immediately.
                runOnFx(() -> {
                    ToggleButton zones = detailToggle(stage, "#heatmapDetailZones");
                    pressKey(zones, KeyCode.RIGHT);
                    ToggleButton medium = detailToggle(stage, "#heatmapDetailMedium");
                    assertSame(medium, stage.getScene().getFocusOwner());
                    assertTrue(medium.isSelected());
                });
                try (Socket current = server.accept()) {
                    assertEquals("GET /api/v1/analytics/player/7/heatmap?rows=10&cols=15&matchId="
                            + matchId + " HTTP/1.1", readRequestLine(current));
                    awaitStatus(stage, text("heatmap.loaded", 7), () -> respond(current, 200, grid(10, 15, 4)));
                }
                runOnFx(() -> {
                    ToggleButton medium = detailToggle(stage, "#heatmapDetailMedium");
                    pressKey(medium, KeyCode.RIGHT);
                    ToggleButton detailed = detailToggle(stage, "#heatmapDetailDetailed");
                    assertSame(detailed, stage.getScene().getFocusOwner());
                    assertTrue(detailed.isSelected());
                });
                try (Socket current = server.accept()) {
                    assertEquals("GET /api/v1/analytics/player/7/heatmap?rows=20&cols=30&matchId="
                            + matchId + " HTTP/1.1", readRequestLine(current));
                    awaitStatus(stage, text("heatmap.loaded", 7), () -> respond(current, 200, grid(20, 30, 3)));
                }
                saveSceneEvidence(stage, "08-analise-1000x780-detalhado");

                // Small window remains usable with scroll, legible controls, and a valid pitch.
                CountDownLatch shrunk = new CountDownLatch(1);
                runOnFx(() -> {
                    double chromeW = stage.getWidth() - stage.getScene().getWidth();
                    double chromeH = stage.getHeight() - stage.getScene().getHeight();
                    stage.getScene().widthProperty().addListener((obs, oldV, newV) -> {
                        if (Math.abs(stage.getScene().getWidth() - 320) <= 2
                                && Math.abs(stage.getScene().getHeight() - 240) <= 2) {
                            shrunk.countDown();
                        }
                    });
                    stage.getScene().heightProperty().addListener((obs, oldV, newV) -> {
                        if (Math.abs(stage.getScene().getWidth() - 320) <= 2
                                && Math.abs(stage.getScene().getHeight() - 240) <= 2) {
                            shrunk.countDown();
                        }
                    });
                    stage.setWidth(320 + chromeW);
                    stage.setHeight(240 + chromeH);
                });
                assertTrue(shrunk.await(WAIT_SECONDS, TimeUnit.SECONDS), "Stage should resize to 320x240");
                runOnFx(() -> {
                    ScrollPane scroll = (ScrollPane) stage.getScene().getRoot();
                    scroll.applyCss();
                    scroll.layout();
                    assertTrue(scroll.getContent().getBoundsInLocal().getHeight()
                                    > scroll.getViewportBounds().getHeight(),
                            "320x240 should enable scrolling instead of crushing the pitch");
                    scroll.setVvalue(0);
                    scroll.layout();
                    Label match = (Label) stage.getScene().lookup("#matchLabel");
                    assertTrue(match.getHeight() + 0.5 >= match.prefHeight(match.getWidth()));
                    scroll.setVvalue(1);
                    scroll.layout();
                    assertTrue(field(stage).fieldTransform().isPresent(),
                            "Pitch should remain drawable in a 320x240 window");
                });
                saveSceneEvidence(stage, "09-analise-320x240");

                // Unavailable match (404) hides retry, disables detail toggles, and keeps focus inside the panel.
                runOnFx(() -> {
                    ToggleButton zones = detailToggle(stage, "#heatmapDetailZones");
                    zones.requestFocus();
                    pressKey(zones, KeyCode.SPACE);
                });
                try (Socket current = server.accept()) {
                    assertEquals("GET /api/v1/analytics/player/7/heatmap?rows=4&cols=6&matchId="
                            + matchId + " HTTP/1.1", readRequestLine(current));
                    awaitStatus(stage, text("match.unavailable"), () -> respond(current, 404, "{}"));
                }
                runOnFx(() -> {
                    assertFalse(retry(stage).isVisible());
                    assertTrue(detailToggle(stage, "#heatmapDetailZones").isDisabled());
                    assertTrue(detailToggle(stage, "#heatmapDetailMedium").isDisabled());
                    assertTrue(detailToggle(stage, "#heatmapDetailDetailed").isDisabled());
                    assertSame(state(view(stage)), stage.getScene().getFocusOwner());
                });
            } finally {
                runOnFx(() -> closeView(stage));
            }
        }
    }

    @Test
    void keepsMarkingsWhiteOverHotCells() throws Exception {
        runOnFx(() -> {
            FieldCanvas field = new FieldCanvas();
            field.setHeatmap(new HeatmapLayer(new HeatmapGrid(1, 1, new double[][] {{4}})));
            // 20 px per metre makes every marking wide enough to cover whole pixels.
            field.resize(105 * 20 + 24, 68 * 20 + 24);
            field.layout();
            PixelReader pixels = field.snapshot(null, null).getPixelReader();
            FieldTransform transform = field.fieldTransform().orElseThrow();
            assertColor(FieldCanvas.GRASS.interpolate(HOT, 0.65), pixelAt(pixels, transform, 30, 10));
            double[][] markings = {
                    {30, 0}, {52.5, 10}, {52.5 + 9.15, 34}, {16.5, 30}, {105 - 16.5, 30}, {5.5, 30}, {11, 34}
            };
            for (double[] metres : markings) {
                assertColor(Color.WHITE, pixelAt(pixels, transform, metres[0], metres[1]));
            }
        });
    }

    @Test
    void rendersDistinctPlayersFromTheSampleBackend() throws Exception {
        String backend = System.getProperty("heatmap.test.backend.url");
        assumeTrue(backend != null, "Set heatmap.test.backend.url to a local instance of the sample API");
        Stage stage = openView(client(backend));
        try {
            awaitStatus(stage, text("heatmap.loaded", 2), () -> runOnFx(() -> view(stage).setPlayerId(2)));
            CanvasSample playerTwo = onFx(() -> sample(stage));
            awaitStatus(stage, text("heatmap.loaded", 7), () -> runOnFx(() -> view(stage).setPlayerId(7)));
            CanvasSample playerSeven = onFx(() -> sample(stage));

            // Sample players start near (38, 20) and (60, 48) metres, respectively.
            assertTrue(playerTwo.cell(10, 15, 2, 5).getRed() > FieldCanvas.GRASS.getRed());
            assertColor(FieldCanvas.GRASS, playerSeven.cell(10, 15, 2, 5));
            assertTrue(playerSeven.cell(10, 15, 7, 8).getRed() > FieldCanvas.GRASS.getRed());
            assertColor(FieldCanvas.GRASS, playerTwo.cell(10, 15, 7, 8));
        } finally {
            runOnFx(() -> closeView(stage));
        }
    }

    private static Color pixelAt(PixelReader pixels, FieldTransform transform, double x, double y) {
        var point = transform.fromTracking(x, y);
        return pixels.getColor((int) point.getX(), (int) point.getY());
    }

    private static String grid(int rows, int cols, double first) {
        double[][] cells = new double[rows][cols];
        cells[0][0] = first;
        return "{\"rows\":" + rows + ",\"cols\":" + cols + ",\"grid\":" + Arrays.deepToString(cells) + "}";
    }

    private static Task<?> pending(PlayerHeatmapView view) {
        try {
            var field = PlayerHeatmapView.class.getDeclaredField("pending");
            field.setAccessible(true);
            return (Task<?>) field.get(view);
        } catch (ReflectiveOperationException exception) {
            throw new AssertionError(exception);
        }
    }

    private static FieldCanvas laidOut(Stage stage) {
        view(stage).applyCss();
        view(stage).layout();
        return field(stage);
    }

    /** Resizes the root directly, which is synchronous and not limited by window decorations. */
    private static void resizeView(Stage stage, double width, double height) {
        PlayerHeatmapView view = view(stage);
        view.resize(width, height);
        view.applyCss();
        view.layout();
    }

    private static void assertWhole(Label label) {
        assertTrue(label.getHeight() + 0.5 >= label.prefHeight(label.getWidth()), "The label should not be cut");
        assertTrue(label.getBoundsInParent().getMaxY() <= ((VBox) label.getParent()).getHeight() + 0.5,
                "The label should fit in the view");
    }

    private static void verifyAsymmetricRendering(Stage stage) {
        CanvasSample sample = sample(stage);
        assertColor(FieldCanvas.GRASS.interpolate(HOT, 0.65), sample.cell(4, 6, 0, 5));
        // A quarter of the maximum: 0.25 + (0.65 - 0.25) / 4.
        assertColor(FieldCanvas.GRASS.interpolate(HOT, 0.35), sample.cell(4, 6, 3, 0));
        assertColor(FieldCanvas.GRASS, sample.cell(4, 6, 0, 0));
        assertColor(FieldCanvas.GRASS, sample.cell(4, 6, 3, 5));
        assertColor(FieldCanvas.GRASS, sample.pixels().getColor(3, 3));
    }

    private static CanvasSample sample(Stage stage) {
        PlayerHeatmapView view = view(stage);
        view.applyCss();
        view.layout();
        FieldCanvas field = field(stage);
        return new CanvasSample(field.snapshot(null, null).getPixelReader(), field.fieldTransform().orElseThrow());
    }

    private record CanvasSample(PixelReader pixels, FieldTransform transform) {
        Color cell(int rows, int cols, int row, int col) {
            Rectangle2D cell = transform.heatmapCell(rows, cols, row, col);
            // The offset avoids pitch markings (halfway line, penalty and goal areas) across preset grids.
            int x = (int) (cell.getMinX() + 0.45 * cell.getWidth());
            int y = (int) (cell.getMinY() + 0.38 * cell.getHeight());
            return pixels.getColor(x, y);
        }
    }

    private static void assertColor(Color expected, Color actual) {
        assertEquals(expected.getRed(), actual.getRed(), 0.025, "Red");
        assertEquals(expected.getGreen(), actual.getGreen(), 0.025, "Green");
        assertEquals(expected.getBlue(), actual.getBlue(), 0.025, "Blue");
        assertEquals(1, actual.getOpacity());
    }

    private static Stage openView(AnalyticsApiClient client) throws Exception {
        return onFx(() -> {
            Stage stage = new Stage();
            stage.setScene(new Scene(new PlayerHeatmapView(client), 700, 500));
            stage.show();
            return stage;
        });
    }

    private static void closeView(Stage stage) {
        stage.close();
    }

    private static PlayerHeatmapView view(Stage stage) {
        if (stage.getScene().getRoot() instanceof PlayerHeatmapView heatmap) {
            return heatmap;
        }
        return (PlayerHeatmapView) stage.getScene().lookup("#playerHeatmap");
    }

    private static Label status(Stage stage) {
        return (Label) stage.getScene().lookup("#heatmapStatus");
    }

    private static DataStateView state(PlayerHeatmapView view) {
        return (DataStateView) view.lookup("#heatmapDataState");
    }

    private static String message(PlayerHeatmapView view) {
        DataStateView state = state(view);
        return state.getState() == State.CONTENT
                ? ((Label) view.lookup("#heatmapStatus")).getText()
                : state.getAccessibleText();
    }

    private static Button retry(Stage stage) {
        return (Button) state(view(stage)).lookup(".data-state-retry");
    }

    private static void saveEvidence(Stage stage, String name) throws Exception {
        String directory = System.getProperty("heatmap.test.evidence.dir");
        if (directory == null) {
            return;
        }
        BufferedImage image = onFx(() -> {
            var snapshot = view(stage).snapshot(null, null);
            int width = (int) snapshot.getWidth();
            int height = (int) snapshot.getHeight();
            int[] pixels = new int[width * height];
            snapshot.getPixelReader().getPixels(0, 0, width, height,
                    PixelFormat.getIntArgbInstance(), pixels, 0, width);
            var result = new BufferedImage(width, height, BufferedImage.TYPE_INT_ARGB);
            result.setRGB(0, 0, width, height, pixels, 0, width);
            return result;
        });
        Path target = Files.createDirectories(Path.of(directory)).resolve(name + ".png");
        assertTrue(ImageIO.write(image, "png", target.toFile()));
    }

    private static void saveSceneEvidence(Stage stage, String name) throws Exception {
        String directory = System.getProperty("heatmap.test.evidence.dir");
        if (directory == null) {
            return;
        }
        BufferedImage image = onFx(() -> {
            stage.getScene().getRoot().applyCss();
            stage.getScene().getRoot().layout();
            var snapshot = stage.getScene().snapshot(null);
            int width = (int) snapshot.getWidth();
            int height = (int) snapshot.getHeight();
            int[] pixels = new int[width * height];
            snapshot.getPixelReader().getPixels(0, 0, width, height,
                    PixelFormat.getIntArgbInstance(), pixels, 0, width);
            var result = new BufferedImage(width, height, BufferedImage.TYPE_INT_ARGB);
            result.setRGB(0, 0, width, height, pixels, 0, width);
            return result;
        });
        Path target = Files.createDirectories(Path.of(directory)).resolve(name + ".png");
        assertTrue(ImageIO.write(image, "png", target.toFile()));
    }

    private static void awaitMatchPlayersLoaded(Stage stage) throws Exception {
        long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(WAIT_SECONDS);
        while (System.nanoTime() < deadline) {
            boolean loaded = onFx(() -> {
                @SuppressWarnings("unchecked")
                var selector = (javafx.scene.control.ComboBox<TrackedEntitySummary>) stage.getScene()
                        .lookup("#playerSelector");
                return selector != null && selector.getItems().size() == 2;
            });
            if (loaded) {
                return;
            }
            Thread.sleep(25);
        }
        throw new AssertionError("Timed out waiting for uploaded match players");
    }

    private static FieldCanvas field(Stage stage) {
        return (FieldCanvas) stage.getScene().lookup("#heatmapField");
    }

    private static ToggleButton detailToggle(Stage stage, String selector) {
        return (ToggleButton) stage.getScene().lookup(selector);
    }

    private static void pressKey(Node target, KeyCode key) {
        Event.fireEvent(target, new KeyEvent(KeyEvent.KEY_PRESSED, "", "", key, false, false, false, false));
        Event.fireEvent(target, new KeyEvent(KeyEvent.KEY_RELEASED, "", "", key, false, false, false, false));
    }

    private static AnalyticsApiClient client(String url) {
        return new AnalyticsApiClient(AnalyticsApiConfig.of(url));
    }

    private static String requestLine(int player, int rows, int cols) {
        return "GET /api/v1/analytics/player/" + player + "/heatmap?rows=" + rows + "&cols=" + cols + " HTTP/1.1";
    }

    private static BufferedReader readRequest(Socket socket, int player, int rows, int cols) throws IOException {
        BufferedReader reader = requestReader(socket);
        assertEquals(requestLine(player, rows, cols), reader.readLine());
        readHeaders(reader);
        return reader;
    }

    private static String readRequestLine(Socket socket) throws IOException {
        BufferedReader reader = requestReader(socket);
        String line = reader.readLine();
        readHeaders(reader);
        return line;
    }

    private static void readHeaders(BufferedReader reader) throws IOException {
        String line;
        do {
            line = reader.readLine();
            assertNotNull(line, "Expected complete HTTP request headers");
        } while (!line.isEmpty());
    }

    private static BufferedReader requestReader(Socket socket) throws IOException {
        socket.setSoTimeout(WAIT_SECONDS * 1000);
        return new BufferedReader(new InputStreamReader(socket.getInputStream(), StandardCharsets.US_ASCII));
    }

    private static void respond(Socket socket, int status, String json) throws IOException {
        byte[] body = json.getBytes(StandardCharsets.UTF_8);
        var output = socket.getOutputStream();
        String headers = "HTTP/1.1 " + status + " Test\r\nContent-Type: application/json\r\nContent-Length: "
                + body.length + "\r\nConnection: close\r\n\r\n";
        output.write(headers.getBytes(StandardCharsets.US_ASCII));
        output.write(body);
    }

    private static void awaitStatus(Stage stage, String expected, CheckedAction trigger) throws Exception {
        CountDownLatch changed = new CountDownLatch(1);
        ChangeListener<State> listener = (observable, oldValue, newValue) -> {
            if (expected.equals(message(view(stage)))) {
                changed.countDown();
            }
        };
        runOnFx(() -> state(view(stage)).stateProperty().addListener(listener));
        try {
            trigger.run();
            assertTrue(changed.await(WAIT_SECONDS, TimeUnit.SECONDS),
                    () -> "Expected status: " + expected);
        } finally {
            runOnFx(() -> state(view(stage)).stateProperty().removeListener(listener));
        }
    }

    private static void runOnFx(Runnable action) throws Exception {
        onFx(() -> {
            action.run();
            return null;
        });
    }

    private static <T> T onFx(Callable<T> action) throws Exception {
        FutureTask<T> task = new FutureTask<>(action);
        Platform.runLater(task);
        return task.get(WAIT_SECONDS, TimeUnit.SECONDS);
    }

    @FunctionalInterface
    private interface CheckedAction {
        void run() throws Exception;
    }
}
