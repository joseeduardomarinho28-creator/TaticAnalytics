package com.taticanalytics.frontend.component;

import java.text.DecimalFormat;
import java.text.DecimalFormatSymbols;
import java.text.NumberFormat;
import java.util.Locale;
import java.util.Objects;
import java.util.stream.IntStream;

import com.taticanalytics.frontend.client.AnalyticsApiClient;
import com.taticanalytics.frontend.client.ApiClientException;
import com.taticanalytics.frontend.client.ApiErrorTranslator;
import com.taticanalytics.frontend.concurrent.ApiTasks;
import com.taticanalytics.frontend.model.HeatmapGrid;

import javafx.beans.binding.Bindings;
import javafx.beans.property.BooleanProperty;
import javafx.beans.property.SimpleBooleanProperty;
import javafx.beans.value.ObservableValue;
import javafx.collections.FXCollections;
import javafx.concurrent.Task;
import javafx.geometry.Pos;
import javafx.scene.Scene;
import javafx.scene.control.Button;
import javafx.scene.control.ComboBox;
import javafx.scene.control.Label;
import javafx.scene.layout.Background;
import javafx.scene.layout.BackgroundFill;
import javafx.scene.layout.FlowPane;
import javafx.scene.layout.HBox;
import javafx.scene.layout.Priority;
import javafx.scene.layout.Region;
import javafx.scene.layout.VBox;
import javafx.scene.paint.CycleMethod;
import javafx.scene.paint.LinearGradient;
import javafx.scene.paint.Stop;
import javafx.stage.Window;

/**
 * A responsive football pitch with the selected player's heatmap and grid resolution controls.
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
 * interrupted or deferred load starts over with the current player and resolution. A load that had
 * already finished is kept without a new request.
 *
 * <p>The window tests are opt-in and need a JavaFX-capable desktop. From the repository root:
 * {@code mvn -f frontend/pom.xml "-Dtest=PlayerHeatmapViewIT" test}. Add
 * {@code "-Dheatmap.test.backend.url=http://127.0.0.1:<port>"} to also run the test against a local
 * Java core serving the sample data.
 */
public final class PlayerHeatmapView extends VBox {
    private static final int MAX_GRID_SIZE = 100;
    private static final Locale PORTUGUESE = Locale.forLanguageTag("pt-BR");
    private static final String NO_PLAYER = "Selecione um jogador para ver o mapa de calor.";

    private final AnalyticsApiClient client;
    private final FieldCanvas field = new FieldCanvas();
    private final ComboBox<Integer> rows = gridSizeControl("heatmapRows", 10);
    private final ComboBox<Integer> cols = gridSizeControl("heatmapCols", 15);
    private final Button refresh = new Button("Atualizar");
    private final Label status = new Label(NO_PLAYER);
    private final Label maximum = new Label();
    private final BooleanProperty hasScale = new SimpleBooleanProperty();
    private final VBox legend = createLegend();
    private final ObservableValue<Boolean> showing = sceneProperty()
            .flatMap(Scene::windowProperty)
            .flatMap(Window::showingProperty)
            .orElse(false);

    private Integer playerId;
    private Task<HeatmapLayer> pending;
    private long requestVersion;
    private boolean deferred;

