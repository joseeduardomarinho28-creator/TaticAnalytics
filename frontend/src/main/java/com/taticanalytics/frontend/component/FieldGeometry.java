package com.taticanalytics.frontend.component;

import javafx.geometry.Rectangle2D;

/**
 * Medidas do campo em metros, no sistema de coordenadas do contrato de tracking (TA-50): origem no
 * canto superior esquerdo, x para a direita e y para baixo.
 *
 * <p>Referência: <a href="https://www.theifab.com/laws/latest/the-field-of-play/">IFAB, Law 1</a>.
 * O comprimento e a largura de 105 × 68 m seguem o contrato do projeto e ficam dentro dos limites da
 * IFAB para partidas internacionais.
 */
public final class FieldGeometry {
    public static final double LENGTH = 105.0;
    public static final double WIDTH = 68.0;
    public static final double CENTER_CIRCLE_RADIUS = 9.15;
    /** Distância entre as faces internas das traves. */
    public static final double GOAL_WIDTH = 7.32;
    /** A pequena área avança 5,5 m e se estende 5,5 m além de cada trave. */
    public static final double GOAL_AREA_DEPTH = 5.5;
    public static final double GOAL_AREA_WIDTH = GOAL_WIDTH + 2 * GOAL_AREA_DEPTH;
    /** A grande área avança 16,5 m e se estende 16,5 m além de cada trave. */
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
