package com.taticanalytics.frontend.controller;

import static com.taticanalytics.frontend.text.UiText.text;

import java.io.IOException;
import java.util.Arrays;
import java.util.List;
import java.util.function.Supplier;

import com.taticanalytics.frontend.app.SceneManager;
import com.taticanalytics.frontend.client.AnalyticsApiClient;
import com.taticanalytics.frontend.component.Icon;
import com.taticanalytics.frontend.component.PlayerHeatmapView;
import com.taticanalytics.frontend.model.TrackedEntitySummary;

import javafx.beans.binding.Bindings;
import javafx.fxml.FXML;
import javafx.scene.Node;
import javafx.scene.control.Button;
import javafx.scene.control.Label;
import javafx.scene.control.ScrollPane;
import javafx.scene.layout.ColumnConstraints;
import javafx.scene.layout.GridPane;
import javafx.scene.layout.Priority;
import javafx.scene.layout.Region;
import javafx.scene.layout.RowConstraints;
import javafx.scene.layout.StackPane;
import javafx.scene.layout.VBox;
import javafx.scene.text.Text;

/**
 * The player screen: the match's players beside the chosen player's header, cards, heatmap and the
 * possession summary. It also opens without a player, showing the list and asking for one.
 */
public class PlayerAnalysisController {
    private static final System.Logger LOGGER = System.getLogger(PlayerAnalysisController.class.getName());
    /** From this width the possession panel sits beside the heatmap and the four cards share a row. */
    private static final double WIDE = 960;
    /** Below this width the player list goes above the analysis. */
    private static final double MEDIUM = 720;
    /** Below this width the cards take one column. */
    private static final double SMALL = 420;

    private enum Mode { WIDE, MEDIUM, NARROW, SMALL }

    @FXML
    private ScrollPane root;
    @FXML
    private GridPane body;
    @FXML
    private VBox sidebarBox;
    @FXML
    private VBox main;
    @FXML
    private Label playerLabel;
    @FXML
    private Region teamSwatch;
    @FXML
    private Label teamLabel;
    @FXML
    private Label matchLabel;
    @FXML
    private Text playerNumber;
    @FXML
    private StackPane header;
    @FXML
    private Label statusLabel;
    @FXML
    private Button sampleButton;
    @FXML
    private PlayerSidebar sidebar;
    @FXML
    private GridPane cards;
    @FXML
    private Node playerStats;
    @FXML
    private PlayerStatsController playerStatsController;
    @FXML
    private VBox ballCard;
    @FXML
    private Label ballValue;
    @FXML
    private Label ballNote;
    @FXML
    private VBox rankCard;
    @FXML
    private Label rankValue;
    @FXML
    private Label rankNote;
    @FXML
    private GridPane lower;
    @FXML
    private VBox heatmapPanel;
    @FXML
    private PlayerHeatmapView playerHeatmap;
    @FXML
    private PossessionOverview possession;

    private SceneManager sceneManager;
    private Mode mode;
    private Integer playerId;
    private Integer frameCount;

    @FXML
    private void initialize() {
        statusLabel.visibleProperty().bind(statusLabel.textProperty().isNotEmpty());
        statusLabel.managedProperty().bind(statusLabel.visibleProperty());
        sampleButton.managedProperty().bind(sampleButton.visibleProperty());
        teamSwatch.managedProperty().bind(teamSwatch.visibleProperty());
        ballCard.getChildren().add(0, StatCard.heading(Icon.SOCCER_BALL, text("card.possession")));
        rankCard.getChildren().add(0, StatCard.heading(Icon.MAP_TRIFOLD, text("card.rank")));
        for (Node node : List.of(cards, lower)) {
            node.managedProperty().bind(node.visibleProperty());
        }
        playerNumber.layoutXProperty().bind(Bindings.createDoubleBinding(
                () -> header.getWidth() - playerNumber.getLayoutBounds().getWidth() - 24,
                header.widthProperty(), playerNumber.layoutBoundsProperty()));
        playerNumber.layoutYProperty().bind(header.heightProperty().subtract(10));
        applyMode(Mode.WIDE);
        root.widthProperty().addListener((observable, previous, width) -> applyMode(modeFor(width.doubleValue())));
    }

