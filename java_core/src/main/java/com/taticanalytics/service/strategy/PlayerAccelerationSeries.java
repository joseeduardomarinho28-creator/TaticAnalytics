package com.taticanalytics.service.strategy;

import java.util.ArrayList;
import java.util.List;

import com.taticanalytics.util.MatchConstants;

/**
 * Computes an acceleration series by differentiating the already-smoothed {@link PlayerSpeedSeries}
 * without adding a second smoothing pass (TA-190).
 *
 * <p>Within each contiguous stretch of speed samples (never crossing missing-frame gaps or
 * {@code OUT_OF_PLAY}/{@code HALF_TIME} stoppages), acceleration at sample {@code i} is computed
 * via a centered finite difference over real timestamps spanning up to
 * {@code 2 * ACCELERATION_DERIVATIVE_HALF_WINDOW_SECONDS} (default 0.2 s, with a 1 ms timestamp
 * rounding tolerance). At stretch edges or sparse stretches where the half-window contains no
 * neighbour, the adjacent backward or forward difference is used.
 *
 * <p>Samples whose magnitude exceeds {@code maxPlausibleAccelerationMps2} (default 12.0 m/s²) or
 * are non-finite are discarded by the plausibility guard and counted in {@link Result#discardedSampleCount()}.
 */
public final class PlayerAccelerationSeries {

    private static final double TIMESTAMP_TOLERANCE_SECONDS = 0.001 + 1e-12;

    private PlayerAccelerationSeries() {}

    /**
     * One plausible acceleration sample derived from the smoothed speed series.
     *
     * @param frameId end frame ID of the underlying speed interval
     * @param startTimestamp start timestamp of the underlying speed interval (seconds)
     * @param endTimestamp end timestamp of the underlying speed interval (seconds)
     * @param durationSeconds positive elapsed time of the underlying speed interval (seconds)
     * @param accelerationMps2 signed acceleration in m/s² (positive = accelerating, negative = decelerating)
     * @param afterStoppage true when at least one non-IN_PLAY frame occurred since the previous emitted sample
     */
    public record Sample(
            int frameId,
            double startTimestamp,
            double endTimestamp,
            double durationSeconds,
            double accelerationMps2,
            boolean afterStoppage) {}

    /**
     * Plausible acceleration samples plus the number of samples discarded by the plausibility guard.
     */
    public record Result(List<Sample> samples, int discardedSampleCount) {}

    public static Result compute(List<PlayerSpeedSeries.Sample> speedSeries) {
        return compute(
                speedSeries,
                MatchConstants.ACCELERATION_DERIVATIVE_HALF_WINDOW_SECONDS,
                MatchConstants.MAX_PLAUSIBLE_ACCELERATION_MPS2);
    }

    public static Result compute(
            List<PlayerSpeedSeries.Sample> speedSeries,
            double derivativeHalfWindowSeconds,
            double maxPlausibleAccelerationMps2) {
        if (speedSeries == null || speedSeries.size() < 2) {
            return new Result(List.of(), 0);
        }

        List<Sample> output = new ArrayList<>();
        List<PlayerSpeedSeries.Sample> stretch = new ArrayList<>();
        int discarded = 0;
        boolean stoppageSinceLastSample = false;

        for (PlayerSpeedSeries.Sample speedSample : speedSeries) {
            if (!stretch.isEmpty() && (!speedSample.contiguousWithPrevious() || speedSample.afterStoppage())) {
                EmitStats stats = emitStretch(
                        stretch, output, stoppageSinceLastSample, derivativeHalfWindowSeconds, maxPlausibleAccelerationMps2);
                discarded += stats.discarded();
                if (stats.emittedAny()) {
                    stoppageSinceLastSample = false;
                }
                stretch.clear();
            }

            if (speedSample.afterStoppage() && !output.isEmpty()) {
                stoppageSinceLastSample = true;
            }
            stretch.add(speedSample);
        }

        EmitStats stats = emitStretch(
                stretch, output, stoppageSinceLastSample, derivativeHalfWindowSeconds, maxPlausibleAccelerationMps2);
        discarded += stats.discarded();

        return new Result(List.copyOf(output), discarded);
    }

