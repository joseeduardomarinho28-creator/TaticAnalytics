package com.taticanalytics.frontend.controller;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNull;

import org.junit.jupiter.api.Test;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.taticanalytics.frontend.model.PlayerStats;
import com.taticanalytics.frontend.text.UiText;

class PlayerStatsControllerTest {

    @Test
    void missingHighIntensityAndAccelerationFieldsDeserializeAsNull() throws Exception {
        String legacyJson = """
                {"totalDistance": 120.5, "maxSpeed": 6.0, "maxSpeedKmh": 21.6, "sprintCount": 1}
                """;
        PlayerStats stats = new ObjectMapper().readValue(legacyJson, PlayerStats.class);

        assertNull(stats.highIntensityDistance());
        assertNull(stats.maxAcceleration());
        assertNull(stats.maxDeceleration());
        assertEquals(0, stats.accelerationCount());
        assertEquals(0, stats.decelerationCount());
    }

    @Test
    void unavailableHighIntensityAndAccelerationFormatAsUnavailable() {
        assertEquals(UiText.text("value.unavailable"), PlayerStatsController.formatHighIntensity(null));
        assertEquals(UiText.text("value.unavailable"), PlayerStatsController.formatAccelerationValue(null));
        assertEquals(UiText.text("stats.acceleration.window"), PlayerStatsController.formatAccelerationNote(null, 0));
        assertEquals(UiText.text("stats.deceleration.window"), PlayerStatsController.formatDecelerationNote(null, 0));
    }

    @Test
    void availableHighIntensityAndAccelerationFormatValuesAndEffortCounts() {
        assertEquals("645 m", PlayerStatsController.formatHighIntensity(645.0));
        assertEquals(String.format(UiText.locale(), "%.1f m/s²", 4.3),
                PlayerStatsController.formatAccelerationValue(4.3));
        assertEquals(UiText.text("stats.acceleration.efforts", 14),
                PlayerStatsController.formatAccelerationNote(4.3, 14));
        assertEquals(UiText.text("stats.deceleration.efforts", 18),
                PlayerStatsController.formatDecelerationNote(5.1, 18));
    }
}
