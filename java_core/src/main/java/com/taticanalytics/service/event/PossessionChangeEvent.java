package com.taticanalytics.service.event;

// PURPOSE (TA-78):
// The "message" of the Observer pattern. Every time the ball changes hands, the strategy builds ONE of these
// and sends it to everyone who subscribed. It only describes WHAT happened: it has no logic.
//
// JAVA CONCEPT: `record` as an event
// A record is immutable (its fields can never change after creation). That is exactly what we want for an
// event: it is a photograph of a moment that already happened, and no observer should be able to alter it
// for the others.
//
// JAVA CONCEPT: `Integer` (with capital I) versus `int`
// `int` is a primitive and ALWAYS has a value (0 by default). `Integer` is the object version of it and can
// also be `null`, which means "nobody". We need that here: when the ball is loose or missing, there is no new
// possessor, so `newPlayerId` must be able to say "nobody". The first possession of the match has no previous
// possessor either.
//
// Fields:
//   frameId          - the frame where the change was detected
//   timestamp        - the time (in seconds) of that frame
//   previousPlayerId - who had the ball before (null = nobody)
//   newPlayerId      - who has the ball now (null = nobody, the ball is loose, missing or out of play)
//   teamId           - the team of the new possessor (null when newPlayerId is null)
public record PossessionChangeEvent(
        int frameId,
        double timestamp,
        Integer previousPlayerId,
        Integer newPlayerId,
        Integer teamId) {
}
