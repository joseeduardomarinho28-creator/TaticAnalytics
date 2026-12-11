package com.taticanalytics.frontend.ranking;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.net.URI;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.Callable;
import java.util.function.Consumer;

import com.taticanalytics.frontend.client.ApiClientException;
import com.taticanalytics.frontend.model.PlayerStats;
import com.taticanalytics.frontend.model.TrackedEntitySummary;

import org.junit.jupiter.api.Test;

class RankingLoaderTest {
    private final FakeSource source = new FakeSource();
    private final ManualRunner runner = new ManualRunner();
    private final RankingLoader loader = new RankingLoader(source, runner, 2);
    private final Recorder recorder = new Recorder();

    @Test
    void limitsOutstandingRequestsAndReportsProgressInAnyCompletionOrder() {
        source.entities = List.of(player(1), player(2), player(3), player(4), player(5));
        source.distances.putAll(Map.of(1, 1.0, 2, 2.0, 3, 3.0, 4, 4.0, 5, 5.0));

        loader.load(recorder);
        runner.calls.get(0).complete();

        assertEquals(3, runner.calls.size(), "The list call plus a window of two");
        assertEquals(List.of("0/5"), recorder.progress);

        runner.calls.get(2).complete();
        assertEquals(4, runner.calls.size(), "Each settled request releases exactly one slot");

        for (int index = 1; index < runner.calls.size(); index++) {
            if (!runner.calls.get(index).settled) {
                runner.calls.get(index).complete();
            }
            assertTrue(runner.outstanding() <= 2);
        }

        assertEquals(6, runner.calls.size());
        assertEquals(List.of("0/5", "1/5", "2/5", "3/5", "4/5", "5/5"), recorder.progress);
        assertEquals(List.of(5, 4, 3, 2, 1), recorder.rankedIds());
        assertFalse(loader.isLoading());
    }

    @Test
    void requestsOnlyDistinctPlayersWithEnoughFramesAndDistinguishesUnconfirmedZero() {
        source.entities = List.of(
                new TrackedEntitySummary(0, "ball", null, 9),
                new TrackedEntitySummary(1, "referee", null, 9),
                player(1),
                player(1),
                new TrackedEntitySummary(2, "player", 1, 1),
                new TrackedEntitySummary(3, "player", null, 0),
                new TrackedEntitySummary(4, "player", 2, 2),
                new TrackedEntitySummary(5, "player", 2, 2));
        source.distances.putAll(Map.of(1, 7.0, 4, 0.0, 5, -0.0));

        loader.load(recorder);
        runner.completeAll();

        assertEquals(List.of(1, 4, 5), source.requestedIds);
        assertEquals(List.of(1, 4, 5, 2, 3), recorder.rankedIds());

        RankingEntry measured = recorder.result.entries().get(0);
        assertEquals(RankingEntry.Status.MEASURED, measured.status());
        assertEquals(1, measured.position());
        assertEquals(7.0, measured.distanceMeters());

        RankingEntry zero = recorder.result.entries().get(1);
        assertEquals(RankingEntry.Status.UNCONFIRMED_ZERO, zero.status());
        assertEquals(RankingEntry.UNRANKED, zero.position());
        assertEquals(0.0, zero.distanceMeters());

        RankingEntry normalizedNegativeZero = recorder.result.entries().get(2);
        assertEquals(RankingEntry.Status.UNCONFIRMED_ZERO, normalizedNegativeZero.status());
        assertEquals(RankingEntry.UNRANKED, normalizedNegativeZero.position());
        assertEquals(Double.doubleToLongBits(0.0), Double.doubleToLongBits(normalizedNegativeZero.distanceMeters()));

        RankingEntry insufficient = recorder.result.entries().get(3);
        assertEquals(RankingEntry.Status.INSUFFICIENT_DATA, insufficient.status());
        assertEquals(RankingEntry.UNRANKED, insufficient.position());
        assertNull(insufficient.distanceMeters());
        assertEquals(3, recorder.result.requested());
    }

    @Test
    void neverRanksUnconfirmedZerosEvenWhenPodiumSlotsRemainOpen() {
        source.entities = List.of(
                new TrackedEntitySummary(10, "player", 1, 2),
                new TrackedEntitySummary(11, "player", 1, 2),
                new TrackedEntitySummary(1, "player", 2, 2),
                new TrackedEntitySummary(2, "player", 2, 2),
                new TrackedEntitySummary(3, "player", 2, 1));
        source.distances.putAll(Map.of(10, 5.0, 11, 5.0, 1, 0.0, 2, 0.0));

        loader.load(recorder);
        runner.completeAll();

        assertEquals(List.of(10, 11, 1, 2, 3), recorder.rankedIds());
        assertEquals(List.of(1, 1, 0, 0, 0),
                recorder.result.entries().stream().map(RankingEntry::position).toList());
        assertEquals(List.of(
                RankingEntry.Status.MEASURED,
                RankingEntry.Status.MEASURED,
                RankingEntry.Status.UNCONFIRMED_ZERO,
                RankingEntry.Status.UNCONFIRMED_ZERO,
                RankingEntry.Status.INSUFFICIENT_DATA),
                recorder.result.entries().stream().map(RankingEntry::status).toList());
    }

