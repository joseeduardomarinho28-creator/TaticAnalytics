package com.taticanalytics.frontend.controller;

import static com.taticanalytics.frontend.text.UiText.text;
import static org.junit.jupiter.api.Assertions.assertEquals;

import org.junit.jupiter.api.Test;

class HomeControllerTest {
    private static final String MATCH_ID = "d397f39a-cf9c-4f65-b376-96ce5d0bbfc8";

    @Test
    void formatsSampleAndUploadedMatchUsingFilenameWhenAvailable() {
        assertEquals(text("match.sample"), HomeController.formatMatch(null, null));
        assertEquals(text("match.sample"), HomeController.formatMatch(null, "partida.json"));
        assertEquals(text("match.uploaded", "final-campeonato.json"),
                HomeController.formatMatch(MATCH_ID, "  final-campeonato.json  "));
        assertEquals(text("match.uploaded", MATCH_ID), HomeController.formatMatch(MATCH_ID, null));
        assertEquals(text("match.uploaded", MATCH_ID), HomeController.formatMatch(MATCH_ID, "   "));
    }
}
