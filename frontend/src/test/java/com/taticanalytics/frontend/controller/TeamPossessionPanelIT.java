package com.taticanalytics.frontend.controller;

import static com.taticanalytics.frontend.text.UiText.text;
import static org.junit.jupiter.api.Assertions.assertAll;
import static org.junit.jupiter.api.Assertions.assertDoesNotThrow;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.awt.image.BufferedImage;
import java.io.BufferedReader;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.net.SocketTimeoutException;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.Callable;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.logging.Handler;
import java.util.logging.LogRecord;
import java.util.logging.Logger;

import javax.imageio.ImageIO;

import com.fasterxml.jackson.databind.JavaType;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.taticanalytics.frontend.client.AnalyticsApiClient;
import com.taticanalytics.frontend.client.AnalyticsApiConfig;
import com.taticanalytics.frontend.client.ApiErrorTranslator;
import com.taticanalytics.frontend.component.DataStateView.State;
import com.taticanalytics.frontend.model.TeamPossessionSummary;
import com.taticanalytics.frontend.text.UiText;

import javafx.application.Platform;
import javafx.concurrent.Task;
import javafx.fxml.FXMLLoader;
import javafx.geometry.Bounds;
import javafx.scene.AccessibleRole;
import javafx.scene.Node;
import javafx.scene.Parent;
import javafx.scene.Scene;
import javafx.scene.control.Button;
import javafx.scene.control.Label;
import javafx.scene.control.Labeled;
import javafx.scene.control.Tab;
import javafx.scene.control.TabPane;
import javafx.scene.image.WritableImage;
import javafx.scene.layout.GridPane;
import javafx.scene.layout.VBox;
import javafx.scene.text.Text;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfSystemProperty;

/**
 * Opt-in JavaFX window integration test for the embeddable team possession panel (TA-95).
 *
 * <p>Run on an isolated desktop session to avoid stealing focus:
 * {@code mvn -f frontend/pom.xml "-Dtest=TeamPossessionPanelIT" test}.
 * Pass {@code -Dta95.backend-url=http://127.0.0.1:<port>} to also verify against a live Java core.
 */
class TeamPossessionPanelIT extends TeamPossessionPanelSupport {
    private static final String IDLE = text("teamPossession.idle");
    private static final String LOADING = text("teamPossession.loading");
    private static final String EMPTY =
            text("teamPossession.empty");
    private static final String ZERO =
            text("teamPossession.zero", text("value.zeroDuration"));
    private static final String NO_COMPARABLE =
            text("teamPossession.noComparableTeams", text("teamPossession.team1"), text("teamPossession.team2"));
    private static final String INVALID_DATA =
            text("teamPossession.invalid");
    private static final String INVALID_JSON =
            text("api.deserialization");
    private static final String INVALID_CONFIG =
            text("api.configuration");
    private static final String CONNECTION_FAILURE = text("api.connection");
    private static final String SERVER_FAILURE =
            text("api.http.serverError", text("api.http.code", 503));
    private static final String INVALID_RADIUS = text("api.http.invalid") + text("api.http.code", 400) + ": "
            + "Parameter 'radius' must be a finite number strictly between 0 and 50 meters";
    private static final String TEAMS_PATH = "/api/v1/analytics/possession/teams";

    @Test
    void rendersControlledTwoTeamPossessionStaysResponsiveAndExplainsUnattributedTime() throws Exception {
        try (ServerSocket server = bindLoopbackServer()) {
            usePort(server.getLocalPort());
            LoadedPanel loaded = loadEmbeddedPanel(true);

            AtomicBoolean hostButtonClicked = new AtomicBoolean(false);
            Button hostButton = new Button("Ação da tela");
            hostButton.setOnAction(event -> hostButtonClicked.set(true));

            CountDownLatch rendered = onFx(() -> {
                VBox host = new VBox(12.0, hostButton, loaded.root());
                host.setPrefWidth(560.0);
                CountDownLatch done = observeVisibility(loaded.comparisonContainer(), true);
                stage.setScene(new Scene(host, 560.0, 360.0));
                stage.show();
                return done;
            });

            try (Socket connection = server.accept()) {
                readRequest(connection, "/api/v1/analytics/possession/teams");
                onFx(() -> {
                    assertEquals(State.LOADING, loaded.possessionState().getState());
                    assertEquals(LOADING, loaded.statusLabel().getText());
                    assertTrue(loaded.loadingIndicator().isVisible());
                    assertTrue(loaded.refreshButton().isDisabled());
                    hostButton.requestFocus();
                    hostButton.fire();
                    assertTrue(hostButtonClicked.get(), "Host UI must stay responsive while API request runs");
                    return null;
                });

                writeJsonResponse(connection, "200 OK", """
                        {"1":90.0,"2":60.0}
                        """);
            }

            assertTrue(rendered.await(5, TimeUnit.SECONDS), "Panel should render comparison data");
            onFx(() -> {
                stage.getScene().getRoot().applyCss();
                stage.getScene().getRoot().layout();

                assertFalse(loaded.refreshButton().isDisabled());
                assertEquals(State.CONTENT, loaded.possessionState().getState());
                assertFalse(loaded.retryButton().isVisible());
                assertTrue(loaded.comparisonContainer().isVisible());
                assertEquals(hostButton, stage.getScene().getFocusOwner());
                assertFalse(loaded.detailNoteLabel().isVisible());
                assertEquals("60,0%", loaded.team1PercentageLabel().getText());
                assertEquals("40,0%", loaded.team2PercentageLabel().getText());
                assertEquals("01:30", loaded.team1TimeLabel().getText());
                assertEquals("01:00", loaded.team2TimeLabel().getText());
                assertEquals("02:30", loaded.totalAttributedTimeLabel().getText());

                String disclosure = loaded.unattributedNoteLabel().getText();
                assertTrue(loaded.unattributedNoteLabel().isVisible());
                assertEquals(text("teamPossession.help"), disclosure);

                GridPane bar = loaded.possessionBar();
                assertEquals(60.0, bar.getColumnConstraints().get(0).getPercentWidth(), 1e-6);
                assertEquals(40.0, bar.getColumnConstraints().get(1).getPercentWidth(), 1e-6);
                double barWidth = bar.getWidth();
                assertTrue(barWidth > 200.0, "Bar should have a visible rendered width");
                assertEquals(barWidth * 0.6, loaded.team1BarSegment().getWidth(), 1.5);
                assertEquals(barWidth * 0.4, loaded.team2BarSegment().getWidth(), 1.5);
                return null;
            });
        }
    }

