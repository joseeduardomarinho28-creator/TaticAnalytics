package com.taticanalytics.frontend.component;

import static com.taticanalytics.frontend.text.UiText.text;

import java.io.IOException;

import com.taticanalytics.frontend.app.SceneManager;

import javafx.css.PseudoClass;
import javafx.geometry.Pos;
import javafx.scene.control.Button;
import javafx.scene.control.Label;
import javafx.scene.layout.FlowPane;
import javafx.scene.layout.HBox;
import javafx.scene.layout.Region;
import javafx.scene.layout.VBox;
import javafx.scene.text.TextAlignment;

/**
 * Top navigation shared by every screen. Declare it in FXML with {@code fx:id="navBar"};
 * {@link SceneManager} connects it and marks the current page. Items wrap on narrow windows.
 */
public final class NavBar extends VBox {
    /** The destination a screen belongs to. */
    public enum Page {
        HOME, RANKING, UPLOAD, OTHER
    }

    @FunctionalInterface
    private interface Navigation {
        void open(SceneManager sceneManager) throws IOException;
    }

    private static final System.Logger LOGGER = System.getLogger(NavBar.class.getName());
    private static final PseudoClass CURRENT = PseudoClass.getPseudoClass("current");

    private final Button home = new Button(text("nav.home"));
    private final Button ranking = new Button(text("nav.ranking"));
    private final Button upload = new Button(text("action.upload"));
    private final Label error = new Label();
    private SceneManager sceneManager;
    private Page current = Page.OTHER;

    public NavBar() {
        getStyleClass().add("nav");
        setAlignment(Pos.CENTER);
        setMinHeight(Region.USE_PREF_SIZE);

        Label name = new Label(text("app.title"));
        name.getStyleClass().add("nav-name");
        name.setMinWidth(0);
        HBox brand = new HBox(8, new Logo(), name);
        brand.getStyleClass().add("nav-brand");
        brand.setAlignment(Pos.CENTER);

        item(home, "navHome", Page.HOME, SceneManager::showHome, () -> text("navigation.home.error"));
        item(ranking, "navRanking", Page.RANKING, SceneManager::showDistanceRanking,
                () -> text("navigation.distanceRanking.error"));
        item(upload, "navUpload", Page.UPLOAD, SceneManager::showMatchUpload,
                () -> text("navigation.upload.error"));
        upload.getStyleClass().add("nav-action");
        upload.setGraphic(Icon.UPLOAD_SIMPLE.node(14));

        FlowPane bar = new FlowPane(8, 6, brand, home, ranking, upload);
        bar.getStyleClass().add("nav-bar");
        bar.setAlignment(Pos.CENTER);
        bar.setRowValignment(javafx.geometry.VPos.CENTER);
        bar.setMinHeight(Region.USE_PREF_SIZE);
        bar.setMaxWidth(900);

        error.getStyleClass().add("error-text");
        error.setWrapText(true);
        error.setTextAlignment(TextAlignment.CENTER);
        error.setMinHeight(Region.USE_PREF_SIZE);
        error.visibleProperty().bind(error.textProperty().isNotEmpty());
        error.managedProperty().bind(error.visibleProperty());

        getChildren().addAll(bar, error);
    }

    public void configure(SceneManager sceneManager, Page current) {
        this.sceneManager = sceneManager;
        this.current = current;
        mark(home, Page.HOME);
        mark(ranking, Page.RANKING);
        mark(upload, Page.UPLOAD);
    }

    private void mark(Button button, Page page) {
        boolean selected = page == current;
        button.pseudoClassStateChanged(CURRENT, selected);
        button.setAccessibleHelp(selected ? text("nav.current") : null);
    }

    private void item(Button button, String id, Page page, Navigation navigation,
            java.util.function.Supplier<String> failure) {
        button.setId(id);
        button.getStyleClass().add("nav-item");
        button.setMinSize(Region.USE_PREF_SIZE, Region.USE_PREF_SIZE);
        button.setOnAction(event -> {
            // Reopening the current page would discard its state.
            if (sceneManager == null || page == current) {
                return;
            }
            try {
                navigation.open(sceneManager);
            } catch (IOException exception) {
                LOGGER.log(System.Logger.Level.ERROR, "Failed to navigate to " + page + ".", exception);
                error.setText(failure.get());
            }
        });
    }
}
