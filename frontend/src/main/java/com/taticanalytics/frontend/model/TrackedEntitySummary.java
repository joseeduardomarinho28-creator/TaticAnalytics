package com.taticanalytics.frontend.model;

import com.fasterxml.jackson.annotation.JsonCreator;
import com.fasterxml.jackson.annotation.JsonIgnoreProperties;
import com.fasterxml.jackson.annotation.JsonProperty;

@JsonIgnoreProperties(ignoreUnknown = true)
public record TrackedEntitySummary(
        int id,
        String type,
        @JsonProperty("team_id") Integer teamId,
        @JsonProperty("frame_count") int frameCount) {

    public TrackedEntitySummary {
        if (type == null || type.isBlank()) {
            throw new IllegalArgumentException("O campo 'type' da entidade não pode ser nulo ou vazio.");
        }
        if (frameCount < 0) {
            throw new IllegalArgumentException("O campo 'frame_count' da entidade não pode ser negativo.");
        }
    }

    @JsonCreator
    public static TrackedEntitySummary fromJson(
            @JsonProperty("id") Integer id,
            @JsonProperty("type") String type,
            @JsonProperty("team_id") Integer teamId,
            @JsonProperty("frame_count") Integer frameCount) {
        if (id == null) {
            throw new IllegalArgumentException("O campo 'id' da entidade é obrigatório.");
        }
        if (frameCount == null) {
            throw new IllegalArgumentException("O campo 'frame_count' da entidade é obrigatório.");
        }
        return new TrackedEntitySummary(id, type, teamId, frameCount);
    }
}
