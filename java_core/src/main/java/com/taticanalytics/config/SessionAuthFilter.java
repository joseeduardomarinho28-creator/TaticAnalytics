package com.taticanalytics.config;

import com.taticanalytics.service.HandshakeService;
import com.taticanalytics.service.HandshakeService.VerifiedRequest;
import jakarta.servlet.FilterChain;
import jakarta.servlet.ReadListener;
import jakarta.servlet.ServletException;
import jakarta.servlet.ServletInputStream;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletRequestWrapper;
import jakarta.servlet.http.HttpServletResponse;
import jakarta.servlet.http.Part;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.core.Ordered;
import org.springframework.core.annotation.Order;
import org.springframework.stereotype.Component;
import org.springframework.web.filter.OncePerRequestFilter;
import org.springframework.web.multipart.MaxUploadSizeExceededException;
import org.springframework.web.util.ContentCachingResponseWrapper;

import java.io.BufferedReader;
import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Comparator;
import java.util.HashSet;
import java.util.HexFormat;
import java.util.List;
import java.util.Locale;
import java.util.Set;

/**
 * Enforces per-request HMAC-SHA256 authentication and replay protection on all
 * endpoints (except GET /api/v1/handshake) whenever a launch secret is configured.
 * Verifies request bodies BEFORE invoking the controller, and attaches a
 * per-response HMAC-SHA256 header (X-TA-Resp-Mac) bound to the request MAC.
 *
 * When no launch secret is configured (standalone JavaFX / existing tests),
 * this filter is a transparent pass-through.
 */
@Component
@Order(Ordered.HIGHEST_PRECEDENCE)
public class SessionAuthFilter extends OncePerRequestFilter {
    public static final String HEADER_SESSION = "X-TA-Session";
    public static final String HEADER_COUNTER = "X-TA-Counter";
    public static final String HEADER_BODY_SHA256 = "X-TA-Body-Sha256";
    public static final String HEADER_MAC = "X-TA-Mac";
    public static final String HEADER_RESP_MAC = "X-TA-Resp-Mac";

    public static final int MAX_NON_MULTIPART_BODY_BYTES = 1024 * 1024; // 1 MiB
    private static final String HANDSHAKE_PATH = "/api/v1/handshake";
    private static final int STREAM_BUFFER_BYTES = 64 * 1024;
    private static final byte[] PAYLOAD_TOO_LARGE_JSON =
            "{\"message\":\"Arquivo excede o limite de tamanho permitido\"}".getBytes(StandardCharsets.UTF_8);

    private final HandshakeService handshakeService;

    @Autowired
    public SessionAuthFilter(ObjectProvider<HandshakeService> handshakeServiceProvider) {
        this.handshakeService = handshakeServiceProvider.getIfAvailable();
    }

    SessionAuthFilter(HandshakeService handshakeService) {
        this.handshakeService = handshakeService;
    }

