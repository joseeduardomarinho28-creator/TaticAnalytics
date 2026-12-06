package com.taticanalytics.model;

// SYNTAX:
// `import static` lets us call `assertEquals(...)` and `assertThrows(...)` directly,
// without typing `Assertions.assertEquals(...)` every time.
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;

// LIBRARY:
// `@Test` comes from JUnit 5 (an external dependency via Maven). It marks a method as an automated test.
import org.junit.jupiter.api.Test;

// PURPOSE:
// Test suite for the encapsulation of `FrameData` (TA-73).
// Before this fix, `getEntities()` returned the real internal list, so any class could call
// `frame.getEntities().clear()` and silently empty the frame. These tests guarantee that
// the list is now protected, and that the official way to add entities (`addEntity`) still works.
public class FrameDataTest {

    @Test
    void defaultsToInPlayAndFreezesExplicitGameStatus() {
        FrameData frame = new FrameData(1, 0.04);
        assertEquals(GameStatus.IN_PLAY, frame.getGameStatus());
        assertThrows(NullPointerException.class, () -> frame.setGameStatus(null));

        frame.setGameStatus(GameStatus.HALF_TIME);
        frame.freeze();

        assertThrows(UnsupportedOperationException.class, () -> frame.setGameStatus(GameStatus.IN_PLAY));
        assertEquals(GameStatus.HALF_TIME, frame.getGameStatus());
    }

    @Test
    public void shouldNotAllowChangingEntitiesThroughTheGetter() {

        // ARRANGE: a frame with exactly one entity (the ball).
        FrameData frame = new FrameData(1, 0.04);
        frame.addEntity(new Ball(0, 50.0, 34.0));

        // ACT + ASSERT: `assertThrows` runs the lambda and checks that it throws the expected type.
        // If nothing is thrown (e.g. the list was NOT protected), the test FAILS.
        // We try to remove everything (`clear`) and to add an entity from the outside (`add`).
        assertThrows(UnsupportedOperationException.class, () -> frame.getEntities().clear());
        assertThrows(UnsupportedOperationException.class, () -> frame.getEntities().add(new Ball(1, 1.0, 1.0)));

        // ASSERT: both attempts failed, so the frame must be exactly as before (still 1 entity).
        assertEquals(1, frame.getEntities().size());
    }

    @Test
    public void shouldStillAllowAddingEntitiesThroughAddEntity() {

        // ARRANGE: an empty frame.
        FrameData frame = new FrameData(1, 0.04);

        // ACT: add two entities through the official way, the `addEntity` method.
        frame.addEntity(new Ball(0, 50.0, 34.0));
        frame.addEntity(new Ball(1, 56.0, 38.0));

        // ASSERT: the read-only view reflects the internal list, so both entities are visible.
        // This proves the protection blocks changes from the outside without breaking `addEntity`.
        assertEquals(2, frame.getEntities().size());
    }

    @Test
    public void freezingAFrameAlsoFreezesAnEntitySharedWithAnotherFrame() {
        Player shared = new Player(7, 10.0, 10.0, 1);
        FrameData published = new FrameData(1, 0.0);
        FrameData draft = new FrameData(2, 0.5);
        published.addEntity(shared);
        draft.addEntity(shared);

        published.freeze();
        published.freeze();

        assertThrows(UnsupportedOperationException.class, () -> shared.setX(20.0));
        // The other frame was not frozen: it still accepts new entities.
        draft.addEntity(new Ball(0, 10.0, 10.0));
        assertEquals(2, draft.getEntities().size());
    }
}
