package com.taticanalytics.service;

import com.fasterxml.jackson.annotation.JsonFormat;

import java.io.IOException;
import java.io.InputStream;
import java.time.Instant;
import java.util.List;
import java.util.Optional;

public interface MatchLibrary {
    record Metadata(String homeTeam, String awayTeam, String competition) {
        public Metadata {
            homeTeam = validate(homeTeam, "homeTeam");
            awayTeam = validate(awayTeam, "awayTeam");
            if (competition != null) {
                competition = validate(competition, "competition");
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

    record Entry(String id, Metadata metadata, @JsonFormat(shape = JsonFormat.Shape.STRING) Instant savedAt) {}
    record SaveResult(Entry entry, boolean created) {}

    SaveResult save(InputStream tracking, Metadata metadata) throws IOException;
    List<Entry> list() throws IOException;
    Optional<Entry> edit(String id, Metadata metadata) throws IOException;
    boolean delete(String id) throws IOException;
    <T> Optional<T> readTracking(String id, TrackingReader<T> reader) throws IOException;

    @FunctionalInterface
    interface TrackingReader<T> {
        T read(InputStream input) throws IOException;
    }
}
