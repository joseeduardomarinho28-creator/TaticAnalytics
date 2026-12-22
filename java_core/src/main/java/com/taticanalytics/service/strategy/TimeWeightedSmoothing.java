package com.taticanalytics.service.strategy;

import java.util.function.IntToDoubleFunction;

/** A centered time average of the piecewise-linear trajectory. */
final class TimeWeightedSmoothing {
    private static final double HALF_WINDOW = 0.1;
    private static final double ROUNDING_TOLERANCE = 0.001 + 1e-12;

    record Position(double x, double y) {}

    private TimeWeightedSmoothing() {}

    // Null entries delegate to the caller's existing sample average.
    static Position[] compute(int size, IntToDoubleFunction time,
                              IntToDoubleFunction x, IntToDoubleFunction y) {
        Position[] positions = new Position[size];
        int start = 0;
        while (start < size) {
            if (!hasFiniteCoordinates(x.applyAsDouble(start), y.applyAsDouble(start))) {
                start++;
                continue;
            }
            int end = start;
            while (end + 1 < size) {
                double interval = time.applyAsDouble(end + 1) - time.applyAsDouble(end);
                if (!(interval > 0 && interval <= 2 * HALF_WINDOW)
                        || !hasFiniteCoordinates(x.applyAsDouble(end + 1), y.applyAsDouble(end + 1))) {
                    break;
                }
                end++;
            }
            if (!isUniform(start, end, time)) {
                smoothRun(start, end, time, x, y, positions);
            }
            start = end + 1;
        }
        return positions;
    }

    static boolean hasFiniteCoordinates(double x, double y) {
        return Double.isFinite(x) && Double.isFinite(y);
    }

    private static boolean isUniform(int start, int end, IntToDoubleFunction time) {
        if (end - start < 2) {
            return true;
        }
        double origin = time.applyAsDouble(start);
        double step = (time.applyAsDouble(end) - origin) / (end - start);
        for (int i = start + 1; i < end; i++) {
            if (Math.abs((time.applyAsDouble(i) - origin) - (i - start) * step) > ROUNDING_TOLERANCE) {
                return false;
            }
        }
        return true;
    }

    private static void smoothRun(int start, int end, IntToDoubleFunction time,
                                  IntToDoubleFunction x, IntToDoubleFunction y, Position[] positions) {
        double[] areaX = new double[end - start + 1];
        double[] areaY = new double[areaX.length];
        for (int i = start; i < end; i++) {
            double dt = time.applyAsDouble(i + 1) - time.applyAsDouble(i);
            areaX[i - start + 1] = areaX[i - start] + dt * (x.applyAsDouble(i) + x.applyAsDouble(i + 1)) / 2;
            areaY[i - start + 1] = areaY[i - start] + dt * (y.applyAsDouble(i) + y.applyAsDouble(i + 1)) / 2;
        }

        positions[start] = new Position(x.applyAsDouble(start), y.applyAsDouble(start));
        positions[end] = new Position(x.applyAsDouble(end), y.applyAsDouble(end));
        int left = start;
        int right = start;
        for (int i = start + 1; i < end; i++) {
            double center = time.applyAsDouble(i);
            double radius = Math.min(HALF_WINDOW,
                    Math.min(center - time.applyAsDouble(start), time.applyAsDouble(end) - center));
            double from = center - radius;
            double to = center + radius;
            if (from >= to) {
                positions[i] = new Position(x.applyAsDouble(i), y.applyAsDouble(i));
                continue;
            }
            while (left + 1 < end && time.applyAsDouble(left + 1) <= from) {
                left++;
            }
            while (right + 1 < end && time.applyAsDouble(right + 1) <= to) {
                right++;
            }
            positions[i] = new Position(
                    average(areaX, start, left, right, from, to, time, x),
                    average(areaY, start, left, right, from, to, time, y));
        }
    }

    private static double average(double[] area, int start, int left, int right,
                                  double from, double to, IntToDoubleFunction time, IntToDoubleFunction coordinate) {
        double interior = area[right - start] - area[left - start];
        return (interior + partialArea(right, to, time, coordinate)
                - partialArea(left, from, time, coordinate)) / (to - from);
    }

    private static double partialArea(int segment, double boundary,
                                      IntToDoubleFunction time, IntToDoubleFunction coordinate) {
        double from = time.applyAsDouble(segment);
        double duration = boundary - from;
        double fraction = duration / (time.applyAsDouble(segment + 1) - from);
        double first = coordinate.applyAsDouble(segment);
        double last = coordinate.applyAsDouble(segment + 1);
        double interpolated = first + fraction * (last - first);
        return duration * (first + interpolated) / 2;
    }
}
