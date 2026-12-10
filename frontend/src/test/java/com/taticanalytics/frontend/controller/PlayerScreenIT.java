package com.taticanalytics.frontend.controller;

import static com.taticanalytics.frontend.text.UiText.text;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.util.List;
import java.util.Map;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.function.BooleanSupplier;

import com.taticanalytics.frontend.app.SceneManager;
import com.taticanalytics.frontend.client.AnalyticsApiClient;
import com.taticanalytics.frontend.client.AnalyticsApiConfig;
import com.taticanalytics.frontend.model.HeatmapGrid;
import com.taticanalytics.frontend.model.PlayerStats;
import com.taticanalytics.frontend.model.TrackedEntitySummary;

import javafx.scene.control.Button;
import javafx.scene.control.Label;
import javafx.scene.control.ListView;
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
        CountDownLatch interrupted = new CountDownLatch(1);
        // The ranking is the only caller of player 2's statistics until that player is chosen.
        CountDownLatch[] gate = {release};
        AnalyticsApiClient overview = new StubClient() {
            @Override
            public PlayerStats getPlayerStats(int id) {
                if (id == 4) {
                    throw new IllegalStateException("stub failure");
                }
                if (id == 2) {
                    try {
                        gate[0].await();
                    } catch (InterruptedException error) {
                        interrupted.countDown();
                        throw new IllegalStateException(error);
                    }
                }
                return stats(id);
            }
        };
        AnalyticsApiClient panels = new StubClient();
        SceneManager scenes = onFx(() -> {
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

        await(() -> list().getItems().equals(List.of(1, 2, 3, 4)));
        onFx(() -> {
            assertEquals(text("players.choose"), label("#playerLabel"));
            assertFalse(stage.getScene().lookup("#cards").isVisible());
            assertFalse(stage.getScene().lookup("#lower").isVisible());
            list().getSelectionModel().select(Integer.valueOf(1));
            return null;
        });

        // The chosen player is complete while the ranking still waits for player 2.
        await(() -> label("#distanceValue").equals("500,0 m")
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

        onFx(() -> {
            gate[0] = new CountDownLatch(1);
            ((Button) stage.getScene().lookup("#sidebarReload")).fire();
            return null;
        });
        await(() -> label("#sidebarStatus").equals(text("ranking.progress", 1, 3)));
        onFx(() -> {
            scenes.showHome();
            return null;
        });
        assertTrue(interrupted.await(SOCKET_WAIT_MS, TimeUnit.MILLISECONDS), "Leaving cancels the ranking");
    }

    private static PlayerStats stats(int id) {
        return new PlayerStats(id == 2 ? 1500 : 500, 5, 18);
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
