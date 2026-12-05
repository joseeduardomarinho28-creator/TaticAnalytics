package com.taticanalytics.frontend.client;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.net.URI;
import java.time.Duration;
import java.util.Properties;

import org.junit.jupiter.api.Test;

class AnalyticsApiUploadConfigTest {
    @Test
    void resolvesUploadTimeoutWithPrecedenceWhilePreservingQueryTimeouts() {
        AnalyticsApiConfig loaded = AnalyticsApiConfig.load();
        assertEquals(Duration.ofSeconds(5), loaded.connectTimeout());
        assertEquals(Duration.ofSeconds(10), loaded.requestTimeout());
        assertEquals(Duration.ofSeconds(60), loaded.uploadTimeout());

        Properties fileProps = new Properties();
        fileProps.setProperty(AnalyticsApiConfig.UPLOAD_TIMEOUT_PROPERTY, "45000");
        assertEquals(Duration.ofSeconds(45),
                AnalyticsApiConfig.load(fileProps, k -> null, k -> null).uploadTimeout());
        assertEquals(Duration.ofSeconds(90),
                AnalyticsApiConfig.load(fileProps, k -> null,
                        k -> AnalyticsApiConfig.UPLOAD_TIMEOUT_ENV.equals(k) ? "90000" : null).uploadTimeout());
        assertEquals(Duration.ofSeconds(120),
                AnalyticsApiConfig.load(fileProps,
                        k -> AnalyticsApiConfig.UPLOAD_TIMEOUT_PROPERTY.equals(k) ? "120000" : null,
                        k -> AnalyticsApiConfig.UPLOAD_TIMEOUT_ENV.equals(k) ? "90000" : null).uploadTimeout());

        AnalyticsApiConfig threeArg = new AnalyticsApiConfig(
                URI.create("http://127.0.0.1:8080"), Duration.ofSeconds(3), Duration.ofSeconds(7));
        assertEquals(Duration.ofSeconds(7), threeArg.requestTimeout());
        assertEquals(AnalyticsApiConfig.DEFAULT_UPLOAD_TIMEOUT, threeArg.uploadTimeout());
        assertEquals(Duration.ofSeconds(25), threeArg.withUploadTimeout(Duration.ofSeconds(25)).uploadTimeout());

        var invalid = assertThrows(IllegalArgumentException.class,
                () -> AnalyticsApiConfig.load(new Properties(),
                        k -> AnalyticsApiConfig.UPLOAD_TIMEOUT_PROPERTY.equals(k) ? "0" : null,
                        k -> null));
        assertTrue(invalid.getMessage().contains(AnalyticsApiConfig.UPLOAD_TIMEOUT_PROPERTY));
    }
}
