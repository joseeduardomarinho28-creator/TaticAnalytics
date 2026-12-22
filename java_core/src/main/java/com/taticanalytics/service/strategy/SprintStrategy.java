package com.taticanalytics.service.strategy;

import java.util.List;

import com.taticanalytics.model.FrameData;

/**
 * Counts player sprints from the single-pass smoothed speed series ({@link PlayerSpeedSeries}).
 *
 * <p>A sprint is a run where speed is at least {@code sprintSpeedThresholdMps} (default 7.0 m/s)
 * for at least {@code sprintMinDurationSeconds} (default 1.0 s) of measured IN_PLAY frames.
 *
 * <p>Interruptions between two high-speed segments (missing frames or brief dips below the speed
 * threshold) are bridged into the same sprint effort when the unmeasured/below-threshold time gap is
 * at most {@code sprintMaxGapSeconds} (default 0.5 s). Unmeasured or below-threshold time never
 * counts toward the sprint duration. A stoppage ({@code OUT_OF_PLAY} or {@code HALF_TIME}) always
 * ends the current effort.
 */
public class SprintStrategy implements MetricCalculationStrategy<Integer> {

    private final boolean timeWeighted;

    public SprintStrategy() {
        this(false);
    }

    public SprintStrategy(boolean timeWeighted) {
        this.timeWeighted = timeWeighted;
    }

    public boolean isTimeWeighted() {
        return timeWeighted;
    }

    private static final double EPSILON = 1e-12;

    @Override
    public Integer calculate(List<FrameData> frames, MetricParams params) {
        double threshold = params.sprintSpeedThresholdMps();
        double minDuration = params.sprintMinDurationSeconds();
        double maxGap = params.sprintMaxGapSeconds();

        if (!Double.isFinite(threshold) || threshold <= 0.0) {
            throw new IllegalArgumentException("sprintSpeedThresholdMps must be a finite number > 0");
        }
        if (!Double.isFinite(minDuration) || minDuration <= 0.0) {
            throw new IllegalArgumentException("sprintMinDurationSeconds must be a finite number > 0");
        }
        if (!Double.isFinite(maxGap) || maxGap < 0.0) {
            throw new IllegalArgumentException("sprintMaxGapSeconds must be a finite number >= 0");
        }

        List<PlayerSpeedSeries.Sample> series = PlayerSpeedSeries.compute(frames, params.entityId(), timeWeighted);
        return countSprints(series, threshold, minDuration, maxGap);
    }

    /**
     * Counts sprints directly from a precomputed {@link PlayerSpeedSeries} without re-smoothing.
     */
    public static int countSprints(
            List<PlayerSpeedSeries.Sample> series,
            double speedThresholdMps,
            double minDurationSeconds,
            double maxGapSeconds) {
        if (!Double.isFinite(speedThresholdMps) || speedThresholdMps <= 0.0) {
            throw new IllegalArgumentException("sprintSpeedThresholdMps must be a finite number > 0");
        }
        if (!Double.isFinite(minDurationSeconds) || minDurationSeconds <= 0.0) {
            throw new IllegalArgumentException("sprintMinDurationSeconds must be a finite number > 0");
        }
        if (!Double.isFinite(maxGapSeconds) || maxGapSeconds < 0.0) {
            throw new IllegalArgumentException("sprintMaxGapSeconds must be a finite number >= 0");
        }
        int sprints = 0;
        boolean active = false;
        double measuredDuration = 0.0;
        double lastHighEndTimestamp = 0.0;
        double speedTolerance = Math.min(EPSILON, speedThresholdMps * 1e-9);
        double durationTolerance = Math.min(EPSILON, minDurationSeconds * 1e-9);

        for (PlayerSpeedSeries.Sample sample : series) {
            if (active && sample.afterStoppage()) {
                if (measuredDuration >= minDurationSeconds - durationTolerance) {
                    sprints++;
                }
                active = false;
                measuredDuration = 0.0;
            }

            if (sample.speedMetersPerSecond() <= 0.0
                    || sample.speedMetersPerSecond() < speedThresholdMps - speedTolerance) {
                continue;
            }

            if (!active) {
                active = true;
                measuredDuration = sample.durationSeconds();
                lastHighEndTimestamp = sample.endTimestamp();
                continue;
            }

            double gap = sample.startTimestamp() - lastHighEndTimestamp;
            if (gap >= -EPSILON && gap <= maxGapSeconds + EPSILON) {
                measuredDuration += sample.durationSeconds();
                lastHighEndTimestamp = sample.endTimestamp();
            } else {
                if (measuredDuration >= minDurationSeconds - durationTolerance) {
                    sprints++;
                }
                measuredDuration = sample.durationSeconds();
                lastHighEndTimestamp = sample.endTimestamp();
            }
        }

        if (active && measuredDuration >= minDurationSeconds - durationTolerance) {
            sprints++;
        }

        return sprints;
    }
}
