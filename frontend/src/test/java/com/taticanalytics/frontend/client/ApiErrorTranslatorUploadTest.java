package com.taticanalytics.frontend.client;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.IOException;
import java.net.URI;
import java.net.http.HttpConnectTimeoutException;
import java.net.http.HttpTimeoutException;
import java.util.ArrayList;
import java.util.List;
import java.util.ResourceBundle;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;
import org.junit.jupiter.params.provider.EnumSource;

class ApiErrorTranslatorUploadTest {
    private static final URI UPLOAD = URI.create("http://127.0.0.1:8080/api/v1/analytics/matches");
    private static final String UNCONFIRMED = "pode ter registrado a partida ou ainda registrá-la";

    @ParameterizedTest
    @CsvSource({
            "400, O servidor recusou o arquivo (HTTP 400), false",
            "413, O arquivo é grande demais para o servidor (HTTP 413), false",
            "415, O servidor não aceitou o formato do envio (HTTP 415), false",
            "404, O recurso solicitado não foi encontrado (HTTP 404), false",
            "408, O servidor encerrou o envio por tempo limite (HTTP 408), true",
            "500, O servidor de análises encontrou um erro no envio (HTTP 500), true",
            "200, O servidor devolveu uma resposta inesperada ao envio (HTTP 200), true"
    })
    void translatesUploadStatuses(int status, String start, boolean unconfirmed) {
        String message = ApiErrorTranslator.userMessage(ApiClientException.httpError(UPLOAD, status, null, ""));

        assertTrue(message.startsWith(start), message);
        assertEquals(unconfirmed, message.contains(UNCONFIRMED), message);
    }

    @Test
    void neverRulesOutRegistrationWhenTheOutcomeIsUnknown() {
        List<ApiClientException> failures = List.of(
                ApiClientException.timeout(UPLOAD, new HttpTimeoutException("deadline")),
                ApiClientException.transportError(UPLOAD, new IOException("reset")),
                ApiClientException.deserializationError(UPLOAD, "{}", "matchId ausente.", null),
                ApiClientException.interrupted(UPLOAD, new InterruptedException()));

        for (ApiClientException failure : failures) {
            String message = ApiErrorTranslator.userMessage(failure);
            assertTrue(message.contains(UNCONFIRMED), message);
        }
        assertTrue(ApiErrorTranslator.UPLOAD_CANCELLED.contains(UNCONFIRMED));
    }

    @Test
    void keepsConnectionFailuresFreeOfTheRegistrationWarning() {
        for (ApiClientException failure : List.of(
                ApiClientException.timeout(UPLOAD, new HttpConnectTimeoutException("connect")),
                ApiClientException.connectionError(UPLOAD, new IOException("refused")))) {
            String message = ApiErrorTranslator.userMessage(failure);
            assertTrue(message.contains("conectar"), message);
            assertTrue(!message.contains(UNCONFIRMED), message);
        }
    }

    @ParameterizedTest
    @EnumSource(UploadValidationException.Kind.class)
    void showsLocalFileFailuresAndLogsOnlyTheirKind(UploadValidationException.Kind kind) {
        var failure = new UploadValidationException(kind, "Mensagem do arquivo.", new IOException("C:/private"));
        List<String> entries = new ArrayList<>();

        assertEquals("Mensagem do arquivo.", ApiErrorTranslator.report(failure, recorder(entries)));
        assertTrue(entries.get(0).startsWith("WARNING Upload file rejected: kind=" + kind), entries.get(0));
        assertTrue(!entries.get(0).contains("private"), entries.get(0));
    }

    @Test
    void logsTheUploadRoute() {
        List<String> entries = new ArrayList<>();

        ApiErrorTranslator.report(ApiClientException.httpError(UPLOAD, 413, null, ""), recorder(entries));

        assertTrue(entries.get(0).contains("endpoint=/api/v1/analytics/matches"), entries.get(0));
    }

    private static System.Logger recorder(List<String> entries) {
        return new System.Logger() {
            @Override
            public String getName() {
                return "recorder";
            }

            @Override
            public boolean isLoggable(Level level) {
                return true;
            }

            @Override
            public void log(Level level, ResourceBundle bundle, String message, Throwable thrown) {
                entries.add(level + " " + message);
            }

            @Override
            public void log(Level level, ResourceBundle bundle, String format, Object... params) {
                entries.add(level + " " + format);
            }
        };
    }
}
