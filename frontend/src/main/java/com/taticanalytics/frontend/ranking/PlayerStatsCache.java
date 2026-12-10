package com.taticanalytics.frontend.ranking;

import java.util.List;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;

import com.taticanalytics.frontend.model.PlayerStats;
import com.taticanalytics.frontend.model.TrackedEntitySummary;

/**
 * Statistics already answered for each match, kept in memory while the application runs, so that
 * opening the player list again only requests what is missing. The player list itself is always
 * requested, and failures are never stored.
 */
public final class PlayerStatsCache {

    /** The sample is the {@code null} match. */
    private record Key(String matchId, int playerId) {
    }

    private final Map<Key, PlayerStats> answered = new ConcurrentHashMap<>();

    RankingLoader.PlayerSource caching(String matchId, RankingLoader.PlayerSource source) {
        return new RankingLoader.PlayerSource() {
            @Override
            public List<TrackedEntitySummary> listEntities() {
                return source.listEntities();
            }

            @Override
            public PlayerStats getPlayerStats(int playerId) {
                Key key = new Key(matchId, playerId);
                PlayerStats stats = answered.get(key);
                if (stats == null) {
                    stats = source.getPlayerStats(playerId);
                    // The loader reports a negative distance as a failure, so it can be repeated.
                    if (stats.totalDistance() >= 0) {
                        answered.put(key, stats);
                    }
                }
                return stats;
            }
        };
    }
}
