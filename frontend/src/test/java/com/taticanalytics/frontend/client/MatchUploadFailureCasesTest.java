package com.taticanalytics.frontend.client;

import static com.taticanalytics.frontend.client.ApiClientException.ErrorKind.CONNECTION_ERROR;
import static com.taticanalytics.frontend.client.ApiClientException.ErrorKind.DESERIALIZATION_ERROR;
import static com.taticanalytics.frontend.client.ApiClientException.ErrorKind.INTERRUPTED;
import static com.taticanalytics.frontend.client.ApiClientException.ErrorKind.TIMEOUT;
import static com.taticanalytics.frontend.client.ApiClientException.ErrorKind.TRANSPORT_ERROR;
import static com.taticanalytics.frontend.client.MatchUploadTestSupport.MATCH_ID;
import static com.taticanalytics.frontend.client.MatchUploadTestSupport.await;
import static com.taticanalytics.frontend.client.MatchUploadTestSupport.drain;
import static com.taticanalytics.frontend.client.MatchUploadTestSupport.reply;
import static com.taticanalytics.frontend.client.MatchUploadTestSupport.startUpload;
import static com.taticanalytics.frontend.client.MatchUploadTestSupport.write;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertInstanceOf;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.IOException;
import java.net.ConnectException;
import java.net.InetAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.net.SocketException;
import java.net.URI;
import java.net.http.HttpTimeoutException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Path;
import java.time.Duration;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;

import com.taticanalytics.frontend.client.MatchUploadTestSupport.SpyStreamOpener;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;

@Timeout(15)
class MatchUploadFailureCasesTest {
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
    void timesOutDeterministicallyWhenPeerAcceptsWithoutReadingAndDoesNotRetry() throws Exception {
        Path file = write(directory, "stalled.json", "{\"frames\":[]}" + " ".repeat(512 * 1024));
        var accepted = new AtomicInteger();
        var connected = new CountDownLatch(1);
        var release = new CountDownLatch(1);
        var opener = new SpyStreamOpener();

        try (var rawServer = new ServerSocket(0, 4, InetAddress.getByName("127.0.0.1"))) {
            Thread peer = new Thread(() -> {
                try (Socket socket = rawServer.accept()) {
                    accepted.incrementAndGet();
                    connected.countDown();
                    release.await(5, TimeUnit.SECONDS);
                } catch (Exception ignored) {
                    // Server socket closed on test teardown.
                }
            }, "stalled-upload-peer");
            peer.setDaemon(true);
            peer.start();
            try {
                URI rawUrl = URI.create("http://127.0.0.1:" + rawServer.getLocalPort());
                AnalyticsApiClient shortUploadClient = new AnalyticsApiClient(new AnalyticsApiConfig(
                        rawUrl, Duration.ofSeconds(5), Duration.ofSeconds(10), Duration.ofSeconds(1)));

                var error = assertThrows(ApiClientException.class,
                        () -> shortUploadClient.uploadMatch(file, (sent, total) -> { }, opener));
                assertEquals(TIMEOUT, error.getKind());
                assertInstanceOf(HttpTimeoutException.class, error.getCause());
                assertTrue(connected.await(5, TimeUnit.SECONDS));
                assertEquals(1, accepted.get());
                assertTrue(opener.allClosed());
            } finally {
                release.countDown();
                rawServer.close();
                peer.join(5000);
            }
        }
    }

    @Test
    void reportsConnectionRefusedAsConnectionError() throws IOException {
        Path file = write(directory, "tracking.json", "{\"frames\":[]}");
        server.stopServer();

        var error = assertThrows(ApiClientException.class,
                () -> client.uploadMatch(file, (published, total) -> { }));

        assertEquals(CONNECTION_ERROR, error.getKind());
        assertInstanceOf(ConnectException.class, error.getCause());
        assertTrue(error.getStatusCode().isEmpty());
    }

    @Test
    void keepsConnectionClosedWithoutResponseAsTransportErrorNotFileTooLarge() throws Exception {
        server.register(MatchUploadTestSupport::drain);
        Path file = write(directory, "tracking.json", "{\"frames\":[]}");
        var opener = new SpyStreamOpener();

        var error = assertThrows(ApiClientException.class,
                () -> client.uploadMatch(file, (published, total) -> { }, opener));

        assertEquals(TRANSPORT_ERROR, error.getKind());
        assertTrue(error.getStatusCode().isEmpty());
        assertNotNull(error.getCause());
        assertTrue(opener.allClosed());
    }

