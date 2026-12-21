package com.taticanalytics.model;

import java.util.Optional;

/**
 * Reason an unusable tracking segment is marked unusable in Tracking JSON v2.
 */
public enum SegmentReason {
    SHOT("shot"),
    MAPPING("mapping"),
    OCCLUDED("occluded"),
    UNKNOWN("unknown");

    private final String wireValue;

    SegmentReason(String wireValue) {
        this.wireValue = wireValue;
    }

    public String wireValue() {
        return wireValue;
    }

    public static Optional<SegmentReason> parseWireValue(String value) {
        if (value == null) {
            return Optional.empty();
        }
        for (SegmentReason candidate : values()) {
            if (candidate.wireValue.equals(value)) {
                return Optional.of(candidate);
            }
        }
        return Optional.empty();
    }
}
