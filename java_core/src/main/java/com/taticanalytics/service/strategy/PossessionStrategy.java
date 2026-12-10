package com.taticanalytics.service.strategy;

import java.util.Collections;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.function.BiConsumer;
import java.util.function.Function;

import com.taticanalytics.model.Ball;
import com.taticanalytics.model.Entity;
import com.taticanalytics.model.FrameData;
import com.taticanalytics.model.GameStatus;
import com.taticanalytics.model.Player;
import com.taticanalytics.service.event.PossessionChangeEvent;
import com.taticanalytics.service.event.PossessionObserver;
import com.taticanalytics.util.MatchConstants;

// PURPOSE (TA-77):
// The ball possession algorithm, moved out of `AnalyticsService`. Before, there were TWO copies of it:
// `calculatePossessionTimePerPlayer` and `calculatePossessionTimePerTeam`. They were identical except for ONE
// detail: the KEY of the result map (the player id in one, the team id in the other). Here there is a single
// copy, and that one detail is handed to the class from outside.
//
// JAVA CONCEPT: `Function<Player, Integer>` (a function passed as a value)
// `Function<A, B>` is a Java type that represents "something that receives an A and returns a B".
// Here it is "receives a `Player` and returns an `Integer`": the key under which the possession time is
// credited. `Player::getId` and `Player::getTeamId` are METHOD REFERENCES: a short way to say
// "use the method `getId` (or `getTeamId`) of the player I receive". Calling `keyExtractor.apply(player)`
// runs that method. So one algorithm serves both cases, and only the function changes.
//
// This is the Strategy idea again, in miniature: the part that varies (how to get the key) is passed in.
//
// DESIGN PATTERN (TA-78): Observer
// This class is also the SUBJECT (the "observable") of the Observer pattern: anyone who implements
// `PossessionObserver` can subscribe with `addObserver`, and is told every time the ball changes hands.
// Events carry player IDs, regardless of how the strategy groups possession time.
public class PossessionStrategy implements MetricCalculationStrategy<Map<Integer, Double>> {

    // Rounding tolerance so cumulative floating-point timestamp steps (e.g. five 0.1 s frames = 0.5 s)
    // do not miss an exact confirmation or detection gap boundary by ~1e-16.
    private static final double ROUNDING_TOLERANCE_SECONDS = 1e-9;

    // `final`: set once in the constructor and never changed afterwards.
    private final Function<Player, Integer> keyExtractor;

    public PossessionStrategy(Function<Player, Integer> keyExtractor) {
        this.keyExtractor = keyExtractor;
    }

    // JAVA CONCEPT: static factory methods
    // Two named ways of building the same class. The name says what is being built, which is clearer than
    // `new PossessionStrategy(Player::getId)` repeated all over the project.

    // Possession credited to each PLAYER: the key is the player id.
    public static PossessionStrategy perPlayer() {
        return new PossessionStrategy(Player::getId);
    }

    // Possession credited to each TEAM: the key is the team id.
    public static PossessionStrategy perTeam() {
        return new PossessionStrategy(Player::getTeamId);
    }

    // =====================================================================
    // OBSERVER PATTERN (TA-78): the subscription list
    // =====================================================================

    // The list of subscribers. We store them as the INTERFACE type: this class never knows what the
    // observers do, only that they can receive a `PossessionChangeEvent`.
    //
    // JAVA CONCEPT: `CopyOnWriteArrayList`
    // It is a normal list, but safe when the list changes while it is being walked through. Example: an
    // observer that unsubscribes itself inside `onPossessionChange` would make a plain `ArrayList` throw
    // `ConcurrentModificationException`. Here it is allowed.
    private final CopyOnWriteArrayList<PossessionObserver> observers = new CopyOnWriteArrayList<>();

    // Subscribe: from now on, `observer` will be told about every change of possessor.
    public void addObserver(PossessionObserver observer) {
        observers.addIfAbsent(Objects.requireNonNull(observer));
    }

