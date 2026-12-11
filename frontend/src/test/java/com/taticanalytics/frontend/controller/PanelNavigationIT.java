package com.taticanalytics.frontend.controller;

import static com.taticanalytics.frontend.text.UiText.text;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assertions.fail;

import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.util.List;
import java.util.concurrent.Callable;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;

import com.sun.net.httpserver.HttpServer;
import com.taticanalytics.frontend.app.SceneManager;
import com.taticanalytics.frontend.client.AnalyticsApiClient;
import com.taticanalytics.frontend.client.AnalyticsApiConfig;
import com.taticanalytics.frontend.component.DataStateView;
import com.taticanalytics.frontend.concurrent.ApiTasks;
import com.taticanalytics.frontend.model.PlayerPossessionRow;
import com.taticanalytics.frontend.model.TrackedEntitySummary;
import com.taticanalytics.frontend.ranking.RankingEntry;

import javafx.application.Platform;
import javafx.event.Event;
import javafx.geometry.Bounds;
import javafx.scene.Node;
import javafx.scene.Scene;
import javafx.scene.control.Button;
import javafx.scene.control.ComboBox;
import javafx.scene.control.Label;
import javafx.scene.control.ScrollPane;
import javafx.scene.control.TableCell;
import javafx.scene.control.TableView;
import javafx.scene.control.TextField;
import javafx.scene.input.KeyCode;
import javafx.scene.input.KeyEvent;
import javafx.scene.layout.Pane;
import javafx.scene.text.Text;
import javafx.stage.Stage;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

/** Run alone on a graphical desktop. Stubs the Core API on loopback; optionally runs against a live Core. */
class PanelNavigationIT {
    private static final String BACKEND_PROPERTY = "panelNavigation.test.backend.url";
    private static final String MATCH_ID = "d397f39a-cf9c-4f65-b376-96ce5d0bbfc8";
    private static final String MATCH_NAME = "ta120-partida.json";
    private static final String MATCH_LABEL = text("match.uploaded", MATCH_NAME);
    private static final String MATCH_CODE = text("match.code", MATCH_ID);
    private static final String EXPIRED = text("match.unavailable");
    private static final String PLAYER_STATE = "#playerPossessionState";
    private static final String TEAM_STATE = "#possessionState";
    private static final Duration WAIT = Duration.ofSeconds(10);

    private final AtomicBoolean expired = new AtomicBoolean();
    private final AtomicBoolean expiredStatsOnly = new AtomicBoolean();
    private final AtomicBoolean failServer = new AtomicBoolean();
    private final AtomicBoolean failPlayers = new AtomicBoolean();
    private final List<String> requests = new CopyOnWriteArrayList<>();
    private volatile CountDownLatch holdStarted;
    private volatile CountDownLatch releaseHold;
    @TempDir
    private Path tempDir;
    private Stage stage;

    @Test
    void navigatesToDashboardPanelsWithSelectedMatchRecoveryAndSmallWindowSupport() throws Exception {
        HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        var executor = Executors.newCachedThreadPool();
        server.setExecutor(executor);
        server.createContext("/", exchange -> {
            try (exchange) {
                String path = exchange.getRequestURI().getPath();
                String query = exchange.getRequestURI().getRawQuery();
                requests.add(query == null ? path : path + "?" + query);
                boolean scoped = query != null && List.of(query.split("&")).contains("matchId=" + MATCH_ID);
                if (holdStarted != null && (path.equals("/api/v1/analytics/possession/players")
                        || path.equals("/api/v1/analytics/possession/teams")
                        || path.endsWith("/stats"))) {
                    holdStarted.countDown();
                    try {
                        releaseHold.await(WAIT.toSeconds(), TimeUnit.SECONDS);
                    } catch (InterruptedException ex) {
                        Thread.currentThread().interrupt();
                    }
                }
                int status;
                String json;
                if (scoped && (expired.get() || (expiredStatsOnly.get() && path.endsWith("/stats")))) {
                    status = 404;
                    json = "{}";
                } else if ((failServer.get() && !path.equals("/api/v1/analytics/players"))
                        || (failPlayers.get() && path.equals("/api/v1/analytics/players"))) {
                    status = 503;
                    json = "{}";
                } else if (path.equals("/api/v1/analytics/possession/players")) {
                    status = 200;
                    json = scoped ? "{\"81\":42.0}" : "{\"17\":18.0}";
                } else if (path.equals("/api/v1/analytics/possession/teams")) {
                    status = 200;
                    json = scoped ? "{\"1\":25.0,\"2\":75.0}" : "{\"1\":60.0,\"2\":40.0}";
                } else if (path.equals("/api/v1/analytics/players")) {
                    status = 200;
                    json = scoped
                            ? "[{\"id\":81,\"type\":\"player\",\"team_id\":2,\"frame_count\":4}]"
                            : "[{\"id\":17,\"type\":\"player\",\"team_id\":1,\"frame_count\":4}]";
                } else if (path.equals("/api/v1/analytics/player/81/stats") && scoped) {
                    status = 200;
                    json = "{\"totalDistance\":145.5,\"maxSpeed\":6.0,\"maxSpeedKmh\":21.6}";
                } else if (path.equals("/api/v1/analytics/player/17/stats") && !scoped) {
                    status = 200;
                    json = "{\"totalDistance\":32.0,\"maxSpeed\":4.0,\"maxSpeedKmh\":14.4}";
                } else {
                    status = 404;
                    json = "{}";
                }
                byte[] body = json.getBytes(StandardCharsets.UTF_8);
                exchange.sendResponseHeaders(status, body.length);
                exchange.getResponseBody().write(body);
            } catch (IOException ignored) {
                // Client disconnected after cancelling a pending request.
            }
        });
        server.start();
        CountDownLatch started = new CountDownLatch(1);
        Platform.startup(() -> {
            Platform.setImplicitExit(false);
            started.countDown();
        });
        try {
            assertTrue(started.await(WAIT.toSeconds(), TimeUnit.SECONDS));
            URI base = URI.create("http://127.0.0.1:" + server.getAddress().getPort());
            var client = new AnalyticsApiClient(new AnalyticsApiConfig(base, WAIT, WAIT));
            SceneManager scenes = openStage(client, 800, 600);
            verifyPlayerPossessionNavigation(scenes);
            verifyTeamPossessionNavigation(scenes);
            verifyDistanceRankingNavigation(scenes);
            verifySmallWindows(client);
            String backend = System.getProperty(BACKEND_PROPERTY);
            if (backend != null) {
                verifyLiveCoreFlow(new AnalyticsApiClient(new AnalyticsApiConfig(URI.create(backend), WAIT, WAIT)));
            }
        } finally {
            server.stop(0);
            executor.shutdownNow();
            fx(() -> {
                if (stage != null) {
                    stage.close();
                }
                ApiTasks.shutdown();
                Platform.exit();
                return null;
            });
        }
    }

