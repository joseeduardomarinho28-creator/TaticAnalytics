package com.taticanalytics.io;

// LIBRARY:
// Jackson core tools for converting JSON into Java objects.
import com.fasterxml.jackson.core.JsonLocation;
import com.fasterxml.jackson.core.JsonParseException;
import com.fasterxml.jackson.core.JsonParser;
import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.core.JsonToken;
import com.fasterxml.jackson.databind.DeserializationFeature;
import com.fasterxml.jackson.databind.JsonMappingException;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.ObjectReader;
import com.fasterxml.jackson.databind.exc.InvalidFormatException;
import com.fasterxml.jackson.databind.exc.MismatchedInputException;
import com.fasterxml.jackson.databind.exc.UnrecognizedPropertyException;

import java.io.CharConversionException;
import java.io.FileNotFoundException;
import java.io.IOException;
import java.io.InputStream;
import java.net.JarURLConnection;
import java.net.URL;
import java.net.URLConnection;
import java.nio.charset.CharacterCodingException;
import java.nio.file.AccessDeniedException;
import java.nio.file.Files;
import java.nio.file.NoSuchFileException;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Collection;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Optional;
import java.util.Set;
import java.util.function.DoubleConsumer;
import java.util.jar.JarEntry;
import java.util.jar.JarFile;

// Domain model imports (The "Smart" objects with behavior)
import com.taticanalytics.model.Ball;
import com.taticanalytics.model.Entity;
import com.taticanalytics.model.FrameData;
import com.taticanalytics.model.Player;
import com.taticanalytics.model.Referee;
import com.taticanalytics.util.LogSanitizer;
import com.taticanalytics.validation.CoordinateSanitizer;
import com.taticanalytics.validation.FrameIntegrityChecker;

// DTO imports (The "Dumb" objects that just carry data)
import com.taticanalytics.io.dto.EntityDTO;
import com.taticanalytics.io.dto.FrameDataDTO;
import com.taticanalytics.io.dto.TrackingFileDTO;

// LIBRARY: SLF4J (Simple Logging Facade for Java)
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

// LIBRARY: Spring Framework
// `@Component` tells Spring: "Please create and manage a single instance of this class (a Singleton).
// Whenever another class needs a JsonFrameParser, inject this instance automatically."
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.core.io.ClassPathResource;
import org.springframework.stereotype.Component;

// PURPOSE (TA-80):
// Single unified tracking JSON reader used by both the REST API (`AnalyticsController`) and the
// standalone console entry point (`Main`), as well as Java callers reading from disk or raw strings.
// Jackson reads one frame DTO at a time. Validation maps it to domain objects before the
// parser advances to the next frame.
//
// LOGGING BOUNDARY:
// This parser logs entity-level warnings (such as unknown entity types) and debug/summary lines,
// but does NOT log ERROR on load failures. Callers at application boundaries (`Main`,
// `GlobalExceptionHandler`) own failure logging so errors are never logged twice.
@Component
public class JsonFrameParser {

    public static final String INFERENCE_PROPERTY = "taticanalytics.game-status.inference-enabled";

    private static final Logger logger = LoggerFactory.getLogger(JsonFrameParser.class);

    // Bound detailed unknown-type warnings per parse to match CoordinateSanitizer and FrameIntegrityChecker.
    private static final int MAX_DETAILED_UNKNOWN_TYPE_WARNINGS = 10;
    private static final int MAX_LOGGED_TYPE_LENGTH = 64;
    private static final int MAX_ERROR_FIELD_LENGTH = 64;
    private static final int MAX_ERROR_PATH_LENGTH = 128;

    // CLASSPATH CONCEPT (TA-70): the name of the bundled sample, RELATIVE TO `src/main/resources`.
    // Maven copies that folder to the root of the classpath, so there is no "src/main/resources/" prefix.
    private static final String SAMPLE_RESOURCE = "tracking_sample.json";

