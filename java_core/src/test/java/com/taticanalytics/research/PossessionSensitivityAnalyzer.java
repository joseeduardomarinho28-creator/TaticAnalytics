package com.taticanalytics.research;

import java.nio.file.Path;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Objects;
import java.util.TreeMap;
import java.util.function.Function;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.SerializationFeature;
import com.taticanalytics.io.JsonFrameParser;
import com.taticanalytics.model.Ball;
import com.taticanalytics.model.Entity;
import com.taticanalytics.model.FrameData;
import com.taticanalytics.model.GameStatus;
import com.taticanalytics.model.Player;
import com.taticanalytics.service.event.PossessionChangeEvent;
import com.taticanalytics.service.strategy.MetricParams;
import com.taticanalytics.service.strategy.PossessionStrategy;
import com.taticanalytics.util.MatchConstants;

/**
 * Test-scoped analysis tool for TA-187: measures possession sensitivity to the ball control
 * radius (0.5, 1.0, 1.5, 2.0 m) and compares the current rule against an experimental variant
 * that requires a ball direction or speed change to count a possession gain.
 *
 * <p>Does not modify production defaults or production classes.
 */
public final class PossessionSensitivityAnalyzer {

    public static final double[] DEFAULT_RADII = {0.5, 1.0, 1.5, 2.0};
    private static final double ROUNDING_TOLERANCE_SECONDS = 1e-9;

    public record TrajectoryChangeParams(
            double minAngleDegrees,
            double minSpeedChangeMps,
            double minSpeedForAngleMps
    ) {
        public static TrajectoryChangeParams defaults() {
            return new TrajectoryChangeParams(20.0, 1.5, 0.5);
        }
    }

    public record ModeSummary(
            Map<Integer, Double> totalsSeconds,
            double creditedSeconds,
            double coverageRatio,
            int changeEvents,
            int gainCount,
            int activeKeys
    ) {}

    public record RadiusReport(
            double radiusMeters,
            double inPlaySeconds,
            ModeSummary baselineTeam,
            ModeSummary baselinePlayer,
            ModeSummary trajectoryTeam,
            ModeSummary trajectoryPlayer
    ) {}

    public record ClipReport(
            String clipName,
            int frameCount,
            double inPlaySeconds,
            double confirmationSeconds,
            TrajectoryChangeParams trajectoryParams,
            List<RadiusReport> radii
    ) {}

    private record Velocity(double vx, double vy, double speed) {}

    private record ClosestPlayerResult(Player player, double distance) {}

    public ClipReport analyze(String clipName, List<FrameData> frames) {
        return analyze(
                clipName,
                frames,
                DEFAULT_RADII,
                MatchConstants.POSSESSION_CONFIRMATION_SECONDS,
                TrajectoryChangeParams.defaults());
    }

    public ClipReport analyze(
            String clipName,
            List<FrameData> frames,
            double[] radii,
            double confirmationSeconds,
            TrajectoryChangeParams trajectoryParams) {
        double inPlaySeconds = computeInPlaySeconds(frames);
        List<RadiusReport> reports = new ArrayList<>();
        for (double radius : radii) {
            ModeSummary baselineTeam = runBaseline(frames, PossessionStrategy.perTeam(), radius, confirmationSeconds, inPlaySeconds);
            ModeSummary baselinePlayer = runBaseline(frames, PossessionStrategy.perPlayer(), radius, confirmationSeconds, inPlaySeconds);
            ModeSummary trajectoryTeam = runWithTrajectoryChange(
                    frames, Player::getTeamId, radius, confirmationSeconds, trajectoryParams, inPlaySeconds);
            ModeSummary trajectoryPlayer = runWithTrajectoryChange(
                    frames, Player::getId, radius, confirmationSeconds, trajectoryParams, inPlaySeconds);
            reports.add(new RadiusReport(
                    radius, inPlaySeconds, baselineTeam, baselinePlayer, trajectoryTeam, trajectoryPlayer));
        }
        return new ClipReport(clipName, frames.size(), inPlaySeconds, confirmationSeconds, trajectoryParams, reports);
    }

    private ModeSummary runBaseline(
            List<FrameData> frames,
            PossessionStrategy strategy,
            double radiusMeters,
            double confirmationSeconds,
            double inPlaySeconds) {
        List<PossessionChangeEvent> events = new ArrayList<>();
        Map<Integer, Double> rawTotals = strategy.calculate(
                frames,
                MetricParams.forPossession(radiusMeters, confirmationSeconds),
                events::add);
        int gains = 0;
        for (PossessionChangeEvent event : events) {
            if (event.newPlayerId() != null && !Objects.equals(event.previousPlayerId(), event.newPlayerId())) {
                gains++;
            }
        }
        return buildSummary(rawTotals, inPlaySeconds, events.size(), gains);
    }

