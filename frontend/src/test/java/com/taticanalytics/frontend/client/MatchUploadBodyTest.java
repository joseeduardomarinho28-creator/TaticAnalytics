package com.taticanalytics.frontend.client;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertInstanceOf;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.Flow;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;

import com.taticanalytics.frontend.client.MatchUploadTestSupport.SpyStreamOpener;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;
import org.junit.jupiter.api.io.TempDir;

@Timeout(15)
class MatchUploadBodyTest {
    @TempDir
    Path directory;

    @Test
    void sanitizesFilenameMatchesContentLengthAndClosesStream() throws Exception {
        Path file = Files.writeString(directory.resolve("partida (final) ç.json"), "{\"frames\":[]}");
        var opened = new AtomicInteger();
        var closed = new AtomicInteger();
        MatchUploadBody.StreamOpener opener = path -> {
            opened.incrementAndGet();
            var delegate = Files.newInputStream(path);
            return new java.io.FilterInputStream(delegate) {
                @Override
                public void close() throws IOException {
                    closed.incrementAndGet();
                    super.close();
                }
            };
        };

        String body;
        long declaredLength;
        try (MatchUploadBody upload = MatchUploadBody.prepare(file, "boundary-1", (sent, total) -> { }, opener)) {
            declaredLength = upload.publisher().contentLength();
            body = collectUtf8(upload.publisher());
        }

        assertEquals(1, opened.get());
        assertEquals(1, closed.get());
        assertEquals(body.getBytes(StandardCharsets.UTF_8).length, declaredLength);
        assertTrue(body.contains("filename=\"partida _final_ _.json\""));
        assertTrue(body.contains("{\"frames\":[]}"));
    }

    @Test
    void refusesToOpenFileChangedAfterValidation() throws Exception {
        Path file = Files.writeString(directory.resolve("changed.json"), "{\"frames\":[]}");
        var opened = new AtomicInteger();

        try (MatchUploadBody upload = MatchUploadBody.prepare(file, "boundary-2", (sent, total) -> { }, path -> {
            opened.incrementAndGet();
            return Files.newInputStream(path);
        })) {
            Files.writeString(file, " ", StandardOpenOption.APPEND);

            assertThrows(ExecutionException.class, () -> collectUtf8(upload.publisher()));

            var failure = assertInstanceOf(UploadValidationException.class, upload.localFailure());
            assertEquals(UploadValidationException.Kind.FILE_CHANGED, failure.getKind());
            assertEquals(0, opened.get());
        }
    }

    @Test
    void closeReleasesStreamWhilePublicationIsStillPending() throws Exception {
        Path file = Files.writeString(directory.resolve("pending.json"), "{\"frames\":[]}" + " ".repeat(128 * 1024));
        var opener = new SpyStreamOpener();
        var firstFileChunk = new CompletableFuture<Void>();
        MatchUploadBody upload = MatchUploadBody.prepare(
                file, "boundary-3", (sent, total) -> firstFileChunk.complete(null), opener);
        var subscription = new CompletableFuture<Flow.Subscription>();
        upload.publisher().subscribe(new Flow.Subscriber<>() {
            @Override
            public void onSubscribe(Flow.Subscription upstream) {
                subscription.complete(upstream);
                upstream.request(2); // multipart header and one file chunk, far from end of file
            }

            @Override
            public void onNext(ByteBuffer item) { }

            @Override
            public void onError(Throwable throwable) {
                firstFileChunk.completeExceptionally(throwable);
            }

            @Override
            public void onComplete() { }
        });
        try {
            firstFileChunk.get(5, TimeUnit.SECONDS);
            assertFalse(opener.allClosed());

            upload.close();

            assertTrue(opener.allClosed());
            assertNull(upload.localFailure());
        } finally {
            subscription.get(5, TimeUnit.SECONDS).cancel();
            upload.close();
        }
    }

    private static String collectUtf8(java.net.http.HttpRequest.BodyPublisher publisher) throws Exception {
        var bytes = new ByteArrayOutputStream();
        var done = new CompletableFuture<Void>();
        publisher.subscribe(new Flow.Subscriber<>() {
            @Override
            public void onSubscribe(Flow.Subscription upstream) {
                upstream.request(Long.MAX_VALUE);
            }

            @Override
            public void onNext(ByteBuffer item) {
                byte[] chunk = new byte[item.remaining()];
                item.get(chunk);
                bytes.writeBytes(chunk);
            }

            @Override
            public void onError(Throwable throwable) {
                done.completeExceptionally(throwable);
            }

            @Override
            public void onComplete() {
                done.complete(null);
            }
        });
        done.get(5, TimeUnit.SECONDS);
        return bytes.toString(StandardCharsets.UTF_8);
    }
}
