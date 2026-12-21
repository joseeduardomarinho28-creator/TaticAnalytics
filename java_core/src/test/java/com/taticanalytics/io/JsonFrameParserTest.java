package com.taticanalytics.io;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertInstanceOf;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import ch.qos.logback.classic.Level;
import ch.qos.logback.classic.Logger;
import ch.qos.logback.classic.spi.ILoggingEvent;
import ch.qos.logback.core.read.ListAppender;
import com.fasterxml.jackson.core.JsonParseException;
import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.exc.InvalidFormatException;
import com.fasterxml.jackson.databind.exc.MismatchedInputException;
import com.fasterxml.jackson.databind.exc.UnrecognizedPropertyException;
import com.taticanalytics.model.Ball;
import com.taticanalytics.model.Entity;
import com.taticanalytics.model.FrameData;
import com.taticanalytics.model.Player;
import com.taticanalytics.model.Referee;
import com.taticanalytics.validation.CoordinateSanitizer;
import java.io.ByteArrayInputStream;
import java.io.FileNotFoundException;
import java.io.IOException;
import java.io.InputStream;
import java.net.URL;
import java.net.URLClassLoader;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.NoSuchFileException;
import java.nio.file.Path;
import java.util.List;
import java.util.jar.JarEntry;
import java.util.jar.JarOutputStream;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.NullAndEmptySource;
import org.junit.jupiter.params.provider.ValueSource;
import org.slf4j.LoggerFactory;

// PURPOSE (TA-80):
// Unified test suite for `JsonFrameParser` covering all three input paths (String, Path, classpath,
// including packaged JARs), I/O and error-formatting contracts (TA-66), classpath loading (TA-70),
// coordinate and frame validation (TA-76), contract root shape (TA-106), and v1 contract rules
// (TA-50: extra fields, required fields without silent zero defaults, unknown entity type WARN,
// no duplicate ERROR logging, and legacy formats tolerated on main).
public class JsonFrameParserTest {

    @TempDir
    Path tempDir;

    @Test
    public void shouldParseJsonStringSuccessfully() throws Exception {
        String jsonContent = """
            {
              "match_info": {
                "video_name": "test.mp4",
                "frame_rate": 30
              },
              "frames": [
                {
                  "frame_id": 1,
                  "timestamp": 0.04,
                  "entities": [
                    { "id": 10, "type": "player", "x": 12.5, "y": 25.0, "team_id": 1 },
                    { "id": 0, "type": "ball", "x": 13.0, "y": 25.5 },
                    { "id": 99, "type": "referee", "x": 20.0, "y": 30.0 }
                  ]
                }
              ]
            }
            """;

        JsonFrameParser parser = new JsonFrameParser();
        List<FrameData> frames = parser.parseJsonString(jsonContent);

        assertEquals(1, frames.size());
        FrameData firstFrame = frames.get(0);
        assertEquals(1, firstFrame.getFrameId());
        assertEquals(0.04, firstFrame.getTimestamp(), 0.0001);
        assertEquals(3, firstFrame.getEntities().size());
    }

    @Test
    public void shouldThrowClearErrorWhenFramesIsMissingOrRootIsNull() {
        JsonFrameParser parser = new JsonFrameParser();

        String missingFrames = """
            {
              "match_info": { "video_name": "test.mp4" }
            }
            """;
        IOException missingEx = assertThrows(IOException.class, () -> parser.parseJsonString(missingFrames));
        assertTrue(missingEx.getMessage().toLowerCase().contains("frames"));
        assertConciseMessage(missingEx.getMessage());

        IOException nullRootEx = assertThrows(IOException.class, () -> parser.parseJsonString("null"));
        assertTrue(nullRootEx.getMessage().toLowerCase().contains("frames"));
        assertConciseMessage(nullRootEx.getMessage());
    }

    @Test
    public void shouldRejectRootLevelBareArray() {
        String jsonContent = """
            [
              {
                "frame_id": 1,
                "timestamp": 0.04,
                "entities": []
              }
            ]
            """;

        JsonFrameParser parser = new JsonFrameParser();

        IOException ex = assertThrows(IOException.class, () -> parser.parseJsonString(jsonContent));
        assertInstanceOf(MismatchedInputException.class, ex.getCause());
        assertTrue(ex.getMessage().contains("root JSON object"));
        assertConciseMessage(ex.getMessage());
    }

    @Test
    public void shouldLoadRealSampleFileWithoutErrors() throws Exception {
        JsonFrameParser parser = new JsonFrameParser();

        List<FrameData> frames = parser.loadSampleData();

        assertTrue(frames.size() > 0, "Expected tracking_sample.json to contain at least one frame");
    }

    @Test
    public void shouldProduceIdenticalFramesFromClasspathFileAndString() throws Exception {
        Path samplePath = Path.of("src", "main", "resources", "tracking_sample.json");
        String rawJson = Files.readString(samplePath, StandardCharsets.UTF_8);

        JsonFrameParser parser = new JsonFrameParser();
        List<FrameData> fromClasspath = parser.loadSampleData();
        List<FrameData> fromLeadingSlashClasspath = parser.loadFromClasspath("/tracking_sample.json");
        List<FrameData> fromFile = parser.loadFromFile(samplePath);
        List<FrameData> fromString = parser.parseJsonString(rawJson);

        assertSameFrames(fromClasspath, fromLeadingSlashClasspath);
        assertSameFrames(fromClasspath, fromFile);
        assertSameFrames(fromClasspath, fromString);
    }

    @Test
    public void shouldThrowClearExceptionWhenClasspathResourceIsMissing() {
        JsonFrameParser parser = new JsonFrameParser();

        FileNotFoundException ex = assertThrows(
            FileNotFoundException.class,
            () -> parser.loadFromClasspath("does_not_exist.json")
        );

        assertTrue(ex.getMessage().contains("does_not_exist.json"));
        assertEquals(1, countOccurrences(ex.getMessage(), "does_not_exist.json"));
        assertNull(ex.getCause());
        assertConciseMessage(ex.getMessage());
    }

