package com.taticanalytics.service;

import org.springframework.stereotype.Service;

import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.util.Arrays;
import java.util.HexFormat;
import java.util.Locale;
import java.util.regex.Pattern;

/**
 * Computes per-launch HMAC-SHA256 handshake proofs using a 32-byte secret
 * supplied over standard input by the parent desktop launcher.
 */
@Service
public class HandshakeService {
    public static final String DOMAIN_PREFIX = "ta-handshake-v1";
    private static final int SECRET_BYTES = 32;
    private static final int MAX_LINE_BYTES = 256;
    private static final Pattern HEX_64 = Pattern.compile("^[0-9a-fA-F]{64}$");

    private static volatile byte[] configuredSecret;

    private final byte[] secret;

    public HandshakeService() {
        byte[] current = configuredSecret;
        this.secret = current == null ? null : Arrays.copyOf(current, current.length);
    }

    HandshakeService(byte[] secret) {
        if (secret != null && secret.length != SECRET_BYTES) {
            throw new IllegalArgumentException("Handshake secret must be 32 bytes");
        }
        this.secret = secret == null ? null : Arrays.copyOf(secret, secret.length);
    }

    public static void configureSecretFromStdin(InputStream input) throws IOException {
        ByteArrayOutputStream buffer = new ByteArrayOutputStream(66);
        int b;
        while ((b = input.read()) != -1) {
            if (b == '\n') {
                break;
            }
            if (b == '\r') {
                continue;
            }
            if (buffer.size() >= MAX_LINE_BYTES) {
                throw new IllegalArgumentException("Handshake secret line exceeds maximum length");
            }
            buffer.write(b);
        }
        byte[] lineBytes = buffer.toByteArray();
        try {
            String hex = new String(lineBytes, StandardCharsets.US_ASCII).trim();
            byte[] decoded = decodeHex64(hex);
            setConfiguredSecret(decoded);
            Arrays.fill(decoded, (byte) 0);
        } finally {
            Arrays.fill(lineBytes, (byte) 0);
        }
    }

    public static void setConfiguredSecret(byte[] secret) {
        byte[] previous = configuredSecret;
        configuredSecret = secret == null ? null : Arrays.copyOf(secret, secret.length);
        if (previous != null) {
            Arrays.fill(previous, (byte) 0);
        }
    }

    public boolean isEnabled() {
        return secret != null;
    }

    public String computeProof(String nonce) {
        if (secret == null) {
            throw new IllegalStateException("Handshake secret is not configured");
        }
        if (nonce == null || !HEX_64.matcher(nonce).matches()) {
            throw new IllegalArgumentException("Nonce must be a 64-character hexadecimal string");
        }
        String normalizedNonce = nonce.toLowerCase(Locale.ROOT);
        try {
            Mac mac = Mac.getInstance("HmacSHA256");
            mac.init(new SecretKeySpec(secret, "HmacSHA256"));
            mac.update(DOMAIN_PREFIX.getBytes(StandardCharsets.UTF_8));
            byte[] digest = mac.doFinal(normalizedNonce.getBytes(StandardCharsets.UTF_8));
            return HexFormat.of().formatHex(digest);
        } catch (GeneralSecurityException ex) {
            throw new IllegalStateException("Failed to compute handshake HMAC", ex);
        }
    }

    private static byte[] decodeHex64(String hex) {
        if (hex == null || !HEX_64.matcher(hex).matches()) {
            throw new IllegalArgumentException("Handshake secret must be a 64-character hexadecimal string");
        }
        return HexFormat.of().parseHex(hex);
    }
}
