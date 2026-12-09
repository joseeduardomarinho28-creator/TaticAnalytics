import sys
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from camera_motion import Features, FrameCalibration, Keyframe, Lens, MotionEstimator, project
from config import CameraMotionConfig, ConfigError, PipelineConfig
from ground_flow import (
    check_continuity,
    compose_results,
    empty_edge,
    fit_edge,
    holdout_partition,
    pitch_mask,
    process_ground_flow,
    track_edge,
)


class GroundFlowTest(unittest.TestCase):
    def setUp(self):
        self.estimator = MotionEstimator((640, 360), config=CameraMotionConfig(lens_k1=0))
        self.matrix = np.diag([105 / 640, 68 / 360, 1.0])
        self.points = np.stack(
            np.meshgrid(np.linspace(20, 620, 20), np.linspace(20, 340, 12)), axis=-1
        ).reshape(-1, 2)
        self.h = np.array([[1, 0, 2], [0, 1, 1], [0, 0, 1.0]])

    def keyframe(self, index, matrix):
        return Keyframe(
            index, matrix, Features(np.empty((0, 2)), None), np.empty((0, 2)), np.empty((0, 2))
        )

    def test_estimates_known_motion_and_excludes_spatial_holdouts_from_fit(self):
        target = project(self.h, self.points)
        edge = fit_edge(self.estimator, self.points, target)
        self.assertIsNotNone(edge.matrix)
        np.testing.assert_allclose(project(edge.matrix, self.points), target, atol=1e-4)
        self.assertGreaterEqual(len(edge.test_source), 10)
        # Corrupt only the test partition: a fit using its own evidence would hide this.
        held = holdout_partition(self.points, 640, 360)
        target[held, 0] += 6
        self.assertIsNone(fit_edge(self.estimator, self.points, target).matrix)

    def test_collinear_or_missing_tracks_are_not_valid_motion(self):
        self.assertIsNone(fit_edge(self.estimator, self.points[:4], self.points[:4]).matrix)
        points = np.array([[i * 4, 100] for i in range(100)], dtype=float)
        self.assertIsNone(fit_edge(self.estimator, points, points + np.array([2, 0])).matrix)

    def test_lens_coordinates_are_undistorted_before_fitting(self):
        self.estimator.lens = Lens(640, 360, 0.05)
        src = self.estimator.lens.distort(self.points)
        dst = self.estimator.lens.distort(project(self.h, self.points))
        edge = fit_edge(self.estimator, src, dst)
        self.assertIsNotNone(edge.matrix)
        np.testing.assert_allclose(
            project(edge.matrix, self.points), project(self.h, self.points), atol=1e-3
        )

    def test_real_optical_flow_on_textured_grass(self):
        rng = np.random.default_rng(42)
        image = rng.integers(10, 60, (360, 640, 3), dtype=np.uint8)
        image[:, :, 1] = rng.integers(100, 200, (360, 640), dtype=np.uint8)
        target = cv2.warpPerspective(image, self.h, (640, 360))
        edge = track_edge(self.estimator, image, target, self.matrix)
        self.assertIsNotNone(edge.matrix, edge.reason)
        np.testing.assert_allclose(
            project(edge.matrix, self.points), project(self.h, self.points), atol=0.1
        )
        blank = np.zeros_like(image)
        self.assertIsNone(track_edge(self.estimator, blank, blank, self.matrix).matrix)

    def test_pitch_mask_excludes_grandstands_and_hud(self):
        image = np.full((360, 640, 3), (30, 130, 40), np.uint8)
        matrix = np.array([[105 / 640, 0, 0], [0, 68 / 260, -68 / 260 * 100], [0, 0, 1]])
        mask = pitch_mask(self.estimator, image, matrix)
        self.assertEqual(int(mask[10, 300]), 0)
        self.assertEqual(int(mask[250, 300]), 255)

    def test_composes_from_both_anchors_and_preserves_exact_keyframes(self):
        edge = fit_edge(self.estimator, self.points, project(self.h, self.points))
        keys = [
            self.keyframe(1, self.matrix),
            self.keyframe(5, self.matrix @ np.linalg.inv(np.linalg.matrix_power(self.h, 4))),
        ]
        results = compose_results(self.estimator, keys, [empty_edge("first")] + [edge] * 4)
        for i, result in enumerate(results):
            expected = self.matrix @ np.linalg.inv(np.linalg.matrix_power(self.h, i))
            np.testing.assert_allclose(result.matrix, expected, atol=1e-5)
        self.assertEqual(len(results[2].sides), 2)
        np.testing.assert_array_equal(results[0].matrix, self.matrix)

    def test_missing_edge_never_crosses_a_gap(self):
        edge = fit_edge(self.estimator, self.points, project(self.h, self.points))
        keys = [self.keyframe(1, self.matrix)]
        edges = [empty_edge("first"), edge, empty_edge("lost"), edge]
        results = compose_results(self.estimator, keys, edges)
        self.assertIsNotNone(results[1].matrix)
        self.assertIsNone(results[2].matrix)
        self.assertIsNone(results[3].matrix)

    def test_temporal_check_uses_independent_pixels_and_rejects_real_jump(self):
        edge = fit_edge(self.estimator, self.points, project(self.h, self.points))
        a = FrameCalibration(1, self.matrix, (), None, None)
        b = FrameCalibration(2, self.matrix @ np.linalg.inv(self.h), (), None, None)
        accepted, error = check_continuity(self.estimator, [a, b], [empty_edge("first"), edge], {1})
        self.assertLess(error[1], 1e-5)
        self.assertIsNotNone(accepted[1].matrix)
        jump = self.matrix.copy()
        jump[0, 2] += 1
        bad = FrameCalibration(2, jump @ np.linalg.inv(self.h), (), None, None)
        rejected, error = check_continuity(
            self.estimator, [a, bad], [empty_edge("first"), edge], {1}
        )
        self.assertGreater(error[1], 0.9)
        self.assertIsNotNone(rejected[0].matrix)
        self.assertIsNone(rejected[1].matrix)

    def test_missing_evidence_cannot_approve_single_source(self):
        results = [FrameCalibration(i, self.matrix, (), None, None) for i in (1, 2)]
        checked, errors = check_continuity(
            self.estimator, results, [empty_edge("first"), empty_edge("lost")], {1}
        )
        self.assertEqual(errors, [None, None])
        self.assertIsNone(checked[1].matrix)

    def test_video_sequence_integrates_flow_anchors_and_independent_continuity(self):
        rng = np.random.default_rng(12)
        image = rng.integers(10, 60, (360, 640, 3), dtype=np.uint8)
        image[:, :, 1] = rng.integers(100, 200, (360, 640), dtype=np.uint8)
        frames = [
            (i + 1, cv2.warpPerspective(image, np.linalg.matrix_power(self.h, i), (640, 360)))
            for i in range(5)
        ]

        @contextmanager
        def stream(_path):
            yield frames

        keys = [
            self.keyframe(1, self.matrix),
            self.keyframe(5, self.matrix @ np.linalg.inv(np.linalg.matrix_power(self.h, 4))),
        ]
        with patch("ground_flow.open_frames", stream):
            results, continuity, diagnostics = process_ground_flow(
                "synthetic", self.estimator, keys
            )
        self.assertTrue(all(r.matrix is not None for r in results))
        self.assertTrue(all(e is not None and e < 0.02 for e in continuity[1:]))
        self.assertTrue(all(d["test_tracks"] >= 10 for d in diagnostics[1:]))
        np.testing.assert_array_equal(results[-1].matrix, keys[-1].matrix)

    def test_default_is_compatible_and_method_must_be_explicit(self):
        self.assertEqual(CameraMotionConfig().propagation_method, "orb_keyframe")
        self.assertEqual(
            PipelineConfig.from_mapping(
                {"camera_motion": {"propagation_method": "ground_flow"}}
            ).camera_motion.propagation_method,
            "ground_flow",
        )
        with self.assertRaises(ConfigError):
            CameraMotionConfig(propagation_method="unknown")


if __name__ == "__main__":
    unittest.main()
