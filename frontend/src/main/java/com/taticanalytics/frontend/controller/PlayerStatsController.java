package com.taticanalytics.frontend.controller;

import java.util.Locale;
import java.util.function.Supplier;

import com.taticanalytics.frontend.client.AnalyticsApiClient;
import com.taticanalytics.frontend.client.ApiErrorTranslator;
import com.taticanalytics.frontend.concurrent.ApiTasks;
import com.taticanalytics.frontend.model.PlayerStats;

import javafx.beans.value.ObservableValue;
import javafx.concurrent.Task;
import javafx.fxml.FXML;
import javafx.scene.Scene;
import javafx.scene.control.Button;
import javafx.scene.control.Label;
import javafx.stage.Window;

public class PlayerStatsController {
    private static final Locale PT_BR = Locale.forLanguageTag("pt-BR");

    @FXML
    private Label distanceValue;
    @FXML
    private Label speedValue;
    @FXML
    private Label statsStatus;
    @FXML
    private Button statsRetry;

    private ObservableValue<Boolean> showing;
    private Supplier<AnalyticsApiClient> apiClient;
    private Integer playerId;
    private Integer frameCount;
    private Task<PlayerStats> pendingQuery;
    private long queryVersion;

    @FXML
    private void initialize() {
        statsStatus.visibleProperty().bind(statsStatus.textProperty().isNotEmpty());
        statsStatus.managedProperty().bind(statsStatus.visibleProperty());
        statsRetry.managedProperty().bind(statsRetry.visibleProperty());
        showing = statsStatus.sceneProperty()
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

    @FXML
    private void loadStats() {
        if (!showing.getValue() || playerId == null || pendingQuery != null) {
            return;
        }

        distanceValue.setText("—");
        speedValue.setText("—");
        statsRetry.setVisible(false);
        if (frameCount != null && frameCount < 2) {
            statsStatus.setText("Dados insuficientes. O jogador apareceu em menos de dois quadros.");
            return;
        }

        statsStatus.setText("Carregando estatísticas…");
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
        distanceValue.setText(meters > 1000
                ? String.format(PT_BR, "%.1f km", meters / 1000)
                : String.format(PT_BR, "%.1f m", meters));
        speedValue.setText(String.format(PT_BR, "%.1f km/h", speedKmh));
        statsStatus.setText(meters == 0 && speedKmh == 0
                ? "A API retornou zero para as duas métricas. Não há evidência de trecho consecutivo para distinguir ausência de movimento de lacunas entre quadros."
                : "");
    }

    private void showFailure(long version, Throwable error) {
        if (version == queryVersion) {
            pendingQuery = null;
            statsStatus.setText(ApiErrorTranslator.report(error));
            statsRetry.setVisible(true);
        }
    }

    private void cancelQuery() {
        if (pendingQuery != null) {
            // Completion may already be queued on the JavaFX Application Thread.
            queryVersion++;
            Task<PlayerStats> query = pendingQuery;
            pendingQuery = null;
            statsStatus.setText("");
            query.cancel();
        }
    }
}
