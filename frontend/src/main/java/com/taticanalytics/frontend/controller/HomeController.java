package com.taticanalytics.frontend.controller;

import static com.taticanalytics.frontend.text.UiText.text;

import java.io.IOException;
import java.util.List;

import com.taticanalytics.frontend.app.SceneManager;
import com.taticanalytics.frontend.client.AnalyticsApiClient;
import com.taticanalytics.frontend.client.ApiErrorTranslator;
import com.taticanalytics.frontend.component.DataStateView;
import com.taticanalytics.frontend.component.Icon;
import com.taticanalytics.frontend.concurrent.ApiTasks;
import com.taticanalytics.frontend.model.TrackedEntitySummary;

import javafx.application.Platform;
import javafx.beans.binding.Bindings;
import javafx.beans.value.ObservableValue;
import javafx.concurrent.Task;
import javafx.css.PseudoClass;
import javafx.fxml.FXML;
import javafx.geometry.Bounds;
import javafx.scene.Node;
import javafx.scene.Scene;
import javafx.scene.control.Button;
import javafx.scene.control.ComboBox;
import javafx.scene.control.Label;
import javafx.scene.control.ListCell;
import javafx.scene.control.ScrollPane;
import javafx.scene.control.Tooltip;
import javafx.scene.layout.StackPane;
import javafx.scene.layout.VBox;
import javafx.scene.text.TextFlow;
import javafx.stage.Window;
import javafx.util.StringConverter;

public class HomeController {
    private static final System.Logger LOGGER = System.getLogger(HomeController.class.getName());
    private static final PseudoClass COMPACT = PseudoClass.getPseudoClass("compact");
    private static final PseudoClass NARROW = PseudoClass.getPseudoClass("narrow");
    /** The tilted cards only show when they fit beside the title. */
    private static final double CARDS_MIN_WIDTH = 1150;
    /** Below this height the badge and the title give their room to the controls. */
    private static final double TITLE_MIN_HEIGHT = 420;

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
    @FXML
    private Button uploadButton;
    @FXML
    private VBox page;
    @FXML
    private Label heroBadge;
    @FXML
    private TextFlow heroTitle;
    @FXML
    private VBox runCard;
    @FXML
    private VBox possessionCard;
    @FXML
    private StackPane runIcon;
    @FXML
    private StackPane possessionIcon;

