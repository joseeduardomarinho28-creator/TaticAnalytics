import java.util.ArrayList;
import java.util.List;
import java.util.Map;

import com.taticanalytics.model.Ball;
import com.taticanalytics.model.FrameData;
import com.taticanalytics.model.HeatmapGrid;
import com.taticanalytics.model.Player;
import com.taticanalytics.model.PlayerStats;
import com.taticanalytics.model.Referee;
import com.taticanalytics.model.TrackedEntitySummary;
import com.taticanalytics.service.AnalyticsService;
import com.taticanalytics.service.event.PossessionTimelineObserver;

/**
 * Consumer of the core JAR (TA-86). It lives outside src/, so Maven never compiles it,
 * and it runs with the core JAR as the only classpath entry: no Spring, no Jackson.
 */
public class CoreConsumer {

    public static void main(String[] args) {
        AnalyticsService analytics = new AnalyticsService();
        PossessionTimelineObserver timeline = new PossessionTimelineObserver();
        analytics.addPossessionObserver(timeline);

        // Player 7 walks 3 m and then 4 m, one step every 0.5 s, keeping the ball.
        List<FrameData> frames = new ArrayList<>();
        double[][] path = {{10, 10}, {13, 10}, {13, 14}};
        for (int i = 0; i < path.length; i++) {
            FrameData frame = new FrameData(i, i * 0.5);
            frame.addEntity(new Player(7, path[i][0], path[i][1], 1));
            frame.addEntity(new Ball(0, path[i][0], path[i][1]));
            frame.addEntity(new Referee(99, 50, 30));
            frames.add(frame);
        }

        PlayerStats stats = analytics.calculatePlayerStats(frames, 7);
        check("distance (m)", 7.0, stats.getTotalDistance());
        check("max speed (m/s)", 8.0, stats.getMaxSpeed());

        Map<Integer, Double> perPlayer = analytics.calculatePossessionTimePerPlayer(frames);
        check("player possession (s)", Map.of(7, 1.0), perPlayer);
        check("team possession (s)", Map.of(1, 1.0), analytics.calculatePossessionTimePerTeam(frames));
        check("possession changes", 1, timeline.getEvents().size());
        analytics.removePossessionObserver(timeline);

        HeatmapGrid heatmap = analytics.generatePlayerHeatmap(frames, 7, 1, 1, 105, 68);
        check("heatmap time (s)", 1.0, heatmap.getGrid()[0][0]);

        List<TrackedEntitySummary> entities = analytics.listEntities(frames);
        check("entities", List.of(
                new TrackedEntitySummary(0, "ball", null, 3),
                new TrackedEntitySummary(7, "player", 1, 3),
                new TrackedEntitySummary(99, "referee", null, 3)), entities);

        System.out.println("Core JAR consumer: OK");
    }

    private static void check(String label, Object expected, Object actual) {
        if (!expected.equals(actual)) {
            throw new AssertionError(label + ": expected " + expected + ", got " + actual);
        }
        System.out.println(label + " = " + actual);
    }
}
