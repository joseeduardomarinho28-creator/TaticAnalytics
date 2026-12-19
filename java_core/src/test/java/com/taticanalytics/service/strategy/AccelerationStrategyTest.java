package com.taticanalytics.service.strategy;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.InputStream;
import java.util.ArrayList;
import java.util.List;

import org.junit.jupiter.api.Test;

import com.taticanalytics.io.JsonFrameParser;
import com.taticanalytics.model.FrameData;
import com.taticanalytics.model.GameStatus;
import com.taticanalytics.model.Player;
import com.taticanalytics.model.PlayerStats;
import com.taticanalytics.service.AnalyticsService;
import com.taticanalytics.util.MatchConstants;

class AccelerationStrategyTest {

    private static final int PLAYER_ID = 10;
    private static final double FPS = 30.0;
    private static final double DT = 1.0 / FPS;

    private final AccelerationStrategy accelerationStrategy = new AccelerationStrategy();
    private final HighIntensityDistanceStrategy highIntensityStrategy = new HighIntensityDistanceStrategy();

    private static FrameData frame(int frameId, double timestamp, double x, double y, GameStatus status) {
        FrameData frame = new FrameData(frameId, timestamp);
        frame.addEntity(new Player(PLAYER_ID, x, y, 1));
        frame.setGameStatus(status);
        frame.freeze();
        return frame;
    }

    /** Builds a synthetic trajectory with constant acceleration a (m/s^2) starting from speed v0. */
    private static List<FrameData> constantAccelerationFrames(
            int startFrameId, double startTime, double startX, double v0, double a, int count, double dt) {
        List<FrameData> frames = new ArrayList<>();
        for (int i = 0; i < count; i++) {
            double t = i * dt;
            double x = startX + v0 * t + 0.5 * a * t * t;
            frames.add(frame(startFrameId + i, startTime + t, x, 30.0, GameStatus.IN_PLAY));
        }
        return frames;
    }

    @Test
    void constantAccelerationProducesExpectedPeakAndSingleEffort() {
        // 2.0 seconds of constant acceleration at 4.0 m/s^2 from v0 = 0 -> v reaches 8.0 m/s.
        List<FrameData> frames = constantAccelerationFrames(1, 0.0, 10.0, 0.0, 4.0, 61, DT);

        AccelerationMetrics metrics = accelerationStrategy.calculate(frames, MetricParams.forAcceleration(PLAYER_ID));

        assertNotNull(metrics.maxAcceleration());
        assertEquals(4.0, metrics.maxAcceleration(), 0.15);
        assertEquals(0.0, metrics.maxDeceleration(), 1e-6);
        assertEquals(1, metrics.accelerationCount());
        assertEquals(0, metrics.decelerationCount());
        assertEquals(0, metrics.discardedSamples());
    }

    @Test
    void abruptStopReportsDecelerationAsPositiveMagnitude() {
        // Run at 7.0 m/s for 0.5 s, then decelerate at -5.0 m/s^2 for 1.4 s down to 0 m/s.
        List<FrameData> frames = new ArrayList<>();
        double x = 10.0;
        int id = 1;
        double t = 0.0;
        for (int i = 0; i < 15; i++) {
            frames.add(frame(id++, t, x, 30.0, GameStatus.IN_PLAY));
            x += 7.0 * DT;
            t += DT;
        }
        double v0 = 7.0;
        double a = -5.0;
        for (int i = 0; i <= 42; i++) {
            double localT = i * DT;
            double pos = x + v0 * localT + 0.5 * a * localT * localT;
            frames.add(frame(id++, t + localT, pos, 30.0, GameStatus.IN_PLAY));
        }

        AccelerationMetrics metrics = accelerationStrategy.calculate(frames, MetricParams.forAcceleration(PLAYER_ID));

        assertNotNull(metrics.maxDeceleration());
        assertTrue(metrics.maxDeceleration() > 0.0, "maxDeceleration must be reported as positive magnitude");
        assertEquals(5.0, metrics.maxDeceleration(), 0.25);
        assertEquals(1, metrics.decelerationCount());
        assertEquals(0, metrics.accelerationCount());
    }

