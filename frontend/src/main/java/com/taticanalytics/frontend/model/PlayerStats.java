package com.taticanalytics.frontend.model;

import com.fasterxml.jackson.annotation.JsonCreator;
import com.fasterxml.jackson.annotation.JsonIgnoreProperties;
import com.fasterxml.jackson.annotation.JsonProperty;

@JsonIgnoreProperties(ignoreUnknown = true)
public record PlayerStats(
        double totalDistance,
        double maxSpeed,
        double maxSpeedKmh) {

    public PlayerStats {
        if (!Double.isFinite(totalDistance)) {
            throw new IllegalArgumentException("O campo 'totalDistance' deve ser um número finito.");
        }
        if (!Double.isFinite(maxSpeed)) {
            throw new IllegalArgumentException("O campo 'maxSpeed' deve ser um número finito.");
        }
        if (!Double.isFinite(maxSpeedKmh)) {
            throw new IllegalArgumentException("O campo 'maxSpeedKmh' deve ser um número finito.");
        }
    }

    @JsonCreator
    public static PlayerStats fromJson(
            @JsonProperty("totalDistance") Double totalDistance,
            @JsonProperty("maxSpeed") Double maxSpeed,
            @JsonProperty("maxSpeedKmh") Double maxSpeedKmh) {
        if (totalDistance == null) {
            throw new IllegalArgumentException("O campo 'totalDistance' é obrigatório.");
        }
        if (maxSpeed == null) {
            throw new IllegalArgumentException("O campo 'maxSpeed' é obrigatório.");
        }
        double resolvedMaxSpeedKmh = maxSpeedKmh != null ? maxSpeedKmh : maxSpeed * 3.6;
        return new PlayerStats(totalDistance, maxSpeed, resolvedMaxSpeedKmh);
    }
}
