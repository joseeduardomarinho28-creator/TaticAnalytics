package com.taticanalytics.io;

// LIBRARY:
// Jackson core tools for converting JSON into Java objects.
import com.fasterxml.jackson.core.JsonFactory;
import com.fasterxml.jackson.core.JsonLocation;
import com.fasterxml.jackson.core.JsonParseException;
import com.fasterxml.jackson.core.JsonParser;
import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.core.JsonToken;
import com.fasterxml.jackson.core.StreamReadConstraints;
import com.fasterxml.jackson.core.exc.StreamConstraintsException;
import com.fasterxml.jackson.databind.DeserializationFeature;
import com.fasterxml.jackson.databind.JsonMappingException;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.ObjectReader;
import com.fasterxml.jackson.databind.exc.InvalidFormatException;
import com.fasterxml.jackson.databind.exc.MismatchedInputException;
import com.fasterxml.jackson.databind.exc.UnrecognizedPropertyException;

import java.io.CharConversionException;
import java.io.FileNotFoundException;
import java.io.FilterInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.PushbackInputStream;
import java.net.JarURLConnection;
import java.net.URL;
import java.net.URLConnection;
import java.nio.charset.CharacterCodingException;
import java.nio.file.AccessDeniedException;
import java.nio.file.Files;
import java.nio.file.NoSuchFileException;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.BitSet;
import java.util.Collection;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Optional;
import java.util.Set;
import java.util.function.DoubleConsumer;
import java.util.jar.JarEntry;
import java.util.jar.JarFile;
import java.util.regex.Pattern;

// Domain model imports (The "Smart" objects with behavior)
import com.taticanalytics.model.Ball;
import com.taticanalytics.model.CalibrationSource;
import com.taticanalytics.model.Entity;
import com.taticanalytics.model.FrameCalibration;
import com.taticanalytics.model.FrameData;
import com.taticanalytics.model.Player;
import com.taticanalytics.model.Referee;
import com.taticanalytics.model.SegmentReason;
import com.taticanalytics.model.TrackingSegment;
import com.taticanalytics.util.LogSanitizer;
import com.taticanalytics.validation.CoordinateSanitizer;
import com.taticanalytics.validation.FrameIntegrityChecker;

// DTO imports (The "Dumb" objects that just carry data)
import com.taticanalytics.io.dto.CalibrationDTO;
import com.taticanalytics.io.dto.EntityDTO;
import com.taticanalytics.io.dto.FrameDataDTO;
import com.taticanalytics.io.dto.SegmentDTO;
import com.taticanalytics.io.dto.TrackingFileDTO;

import com.fasterxml.jackson.annotation.JsonProperty;

// LIBRARY: SLF4J (Simple Logging Facade for Java)
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

// LIBRARY: Spring Framework
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.core.io.ClassPathResource;
import org.springframework.stereotype.Component;

// PURPOSE (TA-80 / TA-199):
// Single unified tracking JSON reader used by both the REST API (`AnalyticsController`) and the
// standalone console entry point (`Main`), as well as Java callers reading from disk or raw strings.
// Dispatches Tracking JSON v1 (absent `schema_version`) and v2 (`schema_version: 2`) while keeping
// historical v1 behaviour unchanged and enforcing strict v2 validation and structural limits.
//
// LOGGING BOUNDARY:
// This parser logs entity-level warnings (such as unknown entity types in v1 or unknown enum values in v2)
// and debug/summary lines, but does NOT log ERROR on load failures. Callers at application boundaries
// (`Main`, `GlobalExceptionHandler`) own failure logging so errors are never logged twice.
@Component
public class JsonFrameParser {

    public static final String INFERENCE_PROPERTY = "taticanalytics.game-status.inference-enabled";

    private static final Logger logger = LoggerFactory.getLogger(JsonFrameParser.class);

    // Bound detailed warnings per parse to match CoordinateSanitizer and FrameIntegrityChecker.
    private static final int MAX_DETAILED_UNKNOWN_TYPE_WARNINGS = 10;
    private static final int MAX_V2_ENUM_WARNINGS = 10;
    private static final int MAX_V2_ENUM_WARN_MESSAGE_LENGTH = 256;
    private static final int MAX_LOGGED_TYPE_LENGTH = 64;
    private static final int MAX_ERROR_FIELD_LENGTH = 64;
    private static final int MAX_ERROR_PATH_LENGTH = 128;

    // Normative v2 structural and security limits (docs/reference/tracking-json-v2.md §5 & §8).
    private static final long MAX_FILE_BYTES = 640L * 1024 * 1024;
    private static final int V2_MAX_DEPTH = 16;
    private static final int V2_MAX_STRING_LENGTH = 4_096;
    private static final int V2_MAX_FRAMES = 1_000_000;
    private static final int V2_MAX_ENTITIES_PER_FRAME = 256;
    private static final int V2_MAX_PLAYERS_PER_FRAME = 22;
    private static final int V2_MAX_BALLS_PER_FRAME = 1;
    private static final double V2_MAX_DISAGREEMENT_METRES = 1_000.0;
    private static final double PITCH_LENGTH_METRES = 105.0;
    private static final double PITCH_WIDTH_METRES = 68.0;

    private static final Pattern CALIBRATION_FILE_PATTERN =
            Pattern.compile("^[A-Za-z0-9_-]{1,64}\\.json$");
    private static final Set<String> WINDOWS_RESERVED_DEVICES = Set.of(
            "CON", "PRN", "AUX", "NUL",
            "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9",
            "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9"
    );

    // CLASSPATH CONCEPT (TA-70): the name of the bundled sample, RELATIVE TO `src/main/resources`.
    private static final String SAMPLE_RESOURCE = "tracking_sample.json";

    private final ObjectMapper objectMapper;
    private final ObjectReader v1FrameReader;
    private final boolean gameStatusInferenceEnabled;

    // Private v1-only DTOs so Jackson's FAIL_ON_UNKNOWN_PROPERTIES rejects v2-only fields in v1 files.
    private record V1EntityDTO(
            @JsonProperty("type") String type,
            @JsonProperty("id") Integer id,
            @JsonProperty("x") Double x,
            @JsonProperty("y") Double y,
            @JsonProperty("team_id") Integer teamId
    ) {}

    private record V1FrameDataDTO(
            @JsonProperty("frame_id") Integer frameId,
            @JsonProperty("timestamp") Double timestamp,
            @JsonProperty("entities") List<V1EntityDTO> entities
    ) {}

