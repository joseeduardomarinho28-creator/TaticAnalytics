package com.taticanalytics.frontend.client;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.IOException;
import java.lang.System.Logger.Level;
import java.net.InetSocketAddress;
import java.net.URI;
import java.net.http.HttpConnectTimeoutException;
import java.net.http.HttpTimeoutException;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.Properties;
import java.util.ResourceBundle;
import java.util.concurrent.CancellationException;
import java.util.concurrent.CompletionException;
import java.util.concurrent.ExecutionException;
import java.util.stream.Stream;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.Arguments;
import org.junit.jupiter.params.provider.MethodSource;
import org.junit.jupiter.params.provider.NullAndEmptySource;
import org.junit.jupiter.params.provider.ValueSource;

import com.sun.net.httpserver.HttpServer;

class ApiErrorTranslatorTest {
    private static final URI URI_WITH_SECRETS = URI.create(
            "http://admin:secret@localhost:8080/secret-path/api/v1/analytics/player/789012/stats"
                    + "?token=secret#secret-fragment");

    @Test
    void preservesKnownBackendValidationInUiAndDiagnostic() {
        String detail = "Parameter 'rows' must be an integer between 1 and 100 inclusive";
        RecordingLogger logger = new RecordingLogger();

        assertEquals("A solicitação é inválida (HTTP 400): " + detail,
                ApiErrorTranslator.report(httpError(400, "  " + detail + "\r\n"), logger));
        assertTrue(logger.onlyEntry().startsWith("WARNING API request failed: kind=HTTP_ERROR status=400"
                + " origin=http://localhost:8080 endpoint=/api/v1/analytics/player/{id}/stats validation=" + detail));
    }

    @ParameterizedTest
    @NullAndEmptySource
    @ValueSource(strings = {"   ", "No message available", "Bad Request", "<!DOCTYPE html>"})
    void fallsBackWhenClientErrorHasNoUsefulDetail(String detail) {
        assertEquals("A solicitação é inválida (HTTP 400). Revise os valores informados.",
                ApiErrorTranslator.userMessage(httpError(400, detail)));
    }

    @Test
    void fallsBackWhenClientErrorDetailIsTooLong() {
        assertEquals("A solicitação é inválida (HTTP 400). Revise os valores informados.",
                ApiErrorTranslator.userMessage(httpError(400, "x".repeat(301))));
    }

    @ParameterizedTest
    @MethodSource("unsafeClientDetails")
    void omitsTechnicalAndSensitiveClientErrorDetails(int status, String detail, String fallback) {
        RecordingLogger logger = new RecordingLogger();

        assertEquals(fallback, ApiErrorTranslator.report(httpError(status, detail), logger));
        assertTrue(logger.onlyEntry().startsWith("WARNING API request failed: kind=HTTP_ERROR status=" + status));
        assertFalse(logger.onlyEntry().contains("hunter2"));
        assertFalse(logger.onlyEntry().contains("jdbc:"));
        assertFalse(logger.onlyEntry().contains("com.x.Y"));
        assertFalse(logger.onlyEntry().contains("abc123"));
    }

    private static Stream<Arguments> unsafeClientDetails() {
        String badRequest = "A solicitação é inválida (HTTP 400). Revise os valores informados.";
        return Stream.of(
                Arguments.of(400, "java.lang.IllegalStateException: jdbc:postgresql://db/x?password=hunter2\n"
                        + "\tat com.x.Y(Y.java:1)", badRequest),
                Arguments.of(400, "Parameter 'id' should be of type int (password=hunter2)", badRequest),
                Arguments.of(401, "Token abc123 expired", "Acesso não autorizado (HTTP 401)."),
                Arguments.of(403, "User abc123 cannot access this resource", "Acesso não autorizado (HTTP 403)."));
    }

    @ParameterizedTest
    @ValueSource(ints = {409, 422, 429})
    void usesGenericMessageForOtherClientStatuses(int status) {
        RecordingLogger logger = new RecordingLogger();

        assertEquals("A solicitação não foi aceita (HTTP " + status + "). Revise os dados e tente novamente.",
                ApiErrorTranslator.report(httpError(status, "secret debug detail"), logger));
        assertTrue(logger.onlyEntry().startsWith("WARNING API request failed: kind=HTTP_ERROR status=" + status));
    }

    @ParameterizedTest
    @ValueSource(ints = {500, 503})
    void reportsServerErrorsWithoutShowingOrLoggingServerDetails(int status) {
        RecordingLogger logger = new RecordingLogger();
        String message = ApiErrorTranslator.report(httpError(status, "secret debug detail"), logger);

        assertEquals("O servidor de análises encontrou um erro (HTTP " + status
                + "). Tente novamente em instantes.", message);
        assertTrue(logger.onlyEntry().startsWith("ERROR API request failed: kind=HTTP_ERROR status=" + status
                + " origin=http://localhost:8080 endpoint=/api/v1/analytics/player/{id}/stats"));
    }

