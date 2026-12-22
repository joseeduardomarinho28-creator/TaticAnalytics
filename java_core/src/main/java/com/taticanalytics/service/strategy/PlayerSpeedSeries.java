package com.taticanalytics.service.strategy;

import java.util.ArrayList;
import java.util.List;

import com.taticanalytics.model.Entity;
import com.taticanalytics.model.FrameData;
import com.taticanalytics.model.GameStatus;
import com.taticanalytics.model.Player;

/**
 * Computes a single-pass smoothed speed series for one player across uninterrupted IN_PLAY stretches.
 *
 * <p>Positions within each uninterrupted stretch of consecutive IN_PLAY frames are smoothed with a
 * centered 0.2 s moving average (0.1 s half-window, matching {@link DistanceSpeedStrategy}). Speed
 * is then derived between adjacent smoothed positions. Downstream metrics such as
 * {@link SprintStrategy} (TA-159) and future acceleration metrics (TA-190) can consume this series
 * directly without performing a second smoothing pass.
 *
 * <p>This class does not affect {@link DistanceSpeedStrategy}'s sustained 0.5 s maximum speed
 * calculation (TA-140).
 */
public final class PlayerSpeedSeries {

    private static final double SMOOTHING_HALF_WINDOW_SECONDS = 0.1;
    private static final double TIMESTAMP_TOLERANCE_SECONDS = 0.001 + 1e-12;
    // Windows up to 64 samples (covers all normal frame rates up to ~300 fps) are summed
    // left-to-right from scratch for bit-identical parity with DistanceSpeedStrategy.
    // Abnormally dense windows (> 64 samples in 0.2 s) fall back to O(n) compensated prefix sums.
    private static final int EXACT_WINDOW_MAX_SAMPLES = 64;

    private PlayerSpeedSeries() {}

    /**
     * One measured speed interval between two consecutive IN_PLAY frames.
     *
     * @param frameId end frame ID of the interval
     * @param startTimestamp timestamp of the start frame (seconds)
     * @param endTimestamp timestamp of the end frame (seconds)
     * @param durationSeconds positive elapsed time {@code endTimestamp - startTimestamp}
     * @param speedMetersPerSecond smoothed speed over this interval (m/s)
     * @param contiguousWithPrevious true when this interval starts immediately where the previous
     *     emitted sample ended, with no missing frames or invalid timestamps in between
     * @param afterStoppage true when at least one non-IN_PLAY frame occurred since the previous sample
     */
    public record Sample(
            int frameId,
            double startTimestamp,
            double endTimestamp,
            double durationSeconds,
            double speedMetersPerSecond,
            boolean contiguousWithPrevious,
            boolean afterStoppage) {}

    private record Observation(int frameId, double timestamp, double x, double y) {}

    public static List<Sample> compute(List<FrameData> frames, int entityId) {
        return compute(frames, entityId, false);
    }

    public static List<Sample> compute(List<FrameData> frames, int entityId, boolean timeWeighted) {
        List<Sample> samples = new ArrayList<>();
        if (frames == null || frames.isEmpty()) {
            return samples;
        }

        List<Observation> stretch = new ArrayList<>();
        int previousFrameId = -1;
        boolean hasPrevious = false;
        boolean stoppageSinceLastSample = false;

        for (FrameData frame : frames) {
            if (frame.getGameStatus() != GameStatus.IN_PLAY) {
                if (emitStretch(stretch, samples, stoppageSinceLastSample, timeWeighted)) {
                    stoppageSinceLastSample = false;
                }
                stretch.clear();
                hasPrevious = false;
                if (!samples.isEmpty()) {
                    stoppageSinceLastSample = true;
                }
                continue;
            }

            for (Entity entity : frame.getEntities()) {
                if (!(entity instanceof Player player) || player.getId() != entityId) {
                    continue;
                }
                // An unusable observation leaves a frame gap in the weighted series.
                if (timeWeighted && !TimeWeightedSmoothing.hasFiniteCoordinates(player.getX(), player.getY())) {
                    break;
                }

                int frameId = frame.getFrameId();
                boolean consecutive = hasPrevious && (long) frameId - previousFrameId == 1;
                if (!consecutive && !stretch.isEmpty()) {
                    if (emitStretch(stretch, samples, stoppageSinceLastSample, timeWeighted)) {
                        stoppageSinceLastSample = false;
                    }
                    stretch.clear();
                }

                stretch.add(new Observation(frameId, frame.getTimestamp(), player.getX(), player.getY()));
                previousFrameId = frameId;
                hasPrevious = true;
                break;
            }
        }

        emitStretch(stretch, samples, stoppageSinceLastSample, timeWeighted);
        return List.copyOf(samples);
    }