    @Override
    protected void doFilterInternal(
            HttpServletRequest request,
            HttpServletResponse response,
            FilterChain filterChain) throws ServletException, IOException {
        if (handshakeService == null || !handshakeService.isEnabled()) {
            filterChain.doFilter(request, response);
            return;
        }

        if (HANDSHAKE_PATH.equals(request.getRequestURI())
                && "GET".equalsIgnoreCase(request.getMethod())) {
            filterChain.doFilter(request, response);
            return;
        }

        String sessionId = request.getHeader(HEADER_SESSION);
        String counterHeader = request.getHeader(HEADER_COUNTER);
        String bodySha256Hex = request.getHeader(HEADER_BODY_SHA256);
        String providedMacHex = request.getHeader(HEADER_MAC);

        long counter = parsePositiveLong(counterHeader);
        if (counter <= 0 || sessionId == null || bodySha256Hex == null || providedMacHex == null) {
            rejectUnauthorized(response);
            return;
        }

        String query = request.getQueryString();
        String pathAndQuery = (query == null || query.isEmpty())
                ? request.getRequestURI()
                : request.getRequestURI() + "?" + query;

        VerifiedRequest verified = handshakeService.verifyAndConsumeRequest(
                sessionId,
                counter,
                request.getMethod(),
                pathAndQuery,
                request.getContentType(),
                bodySha256Hex,
                providedMacHex);
        if (verified == null) {
            rejectUnauthorized(response);
            return;
        }

        try {
            byte[] expectedBodyDigest = HexFormat.of().parseHex(bodySha256Hex.toLowerCase(Locale.ROOT));
            String contentType = request.getContentType();
            boolean isMultipart = contentType != null
                    && contentType.toLowerCase(Locale.ROOT).startsWith("multipart/");

            if (isMultipart) {
                MultipartCheckResult mpResult = verifyMultipartPartsDigest(request, expectedBodyDigest);
                if (mpResult == MultipartCheckResult.PAYLOAD_TOO_LARGE) {
                    writeSignedPayloadTooLarge(verified, response);
                    return;
                }
                if (mpResult != MultipartCheckResult.VALID) {
                    rejectUnauthorized(response);
                    return;
                }
                ContentCachingResponseWrapper respWrapper = new ContentCachingResponseWrapper(response);
                filterChain.doFilter(request, respWrapper);
                signAndFlushResponse(verified, respWrapper);
                return;
            }

            // Non-multipart: read up to MAX_NON_MULTIPART_BODY_BYTES and verify BEFORE invoking controller
            if (request.getContentLengthLong() > MAX_NON_MULTIPART_BODY_BYTES) {
                writeSignedPayloadTooLarge(verified, response);
                return;
            }
            byte[] bodyBytes = readLimitedBody(request.getInputStream(), MAX_NON_MULTIPART_BODY_BYTES);
            if (bodyBytes == null) {
                writeSignedPayloadTooLarge(verified, response);
                return;
            }
            byte[] actualDigest = sha256(bodyBytes);
            if (!MessageDigest.isEqual(actualDigest, expectedBodyDigest)) {
                rejectUnauthorized(response);
                return;
            }

            CachedBodyRequestWrapper cachedReq = new CachedBodyRequestWrapper(request, bodyBytes);
            ContentCachingResponseWrapper respWrapper = new ContentCachingResponseWrapper(response);
            filterChain.doFilter(cachedReq, respWrapper);
            signAndFlushResponse(verified, respWrapper);
        } finally {
            handshakeService.finishRequest(verified);
        }
    }

    private void signAndFlushResponse(
            VerifiedRequest verified, ContentCachingResponseWrapper respWrapper) throws IOException {
        byte[] body = respWrapper.getContentAsByteArray();
        String respMac = handshakeService.computeResponseMac(
                verified, respWrapper.getStatus(), body);
        respWrapper.setHeader(HEADER_RESP_MAC, respMac);
        respWrapper.copyBodyToResponse();
    }

    private void writeSignedPayloadTooLarge(
            VerifiedRequest verified, HttpServletResponse response) throws IOException {
        if (response.isCommitted()) {
            return;
        }
        String respMac = handshakeService.computeResponseMac(
                verified, HttpServletResponse.SC_REQUEST_ENTITY_TOO_LARGE, PAYLOAD_TOO_LARGE_JSON);
        response.setStatus(HttpServletResponse.SC_REQUEST_ENTITY_TOO_LARGE);
        response.setContentType("application/json;charset=UTF-8");
        response.setHeader(HEADER_RESP_MAC, respMac);
        response.setContentLength(PAYLOAD_TOO_LARGE_JSON.length);
        response.getOutputStream().write(PAYLOAD_TOO_LARGE_JSON);
    }

    private enum MultipartCheckResult {
        VALID,
        MISMATCH,
        PAYLOAD_TOO_LARGE
    }

