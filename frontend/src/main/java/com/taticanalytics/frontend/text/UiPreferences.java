package com.taticanalytics.frontend.text;

import java.io.IOException;
import java.io.Reader;
import java.io.Writer;
import java.nio.charset.StandardCharsets;
import java.nio.file.AtomicMoveNotSupportedException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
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

    /**
     * Loads the saved language, falling back to {@link UiLanguage#PT_BR} if the file is missing,
     * unreadable, or malformed (for example, invalid Unicode escapes in {@link Properties#load}).
     * Never modifies or deletes the user's file.
     */
    public UiLanguage loadLanguage() {
        if (!Files.isRegularFile(file)) {
            return UiLanguage.PT_BR;
        }
        Properties properties = new Properties();
        try (Reader reader = Files.newBufferedReader(file, StandardCharsets.UTF_8)) {
            properties.load(reader);
        } catch (IOException | RuntimeException error) {
            LOGGER.log(System.Logger.Level.WARNING, "Could not read UI preferences.", error);
            return UiLanguage.PT_BR;
        }
        return UiLanguage.fromCode(properties.getProperty(LANGUAGE_KEY));
    }

    /**
     * Atomically writes the chosen language to the preferences file using a temporary file in the
     * same directory and replacing the target.
     */
    public void saveLanguage(UiLanguage language) throws IOException {
        Objects.requireNonNull(language, "Language cannot be null.");
        Path absolute = file.toAbsolutePath();
        Path parent = absolute.getParent();
        if (parent != null) {
            Files.createDirectories(parent);
        }
        Properties properties = new Properties();
        if (Files.isRegularFile(absolute)) {
            try (Reader reader = Files.newBufferedReader(absolute, StandardCharsets.UTF_8)) {
                properties.load(reader);
            } catch (IOException | RuntimeException error) {
                LOGGER.log(System.Logger.Level.WARNING,
                        "Could not read existing UI preferences before saving.", error);
            }
        }
        properties.setProperty(LANGUAGE_KEY, language.code());

        Path temp = Files.createTempFile(parent, "preferences-", ".tmp");
        try {
            try (Writer writer = Files.newBufferedWriter(temp, StandardCharsets.UTF_8)) {
                properties.store(writer, "TaticAnalytics UI preferences");
            }
            try {
                Files.move(temp, absolute, StandardCopyOption.REPLACE_EXISTING, StandardCopyOption.ATOMIC_MOVE);
            } catch (AtomicMoveNotSupportedException ignored) {
                Files.move(temp, absolute, StandardCopyOption.REPLACE_EXISTING);
            }
        } finally {
            Files.deleteIfExists(temp);
        }
    }
}
