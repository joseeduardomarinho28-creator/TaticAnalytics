package com.taticanalytics.frontend.component;

import java.util.Optional;

import javafx.geometry.Point2D;
import javafx.geometry.Rectangle2D;

/**
 * Conversão de metros para pixels com a mesma escala nos dois eixos e o campo centralizado.
 *
 * <p>Há duas convenções de entrada, com nomes distintos para que uma não seja usada no lugar da
 * outra:
 * <ul>
 * <li>{@link #fromTracking}: contrato de tracking (TA-50) e heatmap. Origem no canto superior
 * esquerdo, y para baixo. É o mesmo sentido do eixo do Canvas, então não há inversão.</li>
 * <li>{@link #fromCartesian}: origem no canto inferior esquerdo, y para cima (TA-97). Inverte o y uma
 * única vez. Não use para dados de tracking ou heatmap, pois o resultado ficaria espelhado.</li>
 * </ul>
 *
 * @param scale   pixels por metro
 * @param offsetX pixel da linha de fundo esquerda (x = 0 m)
 * @param offsetY pixel da linha lateral superior (y = 0 m no tracking)
 */
public record FieldTransform(double scale, double offsetX, double offsetY) {

    /**
     * Ajusta o campo à maior escala que cabe na área disponível, descontada a margem em cada lado.
     *
     * @return vazio quando a margem não deixa área para desenhar
     * @throws IllegalArgumentException se algum valor for negativo ou não finito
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

    /** Converte uma posição em metros no contrato de tracking (y para baixo). */
    public Point2D fromTracking(double x, double y) {
        return new Point2D(offsetX + x * scale, offsetY + y * scale);
    }

    /** Converte uma posição em metros em coordenadas cartesianas (y para cima). */
    public Point2D fromCartesian(double x, double yUp) {
        return fromTracking(x, FieldGeometry.WIDTH - yUp);
    }

    /** Converte um retângulo em metros no contrato de tracking, como os de {@link FieldGeometry}. */
    public Rectangle2D fromTracking(Rectangle2D metres) {
        Point2D topLeft = fromTracking(metres.getMinX(), metres.getMinY());
        return new Rectangle2D(
                topLeft.getX(), topLeft.getY(), metres.getWidth() * scale, metres.getHeight() * scale);
    }

    /**
     * Área em pixels da célula {@code grid[row][col]} de um heatmap que cobre o campo inteiro. A linha
     * 0 fica no topo e a coluna 0 à esquerda; a matriz não deve ser invertida antes.
     *
     * @throws IllegalArgumentException se a grade for vazia ou a célula estiver fora dela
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
