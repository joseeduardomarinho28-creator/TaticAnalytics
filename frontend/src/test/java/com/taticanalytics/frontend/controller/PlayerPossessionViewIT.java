package com.taticanalytics.frontend.controller;

import static com.taticanalytics.frontend.text.UiText.text;

import com.taticanalytics.frontend.text.UiText;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assumptions.assumeTrue;

import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStreamReader;
import java.net.InetSocketAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.net.SocketTimeoutException;
import java.nio.charset.StandardCharsets;
import java.util.Comparator;
import java.util.List;
import java.util.concurrent.Callable;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;

import com.taticanalytics.frontend.client.AnalyticsApiClient;
import com.taticanalytics.frontend.client.AnalyticsApiConfig;
import com.taticanalytics.frontend.client.ApiClientException;
import com.taticanalytics.frontend.client.ApiErrorTranslator;
import com.taticanalytics.frontend.component.DataStateView;
import com.taticanalytics.frontend.model.PlayerPossessionRow;

import javafx.application.Platform;
import javafx.beans.value.ChangeListener;
import javafx.concurrent.Task;
import javafx.css.PseudoClass;
import javafx.event.ActionEvent;
import javafx.event.Event;
import javafx.fxml.FXMLLoader;
import javafx.scene.Node;
import javafx.scene.Parent;
import javafx.scene.Scene;
import javafx.scene.control.Button;
import javafx.scene.control.IndexedCell;
import javafx.scene.control.Label;
import javafx.scene.control.TableCell;
import javafx.scene.control.TableColumn;
import javafx.scene.control.TableRow;
import javafx.scene.control.TableView;
import javafx.scene.control.TextField;
import javafx.scene.input.MouseButton;
import javafx.scene.input.MouseEvent;
import javafx.scene.input.PickResult;
import javafx.scene.layout.VBox;
import javafx.scene.paint.Color;
import javafx.stage.Stage;
import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;

/** Opt-in window tests. Run this class on its own in a JavaFX-capable desktop. */
class PlayerPossessionViewIT {
    private static final int WAIT_SECONDS = 10;
    private static final String PLAYERS = """
            [{"id":0,"type":"ball","team_id":null,"frame_count":9},
             {"id":2,"type":"referee","team_id":null,"frame_count":9},
             {"id":2,"type":"player","team_id":1,"frame_count":9},
             {"id":7,"type":"player","team_id":2,"frame_count":9},
             {"id":10,"type":"player","team_id":null,"frame_count":9}]
            """;
    private static final String POSSESSION = "{\"2\":15.0,\"7\":75.4,\"10\":9.6}";
    private static final String LOADING = text("playerPossession.loading");
    private static final String LOADED = text("playerPossession.total.many", 3, text("playerPossession.radius.default"));

    @BeforeAll
    static void startJavaFx() throws Exception {
        CountDownLatch started = new CountDownLatch(1);
        Platform.startup(() -> {
            Platform.setImplicitExit(false);
            started.countDown();
        });
        assertTrue(started.await(WAIT_SECONDS, TimeUnit.SECONDS));
    }

    @AfterAll
    static void stopJavaFx() {
        Platform.exit();
    }