    @Test
    void thresholdEdgesExactlyAtAndJustUnder() {
        // Direct speed series with exact 3.0 m/s^2 slope over 0.6 s.
        List<PlayerSpeedSeries.Sample> exactSeries = new ArrayList<>();
        for (int i = 0; i < 20; i++) {
            double start = i * 0.05;
            double end = (i + 1) * 0.05;
            double mid = 0.5 * (start + end);
            double speed = 1.0 + 3.0 * mid;
            exactSeries.add(new PlayerSpeedSeries.Sample(i + 1, start, end, 0.05, speed, i > 0, false));
        }

        AccelerationMetrics atThreshold = AccelerationStrategy.calculateFromSpeedSeries(
                exactSeries, 3.0, 3.0, 0.5, 0.3);
        AccelerationMetrics justAboveThreshold = AccelerationStrategy.calculateFromSpeedSeries(
                exactSeries, 3.01, 3.0, 0.5, 0.3);

        assertEquals(1, atThreshold.accelerationCount());
        assertEquals(0, justAboveThreshold.accelerationCount());
    }

    @Test
    void gapBridgingMergesShortGapAndSplitsLongGap() {
        List<PlayerSpeedSeries.Sample> series = new ArrayList<>();
        // First 0.3 s at 4.0 m/s^2 (too short alone for 0.5 s minDuration)
        for (int i = 0; i < 6; i++) {
            double s = i * 0.05;
            series.add(new PlayerSpeedSeries.Sample(i + 1, s, s + 0.05, 0.05, 1.0 + 4.0 * (s + 0.025), i > 0, false));
        }
        // 0.2 s gap (<= 0.3 s maxGap), then second 0.3 s at 4.0 m/s^2 -> merged = 0.6 s >= 0.5 s
        for (int i = 0; i < 6; i++) {
            double s = 0.50 + i * 0.05;
            series.add(new PlayerSpeedSeries.Sample(20 + i, s, s + 0.05, 0.05, 2.0 + 4.0 * (i * 0.05 + 0.025), i > 0, false));
        }

        AccelerationMetrics merged = AccelerationStrategy.calculateFromSpeedSeries(series, 3.0, 3.0, 0.5, 0.3);
        AccelerationMetrics notMerged = AccelerationStrategy.calculateFromSpeedSeries(series, 3.0, 3.0, 0.5, 0.1);

        assertEquals(1, merged.accelerationCount());
        assertEquals(0, notMerged.accelerationCount());
    }

    @Test
    void stoppageEndsCurrentEffortEvenWithinMaxGap() {
        List<PlayerSpeedSeries.Sample> series = new ArrayList<>();
        // First 0.3 s at 4.0 m/s^2
        for (int i = 0; i < 6; i++) {
            double s = i * 0.05;
            series.add(new PlayerSpeedSeries.Sample(i + 1, s, s + 0.05, 0.05, 1.0 + 4.0 * (s + 0.025), i > 0, false));
        }
        // Immediate continuation (0.05 s later) but afterStoppage = true -> must NOT merge
        for (int i = 0; i < 6; i++) {
            double s = 0.35 + i * 0.05;
            series.add(new PlayerSpeedSeries.Sample(10 + i, s, s + 0.05, 0.05, 2.0 + 4.0 * (i * 0.05 + 0.025), i > 0, i == 0));
        }

        AccelerationMetrics metrics = AccelerationStrategy.calculateFromSpeedSeries(series, 3.0, 3.0, 0.5, 0.3);
        assertEquals(0, metrics.accelerationCount());
    }