    // Unsubscribe: `observer` stops receiving events.
    public void removeObserver(PossessionObserver observer) {
        observers.remove(observer);
    }

    @Override
    public Map<Integer, Double> calculate(List<FrameData> frames, MetricParams params) {
        return calculate(frames, params, null);
    }

    /**
     * Calculates possession and also reports this calculation's changes to {@code observer}.
     *
     * <p>The observer is not registered and is not kept after the call. Subscribers added with
     * {@link #addObserver} still receive the same events, before {@code observer}. If {@code observer} is
     * also one of those subscribers (the same instance), it receives each event once. Delivery is
     * synchronous: an exception from any receiver aborts the calculation, and receivers that come later
     * miss that event.
     *
     * <p>{@link #calculate(List, MetricParams)} delegates here with a {@code null} observer. A subclass that
     * overrides only that two-argument method is not reached by a direct call to this one.
     *
     * @param observer receiver for this calculation, or {@code null} for none
     */
    public Map<Integer, Double> calculate(List<FrameData> frames, MetricParams params, PossessionObserver observer) {
        return calculate(frames, params, observer, null);
    }

    /**
     * Same calculation, also reporting the running totals after each frame, in a single pass (TA-128).
     *
     * <p>The totals reported after frame N are what a calculation over the first N frames returns. The map
     * is a read-only view that keeps changing: copy what must outlive the call.
     *
     * @param afterFrame receiver of each frame and the totals up to it, or {@code null} for none
     */
    public Map<Integer, Double> calculate(List<FrameData> frames, MetricParams params, PossessionObserver observer,
            BiConsumer<FrameData, Map<Integer, Double>> afterFrame) {
        Objects.requireNonNull(params, "params");

        // The old methods received the radius as a parameter. Now it arrives packed in `params`,
        // together with the minimum confirmation time in seconds (TA-127).
        double radiusMeters = params.radiusMeters();
        double confirmationSeconds = params.confirmationSeconds();
        if (!Double.isFinite(confirmationSeconds) || confirmationSeconds < 0.0) {
            throw new IllegalArgumentException(
                    "Parameter 'confirmationSeconds' must be a finite number greater than or equal to 0");
        }
        boolean immediateSwitch = confirmationSeconds == 0.0;
        double missingBallTolerance = immediateSwitch ? 0.0 : MatchConstants.POSSESSION_MISSING_BALL_TOLERANCE_SECONDS;
        double confirmationThreshold = confirmationSeconds
                - Math.min(ROUNDING_TOLERANCE_SECONDS, confirmationSeconds * 1e-6);

        Map<Integer, Double> possessionMap = new HashMap<>();
        Map<Integer, Double> totalsView = Collections.unmodifiableMap(possessionMap);

        // TA-127 state machine:
        // - `confirmedKey` / `confirmedPlayerId`: the currently confirmed possessor (null = nobody).
        // - `pendingKey` / `pendingSeconds`: a candidate key (player id in per-player mode, team id in
        //   per-team mode) accumulating consecutive IN_PLAY time within `radiusMeters`.
        //   While a candidate is pending, intervals are buffered in `pendingSeconds` (neither the previous
        //   possessor nor the unconfirmed candidate receives time immediately). If the candidate reaches
        //   `confirmationSeconds`, it is confirmed and credited with `pendingSeconds`; otherwise `pendingSeconds`
        //   is discarded so possession is never invented.
        // - Short gaps in ball detection pause both pending and confirmed possession without counting
        //   elapsed time. Longer gaps, stoppages and frame/timestamp discontinuities clear both states.
        Integer confirmedKey = null;
        Integer confirmedPlayerId = null;
        Integer lastReportedPlayerId = null;

        Integer pendingKey = null;
        double pendingSeconds = 0.0;

        double previousTimestamp = 0.0;
        int previousFrameId = -1;
        boolean previousBallVisible = false;
        double lastVisibleBallTimestamp = Double.NaN;

        for (FrameData frame : frames) {
            boolean hasPrevious = previousFrameId != -1;
            boolean consecutiveFrame = hasPrevious && ((long) frame.getFrameId() - previousFrameId) == 1L;
            double deltaTime = hasPrevious ? frame.getTimestamp() - previousTimestamp : 0.0;
            boolean brokenContinuity = hasPrevious && (!consecutiveFrame || !Double.isFinite(deltaTime) || deltaTime < 0.0);

            boolean inPlay = frame.getGameStatus() == GameStatus.IN_PLAY;
            Ball ball = inPlay ? findBall(frame) : null;
            boolean ballVisible = ball != null;
            boolean interruptedDetection = !ballVisible || !previousBallVisible;
            boolean toleratedDetectionGap = interruptedDetection && inPlay && missingBallTolerance > 0.0
                    && frame.getTimestamp() - lastVisibleBallTimestamp
                            <= missingBallTolerance + ROUNDING_TOLERANCE_SECONDS;
            // Immediate switching uses the original interval check from before TA-127.
            boolean creditableInterval = deltaTime > 0.0 && (immediateSwitch
                    ? hasPrevious && frame.getFrameId() - previousFrameId == 1
                    : !brokenContinuity && !interruptedDetection);
            Player observedPlayer = null;

            if ((!immediateSwitch && brokenContinuity) || (interruptedDetection && !toleratedDetectionGap)) {
                // A long detection gap, stoppage or discontinuity clears both states before this frame
                // can start a new candidate. With confirmation disabled, preserve single-frame switching.
                pendingKey = null;
                pendingSeconds = 0.0;
                confirmedKey = null;
                confirmedPlayerId = null;
            }

            if (ballVisible) {
                ClosestPlayerResult closestResult = findClosestPlayer(frame, ball);
                if (closestResult.player() != null && closestResult.distance() <= radiusMeters) {
                    observedPlayer = closestResult.player();
                }
                Integer observedKey = observedPlayer == null ? null : keyExtractor.apply(observedPlayer);

                if (creditableInterval && confirmedKey != null && pendingKey == null) {
                    // LOGIC CONCEPT: Avoiding "Future Bias"
                    // Credit the elapsed time since the previous frame to the confirmed possessor that
                    // actually held the ball at the previous frame, BEFORE updating state for this frame.
                    // When `pendingKey != null`, the previous frame belonged to an unconfirmed candidate,
                    // so we hold that interval for the candidate rather than crediting the old possessor.
                    possessionMap.merge(confirmedKey, deltaTime, Double::sum);
                }

                if (immediateSwitch) {
                    // Match the original single-frame algorithm even for a custom extractor returning null.
                    confirmedKey = observedKey;
                    confirmedPlayerId = observedPlayer == null ? null : observedPlayer.getId();
                } else if (observedPlayer == null || observedKey == null) {
                    // A visible loose ball clears possession immediately.
                    pendingKey = null;
                    pendingSeconds = 0.0;
                    confirmedKey = null;
                    confirmedPlayerId = null;
                } else if (Objects.equals(observedKey, confirmedKey)) {
                    // Confirmed possessor kept (or immediately regained after an unconfirmed deflection) the ball.
                    // In per-team mode, a pass between teammates keeps the same team key without resetting.
                    pendingKey = null;
                    pendingSeconds = 0.0;
                    confirmedPlayerId = observedPlayer.getId();
                } else if (Objects.equals(observedKey, pendingKey)) {
                    // Same candidate remains within radius on a consecutive frame (teammate hand-off in per-team mode
                    // keeps the same team key and continues accumulating).
                    if (creditableInterval) {
                        pendingSeconds += deltaTime;
                    }
                    if (pendingSeconds > 0.0 && pendingSeconds >= confirmationThreshold) {
                        possessionMap.merge(pendingKey, pendingSeconds, Double::sum);
                        confirmedKey = pendingKey;
                        confirmedPlayerId = observedPlayer.getId();
                        pendingKey = null;
                        pendingSeconds = 0.0;
                    }
                } else {
                    // New candidate starts accumulating confirmation time; any previous unconfirmed candidate is dropped.
                    pendingKey = observedKey;
                    pendingSeconds = 0.0;
                }
                lastVisibleBallTimestamp = frame.getTimestamp();
            }

            // Report changes to the confirmed possessor at the frame where they take effect.
            if (!Objects.equals(lastReportedPlayerId, confirmedPlayerId) && (observer != null || !observers.isEmpty())) {
                Integer teamId = confirmedPlayerId == null ? null : observedPlayer.getTeamId();
                PossessionChangeEvent event = new PossessionChangeEvent(
                        frame.getFrameId(),
                        frame.getTimestamp(),
                        lastReportedPlayerId,
                        confirmedPlayerId,
                        teamId);
                notifyObservers(event, observer);
            }
            lastReportedPlayerId = confirmedPlayerId;

            previousFrameId = frame.getFrameId();
            previousTimestamp = frame.getTimestamp();
            previousBallVisible = ballVisible;
            if (afterFrame != null) {
                afterFrame.accept(frame, totalsView);
            }
        }
        return possessionMap;
    }

