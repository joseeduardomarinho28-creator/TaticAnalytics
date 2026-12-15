package com.taticanalytics.frontend.app;

import static com.taticanalytics.frontend.text.UiText.text;

import java.io.IOException;
import java.net.URISyntaxException;
import java.nio.file.Path;

import com.taticanalytics.frontend.client.AnalyticsApiClient;
import com.taticanalytics.frontend.client.AnalyticsApiConfig;
import com.taticanalytics.frontend.component.DataStateView;
import com.taticanalytics.frontend.component.Theme;
import com.taticanalytics.frontend.concurrent.ApiTasks;
import com.taticanalytics.frontend.text.UiPreferences;
import com.taticanalytics.frontend.text.UiText;

import javafx.application.Application;
import javafx.scene.Scene;
import javafx.scene.control.Alert;
import javafx.stage.Stage;

public class TaticAnalyticsApplication extends Application {
    private static final System.Logger LOGGER = System.getLogger(TaticAnalyticsApplication.class.getName());
    private EmbeddedServer server;

    @Override
    public void start(Stage stage) throws IOException {
        UiText.setLanguage(UiPreferences.defaultStore().loadLanguage());
        stage.setTitle(text("app.title"));
        Theme.setWindowIcons(stage);
        if (!EmbeddedServer.isEnabled(Boolean.getBoolean(EmbeddedServer.ENABLED_PROPERTY),
                System.getenv(AnalyticsApiConfig.BASE_URL_ENV), System.getProperty(AnalyticsApiConfig.BASE_URL_PROPERTY))) {
            new SceneManager(stage).showHome();
            return;
        }

        server = new EmbeddedServer(appDirectory(), logDirectory());
        DataStateView status = new DataStateView();
        Scene loadingScene = new Scene(status, 800, 600);
        Theme.apply(loadingScene);
        stage.setScene(loadingScene);
        status.setOnRetry(() -> startServer(stage, status));
        startServer(stage, status);
        stage.show();
    }

    private void startServer(Stage stage, DataStateView status) {
        status.showLoading(text("server.starting"), true);
        ApiTasks.submit(() -> {
            server.ensureReady();
            return new AnalyticsApiClient(AnalyticsApiConfig.load().withBaseUrl(EmbeddedServer.BASE_URL));
        }, client -> {
            try {
                new SceneManager(stage, client).showHome();
            } catch (IOException error) {
                LOGGER.log(System.Logger.Level.ERROR, "Failed to open the home screen.", error);
                status.showError(text("server.homeFailed"));
            }
        }, error -> {
            if (error instanceof EmbeddedServer.AlreadyRunning) {
                Alert alert = new Alert(Alert.AlertType.INFORMATION, text("server.alreadyRunning"));
                alert.initOwner(stage);
                alert.setTitle(text("app.title"));
                alert.setHeaderText(null);
                alert.showAndWait();
                stage.close();
                return;
            }
            LOGGER.log(System.Logger.Level.ERROR, "Could not start the embedded server.", error);
            if (error instanceof EmbeddedServer.PortInUse) {
                status.showError(text("server.portInUse"));
            } else if (error instanceof EmbeddedServer.StartFailed failure && failure.log != null) {
                status.showError(text("server.startFailedWithLog", failure.log));
            } else {
                status.showError(text("server.startFailed"));
            }
        });
    }

    private static Path appDirectory() throws IOException {
        try {
            return Path.of(TaticAnalyticsApplication.class.getProtectionDomain().getCodeSource()
                    .getLocation().toURI()).getParent();
        } catch (URISyntaxException error) {
            throw new IOException("Could not locate the Windows image.", error);
        }
    }

    private static Path logDirectory() {
        String localAppData = System.getenv("LOCALAPPDATA");
        return localAppData == null || localAppData.isBlank()
                ? Path.of(System.getProperty("user.home"), ".taticanalytics", "logs")
                : Path.of(localAppData, "TaticAnalytics/logs");
    }

    @Override
    public void stop() {
        if (server != null) {
            try {
                server.close();
            } catch (IOException error) {
                LOGGER.log(System.Logger.Level.WARNING, "Could not release the desktop lock.", error);
            }
        }
        ApiTasks.shutdown();
    }

    public static void main(String[] args) {
        launch(args);
    }
}