    /**
     * Experimental variant (TA-187): mirrors {@link PossessionStrategy}'s state machine, but
     * requires a ball direction or speed change during the candidate's control window before
     * confirming a possession gain.
     */
    ModeSummary runWithTrajectoryChange(
            List<FrameData> frames,
            Function<Player, Integer> keyExtractor,
            double radiusMeters,
            double confirmationSeconds,
            TrajectoryChangeParams trajectoryParams,
            double inPlaySeconds) {
        boolean immediateSwitch = confirmationSeconds == 0.0;
        double missingBallTolerance = immediateSwitch ? 0.0 : MatchConstants.POSSESSION_MISSING_BALL_TOLERANCE_SECONDS;
        double confirmationThreshold = confirmationSeconds
                - Math.min(ROUNDING_TOLERANCE_SECONDS, confirmationSeconds * 1e-6);

        Map<Integer, Double> possessionMap = new TreeMap<>();
        int changeEvents = 0;
        int gains = 0;

        Integer confirmedKey = null;
        Integer confirmedPlayerId = null;
        Integer lastReportedPlayerId = null;

        Integer pendingKey = null;
        double pendingSeconds = 0.0;
        boolean pendingTrajectoryChanged = false;
        Velocity pendingEntryVelocity = null;

        double previousTimestamp = 0.0;
        int previousFrameId = -1;
        boolean previousBallVisible = false;
        double lastVisibleBallTimestamp = Double.NaN;
        Ball previousBall = null;
        Velocity previousVelocity = null;

        for (FrameData frame : frames) {
            boolean hasPrevious = previousFrameId != -1;
            boolean consecutiveFrame = hasPrevious && ((long) frame.getFrameId() - previousFrameId) == 1L;
            double deltaTime = hasPrevious ? frame.getTimestamp() - previousTimestamp : 0.0;
            boolean brokenContinuity = hasPrevious && (!consecutiveFrame || !Double.isFinite(deltaTime) || deltaTime < 0.0);

            boolean inPlay = frame.getGameStatus() == GameStatus.IN_PLAY;
            Ball ball = inPlay ? findBall(frame) : null;
            boolean ballVisible = ball != null;
            boolean interruptedDetection = !ballVisible || !previousBallVisible;
            boolean toleratedDetectionGap = interruptedDetection && inPlay && missingBallTolerance > 0.0
                    && frame.getTimestamp() - lastVisibleBallTimestamp
                            <= missingBallTolerance + ROUNDING_TOLERANCE_SECONDS;
            boolean creditableInterval = deltaTime > 0.0 && (immediateSwitch
                    ? hasPrevious && frame.getFrameId() - previousFrameId == 1
                    : !brokenContinuity && !interruptedDetection);

            Velocity currentVelocity = null;
            if (ballVisible && previousBall != null && consecutiveFrame && deltaTime > 0.0) {
                double vx = (ball.getX() - previousBall.getX()) / deltaTime;
                double vy = (ball.getY() - previousBall.getY()) / deltaTime;
                currentVelocity = new Velocity(vx, vy, Math.hypot(vx, vy));
            }

            if ((!immediateSwitch && brokenContinuity) || (interruptedDetection && !toleratedDetectionGap)) {
                pendingKey = null;
                pendingSeconds = 0.0;
                pendingTrajectoryChanged = false;
                pendingEntryVelocity = null;
                confirmedKey = null;
                confirmedPlayerId = null;
            }

            Player observedPlayer = null;
            if (ballVisible) {
                ClosestPlayerResult closestResult = findClosestPlayer(frame, ball);
                if (closestResult.player() != null && closestResult.distance() <= radiusMeters) {
                    observedPlayer = closestResult.player();
                }
                Integer observedKey = observedPlayer == null ? null : keyExtractor.apply(observedPlayer);

                if (creditableInterval && confirmedKey != null && pendingKey == null) {
                    possessionMap.merge(confirmedKey, deltaTime, Double::sum);
                }

                if (immediateSwitch) {
                    if (observedPlayer == null || observedKey == null) {
                        confirmedKey = null;
                        confirmedPlayerId = null;
                    } else if (Objects.equals(observedKey, confirmedKey)) {
                        confirmedPlayerId = observedPlayer.getId();
                    } else if (hasTrajectoryChange(previousVelocity, currentVelocity, trajectoryParams)) {
                        confirmedKey = observedKey;
                        confirmedPlayerId = observedPlayer.getId();
                    }
                } else if (observedPlayer == null || observedKey == null) {
                    pendingKey = null;
                    pendingSeconds = 0.0;
                    pendingTrajectoryChanged = false;
                    pendingEntryVelocity = null;
                    confirmedKey = null;
                    confirmedPlayerId = null;
                } else if (Objects.equals(observedKey, confirmedKey)) {
                    pendingKey = null;
                    pendingSeconds = 0.0;
                    pendingTrajectoryChanged = false;
                    pendingEntryVelocity = null;
                    confirmedPlayerId = observedPlayer.getId();
                } else if (Objects.equals(observedKey, pendingKey)) {
                    if (creditableInterval) {
                        pendingSeconds += deltaTime;
                    }
                    if (!pendingTrajectoryChanged) {
                        if (hasTrajectoryChange(previousVelocity, currentVelocity, trajectoryParams)
                                || hasTrajectoryChange(pendingEntryVelocity, currentVelocity, trajectoryParams)) {
                            pendingTrajectoryChanged = true;
                        }
                    }
                    if (pendingEntryVelocity == null && currentVelocity != null) {
                        pendingEntryVelocity = currentVelocity;
                    }
                    if (pendingSeconds > 0.0 && pendingSeconds >= confirmationThreshold && pendingTrajectoryChanged) {
                        possessionMap.merge(pendingKey, pendingSeconds, Double::sum);
                        confirmedKey = pendingKey;
                        confirmedPlayerId = observedPlayer.getId();
                        pendingKey = null;
                        pendingSeconds = 0.0;
                        pendingTrajectoryChanged = false;
                        pendingEntryVelocity = null;
                    }
                } else {
                    pendingKey = observedKey;
                    pendingSeconds = 0.0;
                    pendingEntryVelocity = previousVelocity != null ? previousVelocity : currentVelocity;
                    pendingTrajectoryChanged = hasTrajectoryChange(previousVelocity, currentVelocity, trajectoryParams);
                }
                lastVisibleBallTimestamp = frame.getTimestamp();
            }

            if (!Objects.equals(lastReportedPlayerId, confirmedPlayerId)) {
                changeEvents++;
                if (confirmedPlayerId != null) {
                    gains++;
                }
            }
            lastReportedPlayerId = confirmedPlayerId;

            previousFrameId = frame.getFrameId();
            previousTimestamp = frame.getTimestamp();
            previousBallVisible = ballVisible;
            previousBall = ballVisible ? ball : null;
            previousVelocity = currentVelocity;
        }

        return buildSummary(possessionMap, inPlaySeconds, changeEvents, gains);
    }

