package com.taticanalytics.frontend.model;

import static com.taticanalytics.frontend.text.UiText.text;

import com.taticanalytics.frontend.text.UiText;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.util.Collections;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.TreeSet;

/**
 * Immutable presentation summary derived from {@code GET /api/v1/analytics/possession/teams}.
 *
 * <p>The backend endpoint only returns accumulated possession time in seconds for teams that held
 * control of the ball within the configured radius. Because it does not return a reliable total
 * match duration, percentages are strictly calculated over the sum of attributed team possession
 * (Team 1 + Team 2), and unattributed intervals are never fabricated.
 */
public final class TeamPossessionSummary {
    public static final int TEAM_1_ID = 1;
    public static final int TEAM_2_ID = 2;

    private static final double MAX_DURATION_SECONDS = 0x1.0p63;

    /** Classification of the normalized API response for UI state rendering. */
    public enum State {
        /** The API returned an empty map (no attributed possession recorded). */
        EMPTY,
        /** The API returned Team 1 and/or Team 2 entries, all equal to zero seconds. */
        ZERO_TOTAL,
        /** The API returned non-empty entries, but none belonged to Team 1 or Team 2. */
        NO_COMPARABLE_TEAMS,
        /** At least one of Team 1 or Team 2 has strictly positive attributed possession. */
        AVAILABLE
    }

    private final State state;
    private final double team1Seconds;
    private final double team2Seconds;
    private final double totalAttributedSeconds;
    private final boolean team1Reported;
    private final boolean team2Reported;
    private final double team1Ratio;
    private final double team2Ratio;
    private final int team1PercentageTenths;
    private final int team2PercentageTenths;
    private final Set<Integer> unexpectedTeamIds;

    private TeamPossessionSummary(
            State state,
            double team1Seconds,
            double team2Seconds,
            boolean team1Reported,
            boolean team2Reported,
            double team1Ratio,
            double team2Ratio,
            int team1PercentageTenths,
            int team2PercentageTenths,
            Set<Integer> unexpectedTeamIds) {
        this.state = state;
        this.team1Seconds = team1Seconds;
        this.team2Seconds = team2Seconds;
        this.totalAttributedSeconds = team1Seconds + team2Seconds;
        this.team1Reported = team1Reported;
        this.team2Reported = team2Reported;
        this.team1Ratio = team1Ratio;
        this.team2Ratio = team2Ratio;
        this.team1PercentageTenths = team1PercentageTenths;
        this.team2PercentageTenths = team2PercentageTenths;
        this.unexpectedTeamIds = Collections.unmodifiableSet(new TreeSet<>(unexpectedTeamIds));
    }

