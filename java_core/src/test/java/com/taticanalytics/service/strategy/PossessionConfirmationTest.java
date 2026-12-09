package com.taticanalytics.service.strategy;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.IOException;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;

import com.taticanalytics.io.JsonFrameParser;
import com.taticanalytics.model.Ball;
import com.taticanalytics.model.FrameData;
import com.taticanalytics.model.GameStatus;
import com.taticanalytics.model.Player;
import com.taticanalytics.service.AnalyticsService;
import com.taticanalytics.service.event.PossessionChangeEvent;
import com.taticanalytics.service.event.PossessionTimelineObserver;
import com.taticanalytics.util.MatchConstants;

/**
 * Verifies TA-127 minimum-hold confirmation rules across player possession, team possession,
 * and possession timeline events.
 */
class PossessionConfirmationTest {

    private static final double RADIUS = MatchConstants.BALL_CONTROL_RADIUS;
    private static final double DELTA = 1e-6;

    // Player 1 (team 1) at (10, 10), Player 2 (team 1) at (20, 10), Player 5 (team 2) at (30, 10).
    // Loose ball sits at (50, 50), far from every player.
    private static FrameData frameWithBallAt(int frameId, double timestamp, Double ballX, Double ballY,
                                             GameStatus status) {
        FrameData frame = new FrameData(frameId, timestamp);
        frame.addEntity(new Player(1, 10.0, 10.0, 1));
        frame.addEntity(new Player(2, 20.0, 10.0, 1));
        frame.addEntity(new Player(5, 30.0, 10.0, 2));
        if (ballX != null && ballY != null) {
            frame.addEntity(new Ball(0, ballX, ballY));
        }
        frame.setGameStatus(status);
        return frame;
    }

    private static FrameData ballAtPlayer(int frameId, double timestamp, int playerId) {
        double x = switch (playerId) {
            case 1 -> 10.0;
            case 2 -> 20.0;
            case 5 -> 30.0;
            default -> throw new IllegalArgumentException("Unsupported fixture player: " + playerId);
        };
        return frameWithBallAt(frameId, timestamp, x, 10.0, GameStatus.IN_PLAY);
    }

    private static FrameData looseBall(int frameId, double timestamp) {
        return frameWithBallAt(frameId, timestamp, 50.0, 50.0, GameStatus.IN_PLAY);
    }

    private static FrameData missingBall(int frameId, double timestamp) {
        return frameWithBallAt(frameId, timestamp, null, null, GameStatus.IN_PLAY);
    }

    private static FrameData stoppedFrame(int frameId, double timestamp, int playerId, GameStatus status) {
        double x = playerId == 1 ? 10.0 : (playerId == 2 ? 20.0 : 30.0);
        return frameWithBallAt(frameId, timestamp, x, 10.0, status);
    }

    @Test
    void ignoresDeflectionShorterThanConfirmationTimeWithoutInventingPossession() {
        // 0.1 s step: P1 holds 0.0..1.0 (confirmed at 0.5), P5 deflects at 1.1..1.2 (0.1 s < 0.5 s),
        // then P1 regains control from 1.3..2.0.
        List<FrameData> frames = new ArrayList<>();
        for (int i = 0; i <= 10; i++) {
            frames.add(ballAtPlayer(i + 1, i * 0.1, 1));
        }
        frames.add(ballAtPlayer(12, 1.1, 5));
        frames.add(ballAtPlayer(13, 1.2, 5));
        for (int i = 13; i <= 20; i++) {
            frames.add(ballAtPlayer(i + 1, i * 0.1, 1));
        }

        AnalyticsService service = new AnalyticsService();
        PossessionTimelineObserver timeline = new PossessionTimelineObserver();

        Map<Integer, Double> perPlayer = service.calculatePossessionTimePerPlayer(frames, RADIUS, 0.5, timeline);
        Map<Integer, Double> perTeam = service.calculatePossessionTimePerTeam(frames, RADIUS, 0.5);

        // P1 gets [0.0..1.1] (1.1 s) + [1.3..2.0] (0.7 s) = 1.8 s.
        // The 0.2 s deflection span [1.1..1.3] is credited to nobody (no invented possession).
        assertEquals(1, perPlayer.size());
        assertEquals(1.8, perPlayer.get(1), DELTA);
        assertFalse(perPlayer.containsKey(5));

        assertEquals(1, perTeam.size());
        assertEquals(1.8, perTeam.get(1), DELTA);
        assertFalse(perTeam.containsKey(2));

        // Only the initial confirmation of P1 at frame 6 (t = 0.5 s); no spurious 1 -> 5 -> 1 events.
        assertEquals(List.of(new PossessionChangeEvent(6, 0.5, null, 1, 1)), timeline.getEvents());
    }

