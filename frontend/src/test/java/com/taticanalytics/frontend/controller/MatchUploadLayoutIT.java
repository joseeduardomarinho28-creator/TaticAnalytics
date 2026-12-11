package com.taticanalytics.frontend.controller;

import static com.taticanalytics.frontend.text.UiText.text;

import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.awt.image.BufferedImage;
import java.io.File;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.concurrent.Callable;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;

import javax.imageio.ImageIO;

import com.taticanalytics.frontend.component.Theme;
import com.taticanalytics.frontend.concurrent.ApiTasks;
import com.taticanalytics.frontend.text.UiText;

import javafx.application.Platform;
import javafx.fxml.FXMLLoader;
import javafx.geometry.Bounds;
import javafx.scene.Node;
import javafx.scene.Parent;
import javafx.scene.Scene;
import javafx.scene.control.Button;
import javafx.scene.control.Label;
import javafx.scene.control.ScrollPane;
import javafx.scene.image.WritableImage;
import javafx.stage.Stage;
import org.junit.jupiter.api.Test;

/** Opt-in integration test that lays out the upload screen in small JavaFX windows. */
class MatchUploadLayoutIT {
    private static final String LONG_NAME = "partida-" + "muito-longa-".repeat(18) + "final.json";

    @Test
    void keepsEveryTextAndTheHomeButtonReachableInSmallWindows() throws Exception {
        CountDownLatch started = new CountDownLatch(1);
        Platform.startup(() -> {
            Platform.setImplicitExit(false);
            started.countDown();
        });
        try {
            assertTrue(started.await(5, TimeUnit.SECONDS));
            for (int[] size : new int[][] {{320, 240}, {260, 220}, {320, 300}, {800, 600}}) {
                verifyLayout(size[0], size[1]);
            }
        } finally {
            onFx(() -> {
                ApiTasks.shutdown();
                Platform.exit();
                return null;
            });
        }
    }

    private void verifyLayout(int width, int height) throws Exception {
        String name = width + "x" + height;
        Stage stage = onFx(() -> {
            FXMLLoader loader = new FXMLLoader(getClass().getResource("/fxml/match-upload.fxml"), UiText.resources());
            Parent root = loader.load();
            MatchUploadController controller = loader.getController();
            Stage window = new Stage();
            window.setScene(new Scene(root, width, height));
            Theme.apply(window.getScene());
            window.show();
            root.applyCss();
            root.layout();
            controller.setFileDialog(owner -> new File(LONG_NAME));
            ((Button) window.getScene().lookup("#chooseButton")).fire();
            // The longest status the screen shows.
            ((Label) window.getScene().lookup("#statusLabel")).setText(text("upload.cancelled") + text("upload.unconfirmedNote"));
            return window;
        });
        try {
            onFx(() -> {
                Parent root = stage.getScene().getRoot();
                root.applyCss();
                root.layout();
                Node home = stage.getScene().lookup("#navHome");
                if (root instanceof ScrollPane scroll) {
                    scroll.setVvalue(scroll.getVmax());
                    root.layout();
                    Node bar = scroll.lookup(".scroll-bar:vertical");
                    if (height == 600) {
                        assertFalse(bar.isVisible(), "A regular window must not scroll");
                    }
                }
                // The navigation bar is at the top of the scrolled content.
                if (root instanceof ScrollPane scroll) {
                    scroll.setVvalue(scroll.getVmin());
                    root.layout();
                }
                Bounds bounds = home.localToScene(home.getBoundsInLocal());
                assertTrue(bounds.getMinY() >= 0 && bounds.getMaxY() <= stage.getScene().getHeight() + 0.5,
                        name + " cuts the home button: " + bounds);
                assertTrue(bounds.getMinX() >= 0 && bounds.getMaxX() <= stage.getScene().getWidth() + 0.5,
                        name + " cuts the home button: " + bounds);
                for (String id : new String[] {"#fileLabel", "#statusLabel"}) {
                    Label label = (Label) stage.getScene().lookup(id);
                    assertTrue(label.getHeight() + 0.5 >= label.prefHeight(label.getWidth()),
                            name + " truncates " + id + ": " + label.getHeight());
                }
                for (String id : new String[] {"#chooseButton", "#sendButton", "#navHome"}) {
                    Button button = (Button) stage.getScene().lookup(id);
                    assertTrue(button.getWidth() + 0.5 >= button.prefWidth(-1), name + " truncates " + id);
                }
                return null;
            });
            snapshot(stage, "10-janela-" + name);
        } finally {
            onFx(() -> {
                stage.close();
                return null;
            });
        }
    }

    private static void snapshot(Stage stage, String name) throws Exception {
        String directory = System.getProperty("ta101.evidence-dir");
        if (directory == null) {
            return;
        }
        BufferedImage image = onFx(() -> {
            WritableImage source = stage.getScene().snapshot(null);
            BufferedImage copy = new BufferedImage((int) source.getWidth(), (int) source.getHeight(),
                    BufferedImage.TYPE_INT_ARGB);
            for (int y = 0; y < copy.getHeight(); y++) {
                for (int x = 0; x < copy.getWidth(); x++) {
                    copy.setRGB(x, y, source.getPixelReader().getArgb(x, y));
                }
            }
            return copy;
        });
        Files.createDirectories(Path.of(directory));
        ImageIO.write(image, "png", Path.of(directory, name + ".png").toFile());
    }

    private static <T> T onFx(Callable<T> action) throws Exception {
        FutureTask<T> task = new FutureTask<>(action);
        Platform.runLater(task);
        return task.get(10, TimeUnit.SECONDS);
    }
}
