package com.taticanalytics.frontend.component;

import static com.taticanalytics.frontend.text.UiText.text;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertInstanceOf;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.awt.image.BufferedImage;
import java.io.ByteArrayInputStream;
import java.net.ConnectException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.BlockingQueue;
import java.util.concurrent.Callable;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.FutureTask;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.TimeUnit;
import java.util.logging.Handler;
import java.util.logging.LogRecord;
import java.util.logging.Logger;
import java.util.logging.StreamHandler;

import javax.imageio.ImageIO;

import com.taticanalytics.frontend.client.ApiClientException;
import com.taticanalytics.frontend.client.ApiErrorTranslator;
import com.taticanalytics.frontend.concurrent.ApiTasks;

import javafx.application.Platform;
import javafx.beans.value.ChangeListener;
import javafx.concurrent.Task;
import javafx.event.Event;
import javafx.fxml.FXMLLoader;
import javafx.scene.AccessibleAttribute;
import javafx.scene.Node;
import javafx.scene.Scene;
import javafx.scene.control.Button;
import javafx.scene.control.Label;
import javafx.scene.control.ProgressIndicator;
import javafx.scene.image.WritableImage;
import javafx.scene.input.KeyCode;
import javafx.scene.input.KeyEvent;
import javafx.scene.layout.HBox;
import javafx.stage.Stage;
import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;

/** Opt-in window tests. Run this class on its own in a JavaFX-capable desktop. */
class DataStateViewIT {
    private static final int WAIT_SECONDS = 10;

    @BeforeAll
    static void startJavaFx() throws Exception {
        CountDownLatch started = new CountDownLatch(1);
        Platform.startup(() -> {
            Platform.setImplicitExit(false);
            started.countDown();
        });
        assertTrue(started.await(WAIT_SECONDS, TimeUnit.SECONDS));
    }

    @AfterAll
    static void stopJavaFx() {
        Platform.exit();
    }

    @Test
    void showsExactlyOneStateAndWorksFromFxml() throws Exception {
        onFx(() -> {
            String fxml = """
                    <?import com.taticanalytics.frontend.component.DataStateView?>
                    <?import javafx.scene.control.Label?>
                    <DataStateView><Label text="dados"/></DataStateView>
                    """;
            DataStateView view = new FXMLLoader()
                    .load(new ByteArrayInputStream(fxml.getBytes(StandardCharsets.UTF_8)));
            new Scene(view, 400, 300);
            assertState(view, DataStateView.State.LOADING, text("state.loading"));
            view.showError("Falhou.");
            assertFalse(find(view, "retry").isVisible(), "Without an action there is nothing to retry");
            assertNull(find(view, "retry").getAccessibleHelp());
            int[] retries = {0};
            view.setOnRetry(() -> retries[0]++);
            assertState(view, DataStateView.State.ERROR, "Falhou.");
            assertEquals(text("state.error.accessible"), find(view, "icon").getAccessibleText());
            assertEquals("Falhou.", find(view, "retry").getAccessibleHelp());
            ((Button) find(view, "retry")).fire();
            assertEquals(1, retries[0]);

            view.showError(" \t");
            assertState(view, DataStateView.State.ERROR, text("state.error"));
            view.showError(null);
            assertState(view, DataStateView.State.ERROR, text("state.error"));
            view.showLoading(text("players.loading"), true);
            assertState(view, DataStateView.State.LOADING, text("players.loading"));
            view.showLoading(text("ranking.progress", 2, 5), false);
            assertState(view, DataStateView.State.LOADING, text("ranking.progress", 2, 5), false);
            view.showLoading(" ", true);
            assertState(view, DataStateView.State.LOADING, text("state.loading"));

            List<String> rendered = new ArrayList<>();
            view.showResult(List.of("a"), List::isEmpty, rendered::addAll);
            assertState(view, DataStateView.State.CONTENT, "");
            assertEquals(List.of("a"), rendered);
            view.setEmptyMessage("Nada nesta partida.");
            view.showResult(List.<String>of(), List::isEmpty, rendered::addAll);
            assertState(view, DataStateView.State.EMPTY, "Nada nesta partida.");
            assertEquals(text("state.empty.accessible"), find(view, "icon").getAccessibleText());
            view.showEmpty("Selecione um jogador.");
            assertState(view, DataStateView.State.EMPTY, "Selecione um jogador.");
            view.setEmptyMessage(" ");
            view.showEmpty();
            assertState(view, DataStateView.State.EMPTY, text("state.empty"));

            Node previous = view.getContent();
            Label next = new Label("outros");
            view.setContent(next);
            assertSame(next, view.getContent());
            assertTrue(previous.getParent() == null && previous.isVisible() && !next.isVisible());
            return null;
        });
    }

