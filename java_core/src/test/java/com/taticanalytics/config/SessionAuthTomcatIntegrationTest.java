package com.taticanalytics.config;

import com.taticanalytics.Application;
import com.taticanalytics.service.HandshakeService;
import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.client.TestRestTemplate;
import org.springframework.boot.test.web.server.LocalServerPort;
import org.springframework.context.annotation.Import;
import org.springframework.http.HttpEntity;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpMethod;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RestController;

import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.HexFormat;
import java.util.Map;
import java.util.concurrent.atomic.AtomicInteger;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;

@SpringBootTest(
        classes = Application.class,
        webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT,
        properties = {
                "server.address=127.0.0.1",
                "spring.servlet.multipart.max-file-size=2KB",
                "spring.servlet.multipart.max-request-size=4KB"
        }
)
@Import(SessionAuthTomcatIntegrationTest.ProbeController.class)
class SessionAuthTomcatIntegrationTest {
    private static final String SECRET_HEX =
            "000102030405060708090a0b0c0d0e0f101112131415161718191a1b1c1d1e1f";
    private static final String CLIENT_NONCE =
            "a1b2c3d4e5f60718293a4b5c6d7e8f90a1b2c3d4e5f60718293a4b5c6d7e8f90";

    @LocalServerPort
    private int port;

    @Autowired
    private TestRestTemplate restTemplate;

    @BeforeAll
    static void configureSecret() {
        HandshakeService.setConfiguredSecret(HexFormat.of().parseHex(SECRET_HEX));
    }

    @AfterAll
    static void clearSecret() {
        HandshakeService.setConfiguredSecret(null);
    }

    @RestController
    static class ProbeController {
        static final AtomicInteger EXECUTED = new AtomicInteger(0);

        @PutMapping(path = "/api/v1/probe/json", consumes = MediaType.APPLICATION_JSON_VALUE)
        Map<String, Object> update(@RequestBody Map<String, Object> body) {
            EXECUTED.incrementAndGet();
            return Map.of("received", body);
        }
    }

    private record SessionKeys(String sessionId, byte[] reqKey, byte[] respKey) {
    }

    private SessionKeys doHandshake() {
        ResponseEntity<Map> hs = restTemplate.getForEntity(
                "http://127.0.0.1:" + port + "/api/v1/handshake?nonce=" + CLIENT_NONCE, Map.class);
        assertEquals(HttpStatus.OK, hs.getStatusCode());
        String sid = (String) hs.getBody().get("sessionId");
        String sNonce = (String) hs.getBody().get("serverNonce");
        byte[] secret = HexFormat.of().parseHex(SECRET_HEX);
        byte[] salt = new byte[64];
        System.arraycopy(HexFormat.of().parseHex(CLIENT_NONCE), 0, salt, 0, 32);
        System.arraycopy(HexFormat.of().parseHex(sNonce), 0, salt, 32, 32);
        byte[] prk = HandshakeService.hkdfExtract(salt, secret);
        byte[] reqKey = HandshakeService.hkdfExpand32(
                prk, ("ta-session-v1-req:" + sid).getBytes(StandardCharsets.UTF_8));
        byte[] respKey = HandshakeService.hkdfExpand32(
                prk, ("ta-session-v1-resp:" + sid).getBytes(StandardCharsets.UTF_8));
        return new SessionKeys(sid, reqKey, respKey);
    }

    @Test
    void realTomcatRejectsTamperedJsonBodyBeforeRequestBodyControllerRuns() {
        ProbeController.EXECUTED.set(0);
        SessionKeys keys = doHandshake();

        String signedBody = "{\"a\":1}";
        String tamperedBody = "{\"a\":2}";
        String bodySha = HandshakeService.sha256Hex(signedBody.getBytes(StandardCharsets.UTF_8));
        String ct = "application/json";
        String mac = HexFormat.of().formatHex(HandshakeService.computeRequestMacBytes(
                keys.reqKey(), "PUT", "/api/v1/probe/json", ct, 1L, bodySha));

        HttpHeaders headers = new HttpHeaders();
        headers.setContentType(MediaType.APPLICATION_JSON);
        headers.set(SessionAuthFilter.HEADER_SESSION, keys.sessionId());
        headers.set(SessionAuthFilter.HEADER_COUNTER, "1");
        headers.set(SessionAuthFilter.HEADER_BODY_SHA256, bodySha);
        headers.set(SessionAuthFilter.HEADER_MAC, mac);

        ResponseEntity<String> resp = restTemplate.exchange(
                "http://127.0.0.1:" + port + "/api/v1/probe/json",
                HttpMethod.PUT,
                new HttpEntity<>(tamperedBody, headers),
                String.class);

        assertEquals(HttpStatus.UNAUTHORIZED, resp.getStatusCode());
        assertEquals(0, ProbeController.EXECUTED.get(), "controller must not execute on tampered JSON");
    }