    // The Jackson engine that does the heavy lifting of reading JSON.
    // ObjectMapper is thread-safe after configuration, so a single final instance is reused.
    private final ObjectMapper objectMapper;
    private final ObjectReader frameReader;
    private final boolean gameStatusInferenceEnabled;

    public JsonFrameParser() {
        this(false);
    }

    @Autowired
    public JsonFrameParser(@Value("${" + INFERENCE_PROPERTY + ":false}") boolean gameStatusInferenceEnabled) {
        this.gameStatusInferenceEnabled = gameStatusInferenceEnabled;
        this.objectMapper = new ObjectMapper();
        // TA-50 / v1 contract: reject unexpected extra fields at root, frame, and entity levels.
        this.objectMapper.configure(DeserializationFeature.FAIL_ON_UNKNOWN_PROPERTIES, true);
        this.frameReader = objectMapper.readerFor(FrameDataDTO.class);
    }

    /** Parses a complete uploaded tracking document through the same validation as the sample. */
    public List<FrameData> parseUpload(InputStream inputStream) throws IOException {
        return parseInputStream(inputStream, "Failed to parse uploaded tracking JSON", null, true);
    }

    public List<FrameData> parseUpload(InputStream inputStream, DoubleConsumer frameRate) throws IOException {
        return parseInputStream(inputStream, "Failed to parse uploaded tracking JSON", null, true, true, frameRate);
    }

    /** Applies upload validation while retaining at most one mapped frame. */
    public void validateUpload(InputStream inputStream) throws IOException {
        parseInputStream(inputStream, "Failed to parse uploaded tracking JSON", null, true, false);
    }

    // PURPOSE:
    // Convenience method used by the console app and the controller layer. It reads the bundled
    // `tracking_sample.json` from the classpath so callers don't need to manage file paths.
    public List<FrameData> loadSampleData() throws IOException {
        return loadFromClasspath(SAMPLE_RESOURCE);
    }

    // PURPOSE (TA-70 / TA-80):
    // Reads a tracking JSON resource bundled on the classpath and parses it through the unified pipeline.
    // Works both inside Spring Boot (exploded classpath or packaged JAR) and from plain Java (`Main`).
    public List<FrameData> loadFromClasspath(String resourceName) throws IOException {
        if (resourceName == null || resourceName.isBlank()) {
            throw new IOException("Tracking resource name must not be null or blank");
        }

        ClassPathResource resource = new ClassPathResource(resourceName);
        if (!resource.exists()) {
            throw new FileNotFoundException("Tracking resource not found on the classpath: " + resourceName);
        }
        if (isClasspathDirectory(resource, resourceName)) {
            throw new IOException("Tracking resource on the classpath is a directory: " + resourceName);
        }

        String sourcePrefix = "Failed to load tracking data from classpath resource '" + resourceName + "'";
        try (InputStream inputStream = openClasspathStream(resource, resourceName)) {
            return parseInputStream(inputStream, sourcePrefix, resourceName, false);
        }
    }

    // PURPOSE (TA-80):
    // Loads tracking data from an explicit file on disk (`Path`) through the unified pipeline.
    // Preserves the source path in concise error messages without duplication and chains causes.
    public List<FrameData> loadFromFile(Path filePath) throws IOException {
        if (filePath == null || filePath.toString().isBlank()) {
            throw new IOException("Tracking file path must not be null or blank");
        }
        if (Files.isDirectory(filePath)) {
            throw new IOException("Tracking file path is a directory: " + filePath);
        }

        String sourcePrefix = "Failed to load tracking data from " + filePath;
        try (InputStream inputStream = openFileStream(filePath)) {
            return parseInputStream(inputStream, sourcePrefix, filePath.toString(), false);
        }
    }