    @Test
    void ignoresGrazingPassAcrossLooseBallAndConfirmsRealReceiver() {
        // P1 holds 0.0..1.0 -> loose ball 1.1..1.2 -> grazes opponent P5 at 1.3..1.4 (0.1 s < 0.5 s)
        // -> loose at 1.5 -> teammate P2 controls from 1.6..2.5 (0.9 s >= 0.5 s).
        List<FrameData> frames = new ArrayList<>();
        for (int i = 0; i <= 10; i++) {
            frames.add(ballAtPlayer(i + 1, i * 0.1, 1));
        }
        frames.add(looseBall(12, 1.1));
        frames.add(looseBall(13, 1.2));
        frames.add(ballAtPlayer(14, 1.3, 5));
        frames.add(ballAtPlayer(15, 1.4, 5));
        frames.add(looseBall(16, 1.5));
        for (int i = 16; i <= 25; i++) {
            frames.add(ballAtPlayer(i + 1, i * 0.1, 2));
        }

        AnalyticsService service = new AnalyticsService();
        PossessionTimelineObserver timeline = new PossessionTimelineObserver();

        Map<Integer, Double> perPlayer = service.calculatePossessionTimePerPlayer(frames, RADIUS, 0.5, timeline);
        Map<Integer, Double> perTeam = service.calculatePossessionTimePerTeam(frames, RADIUS, 0.5);

        // P1: [0.0..1.1] = 1.1 s; P5: never confirmed; P2: [1.6..2.5] = 0.9 s (including its 0.5 s confirmation window).
        assertEquals(2, perPlayer.size());
        assertEquals(1.1, perPlayer.get(1), DELTA);
        assertEquals(0.9, perPlayer.get(2), DELTA);
        assertFalse(perPlayer.containsKey(5));

        assertEquals(1, perTeam.size());
        assertEquals(2.0, perTeam.get(1), DELTA);
        assertFalse(perTeam.containsKey(2));

        // Timeline captures P1 confirmation, loss to loose ball, and P2 confirmation at frame 22 (t = 2.1 s); P5 is absent.
        assertEquals(List.of(
                new PossessionChangeEvent(6, 0.5, null, 1, 1),
                new PossessionChangeEvent(12, 1.1, 1, null, null),
                new PossessionChangeEvent(22, 2.1, null, 2, 1)), timeline.getEvents());
    }

    @Test
    void confirmsRealPossessionSwitchAndCreditsBufferedConfirmationWindow() {
        // Direct switch: P1 holds 0.0..1.0, then P5 holds 1.1..2.0 (0.9 s >= 0.5 s).
        List<FrameData> frames = new ArrayList<>();
        for (int i = 0; i <= 10; i++) {
            frames.add(ballAtPlayer(i + 1, i * 0.1, 1));
        }
        for (int i = 11; i <= 20; i++) {
            frames.add(ballAtPlayer(i + 1, i * 0.1, 5));
        }

        AnalyticsService service = new AnalyticsService();
        PossessionTimelineObserver timeline = new PossessionTimelineObserver();

        Map<Integer, Double> perPlayer = service.calculatePossessionTimePerPlayer(frames, RADIUS, 0.5, timeline);
        Map<Integer, Double> perTeam = service.calculatePossessionTimePerTeam(frames, RADIUS, 0.5);

        // P1 gets [0.0..1.1] = 1.1 s; P5 confirms at frame 17 (t = 1.6 s) and receives [1.1..2.0] = 0.9 s.
        assertEquals(1.1, perPlayer.get(1), DELTA);
        assertEquals(0.9, perPlayer.get(5), DELTA);
        assertEquals(1.1, perTeam.get(1), DELTA);
        assertEquals(0.9, perTeam.get(2), DELTA);

        assertEquals(List.of(
                new PossessionChangeEvent(6, 0.5, null, 1, 1),
                new PossessionChangeEvent(17, 1.6, 1, 5, 2)), timeline.getEvents());
    }