    @Test
    void keepsKeyboardFocusInTheActivePanelAcrossTransitions() throws Exception {
        onFx(() -> {
            Button neighbour = new Button("Ação vizinha");
            Button editor = new Button("Editar dados");
            DataStateView view = new DataStateView();
            view.setContent(new HBox(editor));
            Stage stage = new Stage();
            Scene scene = new Scene(new HBox(neighbour, view), 500, 250);
            stage.setScene(scene);
            stage.show();
            try {
                neighbour.requestFocus();
                view.showEmpty();
                assertSame(neighbour, scene.getFocusOwner());
                pressKey(scene.getFocusOwner(), KeyCode.TAB);
                assertSame(view, scene.getFocusOwner(), "The empty status is reachable by Tab");
                view.showLoading();
                assertSame(view, scene.getFocusOwner());
                view.showError("Falhou.");
                assertSame(view, scene.getFocusOwner());
                view.showContent();
                assertSame(view, scene.getFocusOwner());
                pressKey(scene.getFocusOwner(), KeyCode.TAB);
                assertSame(editor, scene.getFocusOwner());
                view.showLoading();
                assertSame(view, scene.getFocusOwner(), "A reload keeps focus within this panel");

                view.setOnRetry(view::showLoading);
                view.showError("Falhou.");
                pressKey(view, KeyCode.TAB);
                assertSame(find(view, "retry"), scene.getFocusOwner());
                view.setOnRetry(null);
                assertSame(view, scene.getFocusOwner());
                assertNull(find(view, "retry").getAccessibleHelp());

                neighbour.requestFocus();
                view.showError("Falhou.");
                assertSame(neighbour, scene.getFocusOwner());
                view.showLoading();
                assertSame(neighbour, scene.getFocusOwner());
                view.showEmpty();
                assertSame(neighbour, scene.getFocusOwner());
                view.showContent();
                assertSame(neighbour, scene.getFocusOwner());
            } finally {
                stage.close();
            }
            return null;
        });
    }

