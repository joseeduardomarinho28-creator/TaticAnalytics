package com.taticanalytics.service;

import java.util.Comparator;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.Set;

// Domain model imports
import com.taticanalytics.model.Ball;
import com.taticanalytics.model.Entity;
import com.taticanalytics.model.FrameData;
import com.taticanalytics.model.GameStatus;
import com.taticanalytics.model.HeatmapGrid;
import com.taticanalytics.model.Player;
import com.taticanalytics.model.PlayerStats;
import com.taticanalytics.model.Referee;
import com.taticanalytics.model.TrackedEntitySummary;
import com.taticanalytics.service.event.PossessionObserver;
import com.taticanalytics.service.strategy.AccelerationMetrics;
import com.taticanalytics.service.strategy.AccelerationStrategy;
import com.taticanalytics.service.strategy.DistanceSpeedStrategy;
import com.taticanalytics.service.strategy.HeatmapStrategy;
import com.taticanalytics.service.strategy.HighIntensityDistanceStrategy;
import com.taticanalytics.service.strategy.MetricCalculationStrategy;
import com.taticanalytics.service.strategy.MetricParams;
import com.taticanalytics.service.strategy.PlayerSpeedSeries;
import com.taticanalytics.service.strategy.PossessionStrategy;
import com.taticanalytics.service.strategy.SprintStrategy;
import com.taticanalytics.util.MatchConstants;

// LIBRARY & FRAMEWORK: Spring Boot
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;

// PURPOSE:
// This is the "front door" of the analytics. Controllers, the `Main` class and the tests call it to get
// distance, speed, possession and heatmaps.
//
// DESIGN PATTERN (TA-77): Strategy
// Before, this class contained ALL the algorithms (about 250 lines), including two almost identical
// copies of the possession logic. Now each algorithm lives in its own class inside the `strategy` package,
// and this class only DELEGATES: it packs the inputs into a `MetricParams` and asks the right strategy to
// `calculate`. The public methods below keep exactly the same names and parameters as before, so nobody
// that uses `AnalyticsService` needs to change.
//
//   AnalyticsService ──uses──▶ MetricCalculationStrategy<T>   (the interface: "calculate(frames, params)")
//                                  ▲            ▲            ▲
//                  DistanceSpeedStrategy   PossessionStrategy   HeatmapStrategy
//                    (PlayerStats)         (Map<Integer,Double>)   (HeatmapGrid)
//
// DESIGN PATTERN (TA-78): Observer
// The possession strategy announces changes of possessor. An observer can be passed to a single
// calculation, or subscribed with `addPossessionObserver` to receive the changes of every calculation.
// See `PossessionObserver` and `PossessionChangeEvent` in the `event` package.
//
// SPRING BOOT CONCEPT: @Service annotation
// By placing @Service here, we tell the Spring Framework:
// "Hey Spring, please create exactly one instance (a Singleton) of this class
// when the app starts, and automatically hand it to anyone who needs it."
// This is called Dependency Injection (Inversion of Control).
@Service
public class AnalyticsService {

    // The strategies this service delegates to. `final`: chosen once, in the constructor, never changed.
    // The fields are typed with the INTERFACE (not with `DistanceSpeedStrategy`, etc.) on purpose: this class
    // only needs to know "something that calculates this metric", not which concrete class it is.
    private final MetricCalculationStrategy<PlayerStats> distanceSpeedStrategy;
    private final MetricCalculationStrategy<Integer> sprintStrategy;
    private final MetricCalculationStrategy<AccelerationMetrics> accelerationStrategy;
    private final MetricCalculationStrategy<Double> highIntensityDistanceStrategy;
    private final MetricCalculationStrategy<Map<Integer, Double>> playerPossessionStrategy;
    private final MetricCalculationStrategy<Map<Integer, Double>> teamPossessionStrategy;
    private final MetricCalculationStrategy<HeatmapGrid> heatmapStrategy;

    // JAVA CONCEPT: Constructor chaining with `this(...)`
    // The no-arg constructor builds the default strategies and passes them to the constructor below.
    // We keep it public because `new AnalyticsService()` is used by `Main` and by tests.
    // Spring uses the property-aware constructor below.
    public AnalyticsService() {
        this(false);
    }