    private static boolean emitStretch(List<Observation> stretch, List<Sample> output, boolean afterStoppage,
                                       boolean timeWeighted) {
        int size = stretch.size();
        if (size < 2) {
            return false;
        }

        // Compensated (TwoSum) prefix sums keep O(n) window queries without catastrophic
        // cancellation on long stretches (e.g. 80k+ frames at non-zero pitch coordinates).
        double[] prefixXHi = new double[size + 1];
        double[] prefixXLo = new double[size + 1];
        double[] prefixYHi = new double[size + 1];
        double[] prefixYLo = new double[size + 1];
        int[] monoLeft = new int[size];
        int[] monoRight = new int[size];

        for (int i = 0; i < size; i++) {
            Observation obs = stretch.get(i);
            double x = obs.x();
            double sx = prefixXHi[i] + x;
            double bx = sx - prefixXHi[i];
            double ex = (prefixXHi[i] - (sx - bx)) + (x - bx);
            prefixXHi[i + 1] = sx;
            prefixXLo[i + 1] = prefixXLo[i] + ex;

            double y = obs.y();
            double sy = prefixYHi[i] + y;
            double by = sy - prefixYHi[i];
            double ey = (prefixYHi[i] - (sy - by)) + (y - by);
            prefixYHi[i + 1] = sy;
            prefixYLo[i + 1] = prefixYLo[i] + ey;

            if (i > 0
                    && Double.isFinite(obs.timestamp())
                    && Double.isFinite(stretch.get(i - 1).timestamp())
                    && stretch.get(i - 1).timestamp() < obs.timestamp()) {
                monoLeft[i] = monoLeft[i - 1];
            } else {
                monoLeft[i] = i;
            }
        }
        monoRight[size - 1] = size - 1;
        for (int i = size - 2; i >= 0; i--) {
            double curr = stretch.get(i).timestamp();
            double next = stretch.get(i + 1).timestamp();
            if (Double.isFinite(curr) && Double.isFinite(next) && curr < next) {
                monoRight[i] = monoRight[i + 1];
            } else {
                monoRight[i] = i;
            }
        }

        TimeWeightedSmoothing.Position[] weighted = timeWeighted
                ? TimeWeightedSmoothing.compute(size, i -> stretch.get(i).timestamp(),
                        i -> stretch.get(i).x(), i -> stretch.get(i).y())
                : null;
        double limit = SMOOTHING_HALF_WINDOW_SECONDS + TIMESTAMP_TOLERANCE_SECONDS;
        double[] smoothedX = new double[size];
        double[] smoothedY = new double[size];
        int left = 0;
        int right = 0;
        for (int center = 0; center < size; center++) {
            if (weighted != null && weighted[center] != null) {
                smoothedX[center] = weighted[center].x();
                smoothedY[center] = weighted[center].y();
                continue;
            }
            double time = stretch.get(center).timestamp();
            if (!Double.isFinite(time)) {
                smoothedX[center] = stretch.get(center).x();
                smoothedY[center] = stretch.get(center).y();
                continue;
            }
            if (left < monoLeft[center]) {
                left = monoLeft[center];
            }
            while (left < center && time - stretch.get(left).timestamp() > limit) {
                left++;
            }
            if (right < center) {
                right = center;
            }
            int rightBound = monoRight[center];
            while (right + 1 <= rightBound && stretch.get(right + 1).timestamp() - time <= limit) {
                right++;
            }
            int half = Math.min(center - left, right - center);
            int lo = center - half;
            int hi = center + half;
            int count = 2 * half + 1;
            double sumX;
            double sumY;
            if (count <= EXACT_WINDOW_MAX_SAMPLES) {
                sumX = 0.0;
                sumY = 0.0;
                for (int i = lo; i <= hi; i++) {
                    Observation obs = stretch.get(i);
                    sumX += obs.x();
                    sumY += obs.y();
                }
            } else {
                sumX = (prefixXHi[hi + 1] - prefixXHi[lo]) + (prefixXLo[hi + 1] - prefixXLo[lo]);
                sumY = (prefixYHi[hi + 1] - prefixYHi[lo]) + (prefixYLo[hi + 1] - prefixYLo[lo]);
            }
            smoothedX[center] = sumX / count;
            smoothedY[center] = sumY / count;
        }

        boolean emittedAny = false;
        boolean contiguous = false;
        boolean pendingStoppage = afterStoppage;

        for (int i = 1; i < size; i++) {
            Observation prev = stretch.get(i - 1);
            Observation curr = stretch.get(i);
            double dt = curr.timestamp() - prev.timestamp();
            if (!Double.isFinite(dt) || dt <= 0.0) {
                contiguous = false;
                continue;
            }
            double distance = Math.hypot(smoothedX[i] - smoothedX[i - 1], smoothedY[i] - smoothedY[i - 1]);
            double speed = distance / dt;
            output.add(new Sample(
                    curr.frameId(),
                    prev.timestamp(),
                    curr.timestamp(),
                    dt,
                    speed,
                    contiguous,
                    pendingStoppage));
            emittedAny = true;
            contiguous = true;
            pendingStoppage = false;
        }
        return emittedAny;
    }
}
