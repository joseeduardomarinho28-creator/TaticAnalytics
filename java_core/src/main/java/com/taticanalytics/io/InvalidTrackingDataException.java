package com.taticanalytics.io;

import java.io.IOException;

/**
 * Signals that tracking input failed JSON decoding or v1 contract validation,
 * as opposed to an underlying stream or filesystem I/O failure.
 */
public class InvalidTrackingDataException extends IOException {

    public InvalidTrackingDataException(String message) {
        super(message);
    }

    public InvalidTrackingDataException(String message, Throwable cause) {
        super(message, cause);
    }
}
