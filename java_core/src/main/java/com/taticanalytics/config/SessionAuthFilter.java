package com.taticanalytics.config;

import com.taticanalytics.service.HandshakeService;
import com.taticanalytics.service.HandshakeService.Session;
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
import org.springframework.web.util.ContentCachingResponseWrapper;

import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HexFormat;
import java.util.List;
import java.util.Locale;

/**
 * Enforces per-request HMAC-SHA256 authentication and replay protection on all
 * endpoints (except GET /api/v1/handshake) whenever a launch secret is configured.
 * Also attaches a per-response HMAC-SHA256 header (X-TA-Resp-Mac).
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

    private static final String HANDSHAKE_PATH = "/api/v1/handshake";
    private static final int STREAM_BUFFER_BYTES = 64 * 1024;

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

        Session session = handshakeService.verifyAndConsumeRequest(
                sessionId, counter, request.getMethod(), pathAndQuery, bodySha256Hex, providedMacHex);
        if (session == null) {
            rejectUnauthorized(response);
            return;
        }

        byte[] expectedBodyDigest = HexFormat.of().parseHex(bodySha256Hex.toLowerCase(Locale.ROOT));
        String contentType = request.getContentType();
        boolean isMultipart = contentType != null
                && contentType.toLowerCase(Locale.ROOT).startsWith("multipart/");

        if (isMultipart) {
            if (!verifyMultipartPartsDigest(request, expectedBodyDigest)) {
                rejectUnauthorized(response);
                return;
            }
            ContentCachingResponseWrapper respWrapper = new ContentCachingResponseWrapper(response);
            filterChain.doFilter(request, respWrapper);
            signAndFlushResponse(session, counter, respWrapper);
            return;
        }

        DigestValidatingRequestWrapper reqWrapper =
                new DigestValidatingRequestWrapper(request, expectedBodyDigest);
        ContentCachingResponseWrapper respWrapper = new ContentCachingResponseWrapper(response);
        try {
            filterChain.doFilter(reqWrapper, respWrapper);
        } catch (Throwable ex) {
            if (isBodyDigestMismatch(ex)) {
                respWrapper.resetBuffer();
                rejectUnauthorized(response);
                return;
            }
            if (ex instanceof ServletException se) {
                throw se;
            }
            if (ex instanceof IOException ioe) {
                throw ioe;
            }
            if (ex instanceof RuntimeException re) {
                throw re;
            }
            throw new ServletException(ex);
        }

        if (!reqWrapper.isDigestVerified()) {
            if (!reqWrapper.drainAndVerify()) {
                respWrapper.resetBuffer();
                rejectUnauthorized(response);
                return;
            }
        }

        signAndFlushResponse(session, counter, respWrapper);
    }

    private void signAndFlushResponse(
            Session session, long counter, ContentCachingResponseWrapper respWrapper) throws IOException {
        byte[] body = respWrapper.getContentAsByteArray();
        String respMac = handshakeService.computeResponseMac(
                session, counter, respWrapper.getStatus(), body);
        respWrapper.setHeader(HEADER_RESP_MAC, respMac);
        respWrapper.copyBodyToResponse();
    }

    private static boolean verifyMultipartPartsDigest(
            HttpServletRequest request, byte[] expectedDigest) {
        try {
            List<Part> parts = new ArrayList<>(request.getParts());
            parts.sort(Comparator.comparing(Part::getName));
            MessageDigest md = MessageDigest.getInstance("SHA-256");
            byte[] buf = new byte[STREAM_BUFFER_BYTES];
            for (Part part : parts) {
                md.update(part.getName().getBytes(StandardCharsets.UTF_8));
                md.update((byte) 0);
                try (InputStream in = part.getInputStream()) {
                    int n;
                    while ((n = in.read(buf)) != -1) {
                        md.update(buf, 0, n);
                    }
                }
                md.update((byte) 0);
            }
            return MessageDigest.isEqual(md.digest(), expectedDigest);
        } catch (IOException | ServletException | GeneralSecurityException ex) {
            return false;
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

    private static boolean isBodyDigestMismatch(Throwable ex) {
        Throwable cur = ex;
        while (cur != null) {
            if (cur instanceof BodyDigestMismatchException) {
                return true;
            }
            cur = cur.getCause();
        }
        return false;
    }

    static final class BodyDigestMismatchException extends IOException {
        BodyDigestMismatchException() {
            super("Request body digest mismatch");
        }
    }

    private static final class DigestValidatingRequestWrapper extends HttpServletRequestWrapper {
        private final byte[] expectedDigest;
        private final MessageDigest digest;
        private DigestServletInputStream inputStream;
        private BufferedReader reader;
        private boolean verified;
        private boolean digestMatched;

        DigestValidatingRequestWrapper(HttpServletRequest request, byte[] expectedDigest) {
            super(request);
            this.expectedDigest = expectedDigest;
            try {
                this.digest = MessageDigest.getInstance("SHA-256");
            } catch (GeneralSecurityException ex) {
                throw new IllegalStateException("SHA-256 unavailable", ex);
            }
        }

        @Override
        public ServletInputStream getInputStream() throws IOException {
            if (inputStream == null) {
                inputStream = new DigestServletInputStream(super.getInputStream());
            }
            return inputStream;
        }

        @Override
        public BufferedReader getReader() throws IOException {
            if (reader == null) {
                String enc = getCharacterEncoding();
                reader = new BufferedReader(new InputStreamReader(
                        getInputStream(), enc != null ? enc : StandardCharsets.UTF_8.name()));
            }
            return reader;
        }

        boolean isDigestVerified() {
            return verified && digestMatched;
        }

        boolean drainAndVerify() throws IOException {
            if (verified) {
                return digestMatched;
            }
            ServletInputStream in = getInputStream();
            byte[] buf = new byte[STREAM_BUFFER_BYTES];
            try {
                while (in.read(buf) != -1) {
                    // draining to finish digest
                }
                return verified && digestMatched;
            } catch (BodyDigestMismatchException ex) {
                return false;
            }
        }

        private void finishAndCheck() throws BodyDigestMismatchException {
            if (!verified) {
                verified = true;
                digestMatched = MessageDigest.isEqual(digest.digest(), expectedDigest);
            }
            if (!digestMatched) {
                throw new BodyDigestMismatchException();
            }
        }

        private final class DigestServletInputStream extends ServletInputStream {
            private final ServletInputStream delegate;

            DigestServletInputStream(ServletInputStream delegate) {
                this.delegate = delegate;
            }

            @Override
            public int read() throws IOException {
                int b = delegate.read();
                if (b == -1) {
                    finishAndCheck();
                } else {
                    digest.update((byte) b);
                }
                return b;
            }

            @Override
            public int read(byte[] b, int off, int len) throws IOException {
                int n = delegate.read(b, off, len);
                if (n == -1) {
                    finishAndCheck();
                } else if (n > 0) {
                    digest.update(b, off, n);
                }
                return n;
            }

            @Override
            public boolean isFinished() {
                return delegate.isFinished();
            }

            @Override
            public boolean isReady() {
                return delegate.isReady();
            }

            @Override
            public void setReadListener(ReadListener readListener) {
                delegate.setReadListener(readListener);
            }
        }
    }
}
