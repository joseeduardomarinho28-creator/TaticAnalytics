import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from assisted_camera import solve
from camera_motion import Lens, project
from field_model import FIELD_POINTS


class AssistedTest(unittest.TestCase):
    def test_distorted_clicks_recover_the_pitch_and_refuse_mirror(self):
        lens = Lens(1200, 800, -0.03)
        names = list(FIELD_POINTS)[:7]
        ground = np.array([FIELD_POINTS[n].metre for n in names])
        pixels = ground * 10 + 50
        clicks = [
            dict(name=n, x=x, y=y) for n, (x, y) in zip(names, lens.distort(pixels), strict=True)
        ]
        np.testing.assert_allclose(project(solve(clicks, lens), pixels), ground, atol=0.01)
        with self.assertRaises(ValueError):
            solve([c | {"x": 1200 - c["x"]} for c in clicks], lens)
        with self.assertRaises(ValueError):
            solve(clicks[:3], lens)

    def test_failed_automatic_start_keeps_other_frames_empty(self):
        import json
        import tempfile
        from unittest.mock import patch

        import cv2

        from assisted_camera import run
        from camera_motion import load_camera_calibration
        from fixed_camera import FALLBACK

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            video = folder / "video.avi"
            writer = cv2.VideoWriter(str(video), cv2.VideoWriter_fourcc(*"MJPG"), 25, (640, 400))
            if not writer.isOpened():
                self.skipTest("MJPG unavailable")
            for _ in range(3):
                writer.write(np.zeros((400, 640, 3), np.uint8))
            writer.release()
            clicks = [
                {"name": n, "x": p.x * 5 + 50, "y": p.y * 5 + 20}
                for n, p in list(FIELD_POINTS.items())[:6]
            ]
            req = {"video": str(video), "frame": 2, "points": clicks}
            (folder / "request.json").write_text(json.dumps(req), encoding="utf-8")
            with patch("assisted_camera.process_video", side_effect=ValueError(FALLBACK)):
                run(folder)
            result = load_camera_calibration(folder / "candidate.json", video)
            self.assertTrue(result.fixed_camera)
            self.assertEqual([i for i, h in result.matrices.items() if h is not None], [2])
