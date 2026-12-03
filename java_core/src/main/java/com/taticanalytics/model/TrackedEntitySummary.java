package com.taticanalytics.model;

import com.fasterxml.jackson.annotation.JsonInclude;
import com.fasterxml.jackson.annotation.JsonProperty;

public record TrackedEntitySummary(
        int id,
        String type,
        @JsonInclude(JsonInclude.Include.ALWAYS) @JsonProperty("team_id") Integer teamId,
        @JsonProperty("frame_count") int frameCount) {
}