    // PURPOSE (TA-106 / TA-80):
    // Parses a raw JSON string matching the v1 tracking contract root object:
    //   { "match_info": {...}, "frames": [ ... ] }
    // A bare root-level array is intentionally rejected so there is one contract shape.
    public List<FrameData> parseJsonString(String jsonContent) throws IOException {
        if (jsonContent == null || jsonContent.isBlank()) {
            throw new InvalidTrackingDataException("Tracking JSON content must not be null or blank");
        }

        try (JsonParser json = objectMapper.createParser(jsonContent)) {
            return readFrames(json, false);
        } catch (JsonProcessingException e) {
            throw new InvalidTrackingDataException("Invalid tracking JSON: " + formatJacksonError(e), e);
        }
    }

    private InputStream openFileStream(Path filePath) throws IOException {
        try {
            return Files.newInputStream(filePath);
        } catch (NoSuchFileException e) {
            FileNotFoundException fnfe = new FileNotFoundException("Tracking file not found: " + filePath);
            fnfe.initCause(e);
            throw fnfe;
        } catch (AccessDeniedException e) {
            throw new IOException("Access denied reading tracking file: " + filePath, e);
        } catch (IOException e) {
            throw new IOException(
                "Failed to open tracking file " + filePath + formatIoReason(e, filePath.toString()),
                e
            );
        }
    }

    private InputStream openClasspathStream(ClassPathResource resource, String resourceName) throws IOException {
        try {
            return resource.getInputStream();
        } catch (FileNotFoundException e) {
            FileNotFoundException fnfe = new FileNotFoundException(
                "Tracking resource not found on the classpath: " + resourceName
            );
            fnfe.initCause(e);
            throw fnfe;
        } catch (IOException e) {
            throw new IOException(
                "Failed to open classpath resource '" + resourceName + "'" + formatIoReason(e, resourceName),
                e
            );
        }
    }

    private List<FrameData> parseInputStream(InputStream inputStream, String sourcePrefix, String sourceToken,
                                             boolean requireEndOfInput) throws IOException {
        return parseInputStream(inputStream, sourcePrefix, sourceToken, requireEndOfInput, true);
    }

    private List<FrameData> parseInputStream(InputStream inputStream, String sourcePrefix, String sourceToken,
                                             boolean requireEndOfInput, boolean retainFrames) throws IOException {
        return parseInputStream(inputStream, sourcePrefix, sourceToken, requireEndOfInput, retainFrames, null);
    }

    private List<FrameData> parseInputStream(InputStream inputStream, String sourcePrefix, String sourceToken,
                                             boolean requireEndOfInput, boolean retainFrames,
                                             DoubleConsumer frameRate) throws IOException {
        try (JsonParser json = objectMapper.createParser(inputStream)) {
            return readFrames(json, requireEndOfInput, retainFrames, frameRate);
        } catch (JsonProcessingException e) {
            throw new InvalidTrackingDataException(sourcePrefix + ": " + formatJacksonError(e), e);
        } catch (CharConversionException | CharacterCodingException e) {
            throw new InvalidTrackingDataException(sourcePrefix + ": invalid UTF-8 character encoding", e);
        } catch (InvalidTrackingDataException e) {
            throw new InvalidTrackingDataException(sourcePrefix + ": " + e.getMessage(), e);
        } catch (IOException e) {
            throw new IOException(sourcePrefix + formatIoReason(e, sourceToken), e);
        }
    }

    private List<FrameData> readFrames(JsonParser json, boolean requireEndOfInput) throws IOException {
        return readFrames(json, requireEndOfInput, true, null);
    }

