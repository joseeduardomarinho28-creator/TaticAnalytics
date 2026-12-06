package com.taticanalytics.io;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.IOException;
import java.util.ArrayList;
import java.util.List;
import java.util.Set;
import java.util.stream.Collectors;
import java.util.stream.IntStream;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;
import org.junit.jupiter.params.provider.ValueSource;

import com.taticanalytics.model.Ball;
import com.taticanalytics.model.FrameData;
import com.taticanalytics.model.GameStatus;
import com.taticanalytics.model.Player;

class GameStatusClassifierTest {

    @ParameterizedTest
    @CsvSource({"true, -0.5, IN_PLAY", "true, 0.0, OUT_OF_PLAY", "false, 0.0, IN_PLAY"})
    void usesOnlyUnadjustedBallPositionsWhenEnabled(boolean enabled, double middleBallX,
                                                   GameStatus expected) throws IOException {
        String frames = IntStream.rangeClosed(1, 25).mapToObj(id -> {
            double x = id == 13 ? middleBallX : 0.0;
            return """
                    {"frame_id":%s,"timestamp":%s,"entities":[
                        {"id":0,"type":"ball","x":%s,"y":34},
                        {"id":1,"type":"player","x":20,"y":34,"team_id":1},
                        {"id":2,"type":"player","x":30,"y":34,"team_id":2}
                    ]}
                    """.formatted(id, id * 0.25, x);
        }).collect(Collectors.joining(","));

        JsonFrameParser parser = enabled ? new JsonFrameParser(true) : new JsonFrameParser();
        List<FrameData> parsed = parser.parseJsonString("{\"frames\":[" + frames + "]}");

        assertEquals(0.0, parsed.get(12).getEntities().get(0).getX());
        assertTrue(parsed.stream().allMatch(frame -> frame.getGameStatus() == expected));
    }

    @ParameterizedTest
    @ValueSource(strings = {"none", "missing ball", "frame gap", "timestamp gap", "ball id change",
            "moving ball", "nearby player", "missing team"})
    void interruptedEvidenceDoesNotConfirmStoppage(String interruption) {
        List<FrameData> frames = new ArrayList<>();
        for (int i = 1; i <= 15; i++) {
            boolean middle = i == 8;
            int id = interruption.equals("frame gap") && i >= 8 ? i + 1 : i;
            double time = i * 0.25 + (interruption.equals("timestamp gap") && i >= 8 ? 1.0 : 0.0);
            FrameData frame = new FrameData(id, time);
            if (!(middle && interruption.equals("missing ball"))) {
                int ballId = middle && interruption.equals("ball id change") ? 3 : 0;
                double y = middle && interruption.equals("moving ball") ? 35.0 : 34.0;
                frame.addEntity(new Ball(ballId, 0.0, y));
            }
            frame.addEntity(new Player(1, middle && interruption.equals("nearby player") ? 2.0 : 20.0, 34.0, 1));
            if (!(middle && interruption.equals("missing team"))) {
                frame.addEntity(new Player(2, 30.0, 34.0, 2));
            }
            frames.add(frame);
        }

        GameStatusClassifier.classify(frames, Set.of());

        GameStatus expected = interruption.equals("none") ? GameStatus.OUT_OF_PLAY : GameStatus.IN_PLAY;
        assertTrue(frames.stream().allMatch(frame -> frame.getGameStatus() == expected));
    }

    @ParameterizedTest
    @CsvSource({
        // Ball x, motion, step, count, player distance, expected status.
        "0.5,    0.3,    0.25,   13, 2.0001, OUT_OF_PLAY",
        "0.5001, 0.3,    0.25,   13, 2.0001, IN_PLAY",
        "0.5,    0.3001, 0.25,   13, 2.0001, IN_PLAY",
        "0.5,    0.3,    0.2501, 13, 2.0001, IN_PLAY",
        "0.5,    0.3,    0.2499, 13, 2.0001, IN_PLAY",
        "0.5,    0.3,    0.25,   13, 2.0,    IN_PLAY",
        "0.5,    0.3,    0.3333, 20, 2.0001, IN_PLAY"
    })
    void appliesThresholds(double ballX, double motion, double step, int count, double playerDistance,
                           GameStatus expected) {
        List<FrameData> frames = IntStream.range(0, count).mapToObj(i -> {
            // Offset timestamps expose binary rounding at the inclusive 0.25 s limit.
            double time = Math.round((0.05 + i * step) * 10000) / 10000.0;
            FrameData frame = new FrameData(i, time);
            double ballY = i % 2 == 0 ? 10.0 : 10.0 + motion;
            frame.addEntity(new Ball(0, ballX, ballY));
            frame.addEntity(new Player(1, ballX + playerDistance, ballY, 1));
            frame.addEntity(new Player(2, 30.0, 34.0, 2));
            return frame;
        }).toList();

        GameStatusClassifier.classify(frames, Set.of());
        assertTrue(frames.stream().allMatch(frame -> frame.getGameStatus() == expected));
    }

    @ParameterizedTest
    @ValueSource(booleans = {false, true})
    void requalifiesAfterInterruptionAndPreservesExplicitStatus(boolean halfTime) {
        List<FrameData> frames = IntStream.range(0, 26).mapToObj(i -> {
            FrameData frame = new FrameData(i, i * 0.25);
            if (i != 12 || halfTime) {
                frame.addEntity(new Ball(0, 0.5, 34.0));
            }
            frame.addEntity(new Player(1, 20.0, 34.0, 1));
            frame.addEntity(new Player(2, 30.0, 34.0, 2));
            return frame;
        }).toList();
        GameStatus interrupted = halfTime ? GameStatus.HALF_TIME : GameStatus.IN_PLAY;
        frames.get(12).setGameStatus(interrupted);

        GameStatusClassifier.classify(frames, Set.of());
        assertTrue(frames.subList(0, 12).stream().allMatch(frame -> frame.getGameStatus() == GameStatus.IN_PLAY));
        assertEquals(interrupted, frames.get(12).getGameStatus());
        assertTrue(frames.subList(13, 26).stream().allMatch(frame -> frame.getGameStatus() == GameStatus.OUT_OF_PLAY));
    }

    @Test
    void keepsTheBundledSampleInPlay() throws IOException {
        List<FrameData> frames = new JsonFrameParser(true).loadSampleData();
        assertEquals(30, frames.size());
        assertTrue(frames.stream().allMatch(frame -> frame.getGameStatus() == GameStatus.IN_PLAY));
    }
}
