package com.taticanalytics.frontend.concurrent;

import java.util.HashSet;
import java.util.List;
import java.util.Set;
import java.util.concurrent.Callable;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.function.Consumer;

import javafx.application.Platform;
import javafx.concurrent.Task;

/** Runs blocking API calls on the application's shared executor. */
public final class ApiTasks {
    private static final ExecutorService executor = Executors.newFixedThreadPool(2, runnable -> {
        Thread thread = new Thread(runnable, "analytics-api");
        thread.setDaemon(true);
        return thread;
    });

    private static final Set<Task<?>> pendingTasks = new HashSet<>();

    private ApiTasks() {
    }

    /**
     * Submits a call from the JavaFX Application Thread. Success and failure callbacks
     * run on that thread. Use the returned task to request cancellation when its screen
     * is hidden. If the task has already completed, {@code cancel()}
     * can return {@code false} while a callback is still queued. Callers must guard
     * callbacks against results from a screen or request that is no longer current.
     */
    public static <T> Task<T> submit(Callable<T> call, Consumer<? super T> onSuccess,
            Consumer<? super Throwable> onFailure) {
        requireFxThread();
        Task<T> task = new Task<>() {
            @Override
            protected T call() throws Exception {
                return call.call();
            }
        };
        task.setOnSucceeded(event -> {
            pendingTasks.remove(task);
            if (!executor.isShutdown()) {
                onSuccess.accept(task.getValue());
            }
        });
        task.setOnFailed(event -> {
            pendingTasks.remove(task);
            if (!executor.isShutdown()) {
                onFailure.accept(task.getException());
            }
        });
        task.setOnCancelled(event -> pendingTasks.remove(task));
        executor.execute(task);
        pendingTasks.add(task);
        return task;
    }

    /** Cancels outstanding calls at application exit without waiting on the JavaFX thread. */
    public static void shutdown() {
        requireFxThread();
        executor.shutdownNow();
        for (Task<?> task : List.copyOf(pendingTasks)) {
            task.cancel();
        }
        pendingTasks.clear();
    }

    private static void requireFxThread() {
        if (!Platform.isFxApplicationThread()) {
            throw new IllegalStateException("API tasks must be managed on the JavaFX Application Thread.");
        }
    }
}
