package com.taticanalytics.frontend.model;

/**
 * One line of the per-player possession table.
 *
 * @param playerId   id of the player entity
 * @param teamId     the player's team, or {@code null} when the entity list does not inform it
 * @param seconds    accumulated possession time
 * @param percentage share of the possession time of all listed players, from 0 to 100
 */
public record PlayerPossessionRow(int playerId, Integer teamId, double seconds, double percentage) {
}