    private List<FrameData> readFrames(JsonParser json, boolean requireEndOfInput, boolean retainFrames,
                                       DoubleConsumer frameRate)
            throws IOException {
        JsonToken root = json.nextToken();
        if (root == null) {
            throw MismatchedInputException.from(json, TrackingFileDTO.class, "No content to map");
        }
        if (root == JsonToken.VALUE_NULL) {
            throw missingFrames();
        }
        if (root != JsonToken.START_OBJECT) {
            throw MismatchedInputException.from(json, TrackingFileDTO.class, "Expected a tracking JSON object");
        }

        List<FrameData> frames = null;
        while (json.nextToken() != JsonToken.END_OBJECT) {
            String field = json.currentName();
            JsonToken value = json.nextToken();
            switch (field) {
                case "match_info" -> {
                    if (frameRate != null && value == JsonToken.START_OBJECT) {
                        while (json.nextToken() == JsonToken.FIELD_NAME) {
                            String name = json.currentName();
                            JsonToken token = json.nextToken();
                            if ("frame_rate".equals(name) && token != null && token.isNumeric()) {
                                frameRate.accept(json.getDoubleValue());
                            }
                            json.skipChildren();
                        }
                    } else {
                        json.skipChildren();
                    }
                }
                case "frames" -> {
                    if (frames != null) {
                        throw new InvalidTrackingDataException("duplicate \"frames\" field");
                    }
                    if (value == JsonToken.VALUE_NULL) {
                        throw missingFrames();
                    }
                    if (value != JsonToken.START_ARRAY) {
                        var error = MismatchedInputException.from(json, List.class, "Expected a frames array");
                        error.prependPath(TrackingFileDTO.class, "frames");
                        throw error;
                    }
                    frames = readFrameArray(json, retainFrames);
                }
                default -> throw UnrecognizedPropertyException.from(
                        json, TrackingFileDTO.class, field, List.of("match_info", "frames"));
            }
        }
        if (requireEndOfInput && json.nextToken() != null) {
            throw new InvalidTrackingDataException("unexpected content after the tracking JSON object"
                    + formatLocation(json.currentTokenLocation()));
        }
        if (frames == null) {
            throw missingFrames();
        }
        return frames;
    }

    private static InvalidTrackingDataException missingFrames() {
        return new InvalidTrackingDataException(
                "Tracking file is missing the required \"frames\" array "
                        + "(expected root object: { \"match_info\": {...}, \"frames\": [ ... ] })");
    }

    private static boolean isClasspathDirectory(ClassPathResource resource, String resourceName) throws IOException {
        if (resourceName.endsWith("/")) {
            return true;
        }

        URL url = resource.getURL();
        String urlPath = url.getPath();
        if (urlPath != null && (urlPath.endsWith("/") || urlPath.endsWith("!/"))) {
            return true;
        }

        if ("file".equals(url.getProtocol())) {
            return resource.getFile().isDirectory();
        }

        if ("jar".equals(url.getProtocol())) {
            URLConnection connection = url.openConnection();
            if (connection instanceof JarURLConnection jarConnection) {
                jarConnection.setUseCaches(false);
                String entryName = jarConnection.getEntryName();
                if (entryName == null || entryName.isEmpty() || entryName.endsWith("/")) {
                    return true;
                }
                JarFile jarFile = null;
                try {
                    jarFile = jarConnection.getJarFile();
                    JarEntry entry = jarFile.getJarEntry(entryName);
                    if (entry != null) {
                        return entry.isDirectory();
                    }
                    return jarFile.getJarEntry(entryName + "/") != null;
                } finally {
                    if (jarFile != null && !jarConnection.getUseCaches()) {
                        jarFile.close();
                    }
                }
            }
        }

        return false;
    }