    @Test
    void realTomcatRequiresSessionProofForFramePositions() {
        String path = "/api/v1/analytics/frames?from=1&to=2";
        ResponseEntity<String> anonymous = restTemplate.getForEntity("http://127.0.0.1:" + port + path, String.class);
        assertEquals(HttpStatus.UNAUTHORIZED, anonymous.getStatusCode());

        SessionKeys keys = doHandshake();
        String bodySha = HandshakeService.sha256Hex(new byte[0]);
        HttpHeaders headers = new HttpHeaders();
        headers.set(SessionAuthFilter.HEADER_SESSION, keys.sessionId());
        headers.set(SessionAuthFilter.HEADER_COUNTER, "1");
        headers.set(SessionAuthFilter.HEADER_BODY_SHA256, bodySha);
        headers.set(SessionAuthFilter.HEADER_MAC, HexFormat.of().formatHex(HandshakeService.computeRequestMacBytes(
                keys.reqKey(), "GET", path, "", 1L, bodySha)));
        ResponseEntity<String> proven = restTemplate.exchange(
                "http://127.0.0.1:" + port + path, HttpMethod.GET, new HttpEntity<>(headers), String.class);
        assertEquals(HttpStatus.OK, proven.getStatusCode());
    }

    @Test
    void realTomcatReturnsSigned413WhenMultipartExceedsSizeLimit() throws Exception {
        SessionKeys keys = doHandshake();

        byte[] bigFile = new byte[6 * 1024]; // > 2KB max-file-size and > 4KB max-request-size
        MessageDigest md = MessageDigest.getInstance("SHA-256");
        for (byte[] field : new byte[][]{
                "file".getBytes(StandardCharsets.UTF_8),
                "big.json".getBytes(StandardCharsets.UTF_8),
                "application/json".getBytes(StandardCharsets.UTF_8),
                bigFile
        }) {
            md.update(ByteBuffer.allocate(8).putLong(field.length).array());
            md.update(field);
        }
        String bodySha = HexFormat.of().formatHex(md.digest());
        String boundary = "----TA194SizeLimitBoundary";
        String ct = "multipart/form-data; boundary=" + boundary;
        String mac = HexFormat.of().formatHex(HandshakeService.computeRequestMacBytes(
                keys.reqKey(), "POST", "/api/v1/analytics/library", ct.toLowerCase(), 1L, bodySha));

        byte[] prefix = ("--" + boundary + "\r\nContent-Disposition: form-data; name=\"file\"; filename=\"big.json\"\r\nContent-Type: application/json\r\n\r\n")
                .getBytes(StandardCharsets.UTF_8);
        byte[] suffix = ("\r\n--" + boundary + "--\r\n").getBytes(StandardCharsets.UTF_8);
        byte[] mpBody = new byte[prefix.length + bigFile.length + suffix.length];
        System.arraycopy(prefix, 0, mpBody, 0, prefix.length);
        System.arraycopy(bigFile, 0, mpBody, prefix.length, bigFile.length);
        System.arraycopy(suffix, 0, mpBody, prefix.length + bigFile.length, suffix.length);

        HttpHeaders headers = new HttpHeaders();
        headers.set(HttpHeaders.CONTENT_TYPE, ct);
        headers.set(SessionAuthFilter.HEADER_SESSION, keys.sessionId());
        headers.set(SessionAuthFilter.HEADER_COUNTER, "1");
        headers.set(SessionAuthFilter.HEADER_BODY_SHA256, bodySha);
        headers.set(SessionAuthFilter.HEADER_MAC, mac);

        ResponseEntity<byte[]> resp = restTemplate.exchange(
                "http://127.0.0.1:" + port + "/api/v1/analytics/library",
                HttpMethod.POST,
                new HttpEntity<>(mpBody, headers),
                byte[].class);

        assertEquals(HttpStatus.PAYLOAD_TOO_LARGE, resp.getStatusCode());
        String respMac = resp.getHeaders().getFirst(SessionAuthFilter.HEADER_RESP_MAC);
        assertNotNull(respMac, "413 response must include X-TA-Resp-Mac");
        String expectedRespMac = HexFormat.of().formatHex(HandshakeService.computeResponseMacBytes(
                keys.respKey(), mac, 413, HandshakeService.sha256Hex(resp.getBody())));
        assertEquals(expectedRespMac, respMac);
    }

