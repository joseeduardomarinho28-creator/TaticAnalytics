package com.taticanalytics.frontend.controller;

import static com.taticanalytics.frontend.text.UiText.text;

import java.math.BigDecimal;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Objects;
import java.util.function.Consumer;
import java.util.function.Function;
import java.util.function.Supplier;
import java.util.regex.Pattern;

import com.taticanalytics.frontend.client.AnalyticsApiClient;
import com.taticanalytics.frontend.client.ApiClientException;
import com.taticanalytics.frontend.client.ApiErrorTranslator;
import com.taticanalytics.frontend.component.DataStateView;
import com.taticanalytics.frontend.component.MetricBar;
import com.taticanalytics.frontend.concurrent.ApiTasks;
import com.taticanalytics.frontend.model.PlayerPossessionRow;
import com.taticanalytics.frontend.model.TrackedEntitySummary;
import com.taticanalytics.frontend.text.UiText;

import javafx.beans.property.ReadOnlyObjectWrapper;
import javafx.beans.value.ObservableValue;
import javafx.collections.FXCollections;
import javafx.collections.ObservableList;
import javafx.collections.transformation.SortedList;
import javafx.concurrent.Task;
import javafx.css.PseudoClass;
import javafx.fxml.FXML;
import javafx.geometry.Pos;
import javafx.scene.Scene;
import javafx.scene.control.Button;
import javafx.scene.control.Label;
import javafx.scene.control.TableCell;
import javafx.scene.control.TableColumn;
import javafx.scene.control.TableRow;
import javafx.scene.control.TableView;
import javafx.scene.control.TextField;
import javafx.scene.layout.FlowPane;
import javafx.scene.layout.HBox;
import javafx.scene.layout.Priority;
import javafx.scene.layout.Region;
import javafx.scene.layout.VBox;
import javafx.stage.Window;

/**
 * Controller of the reusable per-player possession table in {@code /fxml/player-possession.fxml}.
 *
 * <p>A host screen, such as the future dashboard, loads the component on the JavaFX Application
 * Thread, hands it the analytics client and, optionally, the player selected elsewhere:
 *
 * <pre>{@code
 * FXMLLoader loader = new FXMLLoader(getClass().getResource("/fxml/player-possession.fxml"), UiText.resources());
 * Parent table = loader.load();
 * PlayerPossessionController possession = loader.getController();
 * possession.setClient(client);
 * container.getChildren().add(table);
 * possession.setSelectedPlayerId(7); // null removes the highlight
 * }</pre>
 *
 * <p>With {@code <fx:include fx:id="possession" source="player-possession.fxml"/>} the host receives
 * the same controller in a field named {@code possessionController}. All methods must be called on
 * the JavaFX Application Thread.
 *
 * <p>Requests only run while the component belongs to a scene in a showing window. Detaching it,
 * replacing the scene root or closing the window cancels the pending request and discards its
 * result; an interrupted or deferred load starts over when the component is shown again. A load that
 * had already finished is kept without a new request.
 *
 * <p>The table lists the ids returned by {@code GET /possession/players}. Teams come from the
 * entities of type {@code player} in {@code GET /players}, because balls and referees may use the
 * same ids. Percentages are relative to the total time of the listed players, so time with a free
 * ball is not part of the total.
 *
 * <p>The window tests are opt-in and need a JavaFX-capable desktop. From the repository root:
 * {@code mvn -f frontend/pom.xml "-Dtest=PlayerPossessionViewIT" test}. Add
 * {@code "-Dpossession.test.backend.url=http://127.0.0.1:<port>"} to also run the test against a
 * local Java core serving the sample data.
 */
public final class PlayerPossessionController {
    private static final Pattern DECIMAL = Pattern.compile("\\d+(?:[.,]\\d*)?|[.,]\\d+");
    private static final PseudoClass HIGHLIGHTED = PseudoClass.getPseudoClass("dashboard-selected");

    @FXML private VBox root;
    @FXML private FlowPane controls;
    @FXML private Label radiusLabel;
    @FXML private TextField radiusField;
    @FXML private Button applyButton;
    @FXML private Button refreshButton;
    @FXML private Label radiusHelp;
    @FXML private Label radiusError;
    @FXML private DataStateView possessionState;
    @FXML private Label resultSummary;
    @FXML private TableView<PlayerPossessionRow> table;
    @FXML private TableColumn<PlayerPossessionRow, Integer> playerColumn;
    @FXML private TableColumn<PlayerPossessionRow, Integer> teamColumn;
    @FXML private TableColumn<PlayerPossessionRow, Double> timeColumn;
    @FXML private TableColumn<PlayerPossessionRow, Double> percentageColumn;

