package com.taticanalytics.io.dto;

import com.fasterxml.jackson.annotation.JsonProperty;

/**
 * DTO for an entry in the optional {@code segments} array in Tracking JSON v2.
 */
public record SegmentDTO(
        @JsonProperty("start_frame") Integer startFrame,
        @JsonProperty("end_frame") Integer endFrame,
        @JsonProperty("usable") Boolean usable,
        @JsonProperty("reason") String reason
) {
}
