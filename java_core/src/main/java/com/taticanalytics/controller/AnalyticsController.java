package com.taticanalytics.controller;

// Domain Models
import com.taticanalytics.model.PlayerStats;
import com.taticanalytics.model.HeatmapGrid;
import com.taticanalytics.model.FrameData;
import com.taticanalytics.model.TrackedEntitySummary;

// Services & Utilities
import com.taticanalytics.io.InvalidTrackingDataException;
import com.taticanalytics.service.AnalyticsService;
import com.taticanalytics.service.MatchStore;
import com.taticanalytics.util.MatchConstants;

// LIBRARY: Spring Web Annotations
// These annotations map web concepts (URLs, HTTP Methods, Query Strings) directly to Java methods.
import org.springframework.web.bind.annotation.*;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.web.multipart.MultipartFile;
import org.springframework.web.server.ResponseStatusException;

import java.io.IOException;
import java.io.InputStream;
import java.util.List;
import java.util.Map;

// SPRING ANNOTATION: `@RestController`
// Combines `@Controller` and `@ResponseBody`. It tells Spring: "This class receives HTTP requests,
// and whatever objects its methods return should be automatically converted to JSON and sent back as the HTTP response."
@RestController
// SPRING ANNOTATION: `@RequestMapping`
// Sets a base URL for every endpoint in this class. All routes here start with "http://localhost:8080/api/v1/analytics".
@RequestMapping("/api/v1/analytics")
public class AnalyticsController {

    // OOP CONCEPT: Dependency Injection (Constructor Injection)
    // We declare our services as `private final`. We don't instantiate them with `new`.
    // Spring Boot automatically creates these services at startup and injects them here.
    private final AnalyticsService analyticsService;
    private final MatchStore matches;

    public AnalyticsController(AnalyticsService analyticsService, MatchStore matches) {
        this.analyticsService = analyticsService;
        this.matches = matches;
    }

    @PostMapping(path = "/matches", consumes = MediaType.MULTIPART_FORM_DATA_VALUE)
    @ResponseStatus(HttpStatus.CREATED)
    public Map<String, String> uploadMatch(@RequestPart("file") MultipartFile file) throws IOException {
        try (InputStream input = file.getInputStream()) {
            try {
                return Map.of("matchId", matches.register(input));
            } catch (InvalidTrackingDataException ex) {
                throw new ResponseStatusException(HttpStatus.BAD_REQUEST,
                        "Arquivo de rastreamento inválido. Envie um documento JSON no formato v1.", ex);
            }
        }
    }

    @GetMapping("/players")
    public List<TrackedEntitySummary> listPlayers(
            @RequestParam(name = "matchId", required = false) String matchId) throws IOException {
        return analyticsService.listEntities(framesFor(matchId));
    }

    @GetMapping("/ball-in-play")
    public Map<String, Double> getBallInPlay(
            @RequestParam(name = "matchId", required = false) String matchId) throws IOException {
        return Map.of("ballInPlaySeconds", analyticsService.calculateBallInPlaySeconds(framesFor(matchId)));
    }