    @Test
    void showsAllStatesAt280AndRetriesOnlyTheCurrentTeamRequest() throws Exception {
        try (ServerSocket server = bindLoopbackServer()) {
            usePort(server.getLocalPort());
            LoadedPanel loaded = loadEmbeddedPanel(false);
            double radius = 3.25;
            String path = TEAMS_PATH + "?radius=" + radius;
            onFx(() -> {
                stage.setScene(new Scene(loaded.root(), 280, 380));
                stage.sizeToScene();
                stage.show();
                assertEquals(IDLE, loaded.statusLabel().getText());
                assertFalse(loaded.retryButton().isVisible());
                loaded.refreshButton().requestFocus();
                loaded.controller().setControlRadius(radius);
                loaded.refreshButton().fire();
                return null;
            });
            CountDownLatch content = onFx(() -> observeVisibility(loaded.comparisonContainer(), true));
            try (Socket connection = server.accept()) {
                readRequest(connection, path);
                assertNarrowState(loaded, State.LOADING, LOADING, "state-01-loading");
                writeJsonResponse(connection, "200 OK", "{\"1\":90,\"2\":60}");
            }
            assertTrue(content.await(5, TimeUnit.SECONDS));
            assertNarrowState(loaded, State.CONTENT, "", "state-02-content");
            assertSummaryFocus(loaded, text("teamPossession.team1") + ", 60,0%, 01:30");

            requestAndRespond(server, loaded, radius, "200 OK", "{}",
                    () -> observeText(loaded.statusLabel(), EMPTY));
            assertNarrowState(loaded, State.EMPTY, EMPTY, "state-03-empty");

            requestAndRespond(server, loaded, radius, "200 OK", "{\"3\":10}",
                    () -> observeText(loaded.statusLabel(), NO_COMPARABLE));
            assertNarrowState(loaded, State.EMPTY, NO_COMPARABLE, "state-03-empty-with-detail");

            requestAndRespond(server, loaded, radius, "503 Service Unavailable", "{}",
                    () -> observeText(loaded.statusLabel(), SERVER_FAILURE));
            assertNarrowState(loaded, State.ERROR, SERVER_FAILURE, "state-04-error");
            CountDownLatch recovered = onFx(() -> {
                Button retry = loaded.retryButton();
                assertEquals(text("action.retry"), retry.getText());
                retry.requestFocus();
                assertEquals(retry, stage.getScene().getFocusOwner());
                CountDownLatch done = observeVisibility(loaded.comparisonContainer(), true);
                retry.fire();
                assertFalse(retry.isVisible());
                assertEquals(loaded.possessionState(), stage.getScene().getFocusOwner());
                return done;
            });
            try (Socket connection = server.accept()) {
                readRequest(connection, path);
                assertNarrowState(loaded, State.LOADING, LOADING, "state-05-retry");
                writeJsonResponse(connection, "200 OK", "{\"1\":20,\"2\":80}");
            }
            assertTrue(recovered.await(5, TimeUnit.SECONDS));
            assertNarrowState(loaded, State.CONTENT, "", "state-06-recovered");
            assertSummaryFocus(loaded, text("teamPossession.team1") + ", 20,0%, 00:20");

            onFx(() -> {
                loaded.controller().displayPossession(Map.of(1, -1.0));
                assertEquals(State.ERROR, loaded.possessionState().getState());
                assertFalse(loaded.retryButton().isVisible());
                assertFalse(loaded.refreshButton().isDisabled());
                return null;
            });
            assertNoRequest(server);
        }
    }

    private void assertSummaryFocus(LoadedPanel loaded, String expectedText) throws Exception {
        onFx(() -> {
            assertEquals(loaded.possessionBar(), stage.getScene().getFocusOwner());
            assertEquals(AccessibleRole.TEXT, loaded.possessionBar().getAccessibleRole());
            assertTrue(loaded.possessionBar().getAccessibleText().contains(expectedText));
            return null;
        });
    }

