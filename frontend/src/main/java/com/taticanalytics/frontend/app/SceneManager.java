package com.taticanalytics.frontend.app;

import java.io.FileNotFoundException;
import java.io.IOException;
import java.net.URL;

import javafx.fxml.FXMLLoader;
import javafx.scene.Parent;
import javafx.scene.Scene;
import javafx.stage.Stage;

public class SceneManager {
    private final Stage stage;

    public SceneManager(Stage stage) {
        if (stage == null) {
            throw new IllegalArgumentException("O Stage não pode ser nulo.");
        }
        this.stage = stage;
    }

    public void show(String fxmlPath) throws IOException {
        if (fxmlPath == null || fxmlPath.isBlank()) {
            throw new IllegalArgumentException("O caminho do FXML não pode ser nulo ou vazio.");
        }

        String resourcePath = fxmlPath.startsWith("/") ? fxmlPath : "/" + fxmlPath;
        URL location = SceneManager.class.getResource(resourcePath);
        if (location == null) {
            throw new FileNotFoundException("FXML não encontrado: " + resourcePath);
        }

        Object loadedRoot = FXMLLoader.load(location);
        if (!(loadedRoot instanceof Parent root)) {
            String rootType = loadedRoot == null ? "nula" : loadedRoot.getClass().getName();
            throw new IOException("A raiz do FXML " + resourcePath
                    + " deve ser um javafx.scene.Parent, mas é " + rootType + ".");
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