    @Test
    void showsFormattedRowsSortsByHeaderAndHighlightsTheHostSelection() throws Exception {
        try (ServerSocket server = server()) {
            View view = open(url(server));
            try {
                awaitStatus(view, LOADED, () -> serve(server, "", POSSESSION, PLAYERS));
                runOnFx(() -> {
                    assertEquals(List.of(
                            List.of(text("player.id", 7), text("teamPossession.team2"), "01:15", "75,4%"),
                            List.of(text("player.id", 2), text("teamPossession.team1"), "00:15", "15,0%"),
                            List.of(text("player.id", 10), text("table.team.unknown"), "00:10", "9,6%")), visibleRows(view));
                    assertTrue(highlighted(view).isEmpty());
                    assertTrue(view.table().getColumns().stream().allMatch(TableColumn::isSortable));

                    view.controller().setSelectedPlayerId(10);
                    assertEquals(List.of(text("player.id", 10)), highlighted(view));
                    assertEquals(Color.web("#ffe08a"), rowFill(view, text("player.id", 10)));
                    assertNull(view.table().getSelectionModel().getSelectedItem());
                    assertNull(pending(view), "Highlighting must not request data");

                    clickHeader(view, 0);
                    assertEquals(List.of(text("player.id", 2), text("player.id", 7), text("player.id", 10)), players(view));
                    assertEquals(List.of(text("player.id", 10)), highlighted(view), "The highlight follows the player");
                    clickHeader(view, 1);
                    assertEquals(List.of(text("player.id", 2), text("player.id", 7), text("player.id", 10)), players(view));
                    clickHeader(view, 2);
                    assertEquals(List.of(text("player.id", 10), text("player.id", 2), text("player.id", 7)), players(view));
                    clickHeader(view, 2);
                    assertEquals(List.of(text("player.id", 7), text("player.id", 2), text("player.id", 10)), players(view));
                    clickHeader(view, 2);
                    assertTrue(view.table().getSortOrder().isEmpty());
                    assertEquals(List.of(text("player.id", 7), text("player.id", 2), text("player.id", 10)), players(view));
                    clickHeader(view, 3);
                    assertEquals(List.of(text("player.id", 10), text("player.id", 2), text("player.id", 7)), players(view));

                    view.controller().setSelectedPlayerId(99);
                    assertTrue(highlighted(view).isEmpty());
                    assertEquals(LOADED + text("playerPossession.playerAbsent", 99), view.status());
                    view.controller().setSelectedPlayerId(null);
                    assertEquals(LOADED, view.status());
                });

                // The user's ordering survives a new load.
                runOnFx(view.refresh()::fire);
                awaitStatus(view, LOADED, () -> serve(server, "", POSSESSION, PLAYERS));
                runOnFx(() -> assertEquals(List.of(text("player.id", 10), text("player.id", 2), text("player.id", 7)), players(view)));
            } finally {
                runOnFx(view.stage()::close);
            }
        }
    }

