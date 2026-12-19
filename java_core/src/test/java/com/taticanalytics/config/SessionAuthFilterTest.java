package com.taticanalytics.config;

import com.taticanalytics.service.HandshakeService;
import com.taticanalytics.service.HandshakeService.HandshakeResult;
import jakarta.servlet.FilterChain;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.springframework.mock.web.MockHttpServletRequest;
import org.springframework.mock.web.MockHttpServletResponse;
import org.springframework.mock.web.MockPart;

import java.io.ByteArrayInputStream;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.HexFormat;
import java.util.concurrent.atomic.AtomicBoolean;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

class SessionAuthFilterTest {
    private static final String SECRET_HEX =
            "000102030405060708090a0b0c0d0e0f101112131415161718191a1b1c1d1e1f";
    private static final String CLIENT_NONCE =
            "a1b2c3d4e5f60718293a4b5c6d7e8f90a1b2c3d4e5f60718293a4b5c6d7e8f90";

    @AfterEach
    void clearSecret() {
        HandshakeService.setConfiguredSecret(null);
    }

    private record DerivedKeys(String sessionId, byte[] reqKey, byte[] respKey) {
    }

    private DerivedKeys establishSession(HandshakeService service) {
        HandshakeResult hs = service.createSession(CLIENT_NONCE);
        byte[] secret = HexFormat.of().parseHex(SECRET_HEX);
        byte[] salt = new byte[64];
        System.arraycopy(HexFormat.of().parseHex(CLIENT_NONCE), 0, salt, 0, 32);
        System.arraycopy(HexFormat.of().parseHex(hs.serverNonce()), 0, salt, 32, 32);
        byte[] prk = HandshakeService.hkdfExtract(salt, secret);
        byte[] reqKey = HandshakeService.hkdfExpand32(
                prk, ("ta-session-v1-req:" + hs.sessionId()).getBytes(StandardCharsets.UTF_8));
        byte[] respKey = HandshakeService.hkdfExpand32(
                prk, ("ta-session-v1-resp:" + hs.sessionId()).getBytes(StandardCharsets.UTF_8));
        return new DerivedKeys(hs.sessionId(), reqKey, respKey);
    }

    private MockHttpServletRequest signedRequest(
            DerivedKeys keys, long counter, String method, String uri, String query, byte[] body) {
        MockHttpServletRequest req = new MockHttpServletRequest(method, uri);
        if (query != null) {
            req.setQueryString(query);
        }
        if (body != null && body.length > 0) {
            req.setContent(body);
        }
        String pathAndQuery = (query == null || query.isEmpty()) ? uri : uri + "?" + query;
        String bodySha = HandshakeService.sha256Hex(body == null ? new byte[0] : body);
        String mac = HexFormat.of().formatHex(HandshakeService.computeRequestMacBytes(
                keys.reqKey(), method, pathAndQuery, counter, bodySha));
        req.addHeader(SessionAuthFilter.HEADER_SESSION, keys.sessionId());
        req.addHeader(SessionAuthFilter.HEADER_COUNTER, Long.toString(counter));
        req.addHeader(SessionAuthFilter.HEADER_BODY_SHA256, bodySha);
        req.addHeader(SessionAuthFilter.HEADER_MAC, mac);
        return req;
    }

    @Test
    void passesThroughUnauthenticatedRequestsInStandaloneMode() throws Exception {
        HandshakeService service = new HandshakeService();
        SessionAuthFilter filter = new SessionAuthFilter(service);
        MockHttpServletRequest req = new MockHttpServletRequest("GET", "/api/v1/analytics/players");
        MockHttpServletResponse resp = new MockHttpServletResponse();
        AtomicBoolean reached = new AtomicBoolean(false);

        filter.doFilter(req, resp, (r, s) -> {
            reached.set(true);
            s.getWriter().write("[]");
        });

        assertTrue(reached.get());
        assertEquals(200, resp.getStatus());
        assertNull(resp.getHeader(SessionAuthFilter.HEADER_RESP_MAC));
    }