    private void verifyPlayerPossessionNavigation(SceneManager scenes) throws Exception {
        // 1. Sample match: navigate to Posse por jogador and return.
        fx(() -> {
            scenes.showDashboard(null);
            return null;
        });
        await("sample home", () -> playerIds().equals(List.of(17)));
        requests.clear();
        fire("#playerPossessionButton");
        await("sample player possession", () -> state(PLAYER_STATE) == DataStateView.State.CONTENT
                && state(TEAM_STATE) == DataStateView.State.CONTENT && possessionPlayerIds().equals(List.of(17)));
        fx(() -> {
            assertEquals(text("match.sample"), label("#matchLabel").getText());
            assertFalse(button("#sampleButton").isVisible());
            QueryStateEvidence.capture(stage.getScene(), "ta120-player-possession-sample");
            return null;
        });
        assertTrue(requests.stream().noneMatch(req -> req.contains("matchId=")), requests.toString());
        fire("#navHome");
        await("back to sample home", () -> playerIds().equals(List.of(17)));

        // 2. Uploaded match: matchId propagated to both routes, 503 local retry, cancellation on back, and 404.
        fx(() -> {
            scenes.showDashboard(MATCH_ID, MATCH_NAME);
            return null;
        });
        await("uploaded home", () -> playerIds().equals(List.of(81)));
        requests.clear();
        failServer.set(true);
        fire("#playerPossessionButton");
        await("player possession 503", () -> state(PLAYER_STATE) == DataStateView.State.ERROR
                && button(PLAYER_STATE + " .data-state-retry").isVisible());
        await("team possession 503 from the player entry", () -> state(TEAM_STATE) == DataStateView.State.ERROR);
        assertTrue(requests.stream().allMatch(req -> req.contains("matchId=" + MATCH_ID)), requests.toString());

        failServer.set(false);
        fire(PLAYER_STATE + " .data-state-retry");
        await("uploaded player possession", () -> state(PLAYER_STATE) == DataStateView.State.CONTENT
                && possessionPlayerIds().equals(List.of(81)));
        fx(() -> {
            assertEquals(MATCH_LABEL, label("#matchLabel").getText());
            assertNotNull(label("#matchLabel").getTooltip());
            assertEquals(MATCH_CODE, label("#matchLabel").getTooltip().getText());
            assertTrue(button("#sampleButton").isVisible());
            QueryStateEvidence.capture(stage.getScene(), "ta120-player-possession-uploaded");
            return null;
        });
        assertTrue(requests.stream().allMatch(req -> req.contains("matchId=" + MATCH_ID)), requests.toString());
        verifySharedRadius();

        // Cancel pending request when going back to Home.
        holdStarted = new CountDownLatch(1);
        releaseHold = new CountDownLatch(1);
        try {
            fire("#possessionRefresh");
            assertTrue(holdStarted.await(WAIT.toSeconds(), TimeUnit.SECONDS));
            fire("#navHome");
            await("home after cancelling player possession", () -> playerIds().equals(List.of(81)));
            assertEquals(MATCH_LABEL, fx(() -> label("#matchLabel").getText()));
        } finally {
            releaseHold.countDown();
            holdStarted = null;
            releaseHold = null;
        }

        // Unavailable uploaded match (404) shows standard message, hides retry, and allows return to sample.
        expired.set(true);
        fire("#playerPossessionButton");
        await("player possession 404", () -> state(PLAYER_STATE) == DataStateView.State.ERROR
                && label(PLAYER_STATE + " .data-state-message").getText().equals(EXPIRED));
        fx(() -> {
            assertFalse(button(PLAYER_STATE + " .data-state-retry").isVisible());
            assertTrue(button("#possessionRefresh").isDisabled());
            assertTrue(button("#possessionApply").isDisabled());
            assertTrue(button("#sampleButton").isVisible());
            QueryStateEvidence.capture(stage.getScene(), "ta120-player-possession-404");
            button("#sampleButton").fire();
            return null;
        });
        expired.set(false);
        await("sample home after player possession 404", () -> text("match.sample").equals(label("#matchLabel").getText())
                && playerIds().equals(List.of(17)));
    }