    private final ObservableList<PlayerPossessionRow> rows = FXCollections.observableArrayList();
    private ObservableValue<Boolean> showing;
    private Supplier<AnalyticsApiClient> client;
    /** Applied radius in metres; {@code null} leaves the server default in place. */
    private Double radius;
    private Integer selectedPlayerId;
    private Task<List<PlayerPossessionRow>> pending;
    private long requestVersion;
    private boolean deferred;
    private boolean loaded;
    private double longestPossession;
    private Consumer<Double> onRadiusApplied = ignored -> { };

    void placeRadiusControls(FlowPane headerActions, VBox headerDetails, Consumer<Double> onRadiusApplied) {
        this.onRadiusApplied = onRadiusApplied;
        possessionState.setId("playerPossessionState");
        HBox radiusControls = (HBox) radiusField.getParent();
        controls.getChildren().remove(radiusControls);
        radiusControls.getChildren().clear();
        headerActions.getChildren().addAll(0, List.of(radiusLabel, radiusField, applyButton));
        root.getChildren().removeAll(radiusHelp, radiusError);
        headerDetails.getChildren().addAll(radiusHelp, radiusError);

        Label title = new Label(text("playerPossession.title"));
        title.getStyleClass().add("panel-title");
        controls.getChildren().add(0, title);
        refreshButton.setAccessibleText(text("playerPossession.refresh.accessible"));
        table.setAccessibleText(text("playerPossession.title"));
        table.setMinHeight(140);
        table.setPrefHeight(350);
        timeColumn.setPrefWidth(160);
        timeColumn.setMinWidth(66);
        table.widthProperty().addListener((observable, previous, width) -> {
            boolean narrow = width.doubleValue() < 320;
            if (narrow != (table.getColumnResizePolicy() == TableView.UNCONSTRAINED_RESIZE_POLICY)) {
                table.setColumnResizePolicy(narrow ? TableView.UNCONSTRAINED_RESIZE_POLICY
                        : TableView.CONSTRAINED_RESIZE_POLICY_ALL_COLUMNS);
            }
        });
        timeColumn.setCellFactory(ignored -> new TableCell<>() {
            private final MetricBar bar = new MetricBar();
            private final Label time = new Label();
            private final HBox value = new HBox(8, bar, time);
            {
                value.setAlignment(Pos.CENTER_RIGHT);
                HBox.setHgrow(bar, Priority.ALWAYS);
                time.getStyleClass().add("metric-value");
                time.setMinWidth(Region.USE_PREF_SIZE);
            }

            @Override
            protected void updateItem(Double seconds, boolean empty) {
                super.updateItem(seconds, empty);
                PlayerPossessionRow row = getTableRow().getItem();
                if (empty || seconds == null || row == null) {
                    setGraphic(null);
                    setAccessibleText(null);
                    return;
                }
                time.setText(formatTime(seconds));
                bar.update(longestPossession > 0 ? seconds / longestPossession : 0, row.teamId());
                setGraphic(value);
                setAccessibleText(time.getText());
            }
        });
    }

    @FXML
    private void initialize() {
        // A $radiusField reference in the FXML would resolve to null: the field is declared later.
        radiusLabel.setLabelFor(radiusField);
        column(playerColumn, PlayerPossessionRow::playerId, id -> text("player.id", id));
        column(teamColumn, PlayerPossessionRow::teamId, PlayerPossessionController::formatTeam);
        teamColumn.setComparator(this::compareTeams);
        column(timeColumn, PlayerPossessionRow::seconds, PlayerPossessionController::formatTime);
        column(percentageColumn, PlayerPossessionRow::percentage, PlayerPossessionController::formatPercentage);

        SortedList<PlayerPossessionRow> sorted = new SortedList<>(rows);
        sorted.comparatorProperty().bind(table.comparatorProperty());
        table.setItems(sorted);
        // No initial sort column: the rows already come longest first, and a preset descending sort
        // would make the first header click drop the arrow without moving any row.
        table.setRowFactory(view -> new TableRow<>() {
            @Override
            protected void updateItem(PlayerPossessionRow row, boolean empty) {
                super.updateItem(row, empty);
                pseudoClassStateChanged(HIGHLIGHTED, !empty && row != null && isSelectedPlayer(row));
            }
        });

        radiusError.managedProperty().bind(radiusError.visibleProperty());
        possessionState.setOnRetry(this::reload);
        showing = root.sceneProperty()
                .flatMap(Scene::windowProperty)
                .flatMap(Window::showingProperty)
                .orElse(false);
        showing.addListener((observable, wasShowing, isShowing) -> {
            if (isShowing ? deferred : pending != null) {
                reload();
            }
        });
        reload();
    }

