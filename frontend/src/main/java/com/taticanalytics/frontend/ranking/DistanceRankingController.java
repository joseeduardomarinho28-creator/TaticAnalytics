package com.taticanalytics.frontend.ranking;

import static com.taticanalytics.frontend.text.UiText.text;

import java.util.List;
import java.util.Objects;
import java.util.concurrent.Callable;
import java.util.function.Consumer;
import java.util.function.Function;
import java.util.function.Supplier;

import com.taticanalytics.frontend.client.AnalyticsApiClient;
import com.taticanalytics.frontend.client.ApiErrorTranslator;
import com.taticanalytics.frontend.component.DataStateView;
import com.taticanalytics.frontend.component.MetricBar;
import com.taticanalytics.frontend.concurrent.ApiTasks;
import com.taticanalytics.frontend.model.PlayerStats;
import com.taticanalytics.frontend.model.TrackedEntitySummary;

import javafx.application.Platform;
import javafx.beans.property.ReadOnlyStringWrapper;
import javafx.beans.value.ObservableValue;
import javafx.concurrent.Task;
import javafx.css.PseudoClass;
import javafx.fxml.FXML;
import javafx.geometry.Pos;
import javafx.scene.Node;
import javafx.scene.Scene;
import javafx.scene.control.Button;
import javafx.scene.control.Label;
import javafx.scene.control.ProgressBar;
import javafx.scene.control.ScrollPane;
import javafx.scene.control.TableCell;
import javafx.scene.control.TableColumn;
import javafx.scene.control.TableRow;
import javafx.scene.control.TableView;
import javafx.scene.layout.FlowPane;
import javafx.scene.layout.HBox;
import javafx.scene.layout.Priority;
import javafx.scene.layout.Region;
import javafx.scene.layout.VBox;
import javafx.stage.Window;

/**
 * Controller of the reusable distance ranking component,
 * {@code /fxml/ranking/distance-ranking.fxml}.
 *
 * <p>Load the FXML directly or through {@code fx:include}. Nothing is requested until the
 * user presses the load button or the host calls {@link #load()}. A pending load is
 * cancelled and its queued callbacks are discarded when the component or any ancestor is
 * hidden, detached from the scene, or its window closes. Showing the component again leaves
 * it idle and ready to load. All methods must be called on the JavaFX Application Thread.
 *
 * <p>The table is wrapped in a {@link DataStateView}. An idle or cancelled component shows its
 * empty table, a list without players shows the empty state, and a failed player list shows the
 * error state, whose retry button starts this ranking's load again. A load makes one statistics
 * request per eligible player, and their failures are partial results rather than the error state:
 * once every request settles, the table is shown with the failed players marked and unranked, the
 * status describes the first failure, which alone is logged, and the load button repeats the whole
 * load. This also applies when every statistics request fails.
 *
 * <p>An HTTP 404 for an uploaded match (on the player list or on any statistics request) aborts
 * the remaining requests, clears the table, shows the error state without a retry button, and
 * disables the load button until a new client is configured.
 *
 * <p>The component scrolls vertically when its host is too short for it. An error state scrolls
 * down as far as needed to show the error view (and its retry button when present), and every load
 * starts back at the top.
 */
public final class DistanceRankingController {
    /** Matches the size of the {@link ApiTasks} pool, so other screens wait behind one request at most. */
    private static final int MAX_IN_FLIGHT = 2;
    private static final List<PseudoClass> PODIUM = List.of(
            PseudoClass.getPseudoClass("first"),
            PseudoClass.getPseudoClass("second"),
            PseudoClass.getPseudoClass("third"));

    @FXML
    private ScrollPane root;
    @FXML
    private Label titleLabel;
    @FXML
    private HBox actions;
    @FXML
    private Button loadButton;
    @FXML
    private Button cancelButton;
    @FXML
    private ProgressBar progressBar;
    @FXML
    private Label statusLabel;
    @FXML
    private DataStateView rankingState;
    @FXML
    private TableView<RankingEntry> table;
    @FXML
    private TableColumn<RankingEntry, String> positionColumn;
    @FXML
    private TableColumn<RankingEntry, String> playerColumn;
    @FXML
    private TableColumn<RankingEntry, String> teamColumn;
    @FXML
    private TableColumn<RankingEntry, String> distanceColumn;
    @FXML
    private TableColumn<RankingEntry, String> sprintsColumn;
    @FXML
    private TableColumn<RankingEntry, String> framesColumn;
    @FXML
    private TableColumn<RankingEntry, String> statusColumn;