    @Test
    void keepsAbruptSocketResetMidUploadAsTransportErrorNotFileTooLarge() throws Exception {
        Path file = write(directory, "reset.json", "{\"frames\":[]}" + " ".repeat(512 * 1024));
        var streamingStarted = new CountDownLatch(1);
        var opener = new SpyStreamOpener();

        try (var rawServer = new ServerSocket(0, 4, InetAddress.getByName("127.0.0.1"))) {
            Thread peer = new Thread(() -> {
                try (Socket socket = rawServer.accept()) {
                    streamingStarted.await(5, TimeUnit.SECONDS);
                    socket.getInputStream().read(new byte[1024]);
                    socket.setSoLinger(true, 0);
                } catch (Exception ignored) {
                    // Expected on forced reset.
                }
            }, "reset-upload-peer");
            peer.setDaemon(true);
            peer.start();
            try {
                URI rawUrl = URI.create("http://127.0.0.1:" + rawServer.getLocalPort());
                var rawClient = new AnalyticsApiClient(AnalyticsApiConfig.of(rawUrl));

                var error = assertThrows(ApiClientException.class,
                        () -> rawClient.uploadMatch(file, (sent, total) -> streamingStarted.countDown(), opener));
                assertEquals(TRANSPORT_ERROR, error.getKind());
                assertTrue(error.getStatusCode().isEmpty());
                assertInstanceOf(IOException.class, error.getCause());
                assertTrue(opener.allClosed());
            } finally {
                streamingStarted.countDown();
                rawServer.close();
                peer.join(5000);
            }
        }
    }

    @ParameterizedTest
    @ValueSource(strings = {"", "null", "{}", "{\"matchId\":null}", "{\"matchId\":19}",
            "{\"matchId\":\" \"}", "{\"matchId\":\"some-id\"} {}", "{\"matchId\":\"not-a-uuid\"}",
            "{\"matchId\":\"1-1-1-1-1\"}", "{\"matchId\":\" d397f39a-cf9c-4f65-b376-96ce5d0bbfc8 \"}",
            "{\"matchId\":\"d397f39acf9c4f65b37696ce5d0bbfc8\"}"})
    void rejectsUnusableCreatedResponse(String body) throws IOException {
        server.register(exchange -> {
            drain(exchange);
            reply(exchange, 201, body);
        });
        Path file = write(directory, "tracking.json", "{\"frames\":[]}");

        var error = assertThrows(ApiClientException.class,
                () -> client.uploadMatch(file, (published, total) -> { }));

        assertEquals(DESERIALIZATION_ERROR, error.getKind());
    }

    @ParameterizedTest
    @ValueSource(ints = {201, 500})
    void appliesUploadDeadlineToResponseThatStallsAfterHeadersAndClosesTheConnection(int status) throws Exception {
        Path file = write(directory, "stalled-body.json", "{\"frames\":[]}");
        var opener = new SpyStreamOpener();

        try (var peer = new StallingResponsePeer(status)) {
            AnalyticsApiClient shortUploadClient = new AnalyticsApiClient(new AnalyticsApiConfig(
                    peer.url(), Duration.ofSeconds(5), Duration.ofSeconds(10), Duration.ofSeconds(1)));
            var upload = new FutureTask<>(() -> assertThrows(ApiClientException.class,
                    () -> shortUploadClient.uploadMatch(file, (sent, total) -> { }, opener)));
            Thread worker = startUpload(upload);
            try {
                ApiClientException error = upload.get(5, TimeUnit.SECONDS);
                assertEquals(TIMEOUT, error.getKind());
                assertInstanceOf(HttpTimeoutException.class, error.getCause());
                assertTrue(opener.allClosed());
                assertTrue(peer.clientClosed.await(5, TimeUnit.SECONDS), "The abandoned exchange stayed open");
                assertEquals(1, peer.accepted.get());
            } finally {
                worker.interrupt();
                worker.join(5000);
            }
        }
    }

    @Test
    void interruptsUploadWhileResponseBodyIsStalled() throws Exception {
        Path file = write(directory, "interrupted-body.json", "{\"frames\":[]}");

        try (var peer = new StallingResponsePeer(201)) {
            AnalyticsApiClient rawClient = new AnalyticsApiClient(AnalyticsApiConfig.of(peer.url()));
            var upload = new FutureTask<>(() -> {
                var error = assertThrows(ApiClientException.class,
                        () -> rawClient.uploadMatch(file, (sent, total) -> { }));
                assertEquals(INTERRUPTED, error.getKind());
                assertTrue(Thread.currentThread().isInterrupted());
                return null;
            });
            Thread worker = startUpload(upload);
            try {
                assertTrue(peer.responseStarted.await(5, TimeUnit.SECONDS));
                worker.interrupt();
                upload.get(5, TimeUnit.SECONDS);
                assertTrue(peer.clientClosed.await(5, TimeUnit.SECONDS), "The abandoned exchange stayed open");
            } finally {
                worker.interrupt();
                worker.join(5000);
            }
        }
    }

    @Test
    void interruptBeforeValidationPreventsSending() throws Exception {
        server.registerOk();
        Path file = write(directory, "tracking.json", "{\"frames\":[]}");
        var upload = new FutureTask<>(() -> {
            Thread.currentThread().interrupt();
            var error = assertThrows(ApiClientException.class,
                    () -> client.uploadMatch(file, (published, total) -> { }));
            assertEquals(INTERRUPTED, error.getKind());
            assertTrue(Thread.currentThread().isInterrupted());
            return null;
        });
        Thread worker = startUpload(upload);
        try {
            upload.get(5, TimeUnit.SECONDS);
            assertEquals(0, server.requestCount());
        } finally {
            worker.interrupt();
            worker.join(5000);
        }
    }

