package com.taticanalytics.frontend.component;

import com.taticanalytics.frontend.text.UiText;
import static com.taticanalytics.frontend.text.UiText.text;

import java.io.IOException;
import java.io.UncheckedIOException;
import java.text.DecimalFormat;
import java.text.DecimalFormatSymbols;
import java.text.NumberFormat;
import java.util.Locale;
import java.util.Objects;
import java.util.function.Supplier;

import com.taticanalytics.frontend.client.AnalyticsApiClient;
import com.taticanalytics.frontend.client.ApiClientException;
import com.taticanalytics.frontend.client.ApiErrorTranslator;
import com.taticanalytics.frontend.concurrent.ApiTasks;
import com.taticanalytics.frontend.model.HeatmapGrid;
import com.taticanalytics.frontend.text.UiText;

import javafx.beans.binding.Bindings;
import javafx.beans.property.BooleanProperty;
import javafx.beans.property.SimpleBooleanProperty;
import javafx.beans.value.ObservableValue;
import javafx.concurrent.Task;
import javafx.fxml.FXML;
import javafx.fxml.FXMLLoader;
import javafx.scene.Node;
import javafx.scene.Scene;
import javafx.scene.control.Label;
import javafx.scene.control.ToggleButton;
import javafx.scene.control.ToggleGroup;
import javafx.scene.layout.Background;
import javafx.scene.layout.BackgroundFill;
import javafx.scene.layout.Region;
import javafx.scene.layout.VBox;
import javafx.scene.paint.CycleMethod;
import javafx.scene.paint.LinearGradient;
import javafx.scene.paint.Stop;
import javafx.stage.Window;

/**
 * A responsive football pitch with the selected player's heatmap and map detail level controls.
 *
 * <p>Create it from code on the JavaFX Application Thread, add it to a layout (it has no padding of
 * its own) and select a player:
 *
 * <pre>{@code
 * PlayerHeatmapView heatmap = new PlayerHeatmapView(client);
 * container.getChildren().add(heatmap);
 * heatmap.setPlayerId(7);
 * }</pre>
 *
 * <p>Requests only run while the view belongs to a scene in a showing window. Detaching the view,
 * replacing the scene root or closing the window cancels the pending request and discards its
 * result; the host does not need to clear the selection. When the view is shown again, an
 * interrupted or deferred load starts over with the current player and detail level. A load that
 * had already finished is kept without a new request.
 *
 * <p>The window tests are opt-in and need a JavaFX-capable desktop. From the repository root:
 * {@code mvn -f frontend/pom.xml "-Dtest=PlayerHeatmapViewIT" test}. Add
 * {@code "-Dheatmap.test.backend.url=http://127.0.0.1:<port>"} to also run the test against a local
 * Java core serving the sample data. Add {@code "-Dheatmap.test.evidence.dir=<temporary folder>"}
 * to save snapshots from the loopback test.
 */
public final class PlayerHeatmapView extends VBox {
    /** Preset grid resolutions exposed as understandable detail levels. */
    public enum DetailLevel {
        ZONES(4, 6),
        MEDIUM(10, 15),
        DETAILED(20, 30);

        private final int rows;
        private final int cols;

        DetailLevel(int rows, int cols) {
            this.rows = rows;
            this.cols = cols;
        }

        public int rows() {
            return rows;
        }

        public int cols() {
            return cols;
        }
    }

    @FXML
    private FieldCanvas field;
    @FXML
    private ToggleButton detailZones;
    @FXML
    private ToggleButton detailMedium;
    @FXML
    private ToggleButton detailDetailed;
    @FXML
    private Label status;
    @FXML
    private DataStateView dataState;
    @FXML
    private VBox legend;
    @FXML
    private Region scale;
    @FXML
    private Label maximum;

    private final ToggleGroup detailGroup = new ToggleGroup();
    private Supplier<AnalyticsApiClient> client;
    private final BooleanProperty hasScale = new SimpleBooleanProperty();
    private final ObservableValue<Boolean> showing = sceneProperty()
            .flatMap(Scene::windowProperty)
            .flatMap(Window::showingProperty)
            .orElse(false);

    private DetailLevel detailLevel = DetailLevel.MEDIUM;
    private Integer playerId;
    private Task<HeatmapLayer> pending;
    private long requestVersion;
    private boolean deferred;

    /** Creates the view for FXML. Supply the client before selecting a player. */
    public PlayerHeatmapView() {
        FXMLLoader loader = new FXMLLoader(PlayerHeatmapView.class.getResource("/fxml/player-heatmap.fxml"),
                UiText.resources());
        loader.setRoot(this);
        loader.setController(this);
        try {
            loader.load();
        } catch (IOException error) {
            throw new UncheckedIOException("Could not load the player heatmap view.", error);
        }
    }

    /**
     * Creates the view using the caller's analytics client. Create and use this control on the
     * JavaFX Application Thread.
     */
    public PlayerHeatmapView(AnalyticsApiClient client) {
        this();
        Objects.requireNonNull(client, "client");
        setApiClient(() -> client);
    }

    /** Supplies the client on the request thread, so configuration failures use the panel state. */
    public void setApiClient(Supplier<AnalyticsApiClient> client) {
        this.client = Objects.requireNonNull(client, "client");
    }

    public DetailLevel getDetailLevel() {
        return detailLevel;
    }

    /** Selects a detail level and reloads immediately when it changes. */
    public void setDetailLevel(DetailLevel level) {
        Objects.requireNonNull(level, "level");
        detailGroup.selectToggle(toggleFor(level));
    }

    public DetailLevel detailLevel() {
        return detailLevel;
    }

