package com.taticanalytics.frontend.ranking;

import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Queue;
import java.util.concurrent.Callable;
import java.util.function.Consumer;
import java.util.function.Supplier;

import com.taticanalytics.frontend.client.AnalyticsApiClient;
import com.taticanalytics.frontend.client.ApiErrorTranslator;
import com.taticanalytics.frontend.model.PlayerStats;
import com.taticanalytics.frontend.model.TrackedEntitySummary;

/**
 * Loads the player list and then each player's statistics, keeping a bounded number of
 * requests outstanding.
 *
 * <p>The loader is confined to one owner thread and never blocks it: no call waits for
 * another, so it is safe to run on a small shared pool. Starting a new load or cancelling
 * discards every result of the previous one, including results that were already queued.
 */
public final class RankingLoader {

    /** Blocking data access, invoked on worker threads. */
    interface PlayerSource {
        List<TrackedEntitySummary> listEntities();

        PlayerStats getPlayerStats(int playerId);
    }

    /** Runs blocking calls away from the owner thread. */
    interface CallRunner {
        /**
         * Submits a call. Exactly one callback is delivered later on the owner thread,
         * never from inside this method, unless the call is cancelled first.
         *
         * @return an action that requests cancellation of the call
         */
        <T> Runnable submit(Callable<T> call, Consumer<? super T> onSuccess, Consumer<? super Throwable> onFailure);
    }

    /** Receives the events of the current load on the owner thread. */
    public interface Listener {
        /** Reports the listed players, before any statistics request. */
        default void onListed(List<TrackedEntitySummary> players) {
        }

        /** Reports how many statistics requests have settled. Not called when none are needed. */
        void onProgress(int completed, int total);

        void onFinished(Result result);

        /** The player list itself could not be loaded. */
        void onListFailure(Throwable error);

        /** The selected uploaded match became unavailable (HTTP 404), aborting remaining requests. */
        void onUnavailableMatch(Throwable error);
    }

    /**
     * @param entries ordered rows, one for each listed player
     * @param requested number of statistics requests made
     * @param failed number of those requests without a usable result
     * @param firstFailure cause of the first failed request, or {@code null}
     */
    public record Result(List<RankingEntry> entries, int requested, int failed, Throwable firstFailure) {
    }

    private final PlayerSource source;
    private final CallRunner runner;
    private final int maxInFlight;
    private Load current;

    RankingLoader(PlayerSource source, CallRunner runner, int maxInFlight) {
        if (maxInFlight < 1) {
            throw new IllegalArgumentException("maxInFlight must be positive");
        }
        this.source = source;
        this.runner = runner;
        this.maxInFlight = maxInFlight;
    }

    /** A loader that reads from the given client on {@link com.taticanalytics.frontend.concurrent.ApiTasks}. */
    public static RankingLoader forClient(Supplier<AnalyticsApiClient> client, int maxInFlight) {
        return new RankingLoader(source(client), DistanceRankingController::runOnApiTasks, maxInFlight);
    }

    /** Like {@link #forClient(Supplier, int)}, reusing the statistics already answered for the match. */
    public static RankingLoader forClient(Supplier<AnalyticsApiClient> client, int maxInFlight,
            PlayerStatsCache cache, String matchId) {
        return new RankingLoader(cache.caching(matchId, source(client)),
                DistanceRankingController::runOnApiTasks, maxInFlight);
    }

    private static PlayerSource source(Supplier<AnalyticsApiClient> client) {
        return new PlayerSource() {
            @Override
            public List<TrackedEntitySummary> listEntities() {
                return client.get().listEntities();
            }

            @Override
            public PlayerStats getPlayerStats(int playerId) {
                return client.get().getPlayerStats(playerId);
            }
        };
    }

    public boolean isLoading() {
        return current != null;
    }

    public void load(Listener listener) {
        cancel();
        Load load = new Load(listener);
        current = load;
        load.listCancellation = runner.submit(source::listEntities, load::listed, load::listFailed);
    }

    public void cancel() {
        Load load = current;
        if (load == null) {
            return;
        }
        current = null;
        if (load.listCancellation != null) {
            load.listCancellation.run();
            load.listCancellation = null;
        }
        List.copyOf(load.inFlight.values()).forEach(Runnable::run);
        load.inFlight.clear();
        load.waiting.clear();
    }

    private final class Load {
        private final Listener listener;
        private final Queue<TrackedEntitySummary> waiting = new ArrayDeque<>();
        private final Map<Integer, Runnable> inFlight = new HashMap<>();
        private final List<RankingEntry> entries = new ArrayList<>();
        private Runnable listCancellation;
        private int total;
        private int completed;
        private int failed;
        private Throwable firstFailure;

        private Load(Listener listener) {
            this.listener = listener;
        }

        private void listed(List<TrackedEntitySummary> entities) {
            if (current != this) {
                return;
            }
            listCancellation = null;
            Map<Integer, TrackedEntitySummary> players = new LinkedHashMap<>();
            for (TrackedEntitySummary entity : entities) {
                if ("player".equals(entity.type())) {
                    players.putIfAbsent(entity.id(), entity);
                }
            }
            listener.onListed(List.copyOf(players.values()));
            if (current != this) {
                return;
            }
            for (TrackedEntitySummary player : players.values()) {
                if (player.frameCount() < RankingEntry.MIN_FRAMES) {
                    entries.add(RankingEntry.insufficientData(player));
                } else {
                    waiting.add(player);
                }
            }
            total = waiting.size();
            if (total == 0) {
                finish();
                return;
            }
            listener.onProgress(0, total);
            fillWindow();
        }

        private void listFailed(Throwable error) {
            if (current != this) {
                return;
            }
            current = null;
            listener.onListFailure(error);
        }

        private void fillWindow() {
            while (current == this && inFlight.size() < maxInFlight && !waiting.isEmpty()) {
                TrackedEntitySummary player = waiting.remove();
                Runnable cancellation = runner.submit(
                        () -> source.getPlayerStats(player.id()),
                        stats -> loaded(player, stats),
                        error -> failedToLoad(player, error));
                inFlight.put(player.id(), cancellation);
            }
        }

        private void loaded(TrackedEntitySummary player, PlayerStats stats) {
            if (current != this) {
                return;
            }
            double distance = stats.totalDistance();
            if (distance < 0) {
                failedToLoad(player, new IllegalStateException("Negative total distance"));
                return;
            }
            RankingEntry entry = distance == 0.0
                    ? RankingEntry.unconfirmedZero(player, stats.sprintCount())
                    : RankingEntry.measured(player, distance, stats.sprintCount());
            settle(player, entry);
        }

        private void failedToLoad(TrackedEntitySummary player, Throwable error) {
            if (current != this) {
                return;
            }
            if (ApiErrorTranslator.isUnavailableMatch(error)) {
                inFlight.remove(player.id());
                cancel();
                listener.onUnavailableMatch(error);
                return;
            }
            failed++;
            if (firstFailure == null) {
                firstFailure = error;
            }
            settle(player, RankingEntry.loadFailed(player));
        }

        private void settle(TrackedEntitySummary player, RankingEntry entry) {
            inFlight.remove(player.id());
            entries.add(entry);
            completed++;
            listener.onProgress(completed, total);
            if (current != this) {
                return;
            }
            if (completed == total) {
                finish();
            } else {
                fillWindow();
            }
        }

        private void finish() {
            current = null;
            listener.onFinished(new Result(DistanceRanking.rank(entries), total, failed, firstFailure));
        }
    }
}
