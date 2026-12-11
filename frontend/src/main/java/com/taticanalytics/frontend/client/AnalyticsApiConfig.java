package com.taticanalytics.frontend.client;

import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.Properties;
import java.util.function.Function;

public record AnalyticsApiConfig(
        URI baseUrl,
        Duration connectTimeout,
        Duration requestTimeout,
        Duration uploadTimeout) {

    public static final String DEFAULT_PROPERTIES_RESOURCE = "/application.properties";

    public static final String BASE_URL_PROPERTY = "taticanalytics.api.base-url";
    public static final String CONNECT_TIMEOUT_PROPERTY = "taticanalytics.api.connect-timeout-ms";
    public static final String REQUEST_TIMEOUT_PROPERTY = "taticanalytics.api.request-timeout-ms";
    public static final String UPLOAD_TIMEOUT_PROPERTY = "taticanalytics.api.upload-timeout-ms";

    public static final String BASE_URL_ENV = "TATICANALYTICS_API_BASE_URL";
    public static final String CONNECT_TIMEOUT_ENV = "TATICANALYTICS_API_CONNECT_TIMEOUT_MS";
    public static final String REQUEST_TIMEOUT_ENV = "TATICANALYTICS_API_REQUEST_TIMEOUT_MS";
    public static final String UPLOAD_TIMEOUT_ENV = "TATICANALYTICS_API_UPLOAD_TIMEOUT_MS";

    public static final URI DEFAULT_BASE_URL = URI.create("http://localhost:8080");
    public static final Duration DEFAULT_CONNECT_TIMEOUT = Duration.ofSeconds(5);
    public static final Duration DEFAULT_REQUEST_TIMEOUT = Duration.ofSeconds(10);
    public static final Duration DEFAULT_UPLOAD_TIMEOUT = Duration.ofSeconds(60);

    public AnalyticsApiConfig {
        baseUrl = normalizeBaseUrl(baseUrl);
        validatePositiveDuration("connectTimeout", connectTimeout);
        validatePositiveDuration("requestTimeout", requestTimeout);
        validatePositiveDuration("uploadTimeout", uploadTimeout);
    }

    public AnalyticsApiConfig(URI baseUrl, Duration connectTimeout, Duration requestTimeout) {
        this(baseUrl, connectTimeout, requestTimeout, DEFAULT_UPLOAD_TIMEOUT);
    }

    public static AnalyticsApiConfig load() {
        Properties fileProperties = loadClasspathProperties(DEFAULT_PROPERTIES_RESOURCE);
        return load(fileProperties, System::getProperty, System::getenv);
    }

    public static AnalyticsApiConfig load(
            Properties fileProperties,
            Function<String, String> systemPropertyLookup,
            Function<String, String> envLookup) {
        Properties safeProperties = fileProperties != null ? fileProperties : new Properties();
        Function<String, String> safeSystemLookup = systemPropertyLookup != null ? systemPropertyLookup : key -> null;
        Function<String, String> safeEnvLookup = envLookup != null ? envLookup : key -> null;

        ResolvedValue rawBaseUrl = resolveValue(
                BASE_URL_PROPERTY,
                BASE_URL_ENV,
                safeProperties,
                safeSystemLookup,
                safeEnvLookup);
        URI resolvedBaseUrl = rawBaseUrl != null
                ? parseBaseUrl(rawBaseUrl.value(), rawBaseUrl.sourceDescription())
                : DEFAULT_BASE_URL;

        ResolvedValue rawConnectTimeout = resolveValue(
                CONNECT_TIMEOUT_PROPERTY,
                CONNECT_TIMEOUT_ENV,
                safeProperties,
                safeSystemLookup,
                safeEnvLookup);
        Duration resolvedConnectTimeout = rawConnectTimeout != null
                ? parseTimeoutMillis(rawConnectTimeout.value(), rawConnectTimeout.sourceDescription())
                : DEFAULT_CONNECT_TIMEOUT;

        ResolvedValue rawRequestTimeout = resolveValue(
                REQUEST_TIMEOUT_PROPERTY,
                REQUEST_TIMEOUT_ENV,
                safeProperties,
                safeSystemLookup,
                safeEnvLookup);
        Duration resolvedRequestTimeout = rawRequestTimeout != null
                ? parseTimeoutMillis(rawRequestTimeout.value(), rawRequestTimeout.sourceDescription())
                : DEFAULT_REQUEST_TIMEOUT;

        ResolvedValue rawUploadTimeout = resolveValue(
                UPLOAD_TIMEOUT_PROPERTY,
                UPLOAD_TIMEOUT_ENV,
                safeProperties,
                safeSystemLookup,
                safeEnvLookup);
        Duration resolvedUploadTimeout = rawUploadTimeout != null
                ? parseTimeoutMillis(rawUploadTimeout.value(), rawUploadTimeout.sourceDescription())
                : DEFAULT_UPLOAD_TIMEOUT;

        return new AnalyticsApiConfig(
                resolvedBaseUrl,
                resolvedConnectTimeout,
                resolvedRequestTimeout,
                resolvedUploadTimeout);
    }

    public static AnalyticsApiConfig of(String baseUrl) {
        return new AnalyticsApiConfig(
                parseBaseUrl(baseUrl, "'" + BASE_URL_PROPERTY + "'"),
                DEFAULT_CONNECT_TIMEOUT,
                DEFAULT_REQUEST_TIMEOUT,
                DEFAULT_UPLOAD_TIMEOUT);
    }

    public static AnalyticsApiConfig of(URI baseUrl) {
        return new AnalyticsApiConfig(
                baseUrl,
                DEFAULT_CONNECT_TIMEOUT,
                DEFAULT_REQUEST_TIMEOUT,
                DEFAULT_UPLOAD_TIMEOUT);
    }

    public AnalyticsApiConfig withUploadTimeout(Duration uploadTimeout) {
        return new AnalyticsApiConfig(baseUrl, connectTimeout, requestTimeout, uploadTimeout);
    }

    public AnalyticsApiConfig withBaseUrl(URI baseUrl) {
        return new AnalyticsApiConfig(baseUrl, connectTimeout, requestTimeout, uploadTimeout);
    }

    private static Properties loadClasspathProperties(String resourcePath) {
        Properties properties = new Properties();
        try (InputStream stream = AnalyticsApiConfig.class.getResourceAsStream(resourcePath)) {
            if (stream != null) {
                try (InputStreamReader reader = new InputStreamReader(stream, StandardCharsets.UTF_8)) {
                    properties.load(reader);
                }
            }
        } catch (IOException ex) {
            throw new IllegalStateException("Não foi possível carregar " + resourcePath + ".", ex);
        }
        return properties;
    }

    private record ResolvedValue(String sourceDescription, String value) {
    }

    static final class InvalidConfiguration extends IllegalArgumentException {
        final String source;

        private InvalidConfiguration(String source, String message, Throwable cause) {
            super(message, cause);
            this.source = source;
        }
    }

    private static ResolvedValue resolveValue(
            String propertyKey,
            String envKey,
            Properties fileProperties,
            Function<String, String> systemPropertyLookup,
            Function<String, String> envLookup) {
        String systemValue = trimToNull(systemPropertyLookup.apply(propertyKey));
        if (systemValue != null) {
            return new ResolvedValue("propriedade de sistema '" + propertyKey + "'", systemValue);
        }
        String envValue = trimToNull(envLookup.apply(envKey));
        if (envValue != null) {
            return new ResolvedValue("variável de ambiente '" + envKey + "'", envValue);
        }
        String fileValue = trimToNull(fileProperties.getProperty(propertyKey));
        if (fileValue != null) {
            return new ResolvedValue("propriedade '" + propertyKey + "' de application.properties", fileValue);
        }
        return null;
    }

    private static URI parseBaseUrl(String rawValue, String sourceDescription) {
        String trimmed = trimToNull(rawValue);
        if (trimmed == null) {
            throw new InvalidConfiguration(sourceDescription,
                    "A configuração " + sourceDescription + " não pode ser nula ou vazia.", null);
        }
        try {
            return normalizeBaseUrl(URI.create(trimmed));
        } catch (IllegalArgumentException ex) {
            throw new InvalidConfiguration(sourceDescription,
                    "URL base inválida em " + sourceDescription + ": " + trimmed + " (" + ex.getMessage() + ")",
                    ex);
        }
    }

    private static URI normalizeBaseUrl(URI uri) {
        if (uri == null) {
            throw new IllegalArgumentException("A URL base da API não pode ser nula.");
        }
        String scheme = uri.getScheme();
        if (scheme == null || (!scheme.equalsIgnoreCase("http") && !scheme.equalsIgnoreCase("https"))) {
            throw new IllegalArgumentException("A URL base da API deve usar o esquema http ou https: " + uri);
        }
        if (uri.getHost() == null || uri.getHost().isBlank()) {
            throw new IllegalArgumentException("A URL base da API deve informar um host válido: " + uri);
        }
        int port = uri.getPort();
        if (port != -1 && (port < 1 || port > 65535)) {
            throw new IllegalArgumentException(
                    "A porta da URL base da API deve estar entre 1 e 65535: " + port);
        }
        if (uri.getRawQuery() != null || uri.getRawFragment() != null) {
            throw new IllegalArgumentException(
                    "A URL base da API não pode conter query string nem fragmento: " + uri);
        }

        String normalized = uri.toString();
        while (normalized.endsWith("/")) {
            normalized = normalized.substring(0, normalized.length() - 1);
        }
        return URI.create(normalized);
    }

    private static Duration parseTimeoutMillis(String rawValue, String sourceDescription) {
        long millis;
        try {
            millis = Long.parseLong(rawValue.trim());
        } catch (NumberFormatException ex) {
            throw new InvalidConfiguration(sourceDescription,
                    "Valor inválido em " + sourceDescription + " (esperado inteiro positivo em ms): " + rawValue,
                    ex);
        }
        if (millis <= 0) {
            throw new InvalidConfiguration(sourceDescription,
                    "O valor em " + sourceDescription + " deve ser maior que zero: " + millis, null);
        }
        return Duration.ofMillis(millis);
    }

    private static void validatePositiveDuration(String fieldName, Duration duration) {
        if (duration == null || duration.isZero() || duration.isNegative()) {
            throw new IllegalArgumentException(
                    "O parâmetro '" + fieldName + "' deve ser uma duração estritamente positiva.");
        }
    }

    private static String trimToNull(String value) {
        if (value == null) {
            return null;
        }
        String trimmed = value.trim();
        return trimmed.isEmpty() ? null : trimmed;
    }
}
