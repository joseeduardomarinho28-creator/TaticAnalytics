package com.taticanalytics.frontend.controller;

import static com.taticanalytics.frontend.text.UiText.text;

import java.io.IOException;
import java.lang.System.Logger.Level;
import java.net.http.HttpClient;
import java.util.Map;
import java.util.Objects;
import java.util.function.Supplier;

import com.fasterxml.jackson.core.JsonParser;
import com.fasterxml.jackson.databind.DeserializationContext;
import com.fasterxml.jackson.databind.KeyDeserializer;
import com.fasterxml.jackson.databind.module.SimpleModule;
import com.taticanalytics.frontend.client.AnalyticsApiClient;
import com.taticanalytics.frontend.client.AnalyticsApiConfig;
import com.taticanalytics.frontend.client.ApiErrorTranslator;
import com.taticanalytics.frontend.component.DataStateView;
import com.taticanalytics.frontend.concurrent.ApiTasks;
import com.taticanalytics.frontend.model.TeamPossessionSummary;

import javafx.beans.binding.Bindings;
import javafx.beans.binding.BooleanExpression;
import javafx.beans.value.ObservableValue;
import javafx.concurrent.Task;
import javafx.fxml.FXML;
import javafx.scene.Node;
import javafx.scene.Scene;
import javafx.scene.control.Button;
import javafx.scene.control.Label;
import javafx.scene.layout.ColumnConstraints;
import javafx.scene.layout.GridPane;
import javafx.scene.layout.Region;
import javafx.scene.layout.VBox;
import javafx.stage.Window;

/**
 * Controller for the embeddable team ball-possession panel ({@value #FXML_PATH}).
 *
 * <p>Consumes {@code GET /api/v1/analytics/possession/teams} asynchronously through
 * {@link ApiTasks}, rendering a broadcast-style horizontal split bar, attributed possession
 * percentages, and {@code mm:ss} durations for Team 1 and Team 2. Because the endpoint does not
 * expose a reliable total match duration, the comparison covers attributed possession only.
 *
 * <h2>Dashboard Integration Entry Point</h2>
 * <p>This component is self-contained and ready to be embedded in the upcoming dashboard screen
 * (after TA-93 and TA-94) either declaratively via FXML:
 * <pre>{@code
 * <fx:include fx:id="teamPossessionPanel" source="/fxml/team-possession-panel.fxml"/>
 * }</pre>
 * or programmatically via {@link javafx.fxml.FXMLLoader} using {@link #FXML_PATH}.
 *
 * <p>By default, the panel automatically loads data when visible in a showing {@link Window}.
 * Hiding or detaching the panel interrupts its request until it becomes visible again.
 * Host controllers can optionally inject a shared
 * {@link AnalyticsApiClient} via {@link #setApiClient(AnalyticsApiClient)}, configure an optional
 * possession radius via {@link #setControlRadius(Double)}, trigger manual reloads with
 * {@link #loadPossession()} / {@link #loadPossession(Double)}, or disable automatic first load
 * with {@link #setAutoLoadOnShow(boolean)}.
 */
public class TeamPossessionController {
    /** Classpath location of the FXML view managed by this controller. */
    public static final String FXML_PATH = "/fxml/team-possession-panel.fxml";

    private static final System.Logger LOGGER = System.getLogger(TeamPossessionController.class.getName());

    private static final String BAR_LEFT_CLASS = "bar-segment-left";
    private static final String BAR_RIGHT_CLASS = "bar-segment-right";
    private static final String BAR_FULL_CLASS = "bar-segment-full";

