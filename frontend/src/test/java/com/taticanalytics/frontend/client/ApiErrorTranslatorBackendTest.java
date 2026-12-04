package com.taticanalytics.frontend.client;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfSystemProperty;

import com.taticanalytics.frontend.model.PlayerStats;

/** Verifies the client against a running Java core serving the bundled sample. */
@EnabledIfSystemProperty(named = "ta91.backend-url", matches = ".+")
class ApiErrorTranslatorBackendTest {
    private final AnalyticsApiClient client = new AnalyticsApiClient(
            AnalyticsApiConfig.of(System.getProperty("ta91.backend-url")));

    @Test
    void preservesTheReal400ValidationDetail() {
        ApiClientException error = assertThrows(ApiClientException.class, () -> client.getPossessionPerPlayer(0.0));

        assertEquals(400, error.getStatusCode().orElseThrow());
        assertEquals("A solicitação é inválida (HTTP 400): "
                        + "Parameter 'radius' must be a finite number strictly between 0 and 50 meters",
                ApiErrorTranslator.report(error));
    }

    @Test
    void keepsZeroStatsAsASuccessForAnUnknownPlayer() {
        assertEquals(new PlayerStats(0.0, 0.0, 0.0), client.getPlayerStats(Integer.MAX_VALUE));
    }
}
