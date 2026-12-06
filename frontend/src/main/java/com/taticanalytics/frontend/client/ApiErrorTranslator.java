package com.taticanalytics.frontend.client;

import java.lang.System.Logger.Level;
import java.net.URI;
import java.net.http.HttpConnectTimeoutException;
import java.util.Set;
import java.util.concurrent.CancellationException;
import java.util.regex.Pattern;

/**
 * Translates analytics API failures into messages for the Portuguese UI.
 *
 * <p>The stats endpoint returns HTTP 200 with zero-valued stats for an unknown player ID.
 * A successful result is preserved even when all metrics are zero. The HTTP 404 message
 * applies when the server actually returns that status.
 */
public final class ApiErrorTranslator {
    private static final System.Logger LOGGER = System.getLogger(ApiErrorTranslator.class.getName());
    private static final int MAX_CAUSES = 10;
    private static final int MAX_FRAMES_PER_CAUSE = 8;
    private static final String UPLOAD_ROUTE = "/matches";
    // A request that got no usable answer may still be, or become, a registered match.
    private static final String UNCONFIRMED_UPLOAD = " O servidor pode ter registrado a partida ou ainda registrá-la. "
            + "Reenviar pode criar uma duplicata e remover uma partida mais antiga.";

    /** UI text for an upload cancelled by the user. */
    public static final String UPLOAD_CANCELLED = "Envio cancelado." + UNCONFIRMED_UPLOAD;

    // IllegalArgumentException messages from the backend can contain arbitrary text.
    // Only pass through the fixed validation messages for this API's parameters.
    private static final Pattern VALIDATION_MESSAGE = Pattern.compile(
            "Parameter (?:"
                    + "'radius' must be a finite number strictly between 0 and 50 meters"
                    + "|'(?:rows|cols)' must be an integer between 1 and 100 inclusive"
                    + "|'(?:fieldWidth|fieldHeight)' must be a finite number greater than 0"
                    + "|'id' should be of type int"
                    + "|'(?:rows|cols)' should be of type Integer"
                    + "|'(?:radius|fieldWidth|fieldHeight)' should be of type Double"
                    + ")");
    private static final Set<String> STATIC_ROUTES = Set.of(
            "/players", "/possession/players", "/possession/teams", UPLOAD_ROUTE);
    private static final Pattern PLAYER_ROUTE = Pattern.compile("/player/[^/]+/(stats|heatmap)");
    private static final Pattern MATCH_QUERY = Pattern.compile("(?:^|&)matchId=");

    private ApiErrorTranslator() {
    }

    /** Returns UI text without writing a log entry. */
    public static String userMessage(Throwable error) {
        return formatUserMessage(findRelevantFailure(error));
    }

    /**
     * Logs one technical summary and returns UI text. Call once where the application handles
     * the failure. The log uses safe request or configuration context, exception types and
     * selected stack frames. Raw exception messages and response bodies are excluded.
     */
    public static String report(Throwable error) {
        return report(error, LOGGER);
    }

    static String report(Throwable error, System.Logger logger) {
        Throwable failure = findRelevantFailure(error);
        Level level = Level.ERROR;
        if (failure instanceof ApiClientException apiError) {
            level = switch (apiError.getKind()) {
                case HTTP_ERROR -> apiError.isClientError() ? Level.WARNING : Level.ERROR;
                case TIMEOUT, CONNECTION_ERROR, TRANSPORT_ERROR -> Level.WARNING;
                case DESERIALIZATION_ERROR -> Level.ERROR;
                case INTERRUPTED -> Level.INFO;
            };
        } else if (failure instanceof UploadValidationException) {
            level = Level.WARNING;
        } else if (failure instanceof CancellationException || failure instanceof InterruptedException) {
            level = Level.INFO;
        }
        logger.log(level, formatDiagnostic(failure, error));
        return formatUserMessage(failure);
    }

