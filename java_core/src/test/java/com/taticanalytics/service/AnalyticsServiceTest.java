package com.taticanalytics.service;

// LIBRARY:
// `org.junit.jupiter.api` is the package for JUnit 5, the standard testing framework in Java.
import org.junit.jupiter.api.Test;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNull;

// Domain model imports
import com.taticanalytics.model.Player;
import com.taticanalytics.model.PlayerStats;
import com.taticanalytics.model.Ball;
import com.taticanalytics.model.Referee;
import com.taticanalytics.model.FrameData;
import com.taticanalytics.model.TrackedEntitySummary;

// Java standard collections
import java.util.ArrayList;
import java.util.List;
import java.util.Map;

// PURPOSE:
// This is a Unit Test class. Its responsibility is to verify the internal logic of the 
// `AnalyticsService` class. Instead of reading from a real JSON file, we manually build 
// "mock" objects in memory to simulate very specific scenarios (like a player moving, 
// a frame gap, or a player not existing).
public class AnalyticsServiceTest {

    @Test
    void shouldListEntitiesInIdOrderIncludingThoseObservedOnlyOnce() {
        FrameData first = new FrameData(1, 0.0);
        first.addEntity(new Referee(1000, 10, 10));
        first.addEntity(new Player(7, 10, 10, 2));
        first.addEntity(new Ball(0, 10, 10));

        FrameData second = new FrameData(2, 0.1);
        second.addEntity(new Player(7, 11, 10, 2));
        second.addEntity(new Player(3, 11, 10, 1));
        second.addEntity(new Ball(0, 11, 10));

        assertEquals(List.of(
                new TrackedEntitySummary(0, "ball", null, 2),
                new TrackedEntitySummary(3, "player", 1, 1),
                new TrackedEntitySummary(7, "player", 2, 2),
                new TrackedEntitySummary(1000, "referee", null, 1)
        ), new AnalyticsService().listEntities(List.of(first, second)));
    }

    @Test
    void shouldCountRepeatedIdsOncePerTypePerFrameAndLeaveTiedTeamUndefined() {
        FrameData first = new FrameData(1, 0.0);
        first.addEntity(new Referee(1000, 10, 10));

        FrameData third = new FrameData(3, 0.2);
        third.addEntity(new Player(1000, 10, 10, 2));
        third.addEntity(new Player(1000, 11, 10, 2));

        FrameData fourth = new FrameData(4, 0.3);
        fourth.addEntity(new Player(1000, 12, 10, 1));

        assertEquals(List.of(
                new TrackedEntitySummary(1000, "player", null, 2),
                new TrackedEntitySummary(1000, "referee", null, 1)
        ), new AnalyticsService().listEntities(List.of(first, new FrameData(2, 0.1), third, fourth)));
    }

    @Test
    void shouldUseTheMostFrequentValidTeamRegardlessOfObservationOrder() {
        AnalyticsService service = new AnalyticsService();
        List<TrackedEntitySummary> expected = List.of(
                new TrackedEntitySummary(7, "player", 2, 4),
                new TrackedEntitySummary(8, "player", null, 4)
        );

        for (List<Integer> teamIds : List.of(List.of(1, 2, 2, 3), List.of(3, 2, 2, 1))) {
            List<FrameData> frames = new ArrayList<>();
            for (int index = 0; index < teamIds.size(); index++) {
                FrameData frame = new FrameData(index + 1, index * 0.1);
                frame.addEntity(new Player(7, 10, 10, teamIds.get(index)));
                frame.addEntity(new Player(8, 12, 10, 3));
                frames.add(frame);
            }

            assertEquals(expected, service.listEntities(frames));
        }
    }

    @Test
    void shouldReturnAnEmptyListForMatchesWithoutEntities() {
        AnalyticsService service = new AnalyticsService();

        assertEquals(List.of(), service.listEntities(List.of()));
        assertEquals(List.of(), service.listEntities(List.of(new FrameData(1, 0.0))));
    }
    
