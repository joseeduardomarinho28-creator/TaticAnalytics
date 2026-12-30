package com.taticanalytics.frontend.calibration;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** Editing one video frame. Image coordinates refer to the original distorted image. */
public final class CalibrationSession {
    public enum Status { COLLECTING, READY, PREVIEW, CONFIRMED }

    public record Point(String name, double x, double y) {
        public Point {
            if (name == null || name.isBlank() || !Double.isFinite(x) || !Double.isFinite(y)) {
                throw new IllegalArgumentException("Invalid calibration point");
            }
        }
    }

    public record Snapshot(int frame, List<Point> points) {
        public Snapshot {
            points = List.copyOf(points);
        }
    }

    private final int frame;
    private final int width;
    private final int height;
    private final Map<String, Point> points = new LinkedHashMap<>();
    private Status status = Status.COLLECTING;

    public CalibrationSession(int frame, int width, int height) {
        if (frame < 1 || width < 1 || height < 1) {
            throw new IllegalArgumentException("Invalid frame");
        }
        this.frame = frame;
        this.width = width;
        this.height = height;
    }

    public Status status() { return status; }
    public Snapshot snapshot() { return new Snapshot(frame, List.copyOf(points.values())); }

    public void mark(Point point) {
        if (point.x() < 0 || point.x() >= width || point.y() < 0 || point.y() >= height) {
            throw new IllegalArgumentException("Point outside frame");
        }
        points.put(point.name(), point);
        status = points.size() >= 4 ? Status.READY : Status.COLLECTING;
    }

    public void clear() {
        points.clear();
        status = Status.COLLECTING;
    }

    public void preview(Snapshot submitted) {
        if (status != Status.READY || !snapshot().equals(submitted)) {
            throw new IllegalStateException("Stale or incomplete preview");
        }
        status = Status.PREVIEW;
    }

    public void confirm() {
        if (status != Status.PREVIEW) {
            throw new IllegalStateException("Preview required");
        }
        status = Status.CONFIRMED;
    }
}
