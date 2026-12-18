package com.taticanalytics.service.strategy;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.IOException;
import java.util.ArrayList;
import java.util.List;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.EnumSource;

import com.taticanalytics.io.JsonFrameParser;
import com.taticanalytics.model.FrameData;
import com.taticanalytics.model.GameStatus;
import com.taticanalytics.model.Player;
import com.taticanalytics.model.PlayerStats;
import com.taticanalytics.model.Referee;
import com.taticanalytics.service.AnalyticsService;

class SprintStrategyTest {

    private static final int PLAYER_ID = 7;

    @Test
    void countsSprintWhenExactlyAtThresholdForExactMinDuration() {
        // 11 frames at 10 fps -> 10 intervals of 0.1 s = 1.0 s at exactly 7.0 m/s.
        List<FrameData> frames = constantSpeedFrames(1, 0.0, 0.1, 11, 0.0, 7.0);

        assertEquals(1, new AnalyticsService().calculateSprintCount(frames, PLAYER_ID));
    }

    @Test
    void doesNotCountWhenJustUnderSpeedThreshold() {
        // 2.0 s at 6.999 m/s (just under 7.0 m/s).
        List<FrameData> frames = constantSpeedFrames(1, 0.0, 0.1, 21, 0.0, 6.999);

        assertEquals(0, new AnalyticsService().calculateSprintCount(frames, PLAYER_ID));
    }

    @Test
    void doesNotCountWhenJustUnderMinDuration() {
        // 0.9 s at 8.0 m/s (just under 1.0 s).
        List<FrameData> frames = constantSpeedFrames(1, 0.0, 0.1, 10, 0.0, 8.0);

        assertEquals(0, new AnalyticsService().calculateSprintCount(frames, PLAYER_ID));
    }

    @Test
    void mergesSegmentsAcrossShortMissingFrameGapWithoutCountingGapTime() {
        // Segment 1: 0.0..0.5 s (0.5 s measured at 8 m/s)
        // Missing frames: 0.5..0.9 s (0.4 s gap <= 0.5 s default maxGap)
        // Segment 2: 0.9..1.4 s (0.5 s measured at 8 m/s)
        // Total measured = 1.0 s -> 1 sprint.
        List<FrameData> frames = new ArrayList<>();
        frames.addAll(constantSpeedFrames(1, 0.0, 0.1, 6, 0.0, 8.0));
        frames.addAll(constantSpeedFrames(10, 0.9, 0.1, 6, 10.0, 8.0));

        assertEquals(1, new AnalyticsService().calculateSprintCount(frames, PLAYER_ID));
    }

    @Test
    void doesNotCountUnmeasuredGapTimeTowardMinDuration() {
        // Segment 1: 0.4 s measured + 0.4 s gap + Segment 2: 0.4 s measured.
        // Wall-clock span is 1.2 s, but measured time is only 0.8 s (< 1.0 s) -> 0 sprints.
        List<FrameData> frames = new ArrayList<>();
        frames.addAll(constantSpeedFrames(1, 0.0, 0.1, 5, 0.0, 8.0));
        frames.addAll(constantSpeedFrames(9, 0.8, 0.1, 5, 10.0, 8.0));

        assertEquals(0, new AnalyticsService().calculateSprintCount(frames, PLAYER_ID));
    }

    @Test
    void separatesSprintsWhenMissingFrameGapExceedsLimit() {
        // Segment 1: 1.0 s measured at 8 m/s
        // Missing frames: 0.6 s gap (> 0.5 s default maxGap)
        // Segment 2: 1.0 s measured at 8 m/s -> 2 distinct sprints.
        List<FrameData> frames = new ArrayList<>();
        frames.addAll(constantSpeedFrames(1, 0.0, 0.1, 11, 0.0, 8.0));
        frames.addAll(constantSpeedFrames(17, 1.6, 0.1, 11, 20.0, 8.0));

        assertEquals(2, new AnalyticsService().calculateSprintCount(frames, PLAYER_ID));
    }

    @Test
    void doesNotMergeSubThresholdDurationSegmentsWhenGapExceedsLimit() {
        // 0.6 s measured + 0.6 s gap + 0.6 s measured -> neither reaches 1.0 s -> 0 sprints.
        List<FrameData> frames = new ArrayList<>();
        frames.addAll(constantSpeedFrames(1, 0.0, 0.1, 7, 0.0, 8.0));
        frames.addAll(constantSpeedFrames(13, 1.2, 0.1, 7, 20.0, 8.0));

        assertEquals(0, new AnalyticsService().calculateSprintCount(frames, PLAYER_ID));
    }

    @Test
    void mergesSegmentsAcrossBriefDipBelowThreshold() {
        // 0.7 s at 9 m/s, 0.2 s dip at 2 m/s (<= 0.5 s), 0.7 s at 9 m/s -> 1 merged sprint.
        List<FrameData> frames = new ArrayList<>();
        double x = 0.0;
        double t = 0.0;
        int id = 1;
        frames.add(frame(id++, t, x));
        for (int i = 0; i < 7; i++) {
            t += 0.1;
            x += 0.9;
            frames.add(frame(id++, t, x));
        }
        for (int i = 0; i < 2; i++) {
            t += 0.1;
            x += 0.2;
            frames.add(frame(id++, t, x));
        }
        for (int i = 0; i < 7; i++) {
            t += 0.1;
            x += 0.9;
            frames.add(frame(id++, t, x));
        }

        assertEquals(1, new AnalyticsService().calculateSprintCount(frames, PLAYER_ID));
    }

