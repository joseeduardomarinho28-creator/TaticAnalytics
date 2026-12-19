package com.taticanalytics.service;

import com.fasterxml.jackson.annotation.JsonFormat;
import com.fasterxml.jackson.annotation.JsonIgnoreProperties;
import com.fasterxml.jackson.annotation.JsonInclude;
import com.fasterxml.jackson.core.JsonParser;
import com.fasterxml.jackson.core.JsonToken;
import com.fasterxml.jackson.databind.DeserializationContext;
import com.fasterxml.jackson.databind.JsonDeserializer;
import com.fasterxml.jackson.databind.annotation.JsonDeserialize;

import java.io.IOException;
import java.io.InputStream;
import java.time.Instant;
import java.util.List;
import java.util.Locale;
import java.util.Optional;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

public interface MatchLibrary {
    @JsonIgnoreProperties(ignoreUnknown = true)
    record Metadata(String homeTeam, String awayTeam, String competition,
                    @JsonDeserialize(using = TeamIdDeserializer.class) Integer homeTeamId,
                    @JsonDeserialize(using = ColorDeserializer.class)
                    @JsonInclude(JsonInclude.Include.NON_NULL) String homeTeamColor,
                    @JsonDeserialize(using = ColorDeserializer.class)
                    @JsonInclude(JsonInclude.Include.NON_NULL) String awayTeamColor) {
        private static final Pattern HEX_SHORT = Pattern.compile("^#([0-9a-fA-F]{3})$");
        private static final Pattern HEX_LONG = Pattern.compile("^#([0-9a-fA-F]{6})$");
        private static final Pattern RGB_COMMA = Pattern.compile("^(?i)rgb\\([ \\t]*([0-9]{1,3})[ \\t]*,[ \\t]*([0-9]{1,3})[ \\t]*,[ \\t]*([0-9]{1,3})[ \\t]*\\)$");
        private static final Pattern RGB_SPACE = Pattern.compile("^(?i)rgb\\([ \\t]*([0-9]{1,3})[ \\t]+([0-9]{1,3})[ \\t]+([0-9]{1,3})[ \\t]*\\)$");

        public Metadata(String homeTeam, String awayTeam, String competition) {
            this(homeTeam, awayTeam, competition, null, null, null);
        }

        public Metadata(String homeTeam, String awayTeam, String competition, Integer homeTeamId) {
            this(homeTeam, awayTeam, competition, homeTeamId, null, null);
        }

        public Metadata {
            homeTeam = validate(homeTeam, "homeTeam");
            awayTeam = validate(awayTeam, "awayTeam");
            if (competition != null) {
                competition = validate(competition, "competition");
            }
            if (homeTeamId != null && homeTeamId != 1 && homeTeamId != 2) {
                throw new IllegalArgumentException("homeTeamId must be 1, 2, or null");
            }
            homeTeamColor = normalizeColor(homeTeamColor, "homeTeamColor");
            awayTeamColor = normalizeColor(awayTeamColor, "awayTeamColor");
        }

        private static String normalizeColor(String value, String field) {
            if (value == null) {
                return null;
            }
            if (value.length() > 64) {
                throw new IllegalArgumentException(field + " must be a valid hex or rgb() color");
            }
            for (int i = 0; i < value.length(); i++) {
                char ch = value.charAt(i);
                if (ch < 0x20 || ch >= 0x7f) {
                    if (ch != '\t') {
                        throw new IllegalArgumentException(field + " must be a valid hex or rgb() color");
                    }
                }
            }
            String trimmed = value.trim();
            if (trimmed.isEmpty()) {
                return null;
            }
            if (trimmed.length() > 32) {
                throw new IllegalArgumentException(field + " must be a valid hex or rgb() color");
            }
            Matcher shortMatch = HEX_SHORT.matcher(trimmed);
            if (shortMatch.matches()) {
                String hex = shortMatch.group(1).toLowerCase(Locale.ROOT);
                return "#" + hex.charAt(0) + hex.charAt(0)
                        + hex.charAt(1) + hex.charAt(1)
                        + hex.charAt(2) + hex.charAt(2);
            }
            Matcher longMatch = HEX_LONG.matcher(trimmed);
            if (longMatch.matches()) {
                return "#" + longMatch.group(1).toLowerCase(Locale.ROOT);
            }
            Matcher rgbMatch = RGB_COMMA.matcher(trimmed);
            if (!rgbMatch.matches()) {
                rgbMatch = RGB_SPACE.matcher(trimmed);
            }
            if (rgbMatch.matches()) {
                int r = Integer.parseInt(rgbMatch.group(1));
                int g = Integer.parseInt(rgbMatch.group(2));
                int b = Integer.parseInt(rgbMatch.group(3));
                if (r <= 255 && g <= 255 && b <= 255) {
                    return String.format(Locale.ROOT, "#%02x%02x%02x", r, g, b);
                }
            }
            throw new IllegalArgumentException(field + " must be a valid hex or rgb() color");
        }

        private static String validate(String value, String field) {
            String trimmed = value == null ? "" : value.replaceAll("(?U)\\A\\s++|(?<!\\s)\\s++\\z", "");
            if (trimmed.isEmpty() || trimmed.length() > 120) {
                throw new IllegalArgumentException(field + " must contain 1 to 120 characters");
            }
            return trimmed;
        }
    }

    final class ColorDeserializer extends JsonDeserializer<String> {
        @Override
        public String deserialize(JsonParser parser, DeserializationContext context) throws IOException {
            if (!parser.hasToken(JsonToken.VALUE_STRING)) {
                return context.reportInputMismatch(String.class, "Team color must be a string or null");
            }
            return parser.getText();
        }
    }

    final class TeamIdDeserializer extends JsonDeserializer<Integer> {
        @Override
        public Integer deserialize(JsonParser parser, DeserializationContext context) throws IOException {
            if (!parser.hasToken(JsonToken.VALUE_NUMBER_INT)) {
                return context.reportInputMismatch(Integer.class, "homeTeamId must be an integer or null");
            }
            return parser.getIntValue();
        }
    }

    record Entry(String id, Metadata metadata, @JsonFormat(shape = JsonFormat.Shape.STRING) Instant savedAt, String trackingSha256,
                 SourceVideo sourceVideo, List<String> supersededHashes) {}
    record SaveResult(Entry entry, boolean created, boolean replaced) {
        public SaveResult(Entry entry, boolean created) {
            this(entry, created, false);
        }
    }

    record SourceVideo(String fileName, Long fileSizeBytes, String fingerprintSha256) {}

    default SaveResult save(InputStream tracking, Metadata metadata) throws IOException {
        return save(tracking, metadata, null, null, null, null);
    }

    SaveResult save(InputStream tracking, Metadata metadata, SourceVideo sourceVideo, String expectedHash,
                    String replaceId, String replaceHash) throws IOException;
    List<Entry> list() throws IOException;
    Optional<Entry> edit(String id, Metadata metadata) throws IOException;
    boolean delete(String id) throws IOException;
    <T> Optional<T> readTracking(String id, TrackingReader<T> reader) throws IOException;

    @FunctionalInterface
    interface TrackingReader<T> {
        T read(InputStream input) throws IOException;
    }
}