    @Autowired
    public AnalyticsService(@Value("${taticanalytics.speed.time-weighted:false}") boolean timeWeighted) {
        this(
            new DistanceSpeedStrategy(timeWeighted),
            new SprintStrategy(timeWeighted),
            new AccelerationStrategy(timeWeighted),
            new HighIntensityDistanceStrategy(timeWeighted),
            PossessionStrategy.perPlayer(),
            PossessionStrategy.perTeam(),
            new HeatmapStrategy()
        );
    }

    // Compatibility 4-strategy constructor (uses default sprint, acceleration and high-intensity strategies).
    public AnalyticsService(MetricCalculationStrategy<PlayerStats> distanceSpeedStrategy,
                            MetricCalculationStrategy<Map<Integer, Double>> playerPossessionStrategy,
                            MetricCalculationStrategy<Map<Integer, Double>> teamPossessionStrategy,
                            MetricCalculationStrategy<HeatmapGrid> heatmapStrategy) {
        this(distanceSpeedStrategy, new SprintStrategy(), new AccelerationStrategy(),
            new HighIntensityDistanceStrategy(), playerPossessionStrategy, teamPossessionStrategy, heatmapStrategy);
    }

    // Compatibility 5-strategy constructor (uses default acceleration and high-intensity strategies).
    public AnalyticsService(MetricCalculationStrategy<PlayerStats> distanceSpeedStrategy,
                            MetricCalculationStrategy<Integer> sprintStrategy,
                            MetricCalculationStrategy<Map<Integer, Double>> playerPossessionStrategy,
                            MetricCalculationStrategy<Map<Integer, Double>> teamPossessionStrategy,
                            MetricCalculationStrategy<HeatmapGrid> heatmapStrategy) {
        this(distanceSpeedStrategy, sprintStrategy, new AccelerationStrategy(),
            new HighIntensityDistanceStrategy(), playerPossessionStrategy, teamPossessionStrategy, heatmapStrategy);
    }

    // The "choose your strategies" constructor. It makes the pattern useful: a test (or a future feature)
    // can hand in a different algorithm without touching this class.
    public AnalyticsService(MetricCalculationStrategy<PlayerStats> distanceSpeedStrategy,
                            MetricCalculationStrategy<Integer> sprintStrategy,
                            MetricCalculationStrategy<AccelerationMetrics> accelerationStrategy,
                            MetricCalculationStrategy<Double> highIntensityDistanceStrategy,
                            MetricCalculationStrategy<Map<Integer, Double>> playerPossessionStrategy,
                            MetricCalculationStrategy<Map<Integer, Double>> teamPossessionStrategy,
                            MetricCalculationStrategy<HeatmapGrid> heatmapStrategy) {
        this.distanceSpeedStrategy = distanceSpeedStrategy;
        this.sprintStrategy = sprintStrategy;
        this.accelerationStrategy = accelerationStrategy;
        this.highIntensityDistanceStrategy = highIntensityDistanceStrategy;
        this.playerPossessionStrategy = playerPossessionStrategy;
        this.teamPossessionStrategy = teamPossessionStrategy;
        this.heatmapStrategy = heatmapStrategy;
    }

    public List<TrackedEntitySummary> listEntities(List<FrameData> frames) {
        Map<EntityKey, EntityAppearances> appearances = new HashMap<>();
        for (FrameData frame : frames) {
            Set<EntityKey> seenInFrame = new HashSet<>();
            for (Entity entity : frame.getEntities()) {
                String type;
                if (entity instanceof Player) {
                    type = "player";
                } else if (entity instanceof Ball) {
                    type = "ball";
                } else if (entity instanceof Referee) {
                    type = "referee";
                } else {
                    continue;
                }

                EntityKey key = new EntityKey(entity.getId(), type);
                if (seenInFrame.add(key)) {
                    appearances.computeIfAbsent(key, ignored -> new EntityAppearances()).count(entity);
                }
            }
        }

        return appearances.entrySet().stream()
                .map(entry -> entry.getValue().toSummary(entry.getKey()))
                .sorted(Comparator.comparingInt(TrackedEntitySummary::id)
                        .thenComparing(TrackedEntitySummary::type))
                .toList();
    }

    private record EntityKey(int id, String type) {}

