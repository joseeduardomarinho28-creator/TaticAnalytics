package com.taticanalytics.service.strategy;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.IOException;
import java.util.ArrayList;
import java.util.List;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.EnumSource;

import com.taticanalytics.io.JsonFrameParser;
import com.taticanalytics.model.FrameData;
import com.taticanalytics.model.GameStatus;
import com.taticanalytics.model.Player;
import com.taticanalytics.model.PlayerStats;
import com.taticanalytics.model.Referee;
import com.taticanalytics.service.AnalyticsService;

class SprintStrategyTest {

    private static final int PLAYER_ID = 7;

    @Test
    void countsSprintWhenExactlyAtThresholdForExactMinDuration() {
        // 11 frames at 10 fps -> 10 intervals of 0.1 s = 1.0 s at exactly 7.0 m/s.
        List<FrameData> frames = constantSpeedFrames(1, 0.0, 0.1, 11, 0.0, 7.0);

        assertEquals(1, new AnalyticsService().calculateSprintCount(frames, PLAYER_ID));
    }

    @Test
    void doesNotCountWhenJustUnderSpeedThreshold() {
        // 2.0 s at 6.999 m/s (just under 7.0 m/s).
        List<FrameData> frames = constantSpeedFrames(1, 0.0, 0.1, 21, 0.0, 6.999);

        assertEquals(0, new AnalyticsService().calculateSprintCount(frames, PLAYER_ID));
    }

    @Test
    void doesNotCountWhenJustUnderMinDuration() {
        // 0.9 s at 8.0 m/s (just under 1.0 s).
        List<FrameData> frames = constantSpeedFrames(1, 0.0, 0.1, 10, 0.0, 8.0);

        assertEquals(0, new AnalyticsService().calculateSprintCount(frames, PLAYER_ID));
    }

    @Test
    void mergesSegmentsAcrossShortMissingFrameGapWithoutCountingGapTime() {
        // Segment 1: 0.0..0.5 s (0.5 s measured at 8 m/s)
        // Missing frames: 0.5..0.9 s (0.4 s gap <= 0.5 s default maxGap)
        // Segment 2: 0.9..1.4 s (0.5 s measured at 8 m/s)
        // Total measured = 1.0 s -> 1 sprint.
        List<FrameData> frames = new ArrayList<>();
        frames.addAll(constantSpeedFrames(1, 0.0, 0.1, 6, 0.0, 8.0));
        frames.addAll(constantSpeedFrames(10, 0.9, 0.1, 6, 10.0, 8.0));

        assertEquals(1, new AnalyticsService().calculateSprintCount(frames, PLAYER_ID));
    }

    @Test
    void doesNotCountUnmeasuredGapTimeTowardMinDuration() {
        // Segment 1: 0.4 s measured + 0.4 s gap + Segment 2: 0.4 s measured.
        // Wall-clock span is 1.2 s, but measured time is only 0.8 s (< 1.0 s) -> 0 sprints.
        List<FrameData> frames = new ArrayList<>();
        frames.addAll(constantSpeedFrames(1, 0.0, 0.1, 5, 0.0, 8.0));
        frames.addAll(constantSpeedFrames(9, 0.8, 0.1, 5, 10.0, 8.0));

        assertEquals(0, new AnalyticsService().calculateSprintCount(frames, PLAYER_ID));
    }

    @Test
    void separatesSprintsWhenMissingFrameGapExceedsLimit() {
        // Segment 1: 1.0 s measured at 8 m/s
        // Missing frames: 0.6 s gap (> 0.5 s default maxGap)
        // Segment 2: 1.0 s measured at 8 m/s -> 2 distinct sprints.
        List<FrameData> frames = new ArrayList<>();
        frames.addAll(constantSpeedFrames(1, 0.0, 0.1, 11, 0.0, 8.0));
        frames.addAll(constantSpeedFrames(17, 1.6, 0.1, 11, 20.0, 8.0));

        assertEquals(2, new AnalyticsService().calculateSprintCount(frames, PLAYER_ID));
    }

