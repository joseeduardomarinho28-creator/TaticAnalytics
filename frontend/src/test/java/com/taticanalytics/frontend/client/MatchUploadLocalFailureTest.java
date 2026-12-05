package com.taticanalytics.frontend.client;

import static com.taticanalytics.frontend.client.MatchUploadTestSupport.write;
import static com.taticanalytics.frontend.client.UploadValidationException.Kind.FILE_CHANGED;
import static com.taticanalytics.frontend.client.UploadValidationException.Kind.INVALID_FILE;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertInstanceOf;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.IOException;
import java.io.RandomAccessFile;
import java.nio.file.Files;
import java.nio.file.NoSuchFileException;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.util.concurrent.atomic.AtomicBoolean;

import com.taticanalytics.frontend.client.MatchUploadTestSupport.SpyStreamOpener;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;
import org.junit.jupiter.api.io.TempDir;

@Timeout(15)
class MatchUploadLocalFailureTest {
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
    void classifiesFileGrowthDuringPublicationAsLocalFileChanged() throws Exception {
        server.registerOk();
        Path file = write(directory, "growing.json", "{\"frames\":[]}" + " ".repeat(128 * 1024));
        var mutated = new AtomicBoolean();
        var opener = new SpyStreamOpener();

        var error = assertThrows(UploadValidationException.class,
                () -> client.uploadMatch(file, (published, total) -> {
                    if (mutated.compareAndSet(false, true)) {
                        try {
                            Files.writeString(file, "   ", StandardOpenOption.APPEND);
                        } catch (IOException ex) {
                            throw new RuntimeException(ex);
                        }
                    }
                }, opener));

        assertEquals(FILE_CHANGED, error.getKind());
        assertInstanceOf(IOException.class, error.getCause());
        assertTrue(opener.allClosed());
    }

    @Test
    void classifiesFileShrinkDuringPublicationAsLocalFileChanged() throws Exception {
        server.registerOk();
        Path file = write(directory, "shrinking.json", "{\"frames\":[]}" + " ".repeat(128 * 1024));
        var mutated = new AtomicBoolean();
        var opener = new SpyStreamOpener();

        var error = assertThrows(UploadValidationException.class,
                () -> client.uploadMatch(file, (published, total) -> {
                    if (mutated.compareAndSet(false, true)) {
                        try (var raf = new RandomAccessFile(file.toFile(), "rw")) {
                            raf.setLength(16 * 1024);
                        } catch (IOException ex) {
                            throw new RuntimeException(ex);
                        }
                    }
                }, opener));

        assertEquals(FILE_CHANGED, error.getKind());
        assertInstanceOf(IOException.class, error.getCause());
        assertTrue(opener.allClosed());
    }

    @Test
    void classifiesDisappearedFileOnOpenAsLocalFileChangedAndPreservesCause() throws Exception {
        server.registerOk();
        Path file = write(directory, "vanishing.json", "{\"frames\":[]}");
        var missing = new NoSuchFileException(file.toString());

        var error = assertThrows(UploadValidationException.class,
                () -> client.uploadMatch(file, (published, total) -> { }, path -> {
                    throw missing;
                }));

        assertEquals(FILE_CHANGED, error.getKind());
        assertSame(missing, error.getCause());
    }

    @Test
    void classifiesLocalStreamReadErrorSeparatelyFromNetworkFailure() throws Exception {
        server.registerOk();
        Path file = write(directory, "disk-error.json", "{\"frames\":[]}" + " ".repeat(128 * 1024));
        IOException diskFailure = new IOException("simulated local disk read error");
        var opener = new SpyStreamOpener(1, diskFailure);

        var error = assertThrows(UploadValidationException.class,
                () -> client.uploadMatch(file, (published, total) -> { }, opener));

        assertEquals(INVALID_FILE, error.getKind());
        assertSame(diskFailure, error.getCause());
        assertTrue(opener.allClosed());
    }

    @Test
    void propagatesRuntimeExceptionFromProgressCallbackWithOriginalCause() throws Exception {
        server.registerOk();
        Path file = write(directory, "callback-runtime.json", "{\"frames\":[]}" + " ".repeat(128 * 1024));
        var rootCause = new IOException("ui state error");
        var callbackFailure = new IllegalStateException("progress callback failed", rootCause);
        var opener = new SpyStreamOpener();

        var thrown = assertThrows(IllegalStateException.class,
                () -> client.uploadMatch(file, (published, total) -> {
                    throw callbackFailure;
                }, opener));

        assertSame(callbackFailure, thrown);
        assertSame(rootCause, thrown.getCause());
        assertTrue(opener.allClosed());
    }

    @Test
    void propagatesErrorFromProgressCallbackWithoutWrappingAsTransportFailure() throws Exception {
        server.registerOk();
        Path file = write(directory, "callback-error.json", "{\"frames\":[]}" + " ".repeat(128 * 1024));
        var callbackError = new AssertionError("fatal progress callback error");
        var opener = new SpyStreamOpener();

        var thrown = assertThrows(AssertionError.class,
                () -> client.uploadMatch(file, (published, total) -> {
                    throw callbackError;
                }, opener));

        assertSame(callbackError, thrown);
        assertTrue(opener.allClosed());
    }
}
