package com.taticanalytics.frontend.calibration;

import static org.junit.jupiter.api.Assertions.*;

import org.junit.jupiter.api.Test;
import com.taticanalytics.frontend.calibration.CalibrationSession.Point;
import com.taticanalytics.frontend.calibration.CalibrationSession.Status;

class CalibrationSessionTest {
    @Test void editsInvalidatePreviewAndRepeatedLandmarksReplacePreviousClicks() {
        var session = new CalibrationSession(1, 100, 50);
        for (int i = 0; i < 4; i++) session.mark(new Point("p" + i, i, i));
        var old = session.snapshot();
        session.mark(new Point("p1", 5, 7));
        assertEquals(4, session.snapshot().points().size());
        assertThrows(IllegalStateException.class, () -> session.preview(old));
        session.preview(session.snapshot());
        session.confirm();
        assertEquals(Status.CONFIRMED, session.status());
        session.clear();
        assertThrows(IllegalStateException.class, session::confirm);
        assertThrows(IllegalStateException.class, () -> session.preview(session.snapshot()));
    }

    @Test void rejectsBadFrameAndCoordinates() {
        assertThrows(IllegalArgumentException.class, () -> new CalibrationSession(0, 10, 10));
        var session = new CalibrationSession(1, 10, 10);
        assertThrows(IllegalArgumentException.class, () -> session.mark(new Point("x", 10, 1)));
        assertThrows(IllegalArgumentException.class, () -> new Point("x", Double.NaN, 1));
    }
}
