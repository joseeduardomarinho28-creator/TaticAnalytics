package com.taticanalytics.frontend.model;

import java.util.Arrays;
import java.util.Objects;

import com.fasterxml.jackson.annotation.JsonCreator;
import com.fasterxml.jackson.annotation.JsonIgnoreProperties;
import com.fasterxml.jackson.annotation.JsonProperty;

@JsonIgnoreProperties(ignoreUnknown = true)
public final class HeatmapGrid {
    private final int rows;
    private final int cols;
    private final double[][] grid;

    public HeatmapGrid(int rows, int cols, double[][] grid) {
        if (rows < 0 || cols < 0) {
            throw new IllegalArgumentException("As dimensões 'rows' e 'cols' do heatmap não podem ser negativas.");
        }
        if (grid == null) {
            throw new IllegalArgumentException("A matriz 'grid' do heatmap é obrigatória.");
        }
        if (grid.length != rows) {
            throw new IllegalArgumentException(
                    "O número de linhas da matriz (" + grid.length + ") diverge de 'rows' (" + rows + ").");
        }

        double[][] copy = new double[rows][];
        for (int i = 0; i < rows; i++) {
            double[] sourceRow = grid[i];
            if (sourceRow == null) {
                throw new IllegalArgumentException("A linha " + i + " da matriz 'grid' não pode ser nula.");
            }
            if (sourceRow.length != cols) {
                throw new IllegalArgumentException(
                        "O número de colunas na linha " + i + " (" + sourceRow.length
                                + ") diverge de 'cols' (" + cols + ").");
            }
            for (int j = 0; j < cols; j++) {
                if (!Double.isFinite(sourceRow[j])) {
                    throw new IllegalArgumentException(
                            "A célula [" + i + "][" + j + "] do heatmap deve ser um número finito.");
                }
            }
            copy[i] = sourceRow.clone();
        }

        this.rows = rows;
        this.cols = cols;
        this.grid = copy;
    }

    @JsonCreator
    public static HeatmapGrid fromJson(
            @JsonProperty("rows") Integer rows,
            @JsonProperty("cols") Integer cols,
            @JsonProperty("grid") Double[][] grid) {
        if (rows == null) {
            throw new IllegalArgumentException("O campo 'rows' do heatmap é obrigatório.");
        }
        if (cols == null) {
            throw new IllegalArgumentException("O campo 'cols' do heatmap é obrigatório.");
        }
        if (rows < 0 || cols < 0) {
            throw new IllegalArgumentException("As dimensões 'rows' e 'cols' do heatmap não podem ser negativas.");
        }
        if (grid == null) {
            throw new IllegalArgumentException("A matriz 'grid' do heatmap é obrigatória.");
        }
        if (grid.length != rows) {
            throw new IllegalArgumentException(
                    "O número de linhas da matriz (" + grid.length + ") diverge de 'rows' (" + rows + ").");
        }

        double[][] primitiveGrid = new double[rows][];
        for (int i = 0; i < rows; i++) {
            Double[] sourceRow = grid[i];
            if (sourceRow == null) {
                throw new IllegalArgumentException("A linha " + i + " da matriz 'grid' não pode ser nula.");
            }
            if (sourceRow.length != cols) {
                throw new IllegalArgumentException(
                        "O número de colunas na linha " + i + " (" + sourceRow.length
                                + ") diverge de 'cols' (" + cols + ").");
            }
            double[] targetRow = new double[cols];
            for (int j = 0; j < cols; j++) {
                Double cell = sourceRow[j];
                if (cell == null) {
                    throw new IllegalArgumentException(
                            "A célula [" + i + "][" + j + "] do heatmap não pode ser nula.");
                }
                targetRow[j] = cell;
            }
            primitiveGrid[i] = targetRow;
        }
        return new HeatmapGrid(rows, cols, primitiveGrid);
    }

    public int getRows() {
        return rows;
    }

    public int getCols() {
        return cols;
    }

    public double[][] getGrid() {
        double[][] copy = new double[rows][];
        for (int i = 0; i < rows; i++) {
            copy[i] = grid[i].clone();
        }
        return copy;
    }

    @Override
    public boolean equals(Object other) {
        if (this == other) {
            return true;
        }
        if (!(other instanceof HeatmapGrid that)) {
            return false;
        }
        return rows == that.rows
                && cols == that.cols
                && Arrays.deepEquals(grid, that.grid);
    }

    @Override
    public int hashCode() {
        int result = Objects.hash(rows, cols);
        result = 31 * result + Arrays.deepHashCode(grid);
        return result;
    }

    @Override
    public String toString() {
        return "HeatmapGrid[rows=" + rows + ", cols=" + cols + "]";
    }
}