    private final ApiSource apiSource;
    private final RankingLoader loader;
    private ObservableValue<Boolean> windowShowing;
    private ObservableValue<Boolean> showing;
    private double longestDistance;

    public DistanceRankingController() {
        this(new ApiSource());
    }

    private DistanceRankingController(ApiSource apiSource) {
        this.apiSource = apiSource;
        this.loader = new RankingLoader(apiSource, DistanceRankingController::runOnApiTasks, MAX_IN_FLIGHT);
    }

    DistanceRankingController(RankingLoader.PlayerSource source, RankingLoader.CallRunner runner) {
        this.apiSource = null;
        this.loader = new RankingLoader(source, runner, MAX_IN_FLIGHT);
    }

    /** Sets the client used to load the ranking, cancelling any pending load and clearing old rows. */
    public void setApiClient(AnalyticsApiClient apiClient) {
        AnalyticsApiClient required = Objects.requireNonNull(apiClient, "apiClient");
        setApiClientSupplier(() -> required);
    }

    /** Sets the lazy client supplier used to load the ranking, cancelling any pending load and clearing old rows. */
    public void setApiClientSupplier(Supplier<AnalyticsApiClient> apiClientSupplier) {
        if (apiSource == null) {
            throw new IllegalStateException("Cannot replace the API client when using a custom PlayerSource.");
        }
        apiSource.setClientSupplier(Objects.requireNonNull(apiClientSupplier, "apiClientSupplier"));
        resetForClientChange();
    }

    @FXML
    private void initialize() {
        // Outside the content state the view carries the status text, so it is not shown twice.
        statusLabel.visibleProperty().bind(rankingState.stateProperty().isEqualTo(DataStateView.State.CONTENT));
        statusLabel.managedProperty().bind(statusLabel.visibleProperty());
        rankingState.setOnRetry(this::load);
        rankingState.showContent();
        bind(positionColumn, RankingText::position);
        bind(playerColumn, RankingText::player);
        bind(teamColumn, RankingText::team);
        bind(distanceColumn, RankingText::distance);
        bind(sprintsColumn, RankingText::sprints);
        bind(framesColumn, entry -> Integer.toString(entry.frameCount()));
        bind(statusColumn, RankingText::status);
        table.setRowFactory(view -> new TableRow<>() {
            @Override
            protected void updateItem(RankingEntry entry, boolean empty) {
                super.updateItem(entry, empty);
                int position = empty || entry == null || entry.status() != RankingEntry.Status.MEASURED
                        ? RankingEntry.UNRANKED
                        : entry.position();
                for (int index = 0; index < PODIUM.size(); index++) {
                    pseudoClassStateChanged(PODIUM.get(index), position == index + 1);
                }
            }
        });

        windowShowing = root.sceneProperty()
                .flatMap(Scene::windowProperty)
                .flatMap(Window::showingProperty)
                .orElse(false);
        showing = effectiveVisibility(root, windowShowing);
        showing.addListener((observable, wasShowing, isShowing) -> {
            if (!isShowing && loader.isLoading()) {
                stop(text("ranking.idle"));
            }
        });
        windowShowing.addListener((observable, wasOpen, isOpen) -> {
            if (!isOpen && loader.isLoading()) {
                stop(text("ranking.idle"));
            }
        });
    }