    @Test
    void zeroMaxGapPreventsMergingAcrossAnyGap() {
        // 0.6 s + 0.1 s missing gap + 0.6 s with maxGap = 0.0 -> 0 sprints.
        List<FrameData> frames = new ArrayList<>();
        frames.addAll(constantSpeedFrames(1, 0.0, 0.1, 7, 0.0, 8.0));
        frames.addAll(constantSpeedFrames(9, 0.7, 0.1, 7, 10.0, 8.0));

        assertEquals(0, new AnalyticsService().calculateSprintCount(frames, PLAYER_ID, 7.0, 1.0, 0.0));
    }

    @ParameterizedTest
    @EnumSource(value = GameStatus.class, names = {"OUT_OF_PLAY", "HALF_TIME"})
    void stoppageBreaksSprintEvenWhenShorterThanMaxGap(GameStatus status) {
        // 0.6 s + 0.1 s stoppage + 0.6 s -> stoppage breaks effort -> 0 sprints.
        List<FrameData> frames = new ArrayList<>();
        frames.addAll(constantSpeedFrames(1, 0.0, 0.1, 7, 0.0, 8.0));
        FrameData stop = frame(8, 0.7, 10.0);
        stop.setGameStatus(status);
        frames.add(stop);
        frames.addAll(constantSpeedFrames(9, 0.8, 0.1, 7, 10.0, 8.0));

        assertEquals(0, new AnalyticsService().calculateSprintCount(frames, PLAYER_ID));
    }

    @Test
    void ignoresOtherEntityTypesSharingPlayerId() {
        List<FrameData> frames = new ArrayList<>();
        for (int i = 0; i <= 12; i++) {
            FrameData frame = new FrameData(i + 1, i * 0.1);
            frame.addEntity(new Referee(PLAYER_ID, i * 0.8, 10.0));
            frames.add(frame);
        }

        assertEquals(0, new AnalyticsService().calculateSprintCount(frames, PLAYER_ID));
    }

    @Test
    void speedSeriesIsReusableWithoutSecondSmoothingPass() {
        List<FrameData> frames = constantSpeedFrames(1, 0.0, 0.1, 15, 0.0, 7.5);
        List<PlayerSpeedSeries.Sample> series = PlayerSpeedSeries.compute(frames, PLAYER_ID);

        assertEquals(14, series.size());
        assertFalse(series.get(0).contiguousWithPrevious());
        assertTrue(series.get(1).contiguousWithPrevious());
        assertEquals(7.5, series.get(5).speedMetersPerSecond(), 1e-9);
        assertEquals(1, SprintStrategy.countSprints(series, 7.0, 1.0, 0.5));
    }

    @Test
    void rejectsInvalidSprintParameters() {
        List<FrameData> frames = List.of();
        AnalyticsService service = new AnalyticsService();
        assertThrows(IllegalArgumentException.class, () -> service.calculateSprintCount(frames, PLAYER_ID, 0.0, 1.0, 0.5));
        assertThrows(IllegalArgumentException.class, () -> service.calculateSprintCount(frames, PLAYER_ID, 7.0, 0.0, 0.5));
        assertThrows(IllegalArgumentException.class, () -> service.calculateSprintCount(frames, PLAYER_ID, 7.0, 1.0, -0.1));
    }

    @Test
    void existingMaxSpeedAndDistanceValuesRemainUnchanged() throws IOException {
        List<FrameData> sampleFrames = new JsonFrameParser().loadSampleData();
        DistanceSpeedStrategy distanceSpeed = new DistanceSpeedStrategy();
        AnalyticsService service = new AnalyticsService();

        for (int playerId : List.of(1, 5)) {
            PlayerStats direct = distanceSpeed.calculate(sampleFrames, MetricParams.forPlayer(playerId));
            PlayerStats combined = service.calculatePlayerStats(sampleFrames, playerId);

            assertEquals(direct.getTotalDistance(), combined.getTotalDistance(), 1e-12);
            assertEquals(direct.getMaxSpeed(), combined.getMaxSpeed());
            assertEquals(direct.getMaxSpeedKmh(), combined.getMaxSpeedKmh());
        }

        // Also verify on a synthetic sprint sequence with a 0.5 s sustained window.
        List<FrameData> sprintFrames = constantSpeedFrames(1, 0.0, 0.1, 15, 0.0, 8.0);
        PlayerStats direct = distanceSpeed.calculate(sprintFrames, MetricParams.forPlayer(PLAYER_ID));
        PlayerStats combined = service.calculatePlayerStats(sprintFrames, PLAYER_ID);
        assertEquals(direct.getTotalDistance(), combined.getTotalDistance(), 1e-12);
        assertEquals(direct.getMaxSpeed(), combined.getMaxSpeed(), 1e-12);
        assertEquals(1, combined.getSprintCount());
    }

    private static List<FrameData> constantSpeedFrames(
            int startId, double startTime, double dt, int count, double startX, double speedMps) {
        List<FrameData> frames = new ArrayList<>(count);
        for (int i = 0; i < count; i++) {
            double t = startTime + i * dt;
            double x = startX + speedMps * (i * dt);
            frames.add(frame(startId + i, t, x));
        }
        return frames;
    }

    private static FrameData frame(int id, double timestamp, double x) {
        FrameData frame = new FrameData(id, timestamp);
        frame.addEntity(new Player(PLAYER_ID, x, 10.0, 1));
        return frame;
    }
}
