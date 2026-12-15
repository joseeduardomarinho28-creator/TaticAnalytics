package com.taticanalytics.frontend.controller;

import static com.taticanalytics.frontend.text.UiText.text;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.util.List;
import java.util.Map;

import com.taticanalytics.frontend.client.ApiClientException;
import com.taticanalytics.frontend.model.PlayerPossessionRow;
import com.taticanalytics.frontend.model.TrackedEntitySummary;
import org.junit.jupiter.api.Test;

class PlayerPossessionControllerTest {
    @Test
    void joinsTeamsFromPlayerEntitiesOnlyAndOrdersByPossession() {
        var rows = PlayerPossessionController.buildRows(
                Map.of(5, 1.0, 7, 6.0, 9, 1.0),
                List.of(new TrackedEntitySummary(5, "referee", 99, 3),
                        new TrackedEntitySummary(5, "player", 2, 3),
                        new TrackedEntitySummary(7, "ball", 98, 3),
                        new TrackedEntitySummary(7, "player", null, 3),
                        new TrackedEntitySummary(3, "player", 1, 3)));

        assertEquals(List.of(
                new PlayerPossessionRow(7, null, 6, 75),
                new PlayerPossessionRow(5, 2, 1, 12.5),
                new PlayerPossessionRow(9, null, 1, 12.5)), rows);
    }

    @Test
    void handlesNoPossessionAndAZeroTotal() {
        assertTrue(PlayerPossessionController.buildRows(Map.of(), List.of()).isEmpty());

        var rows = PlayerPossessionController.buildRows(Map.of(2, 0.0, 1, 0.0), List.of());
        assertEquals(List.of(new PlayerPossessionRow(1, null, 0, 0), new PlayerPossessionRow(2, null, 0, 0)), rows);
    }

    @Test
    void normalizesNegativeZero() {
        var rows = PlayerPossessionController.buildRows(Map.of(1, 10.0, 2, -0.0), List.of());

        // Record equality distinguishes -0.0 from 0.0.
        assertEquals(new PlayerPossessionRow(2, null, 0.0, 0.0), rows.get(1));
        assertEquals("0,0%", PlayerPossessionController.formatPercentage(rows.get(1).percentage()));
    }

    @Test
    void rejectsImpossibleTimes() {
        assertThrows(ApiClientException.class,
                () -> PlayerPossessionController.buildRows(Map.of(1, -0.1), List.of()));
        assertThrows(ApiClientException.class, () -> PlayerPossessionController.buildRows(
                Map.of(1, Double.MAX_VALUE, 2, Double.MAX_VALUE), List.of()));
    }

    @Test
    void formatsTimePercentageAndTeam() {
        assertEquals("00:00", PlayerPossessionController.formatTime(0));
        assertEquals("<00:01", PlayerPossessionController.formatTime(0.001));
        assertEquals("<00:01", PlayerPossessionController.formatTime(0.467));
        assertEquals("00:01", PlayerPossessionController.formatTime(0.5));
        assertEquals("01:00", PlayerPossessionController.formatTime(59.6));
        assertEquals("02:05", PlayerPossessionController.formatTime(125.2));
        assertEquals("100:00", PlayerPossessionController.formatTime(6000));
        assertEquals("0,0%", PlayerPossessionController.formatPercentage(0));
        assertEquals("33,3%", PlayerPossessionController.formatPercentage(100.0 / 3));
        assertEquals("100,0%", PlayerPossessionController.formatPercentage(100));
        assertEquals(text("teamPossession.team2"), PlayerPossessionController.formatTeam(2));
        assertEquals(text("table.team.unknown"), PlayerPossessionController.formatTeam(null));
    }

    @Test
    void parsesTheRadiusWithinTheApiContract() {
        assertNull(PlayerPossessionController.parseRadius(null));
        assertNull(PlayerPossessionController.parseRadius("  "));
        assertEquals(2.5, PlayerPossessionController.parseRadius(" 2,5 "));
        assertEquals(2.5, PlayerPossessionController.parseRadius("2.5"));
        assertEquals(0.5, PlayerPossessionController.parseRadius(",5"));
        assertEquals(49.999, PlayerPossessionController.parseRadius("49,999"));
        for (String invalid : List.of("0", "0,0", "50", "50.1", "-1", "NaN", "Infinity", "1e1", "2d",
                "0x1p1", "1.000,5", "dois", ".", "9".repeat(400))) {
            var error = assertThrows(IllegalArgumentException.class,
                    () -> PlayerPossessionController.parseRadius(invalid), invalid);
            assertEquals(PlayerPossessionController.invalidRadiusMessage(), error.getMessage());
        }
    }
}
