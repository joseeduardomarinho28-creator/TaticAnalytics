package com.taticanalytics.service.strategy;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.Random;

import org.junit.jupiter.api.Test;

import com.taticanalytics.model.Ball;
import com.taticanalytics.model.FrameData;
import com.taticanalytics.model.Player;
import com.taticanalytics.service.AnalyticsService;
import com.taticanalytics.util.MatchConstants;

// TA-128: the totals reported after each frame must be exactly what the core returns for that prefix.
class PossessionRunningTotalsTest {

    @Test
    void totalsAfterEachFrameEqualTheCalculationOfThatPrefix() {
        List<FrameData> frames = match(new Random(128), 1500);
        List<Map<Integer, Double>> totals = new ArrayList<>();

        Map<Integer, Double> result = PossessionStrategy.perTeam().calculate(
                frames,
                MetricParams.forPossession(
                        MatchConstants.BALL_CONTROL_RADIUS, MatchConstants.POSSESSION_CONFIRMATION_SECONDS),
                null,
                (frame, seconds) -> totals.add(Map.copyOf(seconds)));

        AnalyticsService analytics = new AnalyticsService();
        assertEquals(frames.size(), totals.size());
        for (int i = 0; i < frames.size(); i++) {
            assertEquals(analytics.calculatePossessionTimePerTeam(frames.subList(0, i + 1)), totals.get(i),
                    "frame " + frames.get(i).getFrameId());
        }
        assertEquals(result, totals.get(totals.size() - 1));
        assertTrue(result.getOrDefault(1, 0.0) > 1.0 && result.getOrDefault(2, 0.0) > 1.0,
                "the sequence must exercise both teams: " + result);
    }

    // Runs of a ball with one team, loose or missing, with some skipped frame numbers.
    private static List<FrameData> match(Random random, int length) {
        List<FrameData> frames = new ArrayList<>();
        int frameId = 0;
        int state = 0;
        int remaining = 0;
        for (int i = 0; i < length; i++) {
            if (remaining-- == 0) {
                state = random.nextInt(4);
                remaining = 1 + random.nextInt(25);
            }
            frameId += random.nextInt(100) == 0 ? 2 : 1;
            FrameData frame = new FrameData(frameId, frameId / 30.0);
            frame.addEntity(new Player(1, 10, 10, 1));
            frame.addEntity(new Player(2, 30, 10, 2));
            if (state != 3) {
                frame.addEntity(new Ball(0, state == 0 ? 10 : state == 1 ? 30 : 60, 10));
            }
            frames.add(frame);
        }
        return frames;
    }
}
