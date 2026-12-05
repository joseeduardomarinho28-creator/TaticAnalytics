package com.taticanalytics.config;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Configuration;
import org.springframework.http.HttpHeaders;
import org.springframework.web.servlet.config.annotation.CorsRegistry;
import org.springframework.web.servlet.config.annotation.WebMvcConfigurer;

import java.net.URI;
import java.net.URISyntaxException;
import java.util.Arrays;

@Configuration
public class WebConfig implements WebMvcConfigurer {
    private final String[] allowedOrigins;

    public WebConfig(@Value("${taticanalytics.cors.allowed-origins}") String origins) {
        allowedOrigins = origins.isBlank() ? new String[0] : Arrays.stream(origins.split(",", -1))
                .map(String::strip)
                .map(WebConfig::validateOrigin)
                .toArray(String[]::new);
    }

    @Override
    public void addCorsMappings(CorsRegistry registry) {
        registry.addMapping("/api/v1/analytics/**")
                .allowedOrigins(allowedOrigins)
                // Spring handles OPTIONS preflight using the requested GET or POST method.
                .allowedMethods("GET", "POST")
                .allowedHeaders(HttpHeaders.ACCEPT, HttpHeaders.CONTENT_TYPE)
                .allowCredentials(false)
                .maxAge(3600);
    }

    private static String validateOrigin(String origin) {
        try {
            URI uri = new URI(origin);
            if (("http".equals(uri.getScheme()) || "https".equals(uri.getScheme()))
                    && uri.getHost() != null && uri.getRawUserInfo() == null
                    && !uri.getRawAuthority().endsWith(":")
                    && (uri.getPort() == -1 || (uri.getPort() > 0 && uri.getPort() <= 65535))
                    && uri.getRawPath().isEmpty() && uri.getRawQuery() == null && uri.getRawFragment() == null) {
                return origin;
            }
        } catch (URISyntaxException ignored) {
            // Keep invalid configuration values out of the startup diagnostic.
        }
        throw new IllegalArgumentException(
                "taticanalytics.cors.allowed-origins must contain explicit HTTP(S) origins (scheme, host, optional port)");
    }
}
