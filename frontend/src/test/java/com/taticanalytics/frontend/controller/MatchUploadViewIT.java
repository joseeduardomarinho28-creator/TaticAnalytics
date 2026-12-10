package com.taticanalytics.frontend.controller;

import static com.taticanalytics.frontend.text.UiText.text;

import com.taticanalytics.frontend.text.UiText;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertSame;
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
import java.util.concurrent.atomic.AtomicLong;
import java.util.concurrent.atomic.AtomicReference;
import java.util.function.BooleanSupplier;
import java.util.function.UnaryOperator;

import javax.imageio.ImageIO;

import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpHandler;
import com.sun.net.httpserver.HttpServer;
import com.taticanalytics.frontend.app.SceneManager;
import com.taticanalytics.frontend.client.AnalyticsApiConfig;
import com.taticanalytics.frontend.client.UploadProgress;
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
    private final CountDownLatch release = new CountDownLatch(1);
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
        String previousTimeout = System.getProperty(AnalyticsApiConfig.UPLOAD_TIMEOUT_PROPERTY);
        System.setProperty(AnalyticsApiConfig.BASE_URL_PROPERTY,
                "http://127.0.0.1:" + server.getAddress().getPort());
        try {
            runInWindow();
        } finally {
            release.countDown();
            server.stop(0);
            executor.shutdownNow();
            restore(AnalyticsApiConfig.BASE_URL_PROPERTY, previous);
            restore(AnalyticsApiConfig.UPLOAD_TIMEOUT_PROPERTY, previousTimeout);
        }
    }

    private void runInWindow() throws Exception {
        CountDownLatch started = new CountDownLatch(1);
        // Fails if JavaFX already runs in this JVM, so each window test class needs its own invocation.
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
            verifyFailureDuringPublication();
            verifyFileChangedDuringUpload();
            verifyCancellation();
            verifyQueuedOutcomes();
            verifyWindowClose();
            verifyDeadline();
        } finally {
            onFx(() -> {
                if (stage != null) {
                    stage.close();
                }
                ApiTasks.shutdown();
                Platform.exit();
                return null;
            });
        }
    }

    private static void restore(String property, String value) {
        if (value == null) {
            System.clearProperty(property);
        } else {
            System.setProperty(property, value);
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
            FXMLLoader loader = new FXMLLoader(getClass().getResource("/fxml/match-upload.fxml"), UiText.resources());
            Parent root = loader.load();
            controller = loader.getController();
            controller.setSceneManager(scenes);
            controller.setOnMatchUploaded(uploaded::add);
            stage.getScene().setRoot(root);
            // The scroll pane attaches its content when CSS creates the skin.
            root.applyCss();
            return null;
        });
    }

    private void verifyLocalRejections() throws Exception {
        send(Files.writeString(files.resolve("partida.txt"), "{}"));
        awaitStatus(text("upload.file.extension"));
        send(Files.writeString(files.resolve("quebrado.json"), "{\"frames\":["));
        awaitStatus(text("upload.file.invalidJson"));
        send(Files.writeString(files.resolve("outro.json"), "{\"a\":1}"));
        awaitStatus(text("upload.file.frames"));
        Path large = files.resolve("grande.json");
        try (RandomAccessFile file = new RandomAccessFile(large.toFile(), "rw")) {
            file.setLength(640L * 1024 * 1024 + 1);
        }
        send(large);
        awaitStatus(text("upload.file.tooLarge"));
        snapshot("02-arquivo-grande");
        assertEquals(0, requests.get(), "Rejected files must not reach the server");
    }

    private void verifyProgressAndSuccess() throws Exception {
        CountDownLatch answer = new CountDownLatch(1);
        handler.set(exchange -> {
            drain(exchange);
            await(answer);
            reply(exchange, 201, CREATED);
        });
        Hold hold = holdNextUpload();
        int before = requests.get();
        send(largeTracking("partida.json"));
        hold.awaitReached();
        awaitFx(() -> label("#progressLabel").getText().startsWith(text("upload.progress").split("\\{", 2)[0]));
        onFx(() -> {
            double progress = progressBar().getProgress();
            assertTrue(progress > 0 && progress < 1, "Unexpected progress " + progress);
            assertTrue(button("#chooseButton").isDisabled());
            assertTrue(button("#sendButton").isDisabled());
            assertTrue(button("#backButton").isDisabled());
            assertTrue(button("#cancelButton").isVisible());
            // Neither the disabled button nor a direct second activation starts another upload.
            Task<String> first = controller.pendingUpload();
            button("#sendButton").fire();
            controller.handleSend();
            assertSame(first, controller.pendingUpload());
            return null;
        });
        snapshot("03-progresso");
        hold.release();
        awaitFx(() -> label("#progressLabel").getText().equals(text("upload.waiting")));
        snapshot("04-aguardando");
        assertTrue(uploaded.isEmpty());
        answer.countDown();
        awaitStatus(text("upload.success", "d397f39a-cf9c-4f65-b376-96ce5d0bbfc8"));
        onFx(() -> {
            assertTrue(button("#sendButton").isDisabled(), "A new selection is required after success");
            assertFalse(button("#cancelButton").isVisible());
            assertFalse(button("#backButton").isDisabled());
            return null;
        });
        assertEquals(List.of("d397f39a-cf9c-4f65-b376-96ce5d0bbfc8"), uploaded);
        assertEquals(before + 1, requests.get(), "A repeated activation must not send another POST");
        snapshot("05-sucesso");
    }

    private void verifyServerFailures() throws Exception {
        Path file = Files.writeString(files.resolve("curta.json"), "{\"frames\":[]}");
        handler.set(exchange -> {
            drain(exchange);
            reply(exchange, 400, "{\"status\":400,\"message\":\"detalhe interno\"}");
        });
        send(file);
        awaitStatusContaining(text("upload.http.invalid", text("api.http.code", 400)));
        handler.set(exchange -> {
            drain(exchange);
            reply(exchange, 201, "{\"id\":1}");
        });
        retry();
        awaitStatusContaining(text("upload.deserialization"));
        snapshot("06-resposta-fora-do-contrato");
        assertEquals(1, uploaded.size());
    }

    private void verifyFailureDuringPublication() throws Exception {
        CountDownLatch dropped = new CountDownLatch(1);
        handler.set(exchange -> {
            // Closing before any response drops the connection while the client still holds most of the file.
            exchange.close();
            dropped.countDown();
        });
        Hold hold = holdNextUpload();
        send(largeTracking("interrompida.json"));
        hold.awaitReached();
        assertTrue(dropped.await(10, TimeUnit.SECONDS));
        hold.release();
        awaitStatusContaining(text("upload.transport"));
        assertTrue(hold.published.get() < hold.total.get(), "The whole file was published");
        snapshot("07-falha-no-meio");
        assertEquals(1, uploaded.size());
    }

    private void verifyFileChangedDuringUpload() throws Exception {
        handler.set(exchange -> {
            drain(exchange);
            reply(exchange, 201, CREATED);
        });
        Path file = largeTracking("alterada.json");
        Hold hold = holdNextUpload();
        send(file);
        hold.awaitReached();
        try (RandomAccessFile target = new RandomAccessFile(file.toFile(), "rw")) {
            target.setLength(1);
        }
        hold.release();
        awaitStatus(text("upload.file.changedDuringSend"));
        snapshot("08-arquivo-alterado");
        assertEquals(1, uploaded.size());
    }

    private void verifyCancellation() throws Exception {
        handler.set(exchange -> await(release));
        Path file = largeTracking("cancelada.json");
        Hold hold = holdNextUpload();
        send(file);
        hold.awaitReached();
        awaitFx(() -> label("#progressLabel").getText().startsWith(text("upload.progress").split("\\{", 2)[0]));
        Task<String> cancelled = onFx(() -> {
            Task<String> task = controller.pendingUpload();
            button("#cancelButton").fire();
            assertNull(controller.pendingUpload());
            assertFalse(button("#sendButton").isDisabled());
            assertEquals(text("upload.cancelled") + text("upload.unconfirmedNote"), label("#statusLabel").getText());
            return task;
        });
        assertTrue(cancelled.isCancelled());
        snapshot("09-cancelado");
        hold.release();
        controller.setProgressDecorator(UnaryOperator.identity());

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
        assertEquals(1, uploaded.size());
    }

    /** Success and failure already queued for the JavaFX thread when the user acts. */
    private void verifyQueuedOutcomes() throws Exception {
        Path file = Files.writeString(files.resolve("enfileirada.json"), "{\"frames\":[]}");
        for (int status : new int[] {201, 400}) {
            handler.set(exchange -> {
                drain(exchange);
                reply(exchange, status, status == 201 ? CREATED : "{}");
            });
            openUpload();
            AtomicReference<Parent> abandonedRoot = new AtomicReference<>();
            Task<String> queued = onFx(() -> {
                Task<String> task = startAndHoldFxUntilDone(file);
                abandonedRoot.set(stage.getScene().getRoot());
                scenes.showHome();
                assertNull(controller.pendingUpload());
                return task;
            });
            Task.State expected = status == 201 ? Task.State.SUCCEEDED : Task.State.FAILED;
            awaitFx(() -> queued.getState() == expected);
            onFx(() -> {
                Label abandonedStatus = (Label) abandonedRoot.get().lookup("#statusLabel");
                assertEquals(text("upload.cancelled") + text("upload.unconfirmedNote"), abandonedStatus.getText());
                return null;
            });
            assertEquals(1, uploaded.size(), "An abandoned screen must not report the match");
        }

        // Cancel pressed too late keeps the queued result.
        handler.set(exchange -> {
            drain(exchange);
            reply(exchange, 201, CREATED);
        });
        openUpload();
        onFx(() -> {
            startAndHoldFxUntilDone(file);
            button("#cancelButton").fire();
            return null;
        });
        awaitStatus(text("upload.success", "d397f39a-cf9c-4f65-b376-96ce5d0bbfc8"));
        assertEquals(2, uploaded.size());
    }

    /** Must run on the JavaFX thread, which stays busy so the terminal callback cannot run yet. */
    private Task<String> startAndHoldFxUntilDone(Path file) throws InterruptedException {
        controller.setFileDialog(window -> file.toFile());
        button("#chooseButton").fire();
        button("#sendButton").fire();
        Task<String> task = controller.pendingUpload();
        long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(8);
        while (!task.isDone()) {
            assertTrue(System.nanoTime() < deadline, "The upload did not finish");
            Thread.sleep(5);
        }
        assertSame(task, controller.pendingUpload());
        return task;
    }

    private void verifyWindowClose() throws Exception {
        handler.set(exchange -> await(release));
        openUpload();
        Hold hold = holdNextUpload();
        send(largeTracking("janela-fechada.json"));
        hold.awaitReached();
        Task<String> closed = onFx(() -> {
            Task<String> task = controller.pendingUpload();
            stage.hide();
            assertNull(controller.pendingUpload());
            assertEquals(text("upload.cancelled") + text("upload.unconfirmedNote"), label("#statusLabel").getText());
            stage.show();
            return task;
        });
        assertTrue(closed.isCancelled());
        hold.release();
    }

    private void verifyDeadline() throws Exception {
        handler.set(exchange -> {
            drain(exchange);
            exchange.sendResponseHeaders(201, 100);
            exchange.getResponseBody().write('{');
            exchange.getResponseBody().flush();
            await(release);
        });
        System.setProperty(AnalyticsApiConfig.UPLOAD_TIMEOUT_PROPERTY, "1500");
        // The client reads its configuration once per SceneManager.
        scenes = new SceneManager(stage);
        openUpload();
        send(Files.writeString(files.resolve("lenta.json"), "{\"frames\":[]}"));
        awaitStatusContaining(text("upload.timeout"));
        onFx(() -> {
            assertFalse(button("#backButton").isDisabled());
            return null;
        });
        snapshot("11-prazo");
        assertEquals(2, uploaded.size());
    }

    private Hold holdNextUpload() {
        Hold hold = new Hold();
        controller.setProgressDecorator(hold::decorate);
        return hold;
    }

    /** Stops publication at its first progress report, independently of socket buffer sizes. */
    private static final class Hold {
        private final CountDownLatch reached = new CountDownLatch(1);
        private final CountDownLatch released = new CountDownLatch(1);
        private final AtomicLong published = new AtomicLong();
        private final AtomicLong total = new AtomicLong();

        private UploadProgress decorate(UploadProgress screen) {
            return (bytes, size) -> {
                published.set(bytes);
                total.set(size);
                screen.onProgress(bytes, size);
                if (reached.getCount() > 0) {
                    reached.countDown();
                    try {
                        released.await(20, TimeUnit.SECONDS);
                    } catch (InterruptedException ex) {
                        Thread.currentThread().interrupt();
                    }
                }
            };
        }

        private void awaitReached() throws InterruptedException {
            assertTrue(reached.await(10, TimeUnit.SECONDS), "No progress was reported");
        }

        private void release() {
            released.countDown();
        }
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