    private void verifySharedRadius() throws Exception {
        requests.clear();
        setRadius("50");
        assertTrue(fx(() -> label("#possessionRadiusError").isVisible()));
        assertTrue(requests.isEmpty());
        setRadius("3,5");
        await("both panels after applying a custom radius", () -> state(PLAYER_STATE) == DataStateView.State.CONTENT
                && state(TEAM_STATE) == DataStateView.State.CONTENT);
        for (String route : List.of("teams", "players")) {
            assertTrue(requests.stream().anyMatch(request -> request.contains("/possession/" + route + "?")
                    && request.contains("radius=3.5") && request.contains("matchId=" + MATCH_ID)), requests.toString());
        }
        requests.clear();
        setRadius("");
        await("both panels after restoring the default radius", () -> state(PLAYER_STATE) == DataStateView.State.CONTENT
                && state(TEAM_STATE) == DataStateView.State.CONTENT);
        assertEquals(2, requests.stream().filter(request -> request.contains("/possession/")).count());
        assertTrue(requests.stream().noneMatch(request -> request.contains("radius=")), requests.toString());
    }

    private void setRadius(String radius) throws Exception {
        fx(() -> {
            ((TextField) stage.getScene().lookup("#possessionRadiusField")).setText(radius);
            button("#possessionApply").fire();
            return null;
        });
    }

    private void verifyTeamPossessionNavigation(SceneManager scenes) throws Exception {
        // 1. Sample match: navigate to Posse por time and return.
        fx(() -> {
            scenes.showDashboard(null);
            return null;
        });
        await("sample home for team possession", () -> playerIds().equals(List.of(17)));
        requests.clear();
        fire("#teamPossessionButton");
        await("sample team possession", () -> state(TEAM_STATE) == DataStateView.State.CONTENT
                && state(PLAYER_STATE) == DataStateView.State.CONTENT
                && "60,0%".equals(label("#team1PercentageLabel").getText()));
        fx(() -> {
            assertEquals(text("match.sample"), label("#matchLabel").getText());
            assertFalse(button("#sampleButton").isVisible());
            QueryStateEvidence.capture(stage.getScene(), "ta120-team-possession-sample");
            return null;
        });
        assertTrue(requests.stream().noneMatch(req -> req.contains("matchId=")), requests.toString());
        fire("#navHome");
        await("back to sample home from team possession", () -> playerIds().equals(List.of(17)));

        // 2. Uploaded match: matchId propagated, 503 local retry, cancellation on back, and 404 recovery.
        fx(() -> {
            scenes.showDashboard(MATCH_ID, MATCH_NAME);
            return null;
        });
        await("uploaded home for team possession", () -> playerIds().equals(List.of(81)));
        requests.clear();
        failServer.set(true);
        fire("#teamPossessionButton");
        await("team possession 503", () -> state("#possessionState") == DataStateView.State.ERROR
                && button("#possessionState .data-state-retry").isVisible());
        assertTrue(requests.stream().allMatch(req -> req.contains("matchId=" + MATCH_ID)), requests.toString());

        failServer.set(false);
        fire("#possessionState .data-state-retry");
        await("uploaded team possession", () -> state("#possessionState") == DataStateView.State.CONTENT
                && "25,0%".equals(label("#team1PercentageLabel").getText()));
        fx(() -> {
            assertEquals(MATCH_LABEL, label("#matchLabel").getText());
            assertNotNull(label("#matchLabel").getTooltip());
            assertEquals(MATCH_CODE, label("#matchLabel").getTooltip().getText());
            assertTrue(button("#sampleButton").isVisible());
            QueryStateEvidence.capture(stage.getScene(), "ta120-team-possession-uploaded");
            return null;
        });
        assertTrue(requests.stream().allMatch(req -> req.contains("matchId=" + MATCH_ID)), requests.toString());

        holdStarted = new CountDownLatch(1);
        releaseHold = new CountDownLatch(1);
        try {
            fire("#refreshButton");
            assertTrue(holdStarted.await(WAIT.toSeconds(), TimeUnit.SECONDS));
            fire("#navHome");
            await("home after cancelling team possession", () -> playerIds().equals(List.of(81)));
            assertEquals(MATCH_LABEL, fx(() -> label("#matchLabel").getText()));
        } finally {
            releaseHold.countDown();
            holdStarted = null;
            releaseHold = null;
        }

        expired.set(true);
        fire("#teamPossessionButton");
        await("team possession 404", () -> state("#possessionState") == DataStateView.State.ERROR
                && label("#possessionState .data-state-message").getText().equals(EXPIRED));
        fx(() -> {
            assertFalse(button("#possessionState .data-state-retry").isVisible());
            assertTrue(button("#refreshButton").isDisabled());
            assertTrue(button("#sampleButton").isVisible());
            QueryStateEvidence.capture(stage.getScene(), "ta120-team-possession-404");
            button("#sampleButton").fire();
            return null;
        });
        expired.set(false);
        await("sample home after team possession 404", () -> text("match.sample").equals(label("#matchLabel").getText())
                && playerIds().equals(List.of(17)));
    }

