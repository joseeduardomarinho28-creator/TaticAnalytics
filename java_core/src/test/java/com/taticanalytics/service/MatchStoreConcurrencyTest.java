package com.taticanalytics.service;

import com.taticanalytics.io.JsonFrameParser;
import com.taticanalytics.model.FrameData;
import com.taticanalytics.model.GameStatus;
import com.taticanalytics.model.Player;
import org.junit.jupiter.api.Test;

import java.io.ByteArrayInputStream;
import java.io.FilterInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

class MatchStoreConcurrencyTest {
    private static final int TIMEOUT_SECONDS = 10;

    @Test
    void readsExistingMatchesDuringAnUploadAndKeepsAnEvictedMatchUsableByItsReader() throws Exception {
        MatchStore store = new MatchStore(new JsonFrameParser());
        List<String> ids = new ArrayList<>();
        for (int playerId = 1; playerId <= 4; playerId++) {
            ids.add(store.register(tracking(playerId)));
        }
        CountDownLatch checkingEndOfUpload = new CountDownLatch(1);
        CountDownLatch releaseUpload = new CountDownLatch(1);
        ExecutorService workers = Executors.newFixedThreadPool(2);

        try (InputStream input = new FilterInputStream(tracking(5)) {
            @Override
            public int read(byte[] bytes, int offset, int length) throws IOException {
                int count = super.read(bytes, offset, length);
                if (count != -1) {
                    return count;
                }
                // The upload reader checks for trailing JSON before the match can be published.
                checkingEndOfUpload.countDown();
                try {
                    if (!releaseUpload.await(TIMEOUT_SECONDS, TimeUnit.SECONDS)) {
                        throw new IOException("Timed out waiting to resume the test upload");
                    }
                } catch (InterruptedException ex) {
                    Thread.currentThread().interrupt();
                    throw new IOException("Test upload interrupted", ex);
                }
                return -1;
            }
        }) {
            Future<String> upload = workers.submit(() -> store.register(input));
            assertTrue(checkingEndOfUpload.await(TIMEOUT_SECONDS, TimeUnit.SECONDS));

            Future<List<List<FrameData>>> lookup = workers.submit(() -> {
                assertFalse(store.sample().isEmpty());
                return ids.stream().map(id -> store.find(id).orElseThrow()).toList();
            });
            List<List<FrameData>> existing = lookup.get(TIMEOUT_SECONDS, TimeUnit.SECONDS);
            assertEquals(List.of(1, 2, 3, 4), existing.stream()
                    .map(frames -> frames.get(0).getEntities().get(0).getId()).toList());

            releaseUpload.countDown();
            String newId = upload.get(TIMEOUT_SECONDS, TimeUnit.SECONDS);
            assertTrue(store.find(ids.get(0)).isEmpty());
            for (int index = 1; index < ids.size(); index++) {
                assertSame(existing.get(index), store.find(ids.get(index)).orElseThrow());
            }
            assertEquals(5, store.find(newId).orElseThrow().get(0).getEntities().get(0).getId());
            assertEquals(1, new AnalyticsService().listEntities(existing.get(0)).get(0).id());
        } finally {
            releaseUpload.countDown();
            workers.shutdownNow();
        }
    }

    @Test
    void finishesACalculationOnAMatchEvictedHalfway() throws Exception {
        MatchStore store = new MatchStore(new JsonFrameParser());
        String oldest = store.register(possession(1));
        List<FrameData> frames = store.find(oldest).orElseThrow();
        CountDownLatch calculating = new CountDownLatch(1);
        CountDownLatch resume = new CountDownLatch(1);
        ExecutorService worker = Executors.newSingleThreadExecutor();

        try {
            Future<Map<Integer, Double>> reading = worker.submit(() -> new AnalyticsService()
                    .calculatePossessionTimePerPlayer(frames, 2.0, event -> {
                        calculating.countDown();
                        try {
                            assertTrue(resume.await(TIMEOUT_SECONDS, TimeUnit.SECONDS));
                        } catch (InterruptedException ex) {
                            Thread.currentThread().interrupt();
                            throw new AssertionError("Calculation interrupted", ex);
                        }
                    }));
            assertTrue(calculating.await(TIMEOUT_SECONDS, TimeUnit.SECONDS));
            for (int playerId = 2; playerId <= 5; playerId++) {
                store.register(possession(playerId));
            }
            assertTrue(store.find(oldest).isEmpty());
            resume.countDown();

            assertEquals(Map.of(1, 0.5), reading.get(TIMEOUT_SECONDS, TimeUnit.SECONDS));
        } finally {
            resume.countDown();
            worker.shutdownNow();
        }
    }

