package com.taticanalytics.controller;

import com.taticanalytics.service.HandshakeService;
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
    private final HandshakeService handshakeService;

    public HandshakeController(HandshakeService handshakeService) {
        this.handshakeService = handshakeService;
    }

    @GetMapping
    public ResponseEntity<Map<String, String>> handshake(
            @RequestParam(name = "nonce", required = false) String nonce) {
        if (!handshakeService.isEnabled()) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND, "Handshake is not enabled");
        }
        try {
            String proof = handshakeService.computeProof(nonce);
            return ResponseEntity.ok()
                    .cacheControl(CacheControl.noStore())
                    .body(Map.of("hmac", proof));
        } catch (IllegalArgumentException ex) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "Invalid handshake nonce", ex);
        }
    }
}
