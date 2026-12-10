package com.taticanalytics.frontend.controller;

import javafx.scene.layout.Region;

/** The colour dot of a team. It never stands alone: the team name is always written beside it. */
final class TeamSwatch {
    private TeamSwatch() {
    }

    static void apply(Region swatch, Integer teamId) {
        swatch.getStyleClass().setAll("team-swatch", colorClass(teamId) + "-swatch");
    }

    /** {@code team1}, {@code team2} or {@code no-team}, which also covers any other id. */
    static String colorClass(Integer teamId) {
        if (teamId != null && (teamId == 1 || teamId == 2)) {
            return "team" + teamId;
        }
        return "no-team";
    }
}
