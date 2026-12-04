package com.taticanalytics.frontend.client;

import java.net.URI;
import java.util.Optional;
import java.util.OptionalInt;

public class ApiClientException extends RuntimeException {

    public enum ErrorKind {
        HTTP_ERROR,
        TIMEOUT,
        CONNECTION_ERROR,
        TRANSPORT_ERROR,
        DESERIALIZATION_ERROR,
        INTERRUPTED
    }

    private final ErrorKind kind;
    private final URI requestUri;
    private final Integer statusCode;
    private final ApiErrorResponse apiError;
    private final String responseBody;

    private ApiClientException(
            ErrorKind kind,
            URI requestUri,
            Integer statusCode,
            ApiErrorResponse apiError,
            String responseBody,
            String message,
            Throwable cause) {
        super(message, cause);
        if (kind == null) {
            throw new IllegalArgumentException("O tipo de erro não pode ser nulo.");
        }
        this.kind = kind;
        this.requestUri = requestUri;
        this.statusCode = statusCode;
        this.apiError = apiError;
        this.responseBody = responseBody;
    }

    public static ApiClientException httpError(
            URI requestUri,
            int statusCode,
            ApiErrorResponse apiError,
            String responseBody) {
        StringBuilder message = new StringBuilder("Erro HTTP ").append(statusCode);
        if (requestUri != null) {
            message.append(" em ").append(requestUri);
        }
        if (apiError != null && apiError.message() != null && !apiError.message().isBlank()) {
            message.append(": ").append(apiError.message());
        } else if (apiError != null && apiError.error() != null && !apiError.error().isBlank()) {
            message.append(": ").append(apiError.error());
        }
        return new ApiClientException(
                ErrorKind.HTTP_ERROR,
                requestUri,
                statusCode,
                apiError,
                responseBody,
                message.toString(),
                null);
    }

    public static ApiClientException timeout(URI requestUri, Throwable cause) {
        String message = "Tempo limite excedido ao chamar " + requestUri;
        return new ApiClientException(ErrorKind.TIMEOUT, requestUri, null, null, null, message, cause);
    }

    public static ApiClientException connectionError(URI requestUri, Throwable cause) {
        String message = "Não foi possível conectar à API em " + requestUri;
        return new ApiClientException(ErrorKind.CONNECTION_ERROR, requestUri, null, null, null, message, cause);
    }

    public static ApiClientException transportError(URI requestUri, Throwable cause) {
        String message = "Erro de transporte HTTP ao chamar " + requestUri;
        return new ApiClientException(ErrorKind.TRANSPORT_ERROR, requestUri, null, null, null, message, cause);
    }

    public static ApiClientException deserializationError(
            URI requestUri,
            String responseBody,
            String detail,
            Throwable cause) {
        StringBuilder message = new StringBuilder("Não foi possível interpretar a resposta JSON de ")
                .append(requestUri);
        if (detail != null && !detail.isBlank()) {
            message.append(": ").append(detail);
        }
        return new ApiClientException(
                ErrorKind.DESERIALIZATION_ERROR,
                requestUri,
                null,
                null,
                responseBody,
                message.toString(),
                cause);
    }

    public static ApiClientException interrupted(URI requestUri, InterruptedException cause) {
        String message = "Requisição HTTP interrompida ao chamar " + requestUri;
        return new ApiClientException(ErrorKind.INTERRUPTED, requestUri, null, null, null, message, cause);
    }

    public ErrorKind getKind() {
        return kind;
    }

    public URI getRequestUri() {
        return requestUri;
    }

    public OptionalInt getStatusCode() {
        return statusCode != null ? OptionalInt.of(statusCode) : OptionalInt.empty();
    }

    public Optional<ApiErrorResponse> getApiError() {
        return Optional.ofNullable(apiError);
    }

    public Optional<String> getResponseBody() {
        return Optional.ofNullable(responseBody);
    }

    public boolean isClientError() {
        return statusCode != null && statusCode >= 400 && statusCode < 500;
    }

    public boolean isServerError() {
        return statusCode != null && statusCode >= 500 && statusCode < 600;
    }
}
