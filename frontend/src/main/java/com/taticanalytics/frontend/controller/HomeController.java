package com.taticanalytics.frontend.controller;

import static com.taticanalytics.frontend.text.UiText.text;

import java.io.IOException;
import java.util.List;

import com.taticanalytics.frontend.app.SceneManager;
import com.taticanalytics.frontend.client.AnalyticsApiClient;
import com.taticanalytics.frontend.client.ApiErrorTranslator;
import com.taticanalytics.frontend.component.DataStateView;
import com.taticanalytics.frontend.concurrent.ApiTasks;
import com.taticanalytics.frontend.model.TrackedEntitySummary;

import javafx.application.Platform;
import javafx.beans.binding.Bindings;
import javafx.beans.value.ObservableValue;
import javafx.concurrent.Task;
import javafx.fxml.FXML;
import javafx.scene.Scene;
import javafx.scene.control.Button;
import javafx.scene.control.ComboBox;
import javafx.scene.control.Label;
import javafx.scene.control.ListCell;
import javafx.scene.control.ScrollPane;
import javafx.scene.control.Tooltip;
import javafx.stage.Window;
import javafx.util.StringConverter;

public class HomeController {
    private static final System.Logger LOGGER = System.getLogger(HomeController.class.getName());

    @FXML
    private ScrollPane root;
    @FXML
    private ComboBox<TrackedEntitySummary> playerSelector;
    @FXML
    private DataStateView playersState;
    @FXML
    private Button analyzeButton;
    @FXML
    private Label navigationError;
    @FXML
    private Label matchLabel;
    @FXML
    private Label matchCodeLabel;
    @FXML
    private Button sampleButton;

    private SceneManager sceneManager;
    private String matchId;
    private AnalyticsApiClient apiClient;
    private ObservableValue<Boolean> showing;
    private Task<List<TrackedEntitySummary>> pendingQuery;
    private long queryVersion;

    @FXML
    private void initialize() {
        playerSelector.setConverter(new StringConverter<>() {
            @Override
            public String toString(TrackedEntitySummary player) {
                return formatPlayer(player);
            }

            @Override
            public TrackedEntitySummary fromString(String text) {
                throw new UnsupportedOperationException("The player selector is not editable.");
            }
        });
        // Keep the prompt visible when the same Home clears a previous selection on re-show.
        playerSelector.setButtonCell(new ListCell<>() {
            @Override
            protected void updateItem(TrackedEntitySummary player, boolean empty) {
                super.updateItem(player, empty);
                setText(empty || player == null ? playerSelector.getPromptText() : formatPlayer(player));
            }
        });
        playerSelector.disableProperty().bind(Bindings.isEmpty(playerSelector.getItems()));
        analyzeButton.disableProperty().bind(playerSelector.valueProperty().isNull());
        navigationError.visibleProperty().bind(navigationError.textProperty().isNotEmpty());
        navigationError.managedProperty().bind(navigationError.visibleProperty());
        playersState.setEmptyMessage(text("home.players.empty"));
        matchCodeLabel.managedProperty().bind(matchCodeLabel.visibleProperty());
        sampleButton.managedProperty().bind(sampleButton.visibleProperty());

        showing = root.sceneProperty()
                .flatMap(Scene::windowProperty)
                .flatMap(Window::showingProperty)
                .orElse(false);
        showing.addListener((observable, wasShowing, isShowing) -> {
            if (isShowing) {
                if (matchId != null) {
                    // The ScrollPane skin attaches its content after the scene changes.
                    Platform.runLater(() -> {
                        if (showing.getValue()) {
                            matchLabel.requestFocus();
                        }
                    });
                }
                loadPlayers();
            } else {
                cancelQuery();
            }
        });
    }

    public void setSceneManager(SceneManager sceneManager) {
        configure(sceneManager, null);
    }

    public void configure(SceneManager sceneManager, String matchId) {
        configure(sceneManager, matchId, null);
    }

    public void configure(SceneManager sceneManager, String matchId, String matchName) {
        this.sceneManager = sceneManager;
        this.matchId = matchId;
        applyMatchLabel(matchLabel, matchId, matchName);
        boolean showCode = matchId != null && hasMatchName(matchName);
        matchCodeLabel.setText(showCode ? text("match.code", matchId) : "");
        matchCodeLabel.setVisible(showCode);
        matchLabel.setFocusTraversable(matchId != null && !showCode);
        sampleButton.setVisible(matchId != null);
    }

    Task<List<TrackedEntitySummary>> pendingQuery() {
        return pendingQuery;
    }

