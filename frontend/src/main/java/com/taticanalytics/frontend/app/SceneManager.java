package com.taticanalytics.frontend.app;

import com.taticanalytics.frontend.text.UiText;
import java.io.FileNotFoundException;
import java.io.IOException;
import java.net.URL;
import java.util.List;

import com.taticanalytics.frontend.client.AnalyticsApiClient;
import com.taticanalytics.frontend.controller.DistanceRankingScreenController;
import com.taticanalytics.frontend.controller.HomeController;
import com.taticanalytics.frontend.controller.MatchUploadController;
import com.taticanalytics.frontend.controller.PlayerAnalysisController;
import com.taticanalytics.frontend.controller.PlayerPossessionScreenController;
import com.taticanalytics.frontend.controller.TeamPossessionScreenController;
import com.taticanalytics.frontend.model.TrackedEntitySummary;

import javafx.fxml.FXMLLoader;
import javafx.scene.Parent;
import javafx.scene.Scene;
import javafx.stage.Stage;

public class SceneManager {
    private final Stage stage;
    private final Object apiClientLock = new Object();
    private volatile AnalyticsApiClient apiClient;
    private String selectedMatchId;

    public SceneManager(Stage stage) {
        if (stage == null) {
            throw new IllegalArgumentException("O Stage não pode ser nulo.");
        }
        this.stage = stage;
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

    public void show(String fxmlPath) throws IOException {
        show(fxmlPath, null, List.of(), selectedMatchId);
    }

    public void showHome() throws IOException {
        show("/fxml/home.fxml");
    }

    /** Opens the dashboard for an uploaded match, or for the sample when matchId is null. */
    public void showDashboard(String matchId) throws IOException {
        show("/fxml/home.fxml", null, List.of(), matchId);
        selectedMatchId = matchId;
    }

    public void showMatchUpload() throws IOException {
        show("/fxml/match-upload.fxml");
    }

    public void showPlayerAnalysis(int playerId) throws IOException {
        showPlayerAnalysis(playerId, List.of());
    }

    public void showPlayerAnalysis(int playerId, List<TrackedEntitySummary> players) throws IOException {
        show("/fxml/player-analysis.fxml", playerId, players, selectedMatchId);
    }

    public void showPlayerPossession() throws IOException {
        showPlayerPossession(null);
    }

    public void showPlayerPossession(Integer selectedPlayerId) throws IOException {
        show("/fxml/player-possession-screen.fxml", selectedPlayerId, List.of(), selectedMatchId);
    }

    public void showTeamPossession() throws IOException {
        show("/fxml/team-possession-screen.fxml");
    }

    public void showDistanceRanking() throws IOException {
        show("/fxml/distance-ranking-screen.fxml");
    }

    private void show(String fxmlPath, Integer playerId, List<TrackedEntitySummary> players, String matchId)
            throws IOException {
        if (fxmlPath == null || fxmlPath.isBlank()) {
            throw new IllegalArgumentException("O caminho do FXML não pode ser nulo ou vazio.");
        }

        String resourcePath = fxmlPath.startsWith("/") ? fxmlPath : "/" + fxmlPath;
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
            home.configure(this, matchId);
        } else if (loader.getController() instanceof MatchUploadController upload) {
            upload.setSceneManager(this);
        } else if (loader.getController() instanceof PlayerAnalysisController analysis) {
            if (playerId == null) {
                throw new IllegalArgumentException("Informe o ID do jogador para abrir a análise.");
            }
            analysis.configure(this, playerId, players, matchId);
        } else if (loader.getController() instanceof PlayerPossessionScreenController possession) {
            possession.configure(this, matchId, playerId);
        } else if (loader.getController() instanceof TeamPossessionScreenController teamPossession) {
            teamPossession.configure(this, matchId);
        } else if (loader.getController() instanceof DistanceRankingScreenController ranking) {
            ranking.configure(this, matchId);
        }

        Scene scene = stage.getScene();
        if (scene == null) {
            stage.setScene(new Scene(root));
        } else {
            scene.setRoot(root);
        }

        if (!stage.isShowing()) {
            stage.show();
        }
        root.applyCss();
    }
}
