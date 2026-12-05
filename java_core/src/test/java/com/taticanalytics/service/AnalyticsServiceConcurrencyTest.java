package com.taticanalytics.service;

import com.taticanalytics.model.Ball;
import com.taticanalytics.model.FrameData;
import com.taticanalytics.model.HeatmapGrid;
import com.taticanalytics.model.Player;
import com.taticanalytics.service.event.PossessionChangeEvent;
import com.taticanalytics.service.event.PossessionTimelineObserver;
import com.taticanalytics.util.MatchConstants;
import org.junit.jupiter.api.Test;

import java.util.AbstractList;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

class AnalyticsServiceConcurrencyTest {
    private static final int TIMEOUT_SECONDS = 10;

    @Test
    void keepsPossessionTimelinesLocalToEachCalculation() throws Exception {
        AnalyticsService service = new AnalyticsService();
        List<FrameData> firstMatch = match(3, 1.0);
        List<FrameData> secondMatch = match(7, 2.0);
        PossessionTimelineObserver firstTimeline = new PossessionTimelineObserver();
        PossessionTimelineObserver secondTimeline = new PossessionTimelineObserver();
        CountDownLatch firstEvent = new CountDownLatch(1);
        CountDownLatch releaseFirst = new CountDownLatch(1);
        ExecutorService worker = Executors.newSingleThreadExecutor();

        try {
            Future<Map<Integer, Double>> first = worker.submit(() -> service.calculatePossessionTimePerPlayer(
                    firstMatch, MatchConstants.BALL_CONTROL_RADIUS, event -> {
                        firstTimeline.onPossessionChange(event);
                        firstEvent.countDown();
                        awaitRelease(releaseFirst);
                    }));
            assertTrue(firstEvent.await(TIMEOUT_SECONDS, TimeUnit.SECONDS));

            assertEquals(Map.of(7, 2.0), service.calculatePossessionTimePerPlayer(
                    secondMatch, MatchConstants.BALL_CONTROL_RADIUS, secondTimeline));
            assertEquals(Map.of(7, 2.0), service.calculatePossessionTimePerPlayer(secondMatch));
            releaseFirst.countDown();
            assertEquals(Map.of(3, 1.0), first.get(TIMEOUT_SECONDS, TimeUnit.SECONDS));

            assertEquals(List.of(new PossessionChangeEvent(1, 0.0, null, 3, 1)), firstTimeline.getEvents());
            assertEquals(List.of(new PossessionChangeEvent(1, 0.0, null, 7, 1)), secondTimeline.getEvents());
        } finally {
            releaseFirst.countDown();
            worker.shutdownNow();
        }
    }

    @Test
    void keepsInterleavedHeatmapsAndTheirReturnedMatricesIsolated() throws Exception {
        AnalyticsService service = new AnalyticsService();
        List<FrameData> frames = List.of(frame(1, 0.0, 3), frame(2, 1.0, 3), frame(3, 3.0, 3));
        CountDownLatch firstHalfDone = new CountDownLatch(1);
        CountDownLatch releaseFirst = new CountDownLatch(1);
        // Stops the first calculation after it has already written to its grid.
        List<FrameData> pausingFrames = new AbstractList<>() {
            @Override
            public FrameData get(int index) {
                if (index == 2) {
                    firstHalfDone.countDown();
                    awaitRelease(releaseFirst);
                }
                return frames.get(index);
            }

            @Override
            public int size() {
                return frames.size();
            }
        };
        ExecutorService worker = Executors.newSingleThreadExecutor();

        try {
            Future<HeatmapGrid> pending = worker.submit(
                    () -> service.generatePlayerHeatmap(pausingFrames, 3, 1, 1, 105, 68));
            assertTrue(firstHalfDone.await(TIMEOUT_SECONDS, TimeUnit.SECONDS));
            HeatmapGrid second = service.generatePlayerHeatmap(frames, 3, 1, 1, 105, 68);
            releaseFirst.countDown();
            HeatmapGrid first = pending.get(TIMEOUT_SECONDS, TimeUnit.SECONDS);

            assertEquals(3.0, first.getGrid()[0][0]);
            assertEquals(3.0, second.getGrid()[0][0]);
            first.getGrid()[0][0] = 99.0;
            assertEquals(3.0, first.getGrid()[0][0]);
            first.addTime(10, 10, 3.0);
            assertEquals(6.0, first.getGrid()[0][0]);
            assertEquals(3.0, second.getGrid()[0][0]);
        } finally {
            releaseFirst.countDown();
            worker.shutdownNow();
        }
    }

    private static List<FrameData> match(int playerId, double duration) {
        return List.of(frame(1, 0.0, playerId), frame(2, duration, playerId));
    }

    private static FrameData frame(int id, double time, int playerId) {
        FrameData frame = new FrameData(id, time);
        frame.addEntity(new Player(playerId, 10, 10, 1));
        frame.addEntity(new Ball(0, 10, 10));
        return frame;
    }

    private static void awaitRelease(CountDownLatch release) {
        try {
            assertTrue(release.await(TIMEOUT_SECONDS, TimeUnit.SECONDS), "First calculation was not released");
        } catch (InterruptedException ex) {
            Thread.currentThread().interrupt();
            throw new AssertionError("First calculation interrupted", ex);
        }
    }
}
