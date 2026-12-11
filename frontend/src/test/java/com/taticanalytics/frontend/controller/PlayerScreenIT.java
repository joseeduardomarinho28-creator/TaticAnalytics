package com.taticanalytics.frontend.controller;

import static com.taticanalytics.frontend.text.UiText.text;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.util.List;
import java.util.Map;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.function.BooleanSupplier;

import com.taticanalytics.frontend.app.SceneManager;
import com.taticanalytics.frontend.client.AnalyticsApiClient;
import com.taticanalytics.frontend.client.AnalyticsApiConfig;
import com.taticanalytics.frontend.component.Theme;
import com.taticanalytics.frontend.model.HeatmapGrid;
import com.taticanalytics.frontend.model.PlayerStats;
import com.taticanalytics.frontend.model.TrackedEntitySummary;

import javafx.scene.Node;
import javafx.scene.Scene;
import javafx.scene.control.Button;
import javafx.scene.control.Label;
import javafx.scene.control.ListView;
import javafx.scene.layout.Region;
import javafx.scene.layout.StackPane;
import org.junit.jupiter.api.Test;

/** Window test of the player screen; run it alone with -Dtest=PlayerScreenIT. */
class PlayerScreenIT extends TeamPossessionPanelSupport {
    private static final List<TrackedEntitySummary> PLAYERS = List.of(
            new TrackedEntitySummary(1, "player", 1, 10),
            new TrackedEntitySummary(2, "player", 2, 10),
            new TrackedEntitySummary(3, "player", null, 1),
            new TrackedEntitySummary(4, "player", 1, 10));

    @Test
    void listLoadsBesideTheChosenPlayerWithoutInventingValuesAndStopsWhenLeaving() throws Exception {
        CountDownLatch release = new CountDownLatch(1);
        CountDownLatch blocked = new CountDownLatch(1);
        CountDownLatch interrupted = new CountDownLatch(1);
        AtomicBoolean block = new AtomicBoolean();
        List<Integer> requested = new CopyOnWriteArrayList<>();
        AnalyticsApiClient overview = new StubClient() {
            @Override
            public PlayerStats getPlayerStats(int id) {
                requested.add(id);
                try {
                    if (id == 2) {
                        release.await();
                    }
                    if (id == 4 && block.get()) {
                        blocked.countDown();
                        new CountDownLatch(1).await();
                    }
                } catch (InterruptedException error) {
                    interrupted.countDown();
                    throw new IllegalStateException(error);
                }
                if (id == 4) {
                    throw new IllegalStateException("stub failure");
                }
                return stats(id);
            }
        };
        SceneManager scenes = openPlayers(overview);

        await(() -> list().getItems().equals(List.of(1, 2, 3, 4)));
        onFx(() -> {
            assertEquals(text("players.choose"), label("#playerLabel"));
            assertFalse(stage.getScene().lookup("#cards").isVisible());
            assertFalse(stage.getScene().lookup("#lower").isVisible());
            list().getSelectionModel().select(Integer.valueOf(1));
            return null;
        });

        // The chosen player is complete while the ranking still waits for player 2.
        await(() -> label("#distanceValue").equals("500,00 m")
                && label("#overviewTeam1Percentage").equals("75,0%")
                && label("#ballNote").equals(text("card.noPossession")));
        onFx(() -> {
            assertEquals(text("value.unavailable"), label("#rankValue"));
            assertEquals(text("value.unavailable"), label("#ballValue"));
            assertEquals(text("team.id", 1), label("#teamLabel"));
            return null;
        });

        release.countDown();
        await(() -> list().getItems().equals(List.of(2, 1, 4, 3)));
        onFx(() -> {
            assertEquals(Integer.valueOf(1), list().getSelectionModel().getSelectedItem());
            assertEquals(text("rank.value", 2, 2), label("#rankValue"));
            assertEquals(text("rank.partial"), label("#rankNote"));
            assertTrue(stage.getScene().lookup("#sidebarStatus").isVisible(), "The partial failure is visible");
            assertTrue(stage.getScene().lookup("#sidebarReload").isVisible());
            assertEquals(text("players.failures", 1, 3), label("#sidebarStatus"));
            assertTrue(((Label) stage.getScene().lookup("#sidebarStatus")).getTooltip().getText()
                    .startsWith(text("ranking.partial")), "The full explanation stays available");
            list().getSelectionModel().select(Integer.valueOf(3));
            assertEquals(text("value.unavailable"), label("#rankValue"));
            assertEquals(text("ranking.status.insufficient"), label("#rankNote"));
            assertEquals(text("value.unavailable"), label("#distanceValue"));
            assertEquals(text("team.unknown"), label("#teamLabel"));
            list().getSelectionModel().select(Integer.valueOf(2));
            assertEquals("00:12", label("#ballValue"));
            assertEquals(text("rank.value", 1, 2), label("#rankValue"));
            return null;
        });

        // In a small window the failure summary leaves room for the list and the reload button.
        resize(360, 640);
        await(() -> stage.getScene().getWidth() < 420 && visibleRows() >= 3);
        resize(1000, 600);
        await(() -> stage.getScene().getWidth() > 720 && visibleRows() >= 3
                && bottom("#sidebarReload") <= stage.getScene().getHeight());

        onFx(() -> {
            requested.clear();
            block.set(true);
            ((Button) stage.getScene().lookup("#sidebarReload")).fire();
            return null;
        });
        assertTrue(blocked.await(SOCKET_WAIT_MS, TimeUnit.MILLISECONDS), "The failure is requested again");
        await(() -> label("#sidebarStatus").equals(text("ranking.progress", 2, 3)));
        onFx(() -> {
            scenes.showHome();
            return null;
        });
        assertTrue(interrupted.await(SOCKET_WAIT_MS, TimeUnit.MILLISECONDS), "Leaving cancels the ranking");
        assertEquals(List.of(4), requested, "The answered players are not requested again");
    }

