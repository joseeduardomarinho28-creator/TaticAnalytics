package com.taticanalytics.frontend.ranking;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.util.ArrayList;
import java.util.List;

import com.taticanalytics.frontend.model.TrackedEntitySummary;

import javafx.beans.property.SimpleBooleanProperty;
import javafx.beans.value.ObservableValue;
import javafx.scene.layout.StackPane;
import javafx.scene.layout.VBox;
import org.junit.jupiter.api.Test;

class DistanceRankingTest {
    private static final String REPEAT = "Para repetir o carregamento, clique em \"Carregar ranking\".";

    @Test
    void ordersByDecreasingDistanceAndLeavesUnconfirmedZeroUnranked() {
        List<RankingEntry> ranked = DistanceRanking.rank(List.of(
                RankingEntry.unconfirmedZero(player(1)).withPosition(3),
                RankingEntry.insufficientData(player(2)),
                RankingEntry.measured(player(3), 12.5),
                RankingEntry.loadFailed(player(4)),
                RankingEntry.measured(player(5), 0.4),
                RankingEntry.unconfirmedZero(player(6))));

        assertEquals(List.of(3, 5, 1, 6, 4, 2), ranked.stream().map(RankingEntry::playerId).toList());
        assertEquals(List.of(1, 2, 0, 0, 0, 0), ranked.stream().map(RankingEntry::position).toList());
        assertEquals(0.0, ranked.get(2).distanceMeters());
        assertEquals(RankingEntry.Status.UNCONFIRMED_ZERO, ranked.get(2).status());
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
    void rejectsNonPositiveMeasuredDistance() {
        assertThrows(IllegalArgumentException.class, () -> RankingEntry.measured(player(1), 0.0));
        assertThrows(IllegalArgumentException.class, () -> RankingEntry.measured(player(1), -0.0));
        assertThrows(IllegalArgumentException.class, () -> RankingEntry.measured(player(1), -1.0));
        assertThrows(IllegalArgumentException.class, () -> RankingEntry.measured(player(1), Double.NaN));
    }

    @Test
    void formatsRowsInPortuguese() {
        RankingEntry measured = RankingEntry.measured(player(10), 1234.567).withPosition(1);
        RankingEntry zero = RankingEntry.unconfirmedZero(player(11));
        RankingEntry insufficient =
                RankingEntry.insufficientData(new TrackedEntitySummary(12, "player", null, 1));
        RankingEntry failed = RankingEntry.loadFailed(player(13));

        assertEquals("1º", RankingText.position(measured));
        assertEquals("1.234,57 m", RankingText.distance(measured));
        assertEquals("Time 2", RankingText.team(measured));
        assertEquals("Medido", RankingText.status(measured));
        assertEquals("—", RankingText.position(zero));
        assertEquals("0,00 m", RankingText.distance(zero));
        assertEquals("Trecho consecutivo não confirmado", RankingText.status(zero));
        assertEquals("—", RankingText.position(insufficient));
        assertEquals("—", RankingText.distance(insufficient));
        assertEquals("Time indefinido", RankingText.team(insufficient));
        assertEquals("Dados insuficientes", RankingText.status(insufficient));
        assertEquals("—", RankingText.position(failed));
        assertEquals("—", RankingText.distance(failed));
        assertEquals("Falha ao carregar", RankingText.status(failed));
    }

    @Test
    void summarizesEveryOutcome() {
        RankingEntry measured = RankingEntry.measured(player(1), 3.0);
        RankingEntry zero = RankingEntry.unconfirmedZero(player(4));
        RankingEntry failed = RankingEntry.loadFailed(player(2));
        RankingEntry insufficient = RankingEntry.insufficientData(player(3));

        assertEquals("Nenhum jogador foi encontrado nos dados de rastreamento.",
                summary(List.of(), 0, 0));
        assertEquals("Ranking carregado. Jogadores classificados: 1. Com dados insuficientes: 1.",
                summary(List.of(measured, insufficient), 1, 0));
        assertEquals("Ranking carregado. Jogadores classificados: 1. "
                        + "Com 0,00 m sem trecho consecutivo confirmado: 1. Com dados insuficientes: 1.",
                summary(List.of(measured, zero, insufficient), 2, 0));
        assertEquals("Nenhum jogador tem dados suficientes para entrar no ranking.",
                summary(List.of(insufficient), 0, 0));
        assertEquals("Nenhum jogador entrou no ranking: retornos de 0,00 m não confirmam trecho consecutivo. "
                        + "Com 0,00 m sem trecho consecutivo confirmado: 1.",
                summary(List.of(zero), 1, 0));
        assertEquals("Nenhum jogador entrou no ranking: retornos de 0,00 m não confirmam trecho consecutivo. "
                        + "Com 0,00 m sem trecho consecutivo confirmado: 1. Com dados insuficientes: 1.",
                summary(List.of(zero, insufficient), 1, 0));
        assertEquals("Ranking parcial: as posições consideram apenas quem foi carregado. "
                        + "Falhas: 1 de 3. Com 0,00 m sem trecho consecutivo confirmado: 1. Motivo. "
                        + REPEAT,
                summary(List.of(measured, zero, failed), 3, 1));
        assertEquals("Não foi possível montar o ranking. Falhas: 1 de 1. Com dados insuficientes: 1. Motivo. " + REPEAT,
                summary(List.of(failed, insufficient), 1, 1));
    }

    @Test
    void tracksEffectiveVisibilityAcrossNodeAncestorsAndWindow() {
        VBox root = new VBox();
        StackPane parent = new StackPane(root);
        StackPane grandparent = new StackPane(parent);
        SimpleBooleanProperty windowShowing = new SimpleBooleanProperty(false);
        List<Boolean> transitions = new ArrayList<>();

        ObservableValue<Boolean> effective = DistanceRankingController.effectiveVisibility(root, windowShowing);
        effective.addListener((obs, oldValue, newValue) -> transitions.add(newValue));
        assertFalse(effective.getValue());

        windowShowing.set(true);
        assertTrue(effective.getValue());

        root.setVisible(false);
        assertFalse(effective.getValue());

        root.setVisible(true);
        assertTrue(effective.getValue());

        parent.setVisible(false);
        assertFalse(effective.getValue());

        parent.setVisible(true);
        assertTrue(effective.getValue());

        grandparent.setVisible(false);
        assertFalse(effective.getValue());

        grandparent.setVisible(true);
        assertTrue(effective.getValue());

        StackPane hiddenHost = new StackPane();
        hiddenHost.setVisible(false);
        parent.getChildren().remove(root);
        hiddenHost.getChildren().add(root);
        assertFalse(effective.getValue());

        hiddenHost.setVisible(true);
        assertTrue(effective.getValue());

        windowShowing.set(false);
        assertFalse(effective.getValue());

        assertEquals(
                List.of(true, false, true, false, true, false, true, false, true, false),
                transitions);
    }

    private static String summary(List<RankingEntry> entries, int requested, int failed) {
        return RankingText.summary(new RankingLoader.Result(entries, requested, failed, null), "Motivo.");
    }

    private static TrackedEntitySummary player(int id) {
        return new TrackedEntitySummary(id, "player", 2, 10);
    }
}
