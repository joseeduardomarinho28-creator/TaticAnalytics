import com.taticanalytics.io.JsonFrameParser;
import com.taticanalytics.model.Entity;
import com.taticanalytics.model.FrameData;
import com.taticanalytics.model.HeatmapGrid;
import com.taticanalytics.model.Player;
import com.taticanalytics.model.PlayerStats;
import com.taticanalytics.service.AnalyticsService;
import java.io.InputStream;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.Locale;
import java.util.Set;
import java.util.TreeSet;

/**
 * Computes aggregate Java Core player metrics for one or more contract-v1 tracking JSON files
 * (TA-195).
 *
 * <p>Usage (from repository root, after building {@code java_core} and its classpath):
 * {@code java -cp <classpath> cv_pipeline/java/JavaCoreMetrics.java <tracking.json> [...]}
 */
public class JavaCoreMetrics {
    public static void main(String[] args) throws Exception {
        if (args.length == 0) {
            throw new IllegalArgumentException(
                    "Usage: JavaCoreMetrics <tracking.json> [<tracking2.json> ...]");
        }
        for (String path : args) {
            JsonFrameParser parser = new JsonFrameParser();
            List<FrameData> frames;
            try (InputStream in = Files.newInputStream(Path.of(path))) {
                frames = parser.parseUpload(in);
            }
            AnalyticsService service = new AnalyticsService();
            Set<Integer> playerIds = new TreeSet<>();
            for (FrameData frame : frames) {
                for (Entity entity : frame.getEntities()) {
                    if (entity instanceof Player player) {
                        playerIds.add(player.getId());
                    }
                }
            }
            double totalDistance = 0.0;
            double totalHeatmapSeconds = 0.0;
            int playersWithMaxSpeed = 0;
            int totalSprints = 0;
            for (int pid : playerIds) {
                PlayerStats stats = service.calculatePlayerStats(frames, pid);
                totalDistance += stats.getTotalDistance();
                if (stats.getMaxSpeed() != null) {
                    playersWithMaxSpeed++;
                }
                totalSprints += stats.getSprintCount();
                HeatmapGrid heatmap = service.generatePlayerHeatmap(frames, pid);
                for (double[] row : heatmap.getGrid()) {
                    for (double cell : row) {
                        totalHeatmapSeconds += cell;
                    }
                }
            }
            System.out.printf(
                    Locale.ROOT,
                    "%s -> players=%d totalDistance=%.2f m heatmap=%.3f s withMaxSpeed=%d sprints=%d%n",
                    path,
                    playerIds.size(),
                    totalDistance,
                    totalHeatmapSeconds,
                    playersWithMaxSpeed,
                    totalSprints);
        }
    }
}
