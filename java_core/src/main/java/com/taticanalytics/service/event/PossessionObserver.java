package com.taticanalytics.service.event;

// PURPOSE (TA-78):
// The "subscriber" side of the Observer pattern. Anything that wants to be told when the ball changes hands
// (a logger, a timeline, a future live screen) implements this interface.
//
// OOP CONCEPT: the observed code does not know who is listening
// The code that detects the change only knows THIS interface. It never knows if the observer prints a log,
// builds a list, or updates a screen. This is what keeps the two sides independent: new observers can be
// added without touching the code that detects the possession change.
@FunctionalInterface
public interface PossessionObserver {

    // Called synchronously during calculation for each change of possessor.
    void onPossessionChange(PossessionChangeEvent event);
}