    private void assertNarrowState(LoadedPanel loaded, State expected, String message, String snapshot)
            throws Exception {
        onFx(() -> {
            Parent root = loaded.root();
            root.applyCss();
            root.layout();
            assertEquals(280.0, root.getLayoutBounds().getWidth(), 1.0);
            assertEquals(expected, loaded.possessionState().getState());
            assertEquals(expected == State.CONTENT, loaded.comparisonContainer().isVisible());
            assertEquals(expected == State.CONTENT, loaded.comparisonContainer().isManaged());
            assertEquals(expected == State.LOADING, loaded.loadingIndicator().isVisible());
            assertEquals(expected == State.ERROR, loaded.retryButton().isVisible());
            assertEquals(message, loaded.statusLabel().getText());
            if (expected != State.CONTENT) {
                assertRenderedText(loaded.statusLabel());
                assertInsidePanel(root, loaded.statusLabel());
            }
            if (expected == State.ERROR) {
                assertRenderedText(loaded.retryButton());
                assertInsidePanel(root, loaded.retryButton());
            }
            if (loaded.detailNoteLabel().isVisible()) {
                assertRenderedText(loaded.detailNoteLabel());
                assertInsidePanel(root, loaded.detailNoteLabel());
            }
            assertInsidePanel(root, loaded.unattributedNoteLabel());
            saveSnapshot(root, snapshot);
            return null;
        });
    }

    private static void assertInsidePanel(Parent root, Node node) {
        Bounds panel = root.localToScene(root.getLayoutBounds());
        Bounds child = node.localToScene(node.getLayoutBounds());
        assertTrue(panel.contains(child), () -> node.getStyleClass() + " must fit inside the panel");
    }

    @Test
    void retainsTextAndKeyboardTargetsAtSceneWidthsFrom280To360() throws Exception {
        for (int width : new int[]{280, 320, 360}) {
            LoadedPanel loaded = loadEmbeddedPanel(false);
            onFx(() -> {
                stage.hide();
                stage.setScene(new Scene(loaded.root(), width, 380));
                stage.sizeToScene();
                stage.show();
                for (Map<Integer, Double> data : List.of(
                        Map.of(1, 3000.0, 2, 2400.0),
                        Map.of(1, 0.467),
                        Map.of(1, 5400.0, 2, 0.0004))) {
                    loaded.controller().displayPossession(data);
                    loaded.root().applyCss();
                    loaded.root().layout();
                    assertEquals(width, loaded.root().getLayoutBounds().getWidth(), 1.0);
                    assertRenderedText(loaded.refreshButton());
                    assertRenderedText((Label) loaded.root().lookup("#titleLabel"));
                    assertRenderedText(loaded.subtitleLabel());
                    assertRenderedText(loaded.team1PercentageLabel());
                    assertRenderedText(loaded.team2PercentageLabel());
                    assertRenderedText(loaded.team1TimeLabel());
                    assertRenderedText(loaded.team2TimeLabel());
                    assertRenderedText(loaded.totalAttributedTimeLabel());
                    assertRenderedText(loaded.unattributedNoteLabel());
                    assertTrue(loaded.unattributedNoteLabel().getBoundsInParent().getMaxY()
                            <= loaded.root().getLayoutBounds().getHeight(), "Note must fit inside the panel");
                    if (loaded.detailNoteLabel().isVisible()) {
                        assertRenderedText(loaded.detailNoteLabel());
                    }
                    assertTrue(loaded.possessionBar().isFocusTraversable());
                    assertTrue(loaded.possessionBar().getAccessibleText().contains(
                            text("teamPossession.team1") + ", " + loaded.team1PercentageLabel().getText()));
                    assertTrue(loaded.possessionBar().getAccessibleText().contains(
                            text("teamPossession.team2") + ", " + loaded.team2PercentageLabel().getText()));
                    loaded.possessionBar().requestFocus();
                    assertEquals(loaded.possessionBar(), stage.getScene().getFocusOwner());
                    saveSnapshot(loaded.root(), "w" + width + "-" + data.get(1).intValue());
                }
                return null;
            });
        }
    }

    @Test
    void ignoresQueuedSuccessAndFailureAndLogsCurrentFailureOnce() throws Exception {
        Logger logger = Logger.getLogger(ApiErrorTranslator.class.getName());
        AtomicInteger diagnostics = new AtomicInteger();
        Handler recorder = new Handler() {
            @Override
            public void publish(LogRecord record) {
                diagnostics.incrementAndGet();
            }

            @Override
            public void flush() {}

            @Override
            public void close() {}
        };
        logger.addHandler(recorder);
        try (ServerSocket server = bindLoopbackServer()) {
            usePort(server.getLocalPort());
            LoadedPanel loaded = showPanel(false);
            verifyQueuedResultDiscarded(server, loaded, "200 OK");
            verifyQueuedResultDiscarded(server, loaded, "503 Service Unavailable");
            assertEquals(0, diagnostics.get(), "Obsolete failures must not be logged");
            requestAndRespond(server, loaded, 6.0, "503 Service Unavailable", "{}",
                    () -> observeText(loaded.statusLabel(), SERVER_FAILURE));
            assertEquals(1, diagnostics.get(), "The current failure must be logged once");
        } finally {
            logger.removeHandler(recorder);
        }
    }

