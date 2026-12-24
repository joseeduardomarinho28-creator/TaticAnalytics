import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from audit_camera_pair import compare

from camera_motion import CameraCalibration, Lens


class CameraPairTest(unittest.TestCase):
    def test_full_coverage_can_hide_a_mirror(self):
        lens = Lens(105, 68, 0)
        normal = CameraCalibration(lens, {1: np.eye(3)})
        mirrored = CameraCalibration(lens, {1: np.array([[-1.0, 0, 105], [0, 1, 0], [0, 0, 1]])})
        result = compare(normal, mirrored)
        self.assertEqual(result["coverage_frames"], [1, 1])
        self.assertGreater(result["disagreement"][0]["median_m"], 40)
        self.assertEqual(compare(normal, normal)["disagreement"][0]["max_m"], 0)

    def test_missing_frames_do_not_score_zero(self):
        lens = Lens(105, 68, 0)
        a = CameraCalibration(lens, {1: np.eye(3)})
        self.assertEqual(compare(a, CameraCalibration(lens, {1: None}))["compared"], 0)
        with self.assertRaises(ValueError):
            compare(a, CameraCalibration(lens, {}))
