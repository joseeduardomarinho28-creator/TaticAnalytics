package com.taticanalytics.frontend.client;

import static com.taticanalytics.frontend.text.UiText.text;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.IOException;
import java.net.URI;
import java.net.http.HttpConnectTimeoutException;
import java.net.http.HttpTimeoutException;
import java.util.ArrayList;
import java.util.List;
import java.util.stream.Stream;
import java.util.ResourceBundle;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.Arguments;
import org.junit.jupiter.params.provider.MethodSource;

import org.junit.jupiter.params.provider.EnumSource;

class ApiErrorTranslatorUploadTest {
    private static final URI UPLOAD = URI.create("http://127.0.0.1:8080/api/v1/analytics/matches");
    private static final String UNCONFIRMED = text("upload.unconfirmedNote");

    @ParameterizedTest
    @MethodSource("uploadStatuses")
    void translatesUploadStatuses(int status, String expected, boolean unconfirmed) {
        String message = ApiErrorTranslator.userMessage(ApiClientException.httpError(UPLOAD, status, null, ""));

        assertEquals(expected + (unconfirmed ? UNCONFIRMED : ""), message);
        assertEquals(unconfirmed, message.contains(UNCONFIRMED), message);
    }

    private static Stream<Arguments> uploadStatuses() {
        return Stream.of(
                Arguments.of(400, text("upload.http.invalid", text("api.http.code", 400)), false),
                Arguments.of(413, text("upload.http.tooLarge", text("api.http.code", 413)), false),
                Arguments.of(415, text("upload.http.mediaType", text("api.http.code", 415)), false),
                Arguments.of(404, text("api.http.notFound") + text("api.http.code", 404) + ".", false),
                Arguments.of(408, text("upload.http.timeout", text("api.http.code", 408)), true),
                Arguments.of(500, text("upload.http.serverError", text("api.http.code", 500)), true),
                Arguments.of(200, text("upload.http.unexpected", text("api.http.code", 200)), true));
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
        assertTrue(ApiErrorTranslator.uploadCancelled().contains(UNCONFIRMED));
    }

    @Test
    void keepsConnectionFailuresFreeOfTheRegistrationWarning() {
        assertEquals(text("api.timeout.connect"), ApiErrorTranslator.userMessage(
                ApiClientException.timeout(UPLOAD, new HttpConnectTimeoutException("connect"))));
        assertEquals(text("api.connection"), ApiErrorTranslator.userMessage(
                ApiClientException.connectionError(UPLOAD, new IOException("refused"))));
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
