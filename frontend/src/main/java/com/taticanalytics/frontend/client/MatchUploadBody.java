package com.taticanalytics.frontend.client;

import static com.taticanalytics.frontend.text.UiText.text;
import static com.taticanalytics.frontend.client.UploadValidationException.Kind.FILE_CHANGED;
import static com.taticanalytics.frontend.client.UploadValidationException.Kind.INVALID_FILE;
import static java.net.http.HttpRequest.BodyPublishers.concat;
import static java.net.http.HttpRequest.BodyPublishers.fromPublisher;
import static java.net.http.HttpRequest.BodyPublishers.ofInputStream;
import static java.net.http.HttpRequest.BodyPublishers.ofString;

import java.io.IOException;
import java.io.InputStream;
import java.io.UncheckedIOException;
import java.net.http.HttpRequest.BodyPublisher;
import java.nio.ByteBuffer;
import java.nio.file.Files;
import java.nio.file.NoSuchFileException;
import java.nio.file.Path;
import java.util.concurrent.Flow;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicReference;

import com.taticanalytics.frontend.client.TrackingFileValidator.ValidatedFile;

final class MatchUploadBody implements AutoCloseable {
    @FunctionalInterface
    interface StreamOpener {
        InputStream open(Path file) throws IOException;
    }

    private final ValidatedFile validated;
    private final StreamOpener streamOpener;
    private final BodyPublisher publisher;
    private final AtomicReference<Throwable> localFailure = new AtomicReference<>();
    private InputStream openStream;
    private volatile boolean closed;

    private MatchUploadBody(
            ValidatedFile validated, String boundary, UploadProgress progress, StreamOpener streamOpener) {
        this.validated = validated;
        this.streamOpener = streamOpener;
        // Keep multipart headers ASCII and prevent the filename from introducing header syntax.
        String filename = validated.path().getFileName().toString().replaceAll("[^A-Za-z0-9 ._-]", "_");
        String header = "--" + boundary + "\r\n"
                + "Content-Disposition: form-data; name=\"file\"; filename=\"" + filename + "\"\r\n"
                + "Content-Type: application/json\r\n\r\n";
        BodyPublisher fileBody = fromPublisher(ofInputStream(this::openFile), validated.size());
        publisher = concat(ofString(header), new ProgressPublisher(fileBody, progress),
                ofString("\r\n--" + boundary + "--\r\n"));
    }

    static MatchUploadBody prepare(Path file, String boundary, UploadProgress progress) throws InterruptedException {
        return prepare(file, boundary, progress, Files::newInputStream);
    }

    static MatchUploadBody prepare(
            Path file, String boundary, UploadProgress progress, StreamOpener streamOpener) throws InterruptedException {
        return new MatchUploadBody(TrackingFileValidator.validate(file), boundary, progress, streamOpener);
    }

    BodyPublisher publisher() {
        return publisher;
    }

    long fileSize() {
        return validated.size();
    }

    Throwable localFailure() {
        return localFailure.get();
    }

    private void recordLocalFailure(Throwable failure) {
        localFailure.compareAndSet(null, failure);
    }

    private synchronized InputStream openFile() {
        try {
            if (closed) {
                throw new IOException("Upload has already been closed.");
            }
            if (openStream != null) {
                openStream.close();
                openStream = null;
            }
            TrackingFileValidator.verifyUnchanged(validated);
            openStream = new TrackingFileInputStream(streamOpener.open(validated.path()), validated.size());
            return openStream;
        } catch (UploadValidationException ex) {
            recordLocalFailure(ex);
            throw new UncheckedIOException(new IOException(ex.getMessage(), ex));
        } catch (NoSuchFileException ex) {
            if (!closed) {
                recordLocalFailure(new UploadValidationException(
                        FILE_CHANGED, text("upload.file.removedOrChanged"), ex));
            }
            throw new UncheckedIOException(ex);
        } catch (IOException ex) {
            if (!closed) {
                recordLocalFailure(new UploadValidationException(
                        INVALID_FILE, text("upload.file.readDuringSend"), ex));
            }
            throw new UncheckedIOException(ex);
        } catch (SecurityException ex) {
            recordLocalFailure(new UploadValidationException(
                    INVALID_FILE, text("upload.file.readDuringSend"), ex));
            throw ex;
        }
    }

    @Override
    public synchronized void close() throws IOException {
        // HttpClient.send can return from interruption or timeout before the publisher releases the file.
        closed = true;
        InputStream stream = openStream;
        openStream = null;
        if (stream != null) {
            stream.close();
        }
    }

    private final class TrackingFileInputStream extends InputStream {
        private final InputStream delegate;
        private final long expectedSize;
        private final AtomicBoolean streamClosed = new AtomicBoolean();
        private long bytesRead;

        private TrackingFileInputStream(InputStream delegate, long expectedSize) {
            this.delegate = delegate;
            this.expectedSize = expectedSize;
        }

        @Override
        public int read() throws IOException {
            byte[] single = new byte[1];
            int count = read(single, 0, 1);
            return count == -1 ? -1 : single[0] & 0xFF;
        }

        @Override
        public int read(byte[] buffer, int offset, int length) throws IOException {
            if (length == 0) {
                return 0;
            }
            int count;
            try {
                count = delegate.read(buffer, offset, length);
            } catch (IOException ex) {
                if (!closed) {
                    recordLocalFailure(new UploadValidationException(
                            INVALID_FILE, text("upload.file.readDuringSend"), ex));
                }
                throw ex;
            }
            if (count == -1) {
                if (!closed && bytesRead < expectedSize) {
                    failFileChanged("File shrank during upload (" + bytesRead + " of " + expectedSize + " bytes).");
                }
                return -1;
            }
            bytesRead += count;
            if (!closed && bytesRead > expectedSize) {
                failFileChanged("File grew during upload beyond " + expectedSize + " bytes.");
            }
            return count;
        }

        @Override
        public void close() throws IOException {
            if (streamClosed.compareAndSet(false, true)) {
                delegate.close();
            }
        }

        private void failFileChanged(String detail) throws IOException {
            IOException cause = new IOException(detail);
            recordLocalFailure(new UploadValidationException(
                    FILE_CHANGED, text("upload.file.changedDuringSend"), cause));
            close();
            throw cause;
        }
    }

    private final class ProgressPublisher implements BodyPublisher {
        private final BodyPublisher file;
        private final UploadProgress progress;
        private long reported;

        private ProgressPublisher(BodyPublisher file, UploadProgress progress) {
            this.file = file;
            this.progress = progress;
        }

        @Override
        public long contentLength() {
            return file.contentLength();
        }

        @Override
        public void subscribe(Flow.Subscriber<? super ByteBuffer> downstream) {
            file.subscribe(new Flow.Subscriber<ByteBuffer>() {
                private Flow.Subscription subscription;
                private long published;

                @Override
                public void onSubscribe(Flow.Subscription upstream) {
                    subscription = upstream;
                    downstream.onSubscribe(upstream);
                }

                @Override
                public void onNext(ByteBuffer buffer) {
                    published += buffer.remaining();
                    try {
                        report(published);
                    } catch (Throwable ex) {
                        recordLocalFailure(ex);
                        subscription.cancel();
                        downstream.onError(ex);
                        return;
                    }
                    downstream.onNext(buffer);
                }

                @Override
                public void onError(Throwable error) {
                    downstream.onError(error);
                }

                @Override
                public void onComplete() {
                    downstream.onComplete();
                }
            });
        }

        private synchronized void report(long published) {
            if (published > reported) {
                reported = published;
                progress.onProgress(published, contentLength());
            }
        }
    }
}