    private void verifyDistanceRankingNavigation(SceneManager scenes) throws Exception {
        // 1. Sample match: navigate to Ranking de distância and return without sending matchId.
        fx(() -> {
            scenes.showDashboard(null);
            return null;
        });
        await("sample home for ranking", () -> playerIds().equals(List.of(17)));
        requests.clear();
        fire("#distanceRankingButton");
        await("sample distance ranking", () -> state("#rankingState") == DataStateView.State.CONTENT
                && rankingPlayerIds().equals(List.of(17)));
        fx(() -> {
            assertEquals(text("match.sample"), label("#matchLabel").getText());
            assertFalse(button("#sampleButton").isVisible());
            QueryStateEvidence.capture(stage.getScene(), "ta120-ranking-sample");
            return null;
        });
        assertTrue(requests.stream().noneMatch(req -> req.contains("matchId=")), requests.toString());
        fire("#navHome");
        await("back to sample home from ranking", () -> playerIds().equals(List.of(17)));

        // 2. Uploaded match: both /players and /player/{id}/stats use matchId, local 503 retry, cancel on back, 404.
        fx(() -> {
            scenes.showDashboard(MATCH_ID, MATCH_NAME);
            return null;
        });
        await("uploaded home for ranking", () -> playerIds().equals(List.of(81)));
        requests.clear();
        failPlayers.set(true);
        fire("#distanceRankingButton");
        await("ranking list 503", () -> state("#rankingState") == DataStateView.State.ERROR
                && button("#rankingState .data-state-retry").isVisible());
        assertTrue(requests.stream().allMatch(req -> req.contains("matchId=" + MATCH_ID)), requests.toString());

        failPlayers.set(false);
        fire("#rankingState .data-state-retry");
        await("uploaded distance ranking", () -> state("#rankingState") == DataStateView.State.CONTENT
                && rankingPlayerIds().equals(List.of(81)));
        fx(() -> {
            assertEquals(MATCH_LABEL, label("#matchLabel").getText());
            assertNotNull(label("#matchLabel").getTooltip());
            assertEquals(MATCH_LABEL + "\n" + MATCH_CODE, label("#matchLabel").getTooltip().getText());
            assertTrue(button("#sampleButton").isVisible());
            QueryStateEvidence.capture(stage.getScene(), "ta120-ranking-uploaded");
            return null;
        });
        assertTrue(requests.stream().allMatch(req -> req.contains("matchId=" + MATCH_ID)), requests.toString());

        holdStarted = new CountDownLatch(1);
        releaseHold = new CountDownLatch(1);
        try {
            fire("#loadButton");
            assertTrue(holdStarted.await(WAIT.toSeconds(), TimeUnit.SECONDS));
            fire("#navHome");
            await("home after cancelling ranking", () -> playerIds().equals(List.of(81)));
            assertEquals(MATCH_LABEL, fx(() -> label("#matchLabel").getText()));
        } finally {
            releaseHold.countDown();
            holdStarted = null;
            releaseHold = null;
        }

        // Mid-load 404 on stats also shows the standard unavailable match message without retry.
        expiredStatsOnly.set(true);
        fire("#distanceRankingButton");
        await("ranking stats 404", () -> state("#rankingState") == DataStateView.State.ERROR
                && label("#rankingState .data-state-message").getText().equals(EXPIRED));
        fx(() -> {
            assertFalse(button("#rankingState .data-state-retry").isVisible());
            assertTrue(button("#loadButton").isDisabled());
            return null;
        });
        expiredStatsOnly.set(false);
        fire("#navHome");
        await("home before ranking list 404", () -> playerIds().equals(List.of(81)));

        // List 404 shows standard unavailable match message and returns cleanly to sample.
        expired.set(true);
        fire("#distanceRankingButton");
        await("ranking list 404", () -> state("#rankingState") == DataStateView.State.ERROR
                && label("#rankingState .data-state-message").getText().equals(EXPIRED));
        fx(() -> {
            assertFalse(button("#rankingState .data-state-retry").isVisible());
            assertTrue(button("#loadButton").isDisabled());
            assertTrue(button("#sampleButton").isVisible());
            QueryStateEvidence.capture(stage.getScene(), "ta120-ranking-404");
            button("#sampleButton").fire();
            return null;
        });
        expired.set(false);
        await("sample home after ranking 404", () -> text("match.sample").equals(label("#matchLabel").getText())
                && playerIds().equals(List.of(17)));
    }