    private static String formatJacksonError(JsonProcessingException e) {
        JsonLocation effectiveLocation = e.getLocation();
        if (effectiveLocation == null && e.getCause() instanceof JsonProcessingException causeJpe) {
            effectiveLocation = causeJpe.getLocation();
        }
        String location = formatLocation(effectiveLocation);

        if (e instanceof UnrecognizedPropertyException upe) {
            String field = LogSanitizer.sanitize(upe.getPropertyName(), MAX_ERROR_FIELD_LENGTH);
            String path = formatJsonPath(upe.getPath());
            String parent = LogSanitizer.sanitize(stripTrailingField(path, upe.getPropertyName()), MAX_ERROR_PATH_LENGTH);
            if (!parent.isEmpty()) {
                return "unexpected field \"" + field + "\" at " + parent + location;
            }
            return "unexpected field \"" + field + "\"" + location;
        }

        if (e instanceof InvalidFormatException ife) {
            String path = LogSanitizer.sanitize(formatJsonPath(ife.getPath()), MAX_ERROR_PATH_LENGTH);
            String expected = friendlyTypeName(ife.getTargetType());
            if (!path.isEmpty() && expected != null) {
                return "invalid value for field \"" + path + "\": expected " + expected + location;
            }
            if (!path.isEmpty()) {
                return "invalid value for field \"" + path + "\"" + location;
            }
            return "invalid JSON value" + location;
        }

        if (e instanceof JsonParseException || e.getCause() instanceof JsonParseException) {
            return "malformed JSON syntax" + location;
        }

        if (e instanceof MismatchedInputException mie) {
            if (isEmptyInputError(mie)) {
                return "tracking JSON content is empty or blank";
            }
            if (isTruncatedInputError(mie)) {
                return "malformed JSON syntax" + location;
            }
            String path = LogSanitizer.sanitize(formatJsonPath(mie.getPath()), MAX_ERROR_PATH_LENGTH);
            if (path.isEmpty()) {
                return "expected root JSON object with \"frames\" array" + location;
            }
            String expected = friendlyTypeName(mie.getTargetType());
            if (expected != null) {
                return "invalid value for field \"" + path + "\": expected " + expected + location;
            }
            return "invalid JSON structure for field \"" + path + "\"" + location;
        }

        if (e instanceof JsonMappingException jme) {
            String path = LogSanitizer.sanitize(formatJsonPath(jme.getPath()), MAX_ERROR_PATH_LENGTH);
            if (!path.isEmpty()) {
                return "invalid tracking JSON at \"" + path + "\"" + location;
            }
        }

        return "invalid tracking JSON" + location;
    }

    private static boolean isEmptyInputError(MismatchedInputException e) {
        String originalMessage = e.getOriginalMessage();
        return originalMessage != null && originalMessage.startsWith("No content to map");
    }

    private static boolean isTruncatedInputError(MismatchedInputException e) {
        String originalMessage = e.getOriginalMessage();
        return originalMessage != null && originalMessage.contains("Unexpected end-of-input");
    }

    private static String formatJsonPath(List<JsonMappingException.Reference> references) {
        if (references == null || references.isEmpty()) {
            return "";
        }
        StringBuilder path = new StringBuilder();
        for (JsonMappingException.Reference ref : references) {
            if (ref.getFieldName() != null) {
                if (!path.isEmpty()) {
                    path.append('.');
                }
                path.append(ref.getFieldName());
            } else if (ref.getIndex() >= 0) {
                path.append('[').append(ref.getIndex()).append(']');
            }
        }
        return path.toString();
    }

    private static String stripTrailingField(String path, String field) {
        if (path.isEmpty() || field == null || path.equals(field)) {
            return "";
        }
        String suffix = "." + field;
        if (path.endsWith(suffix)) {
            return path.substring(0, path.length() - suffix.length());
        }
        return path;
    }

    private static String friendlyTypeName(Class<?> targetType) {
        if (targetType == null) {
            return null;
        }
        if (targetType == Integer.class || targetType == int.class
                || targetType == Long.class || targetType == long.class) {
            return "integer";
        }
        if (targetType == Double.class || targetType == double.class
                || targetType == Float.class || targetType == float.class) {
            return "number";
        }
        if (targetType == String.class) {
            return "string";
        }
        if (targetType == Boolean.class || targetType == boolean.class) {
            return "boolean";
        }
        if (Collection.class.isAssignableFrom(targetType) || targetType.isArray()) {
            return "array";
        }
        if (targetType == TrackingFileDTO.class || targetType == FrameDataDTO.class || targetType == EntityDTO.class) {
            return "object";
        }
        return null;
    }