    @FXML
    private void initialize() {
        configureDetailToggle(detailZones, DetailLevel.ZONES);
        configureDetailToggle(detailMedium, DetailLevel.MEDIUM);
        configureDetailToggle(detailDetailed, DetailLevel.DETAILED);
        detailGroup.selectToggle(detailMedium);
        detailGroup.selectedToggleProperty().addListener((observable, previous, selected) -> {
            if (selected == null) {
                if (previous != null) {
                    detailGroup.selectToggle(previous);
                }
                return;
            }
            DetailLevel next = (DetailLevel) selected.getUserData();
            if (next != null && next != detailLevel) {
                detailLevel = next;
                reload();
            }
        });

        dataState.showEmpty(text("heatmap.noPlayer"));
        status.visibleProperty().bind(dataState.stateProperty().isEqualTo(DataStateView.State.CONTENT));

        scale.setBackground(new Background(
                new BackgroundFill(FieldCanvas.GRASS, null, null),
                new BackgroundFill(new LinearGradient(0, 0, 1, 0, true, CycleMethod.NO_CYCLE,
                        new Stop(0, HeatmapLayer.color(0)), new Stop(1, HeatmapLayer.color(1))), null, null)));
        // The legend keeps its space while hidden so that loading does not resize the pitch.
        legend.visibleProperty().bind(Bindings.createBooleanBinding(
                () -> hasScale.get() && field.fieldTransform().isPresent(),
                hasScale, field.widthProperty(), field.heightProperty(), field.insetsProperty()));
        showing.addListener((observable, wasShowing, isShowing) -> {
            if (isShowing ? deferred : pending != null) {
                reload();
            }
        });
    }

    /**
     * Selects a player and loads them with the current detail level, immediately if the view is
     * showing or else when it is next shown. Pass {@code null} to clear the selection and cancel
     * pending work. Selecting the current player again does nothing.
     */
    public void setPlayerId(Integer playerId) {
        if (!Objects.equals(this.playerId, playerId)) {
            this.playerId = playerId;
            reload();
        }
    }

    private void reload() {
        // A completed task may still have a callback queued when its replacement starts.
        long version = ++requestVersion;
        if (pending != null) {
            pending.cancel();
            pending = null;
        }
        field.setHeatmap(null);
        hasScale.set(false);
        deferred = false;
        setDetailControlsDisabled(false);

        if (playerId == null) {
            dataState.showEmpty(text("heatmap.noPlayer"));
            return;
        }
        int id = playerId;
        if (!showing.getValue()) {
            deferred = true;
            dataState.showLoading(
                    text("heatmap.pendingDisplay", id), false);
            return;
        }
        int requestedRows = detailLevel.rows();
        int requestedCols = detailLevel.cols();
        dataState.showLoading(text("heatmap.loading", id), true);
        Supplier<AnalyticsApiClient> requestedClient = client;
        pending = ApiTasks.submit(() -> {
            var grid = requestedClient.get().getPlayerHeatmap(id, requestedRows, requestedCols, null, null);
            validate(grid, requestedRows, requestedCols);
            return new HeatmapLayer(grid);
        }, layer -> {
            if (complete(version)) {
                if (layer.maxSeconds() > 0) {
                    field.setHeatmap(layer);
                    maximum.setText(formatSeconds(layer.maxSeconds()));
                    hasScale.set(true);
                    status.setText(text("heatmap.loaded", id));
                    dataState.showContent();
                } else {
                    dataState.showEmpty(text("heatmap.empty", id));
                }
            }
        }, error -> {
            if (complete(version)) {
                boolean matchUnavailable = ApiErrorTranslator.isUnavailableMatch(error);
                dataState.setOnRetry(matchUnavailable ? null : this::reload);
                dataState.showFailure(error);
                if (matchUnavailable) {
                    retainFocusFromDetailControls();
                    setDetailControlsDisabled(true);
                }
            }
        });
    }

    private boolean complete(long version) {
        if (version != requestVersion) {
            return false;
        }
        pending = null;
        return true;
    }

    private void configureDetailToggle(ToggleButton button, DetailLevel level) {
        button.setToggleGroup(detailGroup);
        button.setUserData(level);
    }

    private ToggleButton toggleFor(DetailLevel level) {
        return switch (level) {
            case ZONES -> detailZones;
            case MEDIUM -> detailMedium;
            case DETAILED -> detailDetailed;
        };
    }

    private void setDetailControlsDisabled(boolean disabled) {
        detailZones.setDisable(disabled);
        detailMedium.setDisable(disabled);
        detailDetailed.setDisable(disabled);
    }

    private void retainFocusFromDetailControls() {
        Scene scene = getScene();
        if (scene == null) {
            return;
        }
        Node owner = scene.getFocusOwner();
        if (owner == detailZones || owner == detailMedium || owner == detailDetailed) {
            dataState.requestFocus();
        }
    }

    /** Rejects well-formed JSON that cannot be the answer to this request. */
    private static void validate(HeatmapGrid grid, int requestedRows, int requestedCols) {
        if (grid.getRows() != requestedRows || grid.getCols() != requestedCols) {
            throw invalidResponse("Heatmap grid dimensions do not match the request.");
        }
        for (double[] row : grid.getGrid()) {
            for (double seconds : row) {
                if (seconds < 0) {
                    throw invalidResponse("Heatmap cell time is negative.");
                }
            }
        }
    }

    private static ApiClientException invalidResponse(String detail) {
        return ApiClientException.deserializationError(null, null, detail, null);
    }

    static String formatSeconds(double seconds) {
        Locale locale = UiText.locale();
        NumberFormat format = NumberFormat.getNumberInstance(locale);
        if (seconds < 0.001 || seconds >= 1_000_000) {
            format = new DecimalFormat("0.##E0", DecimalFormatSymbols.getInstance(locale));
        }
        return format.format(seconds) + " s";
    }
}
