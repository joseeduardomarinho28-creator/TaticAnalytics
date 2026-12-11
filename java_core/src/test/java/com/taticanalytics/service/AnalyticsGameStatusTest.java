package com.taticanalytics.service;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNull;

import java.util.List;
import java.util.Map;

import org.junit.jupiter.api.Test;

import com.taticanalytics.model.Ball;
import com.taticanalytics.model.FrameData;
import com.taticanalytics.model.GameStatus;
import com.taticanalytics.model.Player;
import com.taticanalytics.service.event.PossessionChangeEvent;
import com.taticanalytics.service.event.PossessionTimelineObserver;

class AnalyticsGameStatusTest {

    @Test
    void metricsStopAtStoppagesHalfTimeAndFrameGaps() {
        List<FrameData> frames = List.of(
                frame(1, 0.0, 10),
                frame(2, 0.5, 11),
                stoppedFrame(3, 1.0, 70, GameStatus.OUT_OF_PLAY),
                stoppedFrame(4, 1.5, 75, GameStatus.OUT_OF_PLAY),
                frame(5, 2.0, 30),
                frame(6, 2.5, 33),
                stoppedFrame(7, 3.0, 50, GameStatus.HALF_TIME),
                frame(8, 3.5, 20),
                playerFrame(9, 4.0, 21),
                frame(11, 10.0, 24),
                frame(12, 10.25, 26));
        frames.forEach(FrameData::freeze);
        AnalyticsService analytics = new AnalyticsService();
        PossessionTimelineObserver timeline = new PossessionTimelineObserver();

        var stats = analytics.calculatePlayerStats(frames, 7);
        assertEquals(7.0, stats.getTotalDistance());
        assertEquals(6.0, stats.getMaxSpeed());
        assertEquals(1.75, analytics.generatePlayerHeatmap(frames, 7, 1, 1, 105, 68).getGrid()[0][0]);
        // Default 0.3 s confirmation: frames 1-2 (0.5 s) and 5-6 (0.5 s) confirm; frames 8 (single) and 11-12 (0.25 s) do not.
        assertEquals(Map.of(7, 1.0), analytics.calculatePossessionTimePerPlayer(frames, 2.0, timeline));
        assertEquals(Map.of(1, 1.0), analytics.calculatePossessionTimePerTeam(frames));
        assertEquals(1.75, analytics.calculateBallInPlaySeconds(frames));

        var events = timeline.getEvents();
        assertEquals(List.of(2, 3, 6, 7), events.stream().map(PossessionChangeEvent::frameId).toList());
        assertNull(events.get(1).newPlayerId());
        assertNull(events.get(3).newPlayerId());

        // With confirmationSeconds = 0.0, immediate switching preserves every in-play segment including 0.25 s.
        PossessionTimelineObserver immediateTimeline = new PossessionTimelineObserver();
        assertEquals(Map.of(7, 1.25), analytics.calculatePossessionTimePerPlayer(frames, 2.0, 0.0, immediateTimeline));
        assertEquals(Map.of(1, 1.25), analytics.calculatePossessionTimePerTeam(frames, 2.0, 0.0));
        assertEquals(List.of(1, 3, 5, 7, 8, 9, 11),
                immediateTimeline.getEvents().stream().map(PossessionChangeEvent::frameId).toList());
    }

    @Test
    void countsOnlyPositiveElapsedTimeBetweenConsecutiveInPlayFrames() {
        AnalyticsService analytics = new AnalyticsService();
        List<FrameData> frames = List.of(new FrameData(1, 1.0), new FrameData(2, 1.0),
                new FrameData(3, 0.0), new FrameData(4, 0.5));

        assertEquals(0.0, analytics.calculateBallInPlaySeconds(List.of()));
        assertEquals(0.5, analytics.calculateBallInPlaySeconds(frames));
    }

    private static FrameData playerFrame(int id, double timestamp, double x) {
        FrameData frame = new FrameData(id, timestamp);
        frame.addEntity(new Player(7, x, 10.0, 1));
        return frame;
    }

    private static FrameData frame(int id, double timestamp, double x) {
        FrameData frame = playerFrame(id, timestamp, x);
        frame.addEntity(new Ball(0, x, 10.0));
        return frame;
    }

    private static FrameData stoppedFrame(int id, double timestamp, double x, GameStatus status) {
        FrameData frame = frame(id, timestamp, x);
        frame.setGameStatus(status);
        return frame;
    }
}
