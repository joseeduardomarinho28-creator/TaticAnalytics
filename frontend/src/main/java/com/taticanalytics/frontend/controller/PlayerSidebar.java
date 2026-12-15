package com.taticanalytics.frontend.controller;

import static com.taticanalytics.frontend.text.UiText.text;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.function.IntConsumer;
import java.util.function.Supplier;

import com.taticanalytics.frontend.client.AnalyticsApiClient;
import com.taticanalytics.frontend.client.ApiErrorTranslator;
import com.taticanalytics.frontend.component.DataStateView;
import com.taticanalytics.frontend.model.TrackedEntitySummary;
import com.taticanalytics.frontend.ranking.PlayerStatsCache;
import com.taticanalytics.frontend.ranking.RankingEntry;
import com.taticanalytics.frontend.ranking.RankingLoader;
import com.taticanalytics.frontend.ranking.RankingText;
import com.taticanalytics.frontend.text.UiText;

import javafx.application.Platform;
import javafx.beans.value.ObservableValue;
import javafx.geometry.Pos;
import javafx.scene.Scene;
import javafx.scene.control.Button;
import javafx.scene.control.Label;
import javafx.scene.control.ListCell;
import javafx.scene.control.ListView;
import javafx.scene.control.ProgressBar;
import javafx.scene.control.Tooltip;
import javafx.scene.layout.HBox;
import javafx.scene.layout.Priority;
import javafx.scene.layout.Region;
import javafx.scene.layout.VBox;
import javafx.stage.Window;

/**
 * The match's players, ordered by distance once the ranking load finishes. Players already known to
 * the host are listed (and can be chosen) right away. The load runs only while the list is in a
 * showing window and makes one request at a time, leaving the other API thread to the player panels.
 */
public final class PlayerSidebar extends VBox {
    private static final int MAX_IN_FLIGHT = 1;

    private final Map<Integer, TrackedEntitySummary> players = new LinkedHashMap<>();
    private final Map<Integer, RankingEntry> entries = new LinkedHashMap<>();
    private final ListView<Integer> list = new ListView<>();
    private final DataStateView state = new DataStateView(list, this::load);
    private final ProgressBar progress = new ProgressBar();
    private final Label status = new Label();
    private final Button reload = new Button(text("ranking.load"));
    private final ObservableValue<Boolean> showing = sceneProperty()
            .flatMap(Scene::windowProperty)
            .flatMap(Window::showingProperty)
            .orElse(false);

    private RankingLoader loader;
    private RankingLoader.Result result;
    private boolean failed;
    private boolean updating;
    private String progressText = text("card.loading");
    private IntConsumer onSelect = id -> { };
    private Runnable onChange = () -> { };

    public PlayerSidebar() {
        super(8);

        Label title = new Label(text("players.title"));
        title.getStyleClass().add("section-title");
        Label subtitle = new Label(text("players.subtitle"));
        subtitle.getStyleClass().add("panel-subtitle");
        for (Label label : List.of(title, subtitle, status)) {
            label.setWrapText(true);
            label.setMinHeight(Region.USE_PREF_SIZE);
        }

        list.setId("playerList");
        list.getStyleClass().add("player-list");
        list.setAccessibleText(text("players.title"));
        list.setPrefSize(200, 100);
        list.setMinHeight(0);
        list.setCellFactory(view -> new PlayerCell());
        list.getSelectionModel().selectedItemProperty().addListener((observable, previous, id) -> {
            if (!updating && id != null) {
                onSelect.accept(id);
            }
        });

        state.setId("sidebarState");
        state.setEmptyMessage(text("home.players.empty"));
        state.setMinSize(0, 0);
        VBox.setVgrow(state, Priority.ALWAYS);

        progress.setMaxWidth(Double.MAX_VALUE);
        progress.setAccessibleText(text("players.progress.accessible"));
        status.setId("sidebarStatus");
        status.getStyleClass().add("panel-subtitle");
        reload.setId("sidebarReload");
        reload.setOnAction(event -> load());
        progress.managedProperty().bind(progress.visibleProperty());
        status.managedProperty().bind(status.visibleProperty());
        reload.managedProperty().bind(reload.visibleProperty());
        progress.setVisible(false);
        status.setVisible(false);
        reload.setVisible(false);
        // Above the list: the analysis beside it can make the page taller than the window.
        getChildren().addAll(title, subtitle, progress, status, reload, state);

        state.showLoading(text("players.loading"), true);
        showing.addListener((observable, wasShowing, isShowing) -> {
            if (isShowing) {
                loadLater();
            } else if (loader != null && loader.isLoading()) {
                loader.cancel();
            }
        });
    }

