package com.taticanalytics.frontend.component;

import javafx.geometry.Rectangle2D;

/**
 * Pitch dimensions in metres, using the tracking contract coordinate system (TA-50): origin at the
 * top-left corner, x increasing to the right, and y increasing downward.
 *
 * <p>Reference: <a href="https://www.theifab.com/laws/latest/the-field-of-play/">IFAB, Law 1</a>.
 * The 105 × 68 m length and width follow the project contract and fall within IFAB limits for
 * international matches.
 */
public final class FieldGeometry {
    public static final double LENGTH = 105.0;
    public static final double WIDTH = 68.0;
    public static final double CENTER_CIRCLE_RADIUS = 9.15;
    /** Distance between the inside edges of the goalposts. */
    public static final double GOAL_WIDTH = 7.32;
    /** The goal area extends 5.5 m into the pitch and 5.5 m beyond each goalpost. */
    public static final double GOAL_AREA_DEPTH = 5.5;
    public static final double GOAL_AREA_WIDTH = GOAL_WIDTH + 2 * GOAL_AREA_DEPTH;
    /** The penalty area extends 16.5 m into the pitch and 16.5 m beyond each goalpost. */
    public static final double PENALTY_AREA_DEPTH = 16.5;
    public static final double PENALTY_AREA_WIDTH = GOAL_WIDTH + 2 * PENALTY_AREA_DEPTH;
    public static final double PENALTY_MARK_DISTANCE = 11.0;

    public static final Rectangle2D BOUNDARY = new Rectangle2D(0, 0, LENGTH, WIDTH);
    public static final Rectangle2D LEFT_PENALTY_AREA = leftArea(PENALTY_AREA_DEPTH, PENALTY_AREA_WIDTH);
    public static final Rectangle2D RIGHT_PENALTY_AREA = rightArea(PENALTY_AREA_DEPTH, PENALTY_AREA_WIDTH);
    public static final Rectangle2D LEFT_GOAL_AREA = leftArea(GOAL_AREA_DEPTH, GOAL_AREA_WIDTH);
    public static final Rectangle2D RIGHT_GOAL_AREA = rightArea(GOAL_AREA_DEPTH, GOAL_AREA_WIDTH);

    private FieldGeometry() {
    }

    private static Rectangle2D leftArea(double depth, double width) {
        return new Rectangle2D(0, (WIDTH - width) / 2, depth, width);
    }

    private static Rectangle2D rightArea(double depth, double width) {
        return new Rectangle2D(LENGTH - depth, (WIDTH - width) / 2, depth, width);
    }
}
