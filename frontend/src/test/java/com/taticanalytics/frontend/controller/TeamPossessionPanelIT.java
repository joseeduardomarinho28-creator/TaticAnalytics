package com.taticanalytics.frontend.controller;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.awt.image.BufferedImage;
import java.io.IOException;
import java.net.ServerSocket;
import java.net.Socket;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;

import javax.imageio.ImageIO;

import com.fasterxml.jackson.databind.JavaType;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.taticanalytics.frontend.client.AnalyticsApiClient;
import com.taticanalytics.frontend.model.TeamPossessionSummary;

import javafx.scene.Parent;
import javafx.scene.Scene;
import javafx.scene.control.Button;
import javafx.scene.control.Label;
import javafx.scene.control.Labeled;
import javafx.scene.image.WritableImage;
import javafx.scene.layout.GridPane;
import javafx.scene.layout.VBox;
import javafx.scene.text.Text;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfSystemProperty;

/**
 * Opt-in JavaFX window integration test for the embeddable team possession panel (TA-95).
 *
 * <p>Run on an isolated desktop session to avoid stealing focus:
 * {@code mvn -f frontend/pom.xml "-Dtest=TeamPossessionPanelIT" test}.
 * Pass {@code -Dta95.backend-url=http://127.0.0.1:<port>} to also verify against a live Java core.
 */
class TeamPossessionPanelIT extends TeamPossessionPanelSupport {
    private static final String IDLE = "Aguardando dados de posse de bola.";
    private static final String LOADING = "Carregando posse por time…";
    private static final String TEAMS_PATH = "/api/v1/analytics/possession/teams";

    @Test
    void rendersControlledTwoTeamPossessionStaysResponsiveAndExplainsUnattributedTime() throws Exception {
        try (ServerSocket server = bindLoopbackServer()) {
            usePort(server.getLocalPort());
            LoadedPanel loaded = loadEmbeddedPanel(true);

            AtomicBoolean hostButtonClicked = new AtomicBoolean(false);
            Button hostButton = new Button("Ação da tela");
            hostButton.setOnAction(event -> hostButtonClicked.set(true));

            CountDownLatch rendered = onFx(() -> {
                VBox host = new VBox(12.0, hostButton, loaded.root());
                host.setPrefWidth(560.0);
                CountDownLatch done = observeVisibility(loaded.comparisonContainer(), true);
                stage.setScene(new Scene(host, 560.0, 360.0));
                stage.show();
                return done;
            });

            try (Socket connection = server.accept()) {
                readRequest(connection, "/api/v1/analytics/possession/teams");
                onFx(() -> {
                    assertEquals(LOADING, loaded.statusLabel().getText());
                    assertTrue(loaded.loadingIndicator().isVisible());
                    assertTrue(loaded.refreshButton().isDisabled());
                    hostButton.fire();
                    assertTrue(hostButtonClicked.get(), "Host UI must stay responsive while API request runs");
                    return null;
                });

                writeJsonResponse(connection, "200 OK", """
                        {"1":90.0,"2":60.0}
                        """);
            }

            assertTrue(rendered.await(5, TimeUnit.SECONDS), "Panel should render comparison data");
            onFx(() -> {
                stage.getScene().getRoot().applyCss();
                stage.getScene().getRoot().layout();

                assertFalse(loaded.refreshButton().isDisabled());
                assertFalse(loaded.stateContainer().isVisible());
                assertTrue(loaded.comparisonContainer().isVisible());
                assertFalse(loaded.detailNoteLabel().isVisible());
                assertEquals("60,0%", loaded.team1PercentageLabel().getText());
                assertEquals("40,0%", loaded.team2PercentageLabel().getText());
                assertEquals("01:30", loaded.team1TimeLabel().getText());
                assertEquals("01:00", loaded.team2TimeLabel().getText());
                assertEquals("02:30", loaded.totalAttributedTimeLabel().getText());

                String disclosure = loaded.unattributedNoteLabel().getText();
                assertTrue(loaded.unattributedNoteLabel().isVisible());
                assertTrue(disclosure.contains("apenas a posse atribuída"));
                assertTrue(disclosure.contains("Bola ausente"));
                assertTrue(disclosure.contains("falta de jogador no raio"));
                assertTrue(disclosure.contains("lacunas entre quadros"));

                GridPane bar = loaded.possessionBar();
                assertEquals(60.0, bar.getColumnConstraints().get(0).getPercentWidth(), 1e-6);
                assertEquals(40.0, bar.getColumnConstraints().get(1).getPercentWidth(), 1e-6);
                double barWidth = bar.getWidth();
                assertTrue(barWidth > 200.0, "Bar should have a visible rendered width");
                assertEquals(barWidth * 0.6, loaded.team1BarSegment().getWidth(), 1.5);
                assertEquals(barWidth * 0.4, loaded.team2BarSegment().getWidth(), 1.5);
                return null;
            });
        }
    }

