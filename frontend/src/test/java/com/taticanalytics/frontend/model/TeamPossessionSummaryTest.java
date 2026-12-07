package com.taticanalytics.frontend.model;

import static com.taticanalytics.frontend.text.UiText.text;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.util.Collections;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;
import org.junit.jupiter.params.provider.ValueSource;

class TeamPossessionSummaryTest {

    @Test
    void computesPercentagesRatiosAndDurationsForBothTeams() {
        TeamPossessionSummary summary = TeamPossessionSummary.fromApiResponse(Map.of(1, 90.0, 2, 60.0));

        assertEquals(TeamPossessionSummary.State.AVAILABLE, summary.state());
        assertTrue(summary.hasComparableData());
        assertTrue(summary.team1Reported());
        assertTrue(summary.team2Reported());
        assertFalse(summary.isSingleTeamReported());
        assertFalse(summary.isSingleTeamPossession());
        assertEquals(90.0, summary.team1Seconds());
        assertEquals(60.0, summary.team2Seconds());
        assertEquals(150.0, summary.totalAttributedSeconds());
        assertEquals(0.6, summary.team1Ratio(), 1e-9);
        assertEquals(0.4, summary.team2Ratio(), 1e-9);
        assertEquals(60.0, summary.team1Percentage(), 1e-9);
        assertEquals(40.0, summary.team2Percentage(), 1e-9);
        assertEquals("60,0%", summary.team1PercentageText());
        assertEquals("40,0%", summary.team2PercentageText());
        assertEquals("01:30", summary.team1DurationText());
        assertEquals("01:00", summary.team2DurationText());
        assertEquals("02:30", summary.totalAttributedDurationText());
        assertTrue(summary.unexpectedTeamIds().isEmpty());
    }

    @Test
    void keepsDisplayedPercentagesSummingToOneHundredPercent() {
        TeamPossessionSummary thirds = TeamPossessionSummary.fromApiResponse(Map.of(1, 2.0, 2, 1.0));
        assertEquals("66,7%", thirds.team1PercentageText());
        assertEquals("33,3%", thirds.team2PercentageText());
        assertEquals(100.0, thirds.team1Percentage() + thirds.team2Percentage(), 1e-9);

        TeamPossessionSummary halfway = TeamPossessionSummary.fromApiResponse(Map.of(1, 50.05, 2, 49.95));
        assertEquals("50,1%", halfway.team1PercentageText());
        assertEquals("49,9%", halfway.team2PercentageText());
        assertEquals(100.0, halfway.team1Percentage() + halfway.team2Percentage(), 1e-9);
    }

    @Test
    void displaysSubSecondDurationsAndTheirTotalWithMillisecondPrecision() {
        TeamPossessionSummary summary = TeamPossessionSummary.fromApiResponse(Map.of(1, 0.433, 2, 0.367));

        assertEquals(TeamPossessionSummary.State.AVAILABLE, summary.state());
        assertEquals("54,1%", summary.team1PercentageText());
        assertEquals("45,9%", summary.team2PercentageText());
        assertEquals("00:00,433", summary.team1DurationText());
        assertEquals("00:00,367", summary.team2DurationText());
        assertEquals("00:00,800", summary.totalAttributedDurationText());
        assertEquals("00:00", TeamPossessionSummary.formatDuration(0.433));
        assertEquals("0,43 s", TeamPossessionSummary.formatExactSeconds(0.433));
    }

    @Test
    void handlesSingleTeamMapForTeamOneOnly() {
        TeamPossessionSummary summary = TeamPossessionSummary.fromApiResponse(Map.of(1, 75.0));

        assertEquals(TeamPossessionSummary.State.AVAILABLE, summary.state());
        assertTrue(summary.team1Reported());
        assertFalse(summary.team2Reported());
        assertTrue(summary.isSingleTeamReported());
        assertTrue(summary.isSingleTeamPossession());
        assertEquals(1.0, summary.team1Ratio(), 1e-9);
        assertEquals(0.0, summary.team2Ratio(), 1e-9);
        assertEquals("100,0%", summary.team1PercentageText());
        assertEquals("0,0%", summary.team2PercentageText());
        assertEquals("01:15", summary.team1DurationText());
        assertEquals("00:00", summary.team2DurationText());
        assertEquals("01:15", summary.totalAttributedDurationText());
    }

