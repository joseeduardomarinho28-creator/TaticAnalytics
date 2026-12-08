package com.taticanalytics.frontend.controller;

import static org.junit.jupiter.api.Assertions.assertDoesNotThrow;
import static org.junit.jupiter.api.Assertions.assertEquals;

import java.net.URI;
import java.time.Duration;

import com.taticanalytics.frontend.client.AnalyticsApiClient;
import com.taticanalytics.frontend.client.AnalyticsApiConfig;

import org.junit.jupiter.api.Test;

class TeamPossessionControllerTest {

    @Test
    void allowsConfiguringClientAndRadiusBeforeFxmlInitialize() {
        AnalyticsApiClient client = new AnalyticsApiClient(
                new AnalyticsApiConfig(URI.create("http://127.0.0.1:18080"), Duration.ofSeconds(1), Duration.ofSeconds(1)));
        TeamPossessionController controller = new TeamPossessionController();

        assertDoesNotThrow(() -> controller.setApiClient(client));
        assertDoesNotThrow(() -> controller.setApiClientSupplier(() -> client));
        assertDoesNotThrow(() -> controller.setApiClient(null));
        assertDoesNotThrow(() -> controller.setControlRadius(3.5));
        assertEquals(3.5, controller.getControlRadius());
    }
}
