package com.taticanalytics.frontend.controller;

import java.awt.image.BufferedImage;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;

import javax.imageio.ImageIO;

import javafx.scene.Scene;

final class QueryStateEvidence {
    private QueryStateEvidence() {
    }

    /** Called on the FX thread so each snapshot captures the asserted state. */
    static void capture(Scene scene, String name) {
        String folder = System.getProperty("queryState.test.evidence.dir");
        if (folder == null) {
            return;
        }
        var shot = scene.snapshot(null);
        var image = new BufferedImage((int) shot.getWidth(), (int) shot.getHeight(), BufferedImage.TYPE_INT_ARGB);
        var pixels = shot.getPixelReader();
        for (int y = 0; y < image.getHeight(); y++) {
            for (int x = 0; x < image.getWidth(); x++) {
                image.setRGB(x, y, pixels.getArgb(x, y));
            }
        }
        try {
            Path target = Files.createDirectories(Path.of(folder)).resolve(name + ".png");
            if (!ImageIO.write(image, "png", target.toFile())) {
                throw new IOException("No PNG writer available");
            }
        } catch (IOException exception) {
            throw new AssertionError("Could not save " + name, exception);
        }
    }
}
