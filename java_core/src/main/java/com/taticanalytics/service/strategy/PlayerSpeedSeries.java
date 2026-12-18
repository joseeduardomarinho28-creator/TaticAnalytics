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
                if (emitStretch(stretch, samples, stoppageSinceLastSample)) {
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

                int frameId = frame.getFrameId();
                boolean consecutive = hasPrevious && (long) frameId - previousFrameId == 1;
                if (!consecutive && !stretch.isEmpty()) {
                    if (emitStretch(stretch, samples, stoppageSinceLastSample)) {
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

        emitStretch(stretch, samples, stoppageSinceLastSample);
        return List.copyOf(samples);
    }

    private static boolean emitStretch(List<Observation> stretch, List<Sample> output, boolean afterStoppage) {
        int size = stretch.size();
        if (size < 2) {
            return false;
        }

        double[] smoothedX = new double[size];
        double[] smoothedY = new double[size];
        for (int center = 0; center < size; center++) {
            int half = 0;
            while (fitsSmoothingWindow(stretch, center, half + 1)) {
                half++;
            }
            double sumX = 0.0;
            double sumY = 0.0;
            for (int i = center - half; i <= center + half; i++) {
                sumX += stretch.get(i).x();
                sumY += stretch.get(i).y();
            }
            int count = 2 * half + 1;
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

    private static boolean fitsSmoothingWindow(List<Observation> stretch, int center, int half) {
        if (center - half < 0 || center + half >= stretch.size()) {
            return false;
        }
        double time = stretch.get(center).timestamp();
        double first = stretch.get(center - half).timestamp();
        double last = stretch.get(center + half).timestamp();
        double limit = SMOOTHING_HALF_WINDOW_SECONDS + TIMESTAMP_TOLERANCE_SECONDS;
        return first < stretch.get(center - half + 1).timestamp()
                && last > stretch.get(center + half - 1).timestamp()
                && time - first <= limit
                && last - time <= limit;
    }
}
