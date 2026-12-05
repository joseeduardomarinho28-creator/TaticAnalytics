package com.taticanalytics.frontend.component;

import java.text.DecimalFormat;
import java.text.DecimalFormatSymbols;
import java.text.NumberFormat;
import java.util.Locale;
import java.util.Objects;
import java.util.stream.IntStream;

import com.taticanalytics.frontend.client.AnalyticsApiClient;
import com.taticanalytics.frontend.client.ApiErrorTranslator;
import com.taticanalytics.frontend.concurrent.ApiTasks;

import javafx.collections.FXCollections;
import javafx.concurrent.Task;
import javafx.geometry.Pos;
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

/** A responsive football pitch with the selected player's heatmap and grid resolution controls. */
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
    private final VBox legend = createLegend();

    private Integer playerId;
    private Task<HeatmapLayer> pending;
    private long requestVersion;

    /**
     * Creates the view using the caller's analytics client. Create and use this control on the
     * JavaFX Application Thread.
     */
    public PlayerHeatmapView(AnalyticsApiClient client) {
        this.client = Objects.requireNonNull(client, "client");
        field.setId("heatmapField");
        status.setId("heatmapStatus");
        status.setWrapText(true);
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
    }

    /**
     * Loads a player with the current grid resolution. Pass {@code null} to clear the selection
     * and cancel pending work, for example when leaving the view.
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
        legend.setVisible(false);

        if (playerId == null) {
            status.setText(NO_PLAYER);
            refresh.setDisable(true);
            return;
        }
        int id = playerId;
        int requestedRows = rows.getValue();
        int requestedCols = cols.getValue();
        status.setText("Carregando o mapa de calor do jogador " + id + "…");
        refresh.setDisable(true);
        pending = ApiTasks.submit(() -> {
            var grid = client.getPlayerHeatmap(id, requestedRows, requestedCols, null, null);
            if (grid.getRows() != requestedRows || grid.getCols() != requestedCols) {
                throw new IllegalStateException("Heatmap grid dimensions do not match the request.");
            }
            return new HeatmapLayer(grid);
        }, layer -> {
            if (complete(version)) {
                field.setHeatmap(layer);
                if (layer.maxSeconds() > 0) {
                    maximum.setText(formatSeconds(layer.maxSeconds()));
                    legend.setVisible(true);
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

    private VBox createLegend() {
        Region scale = new Region();
        scale.setMinHeight(10);
        scale.setBackground(new Background(
                new BackgroundFill(FieldCanvas.GRASS, null, null),
                new BackgroundFill(new LinearGradient(0, 0, 1, 0, true, CycleMethod.NO_CYCLE,
                        new Stop(0, HeatmapLayer.color(0)), new Stop(1, HeatmapLayer.color(1))), null, null)));
        HBox.setHgrow(scale, Priority.ALWAYS);

        HBox range = new HBox(8, new Label("0 s"), scale, maximum);
        range.setAlignment(Pos.CENTER_LEFT);
        VBox box = new VBox(4, new Label("Tempo acumulado por célula"), range);
        box.setId("heatmapLegend");
        maximum.setId("heatmapMaximum");
        box.managedProperty().bind(box.visibleProperty());
        box.setVisible(false);
        return box;
    }

    private static String formatSeconds(double seconds) {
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
