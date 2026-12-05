package com.taticanalytics.frontend.ranking;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.awt.image.BufferedImage;
import java.io.BufferedReader;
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
import java.util.List;
import java.util.concurrent.Callable;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;
import java.util.function.BooleanSupplier;
import java.util.function.Consumer;

import javax.imageio.ImageIO;

import com.taticanalytics.frontend.client.AnalyticsApiConfig;
import com.taticanalytics.frontend.concurrent.ApiTasks;

import javafx.application.Platform;
import javafx.css.PseudoClass;
import javafx.fxml.FXMLLoader;
import javafx.scene.Parent;
import javafx.scene.Scene;
import javafx.scene.control.Button;
import javafx.scene.control.Label;
import javafx.scene.control.ProgressBar;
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

        try (ServerSocket server = new ServerSocket(0, 50, InetAddress.getLoopbackAddress())) {
            System.setProperty(BASE_URL,
                    "http://" + InetAddress.getLoopbackAddress().getHostAddress() + ":" + server.getLocalPort());
            System.setProperty(REQUEST_TIMEOUT, "30000");

            verifyRanking(stage, server);
            verifyEmptyAndListFailure(stage, server);
            verifyCancellation(stage, server, "the cancel button",
                    view -> button(view, "#cancelButton").fire(), "Carregamento cancelado.");
            verifyCancellation(stage, server, "closing the window",
                    view -> stage.close(), "Aguardando o carregamento.");
            verifyCancellation(stage, server, "removing the component",
                    view -> stage.getScene().setRoot(new StackPane()), "Aguardando o carregamento.");
        } finally {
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
                assertEquals("Buscando a lista de jogadores…", status(view));
                assertTrue(button(view, "#loadButton").isDisabled());
                return null;
            });
            list.respond("200 OK", PLAYERS);
        }
        awaitStatus(view, "Carregando 0 de 5…");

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
                awaitStatus(view, "Carregando " + completed + " de 5…");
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
            assertEquals(List.of(1, 2, 3, 4, 0, 0),
                    table.getItems().stream().map(RankingEntry::position).toList());
            assertEquals("Ranking parcial: as posições consideram apenas quem foi carregado. Falhas: 1 de 5. "
                    + "Com dados insuficientes: 1. O servidor de análises encontrou um erro (HTTP 500). "
                    + "Tente novamente em instantes.", status(view));
            assertTrue(hasRowState(view, 2, "first"));
            assertTrue(hasRowState(view, 1, "second"));
            assertTrue(hasRowState(view, 3, "third"));
            for (String state : List.of("first", "second", "third")) {
                assertTrue(!hasRowState(view, 4, state) && !hasRowState(view, 5, state));
            }
            assertEquals("0,00 m", table.getColumns().get(3).getCellData(3));
            assertEquals("Time indefinido", table.getColumns().get(2).getCellData(2));
            assertEquals("Falha ao carregar", table.getColumns().get(5).getCellData(4));
            assertEquals("Dados insuficientes", table.getColumns().get(5).getCellData(5));
            return null;
        });
        snapshot(view, "ranking.png");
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
        request.respond("200 OK", "{\"totalDistance\":" + distance + ",\"maxSpeed\":0.0,\"maxSpeedKmh\":0.0}");
    }

    private static void verifyEmptyAndListFailure(Stage stage, ServerSocket server) throws Exception {
        Parent view = show(stage);
        fire(view, "#loadButton");
        try (Request list = accept(server, LIST_PATH)) {
            list.respond("200 OK", "[]");
        }
        awaitStatus(view, "Nenhum jogador foi encontrado nos dados de rastreamento.");
        assertTrue(onFx(() -> table(view).getItems().isEmpty()));

        fire(view, "#loadButton");
        try (Request list = accept(server, LIST_PATH)) {
            list.respond("503 Service Unavailable", "{}");
        }
        awaitStatus(view, "O servidor de análises encontrou um erro (HTTP 503). Tente novamente em instantes.");
        onFx(() -> {
            assertTrue(!button(view, "#loadButton").isDisabled());
            assertTrue(button(view, "#cancelButton").isDisabled());
            return null;
        });
        snapshot(view, "failure.png");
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
            assertTrue(table(view).getItems().isEmpty());
            return null;
        });
    }

    private static Parent show(Stage stage) throws Exception {
        return onFx(() -> {
            Parent view = FXMLLoader.load(
                    DistanceRankingViewIT.class.getResource("/fxml/ranking/distance-ranking.fxml"));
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