    private void loadPlayers() {
        if (!showing.getValue() || pendingQuery != null) {
            return;
        }

        navigationError.setText("");
        playersState.showLoading(text("players.loading"), true);
        playersState.setOnRetry(this::loadPlayers);
        playerSelector.getSelectionModel().clearSelection();
        playerSelector.setValue(null);
        playerSelector.getItems().clear();

        String requestedMatchId = matchId;
        long version = ++queryVersion;
        pendingQuery = ApiTasks.submit(
                () -> apiClient().forMatch(requestedMatchId).listEntities().stream()
                        .filter(entity -> "player".equals(entity.type()))
                        .toList(),
                players -> showPlayers(version, players),
                error -> showQueryFailure(version, error));
    }

    private AnalyticsApiClient apiClient() {
        SceneManager manager = sceneManager;
        if (manager != null) {
            return manager.apiClient();
        }
        synchronized (this) {
            if (apiClient == null) {
                apiClient = new AnalyticsApiClient();
            }
            return apiClient;
        }
    }

    static String formatPlayer(TrackedEntitySummary player) {
        if (player == null) {
            return "";
        }
        String team = player.teamId() == null ? text("team.unknown") : text("team.id", player.teamId());
        return text("player.withTeam", text("player.id", player.id()), team);
    }

    static String formatMatch(String matchId) {
        return formatMatch(matchId, null);
    }

    static String formatMatch(String matchId, String matchName) {
        if (matchId == null) {
            return text("match.sample");
        }
        String identifier = hasMatchName(matchName) ? matchName.strip() : matchId;
        return text("match.uploaded", identifier);
    }

    static void applyMatchLabel(Label label, String matchId, String matchName) {
        label.setText(formatMatch(matchId, matchName));
        if (matchId != null && hasMatchName(matchName)) {
            String code = text("match.code", matchId);
            label.setTooltip(new Tooltip(code));
            label.setAccessibleHelp(code);
        } else {
            label.setTooltip(null);
            label.setAccessibleHelp(null);
        }
    }

    private static boolean hasMatchName(String matchName) {
        return matchName != null && !matchName.isBlank();
    }

    private void showPlayers(long version, List<TrackedEntitySummary> players) {
        if (version == queryVersion) {
            pendingQuery = null;
            playersState.showResult(players, List::isEmpty, playerSelector.getItems()::setAll);
            var focusOwner = root.getScene().getFocusOwner();
            if (!players.isEmpty() && (focusOwner == matchLabel || focusOwner == playersState)) {
                playerSelector.requestFocus();
            }
        }
    }

    private void showQueryFailure(long version, Throwable error) {
        if (version == queryVersion) {
            pendingQuery = null;
            if (ApiErrorTranslator.isUnavailableMatch(error)) {
                playersState.setOnRetry(null);
            }
            playersState.showFailure(error);
            if (matchLabel == root.getScene().getFocusOwner()) {
                playersState.requestFocus();
            }
        }
    }

    private void cancelQuery() {
        if (pendingQuery != null) {
            // Invalidate any completion event already queued on the FX thread.
            queryVersion++;
            Task<?> query = pendingQuery;
            pendingQuery = null;
            query.cancel();
        }
    }

    @FXML
    private void handleUpload() {
        try {
            sceneManager.showMatchUpload();
        } catch (IOException error) {
            LOGGER.log(System.Logger.Level.ERROR, "Failed to open match upload.", error);
            navigationError.setText(text("navigation.upload.error"));
        }
    }

    @FXML
    private void handleSample() {
        try {
            sceneManager.showDashboard(null);
        } catch (IOException error) {
            LOGGER.log(System.Logger.Level.ERROR, "Failed to open the sample dashboard.", error);
            navigationError.setText(text("navigation.sample.error"));
        }
    }

    @FXML
    private void handlePlayerPossession() {
        TrackedEntitySummary player = playerSelector.getValue();
        try {
            sceneManager.showPlayerPossession(player == null ? null : player.id());
        } catch (IOException error) {
            LOGGER.log(System.Logger.Level.ERROR, "Failed to open player possession.", error);
            navigationError.setText(text("navigation.playerPossession.error"));
        }
    }

    @FXML
    private void handleTeamPossession() {
        try {
            sceneManager.showTeamPossession();
        } catch (IOException error) {
            LOGGER.log(System.Logger.Level.ERROR, "Failed to open team possession.", error);
            navigationError.setText(text("navigation.teamPossession.error"));
        }
    }

    @FXML
    private void handleDistanceRanking() {
        try {
            sceneManager.showDistanceRanking();
        } catch (IOException error) {
            LOGGER.log(System.Logger.Level.ERROR, "Failed to open distance ranking.", error);
            navigationError.setText(text("navigation.distanceRanking.error"));
        }
    }

    @FXML
    private void handleAnalyze() {
        TrackedEntitySummary player = playerSelector.getValue();
        if (player == null) {
            return;
        }

        try {
            sceneManager.showPlayerAnalysis(player.id(), List.copyOf(playerSelector.getItems()));
        } catch (IOException error) {
            LOGGER.log(System.Logger.Level.ERROR, "Failed to open player analysis.", error);
            navigationError.setText(text("navigation.analysis.error"));
        }
    }
}
