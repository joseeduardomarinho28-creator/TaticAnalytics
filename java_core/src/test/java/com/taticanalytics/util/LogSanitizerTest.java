package com.taticanalytics.util;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import org.junit.jupiter.api.Test;

public class LogSanitizerTest {

    @Test
    public void shouldPreserveSafeTextAndEscapeControlAndLineBreakingCharacters() {
        assertEquals("coach", LogSanitizer.sanitize("coach", 64));
        assertEquals("", LogSanitizer.sanitize(null, 64));
        assertEquals("", LogSanitizer.sanitize("abc", 0));

        String raw = "bad\n2099-01-01 ERROR FORGED\r\t\u001b[31m\u0085\u2028\u2029";
        String sanitized = LogSanitizer.sanitize(raw, 128);

        assertFalse(sanitized.contains("\n"));
        assertFalse(sanitized.contains("\r"));
        assertFalse(sanitized.contains("\t"));
        assertFalse(sanitized.contains("\u001b"));
        assertFalse(sanitized.contains("\u0085"));
        assertFalse(sanitized.contains("\u2028"));
        assertFalse(sanitized.contains("\u2029"));
        assertTrue(sanitized.contains("\\n"));
        assertTrue(sanitized.contains("\\r"));
        assertTrue(sanitized.contains("\\t"));
        assertTrue(sanitized.contains("\\u001b"));
    }

    @Test
    public void shouldTruncateLongValuesWithinMaxLength() {
        String sanitized = LogSanitizer.sanitize("a".repeat(200), 32);

        assertEquals(32, sanitized.length());
        assertTrue(sanitized.endsWith("..."));
    }
}
