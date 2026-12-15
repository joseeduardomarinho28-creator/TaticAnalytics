package com.taticanalytics.frontend.component;

import static com.taticanalytics.frontend.text.UiText.text;

import java.io.IOException;

import com.taticanalytics.frontend.app.SceneManager;
import com.taticanalytics.frontend.text.UiText;

import javafx.css.PseudoClass;
import javafx.geometry.Pos;
import javafx.scene.control.Button;
import javafx.scene.control.Label;
import javafx.scene.control.Tooltip;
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
        HOME, PLAYERS, RANKING, POSSESSION, UPLOAD, OTHER
    }

    @FunctionalInterface
    private interface Navigation {
        void open(SceneManager sceneManager) throws IOException;
    }

    private static final System.Logger LOGGER = System.getLogger(NavBar.class.getName());
    private static final PseudoClass CURRENT = PseudoClass.getPseudoClass("current");
    private static final PseudoClass COMPACT = PseudoClass.getPseudoClass("compact");
    /** Below this width the bar drops the name and tightens up, to leave room for the screen. */
    private static final double COMPACT_WIDTH = 520;

    private final Button home = new Button(text("nav.home"));
    private final Button players = new Button(text("nav.players"));
    private final Button ranking = new Button(text("nav.ranking"));
    private final Button possession = new Button(text("nav.possession"));
    private final Button upload = new Button(text("action.upload"));
    private final Button language = new Button(text("nav.language.switch"));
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
        HBox brand = new HBox(8, new Logo(28), name);
        brand.getStyleClass().add("nav-brand");
        brand.setAlignment(Pos.CENTER);

        item(home, "navHome", Page.HOME, SceneManager::showHome, () -> text("navigation.home.error"));
        item(players, "navPlayers", Page.PLAYERS, SceneManager::showPlayers,
                () -> text("navigation.players.error"));
        item(ranking, "navRanking", Page.RANKING, SceneManager::showDistanceRanking,
                () -> text("navigation.distanceRanking.error"));
        item(possession, "navPossession", Page.POSSESSION, SceneManager::showTeamPossession,
                () -> text("navigation.possession.error"));
        item(upload, "navUpload", Page.UPLOAD, SceneManager::showMatchUpload,
                () -> text("navigation.upload.error"));
        upload.getStyleClass().add("nav-action");
        upload.setGraphic(Icon.UPLOAD_SIMPLE.node(14));

        language.setId("navLanguage");
        language.getStyleClass().addAll("nav-item", "nav-language");
        language.setMinSize(Region.USE_PREF_SIZE, Region.USE_PREF_SIZE);
        language.setAccessibleText(text("nav.language.accessible"));
        language.setTooltip(new Tooltip(text("nav.language.tooltip")));
        language.setOnAction(event -> {
            if (sceneManager == null) {
                return;
            }
            try {
                sceneManager.switchLanguage(UiText.language().next());
            } catch (IOException exception) {
                LOGGER.log(System.Logger.Level.ERROR, "Failed to switch UI language.", exception);
                error.setText(text("nav.language.error"));
            }
        });

        FlowPane bar = new FlowPane(8, 6, brand, home, players, ranking, possession, upload, language);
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

        name.managedProperty().bind(name.visibleProperty());
        widthProperty().addListener((observable, previous, width) -> {
            boolean compact = width.doubleValue() < COMPACT_WIDTH;
            pseudoClassStateChanged(COMPACT, compact);
            name.setVisible(!compact);
        });
    }

    public void configure(SceneManager sceneManager, Page current) {
        this.sceneManager = sceneManager;
        this.current = current;
        mark(home, current == Page.HOME);
        mark(players, current == Page.PLAYERS);
        mark(ranking, current == Page.RANKING);
        mark(possession, current == Page.POSSESSION);
        mark(upload, current == Page.UPLOAD);
    }

    /** Disables or re-enables the language switcher (for example, while an upload is in progress). */
    public void setLanguageBlocked(boolean blocked) {
        language.setDisable(blocked);
        String hint = blocked ? text("nav.language.uploadBlocked") : text("nav.language.tooltip");
        language.setTooltip(new Tooltip(hint));
        language.setAccessibleHelp(blocked ? hint : null);
    }

    /** Focuses the item of the current page, or the first one when the page has no item. */
    public void focusCurrent() {
        Button target = switch (current) {
            case PLAYERS -> players;
            case RANKING -> ranking;
            case POSSESSION -> possession;
            case UPLOAD -> upload;
            case HOME, OTHER -> home;
        };
        target.requestFocus();
    }

    private void mark(Button button, boolean selected) {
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
