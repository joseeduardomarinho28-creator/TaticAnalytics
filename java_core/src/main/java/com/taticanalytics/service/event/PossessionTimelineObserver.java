package com.taticanalytics.service.event;

import java.util.ArrayList;
import java.util.List;
import java.util.Objects;

// PURPOSE (TA-78):
// A CONCRETE observer: it subscribes to the possession strategy and simply keeps every event it receives,
// in order. At the end of the processing, `getEvents()` returns the whole "timeline" of the match:
// who had the ball, when it changed hands, when it became loose. A frontend can show this as a list.
// Use one timeline per calculation, passed to that calculation, to keep matches separate. The methods are
// `synchronized`, so sharing one timeline is safe for the list but still mixes the events.
//
// OOP CONCEPT: `implements` an interface
// `implements PossessionObserver` is a promise: "I can receive possession events". The compiler forces us to
// write `onPossessionChange`, exactly as declared in the interface. The code that detects the changes
// (`PossessionStrategy`) never needs to know this class exists, it only knows `PossessionObserver`.
public class PossessionTimelineObserver implements PossessionObserver {

    // The timeline. `private`: nobody outside can add or remove events by hand.
    private final List<PossessionChangeEvent> events = new ArrayList<>();

    // Called by the strategy every time the ball changes hands: we only store the event.
    @Override
    public synchronized void onPossessionChange(PossessionChangeEvent event) {
        events.add(Objects.requireNonNull(event, "event"));
    }

    // JAVA CONCEPT: defensive copy (the same idea used in `FrameData.getEntities` in TA-73)
    // We return a COPY that cannot be modified, so no outside code can change our timeline by accident.
    // `List.copyOf` creates that immutable copy.
    public synchronized List<PossessionChangeEvent> getEvents() {
        return List.copyOf(events);
    }
}
