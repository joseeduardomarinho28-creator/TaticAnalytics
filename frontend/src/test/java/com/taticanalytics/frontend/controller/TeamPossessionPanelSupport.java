package com.taticanalytics.frontend.controller;

import com.taticanalytics.frontend.text.UiText;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStreamReader;
import java.net.InetSocketAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.Callable;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;

import com.taticanalytics.frontend.client.AnalyticsApiConfig;
import com.taticanalytics.frontend.component.DataStateView;
import com.taticanalytics.frontend.concurrent.ApiTasks;

import javafx.application.Platform;
import javafx.fxml.FXMLLoader;
import javafx.scene.Parent;
import javafx.scene.Scene;
import javafx.scene.control.Button;
import javafx.scene.control.Label;
import javafx.scene.control.ProgressIndicator;
import javafx.scene.layout.GridPane;
import javafx.scene.layout.Region;
import javafx.stage.Stage;
import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;

/** JavaFX lifecycle, loopback HTTP and panel lookups shared by the team possession window scenarios. */
abstract class TeamPossessionPanelSupport {
    static final String BASE_URL = AnalyticsApiConfig.BASE_URL_PROPERTY;
    static final String REQUEST_TIMEOUT = AnalyticsApiConfig.REQUEST_TIMEOUT_PROPERTY;
    static final int SOCKET_WAIT_MS = 5000;

    private String previousBaseUrl;
    private String previousTimeout;
    Stage stage;

    @BeforeAll
    static void startJavaFx() throws Exception {
        CountDownLatch started = new CountDownLatch(1);
        Platform.startup(() -> {
            Platform.setImplicitExit(false);
            started.countDown();
        });
        assertTrue(started.await(5, TimeUnit.SECONDS), "JavaFX runtime should start");
    }

    @AfterAll
    static void stopJavaFx() throws Exception {
        onFx(() -> {
            ApiTasks.shutdown();
            Platform.exit();
            return null;
        });
    }

    @BeforeEach
    void setUp() throws Exception {
        previousBaseUrl = System.getProperty(BASE_URL);
        previousTimeout = System.getProperty(REQUEST_TIMEOUT);
        System.setProperty(REQUEST_TIMEOUT, "30000");
        stage = onFx(Stage::new);
    }

    @AfterEach
    void tearDown() throws Exception {
        try {
            if (stage != null) {
                onFx(() -> {
                    stage.close();
                    return null;
                });
            }
        } finally {
            restoreProperty(BASE_URL, previousBaseUrl);
            restoreProperty(REQUEST_TIMEOUT, previousTimeout);
        }
    }

    LoadedPanel showPanel(boolean autoLoadOnShow) throws Exception {
        LoadedPanel loaded = loadEmbeddedPanel(autoLoadOnShow);
        onFx(() -> {
            stage.setScene(new Scene(loaded.root(), 540.0, 340.0));
            stage.show();
            return null;
        });
        return loaded;
    }

    LoadedPanel loadEmbeddedPanel(boolean autoLoadOnShow) throws Exception {
        return onFx(() -> {
            FXMLLoader loader = new FXMLLoader(
                    TeamPossessionController.class.getResource(TeamPossessionController.FXML_PATH), UiText.resources());
            Parent root = loader.load();
            TeamPossessionController controller = loader.getController();
            controller.setAutoLoadOnShow(autoLoadOnShow);
            return new LoadedPanel(root, controller);
        });
    }

    static ServerSocket bindLoopbackServer() throws IOException {
        ServerSocket server = new ServerSocket();
        server.bind(new InetSocketAddress("127.0.0.1", 0));
        server.setSoTimeout(SOCKET_WAIT_MS);
        return server;
    }

    static void respond(ServerSocket server, String expectedPath, String status, String json) throws IOException {
        try (Socket connection = server.accept()) {
            readRequest(connection, expectedPath);
            writeJsonResponse(connection, status, json);
        }
    }

