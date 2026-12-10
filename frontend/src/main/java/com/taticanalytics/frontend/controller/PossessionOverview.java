package com.taticanalytics.frontend.controller;

import static com.taticanalytics.frontend.text.UiText.text;

import java.util.List;
import java.util.Objects;
import java.util.function.Supplier;

import com.taticanalytics.frontend.client.AnalyticsApiClient;
import com.taticanalytics.frontend.client.ApiErrorTranslator;
import com.taticanalytics.frontend.component.DataStateView;
import com.taticanalytics.frontend.concurrent.ApiTasks;
import com.taticanalytics.frontend.model.PlayerPossessionRow;
import com.taticanalytics.frontend.model.TeamPossessionSummary;

import javafx.application.Platform;
import javafx.beans.value.ObservableValue;
import javafx.concurrent.Task;
import javafx.css.PseudoClass;
import javafx.geometry.Pos;
import javafx.scene.Node;
import javafx.scene.Scene;
import javafx.scene.control.Label;
import javafx.scene.control.ListCell;
import javafx.scene.control.ListView;
import javafx.scene.layout.HBox;
import javafx.scene.layout.Priority;
import javafx.scene.layout.Region;
import javafx.scene.layout.VBox;
import javafx.stage.Window;

/**
 * Compact possession by team and by player, with the API's default radius. The radius and the full
 * tables stay on the possession screens. Both requests run only while the panel is in a showing
 * window, fail and retry on their own, and are cancelled when it leaves.
 */
public final class PossessionOverview extends VBox {
    private static final PseudoClass CHOSEN = PseudoClass.getPseudoClass("dashboard-selected");

    private final Label team1Percentage = new Label();
    private final Label team2Percentage = new Label();
    private final SplitBar teamBar = new SplitBar();
    private final Label teamNote = new Label();
    private final DataStateView teamState;
    private final ListView<PlayerPossessionRow> players = new ListView<>();
    private final DataStateView playerState = new DataStateView(players, this::loadPlayers);
    private final ObservableValue<Boolean> showing = sceneProperty()
            .flatMap(Scene::windowProperty)
            .flatMap(Window::showingProperty)
            .orElse(false);

    private Supplier<AnalyticsApiClient> client;
    private Task<?> pendingTeams;
    private Task<?> pendingPlayers;
    private boolean teamsSettled;
    private List<PlayerPossessionRow> rows;
    private boolean playersFailed;
    private long teamVersion;
    private long playerVersion;
    private Integer selectedPlayerId;
    private Runnable onChange = () -> { };

    public PossessionOverview() {
        super(6);
        getStyleClass().add("glass-panel");

        Label title = new Label(text("possession.title"));
        title.getStyleClass().add("section-title");
        Label subtitle = new Label(text("teamPossession.subtitle", text("teamPossession.radius.default")));
        subtitle.getStyleClass().add("panel-subtitle");
        Label playersTitle = new Label(text("playerPossession.title"));
        playersTitle.getStyleClass().add("section-title");
        for (Label label : List.of(title, subtitle, playersTitle, teamNote)) {
            label.setWrapText(true);
            label.setMinHeight(Region.USE_PREF_SIZE);
        }

        team1Percentage.getStyleClass().addAll("team-percentage", "team1-percentage");
        team2Percentage.getStyleClass().addAll("team-percentage", "team2-percentage");
        team1Percentage.setId("overviewTeam1Percentage");
        team2Percentage.setId("overviewTeam2Percentage");
        teamBar.setId("overviewTeamBar");
        teamBar.setFocusTraversable(true);
        teamNote.getStyleClass().add("detail-note");
        teamNote.managedProperty().bind(teamNote.textProperty().isNotEmpty());
        VBox teams = new VBox(4,
                spread(team1Percentage, team2Percentage),
                teamBar,
                spread(legend(1, text("teamPossession.team1")), legend(2, text("teamPossession.team2"))),
                teamNote);
        teams.setMinHeight(Region.USE_PREF_SIZE);
        teamState = new DataStateView(teams, this::loadTeams);
        teamState.setId("overviewTeamState");
        teamState.setMinHeight(Region.USE_PREF_SIZE);

        players.setId("overviewPlayerList");
        players.getStyleClass().add("possession-list");
        players.setAccessibleText(text("playerPossession.title"));
        players.setPrefSize(220, 100);
        players.setMinHeight(0);
        players.setCellFactory(view -> new PossessionCell());
        playerState.setId("overviewPlayerState");
        playerState.setMinSize(0, 90);
        VBox.setVgrow(playerState, Priority.ALWAYS);

        getChildren().addAll(title, subtitle, teamState, playersTitle, playerState);
        teamState.showLoading(text("teamPossession.loading"), true);
        playerState.showLoading(text("playerPossession.loading"), true);

        showing.addListener((observable, wasShowing, isShowing) -> {
            if (isShowing) {
                loadLater();
            } else {
                cancel();
            }
        });
    }

