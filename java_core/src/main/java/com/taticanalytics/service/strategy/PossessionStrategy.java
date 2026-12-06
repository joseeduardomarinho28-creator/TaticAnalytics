package com.taticanalytics.service.strategy;

import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.function.Function;

import com.taticanalytics.model.Ball;
import com.taticanalytics.model.Entity;
import com.taticanalytics.model.FrameData;
import com.taticanalytics.model.GameStatus;
import com.taticanalytics.model.Player;
import com.taticanalytics.service.event.PossessionChangeEvent;
import com.taticanalytics.service.event.PossessionObserver;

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

        // The old methods received the radius as a parameter. Now it arrives packed in `params`.
        double radiusMeters = params.radiusMeters();

        Map<Integer, Double> possessionMap = new HashMap<>();

        Integer currentPossessionKey = null;
        Integer previousPlayerId = null;
        double previousTimestamp = 0.0;
        int previousFrameId = -1;
            
        for (FrameData frame : frames) {
            Ball ball = frame.getGameStatus() == GameStatus.IN_PLAY ? findBall(frame) : null;

            Player newPossessor = null;

            if (ball != null) {

                // LOGIC CONCEPT: Avoiding "Future Bias"
                // This is a subtle but critical piece of logic.
                // We calculate `deltaTime` since the last frame. But who gets credit for that time?
                // The player or team that had the ball in the PAST (`currentPossessionKey`).
                // We MUST award the time BEFORE we update the state to the new possessor. 
                // If we check who has the ball now, and award them the past 1 second of time, 
                // we are predicting the future, which ruins the analytics.
                if ((previousFrameId != -1) && (frame.getFrameId() - previousFrameId) == 1) {
                    double deltaTime = frame.getTimestamp() - previousTimestamp;

                    if (currentPossessionKey != null && deltaTime > 0.0) {
                        // JAVA CONCEPT: Map.merge()
                        // Start at deltaTime when the key has no accumulated time yet.
                        possessionMap.merge(currentPossessionKey, deltaTime, Double::sum);
                    }
                }
                
                // Now that the past time is accounted for, who has the ball RIGHT NOW?
                ClosestPlayerResult closestResult = findClosestPlayer(frame, ball);
                
                // Check if the closest player is within the acceptable control radius
                if (closestResult.player() != null && closestResult.distance() <= radiusMeters) {
                    newPossessor = closestResult.player();
                }
            }

            currentPossessionKey = newPossessor == null ? null : keyExtractor.apply(newPossessor);
            Integer newPlayerId = newPossessor == null ? null : newPossessor.getId();

            // A loose, missing or out-of-play ball has no possessor. Report entry to and exit from that state
            // so the timeline captures when a player loses control and when play resumes with possession.
            if (!Objects.equals(previousPlayerId, newPlayerId) && (observer != null || !observers.isEmpty())) {
                PossessionChangeEvent event = new PossessionChangeEvent(
                        frame.getFrameId(),
                        frame.getTimestamp(),
                        previousPlayerId,
                        newPlayerId,
                        newPossessor == null ? null : newPossessor.getTeamId());
                // The loop walks a snapshot of the subscriptions, so we note whether THIS delivery
                // already reached the local observer, even if it unsubscribes while being called.
                boolean reachedLocalObserver = false;
                for (PossessionObserver subscriber : observers) {
                    reachedLocalObserver |= subscriber == observer;
                    subscriber.onPossessionChange(event);
                }
                if (observer != null && !reachedLocalObserver) {
                    observer.onPossessionChange(event);
                }
            }
            previousPlayerId = newPlayerId;

            previousFrameId = frame.getFrameId();
            previousTimestamp = frame.getTimestamp();
        }
        return possessionMap;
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
