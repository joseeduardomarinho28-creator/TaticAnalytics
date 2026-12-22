package com.taticanalytics.service.strategy;

import java.util.List;

import com.taticanalytics.model.FrameData;
import com.taticanalytics.util.MatchConstants;

/**
 * Computes player acceleration and deceleration metrics by differentiating the already-smoothed
 * {@link PlayerSpeedSeries} via {@link PlayerAccelerationSeries} (TA-190).
 *
 * <p>Deceleration peak ({@code maxDeceleration}) is reported as a positive magnitude (m/s²).
 * Acceleration and deceleration efforts require at least {@code accelerationMinDurationSeconds} of
 * measured IN_PLAY frames at or above their respective thresholds, bridging gaps up to
 * {@code accelerationMaxGapSeconds} without adding unmeasured time, and always terminating at
 * stoppages ({@code OUT_OF_PLAY} / {@code HALF_TIME}).
 */
public class AccelerationStrategy implements MetricCalculationStrategy<AccelerationMetrics> {

    private final boolean timeWeighted;

    public AccelerationStrategy() {
        this(false);
    }

    public AccelerationStrategy(boolean timeWeighted) {
        this.timeWeighted = timeWeighted;
    }

    public boolean isTimeWeighted() {
        return timeWeighted;
    }

    private static final double EPSILON = 1e-12;

    @Override
    public AccelerationMetrics calculate(List<FrameData> frames, MetricParams params) {
        validateParams(
                params.accelerationThresholdMps2(),
                params.decelerationThresholdMps2(),
                params.accelerationMinDurationSeconds(),
                params.accelerationMaxGapSeconds());

        List<PlayerSpeedSeries.Sample> speedSeries = PlayerSpeedSeries.compute(frames, params.entityId(), timeWeighted);
        return calculateFromSpeedSeries(
                speedSeries,
                params.accelerationThresholdMps2(),
                params.decelerationThresholdMps2(),
                params.accelerationMinDurationSeconds(),
                params.accelerationMaxGapSeconds());
    }

    /**
     * Computes acceleration metrics directly from a precomputed {@link PlayerSpeedSeries} without re-smoothing.
     */
    public static AccelerationMetrics calculateFromSpeedSeries(
            List<PlayerSpeedSeries.Sample> speedSeries,
            double accelerationThresholdMps2,
            double decelerationThresholdMps2,
            double minDurationSeconds,
            double maxGapSeconds) {
        validateParams(accelerationThresholdMps2, decelerationThresholdMps2, minDurationSeconds, maxGapSeconds);

        PlayerAccelerationSeries.Result result = PlayerAccelerationSeries.compute(
                speedSeries,
                MatchConstants.ACCELERATION_DERIVATIVE_HALF_WINDOW_SECONDS,
                MatchConstants.MAX_PLAUSIBLE_ACCELERATION_MPS2);

        List<PlayerAccelerationSeries.Sample> samples = result.samples();
        if (samples.isEmpty()) {
            return new AccelerationMetrics(null, null, 0, 0, result.discardedSampleCount());
        }

        double maxAccel = 0.0;
        double maxDecel = 0.0;
        for (PlayerAccelerationSeries.Sample sample : samples) {
            double a = sample.accelerationMps2();
            if (a > maxAccel) {
                maxAccel = a;
            }
            if (-a > maxDecel) {
                maxDecel = -a;
            }
        }

        int accelCount = countEfforts(samples, accelerationThresholdMps2, minDurationSeconds, maxGapSeconds, true);
        int decelCount = countEfforts(samples, decelerationThresholdMps2, minDurationSeconds, maxGapSeconds, false);

        return new AccelerationMetrics(maxAccel, maxDecel, accelCount, decelCount, result.discardedSampleCount());
    }

    private static void validateParams(
            double accelerationThresholdMps2,
            double decelerationThresholdMps2,
            double minDurationSeconds,
            double maxGapSeconds) {
        if (!Double.isFinite(accelerationThresholdMps2) || accelerationThresholdMps2 <= 0.0) {
            throw new IllegalArgumentException("accelerationThresholdMps2 must be a finite number > 0");
        }
        if (!Double.isFinite(decelerationThresholdMps2) || decelerationThresholdMps2 <= 0.0) {
            throw new IllegalArgumentException("decelerationThresholdMps2 must be a finite number > 0");
        }
        if (!Double.isFinite(minDurationSeconds) || minDurationSeconds <= 0.0) {
            throw new IllegalArgumentException("accelerationMinDurationSeconds must be a finite number > 0");
        }
        if (!Double.isFinite(maxGapSeconds) || maxGapSeconds < 0.0) {
            throw new IllegalArgumentException("accelerationMaxGapSeconds must be a finite number >= 0");
        }
    }

    private static int countEfforts(
            List<PlayerAccelerationSeries.Sample> samples,
            double thresholdMps2,
            double minDurationSeconds,
            double maxGapSeconds,
            boolean positive) {
        int efforts = 0;
        boolean active = false;
        double measuredDuration = 0.0;
        double lastHighEndTimestamp = 0.0;
        double thresholdTolerance = Math.min(EPSILON, thresholdMps2 * 1e-9);
        double durationTolerance = Math.min(EPSILON, minDurationSeconds * 1e-9);

        for (PlayerAccelerationSeries.Sample sample : samples) {
            if (active && sample.afterStoppage()) {
                if (measuredDuration >= minDurationSeconds - durationTolerance) {
                    efforts++;
                }
                active = false;
                measuredDuration = 0.0;
            }

            double magnitude = positive ? sample.accelerationMps2() : -sample.accelerationMps2();
            if (magnitude <= 0.0 || magnitude < thresholdMps2 - thresholdTolerance) {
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
                    efforts++;
                }
                measuredDuration = sample.durationSeconds();
                lastHighEndTimestamp = sample.endTimestamp();
            }
        }

        if (active && measuredDuration >= minDurationSeconds - durationTolerance) {
            efforts++;
        }

        return efforts;
    }
}