    /**
     * Builds a validated summary from the raw map returned by
     * {@link com.taticanalytics.frontend.client.AnalyticsApiClient#getPossessionPerTeam()}.
     *
     * @param rawPossession map of {@code teamId -> seconds}
     * @return immutable summary ready for display
     * @throws IllegalArgumentException if the map is {@code null} or contains {@code null},
     *                                  non-finite, or negative possession values, or a total
     *                                  outside the duration formatter's range
     */
    public static TeamPossessionSummary fromApiResponse(Map<Integer, Double> rawPossession) {
        if (rawPossession == null) {
            throw new IllegalArgumentException("The possession map cannot be null.");
        }

        double team1 = 0.0;
        double team2 = 0.0;
        boolean hasTeam1 = false;
        boolean hasTeam2 = false;
        Set<Integer> unexpected = new TreeSet<>();

        for (Map.Entry<Integer, Double> entry : rawPossession.entrySet()) {
            Integer teamId = entry.getKey();
            Double seconds = entry.getValue();
            if (teamId == null) {
                throw new IllegalArgumentException("Possession map contains a null team id.");
            }
            if (seconds == null || !Double.isFinite(seconds) || seconds < 0.0) {
                throw new IllegalArgumentException(
                        "Possession seconds for team " + teamId + " must be finite and non-negative.");
            }
            double normalized = normalizeZero(seconds);
            if (teamId == TEAM_1_ID) {
                team1 = normalized;
                hasTeam1 = true;
            } else if (teamId == TEAM_2_ID) {
                team2 = normalized;
                hasTeam2 = true;
            } else {
                unexpected.add(teamId);
            }
        }

        if (rawPossession.isEmpty()) {
            return new TeamPossessionSummary(
                    State.EMPTY, 0.0, 0.0, false, false, 0.0, 0.0, 0, 0, unexpected);
        }

        if (!hasTeam1 && !hasTeam2) {
            return new TeamPossessionSummary(
                    State.NO_COMPARABLE_TEAMS, 0.0, 0.0, false, false, 0.0, 0.0, 0, 0, unexpected);
        }

        double total = team1 + team2;
        validateDuration(total);
        if (total <= 0.0) {
            return new TeamPossessionSummary(
                    State.ZERO_TOTAL, 0.0, 0.0, hasTeam1, hasTeam2, 0.0, 0.0, 0, 0, unexpected);
        }

        double ratio1 = clampUnit(team1 / total);
        double ratio2 = clampUnit(team2 / total);
        BigDecimal team1Bd = BigDecimal.valueOf(team1);
        BigDecimal totalBd = team1Bd.add(BigDecimal.valueOf(team2));
        int tenths1 = team1Bd.multiply(BigDecimal.valueOf(1000))
                .divide(totalBd, 0, RoundingMode.HALF_UP)
                .intValue();
        tenths1 = Math.min(1000, Math.max(0, tenths1));
        int tenths2 = 1000 - tenths1;

        return new TeamPossessionSummary(
                State.AVAILABLE, team1, team2, hasTeam1, hasTeam2, ratio1, ratio2, tenths1, tenths2, unexpected);
    }

    /**
     * Formats a non-negative duration in seconds as {@code mm:ss}, rounding to the nearest whole
     * second. Minutes are not capped at 59 so full matches (e.g. {@code 90:00}) display cleanly.
     */
    public static String formatDuration(double seconds) {
        validateDuration(seconds);
        long roundedSeconds = Math.round(normalizeZero(seconds));
        return formatWholeSeconds(roundedSeconds);
    }

    /**
     * Displays whole seconds as {@code mm:ss} and fractional seconds as {@code mm:ss,SSS}.
     * A positive time below the display precision is shown as a bound.
     */
    public static String formatDisplayDuration(double seconds) {
        validateDuration(seconds);
        return formatDisplayDuration(BigDecimal.valueOf(seconds));
    }

    private static String formatDisplayDuration(BigDecimal seconds) {
        BigDecimal rounded = roundMilliseconds(seconds);
        char decimalSeparator = UiText.decimalSeparator();
        if (seconds.signum() > 0 && rounded.signum() == 0) {
            return "< 00:00" + decimalSeparator + "001";
        }
        long wholeSeconds = rounded.longValue();
        int millis = rounded.remainder(BigDecimal.ONE).movePointRight(3).intValueExact();
        String wholeTime = formatWholeSeconds(wholeSeconds);
        return millis == 0 ? wholeTime : wholeTime + decimalSeparator + String.format(Locale.ROOT, "%03d", millis);
    }

    private static String formatWholeSeconds(long seconds) {
        return String.format(Locale.ROOT, "%02d:%02d", seconds / 60, seconds % 60);
    }

    private static void validateDuration(double seconds) {
        if (!Double.isFinite(seconds) || seconds < 0.0 || seconds >= MAX_DURATION_SECONDS) {
            throw new IllegalArgumentException("Duration must be finite, non-negative and within range.");
        }
    }

    private static BigDecimal roundMilliseconds(BigDecimal seconds) {
        return seconds.setScale(3, RoundingMode.HALF_UP);
    }