    private void verifyLiveCoreFlow(AnalyticsApiClient client) throws Exception {
        Path file = Files.writeString(tempDir.resolve("ta120-live-match.json"), """
                {
                  "match_info": {"video_name":"ta120.mp4","frame_rate":2,"resolution":{"width":640,"height":360}},
                  "frames": [
                    {"frame_id":1,"timestamp":0.5,"entities":[
                      {"id":81,"type":"player","team_id":2,"x":10,"y":10},
                      {"id":82,"type":"player","team_id":1,"x":40,"y":20},
                      {"id":0,"type":"ball","team_id":null,"x":10.5,"y":10}]},
                    {"frame_id":2,"timestamp":1.0,"entities":[
                      {"id":81,"type":"player","team_id":2,"x":12.0,"y":10},
                      {"id":82,"type":"player","team_id":1,"x":41.0,"y":20},
                      {"id":0,"type":"ball","team_id":null,"x":12.2,"y":10}]}
                  ]
                }
                """);
        SceneManager scenes = openStage(client, 800, 600);
        fx(() -> {
            scenes.showDashboard(null);
            return null;
        });
        await("live sample home", () -> !playerIds().isEmpty());
        List<Integer> samplePlayers = fx(this::playerIds);
        assertNotEquals(List.of(81, 82), samplePlayers);

        // Sample match on all three panels.
        fire("#playerPossessionButton");
        await("live sample player possession", () -> state(PLAYER_STATE) == DataStateView.State.CONTENT
                && !possessionPlayerIds().isEmpty());
        assertFalse(fx(() -> possessionPlayerIds().contains(81)));
        fire("#navHome");
        await("live sample home after player possession", () -> samplePlayers.equals(playerIds()));

        fire("#teamPossessionButton");
        await("live sample team possession", () -> state("#possessionState") == DataStateView.State.CONTENT);
        fire("#navHome");
        await("live sample home after team possession", () -> samplePlayers.equals(playerIds()));

        fire("#distanceRankingButton");
        await("live sample ranking", () -> state("#rankingState") == DataStateView.State.CONTENT
                && !rankingPlayerIds().isEmpty());
        assertFalse(fx(() -> rankingPlayerIds().contains(81)));
        fire("#navHome");
        await("live sample home after ranking", () -> samplePlayers.equals(playerIds()));

        // Upload synthetic match and verify all three panels show uploaded match data.
        String uploadedId = client.uploadMatch(file, (bytes, total) -> { });
        String uploadedLabel = text("match.uploaded", "ta120-live-match.json");
        fx(() -> {
            scenes.showDashboard(uploadedId, "ta120-live-match.json");
            return null;
        });
        await("live uploaded home", () -> playerIds().equals(List.of(81, 82)));
        fx(() -> {
            QueryStateEvidence.capture(stage.getScene(), "ta120-live-home-uploaded");
            return null;
        });

        fire("#playerPossessionButton");
        await("live uploaded player possession", () -> state(PLAYER_STATE) == DataStateView.State.CONTENT
                && possessionPlayerIds().equals(List.of(81)));
        fx(() -> {
            assertEquals(uploadedLabel, label("#matchLabel").getText());
            QueryStateEvidence.capture(stage.getScene(), "ta120-live-player-possession");
            return null;
        });
        fire("#navHome");
        await("live uploaded home after player possession", () -> playerIds().equals(List.of(81, 82)));

        fire("#teamPossessionButton");
        await("live uploaded team possession", () -> state("#possessionState") == DataStateView.State.CONTENT
                && "100,0%".equals(label("#team2PercentageLabel").getText()));
        fx(() -> {
            assertEquals(uploadedLabel, label("#matchLabel").getText());
            QueryStateEvidence.capture(stage.getScene(), "ta120-live-team-possession");
            return null;
        });
        fire("#navHome");
        await("live uploaded home after team possession", () -> playerIds().equals(List.of(81, 82)));

        fire("#distanceRankingButton");
        await("live uploaded ranking", () -> state("#rankingState") == DataStateView.State.CONTENT
                && rankingPlayerIds().equals(List.of(81, 82)));
        fx(() -> {
            assertEquals(uploadedLabel, label("#matchLabel").getText());
            QueryStateEvidence.capture(stage.getScene(), "ta120-live-ranking");
            return null;
        });
        fire("#navHome");
        await("live uploaded home after ranking", () -> playerIds().equals(List.of(81, 82)));

        // Evict the uploaded match (Core keeps 4 uploaded matches) and check 404 across all three panels.
        for (int i = 0; i < 4; i++) {
            client.uploadMatch(file, (bytes, total) -> { });
        }
        fire("#playerPossessionButton");
        await("live evicted player possession 404", () -> state(PLAYER_STATE) == DataStateView.State.ERROR
                && EXPIRED.equals(label(PLAYER_STATE + " .data-state-message").getText()));
        assertFalse(fx(() -> button(PLAYER_STATE + " .data-state-retry").isVisible()));
        fire("#navHome");
        await("live evicted home", () -> state("#playersState") == DataStateView.State.ERROR);

        fire("#teamPossessionButton");
        await("live evicted team possession 404", () -> state("#possessionState") == DataStateView.State.ERROR
                && EXPIRED.equals(label("#possessionState .data-state-message").getText()));
        assertFalse(fx(() -> button("#possessionState .data-state-retry").isVisible()));
        fire("#navHome");
        await("live evicted home before ranking", () -> state("#playersState") == DataStateView.State.ERROR);

        fire("#distanceRankingButton");
        await("live evicted ranking 404", () -> state("#rankingState") == DataStateView.State.ERROR
                && EXPIRED.equals(label("#rankingState .data-state-message").getText()));
        assertFalse(fx(() -> button("#rankingState .data-state-retry").isVisible()));
        fire("#sampleButton");
        await("live sample restored after 404", () -> text("match.sample").equals(label("#matchLabel").getText())
                && samplePlayers.equals(playerIds()));
        System.out.println("TA-120 Core ao vivo (" + uploadedId
                + "): posse por jogador, posse por time e ranking validados com amostra, upload e 404");
    }