    @Test
    void plausibilityGuardDiscardsImpossibleSpikesAndCountsThem() {
        List<PlayerSpeedSeries.Sample> series = new ArrayList<>();
        for (int i = 0; i < 10; i++) {
            double s = i * 0.05;
            // Huge teleportation spike at i == 5 (speed jumps from 2.0 to 40.0 m/s)
            double speed = (i == 5) ? 40.0 : 2.0;
            series.add(new PlayerSpeedSeries.Sample(i + 1, s, s + 0.05, 0.05, speed, i > 0, false));
        }

        AccelerationMetrics metrics = AccelerationStrategy.calculateFromSpeedSeries(series, 3.0, 3.0, 0.5, 0.3);

        assertTrue(metrics.discardedSamples() > 0, "Impossible acceleration spikes must be counted as discarded");
        assertNotNull(metrics.maxAcceleration());
        assertTrue(metrics.maxAcceleration() <= MatchConstants.MAX_PLAUSIBLE_ACCELERATION_MPS2);
        assertTrue(metrics.maxDeceleration() <= MatchConstants.MAX_PLAUSIBLE_ACCELERATION_MPS2);
    }

    @Test
    void irregularTimestampsStillDifferentiateOverRealTime() {
        // Constant 3.5 m/s^2 acceleration sampled at irregular intervals (0.02 s, 0.06 s, 0.03 s, ...)
        double[] dts = {0.02, 0.06, 0.03, 0.07, 0.02, 0.05, 0.04, 0.06, 0.03, 0.05,
                0.02, 0.06, 0.03, 0.07, 0.04, 0.05, 0.03, 0.06, 0.04, 0.05};
        List<PlayerSpeedSeries.Sample> series = new ArrayList<>();
        double t = 0.0;
        for (int i = 0; i < dts.length; i++) {
            double dt = dts[i];
            double mid = t + 0.5 * dt;
            double speed = 1.0 + 3.5 * mid;
            series.add(new PlayerSpeedSeries.Sample(i + 1, t, t + dt, dt, speed, i > 0, false));
            t += dt;
        }

        AccelerationMetrics metrics = AccelerationStrategy.calculateFromSpeedSeries(series, 3.0, 3.0, 0.5, 0.3);

        assertNotNull(metrics.maxAcceleration());
        assertEquals(3.5, metrics.maxAcceleration(), 1e-6);
        assertEquals(1, metrics.accelerationCount());
    }

    @Test
    void highIntensityDistanceCountsMeasuredFramesAtOrAboveThreshold() {
        List<PlayerSpeedSeries.Sample> series = List.of(
                new PlayerSpeedSeries.Sample(2, 0.0, 0.5, 0.5, 5.49, false, false), // below 5.5 -> 0 m
                new PlayerSpeedSeries.Sample(3, 0.5, 1.5, 1.0, 5.50, true, false),  // exactly 5.5 -> 5.5 m
                new PlayerSpeedSeries.Sample(4, 1.5, 2.5, 1.0, 6.50, true, false)   // above 5.5 -> 6.5 m
        );

        double distance = HighIntensityDistanceStrategy.calculateFromSpeedSeries(series, 5.5);
        assertEquals(12.0, distance, 1e-9);
    }

    @Test
    void emptyOrSingleFrameReturnsNullPeaksAndZeroCounts() {
        List<FrameData> single = List.of(frame(1, 0.0, 10.0, 20.0, GameStatus.IN_PLAY));
        AccelerationMetrics metrics = accelerationStrategy.calculate(single, MetricParams.forAcceleration(PLAYER_ID));
        assertNull(metrics.maxAcceleration());
        assertNull(metrics.maxDeceleration());
        assertEquals(0, metrics.accelerationCount());
        assertEquals(0, metrics.decelerationCount());
        assertEquals(0, metrics.discardedSamples());
        assertEquals(0.0, highIntensityStrategy.calculate(single, MetricParams.forHighIntensityDistance(PLAYER_ID)));
    }

