package com.taticanalytics.frontend.controller;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.awt.image.BufferedImage;
import java.io.IOException;
import java.io.OutputStream;
import java.io.RandomAccessFile;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.concurrent.Callable;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicReference;
import java.util.function.BooleanSupplier;

import javax.imageio.ImageIO;

import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpHandler;
import com.sun.net.httpserver.HttpServer;
import com.taticanalytics.frontend.app.SceneManager;
import com.taticanalytics.frontend.client.AnalyticsApiConfig;
import com.taticanalytics.frontend.client.ApiErrorTranslator;
import com.taticanalytics.frontend.concurrent.ApiTasks;

import javafx.application.Platform;
import javafx.concurrent.Task;
import javafx.fxml.FXMLLoader;
import javafx.scene.Parent;
import javafx.scene.control.Button;
import javafx.scene.control.Label;
import javafx.scene.control.ProgressBar;
import javafx.scene.image.WritableImage;
import javafx.stage.Stage;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

/** Opt-in integration test that opens a JavaFX window against a loopback upload stub. */
class MatchUploadViewIT {
    private static final String CREATED = "{\"matchId\":\"d397f39a-cf9c-4f65-b376-96ce5d0bbfc8\"}";

    private final AtomicReference<HttpHandler> handler = new AtomicReference<>();
    private final AtomicInteger requests = new AtomicInteger();
    private final List<String> uploaded = new CopyOnWriteArrayList<>();
    private Stage stage;
    private SceneManager scenes;
    private MatchUploadController controller;

    @TempDir
    private Path files;

    @Test
    void uploadsWithProgressReportsFailuresAndCancelsSafely() throws Exception {
        HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        ExecutorService executor = Executors.newCachedThreadPool();
        server.setExecutor(executor);
        server.createContext("/", exchange -> {
            if (exchange.getRequestURI().getPath().endsWith("/matches")) {
                requests.incrementAndGet();
                try (exchange) {
                    handler.get().handle(exchange);
                }
            } else {
                try (exchange) {
                    reply(exchange, 200, "[]");
                }
            }
        });
        server.start();
        String previous = System.getProperty(AnalyticsApiConfig.BASE_URL_PROPERTY);
        System.setProperty(AnalyticsApiConfig.BASE_URL_PROPERTY,
                "http://127.0.0.1:" + server.getAddress().getPort());
        CountDownLatch started = new CountDownLatch(1);
        Platform.startup(() -> {
            Platform.setImplicitExit(false);
            started.countDown();
        });
        try {
            assertTrue(started.await(5, TimeUnit.SECONDS));
            stage = onFx(Stage::new);
            scenes = new SceneManager(stage);
            verifyNavigation();
            openUpload();
            verifyLocalRejections();
            verifyProgressAndSuccess();
            verifyServerFailures();
            verifyFileChangedDuringUpload();
            verifyCancellation();
        } finally {
            try {
                onFx(() -> {
                    stage.close();
                    ApiTasks.shutdown();
                    Platform.exit();
                    return null;
                });
            } finally {
                server.stop(0);
                executor.shutdownNow();
                if (previous == null) {
                    System.clearProperty(AnalyticsApiConfig.BASE_URL_PROPERTY);
                } else {
                    System.setProperty(AnalyticsApiConfig.BASE_URL_PROPERTY, previous);
                }
            }
        }
    }

    private void verifyNavigation() throws Exception {
        onFx(() -> {
            scenes.showHome();
            return null;
        });
        snapshot("00-home");
        onFx(() -> {
            button("#uploadButton").fire();
            assertFalse(button("#chooseButton").isDisabled());
            assertTrue(button("#sendButton").isDisabled());
            assertFalse(button("#cancelButton").isVisible());
            assertEquals(List.of("*.json"),
                    MatchUploadController.createFileChooser().getExtensionFilters().get(0).getExtensions());
            button("#backButton").fire();
            button("#uploadButton").fire();
            return null;
        });
        snapshot("01-inicial");
    }

    private void openUpload() throws Exception {
        onFx(() -> {
            FXMLLoader loader = new FXMLLoader(getClass().getResource("/fxml/match-upload.fxml"));
            Parent root = loader.load();
            controller = loader.getController();
            controller.setSceneManager(scenes);
            controller.setOnMatchUploaded(uploaded::add);
            stage.getScene().setRoot(root);
            return null;
        });
    }

