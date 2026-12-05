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
     * Returns measured players first, by decreasing distance, followed by failed loads and
     * then players with insufficient data. Equal distances share a position and the next
     * position is skipped (1, 1, 3). Player ID breaks display ties.
     */
    static List<RankingEntry> rank(Collection<RankingEntry> entries) {
        List<RankingEntry> measured = new ArrayList<>();
        List<RankingEntry> unranked = new ArrayList<>();
        for (RankingEntry entry : entries) {
            (entry.status() == RankingEntry.Status.MEASURED ? measured : unranked).add(entry);
        }
        measured.sort(Comparator.<RankingEntry>comparingDouble(RankingEntry::distanceMeters)
                .reversed()
                .thenComparingInt(RankingEntry::playerId));
        unranked.sort(Comparator.<RankingEntry, Boolean>comparing(
                        entry -> entry.status() == RankingEntry.Status.INSUFFICIENT_DATA)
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
}