    void setApiClient(Supplier<AnalyticsApiClient> client) {
        this.client = Objects.requireNonNull(client, "client");
        if (showing.getValue()) {
            loadLater();
        }
    }

    /** Runs whenever the possession by player changes. */
    void setOnChange(Runnable action) {
        onChange = action;
    }

    void setSelectedPlayerId(int playerId) {
        selectedPlayerId = playerId;
        players.refresh();
        revealSelected();
    }

    /** Time with the ball of a player. A player the API does not list gets a dash, not zero. */
    CardValue ballTime(int playerId) {
        String none = text("value.unavailable");
        if (playersFailed) {
            return new CardValue(none, text("card.failed"));
        }
        if (rows == null) {
            return new CardValue(none, text("card.loading"));
        }
        return rows.stream()
                .filter(row -> row.playerId() == playerId)
                .findFirst()
                .map(row -> new CardValue(PlayerPossessionController.formatTime(row.seconds()),
                        text("card.defaultRadius")))
                .orElseGet(() -> new CardValue(none, text("card.noPossession")));
    }

    private void loadLater() {
        Platform.runLater(() -> {
            if (!showing.getValue()) {
                return;
            }
            if (!teamsSettled && pendingTeams == null) {
                loadTeams();
            }
            if (rows == null && !playersFailed && pendingPlayers == null) {
                loadPlayers();
            }
        });
    }

    private void loadTeams() {
        long version = ++teamVersion;
        teamsSettled = false;
        teamState.setOnRetry(this::loadTeams);
        teamState.showLoading(text("teamPossession.loading"), true);
        Supplier<AnalyticsApiClient> requested = client;
        pendingTeams = ApiTasks.submit(
                () -> requested.get().getPossessionPerTeam((Double) null),
                response -> {
                    if (version != teamVersion) {
                        return;
                    }
                    pendingTeams = null;
                    teamsSettled = true;
                    try {
                        showTeams(TeamPossessionSummary.fromApiResponse(response));
                    } catch (IllegalArgumentException invalid) {
                        teamState.showError(text("teamPossession.invalid"));
                    }
                }, error -> {
                    if (version != teamVersion) {
                        return;
                    }
                    pendingTeams = null;
                    teamsSettled = true;
                    teamState.setOnRetry(ApiErrorTranslator.isUnavailableMatch(error) ? null : this::loadTeams);
                    teamState.showFailure(error);
                });
    }

    private void showTeams(TeamPossessionSummary summary) {
        switch (summary.state()) {
            case EMPTY -> teamState.showEmpty(text("teamPossession.empty"));
            case ZERO_TOTAL -> teamState.showEmpty(text("teamPossession.zero", text("value.zeroDuration")));
            case NO_COMPARABLE_TEAMS -> teamState.showEmpty(text("teamPossession.noComparableTeams",
                    text("teamPossession.team1"), text("teamPossession.team2")));
            case AVAILABLE -> {
                team1Percentage.setText(summary.team1PercentageText());
                team2Percentage.setText(summary.team2PercentageText());
                teamBar.setShares(summary.team1Ratio(), summary.team2Ratio());
                teamBar.setAccessibleText(text("teamPossession.bar.accessible",
                        text("teamPossession.team1"), summary.team1PercentageText(), summary.team1DurationText(),
                        text("teamPossession.team2"), summary.team2PercentageText(), summary.team2DurationText(),
                        summary.totalAttributedDurationText()));
                teamNote.setText(summary.unexpectedTeamIds().isEmpty() ? "" : text("teamPossession.ignoredTeams"));
                teamState.showContent();
            }
        }
    }

    private void loadPlayers() {
        long version = ++playerVersion;
        rows = null;
        playersFailed = false;
        playerState.setOnRetry(this::loadPlayers);
        playerState.showLoading(text("playerPossession.loading"), true);
        onChange.run();
        Supplier<AnalyticsApiClient> requested = client;
        pendingPlayers = ApiTasks.submit(
                () -> {
                    AnalyticsApiClient resolved = requested.get();
                    return PlayerPossessionController.buildRows(
                            resolved.getPossessionPerPlayer((Double) null), resolved.listEntities());
                }, result -> {
                    if (version != playerVersion) {
                        return;
                    }
                    pendingPlayers = null;
                    rows = result;
                    players.getItems().setAll(result);
                    if (result.isEmpty()) {
                        playerState.showEmpty(text("playerPossession.empty", text("playerPossession.radius.default")));
                    } else {
                        playerState.showContent();
                        revealSelected();
                    }
                    onChange.run();
                }, error -> {
                    if (version != playerVersion) {
                        return;
                    }
                    pendingPlayers = null;
                    playersFailed = true;
                    playerState.setOnRetry(ApiErrorTranslator.isUnavailableMatch(error) ? null : this::loadPlayers);
                    playerState.showFailure(error);
                    onChange.run();
                });
    }

