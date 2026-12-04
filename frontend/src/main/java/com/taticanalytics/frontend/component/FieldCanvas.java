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
 * Campo de futebol desenhado em um {@link Canvas} que acompanha o tamanho do componente.
 *
 * <p>É um {@link Region} porque o {@code Canvas} não é redimensionado pelos layouts. O desenho é
 * refeito quando o tamanho muda. Para sobrepor dados, use {@link #fieldTransform()}, que devolve a
 * mesma conversão usada nas linhas.
 *
 * <p>Em dimensões impraticáveis (escala abaixo de {@code 0,75 px/m}, cerca de {@code 103 × 75 px}
 * sem insets considerando a margem de {@code 12 px} em cada lado), o componente pinta apenas o
 * gramado e {@link #fieldTransform()} devolve vazio, evitando sobrepor linhas e marcas sem
 * distorcer a geometria.
 */
public class FieldCanvas extends Region {
    private static final double MARGIN = 12;
    private static final double PIXELS_PER_METRE = 5;
    private static final double MIN_DRAWABLE_SCALE = 0.75;
    private static final double LINE_WIDTH_METRES = 0.12;
    private static final double MIN_LINE_WIDTH = 1.5;
    private static final double MARK_RADIUS_METRES = 0.2;
    private static final double MIN_MARK_RADIUS = 2;
    private static final Color GRASS = Color.web("#2e7d32");
    private static final Color LINES = Color.WHITE;

    private final Canvas canvas = new Canvas();

    public FieldCanvas() {
        getChildren().add(canvas);
    }

    /**
     * Conversão de metros para coordenadas locais deste componente, calculada para o tamanho atual.
     *
     * @return vazio enquanto não houver espaço legível para desenhar o campo (escala inferior a
     *         {@code 0,75 px/m}, cerca de {@code 103 × 75 px} sem insets)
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

    // O mínimo zero permite encolher: sem isso, o tamanho atual do Canvas travaria o layout.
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
        fieldTransform().ifPresent(transform -> drawMarkings(graphics, transform));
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
     * Traça grande ou pequena área com três segmentos abertos na linha de fundo, evitando repintar
     * o contorno externo onde o antialiasing somaria espessura e brilho.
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