    private void verifySmallWindows(AnalyticsApiClient client) throws Exception {
        for (int[] size : List.of(new int[] {360, 300}, new int[] {320, 240})) {
            expired.set(true);
            SceneManager scenes = openStage(client, size[0], size[1]);
            fx(() -> {
                scenes.showDashboard(MATCH_ID);
                return null;
            });
            await("home 404 at " + size[0] + "x" + size[1], () -> state("#playersState") == DataStateView.State.ERROR);
            fire("#playerPossessionButton");
            await("player possession 404 at " + size[0] + "x" + size[1],
                    () -> state(PLAYER_STATE) == DataStateView.State.ERROR
                            && label(PLAYER_STATE + " .data-state-message").getText().equals(EXPIRED));
            fx(() -> {
                ScrollPane scroll = (ScrollPane) stage.getScene().getRoot();
                assertScrollableReachable(scroll, "#matchLabel");
                assertScrollableReachable(scroll, "#navHome", 0);
                assertScrollableReachable(scroll, "#sampleButton");
                assertScrollableReachable(scroll, "#possessionRadiusField");
                assertScrollableReachable(scroll, PLAYER_STATE + " .data-state-message");
                QueryStateEvidence.capture(stage.getScene(),
                        "ta120-player-possession-404-" + size[0] + "x" + size[1]);
                button("#navHome").fire();
                return null;
            });
            await("home 404 before team possession at " + size[0] + "x" + size[1],
                    () -> state("#playersState") == DataStateView.State.ERROR);
            fire("#teamPossessionButton");
            await("team possession 404 at " + size[0] + "x" + size[1],
                    () -> state("#possessionState") == DataStateView.State.ERROR
                            && label("#possessionState .data-state-message").getText().equals(EXPIRED));
            fx(() -> {
                ScrollPane scroll = (ScrollPane) stage.getScene().getRoot();
                assertScrollableReachable(scroll, "#matchLabel");
                assertScrollableReachable(scroll, "#navHome", 0);
                assertScrollableReachable(scroll, "#sampleButton");
                assertScrollableReachable(scroll, TEAM_STATE + " .data-state-message");
                QueryStateEvidence.capture(stage.getScene(),
                        "ta120-team-possession-404-" + size[0] + "x" + size[1]);
                button("#navHome").fire();
                return null;
            });
            await("home 404 before ranking at " + size[0] + "x" + size[1],
                    () -> state("#playersState") == DataStateView.State.ERROR);
            fire("#distanceRankingButton");
            await("ranking 404 at " + size[0] + "x" + size[1],
                    () -> state("#rankingState") == DataStateView.State.ERROR
                            && label("#rankingState .data-state-message").getText().equals(EXPIRED));
            fx(() -> {
                stage.getScene().getRoot().applyCss();
                stage.getScene().getRoot().layout();
                assertInScene("#navHome");
                ScrollPane screen = (ScrollPane) stage.getScene().getRoot();
                assertScrollableReachable(screen, "#matchLabel");
                assertScrollableReachable(screen, "#sampleButton");
                assertScrollableReachable(screen, "#rankingState .data-state-message");
                ScrollPane scroll = (ScrollPane) stage.getScene().lookup("#root");
                assertScrollableReachable(scroll, "#rankingState .data-state-message", 0.5);
                QueryStateEvidence.capture(stage.getScene(),
                        "ta120-ranking-404-" + size[0] + "x" + size[1]);
                return null;
            });
            expired.set(false);
            if (size[0] == 320 && size[1] == 240) {
                verifyLongRankingFilename(scenes);
                verifyRankingColumnsByKeyboard();
            }
        }
    }