    @Test
    public void shouldCalculateCorrectDistanceForPlayer() {
        
        // OOP CONCEPT / TESTING: "Arrange, Act, Assert" Pattern (AAA)
        // This is the standard way to write tests.
        // Step 1: ARRANGE (Set up the initial state and mock data)
        List<FrameData> frames = new ArrayList<>();

        // SYNTAX: Constructor Instantiation
        // `new FrameData(1, 0.0)` calls the constructor of FrameData passing ID=1, timestamp=0.0.
        FrameData frame1 = new FrameData(1, 0.0);
        
        // SYNTAX: We create a Player directly inside the `addEntity` method.
        // This is an anonymous, inline object. We don't save it to a variable first because 
        // we only need it inside `frame1`.
        frame1.addEntity(new Player(1, 0.0, 0.0, 10));
        frames.add(frame1);

        FrameData frame2 = new FrameData(2, 0.1);
        // The player moves from (0.0, 0.0) to (3.0, 4.0).
        // By Pythagorean theorem (3^2 + 4^2 = C^2), the distance should be exactly 5.0.
        frame2.addEntity(new Player(1, 3.0, 4.0, 10));
        frames.add(frame2);

        AnalyticsService service = new AnalyticsService();

        // Step 2: ACT (Execute the specific method we want to test)
        PlayerStats stats = service.calculatePlayerStats(frames, 1);

        // Step 3: ASSERT (Verify the result)
        // LEARNING NOTE: The third parameter (0.001) is the "delta" or "epsilon".
        // Floating-point math (doubles) in computing is inherently imprecise (e.g., 5.0 might 
        // be stored as 5.000000000000001). We tell JUnit: "If the actual value is within 
        // 0.001 of 5.0, consider it a pass."
        assertEquals(5.0, stats.getTotalDistance(), 0.001);
    }

    @Test
    public void shouldReturnZeroWhenPlayerNotFound() {
        // PURPOSE: Testing edge cases (Resilience).
        // What happens if we ask for the stats of a player who isn't on the field?
        List<FrameData> frames = new ArrayList<>();

        FrameData frame1 = new FrameData(1, 0.0);
        frame1.addEntity(new Player(1, 0.0, 0.0, 10));
        frames.add(frame1);

        FrameData frame2 = new FrameData(2, 0.1);
        frame2.addEntity(new Player(1, 3.0, 4.0, 10));
        frames.add(frame2);

        AnalyticsService service = new AnalyticsService();

        // ACT: We request stats for Player 99, but only Player 1 exists.
        PlayerStats stats = service.calculatePlayerStats(frames, 99);

        // ASSERT: The code shouldn't crash. It should gracefully return 0.0.
        assertEquals(0.0, stats.getTotalDistance(), 0.001);
    }

    @Test
    public void shouldIgnoreDistanceCalculationWhenFrameGapIsGreaterThanOne() {
        // PURPOSE: Testing business rules.
        // Our service has a rule: "Only calculate distance if frames are consecutive".
        List<FrameData> frames = new ArrayList<>();

        FrameData frame1 = new FrameData(1, 0.0);
        frame1.addEntity(new Player(1, 0.0, 0.0, 10));
        frames.add(frame1);

        // Notice we skip Frame 2 and jump straight to Frame 3.
        FrameData frame3 = new FrameData(3, 0.1);
        frame3.addEntity(new Player(1, 3.0, 4.0, 10));
        frames.add(frame3);

        AnalyticsService service = new AnalyticsService();
        PlayerStats stats = service.calculatePlayerStats(frames, 1);

        // ASSERT: Because of the gap, the service should ignore this movement.
        assertEquals(0.0, stats.getTotalDistance(), 0.001);
    }

