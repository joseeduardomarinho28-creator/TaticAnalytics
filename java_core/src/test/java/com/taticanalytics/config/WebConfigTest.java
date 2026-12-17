package com.taticanalytics.config;

import org.junit.jupiter.api.Nested;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.core.io.ClassPathResource;
import org.springframework.http.MediaType;
import org.springframework.mock.web.MockMultipartFile;
import org.springframework.test.context.TestPropertySource;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.request.MockHttpServletRequestBuilder;

import static org.assertj.core.api.Assertions.assertThatIllegalArgumentException;
import static org.springframework.http.HttpHeaders.*;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.*;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.*;

@SpringBootTest
@AutoConfigureMockMvc
class WebConfigTest {
    private static final String PLAYERS = "/api/v1/analytics/players";
    private static final String MATCHES = "/api/v1/analytics/matches";
    private static final String LOCAL_ORIGIN = "http://localhost:3000";

    @Autowired
    private MockMvc mvc;

    @ParameterizedTest
    @ValueSource(strings = {LOCAL_ORIGIN, "http://127.0.0.1:3000"})
    void allowsQueriesFromLocalBrowserOrigins(String origin) throws Exception {
        mvc.perform(get(PLAYERS).header(ORIGIN, origin))
                .andExpect(status().isOk())
                .andExpect(header().string(ACCESS_CONTROL_ALLOW_ORIGIN, origin))
                .andExpect(header().doesNotExist(ACCESS_CONTROL_ALLOW_CREDENTIALS));
    }

    @Test
    void keepsNativeAndSameOriginQueriesWorking() throws Exception {
        mvc.perform(get(PLAYERS))
                .andExpect(status().isOk())
                .andExpect(header().doesNotExist(ACCESS_CONTROL_ALLOW_ORIGIN));
        mvc.perform(get(PLAYERS).header(ORIGIN, "http://localhost"))
                .andExpect(status().isOk())
                .andExpect(header().doesNotExist(ACCESS_CONTROL_ALLOW_ORIGIN));
    }

    @Test
    void acceptsQueryAndUploadPreflights() throws Exception {
        mvc.perform(options(PLAYERS).header(ORIGIN, LOCAL_ORIGIN)
                        .header(ACCESS_CONTROL_REQUEST_METHOD, "GET")
                        .header(ACCESS_CONTROL_REQUEST_HEADERS, "Accept"))
                .andExpect(status().isOk())
                .andExpect(header().string(ACCESS_CONTROL_ALLOW_ORIGIN, LOCAL_ORIGIN))
                .andExpect(header().string(ACCESS_CONTROL_ALLOW_HEADERS, "Accept"));

        mvc.perform(uploadPreflight(LOCAL_ORIGIN, "POST").header(ACCESS_CONTROL_REQUEST_HEADERS, "Content-Type"))
                .andExpect(status().isOk())
                .andExpect(header().string(ACCESS_CONTROL_ALLOW_ORIGIN, LOCAL_ORIGIN))
                .andExpect(header().string(ACCESS_CONTROL_ALLOW_METHODS, "GET,POST"))
                .andExpect(header().string(ACCESS_CONTROL_ALLOW_HEADERS, "Content-Type"))
                .andExpect(header().doesNotExist(ACCESS_CONTROL_ALLOW_CREDENTIALS))
                .andExpect(header().stringValues(VARY, ORIGIN, ACCESS_CONTROL_REQUEST_METHOD,
                        ACCESS_CONTROL_REQUEST_HEADERS))
                .andExpect(content().string(""));
    }

    @Test
    void acceptsActualMultipartFromAllowedBrowserOrigin() throws Exception {
        mvc.perform(multipart(MATCHES).file(trackingFile()).header(ORIGIN, LOCAL_ORIGIN))
                .andExpect(status().isCreated())
                .andExpect(header().string(ACCESS_CONTROL_ALLOW_ORIGIN, LOCAL_ORIGIN))
                .andExpect(jsonPath("$.matchId").isString());
    }

    @ParameterizedTest
    @ValueSource(strings = {"https://example.test", "http://localhost:3001", "http://localhost.example.test:3000",
            "https://localhost:3000", "null"})
    void rejectsUnlistedBrowserOrigins(String origin) throws Exception {
        mvc.perform(get(PLAYERS).header(ORIGIN, origin))
                .andExpect(status().isForbidden())
                .andExpect(header().doesNotExist(ACCESS_CONTROL_ALLOW_ORIGIN));
        mvc.perform(uploadPreflight(origin, "POST"))
                .andExpect(status().isForbidden())
                .andExpect(header().doesNotExist(ACCESS_CONTROL_ALLOW_ORIGIN));
    }

