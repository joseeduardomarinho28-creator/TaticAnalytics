package com.taticanalytics.frontend.app;

import com.taticanalytics.frontend.text.UiLanguage;
import com.taticanalytics.frontend.text.UiPreferences;
import com.taticanalytics.frontend.text.UiText;
import java.io.FileNotFoundException;
import java.io.IOException;
import java.net.URL;
import java.util.List;

import com.taticanalytics.frontend.client.AnalyticsApiClient;
import com.taticanalytics.frontend.component.NavBar;
import com.taticanalytics.frontend.component.PlayerHeatmapView;
import com.taticanalytics.frontend.component.Theme;
import com.taticanalytics.frontend.controller.DistanceRankingScreenController;
import com.taticanalytics.frontend.controller.HomeController;
import com.taticanalytics.frontend.controller.MatchUploadController;
import com.taticanalytics.frontend.controller.PlayerAnalysisController;
import com.taticanalytics.frontend.controller.PossessionScreenController;
import com.taticanalytics.frontend.model.TrackedEntitySummary;
import com.taticanalytics.frontend.ranking.PlayerStatsCache;

import javafx.fxml.FXMLLoader;
import javafx.scene.Node;
import javafx.scene.Parent;
import javafx.scene.Scene;
import javafx.scene.control.Control;
import javafx.scene.control.Label;
import javafx.scene.control.ScrollPane;
import javafx.stage.Stage;

public class SceneManager {
    private static final System.Logger LOGGER = System.getLogger(SceneManager.class.getName());
    private final Stage stage;
    private final Object apiClientLock = new Object();
    private final PlayerStatsCache playerStatsCache = new PlayerStatsCache();
    private volatile AnalyticsApiClient apiClient;
    private String selectedMatchId;
    private String selectedMatchName;
    private String currentFxmlPath;
    private Integer currentPlayerId;
    private List<TrackedEntitySummary> currentPlayers = List.of();
    private Object currentController;

    public SceneManager(Stage stage) {
        this(stage, null);
    }

    SceneManager(Stage stage, AnalyticsApiClient apiClient) {
        if (stage == null) {
            throw new IllegalArgumentException("O Stage não pode ser nulo.");
        }
        this.stage = stage;
        this.apiClient = apiClient;
    }

    public AnalyticsApiClient apiClient() {
        AnalyticsApiClient client = apiClient;
        if (client == null) {
            synchronized (apiClientLock) {
                client = apiClient;
                if (client == null) {
                    client = new AnalyticsApiClient();
                    apiClient = client;
                }
            }
        }
        return client;
    }

    /**
     * Client of the panels that describe the whole match around one player: the player list with
     * distances and the possession summary.
     */
    public AnalyticsApiClient overviewClient(String matchId) {
        return apiClient().forMatch(matchId);
    }

    /** Distances of the player list, shared by every player screen of this application. */
    public PlayerStatsCache playerStatsCache() {
        return playerStatsCache;
    }

    public void show(String fxmlPath) throws IOException {
        show(fxmlPath, null, List.of(), selectedMatchId, selectedMatchName);
    }

    public void showHome() throws IOException {
        show("/fxml/home.fxml");
    }

    /** Opens the dashboard for an uploaded match, or for the sample when matchId is null. */
    public void showDashboard(String matchId) throws IOException {
        showDashboard(matchId, null);
    }

    /** Opens the dashboard for an uploaded match identified by its file name, or the sample when matchId is null. */
    public void showDashboard(String matchId, String matchName) throws IOException {
        String normalizedName = normalizeMatchName(matchId, matchName);
        show("/fxml/home.fxml", null, List.of(), matchId, normalizedName);
        selectedMatchId = matchId;
        selectedMatchName = normalizedName;
    }

    public void showMatchUpload() throws IOException {
        show("/fxml/match-upload.fxml");
    }

    /** Opens the player screen with the match's player list and no player chosen. */
    public void showPlayers() throws IOException {
        show("/fxml/player-analysis.fxml");
    }

    public void showPlayerAnalysis(int playerId) throws IOException {
        showPlayerAnalysis(playerId, List.of());
    }

    public void showPlayerAnalysis(int playerId, List<TrackedEntitySummary> players) throws IOException {
        show("/fxml/player-analysis.fxml", playerId, players, selectedMatchId, selectedMatchName);
    }

    public void showPlayerPossession() throws IOException {
        showPlayerPossession(null);
    }

    public void showPlayerPossession(Integer selectedPlayerId) throws IOException {
        show("/fxml/possession-screen.fxml", selectedPlayerId, List.of(), selectedMatchId, selectedMatchName);
    }

    public void showTeamPossession() throws IOException {
        showPlayerPossession();
    }

    public Object currentController() {
        return currentController;
    }

    public void showDistanceRanking() throws IOException {
        show("/fxml/distance-ranking-screen.fxml");
    }