    @Test
    void interruptsUploadWhileWaitingForServerAndClosesStream() throws Exception {
        var bodyReceived = new CountDownLatch(1);
        var releaseServer = new CountDownLatch(1);
        server.register(exchange -> {
            drain(exchange);
            bodyReceived.countDown();
            await(releaseServer);
        });
        Path file = write(directory, "tracking.json", "{\"frames\":[]}");
        var opener = new SpyStreamOpener();
        var upload = new FutureTask<>(() -> {
            var error = assertThrows(ApiClientException.class,
                    () -> client.uploadMatch(file, (published, total) -> { }, opener));
            assertEquals(INTERRUPTED, error.getKind());
            assertTrue(Thread.currentThread().isInterrupted());
            return null;
        });
        Thread worker = startUpload(upload);
        try {
            assertTrue(bodyReceived.await(5, TimeUnit.SECONDS));
            worker.interrupt();
            upload.get(5, TimeUnit.SECONDS);
            assertTrue(opener.allClosed());
        } finally {
            releaseServer.countDown();
            worker.interrupt();
            worker.join(5000);
        }
    }

    @Test
    void uploadsFileAboveFormer20MiBLimitAndClosesStream() throws Exception {
        server.registerOk();
        Path file = write(directory, "large.json", "{\"frames\":[]}");
        TrackingFileValidatorTest.pad(file, 21L * 1024 * 1024);
        var opener = new SpyStreamOpener();

        assertEquals(MATCH_ID, client.uploadMatch(file, (published, total) -> { }, opener));
        assertTrue(opener.allClosed());
    }

    @Test
    void uploadDeadlineGrowsWithFileSize() {
        Duration base = Duration.ofSeconds(60);

        assertEquals(base, AnalyticsApiClient.uploadDeadline(base, 1024 * 1024 - 1));
        assertEquals(Duration.ofSeconds(700),
                AnalyticsApiClient.uploadDeadline(base, TrackingFileValidator.MAX_FILE_BYTES));
    }

    @Test
    void largeFileMayOutliveTheBaseUploadTimeout() throws Exception {
        server.register(exchange -> {
            drain(exchange);
            try {
                Thread.sleep(1500);
            } catch (InterruptedException ex) {
                Thread.currentThread().interrupt();
            }
            reply(exchange, 201, MatchUploadTestSupport.CREATED);
        });
        Path file = write(directory, "slow.json", "{\"frames\":[]}");
        TrackingFileValidatorTest.pad(file, 8L * 1024 * 1024);
        AnalyticsApiClient shortBase = server.clientWithTimeouts(
                Duration.ofSeconds(5), Duration.ofSeconds(10), Duration.ofSeconds(1));

        assertEquals(MATCH_ID, shortBase.uploadMatch(file, (published, total) -> { }));
    }

    /** Sends response headers and one body byte, then waits for the client to drop the connection. */
    private static final class StallingResponsePeer implements AutoCloseable {
        private final ServerSocket server = new ServerSocket(0, 4, InetAddress.getByName("127.0.0.1"));
        private final AtomicInteger accepted = new AtomicInteger();
        private final CountDownLatch responseStarted = new CountDownLatch(1);
        private final CountDownLatch clientClosed = new CountDownLatch(1);
        private final Thread thread;
        private volatile Socket connection;

        private StallingResponsePeer(int status) throws IOException {
            thread = new Thread(() -> serve(status), "stalling-response-peer");
            thread.setDaemon(true);
            thread.start();
        }

        private URI url() {
            return URI.create("http://127.0.0.1:" + server.getLocalPort());
        }

        private void serve(int status) {
            try (Socket socket = server.accept()) {
                connection = socket;
                accepted.incrementAndGet();
                var input = socket.getInputStream();
                var received = new StringBuilder();
                // The multipart body of these small files ends with the closing boundary.
                while (!received.toString().endsWith("--\r\n")) {
                    int next = input.read();
                    if (next == -1) {
                        return;
                    }
                    received.append((char) next);
                }
                socket.getOutputStream().write(("HTTP/1.1 " + status
                        + " Stalled\r\nContent-Type: application/json\r\nContent-Length: 100\r\n\r\n{")
                        .getBytes(StandardCharsets.US_ASCII));
                socket.getOutputStream().flush();
                responseStarted.countDown();
                try {
                    while (input.read() != -1) {
                        // Wait for end of stream.
                    }
                } catch (SocketException reset) {
                    // A reset also means the client dropped the connection.
                }
                clientClosed.countDown();
            } catch (IOException ignored) {
                // Server socket closed on test teardown.
            }
        }

        @Override
        public void close() throws Exception {
            server.close();
            Socket socket = connection;
            if (socket != null && clientClosed.getCount() > 0) {
                socket.close();
            }
            thread.join(5000);
        }
    }
}