    @ParameterizedTest
    @MethodSource("otherFailures")
    void translatesAndLogsOtherFailuresWithoutExposingRawDetails(
            Throwable error, String message, Level level, String context) {
        RecordingLogger logger = new RecordingLogger();
        assertEquals(message, ApiErrorTranslator.userMessage(error));
        assertEquals(message, ApiErrorTranslator.report(error, logger));
        assertTrue(logger.onlyEntry().startsWith(level + " " + context));
    }

    private static Stream<Arguments> otherFailures() {
        return Stream.of(
                Arguments.of(httpError(302, "secret"),
                        "O servidor devolveu uma resposta inesperada (HTTP 302). Verifique o endereço configurado.",
                        Level.ERROR, "API request failed: kind=HTTP_ERROR"),
                Arguments.of(new CompletionException(new ExecutionException(
                                ApiClientException.timeout(URI_WITH_SECRETS, new HttpTimeoutException("secret")))),
                        "O servidor demorou demais para responder. Tente novamente.",
                        Level.WARNING, "API request failed: kind=TIMEOUT"),
                Arguments.of(ApiClientException.connectionError(URI_WITH_SECRETS, new IOException("secret")),
                        "Não foi possível conectar ao servidor de análises. "
                                + "Verifique se o servidor está em execução e se o endereço configurado está correto.",
                        Level.WARNING, "API request failed: kind=CONNECTION_ERROR"),
                Arguments.of(ApiClientException.transportError(URI_WITH_SECRETS, new IOException("secret")),
                        "A comunicação com o servidor falhou. Verifique a conexão e tente novamente.",
                        Level.WARNING, "API request failed: kind=TRANSPORT_ERROR"),
                Arguments.of(ApiClientException.deserializationError(
                                URI_WITH_SECRETS, "secret payload", "secret syntax error", new IOException("secret")),
                        "O servidor enviou uma resposta que o aplicativo não conseguiu interpretar.",
                        Level.ERROR, "API request failed: kind=DESERIALIZATION_ERROR"),
                Arguments.of(ApiClientException.interrupted(URI_WITH_SECRETS, new InterruptedException("secret")),
                        "A operação foi interrompida. Tente novamente.", Level.INFO, "API request failed: kind=INTERRUPTED"),
                Arguments.of(new CompletionException(new CancellationException("secret")),
                        "A operação foi cancelada.", Level.INFO, "Operation cancelled"),
                Arguments.of(new IllegalStateException("secret"), "Ocorreu um erro inesperado. Tente novamente.",
                        Level.ERROR, "Unexpected failure"),
                Arguments.of(null, "Ocorreu um erro inesperado. Tente novamente.", Level.ERROR, "Unexpected failure"));
    }

    @Test
    void distinguishesConnectionTimeoutThroughAnIoCause() {
        ApiClientException error = ApiClientException.timeout(URI_WITH_SECRETS,
                new IOException("secret", new HttpConnectTimeoutException("secret address")));
        RecordingLogger logger = new RecordingLogger();

        assertEquals("O tempo limite para conectar ao servidor de análises foi excedido. "
                        + "Verifique o endereço configurado e se o servidor está acessível.",
                ApiErrorTranslator.report(new RuntimeException("secret wrapper", error), logger));
        assertTrue(logger.onlyEntry().startsWith("WARNING API request failed: kind=TIMEOUT"
                + " origin=http://localhost:8080 endpoint=/api/v1/analytics/player/{id}/stats phase=connect"));
        assertTrue(logger.onlyEntry().contains("caused by java.net.http.HttpConnectTimeoutException"));
    }

    @Test
    void reportsOneSanitizedDiagnosticSeparatelyFromUiText() {
        ApiClientException error = ApiClientException.deserializationError(
                URI_WITH_SECRETS, "secret payload", "secret parser detail", new IOException("secret cause"));
        RecordingLogger logger = new RecordingLogger();

        assertEquals(ApiErrorTranslator.userMessage(error), ApiErrorTranslator.report(error, logger));
        String diagnostic = logger.onlyEntry();
        assertTrue(diagnostic.startsWith("ERROR API request failed: kind=DESERIALIZATION_ERROR"
                + " origin=http://localhost:8080 endpoint=/api/v1/analytics/player/{id}/stats"));
        assertTrue(diagnostic.contains("caused by java.io.IOException"));
        assertTrue(diagnostic.contains("ApiErrorTranslatorTest.reportsOneSanitizedDiagnosticSeparatelyFromUiText:"));
    }

