package com.taticanalytics.frontend.client;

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
import java.nio.file.Path;
import java.util.concurrent.Flow;

import com.taticanalytics.frontend.client.TrackingFileValidator.ValidatedFile;

final class MatchUploadBody implements AutoCloseable {
    @FunctionalInterface
    interface StreamOpener {
        InputStream open(Path file) throws IOException;
    }

    private final ValidatedFile validated;
    private final StreamOpener streamOpener;
    private final BodyPublisher publisher;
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
            openStream = streamOpener.open(validated.path());
            return openStream;
        } catch (IOException ex) {
            throw new UncheckedIOException(ex);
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
                    if (published > contentLength()) {
                        subscription.cancel();
                        downstream.onError(new IOException("File grew during upload."));
                        return;
                    }
                    try {
                        report(published);
                    } catch (RuntimeException ex) {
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
