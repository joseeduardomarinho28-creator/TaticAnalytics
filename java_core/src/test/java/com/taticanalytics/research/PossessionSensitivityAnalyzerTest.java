package com.taticanalytics.research;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.util.ArrayList;
import java.util.List;

import org.junit.jupiter.api.Test;

import com.taticanalytics.model.Ball;
import com.taticanalytics.model.FrameData;
import com.taticanalytics.model.GameStatus;
import com.taticanalytics.model.Player;
import com.taticanalytics.research.PossessionSensitivityAnalyzer.ClipReport;
import com.taticanalytics.research.PossessionSensitivityAnalyzer.RadiusReport;
import com.taticanalytics.research.PossessionSensitivityAnalyzer.TrajectoryChangeParams;

class PossessionSensitivityAnalyzerTest {

    private final PossessionSensitivityAnalyzer analyzer = new PossessionSensitivityAnalyzer();

    @Test
    void radiusSensitivityIncreasesCoverageAsRadiusGrows() {
        // Player 1 stands 1.2 m away from a stationary ball for 1.0 s (11 frames at 10 Hz).
        List<FrameData> frames = new ArrayList<>();
        for (int i = 0; i <= 10; i++) {
            FrameData frame = new FrameData(i + 1, i * 0.1);
            frame.setGameStatus(GameStatus.IN_PLAY);
            frame.addEntity(new Ball(0, 50.0, 34.0));
            frame.addEntity(new Player(1, 51.2, 34.0, 1));
            frames.add(frame);
        }

        ClipReport report = analyzer.analyze("stationary-1.2m", frames);
        assertEquals(4, report.radii().size());
        assertEquals(1.0, report.inPlaySeconds(), 1e-9);

        RadiusReport r05 = report.radii().get(0);
        RadiusReport r10 = report.radii().get(1);
        RadiusReport r15 = report.radii().get(2);
        RadiusReport r20 = report.radii().get(3);

        assertEquals(0.0, r05.baselineTeam().creditedSeconds(), 1e-9);
        assertEquals(0.0, r10.baselineTeam().creditedSeconds(), 1e-9);
        assertEquals(1.0, r15.baselineTeam().creditedSeconds(), 1e-9);
        assertEquals(1.0, r20.baselineTeam().creditedSeconds(), 1e-9);
        assertEquals(1.0, r15.baselineTeam().coverageRatio(), 1e-9);
        assertEquals(1, r15.baselineTeam().gainCount());
        assertEquals(0, r15.baselineTeam().lossCount());
        assertEquals(0, r15.baselineTeam().directSwitchCount());
    }

    @Test
    void sameTeamHandoffDoesNotCountAsTeamGain() {
        // Player 1 (team 1) controls the ball for t=0.0..0.5 s, then Player 2 (team 1) takes over
        // directly at t=0.6..1.1 s (both within 1.5 m). Team 1 should have 1 gain and 0 switches,
        // while player mode counts 2 gains and 1 direct switch.
        List<FrameData> frames = new ArrayList<>();
        for (int i = 0; i <= 11; i++) {
            double t = i * 0.1;
            double ballX = i <= 5 ? 50.0 : 50.8;
            FrameData frame = new FrameData(i + 1, t);
            frame.setGameStatus(GameStatus.IN_PLAY);
            frame.addEntity(new Ball(0, ballX, 34.0));
            frame.addEntity(new Player(1, 49.8, 34.0, 1));
            frame.addEntity(new Player(2, 51.0, 34.0, 1));
            frames.add(frame);
        }

        ClipReport report = analyzer.analyze(
                "same-team-handoff",
                frames,
                new double[] {1.5},
                0.3,
                TrajectoryChangeParams.defaults());

        RadiusReport r15 = report.radii().get(0);
        assertEquals(1, r15.baselineTeam().gainCount(), "Teammate handoff must not count as a second team gain");
        assertEquals(0, r15.baselineTeam().lossCount());
        assertEquals(0, r15.baselineTeam().directSwitchCount());
        assertEquals(2, r15.baselinePlayer().gainCount(), "Player mode should count both players' gains");
        assertEquals(1, r15.baselinePlayer().directSwitchCount(), "Direct handoff should count as 1 player switch");
    }