    @Test
    void keepsTeamConfirmationRunningAcrossTeammatePassWhileResettingPerPlayer() {
        // P1 (team 1) holds 0.0..0.2 (0.2 s) and hands off directly to teammate P2 (team 1) for 0.3..0.5 (0.3 s).
        // Combined continuous time for Team 1 is 0.5 s, while each individual player holds < 0.5 s.
        List<FrameData> frames = List.of(
                ballAtPlayer(1, 0.0, 1),
                ballAtPlayer(2, 0.1, 1),
                ballAtPlayer(3, 0.2, 1),
                ballAtPlayer(4, 0.3, 2),
                ballAtPlayer(5, 0.4, 2),
                ballAtPlayer(6, 0.5, 2));

        AnalyticsService service = new AnalyticsService();
        PossessionTimelineObserver playerTimeline = new PossessionTimelineObserver();
        Map<Integer, Double> perPlayer = service.calculatePossessionTimePerPlayer(frames, RADIUS, 0.5, playerTimeline);

        PossessionStrategy teamStrategy = PossessionStrategy.perTeam();
        PossessionTimelineObserver teamTimeline = new PossessionTimelineObserver();
        Map<Integer, Double> perTeam = teamStrategy.calculate(frames, MetricParams.forPossession(RADIUS, 0.5),
                teamTimeline);

        // Neither P1 nor P2 reached 0.5 s individually.
        assertTrue(perPlayer.isEmpty());
        assertTrue(playerTimeline.getEvents().isEmpty());

        // Team 1 did not reset on the teammate hand-off and confirmed at t = 0.5 s with 0.5 s total.
        assertEquals(1, perTeam.size());
        assertEquals(0.5, perTeam.get(1), DELTA);
        assertEquals(List.of(new PossessionChangeEvent(6, 0.5, null, 2, 1)), teamTimeline.getEvents());
    }

    @Test
    void keepsConfirmedTeamPossessionWithoutDelayOnTeammatePass() {
        // Team 1 confirms via P1 (0.0..0.5), then directly switches to teammate P2 (0.6..1.0).
        List<FrameData> frames = new ArrayList<>();
        for (int i = 0; i <= 5; i++) {
            frames.add(ballAtPlayer(i + 1, i * 0.1, 1));
        }
        for (int i = 6; i <= 10; i++) {
            frames.add(ballAtPlayer(i + 1, i * 0.1, 2));
        }

        AnalyticsService service = new AnalyticsService();
        PossessionStrategy teamStrategy = PossessionStrategy.perTeam();
        PossessionTimelineObserver teamTimeline = new PossessionTimelineObserver();
        teamStrategy.addObserver(teamTimeline);
        Map<Integer, Double> perTeam = teamStrategy.calculate(frames, MetricParams.forPossession(RADIUS, 0.5));
        Map<Integer, Double> perPlayer = service.calculatePossessionTimePerPlayer(frames, RADIUS, 0.5);

        // Team 1 keeps continuous possession across the entire 1.0 s.
        assertEquals(1.0, perTeam.get(1), DELTA);
        assertEquals(List.of(
                new PossessionChangeEvent(6, 0.5, null, 1, 1),
                new PossessionChangeEvent(7, 6 * 0.1, 1, 2, 1)), teamTimeline.getEvents());
        // Per player, P1 held [0.0..0.6] = 0.6 s and P2 only held [0.6..1.0] = 0.4 s (< 0.5 s).
        assertEquals(1, perPlayer.size());
        assertEquals(0.6, perPlayer.get(1), DELTA);
    }