    public void configure(SceneManager sceneManager, int playerId, List<TrackedEntitySummary> players) {
        configure(sceneManager, Integer.valueOf(playerId), players, null, null);
    }

    public void configure(SceneManager sceneManager, int playerId, List<TrackedEntitySummary> players, String matchId) {
        configure(sceneManager, Integer.valueOf(playerId), players, matchId, null);
    }

    /** Configures the screen; a {@code null} player asks the user to choose one. */
    public Integer selectedPlayerId() {
        return playerId;
    }

    public PlayerHeatmapView.DetailLevel heatmapDetailLevel() {
        return playerHeatmap.detailLevel();
    }

    public void setHeatmapDetailLevel(PlayerHeatmapView.DetailLevel level) {
        if (level != null) {
            playerHeatmap.setDetailLevel(level);
        }
    }

    public void configure(SceneManager sceneManager, Integer playerId, List<TrackedEntitySummary> players,
            String matchId, String matchName) {
        this.sceneManager = sceneManager;
        HomeController.applyMatchLabel(matchLabel, matchId, matchName);
        sampleButton.setVisible(matchId != null);
        Supplier<AnalyticsApiClient> matchClient = () -> sceneManager.apiClient().forMatch(matchId);
        Supplier<AnalyticsApiClient> overviewClient = () -> sceneManager.overviewClient(matchId);
        playerStatsController.setApiClient(matchClient);
        playerHeatmap.setApiClient(matchClient);
        sidebar.setOnSelect(this::showPlayer);
        sidebar.setOnChange(this::refresh);
        possession.setOnChange(this::refresh);
        sidebar.configure(overviewClient, sceneManager.playerStatsCache(), matchId,
                players == null ? List.of() : List.copyOf(players));
        possession.setApiClient(overviewClient);
        if (playerId == null) {
            showNoPlayer();
        } else {
            showPlayer(playerId);
        }
    }

    private void showNoPlayer() {
        playerLabel.setText(text("players.choose"));
        playerNumber.setText("");
        teamLabel.setText(text("players.choose.help"));
        teamSwatch.setVisible(false);
        cards.setVisible(false);
        lower.setVisible(false);
    }

    private void showPlayer(int id) {
        playerId = id;
        TrackedEntitySummary summary = sidebar.player(id);
        frameCount = summary == null ? null : summary.frameCount();
        playerLabel.setText(text("player.id", id));
        playerNumber.setText(Integer.toString(id));
        cards.setVisible(true);
        lower.setVisible(true);
        sidebar.select(id);
        possession.setSelectedPlayerId(id);
        playerStatsController.setPlayer(id, frameCount);
        playerHeatmap.setPlayerId(id);
        refresh();
    }

    /** Applies what the list and the possession panel know about the chosen player. */
    private void refresh() {
        if (playerId == null) {
            return;
        }
        TrackedEntitySummary summary = sidebar.player(playerId);
        Integer teamId = summary == null ? null : summary.teamId();
        teamSwatch.setVisible(summary != null);
        if (summary != null) {
            TeamSwatch.apply(teamSwatch, teamId);
        }
        teamLabel.setText(summary == null ? "" : teamId == null ? text("team.unknown") : text("team.id", teamId));
        sidebar.select(playerId);
        // A list that arrives after the player was opened may show there is too little data to measure.
        if (frameCount == null && summary != null) {
            frameCount = summary.frameCount();
            if (frameCount < 2) {
                playerStatsController.setPlayer(playerId, frameCount);
            }
        }
        show(possession.ballTime(playerId), ballValue, ballNote);
        show(sidebar.position(playerId), rankValue, rankNote);
    }

    private static void show(CardValue card, Label value, Label note) {
        value.setText(card.value());
        note.setText(card.note());
        value.setAccessibleText(text("card.accessible", card.value(), card.note()));
    }