    private SceneManager sceneManager;
    private String matchId;
    private AnalyticsApiClient apiClient;
    private ObservableValue<Boolean> showing;
    private Task<List<TrackedEntitySummary>> pendingQuery;
    private long queryVersion;
    private Integer pendingSelectedPlayerId;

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
        initializeHero();
        heroBadge.managedProperty().bind(heroBadge.visibleProperty());
        heroTitle.managedProperty().bind(heroTitle.visibleProperty());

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
                            reveal(matchLabel);
                        }
                    });
                }
                loadPlayers();
            } else {
                cancelQuery();
            }
        });
    }

    private void initializeHero() {
        uploadButton.setGraphic(Icon.ARROW_RIGHT.node(18));
        sampleButton.setGraphic(Icon.PLAY_CIRCLE.node(20));
        runIcon.getChildren().add(Icon.PERSON_SIMPLE_RUN.node(24));
        possessionIcon.getChildren().add(Icon.SOCCER_BALL.node(24));
        root.widthProperty().addListener((observable, previous, width) -> adaptToSize());
        root.heightProperty().addListener((observable, previous, height) -> adaptToSize());
    }

    private void adaptToSize() {
        double width = root.getWidth();
        page.pseudoClassStateChanged(COMPACT, width < 900 || root.getHeight() < 760);
        page.pseudoClassStateChanged(NARROW, width < 520);
        boolean title = root.getHeight() >= TITLE_MIN_HEIGHT;
        heroBadge.setVisible(title);
        heroTitle.setVisible(title);
        boolean cards = width >= CARDS_MIN_WIDTH && title;
        runCard.setVisible(cards);
        possessionCard.setVisible(cards);
        double offset = Math.min(500, width / 2 - 130);
        runCard.setTranslateX(-offset);
        runCard.setTranslateY(140);
        possessionCard.setTranslateX(offset);
        possessionCard.setTranslateY(105);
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
    }

    public Integer selectedPlayerId() {
        TrackedEntitySummary selected = playerSelector.getValue();
        return selected != null ? Integer.valueOf(selected.id()) : pendingSelectedPlayerId;
    }

    public void restoreSelectedPlayerId(Integer playerId) {
        this.pendingSelectedPlayerId = playerId;
        if (playerId != null && !playerSelector.getItems().isEmpty()) {
            playerSelector.getItems().stream()
                    .filter(player -> player.id() == playerId)
                    .findFirst()
                    .ifPresent(playerSelector::setValue);
        }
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
            playersState.showResult(players, List::isEmpty, items -> {
                playerSelector.getItems().setAll(items);
                if (pendingSelectedPlayerId != null) {
                    int targetId = pendingSelectedPlayerId;
                    items.stream()
                            .filter(player -> player.id() == targetId)
                            .findFirst()
                            .ifPresent(playerSelector::setValue);
                    pendingSelectedPlayerId = null;
                }
            });
            var focusOwner = root.getScene().getFocusOwner();
            if (!players.isEmpty() && (focusOwner == matchLabel || focusOwner == playersState)) {
                playerSelector.requestFocus();
                reveal(playerSelector);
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
                reveal(playersState);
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
    private void handleRadar() {
        com.taticanalytics.frontend.component.TrackingRadar.open(root.getScene().getWindow());
    }

    @FXML
    private void handleCalibration() {
        com.taticanalytics.frontend.calibration.CalibrationEditor.open(root.getScene().getWindow());
    }

    @FXML
    private void handleUpload() {
        try {
            sceneManager.showMatchUpload();
        } catch (IOException error) {
            LOGGER.log(System.Logger.Level.ERROR, "Failed to open match upload.", error);
            showNavigationError(text("navigation.upload.error"));
        }
    }

    /** The message sits at the end of the panel, which small windows leave below the fold. */
    private void showNavigationError(String message) {
        navigationError.setText(message);
        reveal(navigationError);
    }

    @FXML
    private void handleSample() {
        if (matchId == null) {
            focusPlayerChoice();
            return;
        }
        try {
            sceneManager.showDashboard(null);
        } catch (IOException error) {
            LOGGER.log(System.Logger.Level.ERROR, "Failed to open the sample dashboard.", error);
            showNavigationError(text("navigation.sample.error"));
        }
    }

    /** The sample is already open: take the user to the next step, choosing a player. */
    private void focusPlayerChoice() {
        // While there are no players the state view takes the focus, and hands it to the selector later.
        Node target = playerSelector.isDisabled() ? playersState : playerSelector;
        reveal(playersState);
        target.requestFocus();
    }

    /** Scrolls just enough for the node to be seen; the title pushes it down in small windows. */
    private void reveal(Node node) {
        root.applyCss();
        root.layout();
        Node content = root.getContent();
        double viewport = root.getViewportBounds().getHeight();
        double hidden = content.getLayoutBounds().getHeight() - viewport;
        if (hidden <= 0) {
            return;
        }
        Bounds bounds = content.sceneToLocal(node.localToScene(node.getLayoutBounds()));
        double top = root.getVvalue() * hidden;
        if (bounds.getMinY() < top) {
            root.setVvalue(Math.max(0, bounds.getMinY() / hidden));
        } else if (bounds.getMaxY() > top + viewport) {
            // A node taller than the window keeps its start in sight.
            root.setVvalue(Math.min(1, Math.min(bounds.getMinY(), bounds.getMaxY() - viewport) / hidden));
        }
    }

    @FXML
    private void handlePlayerPossession() {
        TrackedEntitySummary player = playerSelector.getValue();
        try {
            sceneManager.showPlayerPossession(player == null ? null : player.id());
        } catch (IOException error) {
            LOGGER.log(System.Logger.Level.ERROR, "Failed to open player possession.", error);
            showNavigationError(text("navigation.possession.error"));
        }
    }

    @FXML
    private void handleTeamPossession() {
        try {
            sceneManager.showTeamPossession();
        } catch (IOException error) {
            LOGGER.log(System.Logger.Level.ERROR, "Failed to open team possession.", error);
            showNavigationError(text("navigation.possession.error"));
        }
    }

    @FXML
    private void handleDistanceRanking() {
        try {
            sceneManager.showDistanceRanking();
        } catch (IOException error) {
            LOGGER.log(System.Logger.Level.ERROR, "Failed to open distance ranking.", error);
            showNavigationError(text("navigation.distanceRanking.error"));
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
            showNavigationError(text("navigation.analysis.error"));
        }
    }
}