    @Test
    void trajectoryChangeVariantIgnoresBallPassingByAtConstantVelocity() {
        // Ball moves at constant 3.0 m/s along +x, passing within 1.0 m of Player 1 for 0.6 s.
        List<FrameData> frames = new ArrayList<>();
        for (int i = 0; i <= 10; i++) {
            double t = i * 0.1;
            double ballX = 48.5 + 3.0 * t;
            FrameData frame = new FrameData(i + 1, t);
            frame.setGameStatus(GameStatus.IN_PLAY);
            frame.addEntity(new Ball(0, ballX, 34.0));
            frame.addEntity(new Player(1, 50.0, 34.5, 1));
            frames.add(frame);
        }

        ClipReport report = analyzer.analyze(
                "pass-by",
                frames,
                new double[] {1.5},
                0.3,
                TrajectoryChangeParams.defaults());

        RadiusReport r15 = report.radii().get(0);
        assertTrue(r15.baselineTeam().creditedSeconds() > 0.0,
                "Baseline should credit a ball passing within 1.5 m for >= 0.3 s");
        assertEquals(0.0, r15.trajectoryTeam().creditedSeconds(), 1e-9,
                "Trajectory-change variant should ignore a ball passing by at constant velocity");
        assertEquals(0, r15.trajectoryTeam().gainCount());
    }

    @Test
    void trajectoryChangeVariantCountsGainWhenBallDeflectsOrStops() {
        // Ball approaches Player 1 at 5.0 m/s along +x, then stops at Player 1's feet at t=0.3 s.
        List<FrameData> frames = new ArrayList<>();
        for (int i = 0; i <= 8; i++) {
            double t = i * 0.1;
            double ballX = i <= 3 ? 48.5 + 0.5 * i : 50.0;
            FrameData frame = new FrameData(i + 1, t);
            frame.setGameStatus(GameStatus.IN_PLAY);
            frame.addEntity(new Ball(0, ballX, 34.0));
            frame.addEntity(new Player(1, 50.0, 34.2, 1));
            frames.add(frame);
        }

        ClipReport report = analyzer.analyze(
                "trap-ball",
                frames,
                new double[] {1.5},
                0.3,
                TrajectoryChangeParams.defaults());

        RadiusReport r15 = report.radii().get(0);
        assertTrue(r15.trajectoryTeam().creditedSeconds() > 0.0);
        assertEquals(1, r15.trajectoryTeam().gainCount());
        assertEquals(1, r15.trajectoryPlayer().activeKeys());
    }

    @Test
    void trajectoryChangeVariantCountsEqualSpeedTurn() {
        // Ball moves at constant speed 4.0 m/s: along +x for t=0.0..0.2 s, then turns 45 deg
        // (same speed 4.0 m/s) for t=0.3..0.6 s while remaining within 1.5 m of Player 1.
        List<FrameData> frames = new ArrayList<>();
        double x = 49.0;
        double y = 34.0;
        double speed = 4.0;
        double diag = speed * Math.cos(Math.toRadians(45.0));
        for (int i = 0; i <= 6; i++) {
            double t = i * 0.1;
            if (i > 0 && i <= 2) {
                x += speed * 0.1;
            } else if (i > 2) {
                x += diag * 0.1;
                y += diag * 0.1;
            }
            FrameData frame = new FrameData(i + 1, t);
            frame.setGameStatus(GameStatus.IN_PLAY);
            frame.addEntity(new Ball(0, x, y));
            frame.addEntity(new Player(1, 50.0, 34.5, 1));
            frames.add(frame);
        }

        ClipReport report = analyzer.analyze(
                "equal-speed-turn",
                frames,
                new double[] {1.5},
                0.3,
                TrajectoryChangeParams.defaults());

        RadiusReport r15 = report.radii().get(0);
        assertTrue(r15.trajectoryTeam().creditedSeconds() > 0.0,
                "Equal-speed 45 deg turn should latch trajectory change and confirm gain");
        assertEquals(1, r15.trajectoryTeam().gainCount());
    }

