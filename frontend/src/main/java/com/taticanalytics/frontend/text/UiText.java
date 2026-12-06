package com.taticanalytics.frontend.text;

import java.io.IOException;
import java.io.InputStreamReader;
import java.io.UncheckedIOException;
import java.nio.charset.StandardCharsets;
import java.text.MessageFormat;
import java.util.Locale;
import java.util.Objects;
import java.util.PropertyResourceBundle;
import java.util.ResourceBundle;

/** Text shared by the Java code and the JavaFX layouts. */
public final class UiText {
    private static final Locale PT_BR = Locale.forLanguageTag("pt-BR");
    private static final ResourceBundle RESOURCES = load();

    private UiText() {
    }

    public static ResourceBundle resources() {
        return RESOURCES;
    }

    public static String text(String key) {
        return RESOURCES.getString(key);
    }

    public static String text(String key, Object... arguments) {
        return new MessageFormat(text(key), PT_BR).format(arguments);
    }

    private static ResourceBundle load() {
        try (var stream = Objects.requireNonNull(UiText.class.getResourceAsStream("ui_pt_BR.properties"));
                var reader = new InputStreamReader(stream, StandardCharsets.UTF_8)) {
            return new PropertyResourceBundle(reader);
        } catch (IOException error) {
            throw new UncheckedIOException("Could not read the pt-BR UI text catalog.", error);
        }
    }
}
