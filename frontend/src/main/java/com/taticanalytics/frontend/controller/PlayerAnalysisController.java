package com.taticanalytics.frontend.controller;

import java.io.IOException;
import java.util.List;

import com.taticanalytics.frontend.app.SceneManager;
import com.taticanalytics.frontend.component.PlayerHeatmapView;
import com.taticanalytics.frontend.model.TrackedEntitySummary;

import javafx.fxml.FXML;
import javafx.scene.control.ChoiceBox;
import javafx.scene.control.Label;
import javafx.scene.layout.FlowPane;
import javafx.util.StringConverter;

public class PlayerAnalysisController {
    private static final System.Logger LOGGER = System.getLogger(PlayerAnalysisController.class.getName());

    @FXML
    private Label playerLabel;
    @FXML
    private Label statusLabel;
    @FXML
    private FlowPane analysisPlayerSelection;
    @FXML
    private ChoiceBox<Integer> analysisPlayerSelector;
    @FXML
    private PlayerStatsController playerStatsController;
    @FXML
    private PlayerHeatmapView playerHeatmap;

    private SceneManager sceneManager;

    @FXML
    private void initialize() {
        statusLabel.visibleProperty().bind(statusLabel.textProperty().isNotEmpty());
        statusLabel.managedProperty().bind(statusLabel.visibleProperty());
    }

    public void configure(SceneManager sceneManager, int playerId, List<TrackedEntitySummary> players) {
        this.sceneManager = sceneManager;
        List<TrackedEntitySummary> availablePlayers = players == null ? List.of() : List.copyOf(players);
        playerStatsController.setApiClient(sceneManager::apiClient);
        playerHeatmap.setApiClient(sceneManager::apiClient);
        analysisPlayerSelector.setConverter(new StringConverter<>() {
            @Override
            public String toString(Integer id) {
                if (id == null) {
                    return "";
                }
                TrackedEntitySummary summary = findPlayer(id, availablePlayers);
                return summary == null ? "Jogador " + id : HomeController.formatPlayer(summary);
            }

            @Override
            public Integer fromString(String text) {
                throw new UnsupportedOperationException("The player selector is not editable.");
            }
        });
        analysisPlayerSelector.getItems().setAll(availablePlayers.stream().map(TrackedEntitySummary::id).toList());
        analysisPlayerSelection.setVisible(availablePlayers.size() > 1);
        analysisPlayerSelection.setManaged(analysisPlayerSelection.isVisible());
        analysisPlayerSelector.setValue(playerId);
        showPlayer(playerId, availablePlayers);
        analysisPlayerSelector.valueProperty().addListener((observable, previous, selected) -> {
            if (selected != null) {
                showPlayer(selected, availablePlayers);
            }
        });
    }

    private void showPlayer(int playerId, List<TrackedEntitySummary> players) {
        playerLabel.setText("Jogador " + playerId);
        TrackedEntitySummary summary = findPlayer(playerId, players);
        Integer frameCount = summary == null ? null : summary.frameCount();
        playerStatsController.setPlayer(playerId, frameCount);
        playerHeatmap.setPlayerId(playerId);
    }

    private static TrackedEntitySummary findPlayer(int playerId, List<TrackedEntitySummary> players) {
        return players.stream()
                .filter(player -> player.id() == playerId)
                .findFirst()
                .orElse(null);
    }

    @FXML
    private void handleBack() {
        try {
            sceneManager.showHome();
        } catch (IOException error) {
            LOGGER.log(System.Logger.Level.ERROR, "Failed to return to Home.", error);
            statusLabel.setText("Não foi possível voltar à tela inicial. Tente novamente.");
        }
    }
}