    private static Mode modeFor(double width) {
        if (width >= WIDE || width <= 0) {
            return Mode.WIDE;
        }
        if (width >= MEDIUM) {
            return Mode.MEDIUM;
        }
        return width >= SMALL ? Mode.NARROW : Mode.SMALL;
    }

    /** Moves the panels between grid cells; reparenting them would cancel their requests. */
    private void applyMode(Mode next) {
        if (next == mode) {
            return;
        }
        mode = next;
        boolean wide = next == Mode.WIDE;
        boolean side = wide || next == Mode.MEDIUM;
        playerNumber.setVisible(side);

        if (side) {
            columns(body, fixed(230), growing());
            rows(body, Priority.ALWAYS);
            place(sidebarBox, 0, 0, 1);
            place(main, 1, 0, 1);
        } else {
            columns(body, growing());
            rows(body, Priority.NEVER, Priority.ALWAYS);
            place(sidebarBox, 0, 0, 1);
            place(main, 0, 1, 1);
        }
        // Beside the analysis the list takes the screen height; above it, a fixed one.
        sidebarBox.setPrefHeight(side ? 0 : 280);
        sidebarBox.setMinHeight(side ? 0 : 280);

        if (wide) {
            columns(cards, percent(25), percent(25), percent(25), percent(25));
            place(playerStats, 0, 0, 2);
            place(ballCard, 2, 0, 1);
            place(rankCard, 3, 0, 1);
        } else if (next != Mode.SMALL) {
            columns(cards, percent(50), percent(50));
            place(playerStats, 0, 0, 2);
            place(ballCard, 0, 1, 1);
            place(rankCard, 1, 1, 1);
        } else {
            columns(cards, growing());
            place(playerStats, 0, 0, 1);
            place(ballCard, 0, 1, 1);
            place(rankCard, 0, 2, 1);
        }

        if (wide) {
            columns(lower, growing(), fixed(260));
            rows(lower, Priority.ALWAYS);
            place(heatmapPanel, 0, 0, 1);
            place(possession, 1, 0, 1);
        } else {
            columns(lower, growing());
            rows(lower, Priority.ALWAYS, Priority.NEVER);
            place(heatmapPanel, 0, 0, 1);
            place(possession, 0, 1, 1);
        }
        possession.setPrefHeight(wide ? 0 : 420);
        possession.setMinHeight(wide ? 0 : 420);
        heatmapPanel.setPrefHeight(wide ? Region.USE_COMPUTED_SIZE : next == Mode.SMALL ? 380 : 460);
        heatmapPanel.setMinHeight(wide ? Region.USE_COMPUTED_SIZE : Region.USE_PREF_SIZE);
    }

    private static void place(Node node, int column, int row, int span) {
        GridPane.setConstraints(node, column, row, span, 1);
    }

    private static void columns(GridPane grid, ColumnConstraints... columns) {
        grid.getColumnConstraints().setAll(columns);
    }

    private static void rows(GridPane grid, Priority... priorities) {
        grid.getRowConstraints().setAll(Arrays.stream(priorities).map(priority -> {
            RowConstraints row = new RowConstraints();
            row.setVgrow(priority);
            return row;
        }).toList());
    }

    private static ColumnConstraints growing() {
        ColumnConstraints column = new ColumnConstraints();
        column.setHgrow(Priority.ALWAYS);
        column.setMinWidth(0);
        return column;
    }

    private static ColumnConstraints fixed(double width) {
        return new ColumnConstraints(width, width, width);
    }

    private static ColumnConstraints percent(double percent) {
        ColumnConstraints column = new ColumnConstraints();
        column.setPercentWidth(percent);
        return column;
    }

    @FXML
    private void handleSample() {
        try {
            sceneManager.showDashboard(null);
        } catch (IOException error) {
            LOGGER.log(System.Logger.Level.ERROR, "Failed to open the sample dashboard.", error);
            statusLabel.setText(text("navigation.sample.error"));
        }
    }
}
