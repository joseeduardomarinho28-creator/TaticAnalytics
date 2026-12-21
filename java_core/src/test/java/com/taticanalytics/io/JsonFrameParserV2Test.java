package com.taticanalytics.io;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import ch.qos.logback.classic.Level;
import ch.qos.logback.classic.Logger;
import ch.qos.logback.classic.spi.ILoggingEvent;
import ch.qos.logback.core.read.ListAppender;
import com.taticanalytics.model.Ball;
import com.taticanalytics.model.CalibrationSource;
import com.taticanalytics.model.Entity;
import com.taticanalytics.model.FrameCalibration;
import com.taticanalytics.model.FrameData;
import com.taticanalytics.model.HeatmapGrid;
import com.taticanalytics.model.Player;
import com.taticanalytics.model.PlayerStats;
import com.taticanalytics.service.AnalyticsService;
import java.io.ByteArrayInputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Path;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.slf4j.LoggerFactory;

public class JsonFrameParserV2Test {

    private static final String MINIMAL_V2_PREFIX = """
            {
              "schema_version": 2,
              "match_info": {
                "video_name": "clip.mp4",
                "frame_rate": 30,
                "resolution": { "width": 1920, "height": 1080 }
              },
            """;

    @Test
    void parsesNormativeV2AndV1ExamplesAndPreservesSchemaVersionAndQualityFields() throws Exception {
        JsonFrameParser parser = new JsonFrameParser();

        Path v2Example = Path.of("..", "docs", "reference", "examples", "tracking-v2-example.json");
        List<FrameData> v2Frames = parser.loadFromFile(v2Example);

        assertEquals(4, v2Frames.size());
        for (FrameData frame : v2Frames) {
            assertEquals(FrameData.SCHEMA_VERSION_V2, frame.getSchemaVersion());
        }
        assertEquals(new FrameCalibration(CalibrationSource.KEYFRAME, null), v2Frames.get(0).getCalibration());
        assertEquals(new FrameCalibration(CalibrationSource.PROPAGATED_BLENDED, 0.34), v2Frames.get(1).getCalibration());
        assertNull(v2Frames.get(2).getCalibration());
        assertTrue(v2Frames.get(2).getEntities().isEmpty());
        assertEquals(new FrameCalibration(CalibrationSource.PROPAGATED_SINGLE, null), v2Frames.get(3).getCalibration());

        Entity f1Ball = v2Frames.get(0).getEntities().get(0);
        assertEquals(0.812, f1Ball.getConfidence());
        assertEquals(Boolean.FALSE, f1Ball.getClamped());

        Entity f1Player2 = v2Frames.get(0).getEntities().get(2);
        assertEquals(0.876, f1Player2.getConfidence());
        assertEquals(Boolean.TRUE, f1Player2.getClamped());

        Entity f4Ball = v2Frames.get(3).getEntities().get(0);
        assertNull(f4Ball.getConfidence());
        assertNull(f4Ball.getClamped());

        // Freeze protects v2 fields as well
        FrameData firstV2 = v2Frames.get(0);
        firstV2.freeze();
        assertThrows(UnsupportedOperationException.class, () -> firstV2.setSchemaVersion(1));
        assertThrows(UnsupportedOperationException.class, () -> firstV2.setCalibration(null));
        assertThrows(UnsupportedOperationException.class, () -> f1Ball.setConfidence(0.5));
        assertThrows(UnsupportedOperationException.class, () -> f1Ball.setClamped(true));

        // v1 example applies v1 defaults and preserves schemaVersion == 1
        Path v1Example = Path.of("..", "docs", "reference", "examples", "tracking-v1-example.json");
        List<FrameData> v1Frames = parser.loadFromFile(v1Example);
        assertEquals(3, v1Frames.size());
        for (FrameData frame : v1Frames) {
            assertEquals(FrameData.SCHEMA_VERSION_V1, frame.getSchemaVersion());
            assertEquals(FrameCalibration.V1_DEFAULT, frame.getCalibration());
            for (Entity entity : frame.getEntities()) {
                assertNull(entity.getConfidence());
                assertNull(entity.getClamped());
            }
        }
    }