    @Test
    void trajectoryChangeVariantSupportsLateTriggerAndBackCreditsPendingEpisode() {
        // Ball moves at constant 2.0 m/s inside 2.0 m radius from t=0.0..0.4 s (past 0.3 s confirm),
        // then stops at t=0.5 s. Confirmation should trigger late at t=0.5 s and back-credit 0.5 s.
        List<FrameData> frames = new ArrayList<>();
        for (int i = 0; i <= 5; i++) {
            double t = i * 0.1;
            double ballX = i <= 4 ? 49.0 + 0.2 * i : 49.8; // stops at i=5
            FrameData frame = new FrameData(i + 1, t);
            frame.setGameStatus(GameStatus.IN_PLAY);
            frame.addEntity(new Ball(0, ballX, 34.0));
            frame.addEntity(new Player(1, 49.5, 34.5, 1));
            frames.add(frame);
        }

        ClipReport report = analyzer.analyze(
                "late-trigger",
                frames,
                new double[] {2.0},
                0.3,
                TrajectoryChangeParams.defaults());

        RadiusReport r20 = report.radii().get(0);
        assertEquals(1, r20.trajectoryTeam().gainCount());
        assertEquals(0.5, r20.trajectoryTeam().creditedSeconds(), 1e-6,
                "Late trigger should back-credit the entire pending candidate episode");
    }

    @Test
    void missingBallBoundaryPreservesStateAndLongGapResetsParity() {
        // 1) Confirmed gain at t=0.0..0.4 s (ball stops at t=0.1 s),
        // 2) Short 1-frame missing-ball gap at t=0.5 s (span 0.2 s <= 0.2 s tolerance) -> preserves state, no extra gain,
        // 3) Long 2-frame missing-ball gap at t=0.8, 0.9 s (span 0.3 s > 0.2 s tolerance) -> resets state (1 loss).
        List<FrameData> frames = new ArrayList<>();
        for (int i = 0; i <= 11; i++) {
            double t = i * 0.1;
            FrameData frame = new FrameData(i + 1, t);
            frame.setGameStatus(GameStatus.IN_PLAY);
            frame.addEntity(new Player(1, 50.0, 34.0, 1));
            boolean missingBall = (i == 5) || (i == 8) || (i == 9);
            if (!missingBall) {
                double ballX = i == 0 ? 49.5 : 50.0; // speed drop at i=1 latches trajectory change
                frame.addEntity(new Ball(0, ballX, 34.0));
            }
            frames.add(frame);
        }

        ClipReport report = analyzer.analyze(
                "missing-ball-parity",
                frames,
                new double[] {1.5},
                0.3,
                TrajectoryChangeParams.defaults());

        RadiusReport r15 = report.radii().get(0);
        assertEquals(r15.baselineTeam().gainCount(), r15.trajectoryTeam().gainCount(),
                "Short gap must not create extra gain and long gap must reset identically to baseline");
        assertEquals(r15.baselineTeam().lossCount(), r15.trajectoryTeam().lossCount());
        assertEquals(r15.baselineTeam().creditedSeconds(), r15.trajectoryTeam().creditedSeconds(), 1e-6);
        assertEquals(1, r15.trajectoryTeam().gainCount());
        assertEquals(1, r15.trajectoryTeam().lossCount());
    }

    @Test
    void rejectsNonPositiveConfirmationSeconds() {
        List<FrameData> frames = List.of();
        assertThrows(IllegalArgumentException.class, () -> analyzer.analyze(
                "empty", frames, new double[] {1.5}, 0.0, TrajectoryChangeParams.defaults()));
        assertThrows(IllegalArgumentException.class, () -> analyzer.analyze(
                "empty", frames, new double[] {1.5}, -0.1, TrajectoryChangeParams.defaults()));
    }
}
