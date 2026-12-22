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
                frames.add(frame(i + 1, time, i * 0.25 + Math.sin(i)));
            }
            assertEquals(PlayerSpeedSeries.compute(frames, 1), PlayerSpeedSeries.compute(frames, 1, true));
            var baseline = new AnalyticsService().calculatePlayerStats(frames, 1);
            var weighted = new AnalyticsService(true).calculatePlayerStats(frames, 1);
            assertEquals(baseline.getTotalDistance(), weighted.getTotalDistance());
            assertEquals(baseline.getMaxSpeed(), weighted.getMaxSpeed());
            assertEquals(baseline.getSprintCount(), weighted.getSprintCount());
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

    private static FrameData frame(int id, double time, double x) {
        FrameData frame = new FrameData(id, time);
        frame.setGameStatus(GameStatus.IN_PLAY);
        frame.addEntity(new Player(1, x, 10, 1));
        return frame;
    }
}