    private static class EntityAppearances {
        private int frameCount;
        private int teamOneVotes;
        private int teamTwoVotes;

        void count(Entity entity) {
            frameCount++;
            if (entity instanceof Player player) {
                int teamId = player.getTeamId();
                if (teamId == 1) {
                    teamOneVotes++;
                } else if (teamId == 2) {
                    teamTwoVotes++;
                }
            }
        }

        TrackedEntitySummary toSummary(EntityKey key) {
            Integer teamId = null;
            if (teamOneVotes != teamTwoVotes) {
                teamId = teamOneVotes > teamTwoVotes ? 1 : 2;
            }
            return new TrackedEntitySummary(key.id(), key.type(), teamId, frameCount);
        }
    }

    // =====================================================================
    // 1. KINEMATIC CALCULATIONS (Distance & Speed)
    // =====================================================================

    // Calculates total distance, max speed and sprint count for a specific entity across all frames.
    public PlayerStats calculatePlayerStats(List<FrameData> frames, int entityId) {
        return calculatePlayerStats(
                frames,
                entityId,
                MatchConstants.SPRINT_SPEED_THRESHOLD_MPS,
                MatchConstants.SPRINT_MIN_DURATION_SECONDS,
                MatchConstants.SPRINT_MAX_GAP_SECONDS);
    }

    public PlayerStats calculatePlayerStats(
            List<FrameData> frames,
            int entityId,
            double sprintSpeedThresholdMps,
            double sprintMinDurationSeconds,
            double sprintMaxGapSeconds) {
        return calculatePlayerStats(
                frames,
                entityId,
                sprintSpeedThresholdMps,
                sprintMinDurationSeconds,
                sprintMaxGapSeconds,
                MatchConstants.ACCELERATION_THRESHOLD_MPS2,
                MatchConstants.DECELERATION_THRESHOLD_MPS2,
                MatchConstants.ACCELERATION_MIN_DURATION_SECONDS,
                MatchConstants.ACCELERATION_MAX_GAP_SECONDS,
                MatchConstants.HIGH_INTENSITY_SPEED_THRESHOLD_MPS);
    }

    public PlayerStats calculatePlayerStats(
            List<FrameData> frames,
            int entityId,
            double sprintSpeedThresholdMps,
            double sprintMinDurationSeconds,
            double sprintMaxGapSeconds,
            double accelerationThresholdMps2,
            double decelerationThresholdMps2,
            double accelerationMinDurationSeconds,
            double accelerationMaxGapSeconds,
            double highIntensitySpeedThresholdMps) {
        PlayerStats base = distanceSpeedStrategy.calculate(frames, MetricParams.forPlayer(entityId));

        boolean shareSeries = sprintStrategy.getClass() == SprintStrategy.class
                && accelerationStrategy.getClass() == AccelerationStrategy.class
                && highIntensityDistanceStrategy.getClass() == HighIntensityDistanceStrategy.class
                && ((SprintStrategy) sprintStrategy).isTimeWeighted()
                        == ((AccelerationStrategy) accelerationStrategy).isTimeWeighted()
                && ((SprintStrategy) sprintStrategy).isTimeWeighted()
                        == ((HighIntensityDistanceStrategy) highIntensityDistanceStrategy).isTimeWeighted();

        int sprints;
        AccelerationMetrics accel;
        double highIntensityDistance;

        if (shareSeries) {
            List<PlayerSpeedSeries.Sample> speedSeries = PlayerSpeedSeries.compute(
                    frames, entityId, ((SprintStrategy) sprintStrategy).isTimeWeighted());
            sprints = SprintStrategy.countSprints(
                    speedSeries, sprintSpeedThresholdMps, sprintMinDurationSeconds, sprintMaxGapSeconds);
            accel = AccelerationStrategy.calculateFromSpeedSeries(
                    speedSeries,
                    accelerationThresholdMps2,
                    decelerationThresholdMps2,
                    accelerationMinDurationSeconds,
                    accelerationMaxGapSeconds);
            highIntensityDistance = HighIntensityDistanceStrategy.calculateFromSpeedSeries(
                    speedSeries, highIntensitySpeedThresholdMps);
        } else {
            sprints = calculateSprintCount(
                    frames, entityId, sprintSpeedThresholdMps, sprintMinDurationSeconds, sprintMaxGapSeconds);
            accel = calculateAccelerationMetrics(
                    frames,
                    entityId,
                    accelerationThresholdMps2,
                    decelerationThresholdMps2,
                    accelerationMinDurationSeconds,
                    accelerationMaxGapSeconds);
            highIntensityDistance = calculateHighIntensityDistance(frames, entityId, highIntensitySpeedThresholdMps);
        }

        return new PlayerStats(
                base.getTotalDistance(),
                base.getMaxSpeed(),
                sprints,
                accel.maxAcceleration(),
                accel.maxDeceleration(),
                accel.accelerationCount(),
                accel.decelerationCount(),
                highIntensityDistance,
                accel.discardedSamples());
    }

