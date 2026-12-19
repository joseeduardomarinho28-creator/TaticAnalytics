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
 * @param distanceMeters total distance, present for {@link Status#MEASURED} and {@link Status#UNCONFIRMED_ZERO}
 */
public record RankingEntry(
        int position,
        int playerId,
        Integer teamId,
        int frameCount,
        Status status,
        Double distanceMeters,
        Integer sprintCount) {

    public RankingEntry(int position, int playerId, Integer teamId, int frameCount, Status status, Double distanceMeters) {
        this(position, playerId, teamId, frameCount, status, distanceMeters, null);
    }

    /** Position of a player that takes no part in the ordering. */
    public static final int UNRANKED = 0;

    /**
     * The backend only measures movement between two appearances in adjacent frames, so a
     * player seen fewer times than this has no measurement at all.
     */
    public static final int MIN_FRAMES = 2;

    public enum Status {
        /** Positive distance, proving at least one consecutive-frame measurement exists. */
        MEASURED,
        /**
         * Returned zero with at least {@link #MIN_FRAMES} appearances; the current Core
         * contract does not confirm whether any two appearances were in consecutive frames.
         */
        UNCONFIRMED_ZERO,
        /** Too few appearances to measure any movement. */
        INSUFFICIENT_DATA,
        /** The statistics request did not produce a usable result. */
        LOAD_FAILED
    }

    static RankingEntry measured(TrackedEntitySummary player, double distanceMeters) {
        return measured(player, distanceMeters, 0);
    }

    static RankingEntry measured(TrackedEntitySummary player, double distanceMeters, int sprintCount) {
        if (!Double.isFinite(distanceMeters) || distanceMeters <= 0.0) {
            throw new IllegalArgumentException("Measured distance must be positive: " + distanceMeters);
        }
        return of(player, Status.MEASURED, distanceMeters, sprintCount);
    }

    static RankingEntry unconfirmedZero(TrackedEntitySummary player) {
        return unconfirmedZero(player, 0);
    }

    static RankingEntry unconfirmedZero(TrackedEntitySummary player, int sprintCount) {
        return of(player, Status.UNCONFIRMED_ZERO, 0.0, sprintCount);
    }

    static RankingEntry insufficientData(TrackedEntitySummary player) {
        return of(player, Status.INSUFFICIENT_DATA, null, null);
    }

    static RankingEntry loadFailed(TrackedEntitySummary player) {
        return of(player, Status.LOAD_FAILED, null, null);
    }

    RankingEntry withPosition(int newPosition) {
        return new RankingEntry(newPosition, playerId, teamId, frameCount, status, distanceMeters, sprintCount);
    }

    private static RankingEntry of(TrackedEntitySummary player, Status status, Double distanceMeters, Integer sprintCount) {
        return new RankingEntry(UNRANKED, player.id(), player.teamId(), player.frameCount(), status, distanceMeters, sprintCount);
    }
}
