package com.taticanalytics.frontend.app;

import java.io.FileNotFoundException;
import java.io.IOException;
import java.net.URL;

import com.taticanalytics.frontend.client.AnalyticsApiClient;
import com.taticanalytics.frontend.controller.HomeController;
import com.taticanalytics.frontend.controller.PlayerAnalysisController;

import javafx.fxml.FXMLLoader;
import javafx.scene.Parent;
import javafx.scene.Scene;
import javafx.stage.Stage;

public class SceneManager {
    private final Stage stage;
    private final Object apiClientLock = new Object();
    private volatile AnalyticsApiClient apiClient;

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
        show(fxmlPath, null);
    }

    public void showHome() throws IOException {
        show("/fxml/home.fxml");
    }

    public void showPlayerAnalysis(int playerId) throws IOException {
        show("/fxml/player-analysis.fxml", playerId);
    }

    private void show(String fxmlPath, Integer playerId) throws IOException {
        if (fxmlPath == null || fxmlPath.isBlank()) {
            throw new IllegalArgumentException("O caminho do FXML não pode ser nulo ou vazio.");
        }

        String resourcePath = fxmlPath.startsWith("/") ? fxmlPath : "/" + fxmlPath;
        URL location = SceneManager.class.getResource(resourcePath);
        if (location == null) {
            throw new FileNotFoundException("FXML não encontrado: " + resourcePath);
        }

        FXMLLoader loader = new FXMLLoader(location);
        Object loadedRoot = loader.load();
        if (!(loadedRoot instanceof Parent root)) {
            String rootType = loadedRoot == null ? "nula" : loadedRoot.getClass().getName();
            throw new IOException("A raiz do FXML " + resourcePath
                    + " deve ser um javafx.scene.Parent, mas é " + rootType + ".");
        }

        if (loader.getController() instanceof HomeController home) {
            home.setSceneManager(this);
        } else if (loader.getController() instanceof PlayerAnalysisController analysis) {
            if (playerId == null) {
                throw new IllegalArgumentException("Informe o ID do jogador para abrir a análise.");
            }
            analysis.configure(this, playerId);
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
    }
}