    @Test
    void rejectsActualMultipartFromUnlistedBrowserOrigin() throws Exception {
        mvc.perform(multipart(MATCHES).file(trackingFile()).header(ORIGIN, "https://example.test"))
                .andExpect(status().isForbidden())
                .andExpect(header().doesNotExist(ACCESS_CONTROL_ALLOW_ORIGIN));
    }

    @Test
    void preservesCorsHeadersOnUnsupportedMediaTypeForAllowedOriginAndBlocksUnlisted() throws Exception {
        mvc.perform(post(MATCHES).contentType(MediaType.APPLICATION_JSON).content("{}").header(ORIGIN, LOCAL_ORIGIN))
                .andExpect(status().isUnsupportedMediaType())
                .andExpect(header().string(ACCESS_CONTROL_ALLOW_ORIGIN, LOCAL_ORIGIN))
                .andExpect(jsonPath("$.status").value(415));
        mvc.perform(post(MATCHES).contentType(MediaType.APPLICATION_JSON).content("{}")
                        .header(ORIGIN, "https://example.test"))
                .andExpect(status().isForbidden())
                .andExpect(header().doesNotExist(ACCESS_CONTROL_ALLOW_ORIGIN));
    }

    @Test
    void doesNotApplyAnalyticsCorsOutsideAnalyticsRoutes() throws Exception {
        mvc.perform(get("/api/other").header(ORIGIN, LOCAL_ORIGIN))
                .andExpect(header().doesNotExist(ACCESS_CONTROL_ALLOW_ORIGIN));
    }

    @ParameterizedTest
    @ValueSource(strings = {"PUT", "DELETE"})
    void allowsLibraryItemPreflightForExplicitOrigins(String method) throws Exception {
        String item = "/api/v1/analytics/library/0f25ca79-2a36-471f-b6cd-96ea7be2b597";
        mvc.perform(options(item).header(ORIGIN, LOCAL_ORIGIN)
                        .header(ACCESS_CONTROL_REQUEST_METHOD, method)
                        .header(ACCESS_CONTROL_REQUEST_HEADERS, "Content-Type"))
                .andExpect(status().isOk())
                .andExpect(header().string(ACCESS_CONTROL_ALLOW_METHODS, "PUT,DELETE"))
                .andExpect(header().string(ACCESS_CONTROL_ALLOW_ORIGIN, LOCAL_ORIGIN));
        mvc.perform(options(item).header(ORIGIN, "https://example.test")
                        .header(ACCESS_CONTROL_REQUEST_METHOD, method))
                .andExpect(status().isForbidden());
    }

    @ParameterizedTest
    @ValueSource(strings = {"PUT", "DELETE", "OPTIONS", "HEAD"})
    void rejectsPreflightForOtherMethods(String method) throws Exception {
        mvc.perform(uploadPreflight(LOCAL_ORIGIN, method))
                .andExpect(status().isForbidden())
                .andExpect(header().doesNotExist(ACCESS_CONTROL_ALLOW_ORIGIN));
    }

    @Test
    void rejectsActualDisallowedMethodsFromAllowedOrigin() throws Exception {
        mvc.perform(put(PLAYERS).header(ORIGIN, LOCAL_ORIGIN))
                .andExpect(status().isForbidden())
                .andExpect(header().doesNotExist(ACCESS_CONTROL_ALLOW_ORIGIN));
        mvc.perform(delete(PLAYERS).header(ORIGIN, LOCAL_ORIGIN))
                .andExpect(status().isForbidden())
                .andExpect(header().doesNotExist(ACCESS_CONTROL_ALLOW_ORIGIN));
        mvc.perform(head(PLAYERS).header(ORIGIN, LOCAL_ORIGIN))
                .andExpect(status().isForbidden())
                .andExpect(header().doesNotExist(ACCESS_CONTROL_ALLOW_ORIGIN));
    }

    @Test
    void neverGrantsUnlistedHeadersInPreflight() throws Exception {
        mvc.perform(uploadPreflight(LOCAL_ORIGIN, "POST")
                        .header(ACCESS_CONTROL_REQUEST_HEADERS, "Authorization"))
                .andExpect(status().isForbidden())
                .andExpect(header().doesNotExist(ACCESS_CONTROL_ALLOW_ORIGIN));

        // Spring returns the allowed subset. The browser requires every requested header to be listed.
        mvc.perform(uploadPreflight(LOCAL_ORIGIN, "POST")
                        .header(ACCESS_CONTROL_REQUEST_HEADERS, "Content-Type, Authorization"))
                .andExpect(status().isOk())
                .andExpect(header().string(ACCESS_CONTROL_ALLOW_HEADERS, "Content-Type"));
    }

