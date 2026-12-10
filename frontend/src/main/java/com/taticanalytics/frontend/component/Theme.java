package com.taticanalytics.frontend.component;

import java.io.IOException;
import java.io.InputStream;
import java.io.UncheckedIOException;
import java.net.URL;
import java.util.List;
import java.util.Objects;
import java.util.stream.Stream;

import javafx.scene.Scene;
import javafx.scene.image.Image;
import javafx.scene.text.Font;
import javafx.stage.Stage;

/** The application look: packaged fonts, the single stylesheet and the window icon. */
public final class Theme {
    /** Static instances of the OFL fonts in /fonts; JavaFX does not select weights of variable fonts. */
    static final List<String> FONTS = List.of("Oswald-SemiBold", "Oswald-Bold", "InterTight-Regular",
            "InterTight-Medium", "InterTight-SemiBold", "InterTight-Bold");
    private static final String STYLESHEET = resource("/css/application.css").toExternalForm();
    private static boolean fontsLoaded;

    private Theme() {
    }

    /** Loads the fonts and attaches the stylesheet once. Call it on the JavaFX Application Thread. */
    public static void apply(Scene scene) {
        loadFonts();
        if (!scene.getStylesheets().contains(STYLESHEET)) {
            scene.getStylesheets().add(STYLESHEET);
        }
    }

    public static void setWindowIcons(Stage stage) {
        stage.getIcons().setAll(Stream.of(16, 32, 48, 64, 128, 256)
                .map(size -> new Image(resource("/images/icon-" + size + ".png").toExternalForm()))
                .toList());
    }

    static List<Font> loadFonts() {
        if (fontsLoaded) {
            return List.of();
        }
        List<Font> fonts = FONTS.stream().map(Theme::loadFont).toList();
        fontsLoaded = true;
        return fonts;
    }

    private static Font loadFont(String name) {
        try (InputStream stream = resource("/fonts/" + name + ".ttf").openStream()) {
            return Objects.requireNonNull(Font.loadFont(stream, 12), "Could not load the font " + name);
        } catch (IOException error) {
            throw new UncheckedIOException("Could not read the font " + name, error);
        }
    }

    private static URL resource(String path) {
        return Objects.requireNonNull(Theme.class.getResource(path), "Missing " + path);
    }
}
