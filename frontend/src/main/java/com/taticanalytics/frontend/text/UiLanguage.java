package com.taticanalytics.frontend.text;

import java.util.Locale;

/** Languages supported by the JavaFX interface. */
public enum UiLanguage {
    PT_BR("pt-BR", Locale.forLanguageTag("pt-BR"), "ui_pt_BR.properties"),
    EN("en", Locale.US, "ui_en.properties");

    private final String code;
    private final Locale locale;
    private final String resourceName;

    UiLanguage(String code, Locale locale, String resourceName) {
        this.code = code;
        this.locale = locale;
        this.resourceName = resourceName;
    }

    public String code() {
        return code;
    }

    public Locale locale() {
        return locale;
    }

    String resourceName() {
        return resourceName;
    }

    public UiLanguage next() {
        return this == PT_BR ? EN : PT_BR;
    }

    public static UiLanguage fromCode(String raw) {
        if (raw == null || raw.isBlank()) {
            return PT_BR;
        }
        String normalized = raw.strip().toLowerCase(Locale.ROOT).replace('_', '-');
        if (normalized.equals("en") || normalized.startsWith("en-")) {
            return EN;
        }
        if (normalized.equals("pt") || normalized.startsWith("pt-")) {
            return PT_BR;
        }
        return PT_BR;
    }
}
