package com.taticanalytics.controller;

import com.taticanalytics.service.HandshakeService;
import com.taticanalytics.service.HandshakeService.HandshakeResult;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.mock.web.MockHttpServletRequest;
import org.springframework.web.server.ResponseStatusException;

import java.io.ByteArrayInputStream;
import java.nio.charset.StandardCharsets;
import java.util.HexFormat;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

class HandshakeControllerTest {
    private static final String SECRET_HEX =
            "000102030405060708090a0b0c0d0e0f101112131415161718191a1b1c1d1e1f";
    private static final String CLIENT_NONCE =
            "a1b2c3d4e5f60718293a4b5c6d7e8f90a1b2c3d4e5f60718293a4b5c6d7e8f90";
    private static final String SERVER_NONCE =
            "102132435465768798a9bacbdcedfe0f102132435465768798a9bacbdcedfe0f";
    private static final String SESSION_ID = "0123456789abcdef0123456789abcdef";

    @AfterEach
    void clearSecret() {
        HandshakeService.setConfiguredSecret(null);
    }

    @Test
    void returnsSessionIdServerNonceAndValidHmac() throws Exception {
        HandshakeService.configureSecretFromStdin(
                new ByteArrayInputStream((SECRET_HEX + "\n").getBytes(StandardCharsets.US_ASCII)));
        HandshakeService service = new HandshakeService();
        assertTrue(service.isEnabled());
        HandshakeController controller = new HandshakeController(service);

        ResponseEntity<Map<String, String>> response = controller.handshake(CLIENT_NONCE, null);
        assertEquals(HttpStatus.OK, response.getStatusCode());
        assertEquals("no-store", response.getHeaders().getCacheControl());
        Map<String, String> body = response.getBody();
        assertNotNull(body);
        assertEquals(32, body.get("sessionId").length());
        assertEquals(64, body.get("serverNonce").length());
        assertEquals(64, body.get("hmac").length());
    }

    @Test
    void matchesKnownAnswerVectorsComputedIndependentlyInPython() {
        byte[] secret = HexFormat.of().parseHex(SECRET_HEX);
        byte[] clientBytes = HexFormat.of().parseHex(CLIENT_NONCE);
        byte[] serverBytes = HexFormat.of().parseHex(SERVER_NONCE);
        byte[] salt = new byte[64];
        System.arraycopy(clientBytes, 0, salt, 0, 32);
        System.arraycopy(serverBytes, 0, salt, 32, 32);

        byte[] prk = HandshakeService.hkdfExtract(salt, secret);
        assertEquals(
                "fbce0720eb1832e4c90d75bfac56cd90602e08929bb0f3076a69a4b1ba54a8a4",
                HexFormat.of().formatHex(prk));

        byte[] reqKey = HandshakeService.hkdfExpand32(
                prk, ("ta-session-v1-req:" + SESSION_ID).getBytes(StandardCharsets.UTF_8));
        assertEquals(
                "e1bd805855c99ae8424aeff2e1f532cf7860d27e2575222c878081799a540b0e",
                HexFormat.of().formatHex(reqKey));

        byte[] respKey = HandshakeService.hkdfExpand32(
                prk, ("ta-session-v1-resp:" + SESSION_ID).getBytes(StandardCharsets.UTF_8));
        assertEquals(
                "64aeb923f0e65cdf099bbfac4abc74bb37e9fc60e698f154421070e397be643e",
                HexFormat.of().formatHex(respKey));

        byte[] reqMac = HandshakeService.computeRequestMacBytes(
                reqKey, "GET", "/api/v1/analytics/players?matchId=42", "", 1L, HandshakeService.EMPTY_BODY_SHA256);
        String reqMacHex = HexFormat.of().formatHex(reqMac);
        assertEquals("e475b8291bc509c503d1d92367ed442d1a0b77d71a0c5b0fee4c896a627cc6c5", reqMacHex);

        String respSha = HandshakeService.sha256Hex("{\"ok\":true}".getBytes(StandardCharsets.UTF_8));
        assertEquals("4062edaf750fb8074e7e83e0c9028c94e32468a8b6f1614774328ef045150f93", respSha);

        byte[] respMac = HandshakeService.computeResponseMacBytes(respKey, reqMacHex, 200, respSha);
        assertEquals(
                "88caf4c93878f5d2c811ef5d68774333675dce0c5b70d5d8420b46c6c8caf7de",
                HexFormat.of().formatHex(respMac));
    }