    @Test
    void validatesTheRadiusAndSupersedesPendingRequests() throws Exception {
        try (ServerSocket server = server()) {
            View view = open(url(server));
            try {
                try (Socket held = server.accept()) {
                    var request = readRequest(held, "possession/players");
                    runOnFx(() -> {
                        assertEquals(LOADING, view.status());
                        view.capture("possession-01-loading", DataStateView.State.LOADING);
                        assertTrue(view.refresh().isDisabled());
                        assertFalse(view.radius().isDisabled());
                        apply(view, "50");
                        assertTrue(view.radiusError().isVisible());
                        assertEquals(PlayerPossessionController.invalidRadiusMessage(), view.radiusError().getText());
                        assertEquals(LOADING, view.status(), "An invalid radius keeps the request");
                        apply(view, "3,5");
                        assertFalse(view.radiusError().isVisible());
                    });
                    assertEquals(-1, request.read(), "The superseded request should be disconnected");
                }
                // A second change while the player list is pending.
                try (Socket possession = server.accept()) {
                    readRequest(possession, "possession/players?radius=3.5");
                    respond(possession, 200, POSSESSION);
                }
                try (Socket held = server.accept()) {
                    var request = readRequest(held, "players");
                    runOnFx(() -> apply(view, "4"));
                    assertEquals(-1, request.read(), "The superseded player list should be disconnected");
                }
                awaitStatus(view, text("playerPossession.total.many", 3, text("playerPossession.radius.custom", "4")),
                        () -> serve(server, "?radius=4.0", POSSESSION, PLAYERS));

                // The result completes, but its callback is still queued behind this FX event when
                // the radius changes again.
                runOnFx(() -> apply(view, "5"));
                try (Socket possession = server.accept()) {
                    readRequest(possession, "possession/players?radius=5.0");
                    respond(possession, 200, POSSESSION);
                }
                try (Socket players = server.accept()) {
                    readRequest(players, "players");
                    runOnFx(() -> {
                        Task<?> task = pending(view);
                        try {
                            respond(players, 200, PLAYERS);
                            task.get(WAIT_SECONDS, TimeUnit.SECONDS);
                        } catch (Exception exception) {
                            throw new AssertionError(exception);
                        }
                        apply(view, "6");
                    });
                }
                try (Socket current = server.accept()) {
                    readRequest(current, "possession/players?radius=6.0");
                    runOnFx(() -> {
                        assertEquals(LOADING, view.status(), "The obsolete result must be discarded");
                        assertTrue(view.table().getItems().isEmpty());
                        assertNotNull(pending(view));
                    });
                    respond(current, 200, "{}");
                    awaitStatus(view, text("playerPossession.empty", text("playerPossession.radius.custom", "6")), () -> {
                        try (Socket players = server.accept()) {
                            readRequest(players, "players");
                            respond(players, 200, PLAYERS);
                        }
                    });
                }
                runOnFx(() -> {
                    assertTrue(view.table().getItems().isEmpty());
                    view.capture("possession-03-empty", DataStateView.State.EMPTY);
                    assertFalse(view.retry().isVisible());
                    view.controller().setSelectedPlayerId(7);
                    assertEquals(text("playerPossession.empty", text("playerPossession.radius.custom", "6")) + text("playerPossession.playerAbsent", 7),
                            view.status());
                    view.controller().setSelectedPlayerId(null);
                    assertFalse(view.refresh().isDisabled());
                    apply(view, "");
                });
                awaitStatus(view, text("playerPossession.zero", text("playerPossession.radius.default")),
                        () -> serve(server, "", "{\"2\":0.0,\"99\":0.0}", PLAYERS));
                runOnFx(() -> assertEquals(List.of(
                        List.of(text("player.id", 2), text("teamPossession.team1"), "00:00", "0,0%"),
                        List.of(text("player.id", 99), text("table.team.unknown"), "00:00", "0,0%")), visibleRows(view)));
            } finally {
                runOnFx(view.stage()::close);
            }
        }
    }

