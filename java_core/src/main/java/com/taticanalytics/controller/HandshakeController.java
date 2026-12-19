package com.taticanalytics.controller;

import com.taticanalytics.service.HandshakeService;
import com.taticanalytics.service.HandshakeService.HandshakeRateLimitException;
import com.taticanalytics.service.HandshakeService.HandshakeResult;
import jakarta.servlet.http.HttpServletRequest;
import org.springframework.http.CacheControl;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.server.ResponseStatusException;

import java.util.Map;

@RestController
@RequestMapping("/api/v1/handshake")
public class HandshakeController {
    private static final int MAX_QUERY_LENGTH = 128;

    private final HandshakeService handshakeService;

    public HandshakeController(HandshakeService handshakeService) {
        this.handshakeService = handshakeService;
    }

    @GetMapping
    public ResponseEntity<Map<String, String>> handshake(
            @RequestParam(name = "nonce", required = false) String nonce,
            HttpServletRequest request) {
        if (!handshakeService.isEnabled()) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND, "Handshake is not enabled");
        }
        if (request != null) {
            String query = request.getQueryString();
            if (query != null && query.length() > MAX_QUERY_LENGTH) {
                throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "Handshake query too large");
            }
            if (request.getContentLengthLong() > 0) {
                throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "Handshake request must not have a body");
            }
        }
        try {
            HandshakeResult result = handshakeService.createSession(nonce);
            return ResponseEntity.ok()
                    .cacheControl(CacheControl.noStore())
                    .body(Map.of(
                            "sessionId", result.sessionId(),
                            "serverNonce", result.serverNonce(),
                            "hmac", result.hmac()));
        } catch (HandshakeRateLimitException ex) {
            throw new ResponseStatusException(HttpStatus.TOO_MANY_REQUESTS, "Handshake rate limit exceeded", ex);
        } catch (IllegalArgumentException ex) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "Invalid handshake nonce", ex);
        }
    }
}