    @Test
    public void shouldCalculatePlayerStatsWithMaxSpeed() {
        List<FrameData> frames = new ArrayList<>();

        FrameData frame1 = new FrameData(1, 0.0);
        frame1.addEntity(new Player(1, 0.0, 0.0, 10));
        frames.add(frame1);

        // Move 1: (0,0) to (3,4) = 5 meters. Time delta = 1.0s. Speed = 5 m/s.
        FrameData frame2 = new FrameData(2, 1.0);
        frame2.addEntity(new Player(1, 3.0, 4.0, 10));
        frames.add(frame2);

        // Move 2: (3,4) to (11,10) = 10 meters. Time delta = 1.0s. Speed = 10 m/s.
        FrameData frame3 = new FrameData(3, 2.0);
        frame3.addEntity(new Player(1, 11.0, 10.0, 10));
        frames.add(frame3);

        AnalyticsService service = new AnalyticsService();
        PlayerStats stats = service.calculatePlayerStats(frames, 1);

        // TESTING NOTE: A single test can contain multiple assertions to verify different 
        // fields of the resulting object (`PlayerStats`).
        assertEquals(15.0, stats.getTotalDistance(), 0.001);
        assertEquals(10.0, stats.getMaxSpeed(), 0.001);
        // 10 m/s * 3.6 = 36 km/h
        assertEquals(36.0, stats.getMaxSpeedKmh(), 0.001);
    }

    @Test
    public void shouldCalculatePossessionTimePerPlayer() {
        List<FrameData> frames = new ArrayList<>();

        // Frame 1 & 2: Player 1 holds the ball for 0.5 s (meets the default confirmation time)
        // and keeps it until frame 3, when Player 2 takes over for 1 frame (not enough to confirm).
        FrameData frame1 = new FrameData(1, 0.0);
        frame1.addEntity(new Ball(1, 10.0, 10.0));
        frame1.addEntity(new Player(1, 10.5, 10.0, 10));
        frame1.addEntity(new Player(2, 14.0, 10.0, 10));
        frames.add(frame1);

        FrameData frame2 = new FrameData(2, 0.5);
        frame2.addEntity(new Ball(1, 10.0, 10.0));
        frame2.addEntity(new Player(1, 10.5, 10.0, 10));
        frame2.addEntity(new Player(2, 14.0, 10.0, 10));
        frames.add(frame2);

        FrameData frame3 = new FrameData(3, 1.0);
        frame3.addEntity(new Ball(1, 10.0, 10.0));
        frame3.addEntity(new Player(1, 13.0, 10.0, 10));
        frame3.addEntity(new Player(2, 10.5, 10.0, 10));
        frames.add(frame3);

        AnalyticsService service = new AnalyticsService();

        // Pass a strict possession radius of 1.5 meters.
        Map<Integer, Double> possessionMap = service.calculatePossessionTimePerPlayer(frames, 1.5);

        // Player 1 had the ball for the 1.0s span from frame 1 to frame 3.
        assertEquals(1.0, possessionMap.get(1), 0.001);

        // LEARNING NOTE: `getOrDefault(key, default_value)`
        // This is exactly like Python's `dictionary.get(key, default)`.
        // If Player 2 never confirmed possession, they won't even exist in the map as a key.
        // Calling `.get(2)` would return `null`. `getOrDefault` safely returns 0.0 instead, 
        // preventing a NullPointerException when JUnit tries to compare it.
        assertEquals(0.0, possessionMap.getOrDefault(2, 0.0), 0.001);
    }