    /**
     * Switches the active UI language, reloads the current screen preserving local state, and
     * persists the choice. Refuses to switch while a match upload is in progress so the upload is
     * never cancelled, and rolls back the active language if reloading the screen fails.
     */
    public void switchLanguage(UiLanguage language) throws IOException {
        if (currentController instanceof MatchUploadController upload && upload.isUploading()) {
            return;
        }
        java.nio.file.Path uploadFile = currentController instanceof MatchUploadController upload
                ? upload.selectedFile() : null;
        Integer homeSelectedPlayer = currentController instanceof HomeController home
                ? home.selectedPlayerId() : null;
        Integer activePlayer = currentController instanceof PlayerAnalysisController analysis
                ? analysis.selectedPlayerId() : currentPlayerId;
        PlayerHeatmapView.DetailLevel heatmapDetail = currentController instanceof PlayerAnalysisController analysis
                ? analysis.heatmapDetailLevel() : null;
        Double possessionRadius = currentController instanceof PossessionScreenController possession
                ? possession.appliedRadius() : null;

        UiLanguage previous = UiText.language();
        UiText.setLanguage(language);
        try {
            if (currentFxmlPath != null) {
                show(currentFxmlPath, activePlayer, currentPlayers, selectedMatchId, selectedMatchName);
            }
        } catch (IOException | RuntimeException error) {
            UiText.setLanguage(previous);
            throw error;
        }

        if (currentController instanceof MatchUploadController upload && uploadFile != null) {
            upload.restoreSelectedFile(uploadFile);
        } else if (currentController instanceof HomeController home && homeSelectedPlayer != null) {
            home.restoreSelectedPlayerId(homeSelectedPlayer);
        } else if (currentController instanceof PlayerAnalysisController analysis && heatmapDetail != null) {
            analysis.setHeatmapDetailLevel(heatmapDetail);
        } else if (currentController instanceof PossessionScreenController possession && possessionRadius != null) {
            possession.restoreRadius(possessionRadius);
        }

        stage.setTitle(UiText.text("app.title"));
        try {
            UiPreferences.defaultStore().saveLanguage(language);
        } catch (IOException error) {
            LOGGER.log(System.Logger.Level.WARNING, "Could not save language preference.", error);
        }
    }

    private void show(String fxmlPath, Integer playerId, List<TrackedEntitySummary> players, String matchId,
            String matchName) throws IOException {
        if (fxmlPath == null || fxmlPath.isBlank()) {
            throw new IllegalArgumentException("O caminho do FXML não pode ser nulo ou vazio.");
        }

        String resourcePath = fxmlPath.startsWith("/") ? fxmlPath : "/" + fxmlPath;
        if (resourcePath.equals("/fxml/team-possession-screen.fxml")
                || resourcePath.equals("/fxml/player-possession-screen.fxml")) {
            resourcePath = "/fxml/possession-screen.fxml";
        }
        URL location = SceneManager.class.getResource(resourcePath);
        if (location == null) {
            throw new FileNotFoundException("FXML não encontrado: " + resourcePath);
        }

        FXMLLoader loader = new FXMLLoader(location, UiText.resources());
        Object loadedRoot = loader.load();
        if (!(loadedRoot instanceof Parent root)) {
            String rootType = loadedRoot == null ? "nula" : loadedRoot.getClass().getName();
            throw new IOException("A raiz do FXML " + resourcePath
                    + " deve ser um javafx.scene.Parent, mas é " + rootType + ".");
        }

        if (loader.getController() instanceof HomeController home) {
            home.configure(this, matchId, matchName);
        } else if (loader.getController() instanceof MatchUploadController upload) {
            upload.setSceneManager(this);
        } else if (loader.getController() instanceof PlayerAnalysisController analysis) {
            analysis.configure(this, playerId, players, matchId, matchName);
        } else if (loader.getController() instanceof PossessionScreenController possession) {
            possession.configure(this, matchId, matchName, playerId);
        } else if (loader.getController() instanceof DistanceRankingScreenController ranking) {
            ranking.configure(this, matchId, matchName);
        }

        NavBar navBar = loader.getNamespace().get("navBar") instanceof NavBar bar ? bar : null;
        if (navBar != null) {
            navBar.configure(this, pageOf(resourcePath));
        }

        currentFxmlPath = resourcePath;
        currentPlayerId = playerId;
        currentPlayers = players == null ? List.of() : List.copyOf(players);
        currentController = loader.getController();

        Scene scene = stage.getScene();
        if (scene == null) {
            scene = new Scene(root);
            Theme.apply(scene);
            stage.setScene(scene);
        } else {
            Theme.apply(scene);
            scene.setRoot(root);
        }

        if (!stage.isShowing()) {
            stage.show();
        }
        root.applyCss();
        // The bar comes first in every screen and would otherwise take the focus. A screen that picks
        // its own focus does so later, so this does not override it.
        if (navBar != null && !focusFirstControl(root)) {
            navBar.focusCurrent();
        }
    }

    /**
     * Focuses the first usable control outside the navigation bar. Text is not a control to act on,
     * and {@code no-initial-focus} marks actions that would undo what the user just opened.
     */
    private static boolean focusFirstControl(Node node) {
        if (node instanceof NavBar || !node.isVisible()) {
            return false;
        }
        if (node instanceof Control control && !(node instanceof ScrollPane) && !(node instanceof Label)
                && control.isFocusTraversable() && !control.isDisabled()
                && !control.getStyleClass().contains("no-initial-focus")) {
            control.requestFocus();
            return true;
        }
        if (node instanceof Parent parent) {
            for (Node child : parent.getChildrenUnmodifiable()) {
                if (focusFirstControl(child)) {
                    return true;
                }
            }
        }
        return false;
    }

    private static NavBar.Page pageOf(String resourcePath) {
        return switch (resourcePath) {
            case "/fxml/home.fxml" -> NavBar.Page.HOME;
            case "/fxml/player-analysis.fxml" -> NavBar.Page.PLAYERS;
            case "/fxml/distance-ranking-screen.fxml" -> NavBar.Page.RANKING;
            case "/fxml/possession-screen.fxml" -> NavBar.Page.POSSESSION;
            case "/fxml/match-upload.fxml" -> NavBar.Page.UPLOAD;
            default -> NavBar.Page.OTHER;
        };
    }

    private static String normalizeMatchName(String matchId, String matchName) {
        if (matchId == null || matchName == null || matchName.isBlank()) {
            return null;
        }
        return matchName.strip();
    }
}