    @Test
    void invalidStrategyParametersThrowIllegalArgumentException() {
        List<FrameData> frames = List.of();
        assertThrows(IllegalArgumentException.class, () ->
                accelerationStrategy.calculate(frames, MetricParams.forAcceleration(PLAYER_ID, 0.0, 3.0, 0.5, 0.3)));
        assertThrows(IllegalArgumentException.class, () ->
                accelerationStrategy.calculate(frames, MetricParams.forAcceleration(PLAYER_ID, 3.0, -1.0, 0.5, 0.3)));
        assertThrows(IllegalArgumentException.class, () ->
                accelerationStrategy.calculate(frames, MetricParams.forAcceleration(PLAYER_ID, 3.0, 3.0, Double.NaN, 0.3)));
        assertThrows(IllegalArgumentException.class, () ->
                accelerationStrategy.calculate(frames, MetricParams.forAcceleration(PLAYER_ID, 3.0, 3.0, 0.5, -0.1)));
        assertThrows(IllegalArgumentException.class, () ->
                highIntensityStrategy.calculate(frames, MetricParams.forHighIntensityDistance(PLAYER_ID, 0.0)));
    }

    @Test
    void bundledSampleBaselineExistingMetricsAreBitIdentical() throws Exception {
        List<FrameData> sampleFrames = new JsonFrameParser().loadSampleData();
        AnalyticsService service = new AnalyticsService();

        PlayerStats stats = service.calculatePlayerStats(sampleFrames, 1);

        // Independent literal baseline values computed from main's DistanceSpeedStrategy & SprintStrategy
        // on tracking_sample.json (player 1).
        double expectedDistance = 2.901204131732961;
        double expectedMaxSpeed = 2.922054072052743;
        double expectedMaxSpeedKmh = expectedMaxSpeed * 3.6;

        assertEquals(
                Double.doubleToLongBits(expectedDistance),
                Double.doubleToLongBits(stats.getTotalDistance()),
                "totalDistance must be bit-identical to main baseline literal");
        assertEquals(
                Double.doubleToLongBits(expectedMaxSpeed),
                Double.doubleToLongBits(stats.getMaxSpeed()),
                "maxSpeed must be bit-identical to main baseline literal");
        assertEquals(
                Double.doubleToLongBits(expectedMaxSpeedKmh),
                Double.doubleToLongBits(stats.getMaxSpeedKmh()),
                "maxSpeedKmh must be bit-identical to main baseline literal");
        assertEquals(0, stats.getSprintCount(),
                "sprintCount must be identical to main baseline literal");
        assertNotNull(stats.getMaxAcceleration());
        assertNotNull(stats.getMaxDeceleration());
        assertTrue(stats.getHighIntensityDistance() >= 0.0);
    }

    @Test
    void analyticsServiceValidatesSprintParametersOnSharedSeriesPath() {
        AnalyticsService service = new AnalyticsService();
        List<FrameData> frames = constantAccelerationFrames(1, 0.0, 10.0, 0.0, 4.0, 20, DT);

        assertThrows(IllegalArgumentException.class, () ->
                service.calculatePlayerStats(frames, PLAYER_ID, 0.0, 1.0, 0.5));
        assertThrows(IllegalArgumentException.class, () ->
                service.calculatePlayerStats(frames, PLAYER_ID, 7.0, -0.5, 0.5));
        assertThrows(IllegalArgumentException.class, () ->
                service.calculatePlayerStats(frames, PLAYER_ID, 7.0, 1.0, -0.1));
        assertThrows(IllegalArgumentException.class, () ->
                service.calculatePlayerStats(frames, PLAYER_ID, Double.NaN, 1.0, 0.5));
    }

    @Test
    void sparseStretchExceedingMaxDerivativeSpanIsSkipped() {
        // Adjacent samples are 0.5 s apart (> 0.2 s max derivative span) -> must not differentiate.
        List<PlayerSpeedSeries.Sample> sparse = List.of(
                new PlayerSpeedSeries.Sample(2, 0.0, 0.5, 0.5, 1.0, false, false),
                new PlayerSpeedSeries.Sample(3, 0.5, 1.0, 0.5, 5.0, true, false),
                new PlayerSpeedSeries.Sample(4, 1.0, 1.5, 0.5, 9.0, true, false));

        PlayerAccelerationSeries.Result result = PlayerAccelerationSeries.compute(sparse);
        assertTrue(result.samples().isEmpty(), "Samples separated by > 0.2 s must not be differentiated");
    }