    private static final String IDLE_MESSAGE = text("teamPossession.idle");
    private static final String LOADING_MESSAGE = text("teamPossession.loading");
    private static final String EMPTY_MESSAGE =
            text("teamPossession.empty");
    private static final String TEAM_1_NAME = text("teamPossession.team1");
    private static final String TEAM_2_NAME = text("teamPossession.team2");
    private static final String ZERO_POSSESSION_MESSAGE =
            text("teamPossession.zero", text("value.zeroDuration"));
    private static final String NO_COMPARABLE_TEAMS_MESSAGE =
            text("teamPossession.noComparableTeams", TEAM_1_NAME, TEAM_2_NAME);
    private static final String INVALID_DATA_MESSAGE =
            text("teamPossession.invalid");
    private static final String DEFAULT_UNATTRIBUTED_NOTE =
            text("teamPossession.help");

    @FXML
    private VBox rootPane;
    @FXML
    private Label subtitleLabel;
    @FXML
    private Button refreshButton;
    @FXML
    private DataStateView possessionState;
    @FXML
    private Label team1PercentageLabel;
    @FXML
    private Label team1TimeLabel;
    @FXML
    private Label totalAttributedTimeLabel;
    @FXML
    private Label team2PercentageLabel;
    @FXML
    private Label team2TimeLabel;
    @FXML
    private GridPane possessionBar;
    @FXML
    private ColumnConstraints team1Column;
    @FXML
    private ColumnConstraints team2Column;
    @FXML
    private Region team1BarSegment;
    @FXML
    private Region team2BarSegment;
    @FXML
    private Label detailNoteLabel;
    @FXML
    private Label unattributedNoteLabel;

    private AnalyticsApiClient apiClient;
    private Supplier<AnalyticsApiClient> apiClientSupplier;
    private AnalyticsApiClient defaultApiClient;
    private Double controlRadius;
    private boolean autoLoadOnShow = true;
    private boolean hasSettledState;
    private boolean loadRequested;
    private TeamPossessionSummary currentSummary;

    private ObservableValue<Boolean> showing;
    private boolean initialized;
    private Task<Map<Integer, Double>> pendingTask;
    private long requestVersion;

    @FXML
    private void initialize() {
        Node comparison = possessionState.getContent();
        comparison.managedProperty().bind(comparison.visibleProperty());
        ObservableValue<Boolean> windowShowing = rootPane.sceneProperty()
                .flatMap(Scene::windowProperty)
                .flatMap(Window::showingProperty)
                .orElse(false);
        showing = Bindings.and(BooleanExpression.booleanExpression(windowShowing), visibleInTree(rootPane));
        showing.addListener((observable, wasShowing, isShowing) -> {
            if (isShowing) {
                loadIfVisible();
            } else if (pendingTask != null) {
                invalidatePendingTask();
                showIdleState();
            }
        });
        initialized = true;
        updateSubtitle();
        showIdleState();
    }

    private static BooleanExpression visibleInTree(Node node) {
        ObservableValue<Boolean> ancestorsVisible =
                node.parentProperty().flatMap(TeamPossessionController::visibleInTree).orElse(true);
        return Bindings.and(node.visibleProperty(), BooleanExpression.booleanExpression(ancestorsVisible));
    }

    /**
     * Injects a shared {@link AnalyticsApiClient} instance (optional). Pass {@code null} to fall
     * back to lazy default client creation via {@link AnalyticsApiClient#AnalyticsApiClient()}.
     * Changing the client clears previous data and reloads when the panel is active. Must be
     * called on the JavaFX Application Thread.
     */
    public void setApiClient(AnalyticsApiClient apiClient) {
        boolean changed;
        synchronized (this) {
            changed = this.apiClient != apiClient
                    || this.apiClientSupplier != null
                    || (apiClient == null && this.defaultApiClient != null);
            this.apiClient = apiClient;
            this.apiClientSupplier = null;
            if (apiClient == null) {
                this.defaultApiClient = null;
            }
        }
        if (!changed) {
            return;
        }
        resetView();
        loadIfVisible();
    }

