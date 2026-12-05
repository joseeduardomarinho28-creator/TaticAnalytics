package com.taticanalytics.frontend.ranking;

import com.taticanalytics.frontend.model.TrackedEntitySummary;

/**
 * One player row of the distance ranking.
 *
 * @param position 1-based ranking position, or {@link #UNRANKED}
 * @param playerId player ID reported by {@code /players}
 * @param teamId team ID, or {@code null} when the backend could not determine it
 * @param frameCount number of frames in which the player appears
 * @param status whether the distance can be compared with the others
 * @param distanceMeters total distance, present only for {@link Status#MEASURED}
 */
public record RankingEntry(
        int position,
        int playerId,
        Integer teamId,
        int frameCount,
        Status status,
        Double distanceMeters) {

    /** Position of a player that takes no part in the ordering. */
    public static final int UNRANKED = 0;

    /**
     * The backend only measures movement between two appearances in adjacent frames, so a
     * player seen fewer times than this has no measurement at all.
     */
    public static final int MIN_FRAMES = 2;

    public enum Status {
        /** The distance is comparable. Zero is a legitimate value here. */
        MEASURED,
        /** Too few appearances to measure any movement. */
        INSUFFICIENT_DATA,
        /** The statistics request did not produce a usable result. */
        LOAD_FAILED
    }

    static RankingEntry measured(TrackedEntitySummary player, double distanceMeters) {
        return of(player, Status.MEASURED, distanceMeters);
    }

    static RankingEntry insufficientData(TrackedEntitySummary player) {
        return of(player, Status.INSUFFICIENT_DATA, null);
    }

    static RankingEntry loadFailed(TrackedEntitySummary player) {
        return of(player, Status.LOAD_FAILED, null);
    }

    RankingEntry withPosition(int newPosition) {
        return new RankingEntry(newPosition, playerId, teamId, frameCount, status, distanceMeters);
    }

    private static RankingEntry of(TrackedEntitySummary player, Status status, Double distanceMeters) {
        return new RankingEntry(UNRANKED, player.id(), player.teamId(), player.frameCount(), status, distanceMeters);
    }
}