    @Test
    public void shouldCalculatePossessionTimePerTeam() {
        List<FrameData> frames = new ArrayList<>();

        // Notice that we group by Team ID (10 and 20) instead of Player ID here.
        FrameData frame1 = new FrameData(1, 0.0);
        frame1.addEntity(new Ball(1, 10.0, 10.0));
        frame1.addEntity(new Player(1, 10.5, 10.0, 10));
        frame1.addEntity(new Player(2, 14.0, 10.0, 20));
        frames.add(frame1);

        FrameData frame2 = new FrameData(2, 1.0);
        frame2.addEntity(new Ball(1, 10.0, 10.0));
        frame2.addEntity(new Player(1, 10.5, 10.0, 10));
        frame2.addEntity(new Player(2, 14.0, 10.0, 20));
        frames.add(frame2);

        FrameData frame3 = new FrameData(3, 2.0);
        frame3.addEntity(new Ball(1, 10.0, 10.0));
        frame3.addEntity(new Player(1, 13.0, 10.0, 10));
        frame3.addEntity(new Player(2, 10.5, 10.0, 20));
        frames.add(frame3);

        FrameData frame4 = new FrameData(4, 5.0);
        frame4.addEntity(new Ball(1, 10.0, 10.0));
        frame4.addEntity(new Player(1, 13.0, 10.0, 10));
        frame4.addEntity(new Player(2, 10.5, 10.0, 20));
        frames.add(frame4);

        AnalyticsService service = new AnalyticsService();
        Map<Integer, Double> teamPossession = service.calculatePossessionTimePerTeam(frames, 1.5);

        // Team 10 had it from 0.0 to 2.0 = 2 seconds
        assertEquals(2.0, teamPossession.get(10), 0.001);
        // Team 20 had it from 2.0 to 5.0 = 3 seconds
        assertEquals(3.0, teamPossession.get(20), 0.001);
    }

    @Test
    public void shouldCalculatePossessionTimePerPlayerUsingDefaultRadius() {
        List<FrameData> frames = new ArrayList<>();

        FrameData frame1 = new FrameData(1, 0.0);
        frame1.addEntity(new Ball(1, 10.0, 10.0));
        frame1.addEntity(new Player(1, 10.5, 10.0, 10));
        frame1.addEntity(new Player(2, 14.0, 10.0, 10));
        frames.add(frame1);

        FrameData frame2 = new FrameData(2, 0.5);
        frame2.addEntity(new Ball(1, 10.0, 10.0));
        frame2.addEntity(new Player(1, 10.5, 10.0, 10));
        frame2.addEntity(new Player(2, 14.0, 10.0, 10));
        frames.add(frame2);

        FrameData frame3 = new FrameData(3, 1.0);
        frame3.addEntity(new Ball(1, 10.0, 10.0));
        frame3.addEntity(new Player(1, 13.0, 10.0, 10));
        frame3.addEntity(new Player(2, 10.5, 10.0, 10));
        frames.add(frame3);

        AnalyticsService service = new AnalyticsService();

        // OOP CONCEPT: Method Overloading
        // Notice that here we only pass `frames` to `calculatePossessionTimePerPlayer`.
        // In the earlier test, we passed `frames, 1.5`. 
        // Java allows multiple methods with the exact same name, as long as they require 
        // different parameters. This is called Method Overloading.
        Map<Integer, Double> possessionMap = service.calculatePossessionTimePerPlayer(frames);

        assertEquals(1.0, possessionMap.get(1), 0.001);
        assertEquals(0.0, possessionMap.getOrDefault(2, 0.0), 0.001);
    }