    @Test
    void retainsTextAndKeyboardTargetsAtSceneWidthsFrom280To360() throws Exception {
        for (int width : new int[]{280, 320, 360}) {
            LoadedPanel loaded = loadEmbeddedPanel(false);
            onFx(() -> {
                stage.hide();
                stage.setScene(new Scene(loaded.root(), width, 380));
                stage.sizeToScene();
                stage.show();
                for (Map<Integer, Double> data : List.of(
                        Map.of(1, 3000.0, 2, 2400.0),
                        Map.of(1, 0.467),
                        Map.of(1, 5400.0, 2, 0.0004))) {
                    loaded.controller().displayPossession(data);
                    loaded.root().applyCss();
                    loaded.root().layout();
                    assertEquals(width, loaded.root().getLayoutBounds().getWidth(), 1.0);
                    assertRenderedText(loaded.refreshButton());
                    assertRenderedText((Label) loaded.root().lookup("#titleLabel"));
                    assertRenderedText(loaded.subtitleLabel());
                    assertRenderedText(loaded.team1PercentageLabel());
                    assertRenderedText(loaded.team2PercentageLabel());
                    assertRenderedText(loaded.team1TimeLabel());
                    assertRenderedText(loaded.team2TimeLabel());
                    assertRenderedText(loaded.totalAttributedTimeLabel());
                    assertRenderedText(loaded.unattributedNoteLabel());
                    assertTrue(loaded.unattributedNoteLabel().getBoundsInParent().getMaxY()
                            <= loaded.root().getLayoutBounds().getHeight(), "Note must fit inside the panel");
                    if (loaded.detailNoteLabel().isVisible()) {
                        assertRenderedText(loaded.detailNoteLabel());
                    }
                    assertTrue(loaded.possessionBar().isFocusTraversable());
                    assertTrue(loaded.possessionBar().getAccessibleText().contains(
                            "Time 1, " + loaded.team1PercentageLabel().getText()));
                    assertTrue(loaded.possessionBar().getAccessibleText().contains(
                            "Time 2, " + loaded.team2PercentageLabel().getText()));
                    loaded.possessionBar().requestFocus();
                    assertEquals(loaded.possessionBar(), stage.getScene().getFocusOwner());
                    saveSnapshot(loaded.root(), "w" + width + "-" + data.get(1).intValue());
                }
                return null;
            });
        }
    }

    @Test
    @EnabledIfSystemProperty(named = "ta95.backend-url", matches = ".+")
    void matchesRawResponseFromRunningJavaCoreBackend() throws Exception {
        String backendUrl = System.getProperty("ta95.backend-url");
        assertMatchesRawResponse(backendUrl, null, "real-backend-w280");
        assertMatchesRawResponse(backendUrl, 5.0, "real-backend-w280-radius5");
    }

