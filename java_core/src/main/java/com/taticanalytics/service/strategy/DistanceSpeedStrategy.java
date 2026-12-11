package com.taticanalytics.service.strategy;

import java.util.ArrayDeque;
import java.util.Deque;
import java.util.List;

import com.taticanalytics.model.Entity;
import com.taticanalytics.model.FrameData;
import com.taticanalytics.model.GameStatus;
import com.taticanalytics.model.Player;
import com.taticanalytics.model.PlayerStats;

// PURPOSE (TA-77): This strategy keeps the distance and maximum speed algorithm out of AnalyticsService.
// The service asks the strategy to calculate the metric without needing to know how it works.
//
// JAVA CONCEPT - implements and generics
// `implements MetricCalculationStrategy<PlayerStats>` promises to provide the methods in the interface.
// `PlayerStats` fills the interface's type parameter `T`, so `calculate` must return a `PlayerStats`.
public class DistanceSpeedStrategy implements MetricCalculationStrategy<PlayerStats> {

    private static final double SPEED_WINDOW_SECONDS = 0.5;
    // The exporter rounds each endpoint to milliseconds. A difference can lose up to 1 ms.
    private static final double TIMESTAMP_TOLERANCE_SECONDS = 0.001 + 1e-12;

    private record Sample(double timestamp, Player player) {}

    // JAVA CONCEPT - @Override
    // The compiler checks that this method implements a method declared in the interface.
    // A typo in the name or parameter types would fail that check.
    @Override
    public PlayerStats calculate(List<FrameData> frames, MetricParams params) {
        // The caller passes the requested player ID in MetricParams.
        int entityId = params.entityId();
        double totalDistance = 0.0;
        // A null maximum means no window has qualified. A complete window can measure zero speed.
        Double maxSpeed = null;
        Player previousPlayer = null;
        int previousFrameId = -1;
        double previousTimestamp = 0.0;
        // Each valid sample can start a window. The queue keeps pending starts in frame order.
        Deque<Sample> windowStarts = new ArrayDeque<>();

        for (FrameData frame : frames) {
            if (frame.getGameStatus() != GameStatus.IN_PLAY) {
                previousPlayer = null;
                windowStarts.clear();
                continue;
            }
            for (Entity entity : frame.getEntities()) {
                // LOGIC CONCEPT - Match by type and ID (TA-107)
                // Player, referee and ball IDs can collide. An ID-only match could jump between
                // different entities and create false distances and speeds.
                // `instanceof Player player` checks the type and binds a variable of type Player.
                if (!(entity instanceof Player player) || player.getId() != entityId) {
                    continue;
                }

                int frameId = frame.getFrameId();
                double timestamp = frame.getTimestamp();
                // LOGIC CONCEPT - Frame continuity
                // Distance adds a step only between adjacent in-play frames containing the player.
                // Connecting positions across a gap, such as an occlusion, would invent movement.
                // The same gap breaks pending speed windows. Invalid or decreasing timestamps
                // also break speed windows, which need a valid elapsed time.
                boolean consecutive = previousPlayer != null && (long) frameId - previousFrameId == 1;
                if (consecutive) {
                    totalDistance += distance(previousPlayer, player);
                }
                boolean validTimestamp = Double.isFinite(timestamp);
                if (!consecutive || !validTimestamp || timestamp < previousTimestamp) {
                    windowStarts.clear();
                }

                // At this end frame, remove every start that has just reached the half-second
                // threshold, allowing for rounding. Each start is evaluated once at its first
                // qualifying end. Divide the straight-line displacement by the actual elapsed time.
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
        // MATH - Euclidean distance comes from the Pythagorean theorem, sqrt(dx² + dy²).
        double dx = end.getX() - start.getX();
        double dy = end.getY() - start.getY();
        return Math.sqrt(dx * dx + dy * dy);
    }
}
