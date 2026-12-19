package com.taticanalytics.service;

import org.springframework.stereotype.Service;

import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.time.Clock;
import java.util.ArrayDeque;
import java.util.Arrays;
import java.util.Deque;
import java.util.HexFormat;
import java.util.Iterator;
import java.util.Locale;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import java.util.regex.Pattern;

/**
 * Computes per-launch handshake proofs, derives per-session HKDF-SHA256 keys,
 * and verifies per-request/per-response HMAC-SHA256 tags using a 32-byte secret
 * supplied over standard input by the parent desktop launcher.
 */
@Service
public class HandshakeService {
    public static final String HANDSHAKE_DOMAIN_PREFIX = "ta-handshake-v2:";
    public static final String REQ_KEY_INFO_PREFIX = "ta-session-v1-req:";
    public static final String RESP_KEY_INFO_PREFIX = "ta-session-v1-resp:";
    public static final String REQ_MAC_DOMAIN = "ta-req-v2";
    public static final String RESP_MAC_DOMAIN = "ta-resp-v2";
    public static final String EMPTY_BODY_SHA256 =
            "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855";

    public static final int MAX_SESSIONS = 64;
    public static final long SESSION_TTL_MILLIS = 5 * 60 * 1000L;
    public static final int RATE_LIMIT_MAX_REQUESTS = 240;

    private static final int SECRET_BYTES = 32;
    private static final int SESSION_ID_BYTES = 16;
    private static final int MAX_LINE_BYTES = 256;
    private static final long RATE_LIMIT_WINDOW_MILLIS = 60_000L;
    private static final Pattern HEX_64 = Pattern.compile("^[0-9a-fA-F]{64}$");
    private static final Pattern HEX_32 = Pattern.compile("^[0-9a-fA-F]{32}$");

    private static volatile byte[] configuredSecret;

    private final byte[] secret;
    private final SecureRandom secureRandom;
    private final Clock clock;
    private final ConcurrentHashMap<String, Session> sessions = new ConcurrentHashMap<>();
    private final Deque<Long> handshakeTimestamps = new ArrayDeque<>();

    public HandshakeService() {
        this(configuredSecret, new SecureRandom(), Clock.systemUTC());
    }

    public HandshakeService(byte[] secret) {
        this(secret, new SecureRandom(), Clock.systemUTC());
    }