    private void verifyQueuedResultDiscarded(ServerSocket server, LoadedPanel loaded, String status)
            throws Exception {
        Task<Map<Integer, Double>> query = onFx(() -> {
            loaded.controller().loadPossession(6.0);
            return loaded.controller().pendingQuery();
        });
        CountDownLatch fxBlocked = new CountDownLatch(1);
        CountDownLatch queryCompleted = new CountDownLatch(1);
        FutureTask<Void> replace = new FutureTask<>(() -> {
            fxBlocked.countDown();
            assertTrue(queryCompleted.await(SOCKET_WAIT_MS, TimeUnit.MILLISECONDS));
            loaded.controller().displayPossession(Map.of(1, 3.0, 2, 2.0));
            return null;
        });
        try (Socket request = server.accept()) {
            readRequest(request, TEAMS_PATH + "?radius=6.0");
            Platform.runLater(replace);
            assertTrue(fxBlocked.await(SOCKET_WAIT_MS, TimeUnit.MILLISECONDS));
            writeJsonResponse(request, status, "{\"1\":10,\"2\":90}");
            if (status.startsWith("200")) {
                query.get(SOCKET_WAIT_MS, TimeUnit.MILLISECONDS);
            } else {
                assertThrows(ExecutionException.class, () -> query.get(SOCKET_WAIT_MS, TimeUnit.MILLISECONDS));
            }
        } finally {
            queryCompleted.countDown();
        }
        replace.get(SOCKET_WAIT_MS, TimeUnit.MILLISECONDS);
        onFx(() -> {
            assertEquals(State.CONTENT, loaded.possessionState().getState(), status);
            assertEquals("60,0%", loaded.team1PercentageLabel().getText(), status);
            return null;
        });
    }

    @Test
    void rejectsExtremeAndDuplicatePayloadsAndShowsIgnoredTeamsWithZero() throws Exception {
        try (ServerSocket server = bindLoopbackServer()) {
            usePort(server.getLocalPort());
            LoadedPanel loaded = showPanel(false);
            requestAndRespond(server, loaded, null, "200 OK", """
                    {"1":1e308,"2":1e308}
                    """, () -> observeText(loaded.statusLabel(), INVALID_DATA));
            for (String json : new String[]{"{\"1\":10,\"1\":20}", "{\"1\":10,\"01\":20}", "{\"1\":null}"}) {
                requestAndRespond(server, loaded, null, "200 OK", json,
                        () -> observeText(loaded.statusLabel(), INVALID_JSON));
                onFx(() -> {
                    assertFalse(loaded.comparisonContainer().isVisible());
                    assertTrue(loaded.possessionState().isFocusTraversable());
                    assertFalse(loaded.refreshButton().isDisabled());
                    assertNull(loaded.controller().getCurrentSummary());
                    return null;
                });
            }
            requestAndRespond(server, loaded, null, "200 OK", """
                    {"1":0,"3":10}
                    """, () -> observeText(loaded.statusLabel(), ZERO));
            assertTrue(onFx(() -> loaded.detailNoteLabel().isVisible()));

            // Shared AnalyticsApiClient (as used via dashboard navigation) must also reject duplicates/aliases.
            AnalyticsApiClient sharedClient = new AnalyticsApiClient(
                    AnalyticsApiConfig.of("http://127.0.0.1:" + server.getLocalPort()));
            onFx(() -> {
                loaded.controller().setApiClient(sharedClient);
                return null;
            });
            for (String json : new String[]{"{\"1\":10,\"1\":20}", "{\"1\":10,\"01\":20}"}) {
                requestAndRespond(server, loaded, null, "200 OK", json,
                        () -> observeText(loaded.statusLabel(), INVALID_JSON));
                onFx(() -> {
                    assertFalse(loaded.comparisonContainer().isVisible());
                    assertNull(loaded.controller().getCurrentSummary());
                    return null;
                });
            }
        }
    }

