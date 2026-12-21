package com.taticanalytics.model;

import java.util.Objects;

/**
 * Calibration provenance and blend disagreement for a calibrated frame.
 * A {@code null} {@code FrameCalibration} on {@link FrameData} means the frame has no mapping.
 */
public record FrameCalibration(CalibrationSource source, Double disagreementMetres) {

    public static final FrameCalibration V1_DEFAULT = new FrameCalibration(CalibrationSource.UNKNOWN, null);

    public FrameCalibration {
        Objects.requireNonNull(source, "source");
    }
}