    /** Sets the client used by this component and loads the table, now or when it is next shown. */
    public void setClient(AnalyticsApiClient client) {
        AnalyticsApiClient required = Objects.requireNonNull(client, "client");
        setClientSupplier(() -> required);
    }

    /** Sets the client supplier used by this component and loads the table, now or when it is next shown. */
    public Double appliedRadius() {
        return radius;
    }

    public void restoreRadius(Double savedRadius) {
        if (savedRadius == null) {
            return;
        }
        radiusField.setText(formatRadius(savedRadius));
        applyRadius();
    }

    public void setClientSupplier(Supplier<AnalyticsApiClient> clientSupplier) {
        this.client = Objects.requireNonNull(clientSupplier, "clientSupplier");
        reload();
    }

    /**
     * Highlights the row of the player selected by the host, without changing the user's table
     * selection or requesting data. Pass {@code null} to remove the highlight.
     */
    public void setSelectedPlayerId(Integer playerId) {
        if (Objects.equals(selectedPlayerId, playerId)) {
            return;
        }
        selectedPlayerId = playerId;
        table.refresh();
        if (loaded) {
            showResultSummary();
            revealSelectedPlayer();
        }
    }

    /** Requests the table again with the applied radius, discarding any pending request. */
    @FXML
    public void reload() {
        // A completed task may still have a callback queued when its replacement starts.
        long version = ++requestVersion;
        if (pending != null) {
            pending.cancel();
            pending = null;
        }
        rows.clear();
        loaded = false;
        deferred = false;
        refreshButton.setDisable(true);
        applyButton.setDisable(false);
        possessionState.setOnRetry(this::reload);

        if (client == null) {
            possessionState.showLoading(text("playerPossession.pendingConfiguration"), false);
            return;
        }
        if (!showing.getValue()) {
            deferred = true;
            possessionState.showLoading(text("playerPossession.pendingDisplay"), false);
            return;
        }
        Supplier<AnalyticsApiClient> requestClient = client;
        Double requestedRadius = radius;
        possessionState.showLoading(text("playerPossession.loading"), true);
        pending = ApiTasks.submit(
                () -> {
                    AnalyticsApiClient resolved = Objects.requireNonNull(requestClient.get(), "client");
                    return buildRows(resolved.getPossessionPerPlayer(requestedRadius), resolved.listEntities());
                },
                result -> {
                    if (complete(version)) {
                        loaded = true;
                        longestPossession = result.isEmpty() ? 0 : result.get(0).seconds();
                        rows.setAll(result);
                        showResultSummary();
                        Scene scene = root.getScene();
                        if (!rows.isEmpty() && scene != null && possessionState == scene.getFocusOwner()) {
                            table.requestFocus();
                        }
                        revealSelectedPlayer();
                    }
                }, error -> {
                    if (complete(version)) {
                        boolean matchUnavailable = ApiErrorTranslator.isUnavailableMatch(error);
                        possessionState.setOnRetry(matchUnavailable ? null : this::reload);
                        refreshButton.setDisable(matchUnavailable);
                        applyButton.setDisable(matchUnavailable);
                        possessionState.showFailure(error);
                    }
                });
    }

    @FXML
    private void applyRadius() {
        if (applyButton.isDisabled()) {
            return;
        }
        Double requested;
        try {
            requested = parseRadius(radiusField.getText());
        } catch (IllegalArgumentException exception) {
            // The table keeps describing the last applied radius.
            radiusError.setText(exception.getMessage());
            radiusError.setVisible(true);
            return;
        }
        radiusError.setVisible(false);
        radius = requested;
        onRadiusApplied.accept(radius);
        reload();
    }

    /** Orders teams by id, keeping players without a team last in both sort directions. */
    private int compareTeams(Integer first, Integer second) {
        if (first != null && second != null) {
            return first.compareTo(second);
        }
        // The table inverts the result of a descending column, so the unknown team is inverted too.
        int unknownLast = teamColumn.getSortType() == TableColumn.SortType.DESCENDING ? -1 : 1;
        return unknownLast * Boolean.compare(first == null, second == null);
    }

    private boolean complete(long version) {
        if (version != requestVersion) {
            return false;
        }
        pending = null;
        refreshButton.setDisable(false);
        return true;
    }

    private void showResultSummary() {
        String summary = describeResult();
        if (rows.isEmpty()) {
            possessionState.showEmpty(summary);
        } else {
            resultSummary.setText(summary);
            possessionState.showContent();
        }
    }