    private static String formatUserMessage(Throwable failure) {
        if (failure instanceof CancellationException) {
            return "A operação foi cancelada.";
        }
        if (failure instanceof InterruptedException) {
            return "A operação foi interrompida. Tente novamente.";
        }
        if (failure instanceof AnalyticsApiConfig.InvalidConfiguration) {
            return "A configuração da API de análises é inválida. Revise o endereço e os tempos limite.";
        }
        // Local upload validation messages are fixed texts written for the UI.
        if (failure instanceof UploadValidationException) {
            return failure.getMessage();
        }
        if (!(failure instanceof ApiClientException error)) {
            return "Ocorreu um erro inesperado. Tente novamente.";
        }
        if (isUpload(error)) {
            String message = uploadMessage(error);
            if (message != null) {
                return message;
            }
        }
        return switch (error.getKind()) {
            case HTTP_ERROR -> httpMessage(error);
            case TIMEOUT -> isConnectionTimeout(error)
                    ? "O tempo limite para conectar ao servidor de análises foi excedido. "
                            + "Verifique o endereço configurado e se o servidor está acessível."
                    : "O servidor demorou demais para responder. Tente novamente.";
            case CONNECTION_ERROR -> "Não foi possível conectar ao servidor de análises. "
                    + "Verifique se o servidor está em execução e se o endereço configurado está correto.";
            case TRANSPORT_ERROR -> "A comunicação com o servidor falhou. "
                    + "Verifique a conexão e tente novamente.";
            case DESERIALIZATION_ERROR -> "O servidor enviou uma resposta que o aplicativo não conseguiu interpretar.";
            case INTERRUPTED -> "A operação foi interrompida. Tente novamente.";
        };
    }

    private static boolean isUpload(ApiClientException error) {
        return endpointTemplate(error.getRequestUri()).equals(AnalyticsApiClient.API_PREFIX + UPLOAD_ROUTE);
    }

    /** Upload-specific text, or null when the generic message already applies. */
    private static String uploadMessage(ApiClientException error) {
        return switch (error.getKind()) {
            case HTTP_ERROR -> uploadHttpMessage(error);
            // A connection timeout happens before anything is sent.
            case TIMEOUT -> isConnectionTimeout(error)
                    ? null : "O prazo do envio terminou sem uma resposta completa do servidor." + UNCONFIRMED_UPLOAD;
            case CONNECTION_ERROR -> null;
            case TRANSPORT_ERROR -> "A comunicação falhou no meio do envio." + UNCONFIRMED_UPLOAD;
            case DESERIALIZATION_ERROR -> "O servidor respondeu ao envio fora do contrato, "
                    + "sem um identificador de partida válido." + UNCONFIRMED_UPLOAD;
            case INTERRUPTED -> "O envio foi interrompido." + UNCONFIRMED_UPLOAD;
        };
    }

    private static String uploadHttpMessage(ApiClientException error) {
        int status = error.getStatusCode().orElseThrow();
        String http = " (HTTP " + status + ")";
        return switch (status) {
            // An intermediary may answer 408 without knowing whether the Core processed the upload.
            case 408 -> "O servidor encerrou o envio por tempo limite" + http + "." + UNCONFIRMED_UPLOAD;
            case 400 -> "O servidor recusou o arquivo" + http
                    + ". Confira se o JSON segue o contrato de rastreamento v1.";
            case 413 -> "O arquivo é grande demais para o servidor" + http + ". Selecione um arquivo menor.";
            case 415 -> "O servidor não aceitou o formato do envio" + http
                    + ". Verifique o endereço configurado e a versão do servidor.";
            default -> {
                if (error.isClientError()) {
                    yield null;
                }
                yield (error.isServerError()
                        ? "O servidor de análises encontrou um erro no envio"
                        : "O servidor devolveu uma resposta inesperada ao envio") + http + "." + UNCONFIRMED_UPLOAD;
            }
        };
    }

    public static boolean isUnavailableMatch(Throwable failure) {
        return findRelevantFailure(failure) instanceof ApiClientException error && isUnavailableMatch(error);
    }

    private static boolean isUnavailableMatch(ApiClientException error) {
        URI uri = error.getRequestUri();
        String query = uri == null ? null : uri.getRawQuery();
        return error.getStatusCode().orElse(-1) == 404 && query != null && MATCH_QUERY.matcher(query).find();
    }

    private static String httpMessage(ApiClientException error) {
        int status = error.getStatusCode().orElseThrow();
        String http = " (HTTP " + status + ")";
        if (isUnavailableMatch(error)) {
            return "A partida enviada não está mais disponível no servidor. "
                    + "Envie o arquivo novamente ou volte para a partida de amostra.";
        }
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
        String detail = validationDetail(error);
        return message + http + (detail == null ? fallback : ": " + detail);
    }

