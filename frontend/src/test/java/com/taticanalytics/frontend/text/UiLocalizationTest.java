package com.taticanalytics.frontend.text;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Map;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import com.taticanalytics.frontend.model.TeamPossessionSummary;
import com.taticanalytics.frontend.ranking.RankingText;

class UiLocalizationTest {

    @AfterEach
    void restorePortuguese() {
        UiText.setLanguage(UiLanguage.PT_BR);
    }

    @Test
    void preferencesDefaultsToPortugueseWhenFileDoesNotExist(@TempDir Path dir) {
        UiPreferences preferences = new UiPreferences(dir.resolve("preferences.properties"));
        assertEquals(UiLanguage.PT_BR, preferences.loadLanguage());
    }

    @Test
    void preferencesPersistsLanguageChoiceAcrossInstances(@TempDir Path dir) throws IOException {
        Path file = dir.resolve("nested/preferences.properties");
        UiPreferences writer = new UiPreferences(file);
        writer.saveLanguage(UiLanguage.EN);

        UiPreferences reader = new UiPreferences(file);
        assertEquals(UiLanguage.EN, reader.loadLanguage());

        writer.saveLanguage(UiLanguage.PT_BR);
        assertEquals(UiLanguage.PT_BR, reader.loadLanguage());
    }

    @Test
    void preferencesFallsBackToPortugueseForUnknownValues(@TempDir Path dir) throws IOException {
        Path file = dir.resolve("preferences.properties");
        Files.writeString(file, "language=xx-UNKNOWN\n", StandardCharsets.UTF_8);

        assertEquals(UiLanguage.PT_BR, new UiPreferences(file).loadLanguage());
    }

    @Test
    void preferencesFallsBackToPortugueseForEmptyFile(@TempDir Path dir) throws IOException {
        Path file = dir.resolve("preferences.properties");
        Files.writeString(file, "", StandardCharsets.UTF_8);

        assertEquals(UiLanguage.PT_BR, new UiPreferences(file).loadLanguage());
    }

    @Test
    void preferencesHandlesMalformedUnicodeEscapeWithoutDeletingUserFile(@TempDir Path dir) throws IOException {
        Path file = dir.resolve("preferences.properties");
        String malformed = "language=\\u00ZZ\n";
        Files.writeString(file, malformed, StandardCharsets.UTF_8);

        UiPreferences preferences = new UiPreferences(file);
        assertEquals(UiLanguage.PT_BR, preferences.loadLanguage());
        assertEquals(malformed, Files.readString(file, StandardCharsets.UTF_8));

        // Saving a new choice still succeeds cleanly despite the malformed previous content.
        preferences.saveLanguage(UiLanguage.EN);
        assertEquals(UiLanguage.EN, preferences.loadLanguage());
    }

    @Test
    void preferencesFailsCleanlyWhenTargetIsNotWritable(@TempDir Path dir) throws IOException {
        Path directoryAsTarget = Files.createDirectory(dir.resolve("readonly-target"));
        UiPreferences preferences = new UiPreferences(directoryAsTarget);

        assertEquals(UiLanguage.PT_BR, preferences.loadLanguage());
        assertThrows(IOException.class, () -> preferences.saveLanguage(UiLanguage.EN));
        try (var entries = Files.list(dir)) {
            assertTrue(entries.noneMatch(p -> p.getFileName().toString().endsWith(".tmp")),
                    "Temporary files must be cleaned up on write failure");
        }
    }

    @Test
    void languageFromCodeAcceptsCommonVariants() {
        assertEquals(UiLanguage.EN, UiLanguage.fromCode("en"));
        assertEquals(UiLanguage.EN, UiLanguage.fromCode("en-US"));
        assertEquals(UiLanguage.EN, UiLanguage.fromCode("EN_us"));
        assertEquals(UiLanguage.PT_BR, UiLanguage.fromCode("pt"));
        assertEquals(UiLanguage.PT_BR, UiLanguage.fromCode("pt-BR"));
        assertEquals(UiLanguage.PT_BR, UiLanguage.fromCode("pt_BR"));
        assertEquals(UiLanguage.PT_BR, UiLanguage.fromCode(null));
        assertEquals(UiLanguage.PT_BR, UiLanguage.fromCode("  "));
    }

    @Test
    void formatsOrdinalsForPortugueseAndEnglish() {
        assertEquals("1º", UiText.formatOrdinal(1, UiLanguage.PT_BR));
        assertEquals("2º", UiText.formatOrdinal(2, UiLanguage.PT_BR));
        assertEquals("1st", UiText.formatOrdinal(1, UiLanguage.EN));
        assertEquals("2nd", UiText.formatOrdinal(2, UiLanguage.EN));
        assertEquals("3rd", UiText.formatOrdinal(3, UiLanguage.EN));
        assertEquals("4th", UiText.formatOrdinal(4, UiLanguage.EN));
        assertEquals("11th", UiText.formatOrdinal(11, UiLanguage.EN));
        assertEquals("12th", UiText.formatOrdinal(12, UiLanguage.EN));
        assertEquals("13th", UiText.formatOrdinal(13, UiLanguage.EN));
        assertEquals("21st", UiText.formatOrdinal(21, UiLanguage.EN));
        assertEquals("22nd", UiText.formatOrdinal(22, UiLanguage.EN));
        assertEquals("23rd", UiText.formatOrdinal(23, UiLanguage.EN));
    }

    @Test
    void switchesLocaleDependentNumberAndDurationFormatting() {
        UiText.setLanguage(UiLanguage.PT_BR);
        assertEquals("1.234 m", RankingText.meters(1234.4));
        assertEquals("57,1%", TeamPossessionSummary.formatPercentage(57.1));
        assertEquals("12,35 s", TeamPossessionSummary.formatExactSeconds(12.346));
        assertEquals("00:01,250", TeamPossessionSummary.formatDisplayDuration(1.25));
        assertEquals("< 00:00,001", TeamPossessionSummary.formatDisplayDuration(0.0001));
        TeamPossessionSummary ptTiny = TeamPossessionSummary.fromApiResponse(Map.of(1, 0.0001, 2, 100.0));
        assertEquals("< 0,1%", ptTiny.team1PercentageText());
        assertEquals("> 99,9%", ptTiny.team2PercentageText());

        UiText.setLanguage(UiLanguage.EN);
        assertEquals("1,234 m", RankingText.meters(1234.4));
        assertEquals("57.1%", TeamPossessionSummary.formatPercentage(57.1));
        assertEquals("12.35 s", TeamPossessionSummary.formatExactSeconds(12.346));
        assertEquals("00:01.250", TeamPossessionSummary.formatDisplayDuration(1.25));
        assertEquals("< 00:00.001", TeamPossessionSummary.formatDisplayDuration(0.0001));
        TeamPossessionSummary enTiny = TeamPossessionSummary.fromApiResponse(Map.of(1, 0.0001, 2, 100.0));
        assertEquals("< 0.1%", enTiny.team1PercentageText());
        assertEquals("> 99.9%", enTiny.team2PercentageText());
    }
}