    @Test
    void metricsAreBitIdenticalBetweenEquivalentV1AndV2WithGaps() throws Exception {
        // 20 frames at 10 fps with a gap at frame 10 (empty frame) and fast sprint/acceleration movement.
        StringBuilder v1Frames = new StringBuilder();
        StringBuilder v2Frames = new StringBuilder();
        for (int i = 1; i <= 20; i++) {
            if (i > 1) {
                v1Frames.append(",\n");
                v2Frames.append(",\n");
            }
            double t = Math.round(i * 0.1 * 1000.0) / 1000.0;
            if (i == 10) {
                v1Frames.append(String.format(java.util.Locale.ROOT,
                        "{\"frame_id\": %d, \"timestamp\": %.3f, \"entities\": []}", i, t));
                v2Frames.append(String.format(java.util.Locale.ROOT,
                        "{\"frame_id\": %d, \"timestamp\": %.3f, \"calibration\": null, \"entities\": []}", i, t));
                continue;
            }
            // Accelerating then sprinting motion for player 7, ball nearby for possession
            double x = 10.0 + 0.05 * i * i;
            double y = 30.0 + 0.1 * i;
            double bx = x + 0.4;
            double by = y + 0.2;
            v1Frames.append(String.format(java.util.Locale.ROOT,
                    "{\"frame_id\": %d, \"timestamp\": %.3f, \"entities\": ["
                            + "{\"id\": 0, \"type\": \"ball\", \"team_id\": null, \"x\": %.2f, \"y\": %.2f},"
                            + "{\"id\": 7, \"type\": \"player\", \"team_id\": 1, \"x\": %.2f, \"y\": %.2f},"
                            + "{\"id\": 12, \"type\": \"player\", \"team_id\": 2, \"x\": 80.00, \"y\": 40.00}"
                            + "]}",
                    i, t, bx, by, x, y));
            v2Frames.append(String.format(java.util.Locale.ROOT,
                    "{\"frame_id\": %d, \"timestamp\": %.3f, \"calibration\": {\"source\": \"keyframe\", \"disagreement_metres\": null}, \"entities\": ["
                            + "{\"id\": 0, \"type\": \"ball\", \"team_id\": null, \"x\": %.2f, \"y\": %.2f, \"confidence\": 0.9, \"clamped\": false},"
                            + "{\"id\": 7, \"type\": \"player\", \"team_id\": 1, \"x\": %.2f, \"y\": %.2f, \"confidence\": 0.95, \"clamped\": false},"
                            + "{\"id\": 12, \"type\": \"player\", \"team_id\": 2, \"x\": 80.00, \"y\": 40.00, \"confidence\": 0.88, \"clamped\": false}"
                            + "]}",
                    i, t, bx, by, x, y));
        }

        String v1Json = """
                {
                  "match_info": { "video_name": "m.mp4", "frame_rate": 10, "resolution": { "width": 1920, "height": 1080 } },
                  "frames": [
                """ + v1Frames + "\n]}";

        String v2Json = """
                {
                  "schema_version": 2,
                  "match_info": { "video_name": "m.mp4", "frame_rate": 10, "resolution": { "width": 1920, "height": 1080 } },
                  "frames": [
                """ + v2Frames + "\n]}";

        JsonFrameParser parser = new JsonFrameParser();
        List<FrameData> framesV1 = parser.parseJsonString(v1Json);
        List<FrameData> framesV2 = parser.parseJsonString(v2Json);

        AnalyticsService analytics = new AnalyticsService();
        PlayerStats statsV1 = analytics.calculatePlayerStats(framesV1, 7);
        PlayerStats statsV2 = analytics.calculatePlayerStats(framesV2, 7);

        assertTrue(statsV1.getTotalDistance() > 0.0);
        assertTrue(statsV1.getMaxSpeed() > 0.0);
        assertEquals(Double.doubleToRawLongBits(statsV1.getTotalDistance()), Double.doubleToRawLongBits(statsV2.getTotalDistance()));
        assertEquals(Double.doubleToRawLongBits(statsV1.getMaxSpeed()), Double.doubleToRawLongBits(statsV2.getMaxSpeed()));
        assertEquals(statsV1.getSprintCount(), statsV2.getSprintCount());
        assertEquals(Double.doubleToRawLongBits(statsV1.getHighIntensityDistance()), Double.doubleToRawLongBits(statsV2.getHighIntensityDistance()));
        assertEquals(statsV1.getAccelerationCount(), statsV2.getAccelerationCount());
        assertEquals(statsV1.getDecelerationCount(), statsV2.getDecelerationCount());

        Map<Integer, Double> pPossV1 = analytics.calculatePossessionTimePerPlayer(framesV1);
        Map<Integer, Double> pPossV2 = analytics.calculatePossessionTimePerPlayer(framesV2);
        assertEquals(pPossV1.keySet(), pPossV2.keySet());
        for (Integer id : pPossV1.keySet()) {
            assertEquals(Double.doubleToRawLongBits(pPossV1.get(id)), Double.doubleToRawLongBits(pPossV2.get(id)));
        }

        Map<Integer, Double> tPossV1 = analytics.calculatePossessionTimePerTeam(framesV1);
        Map<Integer, Double> tPossV2 = analytics.calculatePossessionTimePerTeam(framesV2);
        assertEquals(tPossV1.keySet(), tPossV2.keySet());
        for (Integer team : tPossV1.keySet()) {
            assertEquals(Double.doubleToRawLongBits(tPossV1.get(team)), Double.doubleToRawLongBits(tPossV2.get(team)));
        }

        HeatmapGrid hV1 = analytics.generatePlayerHeatmap(framesV1, 7, 10, 10, 105, 68);
        HeatmapGrid hV2 = analytics.generatePlayerHeatmap(framesV2, 7, 10, 10, 105, 68);
        for (int r = 0; r < hV1.getGrid().length; r++) {
            for (int c = 0; c < hV1.getGrid()[r].length; c++) {
                assertEquals(
                        Double.doubleToRawLongBits(hV1.getGrid()[r][c]),
                        Double.doubleToRawLongBits(hV2.getGrid()[r][c]));
            }
        }
    }

    // Baseline literals: printed by a throwaway harness compiled against an export of origin/main
    // (110e68c, `git archive origin/main java_core`): its JsonFrameParser.loadFromFile and
    // AnalyticsService over these two documents. They are not derived from the code under test.
    @Test
    void existingV1SampleFixtureMatchesLiteralBaselineFromMain() throws Exception {
        ParsedWithWarnings parsed = parseCapturingWarnings("tracking_sample.json");
        List<FrameData> frames = parsed.frames();

        assertEquals(30, frames.size());
        assertEquals(300, frames.stream().mapToInt(f -> f.getEntities().size()).sum());
        assertEquals(FrameData.SCHEMA_VERSION_V1, frames.get(0).getSchemaVersion());
        assertEquals(FrameCalibration.V1_DEFAULT, frames.get(0).getCalibration());
        assertEquals(List.of(), parsed.warnings());

        assertStats(frames, 1, 2.901204131732961, 2.922054072052743, 0, 0.0,
                10.78303352565845, 10.821691432649926, 0, 0, 6);
        assertStats(frames, 7, 1.9939287715757736, 2.704958410031477, 0, 0.0,
                4.764251673665449, 9.590269562069563, 0, 0, 0);
        assertStats(frames, 12, 0.0, null, 0, 0.0, null, null, 0, 0, 0);
        assertHeatmap(frames, 1, Map.of("1,2", 0.434, "2,2", 0.533));
        assertHeatmap(frames, 7, Map.of("2,3", 0.967));
        assertHeatmap(frames, 12, Map.of());

        AnalyticsService analytics = new AnalyticsService();
        assertEquals(Map.of(1, 0.467, 5, 0.46699999999999997), analytics.calculatePossessionTimePerPlayer(frames));
        assertEquals(Map.of(1, 0.467, 2, 0.46699999999999997), analytics.calculatePossessionTimePerTeam(frames));
    }

