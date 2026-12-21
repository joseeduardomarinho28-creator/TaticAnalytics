package com.taticanalytics.model;

/**
 * Informational frame-range classification from Tracking JSON v2 {@code segments[]}.
 */
public record TrackingSegment(int startFrame, int endFrame, boolean usable, SegmentReason reason) {
}