    private void verifyLocalRejections() throws Exception {
        send(Files.writeString(files.resolve("partida.txt"), "{}"));
        awaitStatus("Selecione um arquivo com extensão .json.");
        send(Files.writeString(files.resolve("quebrado.json"), "{\"frames\":["));
        awaitStatus("O arquivo contém JSON inválido.");
        send(Files.writeString(files.resolve("outro.json"), "{\"a\":1}"));
        awaitStatus("Envie um objeto JSON de rastreamento com o campo frames como lista.");
        Path large = files.resolve("grande.json");
        try (RandomAccessFile file = new RandomAccessFile(large.toFile(), "rw")) {
            file.setLength(20L * 1024 * 1024 + 1);
        }
        send(large);
        awaitStatus("O arquivo excede o limite de 20 MiB.");
        snapshot("02-arquivo-grande");
        assertEquals(0, requests.get(), "Rejected files must not reach the server");
    }

    private void verifyProgressAndSuccess() throws Exception {
        CountDownLatch read = new CountDownLatch(1);
        CountDownLatch answer = new CountDownLatch(1);
        handler.set(exchange -> {
            await(read);
            drain(exchange);
            await(answer);
            reply(exchange, 201, CREATED);
        });
        send(largeTracking("partida.json"));
        // The stub is not reading yet, so only part of the file can leave the client.
        awaitFx(() -> label("#progressLabel").getText().startsWith("Enviando:"));
        onFx(() -> {
            double progress = progressBar().getProgress();
            assertTrue(progress > 0 && progress < 1, "Unexpected progress " + progress);
            assertTrue(button("#chooseButton").isDisabled());
            assertTrue(button("#sendButton").isDisabled());
            assertTrue(button("#backButton").isDisabled());
            assertTrue(button("#cancelButton").isVisible());
            return null;
        });
        snapshot("03-progresso");
        read.countDown();
        awaitFx(() -> label("#progressLabel").getText().contains("Aguardando a confirmação"));
        snapshot("04-aguardando");
        assertTrue(uploaded.isEmpty());
        answer.countDown();
        awaitStatus("Partida registrada. Identificador: d397f39a-cf9c-4f65-b376-96ce5d0bbfc8");
        onFx(() -> {
            assertTrue(button("#sendButton").isDisabled(), "A new selection is required after success");
            assertFalse(button("#cancelButton").isVisible());
            assertFalse(button("#backButton").isDisabled());
            return null;
        });
        assertEquals(List.of("d397f39a-cf9c-4f65-b376-96ce5d0bbfc8"), uploaded);
        snapshot("05-sucesso");
    }

    private void verifyServerFailures() throws Exception {
        Path file = Files.writeString(files.resolve("curta.json"), "{\"frames\":[]}");
        handler.set(exchange -> {
            drain(exchange);
            reply(exchange, 400, "{\"status\":400,\"message\":\"detalhe interno\"}");
        });
        send(file);
        awaitStatusContaining("O servidor recusou o arquivo (HTTP 400)");
        handler.set(exchange -> {
            drain(exchange);
            reply(exchange, 201, "{\"id\":1}");
        });
        retry();
        awaitStatusContaining("fora do contrato");
        snapshot("06-resposta-fora-do-contrato");
        handler.set(MatchUploadViewIT::drain);
        retry();
        awaitStatusContaining("falhou no meio do envio");
        snapshot("07-falha-no-meio");
        assertEquals(1, uploaded.size());
    }

    private void verifyFileChangedDuringUpload() throws Exception {
        CountDownLatch read = new CountDownLatch(1);
        handler.set(exchange -> {
            await(read);
            drain(exchange);
            reply(exchange, 201, CREATED);
        });
        Path file = largeTracking("alterada.json");
        send(file);
        awaitFx(() -> label("#progressLabel").getText().startsWith("Enviando:"));
        try (RandomAccessFile target = new RandomAccessFile(file.toFile(), "rw")) {
            target.setLength(1);
        }
        read.countDown();
        awaitStatus("O arquivo foi alterado durante o envio. Selecione-o novamente.");
        snapshot("08-arquivo-alterado");
        assertEquals(1, uploaded.size());
    }

