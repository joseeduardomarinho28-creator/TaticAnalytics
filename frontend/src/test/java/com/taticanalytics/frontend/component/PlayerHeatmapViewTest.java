package com.taticanalytics.frontend.component;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.taticanalytics.frontend.component.PlayerHeatmapView.DetailLevel;
import org.junit.jupiter.api.Test;

class PlayerHeatmapViewTest {
    @Test
    void formatsTheLegendMaximumInBrazilianPortuguese() {
        assertEquals("4 s", PlayerHeatmapView.formatSeconds(4));
        assertEquals("0,7 s", PlayerHeatmapView.formatSeconds(0.7));
        assertEquals("0,734 s", PlayerHeatmapView.formatSeconds(0.7341));
        assertEquals("1.234,5 s", PlayerHeatmapView.formatSeconds(1234.5));
        assertEquals("0,001 s", PlayerHeatmapView.formatSeconds(0.001));
        assertEquals("5E-4 s", PlayerHeatmapView.formatSeconds(0.0005));
        assertEquals("1,25E6 s", PlayerHeatmapView.formatSeconds(1_250_000));
    }

    @Test
    void exposesThreeOrderedDetailLevelsWithMediumMatchingDefaultGrid() {
        assertEquals(3, DetailLevel.values().length);
        assertEquals(4, DetailLevel.ZONES.rows());
        assertEquals(6, DetailLevel.ZONES.cols());
        assertEquals(10, DetailLevel.MEDIUM.rows());
        assertEquals(15, DetailLevel.MEDIUM.cols());
        assertEquals(20, DetailLevel.DETAILED.rows());
        assertEquals(30, DetailLevel.DETAILED.cols());
        assertTrue(DetailLevel.ZONES.rows() < DetailLevel.MEDIUM.rows()
                && DetailLevel.MEDIUM.rows() < DetailLevel.DETAILED.rows());
        assertTrue(DetailLevel.ZONES.cols() < DetailLevel.MEDIUM.cols()
                && DetailLevel.MEDIUM.cols() < DetailLevel.DETAILED.cols());
    }
}
