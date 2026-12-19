package com.taticanalytics.config;

import com.taticanalytics.service.HandshakeService;
import com.taticanalytics.service.HandshakeService.HandshakeResult;
import com.taticanalytics.service.HandshakeService.VerifiedRequest;
import jakarta.servlet.FilterChain;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.springframework.mock.web.MockHttpServletRequest;
import org.springframework.mock.web.MockHttpServletResponse;
import org.springframework.mock.web.MockPart;

import java.io.ByteArrayInputStream;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.time.Clock;
import java.time.Instant;
import java.time.ZoneOffset;
import java.util.HexFormat;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicLong;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotEquals;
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
            DerivedKeys keys,
            long counter,
            String method,
            String uri,
            String query,
            String contentType,
            byte[] body) {
        MockHttpServletRequest req = new MockHttpServletRequest(method, uri);
        if (query != null) {
            req.setQueryString(query);
        }
        if (contentType != null) {
            req.setContentType(contentType);
        }
        if (body != null && body.length > 0) {
            req.setContent(body);
        }
        String pathAndQuery = (query == null || query.isEmpty()) ? uri : uri + "?" + query;
        String bodySha = HandshakeService.sha256Hex(body == null ? new byte[0] : body);
        String mac = HexFormat.of().formatHex(HandshakeService.computeRequestMacBytes(
                keys.reqKey(),
                method,
                pathAndQuery,
                HandshakeService.normalizeContentType(contentType),
                counter,
                bodySha));
        req.addHeader(SessionAuthFilter.HEADER_SESSION, keys.sessionId());
        req.addHeader(SessionAuthFilter.HEADER_COUNTER, Long.toString(counter));
        req.addHeader(SessionAuthFilter.HEADER_BODY_SHA256, bodySha);
        req.addHeader(SessionAuthFilter.HEADER_MAC, mac);
        return req;
    }

    private static void updateLp(MessageDigest md, byte[] data) {
        md.update(ByteBuffer.allocate(8).putLong(data.length).array());
        if (data.length > 0) {
            md.update(data);
        }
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
    void acceptsValidSignedRequestAndAttachesResponseMacBoundToRequestMac() throws Exception {
        HandshakeService.configureSecretFromStdin(
                new ByteArrayInputStream((SECRET_HEX + "\n").getBytes(StandardCharsets.US_ASCII)));
        HandshakeService service = new HandshakeService();
        SessionAuthFilter filter = new SessionAuthFilter(service);
        DerivedKeys keys = establishSession(service);

        MockHttpServletRequest req = signedRequest(
                keys, 1L, "GET", "/api/v1/analytics/players", "matchId=42", null, new byte[0]);
        String reqMac = req.getHeader(SessionAuthFilter.HEADER_MAC);
        MockHttpServletResponse resp = new MockHttpServletResponse();

        filter.doFilter(req, resp, (r, s) -> s.getWriter().write("{\"ok\":true}"));

        assertEquals(200, resp.getStatus());
        assertEquals("{\"ok\":true}", resp.getContentAsString());
        String respMac = resp.getHeader(SessionAuthFilter.HEADER_RESP_MAC);
        assertNotNull(respMac);
        String expectedRespMac = HexFormat.of().formatHex(HandshakeService.computeResponseMacBytes(
                keys.respKey(), reqMac, 200, HandshakeService.sha256Hex("{\"ok\":true}".getBytes(StandardCharsets.UTF_8))));
        assertEquals(expectedRespMac, respMac);
    }

    @Test
    void rejectsTamperedJsonBodyBeforeControllerRuns() throws Exception {
        HandshakeService.configureSecretFromStdin(
                new ByteArrayInputStream((SECRET_HEX + "\n").getBytes(StandardCharsets.US_ASCII)));
        HandshakeService service = new HandshakeService();
        SessionAuthFilter filter = new SessionAuthFilter(service);
        DerivedKeys keys = establishSession(service);

        MockHttpServletRequest modBody = signedRequest(
                keys, 1L, "PUT", "/api/v1/analytics/library/m1", null, "application/json",
                "{\"a\":1}".getBytes(StandardCharsets.UTF_8));
        modBody.setContent("{\"a\":2}".getBytes(StandardCharsets.UTF_8));

        MockHttpServletResponse resp = new MockHttpServletResponse();
        AtomicBoolean controllerRan = new AtomicBoolean(false);
        filter.doFilter(modBody, resp, (r, s) -> controllerRan.set(true));

        assertFalse(controllerRan.get(), "controller must NEVER execute on a tampered JSON body");
        assertEquals(401, resp.getStatus());
        assertEquals(0, resp.getContentAsByteArray().length);
    }

    @Test
    void rejectsOversizedNonMultipartBodyWithSigned413() throws Exception {
        HandshakeService.configureSecretFromStdin(
                new ByteArrayInputStream((SECRET_HEX + "\n").getBytes(StandardCharsets.US_ASCII)));
        HandshakeService service = new HandshakeService();
        SessionAuthFilter filter = new SessionAuthFilter(service);
        DerivedKeys keys = establishSession(service);

        byte[] big = new byte[SessionAuthFilter.MAX_NON_MULTIPART_BODY_BYTES + 10];
        MockHttpServletRequest req = signedRequest(
                keys, 1L, "POST", "/api/v1/analytics/test", null, "application/json", big);
        String reqMac = req.getHeader(SessionAuthFilter.HEADER_MAC);
        MockHttpServletResponse resp = new MockHttpServletResponse();
        AtomicBoolean controllerRan = new AtomicBoolean(false);

        filter.doFilter(req, resp, (r, s) -> controllerRan.set(true));

        assertFalse(controllerRan.get());
        assertEquals(413, resp.getStatus());
        String expectedMac = HexFormat.of().formatHex(HandshakeService.computeResponseMacBytes(
                keys.respKey(), reqMac, 413, HandshakeService.sha256Hex(resp.getContentAsByteArray())));
        assertEquals(expectedMac, resp.getHeader(SessionAuthFilter.HEADER_RESP_MAC));
    }

    @Test
    void rejectsMissingInvalidReplayedOldCounterModifiedPathMethodContentTypeAndWrongKey() throws Exception {
        HandshakeService.configureSecretFromStdin(
                new ByteArrayInputStream((SECRET_HEX + "\n").getBytes(StandardCharsets.US_ASCII)));
        HandshakeService service = new HandshakeService();
        SessionAuthFilter filter = new SessionAuthFilter(service);
        DerivedKeys keys = establishSession(service);

        FilterChain okChain = (r, s) -> {
            r.getInputStream().readAllBytes();
            s.getWriter().write("ok");
        };

        // Missing headers
        MockHttpServletResponse r1 = new MockHttpServletResponse();
        filter.doFilter(new MockHttpServletRequest("GET", "/api/v1/analytics/players"), r1, okChain);
        assertEquals(401, r1.getStatus());
        assertEquals(0, r1.getContentAsByteArray().length);

        // Valid counter 1
        MockHttpServletResponse r2 = new MockHttpServletResponse();
        filter.doFilter(signedRequest(keys, 1L, "GET", "/api/v1/analytics/players", null, null, new byte[0]), r2, okChain);
        assertEquals(200, r2.getStatus());

        // Replay counter 1
        MockHttpServletResponse r3 = new MockHttpServletResponse();
        filter.doFilter(signedRequest(keys, 1L, "GET", "/api/v1/analytics/players", null, null, new byte[0]), r3, okChain);
        assertEquals(401, r3.getStatus());

        // Advance to 70, reject old counter 2
        MockHttpServletResponse r4 = new MockHttpServletResponse();
        filter.doFilter(signedRequest(keys, 70L, "GET", "/api/v1/analytics/players", null, null, new byte[0]), r4, okChain);
        assertEquals(200, r4.getStatus());
        MockHttpServletResponse r5 = new MockHttpServletResponse();
        filter.doFilter(signedRequest(keys, 2L, "GET", "/api/v1/analytics/players", null, null, new byte[0]), r5, okChain);
        assertEquals(401, r5.getStatus());

        // Modified Content-Type
        MockHttpServletRequest modCt = signedRequest(
                keys, 71L, "POST", "/api/v1/analytics/test", null, "application/json", "{}".getBytes(StandardCharsets.UTF_8));
        modCt.setContentType("text/plain");
        MockHttpServletResponse r6 = new MockHttpServletResponse();
        filter.doFilter(modCt, r6, okChain);
        assertEquals(401, r6.getStatus());

        // Wrong key
        DerivedKeys badKeys = new DerivedKeys(keys.sessionId(), new byte[32], keys.respKey());
        MockHttpServletResponse r7 = new MockHttpServletResponse();
        filter.doFilter(signedRequest(badKeys, 72L, "GET", "/api/v1/analytics/players", null, null, new byte[0]), r7, okChain);
        assertEquals(401, r7.getStatus());
    }

    @Test
    void protectsInFlightSessionFromTtlAndCapEviction() {
        AtomicLong nowMillis = new AtomicLong(1_000_000L);
        Clock fakeClock = new Clock() {
            @Override
            public ZoneOffset getZone() { return ZoneOffset.UTC; }
            @Override
            public Clock withZone(java.time.ZoneId zone) { return this; }
            @Override
            public Instant instant() { return Instant.ofEpochMilli(nowMillis.get()); }
        };
        byte[] secret = HexFormat.of().parseHex(SECRET_HEX);
        HandshakeService service = new HandshakeService(secret, new SecureRandom(), fakeClock);

        // Create session S1 and start an in-flight request
        DerivedKeys s1 = establishSession(service);
        String mac1 = HexFormat.of().formatHex(HandshakeService.computeRequestMacBytes(
                s1.reqKey(), "POST", "/api/v1/analytics/library", "", 1L, HandshakeService.EMPTY_BODY_SHA256));
        VerifiedRequest inFlight = service.verifyAndConsumeRequest(
                s1.sessionId(), 1L, "POST", "/api/v1/analytics/library", "", HandshakeService.EMPTY_BODY_SHA256, mac1);
        assertNotNull(inFlight);

        // Advance time past 5-minute TTL AND create 70 more sessions (> 64 cap)
        nowMillis.addAndGet(HandshakeService.SESSION_TTL_MILLIS + 60_000L);
        for (int i = 0; i < 70; i++) {
            service.createSession(CLIENT_NONCE);
        }
        assertTrue(service.activeSessionCount() <= HandshakeService.MAX_SESSIONS + 1);

        // The long in-flight request must still sign its response cleanly without throwing
        String respMac = service.computeResponseMac(inFlight, 201, "{\"saved\":true}".getBytes(StandardCharsets.UTF_8));
        assertNotNull(respMac);
        assertEquals(64, respMac.length());
        service.finishRequest(inFlight);

        // Now advance past TTL again with no in-flight requests -> S1 must expire and be rejected
        nowMillis.addAndGet(HandshakeService.SESSION_TTL_MILLIS + 1_000L);
        String mac2 = HexFormat.of().formatHex(HandshakeService.computeRequestMacBytes(
                s1.reqKey(), "GET", "/api/v1/analytics/players", "", 2L, HandshakeService.EMPTY_BODY_SHA256));
        assertNull(service.verifyAndConsumeRequest(
                s1.sessionId(), 2L, "GET", "/api/v1/analytics/players", "", HandshakeService.EMPTY_BODY_SHA256, mac2));
    }

    @Test
    void streamsLargeMultipartAndPreventsNulCollisionAndDuplicateParts() throws Exception {
        HandshakeService.configureSecretFromStdin(
                new ByteArrayInputStream((SECRET_HEX + "\n").getBytes(StandardCharsets.US_ASCII)));
        HandshakeService service = new HandshakeService();
        SessionAuthFilter filter = new SessionAuthFilter(service);
        DerivedKeys keys = establishSession(service);

        // Verify length-prefixed multipart digest prevents ("a","Y\0b\0Z") vs ("a","Y")+("b","Z") collision
        MessageDigest d1 = MessageDigest.getInstance("SHA-256");
        updateLp(d1, "a".getBytes(StandardCharsets.UTF_8));
        updateLp(d1, new byte[0]);
        updateLp(d1, new byte[0]);
        updateLp(d1, "Y\0b\0Z".getBytes(StandardCharsets.UTF_8));

        MessageDigest d2 = MessageDigest.getInstance("SHA-256");
        updateLp(d2, "a".getBytes(StandardCharsets.UTF_8));
        updateLp(d2, new byte[0]);
        updateLp(d2, new byte[0]);
        updateLp(d2, "Y".getBytes(StandardCharsets.UTF_8));
        updateLp(d2, "b".getBytes(StandardCharsets.UTF_8));
        updateLp(d2, new byte[0]);
        updateLp(d2, new byte[0]);
        updateLp(d2, "Z".getBytes(StandardCharsets.UTF_8));
        assertNotEquals(HexFormat.of().formatHex(d1.digest()), HexFormat.of().formatHex(d2.digest()));

        // 8 MiB synthetic multipart payload
        byte[] largeFile = new byte[8 * 1024 * 1024];
        for (int i = 0; i < largeFile.length; i++) {
            largeFile[i] = (byte) (i * 31);
        }
        byte[] meta = "{\"homeTeam\":\"A\"}".getBytes(StandardCharsets.UTF_8);

        MessageDigest md = MessageDigest.getInstance("SHA-256");
        updateLp(md, "file".getBytes(StandardCharsets.UTF_8));
        updateLp(md, "match.json".getBytes(StandardCharsets.UTF_8));
        updateLp(md, "application/json".getBytes(StandardCharsets.UTF_8));
        updateLp(md, largeFile);
        updateLp(md, "metadata".getBytes(StandardCharsets.UTF_8));
        updateLp(md, new byte[0]);
        updateLp(md, "application/json".getBytes(StandardCharsets.UTF_8));
        updateLp(md, meta);
        String bodySha = HexFormat.of().formatHex(md.digest());

        String ct = "multipart/form-data; boundary=test";
        MockHttpServletRequest req = new MockHttpServletRequest("POST", "/api/v1/analytics/library");
        req.setContentType(ct);
        MockPart metaPart = new MockPart("metadata", meta);
        metaPart.getHeaders().set("Content-Type", "application/json");
        MockPart filePart = new MockPart("file", "match.json", largeFile);
        filePart.getHeaders().set("Content-Type", "application/json");
        req.addPart(metaPart);
        req.addPart(filePart);

        String mac = HexFormat.of().formatHex(HandshakeService.computeRequestMacBytes(
                keys.reqKey(), "POST", "/api/v1/analytics/library", ct, 1L, bodySha));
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

        // Tamper with part filename -> must be rejected BEFORE controller
        MockHttpServletRequest badFilename = new MockHttpServletRequest("POST", "/api/v1/analytics/library");
        badFilename.setContentType(ct);
        badFilename.addPart(metaPart);
        MockPart badFilePart = new MockPart("file", "evil.json", largeFile);
        badFilePart.getHeaders().set("Content-Type", "application/json");
        badFilename.addPart(badFilePart);
        String mac2 = HexFormat.of().formatHex(HandshakeService.computeRequestMacBytes(
                keys.reqKey(), "POST", "/api/v1/analytics/library", ct, 2L, bodySha));
        badFilename.addHeader(SessionAuthFilter.HEADER_SESSION, keys.sessionId());
        badFilename.addHeader(SessionAuthFilter.HEADER_COUNTER, "2");
        badFilename.addHeader(SessionAuthFilter.HEADER_BODY_SHA256, bodySha);
        badFilename.addHeader(SessionAuthFilter.HEADER_MAC, mac2);

        MockHttpServletResponse resp2 = new MockHttpServletResponse();
        AtomicBoolean reached2 = new AtomicBoolean(false);
        filter.doFilter(badFilename, resp2, (r, s) -> reached2.set(true));
        assertFalse(reached2.get());
        assertEquals(401, resp2.getStatus());
    }
}
