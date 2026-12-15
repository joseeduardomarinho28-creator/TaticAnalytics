package com.taticanalytics.frontend.text;

import java.io.IOException;
import java.io.InputStreamReader;
import java.io.UncheckedIOException;
import java.nio.charset.StandardCharsets;
import java.text.DecimalFormatSymbols;
import java.text.MessageFormat;
import java.util.EnumMap;
import java.util.Locale;
import java.util.Map;
import java.util.Objects;
import java.util.PropertyResourceBundle;
import java.util.ResourceBundle;

/** Text shared by the Java code and the JavaFX layouts. */
public final class UiText {
    private static final Map<UiLanguage, ResourceBundle> BUNDLES = loadAll();
    private static volatile UiLanguage currentLanguage = UiLanguage.PT_BR;

    private UiText() {
    }

    public static UiLanguage language() {
        return currentLanguage;
    }

    public static Locale locale() {
        return currentLanguage.locale();
    }

    public static char decimalSeparator() {
        return DecimalFormatSymbols.getInstance(locale()).getDecimalSeparator();
    }

    public static void setLanguage(UiLanguage language) {
        currentLanguage = Objects.requireNonNull(language, "Language cannot be null.");
    }

    public static ResourceBundle resources() {
        return resources(currentLanguage);
    }

    public static ResourceBundle resources(UiLanguage language) {
        return BUNDLES.get(Objects.requireNonNull(language, "Language cannot be null."));
    }

    public static String text(String key) {
        return resources().getString(key);
    }

    public static String text(String key, Object... arguments) {
        return new MessageFormat(text(key), locale()).format(arguments);
    }

    public static String text(UiLanguage language, String key) {
        return resources(language).getString(key);
    }

    public static String text(UiLanguage language, String key, Object... arguments) {
        return new MessageFormat(text(language, key), language.locale()).format(arguments);
    }

    /** Formats a 1-based ranking position as an ordinal in the active language (e.g. {@code 1º} or {@code 1st}). */
    public static String formatOrdinal(int position) {
        return formatOrdinal(position, currentLanguage);
    }

    public static String formatOrdinal(int position, UiLanguage language) {
        if (language == UiLanguage.EN) {
            int abs = Math.abs(position);
            int mod100 = abs % 100;
            String suffix = switch (mod100) {
                case 11, 12, 13 -> "th";
                default -> switch (abs % 10) {
                    case 1 -> "st";
                    case 2 -> "nd";
                    case 3 -> "rd";
                    default -> "th";
                };
            };
            return position + suffix;
        }
        return position + "º";
    }

    private static Map<UiLanguage, ResourceBundle> loadAll() {
        EnumMap<UiLanguage, ResourceBundle> map = new EnumMap<>(UiLanguage.class);
        for (UiLanguage language : UiLanguage.values()) {
            map.put(language, load(language));
        }
        return map;
    }

    private static ResourceBundle load(UiLanguage language) {
        try (var stream = Objects.requireNonNull(
                UiText.class.getResourceAsStream(language.resourceName()),
                "Missing UI text catalog: " + language.resourceName());
                var reader = new InputStreamReader(stream, StandardCharsets.UTF_8)) {
            return new PropertyResourceBundle(reader);
        } catch (IOException error) {
            throw new UncheckedIOException("Could not read the " + language.code() + " UI text catalog.", error);
        }
    }
}
