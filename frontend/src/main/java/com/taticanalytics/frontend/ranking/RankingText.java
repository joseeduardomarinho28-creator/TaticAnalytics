package com.taticanalytics.frontend.ranking;

import java.text.NumberFormat;
import java.util.Locale;

/** Portuguese UI text for ranking rows and summaries. */
final class RankingText {
    private static final Locale LOCALE = Locale.forLanguageTag("pt-BR");
    private static final String NONE = "—";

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
        long insufficient = result.entries().size() - result.requested();
        String insufficientNote = insufficient == 0 ? "" : " Com dados insuficientes: " + insufficient + ".";
        if (result.failed() > 0) {
            String head = measured == 0
                    ? "Não foi possível montar o ranking."
                    : "Ranking parcial: as posições consideram apenas quem foi carregado.";
            return head + " Falhas: " + result.failed() + " de " + result.requested() + "."
                    + insufficientNote + " " + failureMessage;
        }
        if (measured == 0) {
            return "Nenhum jogador tem dados suficientes para entrar no ranking.";
        }
        return "Ranking carregado. Jogadores classificados: " + measured + "." + insufficientNote;
    }
}