    @Test
    void doesNotMergeSubThresholdDurationSegmentsWhenGapExceedsLimit() {
        // 0.6 s measured + 0.6 s gap + 0.6 s measured -> neither reaches 1.0 s -> 0 sprints.
        List<FrameData> frames = new ArrayList<>();
        frames.addAll(constantSpeedFrames(1, 0.0, 0.1, 7, 0.0, 8.0));
        frames.addAll(constantSpeedFrames(13, 1.2, 0.1, 7, 20.0, 8.0));

        assertEquals(0, new AnalyticsService().calculateSprintCount(frames, PLAYER_ID));
    }

    @Test
    void mergesSegmentsAcrossBriefDipBelowThreshold() {
        // 0.7 s at 9 m/s, 0.2 s dip at 2 m/s (<= 0.5 s), 0.7 s at 9 m/s -> 1 merged sprint.
        List<FrameData> frames = new ArrayList<>();
        double x = 0.0;
        double t = 0.0;
        int id = 1;
        frames.add(frame(id++, t, x));
        for (int i = 0; i < 7; i++) {
            t += 0.1;
            x += 0.9;
            frames.add(frame(id++, t, x));
        }
        for (int i = 0; i < 2; i++) {
            t += 0.1;
            x += 0.2;
            frames.add(frame(id++, t, x));
        }
        for (int i = 0; i < 7; i++) {
            t += 0.1;
            x += 0.9;
            frames.add(frame(id++, t, x));
        }

        assertEquals(1, new AnalyticsService().calculateSprintCount(frames, PLAYER_ID));
    }

    @Test
    void zeroMaxGapPreventsMergingAcrossAnyGap() {
        // 0.6 s + 0.1 s missing gap + 0.6 s with maxGap = 0.0 -> 0 sprints.
        List<FrameData> frames = new ArrayList<>();
        frames.addAll(constantSpeedFrames(1, 0.0, 0.1, 7, 0.0, 8.0));
        frames.addAll(constantSpeedFrames(9, 0.7, 0.1, 7, 10.0, 8.0));

        assertEquals(0, new AnalyticsService().calculateSprintCount(frames, PLAYER_ID, 7.0, 1.0, 0.0));
    }

    @ParameterizedTest
    @EnumSource(value = GameStatus.class, names = {"OUT_OF_PLAY", "HALF_TIME"})
    void stoppageBreaksSprintEvenWhenShorterThanMaxGap(GameStatus status) {
        // 0.6 s + 0.1 s stoppage + 0.6 s -> stoppage breaks effort -> 0 sprints.
        List<FrameData> frames = new ArrayList<>();
        frames.addAll(constantSpeedFrames(1, 0.0, 0.1, 7, 0.0, 8.0));
        FrameData stop = frame(8, 0.7, 10.0);
        stop.setGameStatus(status);
        frames.add(stop);
        frames.addAll(constantSpeedFrames(9, 0.8, 0.1, 7, 10.0, 8.0));

        assertEquals(0, new AnalyticsService().calculateSprintCount(frames, PLAYER_ID));
    }

    @Test
    void ignoresOtherEntityTypesSharingPlayerId() {
        List<FrameData> frames = new ArrayList<>();
        for (int i = 0; i <= 12; i++) {
            FrameData frame = new FrameData(i + 1, i * 0.1);
            frame.addEntity(new Referee(PLAYER_ID, i * 0.8, 10.0));
            frames.add(frame);
        }

        assertEquals(0, new AnalyticsService().calculateSprintCount(frames, PLAYER_ID));
    }

    @Test
    void speedSeriesIsReusableWithoutSecondSmoothingPass() {
        List<FrameData> frames = constantSpeedFrames(1, 0.0, 0.1, 15, 0.0, 7.5);
        List<PlayerSpeedSeries.Sample> series = PlayerSpeedSeries.compute(frames, PLAYER_ID);

        assertEquals(14, series.size());
        assertFalse(series.get(0).contiguousWithPrevious());
        assertTrue(series.get(1).contiguousWithPrevious());
        assertEquals(7.5, series.get(5).speedMetersPerSecond(), 1e-9);
        assertEquals(1, SprintStrategy.countSprints(series, 7.0, 1.0, 0.5));
    }