    public AccelerationMetrics calculateAccelerationMetrics(List<FrameData> frames, int entityId) {
        return accelerationStrategy.calculate(frames, MetricParams.forAcceleration(entityId));
    }

    public AccelerationMetrics calculateAccelerationMetrics(
            List<FrameData> frames,
            int entityId,
            double accelerationThresholdMps2,
            double decelerationThresholdMps2,
            double minDurationSeconds,
            double maxGapSeconds) {
        return accelerationStrategy.calculate(
                frames,
                MetricParams.forAcceleration(
                        entityId,
                        accelerationThresholdMps2,
                        decelerationThresholdMps2,
                        minDurationSeconds,
                        maxGapSeconds));
    }

    public double calculateHighIntensityDistance(List<FrameData> frames, int entityId) {
        return highIntensityDistanceStrategy.calculate(frames, MetricParams.forHighIntensityDistance(entityId));
    }

    public double calculateHighIntensityDistance(
            List<FrameData> frames, int entityId, double highIntensitySpeedThresholdMps) {
        return highIntensityDistanceStrategy.calculate(
                frames, MetricParams.forHighIntensityDistance(entityId, highIntensitySpeedThresholdMps));
    }

    public int calculateSprintCount(List<FrameData> frames, int entityId) {
        return sprintStrategy.calculate(frames, MetricParams.forSprints(entityId));
    }

    public int calculateSprintCount(
            List<FrameData> frames,
            int entityId,
            double speedThresholdMps,
            double minDurationSeconds,
            double maxGapSeconds) {
        return sprintStrategy.calculate(
                frames, MetricParams.forSprints(entityId, speedThresholdMps, minDurationSeconds, maxGapSeconds));
    }

    // =====================================================================
    // 2. BALL POSSESSION (Player and Team level)
    // =====================================================================

    public Map<Integer, Double> calculatePossessionTimePerPlayer(
            List<FrameData> frames, double radiusMeters, double confirmationSeconds) {
        return playerPossessionStrategy.calculate(frames, MetricParams.forPossession(radiusMeters, confirmationSeconds));
    }

    public Map<Integer, Double> calculatePossessionTimePerPlayer(List<FrameData> frames, double radiusMeters) {
        return calculatePossessionTimePerPlayer(frames, radiusMeters, MatchConstants.POSSESSION_CONFIRMATION_SECONDS);
    }

    // OOP CONCEPT: Method Overloading
    // We have multiple methods with the exact same name, but different parameters.
    // This provides a convenient default. If the user doesn't specify `radiusMeters` or `confirmationSeconds`,
    // we call the main method using the default constants.
    public Map<Integer, Double> calculatePossessionTimePerPlayer(List<FrameData> frames) {
        return calculatePossessionTimePerPlayer(
                frames, MatchConstants.BALL_CONTROL_RADIUS, MatchConstants.POSSESSION_CONFIRMATION_SECONDS);
    }