    @Test
    void leavesAllPlayersUnrankedWhenEveryLoadedPlayerReturnsZero() {
        source.entities = List.of(
                new TrackedEntitySummary(1, "player", 1, 2),
                new TrackedEntitySummary(2, "player", 2, 4),
                new TrackedEntitySummary(3, "player", 1, 1));
        source.distances.putAll(Map.of(1, 0.0, 2, 0.0));

        loader.load(recorder);
        runner.completeAll();

        assertEquals(List.of(1, 2, 3), recorder.rankedIds());
        assertEquals(List.of(0, 0, 0),
                recorder.result.entries().stream().map(RankingEntry::position).toList());
        assertEquals(List.of(
                RankingEntry.Status.UNCONFIRMED_ZERO,
                RankingEntry.Status.UNCONFIRMED_ZERO,
                RankingEntry.Status.INSUFFICIENT_DATA),
                recorder.result.entries().stream().map(RankingEntry::status).toList());
        assertEquals(0.0, recorder.result.entries().get(0).distanceMeters());
        assertEquals(0.0, recorder.result.entries().get(1).distanceMeters());
        assertNull(recorder.result.entries().get(2).distanceMeters());
    }

    @Test
    void finishesImmediatelyWhenNoStatisticsAreNeeded() {
        source.entities = List.of(new TrackedEntitySummary(0, "ball", null, 9));

        loader.load(recorder);
        runner.completeAll();

        assertTrue(recorder.result.entries().isEmpty());
        assertTrue(recorder.progress.isEmpty());
        assertFalse(loader.isLoading());
    }

    @Test
    void reportsListFailureWithoutRequestingStatistics() {
        source.listFailure = new IllegalStateException("list");

        loader.load(recorder);
        runner.completeAll();

        assertSame(source.listFailure, recorder.listFailure);
        assertNull(recorder.result);
        assertEquals(1, runner.calls.size());
        assertFalse(loader.isLoading());
    }

    @Test
    void keepsLoadingAfterIndividualFailuresAndRejectsNegativeDistance() {
        source.entities = List.of(player(1), player(2), player(3));
        source.distances.putAll(Map.of(2, -1.0, 3, 8.0));

        loader.load(recorder);
        runner.completeAll();

        assertEquals(List.of(3, 1, 2), recorder.rankedIds());
        assertEquals(2, recorder.result.failed());
        assertNotNull(recorder.result.firstFailure());
        assertEquals(RankingEntry.Status.LOAD_FAILED, recorder.result.entries().get(2).status());
    }

    @Test
    void cancelStopsOutstandingRequestsAndIgnoresQueuedResults() {
        source.entities = List.of(player(1), player(2), player(3));
        loader.load(recorder);
        runner.calls.get(0).complete();

        loader.cancel();

        assertTrue(runner.calls.get(1).cancelled);
        assertTrue(runner.calls.get(2).cancelled);
        // A completion already queued on the owner thread can still be delivered.
        runner.calls.get(1).complete();
        runner.calls.get(2).complete();
        assertEquals(3, runner.calls.size(), "No further request after cancellation");
        assertEquals(List.of("0/3"), recorder.progress);
        assertNull(recorder.result);
        assertFalse(loader.isLoading());
    }

    @Test
    void newLoadIgnoresLateResponsesFromThePreviousOne() {
        source.entities = List.of(player(1));
        source.distances.put(1, 1.0);
        loader.load(recorder);
        Call staleList = runner.calls.get(0);
        staleList.complete();
        Call staleStats = runner.calls.get(1);

        Recorder fresh = new Recorder();
        loader.load(fresh);
        assertTrue(staleStats.cancelled);
        staleStats.complete();
        staleList.complete();

        assertTrue(fresh.progress.isEmpty());
        assertNull(fresh.result);
        assertEquals(3, runner.calls.size());

        runner.calls.get(2).complete();
        runner.calls.get(3).complete();
        assertEquals(List.of(1), fresh.rankedIds());
        assertNull(recorder.result);
    }

    @Test
    void cancellingFromTheProgressCallbackStartsNothingElse() {
        source.entities = List.of(player(1), player(2), player(3));
        Recorder cancelling = new Recorder() {
            @Override
            public void onProgress(int completed, int total) {
                super.onProgress(completed, total);
                loader.cancel();
            }
        };

        loader.load(cancelling);
        runner.calls.get(0).complete();

        assertEquals(1, runner.calls.size());
        assertNull(cancelling.result);
    }