    @Test
    void acceptsValidSignedRequestAndAttachesValidResponseMac() throws Exception {
        HandshakeService.configureSecretFromStdin(
                new ByteArrayInputStream((SECRET_HEX + "\n").getBytes(StandardCharsets.US_ASCII)));
        HandshakeService service = new HandshakeService();
        SessionAuthFilter filter = new SessionAuthFilter(service);
        DerivedKeys keys = establishSession(service);

        MockHttpServletRequest req = signedRequest(
                keys, 1L, "GET", "/api/v1/analytics/players", "matchId=42", new byte[0]);
        MockHttpServletResponse resp = new MockHttpServletResponse();

        filter.doFilter(req, resp, (r, s) -> {
            ((MockHttpServletResponse) ((org.springframework.web.util.ContentCachingResponseWrapper) s).getResponse()).setStatus(200);
            s.getWriter().write("{\"ok\":true}");
        });

        assertEquals(200, resp.getStatus());
        assertEquals("{\"ok\":true}", resp.getContentAsString());
        String respMac = resp.getHeader(SessionAuthFilter.HEADER_RESP_MAC);
        assertNotNull(respMac);
        String expectedRespMac = HexFormat.of().formatHex(HandshakeService.computeResponseMacBytes(
                keys.respKey(), 1L, 200, HandshakeService.sha256Hex("{\"ok\":true}".getBytes(StandardCharsets.UTF_8))));
        assertEquals(expectedRespMac, respMac);
    }

    @Test
    void rejectsMissingInvalidReplayedOldCounterModifiedPathMethodBodyAndWrongKey() throws Exception {
        HandshakeService.configureSecretFromStdin(
                new ByteArrayInputStream((SECRET_HEX + "\n").getBytes(StandardCharsets.US_ASCII)));
        HandshakeService service = new HandshakeService();
        SessionAuthFilter filter = new SessionAuthFilter(service);
        DerivedKeys keys = establishSession(service);

        FilterChain okChain = (r, s) -> {
            r.getInputStream().readAllBytes();
            s.getWriter().write("ok");
        };

        // 1. Missing headers
        MockHttpServletResponse r1 = new MockHttpServletResponse();
        filter.doFilter(new MockHttpServletRequest("GET", "/api/v1/analytics/players"), r1, okChain);
        assertEquals(401, r1.getStatus());
        assertEquals(0, r1.getContentAsByteArray().length);

        // 2. Valid request with counter 1
        MockHttpServletRequest valid1 = signedRequest(keys, 1L, "GET", "/api/v1/analytics/players", null, new byte[0]);
        MockHttpServletResponse r2 = new MockHttpServletResponse();
        filter.doFilter(valid1, r2, okChain);
        assertEquals(200, r2.getStatus());

        // 3. Replay of counter 1
        MockHttpServletRequest replay1 = signedRequest(keys, 1L, "GET", "/api/v1/analytics/players", null, new byte[0]);
        MockHttpServletResponse r3 = new MockHttpServletResponse();
        filter.doFilter(replay1, r3, okChain);
        assertEquals(401, r3.getStatus());
        assertEquals(0, r3.getContentAsByteArray().length);

        // 4. Advance counter to 70, then try old counter 2 (outside 64-slot window)
        MockHttpServletResponse r4 = new MockHttpServletResponse();
        filter.doFilter(signedRequest(keys, 70L, "GET", "/api/v1/analytics/players", null, new byte[0]), r4, okChain);
        assertEquals(200, r4.getStatus());

        MockHttpServletResponse r5 = new MockHttpServletResponse();
        filter.doFilter(signedRequest(keys, 2L, "GET", "/api/v1/analytics/players", null, new byte[0]), r5, okChain);
        assertEquals(401, r5.getStatus());

        // 5. Modified path
        MockHttpServletRequest modPath = signedRequest(keys, 71L, "GET", "/api/v1/analytics/players", null, new byte[0]);
        modPath.setRequestURI("/api/v1/analytics/library");
        MockHttpServletResponse r6 = new MockHttpServletResponse();
        filter.doFilter(modPath, r6, okChain);
        assertEquals(401, r6.getStatus());

        // 6. Modified method
        MockHttpServletRequest modMethod = signedRequest(keys, 72L, "GET", "/api/v1/analytics/players", null, new byte[0]);
        modMethod.setMethod("DELETE");
        MockHttpServletResponse r7 = new MockHttpServletResponse();
        filter.doFilter(modMethod, r7, okChain);
        assertEquals(401, r7.getStatus());

        // 7. Modified body
        MockHttpServletRequest modBody = signedRequest(
                keys, 73L, "POST", "/api/v1/analytics/test", null, "{\"a\":1}".getBytes(StandardCharsets.UTF_8));
        modBody.setContent("{\"a\":2}".getBytes(StandardCharsets.UTF_8));
        MockHttpServletResponse r8 = new MockHttpServletResponse();
        filter.doFilter(modBody, r8, okChain);
        assertEquals(401, r8.getStatus());
        assertEquals(0, r8.getContentAsByteArray().length);

        // 8. Wrong key
        byte[] wrongKey = new byte[32];
        DerivedKeys badKeys = new DerivedKeys(keys.sessionId(), wrongKey, keys.respKey());
        MockHttpServletResponse r9 = new MockHttpServletResponse();
        filter.doFilter(signedRequest(badKeys, 74L, "GET", "/api/v1/analytics/players", null, new byte[0]), r9, okChain);
        assertEquals(401, r9.getStatus());
    }