    @ParameterizedTest
    @NullAndEmptySource
    @ValueSource(strings = {"   ", "\t\n"})
    public void shouldAlignNullEmptyAndBlankInputsAcrossAllThreePaths(String blankInput) {
        JsonFrameParser parser = new JsonFrameParser();

        IOException stringEx = assertThrows(IOException.class, () -> parser.parseJsonString(blankInput));
        assertNull(stringEx.getCause());
        assertTrue(stringEx.getMessage().contains("null or blank"));
        assertConciseMessage(stringEx.getMessage());

        IOException classpathEx = assertThrows(IOException.class, () -> parser.loadFromClasspath(blankInput));
        assertNull(classpathEx.getCause());
        assertTrue(classpathEx.getMessage().contains("null or blank"));
        assertConciseMessage(classpathEx.getMessage());

        if (blankInput == null || blankInput.isEmpty()) {
            Path pathArg = blankInput == null ? null : Path.of(blankInput);
            IOException fileEx = assertThrows(IOException.class, () -> parser.loadFromFile(pathArg));
            assertNull(fileEx.getCause());
            assertTrue(fileEx.getMessage().contains("null or blank"));
            assertConciseMessage(fileEx.getMessage());
        }
    }

    @ParameterizedTest
    @ValueSource(strings = {"", "   \n\t  "})
    public void shouldRejectEmptyOrBlankFileWithConciseError(String content) throws IOException {
        Path emptyFile = tempDir.resolve("empty.json");
        Files.writeString(emptyFile, content, StandardCharsets.UTF_8);
        JsonFrameParser parser = new JsonFrameParser();

        IOException ex = assertThrows(IOException.class, () -> parser.loadFromFile(emptyFile));

        assertEquals(1, countOccurrences(ex.getMessage(), emptyFile.toString()));
        assertTrue(ex.getMessage().contains("empty or blank"));
        assertInstanceOf(MismatchedInputException.class, ex.getCause());
        assertConciseMessage(ex.getMessage());
    }

    @Test
    public void shouldThrowFileNotFoundWithoutDuplicatingPathWhenFileDoesNotExist() {
        JsonFrameParser parser = new JsonFrameParser();
        Path missingPath = tempDir.resolve("does_not_exist.json");

        FileNotFoundException exception = assertThrows(
            FileNotFoundException.class,
            () -> parser.loadFromFile(missingPath)
        );

        assertTrue(exception.getMessage().contains("not found"));
        assertEquals(1, countOccurrences(exception.getMessage(), missingPath.toString()));
        assertInstanceOf(NoSuchFileException.class, exception.getCause());
        assertConciseMessage(exception.getMessage());
    }

    @Test
    public void shouldDifferentiateDirectoryFromInvalidJsonOnDiskAndClasspath() {
        JsonFrameParser parser = new JsonFrameParser();

        IOException diskDirEx = assertThrows(IOException.class, () -> parser.loadFromFile(tempDir));
        assertTrue(diskDirEx.getMessage().contains("directory"));
        assertEquals(1, countOccurrences(diskDirEx.getMessage(), tempDir.toString()));
        assertNull(diskDirEx.getCause());
        assertConciseMessage(diskDirEx.getMessage());

        for (String classpathDir : List.of("/", "com", "com/")) {
            IOException cpDirEx = assertThrows(IOException.class, () -> parser.loadFromClasspath(classpathDir));
            assertTrue(cpDirEx.getMessage().contains("directory"),
                "Expected directory error for classpath resource '" + classpathDir + "', got: " + cpDirEx.getMessage());
            assertNull(cpDirEx.getCause());
            assertConciseMessage(cpDirEx.getMessage());
        }
    }

    @Test
    public void shouldDifferentiateDirectoryMissingEmptyAndInvalidJsonInsideJar() throws Exception {
        Path jarPath = tempDir.resolve("tracking-test.jar");
        try (JarOutputStream jos = new JarOutputStream(Files.newOutputStream(jarPath))) {
            jos.putNextEntry(new JarEntry("jar_tracking/"));
            jos.closeEntry();

            writeJarEntry(jos, "jar_tracking/valid.json", """
                {
                  "frames": [
                    {
                      "frame_id": 1,
                      "timestamp": 0.04,
                      "entities": [
                        { "type": "ball", "id": 0, "x": 50.0, "y": 34.0 }
                      ]
                    }
                  ]
                }
                """);
            writeJarEntry(jos, "jar_tracking/empty.json", "   \n");
            writeJarEntry(jos, "jar_tracking/broken.json", "{ \"frames\": [ ");
            writeJarEntry(jos, "jar_tracking/extra.json", """
                {
                  "frames": [
                    {
                      "frame_id": 1,
                      "timestamp": 0.04,
                      "entities": [
                        { "type": "ball", "id": 0, "x": 10.0, "y": 20.0, "confidence": 0.9 }
                      ]
                    }
                  ]
                }
                """);
        }

        JsonFrameParser parser = new JsonFrameParser();
        ClassLoader originalClassLoader = Thread.currentThread().getContextClassLoader();
        try (URLClassLoader jarClassLoader = new URLClassLoader(new URL[] { jarPath.toUri().toURL() }, originalClassLoader)) {
            Thread.currentThread().setContextClassLoader(jarClassLoader);

            List<FrameData> validFrames = parser.loadFromClasspath("jar_tracking/valid.json");
            assertEquals(1, validFrames.size());
            assertEquals(1, validFrames.get(0).getEntities().size());

            for (String jarDir : List.of("jar_tracking", "jar_tracking/")) {
                IOException dirEx = assertThrows(IOException.class, () -> parser.loadFromClasspath(jarDir));
                assertTrue(dirEx.getMessage().contains("directory"),
                    "Expected JAR directory error for '" + jarDir + "', got: " + dirEx.getMessage());
                assertNull(dirEx.getCause());
                assertConciseMessage(dirEx.getMessage());
            }

            FileNotFoundException missingEx = assertThrows(
                FileNotFoundException.class,
                () -> parser.loadFromClasspath("jar_tracking/does_not_exist.json")
            );
            assertNull(missingEx.getCause());
            assertTrue(missingEx.getMessage().contains("jar_tracking/does_not_exist.json"));

            IOException emptyEx = assertThrows(
                IOException.class,
                () -> parser.loadFromClasspath("jar_tracking/empty.json")
            );
            assertTrue(emptyEx.getMessage().contains("empty or blank"));
            assertInstanceOf(MismatchedInputException.class, emptyEx.getCause());
            assertConciseMessage(emptyEx.getMessage());

            IOException brokenEx = assertThrows(
                IOException.class,
                () -> parser.loadFromClasspath("jar_tracking/broken.json")
            );
            assertTrue(brokenEx.getMessage().contains("malformed JSON syntax"));
            assertInstanceOf(JsonProcessingException.class, brokenEx.getCause());
            assertConciseMessage(brokenEx.getMessage());

            IOException extraEx = assertThrows(
                IOException.class,
                () -> parser.loadFromClasspath("jar_tracking/extra.json")
            );
            assertTrue(extraEx.getMessage().contains("\"confidence\""));
            assertInstanceOf(UnrecognizedPropertyException.class, extraEx.getCause());
            assertConciseMessage(extraEx.getMessage());
        } finally {
            Thread.currentThread().setContextClassLoader(originalClassLoader);
        }
    }

