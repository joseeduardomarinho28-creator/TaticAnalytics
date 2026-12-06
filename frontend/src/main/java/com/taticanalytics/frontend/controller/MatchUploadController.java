package com.taticanalytics.frontend.controller;

import java.io.File;
import java.io.IOException;
import java.nio.file.Path;
import java.util.Locale;
import java.util.Objects;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicLong;
import java.util.function.Consumer;
import java.util.function.Function;
import java.util.function.UnaryOperator;

import com.taticanalytics.frontend.app.SceneManager;
import com.taticanalytics.frontend.client.ApiErrorTranslator;
import com.taticanalytics.frontend.client.UploadProgress;
import com.taticanalytics.frontend.concurrent.ApiTasks;

import javafx.application.Platform;
import javafx.beans.value.ObservableValue;
import javafx.concurrent.Task;
import javafx.fxml.FXML;
import javafx.scene.Node;
import javafx.scene.Scene;
import javafx.scene.control.Button;
import javafx.scene.control.Label;
import javafx.scene.control.ProgressBar;
import javafx.scene.control.ScrollPane;
import javafx.scene.layout.VBox;
import javafx.stage.FileChooser;
import javafx.stage.Window;

/** Selects a tracking file and uploads it as a new match, off the JavaFX Application Thread. */
public class MatchUploadController {
    private static final System.Logger LOGGER = System.getLogger(MatchUploadController.class.getName());
    private static final double MIB = 1024.0 * 1024.0;
    private static final Locale PT_BR = Locale.forLanguageTag("pt-BR");

    @FXML
    private ScrollPane root;
    @FXML
    private Button chooseButton;
    @FXML
    private Label fileLabel;
    @FXML
    private Button sendButton;
    @FXML
    private Button cancelButton;
    @FXML
    private VBox progressBox;
    @FXML
    private ProgressBar progressBar;
    @FXML
    private Label progressLabel;
    @FXML
    private Label statusLabel;
    @FXML
    private Button backButton;
    @FXML
    private Button dashboardButton;

    private SceneManager sceneManager;
    private ObservableValue<Boolean> showing;
    private Function<Window, File> fileDialog = window -> createFileChooser().showOpenDialog(window);
    private Consumer<String> onMatchUploaded = this::openDashboard;
    private UnaryOperator<UploadProgress> progressDecorator = UnaryOperator.identity();
    private Path selectedFile;
    private String confirmedMatchId;
    private Task<String> pendingUpload;
    private long uploadVersion;

    @FXML
    private void initialize() {
        for (var node : new Node[] {cancelButton, progressBox, dashboardButton}) {
            node.managedProperty().bind(node.visibleProperty());
        }
        fileLabel.setText("Nenhum arquivo selecionado.");
        showIdle();

        showing = root.sceneProperty()
                .flatMap(Scene::windowProperty)
                .flatMap(Window::showingProperty)
                .orElse(false);
        showing.addListener((observable, wasShowing, isShowing) -> {
            if (!isShowing) {
                cancelUpload();
            }
        });
    }

    public void setSceneManager(SceneManager sceneManager) {
        this.sceneManager = sceneManager;
    }

    /**
     * Receives the match ID of each upload confirmed by the server, on the JavaFX Application Thread,
     * after the screen shows the result. Uploads cancelled or abandoned with the screen never call it.
     */
    public void setOnMatchUploaded(Consumer<String> onMatchUploaded) {
        this.onMatchUploaded = Objects.requireNonNull(onMatchUploaded, "onMatchUploaded");
    }

    void setFileDialog(Function<Window, File> fileDialog) {
        this.fileDialog = fileDialog;
    }

    /** Lets window tests hold an upload at a chosen point of its publication. */
    void setProgressDecorator(UnaryOperator<UploadProgress> progressDecorator) {
        this.progressDecorator = progressDecorator;
    }

    Task<String> pendingUpload() {
        return pendingUpload;
    }

    static FileChooser createFileChooser() {
        FileChooser chooser = new FileChooser();
        chooser.setTitle("Selecionar arquivo de rastreamento");
        chooser.getExtensionFilters().add(new FileChooser.ExtensionFilter("Rastreamento JSON (*.json)", "*.json"));
        return chooser;
    }

    @FXML
    private void handleChoose() {
        File file = fileDialog.apply(root.getScene().getWindow());
        if (file == null) {
            return;
        }
        confirmedMatchId = null;
        dashboardButton.setVisible(false);
        selectedFile = file.toPath();
        fileLabel.setText(file.getName());
        statusLabel.setText("");
        showIdle();
    }

