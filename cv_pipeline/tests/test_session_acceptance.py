"""Regression tests against false acceptance of an incomplete real session."""

import copy
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from camera_motion import CameraCalibration, Lens
from config import CameraMotionConfig
from field_model import FIELD_POINTS
from validate_calibration import evaluate_camera_motion_held_out, evaluate_session_annotations, main


class SessionAcceptanceTest(unittest.TestCase):
    def setUp(self):
        self.camera = CameraCalibration(
            Lens(1920, 1080, 0), {i: np.diag([0.2, 0.2, 1]) for i in range(1, 901)}
        )
        pairs = [
            ("halfway_top", "center_circle_top", "far"),
            ("center_circle_bottom", "halfway_bottom", "near"),
            ("center_circle_top", "center_circle_bottom", "far"),
        ]
        self.payload = {
            "video_sha256": "video",
            "distances": [
                {
                    "frame_index": fi,
                    "points": [a, b],
                    "region": region,
                    "pixels": [[v * 5 for v in FIELD_POINTS[name].metre] for name in (a, b)],
                }
                for fi in (46, 406, 856)
                for a, b, region in pairs
            ],
            "trajectory": {
                "start_frame": 46,
                "end_frame": 76,
                "samples": [{"frame_index": i, "pixel": [450, 170]} for i in range(46, 77)],
            },
            "orientation_reviews": [
                {"frame_index": i, "camera_sha256": "camera", "accepted": True}
                for i in (1, 451, 811)
            ],
        }
        self.independent = {
            "points": {
                "by_frame": {
                    str(i): {"count": 8, "median_metres": 0.3, "max_metres": 0.8}
                    for i in (31, 211, 391, 571, 751, 841)
                }
            }
        }

    def evaluate(self):
        return evaluate_session_annotations(
            self.camera,
            self.payload,
            camera_payload={"video_sha256": "video"},
            camera_sha256="camera",
            independent=self.independent,
            fps=30,
        )

    def test_complete_evidence_passes_and_missing_trajectory_does_not(self):
        self.assertTrue(self.evaluate()["passed"])
        self.camera.matrices[61] = None
        report = self.evaluate()
        self.assertGreater(report["coverage_pct"], 99)
        self.assertFalse(report["passed"])
        self.assertEqual(report["trajectory_missing_frames"], [61])

    def test_bad_independent_frame_cannot_hide_behind_aggregate(self):
        self.independent["points"]["by_frame"]["571"]["max_metres"] = 2.1
        self.assertFalse(self.evaluate()["passed"])
        self.independent = {"points": {"by_frame": {}}}
        self.assertFalse(self.evaluate()["passed"])

    def test_one_bad_distance_and_missing_phase_fail(self):
        original = copy.deepcopy(self.payload)
        self.payload["distances"][0]["pixels"][1][1] += 20
        self.assertFalse(self.evaluate()["criteria"]["nine_distances_each_within_5_pct"])
        self.payload = original
        for pair in self.payload["distances"]:
            pair["frame_index"] = 46
        self.assertFalse(self.evaluate()["passed"])

    def test_raw_spike_is_not_removed_by_windowing(self):
        self.payload["trajectory"]["samples"][10]["pixel"][0] += 20
        report = self.evaluate()
        self.assertGreater(report["trajectory_speeds"]["spikes_above_threshold"], 0)
        self.assertFalse(report["passed"])

    def test_stale_visual_review_and_other_video_rejected(self):
        self.payload["orientation_reviews"][1]["camera_sha256"] = "old-camera"
        self.assertFalse(self.evaluate()["passed"])
        self.payload["video_sha256"] = "other-video"
        with self.assertRaisesRegex(ValueError, "outro vídeo"):
            self.evaluate()

    def test_long_gap_fails_even_when_coverage_is_over_95_pct(self):
        for i in range(200, 220):
            self.camera.matrices[i] = None
        result = self.evaluate()
        self.assertGreater(result["coverage_pct"], 95)
        self.assertFalse(result["criteria"]["longest_gap_at_most_0_5_s"])

    def test_ground_flow_cannot_be_mislabeled_as_orb_leave_out(self):
        with self.assertRaisesRegex(ValueError, "apenas para orb_keyframe"):
            evaluate_camera_motion_held_out(
                "missing", config=CameraMotionConfig(propagation_method="ground_flow")
            )

    def test_cli_requires_evidence_for_gate(self):
        self.assertEqual(main(["evaluate", "--require-session-pass"]), 1)


if __name__ == "__main__":
    unittest.main()
