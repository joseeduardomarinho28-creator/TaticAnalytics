package com.taticanalytics.model;

// LIBRARY: Java Standard Library (Collections Framework)
// These imports bring in built-in Java classes for handling groups of objects.
// `List` is an INTERFACE (a contract describing what a list can do, like add/remove/get).
// `ArrayList` is a concrete IMPLEMENTATION of that interface (how it actually works internally 
// using a resizable array).
// In Python, a simple `list = []` does this automatically. In Java, we must import them.
import java.util.List;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Objects;

// PURPOSE:
// This class represents a single "snapshot" of the football match at a specific fraction 
// of a second. It groups together the time information (timestamp) and all the physical 
// objects (entities like players and the ball) present on the pitch at that exact moment.
//
// OOP CONCEPT: Composition (Has-A Relationship)
// While `Player` "IS-A" `Entity` (Inheritance), a `FrameData` "HAS-A" List of Entities.
// This is called Composition or Aggregation.
public class FrameData {
    
    public static final int SCHEMA_VERSION_V1 = 1;
    public static final int SCHEMA_VERSION_V2 = 2;

    // SYNTAX & ENCAPSULATION:
    // `private` fields protect the internal state of the frame.
    private final int frameId;
    private final double timestamp;
    private int schemaVersion = SCHEMA_VERSION_V1;
    private FrameCalibration calibration = FrameCalibration.V1_DEFAULT;
    
    // OOP CONCEPT: Generics and Interfaces
    // `List<Entity>` uses Java Generics (the angle brackets `< >`). 
    // This tells the Java compiler: "This list is strictly allowed to hold objects 
    // of type `Entity` (or its subclasses like `Player` and `Ball`)."
    // If you try to put a `String` in this list, the code will fail to compile.
    // 
    // LEARNING NOTE (Programming to an Interface):
    // Notice the type of the variable is `List`, not `ArrayList`. 
    // It is a Java best practice to declare variables using the Interface type (`List`) 
    // rather than the implementation type (`ArrayList`). This gives you the flexibility 
    // to swap out the underlying implementation later without changing the rest of your code.
    private final List<Entity> entities;
    private final List<Entity> entityView;
    private GameStatus gameStatus = GameStatus.IN_PLAY;
    private boolean frozen;

    // OOP CONCEPT: Constructor and Object Initialization
    public FrameData(int frameId, double timestamp) {
        this.frameId = frameId;
        this.timestamp = timestamp;
        
        // JAVA CONCEPT: Instantiating the Collection
        // Notice that `entities` is NOT passed as a parameter in the constructor.
        // Instead, when a `FrameData` object is created, we automatically initialize 
        // `this.entities` with a brand new, empty `ArrayList`.
        // The `<>` is called the "diamond operator" and it automatically infers the 
        // type (`Entity`) from the variable declaration above.
        this.entities = new ArrayList<>();
        this.entityView = Collections.unmodifiableList(entities);
    }

    // OOP CONCEPT: Mutator Method & Polymorphism
    // This method allows the outside world to add entities to the frame one by one.
    //
    // WHY THIS IS POWERFUL (Polymorphism):
    // The parameter expects an `Entity`. Because `Player` and `Ball` both extend `Entity`,
    // you can pass `player1`, `player2`, and `matchBall` into this exact same method, 
    // and they will all be safely stored in the list.
    public void addEntity(Entity entity) {
        requireMutable();
        this.entities.add(entity);
    }

    public void setGameStatus(GameStatus gameStatus) {
        requireMutable();
        this.gameStatus = Objects.requireNonNull(gameStatus, "gameStatus");
    }

    public void setSchemaVersion(int schemaVersion) {
        requireMutable();
        this.schemaVersion = schemaVersion;
    }

    public void setCalibration(FrameCalibration calibration) {
        requireMutable();
        this.calibration = calibration;
    }

    private void requireMutable() {
        if (frozen) {
            throw new UnsupportedOperationException("Published frames are read-only");
        }
    }

    /**
     * Makes this frame and the entities it holds read-only. There is no way to undo it; calling it again
     * does nothing.
     *
     * <p><b>Exclusive ownership.</b> Call it only on a frame whose entities belong to the caller. An entity
     * instance also placed in another frame becomes read-only there too, although that frame still accepts
     * new entities.
     *
     * <p><b>Scope.</b> It covers the game status, the entity list and the state declared by {@code Entity} and {@code Player}.
     * Fields declared by other subclasses of {@code Entity} are not protected.
     *
     * <p><b>Threads.</b> This method does not synchronize. Finish building and freezing in one thread, then
     * hand the frame to other threads through a safe publication such as a lock or a concurrent collection,
     * as {@code MatchStore} does.
     */
    public void freeze() {
        if (frozen) {
            return;
        }
        for (Entity entity : entities) {
            entity.freeze();
        }
        frozen = true;
    }

    // GETTERS:
    // Standard encapsulation to allow reading the private fields.
    public int getFrameId() {
        return frameId;
    }

    public double getTimestamp() {
        return timestamp;
    }

    public GameStatus getGameStatus() {
        return gameStatus;
    }

    public int getSchemaVersion() {
        return schemaVersion;
    }

    public FrameCalibration getCalibration() {
        return calibration;
    }

    // ENCAPSULATION CONCEPT: Unmodifiable view (TA-73)
    // Returning `entities` directly would hand out the memory reference to the real internal list,
    // so any class could call `frame.getEntities().clear()` and silently empty this frame.
    // Instead, we return a READ-ONLY VIEW of the list (not a copy):
    // - Reading works as usual (`get`, `size`, a for-each loop).
    // - `add`, `remove` and `clear` throw `UnsupportedOperationException`, so a bad change fails loudly
    //   instead of corrupting the data without anyone noticing.
    // - It is a view, so it always reflects the internal list, including entities added later through
    //   `addEntity`. That method is the only way to add an entity to a frame.
    // Entities remain editable while building the frame. Publication freezes them along with the frame.
    public List<Entity> getEntities() {
        return entityView;
    }
}