    private void assertMatchesRawResponse(String backendUrl, Double radius, String snapshot) throws Exception {
        String query = radius == null ? "" : "?radius=" + radius;
        URI rawUri = URI.create(backendUrl.replaceAll("/+$", "") + TEAMS_PATH + query);
        HttpResponse<String> rawResponse = HttpClient.newHttpClient().send(
                HttpRequest.newBuilder(rawUri).timeout(Duration.ofSeconds(5)).GET().build(),
                HttpResponse.BodyHandlers.ofString(StandardCharsets.UTF_8));
        assertEquals(200, rawResponse.statusCode(), "Backend should respond HTTP 200 for /possession/teams");

        ObjectMapper mapper = AnalyticsApiClient.createDefaultObjectMapper();
        JavaType mapType = mapper.getTypeFactory().constructMapType(LinkedHashMap.class, Integer.class, Double.class);
        Map<Integer, Double> rawMap = mapper.readValue(rawResponse.body(), mapType);
        TeamPossessionSummary expected = TeamPossessionSummary.fromApiResponse(rawMap);

        System.setProperty(BASE_URL, backendUrl);
        LoadedPanel loaded = loadEmbeddedPanel(true);

        CountDownLatch settled = onFx(() -> {
            loaded.controller().setControlRadius(radius);
            CountDownLatch latch = new CountDownLatch(1);
            if (expected.hasComparableData()) {
                loaded.comparisonContainer().visibleProperty().addListener((obs, oldVal, newVal) -> {
                    if (newVal) {
                        latch.countDown();
                    }
                });
            } else {
                loaded.statusLabel().textProperty().addListener((obs, oldVal, newVal) -> {
                    if (!LOADING.equals(newVal) && !IDLE.equals(newVal)) {
                        latch.countDown();
                    }
                });
            }
            stage.hide();
            stage.setScene(new Scene(loaded.root(), 280.0, 380.0));
            stage.sizeToScene();
            stage.show();
            return latch;
        });

        assertTrue(settled.await(5, TimeUnit.SECONDS), "Panel should settle against real backend");
        onFx(() -> {
            stage.getScene().getRoot().applyCss();
            stage.getScene().getRoot().layout();

            assertFalse(loaded.refreshButton().isDisabled());
            assertTrue(loaded.unattributedNoteLabel().isVisible());
            assertRenderedText(loaded.unattributedNoteLabel());
            if (expected.hasComparableData()) {
                assertTrue(loaded.comparisonContainer().isVisible());
                assertEquals(expected.team1PercentageText(), loaded.team1PercentageLabel().getText());
                assertEquals(expected.team2PercentageText(), loaded.team2PercentageLabel().getText());
                assertEquals(expected.team1DurationText(), loaded.team1TimeLabel().getText());
                assertEquals(expected.team2DurationText(), loaded.team2TimeLabel().getText());
                assertEquals(expected.totalAttributedDurationText(), loaded.totalAttributedTimeLabel().getText());
                assertEquals(expected.team1Ratio() * 100.0,
                        loaded.possessionBar().getColumnConstraints().get(0).getPercentWidth(), 1e-6);
                assertEquals(expected.team2Ratio() * 100.0,
                        loaded.possessionBar().getColumnConstraints().get(1).getPercentWidth(), 1e-6);
                assertRenderedText(loaded.team1TimeLabel());
                assertRenderedText(loaded.team2TimeLabel());
                assertRenderedText(loaded.totalAttributedTimeLabel());
            } else {
                assertFalse(loaded.comparisonContainer().isVisible());
                assertTrue(loaded.stateContainer().isVisible());
            }
            saveSnapshot(loaded.root(), snapshot);
            return null;
        });
        System.out.println("TA-95 Core " + rawUri + " -> " + rawResponse.body());
    }

    private static void assertRenderedText(Labeled control) {
        Text rendered = (Text) control.lookup(".text");
        assertNotNull(rendered);
        assertEquals(control.getText(), rendered.getText(), control.getId());
    }

    private static void saveSnapshot(Parent root, String filename) throws IOException {
        String directory = System.getProperty("ta95.snapshot-dir");
        if (directory == null) {
            return;
        }
        WritableImage image = root.snapshot(null, null);
        int width = (int) image.getWidth();
        int height = (int) image.getHeight();
        BufferedImage output = new BufferedImage(width, height, BufferedImage.TYPE_INT_ARGB);
        for (int y = 0; y < height; y++) {
            for (int x = 0; x < width; x++) {
                output.setRGB(x, y, image.getPixelReader().getArgb(x, y));
            }
        }
        Path path = Files.createDirectories(Path.of(directory)).resolve(filename + ".png");
        ImageIO.write(output, "png", path.toFile());
    }
}