    @Test
    void zeroConfirmationReproducesLegacyImmediateSwitchingOnSampleAndDefaultPreservesSamplePossession()
            throws IOException {
        List<FrameData> sampleFrames = new JsonFrameParser().loadSampleData();
        AnalyticsService service = new AnalyticsService();

        // With the default 0.3 s confirmation threshold, both stints in tracking_sample.json confirm
        // (P1 at frame 10 / 0.333 s, P5 at frame 25 / 0.833 s) and keep full totals for players and teams.
        PossessionTimelineObserver defaultTimeline = new PossessionTimelineObserver();
        Map<Integer, Double> defaultPerPlayer = service.calculatePossessionTimePerPlayer(
                sampleFrames, RADIUS, defaultTimeline);
        Map<Integer, Double> defaultPerTeam = service.calculatePossessionTimePerTeam(sampleFrames);
        assertEquals(0.467, defaultPerPlayer.get(1), DELTA);
        assertEquals(0.467, defaultPerPlayer.get(5), DELTA);
        assertEquals(0.467, defaultPerTeam.get(1), DELTA);
        assertEquals(0.467, defaultPerTeam.get(2), DELTA);
        assertEquals(List.of(
                new PossessionChangeEvent(10, 0.333, null, 1, 1),
                new PossessionChangeEvent(15, 0.5, 1, null, null),
                new PossessionChangeEvent(25, 0.833, null, 5, 2)), defaultTimeline.getEvents());

        // With a stricter 0.5 s threshold, neither stint in the 0.967 s sample reaches 0.5 s.
        PossessionTimelineObserver strictTimeline = new PossessionTimelineObserver();
        assertTrue(service.calculatePossessionTimePerPlayer(sampleFrames, RADIUS, 0.5, strictTimeline).isEmpty());
        assertTrue(service.calculatePossessionTimePerTeam(sampleFrames, RADIUS, 0.5).isEmpty());
        assertTrue(strictTimeline.getEvents().isEmpty());

        // With 0.0 (and -0.0), legacy single-frame switching is reproduced identically.
        for (double zero : new double[] {0.0, -0.0}) {
            PossessionTimelineObserver zeroTimeline = new PossessionTimelineObserver();
            Map<Integer, Double> perPlayer = service.calculatePossessionTimePerPlayer(
                    sampleFrames, RADIUS, zero, zeroTimeline);
            Map<Integer, Double> perTeam = service.calculatePossessionTimePerTeam(sampleFrames, RADIUS, zero);

            assertEquals(0.467, perPlayer.get(1), DELTA);
            assertEquals(0.467, perPlayer.get(5), DELTA);
            assertEquals(0.467, perTeam.get(1), DELTA);
            assertEquals(0.467, perTeam.get(2), DELTA);
            assertEquals(List.of(
                    new PossessionChangeEvent(1, 0.033, null, 1, 1),
                    new PossessionChangeEvent(15, 0.5, 1, null, null),
                    new PossessionChangeEvent(16, 0.533, null, 5, 2)), zeroTimeline.getEvents());
        }
    }

    @Test
    void defaultThresholdFiltersShortDeflectionAndConfirmsAtThreeTenthsOfASecond() {
        // Default 0.3 s: P1 confirms at t = 0.3, P5 deflects for 0.1 s (t = 0.4..0.5), P1 holds to 0.7,
        // then P5 holds for 0.3 s (t = 0.8..1.1) and confirms at frame 12 (t = 1.1).
        List<FrameData> frames = List.of(
                ballAtPlayer(1, 0.0, 1),
                ballAtPlayer(2, 0.1, 1),
                ballAtPlayer(3, 0.2, 1),
                ballAtPlayer(4, 0.3, 1),
                ballAtPlayer(5, 0.4, 5),
                ballAtPlayer(6, 0.5, 5),
                ballAtPlayer(7, 0.6, 1),
                ballAtPlayer(8, 0.7, 1),
                ballAtPlayer(9, 0.8, 5),
                ballAtPlayer(10, 0.9, 5),
                ballAtPlayer(11, 1.0, 5),
                ballAtPlayer(12, 1.1, 5));

        AnalyticsService service = new AnalyticsService();
        PossessionTimelineObserver timeline = new PossessionTimelineObserver();

        Map<Integer, Double> perPlayer = service.calculatePossessionTimePerPlayer(frames, RADIUS, timeline);
        Map<Integer, Double> perTeam = service.calculatePossessionTimePerTeam(frames);

        // P1: [0.0..0.4] (0.4 s) + [0.6..0.8] (0.2 s) = 0.6 s; [0.4..0.6] deflection discarded; P5: [0.8..1.1] = 0.3 s.
        assertEquals(0.6, perPlayer.get(1), DELTA);
        assertEquals(0.3, perPlayer.get(5), DELTA);
        assertEquals(0.6, perTeam.get(1), DELTA);
        assertEquals(0.3, perTeam.get(2), DELTA);
        assertEquals(List.of(
                new PossessionChangeEvent(4, 0.3, null, 1, 1),
                new PossessionChangeEvent(12, 1.1, 1, 5, 2)), timeline.getEvents());
    }

