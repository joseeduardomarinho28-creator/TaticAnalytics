package com.taticanalytics.model;

import java.util.Optional;

/**
 * Provenance of a frame's pitch homography in Tracking JSON v2.
 */
public enum CalibrationSource {
    KEYFRAME("keyframe"),
    PROPAGATED_BLENDED("propagated_blended"),
    PROPAGATED_SINGLE("propagated_single"),
    PRECOMPUTED("precomputed"),
    UNKNOWN("unknown");

    private final String wireValue;

    CalibrationSource(String wireValue) {
        this.wireValue = wireValue;
    }

    public String wireValue() {
        return wireValue;
    }

    public static Optional<CalibrationSource> parseWireValue(String value) {
        if (value == null) {
            return Optional.empty();
        }
        for (CalibrationSource candidate : values()) {
            if (candidate.wireValue.equals(value)) {
                return Optional.of(candidate);
            }
        }
        return Optional.empty();
    }
}