    @Test
    void syntheticV1WithSprintGapAndAnomaliesMatchesLiteralBaselineFromMain() throws Exception {
        ParsedWithWarnings parsed = parseCapturingWarnings("baseline/v1-metrics-fixture.json");
        List<FrameData> frames = parsed.frames();

        assertEquals(80, frames.size());
        assertEquals(238, frames.stream().mapToInt(f -> f.getEntities().size()).sum());
        assertEquals(List.of(
                "Frame 5: ignoring unknown entity type 'drone' (id=90)",
                "Entity 92: (500.0, 10.0) is more than 2.0 m outside the pitch (or not a number); entity discarded",
                "Frame 8: ball 5 is a second ball in the same frame; entity discarded"), parsed.warnings());

        assertStats(frames, 7, 30.400000000000002, 8.0, 1, 23.093333333333334,
                4.000000000000191, 4.000000000000422, 1, 1, 0);
        assertStats(frames, 12, 0.0, 0.0, 0, 0.0, 0.0, 0.0, 0, 0, 0);
        assertHeatmap(frames, 7, Map.of("1,0", 2.8, "1,1", 2.0, "1,2", 2.9000000000000004));
        assertHeatmap(frames, 12, Map.of("2,4", 7.7));

        AnalyticsService analytics = new AnalyticsService();
        assertEquals(Map.of(7, 4.8, 12, 2.9000000000000004), analytics.calculatePossessionTimePerPlayer(frames));
        assertEquals(Map.of(1, 4.8, 2, 2.9000000000000004), analytics.calculatePossessionTimePerTeam(frames));
    }

    private record ParsedWithWarnings(List<FrameData> frames, List<String> warnings) {}

    private static ParsedWithWarnings parseCapturingWarnings(String resource) throws Exception {
        Logger logger = (Logger) LoggerFactory.getLogger("com.taticanalytics");
        ListAppender<ILoggingEvent> appender = new ListAppender<>();
        appender.start();
        logger.addAppender(appender);
        try {
            List<FrameData> frames = new JsonFrameParser().loadFromClasspath(resource);
            return new ParsedWithWarnings(frames, appender.list.stream()
                    .filter(e -> e.getLevel() == Level.WARN)
                    .map(ILoggingEvent::getFormattedMessage)
                    .toList());
        } finally {
            logger.detachAppender(appender);
        }
    }

    private static void assertStats(List<FrameData> frames, int id, double distance, Double maxSpeed, int sprints,
                                    double highIntensity, Double maxAcceleration, Double maxDeceleration,
                                    int accelerations, int decelerations, int discarded) {
        PlayerStats stats = new AnalyticsService().calculatePlayerStats(frames, id);
        assertEquals(distance, stats.getTotalDistance());
        assertEquals(maxSpeed, stats.getMaxSpeed());
        assertEquals(sprints, stats.getSprintCount());
        assertEquals(highIntensity, stats.getHighIntensityDistance());
        assertEquals(maxAcceleration, stats.getMaxAcceleration());
        assertEquals(maxDeceleration, stats.getMaxDeceleration());
        assertEquals(accelerations, stats.getAccelerationCount());
        assertEquals(decelerations, stats.getDecelerationCount());
        assertEquals(discarded, stats.getDiscardedAccelerationSamples());
    }

    /** 4 rows x 6 columns over the 105 x 68 m pitch; {@code cells} maps "row,column" to its non-zero value. */
    private static void assertHeatmap(List<FrameData> frames, int id, Map<String, Double> cells) {
        double[][] grid = new AnalyticsService().generatePlayerHeatmap(frames, id, 4, 6, 105, 68).getGrid();
        for (int r = 0; r < 4; r++) {
            for (int c = 0; c < 6; c++) {
                assertEquals(cells.getOrDefault(r + "," + c, 0.0), grid[r][c], "cell " + r + "," + c);
            }
        }
    }

    @ParameterizedTest
    @ValueSource(strings = {"1", "0", "3", "-2", "null", "\"2\"", "2.0", "2e0", "true", "false", "[]", "{}"})
    void rejectsInvalidSchemaVersionTokensWithVersionMessage(String token) {
        String json = "{\"schema_version\": " + token + ", \"match_info\": {}, \"frames\": []}";
        JsonFrameParser parser = new JsonFrameParser();

        InvalidTrackingDataException ex = assertThrows(
                InvalidTrackingDataException.class, () -> parser.parseJsonString(json));
        assertTrue(ex.getMessage().toLowerCase().contains("schema_version"),
                "Expected version diagnostic, got: " + ex.getMessage());
    }

    @Test
    void rejectsUtf8BomInV2WhileAcceptingInV1() throws Exception {
        JsonFrameParser parser = new JsonFrameParser();

        String v1 = "{\"match_info\":{\"video_name\":\"a.mp4\"},\"frames\":[{\"frame_id\":1,\"timestamp\":0.033,\"entities\":[]}]}";
        byte[] v1WithBom = prependBom(v1);
        List<FrameData> v1Frames = parser.parseUpload(new ByteArrayInputStream(v1WithBom));
        assertEquals(1, v1Frames.size());

        String v2 = MINIMAL_V2_PREFIX + """
                  "frames": [
                    { "frame_id": 1, "timestamp": 0.033, "calibration": null, "entities": [] }
                  ]
                }
                """;
        byte[] v2WithBom = prependBom(v2);
        InvalidTrackingDataException ex = assertThrows(
                InvalidTrackingDataException.class,
                () -> parser.parseUpload(new ByteArrayInputStream(v2WithBom)));
        assertTrue(ex.getMessage().contains("BOM"));
    }