    /** Lifts the standalone view's controls into the match header. */
    public void placeHeader(VBox heading, FlowPane headerActions) {
        VBox content = (VBox) root.getContent();
        content.getChildren().removeAll(titleLabel, actions, statusLabel);
        actions.getChildren().clear();
        titleLabel.getStyleClass().remove("section-title");
        titleLabel.getStyleClass().add("screen-title");
        titleLabel.setText(text("ranking.screen.title"));
        titleLabel.setWrapText(true);
        heading.getChildren().add(0, titleLabel);
        heading.getChildren().add(statusLabel);
        headerActions.getChildren().addAll(0, List.of(loadButton, cancelButton));
        cancelButton.visibleProperty().bind(cancelButton.disabledProperty().not());
        cancelButton.managedProperty().bind(cancelButton.visibleProperty());
        table.setAccessibleText(text("ranking.title"));
        table.setAccessibleHelp(text("ranking.table.accessibleHelp"));
        table.getSelectionModel().setCellSelectionEnabled(true);
        table.setColumnResizePolicy(TableView.CONSTRAINED_RESIZE_POLICY_ALL_COLUMNS);
        positionColumn.getStyleClass().add("ranking-position");
        positionColumn.setPrefWidth(75);
        distanceColumn.setPrefWidth(330);
        sprintsColumn.setMinWidth(64);
        framesColumn.setMinWidth(64);
        statusColumn.setPrefWidth(200);
        table.widthProperty().addListener((observable, before, width) -> {
            boolean narrow = width.doubleValue() < 560;
            if (narrow != (table.getColumnResizePolicy() == TableView.UNCONSTRAINED_RESIZE_POLICY)) {
                table.setColumnResizePolicy(narrow ? TableView.UNCONSTRAINED_RESIZE_POLICY
                        : TableView.CONSTRAINED_RESIZE_POLICY_ALL_COLUMNS);
                // Keep the bar and its label within the viewport when keyboard focus scrolls to this column.
                distanceColumn.setPrefWidth(narrow ? 210 : 330);
            }
        });
        distanceColumn.setCellFactory(column -> new TableCell<>() {
            private final MetricBar bar = new MetricBar();
            private final Label distance = new Label();
            private final HBox value = new HBox(10, bar, distance);
            {
                value.setAlignment(Pos.CENTER_LEFT);
                HBox.setHgrow(bar, Priority.ALWAYS);
                distance.getStyleClass().add("metric-value");
                distance.setMinWidth(Region.USE_PREF_SIZE);
            }

            @Override
            protected void updateItem(String item, boolean empty) {
                super.updateItem(item, empty);
                RankingEntry entry = getTableRow().getItem();
                if (empty || entry == null) {
                    setGraphic(null);
                    setAccessibleText(null);
                    return;
                }
                distance.setText(item);
                bar.update(longestDistance > 0 && entry.distanceMeters() != null
                        ? entry.distanceMeters() / longestDistance : 0, entry.teamId());
                setGraphic(value);
                setAccessibleText(item);
            }
        });
    }

    static ObservableValue<Boolean> effectiveVisibility(Node root, ObservableValue<Boolean> windowShowing) {
        return windowShowing
                .flatMap(open -> Boolean.TRUE.equals(open) ? treeVisible(root) : null)
                .orElse(false);
    }

    private static ObservableValue<Boolean> treeVisible(Node node) {
        ObservableValue<Boolean> parentVisible = node.parentProperty()
                .flatMap(DistanceRankingController::treeVisible)
                .orElse(true);
        return node.visibleProperty()
                .flatMap(visible -> Boolean.TRUE.equals(visible) ? parentVisible : null)
                .orElse(false);
    }

    /** Discards the current rows and loads the ranking again. */
    public void load() {
        table.getItems().clear();
        root.setVvalue(root.getVmin());
        rankingState.setOnRetry(this::load);
        setLoading(true);
        showProgress(text("players.loading"));
        progressBar.setProgress(ProgressBar.INDETERMINATE_PROGRESS);
        loader.load(new RankingLoader.Listener() {
            @Override
            public void onProgress(int completed, int total) {
                showProgress(RankingText.progress(completed, total));
                progressBar.setProgress((double) completed / total);
            }

            @Override
            public void onFinished(RankingLoader.Result result) {
                // One log entry per load is enough; the rows already mark every failed player.
                String failure = result.firstFailure() == null ? "" : ApiErrorTranslator.report(result.firstFailure());
                longestDistance = result.entries().stream()
                        .filter(entry -> entry.distanceMeters() != null)
                        .mapToDouble(RankingEntry::distanceMeters)
                        .max().orElse(0);
                table.getItems().setAll(result.entries());
                String summary = RankingText.summary(result, failure);
                statusLabel.setText(summary);
                if (result.entries().isEmpty()) {
                    rankingState.showEmpty(summary);
                } else {
                    rankingState.showContent();
                }
                setLoading(false);
            }

            @Override
            public void onListFailure(Throwable error) {
                if (ApiErrorTranslator.isUnavailableMatch(error)) {
                    showUnavailableMatch(error);
                    return;
                }
                rankingState.setOnRetry(DistanceRankingController.this::load);
                String message = ApiErrorTranslator.report(error);
                statusLabel.setText(message);
                rankingState.showError(message);
                setLoading(false);
                revealAfterLayout(rankingState);
            }

            @Override
            public void onUnavailableMatch(Throwable error) {
                showUnavailableMatch(error);
            }
        });
    }