    @Test
    void reportsFailuresFromBothRoutesAndRecovers() throws Exception {
        try (ServerSocket server = server()) {
            View view = open(url(server));
            try {
                awaitStatus(view, text("api.http.invalid") + text("api.http.code", 400) + ": "
                        + "Parameter 'radius' must be a finite number strictly between 0 and 50 meters", () -> {
                            try (Socket current = server.accept()) {
                                readRequest(current, "possession/players");
                                respond(current, 400, "{\"status\":400,\"error\":\"Bad Request\",\"message\":"
                                        + "\"Parameter 'radius' must be a finite number strictly between 0 and 50 meters\"}");
                            }
                        });
                runOnFx(() -> {
                    assertEquals(DataStateView.State.ERROR, view.state().getState());
                    assertTrue(view.retry().isVisible());
                    assertFalse(view.refresh().isDisabled());
                });

                runOnFx(() -> {
                    view.retry().requestFocus();
                    assertSame(view.retry(), view.stage().getScene().getFocusOwner());
                    view.retry().fire();
                    assertSame(view.state(), view.stage().getScene().getFocusOwner());
                });
                awaitStatus(view, ApiErrorTranslator.userMessage(ApiClientException.httpError(null, 503, null, "{}")),
                        () -> {
                            try (Socket possession = server.accept()) {
                                readRequest(possession, "possession/players");
                                respond(possession, 200, POSSESSION);
                            }
                            try (Socket players = server.accept()) {
                                readRequest(players, "players");
                                respond(players, 503, "{}");
                            }
                        });
                runOnFx(() -> assertTrue(view.table().getItems().isEmpty()));

                runOnFx(() -> apply(view, "4,5"));
                awaitStatus(view, text("api.deserialization"),
                        () -> serve(server, "?radius=4.5", "{\"2\":-1.0}", PLAYERS));

                for (String duplicateJson : List.of("{\"2\":10,\"2\":20}", "{\"2\":10,\"02\":20}")) {
                    awaitStatus(view, text("api.deserialization"), () -> {
                        runOnFx(view.retry()::fire);
                        try (Socket possession = server.accept()) {
                            readRequest(possession, "possession/players?radius=4.5");
                            respond(possession, 200, duplicateJson);
                        }
                    });
                    runOnFx(() -> {
                        assertEquals(DataStateView.State.ERROR, view.state().getState());
                        assertTrue(view.table().getItems().isEmpty());
                    });
                }

                runOnFx(() -> {
                    view.capture("possession-04-error", DataStateView.State.ERROR);
                    assertTrue(view.retry().isVisible());
                    view.retry().fire();
                    view.capture("possession-05-retry", DataStateView.State.LOADING);
                });
                awaitStatus(view, text("playerPossession.total.many", 3, text("playerPossession.radius.custom", "4,5")),
                        () -> serve(server, "?radius=4.5", POSSESSION, PLAYERS));
                runOnFx(() -> {
                    assertSame(view.table(), view.stage().getScene().getFocusOwner());
                    view.capture("possession-02-content", DataStateView.State.CONTENT);
                    view.radius().requestFocus();
                    view.refresh().fire();
                });
                awaitStatus(view, text("playerPossession.total.many", 3, text("playerPossession.radius.custom", "4,5")),
                        () -> serve(server, "?radius=4.5", POSSESSION, PLAYERS));
                runOnFx(() -> assertSame(view.radius(), view.stage().getScene().getFocusOwner()));
            } finally {
                runOnFx(view.stage()::close);
            }
        }
    }

    @Test
    void waitsForAClientAndAWindowAndCancelsWhenHidden() throws Exception {
        try (ServerSocket server = server()) {
            AnalyticsApiClient client = client(url(server));
            View view = onFx(() -> {
                View loaded = load();
                assertEquals(text("playerPossession.pendingConfiguration"), loaded.status());
                assertTrue(loaded.refresh().isDisabled());
                loaded.controller().setSelectedPlayerId(7);
                loaded.controller().setClient(client);
                assertNull(pending(loaded), "A detached component must not start requests");
                loaded.stage().setScene(new Scene(loaded.root(), 700, 450));
                assertNull(pending(loaded), "A hidden window must not start requests");
                loaded.stage().show();
                return loaded;
            });
            String deferred = text("playerPossession.pendingDisplay");
            try {
                try (Socket held = server.accept()) {
                    var request = readRequest(held, "possession/players");
                    runOnFx(() -> view.stage().getScene().setRoot(new VBox()));
                    assertEquals(-1, request.read(), "Replacing the root should disconnect the request");
                    runOnFx(() -> assertEquals(deferred, view.status()));
                }
                runOnFx(() -> view.stage().getScene().setRoot(view.root()));
                try (Socket held = server.accept()) {
                    var request = readRequest(held, "possession/players");
                    runOnFx(view.stage()::close);
                    assertEquals(-1, request.read(), "Closing the window should disconnect the request");
                    runOnFx(() -> assertNull(pending(view)));
                }
                runOnFx(view.stage()::show);
                awaitStatus(view, LOADED, () -> serve(server, "", POSSESSION, PLAYERS));
                runOnFx(() -> {
                    // A selection made before the data arrived is highlighted.
                    assertEquals(List.of(text("player.id", 7)), highlighted(view));
                    view.stage().close();
                    view.stage().show();
                    assertNull(pending(view), "A loaded table should not be requested again");
                    assertEquals(3, view.table().getItems().size());
                });
            } finally {
                runOnFx(view.stage()::close);
            }
        }
    }

