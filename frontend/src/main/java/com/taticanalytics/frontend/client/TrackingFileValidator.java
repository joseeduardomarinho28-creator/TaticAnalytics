package com.taticanalytics.frontend.client;

import static com.taticanalytics.frontend.text.UiText.text;
import static com.taticanalytics.frontend.client.UploadValidationException.Kind.FILE_CHANGED;
import static com.taticanalytics.frontend.client.UploadValidationException.Kind.FILE_TOO_LARGE;
import static com.taticanalytics.frontend.client.UploadValidationException.Kind.INVALID_FILE;

import java.io.IOException;
import java.io.InputStream;
import java.nio.file.Files;
import java.nio.file.NoSuchFileException;
import java.nio.file.Path;
import java.nio.file.attribute.BasicFileAttributes;
import java.nio.file.attribute.FileTime;
import java.util.Locale;

import com.fasterxml.jackson.core.JsonFactory;
import com.fasterxml.jackson.core.JsonParser;
import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.core.JsonToken;

public final class TrackingFileValidator {
    // Java Core's default per-file limit (spring.servlet.multipart.max-file-size=640MB); inclusive.
    static final long MAX_FILE_BYTES = 640L * 1024 * 1024;
    private static final JsonFactory JSON = new JsonFactory();

    private TrackingFileValidator() {
    }

    static ValidatedFile validate(Path file) throws InterruptedException {
        return validate(file, MAX_FILE_BYTES);
    }

    static ValidatedFile validate(Path file, long maxBytes) throws InterruptedException {
        checkInterrupted();
        if (file == null || file.getFileName() == null
                || !file.getFileName().toString().toLowerCase(Locale.ROOT).endsWith(".json")) {
            throw invalidFile(text("upload.file.extension"), null);
        }

        try {
            BasicFileAttributes original = Files.readAttributes(file, BasicFileAttributes.class);
            if (!original.isRegularFile()) {
                throw invalidFile(text("upload.file.regular"), null);
            }
            checkSize(original.size(), maxBytes);
            validateTrackingJson(file);

            BasicFileAttributes current = Files.readAttributes(file, BasicFileAttributes.class);
            long size = current.size();
            checkSize(size, maxBytes);
            if (!current.isRegularFile() || original.size() != size
                    || !original.lastModifiedTime().equals(current.lastModifiedTime())) {
                throw fileChanged(text("upload.file.changedDuringValidation"), null);
            }
            checkInterrupted();
            return new ValidatedFile(file, size, current.lastModifiedTime());
        } catch (JsonProcessingException ex) {
            checkInterrupted();
            throw invalidFile(text("upload.file.invalidJson"), ex);
        } catch (IOException | SecurityException ex) {
            checkInterrupted();
            throw invalidFile(text("upload.file.readSelection"), ex);
        }
    }

    static void verifyUnchanged(ValidatedFile expected) {
        try {
            BasicFileAttributes current = Files.readAttributes(expected.path(), BasicFileAttributes.class);
            if (!current.isRegularFile() || current.size() != expected.size()
                    || !current.lastModifiedTime().equals(expected.lastModifiedTime())) {
                throw fileChanged(text("upload.file.changedBeforeSend"), null);
            }
        } catch (NoSuchFileException ex) {
            throw fileChanged(text("upload.file.removedOrChanged"), ex);
        } catch (IOException | SecurityException ex) {
            throw invalidFile(text("upload.file.readDuringSend"), ex);
        }
    }

    private static void validateTrackingJson(Path file) throws IOException, InterruptedException {
        // Scan the JSON syntax and root envelope. The Core validates frame and entity data.
        try (InputStream input = Files.newInputStream(file); JsonParser parser = JSON.createParser(input)) {
            if (parser.nextToken() == JsonToken.START_OBJECT) {
                boolean foundFrames = false;
                JsonToken token;
                while ((token = parser.nextToken()) != null) {
                    checkInterrupted();
                    if (token == JsonToken.END_OBJECT && parser.getParsingContext().inRoot()) {
                        if (foundFrames && parser.nextToken() == null) {
                            return;
                        }
                        break;
                    }
                    if (token == JsonToken.FIELD_NAME && parser.getParsingContext().getParent().inRoot()
                            && "frames".equals(parser.currentName())) {
                        if (parser.nextToken() != JsonToken.START_ARRAY) {
                            break;
                        }
                        foundFrames = true;
                    } else if (token == JsonToken.VALUE_STRING) {
                        parser.finishToken();
                    }
                }
            }
        }
        throw invalidFile(text("upload.file.frames"), null);
    }

    /** Shared inclusive tracking limit for local readers and uploads. */
    public static void checkSize(long size) {
        checkSize(size, MAX_FILE_BYTES);
    }

    private static void checkSize(long size, long maxBytes) {
        if (size > maxBytes) {
            throw new UploadValidationException(FILE_TOO_LARGE, text("upload.file.tooLarge"), null);
        }
    }

    private static void checkInterrupted() throws InterruptedException {
        if (Thread.interrupted()) {
            throw new InterruptedException();
        }
    }

    private static UploadValidationException invalidFile(String message, Throwable cause) {
        return new UploadValidationException(INVALID_FILE, message, cause);
    }

    private static UploadValidationException fileChanged(String message, Throwable cause) {
        return new UploadValidationException(FILE_CHANGED, message, cause);
    }

    record ValidatedFile(Path path, long size, FileTime lastModifiedTime) {
    }
}
