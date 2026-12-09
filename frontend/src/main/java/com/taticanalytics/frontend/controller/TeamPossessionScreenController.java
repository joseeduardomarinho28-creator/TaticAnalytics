package com.taticanalytics.frontend.controller;

import static com.taticanalytics.frontend.text.UiText.text;

import java.io.IOException;

import com.taticanalytics.frontend.app.SceneManager;

import javafx.fxml.FXML;
import javafx.scene.control.Button;
import javafx.scene.control.Label;
import javafx.scene.layout.VBox;

public class TeamPossessionScreenController {
    private static final System.Logger LOGGER = System.getLogger(TeamPossessionScreenController.class.getName());

    @FXML
    private Label matchLabel;
    @FXML
    private Button sampleButton;
    @FXML
    private Label statusLabel;
    @FXML
    private VBox teamPossession;
    @FXML
    private TeamPossessionController teamPossessionController;

    private SceneManager sceneManager;

    @FXML
    private void initialize() {
        statusLabel.visibleProperty().bind(statusLabel.textProperty().isNotEmpty());
        statusLabel.managedProperty().bind(statusLabel.visibleProperty());
        sampleButton.managedProperty().bind(sampleButton.visibleProperty());
        teamPossession.setMaxWidth(560.0);
    }

    public void configure(SceneManager sceneManager, String matchId) {
        configure(sceneManager, matchId, null);
    }

    public void configure(SceneManager sceneManager, String matchId, String matchName) {
        this.sceneManager = sceneManager;
        HomeController.applyMatchLabel(matchLabel, matchId, matchName);
        sampleButton.setVisible(matchId != null);
        teamPossessionController.setApiClientSupplier(() -> sceneManager.apiClient().forMatch(matchId));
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
