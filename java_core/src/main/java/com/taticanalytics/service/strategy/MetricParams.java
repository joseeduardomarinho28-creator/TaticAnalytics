package com.taticanalytics.service.strategy;

import com.taticanalytics.util.MatchConstants;

// PURPOSE (TA-77, TA-127):
// Bundles ALL the inputs that any metric calculation may need, so every strategy can have the SAME method
// signature: `calculate(frames, params)`. Each strategy reads only the fields it cares about:
//   - distance/speed -> `entityId`;
//   - possession     -> `radiusMeters`, `confirmationSeconds`;
//   - heatmap        -> `entityId`, `rows`, `cols`, `fieldWidth`, `fieldHeight`.
//
// DESIGN PATTERN: Parameter Object
// Without it, each strategy would need a different list of parameters, and a single interface method
// could not describe all of them. Putting the parameters in one object keeps the interface small and
// lets us add a new parameter later without changing the signature of every strategy.
//
// JAVA CONCEPT: Records (Java 16+)
// A `record` is a compact immutable class: the compiler generates the constructor, the accessors
// (`params.entityId()`, `params.rows()`...), `equals`, `hashCode` and `toString`.
//
// JAVA CONCEPT: static factory methods
// A record has one big constructor with 7 values, and it would be easy to mix up their order.
// The `forPlayer`, `forPossession` and `forHeatmap` methods build the object for a specific use and fill the
// fields that the use does not need with harmless defaults. The name of the method tells WHAT is being built,
// which is much clearer than `new MetricParams(7, 2.0, 0.3, 10, 15, 105.0, 68.0)`.
public record MetricParams(
    int entityId,
    double radiusMeters,
    double confirmationSeconds,
    int rows,
    int cols,
    double fieldWidth,
    double fieldHeight,
    double sprintSpeedThresholdMps,
    double sprintMinDurationSeconds,
    double sprintMaxGapSeconds,
    double accelerationThresholdMps2,
    double decelerationThresholdMps2,
    double accelerationMinDurationSeconds,
    double accelerationMaxGapSeconds,
    double highIntensitySpeedThresholdMps
) {

    // The entity id is irrelevant for possession: the value -1 is never a real id (ids are 0 or more).
    private static final int NO_ENTITY = -1;

    // Compatibility constructor for callers that omit acceleration and high-intensity parameters.
    public MetricParams(int entityId, double radiusMeters, double confirmationSeconds,
                        int rows, int cols, double fieldWidth, double fieldHeight,
                        double sprintSpeedThresholdMps, double sprintMinDurationSeconds, double sprintMaxGapSeconds) {
        this(entityId, radiusMeters, confirmationSeconds, rows, cols, fieldWidth, fieldHeight,
            sprintSpeedThresholdMps, sprintMinDurationSeconds, sprintMaxGapSeconds,
            MatchConstants.ACCELERATION_THRESHOLD_MPS2,
            MatchConstants.DECELERATION_THRESHOLD_MPS2,
            MatchConstants.ACCELERATION_MIN_DURATION_SECONDS,
            MatchConstants.ACCELERATION_MAX_GAP_SECONDS,
            MatchConstants.HIGH_INTENSITY_SPEED_THRESHOLD_MPS);
    }

    // Compatibility constructor for callers that omit sprint, acceleration and high-intensity parameters.
    public MetricParams(int entityId, double radiusMeters, double confirmationSeconds,
                        int rows, int cols, double fieldWidth, double fieldHeight) {
        this(entityId, radiusMeters, confirmationSeconds, rows, cols, fieldWidth, fieldHeight,
            MatchConstants.SPRINT_SPEED_THRESHOLD_MPS,
            MatchConstants.SPRINT_MIN_DURATION_SECONDS,
            MatchConstants.SPRINT_MAX_GAP_SECONDS);
    }

    // Compatibility constructor for callers that omit confirmationSeconds and sprint parameters.
    public MetricParams(int entityId, double radiusMeters, int rows, int cols, double fieldWidth, double fieldHeight) {
        this(entityId, radiusMeters, MatchConstants.POSSESSION_CONFIRMATION_SECONDS,
            rows, cols, fieldWidth, fieldHeight);
    }

    // Parameters for a distance/speed calculation: only the player matters.
    public static MetricParams forPlayer(int entityId) {
        return new MetricParams(entityId, MatchConstants.BALL_CONTROL_RADIUS,
            MatchConstants.POSSESSION_CONFIRMATION_SECONDS,
            MatchConstants.DEFAULT_GRID_ROWS, MatchConstants.DEFAULT_GRID_COLS,
            MatchConstants.FIELD_LENGTH, MatchConstants.FIELD_WIDTH);
    }

    // Parameters for a sprint count calculation with default threshold, duration and gap limit.
    public static MetricParams forSprints(int entityId) {
        return forSprints(entityId,
            MatchConstants.SPRINT_SPEED_THRESHOLD_MPS,
            MatchConstants.SPRINT_MIN_DURATION_SECONDS,
            MatchConstants.SPRINT_MAX_GAP_SECONDS);
    }

    // Parameters for a sprint count calculation with custom threshold, duration and gap limit.
    public static MetricParams forSprints(int entityId, double sprintSpeedThresholdMps,
                                          double sprintMinDurationSeconds, double sprintMaxGapSeconds) {
        return new MetricParams(entityId, MatchConstants.BALL_CONTROL_RADIUS,
            MatchConstants.POSSESSION_CONFIRMATION_SECONDS,
            MatchConstants.DEFAULT_GRID_ROWS, MatchConstants.DEFAULT_GRID_COLS,
            MatchConstants.FIELD_LENGTH, MatchConstants.FIELD_WIDTH,
            sprintSpeedThresholdMps, sprintMinDurationSeconds, sprintMaxGapSeconds);
    }

    // Parameters for a possession calculation with the default confirmation duration.
    public static MetricParams forPossession(double radiusMeters) {
        return forPossession(radiusMeters, MatchConstants.POSSESSION_CONFIRMATION_SECONDS);
    }

    // Parameters for a possession calculation with custom radius and confirmation duration.
    public static MetricParams forPossession(double radiusMeters, double confirmationSeconds) {
        return new MetricParams(NO_ENTITY, radiusMeters, confirmationSeconds,
            MatchConstants.DEFAULT_GRID_ROWS, MatchConstants.DEFAULT_GRID_COLS,
            MatchConstants.FIELD_LENGTH, MatchConstants.FIELD_WIDTH);
    }

    // Parameters for a heatmap: the player and the grid/field dimensions matter.
    public static MetricParams forHeatmap(int entityId, int rows, int cols, double fieldWidth, double fieldHeight) {
        return new MetricParams(entityId, MatchConstants.BALL_CONTROL_RADIUS,
            MatchConstants.POSSESSION_CONFIRMATION_SECONDS, rows, cols, fieldWidth, fieldHeight);
    }

    // Parameters for acceleration/deceleration calculation with defaults.
    public static MetricParams forAcceleration(int entityId) {
        return forAcceleration(entityId,
            MatchConstants.ACCELERATION_THRESHOLD_MPS2,
            MatchConstants.DECELERATION_THRESHOLD_MPS2,
            MatchConstants.ACCELERATION_MIN_DURATION_SECONDS,
            MatchConstants.ACCELERATION_MAX_GAP_SECONDS);
    }

    // Parameters for acceleration/deceleration calculation with custom thresholds, duration and gap limit.
    public static MetricParams forAcceleration(int entityId, double accelerationThresholdMps2,
                                               double decelerationThresholdMps2,
                                               double accelerationMinDurationSeconds,
                                               double accelerationMaxGapSeconds) {
        return new MetricParams(entityId, MatchConstants.BALL_CONTROL_RADIUS,
            MatchConstants.POSSESSION_CONFIRMATION_SECONDS,
            MatchConstants.DEFAULT_GRID_ROWS, MatchConstants.DEFAULT_GRID_COLS,
            MatchConstants.FIELD_LENGTH, MatchConstants.FIELD_WIDTH,
            MatchConstants.SPRINT_SPEED_THRESHOLD_MPS,
            MatchConstants.SPRINT_MIN_DURATION_SECONDS,
            MatchConstants.SPRINT_MAX_GAP_SECONDS,
            accelerationThresholdMps2, decelerationThresholdMps2,
            accelerationMinDurationSeconds, accelerationMaxGapSeconds,
            MatchConstants.HIGH_INTENSITY_SPEED_THRESHOLD_MPS);
    }

    // Parameters for high-intensity distance calculation with default threshold.
    public static MetricParams forHighIntensityDistance(int entityId) {
        return forHighIntensityDistance(entityId, MatchConstants.HIGH_INTENSITY_SPEED_THRESHOLD_MPS);
    }

    // Parameters for high-intensity distance calculation with custom threshold.
    public static MetricParams forHighIntensityDistance(int entityId, double highIntensitySpeedThresholdMps) {
        return new MetricParams(entityId, MatchConstants.BALL_CONTROL_RADIUS,
            MatchConstants.POSSESSION_CONFIRMATION_SECONDS,
            MatchConstants.DEFAULT_GRID_ROWS, MatchConstants.DEFAULT_GRID_COLS,
            MatchConstants.FIELD_LENGTH, MatchConstants.FIELD_WIDTH,
            MatchConstants.SPRINT_SPEED_THRESHOLD_MPS,
            MatchConstants.SPRINT_MIN_DURATION_SECONDS,
            MatchConstants.SPRINT_MAX_GAP_SECONDS,
            MatchConstants.ACCELERATION_THRESHOLD_MPS2,
            MatchConstants.DECELERATION_THRESHOLD_MPS2,
            MatchConstants.ACCELERATION_MIN_DURATION_SECONDS,
            MatchConstants.ACCELERATION_MAX_GAP_SECONDS,
            highIntensitySpeedThresholdMps);
    }
}