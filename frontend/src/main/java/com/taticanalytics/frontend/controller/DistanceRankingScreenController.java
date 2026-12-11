package com.taticanalytics.frontend.controller;

import static com.taticanalytics.frontend.text.UiText.text;

import java.io.IOException;

import com.taticanalytics.frontend.app.SceneManager;
import com.taticanalytics.frontend.ranking.DistanceRankingController;

import javafx.beans.value.ObservableValue;
import javafx.css.PseudoClass;
import javafx.fxml.FXML;
import javafx.scene.Node;
import javafx.scene.Scene;
import javafx.scene.control.Button;
import javafx.scene.control.Label;
import javafx.scene.control.ScrollPane;
import javafx.scene.control.Tooltip;
import javafx.scene.layout.BorderPane;
import javafx.scene.layout.FlowPane;
import javafx.scene.layout.VBox;
import javafx.stage.Window;

public class DistanceRankingScreenController {
    private static final System.Logger LOGGER = System.getLogger(DistanceRankingScreenController.class.getName());
    private static final PseudoClass COMPACT = PseudoClass.getPseudoClass("compact");
    private static final PseudoClass WIDE = PseudoClass.getPseudoClass("wide");

    @FXML
    private ScrollPane screenScroll;
    @FXML
    private VBox screenRoot;
    @FXML
    private BorderPane header;
    @FXML
    private VBox heading;
    @FXML
    private FlowPane headerActions;
    @FXML
    private Label matchLabel;
    @FXML
    private Button sampleButton;
    @FXML
    private Label navigationError;
    @FXML
    private ScrollPane distanceRanking;
    @FXML
    private DistanceRankingController distanceRankingController;

    private SceneManager sceneManager;
    private ObservableValue<Boolean> showing;
    private boolean configured;
    private boolean initialLoadStarted;

    @FXML
    private void initialize() {
        matchLabel.accessibleTextProperty().bind(matchLabel.textProperty());
        navigationError.visibleProperty().bind(navigationError.textProperty().isNotEmpty());
        navigationError.managedProperty().bind(navigationError.visibleProperty());
        sampleButton.managedProperty().bind(sampleButton.visibleProperty());
        distanceRankingController.placeHeader(heading, headerActions);
        placeHeaderActions(false);
        header.widthProperty().addListener((observable, previous, width) ->
                header.pseudoClassStateChanged(COMPACT, width.doubleValue() < 500));
        screenScroll.widthProperty().addListener((observable, previous, width) ->
                screenScroll.pseudoClassStateChanged(WIDE, width.doubleValue() >= 1000));
        screenRoot.widthProperty().addListener((observable, before, width) -> {
            if ((before.doubleValue() >= 780) != (width.doubleValue() >= 780)) {
                placeHeaderActions(width.doubleValue() >= 780);
            }
        });
        distanceRanking.setMinHeight(180);

        showing = screenScroll.sceneProperty()
                .flatMap(Scene::windowProperty)
                .flatMap(Window::showingProperty)
                .orElse(false);
        showing.addListener((observable, wasShowing, isShowing) -> {
            if (isShowing && configured && !initialLoadStarted) {
                initialLoadStarted = true;
                distanceRankingController.load();
            }
        });
    }

    private void placeHeaderActions(boolean wide) {
        Node focus = header.getScene() == null ? null : header.getScene().getFocusOwner();
        boolean restoreFocus = focus != null && headerActions.getChildren().contains(focus);
        header.setRight(null);
        header.setBottom(null);
        if (wide) {
            header.setRight(headerActions);
        } else {
            header.setBottom(headerActions);
        }
        if (restoreFocus) {
            focus.requestFocus();
        }
    }

    public void configure(SceneManager sceneManager, String matchId) {
        configure(sceneManager, matchId, null);
    }

    public void configure(SceneManager sceneManager, String matchId, String matchName) {
        this.sceneManager = sceneManager;
        this.configured = true;
        this.initialLoadStarted = false;
        HomeController.applyMatchLabel(matchLabel, matchId, matchName);
        if (matchId != null) {
            Tooltip tooltip = matchLabel.getTooltip();
            if (tooltip == null) {
                tooltip = new Tooltip(matchLabel.getText());
                matchLabel.setTooltip(tooltip);
            } else {
                tooltip.setText(matchLabel.getText() + "\n" + tooltip.getText());
            }
            tooltip.setWrapText(true);
            tooltip.setMaxWidth(360);
        }
        sampleButton.setVisible(matchId != null);
        distanceRankingController.setApiClientSupplier(() -> sceneManager.apiClient().forMatch(matchId));
        if (showing.getValue()) {
            initialLoadStarted = true;
            distanceRankingController.load();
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
