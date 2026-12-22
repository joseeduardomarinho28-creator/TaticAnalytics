import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

import numpy as np

import export_rules
from calibration import CalibrationResult
from config import ConfigError, PipelineConfig
from export_rules import (
    MAX_PLAYER_ID,
    OUTSIDE_FIELD,
    PLAYER_LIMIT,
    SHORT_TRAIL,
    SPEED_JUMP,
    STATIONARY_BALL,
    UNCONFIRMED_START,
    PlayerIdRangeError,
    apply_export_rules,
)
from exporter import (
    EXPORT_REFEREE_ID_BASE,
    EntityObservation,
    ExportContractError,
    export_tracking_json,
)
from models import Discard, FrameResult
from validate_output import MAX_PLAYERS_PER_FRAME, validate_file

FPS = 30
RELIABLE = CalibrationResult(np.eye(3), (), (0.0,) * 8, (True,) * 8, 1.0)


def player(tracker_id, x, y=10.0):
    return EntityObservation(tracker_id, "player", 1, x, y)


def sequence(*frames):
    return [FrameResult(i, RELIABLE, tuple(f)) for i, f in enumerate(frames, start=1)]


def trail(*xs):
    """One player per frame at the given x; None means not detected."""
    return sequence(*([] if x is None else [player(7, x)] for x in xs))


def ball(x):
    return EntityObservation(3, "ball", None, x, 30.0)


def referee(tracker_id, x):
    return EntityObservation(tracker_id, "referee", None, x, 40.0)


def exported_x(frames):
    return [frame.entities[0].x_metres if frame.entities else None for frame in frames]


