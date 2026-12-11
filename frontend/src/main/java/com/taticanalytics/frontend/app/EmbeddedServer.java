package com.taticanalytics.frontend.app;

import java.io.IOException;
import java.net.ConnectException;
import java.net.InetSocketAddress;
import java.net.Proxy;
import java.net.Socket;
import java.net.URI;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.time.Duration;

import com.taticanalytics.frontend.client.AnalyticsApiClient;
import com.taticanalytics.frontend.client.AnalyticsApiConfig;
import com.taticanalytics.frontend.client.ApiClientException;

/** The Windows image can own a local server for the lifetime of its desktop process. */
final class EmbeddedServer implements AutoCloseable {
    static final String ENABLED_PROPERTY = "taticanalytics.embedded-server";
    static final URI BASE_URL = URI.create("http://127.0.0.1:8080");

    private static final Duration PROBE_TIMEOUT = Duration.ofSeconds(2);
    private static final Duration STARTUP_TIMEOUT = Duration.ofSeconds(30);

    private final Path appDirectory;
    private final Path logDirectory;
    private volatile Process ownedProcess;
    private volatile boolean closed;

    EmbeddedServer(Path appDirectory, Path logDirectory) {
        this.appDirectory = appDirectory;
        this.logDirectory = logDirectory;
    }

    static boolean isEnabled(boolean packaged, String externalUrl, String urlProperty) {
        return packaged && externalUrl == null && (urlProperty == null || urlProperty.isBlank());
    }

    /** Runs on a worker thread. A server that is already responding is never kept as an owned process. */
    void ensureReady() throws IOException, InterruptedException {
        AnalyticsApiClient probe = newProbe(BASE_URL);
        switch (probePort(BASE_URL, probe)) {
            case COMPATIBLE -> { return; }
            case OCCUPIED -> throw new PortInUse();
            case AVAILABLE -> { /* Start the bundled server. */ }
        }

        Path log = null;
        Process child = null;
        boolean ready = false;
        try {
            if (closed || Thread.currentThread().isInterrupted()) {
                throw new InterruptedException();
            }
            Files.createDirectories(logDirectory);
            log = Files.createTempFile(logDirectory, "server-", ".log");
            child = start(log);
            ownedProcess = child;
            long deadline = System.nanoTime() + STARTUP_TIMEOUT.toNanos();
            while (!closed && System.nanoTime() - deadline < 0) {
                if (!child.isAlive()) {
                    // Another desktop process may have won the race for the port.
                    switch (probePort(BASE_URL, probe)) {
                        case COMPATIBLE -> { return; }
                        case OCCUPIED -> throw new PortInUse();
                        case AVAILABLE -> throw new IOException("Server exited with code " + child.exitValue());
                    }
                }
                if (probePort(BASE_URL, probe) == PortStatus.COMPATIBLE && child.isAlive()) {
                    ready = true;
                    return;
                }
                Thread.sleep(200);
            }
            if (closed) {
                throw new InterruptedException();
            }
            throw new IOException("Server startup timed out");
        } catch (PortInUse error) {
            throw error;
        } catch (IOException error) {
            if (log != null && child == null) {
                try {
                    Files.writeString(log, error + System.lineSeparator(), StandardOpenOption.APPEND);
                } catch (IOException logError) {
                    error.addSuppressed(logError);
                }
            }
            throw new StartFailed(log, error);
        } finally {
            if (child != null && !ready) {
                child.destroyForcibly();
                closePipe(child);
                ownedProcess = null;
            }
        }
    }

    private Process start(Path log) throws IOException {
        Path java = Path.of(System.getProperty("java.home"), "bin", "javaw.exe");
        Path jar = appDirectory.resolve("server/TaticAnalyticsServer.jar");
        if (!Files.isRegularFile(java) || !Files.isRegularFile(jar)) {
            throw new IOException("Missing embedded Java or server JAR");
        }
        return new ProcessBuilder(java.toString(), "-Dtaticanalytics.server.parent-pipe=true",
                "-jar", jar.toString(), "--server.address=" + BASE_URL.getHost(),
                "--server.port=" + BASE_URL.getPort(), "--spring.config.location=classpath:/application.properties")
                .directory(logDirectory.toFile())
                .redirectErrorStream(true)
                .redirectOutput(ProcessBuilder.Redirect.appendTo(log.toFile()))
                .start();
    }

    static AnalyticsApiClient newProbe(URI baseUrl) {
        return new AnalyticsApiClient(new AnalyticsApiConfig(baseUrl, PROBE_TIMEOUT, PROBE_TIMEOUT));
    }

    static PortStatus probePort(URI baseUrl, AnalyticsApiClient probe) throws IOException, InterruptedException {
        try (Socket socket = new Socket(Proxy.NO_PROXY)) {
            socket.connect(new InetSocketAddress(baseUrl.getHost(), baseUrl.getPort()),
                    (int) PROBE_TIMEOUT.toMillis());
        } catch (ConnectException refused) {
            return PortStatus.AVAILABLE;
        }
        try {
            probe.checkCompatibility();
            return PortStatus.COMPATIBLE;
        } catch (ApiClientException error) {
            if (error.getKind() == ApiClientException.ErrorKind.INTERRUPTED) {
                throw (InterruptedException) error.getCause();
            }
            return PortStatus.OCCUPIED;
        }
    }

    @Override
    public void close() {
        closed = true;
        Process child = ownedProcess;
        if (child != null) {
            closePipe(child);
        }
    }

    private static void closePipe(Process child) {
        try {
            child.getOutputStream().close();
        } catch (IOException error) {
            child.destroyForcibly();
        }
    }

    enum PortStatus { AVAILABLE, COMPATIBLE, OCCUPIED }

    static final class PortInUse extends IOException {}

    static final class StartFailed extends IOException {
        final Path log;

        StartFailed(Path log, IOException cause) {
            super(cause);
            this.log = log;
        }
    }
}
