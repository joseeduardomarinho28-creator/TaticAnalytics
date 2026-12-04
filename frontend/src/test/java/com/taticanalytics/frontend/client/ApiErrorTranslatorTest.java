package com.taticanalytics.frontend.client;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.IOException;
import java.lang.System.Logger.Level;
import java.net.InetSocketAddress;
import java.net.URI;
import java.net.http.HttpTimeoutException;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.ResourceBundle;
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
            "http://admin:secret@localhost:8080/secret-path/players?token=secret#secret-fragment");

    @Test
    void preservesUsefulBackendDetailAndFormatsItOnOneLine() {
        ApiClientException error = httpError(400, "  Parâmetro\t'rows'\r\ninválido\u0007  ");
        assertEquals("A solicitação é inválida (HTTP 400): Parâmetro 'rows' inválido",
                ApiErrorTranslator.userMessage(error));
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
    @ValueSource(ints = {500, 503})
    void reportsServerErrorsWithoutShowingOrLoggingServerDetails(int status) {
        RecordingLogger logger = new RecordingLogger();
        String message = ApiErrorTranslator.report(httpError(status, "secret debug detail"), logger);

        assertEquals("O servidor de análises encontrou um erro (HTTP " + status
                + "). Tente novamente em instantes.", message);
        assertEquals(List.of("ERROR API request failed: kind=HTTP_ERROR status=" + status
                + " origin=http://localhost:8080"), logger.entries);
    }

    @ParameterizedTest
    @MethodSource("otherFailures")
    void translatesOtherFailuresWithoutExposingRawDetails(Throwable error, String message) {
        assertEquals(message, ApiErrorTranslator.userMessage(error));
    }

    private static Stream<Arguments> otherFailures() {
        return Stream.of(
                Arguments.of(httpError(302, "secret"),
                        "O servidor devolveu uma resposta inesperada (HTTP 302). Verifique o endereço configurado."),
                Arguments.of(new CompletionException(new ExecutionException(
                                ApiClientException.timeout(URI_WITH_SECRETS, new HttpTimeoutException("secret")))),
                        "O servidor demorou demais para responder. Tente novamente."),
                Arguments.of(ApiClientException.transportError(URI_WITH_SECRETS, new IOException("secret")),
                        "A comunicação com o servidor falhou. Verifique a conexão e tente novamente."),
                Arguments.of(ApiClientException.deserializationError(
                                URI_WITH_SECRETS, "secret payload", "secret syntax error", new IOException("secret")),
                        "O servidor enviou uma resposta que o aplicativo não conseguiu interpretar."),
                Arguments.of(ApiClientException.interrupted(URI_WITH_SECRETS, new InterruptedException("secret")),
                        "A operação foi interrompida. Tente novamente."),
                Arguments.of(new IllegalStateException("secret"), "Ocorreu um erro inesperado. Tente novamente."),
                Arguments.of(null, "Ocorreu um erro inesperado. Tente novamente."));
    }

    @Test
    void reportsOneSanitizedDiagnosticSeparatelyFromUiText() {
        ApiClientException error = ApiClientException.deserializationError(
                URI_WITH_SECRETS, "secret payload", "secret parser detail", new IOException("secret cause"));
        RecordingLogger logger = new RecordingLogger();

        assertEquals(ApiErrorTranslator.userMessage(error), ApiErrorTranslator.report(error, logger));
        assertEquals(List.of("ERROR API request failed: kind=DESERIALIZATION_ERROR"
                + " origin=http://localhost:8080 cause=java.io.IOException"), logger.entries);
    }

    @ParameterizedTest
    @NullAndEmptySource
    @ValueSource(strings = {"Jogador não encontrado."})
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
            String suffix = detail == null || detail.isEmpty() ? "." : ": " + detail;
            assertEquals("O recurso solicitado não foi encontrado (HTTP 404)" + suffix,
                    ApiErrorTranslator.userMessage(error));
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
