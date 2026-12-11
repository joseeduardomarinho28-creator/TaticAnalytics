package com.taticanalytics.frontend.controller;

import java.util.List;
import java.util.Map;

import com.taticanalytics.frontend.client.AnalyticsApiClient;
import com.taticanalytics.frontend.client.AnalyticsApiConfig;
import com.taticanalytics.frontend.model.PlayerStats;
import com.taticanalytics.frontend.model.TrackedEntitySummary;

/**
 * Answers the player list and possession panels without HTTP, for scenarios that script the requests
 * of the chosen player. {@code PlayerScreenIT} covers those panels.
 */
public final class OverviewStub extends AnalyticsApiClient {
    private final List<TrackedEntitySummary> players;

    public OverviewStub(List<TrackedEntitySummary> players) {
        super(AnalyticsApiConfig.of("http://127.0.0.1:1"));
        this.players = List.copyOf(players);
    }

    @Override
    public List<TrackedEntitySummary> listEntities() {
        return players;
    }

    @Override
    public PlayerStats getPlayerStats(int playerId) {
        return new PlayerStats(100, 1.0, 3.6);
    }

    @Override
    public Map<Integer, Double> getPossessionPerPlayer(Double radius) {
        return Map.of();
    }

    @Override
    public Map<Integer, Double> getPossessionPerTeam(Double radius) {
        return Map.of();
    }
}
