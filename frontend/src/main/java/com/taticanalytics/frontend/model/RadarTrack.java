package com.taticanalytics.frontend.model;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;

import com.taticanalytics.frontend.client.TrackingFileValidator;
import java.io.IOException;
import java.nio.channels.Channels;
import java.nio.channels.FileChannel;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;

public record RadarTrack(double fps, List<Frame> frames) {
    public record Marker(int id, String type, int team, double x, double y) {}
    /** A null source indicates explicitly uncalibrated frames. Legacy files omit provenance. */
    public record Frame(int index, String source, List<Marker> markers) {}

    public static RadarTrack load(Path file) throws IOException {
        // Check the same open file that Jackson will read, before allocating the JSON tree.
        try (var channel = FileChannel.open(file)) {
            TrackingFileValidator.checkSize(channel.size());
            return parse(new ObjectMapper().readTree(Channels.newInputStream(channel)));
        }
    }

    public static RadarTrack parse(JsonNode root) throws IOException {
        double fps = root.path("match_info").path("frame_rate").asDouble(0);
        var rows = root.path("frames");
        if (!Double.isFinite(fps) || fps <= 0 || !rows.isArray() || rows.isEmpty()) {
            throw new IOException("tracking.json • frame_rate / frames");
        }
        List<Frame> frames = new ArrayList<>();
        for (var row : rows) {
            int index = row.path("frame_id").asInt();
            if (index != frames.size() + 1 || !row.path("entities").isArray()) {
                throw new IOException("tracking.json • frame_id / entities");
            }
            var calibration = row.get("calibration");
            String source = calibration == null ? "unknown" :
                    calibration.isObject() ? calibration.path("source").asText("unknown") : null;
            var points = new ArrayList<Marker>();
            if (source != null) {
                for (var entity : row.path("entities")) {
                    double x = entity.path("x").asDouble(Double.NaN);
                    double y = entity.path("y").asDouble(Double.NaN);
                    if (!(x >= 0 && x <= 105 && y >= 0 && y <= 68)) {
                        throw new IOException("tracking.json • x / y • " + index);
                    }
                    points.add(new Marker(entity.path("id").asInt(), entity.path("type").asText(),
                            entity.path("team_id").asInt(), x, y));
                }
            }
            frames.add(new Frame(index, source, List.copyOf(points)));
        }
        return new RadarTrack(fps, List.copyOf(frames));
    }
}
