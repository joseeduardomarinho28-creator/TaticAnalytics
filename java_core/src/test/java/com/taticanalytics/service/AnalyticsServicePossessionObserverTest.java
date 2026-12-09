package com.taticanalytics.service;

// LIBRARY: JUnit 5
import org.junit.jupiter.api.Test;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

// Domain model and event imports
import com.taticanalytics.model.Ball;
import com.taticanalytics.model.FrameData;
import com.taticanalytics.model.Player;
import com.taticanalytics.service.event.PossessionChangeEvent;
import com.taticanalytics.service.event.PossessionObserver;
import com.taticanalytics.service.event.PossessionTimelineObserver;
import com.taticanalytics.service.strategy.DistanceSpeedStrategy;
import com.taticanalytics.service.strategy.HeatmapStrategy;
import com.taticanalytics.service.strategy.MetricCalculationStrategy;
import com.taticanalytics.service.strategy.MetricParams;
import com.taticanalytics.service.strategy.PossessionStrategy;

// Java standard collections
import java.util.ArrayList;
import java.util.List;
import java.util.Map;

// PURPOSE (TA-78):
// Tests the Observer pattern of the possession calculation. Instead of a real observer, the tests use a
// FAKE one that only writes down the events it receives. Then they compare that list with the events we
// KNOW should happen for a sequence of frames built by hand.
//
// JAVA CONCEPT: a lambda (or method reference) as an observer
// `PossessionObserver` has a single method, so we can write the observer in one line:
// `received::add` means "when you are told about an event, add it to the `received` list".
// It is a real implementation of the interface, created just for the test (a "fake").
public class AnalyticsServicePossessionObserverTest {

    // Player 128 (team 1) is at (0.5, 0) and player 2 (team 2) is at (30, 30).
    // With the default control radius, a ball at (0, 0) belongs to player 128, a ball at (29.5, 30) belongs
    // to player 2, and a ball at (60, 60) belongs to nobody. A `null` ball means "the ball is not in the frame".
    // The timestamp is `frameId * 0.5` so that the values are exact (0.5, 1.0, 1.5, ...).
    private FrameData frame(int frameId, Ball ball) {
        FrameData frame = new FrameData(frameId, frameId * 0.5);
        if (ball != null) {
            frame.addEntity(ball);
        }
        frame.addEntity(new Player(128, 0.5, 0.0, 1));
        frame.addEntity(new Player(2, 30.0, 30.0, 2));
        return frame;
    }

    @Test
    public void shouldNotifyExactlyWhenPossessionChanges() {
        // ARRANGE: seven frames with a known sequence of changes.
        List<FrameData> frames = new ArrayList<>();
        frames.add(frame(1, new Ball(0, 0.0, 0.0)));    // player 128 gets the ball -> EVENT
        frames.add(frame(2, new Ball(0, 0.0, 0.0)));    // still player 128          -> no event
        frames.add(frame(3, new Ball(0, 29.5, 30.0)));  // player 2 gets the ball   -> EVENT
        frames.add(frame(4, new Ball(0, 60.0, 60.0)));  // loose ball               -> EVENT (new possessor: nobody)
        frames.add(frame(5, null));                     // no ball (nobody -> nobody) -> no event
        frames.add(frame(6, new Ball(0, 0.0, 0.0)));    // player 128 gets it again -> EVENT
        frames.add(frame(7, null));                    // ball disappears          -> EVENT

        List<PossessionChangeEvent> received = new ArrayList<>();
        PossessionObserver fakeObserver = received::add;

        AnalyticsService service = new AnalyticsService();
        service.addPossessionObserver(fakeObserver);

        // ACT (confirmationSeconds = 0.0 reproduces immediate single-frame switching)
        Map<Integer, Double> possession = service.calculatePossessionTimePerPlayer(frames, 2.0, 0.0);
        assertEquals(Map.of(128, 1.0, 2, 0.5), possession);
        assertEquals(Map.of(1, 1.0, 2, 0.5), service.calculatePossessionTimePerTeam(frames, 2.0, 0.0));

        assertEquals(List.of(
                new PossessionChangeEvent(1, 0.5, null, 128, 1),
                new PossessionChangeEvent(3, 1.5, 128, 2, 2),
                new PossessionChangeEvent(4, 2.0, 2, null, null),
                new PossessionChangeEvent(6, 3.0, null, 128, 1),
                new PossessionChangeEvent(7, 3.5, 128, null, null)), received);
    }

    @Test
    public void shouldNotNotifyWhileTheSamePlayerKeepsTheBall() {
        // The ball stays with player 128 in all five frames, so only the first acquisition is reported.
        List<FrameData> frames = new ArrayList<>();
        for (int id = 1; id <= 5; id++) {
            frames.add(frame(id, new Ball(0, 0.0, 0.0)));
        }

        List<PossessionChangeEvent> received = new ArrayList<>();
        AnalyticsService service = new AnalyticsService();
        service.addPossessionObserver(received::add);

        service.calculatePossessionTimePerPlayer(frames);

        assertEquals(1, received.size());
    }