    @Test
    void streamsAndVerifiesLargeSyntheticMultipartBody() throws Exception {
        HandshakeService.configureSecretFromStdin(
                new ByteArrayInputStream((SECRET_HEX + "\n").getBytes(StandardCharsets.US_ASCII)));
        HandshakeService service = new HandshakeService();
        SessionAuthFilter filter = new SessionAuthFilter(service);
        DerivedKeys keys = establishSession(service);

        // 8 MiB synthetic payload
        byte[] largeFile = new byte[8 * 1024 * 1024];
        for (int i = 0; i < largeFile.length; i++) {
            largeFile[i] = (byte) (i * 31);
        }
        byte[] homeTeam = "Home FC".getBytes(StandardCharsets.UTF_8);

        // Parts sorted by name: "file", "homeTeam"
        MessageDigest md = MessageDigest.getInstance("SHA-256");
        md.update("file".getBytes(StandardCharsets.UTF_8));
        md.update((byte) 0);
        md.update(largeFile);
        md.update((byte) 0);
        md.update("homeTeam".getBytes(StandardCharsets.UTF_8));
        md.update((byte) 0);
        md.update(homeTeam);
        md.update((byte) 0);
        String bodySha = HexFormat.of().formatHex(md.digest());

        MockHttpServletRequest req = new MockHttpServletRequest("POST", "/api/v1/analytics/library");
        req.setContentType("multipart/form-data; boundary=test");
        req.addPart(new MockPart("homeTeam", homeTeam));
        req.addPart(new MockPart("file", "match.json", largeFile));
        String mac = HexFormat.of().formatHex(HandshakeService.computeRequestMacBytes(
                keys.reqKey(), "POST", "/api/v1/analytics/library", 1L, bodySha));
        req.addHeader(SessionAuthFilter.HEADER_SESSION, keys.sessionId());
        req.addHeader(SessionAuthFilter.HEADER_COUNTER, "1");
        req.addHeader(SessionAuthFilter.HEADER_BODY_SHA256, bodySha);
        req.addHeader(SessionAuthFilter.HEADER_MAC, mac);

        MockHttpServletResponse resp = new MockHttpServletResponse();
        AtomicBoolean reached = new AtomicBoolean(false);
        filter.doFilter(req, resp, (r, s) -> {
            reached.set(true);
            s.getWriter().write("{\"saved\":true}");
        });

        assertTrue(reached.get());
        assertEquals(200, resp.getStatus());
        assertNotNull(resp.getHeader(SessionAuthFilter.HEADER_RESP_MAC));

        // Now tamper with 1 byte of the 8 MiB file and verify it is rejected BEFORE controller runs
        largeFile[largeFile.length - 1] ^= 1;
        MockHttpServletRequest tampered = new MockHttpServletRequest("POST", "/api/v1/analytics/library");
        tampered.setContentType("multipart/form-data; boundary=test");
        tampered.addPart(new MockPart("homeTeam", homeTeam));
        tampered.addPart(new MockPart("file", "match.json", largeFile));
        String mac2 = HexFormat.of().formatHex(HandshakeService.computeRequestMacBytes(
                keys.reqKey(), "POST", "/api/v1/analytics/library", 2L, bodySha));
        tampered.addHeader(SessionAuthFilter.HEADER_SESSION, keys.sessionId());
        tampered.addHeader(SessionAuthFilter.HEADER_COUNTER, "2");
        tampered.addHeader(SessionAuthFilter.HEADER_BODY_SHA256, bodySha);
        tampered.addHeader(SessionAuthFilter.HEADER_MAC, mac2);

        MockHttpServletResponse resp2 = new MockHttpServletResponse();
        AtomicBoolean reachedTampered = new AtomicBoolean(false);
        filter.doFilter(tampered, resp2, (r, s) -> reachedTampered.set(true));

        assertFalse(reachedTampered.get());
        assertEquals(401, resp2.getStatus());
    }
}
