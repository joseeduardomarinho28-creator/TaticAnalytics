package com.taticanalytics.util;

// PURPOSE:
// This is a "Utility / Constants Class". Its sole job is to hold fixed global 
// configuration values (dimensions, thresholds) so we avoid scattering "magic numbers" 
// (like raw numbers `105.0` or `2.0`) throughout our business logic.
//
// DESIGN PATTERN: Utility / Constant Holder
// We mark the class as `final` because we never want anyone to inherit/extend it.
public final class MatchConstants {

    // DESIGN PATTERN: Preventing Instantiation
    // Because all constants here are `static`, you never need to create an object 
    // like `new MatchConstants()`. To enforce this architectural rule, we define a 
    // `private` constructor. If another class tries `new MatchConstants()`, 
    // Java will throw a compile-time error.
    private MatchConstants() {}

    // JAVA CONCEPT: Constants (`public static final`)
    // - `public`: Accessible from any other package/class in the project.
    // - `static`: Belongs to the Class itself, NOT to an object instance. 
    //   Accessed via `MatchConstants.FIELD_LENGTH`.
    // - `final`: Value cannot be changed once assigned (immutable constant).
    // CONVENTION: Constants in Java are traditionally written in ALL_CAPS with underscores (SCREAMING_SNAKE_CASE).
    
    // Pitch dimensions in meters (standard FIFA pitch approximation: 105x68 meters)
    public static final double FIELD_LENGTH = 105.0;
    public static final double FIELD_WIDTH = 68.0;
    
    // Maximum distance in meters a player can be from the ball to be credited with control/possession
    public static final double BALL_CONTROL_RADIUS = 2.0;

    // TA-127: Minimum continuous time in seconds a player (or team, in team possession mode) must keep
    // the ball within BALL_CONTROL_RADIUS across consecutive IN_PLAY frames before possession is
    // confirmed. Zero reproduces immediate single-frame switching. Provisional default, to be tuned
    // with the real match clip.
    public static final double POSSESSION_CONFIRMATION_SECONDS = 0.3;

    // TA-127: Maximum span from the last detected ball through a run of missing detections
    // to the next detection. Missing intervals never accrue possession time. Zero disables
    // the tolerance, which only applies when possession confirmation is enabled.
    public static final double POSSESSION_MISSING_BALL_TOLERANCE_SECONDS = 0.2;

    // TA-159: Default sprint detection parameters.
    // A sprint is a run with smoothed speed >= SPRINT_SPEED_THRESHOLD_MPS sustained for at least
    // SPRINT_MIN_DURATION_SECONDS of measured IN_PLAY frames. Gaps (missing frames or brief dips
    // below the threshold) up to SPRINT_MAX_GAP_SECONDS are bridged without adding unmeasured time
    // to the sprint duration; longer gaps or stoppages separate distinct efforts.
    public static final double SPRINT_SPEED_THRESHOLD_MPS = 7.0;
    public static final double SPRINT_MIN_DURATION_SECONDS = 1.0;
    public static final double SPRINT_MAX_GAP_SECONDS = 0.5;
    public static final double SPRINT_MIN_SPEED_THRESHOLD_MPS = 0.1;
    public static final double SPRINT_MIN_DURATION_LIMIT_SECONDS = 0.05;

    // TA-190: Default acceleration, deceleration and high-intensity running parameters.
    // 3.0 m/s^2 for intense accelerations/decelerations follows Harper et al. (2019) and Osgnach et al. (2010).
    // 5.5 m/s (19.8 km/h) for high-speed running follows Bradley et al. (2009) and Rampinini et al. (2007).
    // Derivative half-window (0.1 s -> 0.2 s centered span), minimum effort duration (0.5 s), max gap (0.3 s)
    // and plausibility limit (12.0 m/s^2) are engineering defaults documented in java_core/README.md.
    public static final double ACCELERATION_THRESHOLD_MPS2 = 3.0;
    public static final double DECELERATION_THRESHOLD_MPS2 = 3.0;
    public static final double ACCELERATION_MIN_DURATION_SECONDS = 0.5;
    public static final double ACCELERATION_MAX_GAP_SECONDS = 0.3;
    public static final double ACCELERATION_DERIVATIVE_HALF_WINDOW_SECONDS = 0.1;
    public static final double MAX_PLAUSIBLE_ACCELERATION_MPS2 = 12.0;
    public static final double HIGH_INTENSITY_SPEED_THRESHOLD_MPS = 5.5;

    // TA-190: Validation bounds for REST API parameters.
    public static final double ACCELERATION_MIN_THRESHOLD_MPS2 = 0.1;
    public static final double ACCELERATION_MAX_THRESHOLD_MPS2 = 12.0;
    public static final double ACCELERATION_MIN_DURATION_LIMIT_SECONDS = 0.05;
    public static final double ACCELERATION_MAX_DURATION_LIMIT_SECONDS = 60.0;
    public static final double ACCELERATION_MAX_GAP_LIMIT_SECONDS = 10.0;
    public static final double HIGH_INTENSITY_MIN_SPEED_THRESHOLD_MPS = 0.1;
    public static final double HIGH_INTENSITY_MAX_SPEED_THRESHOLD_MPS = 20.0;

    // Default resolution/granularity for spatial heatmaps (10 rows, 15 columns of grid cells)
    public static final int DEFAULT_GRID_ROWS = 10;
    public static final int DEFAULT_GRID_COLS = 15;

    // TA-76: Measurement tolerance, in meters, for coordinates that fall slightly outside the pitch.
    // The CV pipeline estimates positions from video, so a player standing on the touchline can be
    // reported as x = 105.4 purely because of measurement noise. The coordinate validator uses this
    // margin to tell noise apart from a truly broken value:
    //   - up to this far outside the pitch  -> the value is CLAMPED to the nearest edge and kept;
    //   - farther than this                 -> the entity is DISCARDED with a WARN, because the
    //                                          value can no longer be trusted (e.g. broken calibration).
    // With the 105x68 pitch above, the accepted range is therefore x in [-2, 107] and y in [-2, 70].
    //
    // LEARNING NOTE: this has the same VALUE as BALL_CONTROL_RADIUS but a different MEANING
    // (a measurement tolerance, not a distance to the ball). They are kept as two separate constants
    // on purpose, so tuning one of them never silently changes the other. Never reuse a constant
    // just because its number happens to match: name it after what it MEANS.
    public static final double COORDINATE_MARGIN = 2.0;

    // TA-76: Share of the entity readings in ONE tracking file that may need correction
    // (clamped or discarded) before the loader logs an ALERT. 0.05 means 5%.
    // A few corrections are normal measurement noise. When more than 5% of the readings are
    // affected, the problem is probably systematic (e.g. a wrong camera calibration in the CV
    // pipeline), so someone should look at the data source instead of trusting the "fixed" values.
    public static final double COORDINATE_ALERT_RATIO = 0.05;
}