    @ParameterizedTest
    @ValueSource(strings = {"*", "http://localhost:3000, *", "https://*.example.test", "null", "file://localhost",
            "HTTP://localhost:3000", "https://example.test/path", "https://example.test/",
            "https://example.test?query", "https://example.test#fragment", "https://user@example.test",
            "https://example.test:", "https://example.test:0", "https://example.test:-1",
            "https://example.test:65536", LOCAL_ORIGIN + ","})
    void rejectsInvalidConfiguredOrigins(String origins) {
        assertThatIllegalArgumentException().isThrownBy(() -> new WebConfig(origins))
                .withMessageContaining("taticanalytics.cors.allowed-origins");
    }

    @Nested
    @TestPropertySource(properties =
            "taticanalytics.cors.allowed-origins=https://preview.example.test, http://localhost:5173")
    class ConfiguredOrigins {
        @ParameterizedTest
        @ValueSource(strings = {"https://preview.example.test", "http://localhost:5173"})
        void replacesDefaultsWithConfiguredOrigins(String origin, @Autowired MockMvc mvc) throws Exception {
            mvc.perform(get(PLAYERS).header(ORIGIN, origin))
                    .andExpect(status().isOk())
                    .andExpect(header().string(ACCESS_CONTROL_ALLOW_ORIGIN, origin));
            mvc.perform(get(PLAYERS).header(ORIGIN, LOCAL_ORIGIN))
                    .andExpect(status().isForbidden())
                    .andExpect(header().doesNotExist(ACCESS_CONTROL_ALLOW_ORIGIN));
        }
    }

    @Nested
    @TestPropertySource(properties = "taticanalytics.cors.allowed-origins="
            + "http://a.test:80, https://b.test:443, http://a.test, http://c.test:443, https://d.test:80, http://[::1]:80")
    class NormalizedDefaultPorts {
        @ParameterizedTest
        @ValueSource(strings = {"http://a.test", "https://b.test", "http://c.test:443", "https://d.test:80", "http://[::1]"})
        void normalizesDefaultPortsAndPreservesNonDefaultPorts(String origin, @Autowired MockMvc mvc) throws Exception {
            mvc.perform(get(PLAYERS).header(ORIGIN, origin))
                    .andExpect(status().isOk())
                    .andExpect(header().string(ACCESS_CONTROL_ALLOW_ORIGIN, origin));
        }

        @ParameterizedTest
        @ValueSource(strings = {"http://a.test:80", "https://b.test:443", "http://c.test", "https://d.test"})
        void rejectsNonCanonicalOrMismatchedPorts(String origin, @Autowired MockMvc mvc) throws Exception {
            mvc.perform(get(PLAYERS).header(ORIGIN, origin))
                    .andExpect(status().isForbidden())
                    .andExpect(header().doesNotExist(ACCESS_CONTROL_ALLOW_ORIGIN));
        }
    }

    @Nested
    @TestPropertySource(properties = "taticanalytics.cors.allowed-origins=")
    class NoBrowserOrigins {
        @Test
        void disablesCrossOriginRequestsAndKeepsNativeUploadWorking(@Autowired MockMvc mvc) throws Exception {
            mvc.perform(uploadPreflight(LOCAL_ORIGIN, "POST"))
                    .andExpect(status().isForbidden())
                    .andExpect(header().doesNotExist(ACCESS_CONTROL_ALLOW_ORIGIN));
            mvc.perform(multipart(MATCHES).file(trackingFile()))
                    .andExpect(status().isCreated())
                    .andExpect(header().doesNotExist(ACCESS_CONTROL_ALLOW_ORIGIN));
        }
    }

    private static MockHttpServletRequestBuilder uploadPreflight(String origin, String method) {
        return options(MATCHES).header(ORIGIN, origin).header(ACCESS_CONTROL_REQUEST_METHOD, method);
    }

    private static MockMultipartFile trackingFile() throws Exception {
        return new MockMultipartFile("file", "tracking.json", MediaType.APPLICATION_JSON_VALUE,
                new ClassPathResource("tracking_upload.json").getContentAsByteArray());
    }
}
