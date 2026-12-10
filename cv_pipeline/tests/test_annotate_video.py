"""Tests for the annotated video (TA-128), on synthetic data and without models."""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

import annotate_video as av
import possession_timeline as pt
from camera_motion import CameraCalibration, Lens
from keyframes import sha256_file

# 10 pixels per metre, no lens distortion.
MATRIX = np.diag([0.1, 0.1, 1.0])


def calibration(frames: int, missing: tuple[int, ...] = ()) -> CameraCalibration:
    return CameraCalibration(
        Lens(1280, 720),
        {i: None if i in missing else MATRIX for i in range(1, frames + 1)},
    )


def ball(x: float, y: float) -> dict:
    return {"id": 0, "type": "ball", "team_id": None, "x": x, "y": y}


def player(identity: int, team: int, x: float, y: float) -> dict:
    return {"id": identity, "type": "player", "team_id": team, "x": x, "y": y}


def blank() -> np.ndarray:
    return np.zeros((720, 1280, 3), dtype=np.uint8)


def has_colour(image: np.ndarray, colour, below: int = 150) -> bool:
    """Look under the scoreboard, which always shows both team colours."""
    return bool((image[below:] == colour).all(axis=2).any())


class ProjectionTest(unittest.TestCase):
    def test_metres_become_pixels_of_the_frame(self):
        self.assertEqual(av.to_pixels(calibration(1), 1, [(20, 30)]), [(200, 300)])

    def test_uncalibrated_frame_and_out_of_image_points_have_no_pixel(self):
        self.assertEqual(av.to_pixels(calibration(1, missing=(1,)), 1, [(20, 30)]), [None])
        self.assertEqual(av.to_pixels(calibration(1), 1, [(500, 30)]), [None])


class TrailTest(unittest.TestCase):
    def test_gaps_are_not_bridged_and_colour_follows_the_holder(self):
        frames = {
            1: [ball(20, 30)],
            2: [ball(21, 30)],
            3: [],
            4: [ball(23, 30)],
            5: [ball(24, 30)],
        }
        possession = {i: pt.Possession(0, 0, 1 if i < 4 else 2) for i in frames}
        segments = av.trail_segments(frames, possession, calibration(5), 5, 10)
        self.assertEqual(
            [(start, end, team) for start, end, team, _ in segments],
            [((200, 300), (210, 300), 1), ((230, 300), (240, 300), 2)],
        )


class AnnotateFrameTest(unittest.TestCase):
    def draw(self, entities, possession, missing=()):
        return av.annotate_frame(
            blank(), 1, {1: entities}, {1: possession}, calibration(1, missing), 10
        )

    def test_player_and_ball_use_the_team_colour(self):
        image = self.draw([player(7, 2, 60, 40), ball(40, 40)], pt.Possession(0, 1.0, 2))
        self.assertTrue(has_colour(image, av.TEAM_COLOURS[2]))
        self.assertFalse(has_colour(image, av.TEAM_COLOURS[1]))

    def test_uncalibrated_frame_draws_only_the_panel(self):
        image = self.draw(
            [player(7, 2, 60, 40), ball(40, 40)], pt.Possession(0, 1.0, 2), missing=(1,)
        )
        self.assertEqual(int(image[220:].max()), 0)

    def test_frame_without_ball_draws_no_ball(self):
        image = self.draw([], pt.Possession(0, 0, None))
        self.assertEqual(int(image[220:].max()), 0)


class PercentageTest(unittest.TestCase):
    def test_no_attributed_time_shows_no_number(self):
        self.assertEqual(av.percentages(pt.Possession(0, 0, None)), ("--", "--"))

    def test_shares_add_up_to_a_hundred(self):
        self.assertEqual(av.percentages(pt.Possession(2.232, 8.068, 2)), ("21,7%", "78,3%"))


class CalibrationChoiceTest(unittest.TestCase):
    def test_rejects_a_calibration_from_another_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp)
            (run / "work").mkdir()
            file = run / "camera_calibration.json"
            file.write_text("{}", encoding="utf-8")
            meta = run / "work" / "checkpoint_meta.json"
            meta.write_text(json.dumps({"calibration_sha256": sha256_file(file)}))
            self.assertEqual(av.find_calibration(run, file), file)
            meta.write_text(json.dumps({"calibration_sha256": "0" * 64}))
            with self.assertRaisesRegex(ValueError, "not the calibration"):
                av.find_calibration(run, file)


class RenderTest(unittest.TestCase):
    def test_writes_only_the_requested_frames_and_stills(self):
        frames = {i: [ball(40, 40)] for i in range(1, 6)}
        possession = {i: pt.Possession(0, 0, None) for i in frames}
        video = mock.MagicMock()
        video.__enter__.return_value = iter((i, blank()) for i in frames)
        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch.object(av, "open_frames", return_value=video),
        ):
            output = Path(tmp) / "out.mp4"
            written = av.render(
                Path(tmp) / "in.mp4",
                frames,
                possession,
                calibration(5),
                output,
                frame_rate=30,
                first=2,
                last=4,
                stills=[3],
            )
            self.assertEqual(written, 3)
            self.assertGreater(output.stat().st_size, 0)
            self.assertTrue((Path(tmp) / "out_quadro_000003.jpg").is_file())


def _core_classpath() -> str | None:
    if not (shutil.which("java") and shutil.which("mvn")):
        return None
    return pt.build_core_classpath()


class JavaCorePossessionTest(unittest.TestCase):
    """Runs the real Java Core; skipped where Java or Maven is missing."""

    @classmethod
    def setUpClass(cls):
        try:
            cls.classpath = _core_classpath()
        except RuntimeError as error:
            raise unittest.SkipTest(f"java_core could not be built: {error}") from error
        if cls.classpath is None:
            raise unittest.SkipTest("Java and Maven are required")

    def test_confirmation_time_comes_from_the_core(self):
        # Player of team 1 on the ball for 1 s at 10 fps, then an opponent for 0.2 s,
        # shorter than the 0.3 s the core needs to confirm a change. The core credits
        # the interval that ends on the first opponent frame to team 1 and then stops.
        frames = []
        for i in range(1, 14):
            x = 10 if i <= 10 else 30
            frames.append(
                {
                    "frame_id": i,
                    "timestamp": i / 10,
                    "entities": [ball(x, 10), player(1, 1, 10, 10), player(2, 2, 30, 10)],
                }
            )
        document = {
            "match_info": {
                "video_name": "x.mp4",
                "frame_rate": 10,
                "resolution": {"width": 1280, "height": 720},
            },
            "frames": frames,
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "tracking.json"
            path.write_text(json.dumps(document), encoding="utf-8")
            timeline = pt.possession_timeline(path, self.classpath)

        self.assertIsNone(timeline[3].holder_team)
        self.assertEqual(timeline[3].team_1_seconds, 0.0)
        self.assertEqual(timeline[4].holder_team, 1)
        self.assertAlmostEqual(timeline[4].team_1_seconds, 0.3)
        self.assertEqual(timeline[13].holder_team, 1)
        self.assertAlmostEqual(timeline[13].team_1_seconds, 1.0)
        self.assertEqual(timeline[13].team_2_seconds, 0.0)


if __name__ == "__main__":
    unittest.main()
