package com.taticanalytics.frontend.client;

import static com.taticanalytics.frontend.client.ApiClientException.ErrorKind.HTTP_ERROR;
import static com.taticanalytics.frontend.client.ApiClientException.ErrorKind.INTERRUPTED;
import static com.taticanalytics.frontend.client.ApiClientException.ErrorKind.TIMEOUT;
import static com.taticanalytics.frontend.client.MatchUploadTestSupport.CREATED;
import static com.taticanalytics.frontend.client.MatchUploadTestSupport.MATCH_ID;
import static com.taticanalytics.frontend.client.MatchUploadTestSupport.ROUTE;
import static com.taticanalytics.frontend.client.MatchUploadTestSupport.await;
import static com.taticanalytics.frontend.client.MatchUploadTestSupport.drain;
import static com.taticanalytics.frontend.client.MatchUploadTestSupport.reply;
import static com.taticanalytics.frontend.client.MatchUploadTestSupport.startUpload;
import static com.taticanalytics.frontend.client.MatchUploadTestSupport.write;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertInstanceOf;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.IOException;
import java.net.http.HttpTimeoutException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.util.concurrent.ConcurrentLinkedQueue;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;

import com.taticanalytics.frontend.client.MatchUploadTestSupport.SpyStreamOpener;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;

@Timeout(15)
class MatchUploadClientTest {
    @TempDir
    Path directory;

    private MatchUploadTestSupport server;
    private AnalyticsApiClient client;

    @BeforeEach
    void setUp() throws IOException {
        server = MatchUploadTestSupport.start();
        client = server.client();
    }

    @AfterEach
    void tearDown() throws InterruptedException {
        server.close();
    }

    @Test
    void publishesExactMultipartBytesAndWaitsForServerProcessing() throws Exception {
        String json = "{\"match_info\":{\"video_name\":\"partida ç\"},\"frames\":[]}" + " ".repeat(128 * 1024);
        Path file = write(directory, "partida 01.JSON", json);
        long size = Files.size(file);
        var progress = new ConcurrentLinkedQueue<Progress>();
        var received = new AtomicReference<Request>();
        var bodyReceived = new CountDownLatch(1);
        var finishProcessing = new CountDownLatch(1);
        var opener = new SpyStreamOpener();
        server.register(exchange -> {
            received.set(new Request(exchange.getRequestMethod(), exchange.getRequestURI().toString(),
                    exchange.getRequestHeaders().getFirst("Content-Type"),
                    exchange.getRequestHeaders().getFirst("Content-Length"),
                    new String(exchange.getRequestBody().readAllBytes(), StandardCharsets.UTF_8)));
            bodyReceived.countDown();
            await(finishProcessing);
            reply(exchange, 201, CREATED);
        });

        var upload = new FutureTask<>(() -> client.uploadMatch(file, (bytes, total) ->
                progress.add(new Progress(bytes, total)), opener));
        Thread worker = startUpload(upload);
        try {
            assertTrue(bodyReceived.await(5, TimeUnit.SECONDS));
            assertFalse(upload.isDone());
            long previous = 0;
            assertTrue(progress.size() > 1);
            for (Progress update : progress) {
                assertEquals(size, update.total());
                assertTrue(update.published() > previous && update.published() <= size);
                previous = update.published();
            }
            assertEquals(size, previous);

            Request request = received.get();
            assertEquals("POST", request.method());
            assertEquals(ROUTE, request.path());
            String prefix = "multipart/form-data; boundary=";
            assertTrue(request.contentType().startsWith(prefix));
            String boundary = request.contentType().substring(prefix.length());
            String expected = "--" + boundary + "\r\n"
                    + "Content-Disposition: form-data; name=\"file\"; filename=\"partida 01.JSON\"\r\n"
                    + "Content-Type: application/json\r\n\r\n" + json + "\r\n--" + boundary + "--\r\n";
            assertEquals(expected, request.body());
            assertEquals(Integer.toString(expected.getBytes(StandardCharsets.UTF_8).length), request.contentLength());

            finishProcessing.countDown();
            assertEquals(MATCH_ID, upload.get(5, TimeUnit.SECONDS));
            assertTrue(opener.allClosed());
        } finally {
            finishProcessing.countDown();
            worker.interrupt();
            worker.join(5000);
        }
    }