    @Test
    public void shouldThrowConciseErrorWithoutInternalNamesWhenJsonFileIsMalformed() throws IOException {
        Path malformedFile = tempDir.resolve("malformed.json");
        Files.writeString(malformedFile, """
            {
              "frames": [
                { "frame_id": 1, "timestamp": 0.04, "entities": [
            """);
        JsonFrameParser parser = new JsonFrameParser();

        IOException exception = assertThrows(
            IOException.class,
            () -> parser.loadFromFile(malformedFile)
        );

        assertEquals(1, countOccurrences(exception.getMessage(), malformedFile.toString()));
        assertTrue(exception.getMessage().contains("malformed JSON syntax"));
        assertInstanceOf(JsonProcessingException.class, exception.getCause());
        assertConciseMessage(exception.getMessage());

        IOException badTokenEx = assertThrows(IOException.class, () -> parser.parseJsonString("{ invalid"));
        assertTrue(badTokenEx.getMessage().contains("malformed JSON syntax"));
        assertInstanceOf(JsonParseException.class, badTokenEx.getCause());
        assertConciseMessage(badTokenEx.getMessage());
    }

    @Test
    public void shouldThrowConciseErrorWithoutInternalNamesForInvalidFieldTypes() {
        JsonFrameParser parser = new JsonFrameParser();
        String invalidTypeJson = """
            {
              "frames": [
                { "frame_id": "abc", "timestamp": 0.04, "entities": [] }
              ]
            }
            """;

        IOException ex = assertThrows(IOException.class, () -> parser.parseJsonString(invalidTypeJson));

        assertInstanceOf(InvalidFormatException.class, ex.getCause());
        assertTrue(ex.getMessage().contains("frames[0].frame_id"));
        assertTrue(ex.getMessage().contains("expected integer"));
        assertConciseMessage(ex.getMessage());
    }

    @Test
    public void shouldNotLogErrorInParserLayerOnLoadFailures() throws IOException {
        Logger parserLogger = (Logger) LoggerFactory.getLogger(JsonFrameParser.class);
        ListAppender<ILoggingEvent> appender = new ListAppender<>();
        appender.start();
        parserLogger.addAppender(appender);

        try {
            JsonFrameParser parser = new JsonFrameParser();
            Path missingPath = tempDir.resolve("missing.json");
            Path malformedFile = tempDir.resolve("broken.json");
            Files.writeString(malformedFile, "{ invalid", StandardCharsets.UTF_8);

            assertThrows(FileNotFoundException.class, () -> parser.loadFromClasspath("missing_resource.json"));
            assertThrows(IOException.class, () -> parser.loadFromClasspath("/"));
            assertThrows(IOException.class, () -> parser.loadFromClasspath(""));
            assertThrows(FileNotFoundException.class, () -> parser.loadFromFile(missingPath));
            assertThrows(IOException.class, () -> parser.loadFromFile(tempDir));
            assertThrows(IOException.class, () -> parser.loadFromFile(malformedFile));
            assertThrows(IOException.class, () -> parser.parseJsonString("{ \"extra\": 1, \"frames\": [] }"));

            long errorLogs = appender.list.stream()
                .filter(event -> event.getLevel() == Level.ERROR)
                .count();
            assertEquals(0, errorLogs, "JsonFrameParser must not emit ERROR logs; entry points own failure logging");
        } finally {
            parserLogger.detachAppender(appender);
            appender.stop();
        }
    }

    @Test
    public void shouldClampNearbyPositionsAndDiscardFarAwayOnes() throws Exception {
        String jsonContent = """
            {
              "match_info": { "video_name": "test.mp4", "frame_rate": 30 },
              "frames": [
                { "frame_id": 1, "timestamp": 0.04, "entities": [
                  { "type": "ball", "id": 0, "x": 107.0, "y": 34.0 },
                  { "type": "referee", "id": 1000, "x": 50.0, "y": 70.01 },
                  { "type": "player", "id": 8, "x": 50.0, "y": 30.0, "team_id": 2 }
                ] }
              ]
            }
            """;
        JsonFrameParser parser = new JsonFrameParser();

        List<FrameData> frames = parser.parseJsonString(jsonContent);

        List<Entity> entities = frames.get(0).getEntities();
        assertEquals(2, entities.size());
        assertEquals(0, entities.get(0).getId());
        assertEquals(105.0, entities.get(0).getX(), 0.0001);
        assertEquals(34.0, entities.get(0).getY(), 0.0001);
        assertEquals(8, entities.get(1).getId());
    }

