package com.taticanalytics.frontend.model;

import static org.junit.jupiter.api.Assertions.*;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.io.IOException;
import org.junit.jupiter.api.Test;

class RadarTrackTest {
    @Test void explicitGapHidesEntitiesWhileLegacyFramesKeepTheirPositions() throws Exception {
        var root = new ObjectMapper().readTree("""
                {"match_info":{"frame_rate":25},"frames":[
                  {"frame_id":1,"entities":[{"id":1,"type":"player","x":1,"y":2}]},
                  {"frame_id":2,"calibration":null,"entities":[{"x":5,"y":7}]},
                  {"frame_id":3,"calibration":{"source":"keyframe"},"entities":[]}]}
                """);
        var frames = RadarTrack.parse(root).frames();
        assertEquals("unknown",frames.get(0).source());
        assertEquals(2,frames.get(0).markers().get(0).y());
        assertNull(frames.get(1).source());
        assertTrue(frames.get(1).markers().isEmpty());
        assertEquals("keyframe",frames.get(2).source());
        assertThrows(IOException.class, () -> RadarTrack.parse(root.path("frames")));
    }
}