    private String describeResult() {
        String criterion = radius == null ? text("playerPossession.radius.default") : text("playerPossession.radius.custom", formatRadius(radius));
        String text;
        if (rows.isEmpty()) {
            text = text("playerPossession.empty", criterion);
        } else if (rows.stream().allMatch(row -> row.seconds() == 0)) {
            text = text("playerPossession.zero", criterion);
        } else {
            text = rows.size() == 1
                    ? text("playerPossession.total.one", criterion)
                    : text("playerPossession.total.many", rows.size(), criterion);
        }
        if (selectedPlayerId != null && rows.stream().noneMatch(this::isSelectedPlayer)) {
            text += text("playerPossession.playerAbsent", selectedPlayerId);
        }
        return text;
    }

    private boolean isSelectedPlayer(PlayerPossessionRow row) {
        return selectedPlayerId != null && row.playerId() == selectedPlayerId;
    }

    private void revealSelectedPlayer() {
        for (int index = 0; index < table.getItems().size(); index++) {
            if (isSelectedPlayer(table.getItems().get(index))) {
                table.scrollTo(index);
                return;
            }
        }
    }

    /** Joins both responses, ordered by possession time (longest first) and then by player id. */
    static List<PlayerPossessionRow> buildRows(Map<Integer, Double> possession,
            List<TrackedEntitySummary> entities) {
        Map<Integer, Integer> teams = new HashMap<>();
        for (TrackedEntitySummary entity : entities) {
            if ("player".equals(entity.type()) && entity.teamId() != null) {
                teams.putIfAbsent(entity.id(), entity.teamId());
            }
        }
        double total = 0;
        for (double seconds : possession.values()) {
            if (seconds < 0) {
                throw invalidResponse("Possession time is negative.");
            }
            total += seconds;
        }
        if (!Double.isFinite(total)) {
            throw invalidResponse("Total possession time is not finite.");
        }
        List<PlayerPossessionRow> result = new ArrayList<>(possession.size());
        for (Map.Entry<Integer, Double> entry : possession.entrySet()) {
            // Adding zero turns -0.0, which would be shown as "-0,0%", into 0.0.
            double seconds = entry.getValue() + 0.0;
            double percentage = total == 0 ? 0 : seconds / total * 100;
            result.add(new PlayerPossessionRow(entry.getKey(), teams.get(entry.getKey()), seconds, percentage));
        }
        result.sort(Comparator.comparingDouble(PlayerPossessionRow::seconds).reversed()
                .thenComparingInt(PlayerPossessionRow::playerId));
        return result;
    }

    /**
     * Reads the radius field. Blank means the server default ({@code null}). The API accepts finite
     * values strictly between 0 and 50 metres; both decimal separators are accepted.
     */
    static Double parseRadius(String text) {
        String value = text == null ? "" : text.strip();
        if (value.isEmpty()) {
            return null;
        }
        if (DECIMAL.matcher(value).matches()) {
            double parsed = Double.parseDouble(value.replace(',', '.'));
            if (parsed > 0 && parsed < 50) {
                return parsed;
            }
        }
        throw new IllegalArgumentException(text("playerPossession.radius.invalid"));
    }

    /**
     * Formats seconds as mm:ss, rounded to the nearest second. A positive time that would round to
     * zero is shown as {@code <00:01}. Minutes are not wrapped into hours.
     */
    static String formatTime(double seconds) {
        long whole = Math.round(seconds);
        if (whole == 0 && seconds > 0) {
            return "<00:01";
        }
        return String.format(Locale.ROOT, "%02d:%02d", whole / 60, whole % 60);
    }

    static String invalidRadiusMessage() {
        return text("playerPossession.radius.invalid");
    }

    static String formatPercentage(double percentage) {
        return String.format(UiText.locale(), "%.1f%%", percentage);
    }

    static String formatTeam(Integer teamId) {
        return teamId == null ? text("table.team.unknown") : text("team.id", teamId);
    }

    private static String formatRadius(double radius) {
        return BigDecimal.valueOf(radius).stripTrailingZeros().toPlainString()
                .replace('.', UiText.decimalSeparator());
    }

    private static ApiClientException invalidResponse(String detail) {
        return ApiClientException.deserializationError(null, null, detail, null);
    }

    private static <T> void column(TableColumn<PlayerPossessionRow, T> column,
            Function<PlayerPossessionRow, T> value, Function<T, String> format) {
        column.setCellValueFactory(cell -> new ReadOnlyObjectWrapper<>(value.apply(cell.getValue())));
        column.setCellFactory(ignored -> new TableCell<>() {
            @Override
            protected void updateItem(T item, boolean empty) {
                super.updateItem(item, empty);
                // A filled cell may hold null: the team that was not informed.
                setText(empty ? null : format.apply(item));
            }
        });
    }
}
