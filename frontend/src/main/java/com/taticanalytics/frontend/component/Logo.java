package com.taticanalytics.frontend.component;

import javafx.scene.Group;
import javafx.scene.layout.StackPane;
import javafx.scene.paint.Color;
import javafx.scene.shape.Rectangle;
import javafx.scene.transform.Scale;

/** The 3 × 3 mark of /images/icone.svg, drawn with shapes so it stays sharp at any size. */
public final class Logo extends StackPane {
    private static final double VIEW_BOX = 96;
    private static final Color RED = Color.web("#E30613");
    private static final Color FADED = Color.web("#FFFFFF", 0.28);

    public Logo() {
        this(32);
    }

    public Logo(double size) {
        Group mark = new Group(cell(0, 0, VIEW_BOX, 22, RED));
        for (int row = 0; row < 3; row++) {
            for (int column = 0; column < 3; column++) {
                boolean solid = row == 0 || column == 1;
                mark.getChildren().add(cell(19 + 20 * column, 19 + 20 * row, 18, 4, solid ? Color.WHITE : FADED));
            }
        }
        mark.getTransforms().add(new Scale(size / VIEW_BOX, size / VIEW_BOX));
        getChildren().add(new Group(mark));
        setMinSize(size, size);
        setPrefSize(size, size);
        setMaxSize(size, size);
    }

    private static Rectangle cell(double x, double y, double side, double radius, Color fill) {
        Rectangle cell = new Rectangle(x, y, side, side);
        cell.setArcWidth(2 * radius);
        cell.setArcHeight(2 * radius);
        cell.setFill(fill);
        return cell;
    }
}
