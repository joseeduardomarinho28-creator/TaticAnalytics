package com.taticanalytics.service.strategy;

import java.util.List;

import com.taticanalytics.model.FrameData;

/**
 * Computes high-intensity running distance (metres covered at or above a configurable speed
 * threshold across measured IN_PLAY frames) from the single-pass smoothed speed series
 * ({@link PlayerSpeedSeries}) (TA-190).
 */
public class HighIntensityDistanceStrategy implements MetricCalculationStrategy<Double> {

    private final boolean timeWeighted;

    public HighIntensityDistanceStrategy() {
        this(false);
    }

    public HighIntensityDistanceStrategy(boolean timeWeighted) {
        this.timeWeighted = timeWeighted;
    }

    public boolean isTimeWeighted() {
        return timeWeighted;
    }

    private static final double EPSILON = 1e-12;

    @Override
    public Double calculate(List<FrameData> frames, MetricParams params) {
        double threshold = params.highIntensitySpeedThresholdMps();
        validateThreshold(threshold);
        List<PlayerSpeedSeries.Sample> speedSeries = PlayerSpeedSeries.compute(frames, params.entityId(), timeWeighted);
        return calculateFromSpeedSeries(speedSeries, threshold);
    }

    /**
     * Computes high-intensity distance directly from a precomputed {@link PlayerSpeedSeries} without re-smoothing.
     */
    public static double calculateFromSpeedSeries(
            List<PlayerSpeedSeries.Sample> speedSeries,
            double speedThresholdMps) {
        validateThreshold(speedThresholdMps);
        if (speedSeries == null || speedSeries.isEmpty()) {
            return 0.0;
        }

        double speedTolerance = Math.min(EPSILON, speedThresholdMps * 1e-9);
        double totalMeters = 0.0;
        for (PlayerSpeedSeries.Sample sample : speedSeries) {
            double speed = sample.speedMetersPerSecond();
            if (speed > 0.0 && speed >= speedThresholdMps - speedTolerance) {
                totalMeters += speed * sample.durationSeconds();
            }
        }
        return totalMeters;
    }

    private static void validateThreshold(double speedThresholdMps) {
        if (!Double.isFinite(speedThresholdMps) || speedThresholdMps <= 0.0) {
            throw new IllegalArgumentException("highIntensitySpeedThresholdMps must be a finite number > 0");
        }
    }
}