    private void verifyLongRankingFilename(SceneManager scenes) throws Exception {
        double shortNameHeight = openRankingAndMeasurePanel(scenes, MATCH_NAME);
        String longFilename = "camp-futebol-".repeat(20) + ".json";
        assertEquals(shortNameHeight, openRankingAndMeasurePanel(scenes, longFilename), 0.5,
                "The 320x240 ranking panel should keep its height with a long match name");
        fx(() -> {
            Label match = label("#matchLabel");
            String fullLabel = text("match.uploaded", longFilename);
            assertTrue(((Text) match.lookup(".text")).getText().endsWith(match.getEllipsisString()));
            assertEquals(fullLabel, match.getAccessibleText());
            assertEquals(fullLabel + "\n" + MATCH_CODE, match.getTooltip().getText());
            return null;
        });
    }

    private void verifyRankingColumnsByKeyboard() throws Exception {
        fx(() -> {
            Scene scene = stage.getScene();
            var table = (TableView<?>) scene.lookup("#table");
            assertFalse(table.getItems().isEmpty());
            button("#loadButton").requestFocus();
            for (int tab = 0; scene.getFocusOwner() != table && tab < 8; tab++) {
                pressKey(scene.getFocusOwner(), KeyCode.TAB);
            }
            assertEquals(table, scene.getFocusOwner());

            for (int column = 0; column < table.getColumns().size(); column++) {
                pressKey(table, KeyCode.LEFT);
            }
            assertEquals(0, table.getFocusModel().getFocusedCell().getColumn());
            for (int column = 1; column <= 3; column++) {
                pressKey(table, KeyCode.RIGHT);
            }
            assertFocusedRankingCell(table, "#distanceColumn", "145,50 m");
            pressKey(table, KeyCode.RIGHT);
            assertFocusedRankingCell(table, "#framesColumn", "4");
            pressKey(table, KeyCode.RIGHT);
            assertFocusedRankingCell(table, "#statusColumn", text("ranking.status.measured"));
            pressKey(table, KeyCode.LEFT);
            assertFocusedRankingCell(table, "#framesColumn", "4");
            return null;
        });
    }

    private void assertFocusedRankingCell(TableView<?> table, String columnId, String value) {
        table.getScene().getRoot().layout();
        var position = table.getFocusModel().getFocusedCell();
        assertEquals(columnId.substring(1), position.getTableColumn().getId());
        var cell = table.lookupAll(columnId).stream()
                .filter(node -> node instanceof TableCell<?, ?> candidate
                        && candidate.getIndex() == position.getRow() && !candidate.isEmpty())
                .map(node -> (TableCell<?, ?>) node)
                .findFirst().orElseThrow();
        assertTrue(cell.isFocused());
        assertEquals(value, cell.getAccessibleText() == null ? cell.getText() : cell.getAccessibleText());
        Node viewport = table.lookup(".clipped-container");
        Bounds limits = viewport.localToScene(viewport.getClip().getBoundsInParent());
        Bounds bounds = cell.localToScene(cell.getLayoutBounds());
        assertTrue(bounds.getMinX() >= limits.getMinX() - 1 && bounds.getMaxX() <= limits.getMaxX() + 1
                        && bounds.getMinY() >= limits.getMinY() - 1 && bounds.getMaxY() <= limits.getMaxY() + 1
                        && bounds.getMinY() >= 0 && bounds.getMaxY() <= table.getScene().getHeight(),
                () -> columnId + ": " + bounds + " outside " + limits);
    }

    private static void pressKey(Node target, KeyCode code) {
        Event.fireEvent(target, new KeyEvent(KeyEvent.KEY_PRESSED, "", "", code, false, false, false, false));
        Event.fireEvent(target, new KeyEvent(KeyEvent.KEY_RELEASED, "", "", code, false, false, false, false));
    }