    @Test
    void followsApiTasksCallbacksAndRetriesOnlyItsOwnPanel() throws Exception {
        List<LogRecord> logs = new ArrayList<>();
        Handler handler = new StreamHandler() {
            @Override
            public synchronized void publish(LogRecord record) {
                logs.add(record);
            }
        };
        Logger logger = Logger.getLogger(ApiErrorTranslator.class.getName());
        logger.addHandler(handler);
        Panel panel = onFx(Panel::new);
        Panel neighbour = onFx(Panel::new);
        Stage stage = onFx(() -> {
            Stage window = new Stage();
            window.setScene(new Scene(new HBox(12, panel.view, neighbour.view), 760, 300));
            panel.view.prefWidthProperty().bind(window.getScene().widthProperty().divide(2));
            neighbour.view.prefWidthProperty().bind(window.getScene().widthProperty().divide(2));
            neighbour.view.showEmpty("Painel vizinho.");
            window.show();
            return window;
        });
        try {
            // Each response is held until offered, so loading can be observed.
            onFx(panel::load);
            assertState(panel, DataStateView.State.LOADING, text("state.loading"));
            capture(stage, "1-carregando");
            panel.respond(() -> {
                throw ApiClientException.httpError(null, 503, null, null);
            }, DataStateView.State.ERROR);
            assertState(panel, DataStateView.State.ERROR,
                    text("api.http.serverError", text("api.http.code", 503)));
            assertEquals(1, logs.size(), "A failure is logged exactly once");
            capture(stage, "2-erro");

            // Tab reaches retry from the status, and Space repeats this panel's call only.
            onFx(() -> {
                panel.view.requestFocus();
                pressKey(panel.view, KeyCode.TAB);
                Node retry = find(panel.view, "retry");
                assertSame(retry, stage.getScene().getFocusOwner());
                pressKey(retry, KeyCode.SPACE);
                assertSame(panel.view, stage.getScene().getFocusOwner());
                return null;
            });
            assertState(panel, DataStateView.State.LOADING, text("state.loading"));
            panel.respond(() -> List.of("7"), DataStateView.State.CONTENT);
            assertState(panel, DataStateView.State.CONTENT, "");
            assertEquals("Jogadores: 7", onFx(panel.data::getText));
            assertSame(panel.view, onFx(() -> stage.getScene().getFocusOwner()));
            assertEquals(2, panel.loads);
            assertEquals(0, neighbour.loads);
            assertState(neighbour, DataStateView.State.EMPTY, "Painel vizinho.");
            capture(stage, "3-sucesso");

            onFx(panel::load);
            panel.respond(List::of, DataStateView.State.EMPTY);
            assertState(panel, DataStateView.State.EMPTY, Panel.EMPTY);
            capture(stage, "4-vazio");

            // The host's guard: a finished call whose callback is still queued is discarded.
            onFx(() -> {
                Task<?> task = panel.load();
                panel.responses.add(() -> List.of("9"));
                task.get(WAIT_SECONDS, TimeUnit.SECONDS);
                panel.version++;
                panel.view.showEmpty("Consulta descartada.");
                return null;
            });
            assertState(panel, DataStateView.State.EMPTY, "Consulta descartada.");
            assertEquals(1, panel.discardedSuccesses);

            // Wait until the failure has been queued, then make it stale on the FX thread.
            onFx(() -> {
                Task<?> task = panel.load();
                panel.responses.add(() -> {
                    throw ApiClientException.httpError(null, 504, null, null);
                });
                ExecutionException failure = assertThrows(ExecutionException.class,
                        () -> task.get(WAIT_SECONDS, TimeUnit.SECONDS));
                assertInstanceOf(ApiClientException.class, failure.getCause());
                panel.version++;
                panel.view.showEmpty("Falha descartada.");
                return null;
            });
            assertState(panel, DataStateView.State.EMPTY, "Falha descartada.");
            assertEquals(1, panel.discardedFailures, "The stale failure reached the host callback");
            assertEquals(1, logs.size(), "The stale failure was never logged");

            // A connection failure in a narrow window.
            resize(stage, 420);
            onFx(panel::load);
            panel.respond(() -> {
                throw ApiClientException.connectionError(null, new ConnectException());
            }, DataStateView.State.ERROR);
            onFx(() -> {
                stage.getScene().getRoot().applyCss();
                stage.getScene().getRoot().layout();
                Label text = (Label) find(panel.view, "message");
                assertEquals(text("api.connection"), text.getText());
                assertTrue(text.getHeight() + 0.5 >= text.prefHeight(text.getWidth()), "Text is not cut");
                assertTrue(text.getWidth() <= panel.view.getWidth() + 0.5, "Text fits the panel");
                Button retry = (Button) find(panel.view, "retry");
                assertTrue(retry.getWidth() + 0.5 >= retry.prefWidth(-1), "The retry label fits");
                assertTrue(retry.localToScene(retry.getBoundsInLocal()).getMaxY()
                        <= stage.getScene().getHeight(), "The retry button stays on screen");
                return null;
            });
            capture(stage, "5-erro-conexao-estreito");
            assertEquals(2, logs.size());
        } finally {
            logger.removeHandler(handler);
            onFx(() -> {
                stage.close();
                return null;
            });
        }
    }

    /** The smallest host: it owns the call, the lifecycle guard and the rendering. */
    private static final class Panel {
        static final String EMPTY = text("home.players.empty");
        final Label data = new Label();
        final DataStateView view = new DataStateView(data, this::load);
        final BlockingQueue<Callable<List<String>>> responses = new LinkedBlockingQueue<>();
        int loads;
        int discardedSuccesses;
        int discardedFailures;
        long version;

        Panel() {
            view.setEmptyMessage(EMPTY);
        }

        Task<List<String>> load() {
            long requested = ++version;
            loads++;
            view.showLoading();
            return ApiTasks.submit(() -> responses.take().call(), players -> {
                if (requested == version) {
                    view.showResult(players, List::isEmpty,
                            items -> data.setText("Jogadores: " + String.join(", ", items)));
                } else {
                    discardedSuccesses++;
                }
            }, error -> {
                if (requested == version) {
                    view.showFailure(error);
                } else {
                    discardedFailures++;
                }
            });
        }

        void respond(Callable<List<String>> response, DataStateView.State expected) throws Exception {
            CountDownLatch reached = new CountDownLatch(1);
            ChangeListener<DataStateView.State> listener = (observable, previous, current) -> {
                if (current == expected) {
                    reached.countDown();
                }
            };
            try {
                onFx(() -> {
                    view.stateProperty().addListener(listener);
                    return responses.add(response);
                });
                assertTrue(reached.await(WAIT_SECONDS, TimeUnit.SECONDS), () -> "Expected state: " + expected);
            } finally {
                onFx(() -> {
                    view.stateProperty().removeListener(listener);
                    return null;
                });
            }
        }
    }