    @Test
    void loadsTheSampleOnceWhenTheFirstReadsOverlap() throws Exception {
        CountDownLatch loading = new CountDownLatch(1);
        CountDownLatch finishLoading = new CountDownLatch(1);
        AtomicInteger loads = new AtomicInteger();
        MatchStore store = new MatchStore(new JsonFrameParser() {
            @Override
            public List<FrameData> loadSampleData() throws IOException {
                loads.incrementAndGet();
                loading.countDown();
                try {
                    if (!finishLoading.await(TIMEOUT_SECONDS, TimeUnit.SECONDS)) {
                        throw new IOException("Timed out waiting to finish the sample load");
                    }
                } catch (InterruptedException ex) {
                    Thread.currentThread().interrupt();
                    throw new IOException("Sample load interrupted", ex);
                }
                return parseUpload(tracking(7));
            }
        });
        FutureTask<List<FrameData>> first = new FutureTask<>(store::sample);
        FutureTask<List<FrameData>> second = new FutureTask<>(store::sample);
        Thread firstReader = new Thread(first);
        Thread secondReader = new Thread(second);

        try {
            firstReader.start();
            assertTrue(loading.await(TIMEOUT_SECONDS, TimeUnit.SECONDS));
            secondReader.start();
            // Wait until the second reader is really held by the lock before the load is allowed to end.
            long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(TIMEOUT_SECONDS);
            while (secondReader.getState() != Thread.State.BLOCKED && System.nanoTime() < deadline) {
                Thread.onSpinWait();
            }
            assertEquals(Thread.State.BLOCKED, secondReader.getState());
            finishLoading.countDown();

            assertSame(first.get(TIMEOUT_SECONDS, TimeUnit.SECONDS), second.get(TIMEOUT_SECONDS, TimeUnit.SECONDS));
            assertEquals(1, loads.get());
        } finally {
            finishLoading.countDown();
            firstReader.interrupt();
            secondReader.interrupt();
        }
    }

    @Test
    void publishesReadOnlyFramesAndEntitiesForUploadsAndSample() throws IOException {
        MatchStore store = new MatchStore(new JsonFrameParser() {
            @Override
            public List<FrameData> loadSampleData() throws IOException {
                return parseUpload(tracking(7));
            }
        });
        String matchId = store.register(tracking(5));
        List<FrameData> upload = store.find(matchId).orElseThrow();
        List<FrameData> sample = store.sample();

        assertPublishedFramesAreReadOnly(upload);
        assertPublishedFramesAreReadOnly(sample);
        assertSame(upload, store.find(matchId).orElseThrow());
        assertSame(sample, store.sample());
        AnalyticsService service = new AnalyticsService();
        assertEquals(5, service.listEntities(upload).get(0).id());
        assertEquals(7, service.listEntities(sample).get(0).id());
    }

    private static void assertPublishedFramesAreReadOnly(List<FrameData> frames) {
        FrameData frame = frames.get(0);
        Player player = (Player) frame.getEntities().get(0);
        assertThrows(UnsupportedOperationException.class, frames::clear);
        assertThrows(UnsupportedOperationException.class, () -> frame.getEntities().clear());
        assertThrows(UnsupportedOperationException.class, () -> frame.addEntity(new Player(9, 20, 20, 1)));
        assertThrows(UnsupportedOperationException.class, () -> frame.setGameStatus(GameStatus.OUT_OF_PLAY));
        assertThrows(UnsupportedOperationException.class, () -> player.setX(30));
        assertThrows(UnsupportedOperationException.class, () -> player.setY(30));
        assertThrows(UnsupportedOperationException.class, () -> player.setTeamId(2));
        assertEquals(10.0, player.getX());
        assertEquals(10.0, player.getY());
        assertEquals(1, player.getTeamId());
    }

    // Two consecutive frames, 0.5 s apart, with the ball on the player.
    private static InputStream possession(int playerId) {
        String frame = """
                {"frame_id":%d,"timestamp":%s,"entities":[
                  {"type":"player","id":%d,"team_id":1,"x":10.0,"y":10.0},
                  {"type":"ball","id":0,"team_id":null,"x":10.0,"y":10.0}
                ]}""";
        String json = "{\"frames\":[" + frame.formatted(1, "0.0", playerId) + ","
                + frame.formatted(2, "0.5", playerId) + "]}";
        return new ByteArrayInputStream(json.getBytes(StandardCharsets.UTF_8));
    }

    private static InputStream tracking(int playerId) {
        String json = """
                {"frames":[{"frame_id":1,"timestamp":0.0,"entities":[
                  {"type":"player","id":%d,"team_id":1,"x":10.0,"y":10.0}
                ]}]}
                """.formatted(playerId);
        return new ByteArrayInputStream(json.getBytes(StandardCharsets.UTF_8));
    }
}