    @Test
    void handlesSingleTeamEmptyZeroAndInvalidPayloads() throws Exception {
        try (ServerSocket server = bindLoopbackServer()) {
            usePort(server.getLocalPort());
            LoadedPanel loaded = showPanel(false);

            // 1. Single team (only Team 1)
            requestAndRespond(server, loaded, null, "200 OK", """
                    {"1":75.0}
                    """, () -> observeText(loaded.team1PercentageLabel(), "100,0%"));
            onFx(() -> {
                stage.getScene().getRoot().applyCss();
                stage.getScene().getRoot().layout();
                assertTrue(loaded.comparisonContainer().isVisible());
                assertEquals("100,0%", loaded.team1PercentageLabel().getText());
                assertEquals("0,0%", loaded.team2PercentageLabel().getText());
                assertEquals("01:15", loaded.team1TimeLabel().getText());
                assertEquals("00:00", loaded.team2TimeLabel().getText());
                assertTrue(loaded.team1BarSegment().isVisible());
                assertFalse(loaded.team2BarSegment().isVisible());
                assertEquals(loaded.possessionBar().getWidth(), loaded.team1BarSegment().getWidth(), 1.5);
                assertTrue(loaded.detailNoteLabel().isVisible());
                assertTrue(loaded.detailNoteLabel().getText().contains(text("teamPossession.team1")));
                return null;
            });

            // 2. Single team (only Team 2)
            requestAndRespond(server, loaded, null, "200 OK", """
                    {"2":30.0}
                    """, () -> observeText(loaded.team2PercentageLabel(), "100,0%"));
            onFx(() -> {
                stage.getScene().getRoot().applyCss();
                stage.getScene().getRoot().layout();
                assertEquals("0,0%", loaded.team1PercentageLabel().getText());
                assertEquals("100,0%", loaded.team2PercentageLabel().getText());
                assertEquals("00:00", loaded.team1TimeLabel().getText());
                assertEquals("00:30", loaded.team2TimeLabel().getText());
                assertFalse(loaded.team1BarSegment().isVisible());
                assertTrue(loaded.team2BarSegment().isVisible());
                assertEquals(loaded.possessionBar().getWidth(), loaded.team2BarSegment().getWidth(), 1.5);
                assertTrue(loaded.detailNoteLabel().isVisible());
                assertTrue(loaded.detailNoteLabel().getText().contains(text("teamPossession.team2")));
                return null;
            });

            // 3. Empty map -> message shown, bar hidden
            requestAndRespond(server, loaded, null, "200 OK", "{}",
                    () -> observeText(loaded.statusLabel(), EMPTY));
            onFx(() -> {
                assertFalse(loaded.comparisonContainer().isVisible());
                assertEquals(State.EMPTY, loaded.possessionState().getState());
                assertEquals(EMPTY, loaded.statusLabel().getText());
                assertTrue(loaded.unattributedNoteLabel().isVisible());
                return null;
            });

            // 4. Zero-total map -> zero message shown, bar hidden
            requestAndRespond(server, loaded, null, "200 OK", """
                    {"1":0.0,"2":0.0}
                    """, () -> observeText(loaded.statusLabel(), ZERO));
            onFx(() -> {
                assertFalse(loaded.comparisonContainer().isVisible());
                assertEquals(State.EMPTY, loaded.possessionState().getState());
                assertEquals(ZERO, loaded.statusLabel().getText());
                return null;
            });

            requestAndRespond(server, loaded, null, "200 OK", "{\"3\":10}",
                    () -> observeText(loaded.statusLabel(), NO_COMPARABLE));
            assertEquals(State.EMPTY, onFx(() -> loaded.possessionState().getState()));

            // 5. Negative seconds -> invalid data error
            requestAndRespond(server, loaded, null, "200 OK", """
                    {"1":-5.0,"2":10.0}
                    """, () -> observeText(loaded.statusLabel(), INVALID_DATA));
            onFx(() -> {
                assertFalse(loaded.comparisonContainer().isVisible());
                assertEquals(State.ERROR, loaded.possessionState().getState());
                assertFalse(loaded.refreshButton().isDisabled());
                assertEquals(INVALID_DATA, loaded.statusLabel().getText());
                return null;
            });
        }
    }

    @Test
    void translatesApiErrorsAndPropagatesOptionalRadius() throws Exception {
        // Invalid config
        System.setProperty(BASE_URL, "not-a-valid-url");
        LoadedPanel loaded = showPanel(false);
        CountDownLatch invalidConfig = observeText(loaded.statusLabel(), INVALID_CONFIG);
        onFx(() -> {
            loaded.controller().loadPossession();
            return null;
        });
        assertTrue(invalidConfig.await(5, TimeUnit.SECONDS));
        assertFalse(onFx(() -> loaded.refreshButton().isDisabled()));

        // Connection refused (bound unbound-server port)
        try (Socket reserved = new Socket()) {
            reserved.bind(new InetSocketAddress("127.0.0.1", 0));
            usePort(reserved.getLocalPort());
            CountDownLatch connectionError = observeText(loaded.statusLabel(), CONNECTION_FAILURE);
            onFx(() -> {
                loaded.controller().setApiClient(null);
                loaded.refreshButton().fire();
                return null;
            });
            assertTrue(connectionError.await(5, TimeUnit.SECONDS));
            assertFalse(onFx(() -> loaded.refreshButton().isDisabled()));
        }

        // HTTP 503 and HTTP 400 with radius parameter
        try (ServerSocket server = bindLoopbackServer()) {
            usePort(server.getLocalPort());
            onFx(() -> {
                loaded.controller().setApiClient(null);
                return null;
            });

            requestAndRespond(server, loaded, null, "503 Service Unavailable", """
                    {"message":"private backend detail"}
                    """, () -> observeText(loaded.statusLabel(), SERVER_FAILURE));
            assertFalse(onFx(() -> loaded.refreshButton().isDisabled()));

            requestAndRespond(server, loaded, 0.0, "400 Bad Request", """
                    {"status":400,"error":"Bad Request","message":"Parameter 'radius' must be a finite number strictly between 0 and 50 meters"}
                    """, () -> observeText(loaded.statusLabel(), INVALID_RADIUS));
            assertFalse(onFx(() -> loaded.refreshButton().isDisabled()));

            // Valid custom radius succeeds
            requestAndRespond(server, loaded, 3.25, "200 OK", """
                    {"1":40.0,"2":60.0}
                    """, () -> observeVisibility(loaded.comparisonContainer(), true));
            onFx(() -> {
                assertEquals("40,0%", loaded.team1PercentageLabel().getText());
                assertEquals("60,0%", loaded.team2PercentageLabel().getText());
                return null;
            });
        }
    }

    @Test
    void cancelsPendingRequestsOnCloseRootReplacementAndNodeDetach() throws Exception {
        assertAll(
                () -> verifyCancellation("closing the stage", (loaded, container) -> {
                    stage.close();
                    assertFalse(stage.isShowing());
                    return null;
                }),
                () -> verifyCancellation("replacing the scene root", (loaded, container) -> {
                    stage.getScene().setRoot(new VBox());
                    assertTrue(stage.isShowing());
                    return null;
                }),
                () -> verifyCancellation("detaching the embedded panel", (loaded, container) -> {
                    container.getChildren().remove(loaded.root());
                    assertTrue(stage.isShowing());
                    return null;
                }),
                () -> verifyCancellation("hiding the panel", (loaded, container) -> {
                    loaded.root().setVisible(false);
                    return null;
                }),
                () -> verifyCancellation("hiding an ancestor", (loaded, container) -> {
                    container.setVisible(false);
                    return null;
                }));
    }

