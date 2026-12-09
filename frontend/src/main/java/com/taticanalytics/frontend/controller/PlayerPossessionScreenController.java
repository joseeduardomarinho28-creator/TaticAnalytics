package com.taticanalytics.frontend.controller;

import static com.taticanalytics.frontend.text.UiText.text;

import java.io.IOException;

import com.taticanalytics.frontend.app.SceneManager;

import javafx.fxml.FXML;
import javafx.scene.control.Button;
import javafx.scene.control.Label;
import javafx.scene.layout.VBox;

public class PlayerPossessionScreenController {
    private static final System.Logger LOGGER = System.getLogger(PlayerPossessionScreenController.class.getName());

    @FXML
    private Label matchLabel;
    @FXML
    private Button sampleButton;
    @FXML
    private Label statusLabel;
    @FXML
    private VBox playerPossession;
    @FXML
    private PlayerPossessionController playerPossessionController;

    private SceneManager sceneManager;

    @FXML
    private void initialize() {
        statusLabel.visibleProperty().bind(statusLabel.textProperty().isNotEmpty());
        statusLabel.managedProperty().bind(statusLabel.visibleProperty());
        sampleButton.managedProperty().bind(sampleButton.visibleProperty());
        playerPossession.setMinHeight(260.0);
    }

    public void configure(SceneManager sceneManager, String matchId, Integer selectedPlayerId) {
        configure(sceneManager, matchId, null, selectedPlayerId);
    }

    public void configure(SceneManager sceneManager, String matchId, String matchName, Integer selectedPlayerId) {
        this.sceneManager = sceneManager;
        HomeController.applyMatchLabel(matchLabel, matchId, matchName);
        sampleButton.setVisible(matchId != null);
        playerPossessionController.setSelectedPlayerId(selectedPlayerId);
        playerPossessionController.setClientSupplier(() -> sceneManager.apiClient().forMatch(matchId));
    }

    @FXML
    private void handleSample() {
        try {
            sceneManager.showDashboard(null);
        } catch (IOException error) {
            LOGGER.log(System.Logger.Level.ERROR, "Failed to open the sample dashboard.", error);
            statusLabel.setText(text("navigation.sample.error"));
        }
    }

    @FXML
    private void handleBack() {
        try {
            sceneManager.showHome();
        } catch (IOException error) {
            LOGGER.log(System.Logger.Level.ERROR, "Failed to return to Home.", error);
            statusLabel.setText(text("navigation.home.error"));
        }
    }
}