    /**
     * Creates the view using the caller's analytics client. Create and use this control on the
     * JavaFX Application Thread.
     */
    public PlayerHeatmapView(AnalyticsApiClient client) {
        this.client = Objects.requireNonNull(client, "client");
        field.setId("heatmapField");
        status.setId("heatmapStatus");
        status.setWrapText(true);
        status.setMinHeight(Region.USE_PREF_SIZE);
        refresh.setId("heatmapRefresh");
        refresh.setDisable(true);
        refresh.setOnAction(event -> reload());
        rows.valueProperty().addListener((observable, previous, current) -> reload());
        cols.valueProperty().addListener((observable, previous, current) -> reload());

        FlowPane controls = new FlowPane(12, 6,
                labeledControl("Linhas", rows), labeledControl("Colunas", cols), refresh);
        controls.setAlignment(Pos.CENTER_LEFT);
        setSpacing(8);
        getChildren().addAll(controls, field, legend, status);
        VBox.setVgrow(field, Priority.ALWAYS);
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
     * Selects a player and loads them with the current grid resolution, immediately if the view is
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

        if (playerId == null) {
            status.setText(NO_PLAYER);
            refresh.setDisable(true);
            return;
        }
        int id = playerId;
        if (!showing.getValue()) {
            deferred = true;
            status.setText("O mapa de calor do jogador " + id + " será carregado quando a tela for exibida.");
            refresh.setDisable(true);
            return;
        }
        int requestedRows = rows.getValue();
        int requestedCols = cols.getValue();
        status.setText("Carregando o mapa de calor do jogador " + id + "…");
        refresh.setDisable(true);
        pending = ApiTasks.submit(() -> {
            var grid = client.getPlayerHeatmap(id, requestedRows, requestedCols, null, null);
            validate(grid, requestedRows, requestedCols);
            return new HeatmapLayer(grid);
        }, layer -> {
            if (complete(version)) {
                field.setHeatmap(layer);
                if (layer.maxSeconds() > 0) {
                    maximum.setText(formatSeconds(layer.maxSeconds()));
                    hasScale.set(true);
                    status.setText("Mapa de calor do jogador " + id + ".");
                } else {
                    status.setText("Sem tempo registrado no campo para o jogador " + id + ".");
                }
            }
        }, error -> {
            if (complete(version)) {
                status.setText(ApiErrorTranslator.report(error));
            }
        });
    }

    private boolean complete(long version) {
        if (version != requestVersion) {
            return false;
        }
        pending = null;
        refresh.setDisable(false);
        return true;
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

    private VBox createLegend() {
        Region scale = new Region();
        scale.setMinHeight(10);
        scale.setBackground(new Background(
                new BackgroundFill(FieldCanvas.GRASS, null, null),
                new BackgroundFill(new LinearGradient(0, 0, 1, 0, true, CycleMethod.NO_CYCLE,
                        new Stop(0, HeatmapLayer.color(0)), new Stop(1, HeatmapLayer.color(1))), null, null)));
        HBox.setHgrow(scale, Priority.ALWAYS);

        Label minimum = new Label(">0 s");
        minimum.setMinWidth(Region.USE_PREF_SIZE);
        maximum.setMinWidth(Region.USE_PREF_SIZE);
        maximum.setId("heatmapMaximum");
        HBox range = new HBox(8, minimum, scale, maximum);
        range.setAlignment(Pos.CENTER_LEFT);
        Label title = new Label("Tempo acumulado por célula (sem cor: 0 s)");
        title.setWrapText(true);
        title.setMinHeight(Region.USE_PREF_SIZE);
        VBox box = new VBox(4, title, range);
        box.setId("heatmapLegend");
        return box;
    }

    static String formatSeconds(double seconds) {
        NumberFormat format = NumberFormat.getNumberInstance(PORTUGUESE);
        if (seconds < 0.001 || seconds >= 1_000_000) {
            format = new DecimalFormat("0.##E0", DecimalFormatSymbols.getInstance(PORTUGUESE));
        }
        return format.format(seconds) + " s";
    }

    private static ComboBox<Integer> gridSizeControl(String id, int initialValue) {
        ComboBox<Integer> control = new ComboBox<>(FXCollections.observableArrayList(
                IntStream.rangeClosed(1, MAX_GRID_SIZE).boxed().toList()));
        control.setId(id);
        control.setValue(initialValue);
        return control;
    }

    private static HBox labeledControl(String text, ComboBox<Integer> control) {
        Label label = new Label(text);
        label.setLabelFor(control);
        HBox pair = new HBox(6, label, control);
        pair.setAlignment(Pos.CENTER_LEFT);
        return pair;
    }
}