    /** Lists the players the host already has and sets the client of the ranking load. */
    void configure(Supplier<AnalyticsApiClient> client, PlayerStatsCache cache, String matchId,
            List<TrackedEntitySummary> knownPlayers) {
        Objects.requireNonNull(client, "client");
        loader = RankingLoader.forClient(client, MAX_IN_FLIGHT, cache, matchId);
        showPlayers(knownPlayers);
        if (showing.getValue()) {
            loadLater();
        }
    }

    void setOnSelect(IntConsumer action) {
        onSelect = action;
    }

    /** Runs whenever the listed players or their ranking change. */
    void setOnChange(Runnable action) {
        onChange = action;
    }

    TrackedEntitySummary player(int id) {
        return players.get(id);
    }

    /** Marks the chosen player without notifying the selection action. */
    void select(int id) {
        if (Objects.equals(list.getSelectionModel().getSelectedItem(), id) || !list.getItems().contains(id)) {
            return;
        }
        updating = true;
        try {
            list.getSelectionModel().select(Integer.valueOf(id));
            list.scrollTo(Integer.valueOf(id));
        } finally {
            updating = false;
        }
    }

    /** The ranking position of a player; the value is a dash whenever there is no position to show. */
    CardValue position(int id) {
        String none = text("value.unavailable");
        if (failed) {
            return new CardValue(none, text("card.failed"));
        }
        if (result == null) {
            return new CardValue(none, progressText);
        }
        RankingEntry entry = entries.get(id);
        if (entry == null) {
            return new CardValue(none, "");
        }
        if (entry.status() != RankingEntry.Status.MEASURED) {
            return new CardValue(none, RankingText.status(entry));
        }
        long ranked = entries.values().stream()
                .filter(other -> other.status() == RankingEntry.Status.MEASURED)
                .count();
        return new CardValue(text("rank.value", UiText.formatOrdinal(entry.position()), ranked),
                result.failed() > 0 ? text("rank.partial") : text("rank.among"));
    }

    /** Starts after the requests the player panels make in the same pulse. */
    private void loadLater() {
        Platform.runLater(() -> {
            if (showing.getValue() && result == null && !failed && !loader.isLoading()) {
                load();
            }
        });
    }

    private void load() {
        result = null;
        failed = false;
        entries.clear();
        list.refresh();
        progressText = text("card.loading");
        reload.setVisible(false);
        state.setOnRetry(this::load);
        if (players.isEmpty()) {
            state.showLoading(text("players.loading"), true);
        }
        progress.setProgress(ProgressBar.INDETERMINATE_PROGRESS);
        progress.setVisible(true);
        status.setVisible(false);
        onChange.run();
        loader.load(new RankingLoader.Listener() {
            @Override
            public void onListed(List<TrackedEntitySummary> listed) {
                showPlayers(listed);
                onChange.run();
            }

            @Override
            public void onProgress(int completed, int total) {
                progressText = RankingText.progress(completed, total);
                progress.setProgress((double) completed / total);
                showStatus(progressText, null);
                onChange.run();
            }

            @Override
            public void onFinished(RankingLoader.Result finished) {
                showResult(finished);
            }

            @Override
            public void onListFailure(Throwable error) {
                showFailure(error, ApiErrorTranslator.isUnavailableMatch(error));
            }

            @Override
            public void onUnavailableMatch(Throwable error) {
                showFailure(error, true);
            }
        });
    }

    private void showPlayers(List<TrackedEntitySummary> listed) {
        if (listed.isEmpty()) {
            return;
        }
        players.clear();
        listed.forEach(player -> players.put(player.id(), player));
        setItems(List.copyOf(players.keySet()));
        state.showContent();
    }

