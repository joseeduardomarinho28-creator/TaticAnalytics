package com.taticanalytics.frontend.controller;

import static org.junit.jupiter.api.Assertions.assertEquals;

import javafx.scene.layout.Region;
import org.junit.jupiter.api.Test;

class CardRowTest {

    @Test
    void laysOutThreeChildrenInTwoColumnsWhenWide() {
        CardRow row = new CardRow();
        Region first = card(80);
        Region second = card(100);
        Region third = card(90);
        row.getChildren().setAll(first, second, third);

        double width = 2 * StatCard.MIN_WIDTH + 12 + 40;
        double prefHeight = row.prefHeight(width);
        assertEquals(100 + 12 + 90, prefHeight, 1e-6);

        row.resize(width, prefHeight);
        row.layout();

        double expectedCardWidth = Math.floor((width - 12) / 2);
        assertEquals(0, first.getLayoutX(), 1e-6);
        assertEquals(0, first.getLayoutY(), 1e-6);
        assertEquals(expectedCardWidth, first.getWidth(), 1e-6);
        assertEquals(100, first.getHeight(), 1e-6);

        assertEquals(expectedCardWidth + 12, second.getLayoutX(), 1e-6);
        assertEquals(0, second.getLayoutY(), 1e-6);
        assertEquals(expectedCardWidth, second.getWidth(), 1e-6);
        assertEquals(100, second.getHeight(), 1e-6);

        assertEquals(0, third.getLayoutX(), 1e-6);
        assertEquals(112, third.getLayoutY(), 1e-6);
        assertEquals(expectedCardWidth, third.getWidth(), 1e-6);
        assertEquals(90, third.getHeight(), 1e-6);
    }

    @Test
    void stacksThreeChildrenVerticallyWhenNarrow() {
        CardRow row = new CardRow();
        Region first = card(80);
        Region second = card(100);
        Region third = card(90);
        row.getChildren().setAll(first, second, third);

        double width = StatCard.MIN_WIDTH;
        double prefHeight = row.prefHeight(width);
        assertEquals(80 + 12 + 100 + 12 + 90, prefHeight, 1e-6);

        row.resize(width, prefHeight);
        row.layout();

        assertEquals(0, first.getLayoutY(), 1e-6);
        assertEquals(width, first.getWidth(), 1e-6);
        assertEquals(80, first.getHeight(), 1e-6);

        assertEquals(92, second.getLayoutY(), 1e-6);
        assertEquals(width, second.getWidth(), 1e-6);
        assertEquals(100, second.getHeight(), 1e-6);

        assertEquals(204, third.getLayoutY(), 1e-6);
        assertEquals(width, third.getWidth(), 1e-6);
        assertEquals(90, third.getHeight(), 1e-6);
    }

    @Test
    void preservesTwoCardLayoutWhenWideAndNarrow() {
        CardRow row = new CardRow();
        Region first = card(80);
        Region second = card(100);
        row.getChildren().setAll(first, second);

        double wide = 2 * StatCard.MIN_WIDTH + 12 + 40;
        assertEquals(100, row.prefHeight(wide), 1e-6);
        row.resize(wide, 120);
        row.layout();

        double expectedCardWidth = Math.floor((wide - 12) / 2);
        assertEquals(0, first.getLayoutX(), 1e-6);
        assertEquals(0, first.getLayoutY(), 1e-6);
        assertEquals(expectedCardWidth, first.getWidth(), 1e-6);
        assertEquals(120, first.getHeight(), 1e-6);
        assertEquals(expectedCardWidth + 12, second.getLayoutX(), 1e-6);
        assertEquals(0, second.getLayoutY(), 1e-6);
        assertEquals(expectedCardWidth, second.getWidth(), 1e-6);
        assertEquals(120, second.getHeight(), 1e-6);

        double narrow = StatCard.MIN_WIDTH;
        assertEquals(80 + 12 + 100, row.prefHeight(narrow), 1e-6);
        row.resize(narrow, 80 + 12 + 100);
        row.layout();
        assertEquals(0, first.getLayoutY(), 1e-6);
        assertEquals(narrow, first.getWidth(), 1e-6);
        assertEquals(80, first.getHeight(), 1e-6);
        assertEquals(92, second.getLayoutY(), 1e-6);
        assertEquals(narrow, second.getWidth(), 1e-6);
        assertEquals(100, second.getHeight(), 1e-6);
    }

    private static Region card(double prefHeight) {
        Region region = new Region();
        region.setPrefHeight(prefHeight);
        return region;
    }
}