    private static String validationDetail(ApiClientException error) {
        if (error.getStatusCode().orElse(-1) != 400) {
            return null;
        }
        return error.getApiError().map(ApiErrorResponse::message).map(String::strip)
                .filter(detail -> VALIDATION_MESSAGE.matcher(detail).matches())
                .orElse(null);
    }

    private static boolean isConnectionTimeout(ApiClientException error) {
        Throwable cause = error.getCause();
        for (int depth = 0; cause != null && depth < MAX_CAUSES; depth++, cause = cause.getCause()) {
            if (cause instanceof HttpConnectTimeoutException) {
                return true;
            }
        }
        return false;
    }

    private static Throwable findRelevantFailure(Throwable failure) {
        Throwable cause = failure;
        for (int depth = 0; cause != null && depth < MAX_CAUSES; depth++, cause = cause.getCause()) {
            if (cause instanceof ApiClientException || cause instanceof UploadValidationException
                    || cause instanceof CancellationException
                    || cause instanceof InterruptedException || cause instanceof AnalyticsApiConfig.InvalidConfiguration) {
                return cause;
            }
        }
        return failure;
    }

    private static String formatDiagnostic(Throwable failure, Throwable original) {
        StringBuilder summary = new StringBuilder();
        if (failure instanceof ApiClientException error) {
            summary.append("API request failed: kind=").append(error.getKind());
            error.getStatusCode().ifPresent(status -> summary.append(" status=").append(status));
            summary.append(" origin=").append(serverOrigin(error.getRequestUri()));
            summary.append(" endpoint=").append(endpointTemplate(error.getRequestUri()));
            if (error.getKind() == ApiClientException.ErrorKind.TIMEOUT) {
                summary.append(" phase=").append(isConnectionTimeout(error) ? "connect" : "response");
            }
            String detail = validationDetail(error);
            if (detail != null) {
                summary.append(" validation=").append(detail);
            }
        } else if (failure instanceof UploadValidationException uploadError) {
            summary.append("Upload file rejected: kind=").append(uploadError.getKind());
        } else if (failure instanceof AnalyticsApiConfig.InvalidConfiguration configError) {
            summary.append("Invalid API configuration: source=").append(configError.source);
        } else if (failure instanceof CancellationException) {
            summary.append("Operation cancelled");
        } else if (failure instanceof InterruptedException) {
            summary.append("Operation interrupted");
        } else {
            summary.append("Unexpected failure");
        }

        if (original == null) {
            summary.append(": type=unknown");
        }
        Throwable cause = original;
        for (int depth = 0; cause != null && depth < MAX_CAUSES; depth++, cause = cause.getCause()) {
            summary.append(depth == 0 ? "\n  type=" : "\n  caused by ").append(cause.getClass().getName());
            StackTraceElement[] frames = cause.getStackTrace();
            for (int i = 0; i < Math.min(frames.length, MAX_FRAMES_PER_CAUSE); i++) {
                StackTraceElement frame = frames[i];
                summary.append("\n    at ").append(frame.getClassName()).append('.').append(frame.getMethodName());
                if (frame.getLineNumber() >= 0) {
                    summary.append(':').append(frame.getLineNumber());
                }
            }
        }
        return summary.toString();
    }

    private static String endpointTemplate(URI uri) {
        String path = uri == null ? null : uri.getRawPath();
        String prefix = AnalyticsApiClient.API_PREFIX;
        int start = path == null ? -1 : path.lastIndexOf(prefix + "/");
        if (start >= 0) {
            String route = path.substring(start + prefix.length());
            if (STATIC_ROUTES.contains(route)) {
                return prefix + route;
            }
            var matcher = PLAYER_ROUTE.matcher(route);
            if (matcher.matches()) {
                return prefix + "/player/{id}/" + matcher.group(1);
            }
        }
        return "unknown";
    }

    private static String serverOrigin(URI uri) {
        if (uri == null || uri.getScheme() == null || uri.getHost() == null) {
            return "unknown";
        }
        String port = uri.getPort() == -1 ? "" : ":" + uri.getPort();
        return uri.getScheme() + "://" + uri.getHost() + port;
    }
}
