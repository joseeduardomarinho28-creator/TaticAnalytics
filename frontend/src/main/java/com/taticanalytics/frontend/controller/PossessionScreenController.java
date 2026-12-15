package com.taticanalytics.frontend.controller;

import static com.taticanalytics.frontend.text.UiText.text;

import java.io.IOException;
import java.util.function.Supplier;

import com.taticanalytics.frontend.app.SceneManager;
import com.taticanalytics.frontend.client.AnalyticsApiClient;

import javafx.css.PseudoClass;
import javafx.fxml.FXML;
import javafx.scene.Node;
import javafx.scene.control.Button;
import javafx.scene.control.Label;
import javafx.scene.control.ScrollPane;
import javafx.scene.layout.BorderPane;
import javafx.scene.layout.ColumnConstraints;
import javafx.scene.layout.FlowPane;
import javafx.scene.layout.GridPane;
import javafx.scene.layout.Priority;
import javafx.scene.layout.VBox;

/** Coordinates both possession panels for the currently selected match. */
public final class PossessionScreenController {
    private static final System.Logger LOGGER = System.getLogger(PossessionScreenController.class.getName());
    private static final double TWO_COLUMN_WIDTH = 720;
    private static final PseudoClass COMPACT = PseudoClass.getPseudoClass("compact");
    private static final PseudoClass WIDE = PseudoClass.getPseudoClass("wide");

    @FXML private ScrollPane screenScroll;
    @FXML private VBox headerBox;
    @FXML private VBox headerDetails;
    @FXML private BorderPane header;
    @FXML private FlowPane headerActions;
    @FXML private Label matchLabel;
    @FXML private Button sampleButton;
    @FXML private Label navigationError;
    @FXML private GridPane panels;
    @FXML private ColumnConstraints teamColumn;
    @FXML private ColumnConstraints playerColumn;
    @FXML private VBox playerPossession;
    @FXML private PlayerPossessionController playerPossessionController;
    @FXML private TeamPossessionController teamPossessionController;

    private SceneManager sceneManager;

    @FXML
    private void initialize() {
        matchLabel.accessibleTextProperty().bind(matchLabel.textProperty());
        sampleButton.managedProperty().bind(sampleButton.visibleProperty());
        navigationError.visibleProperty().bind(navigationError.textProperty().isNotEmpty());
        navigationError.managedProperty().bind(navigationError.visibleProperty());
        playerPossessionController.placeRadiusControls(
                headerActions, headerDetails, teamPossessionController::loadPossession);
        headerBox.widthProperty().addListener((observable, previous, width) ->
                headerBox.pseudoClassStateChanged(COMPACT, width.doubleValue() < 500));
        screenScroll.widthProperty().addListener((observable, previous, width) ->
                screenScroll.pseudoClassStateChanged(WIDE, width.doubleValue() >= 1120));
        panels.widthProperty().addListener((observable, previous, width) -> {
            if ((previous.doubleValue() >= TWO_COLUMN_WIDTH) != (width.doubleValue() >= TWO_COLUMN_WIDTH)) {
                layoutPanels(width.doubleValue() >= TWO_COLUMN_WIDTH);
            }
        });
        layoutPanels(false);
    }

    public Double appliedRadius() {
        return playerPossessionController.appliedRadius();
    }

    public void restoreRadius(Double radius) {
        if (radius != null) {
            playerPossessionController.restoreRadius(radius);
        }
    }

    public void configure(SceneManager sceneManager, String matchId, String matchName, Integer playerId) {
        this.sceneManager = sceneManager;
        HomeController.applyMatchLabel(matchLabel, matchId, matchName);
        sampleButton.setVisible(matchId != null);
        Supplier<AnalyticsApiClient> client = () -> sceneManager.apiClient().forMatch(matchId);
        teamPossessionController.setApiClientSupplier(client);
        playerPossessionController.setSelectedPlayerId(playerId);
        playerPossessionController.setClientSupplier(client);
    }

    private void layoutPanels(boolean sideBySide) {
        Node focus = header.getScene() == null ? null : header.getScene().getFocusOwner();
        boolean restoreFocus = focus != null && headerActions.getChildren().contains(focus);
        header.setRight(null);
        header.setBottom(null);
        if (sideBySide) {
            header.setRight(headerActions);
        } else {
            header.setBottom(headerActions);
        }
        teamColumn.setPercentWidth(sideBySide ? 50 : 100);
        if (sideBySide) {
            panels.getColumnConstraints().setAll(teamColumn, playerColumn);
        } else {
            panels.getColumnConstraints().setAll(teamColumn);
        }
        GridPane.setConstraints(playerPossession, sideBySide ? 1 : 0, sideBySide ? 0 : 1);
        GridPane.setVgrow(playerPossession, sideBySide ? Priority.ALWAYS : Priority.NEVER);
        if (restoreFocus) {
            focus.requestFocus();
        }
    }

    @FXML
    private void handleSample() {
        try {
            sceneManager.showDashboard(null);
        } catch (IOException error) {
            LOGGER.log(System.Logger.Level.ERROR, "Failed to open the sample dashboard.", error);
            navigationError.setText(text("navigation.sample.error"));
        }
    }
}
