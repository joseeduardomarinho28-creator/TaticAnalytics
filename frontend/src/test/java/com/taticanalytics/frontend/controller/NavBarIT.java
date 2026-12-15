package com.taticanalytics.frontend.controller;

import static com.taticanalytics.frontend.text.UiText.text;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.IOException;
import java.net.InetAddress;
import java.net.ServerSocket;
import java.net.URI;
import java.time.Duration;
import java.util.List;
import java.util.concurrent.Callable;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;

import com.taticanalytics.frontend.app.SceneManager;
import com.taticanalytics.frontend.client.AnalyticsApiClient;
import com.taticanalytics.frontend.client.AnalyticsApiConfig;
import com.taticanalytics.frontend.concurrent.ApiTasks;

import javafx.application.Platform;
import javafx.css.PseudoClass;
import javafx.scene.control.Button;
import javafx.scene.control.Label;
import javafx.scene.paint.Color;
import javafx.stage.Stage;
import org.junit.jupiter.api.Test;

/** Window test of the top navigation bar; run it alone with -Dtest=NavBarIT. */
class NavBarIT {
    private static final PseudoClass CURRENT = PseudoClass.getPseudoClass("current");

    private Stage stage;
    private boolean failNavigation;

    @Test
    void opensEachDestinationKeepingTheSelectedMatch() throws Exception {
        try {
            Platform.startup(() -> { });
        } catch (IllegalStateException alreadyStarted) {
            // JavaFX toolkit is already running in this JVM.
        }
        Platform.setImplicitExit(false);
        // Connections are never answered, so every screen stays loading and the focus cannot move later.
        try (ServerSocket silent = new ServerSocket(0, 50, InetAddress.getLoopbackAddress())) {
            AnalyticsApiClient client = new AnalyticsApiClient(new AnalyticsApiConfig(
                    URI.create("http://127.0.0.1:" + silent.getLocalPort()), Duration.ofSeconds(30),
                    Duration.ofSeconds(30)));
            SceneManager scenes = fx(() -> {
                stage = new Stage();
                SceneManager manager = new SceneManager(stage) {
                    @Override
                    public AnalyticsApiClient apiClient() {
                        return client;
                    }

                    @Override
                    public void showHome() throws IOException {
                        if (failNavigation) {
                            throw new IOException("Simulated home navigation failure");
                        }
                        super.showHome();
                    }

                    @Override
                    public void showTeamPossession() throws IOException {
                        if (failNavigation) {
                            throw new IOException("Simulated possession navigation failure");
                        }
                        super.showTeamPossession();
                    }
                };
                manager.showDashboard("match-1", "jogo.json");
                return manager;
            });
            String match = text("match.uploaded", "jogo.json");

            assertScreen("#navHome", "#playerSelector", match);
            assertFocus("#matchLabel");
            fire("#navPlayers");
            assertScreen("#navPlayers", "#playerList", match);
            assertEquals(text("players.choose"), fx(() -> ((Label) stage.getScene().lookup("#playerLabel")).getText()));
            fire("#navRanking");
            assertScreen("#navRanking", "#rankingState", match);
            // Only Cancel is enabled while the ranking loads.
            assertFocus("#navRanking");
            fire("#navPossession");
            assertScreen("#navPossession", "#possessionBar", match);
            assertScreen("#navPossession", "#possessionTable", match);
            assertFocus("#possessionRadiusField");
            fx(() -> {
                scenes.showPlayerPossession();
                return null;
            });
            assertScreen("#navPossession", "#possessionTable", match);
            assertScreen("#navPossession", "#possessionBar", match);
            assertFocus("#possessionRadiusField");
            assertEquals(text("nav.current"), fx(() -> stage.getScene().lookup("#navPossession").getAccessibleHelp()));
            Object possession = fx(() -> stage.getScene().getRoot());
            fire("#navPossession");
            assertSame(possession, fx(() -> stage.getScene().getRoot()));
            fire("#navUpload");
            fx(() -> {
                assertCurrent("#navUpload");
                assertEquals(text("nav.current"), stage.getScene().lookup("#navUpload").getAccessibleHelp());
                return null;
            });
            assertFocus("#chooseButton");
            verifyUploadNavigationErrors();
            fire("#navHome");
            assertScreen("#navHome", "#playerSelector", match);
            Object home = fx(() -> stage.getScene().getRoot());
            fire("#navHome");
            assertSame(home, fx(() -> stage.getScene().getRoot()), "The current page is not reloaded");
            fx(() -> {
                scenes.showDashboard(null);
                return null;
            });
            assertFocus("#uploadButton");
            // On the sample the button keeps the screen and leads to the player choice.
            Object sample = fx(() -> stage.getScene().getRoot());
            fire("#sampleButton");
            assertSame(sample, fx(() -> stage.getScene().getRoot()), "The sample is not reloaded");
            // The server is silent, so the players are still loading.
            assertFocus("#playersState");
        } finally {
            fx(() -> {
                if (stage != null) {
                    stage.close();
                }
                ApiTasks.shutdown();
                return null;
            });
            Platform.exit();
        }
    }

    private void verifyUploadNavigationErrors() throws Exception {
        fx(() -> {
            failNavigation = true;
            var upload = stage.getScene().getRoot();
            try {
                ((Button) upload.lookup("#navHome")).fire();
                upload.applyCss();
                var error = (Label) upload.lookup(".nav .error-text");
                assertTrue(error.isVisible());
                assertEquals(text("navigation.home.error"), error.getText());
                assertEquals(Color.web("#f4f2ed"), error.getTextFill());
                assertSame(upload, stage.getScene().getRoot());

                ((Button) upload.lookup("#navPossession")).fire();
                assertEquals("Não foi possível abrir a tela de posse de bola. Tente novamente.", error.getText());
                assertSame(upload, stage.getScene().getRoot());
                assertCurrent("#navUpload");
            } finally {
                failNavigation = false;
            }
            return null;
        });
    }

    private void assertScreen(String current, String content, String match) throws Exception {
        fx(() -> {
            stage.getScene().getRoot().applyCss();
            stage.getScene().getRoot().layout();
            assertNotNull(stage.getScene().lookup(content), content);
            assertEquals(match, ((Label) stage.getScene().lookup("#matchLabel")).getText());
            assertCurrent(current);
            return null;
        });
    }

    /** Runs after the focus requests a screen queues while it is being shown. */
    private void assertFocus(String selector) throws Exception {
        fx(() -> {
            assertSame(stage.getScene().lookup(selector), stage.getScene().getFocusOwner(), selector);
            return null;
        });
    }

    private void assertCurrent(String current) {
        stage.getScene().getRoot().applyCss();
        for (String id : List.of("#navHome", "#navPlayers", "#navRanking", "#navPossession", "#navUpload")) {
            Button button = (Button) stage.getScene().lookup(id);
            assertEquals(id.equals(current), button.getPseudoClassStates().contains(CURRENT), id);
        }
    }

    private void fire(String selector) throws Exception {
        fx(() -> {
            stage.getScene().getRoot().applyCss();
            ((Button) stage.getScene().lookup(selector)).fire();
            return null;
        });
    }

    private static <T> T fx(Callable<T> call) throws Exception {
        FutureTask<T> task = new FutureTask<>(call);
        Platform.runLater(task);
        return task.get(10, TimeUnit.SECONDS);
    }
}