    @Test
    void abortsRemainingStatisticsRequestsOnUnavailableMatchAfterEarlierFailure() {
        String matchId = "d397f39a-cf9c-4f65-b376-96ce5d0bbfc8";
        RuntimeException firstError = ApiClientException.httpError(
                URI.create("http://127.0.0.1/api/v1/analytics/player/1/stats?matchId=" + matchId), 503, null, "{}");
        RuntimeException unavailable = ApiClientException.httpError(
                URI.create("http://127.0.0.1/api/v1/analytics/player/2/stats?matchId=" + matchId), 404, null, "{}");
        source.entities = List.of(player(1), player(2), player(3), player(4));
        source.statsFailures.put(1, firstError);
        source.statsFailures.put(2, unavailable);
        source.distances.putAll(Map.of(3, 12.0, 4, 20.0));

        loader.load(recorder);
        runner.calls.get(0).complete(); // list -> submits players 1 and 2
        assertEquals(3, runner.calls.size());

        runner.calls.get(1).complete(); // player 1 fails 503 -> submits player 3
        assertEquals(4, runner.calls.size());
        assertNull(recorder.unavailableMatch);

        runner.calls.get(2).complete(); // player 2 fails 404 -> aborts load, cancels player 3, never requests player 4
        assertSame(unavailable, recorder.unavailableMatch);
        assertNull(recorder.result);
        assertFalse(loader.isLoading());
        assertFalse(runner.calls.get(2).cancelled);
        assertTrue(runner.calls.get(3).cancelled);
        assertEquals(4, runner.calls.size(), "Player 4 must not be requested after 404");

        // Late queued callback for cancelled player 3 is ignored.
        runner.calls.get(3).complete();
        assertNull(recorder.result);
        assertEquals(4, runner.calls.size());
    }

    @Test
    void treatsNotFoundWithoutMatchIdAsRegularStatisticsFailure() {
        RuntimeException sampleNotFound = ApiClientException.httpError(
                URI.create("http://127.0.0.1/api/v1/analytics/player/1/stats"), 404, null, "{}");
        source.entities = List.of(player(1), player(2));
        source.statsFailures.put(1, sampleNotFound);
        source.distances.put(2, 15.0);

        loader.load(recorder);
        runner.completeAll();

        assertNull(recorder.unavailableMatch);
        assertNotNull(recorder.result);
        assertEquals(1, recorder.result.failed());
        assertSame(sampleNotFound, recorder.result.firstFailure());
        assertEquals(List.of(2, 1), recorder.rankedIds());
    }

    private static TrackedEntitySummary player(int id) {
        return new TrackedEntitySummary(id, "player", 1, 5);
    }

    private static final class FakeSource implements RankingLoader.PlayerSource {
        private List<TrackedEntitySummary> entities = List.of();
        private RuntimeException listFailure;
        private final Map<Integer, Double> distances = new HashMap<>();
        private final Map<Integer, RuntimeException> statsFailures = new HashMap<>();
        private final List<Integer> requestedIds = new ArrayList<>();

        @Override
        public List<TrackedEntitySummary> listEntities() {
            if (listFailure != null) {
                throw listFailure;
            }
            return entities;
        }

        @Override
        public PlayerStats getPlayerStats(int playerId) {
            requestedIds.add(playerId);
            RuntimeException failure = statsFailures.get(playerId);
            if (failure != null) {
                throw failure;
            }
            Double distance = distances.get(playerId);
            if (distance == null) {
                throw new IllegalStateException("No stats for " + playerId);
            }
            return new PlayerStats(distance, null, null);
        }
    }

    /** Holds submitted calls until the test delivers them, in any order. */
    private static final class ManualRunner implements RankingLoader.CallRunner {
        private final List<Call> calls = new ArrayList<>();

        @Override
        public <T> Runnable submit(Callable<T> action, Consumer<? super T> onSuccess,
                Consumer<? super Throwable> onFailure) {
            Call call = new Call();
            call.delivery = () -> {
                T value;
                try {
                    value = action.call();
                } catch (Exception error) {
                    onFailure.accept(error);
                    return;
                }
                onSuccess.accept(value);
            };
            calls.add(call);
            return () -> call.cancelled = true;
        }

        private long outstanding() {
            return calls.stream().filter(call -> !call.settled && !call.cancelled).count();
        }

        private void completeAll() {
            for (int index = 0; index < calls.size(); index++) {
                calls.get(index).complete();
            }
        }
    }

    private static final class Call {
        private Runnable delivery;
        private boolean settled;
        private boolean cancelled;

        private void complete() {
            settled = true;
            delivery.run();
        }
    }

    private static class Recorder implements RankingLoader.Listener {
        final List<String> progress = new ArrayList<>();
        RankingLoader.Result result;
        Throwable listFailure;
        Throwable unavailableMatch;

        @Override
        public void onProgress(int completed, int total) {
            progress.add(completed + "/" + total);
        }

        @Override
        public void onFinished(RankingLoader.Result finished) {
            result = finished;
        }

        @Override
        public void onListFailure(Throwable error) {
            listFailure = error;
        }

        @Override
        public void onUnavailableMatch(Throwable error) {
            unavailableMatch = error;
        }

        List<Integer> rankedIds() {
            return result.entries().stream().map(RankingEntry::playerId).toList();
        }
    }
}