    @Test
    void distinguishesAbsentRequiredKeysFromAllowedNullsInV2() {
        JsonFrameParser parser = new JsonFrameParser();

        // Missing calibration key
        String missingCalibration = MINIMAL_V2_PREFIX + """
                  "frames": [{ "frame_id": 1, "timestamp": 0.033, "entities": [] }]
                }""";
        assertThrows(InvalidTrackingDataException.class, () -> parser.parseJsonString(missingCalibration));

        // Missing confidence key
        String missingConfidence = MINIMAL_V2_PREFIX + """
                  "frames": [{
                    "frame_id": 1, "timestamp": 0.033,
                    "calibration": { "source": "keyframe", "disagreement_metres": null },
                    "entities": [{ "id": 0, "type": "ball", "team_id": null, "x": 10.0, "y": 10.0, "clamped": false }]
                  }]
                }""";
        assertThrows(InvalidTrackingDataException.class, () -> parser.parseJsonString(missingConfidence));

        // Missing clamped key
        String missingClamped = MINIMAL_V2_PREFIX + """
                  "frames": [{
                    "frame_id": 1, "timestamp": 0.033,
                    "calibration": { "source": "keyframe", "disagreement_metres": null },
                    "entities": [{ "id": 0, "type": "ball", "team_id": null, "x": 10.0, "y": 10.0, "confidence": null }]
                  }]
                }""";
        assertThrows(InvalidTrackingDataException.class, () -> parser.parseJsonString(missingClamped));

        // Forbidden "observed" key
        String withObserved = MINIMAL_V2_PREFIX + """
                  "frames": [{
                    "frame_id": 1, "timestamp": 0.033,
                    "calibration": { "source": "keyframe", "disagreement_metres": null },
                    "entities": [{ "id": 0, "type": "ball", "team_id": null, "x": 10.0, "y": 10.0, "confidence": null, "clamped": null, "observed": true }]
                  }]
                }""";
        assertThrows(InvalidTrackingDataException.class, () -> parser.parseJsonString(withObserved));
    }

    @Test
    void v1RejectsV2OnlyFields() {
        JsonFrameParser parser = new JsonFrameParser();

        String v1WithCalibration = """
                {
                  "match_info": { "video_name": "a.mp4" },
                  "frames": [{ "frame_id": 1, "timestamp": 0.033, "calibration": null, "entities": [] }]
                }""";
        assertThrows(InvalidTrackingDataException.class, () -> parser.parseJsonString(v1WithCalibration));

        String v1WithConfidence = """
                {
                  "match_info": { "video_name": "a.mp4" },
                  "frames": [{
                    "frame_id": 1, "timestamp": 0.033,
                    "entities": [{ "id": 0, "type": "ball", "team_id": null, "x": 10.0, "y": 10.0, "confidence": 0.9 }]
                  }]
                }""";
        assertThrows(InvalidTrackingDataException.class, () -> parser.parseJsonString(v1WithConfidence));

        String v1WithSegments = """
                {
                  "match_info": { "video_name": "a.mp4" },
                  "segments": [],
                  "frames": [{ "frame_id": 1, "timestamp": 0.033, "entities": [] }]
                }""";
        assertThrows(InvalidTrackingDataException.class, () -> parser.parseJsonString(v1WithSegments));
    }

    @Test
    void rejectsOutOfRangeNumbersAndDisagreementOnNonBlendedSource() {
        JsonFrameParser parser = new JsonFrameParser();

        // confidence > 1.0
        String badConf = MINIMAL_V2_PREFIX + """
                  "frames": [{
                    "frame_id": 1, "timestamp": 0.033,
                    "calibration": { "source": "keyframe", "disagreement_metres": null },
                    "entities": [{ "id": 0, "type": "ball", "team_id": null, "x": 10.0, "y": 10.0, "confidence": 1.01, "clamped": false }]
                  }]
                }""";
        assertThrows(InvalidTrackingDataException.class, () -> parser.parseJsonString(badConf));

        // disagreement_metres on keyframe
        String badDisagreementSource = MINIMAL_V2_PREFIX + """
                  "frames": [{
                    "frame_id": 1, "timestamp": 0.033,
                    "calibration": { "source": "keyframe", "disagreement_metres": 0.5 },
                    "entities": []
                  }]
                }""";
        assertThrows(InvalidTrackingDataException.class, () -> parser.parseJsonString(badDisagreementSource));

        // disagreement_metres > 1000
        String badDisagreementRange = MINIMAL_V2_PREFIX + """
                  "frames": [{
                    "frame_id": 1, "timestamp": 0.033,
                    "calibration": { "source": "propagated_blended", "disagreement_metres": 1000.1 },
                    "entities": []
                  }]
                }""";
        assertThrows(InvalidTrackingDataException.class, () -> parser.parseJsonString(badDisagreementRange));

        // calibration: null with non-empty entities
        String nullCalWithEntities = MINIMAL_V2_PREFIX + """
                  "frames": [{
                    "frame_id": 1, "timestamp": 0.033,
                    "calibration": null,
                    "entities": [{ "id": 0, "type": "ball", "team_id": null, "x": 10.0, "y": 10.0, "confidence": 0.9, "clamped": false }]
                  }]
                }""";
        assertThrows(InvalidTrackingDataException.class, () -> parser.parseJsonString(nullCalWithEntities));
    }

    @Test
    void toleratesUnknownCalibrationSourceWithCappedSanitizedWarnings() throws Exception {
        Logger logger = (Logger) LoggerFactory.getLogger(JsonFrameParser.class);
        ListAppender<ILoggingEvent> appender = new ListAppender<>();
        appender.start();
        logger.addAppender(appender);

        try {
            StringBuilder frames = new StringBuilder();
            String hostileSource = "future_method\\nINJECTED_" + "x".repeat(300);
            for (int i = 1; i <= 15; i++) {
                if (i > 1) frames.append(",");
                double ts = Math.round((i / 30.0) * 1000.0) / 1000.0;
                frames.append(String.format(java.util.Locale.ROOT,
                        "{\"frame_id\": %d, \"timestamp\": %.3f, \"calibration\": {\"source\": \"%s\", \"disagreement_metres\": null}, \"entities\": []}",
                        i, ts, hostileSource));
            }
            String json = MINIMAL_V2_PREFIX + "\"frames\": [" + frames + "]}";

            JsonFrameParser parser = new JsonFrameParser();
            List<FrameData> result = parser.parseJsonString(json);

            assertEquals(15, result.size());
            assertEquals(CalibrationSource.UNKNOWN, result.get(0).getCalibration().source());

            List<ILoggingEvent> warns = appender.list.stream()
                    .filter(e -> e.getLevel() == Level.WARN)
                    .toList();
            // Contract §4: at most 10 sanitized WARN entries per parse, each <= 256 chars.
            assertEquals(10, warns.size());
            for (ILoggingEvent warn : warns) {
                String msg = warn.getFormattedMessage();
                assertTrue(msg.length() <= 256, "WARN message exceeded 256 chars: " + msg.length());
                assertFalse(msg.contains("\n"));
                assertFalse(msg.contains("\r"));
            }
        } finally {
            logger.detachAppender(appender);
        }
    }

