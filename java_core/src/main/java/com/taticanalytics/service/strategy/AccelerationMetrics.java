package com.taticanalytics.service.strategy;

/**
 * Aggregated acceleration and deceleration metrics for one player (TA-190).
 *
 * @param maxAcceleration maximum plausible positive acceleration in m/s², or {@code null} when unavailable
 * @param maxDeceleration maximum plausible deceleration magnitude in m/s² (non-negative), or {@code null} when unavailable
 * @param accelerationCount number of qualifying high-intensity acceleration efforts
 * @param decelerationCount number of qualifying high-intensity deceleration efforts
 * @param discardedSamples number of acceleration samples discarded by the plausibility guard
 */
public record AccelerationMetrics(
        Double maxAcceleration,
        Double maxDeceleration,
        int accelerationCount,
        int decelerationCount,
        int discardedSamples) {

    public static final AccelerationMetrics EMPTY = new AccelerationMetrics(null, null, 0, 0, 0);
}