    @Test
    void stationaryPlayerNeverMatchesTinyPositiveThreshold() {
        List<FrameData> frames = constantSpeedFrames(1, 0.0, 0.1, 15, 10.0, 0.0);

        assertEquals(0, new AnalyticsService().calculateSprintCount(frames, PLAYER_ID, 1e-13, 1.0, 0.5));
    }

    @Test
    void hugeFiniteThresholdReturnsZeroSprints() {
        List<FrameData> frames = constantSpeedFrames(1, 0.0, 0.1, 15, 0.0, 8.0);

        assertEquals(0, new AnalyticsService().calculateSprintCount(frames, PLAYER_ID, 1e9, 1.0, 0.5));
        assertEquals(0, new AnalyticsService().calculateSprintCount(frames, PLAYER_ID, 7.0, 1e9, 0.5));
        assertEquals(1, new AnalyticsService().calculateSprintCount(frames, PLAYER_ID, 7.0, 1.0, 1e9));
    }

    @Test
    void rejectsInvalidSprintParameters() {
        List<FrameData> frames = List.of();
        AnalyticsService service = new AnalyticsService();
        assertThrows(IllegalArgumentException.class, () -> service.calculateSprintCount(frames, PLAYER_ID, 0.0, 1.0, 0.5));
        assertThrows(IllegalArgumentException.class, () -> service.calculateSprintCount(frames, PLAYER_ID, -1.0, 1.0, 0.5));
        assertThrows(IllegalArgumentException.class, () -> service.calculateSprintCount(frames, PLAYER_ID, Double.NaN, 1.0, 0.5));
        assertThrows(IllegalArgumentException.class, () -> service.calculateSprintCount(frames, PLAYER_ID, Double.POSITIVE_INFINITY, 1.0, 0.5));
        assertThrows(IllegalArgumentException.class, () -> service.calculateSprintCount(frames, PLAYER_ID, Double.NEGATIVE_INFINITY, 1.0, 0.5));
        assertThrows(IllegalArgumentException.class, () -> service.calculateSprintCount(frames, PLAYER_ID, 7.0, 0.0, 0.5));
        assertThrows(IllegalArgumentException.class, () -> service.calculateSprintCount(frames, PLAYER_ID, 7.0, -0.5, 0.5));
        assertThrows(IllegalArgumentException.class, () -> service.calculateSprintCount(frames, PLAYER_ID, 7.0, Double.NaN, 0.5));
        assertThrows(IllegalArgumentException.class, () -> service.calculateSprintCount(frames, PLAYER_ID, 7.0, Double.POSITIVE_INFINITY, 0.5));
        assertThrows(IllegalArgumentException.class, () -> service.calculateSprintCount(frames, PLAYER_ID, 7.0, 1.0, -0.1));
        assertThrows(IllegalArgumentException.class, () -> service.calculateSprintCount(frames, PLAYER_ID, 7.0, 1.0, Double.NaN));
        assertThrows(IllegalArgumentException.class, () -> service.calculateSprintCount(frames, PLAYER_ID, 7.0, 1.0, Double.POSITIVE_INFINITY));
    }

    @Test
    void twoPointerSmoothingMatchesReferenceLoopOnRegularAndIrregularInputs() {
        // Regular 25 fps with curvature
        List<FrameData> regular = new ArrayList<>();
        for (int i = 0; i < 40; i++) {
            double t = i * 0.04;
            regular.add(frame(i + 1, t, t * 7.5 + Math.sin(t) * 0.4));
        }
        assertMatchesReferenceSmoothing(regular);

        // Irregular timestamps (including tight cluster and wider spacing)
        double[] irregularTimes = {0.0, 0.01, 0.02, 0.10, 0.11, 0.15, 0.25, 0.26, 0.40, 0.55};
        List<FrameData> irregular = new ArrayList<>();
        for (int i = 0; i < irregularTimes.length; i++) {
            double t = irregularTimes[i];
            irregular.add(frame(i + 1, t, 7.0 * t));
        }
        assertMatchesReferenceSmoothing(irregular);
    }