    /**
     * Injects a lazy {@link AnalyticsApiClient} supplier so configuration errors are reported
     * through the panel's error state. Clears previous data and reloads when the panel is active.
     * Must be called on the JavaFX Application Thread.
     */
    public void setApiClientSupplier(Supplier<AnalyticsApiClient> apiClientSupplier) {
        Supplier<AnalyticsApiClient> required = Objects.requireNonNull(apiClientSupplier, "apiClientSupplier");
        synchronized (this) {
            this.apiClient = null;
            this.apiClientSupplier = required;
            this.defaultApiClient = null;
        }
        resetView();
        loadIfVisible();
    }

    /**
     * Sets the optional ball-control radius (in meters) sent to {@code GET /possession/teams}.
     * Pass {@code null} to use the backend's default radius. A load already requested follows the
     * new radius. Must be called on the JavaFX Application Thread.
     */
    public void setControlRadius(Double controlRadius) {
        if (Objects.equals(this.controlRadius, controlRadius)) {
            return;
        }
        this.controlRadius = controlRadius;
        resetView();
        loadIfVisible();
    }

    /** Returns the currently configured optional control radius, or {@code null} for API default. */
    public Double getControlRadius() {
        return controlRadius;
    }

    /** Controls whether the panel automatically queries the API when first attached to a showing window. */
    public void setAutoLoadOnShow(boolean autoLoadOnShow) {
        this.autoLoadOnShow = autoLoadOnShow;
    }

    /** Returns the most recently rendered possession summary, or {@code null} if none is active. */
    public TeamPossessionSummary getCurrentSummary() {
        return currentSummary;
    }

    /** Reloads team possession using the currently configured control radius. */
    public void loadPossession() {
        loadPossession(controlRadius);
    }

    /**
     * Loads team possession from {@code GET /api/v1/analytics/possession/teams} using the provided
     * optional radius. Must be called on the JavaFX Application Thread. A request made while the
     * panel is hidden or detached starts as soon as it becomes visible.
     */
    public void loadPossession(Double radius) {
        this.controlRadius = radius;
        loadRequested = true;
        resetView();
        loadIfVisible();
    }

    private void loadIfVisible() {
        if (!initialized || !showing.getValue() || pendingTask != null
                || !(loadRequested || (autoLoadOnShow && !hasSettledState))) {
            return;
        }

        loadRequested = true;
        long version = requestVersion;
        Double requestedRadius = controlRadius;
        AnalyticsApiClient configuredClient;
        Supplier<AnalyticsApiClient> configuredSupplier;
        synchronized (this) {
            configuredClient = this.apiClient;
            configuredSupplier = this.apiClientSupplier;
        }
        pendingTask = ApiTasks.submit(
                () -> resolveApiClient(configuredClient, configuredSupplier).getPossessionPerTeam(requestedRadius),
                response -> handleLoadSuccess(version, response),
                error -> handleLoadFailure(version, error));
        possessionState.setOnRetry(this::handleRefresh);
        showLoadingState();
    }

    /**
     * Directly renders a raw possession map on the JavaFX Application Thread without issuing an
     * HTTP request, cancelling any pending background fetch.
     */
    public void displayPossession(Map<Integer, Double> rawPossession) {
        invalidatePendingTask();
        loadRequested = false;
        refreshButton.setDisable(false);
        possessionState.setOnRetry(null);
        renderRawPossession(rawPossession);
    }

    /**
     * Discards an in-flight or deferred load during explicit host teardown. Hiding the panel
     * automatically suspends the request instead.
     */
    public void cancelPendingLoad() {
        if (!loadRequested) {
            return;
        }
        loadRequested = false;
        hasSettledState = true;
        invalidatePendingTask();
        showIdleState();
    }

    Task<Map<Integer, Double>> pendingQuery() {
        return pendingTask;
    }

    @FXML
    private void handleRefresh() {
        if (pendingTask != null) {
            return;
        }
        loadPossession();
    }

    private void resetView() {
        invalidatePendingTask();
        currentSummary = null;
        hasSettledState = false;
        if (!initialized) {
            return;
        }
        updateSubtitle();
        showIdleState();
    }

