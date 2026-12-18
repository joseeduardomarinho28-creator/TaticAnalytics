package com.taticanalytics.frontend.model;

import com.fasterxml.jackson.annotation.JsonCreator;
import com.fasterxml.jackson.annotation.JsonIgnoreProperties;
import com.fasterxml.jackson.annotation.JsonProperty;

@JsonIgnoreProperties(ignoreUnknown = true)
public record PlayerStats(
        double totalDistance,
        Double maxSpeed,
        Double maxSpeedKmh,
        int sprintCount) {

    public PlayerStats(double totalDistance, Double maxSpeed, Double maxSpeedKmh) {
        this(totalDistance, maxSpeed, maxSpeedKmh, 0);
    }

    public PlayerStats {
        if (!Double.isFinite(totalDistance)) {
            throw new IllegalArgumentException("O campo 'totalDistance' deve ser um número finito.");
        }
        if (maxSpeed != null && !Double.isFinite(maxSpeed)) {
            throw new IllegalArgumentException("O campo 'maxSpeed' deve ser um número finito.");
        }
        if (maxSpeedKmh != null && !Double.isFinite(maxSpeedKmh)) {
            throw new IllegalArgumentException("O campo 'maxSpeedKmh' deve ser um número finito.");
        }
        if (sprintCount < 0) {
            throw new IllegalArgumentException("O campo 'sprintCount' não pode ser negativo.");
        }
    }

    @JsonCreator
    public static PlayerStats fromJson(
            @JsonProperty("totalDistance") Double totalDistance,
            @JsonProperty(value = "maxSpeed", required = true) Double maxSpeed,
            @JsonProperty("maxSpeedKmh") Double maxSpeedKmh,
            @JsonProperty("sprintCount") Integer sprintCount) {
        if (totalDistance == null) {
            throw new IllegalArgumentException("O campo 'totalDistance' é obrigatório.");
        }
        if (maxSpeed == null && maxSpeedKmh != null) {
            throw new IllegalArgumentException("Os campos de velocidade devem indicar a mesma disponibilidade.");
        }
        if (maxSpeed != null && maxSpeedKmh == null) {
            maxSpeedKmh = maxSpeed * 3.6;
        }
        return new PlayerStats(totalDistance, maxSpeed, maxSpeedKmh, sprintCount == null ? 0 : sprintCount);
    }
}
