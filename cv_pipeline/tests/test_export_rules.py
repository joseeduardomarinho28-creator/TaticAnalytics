import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

import numpy as np

from calibration import CalibrationResult
from export_rules import (
    ID_RANGE_FULL,
    OUTSIDE_FIELD,
    PLAYER_LIMIT,
    SPEED_JUMP,
    UNCONFIRMED_START,
    apply_export_rules,
)
from exporter import EntityObservation, export_tracking_json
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


def exported_x(frames):
    return [frame.entities[0].x_metres if frame.entities else None for frame in frames]


class ExportRulesTest(unittest.TestCase):
    def apply(self, frames, **kwargs):
        return apply_export_rules(frames, frame_rate=FPS, **kwargs)

    def validate(self, frames):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "tracking.json"
            export_tracking_json(
                output_path=output,
                video_name="clip.mp4",
                frame_rate=FPS,
                resolution=(1920, 1080),
                frames=[frame.to_frame_observation() for frame in frames],
            )
            return validate_file(output)

    def test_jumps_and_excess_players_pass_the_validator(self):
        frames = []
        confidence = {}
        for index in range(1, 7):
            entities = [player(2000 + n, 2.0 + n * 3, 20.0) for n in range(25)]
            entities.append(EntityObservation(5, "ball", None, 50.0, 30.0))
            entities.append(EntityObservation(2000, "referee", None, 40.0, 40.0))
            if index == 3:
                entities[0] = player(2000, 90.0, 60.0)
                entities[-2] = EntityObservation(9, "ball", None, 90.0, 5.0)
                entities[-1] = EntityObservation(2000, "referee", None, 5.0, 5.0)
            confidence.update({(index, 2000 + n): 0.9 - n * 0.01 for n in range(25)})
            frames.append(FrameResult(index, RELIABLE, tuple(entities)))

        results, report = self.apply(frames, player_confidence=confidence)

        validation = self.validate(results)
        self.assertEqual([], validation.errors)
        self.assertEqual(MAX_PLAYERS_PER_FRAME, validation.metrics["maximum_players_per_frame"])
        self.assertEqual({"player": 1, "ball": 1, "referee": 1}, dict(report.omitted[SPEED_JUMP]))
        # Frame 3 loses one player to the jump, so it only exceeds the limit by two.
        self.assertEqual(5 * 3 + 2, report.count(PLAYER_LIMIT))
        self.assertEqual(report.total_omitted, sum(len(f.discarded) for f in results))
        self.assertIn(Discard(2000, SPEED_JUMP), results[2].discarded)
        # The lowest confidence ones go, and a continuous player keeps one id.
        self.assertNotIn(2024, report.player_ids)
        self.assertEqual(1, report.player_ids[2000])
        for result in results[:2] + results[3:]:
            self.assertEqual(1, result.entities[0].tracker_id)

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

    def test_player_ids_stop_below_the_referee_range_without_recycling(self):
        frames = sequence(*([player(5000 + n, 10.0)] for n in range(1001)), [player(5000, 10.0)])

        results, report = self.apply(frames)

        self.assertEqual(999, max(report.player_ids.values()))
        self.assertEqual(2, report.count(ID_RANGE_FULL))
        self.assertEqual(1, results[-1].entities[0].tracker_id)

    def test_rejects_ambiguous_input(self):
        crowd = [player(n, n * 3.0) for n in range(1, 24)]
        balls = [EntityObservation(i, "ball", None, 5.0, 5.0) for i in (1, 2)]
        cases = {
            "confidence": sequence(crowd),
            "duplicated": sequence(balls),
            "increasing": [FrameResult(2, RELIABLE), FrameResult(1, RELIABLE)],
        }
        for message, frames in cases.items():
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                self.apply(frames)


if __name__ == "__main__":
    unittest.main()
