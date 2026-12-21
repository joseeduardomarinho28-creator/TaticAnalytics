package com.taticanalytics.frontend.client;

import static com.taticanalytics.frontend.text.UiText.text;
import static com.taticanalytics.frontend.client.UploadValidationException.Kind.FILE_CHANGED;
import static com.taticanalytics.frontend.client.UploadValidationException.Kind.FILE_TOO_LARGE;
import static com.taticanalytics.frontend.client.UploadValidationException.Kind.INVALID_FILE;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertInstanceOf;
import static org.junit.jupiter.api.Assertions.assertThrows;

import java.io.IOException;
import java.io.OutputStream;
import java.io.RandomAccessFile;
import java.nio.file.Files;
import java.nio.file.NoSuchFileException;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.nio.file.attribute.FileTime;
import java.util.Arrays;

import com.taticanalytics.frontend.client.TrackingFileValidator.ValidatedFile;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;

@Timeout(15)
class TrackingFileValidatorTest {
    @TempDir
    Path directory;

    @Test
    void acceptsValidTrackingEnvelopeWithCaseInsensitiveExtension() throws Exception {
        Path file = write("partida 01.JSON", "{\"match_info\":{\"video_name\":\"partida ç\"},\"frames\":[]}");

        ValidatedFile validated = TrackingFileValidator.validate(file);

        assertEquals(file, validated.path());
        assertEquals(Files.size(file), validated.size());
        TrackingFileValidator.verifyUnchanged(validated);
    }

    @ParameterizedTest
    @ValueSource(strings = {"", "[]", "null", "{\"nested\":{\"frames\":[]}}", "{\"frames\":{}}",
            "{\"frames\":[}", "{\"frames\":[]} {}", "{\"frames\":[\"\\q\"]}"})
    void rejectsInvalidJsonLocally(String json) throws IOException {
        Path file = write("tracking.json", json);

        var error = assertThrows(UploadValidationException.class, () -> TrackingFileValidator.validate(file));

        assertEquals(INVALID_FILE, error.getKind());
    }

    @Test
    void rejectsInvalidExtensionAndUnreadablePathsLocally() throws IOException {
        assertInvalid(null);
        assertInvalid(write("tracking.txt", "{\"frames\":[]}"));
        assertInvalid(directory.resolve("missing.json"));
        assertInvalid(Files.createDirectory(directory.resolve("folder.json")));
    }

    @Test
    void defaultLimitMatchesJavaCore() {
        assertEquals(671_088_640L, TrackingFileValidator.MAX_FILE_BYTES);
    }

    @Test
    void rejectsOneByteOverDefaultLimitBeforeParsing() throws IOException {
        Path file = fileOfSize("too-large.json", TrackingFileValidator.MAX_FILE_BYTES + 1);

        var error = assertThrows(UploadValidationException.class, () -> TrackingFileValidator.validate(file));

        assertEquals(FILE_TOO_LARGE, error.getKind());
        assertEquals(text("upload.file.tooLarge"), error.getMessage());
    }

    @Test
    void sizeCheckAllowsFileExactlyAtDefaultLimit() throws IOException {
        // The unwritten content is not JSON, so reaching the parser proves the size was accepted.
        Path file = fileOfSize("exact.json", TrackingFileValidator.MAX_FILE_BYTES);

        var error = assertThrows(UploadValidationException.class, () -> TrackingFileValidator.validate(file));

        assertEquals(INVALID_FILE, error.getKind());
    }

    @Test
    void limitIsInclusive() throws Exception {
        Path file = write("tracking.json", "{\"frames\":[]}");
        long size = Files.size(file);

        assertEquals(size, TrackingFileValidator.validate(file, size).size());
        var error = assertThrows(UploadValidationException.class,
                () -> TrackingFileValidator.validate(file, size - 1));
        assertEquals(FILE_TOO_LARGE, error.getKind());
    }

    @Test
    void throwsInterruptedExceptionWhenAlreadyInterrupted() throws IOException {
        Path file = write("tracking.json", "{\"frames\":[]}");
        Thread.currentThread().interrupt();
        try {
            assertThrows(InterruptedException.class, () -> TrackingFileValidator.validate(file));
            assertFalse(Thread.currentThread().isInterrupted());
        } finally {
            Thread.interrupted();
        }
    }

