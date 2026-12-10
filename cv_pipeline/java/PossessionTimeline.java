import java.io.IOException;
import java.io.InputStream;
import java.io.PrintWriter;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

import com.taticanalytics.io.JsonFrameParser;
import com.taticanalytics.model.FrameData;
import com.taticanalytics.service.event.PossessionChangeEvent;
import com.taticanalytics.service.strategy.MetricParams;
import com.taticanalytics.service.strategy.PossessionStrategy;
import com.taticanalytics.util.MatchConstants;

/**
 * Writes the team possession of the Java Core frame by frame, for the annotated video (TA-128).
 *
 * <p>It holds no possession rule. One pass of the core's per-team strategy reports the totals after each
 * frame: the seconds of row N are what the core returns for the first N frames, so the last row equals
 * {@code GET /api/v1/analytics/possession/teams} for the same file. The holder comes from the events of
 * the same pass.
 *
 * <p>Usage (source launcher, with the core classes and dependencies on the classpath):
 * {@code java -cp <classpath> PossessionTimeline.java tracking.json timeline.csv}
 */
public class PossessionTimeline {

    public static void main(String[] args) throws IOException {
        if (args.length != 2) {
            throw new IllegalArgumentException("Usage: PossessionTimeline <tracking.json> <timeline.csv>");
        }
        JsonFrameParser parser = new JsonFrameParser(Boolean.getBoolean(JsonFrameParser.INFERENCE_PROPERTY));
        List<FrameData> frames;
        try (InputStream input = Files.newInputStream(Path.of(args[0]))) {
            frames = parser.parseUpload(input);
        }

        Map<Integer, PossessionChangeEvent> changes = new HashMap<>();
        try (PrintWriter out = new PrintWriter(Files.newBufferedWriter(Path.of(args[1]), StandardCharsets.UTF_8))) {
            out.println("frame_id,team_1_seconds,team_2_seconds,holder_team");
            Integer[] holder = new Integer[1];
            PossessionStrategy.perTeam().calculate(
                    frames,
                    MetricParams.forPossession(
                            MatchConstants.BALL_CONTROL_RADIUS, MatchConstants.POSSESSION_CONFIRMATION_SECONDS),
                    event -> changes.put(event.frameId(), event),
                    (frame, seconds) -> {
                        int frameId = frame.getFrameId();
                        PossessionChangeEvent change = changes.remove(frameId);
                        if (change != null) {
                            holder[0] = change.teamId();
                        }
                        out.println(frameId + "," + seconds.getOrDefault(1, 0.0) + "," + seconds.getOrDefault(2, 0.0)
                                + "," + (holder[0] == null ? "" : holder[0]));
                    });
            if (out.checkError()) {
                throw new IOException("Could not write " + args[1]);
            }
        }
    }
}
