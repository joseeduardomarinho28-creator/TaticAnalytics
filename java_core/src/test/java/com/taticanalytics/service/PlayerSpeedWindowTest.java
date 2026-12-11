package com.taticanalytics.service;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNull;

import java.util.List;
import java.util.stream.IntStream;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.EnumSource;
import org.junit.jupiter.params.provider.ValueSource;

import com.taticanalytics.model.FrameData;
import com.taticanalytics.model.GameStatus;
import com.taticanalytics.model.Player;
import com.taticanalytics.model.PlayerStats;
import com.taticanalytics.model.Referee;

class PlayerSpeedWindowTest {

    @Test
    void usesTheFirstEndFrameThatQualifiesForEachStart() {
        PlayerStats stats = stats(List.of(
                frame(1, 0, 0),
                frame(2, 0.3, 0),
                frame(3, 0.51, 1),
                frame(4, 0.75, 100),
                frame(5, 0.9, 2)));

        assertEquals(198, stats.getTotalDistance(), 1e-9);
        assertEquals(2 / 0.6, stats.getMaxSpeed(), 1e-9);
    }

    @ParameterizedTest
    @ValueSource(ints = {15, 24, 25, 30, 60})
    void derivesSpeedFromTimestampsAtDifferentFrameRates(int fps) {
        List<FrameData> frames = IntStream.rangeClosed(1, fps).mapToObj(id -> {
            double timestamp = Math.round(1000.0 * id / fps) / 1000.0;
            return frame(id, timestamp, 4 * timestamp);
        }).toList();

        assertEquals(4.0, stats(frames).getMaxSpeed(), 1e-9);
    }

    @Test
    void allowsMillisecondRoundingAndDividesByActualElapsedTime() {
        PlayerStats stats = stats(List.of(frame(1, 0.501, 0), frame(2, 1.000, 2)));

        assertEquals(2 / 0.499, stats.getMaxSpeed(), 1e-9);
    }

    @Test
    void interiorTrackingJitterIsSmoothedInDistanceAndOutsideTheOnlyCompleteWindow() {
        PlayerStats stats = stats(List.of(
                frame(1, 0, 10),
                frame(2, 0.1, 10),
                frame(3, 0.2, 14),
                frame(4, 0.3, 10),
                frame(5, 0.4, 10),
                frame(6, 0.5, 10)));

        assertEquals(0.0, stats.getMaxSpeed(), 1e-9);
        assertEquals(0.0, stats.getMaxSpeedKmh(), 1e-9);
        // Smoothed x: 10, 34/3, 34/3, 34/3, 10, 10. The raw steps would add 8 m.
        assertEquals(8.0 / 3, stats.getTotalDistance(), 1e-9);
    }

    @Test
    void twoFramesShortOfHalfASecondHaveDistanceButNoSpeed() {
        PlayerStats stats = stats(List.of(frame(1, 0.033, 10), frame(2, 0.067, 11)));

        assertEquals(1.0, stats.getTotalDistance(), 1e-9);
        assertNull(stats.getMaxSpeed());
        assertNull(stats.getMaxSpeedKmh());
    }

    @Test
    void frameGapStartsANewWindowWithNoDisplacementAcrossTheGap() {
        PlayerStats stats = stats(List.of(
                frame(1, 0, 0),
                frame(2, 0.25, 1),
                frame(4, 0.75, 60),
                frame(5, 1.25, 62)));

        assertEquals(4.0, stats.getMaxSpeed(), 1e-9);
        assertEquals(3.0, stats.getTotalDistance(), 1e-9);
    }

    @Test
    void absentPlayerBreaksTheWindowEvenWithARefereeSharingTheId() {
        FrameData missingPlayer = new FrameData(3, 0.5);
        missingPlayer.addEntity(new Referee(7, 40, 10));
        PlayerStats stats = stats(List.of(
                frame(1, 0, 0), frame(2, 0.25, 1), missingPlayer,
                frame(4, 0.75, 60), frame(5, 1.0, 61)));

        assertNull(stats.getMaxSpeed());
        assertEquals(2.0, stats.getTotalDistance(), 1e-9);
    }

    @ParameterizedTest
    @EnumSource(value = GameStatus.class, names = {"OUT_OF_PLAY", "HALF_TIME"})
    void stoppagesBreakTheWindow(GameStatus status) {
        FrameData excluded = frame(3, 0.5, 40);
        excluded.setGameStatus(status);
        PlayerStats stats = stats(List.of(
                frame(1, 0, 0), frame(2, 0.25, 1), excluded,
                frame(4, 0.75, 60), frame(5, 1.0, 61)));

        assertNull(stats.getMaxSpeed());
        assertEquals(2.0, stats.getTotalDistance(), 1e-9);
    }

    private static PlayerStats stats(List<FrameData> frames) {
        return new AnalyticsService().calculatePlayerStats(frames, 7);
    }

    private static FrameData frame(int id, double timestamp, double x) {
        FrameData frame = new FrameData(id, timestamp);
        frame.addEntity(new Player(7, x, 10, 1));
        return frame;
    }
}
