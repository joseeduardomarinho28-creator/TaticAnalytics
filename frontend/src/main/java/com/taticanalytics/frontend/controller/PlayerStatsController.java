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

import javafx.beans.value.ObservableValue;
import javafx.concurrent.Task;
import javafx.fxml.FXML;
import javafx.scene.Scene;
import javafx.scene.control.Label;
import javafx.scene.layout.VBox;
import javafx.stage.Window;

public class PlayerStatsController {
    private static final Locale PT_BR = Locale.forLanguageTag("pt-BR");
    private static final String LOADING_MESSAGE = text("stats.loading");
    private static final String INSUFFICIENT_MESSAGE =
            text("stats.insufficient");
    private static final String AMBIGUOUS_ZERO_MESSAGE =
            text("stats.zeroNote");

    @FXML
    private DataStateView statsState;

    @FXML
    private VBox distanceCard;
    @FXML
    private VBox speedCard;
    @FXML
    private Label distanceValue;
    @FXML
    private Label speedValue;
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
        statsNote.setText("");
        if (frameCount != null && frameCount < 2) {
            statsState.showEmpty(INSUFFICIENT_MESSAGE);
            return;
        }

        statsState.showLoading(LOADING_MESSAGE, true);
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
        double speedKmh = stats.maxSpeedKmh();
        distanceValue.setText(formatDistance(meters));
        speedValue.setText(String.format(PT_BR, "%.1f km/h", speedKmh));
        statsNote.setText(meters == 0 && speedKmh == 0 ? AMBIGUOUS_ZERO_MESSAGE : "");
        statsState.showContent();
    }

    static String formatDistance(double meters) {
        return meters > 1000
                ? String.format(PT_BR, "%.2f km", meters / 1000)
                : String.format(PT_BR, "%.2f m", meters);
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