    private void showResult(RankingLoader.Result finished) {
        result = finished;
        progress.setVisible(false);
        finished.entries().forEach(entry -> entries.put(entry.playerId(), entry));
        if (finished.entries().isEmpty()) {
            players.clear();
            setItems(List.of());
            state.showEmpty();
        } else {
            setItems(finished.entries().stream().map(RankingEntry::playerId).toList());
            state.showContent();
        }
        // The rows already describe each player; the summary is only for results that need a retry.
        boolean incomplete = finished.failed() > 0;
        if (incomplete) {
            showStatus(text("players.failures", finished.failed(), finished.requested()),
                    RankingText.summary(finished, ApiErrorTranslator.report(finished.firstFailure())));
        } else {
            status.setVisible(false);
        }
        reload.setVisible(incomplete);
        onChange.run();
    }

    private void showFailure(Throwable error, boolean unavailableMatch) {
        failed = true;
        progress.setVisible(false);
        String message = ApiErrorTranslator.report(error);
        if (players.isEmpty() || unavailableMatch) {
            players.clear();
            setItems(List.of());
            state.setOnRetry(unavailableMatch ? null : this::load);
            state.showError(message);
            status.setVisible(false);
        } else {
            // The known players stay usable; only their distances are missing.
            list.refresh();
            showStatus(text("players.failures.list"), message);
            reload.setVisible(true);
        }
        onChange.run();
    }

    /** Replaces the rows keeping the chosen player marked. */
    private void setItems(List<Integer> ids) {
        Integer selected = list.getSelectionModel().getSelectedItem();
        updating = true;
        try {
            if (!list.getItems().equals(ids)) {
                list.getSelectionModel().clearSelection();
                list.getItems().setAll(ids);
                if (selected != null && ids.contains(selected)) {
                    list.getSelectionModel().select(selected);
                    list.scrollTo(selected);
                }
            }
        } finally {
            updating = false;
        }
        list.refresh();
    }

    /**
     * Shows a short line under the list, which has little height in small windows; the full
     * explanation, when there is one, goes to the tooltip and the accessible text.
     */
    private void showStatus(String line, String details) {
        status.setText(line);
        status.setTooltip(details == null ? null : wrapped(details));
        status.setAccessibleText(details == null ? null : details);
        status.setVisible(true);
    }

    private static Tooltip wrapped(String details) {
        Tooltip tooltip = new Tooltip(details);
        tooltip.setWrapText(true);
        tooltip.setMaxWidth(320);
        return tooltip;
    }

    private String distance(RankingEntry entry) {
        if (entry == null) {
            return failed ? text("value.unavailable") : text("players.distance.pending");
        }
        // A zero that the API cannot confirm is not shown as a distance.
        return entry.status() == RankingEntry.Status.MEASURED
                ? RankingText.meters(entry.distanceMeters())
                : text("value.unavailable");
    }

    private final class PlayerCell extends ListCell<Integer> {
        private final Region swatch = new Region();
        private final Label name = new Label();
        private final Label detail = new Label();
        private final Label distance = new Label();
        private final HBox row;

        PlayerCell() {
            name.getStyleClass().add("player-name");
            detail.getStyleClass().add("player-detail");
            distance.getStyleClass().add("player-distance");
            distance.setMinWidth(Region.USE_PREF_SIZE);
            VBox names = new VBox(name, detail);
            names.setMinWidth(0);
            HBox.setHgrow(names, Priority.ALWAYS);
            row = new HBox(8, swatch, names, distance);
            row.setAlignment(Pos.CENTER_LEFT);
            // The row follows the cell width, so long texts are cut instead of scrolling sideways.
            setPrefWidth(0);
        }

        @Override
        protected void updateItem(Integer id, boolean empty) {
            super.updateItem(id, empty);
            if (empty || id == null) {
                setGraphic(null);
                setAccessibleText(null);
                return;
            }
            TrackedEntitySummary player = players.get(id);
            Integer teamId = player == null ? null : player.teamId();
            RankingEntry entry = entries.get(id);
            String team = teamId == null ? text("team.unknown") : text("team.id", teamId);
            String note = entry == null || entry.status() == RankingEntry.Status.MEASURED
                    ? ""
                    : RankingText.status(entry);
            TeamSwatch.apply(swatch, teamId);
            name.setText(text("player.id", id));
            detail.setText(note.isEmpty() ? team : text("players.row.detail", team, note));
            distance.setText(distance(entry));
            setGraphic(row);
            setAccessibleText(text("players.row.accessible", name.getText(), detail.getText(), distance.getText()));
        }
    }
}
