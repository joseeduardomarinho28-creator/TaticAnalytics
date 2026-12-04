package com.taticanalytics.frontend.controller;

import java.util.List;

import com.taticanalytics.frontend.client.AnalyticsApiClient;
import com.taticanalytics.frontend.client.ApiClientException;
import com.taticanalytics.frontend.concurrent.ApiTasks;
import com.taticanalytics.frontend.model.TrackedEntitySummary;

import javafx.beans.value.ObservableValue;
import javafx.concurrent.Task;
import javafx.fxml.FXML;
import javafx.scene.Scene;
import javafx.scene.control.Button;
import javafx.scene.control.Label;
import javafx.stage.Window;

public class HomeController {
    private static final System.Logger LOGGER = System.getLogger(HomeController.class.getName());
    private static final String QUERY_IDLE = "Aguardando a consulta.";

    @FXML
    private Label statusLabel;
    @FXML
    private Label queryStatusLabel;
    @FXML
    private Button queryButton;

    private AnalyticsApiClient apiClient;
    private ObservableValue<Boolean> showing;
    private Task<List<TrackedEntitySummary>> pendingQuery;
    private long queryVersion;

    @FXML
    private void initialize() {
        showing = queryStatusLabel.sceneProperty()
                .flatMap(Scene::windowProperty)
                .flatMap(Window::showingProperty)
                .orElse(false);
        showing.addListener((observable, wasShowing, isShowing) -> {
            if (!isShowing && pendingQuery != null) {
                Task<?> query = pendingQuery;
                finishQuery(++queryVersion, QUERY_IDLE);
                query.cancel();
            }
        });
    }

    @FXML
    private void handleTestAction() {
        statusLabel.setText("Botão acionado pelo controller.");
    }

    @FXML
    private void handleQuery() {
        if (!showing.getValue() || pendingQuery != null) {
            return;
        }

        long version = ++queryVersion;
        pendingQuery = ApiTasks.submit(
                () -> apiClient().listEntities(),
                entities -> finishQuery(version, "Entidades encontradas: " + entities.size()),
                error -> handleQueryFailure(version, error));
        queryStatusLabel.setText("Consultando a API…");
        queryButton.setDisable(true);
    }

    private synchronized AnalyticsApiClient apiClient() {
        if (apiClient == null) {
            apiClient = new AnalyticsApiClient();
        }
        return apiClient;
    }

    private void handleQueryFailure(long version, Throwable error) {
        if (version != queryVersion) {
            return;
        }

        String detail = error.getClass().getName();
        if (error instanceof ApiClientException apiError) {
            detail = apiError.getKind().name();
            if (apiError.getStatusCode().isPresent()) {
                detail += " (HTTP " + apiError.getStatusCode().getAsInt() + ")";
            }
        }
        // Exception messages can contain configuration values, URLs or response data.
        LOGGER.log(System.Logger.Level.WARNING, "Falha na consulta de entidades na Home ({0}).", detail);
        finishQuery(version, "Não foi possível consultar a API.");
    }

    private void finishQuery(long version, String message) {
        // A completed task can still have an FX event queued when the screen is hidden.
        if (version == queryVersion) {
            pendingQuery = null;
            queryStatusLabel.setText(message);
            queryButton.setDisable(false);
        }
    }
}
