package com.taticanalytics.service;

import com.fasterxml.jackson.annotation.JsonInclude;
import com.fasterxml.jackson.annotation.JsonProperty;
import com.taticanalytics.model.Entity;
import com.taticanalytics.model.FrameData;
import com.taticanalytics.model.Player;

import java.util.ArrayList;
import java.util.List;
import java.util.Locale;

/** A compact copy of the entity positions in the frames whose ids fall inside {@code [from, to]}. */
public record FrameWindow(List<Frame> frames) {
    /** Largest range of frame ids, and largest number of frames, one request can return. */
    public static final int MAX_FRAMES = 300;
    /**
     * Largest number of entities returned per frame: far above 22 players, a ball and the officials. With
     * {@link #MAX_FRAMES} and fields of bounded length, it also keeps every response under 3 MiB.
     */
    public static final int MAX_ENTITIES_PER_FRAME = 64;

    public record Frame(@JsonProperty("frame_id") int frameId, double timestamp, List<Position> entities) {}

    public record Position(int id, String type,
                           @JsonProperty("team_id") @JsonInclude(JsonInclude.Include.ALWAYS) Integer teamId,
                           double x, double y) {}

    /**
     * Reads only the requested positions of the list: the tracking contract numbers frames from 1 without
     * gaps, so frame {@code n} is at index {@code n - 1}. A frame found elsewhere is left out, as the
     * calibration of such a match is refused as well.
     */
    public static FrameWindow of(List<FrameData> frames, int from, int to) {
        List<Frame> window = new ArrayList<>();
        // Added as a long: a start near Integer.MAX_VALUE must not wrap around.
        int last = (int) Math.min(Math.min(to, frames.size()), (long) from + MAX_FRAMES - 1);
        for (int id = from; id <= last; id++) {
            FrameData frame = frames.get(id - 1);
            if (frame.getFrameId() == id) {
                window.add(new Frame(id, frame.getTimestamp(), frame.getEntities().stream()
                        .limit(MAX_ENTITIES_PER_FRAME).map(FrameWindow::position).toList()));
            }
        }
        return new FrameWindow(window);
    }

    private static Position position(Entity entity) {
        Integer team = entity instanceof Player player ? player.getTeamId() : null;
        return new Position(entity.getId(), entity.getClass().getSimpleName().toLowerCase(Locale.ROOT), team,
                entity.getX(), entity.getY());
    }
}