    @Test
    public void shouldClampNearbyPositionsAndDiscardFarAwayOnesWhenLoadingAFile() throws IOException {
        Path file = tempDir.resolve("coordinates.json");
        Files.writeString(file, """
            {
              "frames": [
                { "frame_id": 1, "timestamp": 0.04, "entities": [
                  { "type": "player", "id": 7, "x": 105.8, "y": -1.2, "team_id": 1 },
                  { "type": "ball", "id": 0, "x": 340.0, "y": 30.0 },
                  { "type": "player", "id": 8, "x": 50.0, "y": 30.0, "team_id": 2 }
                ] }
              ]
            }
            """);
        JsonFrameParser parser = new JsonFrameParser();

        List<FrameData> frames = parser.loadFromFile(file);

        assertEquals(1, frames.size());
        List<Entity> entities = frames.get(0).getEntities();
        assertEquals(2, entities.size());
        assertEquals(7, entities.get(0).getId());
        assertEquals(105.0, entities.get(0).getX(), 0.0001);
        assertEquals(0.0, entities.get(0).getY(), 0.0001);
        assertEquals(8, entities.get(1).getId());
        assertEquals(50.0, entities.get(1).getX(), 0.0001);
    }

    @Test
    public void shouldDiscardEntitiesWithPixelScaleOrNonFiniteCoordinates() throws IOException {
        Path file = tempDir.resolve("pixels_and_nonfinite.json");
        Files.writeString(file, """
            {
              "frames": [
                { "frame_id": 1, "timestamp": 0.04, "entities": [
                  { "type": "player", "id": 7, "x": 960.0, "y": 540.0, "team_id": 1 },
                  { "type": "player", "id": 8, "x": "NaN", "y": 30.0, "team_id": 1 },
                  { "type": "ball", "id": 0, "x": 50.0, "y": "Infinity" },
                  { "type": "player", "id": 9, "x": 50.0, "y": 34.0, "team_id": 2 }
                ] }
              ]
            }
            """);
        JsonFrameParser parser = new JsonFrameParser();

        List<FrameData> frames = parser.loadFromFile(file);

        assertEquals(1, frames.size());
        assertEquals(1, frames.get(0).getEntities().size());
        assertEquals(9, frames.get(0).getEntities().get(0).getId());
    }

    @Test
    public void shouldRejectAnEntityMissingARequiredField() {
        String jsonContent = """
            {
              "frames": [
                { "frame_id": 3, "timestamp": 0.12, "entities": [
                  { "type": "player", "id": 7, "y": 30.0, "team_id": 1 }
                ] }
              ]
            }
            """;
        JsonFrameParser parser = new JsonFrameParser();

        IOException exception = assertThrows(IOException.class, () -> parser.parseJsonString(jsonContent));

        assertTrue(exception.getMessage().contains("\"x\""));
        assertTrue(exception.getMessage().contains("position 1"));
        assertTrue(exception.getMessage().contains("frame_id=3"));
    }

    @Test
    public void shouldRejectTheFileWhenAnEntityIsMissingARequiredField() throws IOException {
        Path file = tempDir.resolve("missing_x.json");
        Files.writeString(file, """
            {
              "frames": [
                { "frame_id": 3, "timestamp": 0.12, "entities": [
                  { "type": "player", "id": 7, "y": 30.0, "team_id": 1 }
                ] }
              ]
            }
            """);
        JsonFrameParser parser = new JsonFrameParser();

        IOException exception = assertThrows(IOException.class, () -> parser.loadFromFile(file));

        assertEquals(1, countOccurrences(exception.getMessage(), file.toString()));
        assertTrue(exception.getMessage().contains("\"x\""));
        assertTrue(exception.getMessage().contains("frame_id=3"));
        assertInstanceOf(IOException.class, exception.getCause());
    }

    @Test
    public void shouldRejectAPlayerWithoutTeamId() {
        String jsonContent = """
            {
              "frames": [
                { "frame_id": 1, "timestamp": 0.04, "entities": [
                  { "type": "player", "id": 7, "x": 10.0, "y": 30.0 }
                ] }
              ]
            }
            """;
        JsonFrameParser parser = new JsonFrameParser();

        IOException exception = assertThrows(IOException.class, () -> parser.parseJsonString(jsonContent));

        assertTrue(exception.getMessage().contains("\"team_id\""));
        assertTrue(exception.getMessage().contains("frame_id=1"));
    }

    @Test
    public void shouldRejectTheFileWhenAPlayerHasNoTeamId() throws IOException {
        Path file = tempDir.resolve("missing_team.json");
        Files.writeString(file, """
            {
              "frames": [
                { "frame_id": 1, "timestamp": 0.04, "entities": [
                  { "type": "player", "id": 7, "x": 10.0, "y": 30.0 }
                ] }
              ]
            }
            """);
        JsonFrameParser parser = new JsonFrameParser();

        IOException exception = assertThrows(IOException.class, () -> parser.loadFromFile(file));

        assertEquals(1, countOccurrences(exception.getMessage(), file.toString()));
        assertTrue(exception.getMessage().contains("\"team_id\""));
    }

    @ParameterizedTest
    @ValueSource(strings = {
        """
        { "frames": [ { "frame_id": 10, "timestamp": 0.04, "entities": [] }, { "timestamp": 0.08, "entities": [] } ] }
        """,
        """
        { "frames": [ { "frame_id": 10, "timestamp": 0.04, "entities": [] }, { "frame_id": null, "timestamp": 0.08, "entities": [] } ] }
        """
    })
    public void shouldRejectMissingOrNullFrameIdWithPositionLabel(String jsonContent) {
        JsonFrameParser parser = new JsonFrameParser();

        IOException exception = assertThrows(IOException.class, () -> parser.parseJsonString(jsonContent));

        assertTrue(exception.getMessage().contains("position 2"));
        assertTrue(exception.getMessage().contains("\"frame_id\""));
    }