    @Test
    void resumesLatestRadiusAfterTabSwitchAndRejectsStaleData() throws Exception {
        try (ServerSocket server = bindLoopbackServer()) {
            usePort(server.getLocalPort());
            LoadedPanel loaded = loadEmbeddedPanel(false);
            TabPane tabs = onFx(() -> {
                Tab other = new Tab("Outra aba", new VBox());
                Tab panel = new Tab("Posse", loaded.root());
                TabPane host = new TabPane(other, panel);
                stage.setScene(new Scene(host, 360, 420));
                stage.show();
                loaded.controller().displayPossession(Map.of(1, 60.0, 2, 40.0));
                loaded.controller().loadPossession(3.0);
                assertFalse(loaded.comparisonContainer().isVisible());
                assertNull(loaded.controller().getCurrentSummary());
                return host;
            });
            assertNoRequest(server);
            onFx(() -> {
                tabs.getSelectionModel().select(1);
                return null;
            });
            try (Socket old = server.accept()) {
                BufferedReader connection = readRequest(old, TEAMS_PATH + "?radius=3.0");
                onFx(() -> {
                    tabs.getSelectionModel().select(0);
                    loaded.controller().loadPossession(4.0);
                    loaded.controller().loadPossession(5.0);
                    assertFalse(loaded.comparisonContainer().isVisible());
                    return null;
                });
                assertEquals(-1, connection.read());
                assertNoRequest(server);
            }
            CountDownLatch rendered = onFx(() -> {
                CountDownLatch done = observeVisibility(loaded.comparisonContainer(), true);
                tabs.getSelectionModel().select(1);
                return done;
            });
            try (Socket old = server.accept()) {
                BufferedReader connection = readRequest(old, TEAMS_PATH + "?radius=5.0");
                onFx(() -> {
                    loaded.controller().setControlRadius(6.0);
                    assertFalse(loaded.comparisonContainer().isVisible());
                    assertTrue(loaded.subtitleLabel().getText().contains("6,0 m"));
                    return null;
                });
                assertEquals(-1, connection.read());
            }
            respond(server, TEAMS_PATH + "?radius=6.0", "200 OK", "{\"1\":10,\"2\":90}");
            assertTrue(rendered.await(5, TimeUnit.SECONDS));
            assertEquals("10,0%", onFx(() -> loaded.team1PercentageLabel().getText()));
        }
    }

    @Test
    void defersHiddenLoadsAfterSuccessAndResumesRetryAfterFailure() throws Exception {
        try (ServerSocket server = bindLoopbackServer()) {
            usePort(server.getLocalPort());
            LoadedPanel loaded = showPanel(false);
            onFx(() -> {
                loaded.controller().displayPossession(Map.of(1, 60.0, 2, 40.0));
                stage.hide();
                loaded.controller().loadPossession(5.0);
                assertFalse(loaded.comparisonContainer().isVisible());
                return null;
            });
            assertNoRequest(server);
            CountDownLatch failed = observeText(loaded.statusLabel(), SERVER_FAILURE);
            onFx(() -> {
                stage.show();
                return null;
            });
            respond(server, TEAMS_PATH + "?radius=5.0", "503 Service Unavailable", "{}");
            assertTrue(failed.await(5, TimeUnit.SECONDS));
            onFx(() -> {
                loaded.refreshButton().fire();
                return null;
            });
            try (Socket retry = server.accept()) {
                BufferedReader connection = readRequest(retry, TEAMS_PATH + "?radius=5.0");
                onFx(() -> {
                    stage.hide();
                    return null;
                });
                assertEquals(-1, connection.read());
            }
            CountDownLatch rendered = onFx(() -> {
                CountDownLatch done = observeVisibility(loaded.comparisonContainer(), true);
                stage.show();
                return done;
            });
            respond(server, TEAMS_PATH + "?radius=5.0", "200 OK", "{\"1\":20,\"2\":80}");
            assertTrue(rendered.await(5, TimeUnit.SECONDS));
            assertEquals("20,0%", onFx(() -> loaded.team1PercentageLabel().getText()));
        }
    }