    @Test
    void nonLinearSpeedCurveWithIrregularTimestampsTracksLocalDerivative() {
        // v(t) = 2.0 + 1.5 * t^2 -> a(t) = 3.0 * t. At t = 1.0 s, a(1.0) = 3.0 m/s^2.
        double[] dts = {0.03, 0.05, 0.02, 0.06, 0.04, 0.03, 0.05, 0.02, 0.06, 0.04,
                0.03, 0.05, 0.02, 0.06, 0.04, 0.03, 0.05, 0.02, 0.06, 0.04,
                0.03, 0.05, 0.02, 0.06, 0.04, 0.03, 0.05, 0.02, 0.06, 0.04};
        List<PlayerSpeedSeries.Sample> series = new ArrayList<>();
        double t = 0.0;
        for (int i = 0; i < dts.length; i++) {
            double dt = dts[i];
            double mid = t + 0.5 * dt;
            double speed = 2.0 + 1.5 * mid * mid;
            series.add(new PlayerSpeedSeries.Sample(i + 1, t, t + dt, dt, speed, i > 0, false));
            t += dt;
        }

        AccelerationMetrics metrics = AccelerationStrategy.calculateFromSpeedSeries(series, 3.0, 3.0, 0.2, 0.3);
        assertNotNull(metrics.maxAcceleration());
        assertEquals(3.0 * 1.2, metrics.maxAcceleration(), 0.25);
        assertEquals(0, metrics.discardedSamples());
    }

    @Test
    void plausibleNoiseIsRetainedWithoutDiscarding() {
        // Small +/-0.1 m/s jitter on a 4.0 m/s run produces small plausible accelerations (<= 12 m/s^2).
        List<PlayerSpeedSeries.Sample> series = new ArrayList<>();
        for (int i = 0; i < 20; i++) {
            double s = i * 0.05;
            double jitter = (i % 2 == 0) ? 0.1 : -0.1;
            series.add(new PlayerSpeedSeries.Sample(i + 1, s, s + 0.05, 0.05, 4.0 + jitter, i > 0, false));
        }

        AccelerationMetrics metrics = AccelerationStrategy.calculateFromSpeedSeries(series, 3.0, 3.0, 0.5, 0.3);
        assertEquals(0, metrics.discardedSamples());
        assertNotNull(metrics.maxAcceleration());
        assertTrue(metrics.maxAcceleration() <= MatchConstants.MAX_PLAUSIBLE_ACCELERATION_MPS2);
        assertEquals(0, metrics.accelerationCount());
    }

    @Test
    void duplicatedTimestampsAreSkippedWithoutNonFiniteResults() {
        List<PlayerSpeedSeries.Sample> series = List.of(
                new PlayerSpeedSeries.Sample(2, 0.00, 0.05, 0.05, 2.0, false, false),
                new PlayerSpeedSeries.Sample(3, 0.00, 0.05, 0.05, 3.0, true, false), // duplicate midpoint timestamp
                new PlayerSpeedSeries.Sample(4, 0.05, 0.10, 0.05, 3.2, true, false));

        PlayerAccelerationSeries.Result result = PlayerAccelerationSeries.compute(series);
        for (PlayerAccelerationSeries.Sample sample : result.samples()) {
            assertTrue(Double.isFinite(sample.accelerationMps2()));
        }
    }

    @Test
    void highIntensityDistanceIgnoresGapsAndStoppages() {
        // Two 1.0 s stretches at 6.0 m/s separated by a 5.0 s gap and an OUT_OF_PLAY stoppage -> 12.0 m total.
        List<FrameData> frames = new ArrayList<>();
        double x = 10.0;
        for (int i = 0; i <= 10; i++) {
            frames.add(frame(i + 1, i * 0.1, x + 6.0 * (i * 0.1), 30.0, GameStatus.IN_PLAY));
        }
        frames.add(frame(12, 1.1, x + 6.6, 30.0, GameStatus.OUT_OF_PLAY));
        for (int i = 0; i <= 10; i++) {
            frames.add(frame(100 + i, 6.0 + i * 0.1, 30.0 + 6.0 * (i * 0.1), 30.0, GameStatus.IN_PLAY));
        }

        double distance = highIntensityStrategy.calculate(frames, MetricParams.forHighIntensityDistance(PLAYER_ID));
        assertEquals(12.0, distance, 0.1);
    }

