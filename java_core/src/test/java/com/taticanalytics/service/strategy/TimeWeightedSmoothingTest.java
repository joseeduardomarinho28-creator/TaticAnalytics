package com.taticanalytics.service.strategy;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.util.ArrayList;
import java.util.List;

import org.junit.jupiter.api.Test;

import com.taticanalytics.model.FrameData;
import com.taticanalytics.model.GameStatus;
import com.taticanalytics.model.Player;
import com.taticanalytics.service.AnalyticsService;

class TimeWeightedSmoothingTest {

    @Test
    void preservesConstantVelocityAtIrregularTimestampsIncludingEdges() {
        var frames = List.of(frame(1, 0, 0), frame(2, 0.01, 0.07), frame(3, 0.1, 0.7));

        var samples = PlayerSpeedSeries.compute(frames, 1, true);
        assertEquals(2, samples.size());
        for (var sample : samples) {
            assertEquals(7.0, sample.speedMetersPerSecond(), 1e-12);
        }
        assertEquals(0.7, new AnalyticsService(true).calculatePlayerStats(frames, 1).getTotalDistance(), 1e-12);
    }

    @Test
    void uniformRatesIncludingRoundedTimestampsUseTheSameArithmetic() {
        for (int fps : List.of(25, 30, 60, 500)) {
            List<FrameData> frames = new ArrayList<>();
            for (int i = 0; i < 240; i++) {
                double time = Math.round(i * 1000.0 / fps) / 1000.0;
                frames.add(frame(i + 1, time, 7 * time + 0.5 * time * time + 0.05 * Math.sin(i)));
            }
            assertEquals(PlayerSpeedSeries.compute(frames, 1), PlayerSpeedSeries.compute(frames, 1, true));
            var baseline = new AnalyticsService().calculatePlayerStats(frames, 1);
            var weighted = new AnalyticsService(true).calculatePlayerStats(frames, 1);
            assertEquals(baseline.getTotalDistance(), weighted.getTotalDistance());
            assertEquals(baseline.getMaxSpeed(), weighted.getMaxSpeed());
            assertEquals(baseline.getSprintCount(), weighted.getSprintCount());
            assertEquals(baseline.getMaxAcceleration(), weighted.getMaxAcceleration());
            assertEquals(baseline.getMaxDeceleration(), weighted.getMaxDeceleration());
            assertEquals(baseline.getAccelerationCount(), weighted.getAccelerationCount());
            assertEquals(baseline.getDecelerationCount(), weighted.getDecelerationCount());
            assertEquals(baseline.getDiscardedAccelerationSamples(), weighted.getDiscardedAccelerationSamples());
            assertTrue(baseline.getHighIntensityDistance() > 0.0);
            assertEquals(baseline.getHighIntensityDistance(), weighted.getHighIntensityDistance());
        }
    }

    @Test
    void gapsAndInvalidTimestampsKeepTheRunsSeparate() {
        FrameData stopped = frame(10, 0.24, 100.56);
        stopped.setGameStatus(GameStatus.OUT_OF_PLAY);
        var frames = List.of(
                frame(1, 0, 0), frame(2, 0.01, 0.07), frame(3, 0.1, 0.7),
                frame(5, 0.11, 100), frame(6, 0.13, 100.14), frame(7, 0.2, 100.63),
                frame(8, 0.2, 100.28), frame(9, 0.21, 100.35), stopped,
                frame(11, 0.25, 0), frame(12, 0.26, 0.07));

        var samples = PlayerSpeedSeries.compute(frames, 1, true);
        assertEquals(List.of(2, 3, 6, 7, 9, 12),
                samples.stream().map(PlayerSpeedSeries.Sample::frameId).toList());
        for (var sample : samples) {
            assertEquals(7.0, sample.speedMetersPerSecond(), 1e-10);
        }
        assertFalse(samples.get(2).contiguousWithPrevious());
        assertFalse(samples.get(4).contiguousWithPrevious());
        assertTrue(samples.get(5).afterStoppage());
    }

    @Test
    void temporalGapBetweenConsecutiveFramesLimitsTheSmoothingWindow() {
        var frames = List.of(
                frame(1, 0, 0), frame(2, 0.01, 0.5), frame(3, 0.08, 0.7),
                frame(4, 0.35, 2.0), frame(5, 0.37, 2.1), frame(6, 0.43, 2.6));

        var samples = PlayerSpeedSeries.compute(frames, 1, true);
        var acrossGap = samples.get(2);
        assertEquals(4, acrossGap.frameId());
        assertTrue(acrossGap.durationSeconds() > 0.2);
        assertEquals((2.0 - 0.7) / (0.35 - 0.08), acrossGap.speedMetersPerSecond(), 1e-12);
    }

    @Test
    void nonFiniteTimestampsBreakTheSpeedSeries() {
        for (double invalid : List.of(Double.NaN, Double.POSITIVE_INFINITY, Double.NEGATIVE_INFINITY)) {
            var frames = List.of(
                    frame(1, 0, 0), frame(2, 0.01, 0.07), frame(3, 0.1, 0.7),
                    frame(4, invalid, 50),
                    frame(5, 0.12, 1), frame(6, 0.14, 1.14), frame(7, 0.21, 1.63));

            assertTwoConstantSpeedRuns(frames);
        }
    }

    @Test
    void nonFiniteCoordinatesBreakBothWeightedMetrics() {
        for (double invalid : List.of(Double.NaN, Double.POSITIVE_INFINITY, Double.NEGATIVE_INFINITY)) {
            for (FrameData invalidFrame : List.of(frame(4, 0.11, invalid), frame(4, 0.11, 50, invalid))) {
                var frames = List.of(
                        frame(1, 0, 0), frame(2, 0.01, 0.07), frame(3, 0.1, 0.7),
                        invalidFrame,
                        frame(5, 0.12, 1), frame(6, 0.14, 1.14), frame(7, 0.21, 1.63));

                assertTwoConstantSpeedRuns(frames);
                assertEquals(1.33, new AnalyticsService(true).calculatePlayerStats(frames, 1).getTotalDistance(), 1e-12);
            }
        }
    }

    @Test
    void invalidCoordinateCannotPoisonTheWeightedIntegralOfTheNextRun() {
        double[] timestamps = {0, 0.01, 0.1, 0.11, 0.12, 0.14, 0.21};
        double[] x = {0, 0.07, 0.7, Double.NaN, 1, 1.14, 1.63};
        double[] y = {10, 10, 10, Double.POSITIVE_INFINITY, 10, 10, 10};
        var positions = TimeWeightedSmoothing.compute(timestamps.length, i -> timestamps[i], i -> x[i], i -> y[i]);
        assertEquals(1.14, positions[5].x(), 1e-12);
        assertEquals(10.0, positions[5].y(), 1e-12);
    }

    private static void assertTwoConstantSpeedRuns(List<FrameData> frames) {
        var samples = PlayerSpeedSeries.compute(frames, 1, true);
        assertEquals(List.of(2, 3, 6, 7), samples.stream().map(PlayerSpeedSeries.Sample::frameId).toList());
        assertFalse(samples.get(2).contiguousWithPrevious());
        for (var sample : samples) {
            assertEquals(7.0, sample.speedMetersPerSecond(), 1e-10);
        }
    }

    private static FrameData frame(int id, double time, double x) {
        return frame(id, time, x, 10);
    }

    private static FrameData frame(int id, double time, double x, double y) {
        FrameData frame = new FrameData(id, time);
        frame.setGameStatus(GameStatus.IN_PLAY);
        frame.addEntity(new Player(1, x, y, 1));
        return frame;
    }
}