    private static String formatLocation(JsonLocation location) {
        if (location == null || location.getLineNr() < 1) {
            return "";
        }
        if (location.getColumnNr() >= 1) {
            return " (line " + location.getLineNr() + ", column " + location.getColumnNr() + ")";
        }
        return " (line " + location.getLineNr() + ")";
    }

    private static String formatIoReason(IOException e, String sourceToken) {
        String detail = e.getMessage();
        if (detail == null || detail.isBlank() || detail.equals(sourceToken)) {
            return "";
        }
        int newline = detail.indexOf('\n');
        if (newline >= 0) {
            detail = detail.substring(0, newline).trim();
        }
        return detail.isEmpty() || detail.equals(sourceToken) ? "" : ": " + detail;
    }

    private List<FrameData> readFrameArray(JsonParser json, boolean retainFrames) throws IOException {
        List<FrameData> frames = new ArrayList<>();
        Set<FrameData> framesWithAdjustedBall = new HashSet<>();
        int frameCount = 0;

        CoordinateSanitizer sanitizer = new CoordinateSanitizer();
        FrameIntegrityChecker checker = new FrameIntegrityChecker();
        UnknownTypeWarningTracker unknownTypes = new UnknownTypeWarningTracker();

        try {
            while (json.nextToken() != JsonToken.END_ARRAY) {
                FrameDataDTO dto;
                try {
                    dto = frameReader.readValue(json);
                } catch (JsonMappingException e) {
                    e.prependPath(List.class, frameCount);
                    e.prependPath(TrackingFileDTO.class, "frames");
                    throw e;
                }
                FrameData frame = mapFrame(dto, ++frameCount, sanitizer, checker, unknownTypes, framesWithAdjustedBall);
                if (retainFrames) {
                    frames.add(frame);
                } else {
                    framesWithAdjustedBall.clear();
                }
            }
        } finally {
            unknownTypes.logSummaryIfSuppressed();
        }

        sanitizer.logSummary();
        checker.logSummary();
        if (retainFrames && gameStatusInferenceEnabled) {
            GameStatusClassifier.classify(frames, framesWithAdjustedBall);
        }
        return frames;
    }

    private FrameData mapFrame(FrameDataDTO dto, int framePosition, CoordinateSanitizer sanitizer,
                               FrameIntegrityChecker checker, UnknownTypeWarningTracker unknownTypes,
                               Set<FrameData> framesWithAdjustedBall) throws InvalidTrackingDataException {
        if (dto == null) {
            throw new InvalidTrackingDataException("Frame entry at position " + framePosition + " must not be null");
        }
        if (dto.frameId() == null) {
            throw new InvalidTrackingDataException(
                "Frame entry at position " + framePosition + " is missing the required field \"frame_id\""
            );
        }
        int frameId = dto.frameId();

        if (dto.timestamp() == null) {
            throw new InvalidTrackingDataException("Frame (frame_id=" + frameId + ") is missing the required field \"timestamp\"");
        }
        double timestamp = dto.timestamp();
        if (!Double.isFinite(timestamp)) {
            throw new InvalidTrackingDataException("Frame (frame_id=" + frameId + ") has a non-finite \"timestamp\"");
        }

        logger.debug("Processing Frame ID {} | Time: {}s", frameId, timestamp);

        FrameData frame = new FrameData(frameId, timestamp);

        // TA-76: the "ids seen" and "ball seen" memory of the checker is per frame.
        checker.startFrame();

        // Preserve tolerance for omitted/null `entities` as an empty frame, matching both legacy loaders.
        if (dto.entities() != null) {
            int entityPosition = 0;
            for (EntityDTO entityDTO : dto.entities()) {
                entityPosition++;

                if (entityDTO == null) {
                    throw new InvalidTrackingDataException(
                        "Entity at position " + entityPosition + " of frame (frame_id=" + frameId
                            + ") must not be null"
                    );
                }

                Entity entity = mapEntity(entityDTO, sanitizer, unknownTypes, frameId, entityPosition);

                // Only add if mapped (unknown types and discarded positions give null)
                // AND frame integrity checks accept it (valid team_id, at most one ball, unique id).
                if (entity != null && checker.accept(frameId, entity)) {
                    frame.addEntity(entity);
                    if (gameStatusInferenceEnabled && entity instanceof Ball
                            && (entity.getX() != entityDTO.x() || entity.getY() != entityDTO.y())) {
                        framesWithAdjustedBall.add(frame);
                    }
                }
            }
        }
        return frame;
    }

