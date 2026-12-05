package com.taticanalytics.service;

import com.taticanalytics.io.JsonFrameParser;
import com.taticanalytics.model.FrameData;
import com.taticanalytics.model.Player;
import org.junit.jupiter.api.Test;

import java.io.ByteArrayInputStream;
import java.io.FilterInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;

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
        assertThrows(UnsupportedOperationException.class, () -> player.setX(30));
        assertThrows(UnsupportedOperationException.class, () -> player.setY(30));
        assertThrows(UnsupportedOperationException.class, () -> player.setTeamId(2));
        assertEquals(10.0, player.getX());
        assertEquals(10.0, player.getY());
        assertEquals(1, player.getTeamId());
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
