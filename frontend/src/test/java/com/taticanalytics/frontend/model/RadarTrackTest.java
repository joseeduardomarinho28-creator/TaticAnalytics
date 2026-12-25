package com.taticanalytics.frontend.model;

import static org.junit.jupiter.api.Assertions.*;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.taticanalytics.frontend.client.UploadValidationException;
import com.taticanalytics.frontend.text.UiText;
import java.io.IOException;
import java.io.RandomAccessFile;
import java.nio.file.Files;
import java.nio.file.Path;
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.api.Test;

class RadarTrackTest {
    @Test void checksSizeBeforeParsingAndAllowsTheExactLimit(@TempDir Path folder) throws Exception {
        Path file = folder.resolve("oversize.json");
        long limit = 640L * 1024 * 1024;
        // Sparse file with invalid JSON. Parsing it first would give a syntax error.
        try (var sparse = new RandomAccessFile(file.toFile(), "rw")) {
            sparse.setLength(limit + 1);
            var error = assertThrows(UploadValidationException.class, () -> RadarTrack.load(file));
            assertEquals(UploadValidationException.Kind.FILE_TOO_LARGE, error.getKind());
            assertEquals(UiText.text("upload.file.tooLarge"), error.getMessage());
            sparse.setLength(limit);
            assertThrows(com.fasterxml.jackson.core.JsonProcessingException.class,
                    () -> RadarTrack.load(file));
        }
    }

    @Test void loadsSmallTrackingFromDisk(@TempDir Path folder) throws Exception {
        Path file = folder.resolve("tracking.json");
        Files.writeString(file, """
                {"match_info":{"frame_rate":25},"frames":[{"frame_id":1,"entities":[]}]}
                """);
        assertEquals(1, RadarTrack.load(file).frames().size());
    }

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