    private void verifyCancellation() throws Exception {
        CountDownLatch release = new CountDownLatch(1);
        handler.set(exchange -> await(release));
        Path file = largeTracking("cancelada.json");
        send(file);
        awaitFx(() -> label("#progressLabel").getText().startsWith("Enviando:"));
        Task<String> cancelled = onFx(() -> {
            Task<String> task = controller.pendingUpload();
            button("#cancelButton").fire();
            assertNull(controller.pendingUpload());
            assertFalse(button("#sendButton").isDisabled());
            assertEquals(ApiErrorTranslator.UPLOAD_CANCELLED, label("#statusLabel").getText());
            return task;
        });
        assertTrue(cancelled.isCancelled());
        snapshot("09-cancelado");

        // Replacing the screen also cancels, after the cancelled upload released its worker.
        int before = requests.get();
        send(file);
        awaitFx(() -> requests.get() > before);
        Task<String> abandoned = onFx(() -> {
            Task<String> task = controller.pendingUpload();
            scenes.showHome();
            assertNull(controller.pendingUpload());
            return task;
        });
        assertTrue(abandoned.isCancelled());
        release.countDown();
        assertEquals(1, uploaded.size());
    }

    private Path largeTracking(String name) throws IOException {
        return Files.writeString(files.resolve(name), "{\"frames\":[]," + " ".repeat(19 * 1024 * 1024) + "\"v\":1}");
    }

    private void send(Path file) throws Exception {
        onFx(() -> {
            controller.setFileDialog(window -> file.toFile());
            button("#chooseButton").fire();
            assertEquals(file.getFileName().toString(), label("#fileLabel").getText());
            button("#sendButton").fire();
            return null;
        });
    }

    private void retry() throws Exception {
        onFx(() -> {
            button("#sendButton").fire();
            return null;
        });
    }

    private void awaitStatus(String expected) throws Exception {
        awaitFx(() -> controller.pendingUpload() == null && label("#statusLabel").getText().equals(expected));
    }

    private void awaitStatusContaining(String expected) throws Exception {
        awaitFx(() -> controller.pendingUpload() == null && label("#statusLabel").getText().contains(expected));
    }

    private Button button(String id) {
        return (Button) stage.getScene().lookup(id);
    }

    private Label label(String id) {
        return (Label) stage.getScene().lookup(id);
    }

    private ProgressBar progressBar() {
        return (ProgressBar) stage.getScene().lookup("#progressBar");
    }

    private void snapshot(String name) throws Exception {
        String directory = System.getProperty("ta101.evidence-dir");
        if (directory == null) {
            return;
        }
        BufferedImage image = onFx(() -> {
            stage.getScene().getRoot().applyCss();
            stage.getScene().getRoot().layout();
            WritableImage source = stage.getScene().snapshot(null);
            BufferedImage copy = new BufferedImage((int) source.getWidth(), (int) source.getHeight(),
                    BufferedImage.TYPE_INT_ARGB);
            for (int y = 0; y < copy.getHeight(); y++) {
                for (int x = 0; x < copy.getWidth(); x++) {
                    copy.setRGB(x, y, source.getPixelReader().getArgb(x, y));
                }
            }
            return copy;
        });
        Files.createDirectories(Path.of(directory));
        ImageIO.write(image, "png", Path.of(directory, name + ".png").toFile());
    }

    private static void awaitFx(BooleanSupplier condition) throws Exception {
        long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(15);
        while (!onFx(condition::getAsBoolean)) {
            assertTrue(System.nanoTime() < deadline, "Timed out waiting for the screen");
            Thread.sleep(20);
        }
    }

    private static <T> T onFx(Callable<T> action) throws Exception {
        FutureTask<T> task = new FutureTask<>(action);
        Platform.runLater(task);
        return task.get(10, TimeUnit.SECONDS);
    }

    private static void await(CountDownLatch latch) throws IOException {
        try {
            if (!latch.await(20, TimeUnit.SECONDS)) {
                throw new IOException("Stub was not released");
            }
        } catch (InterruptedException ex) {
            Thread.currentThread().interrupt();
            throw new IOException(ex);
        }
    }

    private static void drain(HttpExchange exchange) throws IOException {
        exchange.getRequestBody().transferTo(OutputStream.nullOutputStream());
    }

    private static void reply(HttpExchange exchange, int status, String body) throws IOException {
        byte[] bytes = body.getBytes(StandardCharsets.UTF_8);
        exchange.getResponseHeaders().set("Content-Type", "application/json");
        exchange.sendResponseHeaders(status, bytes.length);
        exchange.getResponseBody().write(bytes);
    }
}