    @Test
    void preservesPrecisionAfterLongStationaryPrefixAndLargeCoordinateOffsets() {
        // Adversarial case: 80,000 stationary frames at x=50 at 25 fps, then 49 intervals at 7.0 m/s.
        int stationary = 80_000;
        int sprintIntervals = 49;
        double dt = 0.04;
        List<FrameData> frames = new ArrayList<>(stationary + sprintIntervals);
        for (int i = 0; i < stationary; i++) {
            frames.add(frame(i + 1, i * dt, 50.0));
        }
        for (int i = 1; i <= sprintIntervals; i++) {
            int idx = stationary - 1 + i;
            frames.add(frame(idx + 1, idx * dt, 50.0 + 7.0 * (i * dt)));
        }

        assertEquals(1, new AnalyticsService().calculateSprintCount(frames, PLAYER_ID));

        // Large coordinate offsets (1,000 m, 1e6 m, 1e7 m) and reviewer's 444-frame threshold case
        // (start x=84.5, dt=0.0045 -> 45 samples/window <= 64): bit-identical smoothed speeds and sprint count.
        List<FrameData> case444 = constantSpeedFrames(1, 0.0, 0.0045, 444, 84.5, 7.0);
        assertBitIdenticalToReference(case444);

        for (double offset : new double[] {1_000.0, 1e6, 1e7}) {
            List<FrameData> offsetFrames = constantSpeedFrames(1, 0.0, dt, 40, offset, 7.0);
            assertBitIdenticalToReference(offsetFrames);
        }

        // Dense timestamps (> 64 samples per 0.2 s window -> uses O(n) compensated prefix-sum path).
        List<FrameData> dense = constantSpeedFrames(1, 0.0, 0.001, 1500, 10.0, 7.5);
        List<PlayerSpeedSeries.Sample> denseSeries = PlayerSpeedSeries.compute(dense, PLAYER_ID);
        assertEquals(1499, denseSeries.size());
        assertEquals(1, SprintStrategy.countSprints(denseSeries, 7.0, 1.0, 0.5));
        assertMatchesReferenceSmoothing(dense, 1e-9);
    }

    private static void assertBitIdenticalToReference(List<FrameData> frames) {
        assertMatchesReferenceSmoothing(frames, 0.0);
        List<PlayerSpeedSeries.Sample> actual = PlayerSpeedSeries.compute(frames, PLAYER_ID);
        List<PlayerSpeedSeries.Sample> reference = referenceSpeedSeries(frames);
        assertEquals(
                SprintStrategy.countSprints(reference, 7.0, 1.0, 0.5),
                SprintStrategy.countSprints(actual, 7.0, 1.0, 0.5));
    }

    private static List<PlayerSpeedSeries.Sample> referenceSpeedSeries(List<FrameData> frames) {
        int n = frames.size();
        double limit = 0.1 + 0.001 + 1e-12;
        double[] expectedX = new double[n];
        for (int c = 0; c < n; c++) {
            int half = 0;
            while (c - (half + 1) >= 0 && c + (half + 1) < n) {
                int h = half + 1;
                double time = frames.get(c).getTimestamp();
                double first = frames.get(c - h).getTimestamp();
                double last = frames.get(c + h).getTimestamp();
                if (first < frames.get(c - h + 1).getTimestamp()
                        && last > frames.get(c + h - 1).getTimestamp()
                        && time - first <= limit
                        && last - time <= limit) {
                    half = h;
                } else {
                    break;
                }
            }
            double sum = 0.0;
            for (int i = c - half; i <= c + half; i++) {
                sum += ((Player) frames.get(i).getEntities().get(0)).getX();
            }
            expectedX[c] = sum / (2 * half + 1);
        }
        List<PlayerSpeedSeries.Sample> series = new ArrayList<>(Math.max(0, n - 1));
        for (int i = 1; i < n; i++) {
            double startT = frames.get(i - 1).getTimestamp();
            double endT = frames.get(i).getTimestamp();
            double dt = endT - startT;
            double speed = Math.abs(expectedX[i] - expectedX[i - 1]) / dt;
            series.add(new PlayerSpeedSeries.Sample(
                    frames.get(i).getFrameId(), startT, endT, dt, speed, i > 1, false));
        }
        return series;
    }

    private static void assertMatchesReferenceSmoothing(List<FrameData> frames) {
        assertMatchesReferenceSmoothing(frames, 1e-12);
    }