    @Test
    public void shouldCalculatePossessionTimePerTeamUsingDefaultRadius() {
        List<FrameData> frames = new ArrayList<>();

        FrameData frame1 = new FrameData(1, 0.0);
        frame1.addEntity(new Ball(1, 10.0, 10.0));
        frame1.addEntity(new Player(1, 10.5, 10.0, 10));
        frame1.addEntity(new Player(2, 14.0, 10.0, 20));
        frames.add(frame1);

        FrameData frame2 = new FrameData(2, 1.0);
        frame2.addEntity(new Ball(1, 10.0, 10.0));
        frame2.addEntity(new Player(1, 10.5, 10.0, 10));
        frame2.addEntity(new Player(2, 14.0, 10.0, 20));
        frames.add(frame2);

        FrameData frame3 = new FrameData(3, 2.0);
        frame3.addEntity(new Ball(1, 10.0, 10.0));
        frame3.addEntity(new Player(1, 13.0, 10.0, 10));
        frame3.addEntity(new Player(2, 10.5, 10.0, 20));
        frames.add(frame3);

        FrameData frame4 = new FrameData(4, 5.0);
        frame4.addEntity(new Ball(1, 10.0, 10.0));
        frame4.addEntity(new Player(1, 13.0, 10.0, 10));
        frame4.addEntity(new Player(2, 10.5, 10.0, 20));
        frames.add(frame4);

        AnalyticsService service = new AnalyticsService();

        // Again testing the Overloaded method (without passing the radius)
        Map<Integer, Double> teamPossession = service.calculatePossessionTimePerTeam(frames);

        assertEquals(2.0, teamPossession.get(10), 0.001);
        assertEquals(3.0, teamPossession.get(20), 0.001);
    }

    @Test
    public void shouldIgnoreRefereeWithSamePlayerIdWhenCalculatingStats() {
        // PURPOSE: Regression test for TA-107 (matching an entity by id only, ignoring its type).
        // A tracker can give a player an id that a referee also uses. Both appear in the same
        // frames, but they are in completely different places on the pitch.
        List<FrameData> frames = new ArrayList<>();

        // Frame 1: Player 5 is at (0, 0). Referee 5 is far away, at (50, 50).
        FrameData frame1 = new FrameData(1, 0.0);
        frame1.addEntity(new Player(5, 0.0, 0.0, 10));
        frame1.addEntity(new Referee(5, 50.0, 50.0));
        frames.add(frame1);

        // Frame 2: Player 5 moves 5 meters (3-4-5 triangle). The referee also moves 5 meters.
        FrameData frame2 = new FrameData(2, 1.0);
        frame2.addEntity(new Player(5, 3.0, 4.0, 10));
        frame2.addEntity(new Referee(5, 53.0, 54.0));
        frames.add(frame2);

        AnalyticsService service = new AnalyticsService();
        PlayerStats stats = service.calculatePlayerStats(frames, 5);

        // ASSERT: Only the PLAYER's movement counts: 5 meters in 1 second.
        // LEARNING NOTE: Before the fix, the loop visited the player and then the referee (same id),
        // so `previousEntity` ended frame 1 pointing at the referee. In frame 2, the distance was
        // measured from the referee's old position to the player's new one (~65 meters!).
        assertEquals(5.0, stats.getTotalDistance(), 0.001);
        assertEquals(5.0, stats.getMaxSpeed(), 0.001);
    }

    @Test
    public void shouldReturnUnavailableSpeedWhenRequestedIdBelongsToBall() {
        // PURPOSE: Documents the decision taken in TA-107: an id that does not belong to a
        // `Player` (here, the ball) behaves like a non-existent player.
        List<FrameData> frames = new ArrayList<>();

        // The ball always uses id 0. It moves 5 meters between the two frames.
        FrameData frame1 = new FrameData(1, 0.0);
        frame1.addEntity(new Ball(0, 10.0, 10.0));
        frame1.addEntity(new Player(1, 20.0, 20.0, 10));
        frames.add(frame1);

        FrameData frame2 = new FrameData(2, 1.0);
        frame2.addEntity(new Ball(0, 13.0, 14.0));
        frame2.addEntity(new Player(1, 20.0, 20.0, 10));
        frames.add(frame2);

        AnalyticsService service = new AnalyticsService();
        PlayerStats stats = service.calculatePlayerStats(frames, 0);

        // ASSERT: Asking for "player 0" must NOT return the ball's movement.
        assertEquals(0.0, stats.getTotalDistance(), 0.001);
        assertNull(stats.getMaxSpeed());
        assertNull(stats.getMaxSpeedKmh());
    }
}