    @Test
    void realTomcatAcceptsSanitizedAccentedAndBackslashMultipartFilenames() throws Exception {
        SessionKeys keys = doHandshake();

        // Mirrors Rust sanitize_multipart_filename("partida_são_paulo.json") -> "partida_s_o_paulo.json"
        String sanitizedFilename = "partida_s_o_paulo.json";
        byte[] smallFile = "{\"frames\":[]}".getBytes(StandardCharsets.UTF_8);
        byte[] meta = "{\"homeTeam\":\"São Paulo\",\"awayTeam\":\"João FC\"}".getBytes(StandardCharsets.UTF_8);

        MessageDigest md = MessageDigest.getInstance("SHA-256");
        for (byte[] field : new byte[][]{
                "file".getBytes(StandardCharsets.UTF_8),
                sanitizedFilename.getBytes(StandardCharsets.UTF_8),
                "application/json".getBytes(StandardCharsets.UTF_8),
                smallFile,
                "metadata".getBytes(StandardCharsets.UTF_8),
                new byte[0],
                "application/json".getBytes(StandardCharsets.UTF_8),
                meta
        }) {
            md.update(ByteBuffer.allocate(8).putLong(field.length).array());
            md.update(field);
        }
        String bodySha = HexFormat.of().formatHex(md.digest());
        String boundary = "----TA194AccentedBoundary";
        String ct = "multipart/form-data; boundary=" + boundary;
        String mac = HexFormat.of().formatHex(HandshakeService.computeRequestMacBytes(
                keys.reqKey(), "POST", "/api/v1/analytics/library", ct.toLowerCase(), 1L, bodySha));

        byte[] p1 = ("--" + boundary + "\r\nContent-Disposition: form-data; name=\"file\"; filename=\""
                + sanitizedFilename + "\"\r\nContent-Type: application/json\r\n\r\n")
                .getBytes(StandardCharsets.UTF_8);
        byte[] p2 = ("\r\n--" + boundary + "\r\nContent-Disposition: form-data; name=\"metadata\"\r\nContent-Type: application/json\r\n\r\n")
                .getBytes(StandardCharsets.UTF_8);
        byte[] p3 = ("\r\n--" + boundary + "--\r\n").getBytes(StandardCharsets.UTF_8);
        byte[] mpBody = new byte[p1.length + smallFile.length + p2.length + meta.length + p3.length];
        int pos = 0;
        System.arraycopy(p1, 0, mpBody, pos, p1.length); pos += p1.length;
        System.arraycopy(smallFile, 0, mpBody, pos, smallFile.length); pos += smallFile.length;
        System.arraycopy(p2, 0, mpBody, pos, p2.length); pos += p2.length;
        System.arraycopy(meta, 0, mpBody, pos, meta.length); pos += meta.length;
        System.arraycopy(p3, 0, mpBody, pos, p3.length);

        HttpHeaders headers = new HttpHeaders();
        headers.set(HttpHeaders.CONTENT_TYPE, ct);
        headers.set(SessionAuthFilter.HEADER_SESSION, keys.sessionId());
        headers.set(SessionAuthFilter.HEADER_COUNTER, "1");
        headers.set(SessionAuthFilter.HEADER_BODY_SHA256, bodySha);
        headers.set(SessionAuthFilter.HEADER_MAC, mac);

        ResponseEntity<byte[]> resp = restTemplate.exchange(
                "http://127.0.0.1:" + port + "/api/v1/analytics/library",
                HttpMethod.POST,
                new HttpEntity<>(mpBody, headers),
                byte[].class);

        // Must pass SessionAuthFilter and succeed (201 CREATED or 200 OK if already saved) with valid X-TA-Resp-Mac
        int status = resp.getStatusCode().value();
        assertEquals(2, status / 100, "expected 2xx, got " + status);
        String respMac = resp.getHeaders().getFirst(SessionAuthFilter.HEADER_RESP_MAC);
        assertNotNull(respMac);
        String expectedRespMac = HexFormat.of().formatHex(HandshakeService.computeResponseMacBytes(
                keys.respKey(), mac, status, HandshakeService.sha256Hex(resp.getBody())));
        assertEquals(expectedRespMac, respMac);
    }
}