    @Test
    void effortContinuesAfterDiscardedSampleWithinMaxGap() {
        // 0.35 s at 4.0 m/s^2, then one impossible spike (discarded), then 0.35 s at 4.0 m/s^2 -> 1 bridged effort.
        List<PlayerSpeedSeries.Sample> series = new ArrayList<>();
        for (int i = 0; i < 7; i++) {
            double s = i * 0.05;
            series.add(new PlayerSpeedSeries.Sample(i + 1, s, s + 0.05, 0.05, 1.0 + 4.0 * (s + 0.025), i > 0, false));
        }
        // Single spike at i = 7
        series.add(new PlayerSpeedSeries.Sample(8, 0.35, 0.40, 0.05, 50.0, true, false));
        // Continue accelerating from t = 0.40 (gap across discarded samples <= 0.3 s)
        for (int i = 0; i < 7; i++) {
            double s = 0.40 + i * 0.05;
            series.add(new PlayerSpeedSeries.Sample(20 + i, s, s + 0.05, 0.05, 2.5 + 4.0 * (i * 0.05 + 0.025), i > 0, false));
        }

        AccelerationMetrics metrics = AccelerationStrategy.calculateFromSpeedSeries(series, 3.0, 3.0, 0.5, 0.3);
        assertTrue(metrics.discardedSamples() > 0);
        assertEquals(1, metrics.accelerationCount());
    }

    @Test
    void positiveSprintBaselineRemainsUnchangedAlongsideNewMetrics() {
        // Constant 8.0 m/s over 1.4 s (15 frames at 10 fps) -> analytical baseline:
        // totalDistance = 11.2 m, maxSpeed = 8.0 m/s (28.8 km/h), sprintCount = 1.
        List<FrameData> sprintFrames = new ArrayList<>();
        for (int i = 0; i < 15; i++) {
            double t = i * 0.1;
            sprintFrames.add(frame(i + 1, t, 10.0 + 8.0 * t, 30.0, GameStatus.IN_PLAY));
        }

        PlayerStats stats = new AnalyticsService().calculatePlayerStats(sprintFrames, PLAYER_ID);

        assertEquals(11.2, stats.getTotalDistance(), 1e-9);
        assertEquals(8.0, stats.getMaxSpeed(), 1e-9);
        assertEquals(28.8, stats.getMaxSpeedKmh(), 1e-9);
        assertEquals(1, stats.getSprintCount());
        assertEquals(11.2, stats.getHighIntensityDistance(), 1e-9);
        assertEquals(0.0, stats.getMaxAcceleration(), 1e-9);
        assertEquals(0.0, stats.getMaxDeceleration(), 1e-9);
        assertEquals(0, stats.getAccelerationCount());
        assertEquals(0, stats.getDecelerationCount());
    }

    @Test
    void stationaryPlayerNeverCountsEffortsEvenAtTinyPositiveThreshold() {
        List<FrameData> stationary = new ArrayList<>();
        for (int i = 0; i < 30; i++) {
            stationary.add(frame(i + 1, i * DT, 25.0, 30.0, GameStatus.IN_PLAY));
        }

        AccelerationMetrics metrics = accelerationStrategy.calculate(
                stationary, MetricParams.forAcceleration(PLAYER_ID, 1e-6, 1e-6, 0.1, 0.1));

        assertEquals(0.0, metrics.maxAcceleration(), 1e-12);
        assertEquals(0.0, metrics.maxDeceleration(), 1e-12);
        assertEquals(0, metrics.accelerationCount());
        assertEquals(0, metrics.decelerationCount());
    }
}
