package com.taticanalytics.service;

import static org.junit.jupiter.api.Assertions.assertEquals;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.stream.IntStream;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;

import com.taticanalytics.model.Ball;
import com.taticanalytics.model.FrameData;
import com.taticanalytics.model.GameStatus;
import com.taticanalytics.model.Player;
import com.taticanalytics.model.PlayerStats;

/** TA-133: distance uses positions smoothed over 0.2 s; the other metrics use observed positions. */
class PlayerDistanceSmoothingTest {

    private final AnalyticsService service = new AnalyticsService();

    // A single 1 m spike is spread over the window: it rises 1/n and falls 1/n, instead of 1 m each way.
    @ParameterizedTest
    @CsvSource({"5, 1", "15, 3", "25, 5", "30, 7", "60, 13"})
    void windowFollowsTimestampsAtDifferentFrameRates(int fps, int samples) {
        List<FrameData> frames = IntStream.rangeClosed(1, 41)
                .mapToObj(id -> frame(id, Math.round(1000.0 * id / fps) / 1000.0, id == 21 ? 11 : 10))
                .toList();

        assertEquals(2.0 / samples, distance(frames), 1e-9);
    }

    @Test
    void windowShrinksSymmetricallyAtTheEdges() {
        List<FrameData> frames = path(0, 0, 3, 0, 0, 0, 0, 0);

        // Frame centers use 1, 3, 5, 7, 7, 5, 3, 1 samples: x = 0, 1, 3/5, 3/7, 3/7, 0, 0, 0.
        assertEquals(2.0, distance(frames), 1e-9);
    }

    @Test
    void straightMovementKeepsItsLength() {
        assertEquals(9.0, distance(path(0, 1, 2, 3, 4, 5, 6, 7, 8, 9)), 1e-9);
    }

    @Test
    void frameGapIsNotCrossedBySmoothingOrDistance() {
        List<FrameData> frames = path(0, 1, 2);
        for (int id = 5; id <= 7; id++) {
            frames.add(frame(id, id / 30.0, 50 + id));
        }

        assertEquals(4.0, distance(frames), 1e-9);
    }

    @Test
    void stoppageIsNotCrossedBySmoothingOrDistance() {
        List<FrameData> frames = path(0, 1, 2, 90, 10, 11, 12);
        frames.get(3).setGameStatus(GameStatus.OUT_OF_PLAY);

        assertEquals(4.0, distance(frames), 1e-9);
    }

    @Test
    void repeatedTimestampsKeepObservedPositions() {
        List<FrameData> frames = List.of(frame(1, 0, 0), frame(2, 0, 1), frame(3, 0, 0));

        assertEquals(2.0, distance(frames), 1e-9);
    }

    @Test
    void repeatedIdInOneFrameStartsANewStretch() {
        List<FrameData> frames = path(0, 1, 2);
        frames.get(1).addEntity(new Player(7, 50, 10, 1));

        // One step from 0 to 1 m, then a new stretch from 50 to 2 m. The jump between them is not added.
        assertEquals(49.0, distance(frames), 1e-9);
    }

    @Test
    void maximumSpeedUsesObservedPositions() {
        // The window from frame 0 to 15 ends on a spike. Smoothed positions would give about 1.43 m/s.
        List<FrameData> frames = IntStream.rangeClosed(0, 17)
                .mapToObj(id -> frame(id, id / 30.0, id == 15 ? 5 : 0))
                .toList();

        PlayerStats stats = service.calculatePlayerStats(frames, 7);

        assertEquals(10.0, stats.getMaxSpeed(), 1e-9);
        assertEquals(10.0 / 3, stats.getTotalDistance(), 1e-9);
    }

    @Test
    void heatmapAndPossessionUseObservedPositions() {
        // The player trembles across x = 52.5 m (heatmap cell border) and across the 2 m ball radius.
        // A 0.2 s average would keep every interior position on one side.
        List<FrameData> frames = path(52, 53, 52, 53, 52, 53, 52, 53, 52);
        frames.forEach(frame -> frame.addEntity(new Ball(1, 50, 10)));

        double[][] grid = service.generatePlayerHeatmap(frames, 7, 1, 2, 105, 68).getGrid();
        Map<Integer, Double> possession = service.calculatePossessionTimePerPlayer(frames, 2.5, 0.0);

        assertEquals(4 / 30.0, grid[0][0], 1e-9);
        assertEquals(4 / 30.0, grid[0][1], 1e-9);
        assertEquals(4 / 30.0, possession.get(7), 1e-9);
    }

    private double distance(List<FrameData> frames) {
        return service.calculatePlayerStats(frames, 7).getTotalDistance();
    }

    // Consecutive frames at 30 fps.
    private static List<FrameData> path(double... xs) {
        List<FrameData> frames = new ArrayList<>();
        for (int i = 0; i < xs.length; i++) {
            frames.add(frame(i + 1, (i + 1) / 30.0, xs[i]));
        }
        return frames;
    }

    private static FrameData frame(int id, double timestamp, double x) {
        FrameData frame = new FrameData(id, timestamp);
        frame.addEntity(new Player(7, x, 10, 1));
        return frame;
    }
}
