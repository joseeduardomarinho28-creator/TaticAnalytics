package com.taticanalytics.frontend.controller;

import static com.taticanalytics.frontend.text.UiText.text;

import java.io.IOException;
import java.util.List;
import java.util.function.Supplier;

import com.taticanalytics.frontend.app.SceneManager;
import com.taticanalytics.frontend.client.AnalyticsApiClient;
import com.taticanalytics.frontend.component.PlayerHeatmapView;
import com.taticanalytics.frontend.model.TrackedEntitySummary;

import javafx.fxml.FXML;
import javafx.scene.control.Button;
import javafx.scene.control.ChoiceBox;
import javafx.scene.control.Label;
import javafx.scene.layout.FlowPane;
import javafx.util.StringConverter;

public class PlayerAnalysisController {
    private static final System.Logger LOGGER = System.getLogger(PlayerAnalysisController.class.getName());

    @FXML
    private Label playerLabel;
    @FXML
    private Label matchLabel;
    @FXML
    private Label statusLabel;
    @FXML
    private Button sampleButton;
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
        sampleButton.managedProperty().bind(sampleButton.visibleProperty());
    }

    public void configure(SceneManager sceneManager, int playerId, List<TrackedEntitySummary> players) {
        configure(sceneManager, playerId, players, null);
    }

    public void configure(SceneManager sceneManager, int playerId, List<TrackedEntitySummary> players, String matchId) {
        configure(sceneManager, playerId, players, matchId, null);
    }

    public void configure(SceneManager sceneManager, int playerId, List<TrackedEntitySummary> players,
            String matchId, String matchName) {
        this.sceneManager = sceneManager;
        HomeController.applyMatchLabel(matchLabel, matchId, matchName);
        sampleButton.setVisible(matchId != null);
        List<TrackedEntitySummary> availablePlayers = players == null ? List.of() : List.copyOf(players);
        Supplier<AnalyticsApiClient> matchClient = () -> sceneManager.apiClient().forMatch(matchId);
        playerStatsController.setApiClient(matchClient);
        playerHeatmap.setApiClient(matchClient);
        analysisPlayerSelector.setConverter(new StringConverter<>() {
            @Override
            public String toString(Integer id) {
                if (id == null) {
                    return "";
                }
                TrackedEntitySummary summary = findPlayer(id, availablePlayers);
                return summary == null ? text("player.id", id) : HomeController.formatPlayer(summary);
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
        playerLabel.setText(text("player.id", playerId));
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
