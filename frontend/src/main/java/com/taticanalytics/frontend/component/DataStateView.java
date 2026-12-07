package com.taticanalytics.frontend.component;

import static com.taticanalytics.frontend.text.UiText.text;

import java.util.Objects;
import java.util.function.Consumer;
import java.util.function.Predicate;

import com.taticanalytics.frontend.client.ApiErrorTranslator;

import javafx.beans.DefaultProperty;
import javafx.beans.property.ReadOnlyObjectProperty;
import javafx.beans.property.ReadOnlyObjectWrapper;
import javafx.css.PseudoClass;
import javafx.geometry.Pos;
import javafx.scene.AccessibleAttribute;
import javafx.scene.Node;
import javafx.scene.control.Button;
import javafx.scene.control.Label;
import javafx.scene.control.ProgressIndicator;
import javafx.scene.layout.Region;
import javafx.scene.layout.StackPane;
import javafx.scene.layout.VBox;
import javafx.scene.text.TextAlignment;

/**
 * Wraps the data area of a panel and shows exactly one of four states: loading, content, empty or
 * error. It knows nothing about requests: the host runs its own call, keeps its own lifecycle guard
 * and tells the view what happened.
 *
 * <pre>{@code
 * DataStateView state = new DataStateView(table, this::reload);
 * state.setEmptyMessage("Nenhuma posse registrada com este raio.");
 *
 * void reload() {
 *     long version = ++requestVersion;      // cancel the previous task here as well
 *     state.showLoading();
 *     pending = ApiTasks.submit(call,
 *             rows -> {
 *                 if (version == requestVersion) {
 *                     state.showResult(rows, List::isEmpty, items::setAll);
 *                 }
 *             },
 *             error -> {
 *                 if (version == requestVersion) {
 *                     state.showFailure(error);
 *                 }
 *             });
 * }
 * }</pre>
 *
 * <p>In FXML the single child element is the content, and the controller supplies the retry action
 * with {@link #setOnRetry}. A new view starts in {@link State#LOADING}.
 *
 * <p>The content is hidden, not removed, outside {@link State#CONTENT}, so it keeps its space.
 * Controls that must stay usable in every state, such as filters, belong outside the view. The
 * status is a tab stop and receives focus if a transition hides the focused control in this view;
 * the view is outlined while it still holds that focus over its content.
 * All methods must be called on the JavaFX Application Thread.
 *
 * <p>The window tests are opt-in and need a JavaFX-capable desktop. From the repository root:
 * {@code mvn -f frontend/pom.xml "-Dtest=DataStateViewIT" test}. Add
 * {@code "-DdataState.test.evidence.dir=<temporary folder>"} to save a PNG of each state.
 */
@DefaultProperty("content")
public final class DataStateView extends StackPane {
    /** The mutually exclusive states of a data panel. */
    public enum State {
        LOADING, CONTENT, EMPTY, ERROR
    }

    // Texts shared by every panel. Failure texts come from ApiErrorTranslator.
    static final String LOADING_MESSAGE = text("state.loading");
    static final String EMPTY_MESSAGE = text("state.empty");
    static final String ERROR_MESSAGE = text("state.error");
    static final String RETRY_TEXT = text("action.retry");
    private static final PseudoClass ERROR_STYLE = PseudoClass.getPseudoClass("error");
    private static final PseudoClass CONTENT_STYLE = PseudoClass.getPseudoClass("content");

    private final ReadOnlyObjectWrapper<State> state = new ReadOnlyObjectWrapper<>(this, "state");
    private final ProgressIndicator indicator = new ProgressIndicator();
    private final Label icon = new Label();
    private final Label message = new Label();
    private final Button retry = new Button(RETRY_TEXT);
    private final VBox panel = new VBox(8, indicator, icon, message, retry);

    private Node content;
    private Runnable onRetry;
    private String emptyMessage = EMPTY_MESSAGE;

    /** Creates a view without content or retry action, for use from FXML. */
    public DataStateView() {
        getStyleClass().add("data-state");
        getStylesheets().add(Objects.requireNonNull(DataStateView.class.getResource("/component/data-state.css"),
                "Missing /component/data-state.css").toExternalForm());

        indicator.getStyleClass().add("data-state-indicator");
        icon.getStyleClass().add("data-state-icon");
        icon.setMinSize(Region.USE_PREF_SIZE, Region.USE_PREF_SIZE);
        message.getStyleClass().add("data-state-message");
        message.setWrapText(true);
        message.setTextAlignment(TextAlignment.CENTER);
        message.setAlignment(Pos.CENTER);
        message.setMinHeight(Region.USE_PREF_SIZE);
        retry.getStyleClass().add("data-state-retry");
        retry.setMinHeight(Region.USE_PREF_SIZE);
        retry.setOnAction(event -> {
            if (onRetry != null) {
                onRetry.run();
            }
        });
        for (Node node : new Node[] {indicator, icon, retry}) {
            node.managedProperty().bind(node.visibleProperty());
        }

        panel.getStyleClass().add("data-state-panel");
        panel.setAlignment(Pos.CENTER);
        // A fixed preferred width keeps long messages from widening the host panel.
        panel.setMinWidth(0);
        panel.setPrefWidth(320);
        panel.setMaxWidth(440);
        panel.setMaxHeight(Region.USE_PREF_SIZE);
        panel.managedProperty().bind(panel.visibleProperty());
        getChildren().add(panel);

        showLoading();
    }