    @GetMapping("/player/{id}/stats")
    public PlayerStats getPlayerStats(
            // SPRING ANNOTATION: `@PathVariable`
            // Extracts the `{id}` from the URL (e.g., /player/10/stats -> id = 10) and assigns it to the `int id` variable.
            @PathVariable("id") int id,
            @RequestParam(name = "sprintSpeedThreshold", required = false) Double sprintSpeedThreshold,
            @RequestParam(name = "sprintMinDuration", required = false) Double sprintMinDuration,
            @RequestParam(name = "sprintMaxGap", required = false) Double sprintMaxGap,
            @RequestParam(name = "accelerationThreshold", required = false) Double accelerationThreshold,
            @RequestParam(name = "decelerationThreshold", required = false) Double decelerationThreshold,
            @RequestParam(name = "accelerationMinDuration", required = false) Double accelerationMinDuration,
            @RequestParam(name = "accelerationMaxGap", required = false) Double accelerationMaxGap,
            @RequestParam(name = "highIntensitySpeedThreshold", required = false) Double highIntensitySpeedThreshold,
            @RequestParam(name = "matchId", required = false) String matchId) throws IOException {

        validateMinFinite("sprintSpeedThreshold", sprintSpeedThreshold, MatchConstants.SPRINT_MIN_SPEED_THRESHOLD_MPS);
        validateMinFinite("sprintMinDuration", sprintMinDuration, MatchConstants.SPRINT_MIN_DURATION_LIMIT_SECONDS);
        validateNonNegativeFinite("sprintMaxGap", sprintMaxGap);
        validateBoundedFinite(
                "accelerationThreshold",
                accelerationThreshold,
                MatchConstants.ACCELERATION_MIN_THRESHOLD_MPS2,
                MatchConstants.ACCELERATION_MAX_THRESHOLD_MPS2);
        validateBoundedFinite(
                "decelerationThreshold",
                decelerationThreshold,
                MatchConstants.ACCELERATION_MIN_THRESHOLD_MPS2,
                MatchConstants.ACCELERATION_MAX_THRESHOLD_MPS2);
        validateBoundedFinite(
                "accelerationMinDuration",
                accelerationMinDuration,
                MatchConstants.ACCELERATION_MIN_DURATION_LIMIT_SECONDS,
                MatchConstants.ACCELERATION_MAX_DURATION_LIMIT_SECONDS);
        validatePositiveBoundedFinite(
                "accelerationMaxGap",
                accelerationMaxGap,
                MatchConstants.ACCELERATION_MAX_GAP_LIMIT_SECONDS);
        validateBoundedFinite(
                "highIntensitySpeedThreshold",
                highIntensitySpeedThreshold,
                MatchConstants.HIGH_INTENSITY_MIN_SPEED_THRESHOLD_MPS,
                MatchConstants.HIGH_INTENSITY_MAX_SPEED_THRESHOLD_MPS);

        List<FrameData> frames = framesFor(matchId);
        boolean hasAccelOrHighIntensityParams = accelerationThreshold != null
                || decelerationThreshold != null
                || accelerationMinDuration != null
                || accelerationMaxGap != null
                || highIntensitySpeedThreshold != null;
        boolean hasSprintParams = sprintSpeedThreshold != null
                || sprintMinDuration != null
                || sprintMaxGap != null;
        if (hasAccelOrHighIntensityParams) {
            double threshold = sprintSpeedThreshold != null
                    ? sprintSpeedThreshold : MatchConstants.SPRINT_SPEED_THRESHOLD_MPS;
            double minDuration = sprintMinDuration != null
                    ? sprintMinDuration : MatchConstants.SPRINT_MIN_DURATION_SECONDS;
            double maxGap = sprintMaxGap != null
                    ? sprintMaxGap : MatchConstants.SPRINT_MAX_GAP_SECONDS;
            double accelThreshold = accelerationThreshold != null
                    ? accelerationThreshold : MatchConstants.ACCELERATION_THRESHOLD_MPS2;
            double decelThreshold = decelerationThreshold != null
                    ? decelerationThreshold : MatchConstants.DECELERATION_THRESHOLD_MPS2;
            double accelMinDuration = accelerationMinDuration != null
                    ? accelerationMinDuration : MatchConstants.ACCELERATION_MIN_DURATION_SECONDS;
            double accelMaxGap = accelerationMaxGap != null
                    ? accelerationMaxGap : MatchConstants.ACCELERATION_MAX_GAP_SECONDS;
            double highIntensityThreshold = highIntensitySpeedThreshold != null
                    ? highIntensitySpeedThreshold : MatchConstants.HIGH_INTENSITY_SPEED_THRESHOLD_MPS;
            return analyticsService.calculatePlayerStats(
                    frames,
                    id,
                    threshold,
                    minDuration,
                    maxGap,
                    accelThreshold,
                    decelThreshold,
                    accelMinDuration,
                    accelMaxGap,
                    highIntensityThreshold);
        }
        if (hasSprintParams) {
            double threshold = sprintSpeedThreshold != null
                    ? sprintSpeedThreshold : MatchConstants.SPRINT_SPEED_THRESHOLD_MPS;
            double minDuration = sprintMinDuration != null
                    ? sprintMinDuration : MatchConstants.SPRINT_MIN_DURATION_SECONDS;
            double maxGap = sprintMaxGap != null
                    ? sprintMaxGap : MatchConstants.SPRINT_MAX_GAP_SECONDS;
            return analyticsService.calculatePlayerStats(frames, id, threshold, minDuration, maxGap);
        }
        return analyticsService.calculatePlayerStats(frames, id);
    }

