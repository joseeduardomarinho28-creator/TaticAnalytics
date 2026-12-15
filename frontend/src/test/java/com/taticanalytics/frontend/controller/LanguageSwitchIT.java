package com.taticanalytics.frontend.controller;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;

import java.awt.image.BufferedImage;
import java.io.IOException;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.concurrent.Callable;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;

import javax.imageio.ImageIO;

import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import com.sun.net.httpserver.HttpServer;
import com.taticanalytics.frontend.app.SceneManager;
import com.taticanalytics.frontend.client.AnalyticsApiConfig;
import com.taticanalytics.frontend.text.UiLanguage;
import com.taticanalytics.frontend.text.UiPreferences;
import com.taticanalytics.frontend.text.UiText;

import javafx.application.Platform;
import javafx.scene.Scene;
import javafx.scene.control.Button;
import javafx.stage.Stage;

/**
 * Window integration test for TA-139: verifies switching between Portuguese and English via NavBar,
 * persisting the choice to preferences, and rendering all screens in both languages (including small windows).
 * Pass {@code -Dta139.evidence-dir=<folder>} to save PNG captures.
 */
class LanguageSwitchIT {
    private static HttpServer server;
    private static String previousBaseUrl;
    private static String previousPrefsFile;

    @BeforeAll
    static void startJavaFxAndStub() throws Exception {
        previousBaseUrl = System.getProperty(AnalyticsApiConfig.BASE_URL_PROPERTY);
        previousPrefsFile = System.getProperty(UiPreferences.FILE_PROPERTY);

        server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/api/v1/analytics/players", exchange -> sendJson(exchange,
                "[{\"id\":7,\"type\":\"player\",\"team_id\":1,\"frame_count\":120},"
                        + "{\"id\":10,\"type\":\"player\",\"team_id\":2,\"frame_count\":95}]"));
        server.createContext("/api/v1/analytics/player/7/stats", exchange -> sendJson(exchange,
                "{\"totalDistance\":1234.5,\"maxSpeed\":7.89,\"maxSpeedKmh\":28.4}"));
        server.createContext("/api/v1/analytics/player/10/stats", exchange -> sendJson(exchange,
                "{\"totalDistance\":980.2,\"maxSpeed\":6.97,\"maxSpeedKmh\":25.1}"));
        server.createContext("/api/v1/analytics/player/7/heatmap", exchange -> sendJson(exchange,
                "{\"playerId\":7,\"rows\":10,\"cols\":15,\"fieldWidth\":105.0,\"fieldHeight\":68.0,"
                        + "\"grid\":[[0,0,0,0,0,0,0,0,0,0,0,0,0,0,0],"
                        + "[0,0,0,0,0,0,0,0,0,0,0,0,0,0,0],"
                        + "[0,0,0,0,0,1.2,2.4,1.8,0,0,0,0,0,0,0],"
                        + "[0,0,0,0,0,2.1,4.5,3.0,0,0,0,0,0,0,0],"
                        + "[0,0,0,0,0,1.5,3.2,2.1,0,0,0,0,0,0,0],"
                        + "[0,0,0,0,0,0,0,0,0,0,0,0,0,0,0],"
                        + "[0,0,0,0,0,0,0,0,0,0,0,0,0,0,0],"
                        + "[0,0,0,0,0,0,0,0,0,0,0,0,0,0,0],"
                        + "[0,0,0,0,0,0,0,0,0,0,0,0,0,0,0],"
                        + "[0,0,0,0,0,0,0,0,0,0,0,0,0,0,0]]}"));
        server.createContext("/api/v1/analytics/possession/teams", exchange -> sendJson(exchange,
                "{\"1\":34.5,\"2\":25.5}"));
        server.createContext("/api/v1/analytics/possession/players", exchange -> sendJson(exchange,
                "{\"7\":21.3,\"10\":14.2}"));
        server.start();
        System.setProperty(AnalyticsApiConfig.BASE_URL_PROPERTY,
                "http://127.0.0.1:" + server.getAddress().getPort());

        CountDownLatch ready = new CountDownLatch(1);
        try {
            Platform.startup(ready::countDown);
        } catch (IllegalStateException alreadyStarted) {
            ready.countDown();
        }
        if (!ready.await(15, TimeUnit.SECONDS)) {
            throw new IllegalStateException("JavaFX platform did not start.");
        }
    }

    @AfterEach
    void restoreLanguage() {
        UiText.setLanguage(UiLanguage.PT_BR);
    }

    @AfterAll
    static void stopStub() {
        if (server != null) {
            server.stop(0);
        }
        restoreProperty(AnalyticsApiConfig.BASE_URL_PROPERTY, previousBaseUrl);
        restoreProperty(UiPreferences.FILE_PROPERTY, previousPrefsFile);
    }

    @Test
    void switchesLanguageAndCapturesScreensInBothLanguages(@TempDir Path tempDir) throws Exception {
        Path prefsFile = tempDir.resolve("preferences.properties");
        System.setProperty(UiPreferences.FILE_PROPERTY, prefsFile.toString());
        UiText.setLanguage(UiLanguage.PT_BR);

        AtomicReference<Stage> stageRef = new AtomicReference<>();
        AtomicReference<SceneManager> managerRef = new AtomicReference<>();
        runOnFx(() -> {
            Stage stage = new Stage();
            stage.setWidth(1200);
            stage.setHeight(760);
            SceneManager manager = new SceneManager(stage);
            manager.showHome();
            stageRef.set(stage);
            managerRef.set(manager);
            return null;
        });

        try {
            Thread.sleep(600);
            runOnFx(() -> {
                Stage stage = stageRef.get();
                Button navHome = (Button) stage.getScene().lookup("#navHome");
                Button navLang = (Button) stage.getScene().lookup("#navLanguage");
                assertNotNull(navHome);
                assertNotNull(navLang);
                assertEquals("Início", navHome.getText());
                assertEquals("EN", navLang.getText());
                capture(stage.getScene(), "01-home-pt-1200x760");
                navLang.fire();
                return null;
            });

            Thread.sleep(600);
            assertEquals(UiLanguage.EN, UiText.language());
            assertEquals(UiLanguage.EN, new UiPreferences(prefsFile).loadLanguage());

            runOnFx(() -> {
                Stage stage = stageRef.get();
                Button navHome = (Button) stage.getScene().lookup("#navHome");
                Button navLang = (Button) stage.getScene().lookup("#navLanguage");
                assertEquals("Home", navHome.getText());
                assertEquals("PT", navLang.getText());
                capture(stage.getScene(), "02-home-en-1200x760");
                stage.setWidth(640);
                stage.setHeight(520);
                return null;
            });
            Thread.sleep(300);
            runOnFx(() -> {
                capture(stageRef.get().getScene(), "03-home-en-640x520");
                stageRef.get().setWidth(1200);
                stageRef.get().setHeight(760);
                managerRef.get().showPlayerAnalysis(7);
                return null;
            });

            Thread.sleep(900);
            runOnFx(() -> {
                capture(stageRef.get().getScene(), "04-player-en-1200x760");
                managerRef.get().showDistanceRanking();
                return null;
            });

            Thread.sleep(900);
            runOnFx(() -> {
                capture(stageRef.get().getScene(), "05-ranking-en-1200x760");
                managerRef.get().showTeamPossession();
                return null;
            });

            Thread.sleep(900);
            runOnFx(() -> {
                capture(stageRef.get().getScene(), "06-possession-en-1200x760");
                managerRef.get().showMatchUpload();
                return null;
            });

            Thread.sleep(500);
            runOnFx(() -> {
                capture(stageRef.get().getScene(), "07-upload-en-1200x760");
                stageRef.get().setWidth(480);
                stageRef.get().setHeight(400);
                return null;
            });

            Thread.sleep(300);
            runOnFx(() -> {
                Stage stage = stageRef.get();
                capture(stage.getScene(), "08-upload-en-480x400");
                Button navLang = (Button) stage.getScene().lookup("#navLanguage");
                navLang.fire();
                return null;
            });

            Thread.sleep(400);
            assertEquals(UiLanguage.PT_BR, UiText.language());
            assertEquals(UiLanguage.PT_BR, new UiPreferences(prefsFile).loadLanguage());
        } finally {
            runOnFx(() -> {
                if (stageRef.get() != null) {
                    stageRef.get().close();
                }
                return null;
            });
        }
    }

    private static void capture(Scene scene, String name) {
        String folder = System.getProperty("ta139.evidence-dir");
        if (folder == null || folder.isBlank()) {
            return;
        }
        var shot = scene.snapshot(null);
        var image = new BufferedImage((int) shot.getWidth(), (int) shot.getHeight(), BufferedImage.TYPE_INT_ARGB);
        var pixels = shot.getPixelReader();
        for (int y = 0; y < image.getHeight(); y++) {
            for (int x = 0; x < image.getWidth(); x++) {
                image.setRGB(x, y, pixels.getArgb(x, y));
            }
        }
        try {
            Path target = Files.createDirectories(Path.of(folder)).resolve(name + ".png");
            if (!ImageIO.write(image, "png", target.toFile())) {
                throw new IOException("No PNG writer available");
            }
        } catch (IOException exception) {
            throw new AssertionError("Could not save " + name, exception);
        }
    }

    private static <T> T runOnFx(Callable<T> action) throws Exception {
        FutureTask<T> task = new FutureTask<>(action);
        Platform.runLater(task);
        return task.get(15, TimeUnit.SECONDS);
    }

    private static void sendJson(com.sun.net.httpserver.HttpExchange exchange, String body) throws IOException {
        byte[] bytes = body.getBytes(StandardCharsets.UTF_8);
        exchange.getResponseHeaders().set("Content-Type", "application/json; charset=utf-8");
        exchange.sendResponseHeaders(200, bytes.length);
        try (OutputStream out = exchange.getResponseBody()) {
            out.write(bytes);
        }
    }

    private static void restoreProperty(String key, String value) {
        if (value == null) {
            System.clearProperty(key);
        } else {
            System.setProperty(key, value);
        }
    }
}
