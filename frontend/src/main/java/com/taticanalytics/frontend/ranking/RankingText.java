package com.taticanalytics.frontend.ranking;

import static com.taticanalytics.frontend.text.UiText.text;

import java.math.RoundingMode;
import java.text.NumberFormat;
import java.util.Locale;

/** Portuguese UI text for ranking rows and summaries. */
public final class RankingText {
    private static final Locale LOCALE = Locale.forLanguageTag("pt-BR");
    private static final String NONE = text("value.unavailable");
    /** Partial results keep the table, so the load button is the only way to repeat them. */
    private static final String REPEAT_HINT = text("ranking.repeatHint", text("ranking.load"));

    private RankingText() {
    }

    static String position(RankingEntry entry) {
        return entry.position() == RankingEntry.UNRANKED ? NONE : entry.position() + "º";
    }

    static String player(RankingEntry entry) {
        return text("player.id", entry.playerId());
    }

    static String team(RankingEntry entry) {
        return entry.teamId() == null ? text("table.team.unknown") : text("team.id", entry.teamId());
    }

    static String distance(RankingEntry entry) {
        return entry.distanceMeters() == null ? NONE : meters(entry.distanceMeters());
    }

    /** A distance as the screens show it: whole meters, because the measurement is approximate. */
    public static String meters(double distance) {
        NumberFormat format = NumberFormat.getIntegerInstance(LOCALE);
        format.setRoundingMode(RoundingMode.HALF_UP);
        return format.format(distance) + " m";
    }

    public static String status(RankingEntry entry) {
        return switch (entry.status()) {
            case MEASURED -> text("ranking.status.measured");
            case UNCONFIRMED_ZERO -> text("ranking.status.unconfirmedZero");
            case INSUFFICIENT_DATA -> text("ranking.status.insufficient");
            case LOAD_FAILED -> text("ranking.status.failed");
        };
    }

    public static String progress(int completed, int total) {
        return text("ranking.progress", completed, total);
    }

    /**
     * Describes a finished load.
     *
     * @param failureMessage user message for the first failed request, ignored when none failed
     */
    public static String summary(RankingLoader.Result result, String failureMessage) {
        if (result.entries().isEmpty()) {
            return text("ranking.empty.players");
        }
        long measured = result.entries().stream()
                .filter(entry -> entry.status() == RankingEntry.Status.MEASURED)
                .count();
        long unconfirmedZero = result.entries().stream()
                .filter(entry -> entry.status() == RankingEntry.Status.UNCONFIRMED_ZERO)
                .count();
        long insufficient = result.entries().stream()
                .filter(entry -> entry.status() == RankingEntry.Status.INSUFFICIENT_DATA)
                .count();
        String unconfirmedNote = unconfirmedZero == 0
                ? ""
                : text("ranking.note.unconfirmed", unconfirmedZero);
        String insufficientNote = insufficient == 0 ? "" : text("ranking.note.insufficient", insufficient);
        if (result.failed() > 0) {
            String head = measured == 0
                    ? text("ranking.failed")
                    : text("ranking.partial");
            return head + text("ranking.failureSummary",
                    result.failed(), result.requested(), unconfirmedNote, insufficientNote, failureMessage, REPEAT_HINT);
        }
        if (measured == 0) {
            if (unconfirmedZero > 0) {
                return text("ranking.empty.unconfirmed")
                        + unconfirmedNote + insufficientNote;
            }
            return text("ranking.empty.insufficient");
        }
        return text("ranking.loaded", measured) + unconfirmedNote + insufficientNote;
    }
}
