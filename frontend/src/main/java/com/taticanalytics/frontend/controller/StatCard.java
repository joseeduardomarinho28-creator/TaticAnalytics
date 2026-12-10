package com.taticanalytics.frontend.controller;

import com.taticanalytics.frontend.component.Icon;

import javafx.geometry.Pos;
import javafx.scene.control.Label;
import javafx.scene.layout.HBox;
import javafx.scene.layout.Region;
import javafx.scene.layout.StackPane;

/** The heading shared by the player screen cards: a round icon and the name of the value. */
final class StatCard {
    /** Narrowest card that still fits a value beside another one. */
    static final double MIN_WIDTH = 150;

    private StatCard() {
    }

    static HBox heading(Icon icon, String title) {
        StackPane badge = new StackPane(icon.node(16));
        badge.getStyleClass().add("stat-icon");
        badge.setMinSize(Region.USE_PREF_SIZE, Region.USE_PREF_SIZE);
        Label label = new Label(title);
        label.getStyleClass().add("stat-label");
        label.setWrapText(true);
        label.setMinWidth(0);
        label.setMinHeight(Region.USE_PREF_SIZE);
        HBox heading = new HBox(8, badge, label);
        heading.setAlignment(Pos.CENTER_LEFT);
        return heading;
    }
}