    @Test
    void rejectsMalformedAndIncoherentSegments() {
        JsonFrameParser parser = new JsonFrameParser();

        // Usable segment covering calibration: null frame
        String usableOverNull = MINIMAL_V2_PREFIX + """
                  "segments": [{ "start_frame": 1, "end_frame": 2, "usable": true, "reason": null }],
                  "frames": [
                    { "frame_id": 1, "timestamp": 0.033, "calibration": { "source": "keyframe", "disagreement_metres": null }, "entities": [] },
                    { "frame_id": 2, "timestamp": 0.067, "calibration": null, "entities": [] }
                  ]
                }""";
        assertThrows(InvalidTrackingDataException.class, () -> parser.parseJsonString(usableOverNull));

        // Mapping segment covering calibrated frame
        String mappingOverCalibrated = MINIMAL_V2_PREFIX + """
                  "segments": [{ "start_frame": 1, "end_frame": 1, "usable": false, "reason": "mapping" }],
                  "frames": [
                    { "frame_id": 1, "timestamp": 0.033, "calibration": { "source": "keyframe", "disagreement_metres": null }, "entities": [] }
                  ]
                }""";
        assertThrows(InvalidTrackingDataException.class, () -> parser.parseJsonString(mappingOverCalibrated));

        // Overlapping segments
        String overlapping = MINIMAL_V2_PREFIX + """
                  "segments": [
                    { "start_frame": 1, "end_frame": 2, "usable": true, "reason": null },
                    { "start_frame": 2, "end_frame": 2, "usable": true, "reason": null }
                  ],
                  "frames": [
                    { "frame_id": 1, "timestamp": 0.033, "calibration": { "source": "keyframe", "disagreement_metres": null }, "entities": [] },
                    { "frame_id": 2, "timestamp": 0.067, "calibration": { "source": "keyframe", "disagreement_metres": null }, "entities": [] }
                  ]
                }""";
        assertThrows(InvalidTrackingDataException.class, () -> parser.parseJsonString(overlapping));
    }

    @Test
    void rejectsDuplicateKeysAndScalarCoercionsInV2() {
        JsonFrameParser parser = new JsonFrameParser();

        // Duplicate key in entity
        String dupKey = MINIMAL_V2_PREFIX + """
                  "frames": [{
                    "frame_id": 1, "timestamp": 0.033,
                    "calibration": { "source": "keyframe", "disagreement_metres": null },
                    "entities": [{ "id": 0, "id": 0, "type": "ball", "team_id": null, "x": 10.0, "y": 10.0, "confidence": null, "clamped": null }]
                  }]
                }""";
        assertThrows(InvalidTrackingDataException.class, () -> parser.parseJsonString(dupKey));

        // String coerced to int for id
        String stringId = MINIMAL_V2_PREFIX + """
                  "frames": [{
                    "frame_id": 1, "timestamp": 0.033,
                    "calibration": { "source": "keyframe", "disagreement_metres": null },
                    "entities": [{ "id": "0", "type": "ball", "team_id": null, "x": 10.0, "y": 10.0, "confidence": null, "clamped": null }]
                  }]
                }""";
        assertThrows(InvalidTrackingDataException.class, () -> parser.parseJsonString(stringId));

        // Float truncated to int for team_id
        String floatTeamId = MINIMAL_V2_PREFIX + """
                  "frames": [{
                    "frame_id": 1, "timestamp": 0.033,
                    "calibration": { "source": "keyframe", "disagreement_metres": null },
                    "entities": [{ "id": 7, "type": "player", "team_id": 1.7, "x": 10.0, "y": 10.0, "confidence": null, "clamped": null }]
                  }]
                }""";
        assertThrows(InvalidTrackingDataException.class, () -> parser.parseJsonString(floatTeamId));
    }

    @Test
    void enforcesStructuralLimitsAndCalibrationFileNameRulesInV2() {
        JsonFrameParser parser = new JsonFrameParser();

        // > 22 players
        StringBuilder players = new StringBuilder();
        for (int i = 1; i <= 23; i++) {
            if (i > 1) players.append(",");
            players.append("{\"id\": " + i + ", \"type\": \"player\", \"team_id\": 1, \"x\": 10.0, \"y\": 10.0, \"confidence\": 0.9, \"clamped\": false}");
        }
        String tooManyPlayers = MINIMAL_V2_PREFIX + "\"frames\": [{\"frame_id\": 1, \"timestamp\": 0.033, \"calibration\": {\"source\": \"keyframe\", \"disagreement_metres\": null}, \"entities\": [" + players + "]}]}";
        assertThrows(InvalidTrackingDataException.class, () -> parser.parseJsonString(tooManyPlayers));

        // String > 4096 chars
        String longName = "a".repeat(5000);
        String tooLongString = "{\"schema_version\": 2, \"match_info\": {\"video_name\": \"" + longName
                + "\", \"frame_rate\": 30, \"resolution\": {\"width\": 1920, \"height\": 1080}}, \"frames\": [{\"frame_id\": 1, \"timestamp\": 0.033, \"calibration\": null, \"entities\": []}]}";
        assertThrows(InvalidTrackingDataException.class, () -> parser.parseJsonString(tooLongString));

        // Reserved Windows device name in calibration_file
        String reservedCalFile = """
                {
                  "schema_version": 2,
                  "match_info": {
                    "video_name": "clip.mp4",
                    "frame_rate": 30,
                    "resolution": { "width": 1920, "height": 1080 },
                    "calibration_file": "CON.json"
                  },
                  "frames": [{ "frame_id": 1, "timestamp": 0.033, "calibration": null, "entities": [] }]
                }""";
        assertThrows(InvalidTrackingDataException.class, () -> parser.parseJsonString(reservedCalFile));

        // Field name > 4096 chars
        String longFieldName = "k".repeat(4100);
        String tooLongField = MINIMAL_V2_PREFIX + "\"" + longFieldName + "\": 1, \"frames\": [{\"frame_id\": 1, \"timestamp\": 0.033, \"calibration\": null, \"entities\": []}]}";
        assertThrows(InvalidTrackingDataException.class, () -> parser.parseJsonString(tooLongField));
    }

