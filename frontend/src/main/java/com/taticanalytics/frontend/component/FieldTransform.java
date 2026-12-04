package com.taticanalytics.frontend.component;

import java.util.Optional;

import javafx.geometry.Point2D;
import javafx.geometry.Rectangle2D;

/**
 * Converts metres to pixels with uniform scale on both axes and the pitch centered in the viewport.
 *
 * <p>Two input conventions are exposed under distinct method names so one is not mistakenly used in
 * place of the other:
 * <ul>
 * <li>{@link #fromTracking}: tracking contract (TA-50) and heatmap. Origin at the top-left corner,
 * y pointing downward. This matches the Canvas axis direction, so no inversion is applied.</li>
 * <li>{@link #fromCartesian}: origin at the bottom-left corner, y pointing upward (TA-97). Inverts
 * y exactly once. Do not use for tracking or heatmap data, as the output would be vertically
 * mirrored.</li>
 * </ul>
 *
 * @param scale   pixels per metre
 * @param offsetX pixel x-coordinate of the left goal line (x = 0 m)
 * @param offsetY pixel y-coordinate of the top touchline (y = 0 m in tracking coordinates)
 */
public record FieldTransform(double scale, double offsetX, double offsetY) {

    /**
     * Fits the pitch to the largest uniform scale that fits inside the available area after
     * subtracting the margin on each side.
     *
     * @return empty when the margin leaves no drawable area
     * @throws IllegalArgumentException if any argument is negative or non-finite
     */
    public static Optional<FieldTransform> fit(double width, double height, double margin) {
        requireSize("width", width);
        requireSize("height", height);
        requireSize("margin", margin);

        double scale = Math.min(
                (width - 2 * margin) / FieldGeometry.LENGTH,
                (height - 2 * margin) / FieldGeometry.WIDTH);
        if (scale <= 0) {
            return Optional.empty();
        }
        return Optional.of(new FieldTransform(
                scale,
                (width - FieldGeometry.LENGTH * scale) / 2,
                (height - FieldGeometry.WIDTH * scale) / 2));
    }

    /** Converts a position in metres from the tracking contract (y downward). */
    public Point2D fromTracking(double x, double y) {
        return new Point2D(offsetX + x * scale, offsetY + y * scale);
    }

    /** Converts a position in metres from Cartesian coordinates (y upward). */
    public Point2D fromCartesian(double x, double yUp) {
        return fromTracking(x, FieldGeometry.WIDTH - yUp);
    }

    /** Converts a rectangle in metres from the tracking contract, such as those in {@link FieldGeometry}. */
    public Rectangle2D fromTracking(Rectangle2D metres) {
        Point2D topLeft = fromTracking(metres.getMinX(), metres.getMinY());
        return new Rectangle2D(
                topLeft.getX(), topLeft.getY(), metres.getWidth() * scale, metres.getHeight() * scale);
    }

    /**
     * Pixel bounds of cell {@code grid[row][col]} in a heatmap covering the entire pitch. Row 0 is
     * at the top and column 0 is on the left; the matrix must not be flipped beforehand.
     *
     * @throws IllegalArgumentException if the grid is empty or the cell is out of bounds
     */
    public Rectangle2D heatmapCell(int rows, int cols, int row, int col) {
        if (rows <= 0 || cols <= 0 || row < 0 || row >= rows || col < 0 || col >= cols) {
            throw new IllegalArgumentException(
                    "Célula [" + row + "][" + col + "] inválida para uma grade " + rows + " x " + cols + ".");
        }
        double cellLength = FieldGeometry.LENGTH / cols;
        double cellWidth = FieldGeometry.WIDTH / rows;
        return fromTracking(new Rectangle2D(col * cellLength, row * cellWidth, cellLength, cellWidth));
    }

    private static void requireSize(String name, double value) {
        if (!Double.isFinite(value) || value < 0) {
            throw new IllegalArgumentException(
                    "O valor de '" + name + "' deve ser finito e não negativo: " + value);
        }
    }
}