class ExportRulesTest(unittest.TestCase):
    def apply(self, frames, **kwargs):
        kwargs.setdefault("min_player_trail_frames", 1)
        kwargs.setdefault("frame_rate", FPS)
        return apply_export_rules(frames, **kwargs)

    def test_stationary_ball_with_people_far_away_is_omitted(self):
        distant = player(7, 30, 30)
        frames = sequence(*([[ball(10), distant]] * (6 * FPS)))
        baseline, baseline_report = self.apply(frames)
        self.assertEqual(
            (baseline, baseline_report), self.apply(frames, stationary_ball_min_seconds=0)
        )
        self.assertTrue(all(ball(10) in frame.entities for frame in baseline))
        filtered, report = self.apply(frames, stationary_ball_min_seconds=6)
        self.assertEqual(6 * FPS, report.count(STATIONARY_BALL))
        self.assertEqual(
            [tuple(e for e in frame.entities if e.entity_type == "player") for frame in baseline],
            [frame.entities for frame in filtered],
        )
        self.assertEqual([], self.validate(filtered).errors)

    def test_stationary_ball_at_restart_is_preserved(self):
        taker = EntityObservation(7, "player", None, 12, 30)
        distant = player(8, 30, 30)
        frames = sequence(*([[ball(10), taker, distant]] * 6))
        baseline, _ = self.apply(frames, frame_rate=1, require_player_teams=True)
        filtered, report = self.apply(
            frames, frame_rate=1, require_player_teams=True, stationary_ball_min_seconds=6
        )
        self.assertEqual(0, report.count(STATIONARY_BALL))
        self.assertEqual(baseline, filtered)

    def test_stationary_ball_at_restart_depends_on_taker_distance_known_limitation(self):
        for distance, kept in ((5.0, 0), (2.5, 8 * FPS)):
            with self.subTest(distance=distance):
                frames = sequence(*([[ball(10), player(7, 10 + distance, 30)]] * (8 * FPS)))
                filtered, report = self.apply(frames, stationary_ball_min_seconds=6)
                self.assertEqual(kept, sum(ball(10) in frame.entities for frame in filtered))
                self.assertEqual(8 * FPS - kept, report.count(STATIONARY_BALL))

    def test_stationary_ball_without_detected_people_is_preserved(self):
        frames = sequence(*([[ball(10)]] * (6 * FPS)))
        self.assert_stationary_filter_preserves(frames)

    def test_five_seconds_of_stationary_ball_do_not_reach_six_intervals(self):
        frames = sequence(*([[ball(10), player(7, 30, 30)]] * (5 * FPS)))
        self.assert_stationary_filter_preserves(frames)

    def test_stationary_ball_positions_more_than_half_a_metre_apart_count_separately(self):
        distant = player(7, 30, 30)
        frames = sequence(
            *([[ball(10), distant]] * (3 * FPS)),
            *([[ball(10.6), distant]] * (3 * FPS)),
        )
        self.assert_stationary_filter_preserves(frames)

    def assert_stationary_filter_preserves(self, frames):
        baseline, _ = self.apply(frames)
        filtered, report = self.apply(frames, stationary_ball_min_seconds=6)
        self.assertEqual(0, report.count(STATIONARY_BALL))
        self.assertEqual(baseline, filtered)

    def test_invalid_stationary_ball_thresholds(self):
        invalid = (
            -1,
            1,
            True,
            False,
            6.0,
            6.5,
            "6",
            None,
            float("nan"),
            float("inf"),
            float("-inf"),
            [6],
        )
        for value in invalid:
            with self.subTest(value=value), self.assertRaises(ConfigError):
                PipelineConfig.from_mapping({"export": {"stationary_ball_min_seconds": value}})

    def validate(self, frames, **limits):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "tracking.json"
            export_tracking_json(
                output_path=output,
                video_name="clip.mp4",
                frame_rate=FPS,
                resolution=(1920, 1080),
                frames=[frame.to_frame_observation() for frame in frames],
                **limits,
            )
            return validate_file(output, **limits)

    def test_jumps_and_excess_players_pass_the_validator(self):
        frames = []
        confidence = {}
        for index in range(1, 7):
            entities = [player(2000 + n, 2.0 + n * 3, 20.0) for n in range(25)]
            entities.append(EntityObservation(5, "ball", None, 50.0, 30.0))
            entities.append(referee(3000, 40.0))
            if index == 3:
                entities[0] = player(2000, 90.0, 60.0)
                entities[-2] = EntityObservation(9, "ball", None, 90.0, 5.0)
                entities[-1] = EntityObservation(3000, "referee", None, 5.0, 5.0)
            confidence.update({(index, 2000 + n): 0.9 - n * 0.01 for n in range(25)})
            frames.append(FrameResult(index, RELIABLE, tuple(entities)))

        results, report = self.apply(frames, player_confidence=confidence)

        validation = self.validate(results)
        self.assertEqual([], validation.errors)
        self.assertEqual(MAX_PLAYERS_PER_FRAME, validation.metrics["maximum_players_per_frame"])
        # The ball also loses the frame after its jump, compared with the wrong detection.
        self.assertEqual({"player": 1, "ball": 2, "referee": 1}, dict(report.omitted[SPEED_JUMP]))
        # Frame 3 loses one player to the jump, so it only exceeds the limit by two.
        self.assertEqual(5 * 3 + 2, report.count(PLAYER_LIMIT))
        self.assertEqual(report.total_omitted, sum(len(f.discarded) for f in results))
        self.assertIn(Discard(2000, SPEED_JUMP, "player"), results[2].discarded)
        # The lowest confidence ones go, and a continuous player keeps one id.
        self.assertNotIn(2024, report.player_ids)
        self.assertEqual(1, report.player_ids[2000])
        self.assertEqual({3000: EXPORT_REFEREE_ID_BASE}, dict(report.referee_ids))
        for result in results[:2] + results[3:]:
            self.assertEqual(1, result.entities[0].tracker_id)
            self.assertEqual(0, result.entities[-1].tracker_id)

    def test_one_jump_does_not_remove_the_rest_of_the_trail(self):
        results, report = self.apply(trail(10.0, 10.2, 60.0, 10.6, 10.8))

        self.assertEqual([10.0, 10.2, None, 10.6, 10.8], exported_x(results))
        self.assertEqual(1, report.total_omitted)

    def test_wrong_first_observation_is_the_one_omitted(self):
        results, report = self.apply(trail(60.0, 10.0, 10.2, 10.4))

        self.assertEqual([None, 10.0, 10.2, 10.4], exported_x(results))
        self.assertEqual(1, report.count(UNCONFIRMED_START))
        self.assertEqual(1, report.total_omitted)

    def test_wrong_second_observation_keeps_the_first(self):
        results, _ = self.apply(trail(10.0, 60.0, 10.4))

        self.assertEqual([10.0, None, 10.4], exported_x(results))

    def test_unconfirmed_trails_keep_the_first_observation(self):
        results, _ = self.apply(trail(10.0, 60.0))

        self.assertEqual([10.0, None], exported_x(results))

    def test_reused_id_after_a_gap_uses_the_elapsed_time(self):
        # 40 km/h at 30 fps is about 0.37 m per frame.
        results, _ = self.apply(trail(10.0, 10.1, *[None] * 28, 20.0))
        self.assertEqual(20.0, exported_x(results)[-1])
        self.assertEqual(1, results[-1].entities[0].tracker_id)

        results, report = self.apply(trail(10.0, 10.1, None, 20.0))
        self.assertIsNone(exported_x(results)[-1])
        self.assertEqual(1, report.count(SPEED_JUMP))

    def test_speed_is_measured_on_exported_coordinates(self):
        # Both clamp to x=0, so the exported movement is zero.
        results, report = self.apply(trail(-0.9, 0.0))
        self.assertEqual(0, report.total_omitted)
        self.assertEqual([], self.validate(results).errors)

        results, report = self.apply(trail(10.0, 500.0, 10.2))
        self.assertEqual([10.0, None, 10.2], exported_x(results))
        self.assertEqual(1, report.count(OUTSIDE_FIELD))

    def test_unreliable_frames_come_out_empty_and_still_count_as_time(self):
        frames = trail(10.0, 80.0, 10.5)
        frames[1] = FrameResult(2, None, frames[1].entities)

        results, report = self.apply(frames)

        self.assertEqual([10.0, None, 10.5], exported_x(results))
        self.assertEqual(0, report.total_omitted)

    def test_ball_limit_is_100_kmh(self):
        # At 30 fps, 0.91 m per frame is 98.3 km/h and 0.94 m is 101.5 km/h.
        for step, kept in ((0.91, True), (0.94, False)):
            with self.subTest(step=step):
                results, report = self.apply(sequence([ball(10.0)], [ball(10.0 + step)]))

                self.assertEqual(kept, bool(results[1].entities))
                self.assertEqual(0 if kept else 1, report.count(SPEED_JUMP))
                self.assertEqual([], self.validate(results).errors)

    def test_players_and_referees_stay_at_40_kmh(self):
        # 0.4 m per frame is 43.2 km/h.
        for make in (player, referee):
            with self.subTest(make=make.__name__):
                results, report = self.apply(sequence([make(7, 10.0)], [make(7, 10.4)]))

                self.assertEqual((), results[1].entities)
                self.assertEqual(1, report.count(SPEED_JUMP))

    def test_ball_limit_is_configurable(self):
        frames = sequence([ball(10.0)], [ball(11.0)])  # 108 km/h

        results, report = self.apply(frames, max_ball_speed_kmh=130.0)

        self.assertEqual([10.0, 11.0], exported_x(results))
        self.assertEqual(130.0, report.max_ball_speed_kmh)
        with self.assertRaisesRegex(ExportContractError, "108.00 km/h"):
            self.validate(results)
        self.assertEqual([], self.validate(results, max_ball_speed_kmh=130.0).errors)

    def test_ball_is_compared_only_with_the_previous_frame(self):
        # 120 km/h flight, then the ball rests at the receiver.
        flight = [10.0 + 1.0 * n for n in range(1, 21)]
        frames = sequence(*([ball(x)] for x in [10.0, *flight, *[flight[-1]] * 10]))

        results, report = self.apply(frames)

        # The flight is omitted and the resting ball is back at once.
        self.assertEqual([10.0, *[None] * 20, *[flight[-1]] * 10], exported_x(results))
        self.assertEqual(20, report.count(SPEED_JUMP))
        self.assertEqual([], self.validate(results).errors)

    def test_ball_after_a_frame_without_it_is_accepted(self):
        results, _ = self.apply(sequence([ball(10.0)], [], [ball(60.0)]))

        self.assertEqual([10.0, None, 60.0], exported_x(results))

    def test_player_limit_omissions_are_never_a_reference(self):
        others = [player(n, n * 3.0, 40.0) for n in range(1, 23)]

        def run(xs, crowded):
            frames, confidence = [], {}
            for index, x in enumerate(xs, start=1):
                entities = [player(99, x), *(others if index in crowded else [])]
                confidence.update({(index, e.tracker_id): 0.9 for e in entities})
                confidence[index, 99] = 0.1
                frames.append(entities)
            results, _ = self.apply(sequence(*frames), player_confidence=confidence)
            self.assertEqual([], self.validate(results).errors)
            # Player 99 is the only one on y=10.
            return [
                next((e.x_metres for e in f.entities if e.y_metres == 10), None) for f in results
            ]

        self.assertEqual([10.0, None, 9.95, 9.60, 9.55], run([10.0, 10.37, 9.95, 9.60, 9.55], {2}))
        self.assertEqual(
            [None, None, 10.0, 10.1, 10.2], run([80.0, 80.1, 10.0, 10.1, 10.2], {1, 2})
        )
        # A position that never gets exported cannot confirm a start either.
        self.assertEqual([None, None, 10.0, 10.1], run([80.0, 80.1, 10.0, 10.1], {2}))

    def reasons_of(self, results, tracker_id):
        return [
            next((d.reason for d in f.discarded if d.track_id == tracker_id), None) for f in results
        ]

    def test_place_freed_by_a_jump_goes_to_a_consistent_player(self):
        frames, confidence = [], {}
        for index in range(1, 7):
            entities = [player(n, n * 3.0, 40.0) for n in range(1, 23)]
            if index in (3, 4):
                entities[0] = player(1, 90.0, 60.0)
            frames.append([*entities, player(99, 10.0)])
            confidence.update({(index, n): 0.9 for n in range(1, 23)})
            # Player 99 also outranks player 2 from frame 5 on.
            confidence[index, 99] = 0.1
            if index >= 5:
                confidence[index, 2] = 0.05

        results, report = self.apply(sequence(*frames), player_confidence=confidence)

        self.assertEqual([22] * 6, [len(f.entities) for f in results])
        self.assertEqual([PLAYER_LIMIT] * 2 + [None] * 4, self.reasons_of(results, 99))
        self.assertEqual({PLAYER_LIMIT, SPEED_JUMP}, set(report.omitted))
        self.assertEqual([], self.validate(results).errors)

    def test_out_by_the_limit_is_not_reported_as_unconfirmed_start(self):
        others = [player(n, n * 3.0, 40.0) for n in range(1, 23)]
        confidence = {(i, n): 0.9 for i in (1, 2) for n in range(1, 23)}
        confidence.update({(1, 99): 0.1, (2, 99): 0.1})
        extra = [player(99, 10.0)]
        frames = sequence([*others, *extra], [*others, *extra], extra, extra)

        results, report = self.apply(frames, player_confidence=confidence)

        self.assertEqual([PLAYER_LIMIT, PLAYER_LIMIT, None, None], self.reasons_of(results, 99))
        self.assertEqual({PLAYER_LIMIT: {"player": 2}}, dict(report.omitted))

    def test_start_that_only_the_limit_could_confirm_is_not_confirmed(self):
        # Confirming x=10 with frame 3 would put frame 3 out by the limit, so it cannot.
        others = [player(n, n * 3.0, 40.0) for n in range(1, 23)]
        confidence = {(3, n): 0.9 for n in range(1, 23)}
        confidence[3, 99] = 0.1
        frames = sequence([player(99, 90.0)], [player(99, 10.0)], [*others, player(99, 10.0)])

        results, _ = self.apply(frames, player_confidence=confidence)

        self.assertEqual([None, SPEED_JUMP, SPEED_JUMP], self.reasons_of(results, 99))

    def test_unrated_referee_turned_player_has_the_lowest_priority(self):
        others = [player(n, n * 3.0, 40.0) for n in range(1, 23)]
        frames = sequence(
            [player(50, 10.0)],
            [player(50, 10.0)],
            [*others, EntityObservation(50, "referee", None, 10.0, 10.0)],
        )
        confidence = {(3, n): 0.1 for n in range(1, 23)}

        results, _ = self.apply(frames, player_confidence=confidence)

        self.assertIn(Discard(50, PLAYER_LIMIT, "player"), results[2].discarded)
        for bad in (None, 1.5, float("nan")):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "player 50 needs"):
                self.apply(frames, player_confidence={**confidence, (3, 50): bad})

    def test_short_player_trails_get_no_id(self):
        frames = sequence(
            *([player(5, 10.0), *([player(8, 30.0)] if n < 2 else [])] for n in range(3)),
        )

        results, report = self.apply(frames, min_player_trail_frames=3)

        self.assertEqual({5: 1}, dict(report.player_ids))
        self.assertEqual(2, report.count(SHORT_TRAIL))
        self.assertIn(Discard(8, SHORT_TRAIL, "player"), results[0].discarded)

    def test_default_short_trail_threshold_is_the_configured_one(self):
        for length, exported in ((14, 0), (15, 15)):
            results, _ = apply_export_rules(trail(*[10.0] * length), frame_rate=FPS)
            self.assertEqual(exported, sum(len(f.entities) for f in results))

    def test_exports_more_than_999_players_and_renumbers_referees_densely(self):
        # 1,050 distinct players exceed the old 999 limit; referees are renumbered densely
        # from EXPORT_REFEREE_ID_BASE (omitted referees spend no id, returning ones keep theirs).
        frames = sequence(
            *(
                [
                    player(5000 + n, 10.0),
                    *(
                        [referee(3000, 40.0), referee(9999, 500.0)]
                        if n == 0
                        else [referee(42, 45.0)]
                        if n == 500
                        else [referee(3000, 40.0)]
                        if n == 1049
                        else []
                    ),
                ]
                for n in range(1050)
            )
        )

        results, report = self.apply(frames)

        self.assertEqual(999_999, MAX_PLAYER_ID)
        self.assertEqual(1_000_000, EXPORT_REFEREE_ID_BASE)
        self.assertEqual(1050, len(report.player_ids))
        self.assertEqual(1, report.player_ids[5000])
        self.assertEqual(1050, report.player_ids[6049])
        self.assertEqual(
            {3000: 1_000_000, 42: 1_000_001},
            dict(report.referee_ids),
        )
        self.assertEqual(0, results[0].entities[1].tracker_id)
        self.assertEqual(1, results[500].entities[1].tracker_id)
        self.assertEqual(0, results[1049].entities[1].tracker_id)

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "tracking.json"
            export_tracking_json(
                output_path=output,
                video_name="full_match.mp4",
                frame_rate=FPS,
                resolution=(1920, 1080),
                frames=[frame.to_frame_observation() for frame in results],
            )
            validation = validate_file(output)
            self.assertEqual([], validation.errors)
            self.assertEqual(1050, validation.metrics["unique_player_ids"])
            self.assertEqual(2, validation.metrics["unique_referee_ids"])

    def test_running_out_of_player_ids_is_an_error(self):
        self.assertEqual(999_999, MAX_PLAYER_ID)
        with patch.object(export_rules, "MAX_PLAYER_ID", 3):
            frames = sequence(*([player(5000 + n, 10.0)] for n in range(3)), [player(5000, 10.0)])
            _, report = self.apply(frames)
            self.assertEqual(3, max(report.player_ids.values()))

            frames = sequence(*([player(5000 + n, 10.0)] for n in range(4)))
            with self.assertRaisesRegex(PlayerIdRangeError, "Frame 4: more than 3"):
                self.apply(frames)

    def test_track_type_is_the_majority_of_its_observations(self):
        frames = sequence(
            [player(7, 10.0), referee(9, 50.0)],
            [EntityObservation(7, "referee", None, 10.0, 10.0), referee(9, 50.0)],
            [player(7, 10.0), EntityObservation(9, "player", 2, 50.0, 40.0)],
        )

        results, report = self.apply(frames)

        for result in results:
            self.assertEqual(
                [("player", 1, 1), ("referee", 0, None)],
                [(e.entity_type, e.tracker_id, e.team_id) for e in result.entities],
            )
        self.assertEqual({7: 1}, dict(report.player_ids))
        self.assertEqual({9: EXPORT_REFEREE_ID_BASE}, dict(report.referee_ids))
        self.assertEqual(2, report.retyped)
        self.assertEqual([], self.validate(results).errors)

    def test_track_type_tie_is_a_player(self):
        results, _ = self.apply(sequence([referee(7, 10.0)], [player(7, 10.0, 40.0)]))

        self.assertEqual(["player", "player"], [f.entities[0].entity_type for f in results])
        self.assertEqual(1, results[0].entities[0].team_id)

    def test_second_ball_outside_the_field_is_dropped_like_in_the_exporter(self):
        results, report = self.apply(sequence([ball(500.0), ball(10.0)]))

        self.assertEqual([10.0], exported_x(results))
        self.assertEqual(1, report.count(OUTSIDE_FIELD))

    def test_rejects_invalid_input(self):
        crowd = [player(n, n * 3.0) for n in range(1, 24)]
        one = sequence([player(7, 10.0)])
        cases = [
            ("confidence", sequence(crowd), {}),
            (
                "confidence",
                sequence(crowd),
                {"player_confidence": {(1, n): True for n in range(1, 24)}},
            ),
            ("duplicated", sequence([ball(5.0), ball(6.0)]), {}),
            ("consecutive", [FrameResult(1, RELIABLE), FrameResult(5, RELIABLE)], {}),
            *(("tracker_id", sequence([player(bad, 10.0)]), {}) for bad in (0, -5, True, 1.5)),
            *(("frame_rate", one, {"frame_rate": bad}) for bad in (True, 0, float("nan"))),
            *(
                ("clamp_tolerance", one, {"clamp_tolerance_metres": bad})
                for bad in (float("nan"), -5.0, True)
            ),
            *(("min_player_trail", one, {"min_player_trail_frames": bad}) for bad in (0, True)),
            *(
                ("two_neighbour_jump_check", one, {"two_neighbour_jump_check": bad})
                for bad in (1, "yes", None)
            ),
            *(
                (
                    "two_neighbour_continuity_check",
                    one,
                    {"two_neighbour_jump_check": True, "two_neighbour_continuity_check": bad},
                )
                for bad in (1, "yes", None)
            ),
            ("requires", one, {"two_neighbour_continuity_check": True}),
        ]
        for message, frames, kwargs in cases:
            with self.subTest(message, **kwargs), self.assertRaisesRegex(ValueError, message):
                self.apply(frames, **kwargs)

    def test_two_neighbour_bad_first_frame_does_not_corrupt_track(self):
        frames = trail(50.0, 10.0, 10.1, 10.2)
        results, report = self.apply(frames, two_neighbour_jump_check=True)

        self.assertEqual([None, 10.0, 10.1, 10.2], exported_x(results))
        self.assertEqual(1, report.count(SPEED_JUMP))
        self.assertEqual(0, report.count(UNCONFIRMED_START))
        self.assertEqual([Discard(7, SPEED_JUMP, "player")], list(results[0].discarded))

    def test_two_neighbour_bad_last_frame_is_omitted(self):
        frames = trail(10.0, 10.1, 10.2, 50.0)
        results, report = self.apply(frames, two_neighbour_jump_check=True)

        self.assertEqual([10.0, 10.1, 10.2, None], exported_x(results))
        self.assertEqual(1, report.count(SPEED_JUMP))
        self.assertEqual([Discard(7, SPEED_JUMP, "player")], list(results[-1].discarded))

    def test_two_neighbour_consecutive_divergent_jumps_are_omitted(self):
        frames = trail(10.0, 10.1, 50.0, 90.0, 10.4, 10.5)
        results, report = self.apply(frames, two_neighbour_jump_check=True)

        self.assertEqual([10.0, 10.1, None, None, 10.4, 10.5], exported_x(results))
        self.assertEqual(2, report.count(SPEED_JUMP))

    def test_two_neighbour_consecutive_mutually_consistent_jumps_are_kept(self):
        frames = trail(10.0, 10.1, 50.0, 50.1, 10.4, 10.5)
        results, report = self.apply(frames, two_neighbour_jump_check=True)

        self.assertEqual([10.0, 10.1, 50.0, 50.1, 10.4, 10.5], exported_x(results))
        self.assertEqual(0, report.count(SPEED_JUMP))

    def test_two_neighbour_gap_edges_preserve_consistent_flanks_and_drop_lone_jump(self):
        flanks = trail(10.0, 10.1, None, None, 30.0, 30.1)
        flank_results, flank_report = self.apply(flanks, two_neighbour_jump_check=True)

        self.assertEqual([10.0, 10.1, None, None, 30.0, 30.1], exported_x(flank_results))
        self.assertEqual(0, flank_report.count(SPEED_JUMP))

        lone_jump = trail(10.0, 10.1, None, 50.0, None, 10.5, 10.6)
        jump_results, jump_report = self.apply(lone_jump, two_neighbour_jump_check=True)

        self.assertEqual([10.0, 10.1, None, None, None, 10.5, 10.6], exported_x(jump_results))
        self.assertEqual(1, jump_report.count(SPEED_JUMP))

    def test_two_neighbour_single_observation_is_kept(self):
        results, report = self.apply(trail(10.0), two_neighbour_jump_check=True)

        self.assertEqual([10.0], exported_x(results))
        self.assertEqual(0, report.count(SPEED_JUMP))

    def test_two_neighbour_cap_with_crossed_priorities_agrees_with_neighbour_check(self):
        # 21 stable players in frames 1 and 2 (20 in frames 3 and 4 so cap triggers on 1 & 2)
        # plus two extra players (ids 22, 23) with crossed priorities.
        stable_21 = [player(n, 2.0 + n * 2.0, 20.0) for n in range(1, 22)]
        stable_20 = stable_21[:-1]
        track_a = [10.0, 10.1, 50.0, 50.1]
        track_b = [15.0, 15.1, 55.0, 55.1]
        frames = sequence(
            [*stable_21, player(22, track_a[0], 30.0), player(23, track_b[0], 40.0)],
            [*stable_21, player(22, track_a[1], 30.0), player(23, track_b[1], 40.0)],
            [*stable_20, player(22, track_a[2], 30.0), player(23, track_b[2], 40.0)],
            [*stable_20, player(22, track_a[3], 30.0), player(23, track_b[3], 40.0)],
        )
        confidence = {(f, n): 0.9 for f in range(1, 5) for n in range(1, 22)}
        # Crossed priorities on frames 1-2: player 22 is lowest in frame 1, player 23 in frame 2.
        confidence.update(
            {
                (1, 22): 0.1,
                (1, 23): 0.5,
                (2, 22): 0.5,
                (2, 23): 0.1,
                (3, 22): 0.5,
                (3, 23): 0.5,
                (4, 22): 0.5,
                (4, 23): 0.5,
            }
        )

        results, report = self.apply(
            frames, player_confidence=confidence, two_neighbour_jump_check=True
        )

        for frame in results:
            self.assertLessEqual(len(frame.entities), MAX_PLAYERS_PER_FRAME)
        # Lowest-confidence points dropped by player_limit, never exported without neighbour check.
        self.assertIn(Discard(22, PLAYER_LIMIT, "player"), results[0].discarded)
        self.assertIn(Discard(23, PLAYER_LIMIT, "player"), results[1].discarded)
        # Orphaned points (10.1 in frame 2, 15.0 in frame 1) are dropped as speed_jump.
        self.assertIn(Discard(22, SPEED_JUMP, "player"), results[1].discarded)
        self.assertIn(Discard(23, SPEED_JUMP, "player"), results[0].discarded)
        p22_id = report.player_ids[22]
        p23_id = report.player_ids[23]
        self.assertEqual(
            [50.0, 50.1],
            [e.x_metres for f in results for e in f.entities if e.tracker_id == p22_id],
        )
        self.assertEqual(
            [55.0, 55.1],
            [e.x_metres for f in results for e in f.entities if e.tracker_id == p23_id],
        )

    def test_two_neighbour_cap_with_potential_cycle_terminates_deterministically(self):
        stable = [player(n, 2.0 + n * 2.0, 20.0) for n in range(1, 22)]
        track_a = [10.0, 10.1, 50.0, 50.1]
        track_b = [15.0, 15.1, 55.0, 55.1]
        raw_frames = [
            [*stable, player(22, xa, 30.0), player(23, xb, 40.0)]
            for xa, xb in zip(track_a, track_b, strict=True)
        ]
        confidence = {(f, n): 0.9 for f in range(1, 5) for n in range(1, 22)}
        confidence.update(
            {
                (1, 22): 0.1,
                (1, 23): 0.5,
                (2, 22): 0.5,
                (2, 23): 0.1,
                (3, 22): 0.1,
                (3, 23): 0.5,
                (4, 22): 0.5,
                (4, 23): 0.1,
            }
        )

        res1, rep1 = self.apply(
            sequence(*raw_frames), player_confidence=confidence, two_neighbour_jump_check=True
        )
        shuffled = [list(reversed(frame)) for frame in raw_frames]
        res2, rep2 = self.apply(
            sequence(*shuffled), player_confidence=confidence, two_neighbour_jump_check=True
        )

        def by_orig_id(results, report):
            inv = {new_id: orig_id for orig_id, new_id in report.player_ids.items()}
            return [{(inv[e.tracker_id], e.x_metres) for e in frame.entities} for frame in results]

        for frame in res1:
            self.assertLessEqual(len(frame.entities), MAX_PLAYERS_PER_FRAME)
        self.assertGreaterEqual(rep1.count(PLAYER_LIMIT), 2)
        self.assertEqual(by_orig_id(res1, rep1), by_orig_id(res2, rep2))

    def test_two_neighbour_preserves_ball_speed_behaviour(self):
        frames = sequence([ball(10.0)], [ball(50.0)], [ball(50.5)])
        baseline, base_report = self.apply(frames, two_neighbour_jump_check=False)
        opt_in, opt_report = self.apply(frames, two_neighbour_jump_check=True)

        self.assertEqual(exported_x(baseline), exported_x(opt_in))
        self.assertEqual(base_report.count(SPEED_JUMP), opt_report.count(SPEED_JUMP))

    def test_two_neighbour_reused_identity_across_gap(self):
        frames = trail(10.0, 10.1, None, None, None, 60.0, 60.1)
        results, report = self.apply(frames, two_neighbour_jump_check=True)

        self.assertEqual([10.0, 10.1, None, None, None, 60.0, 60.1], exported_x(results))
        self.assertEqual(0, report.count(SPEED_JUMP))

    def test_two_neighbour_uses_delta_per_interval(self):
        # 10 m over 30 frames at 30 fps = 36 km/h (<= 40 km/h): reachable across the gap.
        reachable_gap = [player(7, 10.0)]
        frames_ok = sequence(reachable_gap, *([] for _ in range(29)), [player(7, 20.0)])
        res_ok, rep_ok = self.apply(frames_ok, two_neighbour_jump_check=True)
        self.assertEqual(0, rep_ok.count(SPEED_JUMP))
        self.assertEqual(10.0, res_ok[0].entities[0].x_metres)
        self.assertEqual(20.0, res_ok[-1].entities[0].x_metres)

        # Same 10 m over 1 frame at 30 fps = 1080 km/h (> 40 km/h): both omitted.
        frames_bad = sequence([player(7, 10.0)], [player(7, 20.0)])
        res_bad, rep_bad = self.apply(frames_bad, two_neighbour_jump_check=True)
        self.assertEqual(2, rep_bad.count(SPEED_JUMP))
        self.assertEqual([None, None], exported_x(res_bad))

    def continuity(self, frames, **kwargs):
        return self.apply(
            frames,
            two_neighbour_jump_check=True,
            two_neighbour_continuity_check=True,
            **kwargs,
        )

    def test_continuity_drops_shifted_stretch_that_would_create_a_step(self):
        frames = trail(10.0, 10.1, 50.0, 50.1, 10.4, 10.5)
        plain, _ = self.apply(frames, two_neighbour_jump_check=True)
        results, report = self.continuity(frames)

        self.assertEqual([10.0, 10.1, 50.0, 50.1, 10.4, 10.5], exported_x(plain))
        self.assertEqual([10.0, 10.1, None, None, 10.4, 10.5], exported_x(results))
        self.assertEqual(2, report.count(SPEED_JUMP))

    def test_continuity_matches_plain_rule_when_nothing_creates_a_step(self):
        for xs in (
            (50.0, 10.0, 10.1, 10.2),
            (10.0, 10.1, 10.2, 50.0),
            (10.0, 10.1, 50.0, 90.0, 10.4, 10.5),
            (10.0, 10.1, None, 50.0, None, 10.5, 10.6),
            (10.0,),
        ):
            with self.subTest(xs=xs):
                plain, _ = self.apply(trail(*xs), two_neighbour_jump_check=True)
                refined, _ = self.continuity(trail(*xs))
                self.assertEqual(exported_x(plain), exported_x(refined))

    def test_continuity_drops_one_flank_across_unreachable_gap(self):
        results, report = self.continuity(trail(10.0, 10.1, None, None, 30.0, 30.1))

        self.assertEqual([10.0, 10.1, None, None, None, None], exported_x(results))
        self.assertEqual(2, report.count(SPEED_JUMP))

    def test_continuity_keeps_what_the_last_position_check_keeps(self):
        # The later stretch is longer, but the first one was exported first and stays.
        frames = trail(10.0, 10.1, 50.0, 50.1, 50.2, 50.3)
        baseline, _ = self.apply(frames)
        results, _ = self.continuity(frames)

        self.assertEqual([10.0, 10.1, None, None, None, None], exported_x(baseline))
        self.assertEqual(exported_x(baseline), exported_x(results))

    def test_continuity_leaves_a_smooth_trail_untouched(self):
        # 0.3 m per frame is 32.4 km/h at 30 fps, under the limit.
        step = 0.3  # 0.3 m per frame = 32.4 km/h at 30 fps
        frames = trail(10.0, 10.0 + step, 10.0 + 2 * step, 10.0 + 3 * step)
        plain, _ = self.apply(frames, two_neighbour_jump_check=True)
        results, report = self.continuity(frames)

        self.assertEqual(exported_x(plain), exported_x(results))
        self.assertEqual(0, report.count(SPEED_JUMP))

    def test_continuity_respects_player_cap_and_is_deterministic(self):
        stable = [player(n, 2.0 + n * 2.0, 20.0) for n in range(1, 22)]
        track_a = [10.0, 10.1, 50.0, 50.1, 10.4]
        raw = [[*stable, player(22, xa, 30.0), player(23, 60.0, 40.0)] for xa in track_a]
        confidence = {(f, n): 0.9 for f in range(1, 6) for n in range(1, 22)}
        confidence.update({(f, 22): 0.5 for f in range(1, 6)})
        confidence.update({(f, 23): 0.1 for f in range(1, 6)})

        res1, rep1 = self.continuity(sequence(*raw), player_confidence=confidence)
        res2, rep2 = self.continuity(
            sequence(*[list(reversed(f)) for f in raw]), player_confidence=confidence
        )

        for frame in res1:
            self.assertLessEqual(len(frame.entities), MAX_PLAYERS_PER_FRAME)
        self.assertEqual(rep1.count(PLAYER_LIMIT), rep2.count(PLAYER_LIMIT))
        self.assertEqual(len(res1), len(res2))
        self.assertEqual([], self.validate(res1).errors)

    def test_continuity_is_off_by_default(self):
        frames = trail(10.0, 10.1, 50.0, 50.1, 10.4, 10.5)
        default, default_report = self.apply(frames)
        explicit, explicit_report = self.apply(
            frames, two_neighbour_jump_check=False, two_neighbour_continuity_check=False
        )
        opt_in, _ = self.apply(frames, two_neighbour_jump_check=True)

        self.assertEqual(default, explicit)
        self.assertEqual(default_report, explicit_report)
        self.assertEqual([10.0, 10.1, None, None, 10.4, 10.5], exported_x(default))
        self.assertEqual([10.0, 10.1, 50.0, 50.1, 10.4, 10.5], exported_x(opt_in))


if __name__ == "__main__":
    unittest.main()