    @Test
    void preservesV1TolerancesForDeepMatchInfoAndLongStrings() throws Exception {
        JsonFrameParser parser = new JsonFrameParser();

        // 17-level nested match_info + 12,000-char video_name + 12,000-char unknown entity type
        StringBuilder deep = new StringBuilder("{\"a\":");
        for (int i = 0; i < 16; i++) {
            deep.append("{\"n\":");
        }
        deep.append("1");
        for (int i = 0; i < 16; i++) {
            deep.append("}");
        }
        deep.append("}");

        String longStr = "x".repeat(12_000);
        String v1Json = "{\"match_info\":{\"video_name\":\"" + longStr + "\",\"deep\":" + deep
                + "},\"frames\":[{\"frame_id\":1,\"timestamp\":0.033,\"entities\":["
                + "{\"id\":99,\"type\":\"" + longStr + "\",\"x\":10.0,\"y\":10.0,\"team_id\":null},"
                + "{\"id\":0,\"type\":\"ball\",\"x\":50.0,\"y\":34.0,\"team_id\":null}"
                + "]}]}";

        List<FrameData> frames = parser.parseUpload(new ByteArrayInputStream(v1Json.getBytes(StandardCharsets.UTF_8)));
        assertEquals(1, frames.size());
        assertEquals(FrameData.SCHEMA_VERSION_V1, frames.get(0).getSchemaVersion());
        assertEquals(1, frames.get(0).getEntities().size());
        assertEquals(0, frames.get(0).getEntities().get(0).getId());
    }

    @Test
    void dispatchesV2IndependentlyOfRootKeyOrderAndRejectsDuplicateMatchInfoBeforeVersion() throws Exception {
        JsonFrameParser parser = new JsonFrameParser();

        // frames and segments before schema_version and match_info
        String reorderedV2 = """
                {
                  "segments": [{ "start_frame": 1, "end_frame": 1, "usable": true, "reason": null }],
                  "frames": [{
                    "frame_id": 1,
                    "timestamp": 0.033,
                    "calibration": { "source": "keyframe", "disagreement_metres": null },
                    "entities": [
                      { "id": 0, "type": "ball", "team_id": null, "x": 52.5, "y": 34.0, "confidence": 0.9, "clamped": false }
                    ]
                  }],
                  "match_info": {
                    "video_name": "clip.mp4",
                    "frame_rate": 30,
                    "resolution": { "width": 1920, "height": 1080 }
                  },
                  "schema_version": 2
                }""";
        List<FrameData> frames = parser.parseJsonString(reorderedV2);
        assertEquals(1, frames.size());
        assertEquals(FrameData.SCHEMA_VERSION_V2, frames.get(0).getSchemaVersion());

        // Duplicate match_info before schema_version: 2 must be rejected
        String dupMatchInfo = """
                {
                  "match_info": { "video_name": "a.mp4", "frame_rate": 30, "resolution": { "width": 1920, "height": 1080 } },
                  "match_info": { "video_name": "b.mp4", "frame_rate": 30, "resolution": { "width": 1920, "height": 1080 } },
                  "schema_version": 2,
                  "frames": [{ "frame_id": 1, "timestamp": 0.033, "calibration": null, "entities": [] }]
                }""";
        assertThrows(InvalidTrackingDataException.class, () -> parser.parseJsonString(dupMatchInfo));
    }

    @Test
    void rejectsAbsoluteTimestampUtf16AndTrailingContentInV2() {
        JsonFrameParser parser = new JsonFrameParser();

        // Absolute timestamp (frame 1 at 30 fps should be ~0.033, not 150.0)
        String absTimestamp = MINIMAL_V2_PREFIX + """
                  "frames": [{ "frame_id": 1, "timestamp": 150.0, "calibration": null, "entities": [] }]
                }""";
        assertThrows(InvalidTrackingDataException.class, () -> parser.parseJsonString(absTimestamp));

        // UTF-16LE with BOM
        String validV2 = MINIMAL_V2_PREFIX + """
                  "frames": [{ "frame_id": 1, "timestamp": 0.033, "calibration": null, "entities": [] }]
                }""";
        byte[] utf16leBody = validV2.getBytes(StandardCharsets.UTF_16LE);
        byte[] utf16leWithBom = new byte[utf16leBody.length + 2];
        utf16leWithBom[0] = (byte) 0xFF;
        utf16leWithBom[1] = (byte) 0xFE;
        System.arraycopy(utf16leBody, 0, utf16leWithBom, 2, utf16leBody.length);
        assertThrows(InvalidTrackingDataException.class,
                () -> parser.parseUpload(new ByteArrayInputStream(utf16leWithBom)));

        // Trailing content on parseJsonString
        assertThrows(InvalidTrackingDataException.class, () -> parser.parseJsonString(validV2 + " {}"));
    }

