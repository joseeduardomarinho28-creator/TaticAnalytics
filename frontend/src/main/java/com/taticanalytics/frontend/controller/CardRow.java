package com.taticanalytics.frontend.controller;

import javafx.geometry.Orientation;
import javafx.scene.Node;
import javafx.scene.layout.Pane;

/** Two equal cards side by side while each keeps room for its value, one per row otherwise. */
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
        double available = width < 0 ? computePrefWidth(-1) : width;
        double card = cardWidth(available);
        double first = getChildren().get(0).prefHeight(card);
        double second = getChildren().get(1).prefHeight(card);
        return card < available ? Math.max(first, second) : first + GAP + second;
    }

    @Override
    protected void layoutChildren() {
        double card = cardWidth(getWidth());
        Node first = getChildren().get(0);
        Node second = getChildren().get(1);
        if (card < getWidth()) {
            first.resizeRelocate(0, 0, card, getHeight());
            second.resizeRelocate(card + GAP, 0, card, getHeight());
        } else {
            double top = first.prefHeight(card);
            first.resizeRelocate(0, 0, card, top);
            second.resizeRelocate(0, top + GAP, card, second.prefHeight(card));
        }
    }

    private static double cardWidth(double width) {
        double half = Math.floor((width - GAP) / 2);
        return half >= StatCard.MIN_WIDTH ? half : width;
    }
}
