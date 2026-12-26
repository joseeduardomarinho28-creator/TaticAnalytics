import json
import sys
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from audit_camera_pair import audit, compare

from camera_motion import CameraCalibration, Lens
from keyframes import sha256_file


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

    def test_horizon_is_not_a_pitch_corner(self):
        lens = Lens(100, 100)
        normal = CameraCalibration(lens, {1: np.eye(3)})
        horizon = CameraCalibration(
            lens, {1: np.array([[1.0, 0, 0], [0, 1.0, 0], [0, -0.02, 1.0]])}
        )
        for a, b in ((normal, horizon), (horizon, normal)):
            with self.assertRaisesRegex(ValueError, "Invalid projection at frame 1"):
                compare(a, b)

    def test_both_reports_must_match_the_decoded_video(self):
        with tempfile.TemporaryDirectory() as folder:
            video = Path(folder) / "clip.avi"
            writer = cv2.VideoWriter(str(video), cv2.VideoWriter_fourcc(*"MJPG"), 25, (96, 64))
            if not writer.isOpened():
                self.skipTest("MJPG unavailable")
            for _ in range(3):
                writer.write(np.zeros((64, 96, 3), np.uint8))
            writer.release()
            sha = sha256_file(video)
            paths = [Path(folder) / name for name in ("a.json", "b.json")]
            for count, width, error in [
                (1, 96, "expected 3"),
                (3, 95, "resolution"),
                (3, 96, None),
            ]:
                report = {
                    "schema_version": 1,
                    "video_sha256": sha,
                    "lens": {"width": width, "height": 64},
                    "frames": [
                        {
                            "frame_index": i,
                            "matrix_undistorted_pixel_to_metre": None
                            if i == 2
                            else np.eye(3).tolist(),
                        }
                        for i in range(1, count + 1)
                    ],
                }
                for path in paths:
                    path.write_text(json.dumps(report), encoding="utf-8")
                if error:
                    with self.assertRaisesRegex(ValueError, error):
                        audit(video, *paths)
                else:
                    self.assertEqual(audit(video, *paths)["compared"], 2)
