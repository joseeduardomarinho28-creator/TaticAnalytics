package com.taticanalytics.frontend.controller;

import static com.taticanalytics.frontend.text.UiText.text;

import com.taticanalytics.frontend.text.UiText;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertInstanceOf;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;

import com.taticanalytics.frontend.component.DataStateView;
import com.taticanalytics.frontend.model.PlayerPossessionRow;

import javafx.application.Platform;
import javafx.collections.ObservableList;
import javafx.event.Event;
import javafx.fxml.FXMLLoader;
import javafx.geometry.Bounds;
import javafx.scene.Node;
import javafx.scene.Parent;
import javafx.scene.Scene;
import javafx.scene.control.Button;
import javafx.scene.control.IndexedCell;
import javafx.scene.control.Label;
import javafx.scene.control.ScrollPane;
import javafx.scene.control.TableCell;
import javafx.scene.control.TableColumn;
import javafx.scene.control.TableRow;
import javafx.scene.control.TableView;
import javafx.scene.control.TextField;
import javafx.scene.control.skin.TableColumnHeader;
import javafx.scene.input.MouseButton;
import javafx.scene.input.MouseEvent;
import javafx.scene.input.PickResult;
import javafx.scene.layout.Region;
import javafx.scene.text.Text;
import javafx.stage.Stage;
import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;

/**
 * Opt-in presentation tests of the possession table: accessibility, embedding, narrow widths and
 * header sorting. They need no server. Run this class on its own in a JavaFX-capable desktop.
 */
class PlayerPossessionLayoutIT {
    private static final int WAIT_SECONDS = 10;
    private static final List<String> HEADERS = List.of(text("label.player"), text("label.team"), text("playerPossession.time.column"), text("playerPossession.percentage.column"));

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
    void labelsTheRadiusFieldAndKeepsIdsApartFromTheHost() throws Exception {
        onFx(() -> {
            String host = """
                    <?xml version="1.0" encoding="UTF-8"?>
                    <?import javafx.scene.control.Label?>
                    <?import javafx.scene.layout.VBox?>
                    <VBox xmlns:fx="http://javafx.com/fxml/1">
                        <Label id="statusLabel"/>
                        <fx:include fx:id="possession" source="/fxml/player-possession.fxml"/>
                    </VBox>
                    """;
            FXMLLoader loader = new FXMLLoader(getClass().getResource("/fxml/"), UiText.resources());
            Parent root = load(() -> loader.load(new ByteArrayInputStream(host.getBytes(StandardCharsets.UTF_8))));
            assertInstanceOf(PlayerPossessionController.class, loader.getNamespace().get("possessionController"));

            Scene scene = new Scene(root, 700, 450);
            root.applyCss();
            root.layout();
            Label label = (Label) scene.lookup("#possessionRadiusLabel");
            assertInstanceOf(TextField.class, label.getLabelFor());
            assertSame(scene.lookup("#possessionRadiusField"), label.getLabelFor());
            assertEquals(1, root.lookupAll("#statusLabel").size());
            for (String id : List.of("#possessionState", "#possessionStatus", "#possessionTable", "#possessionRefresh",
                    "#possessionApply", "#possessionRadiusError")) {
                assertEquals(1, root.lookupAll(id).size(), id);
            }
            for (String generic : List.of("#root", "#table", "#placeholder", "#refreshButton", "#radiusField")) {
                assertTrue(root.lookupAll(generic).isEmpty(), generic);
            }
            return null;
        });
    }

    @Test
    void keepsHeadersAndCellsReadableInNarrowScenes() throws Exception {
        for (int width : List.of(330, 360, 390, 420, 700)) {
            onFx(() -> {
                View view = show(width, sampleRows());
                try {
                    view.controller().setSelectedPlayerId(20);
                    for (TableColumn<PlayerPossessionRow, ?> column : view.table().getColumns()) {
                        // The sort arrow takes room from the header, so every column gets it in turn.
                        view.table().getSortOrder().setAll(List.of(column));
                        view.layout();
                        assertEquals(HEADERS, view.table().getColumns().stream()
                                .map(candidate -> renderedText(headerLabel(view, candidate))).toList(),
                                "Headers at " + width + " px sorted by " + column.getText());
                    }
                    view.table().getSortOrder().clear();
                    view.table().scrollTo(0);
                    view.layout();
                    assertTrue(view.table().lookupAll(".scroll-bar").stream().anyMatch(Node::isVisible));
                    for (TableRow<?> row : view.rows()) {
                        for (Node node : row.getChildrenUnmodifiable()) {
                            if (node instanceof TableCell<?, ?> cell) {
                                assertEquals(cell.getText(), renderedText(cell), "Cell at " + width + " px");
                            }
                        }
                    }
                } finally {
                    view.stage().close();
                }
                return null;
            });
        }
    }