    @ParameterizedTest
    @ValueSource(strings = {
        """
        { "frames": [ { "frame_id": 42, "entities": [] } ] }
        """,
        """
        { "frames": [ { "frame_id": 42, "timestamp": null, "entities": [] } ] }
        """
    })
    public void shouldRejectMissingOrNullTimestampWithFrameIdLabel(String jsonContent) {
        JsonFrameParser parser = new JsonFrameParser();

        IOException exception = assertThrows(IOException.class, () -> parser.parseJsonString(jsonContent));

        assertTrue(exception.getMessage().contains("frame_id=42"));
        assertTrue(exception.getMessage().contains("\"timestamp\""));
    }

    @ParameterizedTest
    @ValueSource(strings = {"NaN", "Infinity", "-Infinity"})
    public void shouldRejectNonFiniteTimestamp(String nonFiniteValue) {
        JsonFrameParser parser = new JsonFrameParser();
        String jsonContent = """
            { "frames": [ { "frame_id": 7, "timestamp": "%s", "entities": [] } ] }
            """.formatted(nonFiniteValue);

        IOException exception = assertThrows(IOException.class, () -> parser.parseJsonString(jsonContent));

        assertTrue(exception.getMessage().contains("frame_id=7"));
        assertTrue(exception.getMessage().contains("non-finite"));
        assertTrue(exception.getMessage().contains("\"timestamp\""));
    }

    @Test
    public void shouldRejectMissingIdTypeOrYWithoutDefaultingToZero() {
        JsonFrameParser parser = new JsonFrameParser();

        String missingId = """
            { "frames": [ { "frame_id": 2, "timestamp": 0.08, "entities": [
              { "type": "ball", "x": 10.0, "y": 20.0 }
            ] } ] }
            """;
        IOException idEx = assertThrows(IOException.class, () -> parser.parseJsonString(missingId));
        assertTrue(idEx.getMessage().contains("\"id\""));
        assertTrue(idEx.getMessage().contains("frame_id=2"));

        String missingType = """
            { "frames": [ { "frame_id": 2, "timestamp": 0.08, "entities": [
              { "id": 0, "x": 10.0, "y": 20.0 }
            ] } ] }
            """;
        IOException typeEx = assertThrows(IOException.class, () -> parser.parseJsonString(missingType));
        assertTrue(typeEx.getMessage().contains("\"type\""));

        String missingY = """
            { "frames": [ { "frame_id": 2, "timestamp": 0.08, "entities": [
              { "type": "ball", "id": 0, "x": 10.0 }
            ] } ] }
            """;
        IOException yEx = assertThrows(IOException.class, () -> parser.parseJsonString(missingY));
        assertTrue(yEx.getMessage().contains("\"y\""));
    }

    @Test
    public void shouldDiscardPixelCoordinatesInvalidTeamAndExtraBall() throws Exception {
        String jsonContent = """
            {
              "frames": [
                { "frame_id": 1, "timestamp": 0.04, "entities": [
                  { "type": "player", "id": 1, "x": 10.0, "y": 10.0, "team_id": 1 },
                  { "type": "player", "id": 2, "x": 960.0, "y": 540.0, "team_id": 2 },
                  { "type": "player", "id": 3, "x": 20.0, "y": 20.0, "team_id": 3 },
                  { "type": "ball", "id": 0, "x": 15.0, "y": 15.0 },
                  { "type": "ball", "id": 5, "x": 60.0, "y": 30.0 }
                ] }
              ]
            }
            """;
        JsonFrameParser parser = new JsonFrameParser();

        List<FrameData> frames = parser.parseJsonString(jsonContent);

        List<Entity> entities = frames.get(0).getEntities();
        assertEquals(2, entities.size());
        assertEquals(1, entities.get(0).getId());
        assertEquals(0, entities.get(1).getId());
    }

    @Test
    public void shouldDiscardInvalidTeamExtraBallAndDuplicateIdWhenLoadingAFile() throws IOException {
        Path file = tempDir.resolve("structure.json");
        Files.writeString(file, """
            {
              "frames": [
                { "frame_id": 1, "timestamp": 0.04, "entities": [
                  { "type": "player", "id": 1, "x": 10.0, "y": 10.0, "team_id": 1 },
                  { "type": "player", "id": 2, "x": 20.0, "y": 20.0, "team_id": 3 },
                  { "type": "ball", "id": 0, "x": 15.0, "y": 15.0 },
                  { "type": "ball", "id": 5, "x": 60.0, "y": 30.0 },
                  { "type": "referee", "id": 1, "x": 50.0, "y": 30.0 }
                ] }
              ]
            }
            """);
        JsonFrameParser parser = new JsonFrameParser();

        List<FrameData> frames = parser.loadFromFile(file);

        List<Entity> entities = frames.get(0).getEntities();
        assertEquals(2, entities.size());
        assertEquals(1, entities.get(0).getId());
        assertEquals(0, entities.get(1).getId());
    }

    @ParameterizedTest
    @ValueSource(strings = {
        """
        { "extra_root": true, "frames": [] }
        """,
        """
        { "frames": [ { "frame_id": 1, "timestamp": 0.04, "extra_frame": 1, "entities": [] } ] }
        """,
        """
        { "frames": [ { "frame_id": 1, "timestamp": 0.04, "entities": [
          { "type": "ball", "id": 0, "x": 10.0, "y": 20.0, "confidence": 0.9 }
        ] } ] }
        """
    })
    public void shouldRejectExtraFieldsConsistentlyAcrossStringAndFile(String jsonContent) throws IOException {
        JsonFrameParser parser = new JsonFrameParser();

        IOException stringEx = assertThrows(IOException.class, () -> parser.parseJsonString(jsonContent));
        assertInstanceOf(UnrecognizedPropertyException.class, stringEx.getCause());
        assertTrue(stringEx.getMessage().contains("unexpected field"));
        assertConciseMessage(stringEx.getMessage());

        Path file = tempDir.resolve("extra_field.json");
        Files.writeString(file, jsonContent, StandardCharsets.UTF_8);
        IOException fileEx = assertThrows(IOException.class, () -> parser.loadFromFile(file));
        assertInstanceOf(UnrecognizedPropertyException.class, fileEx.getCause());
        assertTrue(fileEx.getMessage().contains("unexpected field"));
        assertEquals(1, countOccurrences(fileEx.getMessage(), file.toString()));
        assertConciseMessage(fileEx.getMessage());
    }

