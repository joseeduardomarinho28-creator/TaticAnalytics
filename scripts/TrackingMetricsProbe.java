import java.nio.file.Path;
import java.util.Map;
import java.util.TreeMap;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.taticanalytics.io.JsonFrameParser;
import com.taticanalytics.model.GameStatus;
import com.taticanalytics.service.AnalyticsService;

/** Runs the normal Java parser and metrics on a local research clip. */
public class TrackingMetricsProbe {
    public static void main(String[] args) throws Exception {
        var frames = new JsonFrameParser().loadFromFile(Path.of(args[0]));
        if (frames.stream().anyMatch(frame -> frame.getGameStatus() != GameStatus.IN_PLAY)) {
            throw new IllegalArgumentException("This comparison requires an IN_PLAY clip");
        }
        var service = new AnalyticsService();
        var result = new TreeMap<Integer, Map<String, Object>>();
        for (var entity : service.listEntities(frames)) {
            if (!"player".equals(entity.type())) {
                continue;
            }
            var stats = service.calculatePlayerStats(frames, entity.id());
            var metrics = new TreeMap<String, Object>();
            metrics.put("distance", stats.getTotalDistance());
            metrics.put("speed", stats.getMaxSpeed());
            metrics.put("heatmap", service.generatePlayerHeatmap(frames, entity.id(), 8, 15, 105, 68).getGrid());
            result.put(entity.id(), metrics);
        }
        new ObjectMapper().writeValue(Path.of(args[1]).toFile(), result);
    }
}
