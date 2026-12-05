package com.taticanalytics.frontend.ranking;

import java.util.ArrayList;
import java.util.Collection;
import java.util.Comparator;
import java.util.List;

/** Orders player rows by distance. */
final class DistanceRanking {

    private DistanceRanking() {
    }

    /**
     * Returns measured players first, by decreasing distance, followed by unconfirmed zeros,
     * failed loads and then players with insufficient data. Equal positive distances share a
     * position and the next position is skipped (1, 1, 3). Player ID breaks display ties.
     */
    static List<RankingEntry> rank(Collection<RankingEntry> entries) {
        List<RankingEntry> measured = new ArrayList<>();
        List<RankingEntry> unranked = new ArrayList<>();
        for (RankingEntry entry : entries) {
            if (entry.status() == RankingEntry.Status.MEASURED) {
                measured.add(entry);
            } else {
                unranked.add(entry.position() == RankingEntry.UNRANKED
                        ? entry
                        : entry.withPosition(RankingEntry.UNRANKED));
            }
        }
        measured.sort(Comparator.<RankingEntry>comparingDouble(RankingEntry::distanceMeters)
                .reversed()
                .thenComparingInt(RankingEntry::playerId));
        unranked.sort(Comparator.<RankingEntry>comparingInt(entry -> unrankedOrder(entry.status()))
                .thenComparingInt(RankingEntry::playerId));

        List<RankingEntry> ranked = new ArrayList<>(entries.size());
        int position = RankingEntry.UNRANKED;
        for (int index = 0; index < measured.size(); index++) {
            RankingEntry entry = measured.get(index);
            if (index == 0 || !entry.distanceMeters().equals(measured.get(index - 1).distanceMeters())) {
                position = index + 1;
            }
            ranked.add(entry.withPosition(position));
        }
        ranked.addAll(unranked);
        return List.copyOf(ranked);
    }

    private static int unrankedOrder(RankingEntry.Status status) {
        return switch (status) {
            case UNCONFIRMED_ZERO -> 0;
            case LOAD_FAILED -> 1;
            case INSUFFICIENT_DATA -> 2;
            case MEASURED -> throw new IllegalStateException("Measured entries must be ranked");
        };
    }
}
