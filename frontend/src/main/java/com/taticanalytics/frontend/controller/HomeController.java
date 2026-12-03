package com.taticanalytics.frontend.controller;

import javafx.fxml.FXML;
import javafx.scene.control.Label;

public class HomeController {
    @FXML
    private Label statusLabel;

    @FXML
    private void handleTestAction() {
        statusLabel.setText("Botão acionado pelo controller.");
    }
}
