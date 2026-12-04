package com.taticanalytics.frontend.component;

import com.taticanalytics.frontend.model.HeatmapGrid;

import javafx.geometry.Point2D;
import javafx.geometry.Rectangle2D;

/**
 * Teste POJO do Surefire (métodos públicos {@code test*}), pois o módulo ainda não declara uma
 * biblioteca de testes. Ao adotar JUnit 5, anote os métodos com {@code @Test}; sem a anotação eles
 * deixam de ser executados.
 */
public class FieldTransformTest {
    private static final double MARGIN = 10;
    private static final double EPSILON = 1e-9;

    public void testScaleIsUniformAndFieldIsCenteredAtDifferentSizes() {
        // limitado pela largura, limitado pela altura, proporção exata e muito pequeno
        double[][] sizes = {{800, 600}, {1600, 500}, {1070, 700}, {300, 900}, {21, 21}};
        for (double[] size : sizes) {
            FieldTransform transform = FieldTransform.fit(size[0], size[1], MARGIN).orElseThrow();
            Point2D topLeft = transform.fromTracking(0, 0);
            Point2D bottomRight = transform.fromTracking(105, 68);
            double drawnWidth = bottomRight.getX() - topLeft.getX();
            double drawnHeight = bottomRight.getY() - topLeft.getY();

            assertClose(drawnWidth / 105, drawnHeight / 68);
            assertClose(topLeft.getX(), size[0] - bottomRight.getX());
            assertClose(topLeft.getY(), size[1] - bottomRight.getY());
            assertTrue(topLeft.getX() >= MARGIN - EPSILON && topLeft.getY() >= MARGIN - EPSILON);
            // pelo menos um dos eixos ocupa toda a área disponível
            assertTrue(Math.abs(topLeft.getX() - MARGIN) < EPSILON
                    || Math.abs(topLeft.getY() - MARGIN) < EPSILON);
        }
    }

    public void testExactAspectRatioMapsAsymmetricPoint() {
        FieldTransform transform = FieldTransform.fit(1070, 700, MARGIN).orElseThrow();

        assertPoint(transform.fromTracking(10, 5), 110, 60);
        assertPoint(transform.fromCartesian(10, 5), 110, 640);
    }

    public void testCartesianInvertsYExactlyOnce() {
        FieldTransform transform = FieldTransform.fit(900, 400, MARGIN).orElseThrow();
        Point2D tracking = transform.fromTracking(17, 9);
        Point2D cartesian = transform.fromCartesian(17, 68 - 9);

        assertPoint(cartesian, tracking.getX(), tracking.getY());
        assertTrue(tracking.getY() < transform.fromTracking(17, 34).getY());
        assertTrue(transform.fromCartesian(17, 9).getY() > transform.fromCartesian(17, 34).getY());
    }

    public void testHeatmapRowZeroStaysAtTheTop() {
        HeatmapGrid heatmap = new HeatmapGrid(2, 3, new double[][] {{7, 0, 0}, {0, 0, 0}});
        FieldTransform transform = FieldTransform.fit(1070, 700, MARGIN).orElseThrow();

        assertTrue(heatmap.getGrid()[0][0] == 7);
        assertRectangle(transform.heatmapCell(heatmap.getRows(), heatmap.getCols(), 0, 0), 10, 10, 350, 340);
        assertRectangle(transform.heatmapCell(heatmap.getRows(), heatmap.getCols(), 1, 2), 710, 350, 350, 340);
    }

    public void testMarkingsMatchOfficialMeasurements() {
        assertRectangle(FieldGeometry.LEFT_PENALTY_AREA, 0, 13.84, 16.5, 40.32);
        assertRectangle(FieldGeometry.RIGHT_PENALTY_AREA, 88.5, 13.84, 16.5, 40.32);
        assertRectangle(FieldGeometry.LEFT_GOAL_AREA, 0, 24.84, 5.5, 18.32);
        assertRectangle(FieldGeometry.RIGHT_GOAL_AREA, 99.5, 24.84, 5.5, 18.32);
        assertClose(FieldGeometry.CENTER_CIRCLE_RADIUS, 9.15);
        assertClose(FieldGeometry.PENALTY_MARK_DISTANCE, 11);
    }

    public void testNoRoomForTheFieldReturnsEmpty() {
        assertTrue(FieldTransform.fit(0, 0, 0).isEmpty());
        assertTrue(FieldTransform.fit(20, 600, MARGIN).isEmpty());
        assertTrue(FieldTransform.fit(800, 19, MARGIN).isEmpty());
        assertTrue(FieldTransform.fit(20.001, 600, MARGIN).isPresent());
    }

    public void testInvalidArgumentsAreRejected() {
        for (double invalid : new double[] {-1, Double.NaN, Double.POSITIVE_INFINITY}) {
            assertRejected(() -> FieldTransform.fit(invalid, 600, MARGIN));
            assertRejected(() -> FieldTransform.fit(800, invalid, MARGIN));
            assertRejected(() -> FieldTransform.fit(800, 600, invalid));
        }
        FieldTransform transform = FieldTransform.fit(800, 600, MARGIN).orElseThrow();
        assertRejected(() -> transform.heatmapCell(0, 3, 0, 0));
        assertRejected(() -> transform.heatmapCell(2, 3, 2, 0));
        assertRejected(() -> transform.heatmapCell(2, 3, 0, -1));
    }

    private static void assertPoint(Point2D actual, double x, double y) {
        assertClose(actual.getX(), x);
        assertClose(actual.getY(), y);
    }

    private static void assertRectangle(Rectangle2D actual, double x, double y, double width, double height) {
        assertClose(actual.getMinX(), x);
        assertClose(actual.getMinY(), y);
        assertClose(actual.getWidth(), width);
        assertClose(actual.getHeight(), height);
    }

    private static void assertClose(double actual, double expected) {
        if (!(Math.abs(actual - expected) < EPSILON)) {
            throw new AssertionError("Esperado " + expected + ", obtido " + actual);
        }
    }

    private static void assertTrue(boolean condition) {
        if (!condition) {
            throw new AssertionError("Condição falsa.");
        }
    }

    private static void assertRejected(Runnable action) {
        try {
            action.run();
        } catch (IllegalArgumentException expected) {
            return;
        }
        throw new AssertionError("Esperada IllegalArgumentException.");
    }
}
