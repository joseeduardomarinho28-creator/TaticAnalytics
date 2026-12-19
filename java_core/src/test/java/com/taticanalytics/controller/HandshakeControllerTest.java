package com.taticanalytics.controller;

import com.taticanalytics.service.HandshakeService;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.server.ResponseStatusException;

import java.io.ByteArrayInputStream;
import java.nio.charset.StandardCharsets;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

class HandshakeControllerTest {
    private static final String SECRET_HEX =
            "000102030405060708090a0b0c0d0e0f101112131415161718191a1b1c1d1e1f";
    private static final String NONCE_A =
            "a1b2c3d4e5f60718293a4b5c6d7e8f90a1b2c3d4e5f60718293a4b5c6d7e8f90";
    private static final String NONCE_B =
            "ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff";

    @AfterEach
    void clearSecret() {
        HandshakeService.setConfiguredSecret(null);
    }

    @Test
    void returnsValidHmacForConfiguredSecretAndNonce() throws Exception {
        HandshakeService.configureSecretFromStdin(
                new ByteArrayInputStream((SECRET_HEX + "\n").getBytes(StandardCharsets.US_ASCII)));
        HandshakeService service = new HandshakeService();
        assertTrue(service.isEnabled());
        HandshakeController controller = new HandshakeController(service);

        ResponseEntity<Map<String, String>> response = controller.handshake(NONCE_A);
        assertEquals(HttpStatus.OK, response.getStatusCode());
        assertEquals("no-store", response.getHeaders().getCacheControl());
        String hmac = response.getBody().get("hmac");
        assertEquals(64, hmac.length());
        assertEquals("5f509fc1038f3d15e424e4dee7a6341fc18edd188504b423989b40dd1821e3de", hmac);
        assertEquals(service.computeProof(NONCE_A.toUpperCase()), hmac);
    }

    @Test
    void differentNonceProducesDifferentHmacPreventingReplay() throws Exception {
        HandshakeService.configureSecretFromStdin(
                new ByteArrayInputStream((SECRET_HEX + "\r\n").getBytes(StandardCharsets.US_ASCII)));
        HandshakeController controller = new HandshakeController(new HandshakeService());

        String hmacA = controller.handshake(NONCE_A).getBody().get("hmac");
        String hmacB = controller.handshake(NONCE_B).getBody().get("hmac");
        assertNotEquals(hmacA, hmacB);
    }

    @Test
    void returnsNotFoundWhenSecretIsNotConfigured() {
        HandshakeService service = new HandshakeService();
        assertFalse(service.isEnabled());
        HandshakeController controller = new HandshakeController(service);

        ResponseStatusException ex = assertThrows(
                ResponseStatusException.class,
                () -> controller.handshake(NONCE_A));
        assertEquals(HttpStatus.NOT_FOUND, ex.getStatusCode());
    }

    @Test
    void rejectsMissingOrMalformedNonces() throws Exception {
        HandshakeService.configureSecretFromStdin(
                new ByteArrayInputStream((SECRET_HEX + "\n").getBytes(StandardCharsets.US_ASCII)));
        HandshakeController controller = new HandshakeController(new HandshakeService());

        for (String bad : new String[]{null, "", "short", "z".repeat(64), NONCE_A + "00"}) {
            ResponseStatusException ex = assertThrows(
                    ResponseStatusException.class,
                    () -> controller.handshake(bad));
            assertEquals(HttpStatus.BAD_REQUEST, ex.getStatusCode());
        }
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
        assertEquals(
                "5f509fc1038f3d15e424e4dee7a6341fc18edd188504b423989b40dd1821e3de",
                service.computeProof(NONCE_A));
    }
}