    @Test
    void disablesApplyAndRefreshAfterUnavailableMatchAndReenablesOnClientChange() throws Exception {
        String matchId = "d397f39a-cf9c-4f65-b376-96ce5d0bbfc8";
        try (ServerSocket server = server()) {
            AnalyticsApiClient sampleClient = client(url(server));
            AnalyticsApiClient matchClient = sampleClient.forMatch(matchId);
            View view = onFx(() -> {
                View loaded = load();
                loaded.stage().setScene(new Scene(loaded.root(), 700, 450));
                loaded.stage().show();
                loaded.controller().setClient(matchClient);
                return loaded;
            });
            try {
                awaitStatus(view, text("match.unavailable"), () -> {
                    try (Socket current = server.accept()) {
                        readRequest(current, "possession/players?matchId=" + matchId);
                        respond(current, 404, "{}");
                    }
                });
                runOnFx(() -> {
                    assertEquals(DataStateView.State.ERROR, view.state().getState());
                    assertFalse(view.retry().isVisible());
                    assertTrue(view.refresh().isDisabled());
                    assertTrue(view.applyButton().isDisabled());
                    view.radius().setText("3,5");
                    view.radius().fireEvent(new ActionEvent());
                    assertNull(pending(view), "Pressing Enter in radius field after 404 must not re-query");
                });
                server.setSoTimeout(300);
                try (Socket unexpected = server.accept()) {
                    throw new AssertionError("No request should be sent after 404");
                } catch (SocketTimeoutException expected) {
                    // Expected: no request sent.
                } finally {
                    server.setSoTimeout(WAIT_SECONDS * 1000);
                }

                awaitStatus(view, LOADED, () -> {
                    runOnFx(() -> view.controller().setClient(sampleClient));
                    serve(server, "", POSSESSION, PLAYERS);
                });
                runOnFx(() -> {
                    assertFalse(view.refresh().isDisabled());
                    assertFalse(view.applyButton().isDisabled());
                });
            } finally {
                runOnFx(view.stage()::close);
            }
        }
    }

    @Test
    void rendersPossessionFromTheSampleBackend() throws Exception {
        String backend = System.getProperty("possession.test.backend.url");
        assumeTrue(backend != null, "Set possession.test.backend.url to a local instance of the sample API");
        View view = onFx(() -> {
            View loaded = load();
            loaded.stage().setScene(new Scene(loaded.root(), 700, 450));
            loaded.stage().show();
            return loaded;
        });
        try {
            awaitSettled(view, () -> runOnFx(() -> view.controller().setClient(client(backend))));
            List<PlayerPossessionRow> byDefault = onFx(() -> List.copyOf(view.table().getItems()));
            System.out.println("Default radius: " + onFx(() -> view.status()) + " " + byDefault);
            assertFalse(byDefault.isEmpty());
            assertTrue(byDefault.stream().allMatch(row -> row.teamId() != null));
            assertEquals(100, byDefault.stream().mapToDouble(PlayerPossessionRow::percentage).sum(), 1e-6);
            assertEquals(byDefault.stream()
                    .sorted(Comparator.comparingDouble(PlayerPossessionRow::seconds).reversed()).toList(), byDefault);

            for (String radius : List.of("0,1", "49")) {
                awaitSettled(view, () -> runOnFx(() -> apply(view, radius)));
                runOnFx(() -> System.out.println(
                        "Radius " + radius + ": " + view.status() + " " + view.table().getItems()));
                assertTrue(onFx(() -> view.status()).contains(text("playerPossession.radius.custom", radius)));
            }
        } finally {
            runOnFx(view.stage()::close);
        }
    }