    @Test
    void pausesConfirmationAndCreditAcrossShortDetectionGaps() {
        List<FrameData> frames = List.of(
                ballAtPlayer(1, 0.0, 1),
                ballAtPlayer(2, 0.1, 1),
                missingBall(3, 0.2),
                ballAtPlayer(4, 0.3, 1),
                ballAtPlayer(5, 0.4, 1),
                ballAtPlayer(6, 0.5, 1),
                missingBall(7, 0.6),
                ballAtPlayer(8, 0.7, 1),
                ballAtPlayer(9, 0.8, 1),
                looseBall(10, 0.9));

        AnalyticsService service = new AnalyticsService();
        PossessionTimelineObserver timeline = new PossessionTimelineObserver();
        Map<Integer, Double> perPlayer = service.calculatePossessionTimePerPlayer(frames, RADIUS, timeline);
        Map<Integer, Double> perTeam = service.calculatePossessionTimePerTeam(frames);

        assertEquals(1, perPlayer.size());
        assertEquals(0.5, perPlayer.get(1), DELTA);
        assertEquals(1, perTeam.size());
        assertEquals(0.5, perTeam.get(1), DELTA);
        assertEquals(List.of(
                new PossessionChangeEvent(6, 0.5, null, 1, 1),
                new PossessionChangeEvent(10, 0.9, 1, null, null)), timeline.getEvents());
    }

    @Test
    void resetsOnTheFirstFrameBeyondTheToleranceIncludingReappearance() {
        List<FrameData> frames = List.of(
                ballAtPlayer(1, 0.0, 1),
                ballAtPlayer(2, 0.3, 1),
                missingBall(3, 0.4),
                ballAtPlayer(4, 0.51, 1),
                ballAtPlayer(5, 0.81, 1),
                missingBall(6, 0.9),
                missingBall(7, 1.02));

        PossessionTimelineObserver timeline = new PossessionTimelineObserver();
        Map<Integer, Double> perPlayer = new AnalyticsService()
                .calculatePossessionTimePerPlayer(frames, RADIUS, timeline);

        assertEquals(0.6, perPlayer.get(1), DELTA);
        assertEquals(List.of(
                new PossessionChangeEvent(2, 0.3, null, 1, 1),
                new PossessionChangeEvent(4, 0.51, 1, null, null),
                new PossessionChangeEvent(5, 0.81, null, 1, 1),
                new PossessionChangeEvent(7, 1.02, 1, null, null)), timeline.getEvents());
    }

    @Test
    void zeroConfirmationStillClearsImmediatelyOnMissingBall() {
        List<FrameData> frames = List.of(
                ballAtPlayer(1, 0.0, 1),
                missingBall(2, 0.05),
                ballAtPlayer(3, 0.1, 1),
                ballAtPlayer(4, 0.2, 1));

        PossessionTimelineObserver timeline = new PossessionTimelineObserver();
        Map<Integer, Double> perPlayer = new AnalyticsService()
                .calculatePossessionTimePerPlayer(frames, RADIUS, 0.0, timeline);

        assertEquals(Map.of(1, 0.1), perPlayer);
        assertEquals(List.of(
                new PossessionChangeEvent(1, 0.0, null, 1, 1),
                new PossessionChangeEvent(2, 0.05, 1, null, null),
                new PossessionChangeEvent(3, 0.1, null, 1, 1)), timeline.getEvents());
    }

