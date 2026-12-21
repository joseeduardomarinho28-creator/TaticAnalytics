package com.taticanalytics.io.dto;

import com.fasterxml.jackson.annotation.JsonProperty;

/**
 * DTO for a frame's {@code calibration} object in Tracking JSON v2.
 */
public record CalibrationDTO(
        @JsonProperty("source") String source,
        @JsonProperty("disagreement_metres") Double disagreementMetres
) {
}