    @Test
    public void shouldLogWarnAndIgnoreUnknownEntityTypesWithoutPollutingSanitizerCounters() throws Exception {
        Logger parserLogger = (Logger) LoggerFactory.getLogger(JsonFrameParser.class);
        Logger sanitizerLogger = (Logger) LoggerFactory.getLogger(CoordinateSanitizer.class);
        ListAppender<ILoggingEvent> parserAppender = new ListAppender<>();
        ListAppender<ILoggingEvent> sanitizerAppender = new ListAppender<>();
        parserAppender.start();
        sanitizerAppender.start();
        parserLogger.addAppender(parserAppender);
        sanitizerLogger.addAppender(sanitizerAppender);

        try {
            String jsonContent = """
                {
                  "frames": [
                    { "frame_id": 4, "timestamp": 0.16, "entities": [
                      { "type": "player", "id": 1, "x": 20.0, "y": 30.0, "team_id": 1 },
                      { "type": "coach", "id": 50, "x": 960.0, "y": 540.0 },
                      { "type": "ball", "id": 0, "x": 21.0, "y": 30.0 }
                    ] }
                  ]
                }
                """;
            JsonFrameParser parser = new JsonFrameParser();

            List<FrameData> frames = parser.parseJsonString(jsonContent);

            assertEquals(1, frames.size());
            List<Entity> entities = frames.get(0).getEntities();
            assertEquals(2, entities.size());
            assertEquals(1, entities.get(0).getId());
            assertEquals(0, entities.get(1).getId());

            boolean warnLogged = parserAppender.list.stream().anyMatch(event ->
                event.getLevel() == Level.WARN
                    && event.getFormattedMessage().contains("coach")
                    && event.getFormattedMessage().contains("4")
            );
            assertTrue(warnLogged, "Expected a WARN log mentioning the unknown entity type 'coach' and frame 4");

            boolean summaryClean = sanitizerAppender.list.stream().anyMatch(event ->
                event.getLevel() == Level.INFO
                    && event.getFormattedMessage().contains("2 entity readings checked, 0 clamped, 0 discarded")
            );
            assertTrue(summaryClean, "Unknown entity type should not increment CoordinateSanitizer counters");

            boolean alertLogged = sanitizerAppender.list.stream().anyMatch(event ->
                event.getLevel() == Level.WARN && event.getFormattedMessage().contains("ALERT")
            );
            assertFalse(alertLogged, "Unknown entity with out-of-range coordinates must not trigger calibration ALERT");
        } finally {
            parserLogger.detachAppender(parserAppender);
            sanitizerLogger.detachAppender(sanitizerAppender);
            parserAppender.stop();
            sanitizerAppender.stop();
        }
    }

    @Test
    public void shouldAcceptToleratedDataShapesSupportedOnMain() throws Exception {
        String jsonContent = """
            {
              "frames": [
                {
                  "frame_id": 1,
                  "timestamp": 0.033,
                  "entities": [
                    { "type": "PLAYER", "id": 7, "x": 10.0, "y": 20.0, "team_id": 1 },
                    { "type": "Ball", "id": 0, "x": 11.0, "y": 20.0, "team_id": 1 },
                    { "type": "Referee", "id": 1000, "x": 50.0, "y": 34.0, "team_id": null }
                  ]
                },
                {
                  "frame_id": 2,
                  "timestamp": 0.067,
                  "entities": []
                },
                {
                  "frame_id": 3,
                  "timestamp": 0.100
                }
              ]
            }
            """;
        JsonFrameParser parser = new JsonFrameParser();

        List<FrameData> frames = parser.parseJsonString(jsonContent);

        assertEquals(3, frames.size());
        assertEquals(3, frames.get(0).getEntities().size());
        assertInstanceOf(Player.class, frames.get(0).getEntities().get(0));
        assertInstanceOf(Ball.class, frames.get(0).getEntities().get(1));
        assertInstanceOf(Referee.class, frames.get(0).getEntities().get(2));
        assertEquals(0, frames.get(1).getEntities().size());
        assertEquals(0, frames.get(2).getEntities().size());
    }

    @Test
    public void shouldAcceptEmptyFramesArray() throws Exception {
        JsonFrameParser parser = new JsonFrameParser();

        List<FrameData> frames = parser.parseJsonString("{ \"frames\": [] }");

        assertTrue(frames.isEmpty());
    }

    @Test
    public void shouldRejectNullFrameOrNullEntityElementWithClearPositionAndFrameId() {
        JsonFrameParser parser = new JsonFrameParser();

        IOException nullFrameEx = assertThrows(
            IOException.class,
            () -> parser.parseJsonString("{ \"frames\": [ null ] }")
        );
        assertTrue(nullFrameEx.getMessage().contains("position 1"));
        assertFalse(nullFrameEx.getMessage().contains("frame_id="));

        IOException nullEntityEx = assertThrows(
            IOException.class,
            () -> parser.parseJsonString("{ \"frames\": [ { \"frame_id\": 5, \"timestamp\": 0.2, \"entities\": [ null ] } ] }")
        );
        assertTrue(nullEntityEx.getMessage().contains("position 1"));
        assertTrue(nullEntityEx.getMessage().contains("frame_id=5"));
    }