    public HandshakeService(byte[] secret, SecureRandom secureRandom, Clock clock) {
        if (secret != null && secret.length != SECRET_BYTES) {
            throw new IllegalArgumentException("Handshake secret must be 32 bytes");
        }
        this.secret = secret == null ? null : Arrays.copyOf(secret, secret.length);
        this.secureRandom = secureRandom;
        this.clock = clock;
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

    public int activeSessionCount() {
        return sessions.size();
    }

    public HandshakeResult createSession(String clientNonce) {
        if (secret == null) {
            throw new IllegalStateException("Handshake secret is not configured");
        }
        // Validate nonce BEFORE consuming rate-limit quota so malformed probes cannot starve the app
        if (clientNonce == null || !HEX_64.matcher(clientNonce).matches()) {
            throw new IllegalArgumentException("Client nonce must be a 64-character hexadecimal string");
        }
        enforceRateLimit();
        byte[] serverNonceBytes = new byte[SECRET_BYTES];
        byte[] sessionIdBytes = new byte[SESSION_ID_BYTES];
        secureRandom.nextBytes(serverNonceBytes);
        secureRandom.nextBytes(sessionIdBytes);
        String serverNonceHex = HexFormat.of().formatHex(serverNonceBytes);
        String sessionId = HexFormat.of().formatHex(sessionIdBytes);
        return createSessionDeterministic(clientNonce, serverNonceHex, sessionId);
    }

    HandshakeResult createSessionDeterministic(
            String clientNonce, String serverNonce, String sessionId) {
        if (secret == null) {
            throw new IllegalStateException("Handshake secret is not configured");
        }
        if (clientNonce == null || !HEX_64.matcher(clientNonce).matches()) {
            throw new IllegalArgumentException("Client nonce must be a 64-character hexadecimal string");
        }
        if (serverNonce == null || !HEX_64.matcher(serverNonce).matches()) {
            throw new IllegalArgumentException("Server nonce must be a 64-character hexadecimal string");
        }
        if (sessionId == null || !HEX_32.matcher(sessionId).matches()) {
            throw new IllegalArgumentException("Session ID must be a 32-character hexadecimal string");
        }

        String normClient = clientNonce.toLowerCase(Locale.ROOT);
        String normServer = serverNonce.toLowerCase(Locale.ROOT);
        String normSessionId = sessionId.toLowerCase(Locale.ROOT);

        String handshakePayload = HANDSHAKE_DOMAIN_PREFIX
                + normClient + ":" + normServer + ":" + normSessionId;
        byte[] proofBytes = hmacSha256(secret, handshakePayload.getBytes(StandardCharsets.UTF_8));
        String proofHex = HexFormat.of().formatHex(proofBytes);

        byte[] clientBytes = HexFormat.of().parseHex(normClient);
        byte[] serverBytes = HexFormat.of().parseHex(normServer);
        byte[] salt = new byte[clientBytes.length + serverBytes.length];
        System.arraycopy(clientBytes, 0, salt, 0, clientBytes.length);
        System.arraycopy(serverBytes, 0, salt, clientBytes.length, serverBytes.length);

        byte[] prk = null;
        try {
            prk = hkdfExtract(salt, secret);
            byte[] reqKey = hkdfExpand32(prk, (REQ_KEY_INFO_PREFIX + normSessionId).getBytes(StandardCharsets.UTF_8));
            byte[] respKey = hkdfExpand32(prk, (RESP_KEY_INFO_PREFIX + normSessionId).getBytes(StandardCharsets.UTF_8));

            long now = clock.millis();
            evictExpiredAndOverflow(now);
            Session session = new Session(normSessionId, reqKey, respKey, now);
            Session previous = sessions.put(normSessionId, session);
            if (previous != null) {
                previous.destroyIfIdle();
            }
            return new HandshakeResult(normSessionId, normServer, proofHex);
        } finally {
            Arrays.fill(salt, (byte) 0);
            if (prk != null) {
                Arrays.fill(prk, (byte) 0);
            }
        }
    }

    public VerifiedRequest verifyAndConsumeRequest(
            String sessionId,
            long counter,
            String method,
            String pathAndQuery,
            String contentType,
            String bodySha256Hex,
            String providedMacHex) {
        if (secret == null || sessionId == null || counter <= 0
                || method == null || method.isEmpty()
                || pathAndQuery == null || !pathAndQuery.startsWith("/")
                || bodySha256Hex == null || !HEX_64.matcher(bodySha256Hex).matches()
                || providedMacHex == null || !HEX_64.matcher(providedMacHex).matches()) {
            return null;
        }
        String normSessionId = sessionId.toLowerCase(Locale.ROOT);
        Session session = sessions.get(normSessionId);
        if (session == null) {
            return null;
        }
        long now = clock.millis();
        String normContentType = normalizeContentType(contentType);
        String normBodySha = bodySha256Hex.toLowerCase(Locale.ROOT);
        String normProvidedMac = providedMacHex.toLowerCase(Locale.ROOT);
        byte[] providedMac = HexFormat.of().parseHex(normProvidedMac);

        synchronized (session) {
            if (session.destroyed) {
                return null;
            }
            if (session.inFlightCount == 0 && now - session.lastUsedAt > SESSION_TTL_MILLIS) {
                if (sessions.remove(normSessionId, session)) {
                    session.destroyLocked();
                }
                return null;
            }
            if (!session.isCounterAcceptable(counter)) {
                return null;
            }
            byte[] expectedMac = computeRequestMacBytes(
                    session.reqKey, method, pathAndQuery, normContentType, counter, normBodySha);
            boolean valid = MessageDigest.isEqual(expectedMac, providedMac);
            Arrays.fill(expectedMac, (byte) 0);
            if (!valid) {
                return null;
            }
            session.markCounterSeen(counter, now);
            session.inFlightCount++;
            byte[] respKeyCopy = Arrays.copyOf(session.respKey, session.respKey.length);
            return new VerifiedRequest(session, respKeyCopy, normProvidedMac);
        }
    }

    public void finishRequest(VerifiedRequest verified) {
        if (verified == null) {
            return;
        }
        long now = clock.millis();
        verified.finish(now);
    }

    public String computeResponseMac(VerifiedRequest verified, int status, byte[] responseBody) {
        byte[] body = responseBody == null ? new byte[0] : responseBody;
        String bodyShaHex = sha256Hex(body);
        byte[] mac = computeResponseMacBytes(
                verified.respKeyCopy, verified.reqMacHex, status, bodyShaHex);
        String hex = HexFormat.of().formatHex(mac);
        Arrays.fill(mac, (byte) 0);
        return hex;
    }

    public static String normalizeContentType(String contentType) {
        if (contentType == null) {
            return "";
        }
        return contentType.trim().toLowerCase(Locale.ROOT);
    }

    public static byte[] hkdfExtract(byte[] salt, byte[] ikm) {
        return hmacSha256(salt, ikm);
    }

    public static byte[] hkdfExpand32(byte[] prk, byte[] info) {
        byte[] input = new byte[info.length + 1];
        System.arraycopy(info, 0, input, 0, info.length);
        input[info.length] = 0x01;
        return hmacSha256(prk, input);
    }

    public static byte[] computeRequestMacBytes(
            byte[] reqKey,
            String method,
            String pathAndQuery,
            String contentTypeNorm,
            long counter,
            String bodySha256Hex) {
        String ct = contentTypeNorm == null ? "" : contentTypeNorm;
        String canonical = REQ_MAC_DOMAIN + "\n"
                + method + "\n"
                + pathAndQuery + "\n"
                + ct + "\n"
                + counter + "\n"
                + bodySha256Hex.toLowerCase(Locale.ROOT);
        return hmacSha256(reqKey, canonical.getBytes(StandardCharsets.UTF_8));
    }

    public static byte[] computeResponseMacBytes(
            byte[] respKey, String reqMacHex, int status, String respBodySha256Hex) {
        String canonical = RESP_MAC_DOMAIN + "\n"
                + reqMacHex.toLowerCase(Locale.ROOT) + "\n"
                + status + "\n"
                + respBodySha256Hex.toLowerCase(Locale.ROOT);
        return hmacSha256(respKey, canonical.getBytes(StandardCharsets.UTF_8));
    }

    public static byte[] hmacSha256(byte[] key, byte[] message) {
        try {
            Mac mac = Mac.getInstance("HmacSHA256");
            mac.init(new SecretKeySpec(key, "HmacSHA256"));
            return mac.doFinal(message);
        } catch (GeneralSecurityException ex) {
            throw new IllegalStateException("Failed to compute HMAC-SHA256", ex);
        }
    }

    public static String sha256Hex(byte[] data) {
        try {
            MessageDigest md = MessageDigest.getInstance("SHA-256");
            return HexFormat.of().formatHex(md.digest(data));
        } catch (GeneralSecurityException ex) {
            throw new IllegalStateException("Failed to compute SHA-256", ex);
        }
    }

    private void enforceRateLimit() {
        long now = clock.millis();
        synchronized (handshakeTimestamps) {
            while (!handshakeTimestamps.isEmpty()
                    && now - handshakeTimestamps.peekFirst() >= RATE_LIMIT_WINDOW_MILLIS) {
                handshakeTimestamps.pollFirst();
            }
            if (handshakeTimestamps.size() >= RATE_LIMIT_MAX_REQUESTS) {
                throw new HandshakeRateLimitException("Too many handshake requests");
            }
            handshakeTimestamps.addLast(now);
        }
    }

    private void evictExpiredAndOverflow(long now) {
        Iterator<Map.Entry<String, Session>> it = sessions.entrySet().iterator();
        while (it.hasNext()) {
            Map.Entry<String, Session> entry = it.next();
            Session s = entry.getValue();
            synchronized (s) {
                if (s.inFlightCount == 0 && now - s.lastUsedAt > SESSION_TTL_MILLIS) {
                    it.remove();
                    s.destroyLocked();
                }
            }
        }
        while (sessions.size() >= MAX_SESSIONS) {
            String oldestKey = null;
            long oldestTime = Long.MAX_VALUE;
            for (Map.Entry<String, Session> entry : sessions.entrySet()) {
                Session s = entry.getValue();
                synchronized (s) {
                    if (s.inFlightCount == 0 && s.lastUsedAt < oldestTime) {
                        oldestTime = s.lastUsedAt;
                        oldestKey = entry.getKey();
                    }
                }
            }
            if (oldestKey == null) {
                // All active sessions currently have requests in flight; do not evict them.
                break;
            }
            Session removed = sessions.remove(oldestKey);
            if (removed != null) {
                removed.destroyIfIdle();
            }
        }
    }

    private static byte[] decodeHex64(String hex) {
        if (hex == null || !HEX_64.matcher(hex).matches()) {
            throw new IllegalArgumentException("Handshake secret must be a 64-character hexadecimal string");
        }
        return HexFormat.of().parseHex(hex);
    }

    public record HandshakeResult(String sessionId, String serverNonce, String hmac) {
    }

    public static final class HandshakeRateLimitException extends RuntimeException {
        public HandshakeRateLimitException(String message) {
            super(message);
        }
    }

    public static final class VerifiedRequest {
        private final Session session;
        private final byte[] respKeyCopy;
        private final String reqMacHex;
        private boolean finished;

        VerifiedRequest(Session session, byte[] respKeyCopy, String reqMacHex) {
            this.session = session;
            this.respKeyCopy = respKeyCopy;
            this.reqMacHex = reqMacHex;
        }

        public String getReqMacHex() {
            return reqMacHex;
        }

        void finish(long now) {
            if (finished) {
                return;
            }
            finished = true;
            Arrays.fill(respKeyCopy, (byte) 0);
            synchronized (session) {
                if (session.inFlightCount > 0) {
                    session.inFlightCount--;
                }
                session.lastUsedAt = now;
            }
        }
    }

    public static final class Session {
        private static final int REPLAY_WINDOW_SIZE = 64;

        private final String sessionId;
        private final byte[] reqKey;
        private final byte[] respKey;
        private volatile long lastUsedAt;
        private long highestCounter;
        private long seenMask;
        private int inFlightCount;
        private boolean destroyed;

        Session(String sessionId, byte[] reqKey, byte[] respKey, long createdAt) {
            this.sessionId = sessionId;
            this.reqKey = reqKey;
            this.respKey = respKey;
            this.lastUsedAt = createdAt;
        }

        public String getSessionId() {
            return sessionId;
        }

        boolean isCounterAcceptable(long counter) {
            if (counter <= 0) {
                return false;
            }
            if (counter > highestCounter) {
                return true;
            }
            long delta = highestCounter - counter;
            if (delta >= REPLAY_WINDOW_SIZE) {
                return false;
            }
            return (seenMask & (1L << delta)) == 0;
        }

        void markCounterSeen(long counter, long now) {
            if (counter > highestCounter) {
                long shift = counter - highestCounter;
                if (shift >= REPLAY_WINDOW_SIZE) {
                    seenMask = 1L;
                } else {
                    seenMask = (seenMask << shift) | 1L;
                }
                highestCounter = counter;
            } else {
                long delta = highestCounter - counter;
                seenMask |= (1L << delta);
            }
            lastUsedAt = now;
        }

        synchronized void destroyIfIdle() {
            if (inFlightCount == 0) {
                destroyLocked();
            }
        }

        void destroyLocked() {
            if (!destroyed) {
                destroyed = true;
                Arrays.fill(reqKey, (byte) 0);
                Arrays.fill(respKey, (byte) 0);
            }
        }
    }
}