    private record View(PlayerPossessionController controller, Parent root, Stage stage) {
        @SuppressWarnings("unchecked")
        TableView<PlayerPossessionRow> table() {
            return (TableView<PlayerPossessionRow>) root.lookup("#possessionTable");
        }

        DataStateView state() {
            return (DataStateView) root.lookup("#possessionState");
        }

        String status() {
            String selector = state().getState() == DataStateView.State.CONTENT
                    ? "#possessionStatus" : "#possessionState .data-state-message";
            Label label = (Label) root.lookup(selector);
            assertTrue(label.isVisible() && label.getParent().isVisible());
            return label.getText();
        }

        Button retry() {
            return (Button) state().lookup(".data-state-retry");
        }

        void capture(String name, DataStateView.State expected) {
            assertEquals(expected, state().getState());
            assertEquals(expected == DataStateView.State.CONTENT, state().getContent().isVisible());
            QueryStateEvidence.capture(stage.getScene(), name);
        }

        Label radiusError() {
            return (Label) root.lookup("#possessionRadiusError");
        }

        TextField radius() {
            return (TextField) root.lookup("#possessionRadiusField");
        }

        Button refresh() {
            return (Button) root.lookup("#possessionRefresh");
        }

        Button applyButton() {
            return (Button) root.lookup("#possessionApply");
        }
    }

    /** Loads the component the way a host screen does. Lookups need CSS applied to a scene. */
    private static View load() {
        try {
            FXMLLoader loader = new FXMLLoader(
                    PlayerPossessionViewIT.class.getResource("/fxml/player-possession.fxml"), UiText.resources());
            Parent root = loader.load();
            return new View(loader.getController(), root, new Stage());
        } catch (IOException exception) {
            throw new AssertionError(exception);
        }
    }

    private static View open(String url) throws Exception {
        AnalyticsApiClient client = client(url);
        return onFx(() -> {
            View view = load();
            view.stage().setScene(new Scene(view.root(), 700, 450));
            view.stage().show();
            view.controller().setClient(client);
            return view;
        });
    }

    private static void apply(View view, String radius) {
        view.radius().setText(radius);
        ((Button) view.root().lookup("#possessionApply")).fire();
    }

    private static void layout(View view) {
        view.root().applyCss();
        view.root().layout();
    }

    private static List<TableRow<?>> filledRows(View view) {
        layout(view);
        return view.table().lookupAll(".table-row-cell").stream()
                .<TableRow<?>>map(node -> (TableRow<?>) node)
                .filter(row -> row.isVisible() && !row.isEmpty())
                .sorted(Comparator.comparingInt(IndexedCell::getIndex))
                .toList();
    }

    private static List<String> cells(TableRow<?> row) {
        return row.getChildrenUnmodifiable().stream()
                .filter(node -> node instanceof TableCell<?, ?>)
                .sorted(Comparator.comparingDouble(Node::getLayoutX))
                .map(node -> ((TableCell<?, ?>) node).getText())
                .toList();
    }

    private static List<List<String>> visibleRows(View view) {
        return filledRows(view).stream().map(PlayerPossessionViewIT::cells).toList();
    }

    private static List<String> players(View view) {
        return visibleRows(view).stream().map(row -> row.get(0)).toList();
    }

    private static List<String> highlighted(View view) {
        PseudoClass pseudoClass = PseudoClass.getPseudoClass("dashboard-selected");
        return filledRows(view).stream()
                .filter(row -> row.getPseudoClassStates().contains(pseudoClass))
                .map(row -> cells(row).get(0))
                .toList();
    }

    private static Color rowFill(View view, String player) {
        TableRow<?> row = filledRows(view).stream()
                .filter(candidate -> cells(candidate).get(0).equals(player))
                .findFirst().orElseThrow();
        var fills = row.getBackground().getFills();
        return (Color) fills.get(fills.size() - 1).getFill();
    }