    // PURPOSE (TA-76):
    // Fails with a clear message when a REQUIRED entity field is `null` (missing or explicitly null).
    private void requireField(Object value, String field, int frameId, int entityPosition) throws InvalidTrackingDataException {
        if (value == null) {
            throw new InvalidTrackingDataException(
                "Entity at position " + entityPosition + " of frame (frame_id=" + frameId
                    + ") is missing the required field \"" + field + "\""
            );
        }
    }

    // OOP CONCEPT: Simple Factory Pattern
    // Validates required entity fields, ignores unknown entity types with a bounded, sanitized WARN log,
    // sanitizes coordinates (TA-76), and builds the corresponding domain subclass.
    private Entity mapEntity(EntityDTO dto, CoordinateSanitizer sanitizer, UnknownTypeWarningTracker unknownTypes,
                             int frameId, int entityPosition) throws InvalidTrackingDataException {

        // TA-76: REQUIRED fields use wrapper types in EntityDTO so missing values arrive as null
        // rather than silently becoming 0 / 0.0.
        requireField(dto.type(), "type", frameId, entityPosition);
        requireField(dto.id(), "id", frameId, entityPosition);
        requireField(dto.x(), "x", frameId, entityPosition);
        requireField(dto.y(), "y", frameId, entityPosition);

        String normalizedType = dto.type().toLowerCase(Locale.ROOT);
        if ("player".equals(normalizedType)) {
            requireField(dto.teamId(), "team_id", frameId, entityPosition);
        } else if (!"ball".equals(normalizedType) && !"referee".equals(normalizedType)) {
            // TA-80 / TA-81: log sanitized, bounded WARN and ignore unknown entity types without polluting sanitizer counters.
            unknownTypes.record(frameId, dto.type(), dto.id());
            return null;
        }

        // TA-76: validate the position. An empty Optional means "too far outside the pitch" (or NaN):
        // return null so the frame mapping skips only this entity and keeps the frame.
        Optional<CoordinateSanitizer.Position> position = sanitizer.sanitize(dto.id(), dto.x(), dto.y());
        if (position.isEmpty()) {
            return null;
        }
        double x = position.get().x();
        double y = position.get().y();

        return switch (normalizedType) {
            case "player" -> new Player(dto.id(), x, y, dto.teamId());
            case "ball" -> new Ball(dto.id(), x, y);
            case "referee" -> new Referee(dto.id(), x, y);
            default -> null;
        };
    }

    private static final class UnknownTypeWarningTracker {
        private int count = 0;

        void record(int frameId, String rawType, int entityId) {
            count++;
            if (count <= MAX_DETAILED_UNKNOWN_TYPE_WARNINGS) {
                String safeType = LogSanitizer.sanitize(rawType, MAX_LOGGED_TYPE_LENGTH);
                logger.warn("Frame {}: ignoring unknown entity type '{}' (id={})", frameId, safeType, entityId);
            }
        }

        void logSummaryIfSuppressed() {
            if (count > MAX_DETAILED_UNKNOWN_TYPE_WARNINGS) {
                int suppressed = count - MAX_DETAILED_UNKNOWN_TYPE_WARNINGS;
                logger.warn("Ignored {} entities with unknown types in total ({} additional warnings suppressed)",
                    count, suppressed);
            }
        }
    }
}
