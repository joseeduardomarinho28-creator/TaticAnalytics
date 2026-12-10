package com.taticanalytics.frontend.app;

import static com.taticanalytics.frontend.text.UiText.text;

import java.io.IOException;

import com.taticanalytics.frontend.component.Theme;
import com.taticanalytics.frontend.concurrent.ApiTasks;

import javafx.application.Application;
import javafx.stage.Stage;

public class TaticAnalyticsApplication extends Application {
    @Override
    public void start(Stage stage) throws IOException {
        stage.setTitle(text("app.title"));
        Theme.setWindowIcons(stage);
        new SceneManager(stage).showHome();
    }

    @Override
    public void stop() {
        ApiTasks.shutdown();
    }

    public static void main(String[] args) {
        launch(args);
    }
}
