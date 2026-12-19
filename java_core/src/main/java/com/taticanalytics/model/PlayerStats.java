package com.taticanalytics.model;

// PURPOSE:
// This class acts as a data container (often called a Data Transfer Object or Value Object).
// It encapsulates the final calculated results of a player's performance. 
// Instead of a method returning an array of raw numbers, it returns this structured object.
public class PlayerStats {
    
    // SYNTAX & OOP CONCEPT: Immutability (`final` keyword)
    // The `final` keyword means that once this variable is assigned a value, 
    // it can NEVER be changed again. 
    // By making the fields `private` AND `final`, we make this entire object "Immutable" (read-only).
    //
    // WHY IMMUTABLE?
    // Because this object represents a historical calculation result. Once the `AnalyticsService` 
    // calculates that a player ran 10km, no other part of the system (like the REST API or UI) 
    // should be allowed to accidentally (or maliciously) change that statistic to 12km.
    private final double totalDistance;
    private final Double maxSpeed;
    private final int sprintCount;
    private final Double maxSpeedKmh;
    private final Double maxAcceleration;
    private final Double maxDeceleration;
    private final int accelerationCount;
    private final int decelerationCount;
    private final double highIntensityDistance;
    private final int discardedAccelerationSamples;

    // OOP CONCEPT: Constructor and Final Field Initialization
    // When fields are marked as `final` without an initial value (like `= 0.0`), 
    // Java strictly requires that they are assigned a value EXACTLY ONCE inside the constructor.
    // If you forget to assign one of them here, the code will not compile.
    public PlayerStats(double totalDistance, Double maxSpeed) {
        this(totalDistance, maxSpeed, 0);
    }

    public PlayerStats(double totalDistance, Double maxSpeed, int sprintCount) {
        this(totalDistance, maxSpeed, sprintCount, null, null, 0, 0, 0.0, 0);
    }

    public PlayerStats(
            double totalDistance,
            Double maxSpeed,
            int sprintCount,
            Double maxAcceleration,
            Double maxDeceleration,
            int accelerationCount,
            int decelerationCount,
            double highIntensityDistance,
            int discardedAccelerationSamples) {
        this.totalDistance = totalDistance;
        this.maxSpeed = maxSpeed;
        this.sprintCount = sprintCount;
        this.maxSpeedKmh = maxSpeed == null ? null : maxSpeed * 3.6;
        this.maxAcceleration = maxAcceleration;
        this.maxDeceleration = maxDeceleration;
        this.accelerationCount = accelerationCount;
        this.decelerationCount = decelerationCount;
        this.highIntensityDistance = highIntensityDistance;
        this.discardedAccelerationSamples = discardedAccelerationSamples;
    }

    // OOP CONCEPT: Getters (Read-Only Access)
    // Because there are no Setter methods in this class, the outside world can 
    // only read the data, reinforcing the object's immutability.
    /** Approximate distance in meters: positions are smoothed to reduce tracking noise (TA-133). */
    public double getTotalDistance() {
        return this.totalDistance;
    }

    /** Maximum speed in m/s, or null when there is no complete window. */
    public Double getMaxSpeed() {
        return this.maxSpeed;
    }

    /** Number of qualifying sprints (TA-159). */
    public int getSprintCount() {
        return this.sprintCount;
    }

    // OOP CONCEPT: Calculated Properties (Derived Data)
    // This is a fantastic design pattern. Instead of storing a third field in memory 
    // for `maxSpeedKmh` (which would take up more RAM and risk getting out of sync with `maxSpeed`),
    // we simply calculate it on the fly whenever someone asks for it.
    // 
    // MATH NOTE: 
    // Tracking data usually provides speed in meters per second (m/s). 
    // Multiplying m/s by 3.6 converts it to kilometers per hour (km/h).
    /** Maximum speed in km/h, or null when there is no complete window. */
    public Double getMaxSpeedKmh() {
        return this.maxSpeedKmh;
    }

    /** Maximum plausible positive acceleration in m/s², or null when unavailable (TA-190). */
    public Double getMaxAcceleration() {
        return this.maxAcceleration;
    }

    /** Maximum plausible deceleration magnitude in m/s² (positive), or null when unavailable (TA-190). */
    public Double getMaxDeceleration() {
        return this.maxDeceleration;
    }

    /** Number of qualifying high-intensity acceleration efforts (TA-190). */
    public int getAccelerationCount() {
        return this.accelerationCount;
    }

    /** Number of qualifying high-intensity deceleration efforts (TA-190). */
    public int getDecelerationCount() {
        return this.decelerationCount;
    }

    /** Distance in meters covered at or above the high-intensity speed threshold on measured IN_PLAY frames (TA-190). */
    public double getHighIntensityDistance() {
        return this.highIntensityDistance;
    }

    /** Number of acceleration samples discarded by the plausibility guard (TA-190). */
    public int getDiscardedAccelerationSamples() {
        return this.discardedAccelerationSamples;
    }
}