    @Test
    public void shouldSanitizeAndTruncateUnknownEntityTypeWarnings() throws Exception {
        Logger parserLogger = (Logger) LoggerFactory.getLogger(JsonFrameParser.class);
        ListAppender<ILoggingEvent> appender = new ListAppender<>();
        appender.start();
        parserLogger.addAppender(appender);

        try {
            String longType = "x".repeat(200);
            String jsonContent = """
                {
                  "frames": [
                    { "frame_id": 1, "timestamp": 0.04, "entities": [
                      { "type": "bad\\n2099-01-01 ERROR FORGED\\r\\t\\u001b[31m", "id": 1, "x": 10.0, "y": 20.0 },
                      { "type": "%s", "id": 2, "x": 10.0, "y": 20.0 }
                    ] }
                  ]
                }
                """.formatted(longType);
            JsonFrameParser parser = new JsonFrameParser();

            List<FrameData> frames = parser.parseUpload(new ByteArrayInputStream(jsonContent.getBytes(StandardCharsets.UTF_8)));

            assertEquals(1, frames.size());
            assertTrue(frames.get(0).getEntities().isEmpty());

            List<String> warnings = appender.list.stream()
                .filter(event -> event.getLevel() == Level.WARN)
                .map(ILoggingEvent::getFormattedMessage)
                .toList();
            assertEquals(2, warnings.size());

            String forgedWarning = warnings.get(0);
            assertFalse(forgedWarning.contains("\n"));
            assertFalse(forgedWarning.contains("\r"));
            assertFalse(forgedWarning.contains("\t"));
            assertFalse(forgedWarning.contains("\u001b"));
            assertTrue(forgedWarning.contains("bad\\n2099-01-01 ERROR FORGED"));

            String truncatedWarning = warnings.get(1);
            assertTrue(truncatedWarning.contains("..."));
            assertFalse(truncatedWarning.contains("x".repeat(100)));
        } finally {
            parserLogger.detachAppender(appender);
            appender.stop();
        }
    }

    @Test
    public void shouldCapUnknownEntityTypeWarningsPerParse() throws Exception {
        Logger parserLogger = (Logger) LoggerFactory.getLogger(JsonFrameParser.class);
        ListAppender<ILoggingEvent> appender = new ListAppender<>();
        appender.start();
        parserLogger.addAppender(appender);

        try {
            StringBuilder entities = new StringBuilder();
            for (int i = 1; i <= 25; i++) {
                if (i > 1) {
                    entities.append(',');
                }
                entities.append("""
                    {"type":"unknown_%d","id":%d,"x":10.0,"y":20.0}
                    """.formatted(i, i).trim());
            }
            String jsonContent = "{\"frames\":[{\"frame_id\":1,\"timestamp\":0.04,\"entities\":[" + entities + "]}]}";
            JsonFrameParser parser = new JsonFrameParser();

            List<FrameData> frames = parser.parseUpload(new ByteArrayInputStream(jsonContent.getBytes(StandardCharsets.UTF_8)));

            assertEquals(1, frames.size());
            assertTrue(frames.get(0).getEntities().isEmpty());

            List<String> firstParseWarnings = appender.list.stream()
                .filter(event -> event.getLevel() == Level.WARN)
                .map(ILoggingEvent::getFormattedMessage)
                .toList();
            assertEquals(11, firstParseWarnings.size(), "Expected 10 detailed warnings plus 1 aggregated summary");
            assertTrue(firstParseWarnings.get(10).contains("25"));
            assertTrue(firstParseWarnings.get(10).contains("15"));

            appender.list.clear();
            String secondJson = """
                {"frames":[{"frame_id":1,"timestamp":0.04,"entities":[
                  {"type":"camera","id":1,"x":10.0,"y":20.0},
                  {"type":"drone","id":2,"x":10.0,"y":20.0}
                ]}]}
                """;
            parser.parseUpload(new ByteArrayInputStream(secondJson.getBytes(StandardCharsets.UTF_8)));

            long secondParseWarnings = appender.list.stream()
                .filter(event -> event.getLevel() == Level.WARN)
                .count();
            assertEquals(2, secondParseWarnings, "Unknown-type warning counter must reset on each parse");
        } finally {
            parserLogger.detachAppender(appender);
            appender.stop();
        }
    }

    @Test
    public void shouldDifferentiateInvalidTrackingDataFromInternalIoErrorsInParseUpload() {
        JsonFrameParser parser = new JsonFrameParser();

        InvalidTrackingDataException missingTimestamp = assertThrows(
            InvalidTrackingDataException.class,
            () -> parser.parseUpload(new ByteArrayInputStream("{\"frames\":[{\"frame_id\":1}]}".getBytes(StandardCharsets.UTF_8)))
        );
        assertTrue(missingTimestamp.getMessage().contains("\"timestamp\""));

        InvalidTrackingDataException badUtf8 = assertThrows(
            InvalidTrackingDataException.class,
            () -> parser.parseUpload(new ByteArrayInputStream(new byte[] {'{', (byte) 0xFF, (byte) 0xFE, '}'}))
        );
        assertConciseMessage(badUtf8.getMessage());

        InvalidTrackingDataException forgedField = assertThrows(
            InvalidTrackingDataException.class,
            () -> parser.parseUpload(new ByteArrayInputStream("{\"bad\\nfield\":1,\"frames\":[]}".getBytes(StandardCharsets.UTF_8)))
        );
        assertConciseMessage(forgedField.getMessage());
        assertTrue(forgedField.getMessage().contains("bad\\nfield"));

        InputStream failingImmediately = new InputStream() {
            @Override
            public int read() throws IOException {
                throw new IOException("simulated disk failure");
            }
        };
        IOException immediateIoEx = assertThrows(IOException.class, () -> parser.parseUpload(failingImmediately));
        assertFalse(immediateIoEx instanceof InvalidTrackingDataException,
            "Stream read failure must remain a plain IOException, not InvalidTrackingDataException");

        byte[] prefix = "{\"frames\":[".getBytes(StandardCharsets.UTF_8);
        InputStream failingMidStream = new InputStream() {
            private int offset = 0;

            @Override
            public int read() throws IOException {
                if (offset < prefix.length) {
                    return prefix[offset++] & 0xFF;
                }
                throw new IOException("simulated mid-stream disk failure");
            }
        };
        IOException midStreamIoEx = assertThrows(IOException.class, () -> parser.parseUpload(failingMidStream));
        assertFalse(midStreamIoEx instanceof InvalidTrackingDataException,
            "Mid-stream I/O failure must remain a plain IOException, not InvalidTrackingDataException");
    }

