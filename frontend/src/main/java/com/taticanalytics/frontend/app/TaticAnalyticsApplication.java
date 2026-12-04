package com.taticanalytics.frontend.app;

import java.io.IOException;

import com.taticanalytics.frontend.concurrent.ApiTasks;

import javafx.application.Application;
import javafx.stage.Stage;

public class TaticAnalyticsApplication extends Application {
    @Override
    public void start(Stage stage) throws IOException {
        stage.setTitle("TaticAnalytics");
        new SceneManager(stage).show("/fxml/home.fxml");
    }

    @Override
    public void stop() {
        ApiTasks.shutdown();
    }

    public static void main(String[] args) {
        launch(args);
    }
}
