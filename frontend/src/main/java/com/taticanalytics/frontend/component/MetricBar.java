package com.taticanalytics.frontend.component;

import javafx.scene.AccessibleRole;
import javafx.scene.control.ProgressBar;

/** A visual scale inside a cell that already announces the metric and has a team column. */
public final class MetricBar extends ProgressBar {
    public MetricBar() {
        super(0);
        getStyleClass().add("metric-bar");
        setMaxWidth(Double.MAX_VALUE);
        setMinWidth(0);
        setMouseTransparent(true);
        setFocusTraversable(false);
        setAccessibleRole(AccessibleRole.NODE);
    }

    public void update(double share, Integer teamId) {
        getStyleClass().removeAll("metric-team1", "metric-team2");
        if (Integer.valueOf(1).equals(teamId)) {
            getStyleClass().add("metric-team1");
        } else if (Integer.valueOf(2).equals(teamId)) {
            getStyleClass().add("metric-team2");
        }
        setProgress(share);
        setVisible(share > 0);
    }
}