    /**
     * Wraps the given content.
     *
     * @param content shown in {@link State#CONTENT}; the view controls its visibility
     * @param onRetry repeats only this panel's call
     */
    public DataStateView(Node content, Runnable onRetry) {
        this();
        setContent(Objects.requireNonNull(content, "content"));
        setOnRetry(Objects.requireNonNull(onRetry, "onRetry"));
    }

    public Node getContent() {
        return content;
    }

    /** Replaces the wrapped content, which is visible only in {@link State#CONTENT}. */
    public void setContent(Node node) {
        if (content == node) {
            return;
        }
        if (content != null) {
            retainFocusFrom(content);
            getChildren().remove(content);
            content.setVisible(true);
        }
        content = node;
        if (node != null) {
            node.setVisible(getState() == State.CONTENT);
            getChildren().add(0, node);
        }
    }

    /**
     * Sets the action of the retry button. It should repeat only the host's own call, normally
     * starting with {@link #showLoading()}. With {@code null} the error state has no button.
     */
    public void setOnRetry(Runnable action) {
        onRetry = action;
        updateRetry(state.get() == State.ERROR, message.getText());
    }

    /**
     * Sets the text of {@link #showEmpty()} and of empty results, effective from the next time the
     * empty state is shown. {@code null} or blank restores the common text.
     */
    public void setEmptyMessage(String text) {
        emptyMessage = orDefault(text, EMPTY_MESSAGE);
    }

    public State getState() {
        return state.get();
    }

    public ReadOnlyObjectProperty<State> stateProperty() {
        return state.getReadOnlyProperty();
    }

    public void showLoading() {
        showLoading(LOADING_MESSAGE, true);
    }

    /**
     * Updates the loading status. Use {@code false} when the host displays its own progress bar
     * alongside the view. The host can update the text as work advances and keep controls such as
     * Cancel beside the progress bar. To display partial results, render them and call
     * {@link #showContent()}. Null or blank text uses the common loading message.
     */
    public void showLoading(String text, boolean showSpinner) {
        show(State.LOADING, orDefault(text, LOADING_MESSAGE), null, showSpinner);
    }

    public void showContent() {
        show(State.CONTENT, "", null);
    }

    public void showEmpty() {
        show(State.EMPTY, emptyMessage, "i");
    }

    /** Shows the empty state with a text for this occasion only, such as one naming the player. */
    public void showEmpty(String text) {
        show(State.EMPTY, orDefault(text, emptyMessage), "i");
    }

    /**
     * Applies a successful result: an empty one shows the empty state without rendering; otherwise
     * {@code render} fills the content before it is revealed. Validate the response inside the
     * background call, so that an invalid one arrives as a failure.
     */
    public <T> void showResult(T result, Predicate<? super T> isEmpty, Consumer<? super T> render) {
        if (isEmpty.test(result)) {
            showEmpty();
        } else {
            render.accept(result);
            showContent();
        }
    }

    /**
     * Handles a failed call: logs it through {@link ApiErrorTranslator#report} and shows the
     * translated text. The host must not report the same failure again, and should only call this
     * after its guard has accepted the callback.
     */
    public void showFailure(Throwable error) {
        showError(ApiErrorTranslator.report(error));
    }

    /** Shows the error state without logging. Null or blank text uses the common error message. */
    public void showError(String text) {
        show(State.ERROR, orDefault(text, ERROR_MESSAGE), "!");
    }

    private void show(State next, String text, String symbol) {
        show(next, text, symbol, false);
    }

    private void show(State next, String text, String symbol, boolean showSpinner) {
        boolean showsContent = next == State.CONTENT;
        message.setText(text);
        setFocusTraversable(!showsContent);
        String accessibleText = showsContent ? null : text;
        if (!Objects.equals(getAccessibleText(), accessibleText)) {
            setAccessibleText(accessibleText);
            notifyAccessibleAttributeChanged(AccessibleAttribute.TEXT);
        }
        indicator.setVisible(showSpinner);
        indicator.setAccessibleText(showSpinner ? text : null);
        icon.setText(symbol);
        icon.setVisible(symbol != null);
        icon.setAccessibleText(switch (next) {
            case EMPTY -> text("state.empty.accessible");
            case ERROR -> text("state.error.accessible");
            default -> null;
        });
        updateRetry(next == State.ERROR, text);
        panel.pseudoClassStateChanged(ERROR_STYLE, next == State.ERROR);
        panel.setVisible(!showsContent);
        pseudoClassStateChanged(CONTENT_STYLE, showsContent);
        if (content != null) {
            if (!showsContent) {
                retainFocusFrom(content);
            }
            content.setVisible(showsContent);
        }
        state.set(next);
    }

    private void updateRetry(boolean error, String text) {
        boolean canRetry = error && onRetry != null;
        if (!canRetry) {
            retainFocusFrom(retry);
        }
        retry.setAccessibleHelp(canRetry ? text : null);
        retry.setVisible(canRetry);
    }

    private void retainFocusFrom(Node subtree) {
        if (getScene() == null) {
            return;
        }
        // A control's skin or a nested editor can be the scene's actual focus owner.
        for (Node owner = getScene().getFocusOwner(); owner != null && owner != this; owner = owner.getParent()) {
            if (owner == subtree) {
                requestFocus();
                return;
            }
        }
    }

    private static String orDefault(String text, String fallback) {
        return text == null || text.isBlank() ? fallback : text;
    }
}
