package com.taticanalytics.frontend.client;

import static com.taticanalytics.frontend.text.UiText.text;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;

import java.io.IOException;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfSystemProperty;

import com.taticanalytics.frontend.model.PlayerStats;

/** Verifies the client against a running Java core serving the bundled sample. */
@EnabledIfSystemProperty(named = "ta91.backend-url", matches = ".+")
class ApiErrorTranslatorBackendTest {
    private final AnalyticsApiClient client = new AnalyticsApiClient(
            AnalyticsApiConfig.of(System.getProperty("ta91.backend-url")));

    @Test
    void preservesTheReal400RadiusValidationDetail() {
        ApiClientException error = assertThrows(ApiClientException.class, () -> client.getPossessionPerPlayer(0.0));

        assertEquals(400, error.getStatusCode().orElseThrow());
        assertEquals(text("api.http.invalid") + text("api.http.code", 400) + ": "
                        + "Parameter 'radius' must be a finite number strictly between 0 and 50 meters",
                ApiErrorTranslator.report(error));
    }

    @Test
    void preservesTheReal400GridValidationDetail() {
        ApiClientException error = assertThrows(ApiClientException.class,
                () -> client.getPlayerHeatmap(1, 0, null, null, null));

        assertEquals(400, error.getStatusCode().orElseThrow());
        assertEquals(text("api.http.invalid") + text("api.http.code", 400) + ": "
                        + "Parameter 'rows' must be an integer between 1 and 100 inclusive",
                ApiErrorTranslator.report(error));
    }

    @Test
    void preservesTheReal400IdTypeDetail() throws IOException, InterruptedException {
        // Use raw HTTP for this request because the public client method requires an int.
        URI uri = URI.create(client.getConfig().baseUrl() + AnalyticsApiClient.API_PREFIX + "/player/abc/stats");
        HttpRequest request = HttpRequest.newBuilder(uri).timeout(Duration.ofSeconds(5)).build();
        HttpResponse<String> response = HttpClient.newHttpClient().send(request, HttpResponse.BodyHandlers.ofString());

        assertEquals(400, response.statusCode());
        ApiErrorResponse detail = AnalyticsApiClient.createDefaultObjectMapper()
                .readValue(response.body(), ApiErrorResponse.class);
        ApiClientException error = ApiClientException.httpError(uri, response.statusCode(), detail, response.body());
        assertEquals(text("api.http.invalid") + text("api.http.code", 400) + ": Parameter 'id' should be of type int",
                ApiErrorTranslator.report(error));
    }

    @Test
    void returnsZeroDistanceAndUnavailableSpeedForAnUnknownPlayer() {
        assertEquals(new PlayerStats(0.0, null, null), client.getPlayerStats(Integer.MAX_VALUE));
    }
}