    @Test
    void reloadsWhenApiClientChangesAndHandlesUnavailableMatch() throws Exception {
        String matchId = "d397f39a-cf9c-4f65-b376-96ce5d0bbfc8";
        try (ServerSocket server = bindLoopbackServer()) {
            URI base = URI.create("http://127.0.0.1:" + server.getLocalPort());
            AnalyticsApiClient sampleClient = new AnalyticsApiClient(AnalyticsApiConfig.of(base.toString()));
            AnalyticsApiClient matchClient = sampleClient.forMatch(matchId);
            LoadedPanel loaded = loadEmbeddedPanel(true);

            CountDownLatch sampleRendered = onFx(() -> {
                loaded.controller().setApiClient(sampleClient);
                CountDownLatch done = observeText(loaded.team1PercentageLabel(), "60,0%");
                stage.setScene(new Scene(loaded.root(), 540.0, 340.0));
                stage.show();
                return done;
            });
            respond(server, TEAMS_PATH, "200 OK", "{\"1\":60,\"2\":40}");
            assertTrue(sampleRendered.await(5, TimeUnit.SECONDS));

            // Changing the client on an already-settled panel reloads automatically for the new match.
            CountDownLatch matchRendered = onFx(() -> {
                CountDownLatch done = observeText(loaded.team1PercentageLabel(), "25,0%");
                loaded.controller().setApiClient(matchClient);
                return done;
            });
            respond(server, TEAMS_PATH + "?matchId=" + matchId, "200 OK", "{\"1\":25,\"2\":75}");
            assertTrue(matchRendered.await(5, TimeUnit.SECONDS));

            // Unavailable uploaded match (404) shows the standard message, hides retry and disables refresh.
            String expired = text("match.unavailable");
            CountDownLatch unavailable = observeText(loaded.statusLabel(), expired);
            onFx(() -> {
                loaded.refreshButton().fire();
                return null;
            });
            respond(server, TEAMS_PATH + "?matchId=" + matchId, "404 Not Found", "{}");
            assertTrue(unavailable.await(5, TimeUnit.SECONDS));
            onFx(() -> {
                assertEquals(State.ERROR, loaded.possessionState().getState());
                assertFalse(loaded.retryButton().isVisible());
                assertTrue(loaded.refreshButton().isDisabled());
                return null;
            });

            // Switching back to the sample client re-enables the panel and reloads sample data.
            CountDownLatch restored = onFx(() -> {
                CountDownLatch done = observeText(loaded.team1PercentageLabel(), "70,0%");
                loaded.controller().setApiClient(sampleClient);
                return done;
            });
            respond(server, TEAMS_PATH, "200 OK", "{\"1\":70,\"2\":30}");
            assertTrue(restored.await(5, TimeUnit.SECONDS));
            assertFalse(onFx(() -> loaded.refreshButton().isDisabled()));
        }
    }

    @Test
    void usesApiClientInjectedBeforeInitialize() throws Exception {
        String matchId = "d397f39a-cf9c-4f65-b376-96ce5d0bbfc8";
        try (ServerSocket server = bindLoopbackServer()) {
            URI base = URI.create("http://127.0.0.1:" + server.getLocalPort());
            AnalyticsApiClient matchClient = new AnalyticsApiClient(AnalyticsApiConfig.of(base.toString()))
                    .forMatch(matchId);

            LoadedPanel loaded = onFx(() -> {
                TeamPossessionController controller = new TeamPossessionController();
                controller.setApiClient(matchClient);
                FXMLLoader loader = new FXMLLoader(
                        TeamPossessionController.class.getResource(TeamPossessionController.FXML_PATH),
                        UiText.resources());
                loader.setControllerFactory(type -> controller);
                Parent root = loader.load();
                return new LoadedPanel(root, controller);
            });

            CountDownLatch rendered = onFx(() -> {
                CountDownLatch done = observeText(loaded.team1PercentageLabel(), "25,0%");
                stage.setScene(new Scene(loaded.root(), 540.0, 340.0));
                stage.show();
                return done;
            });
            respond(server, TEAMS_PATH + "?matchId=" + matchId, "200 OK", "{\"1\":25,\"2\":75}");
            assertTrue(rendered.await(5, TimeUnit.SECONDS));
        }
    }

    @Test
    @EnabledIfSystemProperty(named = "ta95.backend-url", matches = ".+")
    void matchesRawResponseFromRunningJavaCoreBackend() throws Exception {
        String backendUrl = System.getProperty("ta95.backend-url");
        assertMatchesRawResponse(backendUrl, null, "real-backend-w280");
        assertMatchesRawResponse(backendUrl, 5.0, "real-backend-w280-radius5");
    }

