package com.taticanalytics.frontend.component;

import static com.taticanalytics.frontend.text.UiText.text;

import com.taticanalytics.frontend.model.RadarTrack;
import javafx.animation.AnimationTimer;
import javafx.concurrent.Task;
import javafx.geometry.Insets;
import javafx.scene.Scene;
import javafx.scene.control.*;
import javafx.scene.layout.*;
import javafx.scene.paint.Color;
import javafx.scene.shape.Circle;
import javafx.scene.text.Text;
import javafx.stage.FileChooser;
import javafx.stage.Stage;
import javafx.stage.Window;

public final class TrackingRadar {
    private TrackingRadar() {}

    public static void open(Window owner) {
        var chooser = new FileChooser();
        chooser.setTitle(text("radar.open"));
        var file = chooser.showOpenDialog(owner);
        if (file == null) return;
        Task<RadarTrack> task = new Task<>() {
            @Override protected RadarTrack call() throws Exception {
                return RadarTrack.load(file.toPath());
            }
        };
        task.setOnSucceeded(e -> {
            if (owner.isShowing()) show(owner, task.getValue());
        });
        task.setOnFailed(e -> new Alert(Alert.AlertType.ERROR,
                text("radar.error") + " " + task.getException().getMessage()).showAndWait());
        var thread = new Thread(task, "tracking-radar");
        thread.setDaemon(true);
        thread.start();
    }

    private static void show(Window owner, RadarTrack track) {
        var pitch = new FieldCanvas();
        var overlay = new Pane();
        overlay.setMouseTransparent(true);
        var field = new StackPane(pitch, overlay);
        var position = new Slider(1, track.frames().size(), 1);
        position.setBlockIncrement(1);
        var label = new Label();
        var play = new ToggleButton(text("radar.play"));
        var controls = new HBox(12, play, position, label);
        HBox.setHgrow(position, Priority.ALWAYS);
        var panel = new VBox(10, field, controls, new Label(text("radar.legend")));
        panel.setPadding(new Insets(12));
        VBox.setVgrow(field, Priority.ALWAYS);
        Runnable draw = () -> {
            int i = (int) Math.round(position.getValue());
            var frame = track.frames().get(i - 1);
            String source = frame.source() == null ? text("camera.missing") :
                    "unknown".equals(frame.source()) ? text("radar.unknown") : frame.source();
            label.setText(text("camera.frame", i, track.frames().size(), source));
            overlay.getChildren().clear();
            pitch.fieldTransform().ifPresent(transform -> {
                for (var point : frame.markers()) {
                    var p = transform.fromTracking(point.x(), point.y());
                    boolean ball = "ball".equals(point.type());
                    Color color = ball ? Color.WHITE : !"player".equals(point.type()) ? Color.GOLD :
                            point.team() == 1 ? Color.DODGERBLUE : point.team() == 2 ? Color.TOMATO : Color.SILVER;
                    var marker = new Circle(p.getX(), p.getY(), ball ? 4 : 6, color);
                    marker.setStroke(Color.BLACK);
                    overlay.getChildren().add(marker);
                    if (!ball) {
                        var id = new Text(p.getX()+6, p.getY()-5, Integer.toString(point.id()));
                        id.setFill(Color.WHITE);
                        overlay.getChildren().add(id);
                    }
                }
            });
        };
        position.valueProperty().addListener(o -> draw.run());
        pitch.widthProperty().addListener(o -> draw.run());
        pitch.heightProperty().addListener(o -> draw.run());
        var clock = new AnimationTimer() {
            private long last;
            @Override public void start() {
                last = 0;
                super.start();
            }
            @Override public void handle(long now) {
                if (last != 0 && !position.isValueChanging()) {
                    position.setValue(position.getValue() + (now-last)*track.fps()/1e9);
                    if (position.getValue() >= position.getMax()) play.setSelected(false);
                }
                last = now;
            }
        };
        play.selectedProperty().addListener((o, old, running) -> {
            if (running) {
                if (position.getValue() >= position.getMax()) position.setValue(1);
                clock.start();
            } else clock.stop();
        });
        var stage = new Stage();
        stage.initOwner(owner);
        stage.setTitle(text("radar.title"));
        stage.setScene(new Scene(panel, 870, 610));
        stage.setOnHidden(e -> clock.stop());
        stage.show();
        draw.run();
    }
}