    private void cancel() {
        if (pendingTeams != null) {
            teamVersion++;
            Task<?> task = pendingTeams;
            pendingTeams = null;
            task.cancel();
        }
        if (pendingPlayers != null) {
            playerVersion++;
            Task<?> task = pendingPlayers;
            pendingPlayers = null;
            task.cancel();
        }
    }

    private void revealSelected() {
        for (int index = 0; index < players.getItems().size(); index++) {
            if (Objects.equals(players.getItems().get(index).playerId(), selectedPlayerId)) {
                players.scrollTo(index);
                return;
            }
        }
    }

    private static HBox spread(Node left, Node right) {
        Region gap = new Region();
        HBox.setHgrow(gap, Priority.ALWAYS);
        return new HBox(8, left, gap, right);
    }

    private static HBox legend(int teamId, String name) {
        Region swatch = new Region();
        TeamSwatch.apply(swatch, teamId);
        Label label = new Label(name);
        label.getStyleClass().add("team-name");
        HBox legend = new HBox(6, swatch, label);
        legend.setAlignment(Pos.CENTER_LEFT);
        return legend;
    }

    /** A horizontal bar split between the two teams' shares. */
    private static final class SplitBar extends Region {
        private final Region first = new Region();
        private final Region second = new Region();
        private double firstShare;
        private double secondShare;

        SplitBar() {
            getStyleClass().add("possession-bar");
            first.getStyleClass().addAll("team1-segment", "bar-segment-full");
            second.getStyleClass().addAll("team2-segment", "bar-segment-full");
            getChildren().addAll(first, second);
            setMinHeight(10);
            setPrefHeight(10);
            setMaxHeight(10);
        }

        void setShares(double firstShare, double secondShare) {
            this.firstShare = firstShare;
            this.secondShare = secondShare;
            first.setVisible(firstShare > 0);
            second.setVisible(secondShare > 0);
            requestLayout();
        }

        @Override
        protected void layoutChildren() {
            double gap = firstShare > 0 && secondShare > 0 ? 3 : 0;
            double width = Math.max(0, getWidth() - gap);
            first.resizeRelocate(0, 0, width * firstShare, getHeight());
            second.resizeRelocate(width * firstShare + gap, 0, width * secondShare, getHeight());
        }
    }

    /** A bar proportional to the longest possession. */
    private static final class ShareBar extends Region {
        private final Region fill = new Region();
        private double share;

        ShareBar() {
            getChildren().add(fill);
            setMinSize(0, 10);
            setPrefHeight(10);
            setMaxHeight(10);
        }

        void set(double share, Integer teamId) {
            this.share = share;
            fill.getStyleClass().setAll("share-fill", TeamSwatch.colorClass(teamId) + "-swatch");
            requestLayout();
        }

        @Override
        protected void layoutChildren() {
            fill.resizeRelocate(0, 0, getWidth() * share, getHeight());
        }
    }

    private final class PossessionCell extends ListCell<PlayerPossessionRow> {
        private final Label name = new Label();
        private final ShareBar bar = new ShareBar();
        private final Label time = new Label();
        private final HBox row;

        PossessionCell() {
            name.getStyleClass().add("player-detail");
            name.setMinWidth(Region.USE_PREF_SIZE);
            name.setPrefWidth(70);
            time.getStyleClass().add("player-distance");
            time.setMinWidth(Region.USE_PREF_SIZE);
            HBox.setHgrow(bar, Priority.ALWAYS);
            row = new HBox(8, name, bar, time);
            row.setAlignment(Pos.CENTER_LEFT);
            setPrefWidth(0);
        }

        @Override
        protected void updateItem(PlayerPossessionRow item, boolean empty) {
            super.updateItem(item, empty);
            boolean chosen = !empty && item != null && Objects.equals(item.playerId(), selectedPlayerId);
            pseudoClassStateChanged(CHOSEN, chosen);
            if (empty || item == null) {
                setGraphic(null);
                setAccessibleText(null);
                return;
            }
            double longest = getListView().getItems().stream()
                    .mapToDouble(PlayerPossessionRow::seconds).max().orElse(0);
            String team = item.teamId() == null ? text("team.unknown") : text("team.id", item.teamId());
            name.setText(item.teamId() == null
                    ? text("possession.row.noTeam", item.playerId())
                    : text("possession.row", item.playerId(), item.teamId()));
            bar.set(longest > 0 ? item.seconds() / longest : 0, item.teamId());
            time.setText(PlayerPossessionController.formatTime(item.seconds()));
            setGraphic(row);
            setAccessibleText(text("players.row.accessible", text("player.id", item.playerId()), team,
                    time.getText()));
        }
    }
}
