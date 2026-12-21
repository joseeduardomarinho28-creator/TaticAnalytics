package com.taticanalytics.service;

import com.fasterxml.jackson.annotation.JsonInclude;
import com.fasterxml.jackson.annotation.JsonProperty;
import com.taticanalytics.model.Entity;
import com.taticanalytics.model.FrameData;
import com.taticanalytics.model.Player;

import java.util.List;
import java.util.Locale;

/** A compact copy of the entity positions in the frames whose ids fall inside {@code [from, to]}. */
public record FrameWindow(List<Frame> frames) {
    /** Largest range of frame ids, and largest number of frames, one request can return. */
    public static final int MAX_FRAMES = 300;

    public record Frame(@JsonProperty("frame_id") int frameId, double timestamp, List<Position> entities) {}

    public record Position(int id, String type,
                           @JsonProperty("team_id") @JsonInclude(JsonInclude.Include.ALWAYS) Integer teamId,
                           double x, double y) {}

    public static FrameWindow of(List<FrameData> frames, int from, int to) {
        return new FrameWindow(frames.stream()
                .filter(frame -> frame.getFrameId() >= from && frame.getFrameId() <= to)
                .limit(MAX_FRAMES)
                .map(frame -> new Frame(frame.getFrameId(), frame.getTimestamp(),
                        frame.getEntities().stream().map(FrameWindow::position).toList()))
                .toList());
    }

    private static Position position(Entity entity) {
        Integer team = entity instanceof Player player ? player.getTeamId() : null;
        return new Position(entity.getId(), entity.getClass().getSimpleName().toLowerCase(Locale.ROOT), team,
                entity.getX(), entity.getY());
    }
}
