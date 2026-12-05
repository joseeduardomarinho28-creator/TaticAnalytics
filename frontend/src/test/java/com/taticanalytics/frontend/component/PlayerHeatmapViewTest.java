package com.taticanalytics.frontend.component;

import static org.junit.jupiter.api.Assertions.assertEquals;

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
}