    /**
     * Calculates possession per player and reports this calculation's changes to {@code observer}, which is
     * not registered and receives nothing from other calculations unless it is also subscribed.
     *
     * <p>Observers added with {@link #addPossessionObserver} are not isolated: they also receive these events.
     * See {@link PossessionStrategy#calculate(List, MetricParams, PossessionObserver)} for the delivery rules.
     *
     * @throws NullPointerException if {@code observer} is null
     * @throws UnsupportedOperationException unless the per-player strategy is a {@code PossessionStrategy}
     *     itself. Other strategies, including subclasses, are rejected because this call could skip their
     *     own {@code calculate(frames, params)}
     */
    public Map<Integer, Double> calculatePossessionTimePerPlayer(List<FrameData> frames, double radiusMeters,
                                                                 double confirmationSeconds,
                                                                 PossessionObserver observer) {
        Objects.requireNonNull(observer, "observer");
        // Exact class on purpose: `instanceof` would also accept a subclass and bypass its override.
        if (playerPossessionStrategy.getClass() == PossessionStrategy.class) {
            return ((PossessionStrategy) playerPossessionStrategy)
                    .calculate(frames, MetricParams.forPossession(radiusMeters, confirmationSeconds), observer);
        }
        throw new UnsupportedOperationException(
                "The configured player possession strategy does not support per-calculation observers");
    }

    public Map<Integer, Double> calculatePossessionTimePerPlayer(List<FrameData> frames, double radiusMeters,
                                                                 PossessionObserver observer) {
        return calculatePossessionTimePerPlayer(
                frames, radiusMeters, MatchConstants.POSSESSION_CONFIRMATION_SECONDS, observer);
    }

    /**
     * Subscribes to player changes across all calculations on the configured per-player strategy.
     * The subscription lasts until it is removed. A subscriber shared by concurrent calculations must handle
     * concurrent callbacks, and its events do not say which calculation produced them.
     *
     * @throws UnsupportedOperationException if a custom strategy does not support possession events
     */
    public void addPossessionObserver(PossessionObserver observer) {
        if (playerPossessionStrategy instanceof PossessionStrategy strategy) {
            strategy.addObserver(observer);
        } else {
            throw new UnsupportedOperationException("The configured player possession strategy does not support events");
        }
    }

    public void removePossessionObserver(PossessionObserver observer) {
        if (playerPossessionStrategy instanceof PossessionStrategy strategy) {
            strategy.removeObserver(observer);
        }
    }

    // Team possession uses the SAME algorithm as player possession (`PossessionStrategy`).
    // The only difference is the strategy object we ask: the one built with `perTeam()`.
    public Map<Integer, Double> calculatePossessionTimePerTeam(
            List<FrameData> frames, double radiusMeters, double confirmationSeconds) {
        return teamPossessionStrategy.calculate(frames, MetricParams.forPossession(radiusMeters, confirmationSeconds));
    }

    public Map<Integer, Double> calculatePossessionTimePerTeam(List<FrameData> frames, double radiusMeters) {
        return calculatePossessionTimePerTeam(frames, radiusMeters, MatchConstants.POSSESSION_CONFIRMATION_SECONDS);
    }

    public Map<Integer, Double> calculatePossessionTimePerTeam(List<FrameData> frames) {
        return calculatePossessionTimePerTeam(
                frames, MatchConstants.BALL_CONTROL_RADIUS, MatchConstants.POSSESSION_CONFIRMATION_SECONDS);
    }

    /**
     * Returns the seconds between consecutive frames that both have status IN_PLAY.
     */
    public double calculateBallInPlaySeconds(List<FrameData> frames) {
        double total = 0.0;
        FrameData previous = null;
        for (FrameData frame : frames) {
            if (frame.getGameStatus() != GameStatus.IN_PLAY) {
                previous = null;
                continue;
            }
            if (previous != null && (long) frame.getFrameId() - previous.getFrameId() == 1) {
                double elapsed = frame.getTimestamp() - previous.getTimestamp();
                if (elapsed > 0.0 && Double.isFinite(elapsed)) {
                    total += elapsed;
                }
            }
            previous = frame;
        }
        return total;
    }

    // =====================================================================
    // 3. HEATMAP GENERATION
    // =====================================================================

    public HeatmapGrid generatePlayerHeatmap(List<FrameData> frames, int entityId, int rows, int cols, double fieldWidth, double fieldHeight) {
        return heatmapStrategy.calculate(frames, MetricParams.forHeatmap(entityId, rows, cols, fieldWidth, fieldHeight));
    }

    public HeatmapGrid generatePlayerHeatmap(List<FrameData> frames, int entityId) {
        return generatePlayerHeatmap(frames, entityId, MatchConstants.DEFAULT_GRID_ROWS, MatchConstants.DEFAULT_GRID_COLS, MatchConstants.FIELD_LENGTH, MatchConstants.FIELD_WIDTH);
    }
}