    private record EmitStats(boolean emittedAny, int discarded) {}

    private static EmitStats emitStretch(
            List<PlayerSpeedSeries.Sample> stretch,
            List<Sample> output,
            boolean afterStoppage,
            double derivativeHalfWindowSeconds,
            double maxPlausibleAccelerationMps2) {
        int size = stretch.size();
        if (size < 2) {
            return new EmitStats(false, 0);
        }

        double[] midTimes = new double[size];
        int[] monoLeft = new int[size];
        int[] monoRight = new int[size];
        for (int i = 0; i < size; i++) {
            PlayerSpeedSeries.Sample s = stretch.get(i);
            midTimes[i] = 0.5 * (s.startTimestamp() + s.endTimestamp());
            if (i > 0 && Double.isFinite(midTimes[i]) && Double.isFinite(midTimes[i - 1])
                    && midTimes[i - 1] < midTimes[i]) {
                monoLeft[i] = monoLeft[i - 1];
            } else {
                monoLeft[i] = i;
            }
        }
        monoRight[size - 1] = size - 1;
        for (int i = size - 2; i >= 0; i--) {
            if (Double.isFinite(midTimes[i]) && Double.isFinite(midTimes[i + 1])
                    && midTimes[i] < midTimes[i + 1]) {
                monoRight[i] = monoRight[i + 1];
            } else {
                monoRight[i] = i;
            }
        }

        double limit = derivativeHalfWindowSeconds + TIMESTAMP_TOLERANCE_SECONDS;
        double maxSpan = 2.0 * derivativeHalfWindowSeconds + TIMESTAMP_TOLERANCE_SECONDS;
        boolean emittedAny = false;
        boolean pendingStoppage = afterStoppage;
        int discarded = 0;

        int left = 0;
        int right = 0;
        for (int i = 0; i < size; i++) {
            double tCenter = midTimes[i];
            if (!Double.isFinite(tCenter)) {
                discarded++;
                continue;
            }

            if (left < monoLeft[i]) {
                left = monoLeft[i];
            }
            while (left < i && tCenter - midTimes[left] > limit) {
                left++;
            }
            if (right < i) {
                right = i;
            }
            int rightBound = monoRight[i];
            while (right + 1 <= rightBound && midTimes[right + 1] - tCenter <= limit) {
                right++;
            }

            int lo = left;
            int hi = right;
            if (lo == hi) {
                if (i > 0 && monoLeft[i] < i && midTimes[i] - midTimes[i - 1] <= maxSpan) {
                    lo = i - 1;
                    hi = i;
                } else if (i + 1 < size && monoRight[i] > i && midTimes[i + 1] - midTimes[i] <= maxSpan) {
                    lo = i;
                    hi = i + 1;
                } else {
                    continue;
                }
            }

            double dt = midTimes[hi] - midTimes[lo];
            if (!Double.isFinite(dt) || dt <= 0.0 || dt > maxSpan) {
                discarded++;
                continue;
            }

            double dv = stretch.get(hi).speedMetersPerSecond() - stretch.get(lo).speedMetersPerSecond();
            double accel = dv / dt;
            if (!Double.isFinite(accel) || Math.abs(accel) > maxPlausibleAccelerationMps2) {
                discarded++;
                continue;
            }

            PlayerSpeedSeries.Sample current = stretch.get(i);
            output.add(new Sample(
                    current.frameId(),
                    current.startTimestamp(),
                    current.endTimestamp(),
                    current.durationSeconds(),
                    accel,
                    pendingStoppage));
            emittedAny = true;
            pendingStoppage = false;
        }

        return new EmitStats(emittedAny, discarded);
    }
}
