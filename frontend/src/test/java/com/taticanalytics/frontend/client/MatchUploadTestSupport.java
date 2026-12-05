package com.taticanalytics.frontend.client;

import java.io.FilterInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;

import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpHandler;
import com.sun.net.httpserver.HttpServer;

final class MatchUploadTestSupport implements AutoCloseable {
    static final String ROUTE = "/api/v1/analytics/matches";
    static final String MATCH_ID = "d397f39a-cf9c-4f65-b376-96ce5d0bbfc8";
    static final String CREATED = "{\"matchId\":\"" + MATCH_ID + "\"}";

    private final AtomicInteger requests = new AtomicInteger();
    private final HttpServer server;
    private final ExecutorService executor;
    private final URI baseUrl;

    private MatchUploadTestSupport(HttpServer server, ExecutorService executor) {
        this.server = server;
        this.executor = executor;
        this.baseUrl = URI.create("http://127.0.0.1:" + server.getAddress().getPort());
    }

    static MatchUploadTestSupport start() throws IOException {
        HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        ExecutorService executor = Executors.newCachedThreadPool(task -> {
            Thread thread = new Thread(task, "match-upload-stub");
            thread.setDaemon(true);
            return thread;
        });
        server.setExecutor(executor);
        server.start();
        return new MatchUploadTestSupport(server, executor);
    }

    URI baseUrl() { return baseUrl; }
    int requestCount() { return requests.get(); }
    void stopServer() { server.stop(0); }

    AnalyticsApiClient client() {
        return new AnalyticsApiClient(AnalyticsApiConfig.of(baseUrl));
    }

    AnalyticsApiClient clientWithTimeouts(Duration connect, Duration request, Duration upload) {
        return new AnalyticsApiClient(new AnalyticsApiConfig(baseUrl, connect, request, upload));
    }

    void registerOk() {
        register(exchange -> {
            drain(exchange);
            reply(exchange, 201, CREATED);
        });
    }

    void register(HttpHandler handler) {
        registerPath(ROUTE, handler);
    }

    void registerPath(String path, HttpHandler handler) {
        server.createContext(path, exchange -> {
            requests.incrementAndGet();
            try (exchange) {
                handler.handle(exchange);
            }
        });
    }

    @Override
    public void close() throws InterruptedException {
        server.stop(0);
        executor.shutdownNow();
        executor.awaitTermination(5, TimeUnit.SECONDS);
    }

    static Path write(Path directory, String filename, String content) throws IOException {
        return Files.writeString(directory.resolve(filename), content);
    }

    static void drain(HttpExchange exchange) throws IOException {
        exchange.getRequestBody().transferTo(OutputStream.nullOutputStream());
    }

    static void reply(HttpExchange exchange, int status, String body) throws IOException {
        byte[] bytes = body.getBytes(StandardCharsets.UTF_8);
        exchange.getResponseHeaders().set("Content-Type", "application/json");
        exchange.sendResponseHeaders(status, bytes.length == 0 ? -1 : bytes.length);
        if (bytes.length > 0) {
            exchange.getResponseBody().write(bytes);
        }
    }

    static Thread startUpload(FutureTask<?> upload) {
        Thread worker = new Thread(upload, "match-upload-test");
        worker.setDaemon(true);
        worker.start();
        return worker;
    }

    static void await(CountDownLatch latch) throws IOException {
        try {
            if (!latch.await(5, TimeUnit.SECONDS)) {
                throw new IOException("Test server timed out waiting for release");
            }
        } catch (InterruptedException ex) {
            Thread.currentThread().interrupt();
            throw new IOException(ex);
        }
    }

    static final class SpyStreamOpener implements MatchUploadBody.StreamOpener {
        private final AtomicInteger opened = new AtomicInteger();
        private final AtomicInteger closed = new AtomicInteger();
        private final int failAfterReads;
        private final IOException readFailure;

        SpyStreamOpener() { this(-1, null); }

        SpyStreamOpener(int failAfterReads, IOException readFailure) {
            this.failAfterReads = failAfterReads;
            this.readFailure = readFailure;
        }

        @Override
        public InputStream open(Path file) throws IOException {
            InputStream delegate = Files.newInputStream(file);
            opened.incrementAndGet();
            return new FilterInputStream(delegate) {
                private int reads;
                private boolean released;

                @Override
                public int read(byte[] b, int off, int len) throws IOException {
                    if (readFailure != null && reads++ >= failAfterReads) {
                        throw readFailure;
                    }
                    return super.read(b, off, len);
                }

                @Override
                public synchronized void close() throws IOException {
                    // Count releases per stream, not repeated close calls from the HTTP client.
                    if (!released) {
                        released = true;
                        closed.incrementAndGet();
                    }
                    super.close();
                }
            };
        }

        boolean allClosed() { return opened.get() > 0 && opened.get() == closed.get(); }
    }
}
