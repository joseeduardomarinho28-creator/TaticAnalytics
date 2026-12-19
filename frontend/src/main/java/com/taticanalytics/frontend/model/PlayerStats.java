package com.taticanalytics.frontend.model;

import com.fasterxml.jackson.annotation.JsonCreator;
import com.fasterxml.jackson.annotation.JsonIgnoreProperties;
import com.fasterxml.jackson.annotation.JsonProperty;

@JsonIgnoreProperties(ignoreUnknown = true)
public record PlayerStats(
        double totalDistance,
        Double maxSpeed,
        Double maxSpeedKmh,
        int sprintCount,
        Double maxAcceleration,
        Double maxDeceleration,
        int accelerationCount,
        int decelerationCount,
        double highIntensityDistance,
        int discardedAccelerationSamples) {

    public PlayerStats(double totalDistance, Double maxSpeed, Double maxSpeedKmh) {
        this(totalDistance, maxSpeed, maxSpeedKmh, 0);
    }

    public PlayerStats(double totalDistance, Double maxSpeed, Double maxSpeedKmh, int sprintCount) {
        this(totalDistance, maxSpeed, maxSpeedKmh, sprintCount, null, null, 0, 0, 0.0, 0);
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
        if (maxAcceleration != null && (!Double.isFinite(maxAcceleration) || maxAcceleration < 0.0)) {
            throw new IllegalArgumentException("O campo 'maxAcceleration' deve ser um número finito não negativo.");
        }
        if (maxDeceleration != null && (!Double.isFinite(maxDeceleration) || maxDeceleration < 0.0)) {
            throw new IllegalArgumentException("O campo 'maxDeceleration' deve ser um número finito não negativo.");
        }
        if (accelerationCount < 0) {
            throw new IllegalArgumentException("O campo 'accelerationCount' não pode ser negativo.");
        }
        if (decelerationCount < 0) {
            throw new IllegalArgumentException("O campo 'decelerationCount' não pode ser negativo.");
        }
        if (!Double.isFinite(highIntensityDistance) || highIntensityDistance < 0.0) {
            throw new IllegalArgumentException("O campo 'highIntensityDistance' deve ser um número finito não negativo.");
        }
        if (discardedAccelerationSamples < 0) {
            throw new IllegalArgumentException("O campo 'discardedAccelerationSamples' não pode ser negativo.");
        }
    }

    @JsonCreator
    public static PlayerStats fromJson(
            @JsonProperty("totalDistance") Double totalDistance,
            @JsonProperty(value = "maxSpeed", required = true) Double maxSpeed,
            @JsonProperty("maxSpeedKmh") Double maxSpeedKmh,
            @JsonProperty("sprintCount") Integer sprintCount,
            @JsonProperty("maxAcceleration") Double maxAcceleration,
            @JsonProperty("maxDeceleration") Double maxDeceleration,
            @JsonProperty("accelerationCount") Integer accelerationCount,
            @JsonProperty("decelerationCount") Integer decelerationCount,
            @JsonProperty("highIntensityDistance") Double highIntensityDistance,
            @JsonProperty("discardedAccelerationSamples") Integer discardedAccelerationSamples) {
        if (totalDistance == null) {
            throw new IllegalArgumentException("O campo 'totalDistance' é obrigatório.");
        }
        if (maxSpeed == null && maxSpeedKmh != null) {
            throw new IllegalArgumentException("Os campos de velocidade devem indicar a mesma disponibilidade.");
        }
        if (maxSpeed != null && maxSpeedKmh == null) {
            maxSpeedKmh = maxSpeed * 3.6;
        }
        return new PlayerStats(
                totalDistance,
                maxSpeed,
                maxSpeedKmh,
                sprintCount == null ? 0 : sprintCount,
                maxAcceleration,
                maxDeceleration,
                accelerationCount == null ? 0 : accelerationCount,
                decelerationCount == null ? 0 : decelerationCount,
                highIntensityDistance == null ? 0.0 : highIntensityDistance,
                discardedAccelerationSamples == null ? 0 : discardedAccelerationSamples);
    }
}