    @Test
    void enforcesReorderedV2TimestampAndLimitsAcrossAllEntryPoints(@org.junit.jupiter.api.io.TempDir Path tempDir)
            throws Exception {
        JsonFrameParser parser = new JsonFrameParser();

        // 1. Valid v2 with frames -> match_info -> schema_version
        String reorderedValid = """
                {
                  "frames": [{
                    "frame_id": 1,
                    "timestamp": 0.033,
                    "calibration": { "source": "keyframe", "disagreement_metres": null },
                    "entities": [
                      { "id": 0, "type": "ball", "team_id": null, "x": 52.5, "y": 34.0, "confidence": 0.9, "clamped": false }
                    ]
                  }],
                  "match_info": {
                    "video_name": "clip.mp4",
                    "frame_rate": 30,
                    "resolution": { "width": 1920, "height": 1080 }
                  },
                  "schema_version": 2
                }""";
        Path validFile = tempDir.resolve("reordered-v2.json");
        java.nio.file.Files.writeString(validFile, reorderedValid, StandardCharsets.UTF_8);

        assertEquals(1, parser.parseJsonString(reorderedValid).size());
        assertEquals(1, parser.parseUpload(new ByteArrayInputStream(reorderedValid.getBytes(StandardCharsets.UTF_8))).size());
        parser.validateUpload(new ByteArrayInputStream(reorderedValid.getBytes(StandardCharsets.UTF_8)));
        assertEquals(1, parser.loadFromFile(validFile).size());

        // 2. Invalid schema_version at the end still yields version diagnostic across all entry points
        String invalidVersionAtEnd = reorderedValid.replace("\"schema_version\": 2", "\"schema_version\": \"2\"");
        Path invalidVerFile = tempDir.resolve("invalid-ver-end.json");
        java.nio.file.Files.writeString(invalidVerFile, invalidVersionAtEnd, StandardCharsets.UTF_8);

        for (java.util.concurrent.Callable<?> call : List.<java.util.concurrent.Callable<?>>of(
                () -> parser.parseJsonString(invalidVersionAtEnd),
                () -> parser.parseUpload(new ByteArrayInputStream(invalidVersionAtEnd.getBytes(StandardCharsets.UTF_8))),
                () -> { parser.validateUpload(new ByteArrayInputStream(invalidVersionAtEnd.getBytes(StandardCharsets.UTF_8))); return null; },
                () -> parser.loadFromFile(invalidVerFile))) {
            InvalidTrackingDataException ex = assertThrows(InvalidTrackingDataException.class, call::call);
            assertTrue(ex.getMessage().toLowerCase().contains("schema_version"), ex.getMessage());
        }

        // 3. Absolute timestamp rejected even when match_info comes after frames across all entry points
        String reorderedAbsTs = reorderedValid.replace("\"timestamp\": 0.033", "\"timestamp\": 150.0");
        Path absTsFile = tempDir.resolve("reordered-abs-ts.json");
        java.nio.file.Files.writeString(absTsFile, reorderedAbsTs, StandardCharsets.UTF_8);

        assertThrows(InvalidTrackingDataException.class, () -> parser.parseJsonString(reorderedAbsTs));
        assertThrows(InvalidTrackingDataException.class, () -> parser.parseUpload(new ByteArrayInputStream(reorderedAbsTs.getBytes(StandardCharsets.UTF_8))));
        assertThrows(InvalidTrackingDataException.class, () -> parser.validateUpload(new ByteArrayInputStream(reorderedAbsTs.getBytes(StandardCharsets.UTF_8))));
        assertThrows(InvalidTrackingDataException.class, () -> parser.loadFromFile(absTsFile));

        // 4. 4097-char video_name rejected in v2 across all entry points
        String longVideoName = "{\"schema_version\": 2, \"match_info\": {\"video_name\": \"" + "v".repeat(4097)
                + "\", \"frame_rate\": 30, \"resolution\": {\"width\": 1920, \"height\": 1080}}, "
                + "\"frames\": [{\"frame_id\": 1, \"timestamp\": 0.033, \"calibration\": null, \"entities\": []}]}";
        Path longVideoFile = tempDir.resolve("long-video-v2.json");
        java.nio.file.Files.writeString(longVideoFile, longVideoName, StandardCharsets.UTF_8);

        assertThrows(InvalidTrackingDataException.class, () -> parser.parseJsonString(longVideoName));
        assertThrows(InvalidTrackingDataException.class, () -> parser.parseUpload(new ByteArrayInputStream(longVideoName.getBytes(StandardCharsets.UTF_8))));
        assertThrows(InvalidTrackingDataException.class, () -> parser.validateUpload(new ByteArrayInputStream(longVideoName.getBytes(StandardCharsets.UTF_8))));
        assertThrows(InvalidTrackingDataException.class, () -> parser.loadFromFile(longVideoFile));
    }

    @Test
    void preservesV1BigWidthAndSegmentsUnexpectedFieldError() throws Exception {
        JsonFrameParser parser = new JsonFrameParser();

        // 23-digit integer in match_info.resolution.width accepted in v1
        String v1BigWidth = """
                {
                  "match_info": {
                    "video_name": "a.mp4",
                    "frame_rate": 30,
                    "resolution": { "width": 12345678901234567890123, "height": 1080 }
                  },
                  "frames": [{ "frame_id": 1, "timestamp": 0.033, "entities": [] }]
                }""";
        List<FrameData> frames = parser.parseUpload(new ByteArrayInputStream(v1BigWidth.getBytes(StandardCharsets.UTF_8)));
        assertEquals(1, frames.size());

        // v1 with segments before frames reports unexpected root field "segments"
        String v1SegmentsFirst = """
                {
                  "match_info": { "video_name": "a.mp4" },
                  "segments": [],
                  "frames": [{ "frame_id": 1, "timestamp": 0.033, "entities": [] }]
                }""";
        InvalidTrackingDataException ex = assertThrows(InvalidTrackingDataException.class,
                () -> parser.parseUpload(new ByteArrayInputStream(v1SegmentsFirst.getBytes(StandardCharsets.UTF_8))));
        assertTrue(ex.getMessage().contains("unexpected field \"segments\""), ex.getMessage());
    }

