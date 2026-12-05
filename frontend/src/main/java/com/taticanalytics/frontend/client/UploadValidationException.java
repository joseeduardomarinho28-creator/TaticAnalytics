package com.taticanalytics.frontend.client;

/** Local file validation or publication failure for tracking match uploads. */
public final class UploadValidationException extends IllegalArgumentException {
    public enum Kind { INVALID_FILE, FILE_TOO_LARGE, FILE_CHANGED }

    private final Kind kind;

    UploadValidationException(Kind kind, String message, Throwable cause) {
        super(message, cause);
        this.kind = kind;
    }

    public Kind getKind() {
        return kind;
    }
}
