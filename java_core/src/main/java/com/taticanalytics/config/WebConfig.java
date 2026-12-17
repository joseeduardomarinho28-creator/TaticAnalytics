package com.taticanalytics.config;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.web.servlet.FilterRegistrationBean;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.core.Ordered;
import org.springframework.http.HttpHeaders;
import org.springframework.web.cors.CorsConfiguration;
import org.springframework.web.cors.UrlBasedCorsConfigurationSource;
import org.springframework.web.filter.CorsFilter;

import java.net.URI;
import java.net.URISyntaxException;
import java.util.Arrays;
import java.util.List;

@Configuration
public class WebConfig {
    private final List<String> allowedOrigins;

    public WebConfig(@Value("${taticanalytics.cors.allowed-origins}") String origins) {
        allowedOrigins = origins.isBlank() ? List.of() : Arrays.stream(origins.split(",", -1))
                .map(String::strip)
                .map(WebConfig::normalizeOrigin)
                .distinct()
                .toList();
    }

    @Bean
    public FilterRegistrationBean<CorsFilter> analyticsCorsFilter() {
        CorsConfiguration config = new CorsConfiguration();
        config.setAllowedOrigins(allowedOrigins);
        // Spring handles OPTIONS preflight using the method requested by the browser.
        config.setAllowedMethods(List.of("GET", "POST"));
        config.setAllowedHeaders(List.of(HttpHeaders.ACCEPT, HttpHeaders.CONTENT_TYPE));
        config.setAllowCredentials(false);
        config.setMaxAge(3600L);

        UrlBasedCorsConfigurationSource source = new UrlBasedCorsConfigurationSource();
        CorsConfiguration libraryConfig = new CorsConfiguration(config);
        libraryConfig.setAllowedMethods(List.of("PUT", "DELETE"));
        source.registerCorsConfiguration("/api/v1/analytics/library/*", libraryConfig);
        source.registerCorsConfiguration("/api/v1/analytics/**", config);

        FilterRegistrationBean<CorsFilter> registration = new FilterRegistrationBean<>(new CorsFilter(source));
        registration.addUrlPatterns("/api/v1/analytics/*");
        // Run before DispatcherServlet so allowed origins keep CORS headers on 413/415
        // and blocked origins fail fast with 403 before multipart parsing.
        registration.setOrder(Ordered.HIGHEST_PRECEDENCE + 1);
        return registration;
    }

    private static String normalizeOrigin(String origin) {
        try {
            URI uri = new URI(origin);
            String scheme = uri.getScheme();
            String host = uri.getHost();
            int port = uri.getPort();
            if (("http".equals(scheme) || "https".equals(scheme))
                    && host != null && uri.getRawUserInfo() == null
                    && !uri.getRawAuthority().endsWith(":")
                    && (port == -1 || (port > 0 && port <= 65535))
                    && uri.getRawPath().isEmpty() && uri.getRawQuery() == null && uri.getRawFragment() == null) {
                boolean defaultPort = ("http".equals(scheme) && port == 80)
                        || ("https".equals(scheme) && port == 443);
                return (port == -1 || defaultPort)
                        ? scheme + "://" + host
                        : scheme + "://" + host + ":" + port;
            }
        } catch (URISyntaxException ignored) {
            // Keep invalid configuration values out of the startup diagnostic.
        }
        throw new IllegalArgumentException(
                "taticanalytics.cors.allowed-origins must contain explicit HTTP(S) origins (scheme, host, optional port)");
    }
}