    static BufferedReader readRequest(Socket connection, String expectedPath) throws IOException {
        connection.setSoTimeout(SOCKET_WAIT_MS);
        BufferedReader reader = new BufferedReader(
                new InputStreamReader(connection.getInputStream(), StandardCharsets.US_ASCII));
        assertEquals("GET " + expectedPath + " HTTP/1.1", reader.readLine());
        String header;
        do {
            header = reader.readLine();
            assertNotNull(header, "Client should send complete HTTP headers");
        } while (!header.isEmpty());
        return reader;
    }

    static void writeJsonResponse(Socket connection, String status, String json) throws IOException {
        byte[] body = json.getBytes(StandardCharsets.UTF_8);
        String headers = "HTTP/1.1 " + status + "\r\nContent-Type: application/json\r\nContent-Length: "
                + body.length + "\r\nConnection: close\r\n\r\n";
        connection.getOutputStream().write(headers.getBytes(StandardCharsets.US_ASCII));
        connection.getOutputStream().write(body);
    }

    static CountDownLatch observeText(Label label, String expected) throws Exception {
        return onFx(() -> {
            CountDownLatch changed = new CountDownLatch(1);
            if (expected.equals(label.getText())) {
                changed.countDown();
            } else {
                label.textProperty().addListener((obs, oldValue, newValue) -> {
                    if (expected.equals(newValue)) {
                        changed.countDown();
                    }
                });
            }
            return changed;
        });
    }

    static CountDownLatch observeVisibility(Parent node, boolean expected) {
        CountDownLatch changed = new CountDownLatch(1);
        if (node.isVisible() == expected) {
            changed.countDown();
        } else {
            node.visibleProperty().addListener((obs, oldValue, newValue) -> {
                if (newValue == expected) {
                    changed.countDown();
                }
            });
        }
        return changed;
    }

    static <T> T onFx(Callable<T> action) throws Exception {
        if (Platform.isFxApplicationThread()) {
            return action.call();
        }
        FutureTask<T> task = new FutureTask<>(action);
        Platform.runLater(task);
        return task.get(5, TimeUnit.SECONDS);
    }

    static void usePort(int port) {
        System.setProperty(BASE_URL, "http://127.0.0.1:" + port);
    }

    private static void restoreProperty(String property, String previousValue) {
        if (previousValue == null) {
            System.clearProperty(property);
        } else {
            System.setProperty(property, previousValue);
        }
    }

    record LoadedPanel(Parent root, TeamPossessionController controller) {
        Button refreshButton() {
            return (Button) root.lookup("#refreshButton");
        }

        Label subtitleLabel() {
            return (Label) root.lookup("#subtitleLabel");
        }

        DataStateView possessionState() {
            return (DataStateView) root.lookup("#possessionState");
        }

        ProgressIndicator loadingIndicator() {
            return (ProgressIndicator) possessionState().lookup(".data-state-indicator");
        }

        Label statusLabel() {
            return (Label) possessionState().lookup(".data-state-message");
        }

        Button retryButton() {
            return (Button) possessionState().lookup(".data-state-retry");
        }

        Parent comparisonContainer() {
            return (Parent) root.lookup("#comparisonContainer");
        }

        Label team1PercentageLabel() {
            return (Label) root.lookup("#team1PercentageLabel");
        }

        Label team2PercentageLabel() {
            return (Label) root.lookup("#team2PercentageLabel");
        }

        Label team1TimeLabel() {
            return (Label) root.lookup("#team1TimeLabel");
        }

        Label team2TimeLabel() {
            return (Label) root.lookup("#team2TimeLabel");
        }

        Label totalAttributedTimeLabel() {
            return (Label) root.lookup("#totalAttributedTimeLabel");
        }

        GridPane possessionBar() {
            return (GridPane) root.lookup("#possessionBar");
        }

        Region team1BarSegment() {
            return (Region) root.lookup("#team1BarSegment");
        }

        Region team2BarSegment() {
            return (Region) root.lookup("#team2BarSegment");
        }

        Label detailNoteLabel() {
            return (Label) root.lookup("#detailNoteLabel");
        }

        Label unattributedNoteLabel() {
            return (Label) root.lookup("#unattributedNoteLabel");
        }
    }
}