    @Test
    void repeatedTimestampsPauseWithoutClearingPossession() {
        List<FrameData> frames = List.of(
                ballAtPlayer(1, 0.0, 1),
                ballAtPlayer(2, 0.2, 1),
                ballAtPlayer(3, 0.2, 1),
                ballAtPlayer(4, 0.3, 1),
                ballAtPlayer(5, 0.3, 1),
                ballAtPlayer(6, 0.4, 1));

        PossessionTimelineObserver timeline = new PossessionTimelineObserver();
        Map<Integer, Double> perPlayer = new AnalyticsService()
                .calculatePossessionTimePerPlayer(frames, RADIUS, timeline);

        assertEquals(0.4, perPlayer.get(1), DELTA);
        assertEquals(List.of(new PossessionChangeEvent(4, 0.3, null, 1, 1)), timeline.getEvents());
    }

    @Test
    void discontinuitiesStillClearPossessionDuringShortDetectionGaps() {
        for (FrameData interruption : List.of(
                stoppedFrame(4, 0.4, 1, GameStatus.OUT_OF_PLAY),
                missingBall(5, 0.4),
                missingBall(4, 0.34),
                missingBall(4, Double.NaN))) {
            List<FrameData> frames = List.of(
                    ballAtPlayer(1, 0.0, 1),
                    ballAtPlayer(2, 0.3, 1),
                    missingBall(3, 0.35),
                    interruption,
                    ballAtPlayer(interruption.getFrameId() + 1, 0.45, 1));

            PossessionTimelineObserver timeline = new PossessionTimelineObserver();
            Map<Integer, Double> perPlayer = new AnalyticsService()
                    .calculatePossessionTimePerPlayer(frames, RADIUS, timeline);

            assertEquals(Map.of(1, 0.3), perPlayer);
            assertEquals(List.of(
                    new PossessionChangeEvent(2, 0.3, null, 1, 1),
                    new PossessionChangeEvent(interruption.getFrameId(), interruption.getTimestamp(), 1, null, null)),
                    timeline.getEvents());
        }
    }

    @Test
    void clearsPendingAndConfirmedPossessionOnMissingBallStoppageAndFrameGaps() {
        List<FrameData> frames = List.of(
                // Pending P1 interrupted by missing ball at frame 3 (0.2 s < 0.5 s -> discarded, no event)
                ballAtPlayer(1, 0.0, 1),
                ballAtPlayer(2, 0.2, 1),
                missingBall(3, 0.4),
                // Pending P1 interrupted by stoppage at frame 6 (0.3 s < 0.5 s -> discarded, no event)
                ballAtPlayer(4, 0.6, 1),
                ballAtPlayer(5, 0.9, 1),
                stoppedFrame(6, 1.2, 1, GameStatus.OUT_OF_PLAY),
                // Pending P1 interrupted by a frame gap (frame 8 -> frame 10 = 1.0 s gap must NOT confirm P1)
                ballAtPlayer(7, 1.5, 1),
                ballAtPlayer(8, 1.7, 1),
                ballAtPlayer(10, 2.7, 1),
                // Consecutive hold from frame 10 -> 11 -> 12 (0.5 s) confirms P1 at frame 12 (t = 3.2 s)
                ballAtPlayer(11, 2.95, 1),
                ballAtPlayer(12, 3.2, 1),
                // Frame gap (frame 12 -> frame 15) breaks confirmed possession and emits 1 -> null at frame 15
                ballAtPlayer(15, 5.0, 1));

        AnalyticsService service = new AnalyticsService();
        PossessionTimelineObserver timeline = new PossessionTimelineObserver();

        Map<Integer, Double> perPlayer = service.calculatePossessionTimePerPlayer(frames, RADIUS, 0.5, timeline);
        Map<Integer, Double> perTeam = service.calculatePossessionTimePerTeam(frames, RADIUS, 0.5);

        assertEquals(Map.of(1, 0.5), perPlayer);
        assertEquals(Map.of(1, 0.5), perTeam);
        assertEquals(List.of(
                new PossessionChangeEvent(12, 3.2, null, 1, 1),
                new PossessionChangeEvent(15, 5.0, 1, null, null)), timeline.getEvents());
    }