    static boolean hasTrajectoryChange(Velocity before, Velocity after, TrajectoryChangeParams params) {
        if (before == null || after == null) {
            return false;
        }
        double speedDiff = Math.abs(after.speed() - before.speed());
        if (speedDiff >= params.minSpeedChangeMps()) {
            return true;
        }
        if (before.speed() >= params.minSpeedForAngleMps() && after.speed() >= params.minSpeedForAngleMps()) {
            double dot = before.vx() * after.vx() + before.vy() * after.vy();
            double cosAngle = Math.max(-1.0, Math.min(1.0, dot / (before.speed() * after.speed())));
            double angleDegrees = Math.toDegrees(Math.acos(cosAngle));
            return angleDegrees >= params.minAngleDegrees();
        }
        return false;
    }

    static double computeInPlaySeconds(List<FrameData> frames) {
        double total = 0.0;
        int prevId = -1;
        double prevTs = 0.0;
        boolean prevInPlay = false;
        for (FrameData frame : frames) {
            boolean inPlay = frame.getGameStatus() == GameStatus.IN_PLAY;
            if (prevId != -1 && prevInPlay && inPlay && ((long) frame.getFrameId() - prevId) == 1L) {
                double dt = frame.getTimestamp() - prevTs;
                if (Double.isFinite(dt) && dt > 0.0) {
                    total += dt;
                }
            }
            prevId = frame.getFrameId();
            prevTs = frame.getTimestamp();
            prevInPlay = inPlay;
        }
        return total;
    }

