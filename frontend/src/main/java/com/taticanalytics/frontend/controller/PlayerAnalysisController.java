package com.taticanalytics.frontend.controller;

import java.io.IOException;
import java.util.List;

import com.taticanalytics.frontend.app.SceneManager;
import com.taticanalytics.frontend.model.TrackedEntitySummary;

import javafx.fxml.FXML;
import javafx.scene.control.ChoiceBox;
import javafx.scene.control.Label;
import javafx.scene.layout.HBox;

public class PlayerAnalysisController {
    private static final System.Logger LOGGER = System.getLogger(PlayerAnalysisController.class.getName());

    @FXML
    private Label playerLabel;
    @FXML
    private Label statusLabel;
    @FXML
    private HBox analysisPlayerSelection;
    @FXML
    private ChoiceBox<Integer> analysisPlayerSelector;
    @FXML
    private PlayerStatsController playerStatsController;

    private SceneManager sceneManager;

    public void configure(SceneManager sceneManager, int playerId, List<TrackedEntitySummary> players) {
        this.sceneManager = sceneManager;
        playerStatsController.setApiClient(sceneManager::apiClient);
        analysisPlayerSelector.getItems().setAll(players.stream().map(TrackedEntitySummary::id).toList());
        analysisPlayerSelection.setVisible(players.size() > 1);
        analysisPlayerSelection.setManaged(analysisPlayerSelection.isVisible());
        analysisPlayerSelector.setValue(playerId);
        showPlayer(playerId, players);
        analysisPlayerSelector.valueProperty().addListener((observable, previous, selected) -> {
            if (selected != null) {
                showPlayer(selected, players);
            }
        });
    }

    private void showPlayer(int playerId, List<TrackedEntitySummary> players) {
        playerLabel.setText("Jogador " + playerId);
        Integer frameCount = players.stream()
                .filter(player -> player.id() == playerId)
                .findFirst()
                .map(TrackedEntitySummary::frameCount)
                .orElse(null);
        playerStatsController.setPlayer(playerId, frameCount);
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