    // 2. Possession Per Player
    @GetMapping("/possession/players")
    public Map<Integer, Double> getPossessionPerPlayer(
            // SPRING ANNOTATION: `@RequestParam`
            // Extracts values from the URL query string (e.g., /possession/players?radius=2.5&confirmationSeconds=0.3).
            // `required = false` means the user doesn't HAVE to provide it.
            // LEARNING NOTE: Wrapper Class (`Double`)
            // We use `Double` instead of the primitive `double` here. If the user doesn't provide the parameter,
            // a `Double` can safely be `null`. A primitive `double` cannot be null and would cause a crash.
            @RequestParam(name = "radius", required = false) Double radius,
            @RequestParam(name = "confirmationSeconds", required = false) Double confirmationSeconds,
            @RequestParam(name = "matchId", required = false) String matchId) throws IOException {

        validateRadius(radius);
        validateConfirmationSeconds(confirmationSeconds);
        List<FrameData> frames = framesFor(matchId);

        // JAVA CONCEPT: Method Overloading execution
        if (confirmationSeconds != null) {
            double r = (radius != null) ? radius : MatchConstants.BALL_CONTROL_RADIUS;
            return analyticsService.calculatePossessionTimePerPlayer(frames, r, confirmationSeconds);
        }
        if (radius != null) {
            // User provided a custom radius, use the radius overload.
            return analyticsService.calculatePossessionTimePerPlayer(frames, radius);
        }

        // User provided nothing, use the overloaded method that relies on default constants.
        return analyticsService.calculatePossessionTimePerPlayer(frames);
    }

    // 3. Possession Per Team
    @GetMapping("/possession/teams")
    public Map<Integer, Double> getPossessionPerTeam(
            @RequestParam(name = "radius", required = false) Double radius,
            @RequestParam(name = "confirmationSeconds", required = false) Double confirmationSeconds,
            @RequestParam(name = "matchId", required = false) String matchId) throws IOException {

        validateRadius(radius);
        validateConfirmationSeconds(confirmationSeconds);
        List<FrameData> frames = framesFor(matchId);

        if (confirmationSeconds != null) {
            double r = (radius != null) ? radius : MatchConstants.BALL_CONTROL_RADIUS;
            return analyticsService.calculatePossessionTimePerTeam(frames, r, confirmationSeconds);
        }
        if (radius != null) {
            return analyticsService.calculatePossessionTimePerTeam(frames, radius);
        }

        return analyticsService.calculatePossessionTimePerTeam(frames);
    }

