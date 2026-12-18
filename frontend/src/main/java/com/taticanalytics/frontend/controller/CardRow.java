package com.taticanalytics.frontend.controller;

import java.util.List;

import javafx.geometry.Orientation;
import javafx.scene.Node;
import javafx.scene.layout.Pane;

/** Equal cards laid out two per row while each keeps room for its value, one per row otherwise. */
public final class CardRow extends Pane {
    private static final double GAP = 12;

    @Override
    public Orientation getContentBias() {
        return Orientation.HORIZONTAL;
    }

    @Override
    protected double computeMinWidth(double height) {
        return 0;
    }

    @Override
    protected double computePrefWidth(double height) {
        return 2 * StatCard.MIN_WIDTH + GAP;
    }

    @Override
    protected double computeMinHeight(double width) {
        return computePrefHeight(width);
    }

    @Override
    protected double computePrefHeight(double width) {
        List<Node> children = getManagedChildren();
        if (children.isEmpty()) {
            return 0;
        }
        double available = width < 0 ? computePrefWidth(-1) : width;
        double card = cardWidth(available);
        int columns = card < available ? 2 : 1;
        double totalHeight = 0;
        for (int i = 0; i < children.size(); i += columns) {
            if (i > 0) {
                totalHeight += GAP;
            }
            totalHeight += rowHeight(children, i, columns, card);
        }
        return totalHeight;
    }

    @Override
    protected void layoutChildren() {
        List<Node> children = getManagedChildren();
        if (children.isEmpty()) {
            return;
        }
        double width = getWidth();
        double card = cardWidth(width);
        int columns = card < width ? 2 : 1;
        int rowCount = (children.size() + columns - 1) / columns;
        double y = 0;
        for (int i = 0; i < children.size(); i += columns) {
            double height = rowCount == 1 && columns > 1
                    ? getHeight()
                    : rowHeight(children, i, columns, card);
            for (int col = 0; col < columns && i + col < children.size(); col++) {
                double x = col * (card + GAP);
                children.get(i + col).resizeRelocate(x, y, card, height);
            }
            y += height + GAP;
        }
    }

    private static double rowHeight(List<Node> children, int start, int columns, double cardWidth) {
        double max = 0;
        int end = Math.min(start + columns, children.size());
        for (int i = start; i < end; i++) {
            max = Math.max(max, children.get(i).prefHeight(cardWidth));
        }
        return max;
    }

    private static double cardWidth(double width) {
        double half = Math.floor((width - GAP) / 2);
        return half >= StatCard.MIN_WIDTH ? half : width;
    }
}
