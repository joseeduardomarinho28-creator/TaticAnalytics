package com.taticanalytics.service;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.taticanalytics.model.FrameData;
import com.taticanalytics.model.Player;
import org.junit.jupiter.api.Test;

import java.util.AbstractList;
import java.util.List;
import java.util.concurrent.atomic.AtomicInteger;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

class FrameWindowTest {

    @Test
    void readsOnlyTheRequestedRangeAndBoundsEntitiesAndBytes() throws Exception {
        AtomicInteger reads = new AtomicInteger();
        // A million frames, each with far more entities than a match has and the longest field values.
        List<FrameData> huge = new AbstractList<>() {
            @Override
            public FrameData get(int index) {
                reads.incrementAndGet();
                FrameData frame = new FrameData(index + 1, -Double.MAX_VALUE);
                for (int entity = 0; entity < 1000; entity++) {
                    frame.addEntity(new Player(Integer.MIN_VALUE, -Double.MAX_VALUE, -Double.MAX_VALUE,
                            Integer.MIN_VALUE));
                }
                return frame;
            }

            @Override
            public int size() {
                return 1_000_000;
            }
        };

        FrameWindow window = FrameWindow.of(huge, 900_001, 900_300);

        assertEquals(300, reads.get());
        assertEquals(300, window.frames().size());
        assertEquals(900_001, window.frames().get(0).frameId());
        assertTrue(window.frames().stream()
                .allMatch(frame -> frame.entities().size() == FrameWindow.MAX_ENTITIES_PER_FRAME));
        int bytes = new ObjectMapper().writeValueAsBytes(window).length;
        assertTrue(bytes < 3 * 1024 * 1024, "response of " + bytes + " bytes");
    }

    @Test
    void leavesOutFramesThatBreakTheNumberingAndRangesPastTheEnd() {
        List<FrameData> gap = List.of(new FrameData(1, 0.04), new FrameData(3, 0.12));

        assertEquals(List.of(1), FrameWindow.of(gap, 1, 3).frames().stream().map(FrameWindow.Frame::frameId).toList());
        assertTrue(FrameWindow.of(gap, 301, 600).frames().isEmpty());
        assertTrue(FrameWindow.of(gap, Integer.MAX_VALUE - 5, Integer.MAX_VALUE).frames().isEmpty());
    }
}
