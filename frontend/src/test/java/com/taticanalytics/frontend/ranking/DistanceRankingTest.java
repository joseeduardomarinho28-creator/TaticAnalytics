package com.taticanalytics.frontend.ranking;

import static org.junit.jupiter.api.Assertions.assertEquals;

import java.util.List;

import com.taticanalytics.frontend.model.TrackedEntitySummary;

import org.junit.jupiter.api.Test;

class DistanceRankingTest {

    @Test
    void ordersByDecreasingDistanceAndKeepsZeroRanked() {
        List<RankingEntry> ranked = DistanceRanking.rank(List.of(
                RankingEntry.measured(player(1), 0.0),
                RankingEntry.insufficientData(player(2)),
                RankingEntry.measured(player(3), 12.5),
                RankingEntry.loadFailed(player(4)),
                RankingEntry.measured(player(5), 0.4)));

        assertEquals(List.of(3, 5, 1, 4, 2), ranked.stream().map(RankingEntry::playerId).toList());
        assertEquals(List.of(1, 2, 3, 0, 0), ranked.stream().map(RankingEntry::position).toList());
    }

    @Test
    void equalDistancesShareAPosition() {
        List<RankingEntry> ranked = DistanceRanking.rank(List.of(
                RankingEntry.measured(player(9), 10.0),
                RankingEntry.measured(player(7), 10.0),
                RankingEntry.measured(player(1), 5.0),
                RankingEntry.measured(player(2), 5.0),
                RankingEntry.measured(player(3), 1.0)));

        assertEquals(List.of(7, 9, 1, 2, 3), ranked.stream().map(RankingEntry::playerId).toList());
        assertEquals(List.of(1, 1, 3, 3, 5), ranked.stream().map(RankingEntry::position).toList());
    }

    @Test
    void formatsRowsInPortuguese() {
        RankingEntry measured = RankingEntry.measured(player(10), 1234.567).withPosition(1);
        RankingEntry zero = RankingEntry.measured(player(11), 0.0).withPosition(2);
        RankingEntry insufficient =
                RankingEntry.insufficientData(new TrackedEntitySummary(12, "player", null, 1));

        assertEquals("1º", RankingText.position(measured));
        assertEquals("1.234,57 m", RankingText.distance(measured));
        assertEquals("Time 2", RankingText.team(measured));
        assertEquals("0,00 m", RankingText.distance(zero));
        assertEquals("—", RankingText.position(insufficient));
        assertEquals("—", RankingText.distance(insufficient));
        assertEquals("Time indefinido", RankingText.team(insufficient));
        assertEquals("Dados insuficientes", RankingText.status(insufficient));
    }

    @Test
    void summarizesEveryOutcome() {
        RankingEntry measured = RankingEntry.measured(player(1), 3.0);
        RankingEntry failed = RankingEntry.loadFailed(player(2));
        RankingEntry insufficient = RankingEntry.insufficientData(player(3));

        assertEquals("Nenhum jogador foi encontrado nos dados de rastreamento.",
                summary(List.of(), 0, 0));
        assertEquals("Ranking carregado. Jogadores classificados: 1. Com dados insuficientes: 1.",
                summary(List.of(measured, insufficient), 1, 0));
        assertEquals("Nenhum jogador tem dados suficientes para entrar no ranking.",
                summary(List.of(insufficient), 0, 0));
        assertEquals("Ranking parcial: as posições consideram apenas quem foi carregado. "
                        + "Falhas: 1 de 2. Motivo.",
                summary(List.of(measured, failed), 2, 1));
        assertEquals("Não foi possível montar o ranking. Falhas: 1 de 1. Com dados insuficientes: 1. Motivo.",
                summary(List.of(failed, insufficient), 1, 1));
    }

    private static String summary(List<RankingEntry> entries, int requested, int failed) {
        return RankingText.summary(new RankingLoader.Result(entries, requested, failed, null), "Motivo.");
    }

    private static TrackedEntitySummary player(int id) {
        return new TrackedEntitySummary(id, "player", 2, 10);
    }
}