    private void notifyObservers(PossessionChangeEvent event, PossessionObserver localObserver) {
        // The loop walks a snapshot of the subscriptions, so we note whether THIS delivery
        // already reached the local observer, even if it unsubscribes while being called.
        boolean reachedLocalObserver = false;
        for (PossessionObserver subscriber : observers) {
            reachedLocalObserver |= subscriber == localObserver;
            subscriber.onPossessionChange(event);
        }
        if (localObserver != null && !reachedLocalObserver) {
            localObserver.onPossessionChange(event);
        }
    }

    // =====================================================================
    // PRIVATE UTILITY METHODS (moved here unchanged from `AnalyticsService`)
    // =====================================================================

    // JAVA CONCEPT: Pattern Matching for instanceof (Java 16+)
    // `instanceof` checks if an object belongs to a specific class. 
    // Historically, you had to check it, then cast it on the next line.
    // Now, `entity instanceof Ball b` does both! If `entity` is a `Ball`, it creates a 
    // new variable `b` automatically cast to `Ball` so you can use it immediately.
    private Ball findBall (FrameData frame) {
         for (Entity entity : frame.getEntities()) {
            if (entity instanceof Ball b) {
                return b;
            }
        }
        return null; // Return null if the ball is occluded/missing in this frame
    }
    
    // Finds which player is physically closest to the ball.
    private ClosestPlayerResult findClosestPlayer(FrameData frame, Ball ball) {
        Player closestPlayer = null;
        // Start the minimum distance at the highest possible number in Java.
        double minDistance = Double.MAX_VALUE;

        for (Entity entity : frame.getEntities()) {
            if (entity instanceof Player player) {
                // Calculate distance between player and ball
                double dx = player.getX() - ball.getX();
                double dy = player.getY() - ball.getY();
                double distance = Math.sqrt(dx * dx + dy * dy);

                if (distance < minDistance) {
                    minDistance = distance;
                    closestPlayer = player;
                }
            }
        }
        return new ClosestPlayerResult(closestPlayer, minDistance);
    }

    // JAVA CONCEPT: Records (Java 14+)
    // A `record` is a special, ultra-compact class designed exclusively to hold immutable data. 
    // It automatically generates the constructor, getters, `equals()`, and `toString()` methods!
    // We use it here because `findClosestPlayer` needs to return TWO pieces of information 
    // (the Player AND the distance), and Java methods can normally only return one thing.
    private record ClosestPlayerResult(Player player, double distance) {}
}
