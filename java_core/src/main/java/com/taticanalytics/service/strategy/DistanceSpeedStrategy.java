package com.taticanalytics.service.strategy;

import java.util.ArrayDeque;
import java.util.Deque;
import java.util.List;

import com.taticanalytics.model.Entity;
import com.taticanalytics.model.FrameData;
import com.taticanalytics.model.GameStatus;
import com.taticanalytics.model.Player;
import com.taticanalytics.model.PlayerStats;

public class DistanceSpeedStrategy implements MetricCalculationStrategy<PlayerStats> {

    private static final double SPEED_WINDOW_SECONDS = 0.5;
    // The exporter rounds each endpoint to milliseconds. A difference can lose up to 1 ms.
    private static final double TIMESTAMP_TOLERANCE_SECONDS = 0.001 + 1e-12;

    private record Sample(double timestamp, Player player) {}

    @Override
    public PlayerStats calculate(List<FrameData> frames, MetricParams params) {
        int entityId = params.entityId();
        double totalDistance = 0.0;
        Double maxSpeed = null;
        Player previousPlayer = null;
        int previousFrameId = -1;
        double previousTimestamp = 0.0;
        Deque<Sample> windowStarts = new ArrayDeque<>();

        for (FrameData frame : frames) {
            if (frame.getGameStatus() != GameStatus.IN_PLAY) {
                previousPlayer = null;
                windowStarts.clear();
                continue;
            }
            for (Entity entity : frame.getEntities()) {
                // Player, referee and ball IDs can collide in data accepted by the core.
                if (!(entity instanceof Player player) || player.getId() != entityId) {
                    continue;
                }

                int frameId = frame.getFrameId();
                double timestamp = frame.getTimestamp();
                boolean consecutive = previousPlayer != null && (long) frameId - previousFrameId == 1;
                if (consecutive) {
                    totalDistance += distance(previousPlayer, player);
                }
                boolean validTimestamp = Double.isFinite(timestamp);
                if (!consecutive || !validTimestamp || timestamp < previousTimestamp) {
                    windowStarts.clear();
                }

                // Each start is evaluated at the first end frame that meets the duration.
                while (!windowStarts.isEmpty()
                        && timestamp - windowStarts.getFirst().timestamp()
                                >= SPEED_WINDOW_SECONDS - TIMESTAMP_TOLERANCE_SECONDS) {
                    Sample start = windowStarts.removeFirst();
                    double speed = distance(start.player(), player) / (timestamp - start.timestamp());
                    if (maxSpeed == null || speed > maxSpeed) {
                        maxSpeed = speed;
                    }
                }
                if (validTimestamp) {
                    windowStarts.addLast(new Sample(timestamp, player));
                }
                previousPlayer = player;
                previousFrameId = frameId;
                previousTimestamp = timestamp;
            }
        }
        return new PlayerStats(totalDistance, maxSpeed);
    }

    private static double distance(Player start, Player end) {
        double dx = end.getX() - start.getX();
        double dy = end.getY() - start.getY();
        return Math.sqrt(dx * dx + dy * dy);
    }
}