    // 4. Player Heatmap
    @GetMapping("/player/{id}/heatmap")
    public HeatmapGrid getPlayerHeatmap(
            @PathVariable("id") int id,
            @RequestParam(name = "rows", required = false) Integer rows,
            @RequestParam(name = "cols", required = false) Integer cols,
            @RequestParam(name = "fieldWidth", required = false) Double fieldWidth,
            @RequestParam(name = "fieldHeight", required = false) Double fieldHeight,
            @RequestParam(name = "matchId", required = false) String matchId) throws IOException {

        validateGridSize("rows", rows);
        validateGridSize("cols", cols);
        validateFieldDimension("fieldWidth", fieldWidth);
        validateFieldDimension("fieldHeight", fieldHeight);
        List<FrameData> frames = framesFor(matchId);

        // LOGIC: Graceful Fallbacks using Constants
        // If the user provided ANY of the custom parameters, we must use the full method signature.
        if (rows != null || cols != null || fieldWidth != null || fieldHeight != null) {

            // SYNTAX: Ternary Operator
            // For each parameter, we check: "Did the user provide this specific one?"
            // If yes, use it. If no, fall back to our central `MatchConstants`.
            int r = (rows != null) ? rows : MatchConstants.DEFAULT_GRID_ROWS;
            int c = (cols != null) ? cols : MatchConstants.DEFAULT_GRID_COLS;
            double w = (fieldWidth != null) ? fieldWidth : MatchConstants.FIELD_LENGTH;
            double h = (fieldHeight != null) ? fieldHeight : MatchConstants.FIELD_WIDTH;

            return analyticsService.generatePlayerHeatmap(frames, id, r, c, w, h);
        }

        // If the user provided absolutely no query parameters, use the simpler overloaded method.
        return analyticsService.generatePlayerHeatmap(frames, id);
    }

    private List<FrameData> framesFor(String matchId) throws IOException {
        if (matchId == null) {
            return matches.sample();
        }
        return matches.find(matchId).orElseThrow(() -> new ResponseStatusException(
                HttpStatus.NOT_FOUND, "Partida não encontrada. Confira o matchId ou envie o arquivo novamente."));
    }

    private static void validateRadius(Double radius) {
        if (radius != null && (!Double.isFinite(radius) || radius <= 0 || radius >= 50)) {
            throw new IllegalArgumentException(
                    "Parameter 'radius' must be a finite number strictly between 0 and 50 meters");
        }
    }

    private static void validateConfirmationSeconds(Double confirmationSeconds) {
        if (confirmationSeconds != null && (!Double.isFinite(confirmationSeconds) || confirmationSeconds < 0)) {
            throw new IllegalArgumentException(
                    "Parameter 'confirmationSeconds' must be a finite number greater than or equal to 0");
        }
    }

    private static void validateGridSize(String parameter, Integer size) {
        if (size != null && (size < 1 || size > 100)) {
            throw new IllegalArgumentException(
                    "Parameter '" + parameter + "' must be an integer between 1 and 100 inclusive");
        }
    }

    private static void validateFieldDimension(String parameter, Double dimension) {
        if (dimension != null && (!Double.isFinite(dimension) || dimension <= 0)) {
            throw new IllegalArgumentException(
                    "Parameter '" + parameter + "' must be a finite number greater than 0");
        }
    }

    private static void validateMinFinite(String parameter, Double value, double minInclusive) {
        if (value != null && (!Double.isFinite(value) || value < minInclusive)) {
            throw new IllegalArgumentException(
                    "Parameter '" + parameter + "' must be a finite number greater than or equal to " + minInclusive);
        }
    }

    private static void validateNonNegativeFinite(String parameter, Double value) {
        if (value != null && (!Double.isFinite(value) || value < 0)) {
            throw new IllegalArgumentException(
                    "Parameter '" + parameter + "' must be a finite number greater than or equal to 0");
        }
    }

    private static void validateBoundedFinite(String parameter, Double value, double minInclusive, double maxInclusive) {
        if (value != null && (!Double.isFinite(value) || value < minInclusive || value > maxInclusive)) {
            throw new IllegalArgumentException(
                    "Parameter '" + parameter + "' must be a finite number between "
                            + minInclusive + " and " + maxInclusive + " inclusive");
        }
    }

    private static void validatePositiveBoundedFinite(String parameter, Double value, double maxInclusive) {
        if (value != null && (!Double.isFinite(value) || value <= 0.0 || value > maxInclusive)) {
            throw new IllegalArgumentException(
                    "Parameter '" + parameter + "' must be a finite number strictly greater than 0 and at most "
                            + maxInclusive);
        }
    }
}
