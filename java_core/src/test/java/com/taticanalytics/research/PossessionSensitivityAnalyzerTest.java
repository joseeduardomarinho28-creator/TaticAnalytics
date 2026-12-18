package com.taticanalytics.research;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.util.ArrayList;
import java.util.List;

import org.junit.jupiter.api.Test;

import com.taticanalytics.model.Ball;
import com.taticanalytics.model.Entity;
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
    }

    @Test
    void trajectoryChangeVariantIgnoresBallPassingByAtConstantVelocity() {
        // Ball moves at constant 3.0 m/s along +x, passing within 1.0 m of Player 1 for 0.6 s.
        // Baseline (radius 1.5 m, confirm 0.3 s) credits Player 1; trajectory-change variant must not.
        List<FrameData> frames = new ArrayList<>();
        for (int i = 0; i <= 10; i++) {
            double t = i * 0.1;
            double ballX = 48.5 + 3.0 * t; // 48.5 -> 51.5, passes Player 1 at (50.0, 34.5)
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
        // Ball approaches Player 1 at 5.0 m/s along +x, then stops at Player 1's feet at t=0.3 s
        // and stays controlled until t=0.8 s.
        List<FrameData> frames = new ArrayList<>();
        for (int i = 0; i <= 8; i++) {
            double t = i * 0.1;
            double ballX = i <= 3 ? 48.5 + 0.5 * i : 50.0; // 48.5, 49.0, 49.5, 50.0, 50.0, ...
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
        assertTrue(r15.trajectoryTeam().creditedSeconds() > 0.0,
                "Trajectory-change variant should credit a gain when the ball stops at the player");
        assertEquals(1, r15.trajectoryTeam().gainCount());
        assertEquals(1, r15.trajectoryPlayer().activeKeys());
    }
}
