package com.taticanalytics.service.event;

import org.junit.jupiter.api.Test;

import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;

class PossessionTimelineObserverTest {

    @Test
    void rejectsNullWithoutCorruptingTheTimeline() {
        PossessionTimelineObserver timeline = new PossessionTimelineObserver();
        PossessionChangeEvent event = new PossessionChangeEvent(1, 0.5, null, 128, 1);
        timeline.onPossessionChange(event);

        assertThrows(NullPointerException.class, () -> timeline.onPossessionChange(null));
        assertEquals(List.of(event), timeline.getEvents());
    }
}
