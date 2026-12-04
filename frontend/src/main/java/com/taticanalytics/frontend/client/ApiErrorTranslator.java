package com.taticanalytics.frontend.client;

import java.lang.System.Logger.Level;
import java.net.URI;
import java.util.Locale;
import java.util.Set;
import java.util.concurrent.CompletionException;
import java.util.concurrent.ExecutionException;

/**
 * Translates analytics API failures into messages for the Portuguese UI.
 *
 * <p>The stats endpoint returns HTTP 200 with zero-valued stats for an unknown player ID.
 * A successful result is preserved even when all metrics are zero. The HTTP 404 message
 * applies when the server actually returns that status.
 */
public final class ApiErrorTranslator {
    private static final System.Logger LOGGER = System.getLogger(ApiErrorTranslator.class.getName());
    private static final int MAX_BACKEND_MESSAGE_LENGTH = 300;
    private static final int MAX_ASYNC_WRAPPERS = 10;

    private static final Set<String> GENERIC_HTTP_REASONS = Set.of(
            "no message available", "bad request", "unauthorized", "forbidden", "not found",
            "method not allowed", "conflict", "unprocessable entity", "too many requests");

    private ApiErrorTranslator() {
    }

    /** Returns UI text without writing a log entry. */
    public static String userMessage(Throwable error) {
        return formatUserMessage(unwrap(error));
    }

    /**
     * Logs one technical summary and returns UI text. Call once where the application handles
     * the failure. The log uses the error classification, HTTP status, server origin and cause
     * type. Raw exception messages and response content are excluded.
     */
    public static String report(Throwable error) {
        return report(error, LOGGER);
    }

    static String report(Throwable error, System.Logger logger) {
        Throwable failure = unwrap(error);
        Level level = Level.ERROR;
        if (failure instanceof ApiClientException apiError) {
            level = switch (apiError.getKind()) {
                case HTTP_ERROR -> apiError.isClientError() ? Level.WARNING : Level.ERROR;
                case TIMEOUT, CONNECTION_ERROR, TRANSPORT_ERROR -> Level.WARNING;
                case DESERIALIZATION_ERROR -> Level.ERROR;
                case INTERRUPTED -> Level.INFO;
            };
        }
        logger.log(level, formatDiagnostic(failure));
        return formatUserMessage(failure);
    }

    private static String formatUserMessage(Throwable failure) {
        if (!(failure instanceof ApiClientException error)) {
            return "Ocorreu um erro inesperado. Tente novamente.";
        }
        return switch (error.getKind()) {
            case HTTP_ERROR -> httpMessage(error);
            case TIMEOUT -> "O servidor demorou demais para responder. Tente novamente.";
            case CONNECTION_ERROR -> "Não foi possível conectar ao servidor de análises. "
                    + "Verifique se o servidor está em execução e se o endereço configurado está correto.";
            case TRANSPORT_ERROR -> "A comunicação com o servidor falhou. "
                    + "Verifique a conexão e tente novamente.";
            case DESERIALIZATION_ERROR -> "O servidor enviou uma resposta que o aplicativo não conseguiu interpretar.";
            case INTERRUPTED -> "A operação foi interrompida. Tente novamente.";
        };
    }

    private static String httpMessage(ApiClientException error) {
        int status = error.getStatusCode().orElseThrow();
        String http = " (HTTP " + status + ")";
        if (error.isServerError()) {
            return "O servidor de análises encontrou um erro" + http + ". Tente novamente em instantes.";
        }
        if (!error.isClientError()) {
            return "O servidor devolveu uma resposta inesperada" + http + ". Verifique o endereço configurado.";
        }
        String message = switch (status) {
            case 400 -> "A solicitação é inválida";
            case 401, 403 -> "Acesso não autorizado";
            case 404 -> "O recurso solicitado não foi encontrado";
            default -> "A solicitação não foi aceita";
        };
        String fallback = switch (status) {
            case 400 -> ". Revise os valores informados.";
            case 401, 403, 404 -> ".";
            default -> ". Revise os dados e tente novamente.";
        };
        return message + http + error.getApiError()
                .map(ApiErrorTranslator::usefulDetail)
                .map(detail -> ": " + detail)
                .orElse(fallback);
    }

    private static String usefulDetail(ApiErrorResponse error) {
        if (error.message() == null) {
            return null;
        }
        String detail = singleLine(error.message());
        if (detail.isEmpty() || detail.length() > MAX_BACKEND_MESSAGE_LENGTH
                || detail.startsWith("<")
                || GENERIC_HTTP_REASONS.contains(detail.toLowerCase(Locale.ROOT))
                || (error.error() != null && detail.equalsIgnoreCase(singleLine(error.error())))) {
            return null;
        }
        return detail;
    }

    private static String singleLine(String text) {
        return text.replaceAll("[\\p{Z}\\p{Cc}\\p{Cf}]+", " ").strip();
    }

    private static Throwable unwrap(Throwable failure) {
        for (int depth = 0; depth < MAX_ASYNC_WRAPPERS
                && (failure instanceof CompletionException || failure instanceof ExecutionException); depth++) {
            failure = failure.getCause();
        }
        return failure;
    }

    private static String formatDiagnostic(Throwable failure) {
        if (!(failure instanceof ApiClientException error)) {
            return "Unexpected failure: type=" + (failure == null ? "unknown" : failure.getClass().getName());
        }
        StringBuilder summary = new StringBuilder("API request failed: kind=").append(error.getKind());
        error.getStatusCode().ifPresent(status -> summary.append(" status=").append(status));
        summary.append(" origin=").append(serverOrigin(error.getRequestUri()));
        if (error.getCause() != null) {
            summary.append(" cause=").append(error.getCause().getClass().getName());
        }
        return summary.toString();
    }

    private static String serverOrigin(URI uri) {
        if (uri == null || uri.getScheme() == null || uri.getHost() == null) {
            return "unknown";
        }
        String port = uri.getPort() == -1 ? "" : ":" + uri.getPort();
        return uri.getScheme() + "://" + uri.getHost() + port;
    }
}