    private void invalidatePendingTask() {
        ++requestVersion;
        if (pendingTask != null) {
            Task<?> task = pendingTask;
            pendingTask = null;
            task.cancel();
        }
    }

    private AnalyticsApiClient resolveApiClient(
            AnalyticsApiClient configuredClient,
            Supplier<AnalyticsApiClient> configuredSupplier) {
        if (configuredClient != null) {
            return configuredClient;
        }
        if (configuredSupplier != null) {
            return Objects.requireNonNull(configuredSupplier.get(), "apiClient");
        }
        synchronized (this) {
            if (defaultApiClient == null) {
                AnalyticsApiConfig config = AnalyticsApiConfig.load();
                // This panel expects canonical integer keys so aliases such as "1" and "01"
                // cannot silently overwrite one another during conversion to Map<Integer, Double>.
                SimpleModule teamIds = new SimpleModule();
                teamIds.addKeyDeserializer(Integer.class, new KeyDeserializer() {
                    @Override
                    public Integer deserializeKey(String key, DeserializationContext context) throws IOException {
                        try {
                            int teamId = Integer.parseInt(key);
                            if (Integer.toString(teamId).equals(key)) {
                                return teamId;
                            }
                        } catch (NumberFormatException ignored) {
                            // Report invalid keys through the API client's deserialization error path.
                        }
                        throw context.weirdKeyException(Integer.class, key, "Expected a canonical integer team ID");
                    }
                });
                defaultApiClient = new AnalyticsApiClient(config, HttpClient.newBuilder()
                        .connectTimeout(config.connectTimeout()).build(), AnalyticsApiClient.createDefaultObjectMapper()
                        .enable(JsonParser.Feature.STRICT_DUPLICATE_DETECTION).registerModule(teamIds));
            }
            return defaultApiClient;
        }
    }

    private void handleLoadSuccess(long version, Map<Integer, Double> rawPossession) {
        // Ignore late callbacks queued on the FX thread after cancellation or a newer request.
        if (version != requestVersion) {
            return;
        }
        pendingTask = null;
        loadRequested = false;
        refreshButton.setDisable(false);
        renderRawPossession(rawPossession);
    }

    private void handleLoadFailure(long version, Throwable error) {
        if (version != requestVersion) {
            return;
        }
        pendingTask = null;
        loadRequested = false;
        boolean matchUnavailable = ApiErrorTranslator.isUnavailableMatch(error);
        refreshButton.setDisable(matchUnavailable);
        possessionState.setOnRetry(matchUnavailable ? null : this::handleRefresh);
        currentSummary = null;
        hasSettledState = true;
        possessionState.showFailure(error);
    }

    private void renderRawPossession(Map<Integer, Double> rawPossession) {
        updateSubtitle();
        TeamPossessionSummary summary;
        try {
            summary = TeamPossessionSummary.fromApiResponse(rawPossession);
        } catch (IllegalArgumentException ex) {
            LOGGER.log(Level.ERROR, "Invalid team possession payload received by TeamPossessionController");
            currentSummary = null;
            hasSettledState = true;
            setDetailNote("");
            possessionState.showError(INVALID_DATA_MESSAGE);
            return;
        }
        applySummary(summary);
    }