    @Test
    void detectsSizeChangeMtimeChangeAndDeletionBeforeSending() throws Exception {
        Path file = write("tracking.json", "{\"frames\":[]}   ");
        ValidatedFile validated = TrackingFileValidator.validate(file);

        Files.setLastModifiedTime(file, FileTime.from(validated.lastModifiedTime().toInstant().plusSeconds(5)));
        var mtimeError = assertThrows(UploadValidationException.class,
                () -> TrackingFileValidator.verifyUnchanged(validated));
        assertEquals(FILE_CHANGED, mtimeError.getKind());

        Files.writeString(file, "{\"frames\":[]}     ");
        var sizeError = assertThrows(UploadValidationException.class,
                () -> TrackingFileValidator.verifyUnchanged(validated));
        assertEquals(FILE_CHANGED, sizeError.getKind());

        Files.delete(file);
        var deletedError = assertThrows(UploadValidationException.class,
                () -> TrackingFileValidator.verifyUnchanged(validated));
        assertEquals(FILE_CHANGED, deletedError.getKind());
        assertInstanceOf(NoSuchFileException.class, deletedError.getCause());
        assertEquals(text("upload.file.removedOrChanged"), deletedError.getMessage());
    }

    @Test
    void acceptsValidTrackingV2Envelope() throws Exception {
        String v2Json = """
                {
                  "schema_version": 2,
                  "match_info": {
                    "video_name": "synthetic_clip.mp4",
                    "frame_rate": 30,
                    "resolution": { "width": 1920, "height": 1080 },
                    "calibration_file": "calibration.json"
                  },
                  "segments": [
                    { "start_frame": 1, "end_frame": 1, "usable": true, "reason": null }
                  ],
                  "frames": [
                    {
                      "frame_id": 1,
                      "timestamp": 0.033,
                      "calibration": { "source": "keyframe", "disagreement_metres": null },
                      "entities": [
                        { "id": 0, "type": "ball", "team_id": null, "x": 52.5, "y": 34.0, "confidence": 0.812, "clamped": false }
                      ]
                    }
                  ]
                }
                """;
        Path file = write("tracking-v2.json", v2Json);

        ValidatedFile validated = TrackingFileValidator.validate(file);

        assertEquals(file, validated.path());
        assertEquals(Files.size(file), validated.size());
    }

    @Test
    void rejectsTrackingV2WithoutFramesArrayClearly() throws IOException {
        Path file = write("tracking-v2-invalid.json", "{\"schema_version\":2,\"match_info\":{}}");

        var error = assertThrows(UploadValidationException.class, () -> TrackingFileValidator.validate(file));

        assertEquals(INVALID_FILE, error.getKind());
        assertEquals(text("upload.file.frames"), error.getMessage());
    }

    @Test
    void preservesInvalidJsonCause() throws IOException {
        Path file = write("malformed.json", "{\"frames\":[}");

        var error = assertThrows(UploadValidationException.class, () -> TrackingFileValidator.validate(file));

        assertEquals(INVALID_FILE, error.getKind());
        assertInstanceOf(IOException.class, error.getCause());
    }

    static void pad(Path file, long targetSize) throws IOException {
        long remaining = targetSize - Files.size(file);
        byte[] spaces = new byte[8192];
        Arrays.fill(spaces, (byte) ' ');
        try (OutputStream out = Files.newOutputStream(file, StandardOpenOption.APPEND)) {
            while (remaining > 0) {
                int count = (int) Math.min(remaining, spaces.length);
                out.write(spaces, 0, count);
                remaining -= count;
            }
        }
    }

    private Path fileOfSize(String filename, long size) throws IOException {
        Path file = write(filename, "");
        try (var sized = new RandomAccessFile(file.toFile(), "rw")) {
            sized.setLength(size);
        }
        return file;
    }

    private void assertInvalid(Path file) {
        var error = assertThrows(UploadValidationException.class, () -> TrackingFileValidator.validate(file));
        assertEquals(INVALID_FILE, error.getKind());
    }

    private Path write(String filename, String content) throws IOException {
        return Files.writeString(directory.resolve(filename), content);
    }
}