    @Test
    void statusAndRetryRemainReachableInAShortScrollableHost() throws Exception {
        onFx(() -> {
            var loader = new FXMLLoader(getClass().getResource("/fxml/player-possession.fxml"), UiText.resources());
            Region panel = load(loader::load);
            panel.setMinHeight(Region.USE_PREF_SIZE);
            var scroll = new ScrollPane(panel);
            scroll.setFitToWidth(true);
            var stage = new Stage();
            stage.setScene(new Scene(scroll, 320, 240));
            stage.show();
            try {
                DataStateView state = (DataStateView) panel.lookup("#possessionState");
                Label message = (Label) state.lookup(".data-state-message");
                Button retry = (Button) state.lookup(".data-state-retry");
                for (DataStateView.State expected : List.of(DataStateView.State.LOADING,
                        DataStateView.State.EMPTY, DataStateView.State.ERROR)) {
                    switch (expected) {
                        case LOADING -> state.showLoading();
                        case EMPTY -> state.showEmpty();
                        case ERROR -> state.showError("Falha na consulta de posse. Tente novamente.");
                        default -> throw new AssertionError(expected);
                    }
                    assertEquals(expected, state.getState());
                    assertTrue(state.isFocusTraversable());
                    assertEquals(expected == DataStateView.State.ERROR, retry.isVisible());
                    Node target = retry.isVisible() ? retry : state;
                    target.requestFocus();
                    assertSame(target, stage.getScene().getFocusOwner());

                    scroll.setVvalue(0);
                    scroll.applyCss();
                    scroll.layout();
                    Node viewport = scroll.lookup(".viewport");
                    Bounds limits = sceneBounds(viewport);
                    Bounds status = sceneBounds(message);
                    double overflow = panel.getHeight() - scroll.getViewportBounds().getHeight();
                    assertTrue(overflow > 0, expected.toString());
                    double offset = status.getMinY() - limits.getMinY();
                    scroll.setVvalue(Math.min(offset / overflow, 1));
                    scroll.layout();
                    assertTrue(scroll.getVvalue() > 0, expected.toString());
                    assertInViewport(message, viewport);
                    assertTrue(message.getHeight() >= message.prefHeight(message.getWidth()) - 1);
                    if (retry.isVisible()) {
                        assertInViewport(retry, viewport);
                    }
                }
                return null;
            } finally {
                stage.close();
            }
        });
    }

    private static Bounds sceneBounds(Node node) {
        return node.localToScene(node.getLayoutBounds());
    }

    private static void assertInViewport(Node node, Node viewport) {
        Bounds limits = sceneBounds(viewport);
        Bounds bounds = sceneBounds(node);
        assertTrue(bounds.getMinX() >= limits.getMinX() - 1 && bounds.getMaxX() <= limits.getMaxX() + 1
                        && bounds.getMinY() >= limits.getMinY() - 1 && bounds.getMaxY() <= limits.getMaxY() + 1,
                () -> bounds + " outside " + limits);
    }

    @Test
    void everyFirstClickReordersAndUnknownTeamsStayLast() throws Exception {
        onFx(() -> {
            View view = show(420, List.of(
                    new PlayerPossessionRow(7, 2, 3, 50),
                    new PlayerPossessionRow(2, null, 2, 33),
                    new PlayerPossessionRow(10, 1, 1, 17)));
            try {
                assertTrue(view.table().getSortOrder().isEmpty());
                assertEquals(List.of(7, 2, 10), view.players(), "Longest possession first");

                view.click(2);
                assertEquals(List.of(10, 2, 7), view.players());
                assertEquals(TableColumn.SortType.ASCENDING, view.column(2).getSortType());
                view.click(2);
                assertEquals(List.of(7, 2, 10), view.players());
                view.click(2);
                assertTrue(view.table().getSortOrder().isEmpty());

                view.click(1);
                assertEquals(List.of(10, 7, 2), view.players());
                view.click(1);
                assertEquals(List.of(7, 10, 2), view.players());
                view.click(1);
                assertEquals(List.of(7, 2, 10), view.players());
            } finally {
                view.stage().close();
            }
            return null;
        });
    }

