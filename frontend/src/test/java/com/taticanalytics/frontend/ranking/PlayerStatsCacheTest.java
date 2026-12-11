package com.taticanalytics.frontend.ranking;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;

import java.util.ArrayList;
import java.util.List;

import com.taticanalytics.frontend.model.PlayerStats;
import com.taticanalytics.frontend.model.TrackedEntitySummary;

import org.junit.jupiter.api.Test;

class PlayerStatsCacheTest {
    private final PlayerStatsCache cache = new PlayerStatsCache();
    private final List<Integer> requested = new ArrayList<>();
    private double distance = 100;
    private RuntimeException failure;
    private int lists;

    private final RankingLoader.PlayerSource source = new RankingLoader.PlayerSource() {
        @Override
        public List<TrackedEntitySummary> listEntities() {
            lists++;
            return List.of();
        }

        @Override
        public PlayerStats getPlayerStats(int playerId) {
            requested.add(playerId);
            if (failure != null) {
                throw failure;
            }
            return new PlayerStats(distance, 1.0, 3.6);
        }
    };

    @Test
    void anAnswerIsReusedByLaterSourcesOfTheSameMatchOnly() {
        assertEquals(100, cache.caching(null, source).getPlayerStats(7).totalDistance());
        distance = 200;
        assertEquals(100, cache.caching(null, source).getPlayerStats(7).totalDistance());
        assertEquals(200, cache.caching("upload-1", source).getPlayerStats(7).totalDistance());
        distance = 300;
        assertEquals(300, cache.caching("upload-2", source).getPlayerStats(7).totalDistance());
        assertEquals(200, cache.caching("upload-1", source).getPlayerStats(7).totalDistance());
        assertEquals(List.of(7, 7, 7), requested);
    }

    @Test
    void failuresAndUnusableAnswersAreRequestedAgain() {
        RankingLoader.PlayerSource cached = cache.caching(null, source);
        failure = new IllegalStateException("unreachable");
        assertThrows(IllegalStateException.class, () -> cached.getPlayerStats(7));
        failure = null;
        distance = -1;
        cached.getPlayerStats(7);
        distance = 100;

        assertEquals(100, cached.getPlayerStats(7).totalDistance());
        assertEquals(100, cached.getPlayerStats(7).totalDistance());
        assertEquals(List.of(7, 7, 7), requested);
    }

    @Test
    void thePlayerListIsAlwaysRequested() {
        cache.caching(null, source).listEntities();
        cache.caching(null, source).listEntities();

        assertEquals(2, lists);
    }
}