    @Test
    void allowsUploadToOutliveQueryRequestTimeout() throws Exception {
        var uploadArrived = new CountDownLatch(1);
        var releaseUpload = new CountDownLatch(1);
        var releaseQuery = new CountDownLatch(1);
        server.register(exchange -> {
            drain(exchange);
            uploadArrived.countDown();
            await(releaseUpload);
            reply(exchange, 201, CREATED);
        });
        server.registerPath("/api/v1/analytics/players", exchange -> await(releaseQuery));
        Path file = write(directory, "tracking.json", "{\"frames\":[]}");
        AnalyticsApiClient splitClient = server.clientWithTimeouts(
                Duration.ofSeconds(5), Duration.ofMillis(300), Duration.ofSeconds(5));
        var upload = new FutureTask<>(() -> splitClient.uploadMatch(file, (sent, total) -> { }));
        Thread worker = startUpload(upload);
        try {
            assertTrue(uploadArrived.await(5, TimeUnit.SECONDS));
            assertEquals(TIMEOUT, assertThrows(ApiClientException.class, splitClient::listEntities).getKind());
            assertFalse(upload.isDone());
            releaseUpload.countDown();
            assertEquals(MATCH_ID, upload.get(5, TimeUnit.SECONDS));
        } finally {
            releaseUpload.countDown();
            releaseQuery.countDown();
            worker.interrupt();
            worker.join(5000);
        }
    }

    @Test
    void appliesUploadTimeoutWithoutRetryingEvenWhenQueryTimeoutIsLonger() throws Exception {
        var hold = new CountDownLatch(1);
        server.register(exchange -> {
            drain(exchange);
            await(hold);
        });
        Path file = write(directory, "tracking.json", "{\"frames\":[]}");
        var opener = new SpyStreamOpener();
        AnalyticsApiClient shortUploadClient = server.clientWithTimeouts(
                Duration.ofSeconds(5), Duration.ofSeconds(10), Duration.ofSeconds(1));
        try {
            var error = assertThrows(ApiClientException.class,
                    () -> shortUploadClient.uploadMatch(file, (sent, total) -> { }, opener));
            assertEquals(TIMEOUT, error.getKind());
            assertInstanceOf(HttpTimeoutException.class, error.getCause());
            assertEquals(1, server.requestCount());
            assertTrue(opener.allClosed());
        } finally {
            hold.countDown();
        }
    }

    @ParameterizedTest
    @ValueSource(ints = {400, 413, 415, 500, 200})
    void preservesHttpStatusWithoutRetryingWhenItIsNot201(int status) throws IOException {
        String reply = "{\"status\":" + status + ",\"message\":\"upload rejeitado\"}";
        server.register(exchange -> {
            drain(exchange);
            reply(exchange, status, reply);
        });
        Path file = write(directory, "tracking.json", "{\"frames\":[{\"frame_id\":1}]}");
        var error = assertThrows(ApiClientException.class,
                () -> client.uploadMatch(file, (published, total) -> { }));
        assertEquals(HTTP_ERROR, error.getKind());
        assertEquals(status, error.getStatusCode().orElseThrow());
        assertEquals("upload rejeitado", error.getApiError().orElseThrow().message());
        assertEquals(1, server.requestCount());
    }

    @Test
    void interruptsUploadDuringPublicationAndClosesStream() throws Exception {
        server.registerOk();
        Path file = write(directory, "tracking.json", "{\"frames\":[]}" + " ".repeat(128 * 1024));
        var opener = new SpyStreamOpener();
        var upload = new FutureTask<>(() -> {
            Thread caller = Thread.currentThread();
            var error = assertThrows(ApiClientException.class,
                    () -> client.uploadMatch(file, (published, total) -> caller.interrupt(), opener));
            assertEquals(INTERRUPTED, error.getKind());
            assertTrue(Thread.currentThread().isInterrupted());
            return null;
        });
        Thread worker = startUpload(upload);
        try {
            upload.get(5, TimeUnit.SECONDS);
            assertTrue(opener.allClosed());
        } finally {
            worker.interrupt();
            worker.join(5000);
        }
    }

    private record Progress(long published, long total) { }

    private record Request(String method, String path, String contentType, String contentLength, String body) { }
}