    private static MultipartCheckResult verifyMultipartPartsDigest(
            HttpServletRequest request, byte[] expectedDigest) {
        try {
            List<Part> parts = new ArrayList<>(request.getParts());
            Set<String> seenNames = new HashSet<>();
            for (Part part : parts) {
                if (!seenNames.add(part.getName())) {
                    return MultipartCheckResult.MISMATCH;
                }
            }
            parts.sort(Comparator.comparing(
                    p -> p.getName().getBytes(StandardCharsets.UTF_8),
                    Arrays::compareUnsigned));

            MessageDigest md = MessageDigest.getInstance("SHA-256");
            byte[] buf = new byte[STREAM_BUFFER_BYTES];
            for (Part part : parts) {
                updateLengthPrefixed(md, part.getName().getBytes(StandardCharsets.UTF_8));
                String fileName = part.getSubmittedFileName();
                updateLengthPrefixed(md, fileName == null ? new byte[0] : fileName.getBytes(StandardCharsets.UTF_8));
                String partCt = HandshakeService.normalizeContentType(part.getContentType());
                updateLengthPrefixed(md, partCt.getBytes(StandardCharsets.UTF_8));

                long declaredSize = part.getSize();
                md.update(longToBigEndian(declaredSize));
                long actualRead = 0;
                try (InputStream in = part.getInputStream()) {
                    int n;
                    while ((n = in.read(buf)) != -1) {
                        md.update(buf, 0, n);
                        actualRead += n;
                    }
                }
                if (actualRead != declaredSize) {
                    return MultipartCheckResult.MISMATCH;
                }
            }
            return MessageDigest.isEqual(md.digest(), expectedDigest)
                    ? MultipartCheckResult.VALID
                    : MultipartCheckResult.MISMATCH;
        } catch (MaxUploadSizeExceededException ex) {
            return MultipartCheckResult.PAYLOAD_TOO_LARGE;
        } catch (IllegalStateException ex) {
            if (isSizeLimitException(ex)) {
                return MultipartCheckResult.PAYLOAD_TOO_LARGE;
            }
            return MultipartCheckResult.MISMATCH;
        } catch (IOException | ServletException | GeneralSecurityException ex) {
            if (isSizeLimitException(ex)) {
                return MultipartCheckResult.PAYLOAD_TOO_LARGE;
            }
            return MultipartCheckResult.MISMATCH;
        }
    }

    private static boolean isSizeLimitException(Throwable ex) {
        Throwable cur = ex;
        while (cur != null) {
            String name = cur.getClass().getSimpleName();
            if (cur instanceof MaxUploadSizeExceededException
                    || name.contains("SizeLimitExceeded")
                    || name.contains("FileSizeLimitExceeded")) {
                return true;
            }
            cur = cur.getCause();
        }
        return false;
    }

    private static void updateLengthPrefixed(MessageDigest md, byte[] data) {
        md.update(longToBigEndian(data.length));
        if (data.length > 0) {
            md.update(data);
        }
    }

    private static byte[] longToBigEndian(long value) {
        return ByteBuffer.allocate(8).putLong(value).array();
    }

    private static byte[] readLimitedBody(InputStream in, int maxBytes) throws IOException {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        byte[] buf = new byte[8192];
        int total = 0;
        int n;
        while ((n = in.read(buf)) != -1) {
            total += n;
            if (total > maxBytes) {
                return null;
            }
            out.write(buf, 0, n);
        }
        return out.toByteArray();
    }

    private static byte[] sha256(byte[] data) {
        try {
            return MessageDigest.getInstance("SHA-256").digest(data);
        } catch (GeneralSecurityException ex) {
            throw new IllegalStateException("SHA-256 unavailable", ex);
        }
    }

    private static void rejectUnauthorized(HttpServletResponse response) {
        if (!response.isCommitted()) {
            response.setStatus(HttpServletResponse.SC_UNAUTHORIZED);
        }
    }

    private static long parsePositiveLong(String value) {
        if (value == null || value.isEmpty() || value.length() > 19) {
            return -1;
        }
        for (int i = 0; i < value.length(); i++) {
            char c = value.charAt(i);
            if (c < '0' || c > '9') {
                return -1;
            }
        }
        try {
            long parsed = Long.parseLong(value);
            return parsed > 0 ? parsed : -1;
        } catch (NumberFormatException ex) {
            return -1;
        }
    }

    private static final class CachedBodyRequestWrapper extends HttpServletRequestWrapper {
        private final byte[] body;

        CachedBodyRequestWrapper(HttpServletRequest request, byte[] body) {
            super(request);
            this.body = body;
        }

        @Override
        public ServletInputStream getInputStream() {
            ByteArrayInputStream bais = new ByteArrayInputStream(body);
            return new ServletInputStream() {
                @Override
                public int read() {
                    return bais.read();
                }

                @Override
                public int read(byte[] b, int off, int len) {
                    return bais.read(b, off, len);
                }

                @Override
                public boolean isFinished() {
                    return bais.available() == 0;
                }

                @Override
                public boolean isReady() {
                    return true;
                }

                @Override
                public void setReadListener(ReadListener readListener) {
                    // synchronous cached stream
                }
            };
        }

        @Override
        public BufferedReader getReader() throws IOException {
            String enc = getCharacterEncoding();
            return new BufferedReader(new InputStreamReader(
                    getInputStream(), enc != null ? enc : StandardCharsets.UTF_8.name()));
        }
    }
}
