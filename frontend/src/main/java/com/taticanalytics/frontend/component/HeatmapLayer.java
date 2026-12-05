package com.taticanalytics.frontend.component;

import com.taticanalytics.frontend.model.HeatmapGrid;

import javafx.geometry.Rectangle2D;
import javafx.scene.canvas.GraphicsContext;
import javafx.scene.paint.Color;

/** Draws accumulated cell times using a single hue and opacity proportional to the grid maximum. */
final class HeatmapLayer {
    private static final Color HEAT = Color.web("#ffbc37");
    private static final double MAX_OPACITY = 0.65;

    private final double[][] times;
    private final int rows;
    private final int cols;
    private final double maxSeconds;

    HeatmapLayer(HeatmapGrid grid) {
        times = grid.getGrid();
        rows = grid.getRows();
        cols = grid.getCols();
        double maximum = 0;
        for (double[] row : times) {
            for (double seconds : row) {
                maximum = Math.max(maximum, seconds);
            }
        }
        maxSeconds = maximum;
    }

    double maxSeconds() {
        return maxSeconds;
    }

    static Color color(double normalized) {
        return new Color(HEAT.getRed(), HEAT.getGreen(), HEAT.getBlue(), MAX_OPACITY * normalized);
    }

    void draw(GraphicsContext graphics, FieldTransform transform) {
        if (maxSeconds == 0) {
            return;
        }

        // Backend rows follow tracking y down the pitch, and columns follow x to the right.
        for (int row = 0; row < rows; row++) {
            for (int col = 0; col < cols; col++) {
                double seconds = times[row][col];
                if (seconds > 0) {
                    Rectangle2D cell = transform.heatmapCell(rows, cols, row, col);
                    graphics.setFill(color(seconds / maxSeconds));
                    graphics.fillRect(cell.getMinX(), cell.getMinY(), cell.getWidth(), cell.getHeight());
                }
            }
        }
    }
}