    private void assertMatchesRawResponse(String backendUrl, Double radius, String snapshot) throws Exception {
        String query = radius == null ? "" : "?radius=" + radius;
        URI rawUri = URI.create(backendUrl.replaceAll("/+$", "") + TEAMS_PATH + query);
        HttpResponse<String> rawResponse = HttpClient.newHttpClient().send(
                HttpRequest.newBuilder(rawUri).timeout(Duration.ofSeconds(5)).GET().build(),
                HttpResponse.BodyHandlers.ofString(StandardCharsets.UTF_8));
        assertEquals(200, rawResponse.statusCode(), "Backend should respond HTTP 200 for /possession/teams");

        ObjectMapper mapper = AnalyticsApiClient.createDefaultObjectMapper();
        JavaType mapType = mapper.getTypeFactory().constructMapType(LinkedHashMap.class, Integer.class, Double.class);
        Map<Integer, Double> rawMap = mapper.readValue(rawResponse.body(), mapType);
        TeamPossessionSummary expected = TeamPossessionSummary.fromApiResponse(rawMap);

        System.setProperty(BASE_URL, backendUrl);
        LoadedPanel loaded = loadEmbeddedPanel(true);

        CountDownLatch settled = onFx(() -> {
            loaded.controller().setControlRadius(radius);
            CountDownLatch latch = new CountDownLatch(1);
            if (expected.hasComparableData()) {
                loaded.comparisonContainer().visibleProperty().addListener((obs, oldVal, newVal) -> {
                    if (newVal) {
                        latch.countDown();
                    }
                });
            } else {
                loaded.statusLabel().textProperty().addListener((obs, oldVal, newVal) -> {
                    if (!LOADING.equals(newVal) && !IDLE.equals(newVal)) {
                        latch.countDown();
                    }
                });
            }
            stage.hide();
            stage.setScene(new Scene(loaded.root(), 280.0, 380.0));
            stage.sizeToScene();
            stage.show();
            return latch;
        });

        assertTrue(settled.await(5, TimeUnit.SECONDS), "Panel should settle against real backend");
        onFx(() -> {
            stage.getScene().getRoot().applyCss();
            stage.getScene().getRoot().layout();

            assertFalse(loaded.refreshButton().isDisabled());
            assertTrue(loaded.unattributedNoteLabel().isVisible());
            assertRenderedText(loaded.unattributedNoteLabel());
            if (expected.hasComparableData()) {
                assertTrue(loaded.comparisonContainer().isVisible());
                assertEquals(expected.team1PercentageText(), loaded.team1PercentageLabel().getText());
                assertEquals(expected.team2PercentageText(), loaded.team2PercentageLabel().getText());
                assertEquals(expected.team1DurationText(), loaded.team1TimeLabel().getText());
                assertEquals(expected.team2DurationText(), loaded.team2TimeLabel().getText());
                assertEquals(expected.totalAttributedDurationText(), loaded.totalAttributedTimeLabel().getText());
                assertEquals(expected.team1Ratio() * 100.0,
                        loaded.possessionBar().getColumnConstraints().get(0).getPercentWidth(), 1e-6);
                assertEquals(expected.team2Ratio() * 100.0,
                        loaded.possessionBar().getColumnConstraints().get(1).getPercentWidth(), 1e-6);
                assertRenderedText(loaded.team1TimeLabel());
                assertRenderedText(loaded.team2TimeLabel());
                assertRenderedText(loaded.totalAttributedTimeLabel());
            } else {
                assertFalse(loaded.comparisonContainer().isVisible());
                assertEquals(State.EMPTY, loaded.possessionState().getState());
            }
            saveSnapshot(loaded.root(), snapshot);
            return null;
        });
        System.out.println("TA-95 Core " + rawUri + " -> " + rawResponse.body());
    }

    private void verifyCancellation(String action, CancellationTrigger trigger) throws Exception {
        try (ServerSocket server = bindLoopbackServer()) {
            usePort(server.getLocalPort());
            LoadedPanel loaded = loadEmbeddedPanel(true);
            VBox container = onFx(() -> {
                VBox box = new VBox(loaded.root());
                stage.setScene(new Scene(box, 520.0, 320.0));
                stage.show();
                return box;
            });

            try (Socket connection = server.accept()) {
                BufferedReader request = readRequest(connection, "/api/v1/analytics/possession/teams");
                onFx(() -> trigger.leave(loaded, container));

                int nextByte = assertDoesNotThrow(() -> request.read(),
                        "Client should disconnect after " + action);
                assertEquals(-1, nextByte, "Client should close the pending socket after " + action);

                onFx(() -> {
                    assertEquals(IDLE, loaded.statusLabel().getText());
                    assertFalse(loaded.loadingIndicator().isVisible());
                    assertFalse(loaded.retryButton().isVisible());
                    assertFalse(loaded.refreshButton().isDisabled());
                    return null;
                });
            }
        }
    }

    private void requestAndRespond(
            ServerSocket server,
            LoadedPanel loaded,
            Double radius,
            String status,
            String json,
            Callable<CountDownLatch> latchFactory) throws Exception {
        CountDownLatch settled = onFx(() -> {
            loaded.controller().loadPossession(radius);
            return latchFactory.call();
        });
        String expectedPath = radius == null
                ? TEAMS_PATH : TEAMS_PATH + "?radius=" + radius;
        respond(server, expectedPath, status, json);
        assertTrue(settled.await(5, TimeUnit.SECONDS), "Panel should settle after response " + status);
    }

    private static void assertNoRequest(ServerSocket server) throws IOException {
        int timeout = server.getSoTimeout();
        try {
            server.setSoTimeout(250);
            assertThrows(SocketTimeoutException.class, () -> {
                try (Socket ignored = server.accept()) {
                    // Any accepted socket fails the assertion and is closed.
                }
            });
        } finally {
            server.setSoTimeout(timeout);
        }
    }

    private static void assertRenderedText(Labeled control) {
        Text rendered = (Text) control.lookup(".text");
        assertNotNull(rendered);
        assertEquals(control.getText(), rendered.getText(), control.getId());
    }

    private static void saveSnapshot(Parent root, String filename) throws IOException {
        String directory = System.getProperty("ta95.snapshot-dir");
        if (directory == null) {
            return;
        }
        WritableImage image = root.snapshot(null, null);
        int width = (int) image.getWidth();
        int height = (int) image.getHeight();
        BufferedImage output = new BufferedImage(width, height, BufferedImage.TYPE_INT_ARGB);
        for (int y = 0; y < height; y++) {
            for (int x = 0; x < width; x++) {
                output.setRGB(x, y, image.getPixelReader().getArgb(x, y));
            }
        }
        Path path = Files.createDirectories(Path.of(directory)).resolve(filename + ".png");
        ImageIO.write(output, "png", path.toFile());
    }

    @FunctionalInterface
    private interface CancellationTrigger {
        Void leave(LoadedPanel loaded, VBox container);
    }
}