    @Test
    void handlesSingleTeamMapForTeamTwoOnly() {
        TeamPossessionSummary summary = TeamPossessionSummary.fromApiResponse(Map.of(2, 30.0));

        assertEquals(TeamPossessionSummary.State.AVAILABLE, summary.state());
        assertFalse(summary.team1Reported());
        assertTrue(summary.team2Reported());
        assertTrue(summary.isSingleTeamReported());
        assertTrue(summary.isSingleTeamPossession());
        assertEquals(0.0, summary.team1Ratio(), 1e-9);
        assertEquals(1.0, summary.team2Ratio(), 1e-9);
        assertEquals("0,0%", summary.team1PercentageText());
        assertEquals("100,0%", summary.team2PercentageText());
        assertEquals("00:00", summary.team1DurationText());
        assertEquals("00:30", summary.team2DurationText());
        assertEquals("00:30", summary.totalAttributedDurationText());
    }

    @Test
    void handlesBothTeamsReportedWhenOneHasZeroSeconds() {
        TeamPossessionSummary summary = TeamPossessionSummary.fromApiResponse(Map.of(1, 42.3, 2, 0.0));

        assertEquals(TeamPossessionSummary.State.AVAILABLE, summary.state());
        assertTrue(summary.team1Reported());
        assertTrue(summary.team2Reported());
        assertFalse(summary.isSingleTeamReported());
        assertTrue(summary.isSingleTeamPossession());
        assertEquals("100,0%", summary.team1PercentageText());
        assertEquals("0,0%", summary.team2PercentageText());
        assertEquals("00:42,300", summary.team1DurationText());
        assertEquals("00:00", summary.team2DurationText());
    }

    @Test
    void handlesEmptyMapWithoutDivisionByZero() {
        TeamPossessionSummary summary = TeamPossessionSummary.fromApiResponse(Map.of());

        assertEquals(TeamPossessionSummary.State.EMPTY, summary.state());
        assertFalse(summary.hasComparableData());
        assertEquals(0.0, summary.team1Ratio());
        assertEquals(0.0, summary.team2Ratio());
        assertEquals(text("value.unavailable"), summary.team1PercentageText());
        assertEquals(text("value.unavailable"), summary.team2PercentageText());
        assertEquals("00:00", summary.team1DurationText());
        assertEquals("00:00", summary.team2DurationText());
    }

    @Test
    void handlesZeroTotalMapsWithoutDivisionByZero() {
        List<Map<Integer, Double>> zeroMaps = List.of(
                Map.of(1, 0.0),
                Map.of(2, 0.0),
                Map.of(1, 0.0, 2, 0.0),
                Map.of(1, -0.0, 2, -0.0));
        for (Map<Integer, Double> zeroMap : zeroMaps) {
            TeamPossessionSummary summary = TeamPossessionSummary.fromApiResponse(zeroMap);
            assertEquals(TeamPossessionSummary.State.ZERO_TOTAL, summary.state());
            assertFalse(summary.hasComparableData());
            assertEquals(0.0, summary.team1Ratio());
            assertEquals(0.0, summary.team2Ratio());
            assertEquals(text("value.unavailable"), summary.team1PercentageText());
            assertEquals(text("value.unavailable"), summary.team2PercentageText());
            assertEquals("00:00", summary.totalAttributedDurationText());
        }
    }

    @Test
    void recordsUnexpectedTeamIdsAndSeparatesUncomparableMaps() {
        TeamPossessionSummary noComparable = TeamPossessionSummary.fromApiResponse(Map.of(3, 12.0, 9, 4.0));
        assertEquals(TeamPossessionSummary.State.NO_COMPARABLE_TEAMS, noComparable.state());
        assertFalse(noComparable.hasComparableData());
        assertEquals(Set.of(3, 9), noComparable.unexpectedTeamIds());

        TeamPossessionSummary mixed = TeamPossessionSummary.fromApiResponse(Map.of(1, 6.0, 2, 4.0, 3, 5.0));
        assertEquals(TeamPossessionSummary.State.AVAILABLE, mixed.state());
        assertEquals("60,0%", mixed.team1PercentageText());
        assertEquals("40,0%", mixed.team2PercentageText());
        assertEquals(Set.of(3), mixed.unexpectedTeamIds());
    }

