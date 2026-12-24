package com.taticanalytics.frontend.calibration;

import static com.taticanalytics.frontend.text.UiText.text;

import java.io.IOException;
import java.util.List;
import javafx.concurrent.Task;
import javafx.geometry.Insets;
import javafx.scene.Scene;
import javafx.scene.canvas.Canvas;
import javafx.scene.control.*;
import javafx.scene.image.Image;
import javafx.scene.layout.*;
import javafx.scene.paint.Color;
import javafx.stage.FileChooser;
import javafx.stage.Stage;
import javafx.stage.Window;

public final class CalibrationEditor {
    private final PythonCalibrationService service;
    private final Stage stage = new Stage();
    private final Canvas canvas = new Canvas(840, 472);
    private final Label status = new Label();
    private final TextField frame = new TextField();
    private final ComboBox<String> landmarks = new ComboBox<>();
    private final Button preview = new Button(text("camera.preview"));
    private final Button save = new Button(text("camera.save"));
    private final Button reset = new Button(text("camera.reset"));
    private final Button load = new Button(text("camera.load"));
    private final VBox panel = new VBox(10);
    private CalibrationSession session;
    private Image raw;
    private double scale;
    private Thread worker;

    public static void open(Window owner) {
        var chooser = new FileChooser();
        chooser.setTitle(text("camera.video"));
        var video = chooser.showOpenDialog(owner);
        if (video == null) return;
        var prompt = new Alert(Alert.AlertType.CONFIRMATION, text("camera.prompt"),
                ButtonType.YES, ButtonType.NO, ButtonType.CANCEL);
        prompt.initOwner(owner);
        var choice = prompt.showAndWait().orElse(ButtonType.CANCEL);
        if (choice == ButtonType.CANCEL) return;
        chooser.setTitle(text("camera.report"));
        var report = choice == ButtonType.YES ? chooser.showOpenDialog(owner) : null;
        if (choice == ButtonType.YES && report == null) return;
        try {
            new CalibrationEditor(owner, new PythonCalibrationService(video.toPath(),
                    report == null ? null : report.toPath()));
        } catch (IOException ex) {
            new Alert(Alert.AlertType.ERROR, ex.getMessage()).showAndWait();
        }
    }

    private CalibrationEditor(Window owner, PythonCalibrationService service) {
        this.service = service;
        stage.initOwner(owner);
        stage.setTitle(text("camera.title"));
        frame.setPrefColumnCount(6);
        status.setWrapText(true);
        status.setMaxWidth(830);
        var hints = new Label(text("camera.help"));
        hints.setWrapText(true);
        hints.setMaxWidth(830);
        var controls = new HBox(8, frame, load, landmarks, reset, preview, save);
        panel.setPadding(new Insets(14));
        panel.getChildren().addAll(hints, controls, new StackPane(canvas), status);
        var scroll = new ScrollPane(panel);
        stage.setScene(new Scene(scroll, 900, 665));
        stage.setOnHidden(e -> {
            if (worker != null) worker.interrupt();
            else cleanup();
        });
        stage.show();
        load.setOnAction(e -> {
            try {
                int index = Integer.parseInt(frame.getText().strip());
                if (index < 1) throw new NumberFormatException();
                render(new CalibrationSession.Snapshot(index, List.of()));
            } catch (NumberFormatException ex) {
                status.setText(text("camera.badFrame"));
            }
        });
        reset.setOnAction(e -> { session.clear(); draw(raw); });
        preview.setOnAction(e -> render(session.snapshot()));
        save.setOnAction(e -> {
            var chooser = new FileChooser();
            chooser.setInitialFileName("camera_assisted.json");
            var file = chooser.showSaveDialog(stage);
            if (file == null) return;
            try {
                service.save(file.toPath());
                session.confirm();
                save.setDisable(true);
                status.setText(text("camera.saved") + " " + file);
            } catch (IOException ex) {
                status.setText(text("camera.newFile") + " " + ex.getMessage());
            }
        });
        canvas.setOnMouseClicked(e -> {
            if (session == null || landmarks.getValue() == null) return;
            session.mark(new CalibrationSession.Point(landmarks.getValue().split(" ")[0],
                    e.getX() / scale, e.getY() / scale));
            draw(raw);
            landmarks.getSelectionModel().selectNext();
        });
        render(new CalibrationSession.Snapshot(0, List.of()));
    }

    private void draw(Image image) {
        var g = canvas.getGraphicsContext2D();
        g.drawImage(image, 0, 0, canvas.getWidth(), canvas.getHeight());
        g.setFill(Color.CYAN);
        for (var p : session.snapshot().points()) {
            g.fillOval(p.x()*scale-4, p.y()*scale-4, 8, 8);
            g.fillText(p.name(), p.x()*scale+6, p.y()*scale);
        }
        preview.setDisable(session.status() != CalibrationSession.Status.READY);
        save.setDisable(session.status() != CalibrationSession.Status.PREVIEW);
        status.setText(text("camera.count", session.snapshot().frame(), session.snapshot().points().size()));
    }

    private void render(CalibrationSession.Snapshot request) {
        panel.setDisable(true);
        status.setText(text("camera.wait"));
        Task<PythonCalibrationService.Response> task = new Task<>() {
            @Override protected PythonCalibrationService.Response call() throws Exception {
                return service.render(request);
            }
        };
        task.setOnSucceeded(e -> {
            worker = null;
            if (!stage.isShowing()) { cleanup(); return; }
            panel.setDisable(false);
            var info = task.getValue();
            Image image = new Image(service.image().toUri().toString());
            if (request.points().isEmpty()) {
                raw = image;
                reset.setDisable(false);
                scale = Math.min(840 / image.getWidth(), 472 / image.getHeight());
                canvas.setWidth(image.getWidth()*scale);
                canvas.setHeight(image.getHeight()*scale);
                session = new CalibrationSession(info.frame(), (int)image.getWidth(), (int)image.getHeight());
                frame.setText(String.valueOf(info.frame()));
                landmarks.getItems().clear();
                info.landmarks().forEach((key, xy) -> landmarks.getItems().add(key+" ("+xy[0]+", "+xy[1]+")"));
                landmarks.getSelectionModel().selectFirst();
            } else {
                session.preview(request);
            }
            draw(image);
            String detail = !request.points().isEmpty() ? text("camera.review") :
                    info.missing() ? text("camera.missing") : text("camera.available");
            status.setText(text("camera.frame", info.frame(), info.count(), detail));
        });
        task.setOnFailed(e -> {
            worker = null;
            if (!stage.isShowing()) { cleanup(); return; }
            panel.setDisable(false);
            status.setText(task.getException().getMessage());
            if (session == null) {
                preview.setDisable(true);
                reset.setDisable(true);
                save.setDisable(true);
            }
        });
        worker = new Thread(task, "calibration-editor");
        worker.setDaemon(true);
        worker.start();
    }

    private void cleanup() {
        try { service.close(); }
        catch (IOException ex) { System.getLogger(getClass().getName()).log(System.Logger.Level.WARNING, ex); }
    }
}