    @Test
    void twoHandshakesProduceDistinctServerNoncesAndSessions() throws Exception {
        HandshakeService.configureSecretFromStdin(
                new ByteArrayInputStream((SECRET_HEX + "\r\n").getBytes(StandardCharsets.US_ASCII)));
        HandshakeController controller = new HandshakeController(new HandshakeService());

        Map<String, String> a = controller.handshake(CLIENT_NONCE, null).getBody();
        Map<String, String> b = controller.handshake(CLIENT_NONCE, null).getBody();
        assertNotEquals(a.get("sessionId"), b.get("sessionId"));
        assertNotEquals(a.get("serverNonce"), b.get("serverNonce"));
        assertNotEquals(a.get("hmac"), b.get("hmac"));
    }

    @Test
    void returnsNotFoundWhenSecretIsNotConfigured() {
        HandshakeService service = new HandshakeService();
        assertFalse(service.isEnabled());
        HandshakeController controller = new HandshakeController(service);

        ResponseStatusException ex = assertThrows(
                ResponseStatusException.class,
                () -> controller.handshake(CLIENT_NONCE, null));
        assertEquals(HttpStatus.NOT_FOUND, ex.getStatusCode());
    }

    @Test
    void rejectsMissingMalformedOrOversizedRequestsWithoutConsumingRateLimit() throws Exception {
        HandshakeService.configureSecretFromStdin(
                new ByteArrayInputStream((SECRET_HEX + "\n").getBytes(StandardCharsets.US_ASCII)));
        HandshakeController controller = new HandshakeController(new HandshakeService());

        // 300 invalid nonces must NOT exhaust the 240/min rate limit
        for (int i = 0; i < 300; i++) {
            ResponseStatusException ex = assertThrows(
                    ResponseStatusException.class,
                    () -> controller.handshake("bad-nonce", null));
            assertEquals(HttpStatus.BAD_REQUEST, ex.getStatusCode());
        }
        assertEquals(HttpStatus.OK, controller.handshake(CLIENT_NONCE, null).getStatusCode());

        MockHttpServletRequest oversizedQuery = new MockHttpServletRequest("GET", "/api/v1/handshake");
        oversizedQuery.setQueryString("nonce=" + CLIENT_NONCE + "&extra=" + "x".repeat(200));
        ResponseStatusException qEx = assertThrows(
                ResponseStatusException.class,
                () -> controller.handshake(CLIENT_NONCE, oversizedQuery));
        assertEquals(HttpStatus.BAD_REQUEST, qEx.getStatusCode());

        MockHttpServletRequest withBody = new MockHttpServletRequest("GET", "/api/v1/handshake");
        withBody.setContent("unexpected".getBytes(StandardCharsets.UTF_8));
        ResponseStatusException bEx = assertThrows(
                ResponseStatusException.class,
                () -> controller.handshake(CLIENT_NONCE, withBody));
        assertEquals(HttpStatus.BAD_REQUEST, bEx.getStatusCode());
    }

    @Test
    void enforcesRateLimitOnHandshakeEndpoint() throws Exception {
        HandshakeService.configureSecretFromStdin(
                new ByteArrayInputStream((SECRET_HEX + "\n").getBytes(StandardCharsets.US_ASCII)));
        HandshakeController controller = new HandshakeController(new HandshakeService());

        for (int i = 0; i < HandshakeService.RATE_LIMIT_MAX_REQUESTS; i++) {
            assertEquals(HttpStatus.OK, controller.handshake(CLIENT_NONCE, null).getStatusCode());
        }
        ResponseStatusException ex = assertThrows(
                ResponseStatusException.class,
                () -> controller.handshake(CLIENT_NONCE, null));
        assertEquals(HttpStatus.TOO_MANY_REQUESTS, ex.getStatusCode());
    }

    @Test
    void rejectsInvalidSecretFromStdin() {
        for (String bad : new String[]{"", "not-hex\n", "a".repeat(63) + "\n", "a".repeat(65) + "\n", "a".repeat(300) + "\n"}) {
            assertThrows(IllegalArgumentException.class, () ->
                    HandshakeService.configureSecretFromStdin(
                            new ByteArrayInputStream(bad.getBytes(StandardCharsets.US_ASCII))));
        }
    }

    @Test
    void ignoresExtraBytesAfterSecretLine() throws Exception {
        String input = SECRET_HEX + "\nextra-ignored-bytes\n";
        HandshakeService.configureSecretFromStdin(
                new ByteArrayInputStream(input.getBytes(StandardCharsets.US_ASCII)));
        HandshakeService service = new HandshakeService();
        assertTrue(service.isEnabled());
        HandshakeResult res = service.createSession(CLIENT_NONCE);
        assertEquals(32, res.sessionId().length());
        assertEquals(64, res.serverNonce().length());
        assertEquals(64, res.hmac().length());
    }
}