    private void showUnavailableMatch(Throwable error) {
        String message = ApiErrorTranslator.report(error);
        table.getItems().clear();
        rankingState.setOnRetry(null);
        statusLabel.setText(message);
        rankingState.showError(message);
        setLoading(false);
        loadButton.setDisable(true);
        revealAfterLayout(rankingState);
    }

    private void resetForClientChange() {
        loader.cancel();
        if (table != null) {
            table.getItems().clear();
            statusLabel.setText(text("ranking.idle"));
            rankingState.setOnRetry(this::load);
            rankingState.showContent();
            setLoading(false);
        }
    }

    /** Cancels a pending load. Does nothing when idle. */
    public void cancel() {
        if (loader.isLoading()) {
            stop(text("ranking.cancelled"));
        }
    }

    @FXML
    private void handleLoad() {
        load();
    }

    @FXML
    private void handleCancel() {
        cancel();
    }

    private void stop(String message) {
        loader.cancel();
        statusLabel.setText(message);
        rankingState.showContent();
        setLoading(false);
    }

    /** The progress bar above the view replaces its spinner. */
    private void showProgress(String message) {
        statusLabel.setText(message);
        rankingState.showLoading(message, false);
    }

    /**
     * Scrolls down just enough to show the bottom of a child of the scrolled column. It waits for the
     * layout of the next pulse, because the scroll pane moves a value set while its content is resizing.
     */
    private void revealAfterLayout(Node node) {
        Scene scene = root.getScene();
        if (scene == null) {
            return;
        }
        scene.addPostLayoutPulseListener(new Runnable() {
            @Override
            public void run() {
                scene.removePostLayoutPulseListener(this);
                double viewport = root.getViewportBounds().getHeight();
                double hidden = root.getContent().getLayoutBounds().getHeight() - viewport;
                double below = node.getBoundsInParent().getMaxY() - viewport;
                // A retry pressed before this pulse already left the error state.
                if (rankingState.getState() == DataStateView.State.ERROR && hidden > 0 && below > 0) {
                    root.setVvalue(Math.min(1, below / hidden));
                }
            }
        });
        Platform.requestNextPulse();
    }

    private void setLoading(boolean loading) {
        loadButton.setDisable(loading);
        cancelButton.setDisable(!loading);
        progressBar.setVisible(loading);
        progressBar.setManaged(loading);
    }

    private static void bind(TableColumn<RankingEntry, String> column, Function<RankingEntry, String> text) {
        column.setCellValueFactory(cell -> new ReadOnlyStringWrapper(text.apply(cell.getValue())));
    }

    static <T> Runnable runOnApiTasks(Callable<T> call, Consumer<? super T> onSuccess,
            Consumer<? super Throwable> onFailure) {
        Task<T> task = ApiTasks.submit(call, onSuccess, onFailure);
        return task::cancel;
    }

    /** Resolves the client on a worker thread, so configuration errors reach the failure path. */
    private static final class ApiSource implements RankingLoader.PlayerSource {
        private Supplier<AnalyticsApiClient> clientSupplier;
        private AnalyticsApiClient defaultClient;

        synchronized void setClientSupplier(Supplier<AnalyticsApiClient> clientSupplier) {
            this.clientSupplier = clientSupplier;
            this.defaultClient = null;
        }

        @Override
        public List<TrackedEntitySummary> listEntities() {
            return client().listEntities();
        }

        @Override
        public PlayerStats getPlayerStats(int playerId) {
            return client().getPlayerStats(playerId);
        }

        private AnalyticsApiClient client() {
            Supplier<AnalyticsApiClient> supplier;
            synchronized (this) {
                supplier = this.clientSupplier;
                if (supplier == null) {
                    if (defaultClient == null) {
                        defaultClient = new AnalyticsApiClient();
                    }
                    return defaultClient;
                }
            }
            return Objects.requireNonNull(supplier.get(), "apiClient");
        }
    }
}
