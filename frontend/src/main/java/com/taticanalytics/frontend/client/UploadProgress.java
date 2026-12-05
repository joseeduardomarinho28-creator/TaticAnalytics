package com.taticanalytics.frontend.client;

/** Receives file bytes published to the HTTP client and the file size, excluding multipart framing. */
@FunctionalInterface
public interface UploadProgress {
    void onProgress(long bytesPublished, long totalBytes);
}
