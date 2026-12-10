package com.taticanalytics.frontend.component;

import static com.taticanalytics.frontend.text.UiText.text;

import java.util.Objects;

import javafx.geometry.VPos;
import javafx.scene.image.Image;
import javafx.scene.image.ImageView;
import javafx.scene.layout.Region;
import javafx.scene.shape.Rectangle;
import javafx.scene.text.Text;

/**
 * Decorative foot of the home screen: hands holding a laptop that shows the application, over a faded
 * watermark. It takes only the height left by the controls, cuts the picture at the bottom and
 * disappears when there is too little room, so it never pushes a control away.
 */
public final class HomeShowcase extends Region {
    private static final double MIN_VISIBLE_HEIGHT = 140;
    private static final double MAX_IMAGE_WIDTH = 1440;

    private final ImageView laptop = new ImageView(new Image(Objects.requireNonNull(
            HomeShowcase.class.getResource("/images/maos-notebook.png"), "Missing the laptop image")
            .toExternalForm()));
    private final Text watermark = new Text(text("home.watermark"));
    private final Rectangle clip = new Rectangle();

    public HomeShowcase() {
        setMouseTransparent(true);
        setMinSize(0, 0);
        setPrefSize(0, 0);
        setClip(clip);
        laptop.setPreserveRatio(true);
        laptop.setSmooth(true);
        watermark.getStyleClass().add("hero-watermark");
        watermark.setTextOrigin(VPos.CENTER);
        getChildren().addAll(watermark, laptop);
    }

    @Override
    protected void layoutChildren() {
        double width = getWidth();
        double height = getHeight();
        clip.setWidth(width);
        clip.setHeight(height);
        boolean fits = height >= MIN_VISIBLE_HEIGHT;
        watermark.setVisible(fits);
        laptop.setVisible(fits);
        if (!fits) {
            return;
        }

        // A short area gets a smaller laptop, so that its screen stays whole.
        double imageWidth = Math.min(Math.min(width * 0.85, height * 2.8), MAX_IMAGE_WIDTH);
        laptop.setFitWidth(imageWidth);
        laptop.relocate((width - imageWidth) / 2, 0);

        watermark.setScaleX(1);
        watermark.setScaleY(1);
        double natural = watermark.getLayoutBounds().getWidth();
        double scale = natural > 0 ? imageWidth * 0.78 / natural : 1;
        watermark.setScaleX(scale);
        watermark.setScaleY(scale);
        watermark.setLayoutX((width - natural) / 2);
        watermark.setLayoutY(height / 2);
    }
}
