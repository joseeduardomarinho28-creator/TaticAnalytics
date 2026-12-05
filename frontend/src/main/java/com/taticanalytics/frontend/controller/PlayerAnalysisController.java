package com.taticanalytics.frontend.controller;

import java.io.IOException;

import com.taticanalytics.frontend.app.SceneManager;

import javafx.fxml.FXML;
import javafx.scene.control.Label;

public class PlayerAnalysisController {
    private static final System.Logger LOGGER = System.getLogger(PlayerAnalysisController.class.getName());

    @FXML
    private Label playerLabel;
    @FXML
    private Label statusLabel;

    private SceneManager sceneManager;

    public void configure(SceneManager sceneManager, int playerId) {
        this.sceneManager = sceneManager;
        playerLabel.setText("Jogador " + playerId);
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
