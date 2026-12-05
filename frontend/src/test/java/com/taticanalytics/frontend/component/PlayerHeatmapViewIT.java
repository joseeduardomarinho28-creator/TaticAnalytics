package com.taticanalytics.frontend.component;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assumptions.assumeTrue;

import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStreamReader;
import java.net.InetSocketAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.Callable;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;

import com.taticanalytics.frontend.client.AnalyticsApiClient;
import com.taticanalytics.frontend.client.AnalyticsApiConfig;

import javafx.application.Platform;
import javafx.beans.value.ChangeListener;
import javafx.geometry.Rectangle2D;
import javafx.scene.Scene;
import javafx.scene.control.Button;
import javafx.scene.control.ComboBox;
import javafx.scene.control.Label;
import javafx.scene.image.PixelReader;
import javafx.scene.paint.Color;
import javafx.stage.Stage;
import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;

/** Opt-in window tests. Run this class on its own in a JavaFX-capable desktop. */
class PlayerHeatmapViewIT {
    private static final int WAIT_SECONDS = 10;
    private static final String ASYMMETRIC = """
            {"rows":2,"cols":3,"grid":[[0,0,4],[1,0,0]]}
            """;
    private static final String ZERO = """
            {"rows":2,"cols":3,"grid":[[0,0,0],[0,0,0]]}
            """;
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
                runOnFx(() -> view(stage).setPlayerId(7));
                try (Socket previous = server.accept()) {
                    var request = readRequest(previous, 7, 10, 15);
                    runOnFx(() -> {
                        assertTrue(status(stage).getText().startsWith("Carregando"));
                        assertFalse(control(stage, "#heatmapRows").isDisabled());
                        assertFalse(control(stage, "#heatmapCols").isDisabled());
                        control(stage, "#heatmapRows").getSelectionModel().select(1);
                    });
                    assertEquals(-1, request.read(), "The superseded request should be disconnected");
                }
                try (Socket previous = server.accept()) {
                    var request = readRequest(previous, 7, 2, 15);
                    runOnFx(() -> control(stage, "#heatmapCols").getSelectionModel().select(2));
                    assertEquals(-1, request.read(), "The column change should supersede the row-only request");
                }
                try (Socket current = server.accept()) {
                    readRequest(current, 7, 2, 3);
                    awaitStatus(stage, "Mapa de calor do jogador 7.", () -> respond(current, 200, ASYMMETRIC));
                }
                runOnFx(() -> {
                    assertEquals("4 s", ((Label) stage.getScene().lookup("#heatmapMaximum")).getText());
                    assertTrue(stage.getScene().lookup("#heatmapLegend").isVisible());
                    verifyAsymmetricRendering(stage);
                });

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
                    readRequest(current, 8, 2, 3);
                    awaitStatus(stage, "Sem tempo registrado no campo para o jogador 8.",
                            () -> respond(current, 200, ZERO));
                }
                runOnFx(() -> {
                    assertFalse(stage.getScene().lookup("#heatmapLegend").isVisible());
                    CanvasSample sample = sample(stage);
                    for (int row = 0; row < 2; row++) {
                        for (int col = 0; col < 3; col++) {
                            assertColor(FieldCanvas.GRASS, sample.cell(2, 3, row, col));
                        }
                    }
                });

                Button refresh = onFx(() -> (Button) stage.getScene().lookup("#heatmapRefresh"));
                runOnFx(refresh::fire);
                try (Socket current = server.accept()) {
                    readRequest(current, 8, 2, 3);
                    awaitStatus(stage, "O servidor de análises encontrou um erro (HTTP 503). "
                            + "Tente novamente em instantes.", () -> respond(current, 503, "{}"));
                }
                runOnFx(() -> {
                    assertFalse(refresh.isDisabled());
                    assertFalse(stage.getScene().lookup("#heatmapLegend").isVisible());
                });
                runOnFx(refresh::fire);
                try (Socket current = server.accept()) {
                    var request = readRequest(current, 8, 2, 3);
                    runOnFx(() -> view(stage).setPlayerId(null));
                    assertEquals(-1, request.read(), "Clearing the selection should disconnect the request");
                    assertEquals("Selecione um jogador para ver o mapa de calor.", onFx(() -> status(stage).getText()));
                }
            } finally {
                runOnFx(() -> closeView(stage));
            }
        }
    }

    @Test
    void rendersDistinctPlayersFromTheSampleBackend() throws Exception {
        String backend = System.getProperty("heatmap.test.backend.url");
        assumeTrue(backend != null, "Set heatmap.test.backend.url to a local instance of the sample API");
        Stage stage = openView(client(backend));
        try {
            awaitStatus(stage, "Mapa de calor do jogador 2.", () -> runOnFx(() -> view(stage).setPlayerId(2)));
            CanvasSample playerTwo = onFx(() -> sample(stage));
            awaitStatus(stage, "Mapa de calor do jogador 7.", () -> runOnFx(() -> view(stage).setPlayerId(7)));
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

    private static void verifyAsymmetricRendering(Stage stage) {
        CanvasSample sample = sample(stage);
        assertColor(FieldCanvas.GRASS.interpolate(HOT, 0.65), sample.cell(2, 3, 0, 2));
        assertColor(FieldCanvas.GRASS.interpolate(HOT, 0.65 / 4), sample.cell(2, 3, 1, 0));
        assertColor(FieldCanvas.GRASS, sample.cell(2, 3, 0, 0));
        assertColor(FieldCanvas.GRASS, sample.cell(2, 3, 1, 2));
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
            // The offset avoids the halfway line through the centre column of the 2 x 3 grid.
            int x = (int) (cell.getMinX() + 0.3 * cell.getWidth());
            int y = (int) (cell.getMinY() + 0.3 * cell.getHeight());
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
        view(stage).setPlayerId(null);
        stage.close();
    }

    private static PlayerHeatmapView view(Stage stage) {
        return (PlayerHeatmapView) stage.getScene().getRoot();
    }

    private static Label status(Stage stage) {
        return (Label) stage.getScene().lookup("#heatmapStatus");
    }

    private static FieldCanvas field(Stage stage) {
        return (FieldCanvas) stage.getScene().lookup("#heatmapField");
    }

    private static ComboBox<?> control(Stage stage, String selector) {
        return (ComboBox<?>) stage.getScene().lookup(selector);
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
        String line;
        do {
            line = reader.readLine();
            assertNotNull(line, "Expected complete HTTP request headers");
        } while (!line.isEmpty());
        return reader;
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
        ChangeListener<String> listener = (observable, oldValue, newValue) -> {
            if (expected.equals(newValue)) {
                changed.countDown();
            }
        };
        runOnFx(() -> status(stage).textProperty().addListener(listener));
        try {
            trigger.run();
            assertTrue(changed.await(WAIT_SECONDS, TimeUnit.SECONDS),
                    () -> "Expected status: " + expected);
        } finally {
            runOnFx(() -> status(stage).textProperty().removeListener(listener));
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