    private static void assertMatchesReferenceSmoothing(List<FrameData> frames, double delta) {
        List<PlayerSpeedSeries.Sample> actual = PlayerSpeedSeries.compute(frames, PLAYER_ID);
        int n = frames.size();
        double limit = 0.1 + 0.001 + 1e-12;
        double[] expectedX = new double[n];
        for (int c = 0; c < n; c++) {
            int half = 0;
            while (c - (half + 1) >= 0 && c + (half + 1) < n) {
                int h = half + 1;
                double time = frames.get(c).getTimestamp();
                double first = frames.get(c - h).getTimestamp();
                double last = frames.get(c + h).getTimestamp();
                if (first < frames.get(c - h + 1).getTimestamp()
                        && last > frames.get(c + h - 1).getTimestamp()
                        && time - first <= limit
                        && last - time <= limit) {
                    half = h;
                } else {
                    break;
                }
            }
            double sum = 0.0;
            for (int i = c - half; i <= c + half; i++) {
                sum += ((Player) frames.get(i).getEntities().get(0)).getX();
            }
            expectedX[c] = sum / (2 * half + 1);
        }
        assertEquals(n - 1, actual.size());
        for (int i = 1; i < n; i++) {
            double dt = frames.get(i).getTimestamp() - frames.get(i - 1).getTimestamp();
            double expectedSpeed = Math.abs(expectedX[i] - expectedX[i - 1]) / dt;
            assertEquals(expectedSpeed, actual.get(i - 1).speedMetersPerSecond(), delta);
        }
    }

    @Test
    void existingMaxSpeedAndDistanceValuesRemainUnchanged() throws IOException {
        List<FrameData> sampleFrames = new JsonFrameParser().loadSampleData();
        DistanceSpeedStrategy distanceSpeed = new DistanceSpeedStrategy();
        AnalyticsService service = new AnalyticsService();

        // Independent baseline literal values from main's DistanceSpeedStrategy on tracking_sample.json
        // (verified with `mvn -f java_core/pom.xml exec:java -Dexec.mainClass=com.taticanalytics.Main`).
        PlayerStats p1 = service.calculatePlayerStats(sampleFrames, 1);
        assertEquals(2.901204131732961, p1.getTotalDistance(), 1e-9);
        assertEquals(2.92, p1.getMaxSpeed(), 1e-2);
        assertEquals(10.52, p1.getMaxSpeedKmh(), 1e-2);

        for (int playerId : List.of(1, 5)) {
            PlayerStats direct = distanceSpeed.calculate(sampleFrames, MetricParams.forPlayer(playerId));
            PlayerStats combined = service.calculatePlayerStats(sampleFrames, playerId);

            assertEquals(direct.getTotalDistance(), combined.getTotalDistance(), 1e-12);
            assertEquals(direct.getMaxSpeed(), combined.getMaxSpeed());
            assertEquals(direct.getMaxSpeedKmh(), combined.getMaxSpeedKmh());
        }

        // Synthetic sprint sequence: constant 8.0 m/s over 1.4 s -> exact analytical baseline
        // totalDistance = 11.2 m, sustained 0.5 s maxSpeed = 8.0 m/s (28.8 km/h), sprintCount = 1.
        List<FrameData> sprintFrames = constantSpeedFrames(1, 0.0, 0.1, 15, 0.0, 8.0);
        PlayerStats combined = service.calculatePlayerStats(sprintFrames, PLAYER_ID);
        assertEquals(11.2, combined.getTotalDistance(), 1e-9);
        assertEquals(8.0, combined.getMaxSpeed(), 1e-9);
        assertEquals(28.8, combined.getMaxSpeedKmh(), 1e-9);
        assertEquals(1, combined.getSprintCount());
    }

    private static List<FrameData> constantSpeedFrames(
            int startId, double startTime, double dt, int count, double startX, double speedMps) {
        List<FrameData> frames = new ArrayList<>(count);
        for (int i = 0; i < count; i++) {
            double t = startTime + i * dt;
            double x = startX + speedMps * (i * dt);
            frames.add(frame(startId + i, t, x));
        }
        return frames;
    }

    private static FrameData frame(int id, double timestamp, double x) {
        FrameData frame = new FrameData(id, timestamp);
        frame.addEntity(new Player(PLAYER_ID, x, 10.0, 1));
        return frame;
    }
}
