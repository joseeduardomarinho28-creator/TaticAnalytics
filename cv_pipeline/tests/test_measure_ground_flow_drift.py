"""Unit tests for cv_pipeline/scripts/measure_ground_flow_drift.py (TA-217)."""

from __future__ import annotations

import sys
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import measure_ground_flow_drift as drift

from camera_motion import Features, Keyframe, project
from config import CameraMotionConfig
from video_io import FrameMask

SIZE = (640, 360)
BASE = np.diag([105 / 640, 68 / 360, 1.0])
STEP = np.array([[1, 0, 2], [0, 1, 1], [0, 0, 1.0]])  # pixels of frame i -> frame i+1
PIXELS = np.array([[100, 80], [500, 80], [500, 280], [100, 280], [300, 180]], dtype=float)


def _keyframe(index: int, click_shift: float = 0.0) -> Keyframe:
    matrix = BASE @ np.linalg.inv(np.linalg.matrix_power(STEP, index - 1))
    metres = project(matrix, PIXELS) + np.array([click_shift, 0])
    return Keyframe(
        index,
        matrix,
        Features(np.empty((0, 2)), None),
        PIXELS,
        metres,
        np.ones(len(PIXELS), dtype=bool),
    )


def _frames() -> list[np.ndarray]:
    rng = np.random.default_rng(42)
    image = rng.integers(10, 60, (360, 640, 3), dtype=np.uint8)
    image[:, :, 1] = rng.integers(100, 200, (360, 640), dtype=np.uint8)
    return [
        cv2.warpPerspective(
            image, np.linalg.matrix_power(STEP, i), SIZE, borderMode=cv2.BORDER_WRAP
        )
        for i in range(7)
    ]


class LeaveOneOutTest(unittest.TestCase):
    def run_fold(self, middle: Keyframe, limit: int = 150) -> dict:
        frames = _frames()

        @contextmanager
        def fake_open(_path):
            yield iter(enumerate(frames, start=1))

        config = CameraMotionConfig(
            lens_k1=0, propagation_method="ground_flow", max_single_source_frames=limit
        )
        keyframes = [_keyframe(1), middle, _keyframe(7)]
        with patch.object(drift, "open_frames", fake_open):
            return drift.leave_one_out("x", SIZE, FrameMask(), config, keyframes, 1)

    def test_known_motion_has_almost_no_drift(self):
        row = self.run_fold(_keyframe(4))
        self.assertEqual((row["frame_index"], row["lost_edges"]), (4, 0))
        for name in ("from_previous", "from_next", "blended"):
            self.assertLess(row[name]["max_metres"], 0.1)
        self.assertTrue(row["from_previous"]["within_limit"])

    def test_wrong_click_in_removed_keyframe_shows_up_and_does_not_leak(self):
        row = self.run_fold(_keyframe(4, click_shift=3.0))
        for name in ("from_previous", "from_next", "blended"):
            self.assertAlmostEqual(row[name]["median_metres"], 3.0, delta=0.1)

    def test_distance_beyond_the_pipeline_limit_is_measured_but_flagged(self):
        row = self.run_fold(_keyframe(4), limit=2)
        self.assertIsNotNone(row["blended"])
        self.assertFalse(row["from_previous"]["within_limit"])
        self.assertFalse(row["from_next"]["within_limit"])

    def test_lost_step_drops_only_the_side_that_crosses_it(self):
        real, calls = drift.track_edge, []

        def lose_second_step(*args):
            calls.append(args)
            return drift.empty_edge("perdido") if len(calls) == 2 else real(*args)

        with patch.object(drift, "track_edge", lose_second_step):
            row = self.run_fold(_keyframe(4))
        self.assertEqual(row["lost_edges"], 1)
        self.assertIsNone(row["from_previous"])
        self.assertIsNone(row["blended"])
        self.assertLess(row["from_next"]["max_metres"], 0.1)

    def test_removed_keyframe_still_sets_the_mask_of_the_following_steps(self):
        real, masks = drift.track_edge, []

        def record(estimator, previous, current, approximate):
            masks.append(approximate)
            return real(estimator, previous, current, approximate)

        middle = _keyframe(4)
        with patch.object(drift, "track_edge", record):
            self.run_fold(middle)
        self.assertEqual(len(masks), 6)
        self.assertFalse(any(mask is middle.matrix for mask in masks[:3]))
        self.assertIs(masks[3], middle.matrix)

    def test_render_marks_missing_measurements(self):
        row = self.run_fold(_keyframe(4)) | {"blended": None, "from_next": None}
        self.assertIn("| - | - | 0 |", drift.render_markdown([row]))


if __name__ == "__main__":
    unittest.main()
