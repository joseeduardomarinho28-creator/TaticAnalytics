package com.taticanalytics.service;

import com.fasterxml.jackson.annotation.JsonFormat;
import com.fasterxml.jackson.core.JsonParser;
import com.fasterxml.jackson.core.JsonToken;
import com.fasterxml.jackson.databind.DeserializationContext;
import com.fasterxml.jackson.databind.JsonDeserializer;
import com.fasterxml.jackson.databind.annotation.JsonDeserialize;

import java.io.IOException;
import java.io.InputStream;
import java.time.Instant;
import java.util.List;
import java.util.Optional;

public interface MatchLibrary {
    record Metadata(String homeTeam, String awayTeam, String competition,
                    @JsonDeserialize(using = TeamIdDeserializer.class) Integer homeTeamId) {
        public Metadata(String homeTeam, String awayTeam, String competition) {
            this(homeTeam, awayTeam, competition, null);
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
        }

        private static String validate(String value, String field) {
            String trimmed = value == null ? "" : value.replaceAll("(?U)\\A\\s++|(?<!\\s)\\s++\\z", "");
            if (trimmed.isEmpty() || trimmed.length() > 120) {
                throw new IllegalArgumentException(field + " must contain 1 to 120 characters");
            }
            return trimmed;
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