    @Test
    void doesNotConfirmSingleFrameTouchAtLowFrameRateOrWithNonPositiveTimestampSteps() {
        // Low-FPS single frame: P1 at t=0.0, P5 at t=1.0 -> neither was seen continuously across consecutive frames.
        List<FrameData> lowFps = List.of(
                ballAtPlayer(1, 0.0, 1),
                ballAtPlayer(2, 1.0, 5));

        AnalyticsService service = new AnalyticsService();
        PossessionTimelineObserver lowFpsTimeline = new PossessionTimelineObserver();
        assertTrue(service.calculatePossessionTimePerPlayer(lowFps, RADIUS, 0.5, lowFpsTimeline).isEmpty());
        assertTrue(lowFpsTimeline.getEvents().isEmpty());

        // Duplicate timestamp (delta = 0) and backwards timestamp (delta < 0) do not advance confirmation.
        List<FrameData> nonPositiveSteps = List.of(
                ballAtPlayer(1, 1.0, 1),
                ballAtPlayer(2, 1.0, 1),
                ballAtPlayer(3, 1.3, 1),
                ballAtPlayer(4, 1.1, 1),
                ballAtPlayer(5, 1.4, 1));
        assertTrue(service.calculatePossessionTimePerPlayer(nonPositiveSteps, RADIUS, 0.5).isEmpty());
    }

    @Test
    void clearsConfirmedPossessionWhenDeflectionEndsInLooseBallWithoutCreditingDeflector() {
        // P1 confirms (0.0..0.5), P5 deflects (0.6..0.7 = 0.1 s < 0.5 s), then ball goes loose at 0.8.
        List<FrameData> frames = List.of(
                ballAtPlayer(1, 0.0, 1),
                ballAtPlayer(2, 0.25, 1),
                ballAtPlayer(3, 0.5, 1),
                ballAtPlayer(4, 0.6, 5),
                ballAtPlayer(5, 0.7, 5),
                looseBall(6, 0.8));

        AnalyticsService service = new AnalyticsService();
        PossessionTimelineObserver timeline = new PossessionTimelineObserver();
        Map<Integer, Double> perPlayer = service.calculatePossessionTimePerPlayer(frames, RADIUS, 0.5, timeline);

        // P1 gets [0.0..0.6] = 0.6 s; P5 never confirms; [0.6..0.8] is uncredited.
        assertEquals(1, perPlayer.size());
        assertEquals(0.6, perPlayer.get(1), DELTA);
        assertEquals(List.of(
                new PossessionChangeEvent(3, 0.5, null, 1, 1),
                new PossessionChangeEvent(6, 0.8, 1, null, null)), timeline.getEvents());
    }

    @Test
    void zeroConfirmationPreservesLegacyFrameGapBehaviorWithoutExtraEvents() {
        // Frame 1 (t=0.0): P1, Frame 3 (t=2.0, gap): P1, Frame 4 (t=2.5): P1.
        // With confirmationSeconds = 0.0, gap interval is not credited, and P1 stays possessor without extra events.
        List<FrameData> frames = List.of(
                ballAtPlayer(1, 0.0, 1),
                ballAtPlayer(3, 2.0, 1),
                ballAtPlayer(4, 2.5, 1));

        AnalyticsService service = new AnalyticsService();
        PossessionTimelineObserver timeline = new PossessionTimelineObserver();
        Map<Integer, Double> perPlayer = service.calculatePossessionTimePerPlayer(frames, RADIUS, 0.0, timeline);

        assertEquals(Map.of(1, 0.5), perPlayer);
        assertEquals(List.of(new PossessionChangeEvent(1, 0.0, null, 1, 1)), timeline.getEvents());
    }

    @ParameterizedTest
    @ValueSource(doubles = {-0.001, -1.0, Double.NaN, Double.POSITIVE_INFINITY, Double.NEGATIVE_INFINITY})
    void rejectsNegativeOrNonFiniteConfirmationSeconds(double invalidSeconds) {
        AnalyticsService service = new AnalyticsService();
        List<FrameData> frames = List.of(ballAtPlayer(1, 0.0, 1));

        assertThrows(IllegalArgumentException.class,
                () -> service.calculatePossessionTimePerPlayer(frames, RADIUS, invalidSeconds));
        assertThrows(IllegalArgumentException.class,
                () -> service.calculatePossessionTimePerTeam(frames, RADIUS, invalidSeconds));
    }
}
