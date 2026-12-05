package com.taticanalytics.frontend.component;

import java.util.Optional;

import javafx.geometry.Insets;
import javafx.geometry.Point2D;
import javafx.geometry.Rectangle2D;
import javafx.scene.canvas.Canvas;
import javafx.scene.canvas.GraphicsContext;
import javafx.scene.layout.Region;
import javafx.scene.paint.Color;
import javafx.scene.shape.StrokeLineCap;

/**
 * Football pitch drawn on a {@link Canvas} that resizes with the component.
 *
 * <p>Extends {@link Region} because {@code Canvas} is not resized automatically by layout panes.
 * The pitch is redrawn whenever the size changes. To overlay data, use {@link #fieldTransform()},
 * which returns the exact same transform used to draw the markings.
 *
 * <p>At impractical dimensions (scale below {@code 0.75 px/m}, roughly {@code 103 × 75 px} without
 * insets given the {@code 12 px} margin on each side), the component paints only the grass and
 * {@link #fieldTransform()} returns empty, avoiding overlapping markings without distorting pitch
 * geometry.
 */
public class FieldCanvas extends Region {
    private static final double MARGIN = 12;
    private static final double PIXELS_PER_METRE = 5;
    private static final double MIN_DRAWABLE_SCALE = 0.75;
    private static final double LINE_WIDTH_METRES = 0.12;
    private static final double MIN_LINE_WIDTH = 1.5;
    private static final double MARK_RADIUS_METRES = 0.2;
    private static final double MIN_MARK_RADIUS = 2;
    static final Color GRASS = Color.web("#2e7d32");
    private static final Color LINES = Color.WHITE;

    private final Canvas canvas = new Canvas();
    private HeatmapLayer heatmap;

    public FieldCanvas() {
        getChildren().add(canvas);
    }

    void setHeatmap(HeatmapLayer heatmap) {
        this.heatmap = heatmap;
        requestLayout();
    }

    /**
     * Transform from metres to local coordinates of this component, computed for the current size.
     *
     * @return empty when there is not enough legible space to draw the pitch (scale below
     *         {@code 0.75 px/m}, roughly {@code 103 × 75 px} without insets)
     */
    public Optional<FieldTransform> fieldTransform() {
        Insets insets = getInsets();
        double width = Math.max(0, getWidth() - insets.getLeft() - insets.getRight());
        double height = Math.max(0, getHeight() - insets.getTop() - insets.getBottom());
        return FieldTransform.fit(width, height, MARGIN)
                .filter(fit -> fit.scale() >= MIN_DRAWABLE_SCALE)
                .map(fit -> new FieldTransform(
                        fit.scale(), fit.offsetX() + insets.getLeft(), fit.offsetY() + insets.getTop()));
    }

    @Override
    protected void layoutChildren() {
        double width = Math.max(0, getWidth());
        double height = Math.max(0, getHeight());
        canvas.setWidth(width);
        canvas.setHeight(height);
        draw();
    }

    // Zero minimum allows shrinking; otherwise the current Canvas size would lock the layout.
    @Override
    protected double computeMinWidth(double height) {
        return 0;
    }

    @Override
    protected double computeMinHeight(double width) {
        return 0;
    }

    @Override
    protected double computePrefWidth(double height) {
        Insets insets = getInsets();
        return insets.getLeft() + FieldGeometry.LENGTH * PIXELS_PER_METRE + 2 * MARGIN + insets.getRight();
    }

    @Override
    protected double computePrefHeight(double width) {
        Insets insets = getInsets();
        return insets.getTop() + FieldGeometry.WIDTH * PIXELS_PER_METRE + 2 * MARGIN + insets.getBottom();
    }

    private void draw() {
        GraphicsContext graphics = canvas.getGraphicsContext2D();
        graphics.clearRect(0, 0, canvas.getWidth(), canvas.getHeight());
        graphics.setFill(GRASS);
        graphics.fillRect(0, 0, canvas.getWidth(), canvas.getHeight());
        fieldTransform().ifPresent(transform -> {
            // Data goes first so that the markings stay white over hot cells.
            if (heatmap != null) {
                heatmap.draw(graphics, transform);
            }
            drawMarkings(graphics, transform);
        });
    }

    private static void drawMarkings(GraphicsContext graphics, FieldTransform transform) {
        graphics.setStroke(LINES);
        graphics.setFill(LINES);
        graphics.setLineWidth(Math.max(MIN_LINE_WIDTH, LINE_WIDTH_METRES * transform.scale()));
        graphics.setLineCap(StrokeLineCap.BUTT);

        strokeRectangle(graphics, transform, FieldGeometry.BOUNDARY);
        strokeOpenArea(graphics, transform, FieldGeometry.LEFT_PENALTY_AREA, true);
        strokeOpenArea(graphics, transform, FieldGeometry.RIGHT_PENALTY_AREA, false);
        strokeOpenArea(graphics, transform, FieldGeometry.LEFT_GOAL_AREA, true);
        strokeOpenArea(graphics, transform, FieldGeometry.RIGHT_GOAL_AREA, false);

        double middle = FieldGeometry.LENGTH / 2;
        Point2D halfwayStart = transform.fromTracking(middle, 0);
        Point2D halfwayEnd = transform.fromTracking(middle, FieldGeometry.WIDTH);
        graphics.strokeLine(halfwayStart.getX(), halfwayStart.getY(), halfwayEnd.getX(), halfwayEnd.getY());

        Point2D center = transform.fromTracking(middle, FieldGeometry.WIDTH / 2);
        double circleRadius = FieldGeometry.CENTER_CIRCLE_RADIUS * transform.scale();
        graphics.strokeOval(center.getX() - circleRadius, center.getY() - circleRadius,
                2 * circleRadius, 2 * circleRadius);

        double markRadius = Math.max(MIN_MARK_RADIUS, MARK_RADIUS_METRES * transform.scale());
        fillMark(graphics, transform.fromTracking(
                FieldGeometry.PENALTY_MARK_DISTANCE, FieldGeometry.WIDTH / 2), markRadius);
        fillMark(graphics, transform.fromTracking(
                FieldGeometry.LENGTH - FieldGeometry.PENALTY_MARK_DISTANCE, FieldGeometry.WIDTH / 2), markRadius);
    }

    private static void strokeRectangle(GraphicsContext graphics, FieldTransform transform, Rectangle2D metres) {
        Rectangle2D pixels = transform.fromTracking(metres);
        graphics.strokeRect(pixels.getMinX(), pixels.getMinY(), pixels.getWidth(), pixels.getHeight());
    }

    /**
     * Draws a penalty or goal area as three segments open along the goal line, avoiding overdrawing
     * the outer boundary where anti-aliasing would compound stroke thickness and brightness.
     */
    private static void strokeOpenArea(
            GraphicsContext graphics, FieldTransform transform, Rectangle2D metres, boolean openOnLeft) {
        Rectangle2D pixels = transform.fromTracking(metres);
        double openX = openOnLeft ? pixels.getMinX() : pixels.getMaxX();
        double innerX = openOnLeft ? pixels.getMaxX() : pixels.getMinX();
        graphics.strokePolyline(
                new double[] {openX, innerX, innerX, openX},
                new double[] {pixels.getMinY(), pixels.getMinY(), pixels.getMaxY(), pixels.getMaxY()},
                4);
    }

    private static void fillMark(GraphicsContext graphics, Point2D center, double radius) {
        graphics.fillOval(center.getX() - radius, center.getY() - radius, 2 * radius, 2 * radius);
    }
}