    @Test
    void reportsTheConfigurationSourceWithoutItsValue() {
        IllegalArgumentException error = assertThrows(IllegalArgumentException.class,
                () -> AnalyticsApiConfig.load(new Properties(),
                        key -> key.equals(AnalyticsApiConfig.BASE_URL_PROPERTY)
                                ? "https://localhost/?token=secret" : null,
                        key -> null));
        RecordingLogger logger = new RecordingLogger();

        assertEquals("A configuração da API de análises é inválida. Revise o endereço e os tempos limite.",
                ApiErrorTranslator.report(error, logger));
        assertTrue(logger.onlyEntry().startsWith("ERROR Invalid API configuration: source=propriedade de sistema '"
                + AnalyticsApiConfig.BASE_URL_PROPERTY + "'"));
        assertTrue(logger.onlyEntry().contains("AnalyticsApiConfig.parseBaseUrl:"));
    }

    @Test
    void reportsFramesForUnexpectedFailures() {
        RecordingLogger logger = new RecordingLogger();
        ApiErrorTranslator.report(new IllegalStateException("secret"), logger);

        assertTrue(logger.onlyEntry().contains("type=java.lang.IllegalStateException"));
        assertTrue(logger.onlyEntry().contains("ApiErrorTranslatorTest.reportsFramesForUnexpectedFailures:"));
    }

    @ParameterizedTest
    @NullAndEmptySource
    @ValueSource(strings = {"secret backend detail"})
    void translatesActual404FromHttpStub(String detail) throws IOException {
        String path = "/api/v1/analytics/player/999/stats";
        HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext(path, exchange -> {
            try (exchange) {
                String message = detail == null ? "" : ",\"message\":\"" + detail + "\"";
                byte[] body = ("{\"status\":404,\"error\":\"Not Found\"" + message + "}")
                        .getBytes(StandardCharsets.UTF_8);
                exchange.getResponseHeaders().set("Content-Type", "application/json");
                exchange.sendResponseHeaders(404, body.length);
                exchange.getResponseBody().write(body);
            }
        });
        server.start();
        try {
            AnalyticsApiClient client = clientFor(server);
            ApiClientException error = assertThrows(ApiClientException.class, () -> client.getPlayerStats(999));

            assertEquals(404, error.getStatusCode().orElseThrow());
            RecordingLogger logger = new RecordingLogger();
            assertEquals("O recurso solicitado não foi encontrado (HTTP 404).",
                    ApiErrorTranslator.report(error, logger));
            assertTrue(logger.onlyEntry().startsWith("WARNING API request failed: kind=HTTP_ERROR status=404"
                    + " origin=http://127.0.0.1:" + server.getAddress().getPort()
                    + " endpoint=/api/v1/analytics/player/{id}/stats"));
        } finally {
            server.stop(0);
        }
    }

    @Test
    void translatesConnectionRefusedAfterStoppingItsOwnLocalStub() throws IOException {
        HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        AnalyticsApiClient client = clientFor(server);
        server.start();
        server.stop(0);

        ApiClientException error = assertThrows(ApiClientException.class, client::listEntities);
        assertEquals(ApiClientException.ErrorKind.CONNECTION_ERROR, error.getKind());
        assertEquals("Não foi possível conectar ao servidor de análises. "
                        + "Verifique se o servidor está em execução e se o endereço configurado está correto.",
                ApiErrorTranslator.userMessage(error));
    }

    private static ApiClientException httpError(int status, String detail) {
        return ApiClientException.httpError(URI_WITH_SECRETS, status,
                new ApiErrorResponse(null, status, "Bad Request", detail), "secret raw body");
    }

    private static AnalyticsApiClient clientFor(HttpServer server) {
        return new AnalyticsApiClient(AnalyticsApiConfig.of("http://127.0.0.1:" + server.getAddress().getPort()));
    }

    private static final class RecordingLogger implements System.Logger {
        private final List<String> entries = new ArrayList<>();

        String onlyEntry() {
            assertEquals(1, entries.size());
            String entry = entries.get(0);
            assertFalse(entry.contains("secret"));
            assertFalse(entry.contains("admin"));
            assertFalse(entry.contains("789012"));
            assertFalse(entry.contains("?token="));
            return entry;
        }

        @Override
        public String getName() {
            return RecordingLogger.class.getName();
        }

        @Override
        public boolean isLoggable(Level level) {
            return true;
        }

        @Override
        public void log(Level level, ResourceBundle bundle, String message, Throwable thrown) {
            assertNull(thrown, "The log must omit raw exceptions");
            entries.add(level + " " + message);
        }

        @Override
        public void log(Level level, ResourceBundle bundle, String format, Object... params) {
            assertTrue(params == null || params.length == 0, "The log must use only the sanitized summary");
            entries.add(level + " " + format);
        }
    }
}