    @Test
    void rejectsDuplicateRootFramesEvenWhenBothArraysAreValid() {
        String json = """
            {"frames": [], "frames": [{"frame_id": 1, "timestamp": 0.04}]}
            """;
        var failure = assertThrows(InvalidTrackingDataException.class,
            () -> new JsonFrameParser().parseUpload(new ByteArrayInputStream(json.getBytes(StandardCharsets.UTF_8))));

        assertTrue(failure.getMessage().contains("duplicate \"frames\" field"), failure::getMessage);
    }

    @Test
    void reportsTheFirstFatalErrorEncounteredAcrossFrames() {
        JsonFrameParser parser = new JsonFrameParser();
        String missingTimestamp = """
            {"frame_id": 1}
            """;
        String unexpectedField = """
            {"frame_id": 2, "timestamp": 0.08, "unexpected": true}
            """;
        String missingFirst = "{\"frames\": [" + missingTimestamp + ", " + unexpectedField + "]}";
        String unexpectedFirst = "{\"frames\": [" + unexpectedField + ", " + missingTimestamp + "]}";

        var missingTimestampFailure = assertThrows(InvalidTrackingDataException.class,
            () -> parser.parseUpload(new ByteArrayInputStream(missingFirst.getBytes(StandardCharsets.UTF_8))));
        var unexpectedFieldFailure = assertThrows(InvalidTrackingDataException.class,
            () -> parser.parseUpload(new ByteArrayInputStream(unexpectedFirst.getBytes(StandardCharsets.UTF_8))));

        assertTrue(missingTimestampFailure.getMessage().contains("missing the required field \"timestamp\""),
            missingTimestampFailure::getMessage);
        assertTrue(unexpectedFieldFailure.getMessage().contains("unexpected"), unexpectedFieldFailure::getMessage);
        assertInstanceOf(UnrecognizedPropertyException.class, unexpectedFieldFailure.getCause());
    }

    @Test
    void validatesEachFrameBeforeReadingTheRestOfTheUpload() {
        // Only a header that already identifies the version allows failing early (TA-199): without
        // schema_version ahead of frames, the whole root must be probed before choosing the reader.
        byte[] prefix = ("{\"schema_version\":2,\"match_info\":{\"video_name\":\"a.mp4\",\"frame_rate\":30,"
                + "\"resolution\":{\"width\":1,\"height\":1}},\"frames\":[{\"frame_id\":1},")
                .getBytes(StandardCharsets.UTF_8);
        InputStream input = new InputStream() {
            private int offset;

            @Override
            public int read() {
                if (offset == prefix.length) {
                    throw new AssertionError("The parser should reject frame 1 before reading the next frame");
                }
                return prefix[offset++] & 0xFF;
            }

            @Override
            public int read(byte[] bytes, int start, int length) {
                int count = Math.min(length, prefix.length - offset);
                if (count == 0) {
                    throw new AssertionError("The parser should reject frame 1 before reading the next frame");
                }
                System.arraycopy(prefix, offset, bytes, start, count);
                offset += count;
                return count;
            }
        };

        var failure = assertThrows(InvalidTrackingDataException.class, () -> new JsonFrameParser().parseUpload(input));
        assertTrue(failure.getMessage().contains("\"timestamp\""), failure::getMessage);
    }

    private static void writeJarEntry(JarOutputStream jos, String name, String content) throws IOException {
        jos.putNextEntry(new JarEntry(name));
        jos.write(content.getBytes(StandardCharsets.UTF_8));
        jos.closeEntry();
    }

    private static void assertConciseMessage(String message) {
        assertFalse(message.contains("\n"), "Error message should be single-line: " + message);
        assertFalse(message.contains("\r"), "Error message should be single-line: " + message);
        assertFalse(message.contains("com.taticanalytics"),
            "Error message must not expose internal package names: " + message);
        assertFalse(message.contains("reference chain"),
            "Error message must not dump Jackson reference chains: " + message);
        assertFalse(message.contains("BufferedInputStream"),
            "Error message must not expose stream implementation details: " + message);
    }

    private static int countOccurrences(String text, String needle) {
        int count = 0;
        int index = 0;
        while ((index = text.indexOf(needle, index)) >= 0) {
            count++;
            index += needle.length();
        }
        return count;
    }

    private static void assertSameFrames(List<FrameData> expected, List<FrameData> actual) {
        assertEquals(expected.size(), actual.size());
        for (int i = 0; i < expected.size(); i++) {
            FrameData expFrame = expected.get(i);
            FrameData actFrame = actual.get(i);
            assertEquals(expFrame.getFrameId(), actFrame.getFrameId());
            assertEquals(expFrame.getTimestamp(), actFrame.getTimestamp(), 0.000001);
            assertEquals(expFrame.getEntities().size(), actFrame.getEntities().size());

            for (int j = 0; j < expFrame.getEntities().size(); j++) {
                Entity expEntity = expFrame.getEntities().get(j);
                Entity actEntity = actFrame.getEntities().get(j);
                assertEquals(expEntity.getClass(), actEntity.getClass());
                assertEquals(expEntity.getId(), actEntity.getId());
                assertEquals(expEntity.getX(), actEntity.getX(), 0.000001);
                assertEquals(expEntity.getY(), actEntity.getY(), 0.000001);
                if (expEntity instanceof Player expPlayer && actEntity instanceof Player actPlayer) {
                    assertEquals(expPlayer.getTeamId(), actPlayer.getTeamId());
                }
            }
        }
    }
}
