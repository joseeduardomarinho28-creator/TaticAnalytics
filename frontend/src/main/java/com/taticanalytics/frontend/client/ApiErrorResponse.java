package com.taticanalytics.frontend.client;

import com.fasterxml.jackson.annotation.JsonIgnoreProperties;

@JsonIgnoreProperties(ignoreUnknown = true)
public record ApiErrorResponse(
        String timestamp,
        Integer status,
        String error,
        String message) {

    public boolean hasDetails() {
        return status != null
                || (error != null && !error.isBlank())
                || (message != null && !message.isBlank());
    }
}