    @Test
    public void shouldStopNotifyingAfterTheObserverIsRemoved() {
        List<FrameData> frames = new ArrayList<>();
        frames.add(frame(1, new Ball(0, 0.0, 0.0)));
        frames.add(frame(2, new Ball(0, 29.5, 30.0)));

        List<PossessionChangeEvent> received = new ArrayList<>();
        PossessionObserver fakeObserver = received::add;

        AnalyticsService service = new AnalyticsService();
        service.addPossessionObserver(fakeObserver);
        service.removePossessionObserver(fakeObserver);

        service.calculatePossessionTimePerPlayer(frames);

        assertTrue(received.isEmpty());
    }

    @Test
    public void shouldKeepPlayerIdsWhenPossessionTimeIsGroupedByTeam() {
        FrameData first = frame(1, new Ball(0, 0.0, 0.0));
        FrameData second = frame(2, new Ball(0, 20.0, 20.0));
        second.addEntity(new Player(129, 20.0, 20.0, 1));

        PossessionStrategy strategy = PossessionStrategy.perTeam();
        List<PossessionChangeEvent> received = new ArrayList<>();
        strategy.addObserver(received::add);

        assertEquals(Map.of(1, 0.5), strategy.calculate(List.of(first, second), MetricParams.forPossession(2.0, 0.0)));
        assertEquals(List.of(
                new PossessionChangeEvent(1, 0.5, null, 128, 1),
                new PossessionChangeEvent(2, 1.0, 128, 129, 1)), received);
    }

    @Test
    public void shouldKeepAcceptingCustomPlayerPossessionStrategies() {
        Map<Integer, Double> expected = Map.of(5, 2.0);
        MetricCalculationStrategy<Map<Integer, Double>> customStrategy = (frames, params) -> expected;
        AnalyticsService service = new AnalyticsService(
                new DistanceSpeedStrategy(), customStrategy, PossessionStrategy.perTeam(), new HeatmapStrategy());

        assertEquals(expected, service.calculatePossessionTimePerPlayer(List.of()));
        List<PossessionChangeEvent> received = new ArrayList<>();
        assertThrows(UnsupportedOperationException.class,
                () -> service.calculatePossessionTimePerPlayer(List.of(), 2.0, received::add));
        assertTrue(received.isEmpty());
    }

    @Test
    public void shouldNotSkipASubclassOverrideWhenAnObserverIsPassed() {
        Map<Integer, Double> expected = Map.of(999, 42.0);
        PossessionStrategy subclass = new PossessionStrategy(Player::getId) {
            @Override
            public Map<Integer, Double> calculate(List<FrameData> frames, MetricParams params) {
                return expected;
            }
        };
        AnalyticsService service = new AnalyticsService(
                new DistanceSpeedStrategy(), subclass, PossessionStrategy.perTeam(), new HeatmapStrategy());
        List<FrameData> frames = List.of(frame(1, new Ball(0, 0.0, 0.0)));
        List<PossessionChangeEvent> received = new ArrayList<>();

        assertEquals(expected, service.calculatePossessionTimePerPlayer(frames));
        assertThrows(UnsupportedOperationException.class,
                () -> service.calculatePossessionTimePerPlayer(frames, 2.0, received::add));
        assertTrue(received.isEmpty());
    }

    @Test
    public void shouldDeliverOnceWhenTheLocalObserverIsAlsoSubscribed() {
        List<FrameData> frames = List.of(
                frame(1, new Ball(0, 0.0, 0.0)),
                frame(2, new Ball(0, 29.5, 30.0)));
        AnalyticsService service = new AnalyticsService();
        PossessionTimelineObserver subscribed = new PossessionTimelineObserver();
        PossessionTimelineObserver other = new PossessionTimelineObserver();
        service.addPossessionObserver(subscribed);
        service.addPossessionObserver(other);

        service.calculatePossessionTimePerPlayer(frames, 2.0, 0.0, subscribed);

        assertEquals(2, subscribed.getEvents().size());
        assertEquals(subscribed.getEvents(), other.getEvents());
        // The subscription is still there for calculations without a local observer.
        service.calculatePossessionTimePerPlayer(frames, 2.0, 0.0);
        assertEquals(4, subscribed.getEvents().size());
    }

    @Test
    public void shouldDeliverOnceWhenTheObserverUnsubscribesDuringTheDelivery() {
        List<FrameData> frames = List.of(
                frame(1, new Ball(0, 0.0, 0.0)),
                frame(2, new Ball(0, 29.5, 30.0)));
        AnalyticsService service = new AnalyticsService();
        List<Integer> deliveredFrames = new ArrayList<>();
        PossessionObserver leaving = new PossessionObserver() {
            @Override
            public void onPossessionChange(PossessionChangeEvent event) {
                deliveredFrames.add(event.frameId());
                service.removePossessionObserver(this);
            }
        };
        service.addPossessionObserver(leaving);

        service.calculatePossessionTimePerPlayer(frames, 2.0, 0.0, leaving);

        // Once per event: the first through the subscription, the second as the local observer.
        assertEquals(List.of(1, 2), deliveredFrames);
    }
}
