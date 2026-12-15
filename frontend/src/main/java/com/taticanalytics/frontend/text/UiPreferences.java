package com.taticanalytics.frontend.text;

import java.io.IOException;
import java.io.Reader;
import java.io.Writer;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Objects;
import java.util.Properties;

/**
 * Persists lightweight UI preferences (currently only the chosen language) in the user's
 * application data directory. No personal data is stored.
 */
public final class UiPreferences {
    public static final String FILE_PROPERTY = "taticanalytics.preferences.file";
    private static final String LANGUAGE_KEY = "language";
    private static final System.Logger LOGGER = System.getLogger(UiPreferences.class.getName());

    private final Path file;

    public UiPreferences(Path file) {
        this.file = Objects.requireNonNull(file, "Preferences file path cannot be null.");
    }

    public static UiPreferences defaultStore() {
        String override = System.getProperty(FILE_PROPERTY);
        if (override != null && !override.isBlank()) {
            return new UiPreferences(Path.of(override.strip()));
        }
        String localAppData = System.getenv("LOCALAPPDATA");
        Path file = localAppData == null || localAppData.isBlank()
                ? Path.of(System.getProperty("user.home"), ".taticanalytics", "preferences.properties")
                : Path.of(localAppData, "TaticAnalytics/preferences.properties");
        return new UiPreferences(file);
    }

    public Path file() {
        return file;
    }

    public UiLanguage loadLanguage() {
        if (!Files.isRegularFile(file)) {
            return UiLanguage.PT_BR;
        }
        Properties properties = new Properties();
        try (Reader reader = Files.newBufferedReader(file, StandardCharsets.UTF_8)) {
            properties.load(reader);
        } catch (IOException error) {
            LOGGER.log(System.Logger.Level.WARNING, "Could not read UI preferences.", error);
            return UiLanguage.PT_BR;
        }
        return UiLanguage.fromCode(properties.getProperty(LANGUAGE_KEY));
    }

    public void saveLanguage(UiLanguage language) throws IOException {
        Objects.requireNonNull(language, "Language cannot be null.");
        Path parent = file.getParent();
        if (parent != null) {
            Files.createDirectories(parent);
        }
        Properties properties = new Properties();
        if (Files.isRegularFile(file)) {
            try (Reader reader = Files.newBufferedReader(file, StandardCharsets.UTF_8)) {
                properties.load(reader);
            } catch (IOException ignored) {
                // Overwrite unreadable preferences with a clean file.
            }
        }
        properties.setProperty(LANGUAGE_KEY, language.code());
        try (Writer writer = Files.newBufferedWriter(file, StandardCharsets.UTF_8)) {
            properties.store(writer, "TaticAnalytics UI preferences");
        }
    }
}
