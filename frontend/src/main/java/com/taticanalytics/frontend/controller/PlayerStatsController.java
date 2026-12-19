package com.taticanalytics.frontend.controller;

import static com.taticanalytics.frontend.text.UiText.text;

import java.util.Locale;
import java.util.function.Supplier;

import com.taticanalytics.frontend.client.AnalyticsApiClient;
import com.taticanalytics.frontend.client.ApiErrorTranslator;
import com.taticanalytics.frontend.component.DataStateView;
import com.taticanalytics.frontend.component.Icon;
import com.taticanalytics.frontend.concurrent.ApiTasks;
import com.taticanalytics.frontend.model.PlayerStats;
import com.taticanalytics.frontend.ranking.RankingText;
import com.taticanalytics.frontend.text.UiText;

import javafx.beans.value.ObservableValue;
import javafx.concurrent.Task;
import javafx.fxml.FXML;
import javafx.scene.Scene;
import javafx.scene.control.Label;
import javafx.scene.layout.VBox;
import javafx.stage.Window;

public class PlayerStatsController {
    @FXML
    private DataStateView statsState;

    @FXML
    private VBox distanceCard;
    @FXML
    private VBox speedCard;
    @FXML
    private VBox sprintsCard;
    @FXML
    private VBox highIntensityCard;
    @FXML
    private VBox accelerationCard;
    @FXML
    private VBox decelerationCard;
    @FXML
    private Label distanceValue;
    @FXML
    private Label speedValue;
    @FXML
    private Label sprintsValue;
    @FXML
    private Label highIntensityValue;
    @FXML
    private Label accelerationValue;
    @FXML
    private Label accelerationNote;
    @FXML
    private Label decelerationValue;
    @FXML
    private Label decelerationNote;
    @FXML
    private Label statsNote;

    private ObservableValue<Boolean> showing;
    private Supplier<AnalyticsApiClient> apiClient;
    private Integer playerId;
    private Integer frameCount;
    private Task<PlayerStats> pendingQuery;
    private long queryVersion;

    @FXML
    private void initialize() {
        statsNote.managedProperty().bind(statsNote.textProperty().isNotEmpty());
        distanceCard.getChildren().add(0, StatCard.heading(Icon.PERSON_SIMPLE_RUN, text("stats.distance")));
        speedCard.getChildren().add(0, StatCard.heading(Icon.LIGHTNING, text("stats.speed")));
        sprintsCard.getChildren().add(0, StatCard.heading(Icon.TIMER, text("stats.sprints")));
        highIntensityCard.getChildren().add(0, StatCard.heading(Icon.FLAME, text("stats.highIntensity")));
        accelerationCard.getChildren().add(0, StatCard.heading(Icon.TREND_UP, text("stats.acceleration")));
        decelerationCard.getChildren().add(0, StatCard.heading(Icon.TREND_DOWN, text("stats.deceleration")));
        showing = statsState.sceneProperty()
                .flatMap(Scene::windowProperty)
                .flatMap(Window::showingProperty)
                .orElse(false);
        showing.addListener((observable, wasShowing, isShowing) -> {
            if (isShowing) {
                loadStats();
            } else {
                cancelQuery();
            }
        });
    }

    public void setApiClient(Supplier<AnalyticsApiClient> apiClient) {
        this.apiClient = apiClient;
    }

    public void setPlayer(int playerId, Integer frameCount) {
        cancelQuery();
        this.playerId = playerId;
        this.frameCount = frameCount;
        loadStats();
    }

    private void loadStats() {
        if (!showing.getValue() || playerId == null || pendingQuery != null) {
            return;
        }

        distanceValue.setText(text("value.unavailable"));
        speedValue.setText(text("value.unavailable"));
        sprintsValue.setText(text("value.unavailable"));
        highIntensityValue.setText(text("value.unavailable"));
        accelerationValue.setText(text("value.unavailable"));
        accelerationNote.setText(text("stats.acceleration.window"));
        decelerationValue.setText(text("value.unavailable"));
        decelerationNote.setText(text("stats.deceleration.window"));
        statsNote.setText("");
        if (frameCount != null && frameCount < 2) {
            statsState.showEmpty(text("stats.insufficient"));
            return;
        }

        statsState.showLoading(text("stats.loading"), true);
        int requestedId = playerId;
        long version = ++queryVersion;
        pendingQuery = ApiTasks.submit(
                () -> apiClient.get().getPlayerStats(requestedId),
                stats -> showStats(version, stats),
                error -> showFailure(version, error));
    }

    private void showStats(long version, PlayerStats stats) {
        if (version != queryVersion) {
            return;
        }

        pendingQuery = null;
        double meters = stats.totalDistance();
        Double speedKmh = stats.maxSpeedKmh();
        distanceValue.setText(RankingText.meters(meters));
        speedValue.setText(speedKmh == null ? text("value.unavailable")
                : String.format(UiText.locale(), "%.1f km/h", speedKmh));
        sprintsValue.setText(Integer.toString(stats.sprintCount()));
        highIntensityValue.setText(formatHighIntensity(stats.highIntensityDistance()));
        Double maxAccel = stats.maxAcceleration();
        accelerationValue.setText(formatAccelerationValue(maxAccel));
        accelerationNote.setText(formatAccelerationNote(maxAccel, stats.accelerationCount()));
        Double maxDecel = stats.maxDeceleration();
        decelerationValue.setText(formatAccelerationValue(maxDecel));
        decelerationNote.setText(formatDecelerationNote(maxDecel, stats.decelerationCount()));
        statsNote.setText(speedKmh == null ? text("stats.speedUnavailable") : "");
        statsState.showContent();
    }

    static String formatHighIntensity(Double meters) {
        return meters == null ? text("value.unavailable") : RankingText.meters(meters);
    }

    static String formatAccelerationValue(Double value) {
        return value == null ? text("value.unavailable") : String.format(UiText.locale(), "%.1f m/s²", value);
    }

    static String formatAccelerationNote(Double maxAccel, int count) {
        return maxAccel == null ? text("stats.acceleration.window") : text("stats.acceleration.efforts", count);
    }

    static String formatDecelerationNote(Double maxDecel, int count) {
        return maxDecel == null ? text("stats.deceleration.window") : text("stats.deceleration.efforts", count);
    }

    private void showFailure(long version, Throwable error) {
        if (version == queryVersion) {
            pendingQuery = null;
            statsState.setOnRetry(ApiErrorTranslator.isUnavailableMatch(error) ? null : this::loadStats);
            statsState.showFailure(error);
        }
    }

    Task<PlayerStats> pendingQuery() {
        return pendingQuery;
    }

    private void cancelQuery() {
        if (pendingQuery != null) {
            // Completion may already be queued on the JavaFX Application Thread.
            queryVersion++;
            Task<PlayerStats> query = pendingQuery;
            pendingQuery = null;
            query.cancel();
        }
    }
}