    private void applySummary(TeamPossessionSummary summary) {
        currentSummary = summary;
        hasSettledState = true;
        updateDetailNote(summary);

        switch (summary.state()) {
            case EMPTY -> possessionState.showEmpty(EMPTY_MESSAGE);
            case ZERO_TOTAL -> possessionState.showEmpty(ZERO_POSSESSION_MESSAGE);
            case NO_COMPARABLE_TEAMS -> possessionState.showEmpty(NO_COMPARABLE_TEAMS_MESSAGE);
            case AVAILABLE -> {
                team1PercentageLabel.setText(summary.team1PercentageText());
                team2PercentageLabel.setText(summary.team2PercentageText());
                team1TimeLabel.setText(summary.team1DurationText());
                team2TimeLabel.setText(summary.team2DurationText());
                totalAttributedTimeLabel.setText(summary.totalAttributedDurationText());

                updateComparisonBar(summary);
                possessionBar.setAccessibleText(text("teamPossession.bar.accessible",
                        TEAM_1_NAME, team1PercentageLabel.getText(), team1TimeLabel.getText(),
                        TEAM_2_NAME, team2PercentageLabel.getText(), team2TimeLabel.getText(),
                        totalAttributedTimeLabel.getText()));
                possessionState.showContent();
                Scene scene = possessionState.getScene();
                if (scene != null && scene.getFocusOwner() == possessionState) {
                    possessionBar.requestFocus();
                }
            }
        }
    }

    private void updateComparisonBar(TeamPossessionSummary summary) {
        double team1PercentWidth = summary.team1Ratio() * 100.0;
        double team2PercentWidth = summary.team2Ratio() * 100.0;
        boolean hasTeam1 = summary.team1Seconds() > 0.0;
        boolean hasTeam2 = summary.team2Seconds() > 0.0;

        team1Column.setPercentWidth(team1PercentWidth);
        team2Column.setPercentWidth(team2PercentWidth);

        team1BarSegment.setVisible(hasTeam1);
        team1BarSegment.setManaged(hasTeam1);
        team2BarSegment.setVisible(hasTeam2);
        team2BarSegment.setManaged(hasTeam2);

        team1BarSegment.getStyleClass().removeAll(BAR_LEFT_CLASS, BAR_FULL_CLASS);
        team2BarSegment.getStyleClass().removeAll(BAR_RIGHT_CLASS, BAR_FULL_CLASS);

        if (hasTeam1 && hasTeam2) {
            team1BarSegment.getStyleClass().add(BAR_LEFT_CLASS);
            team2BarSegment.getStyleClass().add(BAR_RIGHT_CLASS);
        } else if (hasTeam1) {
            team1BarSegment.getStyleClass().add(BAR_FULL_CLASS);
        } else if (hasTeam2) {
            team2BarSegment.getStyleClass().add(BAR_FULL_CLASS);
        }
    }

    private void updateDetailNote(TeamPossessionSummary summary) {
        StringBuilder note = new StringBuilder();
        if (summary.isSingleTeamPossession()) {
            String team = summary.team1Seconds() > 0.0 ? TEAM_1_NAME : TEAM_2_NAME;
            note.append(text("teamPossession.singleTeam", team));
        } else if (summary.hasDurationRoundingDifference()) {
            note.append(text("teamPossession.roundingNote"));
        }

        if (!summary.unexpectedTeamIds().isEmpty()) {
            if (!note.isEmpty()) {
                note.append(' ');
            }
            note.append(text("teamPossession.ignoredTeams"));
        }

        setDetailNote(note.toString());
    }

    private void setDetailNote(String note) {
        detailNoteLabel.setText(note);
        detailNoteLabel.setVisible(!note.isEmpty());
        detailNoteLabel.setManaged(!note.isEmpty());
    }

    private void updateSubtitle() {
        String radius = controlRadius == null ? text("teamPossession.radius.default")
                : text("teamPossession.radius.custom", controlRadius.toString().replace('.', ','));
        subtitleLabel.setText(text("teamPossession.subtitle", radius));
    }

    private void showLoadingState() {
        refreshButton.setDisable(true);
        possessionState.showLoading(LOADING_MESSAGE, true);
    }

    private void showIdleState() {
        refreshButton.setDisable(false);
        setDetailNote("");
        // The shared view has four display states. Use its text-only loading layout for idle.
        possessionState.showLoading(IDLE_MESSAGE, false);
        unattributedNoteLabel.setText(DEFAULT_UNATTRIBUTED_NOTE);
    }
}