    /** Formats a percentage in the active locale with one decimal place (e.g. {@code 57,1%} or {@code 57.1%}). */
    public static String formatPercentage(double percentage) {
        if (!Double.isFinite(percentage) || percentage < 0.0) {
            throw new IllegalArgumentException("Percentage must be finite and non-negative.");
        }
        return String.format(UiText.locale(), "%.1f%%", normalizeZero(percentage));
    }

    /** Formats seconds to two decimal places in the active locale. */
    public static String formatExactSeconds(double seconds) {
        validateDuration(seconds);
        return String.format(UiText.locale(), "%.2f s", normalizeZero(seconds));
    }

    public State state() {
        return state;
    }

    public boolean hasComparableData() {
        return state == State.AVAILABLE;
    }

    public double team1Seconds() {
        return team1Seconds;
    }

    public double team2Seconds() {
        return team2Seconds;
    }

    public double totalAttributedSeconds() {
        return totalAttributedSeconds;
    }

    public boolean team1Reported() {
        return team1Reported;
    }

    public boolean team2Reported() {
        return team2Reported;
    }

    /** Returns {@code true} when comparable data exists but only one of Team 1 / Team 2 was in the API map. */
    public boolean isSingleTeamReported() {
        return state == State.AVAILABLE && (team1Reported != team2Reported);
    }

    /** Returns {@code true} when comparable data exists and one of the two teams has zero seconds. */
    public boolean isSingleTeamPossession() {
        return state == State.AVAILABLE && (team1Seconds == 0.0 || team2Seconds == 0.0);
    }

    /** Share of attributed possession for Team 1 in {@code [0.0, 1.0]}. */
    public double team1Ratio() {
        return team1Ratio;
    }

    /** Share of attributed possession for Team 2 in {@code [0.0, 1.0]}. */
    public double team2Ratio() {
        return team2Ratio;
    }

    /** Displayed percentage for Team 1 (rounded to tenths so Team 1 + Team 2 = 100.0%). */
    public double team1Percentage() {
        return team1PercentageTenths / 10.0;
    }

    /** Displayed percentage for Team 2 (rounded to tenths so Team 1 + Team 2 = 100.0%). */
    public double team2Percentage() {
        return team2PercentageTenths / 10.0;
    }

    public String team1PercentageText() {
        return percentageText(team1Percentage(), team1Seconds, team2Seconds);
    }

    public String team2PercentageText() {
        return percentageText(team2Percentage(), team2Seconds, team1Seconds);
    }

    private String percentageText(double percentage, double seconds, double opponentSeconds) {
        if (state != State.AVAILABLE) {
            return text("value.unavailable");
        }
        if (percentage == 0.0 && seconds > 0.0) {
            return String.format(UiText.locale(), "< %.1f%%", 0.1);
        }
        if (percentage == 100.0 && opponentSeconds > 0.0) {
            return String.format(UiText.locale(), "> %.1f%%", 99.9);
        }
        return formatPercentage(percentage);
    }

    public String team1DurationText() {
        return formatDisplayDuration(team1Seconds);
    }

    public String team2DurationText() {
        return formatDisplayDuration(team2Seconds);
    }

    public String totalAttributedDurationText() {
        return formatDisplayDuration(totalAttributedDecimal());
    }

    public boolean hasDurationRoundingDifference() {
        return roundMilliseconds(BigDecimal.valueOf(team1Seconds))
                .add(roundMilliseconds(BigDecimal.valueOf(team2Seconds)))
                .compareTo(roundMilliseconds(totalAttributedDecimal())) != 0;
    }

    private BigDecimal totalAttributedDecimal() {
        return BigDecimal.valueOf(team1Seconds).add(BigDecimal.valueOf(team2Seconds));
    }

    /** Sorted set of any team IDs other than 1 and 2 returned by the API. */
    public Set<Integer> unexpectedTeamIds() {
        return unexpectedTeamIds;
    }

    private static double normalizeZero(double value) {
        return value == 0.0 ? 0.0 : value;
    }

    private static double clampUnit(double value) {
        if (value <= 0.0) {
            return 0.0;
        }
        if (value >= 1.0) {
            return 1.0;
        }
        return value;
    }
}
