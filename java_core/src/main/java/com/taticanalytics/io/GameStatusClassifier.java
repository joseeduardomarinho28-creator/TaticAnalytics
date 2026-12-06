package com.taticanalytics.io;

import java.util.ArrayList;
import java.util.List;
import java.util.Set;

import com.taticanalytics.model.Ball;
import com.taticanalytics.model.Entity;
import com.taticanalytics.model.FrameData;
import com.taticanalytics.model.GameStatus;
import com.taticanalytics.model.Player;
import com.taticanalytics.util.MatchConstants;

/** Infers stoppages from sanitized observations before the parser returns the frames. */
final class GameStatusClassifier {

    private static final double BOUNDARY_DISTANCE_METERS = 0.5;
    private static final double STATIONARY_RADIUS_METERS = 0.3;
    private static final double MIN_STOPPAGE_SECONDS = 3.0;
    private static final double MAX_OBSERVATION_GAP_SECONDS = 0.25;
    private static final double ROUNDING_TOLERANCE = 1e-9;

    private GameStatusClassifier() {}

    static void classify(List<FrameData> frames, Set<FrameData> framesWithAdjustedBall) {
        List<FrameData> pending = new ArrayList<>();
        FrameData previous = null;
        double firstTimestamp = 0.0;
        Ball firstBall = null;
        for (FrameData frame : frames) {
            Ball ball = framesWithAdjustedBall.contains(frame) ? null : findStoppageCandidate(frame);
            if (ball == null) {
                firstBall = null;
                pending.clear();
                continue;
            }

            if (firstBall == null || !isContinuous(previous, frame)
                    || ball.getId() != firstBall.getId()
                    || Math.hypot(ball.getX() - firstBall.getX(), ball.getY() - firstBall.getY())
                            > STATIONARY_RADIUS_METERS + ROUNDING_TOLERANCE) {
                firstBall = ball;
                firstTimestamp = frame.getTimestamp();
                pending.clear();
            }
            previous = frame;

            if (frame.getTimestamp() - firstTimestamp >= MIN_STOPPAGE_SECONDS) {
                // Once confirmed, include the observations that established the stoppage.
                for (FrameData candidate : pending) {
                    candidate.setGameStatus(GameStatus.OUT_OF_PLAY);
                }
                pending.clear();
                frame.setGameStatus(GameStatus.OUT_OF_PLAY);
            } else {
                pending.add(frame);
            }
        }
    }

    private static boolean isContinuous(FrameData previous, FrameData current) {
        double seconds = current.getTimestamp() - previous.getTimestamp();
        return (long) current.getFrameId() - previous.getFrameId() == 1
                && seconds > 0.0 && seconds <= MAX_OBSERVATION_GAP_SECONDS + ROUNDING_TOLERANCE;
    }

    private static Ball findStoppageCandidate(FrameData frame) {
        if (frame.getGameStatus() != GameStatus.IN_PLAY) {
            return null;
        }
        Ball ball = null;
        for (Entity entity : frame.getEntities()) {
            if (entity instanceof Ball observedBall) {
                ball = observedBall;
                break;
            }
        }
        if (ball == null || Math.min(Math.min(ball.getX(), MatchConstants.FIELD_LENGTH - ball.getX()),
                Math.min(ball.getY(), MatchConstants.FIELD_WIDTH - ball.getY())) > BOUNDARY_DISTANCE_METERS) {
            return null;
        }

        boolean teamOneVisible = false;
        boolean teamTwoVisible = false;
        for (Entity entity : frame.getEntities()) {
            if (entity instanceof Player player) {
                if (Math.hypot(player.getX() - ball.getX(), player.getY() - ball.getY())
                        <= MatchConstants.BALL_CONTROL_RADIUS) {
                    return null;
                }
                teamOneVisible |= player.getTeamId() == 1;
                teamTwoVisible |= player.getTeamId() == 2;
            }
        }
        return teamOneVisible && teamTwoVisible ? ball : null;
    }
}