    @Test
    void distancesAreReusedWhenReturningButNotByAnotherMatch() throws Exception {
        List<Integer> requested = new CopyOnWriteArrayList<>();
        AnalyticsApiClient overview = new StubClient() {
            @Override
            public PlayerStats getPlayerStats(int id) {
                requested.add(id);
                return stats(id);
            }
        };
        SceneManager scenes = openPlayers(overview);
        List<Integer> ranked = List.of(2, 1, 4, 3);
        await(() -> list().getItems().equals(ranked));
        assertEquals(List.of(1, 2, 4), requested);

        requested.clear();
        onFx(() -> {
            list().getSelectionModel().select(Integer.valueOf(2));
            list().getSelectionModel().select(Integer.valueOf(1));
            scenes.showHome();
            scenes.showPlayerAnalysis(4);
            return null;
        });
        await(() -> list().getItems().equals(ranked));
        assertEquals(List.of(), requested);

        onFx(() -> {
            scenes.showDashboard("upload-1");
            scenes.showPlayers();
            return null;
        });
        await(() -> list().getItems().equals(ranked));
        assertEquals(List.of(1, 2, 4), requested);

        requested.clear();
        onFx(() -> {
            scenes.showDashboard(null);
            scenes.showPlayers();
            return null;
        });
        await(() -> list().getItems().equals(ranked));
        assertEquals(List.of(), requested);
    }

    private SceneManager openPlayers(AnalyticsApiClient overview) throws Exception {
        AnalyticsApiClient panels = new StubClient();
        // The first window and style sheet of the JVM take seconds. Opening them in their own step
        // keeps that one-time cost out of the time allowed to open the screen.
        onFx(() -> {
            Scene scene = new Scene(new StackPane(), 800, 600);
            Theme.apply(scene);
            stage.setScene(scene);
            stage.show();
            scene.getRoot().applyCss();
            return null;
        });
        return onFx(() -> {
            SceneManager manager = new SceneManager(stage) {
                @Override
                public AnalyticsApiClient apiClient() {
                    return panels;
                }

                @Override
                public AnalyticsApiClient overviewClient(String matchId) {
                    return overview;
                }
            };
            manager.showPlayers();
            return manager;
        });
    }

    private void resize(double width, double height) throws Exception {
        onFx(() -> {
            stage.setWidth(width);
            stage.setHeight(height);
            return null;
        });
    }

    /** How many whole rows the player list can show. */
    private int visibleRows() {
        Region cell = (Region) list().lookup(".list-cell");
        return cell == null || cell.getHeight() == 0 ? 0 : (int) (list().getHeight() / cell.getHeight());
    }

    private double bottom(String id) {
        Node node = stage.getScene().lookup(id);
        return node.localToScene(node.getBoundsInLocal()).getMaxY();
    }

    private static PlayerStats stats(int id) {
        return new PlayerStats(id == 2 ? 1500 : 500, 5.0, 18.0);
    }

    @SuppressWarnings("unchecked")
    private ListView<Integer> list() {
        return (ListView<Integer>) stage.getScene().lookup("#playerList");
    }

    private String label(String id) {
        return ((Label) stage.getScene().lookup(id)).getText();
    }

    private void await(BooleanSupplier condition) throws Exception {
        long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(20);
        while (!onFx(() -> {
            stage.getScene().getRoot().applyCss();
            return condition.getAsBoolean();
        })) {
            assertTrue(System.nanoTime() < deadline, "Timed out waiting for the screen");
            Thread.sleep(25);
        }
    }

    private static class StubClient extends AnalyticsApiClient {
        StubClient() {
            super(AnalyticsApiConfig.of("http://127.0.0.1:1"));
        }

        @Override
        public List<TrackedEntitySummary> listEntities() {
            return PLAYERS;
        }

        @Override
        public PlayerStats getPlayerStats(int id) {
            return stats(id);
        }

        @Override
        public HeatmapGrid getPlayerHeatmap(int id, Integer rows, Integer cols, Double width, Double height) {
            return new HeatmapGrid(rows, cols, new double[rows][cols]);
        }

        @Override
        public Map<Integer, Double> getPossessionPerPlayer(Double radius) {
            return Map.of(2, 12.0);
        }

        @Override
        public Map<Integer, Double> getPossessionPerTeam(Double radius) {
            return Map.of(1, 3.0, 2, 1.0);
        }
    }
}