    private static ModeSummary buildSummary(
            Map<Integer, Double> rawTotals,
            double inPlaySeconds,
            int changeEvents,
            int gainCount) {
        Map<Integer, Double> sorted = new TreeMap<>(rawTotals);
        double credited = 0.0;
        int activeKeys = 0;
        for (double seconds : sorted.values()) {
            credited += seconds;
            if (seconds > 0.0) {
                activeKeys++;
            }
        }
        double coverage = inPlaySeconds > 0.0 ? credited / inPlaySeconds : 0.0;
        return new ModeSummary(sorted, credited, coverage, changeEvents, gainCount, activeKeys);
    }

    private static Ball findBall(FrameData frame) {
        for (Entity entity : frame.getEntities()) {
            if (entity instanceof Ball b) {
                return b;
            }
        }
        return null;
    }

    private static ClosestPlayerResult findClosestPlayer(FrameData frame, Ball ball) {
        Player closestPlayer = null;
        double minDistance = Double.MAX_VALUE;
        for (Entity entity : frame.getEntities()) {
            if (entity instanceof Player player) {
                double dx = player.getX() - ball.getX();
                double dy = player.getY() - ball.getY();
                double distance = Math.sqrt(dx * dx + dy * dy);
                if (distance < minDistance) {
                    minDistance = distance;
                    closestPlayer = player;
                }
            }
        }
        return new ClosestPlayerResult(closestPlayer, minDistance);
    }

    public static void main(String[] args) throws Exception {
        if (args.length < 1) {
            System.err.println("Usage: PossessionSensitivityAnalyzer <clip1.json> [clip2.json ...] [--json out.json]");
            System.exit(1);
        }
        List<Path> inputs = new ArrayList<>();
        Path jsonOut = null;
        for (int i = 0; i < args.length; i++) {
            if ("--json".equals(args[i]) && i + 1 < args.length) {
                jsonOut = Path.of(args[++i]);
            } else {
                inputs.add(Path.of(args[i]));
            }
        }

        JsonFrameParser parser = new JsonFrameParser();
        PossessionSensitivityAnalyzer analyzer = new PossessionSensitivityAnalyzer();
        List<ClipReport> reports = new ArrayList<>();

        for (Path input : inputs) {
            List<FrameData> frames = parser.loadFromFile(input);
            ClipReport report = analyzer.analyze(input.getFileName().toString(), frames);
            reports.add(report);
            printMarkdownSummary(report);
        }

        if (jsonOut != null) {
            ObjectMapper mapper = new ObjectMapper().enable(SerializationFeature.INDENT_OUTPUT);
            Map<String, Object> payload = new LinkedHashMap<>();
            payload.put("clips", reports);
            mapper.writeValue(jsonOut.toFile(), payload);
        }
    }

    private static void printMarkdownSummary(ClipReport report) {
        System.out.printf(Locale.ROOT, "=== %s (frames=%d, in_play=%.2fs, confirm=%.2fs) ===%n",
                report.clipName(), report.frameCount(), report.inPlaySeconds(), report.confirmationSeconds());
        System.out.println("| Radius (m) | Rule | Team Totals (s) | Team Cov (%) | Team Gains (Events) | Player Cov (%) | Player Gains (Events) | Active Players |");
        System.out.println("| ---: | --- | --- | ---: | ---: | ---: | ---: | ---: |");
        for (RadiusReport r : report.radii()) {
            printRow(r.radiusMeters(), "baseline", r.baselineTeam(), r.baselinePlayer());
            printRow(r.radiusMeters(), "traj-change", r.trajectoryTeam(), r.trajectoryPlayer());
        }
        System.out.println();
    }

    private static void printRow(double radius, String rule, ModeSummary team, ModeSummary player) {
        System.out.printf(Locale.ROOT,
                "| %.1f | %s | %s | %.1f%% | %d (%d) | %.1f%% | %d (%d) | %d |%n",
                radius,
                rule,
                formatTotals(team.totalsSeconds()),
                team.coverageRatio() * 100.0,
                team.gainCount(),
                team.changeEvents(),
                player.coverageRatio() * 100.0,
                player.gainCount(),
                player.changeEvents(),
                player.activeKeys());
    }

    private static String formatTotals(Map<Integer, Double> totals) {
        if (totals.isEmpty()) {
            return "-";
        }
        StringBuilder sb = new StringBuilder();
        for (Map.Entry<Integer, Double> entry : totals.entrySet()) {
            if (!sb.isEmpty()) {
                sb.append(", ");
            }
            sb.append("T").append(entry.getKey()).append("=")
                    .append(String.format(Locale.ROOT, "%.2f", entry.getValue()));
        }
        return sb.toString();
    }
}