    @FXML
    void handleSend() {
        if (!showing.getValue() || pendingUpload != null || selectedFile == null) {
            return;
        }
        Path file = selectedFile;
        SceneManager manager = sceneManager;
        long version = ++uploadVersion;
        UploadProgress progress = progressDecorator.apply(progressFor(version));

        chooseButton.setDisable(true);
        sendButton.setDisable(true);
        // Leaving mid-upload goes through Cancel, so the user reads what cancelling does not guarantee.
        backButton.setDisable(true);
        cancelButton.setVisible(true);
        progressBox.setVisible(true);
        progressBar.setProgress(ProgressBar.INDETERMINATE_PROGRESS);
        progressLabel.setText("Validando o arquivo…");
        statusLabel.setText("");

        // The client validates size and format before it sends any request.
        pendingUpload = ApiTasks.submit(
                () -> manager.apiClient().uploadMatch(file, progress),
                matchId -> showSuccess(version, matchId),
                error -> showFailure(version, error));
    }

    @FXML
    private void handleCancel() {
        // A false result means the outcome is already queued; let it reach the screen.
        if (pendingUpload != null && pendingUpload.cancel()) {
            finishUpload();
            statusLabel.setText(ApiErrorTranslator.UPLOAD_CANCELLED);
        }
    }

    @FXML
    private void handleBack() {
        try {
            sceneManager.showHome();
        } catch (IOException error) {
            LOGGER.log(System.Logger.Level.ERROR, "Failed to open home.", error);
            statusLabel.setText("Não foi possível voltar à tela inicial. Tente novamente.");
        }
    }

    @FXML
    private void handleOpenDashboard() {
        if (confirmedMatchId != null) {
            openDashboard(confirmedMatchId);
        }
    }

    private void openDashboard(String matchId) {
        try {
            sceneManager.showDashboard(matchId);
        } catch (IOException error) {
            LOGGER.log(System.Logger.Level.ERROR, "Failed to open the uploaded match dashboard.", error);
            confirmedMatchId = matchId;
            dashboardButton.setVisible(true);
            statusLabel.setText("Partida registrada. Não foi possível abrir o dashboard. Identificador: " + matchId);
        }
    }

    /** Coalesces publisher callbacks so at most one update waits on the FX queue. */
    private UploadProgress progressFor(long version) {
        AtomicLong published = new AtomicLong();
        AtomicBoolean queued = new AtomicBoolean();
        return (bytes, total) -> {
            published.set(bytes);
            if (queued.compareAndSet(false, true)) {
                Platform.runLater(() -> {
                    queued.set(false);
                    showProgress(version, published.get(), total);
                });
            }
        };
    }

    private void showProgress(long version, long bytes, long total) {
        if (version != uploadVersion || pendingUpload == null) {
            return;
        }
        if (bytes < total) {
            double fraction = (double) bytes / total;
            progressBar.setProgress(fraction);
            progressLabel.setText(formatProgress(bytes, total));
        } else {
            // Handing every byte to the HTTP client does not confirm receipt or processing.
            progressBar.setProgress(ProgressBar.INDETERMINATE_PROGRESS);
            progressLabel.setText("Arquivo entregue para envio. Aguardando a confirmação do servidor…");
        }
    }

    static String formatProgress(long bytes, long total) {
        return String.format(PT_BR, "Enviando: %d%% (%.1f de %.1f MiB)",
                bytes * 100 / total, bytes / MIB, total / MIB);
    }

    private void showSuccess(long version, String matchId) {
        if (version != uploadVersion || pendingUpload == null) {
            return;
        }
        finishUpload();
        // Require a new selection so a second click cannot register the same match again.
        selectedFile = null;
        fileLabel.setText("Nenhum arquivo selecionado.");
        showIdle();
        statusLabel.setText("Partida registrada. Identificador: " + matchId);
        onMatchUploaded.accept(matchId);
    }

    private void showFailure(long version, Throwable error) {
        if (version != uploadVersion || pendingUpload == null) {
            return;
        }
        finishUpload();
        statusLabel.setText(ApiErrorTranslator.report(error));
    }

    private void cancelUpload() {
        if (pendingUpload != null) {
            Task<?> upload = pendingUpload;
            finishUpload();
            statusLabel.setText(ApiErrorTranslator.UPLOAD_CANCELLED);
            upload.cancel();
        }
    }

    private void finishUpload() {
        // Invalidate progress and completion events already queued on the FX thread.
        uploadVersion++;
        pendingUpload = null;
        showIdle();
    }

    private void showIdle() {
        chooseButton.setDisable(false);
        sendButton.setDisable(selectedFile == null);
        backButton.setDisable(false);
        cancelButton.setVisible(false);
        progressBox.setVisible(false);
    }
}
