package com.taticanalytics.frontend.ranking;

import java.text.NumberFormat;
import java.util.Locale;

/** Portuguese UI text for ranking rows and summaries. */
final class RankingText {
    private static final Locale LOCALE = Locale.forLanguageTag("pt-BR");
    private static final String NONE = "—";
    /** Partial results keep the table, so the load button is the only way to repeat them. */
    private static final String REPEAT_HINT = "Para repetir o carregamento, clique em \"Carregar ranking\".";

    private RankingText() {
    }

    static String position(RankingEntry entry) {
        return entry.position() == RankingEntry.UNRANKED ? NONE : entry.position() + "º";
    }

    static String player(RankingEntry entry) {
        return "Jogador " + entry.playerId();
    }

    static String team(RankingEntry entry) {
        return entry.teamId() == null ? "Time indefinido" : "Time " + entry.teamId();
    }

    static String distance(RankingEntry entry) {
        if (entry.distanceMeters() == null) {
            return NONE;
        }
        NumberFormat format = NumberFormat.getNumberInstance(LOCALE);
        format.setMinimumFractionDigits(2);
        format.setMaximumFractionDigits(2);
        return format.format(entry.distanceMeters()) + " m";
    }

    static String status(RankingEntry entry) {
        return switch (entry.status()) {
            case MEASURED -> "Medido";
            case UNCONFIRMED_ZERO -> "Trecho consecutivo não confirmado";
            case INSUFFICIENT_DATA -> "Dados insuficientes";
            case LOAD_FAILED -> "Falha ao carregar";
        };
    }

    static String progress(int completed, int total) {
        return "Carregando " + completed + " de " + total + "…";
    }

    /**
     * Describes a finished load.
     *
     * @param failureMessage user message for the first failed request, ignored when none failed
     */
    static String summary(RankingLoader.Result result, String failureMessage) {
        if (result.entries().isEmpty()) {
            return "Nenhum jogador foi encontrado nos dados de rastreamento.";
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
                : " Com 0,00 m sem trecho consecutivo confirmado: " + unconfirmedZero + ".";
        String insufficientNote = insufficient == 0 ? "" : " Com dados insuficientes: " + insufficient + ".";
        if (result.failed() > 0) {
            String head = measured == 0
                    ? "Não foi possível montar o ranking."
                    : "Ranking parcial: as posições consideram apenas quem foi carregado.";
            return head + " Falhas: " + result.failed() + " de " + result.requested() + "."
                    + unconfirmedNote + insufficientNote + " " + failureMessage + " " + REPEAT_HINT;
        }
        if (measured == 0) {
            if (unconfirmedZero > 0) {
                return "Nenhum jogador entrou no ranking: retornos de 0,00 m não confirmam trecho consecutivo."
                        + unconfirmedNote + insufficientNote;
            }
            return "Nenhum jogador tem dados suficientes para entrar no ranking.";
        }
        return "Ranking carregado. Jogadores classificados: " + measured + "." + unconfirmedNote + insufficientNote;
    }
}
