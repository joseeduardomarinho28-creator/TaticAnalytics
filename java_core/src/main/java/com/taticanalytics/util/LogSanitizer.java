package com.taticanalytics.util;

/**
 * Sanitizes untrusted or variable text before writing it to application logs.
 * Escapes control and line-breaking characters to prevent log forging and bounds output length.
 */
public final class LogSanitizer {

    private static final String ELLIPSIS = "...";

    private LogSanitizer() {
    }

    public static String sanitize(String value, int maxLength) {
        if (value == null || maxLength <= 0) {
            return "";
        }

        StringBuilder sanitized = new StringBuilder(Math.min(value.length(), maxLength));
        boolean truncated = false;
        int index = 0;

        while (index < value.length()) {
            int codePoint = value.codePointAt(index);
            int charCount = Character.charCount(codePoint);
            String token = formatCodePoint(codePoint);

            if (sanitized.length() + token.length() > maxLength) {
                truncated = true;
                break;
            }

            sanitized.append(token);
            index += charCount;
        }

        if (!truncated) {
            return sanitized.toString();
        }

        if (maxLength <= ELLIPSIS.length()) {
            return ELLIPSIS.substring(0, maxLength);
        }

        int cut = Math.min(sanitized.length(), maxLength - ELLIPSIS.length());
        if (cut > 0 && Character.isHighSurrogate(sanitized.charAt(cut - 1))) {
            cut--;
        }
        sanitized.setLength(cut);
        sanitized.append(ELLIPSIS);
        return sanitized.toString();
    }

    private static String formatCodePoint(int codePoint) {
        return switch (codePoint) {
            case '\n' -> "\\n";
            case '\r' -> "\\r";
            case '\t' -> "\\t";
            default -> {
                if (Character.isISOControl(codePoint)
                        || codePoint == '\u0085'
                        || codePoint == '\u2028'
                        || codePoint == '\u2029') {
                    yield String.format("\\u%04x", codePoint);
                }
                yield new String(Character.toChars(codePoint));
            }
        };
    }
}