    @ParameterizedTest
    @ValueSource(ints = {0, 100_000})
    void lateSchemaVersionIsFoundEvenWhenTheFirstFrameLooksLikeV1(int padding,
            @org.junit.jupiter.api.io.TempDir Path tempDir) throws Exception {
        JsonFrameParser parser = new JsonFrameParser(false, tempDir);
        String v2 = "{\"frames\": [{\"frame_id\": 1, \"timestamp\": 0.033, \"entities\": []}]," + " ".repeat(padding)
                + "\"match_info\": {\"video_name\": \"a.mp4\", \"frame_rate\": 30, "
                + "\"resolution\": {\"width\": 1, \"height\": 1}}, \"schema_version\": 2}";

        assertEveryEntryPointRejects(parser, v2, "\"calibration\"", tempDir);
        assertEveryEntryPointRejects(parser, v2.replace("\"schema_version\": 2", "\"schema_version\": \"2\""),
                "schema_version", tempDir);
        assertEveryEntryPointRejects(parser,
                v2.replace("\"schema_version\": 2", "\"schema_version\": 123456789012345678901234567890"),
                "Unsupported \"schema_version\"", tempDir);
    }

    private static void assertEveryEntryPointRejects(JsonFrameParser parser, String json, String expected,
                                                     Path directory) throws Exception {
        Path file = java.nio.file.Files.createTempFile(directory, "case-", ".json");
        java.nio.file.Files.writeString(file, json);
        byte[] bytes = json.getBytes(StandardCharsets.UTF_8);
        List<org.junit.jupiter.api.function.Executable> entries = List.of(
                () -> parser.parseJsonString(json),
                () -> parser.parseUpload(new ByteArrayInputStream(bytes)),
                () -> parser.validateUpload(new ByteArrayInputStream(bytes)),
                () -> parser.loadFromFile(file));
        for (var entry : entries) {
            InvalidTrackingDataException e = assertThrows(InvalidTrackingDataException.class, entry);
            assertTrue(e.getMessage().contains(expected), e.getMessage());
        }
        java.nio.file.Files.delete(file);
    }

    @ParameterizedTest
    @ValueSource(ints = {0, 100_000})
    void uploadClosesTheOriginalStreamAndLeavesNoTemporaryFile(int padding,
            @org.junit.jupiter.api.io.TempDir Path spool) throws Exception {
        JsonFrameParser parser = new JsonFrameParser(false, spool);
        String valid = "{" + " ".repeat(padding)
                + "\"frames\": [{\"frame_id\": 1, \"timestamp\": 0.033, \"entities\": []}]}";

        CloseTrackingStream success = new CloseTrackingStream(valid);
        assertEquals(1, parser.parseUpload(success).size());
        assertTrue(success.closed);

        // One failure in the reader pass and one in the probe pass.
        for (String invalid : List.of(valid.replace("\"entities\"", "\"oops\""),
                valid.substring(0, valid.length() - 1) + ",\"schema_version\": 3}")) {
            CloseTrackingStream failure = new CloseTrackingStream(invalid);
            assertThrows(InvalidTrackingDataException.class, () -> parser.parseUpload(failure));
            assertTrue(failure.closed);
        }

        try (var left = java.nio.file.Files.list(spool)) {
            assertEquals(List.of(), left.toList());
        }
    }

    @Test
    void unavailableTemporaryStorageFailsWithoutExposingPaths(@org.junit.jupiter.api.io.TempDir Path directory)
            throws Exception {
        Path notADirectory = java.nio.file.Files.createFile(directory.resolve("not-a-directory"));
        JsonFrameParser parser = new JsonFrameParser(false, notADirectory);
        String frames = "\"frames\": [{\"frame_id\": 1, \"timestamp\": 0.033, \"entities\": []}]}";
        String large = "{" + " ".repeat(100_000) + frames;

        CloseTrackingStream stream = new CloseTrackingStream(large);
        java.io.IOException e = assertThrows(java.io.IOException.class, () -> parser.parseUpload(stream));
        assertFalse(e instanceof InvalidTrackingDataException);
        assertTrue(e.getMessage().contains("temporary storage"), e.getMessage());
        for (Throwable t = e; t != null; t = t.getCause()) {
            assertFalse(t.getMessage().contains("not-a-directory"), t.getMessage());
            assertFalse(t.getMessage().contains("tracking-json-"), t.getMessage());
        }
        assertTrue(stream.closed);

        // Small uploads stay in memory, and files are reread instead of spooled.
        assertEquals(1, parser.parseUpload(new CloseTrackingStream("{" + frames)).size());
        Path file = java.nio.file.Files.writeString(directory.resolve("large.json"), large);
        assertEquals(1, parser.loadFromFile(file).size());
    }

    /**
     * Documented trade-off (TA-199): a v1 upload with a bad first frame fails only after the whole (bounded)
     * stream was read, because "schema_version" may still come last. The message is the one origin/main gives.
     */
    @Test
    void v1UploadWithBadFirstFrameFailsAfterReadingTheWholeStreamWithTheMainMessage() throws Exception {
        String valid = ",{\"frame_id\":2,\"timestamp\":0.067,\"entities\":[]}";
        ByteArrayInputStream input = new ByteArrayInputStream(
                ("{\"frames\":[{\"frame_id\":1}" + valid.repeat(2_000) + "]}").getBytes(StandardCharsets.UTF_8));

        InvalidTrackingDataException e = assertThrows(InvalidTrackingDataException.class,
                () -> new JsonFrameParser().parseUpload(input));

        assertEquals("Failed to parse uploaded tracking JSON: "
                + "Frame (frame_id=1) is missing the required field \"timestamp\"", e.getMessage());
        assertEquals(0, input.available());
    }

    private static final class CloseTrackingStream extends java.io.FilterInputStream {
        private boolean closed;

        CloseTrackingStream(String content) {
            super(new ByteArrayInputStream(content.getBytes(StandardCharsets.UTF_8)));
        }

        @Override
        public void close() throws java.io.IOException {
            closed = true;
            super.close();
        }
    }

    private static byte[] prependBom(String content) {
        byte[] body = content.getBytes(StandardCharsets.UTF_8);
        byte[] out = new byte[body.length + 3];
        out[0] = (byte) 0xEF;
        out[1] = (byte) 0xBB;
        out[2] = (byte) 0xBF;
        System.arraycopy(body, 0, out, 3, body.length);
        return out;
    }
}