    public JsonFrameParser() {
        this(false);
    }

    @Autowired
    public JsonFrameParser(@Value("${" + INFERENCE_PROPERTY + ":false}") boolean gameStatusInferenceEnabled) {
        this.gameStatusInferenceEnabled = gameStatusInferenceEnabled;
        JsonFactory factory = JsonFactory.builder()
                .streamReadConstraints(StreamReadConstraints.builder()
                        .maxNestingDepth(V2_MAX_DEPTH)
                        .maxStringLength(V2_MAX_STRING_LENGTH)
                        .build())
                .build();
        this.objectMapper = new ObjectMapper(factory);
        // TA-50 / v1 & v2 contract: reject unexpected extra fields at root, frame, and entity levels.
        this.objectMapper.configure(DeserializationFeature.FAIL_ON_UNKNOWN_PROPERTIES, true);
        this.v1FrameReader = objectMapper.readerFor(V1FrameDataDTO.class);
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

    public List<FrameData> loadSampleData() throws IOException {
        return loadFromClasspath(SAMPLE_RESOURCE);
    }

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

    public List<FrameData> parseJsonString(String jsonContent) throws IOException {
        if (jsonContent == null || jsonContent.isBlank()) {
            throw new InvalidTrackingDataException("Tracking JSON content must not be null or blank");
        }
        boolean hasUtf8Bom = !jsonContent.isEmpty() && jsonContent.charAt(0) == '\uFEFF';
        String effectiveContent = hasUtf8Bom ? jsonContent.substring(1) : jsonContent;

        try (JsonParser json = objectMapper.createParser(effectiveContent)) {
            return readFrames(json, false, true, null, hasUtf8Bom);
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
        BoundedInputStream bounded = new BoundedInputStream(inputStream, MAX_FILE_BYTES);
        PushbackInputStream pushback = new PushbackInputStream(bounded, 3);
        boolean hasUtf8Bom = detectUtf8Bom(pushback);
        try (JsonParser json = objectMapper.createParser(pushback)) {
            return readFrames(json, requireEndOfInput, retainFrames, frameRate, hasUtf8Bom);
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

    private static boolean detectUtf8Bom(PushbackInputStream stream) throws IOException {
        byte[] header = new byte[3];
        int totalRead = 0;
        while (totalRead < 3) {
            int n = stream.read(header, totalRead, 3 - totalRead);
            if (n < 0) {
                break;
            }
            totalRead += n;
        }
        if (totalRead > 0) {
            stream.unread(header, 0, totalRead);
        }
        return totalRead == 3
                && (header[0] & 0xFF) == 0xEF
                && (header[1] & 0xFF) == 0xBB
                && (header[2] & 0xFF) == 0xBF;
    }

    private List<FrameData> readFrames(JsonParser json, boolean requireEndOfInput, boolean retainFrames,
                                       DoubleConsumer frameRate, boolean hasUtf8Bom)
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

        boolean isV2 = false;
        boolean sawSchemaVersion = false;
        boolean sawMatchInfo = false;
        String deferredMatchInfoV2Error = null;
        Set<String> seenRootFields = new HashSet<>();

        List<FrameData> frames = null;
        int totalFrameCount = 0;
        BitSet uncalibratedFrames = null;
        List<TrackingSegment> segments = null;
        V2EnumWarningTracker v2EnumWarnings = new V2EnumWarningTracker();

        while (json.nextToken() != JsonToken.END_OBJECT) {
            String field = json.currentName();
            boolean duplicateRootField = !seenRootFields.add(field);
            JsonToken value = json.nextToken();

            if (isV2 && duplicateRootField) {
                throw new InvalidTrackingDataException(
                        "Duplicate JSON key \"" + sanitizeField(field) + "\" at root");
            }

            switch (field) {
                case "schema_version" -> {
                    if (sawSchemaVersion) {
                        throw new InvalidTrackingDataException("Duplicate \"schema_version\" field");
                    }
                    sawSchemaVersion = true;
                    parseAndValidateSchemaVersion(json, value);
                    if (hasUtf8Bom) {
                        throw new InvalidTrackingDataException(
                                "Tracking JSON v2 must not start with a UTF-8 BOM");
                    }
                    if (frames != null) {
                        throw new InvalidTrackingDataException(
                                "\"schema_version\" must appear before \"frames\" in Tracking JSON v2");
                    }
                    if (deferredMatchInfoV2Error != null) {
                        throw new InvalidTrackingDataException(deferredMatchInfoV2Error);
                    }
                    isV2 = true;
                    json.enable(JsonParser.Feature.STRICT_DUPLICATE_DETECTION);
                }
                case "match_info" -> {
                    sawMatchInfo = true;
                    if (isV2) {
                        readV2MatchInfo(json, value, frameRate);
                    } else {
                        deferredMatchInfoV2Error = readPreVersionMatchInfo(json, value, frameRate);
                    }
                }
                case "segments" -> {
                    if (!isV2) {
                        throw UnrecognizedPropertyException.from(
                                json, TrackingFileDTO.class, field, List.of("match_info", "frames"));
                    }
                    if (segments != null) {
                        throw new InvalidTrackingDataException("Duplicate \"segments\" field");
                    }
                    segments = readV2Segments(json, value, v2EnumWarnings);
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
                    if (isV2) {
                        uncalibratedFrames = new BitSet();
                        V2FrameReadResult result = readV2FrameArray(
                                json, retainFrames, uncalibratedFrames, v2EnumWarnings);
                        frames = result.frames();
                        totalFrameCount = result.totalFrameCount();
                    } else {
                        frames = readV1FrameArray(json, retainFrames);
                        totalFrameCount = frames.size();
                    }
                }
                default -> {
                    List<Object> known = isV2
                            ? List.of("schema_version", "match_info", "segments", "frames")
                            : List.of("match_info", "frames");
                    throw UnrecognizedPropertyException.from(json, TrackingFileDTO.class, field, known);
                }
            }
        }

        if (requireEndOfInput && json.nextToken() != null) {
            throw new InvalidTrackingDataException("unexpected content after the tracking JSON object"
                    + formatLocation(json.currentTokenLocation()));
        }
        if (frames == null) {
            throw missingFrames();
        }
        if (isV2) {
            if (!sawMatchInfo) {
                throw new InvalidTrackingDataException(
                        "Tracking JSON v2 is missing the required \"match_info\" object");
            }
            if (totalFrameCount < 1) {
                throw new InvalidTrackingDataException(
                        "Tracking JSON v2 \"frames\" array must contain at least one frame");
            }
            if (segments != null) {
                validateV2SegmentsAgainstFrames(segments, totalFrameCount, uncalibratedFrames);
            }
            v2EnumWarnings.logSummaryIfSuppressed();
        }
        return frames;
    }

    private static void parseAndValidateSchemaVersion(JsonParser json, JsonToken value) throws IOException {
        if (value == JsonToken.VALUE_NUMBER_INT) {
            long version = json.getLongValue();
            if (version == FrameData.SCHEMA_VERSION_V2) {
                return;
            }
            throw new InvalidTrackingDataException(
                    "Unsupported \"schema_version\": " + version
                            + " (expected integer 2 for v2, or omit \"schema_version\" for v1)");
        }
        String tokenDesc = switch (value) {
            case VALUE_NULL -> "null";
            case VALUE_STRING -> "string";
            case VALUE_NUMBER_FLOAT -> "decimal or exponent number";
            case VALUE_TRUE, VALUE_FALSE -> "boolean";
            case START_ARRAY -> "array";
            case START_OBJECT -> "object";
            default -> "invalid token";
        };
        throw new InvalidTrackingDataException(
                "Invalid \"schema_version\" (" + tokenDesc
                        + "): expected integer 2 for v2, or omit \"schema_version\" for v1");
    }

    private static String readPreVersionMatchInfo(JsonParser json, JsonToken value, DoubleConsumer frameRate)
            throws IOException {
        if (value != JsonToken.START_OBJECT) {
            json.skipChildren();
            return "Tracking JSON v2 \"match_info\" must be an object";
        }
        String v2Error = null;
        Set<String> seen = new HashSet<>();
        boolean hasVideoName = false;
        boolean hasFrameRate = false;
        boolean hasResolution = false;

        while (json.nextToken() == JsonToken.FIELD_NAME) {
            String name = json.currentName();
            boolean dup = !seen.add(name);
            JsonToken token = json.nextToken();
            if (dup && v2Error == null) {
                v2Error = "Duplicate JSON key \"" + sanitizeField(name) + "\" in \"match_info\"";
            }
            switch (name) {
                case "video_name" -> {
                    hasVideoName = true;
                    if (token != JsonToken.VALUE_STRING || json.getText().isBlank()) {
                        if (v2Error == null) {
                            v2Error = "Tracking JSON v2 \"match_info.video_name\" must be a non-empty string";
                        }
                    }
                    json.skipChildren();
                }
                case "frame_rate" -> {
                    hasFrameRate = true;
                    if (token != null && token.isNumeric()) {
                        double rate = json.getDoubleValue();
                        if (frameRate != null) {
                            frameRate.accept(rate);
                        }
                        if (!Double.isFinite(rate) || rate <= 0.0) {
                            if (v2Error == null) {
                                v2Error = "Tracking JSON v2 \"match_info.frame_rate\" must be a finite number > 0";
                            }
                        }
                    } else {
                        if (v2Error == null) {
                            v2Error = "Tracking JSON v2 \"match_info.frame_rate\" must be a finite number > 0";
                        }
                    }
                    json.skipChildren();
                }
                case "resolution" -> {
                    hasResolution = true;
                    String resErr = readPreVersionResolution(json, token);
                    if (resErr != null && v2Error == null) {
                        v2Error = resErr;
                    }
                }
                case "calibration_file" -> {
                    if (token != JsonToken.VALUE_STRING || !isValidCalibrationFile(json.getText())) {
                        if (v2Error == null) {
                            v2Error = "Invalid \"match_info.calibration_file\"";
                        }
                    }
                    json.skipChildren();
                }
                default -> {
                    if (v2Error == null) {
                        v2Error = "unexpected field \"" + sanitizeField(name) + "\" at match_info";
                    }
                    json.skipChildren();
                }
            }
        }
        if (v2Error == null) {
            if (!hasVideoName) {
                v2Error = "Tracking JSON v2 \"match_info\" is missing required field \"video_name\"";
            } else if (!hasFrameRate) {
                v2Error = "Tracking JSON v2 \"match_info\" is missing required field \"frame_rate\"";
            } else if (!hasResolution) {
                v2Error = "Tracking JSON v2 \"match_info\" is missing required field \"resolution\"";
            }
        }
        return v2Error;
    }

    private static String readPreVersionResolution(JsonParser json, JsonToken token) throws IOException {
        if (token != JsonToken.START_OBJECT) {
            json.skipChildren();
            return "Tracking JSON v2 \"match_info.resolution\" must be an object";
        }
        String err = null;
        Set<String> seen = new HashSet<>();
        boolean hasWidth = false;
        boolean hasHeight = false;
        while (json.nextToken() == JsonToken.FIELD_NAME) {
            String field = json.currentName();
            boolean dup = !seen.add(field);
            JsonToken val = json.nextToken();
            if (dup && err == null) {
                err = "Duplicate JSON key \"" + sanitizeField(field) + "\" in \"match_info.resolution\"";
            }
            switch (field) {
                case "width" -> {
                    hasWidth = true;
                    if (val != JsonToken.VALUE_NUMBER_INT || json.getLongValue() <= 0
                            || json.getLongValue() > Integer.MAX_VALUE) {
                        if (err == null) {
                            err = "Tracking JSON v2 \"match_info.resolution.width\" must be a positive integer";
                        }
                    }
                    json.skipChildren();
                }
                case "height" -> {
                    hasHeight = true;
                    if (val != JsonToken.VALUE_NUMBER_INT || json.getLongValue() <= 0
                            || json.getLongValue() > Integer.MAX_VALUE) {
                        if (err == null) {
                            err = "Tracking JSON v2 \"match_info.resolution.height\" must be a positive integer";
                        }
                    }
                    json.skipChildren();
                }
                default -> {
                    if (err == null) {
                        err = "unexpected field \"" + sanitizeField(field) + "\" at match_info.resolution";
                    }
                    json.skipChildren();
                }
            }
        }
        if (err == null && (!hasWidth || !hasHeight)) {
            err = "Tracking JSON v2 \"match_info.resolution\" requires both \"width\" and \"height\"";
        }
        return err;
    }

    private static void readV2MatchInfo(JsonParser json, JsonToken value, DoubleConsumer frameRate)
            throws IOException {
        String error = readPreVersionMatchInfo(json, value, frameRate);
        if (error != null) {
            throw new InvalidTrackingDataException(error);
        }
    }

    private static boolean isValidCalibrationFile(String value) {
        if (value == null || !CALIBRATION_FILE_PATTERN.matcher(value).matches()) {
            return false;
        }
        String stem = value.substring(0, value.length() - ".json".length()).toUpperCase(Locale.ROOT);
        return !WINDOWS_RESERVED_DEVICES.contains(stem);
    }

    private List<TrackingSegment> readV2Segments(JsonParser json, JsonToken value,
                                                 V2EnumWarningTracker enumWarnings) throws IOException {
        if (value != JsonToken.START_ARRAY) {
            throw new InvalidTrackingDataException("Tracking JSON v2 \"segments\" must be an array");
        }
        List<TrackingSegment> segments = new ArrayList<>();
        int index = 0;
        while (json.nextToken() != JsonToken.END_ARRAY) {
            if (segments.size() >= V2_MAX_FRAMES) {
                throw new InvalidTrackingDataException(
                        "Tracking JSON v2 \"segments\" exceeds maximum allowed count of " + V2_MAX_FRAMES);
            }
            if (json.currentToken() != JsonToken.START_OBJECT) {
                throw new InvalidTrackingDataException(
                        "Segment at index " + index + " must be a JSON object");
            }
            SegmentDTO dto = readV2SegmentDTO(json, index);
            TrackingSegment segment = validateAndMapSegment(dto, index, enumWarnings);
            segments.add(segment);
            index++;
        }
        return segments;
    }

    private SegmentDTO readV2SegmentDTO(JsonParser json, int index) throws IOException {
        Set<String> seen = new HashSet<>();
        Integer startFrame = null;
        Integer endFrame = null;
        Boolean usable = null;
        String reason = null;
        boolean hasReasonKey = false;

        while (json.nextToken() != JsonToken.END_OBJECT) {
            String field = json.currentName();
            if (!seen.add(field)) {
                throw new InvalidTrackingDataException(
                        "Duplicate JSON key \"" + sanitizeField(field) + "\" in segments[" + index + "]");
            }
            JsonToken token = json.nextToken();
            switch (field) {
                case "start_frame" -> startFrame = readStrictInt(json, token, "segments[" + index + "].start_frame");
                case "end_frame" -> endFrame = readStrictInt(json, token, "segments[" + index + "].end_frame");
                case "usable" -> usable = readStrictBoolean(token, "segments[" + index + "].usable");
                case "reason" -> {
                    hasReasonKey = true;
                    if (token == JsonToken.VALUE_NULL) {
                        reason = null;
                    } else if (token == JsonToken.VALUE_STRING) {
                        reason = json.getText();
                    } else {
                        throw new InvalidTrackingDataException(
                                "Invalid value for \"segments[" + index + "].reason\": expected string or null");
                    }
                }
                default -> throw UnrecognizedPropertyException.from(
                        json, SegmentDTO.class, field, List.of("start_frame", "end_frame", "usable", "reason"));
            }
        }

        if (startFrame == null) {
            throw new InvalidTrackingDataException(
                    "Segment at index " + index + " is missing required field \"start_frame\"");
        }
        if (endFrame == null) {
            throw new InvalidTrackingDataException(
                    "Segment at index " + index + " is missing required field \"end_frame\"");
        }
        if (usable == null) {
            throw new InvalidTrackingDataException(
                    "Segment at index " + index + " is missing required field \"usable\"");
        }
        if (!hasReasonKey) {
            throw new InvalidTrackingDataException(
                    "Segment at index " + index + " is missing required field \"reason\"");
        }
        return new SegmentDTO(startFrame, endFrame, usable, reason);
    }

    private TrackingSegment validateAndMapSegment(SegmentDTO dto, int index,
                                                  V2EnumWarningTracker enumWarnings) throws InvalidTrackingDataException {
        if (dto.startFrame() < 1) {
            throw new InvalidTrackingDataException(
                    "Segment at index " + index + " has invalid \"start_frame\": must be >= 1");
        }
        if (dto.endFrame() < dto.startFrame()) {
            throw new InvalidTrackingDataException(
                    "Segment at index " + index + " has \"end_frame\" < \"start_frame\"");
        }
        SegmentReason mappedReason;
        if (dto.usable()) {
            if (dto.reason() != null) {
                throw new InvalidTrackingDataException(
                        "Segment at index " + index + " has \"usable\": true so \"reason\" must be null");
            }
            mappedReason = null;
        } else {
            if (dto.reason() == null) {
                throw new InvalidTrackingDataException(
                        "Segment at index " + index + " has \"usable\": false so \"reason\" must be a string");
            }
            Optional<SegmentReason> parsed = SegmentReason.parseWireValue(dto.reason());
            if (parsed.isPresent()) {
                mappedReason = parsed.get();
            } else {
                enumWarnings.recordUnknownSegmentReason(index, dto.reason());
                mappedReason = SegmentReason.UNKNOWN;
            }
        }
        return new TrackingSegment(dto.startFrame(), dto.endFrame(), dto.usable(), mappedReason);
    }

    private static void validateV2SegmentsAgainstFrames(List<TrackingSegment> segments, int totalFrames,
                                                        BitSet uncalibratedFrames) throws InvalidTrackingDataException {
        if (segments.size() > totalFrames) {
            throw new InvalidTrackingDataException(
                    "Tracking JSON v2 \"segments\" cannot outnumber \"frames\" ("
                            + segments.size() + " > " + totalFrames + ")");
        }
        int prevEnd = 0;
        for (int i = 0; i < segments.size(); i++) {
            TrackingSegment seg = segments.get(i);
            if (seg.endFrame() > totalFrames) {
                throw new InvalidTrackingDataException(
                        "Segment at index " + i + " \"end_frame\" (" + seg.endFrame()
                                + ") exceeds total frames (" + totalFrames + ")");
            }
            if (i > 0 && seg.startFrame() <= prevEnd) {
                throw new InvalidTrackingDataException(
                        "Segments must be sorted by \"start_frame\" and non-overlapping (segment " + i + ")");
            }
            prevEnd = seg.endFrame();

            if (seg.usable()) {
                int nextUncalibrated = uncalibratedFrames.nextSetBit(seg.startFrame());
                if (nextUncalibrated >= 0 && nextUncalibrated <= seg.endFrame()) {
                    throw new InvalidTrackingDataException(
                            "Usable segment at index " + i + " contains uncalibrated frame " + nextUncalibrated);
                }
            } else if (seg.reason() == SegmentReason.MAPPING) {
                int nextCalibrated = uncalibratedFrames.nextClearBit(seg.startFrame());
                if (nextCalibrated <= seg.endFrame()) {
                    throw new InvalidTrackingDataException(
                            "Unusable \"mapping\" segment at index " + i
                                    + " contains calibrated frame " + nextCalibrated);
                }
            }
        }
    }

    private record V2FrameReadResult(List<FrameData> frames, int totalFrameCount) {}

    private V2FrameReadResult readV2FrameArray(JsonParser json, boolean retainFrames,
                                               BitSet uncalibratedFrames,
                                               V2EnumWarningTracker enumWarnings) throws IOException {
        List<FrameData> frames = new ArrayList<>();
        Set<FrameData> framesWithAdjustedBall = new HashSet<>();
        Map<Integer, String> entityTypeById = new HashMap<>();
        int frameCount = 0;
        double previousTimestamp = Double.NEGATIVE_INFINITY;

        while (json.nextToken() != JsonToken.END_ARRAY) {
            frameCount++;
            if (frameCount > V2_MAX_FRAMES) {
                throw new InvalidTrackingDataException(
                        "Tracking JSON v2 exceeds maximum allowed frame count of " + V2_MAX_FRAMES);
            }
            if (json.currentToken() != JsonToken.START_OBJECT) {
                throw new InvalidTrackingDataException(
                        "Frame entry at position " + frameCount + " must be a JSON object");
            }
            FrameData frame = readV2Frame(
                    json, frameCount, previousTimestamp, entityTypeById, uncalibratedFrames, enumWarnings);
            previousTimestamp = frame.getTimestamp();
            if (retainFrames) {
                frames.add(frame);
            }
        }

        if (retainFrames && gameStatusInferenceEnabled) {
            GameStatusClassifier.classify(frames, framesWithAdjustedBall);
        }
        return new V2FrameReadResult(frames, frameCount);
    }

    private FrameData readV2Frame(JsonParser json, int expectedFrameId, double previousTimestamp,
                                  Map<Integer, String> entityTypeById, BitSet uncalibratedFrames,
                                  V2EnumWarningTracker enumWarnings) throws IOException {
        Set<String> seen = new HashSet<>();
        Integer frameId = null;
        Double timestamp = null;
        boolean hasCalibrationKey = false;
        CalibrationDTO calibrationDTO = null;
        List<EntityDTO> entityDTOs = null;

        while (json.nextToken() != JsonToken.END_OBJECT) {
            String field = json.currentName();
            if (!seen.add(field)) {
                throw new InvalidTrackingDataException(
                        "Duplicate JSON key \"" + sanitizeField(field) + "\" in frame at position " + expectedFrameId);
            }
            JsonToken token = json.nextToken();
            switch (field) {
                case "frame_id" -> frameId = readStrictInt(json, token, "frames[" + (expectedFrameId - 1) + "].frame_id");
                case "timestamp" -> timestamp = readStrictFiniteDouble(json, token, "frames[" + (expectedFrameId - 1) + "].timestamp");
                case "calibration" -> {
                    hasCalibrationKey = true;
                    if (token == JsonToken.VALUE_NULL) {
                        calibrationDTO = null;
                    } else if (token == JsonToken.START_OBJECT) {
                        calibrationDTO = readV2CalibrationDTO(json, expectedFrameId);
                    } else {
                        throw new InvalidTrackingDataException(
                                "Frame at position " + expectedFrameId + " has invalid \"calibration\": expected object or null");
                    }
                }
                case "entities" -> {
                    if (token != JsonToken.START_ARRAY) {
                        throw new InvalidTrackingDataException(
                                "Frame at position " + expectedFrameId + " has invalid \"entities\": expected array");
                    }
                    entityDTOs = readV2EntitiesArray(json, expectedFrameId);
                }
                default -> throw UnrecognizedPropertyException.from(
                        json, FrameDataDTO.class, field, List.of("frame_id", "timestamp", "calibration", "entities"));
            }
        }

        if (frameId == null) {
            throw new InvalidTrackingDataException(
                    "Frame entry at position " + expectedFrameId + " is missing the required field \"frame_id\"");
        }
        if (frameId != expectedFrameId) {
            throw new InvalidTrackingDataException(
                    "Frame entry at position " + expectedFrameId + " has non-contiguous \"frame_id\" "
                            + frameId + " (expected " + expectedFrameId + ")");
        }
        if (timestamp == null) {
            throw new InvalidTrackingDataException(
                    "Frame (frame_id=" + frameId + ") is missing the required field \"timestamp\"");
        }
        if (timestamp < 0.0) {
            throw new InvalidTrackingDataException(
                    "Frame (frame_id=" + frameId + ") has negative \"timestamp\"");
        }
        if (expectedFrameId > 1 && timestamp <= previousTimestamp) {
            throw new InvalidTrackingDataException(
                    "Frame (frame_id=" + frameId + ") \"timestamp\" must be strictly increasing");
        }
        if (!hasCalibrationKey) {
            throw new InvalidTrackingDataException(
                    "Frame (frame_id=" + frameId + ") is missing the required field \"calibration\"");
        }
        if (entityDTOs == null) {
            throw new InvalidTrackingDataException(
                    "Frame (frame_id=" + frameId + ") is missing the required field \"entities\"");
        }

        FrameCalibration calibration = null;
        if (calibrationDTO == null) {
            uncalibratedFrames.set(frameId);
            if (!entityDTOs.isEmpty()) {
                throw new InvalidTrackingDataException(
                        "Frame (frame_id=" + frameId + ") has \"calibration\": null so \"entities\" must be empty");
            }
        } else {
            calibration = validateAndMapCalibration(calibrationDTO, frameId, enumWarnings);
        }

        FrameData frame = new FrameData(frameId, timestamp);
        frame.setSchemaVersion(FrameData.SCHEMA_VERSION_V2);
        frame.setCalibration(calibration);

        Set<Integer> idsInFrame = new HashSet<>();
        int playerCount = 0;
        int ballCount = 0;
        for (int i = 0; i < entityDTOs.size(); i++) {
            EntityDTO dto = entityDTOs.get(i);
            int entityPosition = i + 1;
            Entity entity = validateAndMapV2Entity(dto, frameId, entityPosition, idsInFrame, entityTypeById);
            if (entity instanceof Player) {
                playerCount++;
                if (playerCount > V2_MAX_PLAYERS_PER_FRAME) {
                    throw new InvalidTrackingDataException(
                            "Frame (frame_id=" + frameId + ") exceeds maximum of " + V2_MAX_PLAYERS_PER_FRAME + " players");
                }
            } else if (entity instanceof Ball) {
                ballCount++;
                if (ballCount > V2_MAX_BALLS_PER_FRAME) {
                    throw new InvalidTrackingDataException(
                            "Frame (frame_id=" + frameId + ") contains more than " + V2_MAX_BALLS_PER_FRAME + " ball");
                }
            }
            frame.addEntity(entity);
        }
        return frame;
    }

    private CalibrationDTO readV2CalibrationDTO(JsonParser json, int framePosition) throws IOException {
        Set<String> seen = new HashSet<>();
        String source = null;
        boolean hasSource = false;
        Double disagreementMetres = null;
        boolean hasDisagreement = false;

        while (json.nextToken() != JsonToken.END_OBJECT) {
            String field = json.currentName();
            if (!seen.add(field)) {
                throw new InvalidTrackingDataException(
                        "Duplicate JSON key \"" + sanitizeField(field) + "\" in calibration of frame at position " + framePosition);
            }
            JsonToken token = json.nextToken();
            switch (field) {
                case "source" -> {
                    hasSource = true;
                    if (token != JsonToken.VALUE_STRING) {
                        throw new InvalidTrackingDataException(
                                "Frame at position " + framePosition + " has invalid \"calibration.source\": expected string");
                    }
                    source = json.getText();
                }
                case "disagreement_metres" -> {
                    hasDisagreement = true;
                    if (token == JsonToken.VALUE_NULL) {
                        disagreementMetres = null;
                    } else {
                        disagreementMetres = readStrictFiniteDouble(
                                json, token, "frames[" + (framePosition - 1) + "].calibration.disagreement_metres");
                    }
                }
                default -> throw UnrecognizedPropertyException.from(
                        json, CalibrationDTO.class, field, List.of("source", "disagreement_metres"));
            }
        }

        if (!hasSource) {
            throw new InvalidTrackingDataException(
                    "Frame at position " + framePosition + " calibration is missing required field \"source\"");
        }
        if (!hasDisagreement) {
            throw new InvalidTrackingDataException(
                    "Frame at position " + framePosition + " calibration is missing required field \"disagreement_metres\"");
        }
        return new CalibrationDTO(source, disagreementMetres);
    }

    private FrameCalibration validateAndMapCalibration(CalibrationDTO dto, int frameId,
                                                       V2EnumWarningTracker enumWarnings) throws InvalidTrackingDataException {
        Optional<CalibrationSource> parsed = CalibrationSource.parseWireValue(dto.source());
        CalibrationSource source;
        if (parsed.isPresent()) {
            source = parsed.get();
        } else {
            enumWarnings.recordUnknownCalibrationSource(frameId, dto.source());
            source = CalibrationSource.UNKNOWN;
        }

        Double disagreement = dto.disagreementMetres();
        if (disagreement != null) {
            if (!Double.isFinite(disagreement) || disagreement < 0.0 || disagreement > V2_MAX_DISAGREEMENT_METRES) {
                throw new InvalidTrackingDataException(
                        "Frame (frame_id=" + frameId + ") \"calibration.disagreement_metres\" must be in [0, 1000]");
            }
            if (source != CalibrationSource.PROPAGATED_BLENDED) {
                throw new InvalidTrackingDataException(
                        "Frame (frame_id=" + frameId
                                + ") \"calibration.disagreement_metres\" is only allowed when source is \"propagated_blended\"");
            }
        }
        return new FrameCalibration(source, disagreement);
    }

    private List<EntityDTO> readV2EntitiesArray(JsonParser json, int framePosition) throws IOException {
        List<EntityDTO> entities = new ArrayList<>();
        int entityPosition = 0;
        while (json.nextToken() != JsonToken.END_ARRAY) {
            entityPosition++;
            if (entityPosition > V2_MAX_ENTITIES_PER_FRAME) {
                throw new InvalidTrackingDataException(
                        "Frame at position " + framePosition + " exceeds maximum of "
                                + V2_MAX_ENTITIES_PER_FRAME + " entities");
            }
            if (json.currentToken() != JsonToken.START_OBJECT) {
                throw new InvalidTrackingDataException(
                        "Entity at position " + entityPosition + " of frame at position "
                                + framePosition + " must be a JSON object");
            }
            entities.add(readV2EntityDTO(json, framePosition, entityPosition));
        }
        return entities;
    }

    private EntityDTO readV2EntityDTO(JsonParser json, int framePosition, int entityPosition) throws IOException {
        Set<String> seen = new HashSet<>();
        String type = null;
        Integer id = null;
        Double x = null;
        Double y = null;
        Integer teamId = null;
        boolean hasTeamIdKey = false;
        Double confidence = null;
        boolean hasConfidenceKey = false;
        Boolean clamped = null;
        boolean hasClampedKey = false;
        String prefix = "frames[" + (framePosition - 1) + "].entities[" + (entityPosition - 1) + "]";

        while (json.nextToken() != JsonToken.END_OBJECT) {
            String field = json.currentName();
            if (!seen.add(field)) {
                throw new InvalidTrackingDataException(
                        "Duplicate JSON key \"" + sanitizeField(field) + "\" in " + prefix);
            }
            JsonToken token = json.nextToken();
            switch (field) {
                case "id" -> id = readStrictInt(json, token, prefix + ".id");
                case "type" -> {
                    if (token != JsonToken.VALUE_STRING) {
                        throw new InvalidTrackingDataException(
                                "Invalid value for \"" + prefix + ".type\": expected string");
                    }
                    type = json.getText();
                }
                case "team_id" -> {
                    hasTeamIdKey = true;
                    if (token == JsonToken.VALUE_NULL) {
                        teamId = null;
                    } else {
                        teamId = readStrictInt(json, token, prefix + ".team_id");
                    }
                }
                case "x" -> x = readStrictFiniteDouble(json, token, prefix + ".x");
                case "y" -> y = readStrictFiniteDouble(json, token, prefix + ".y");
                case "confidence" -> {
                    hasConfidenceKey = true;
                    if (token == JsonToken.VALUE_NULL) {
                        confidence = null;
                    } else {
                        confidence = readStrictFiniteDouble(json, token, prefix + ".confidence");
                    }
                }
                case "clamped" -> {
                    hasClampedKey = true;
                    if (token == JsonToken.VALUE_NULL) {
                        clamped = null;
                    } else {
                        clamped = readStrictBoolean(token, prefix + ".clamped");
                    }
                }
                default -> throw UnrecognizedPropertyException.from(
                        json, EntityDTO.class, field,
                        List.of("id", "type", "team_id", "x", "y", "confidence", "clamped"));
            }
        }

        if (id == null) {
            throw new InvalidTrackingDataException(missingEntityFieldMessage(framePosition, entityPosition, "id"));
        }
        if (type == null) {
            throw new InvalidTrackingDataException(missingEntityFieldMessage(framePosition, entityPosition, "type"));
        }
        if (!hasTeamIdKey) {
            throw new InvalidTrackingDataException(missingEntityFieldMessage(framePosition, entityPosition, "team_id"));
        }
        if (x == null) {
            throw new InvalidTrackingDataException(missingEntityFieldMessage(framePosition, entityPosition, "x"));
        }
        if (y == null) {
            throw new InvalidTrackingDataException(missingEntityFieldMessage(framePosition, entityPosition, "y"));
        }
        if (!hasConfidenceKey) {
            throw new InvalidTrackingDataException(missingEntityFieldMessage(framePosition, entityPosition, "confidence"));
        }
        if (!hasClampedKey) {
            throw new InvalidTrackingDataException(missingEntityFieldMessage(framePosition, entityPosition, "clamped"));
        }

        return new EntityDTO(type, id, x, y, teamId, confidence, clamped);
    }

    private static String missingEntityFieldMessage(int frameId, int entityPosition, String field) {
        return "Entity at position " + entityPosition + " of frame (frame_id=" + frameId
                + ") is missing the required field \"" + field + "\"";
    }

    private Entity validateAndMapV2Entity(EntityDTO dto, int frameId, int entityPosition,
                                          Set<Integer> idsInFrame, Map<Integer, String> entityTypeById)
            throws InvalidTrackingDataException {
        String type = dto.type();
        int id = dto.id();
        if (!"player".equals(type) && !"ball".equals(type) && !"referee".equals(type)) {
            throw new InvalidTrackingDataException(
                    "Entity at position " + entityPosition + " of frame (frame_id=" + frameId
                            + ") has invalid \"type\": expected \"ball\", \"player\", or \"referee\"");
        }
        if (!idsInFrame.add(id)) {
            throw new InvalidTrackingDataException(
                    "Frame (frame_id=" + frameId + ") contains duplicate entity id " + id);
        }
        String previousType = entityTypeById.putIfAbsent(id, type);
        if (previousType != null && !previousType.equals(type)) {
            throw new InvalidTrackingDataException(
                    "Entity id " + id + " changed type from \"" + previousType + "\" to \"" + type
                            + "\" at frame (frame_id=" + frameId + ")");
        }

        if ("ball".equals(type)) {
            if (id != 0) {
                throw new InvalidTrackingDataException(
                        "Ball entity at frame (frame_id=" + frameId + ") must have id 0");
            }
            if (dto.teamId() != null) {
                throw new InvalidTrackingDataException(
                        "Ball entity at frame (frame_id=" + frameId + ") must have \"team_id\": null");
            }
        } else if ("player".equals(type)) {
            if (id < 1) {
                throw new InvalidTrackingDataException(
                        "Player entity at frame (frame_id=" + frameId + ") must have id >= 1");
            }
            if (dto.teamId() == null || (dto.teamId() != 1 && dto.teamId() != 2)) {
                throw new InvalidTrackingDataException(
                        "Player entity " + id + " at frame (frame_id=" + frameId
                                + ") must have \"team_id\" 1 or 2");
            }
        } else {
            if (id < 1000) {
                throw new InvalidTrackingDataException(
                        "Referee entity at frame (frame_id=" + frameId + ") must have id >= 1000");
            }
            if (dto.teamId() != null) {
                throw new InvalidTrackingDataException(
                        "Referee entity " + id + " at frame (frame_id=" + frameId + ") must have \"team_id\": null");
            }
        }

        double x = dto.x();
        double y = dto.y();
        if (x < 0.0 || x > PITCH_LENGTH_METRES || y < 0.0 || y > PITCH_WIDTH_METRES) {
            throw new InvalidTrackingDataException(
                    "Entity " + id + " at frame (frame_id=" + frameId
                            + ") has out-of-range coordinates (expected x in [0, 105], y in [0, 68])");
        }

        Double confidence = dto.confidence();
        if (confidence != null && (!Double.isFinite(confidence) || confidence < 0.0 || confidence > 1.0)) {
            throw new InvalidTrackingDataException(
                    "Entity " + id + " at frame (frame_id=" + frameId
                            + ") has out-of-range \"confidence\" (expected [0, 1] or null)");
        }

        Entity entity = switch (type) {
            case "player" -> new Player(id, x, y, dto.teamId());
            case "ball" -> new Ball(id, x, y);
            default -> new Referee(id, x, y);
        };
        entity.setConfidence(confidence);
        entity.setClamped(dto.clamped());
        return entity;
    }

    private static int readStrictInt(JsonParser json, JsonToken token, String fieldPath) throws IOException {
        if (token != JsonToken.VALUE_NUMBER_INT) {
            throw new InvalidTrackingDataException(
                    "Invalid value for \"" + fieldPath + "\": expected integer");
        }
        long val = json.getLongValue();
        if (val < Integer.MIN_VALUE || val > Integer.MAX_VALUE) {
            throw new InvalidTrackingDataException(
                    "Invalid value for \"" + fieldPath + "\": integer out of 32-bit range");
        }
        return (int) val;
    }

    private static double readStrictFiniteDouble(JsonParser json, JsonToken token, String fieldPath) throws IOException {
        if (token != JsonToken.VALUE_NUMBER_INT && token != JsonToken.VALUE_NUMBER_FLOAT) {
            throw new InvalidTrackingDataException(
                    "Invalid value for \"" + fieldPath + "\": expected finite number");
        }
        double val = json.getDoubleValue();
        if (!Double.isFinite(val)) {
            throw new InvalidTrackingDataException(
                    "Invalid value for \"" + fieldPath + "\": expected finite number");
        }
        return val;
    }

    private static boolean readStrictBoolean(JsonToken token, String fieldPath) throws InvalidTrackingDataException {
        if (token == JsonToken.VALUE_TRUE) {
            return true;
        }
        if (token == JsonToken.VALUE_FALSE) {
            return false;
        }
        throw new InvalidTrackingDataException(
                "Invalid value for \"" + fieldPath + "\": expected boolean");
    }

    private static String sanitizeField(String field) {
        return LogSanitizer.sanitize(field, MAX_ERROR_FIELD_LENGTH);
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

        if (e instanceof StreamConstraintsException) {
            return "JSON structural limit exceeded" + location;
        }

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
            String orig = e.getOriginalMessage();
            if (orig != null && orig.contains("Duplicate field")) {
                return "duplicate JSON key" + location;
            }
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
        if (targetType == TrackingFileDTO.class || targetType == FrameDataDTO.class || targetType == EntityDTO.class
                || targetType == V1FrameDataDTO.class || targetType == V1EntityDTO.class
                || targetType == CalibrationDTO.class || targetType == SegmentDTO.class) {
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

    private List<FrameData> readV1FrameArray(JsonParser json, boolean retainFrames) throws IOException {
        List<FrameData> frames = new ArrayList<>();
        Set<FrameData> framesWithAdjustedBall = new HashSet<>();
        int frameCount = 0;

        CoordinateSanitizer sanitizer = new CoordinateSanitizer();
        FrameIntegrityChecker checker = new FrameIntegrityChecker();
        UnknownTypeWarningTracker unknownTypes = new UnknownTypeWarningTracker();

        try {
            while (json.nextToken() != JsonToken.END_ARRAY) {
                V1FrameDataDTO dto;
                try {
                    dto = v1FrameReader.readValue(json);
                } catch (JsonMappingException e) {
                    e.prependPath(List.class, frameCount);
                    e.prependPath(TrackingFileDTO.class, "frames");
                    throw e;
                }
                FrameData frame = mapV1Frame(dto, ++frameCount, sanitizer, checker, unknownTypes, framesWithAdjustedBall);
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

    private FrameData mapV1Frame(V1FrameDataDTO dto, int framePosition, CoordinateSanitizer sanitizer,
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
        frame.setSchemaVersion(FrameData.SCHEMA_VERSION_V1);
        frame.setCalibration(FrameCalibration.V1_DEFAULT);

        checker.startFrame();

        if (dto.entities() != null) {
            int entityPosition = 0;
            for (V1EntityDTO entityDTO : dto.entities()) {
                entityPosition++;

                if (entityDTO == null) {
                    throw new InvalidTrackingDataException(
                        "Entity at position " + entityPosition + " of frame (frame_id=" + frameId
                            + ") must not be null"
                    );
                }

                Entity entity = mapV1Entity(entityDTO, sanitizer, unknownTypes, frameId, entityPosition);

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

    private void requireField(Object value, String field, int frameId, int entityPosition) throws InvalidTrackingDataException {
        if (value == null) {
            throw new InvalidTrackingDataException(
                "Entity at position " + entityPosition + " of frame (frame_id=" + frameId
                    + ") is missing the required field \"" + field + "\""
            );
        }
    }

    private Entity mapV1Entity(V1EntityDTO dto, CoordinateSanitizer sanitizer, UnknownTypeWarningTracker unknownTypes,
                               int frameId, int entityPosition) throws InvalidTrackingDataException {
        requireField(dto.type(), "type", frameId, entityPosition);
        requireField(dto.id(), "id", frameId, entityPosition);
        requireField(dto.x(), "x", frameId, entityPosition);
        requireField(dto.y(), "y", frameId, entityPosition);

        String normalizedType = dto.type().toLowerCase(Locale.ROOT);
        if ("player".equals(normalizedType)) {
            requireField(dto.teamId(), "team_id", frameId, entityPosition);
        } else if (!"ball".equals(normalizedType) && !"referee".equals(normalizedType)) {
            unknownTypes.record(frameId, dto.type(), dto.id());
            return null;
        }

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

    private static final class BoundedInputStream extends FilterInputStream {
        private final long maxBytes;
        private long bytesRead = 0;

        BoundedInputStream(InputStream in, long maxBytes) {
            super(in);
            this.maxBytes = maxBytes;
        }

        @Override
        public int read() throws IOException {
            int b = super.read();
            if (b >= 0) {
                count(1);
            }
            return b;
        }

        @Override
        public int read(byte[] b, int off, int len) throws IOException {
            int n = super.read(b, off, len);
            if (n > 0) {
                count(n);
            }
            return n;
        }

        private void count(int n) throws InvalidTrackingDataException {
            bytesRead += n;
            if (bytesRead > maxBytes) {
                throw new InvalidTrackingDataException(
                        "Tracking file exceeds maximum allowed size of 640 MiB");
            }
        }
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

    private static final class V2EnumWarningTracker {
        private int count = 0;

        void recordUnknownCalibrationSource(int frameId, String rawSource) {
            count++;
            if (count <= MAX_V2_ENUM_WARNINGS) {
                String rawMsg = "Frame " + frameId + ": unknown calibration.source '" + rawSource + "', mapped to unknown";
                logger.warn(LogSanitizer.sanitize(rawMsg, MAX_V2_ENUM_WARN_MESSAGE_LENGTH));
            }
        }

        void recordUnknownSegmentReason(int segmentIndex, String rawReason) {
            count++;
            if (count <= MAX_V2_ENUM_WARNINGS) {
                String rawMsg = "Segment " + segmentIndex + ": unknown reason '" + rawReason + "', mapped to unknown";
                logger.warn(LogSanitizer.sanitize(rawMsg, MAX_V2_ENUM_WARN_MESSAGE_LENGTH));
            }
        }

        void logSummaryIfSuppressed() {
            if (count > MAX_V2_ENUM_WARNINGS) {
                int suppressed = count - MAX_V2_ENUM_WARNINGS;
                logger.warn("Mapped {} unknown v2 enum values to 'unknown' ({} additional warnings suppressed)",
                        count, suppressed);
            }
        }
    }
}