    private static void assertState(Panel panel, DataStateView.State state, String text) throws Exception {
        onFx(() -> {
            assertState(panel.view, state, text);
            return null;
        });
    }

    private static void assertState(DataStateView view, DataStateView.State state, String text) {
        assertState(view, state, text, state == DataStateView.State.LOADING);
    }

    private static void assertState(DataStateView view, DataStateView.State state, String text, boolean spinner) {
        boolean content = state == DataStateView.State.CONTENT;
        boolean error = state == DataStateView.State.ERROR;
        assertEquals(state, view.getState());
        assertEquals(text, ((Label) find(view, "message")).getText());
        assertEquals(content ? null : text, view.getAccessibleText());
        assertEquals(content ? null : text, view.queryAccessibleAttribute(AccessibleAttribute.TEXT));
        assertEquals(!content, view.isFocusTraversable());
        assertEquals(content, view.getContent().isVisible());
        assertEquals(!content, find(view, "panel").isVisible());
        ProgressIndicator indicator = (ProgressIndicator) find(view, "indicator");
        assertEquals(spinner, indicator.isVisible());
        assertEquals(spinner ? text : null, indicator.getAccessibleText());
        Node icon = find(view, "icon");
        assertEquals(error || state == DataStateView.State.EMPTY, icon.isVisible());
        assertEquals(error ? text("state.error.accessible") : state == DataStateView.State.EMPTY ? text("state.empty.accessible") : null,
                icon.getAccessibleText());
        Node retry = find(view, "retry");
        assertEquals(error, retry.isVisible());
        assertEquals(error ? text : null, retry.getAccessibleHelp());
    }

    private static Node find(DataStateView view, String part) {
        view.applyCss();
        return view.lookup(".data-state-" + part);
    }

    private static void pressKey(Node target, KeyCode key) {
        Event.fireEvent(target, new KeyEvent(KeyEvent.KEY_PRESSED, "", "", key, false, false, false, false));
        Event.fireEvent(target, new KeyEvent(KeyEvent.KEY_RELEASED, "", "", key, false, false, false, false));
    }

    private static void resize(Stage stage, double windowWidth) throws Exception {
        CountDownLatch resized = new CountDownLatch(1);
        Scene scene = onFx(stage::getScene);
        double target = onFx(() -> windowWidth - (stage.getWidth() - scene.getWidth()));
        ChangeListener<Number> listener = (observable, previous, current) -> {
            // Window bounds and scene insets can be rounded at fractional display scales.
            if (Math.abs(current.doubleValue() - target) <= 2) {
                resized.countDown();
            }
        };
        try {
            onFx(() -> {
                assertTrue(scene.getWidth() > target + 2, "The scene starts wider than the target");
                scene.widthProperty().addListener(listener);
                stage.setWidth(windowWidth);
                return null;
            });
            assertTrue(resized.await(WAIT_SECONDS, TimeUnit.SECONDS), () -> "Expected scene width near " + target);
        } finally {
            onFx(() -> {
                scene.widthProperty().removeListener(listener);
                return null;
            });
        }
    }

    /** Saves the window as a PNG when an evidence folder was requested. */
    private static void capture(Stage stage, String name) throws Exception {
        String folder = System.getProperty("dataState.test.evidence.dir");
        if (folder == null) {
            return;
        }
        BufferedImage image = onFx(() -> {
            WritableImage shot = stage.getScene().snapshot(null);
            BufferedImage copy = new BufferedImage((int) shot.getWidth(), (int) shot.getHeight(),
                    BufferedImage.TYPE_INT_ARGB);
            for (int y = 0; y < copy.getHeight(); y++) {
                for (int x = 0; x < copy.getWidth(); x++) {
                    copy.setRGB(x, y, shot.getPixelReader().getArgb(x, y));
                }
            }
            return copy;
        });
        Path target = Files.createDirectories(Path.of(folder)).resolve(name + ".png");
        assertTrue(ImageIO.write(image, "png", target.toFile()));
    }

    private static <T> T onFx(Callable<T> action) throws Exception {
        FutureTask<T> task = new FutureTask<>(action);
        Platform.runLater(task);
        return task.get(WAIT_SECONDS, TimeUnit.SECONDS);
    }
}