    private static void clickHeader(View view, int column) {
        layout(view);
        TableColumn<?, ?> target = view.table().getColumns().get(column);
        Node header = view.table().lookupAll(".column-header").stream()
                .filter(node -> target.getStyleableNode() == node)
                .findFirst().orElseThrow();
        for (var type : List.of(MouseEvent.MOUSE_PRESSED, MouseEvent.MOUSE_RELEASED)) {
            Event.fireEvent(header, new MouseEvent(type, 5, 5, 5, 5, MouseButton.PRIMARY, 1,
                    false, false, false, false, type == MouseEvent.MOUSE_PRESSED, false, false,
                    false, false, true, new PickResult(header, 5, 5)));
        }
    }

    private static Task<?> pending(View view) {
        try {
            var field = PlayerPossessionController.class.getDeclaredField("pending");
            field.setAccessible(true);
            return (Task<?>) field.get(view.controller());
        } catch (ReflectiveOperationException exception) {
            throw new AssertionError(exception);
        }
    }

    private static AnalyticsApiClient client(String url) {
        return new AnalyticsApiClient(AnalyticsApiConfig.of(url));
    }

    private static ServerSocket server() throws IOException {
        ServerSocket server = new ServerSocket();
        server.bind(new InetSocketAddress("127.0.0.1", 0));
        server.setSoTimeout(WAIT_SECONDS * 1000);
        return server;
    }

    private static String url(ServerSocket server) {
        return "http://127.0.0.1:" + server.getLocalPort();
    }

    /** Answers one load: the possession map and then the entity list. */
    private static void serve(ServerSocket server, String query, String possession, String players)
            throws IOException {
        try (Socket socket = server.accept()) {
            readRequest(socket, "possession/players" + query);
            respond(socket, 200, possession);
        }
        try (Socket socket = server.accept()) {
            readRequest(socket, "players");
            respond(socket, 200, players);
        }
    }

    private static BufferedReader readRequest(Socket socket, String route) throws IOException {
        socket.setSoTimeout(WAIT_SECONDS * 1000);
        BufferedReader reader = new BufferedReader(
                new InputStreamReader(socket.getInputStream(), StandardCharsets.US_ASCII));
        assertEquals("GET /api/v1/analytics/" + route + " HTTP/1.1", reader.readLine());
        String line;
        do {
            line = reader.readLine();
            assertNotNull(line, "Expected complete HTTP request headers");
        } while (!line.isEmpty());
        return reader;
    }

    private static void respond(Socket socket, int status, String json) throws IOException {
        byte[] body = json.getBytes(StandardCharsets.UTF_8);
        var output = socket.getOutputStream();
        String headers = "HTTP/1.1 " + status + " Test\r\nContent-Type: application/json\r\nContent-Length: "
                + body.length + "\r\nConnection: close\r\n\r\n";
        output.write(headers.getBytes(StandardCharsets.US_ASCII));
        output.write(body);
        output.flush();
    }

    private static void awaitStatus(View view, String expected, CheckedAction trigger) throws Exception {
        await(view, expected::equals, trigger, "Expected status: " + expected);
    }

    /** Waits for the status that follows the loading message. */
    private static void awaitSettled(View view, CheckedAction trigger) throws Exception {
        await(view, status -> !LOADING.equals(status), trigger, "The load should finish");
    }

    private static void await(View view, java.util.function.Predicate<String> expected, CheckedAction trigger,
            String failure) throws Exception {
        CountDownLatch changed = new CountDownLatch(1);
        ChangeListener<DataStateView.State> listener = (observable, oldValue, newValue) -> {
            if (expected.test(view.status())) {
                changed.countDown();
            }
        };
        runOnFx(() -> view.state().stateProperty().addListener(listener));
        try {
            trigger.run();
            assertTrue(changed.await(WAIT_SECONDS, TimeUnit.SECONDS),
                    failure);
        } finally {
            runOnFx(() -> view.state().stateProperty().removeListener(listener));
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