    private record View(PlayerPossessionController controller, TableView<PlayerPossessionRow> table, Stage stage) {
        void layout() {
            stage.getScene().getRoot().applyCss();
            stage.getScene().getRoot().layout();
        }

        TableColumn<PlayerPossessionRow, ?> column(int index) {
            return table.getColumns().get(index);
        }

        List<TableRow<?>> rows() {
            layout();
            return table.lookupAll(".table-row-cell").stream()
                    .<TableRow<?>>map(node -> (TableRow<?>) node)
                    .filter(row -> row.isVisible() && !row.isEmpty())
                    .sorted(Comparator.comparingInt(IndexedCell::getIndex))
                    .toList();
        }

        List<Integer> players() {
            return rows().stream().map(row -> ((PlayerPossessionRow) row.getItem()).playerId()).toList();
        }

        void click(int index) {
            layout();
            Node header = header(this, column(index));
            for (var type : List.of(MouseEvent.MOUSE_PRESSED, MouseEvent.MOUSE_RELEASED)) {
                Event.fireEvent(header, new MouseEvent(type, 5, 5, 5, 5, MouseButton.PRIMARY, 1,
                        false, false, false, false, type == MouseEvent.MOUSE_PRESSED, false, false,
                        false, false, true, new PickResult(header, 5, 5)));
            }
        }
    }

    /** Shows the component without a client and puts the rows straight into the table's source list. */
    @SuppressWarnings("unchecked")
    private static View show(int width, List<PlayerPossessionRow> rows) {
        FXMLLoader loader = new FXMLLoader(PlayerPossessionLayoutIT.class.getResource("/fxml/player-possession.fxml"), UiText.resources());
        Parent root = load(loader::load);
        Stage stage = new Stage();
        stage.setScene(new Scene(root, width, 450));
        stage.show();
        PlayerPossessionController controller = loader.getController();
        try {
            var field = PlayerPossessionController.class.getDeclaredField("rows");
            field.setAccessible(true);
            ((ObservableList<PlayerPossessionRow>) field.get(controller)).setAll(rows);
        } catch (ReflectiveOperationException exception) {
            throw new AssertionError(exception);
        }
        ((DataStateView) loader.getNamespace().get("possessionState")).showContent();
        View view = new View(controller,
                (TableView<PlayerPossessionRow>) loader.getNamespace().get("table"), stage);
        view.layout();
        return view;
    }

    /** Enough rows to need a vertical scroll bar, including the widest text of each column. */
    private static List<PlayerPossessionRow> sampleRows() {
        List<PlayerPossessionRow> rows = new ArrayList<>();
        rows.add(new PlayerPossessionRow(20, null, 6000, 100));
        rows.add(new PlayerPossessionRow(19, 2, 0.4, 0.1));
        for (int id = 1; id <= 18; id++) {
            rows.add(new PlayerPossessionRow(id, 1, 19 - id, 1));
        }
        return rows;
    }

    private static TableColumnHeader header(View view, TableColumn<?, ?> column) {
        return view.table().lookupAll(".column-header").stream()
                .filter(node -> column.getStyleableNode() == node)
                .map(TableColumnHeader.class::cast)
                .findFirst().orElseThrow();
    }

    private static Label headerLabel(View view, TableColumn<?, ?> column) {
        return (Label) header(view, column).getChildrenUnmodifiable().stream()
                .filter(node -> node instanceof Label)
                .findFirst().orElseThrow();
    }

    /** The text actually drawn by the skin, which ends in an ellipsis when it does not fit. */
    private static String renderedText(Node labeled) {
        return ((Text) labeled.lookup(".text")).getText();
    }

    private static <T> T load(Loading<T> loading) {
        try {
            return loading.load();
        } catch (IOException exception) {
            throw new AssertionError(exception);
        }
    }

    private static <T> T onFx(java.util.concurrent.Callable<T> action) throws Exception {
        FutureTask<T> task = new FutureTask<>(action);
        Platform.runLater(task);
        return task.get(WAIT_SECONDS, TimeUnit.SECONDS);
    }

    @FunctionalInterface
    private interface Loading<T> {
        T load() throws IOException;
    }
}
