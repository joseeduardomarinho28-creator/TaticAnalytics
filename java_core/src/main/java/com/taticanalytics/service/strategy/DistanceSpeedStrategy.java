package com.taticanalytics.service.strategy;

import java.util.ArrayDeque;
import java.util.ArrayList;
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
    // Half of the centered 0.2 s window that smooths positions for distance (TA-133).
    private static final double SMOOTHING_HALF_WINDOW_SECONDS = 0.1;
    // The exporter rounds each endpoint to milliseconds. A difference can lose up to 1 ms.
    private static final double TIMESTAMP_TOLERANCE_SECONDS = 0.001 + 1e-12;

    private final boolean timeWeighted;

    public DistanceSpeedStrategy() {
        this(false);
    }

    public DistanceSpeedStrategy(boolean timeWeighted) {
        this.timeWeighted = timeWeighted;
    }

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
        // The current uninterrupted stretch of observations. Distance is measured one stretch at a time.
        List<Sample> stretch = new ArrayList<>();

        for (FrameData frame : frames) {
            if (frame.getGameStatus() != GameStatus.IN_PLAY) {
                previousPlayer = null;
                windowStarts.clear();
                totalDistance += smoothedLength(stretch);
                stretch.clear();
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
                if (timeWeighted && !TimeWeightedSmoothing.hasFiniteCoordinates(player.getX(), player.getY())) {
                    break;
                }

                int frameId = frame.getFrameId();
                double timestamp = frame.getTimestamp();
                // LOGIC CONCEPT - Frame continuity
                // Distance adds a step only between adjacent in-play frames containing the player.
                // A gap or a stoppage closes the stretch, so neither steps nor smoothing cross it.
                // Connecting positions across a gap, such as an occlusion, would invent movement.
                // The same gap breaks pending speed windows. Invalid or decreasing timestamps
                // also break speed windows, which need a valid elapsed time.
                boolean consecutive = previousPlayer != null && (long) frameId - previousFrameId == 1;
                if (!consecutive) {
                    totalDistance += smoothedLength(stretch);
                    stretch.clear();
                }
                stretch.add(new Sample(timestamp, player));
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
        totalDistance += smoothedLength(stretch);
        return new PlayerStats(totalDistance, maxSpeed);
    }

    // LOGIC CONCEPT - Centered moving average (TA-133)
    // Tracked positions tremble by a few centimeters from frame to frame, and adding every tremble
    // inflates the distance. Each position is replaced by the average of the positions up to 0.1 s
    // before and after it (7 frames at 30 fps) before the steps are added. The window is chosen by
    // timestamps, so it covers about the same time at any frame rate.
    // Near the edges of a stretch the window shrinks equally on both sides: the first and last
    // positions stay as observed. It also stops at timestamps that do not increase.
    // Smoothing reduces the noise but also cuts real curves, so the distance is approximate.
    // Maximum speed does not use these smoothed positions.
    private double smoothedLength(List<Sample> stretch) {
        TimeWeightedSmoothing.Position[] weighted = timeWeighted
                ? TimeWeightedSmoothing.compute(stretch.size(), i -> stretch.get(i).timestamp(),
                        i -> stretch.get(i).player().getX(), i -> stretch.get(i).player().getY())
                : null;
        double length = 0.0;
        double previousX = 0.0;
        double previousY = 0.0;
        for (int center = 0; center < stretch.size(); center++) {
            TimeWeightedSmoothing.Position position = weighted == null ? null : weighted[center];
            if (position != null) {
                if (center > 0) {
                    length += Math.hypot(position.x() - previousX, position.y() - previousY);
                }
                previousX = position.x();
                previousY = position.y();
                continue;
            }
            int half = 0;
            while (fitsSmoothingWindow(stretch, center, half + 1)) {
                half++;
            }
            double sumX = 0.0;
            double sumY = 0.0;
            for (int i = center - half; i <= center + half; i++) {
                sumX += stretch.get(i).player().getX();
                sumY += stretch.get(i).player().getY();
            }
            double x = sumX / (2 * half + 1);
            double y = sumY / (2 * half + 1);
            if (center > 0) {
                length += Math.hypot(x - previousX, y - previousY);
            }
            previousX = x;
            previousY = y;
        }
        return length;
    }

    private static boolean fitsSmoothingWindow(List<Sample> stretch, int center, int half) {
        if (center - half < 0 || center + half >= stretch.size()) {
            return false;
        }
        double time = stretch.get(center).timestamp();
        double first = stretch.get(center - half).timestamp();
        double last = stretch.get(center + half).timestamp();
        double limit = SMOOTHING_HALF_WINDOW_SECONDS + TIMESTAMP_TOLERANCE_SECONDS;
        // Comparisons with NaN are false, so an invalid timestamp also stops the window.
        return first < stretch.get(center - half + 1).timestamp()
                && last > stretch.get(center + half - 1).timestamp()
                && time - first <= limit
                && last - time <= limit;
    }

    private static double distance(Player start, Player end) {
        // MATH - Euclidean distance comes from the Pythagorean theorem, sqrt(dx² + dy²).
        double dx = end.getX() - start.getX();
        double dy = end.getY() - start.getY();
        return Math.sqrt(dx * dx + dy * dy);
    }
}