    private double openRankingAndMeasurePanel(SceneManager scenes, String filename) throws Exception {
        fx(() -> {
            scenes.showDashboard(MATCH_ID, filename);
            scenes.showDistanceRanking();
            return null;
        });
        await("ranking results in a 320x240 scene", () -> state("#rankingState") == DataStateView.State.CONTENT);
        return fx(() -> {
            stage.getScene().getRoot().applyCss();
            stage.getScene().getRoot().layout();
            assertEquals(320, stage.getScene().getWidth(), 1);
            assertEquals(240, stage.getScene().getHeight(), 1);
            return ((ScrollPane) stage.getScene().lookup("#root")).getHeight();
        });
    }

    private SceneManager openStage(AnalyticsApiClient client, int width, int height) throws Exception {
        return fx(() -> {
            if (stage != null) {
                stage.close();
            }
            stage = new Stage();
            stage.setScene(new Scene(new Pane(), width, height));
            return new SceneManager(stage) {
                @Override
                public AnalyticsApiClient apiClient() {
                    return client;
                }
            };
        });
    }

    private void assertScrollableReachable(ScrollPane scroll, String selector, double vvalue) {
        scroll.setVvalue(vvalue);
        scroll.applyCss();
        scroll.layout();
        Node node = stage.getScene().lookup(selector);
        Node viewport = scroll.lookup(".viewport");
        Bounds limits = viewport.localToScene(viewport.getLayoutBounds());
        Bounds bounds = node.localToScene(node.getLayoutBounds());
        if (node instanceof Label label) {
            assertTrue(label.getHeight() >= label.prefHeight(label.getWidth()) - 1, label.getText());
        }
        assertTrue(bounds.getMinX() >= limits.getMinX() - 1 && bounds.getMaxX() <= limits.getMaxX() + 1
                        && bounds.getMinY() >= limits.getMinY() - 1 && bounds.getMaxY() <= limits.getMaxY() + 1,
                () -> selector + ": " + bounds + " outside " + limits);
    }

    private void assertScrollableReachable(ScrollPane scroll, String selector) {
        scroll.applyCss();
        scroll.layout();
        Node node = stage.getScene().lookup(selector);
        Node content = scroll.getContent();
        Bounds bounds = content.sceneToLocal(node.localToScene(node.getLayoutBounds()));
        double viewportHeight = scroll.getViewportBounds().getHeight();
        double hidden = content.getLayoutBounds().getHeight() - viewportHeight;
        double offset = bounds.getMinY() - (viewportHeight - bounds.getHeight()) / 2;
        assertScrollableReachable(scroll, selector, hidden > 0 ? Math.max(0, Math.min(1, offset / hidden)) : 0);
    }

    private void assertInScene(String selector) {
        Node node = stage.getScene().lookup(selector);
        Bounds bounds = node.localToScene(node.getLayoutBounds());
        if (node instanceof Label label) {
            assertTrue(label.getHeight() >= label.prefHeight(label.getWidth()) - 1, label.getText());
        }
        assertTrue(bounds.getMinX() >= -1 && bounds.getMaxX() <= stage.getScene().getWidth() + 1
                        && bounds.getMinY() >= -1 && bounds.getMaxY() <= stage.getScene().getHeight() + 1,
                () -> selector + ": " + bounds + " outside scene "
                        + stage.getScene().getWidth() + "x" + stage.getScene().getHeight());
    }

    private DataStateView.State state(String selector) {
        var view = (DataStateView) stage.getScene().lookup(selector);
        return view == null ? null : view.getState();
    }

    @SuppressWarnings("unchecked")
    private List<Integer> playerIds() {
        var selector = (ComboBox<TrackedEntitySummary>) stage.getScene().lookup("#playerSelector");
        return selector == null ? List.of() : selector.getItems().stream().map(TrackedEntitySummary::id).toList();
    }

    @SuppressWarnings("unchecked")
    private List<Integer> possessionPlayerIds() {
        var table = (TableView<PlayerPossessionRow>) stage.getScene().lookup("#possessionTable");
        return table == null ? List.of() : table.getItems().stream().map(PlayerPossessionRow::playerId).toList();
    }

    @SuppressWarnings("unchecked")
    private List<Integer> rankingPlayerIds() {
        var table = (TableView<RankingEntry>) stage.getScene().lookup("#table");
        return table == null ? List.of() : table.getItems().stream().map(RankingEntry::playerId).toList();
    }

    private Button button(String selector) {
        return (Button) stage.getScene().lookup(selector);
    }

    private Label label(String selector) {
        return (Label) stage.getScene().lookup(selector);
    }

    private void fire(String selector) throws Exception {
        fx(() -> {
            button(selector).fire();
            return null;
        });
    }

    private static void await(String description, Callable<Boolean> condition) throws Exception {
        long deadline = System.nanoTime() + WAIT.toNanos();
        while (System.nanoTime() < deadline) {
            if (fx(condition)) {
                return;
            }
            Thread.sleep(25);
        }
        fail("Timed out waiting for " + description);
    }

    private static <T> T fx(Callable<T> action) throws Exception {
        var task = new FutureTask<>(action);
        Platform.runLater(task);
        return task.get(WAIT.toSeconds(), TimeUnit.SECONDS);
    }
}