    @Test
    void rejectsNullOrInvalidMapEntries() {
        assertThrows(IllegalArgumentException.class, () -> TeamPossessionSummary.fromApiResponse(null));

        Map<Integer, Double> nullKey = new HashMap<>();
        nullKey.put(null, 10.0);
        assertThrows(IllegalArgumentException.class, () -> TeamPossessionSummary.fromApiResponse(nullKey));

        Map<Integer, Double> nullValue = new HashMap<>();
        nullValue.put(1, null);
        assertThrows(IllegalArgumentException.class, () -> TeamPossessionSummary.fromApiResponse(nullValue));

        assertThrows(IllegalArgumentException.class,
                () -> TeamPossessionSummary.fromApiResponse(Map.of(1, -0.1, 2, 5.0)));
        assertThrows(IllegalArgumentException.class,
                () -> TeamPossessionSummary.fromApiResponse(Collections.singletonMap(1, Double.NaN)));
        assertThrows(IllegalArgumentException.class,
                () -> TeamPossessionSummary.fromApiResponse(Collections.singletonMap(1, Double.POSITIVE_INFINITY)));
        assertThrows(IllegalArgumentException.class,
                () -> TeamPossessionSummary.fromApiResponse(Collections.singletonMap(2, Double.NEGATIVE_INFINITY)));
        assertThrows(IllegalArgumentException.class,
                () -> TeamPossessionSummary.fromApiResponse(Map.of(1, 1e308, 2, 1e308)));
        assertThrows(IllegalArgumentException.class,
                () -> TeamPossessionSummary.fromApiResponse(Map.of(1, 1e20)));
    }

    @Test
    void preservesSmallSharesAndDisclosesRoundingAtDisplayPrecision() {
        TeamPossessionSummary tiny = TeamPossessionSummary.fromApiResponse(Map.of(1, 5400.0, 2, 0.0004));
        assertEquals("> 99,9%", tiny.team1PercentageText());
        assertEquals("< 0,1%", tiny.team2PercentageText());
        assertEquals("< 00:00,001", tiny.team2DurationText());
        assertTrue(tiny.team2Ratio() > 0.0);

        TeamPossessionSummary rounded = TeamPossessionSummary.fromApiResponse(Map.of(1, 59.9996, 2, 0.0006));
        assertEquals("01:00", rounded.team1DurationText());
        assertEquals("00:00,001", rounded.team2DurationText());
        assertEquals("01:00", rounded.totalAttributedDurationText());
        assertTrue(rounded.hasDurationRoundingDifference());
    }

    @Test
    void retainsFractionsOnBothSidesOfMinuteAndSecondBoundaries() {
        TeamPossessionSummary seconds = TeamPossessionSummary.fromApiResponse(Map.of(1, 1.4, 2, 1.4));
        assertEquals("00:01,400", seconds.team1DurationText());
        assertEquals("00:01,400", seconds.team2DurationText());
        assertEquals("00:02,800", seconds.totalAttributedDurationText());

        TeamPossessionSummary minute = TeamPossessionSummary.fromApiResponse(Map.of(1, 59.5, 2, 59.4));
        assertEquals("00:59,500", minute.team1DurationText());
        assertEquals("00:59,400", minute.team2DurationText());
        assertEquals("01:58,900", minute.totalAttributedDurationText());
        assertFalse(minute.hasDurationRoundingDifference());
    }

    @ParameterizedTest
    @CsvSource({
            "0.0, 00:00",
            "-0.0, 00:00",
            "0.49, 00:00",
            "0.5, 00:01",
            "59.4, 00:59",
            "59.5, 01:00",
            "60.0, 01:00",
            "90.0, 01:30",
            "125.0, 02:05",
            "3661.0, 61:01",
            "5400.0, 90:00"
    })
    void formatsDurationsAsMmSs(double seconds, String expected) {
        assertEquals(expected, TeamPossessionSummary.formatDuration(seconds));
    }

    @ParameterizedTest
    @ValueSource(doubles = {-1.0, -0.001, Double.NaN, Double.POSITIVE_INFINITY, Double.NEGATIVE_INFINITY})
    void rejectsInvalidDurationsAndPercentages(double invalid) {
        assertThrows(IllegalArgumentException.class, () -> TeamPossessionSummary.formatDuration(invalid));
        assertThrows(IllegalArgumentException.class, () -> TeamPossessionSummary.formatDisplayDuration(invalid));
        assertThrows(IllegalArgumentException.class, () -> TeamPossessionSummary.formatPercentage(invalid));
        assertThrows(IllegalArgumentException.class, () -> TeamPossessionSummary.formatExactSeconds(invalid));
    }
}
