import contextlib
import hashlib
import io
import json
import os
import random
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from calibration import CalibrationPoint, calculate_homography, save_calibration
from camera_motion import (
    CameraCalibration,
    Features,
    FrameCalibration,
    Keyframe,
    Lens,
    MotionEstimator,
    SideEstimate,
    _check_output_collisions,
    _write_verification,
    evaluate_held_out,
    evaluate_validation,
    load_camera_calibration,
    main,
    process_video,
    project,
    reject_temporal_inconsistency,
)
from config import CameraMotionConfig
from keyframes import extract_keyframes, load_manifest, save_manifest
from video_io import FrameMask, PixelRect

SIZE = (640, 360)
# Pixel -> metre of the reference view: a plain scale keeps the pitch in frame.
REFERENCE = np.array([[105 / 640, 0, 0], [0, 68 / 360, 0], [0, 0, 1]], dtype=np.float64)


def scene(seed: int = 7) -> np.ndarray:
    rng = np.random.default_rng(seed)
    image = np.full((360, 640, 3), 90, dtype=np.uint8)
    for _ in range(700):
        x, y = int(rng.integers(0, 620)), int(rng.integers(0, 340))
        w, h = (int(v) for v in rng.integers(4, 20, size=2))
        gray = int(rng.integers(0, 255))
        cv2.rectangle(image, (x, y), (x + w, y + h), (gray, gray, gray), -1)
    return image


def pan(shift: float, zoom: float = 1.0) -> np.ndarray:
    """Homography from reference pixels to the moved camera."""
    return np.array([[zoom, 0, shift], [0, zoom, shift / 4], [0, 0, 1]], dtype=np.float64)


def view(homography: np.ndarray, seed: int = 7) -> np.ndarray:
    return cv2.warpPerspective(scene(seed), homography, SIZE)


class CameraMotionTest(unittest.TestCase):
    def setUp(self) -> None:
        self.estimator = MotionEstimator(SIZE)

    def keyframe(self, index: int, homography: np.ndarray) -> Keyframe:
        matrix = REFERENCE @ np.linalg.inv(homography)
        metres = np.array([[20, 15], [80, 15], [80, 50], [20, 50]], dtype=np.float64)
        return Keyframe(
            index,
            matrix,
            self.estimator.detect(view(homography)),
            project(np.linalg.inv(matrix), metres),
            metres,
        )

    def error_metres(self, matrix: np.ndarray, homography: np.ndarray) -> float:
        pixels = np.array([[100, 80], [500, 80], [500, 280], [100, 280]], dtype=np.float64)
        truth = project(REFERENCE @ np.linalg.inv(homography), pixels)
        return float(np.linalg.norm(project(matrix, pixels) - truth, axis=1).max())

    def test_propagates_calibration_through_pan_and_zoom(self) -> None:
        moved = pan(30, 1.08)
        result = self.estimator.estimate(
            5, self.estimator.detect(view(moved)), [self.keyframe(1, np.eye(3))]
        )
        self.assertLess(self.error_metres(result.matrix, moved), 0.5)  # ~3 px

    def test_blend_is_continuous_at_the_keyframes(self) -> None:
        # The two hand calibrations disagree by 1 m, as clicks do.
        first = self.keyframe(1, np.eye(3))
        offset = np.array([[1, 0, 1.0], [0, 1, 0], [0, 0, 1]], dtype=np.float64)
        last = self.keyframe(101, pan(40))
        last = Keyframe(101, offset @ last.matrix, last.features, *[last.clicked_metres] * 2)
        features = self.estimator.detect(view(pan(20)))
        errors = []
        for index in (2, 51, 100):
            result = self.estimator.estimate(index, features, [first, last])
            self.assertAlmostEqual(result.next_weight, (index - 1) / 100)
            truth = project(REFERENCE @ np.linalg.inv(pan(20)), np.array([[320.0, 180.0]]))
            errors.append(float(project(result.matrix, np.array([[320.0, 180.0]]))[0, 0]))
            errors[-1] -= float(truth[0, 0])
        np.testing.assert_allclose(errors, [0.01, 0.5, 0.99], atol=0.15)

    def test_disagreeing_keyframes_leave_the_frame_uncalibrated(self) -> None:
        first = self.keyframe(1, np.eye(3))
        last = self.keyframe(101, pan(40))
        shifted = np.array([[1, 0, 5.0], [0, 1, 0], [0, 0, 1]]) @ last.matrix
        last = Keyframe(101, shifted, last.features, *[last.clicked_metres] * 2)
        result = self.estimator.estimate(51, self.estimator.detect(view(pan(20))), [first, last])
        self.assertIsNone(result.matrix)
        self.assertIn("discordam", result.reason)

    def test_unmatched_frame_has_no_matrix_and_omits_entities(self) -> None:
        blank = np.full((360, 640, 3), 128, dtype=np.uint8)
        result = self.estimator.estimate(
            2, self.estimator.detect(blank), [self.keyframe(1, np.eye(3))]
        )
        self.assertIsNone(result.matrix)
        calibration = CameraCalibration(Lens(*SIZE), {1: REFERENCE, 2: result.matrix})
        self.assertEqual(calibration.entities_to_metre(2, [(1, 1, 5, 9)]), [])
        self.assertEqual(len(calibration.entities_to_metre(1, [(1, 1, 5, 9)])), 1)

    def test_lens_distortion_round_trip(self) -> None:
        lens = Lens(1920, 1080, -0.04)
        pixels = np.array([[100.0, 60.0], [960.0, 540.0], [1800.0, 1000.0]])
        np.testing.assert_allclose(lens.distort(lens.undistort(pixels)), pixels, atol=1e-6)
        np.testing.assert_allclose(lens.undistort(pixels[1:2]), pixels[1:2])
        self.assertLess(lens.undistort(pixels)[2, 0], 1800)

    def test_estimates_lens_distortion_from_a_panning_camera(self) -> None:
        lens = Lens(*SIZE, -0.06)
        xs, ys = np.meshgrid(np.arange(640.0), np.arange(360.0))
        undistorted = lens.undistort(np.stack([xs, ys], axis=-1))
        features = []
        for shift in (-80.0, 0.0, 80.0):
            # Each raw pixel samples the scene where its undistorted ray lands.
            source = project(np.linalg.inv(pan(shift)), undistorted).astype(np.float32)
            maps = source.reshape(360, 640, 2)
            image = cv2.remap(scene(), maps, None, cv2.INTER_LINEAR)
            features.append(self.estimator.detect(image))
        self.assertAlmostEqual(self.estimator.estimate_lens_k1(features), -0.06, delta=0.02)
        estimate = self.estimator.estimate_lens(features)
        self.assertEqual(estimate.status, "estimated")
        self.assertLess(estimate.best_mse_px2, estimate.baseline_mse_px2)
        self.assertEqual(estimate.score_method, "spatial_cross_validation")
        self.assertGreaterEqual(estimate.relative_gain, 0.05)
        self.assertGreaterEqual(estimate.absolute_gain_px2, 0.05)
        self.assertGreaterEqual(estimate.folds_improved / estimate.folds_total, 0.75)

    def test_estimates_lens_distortion_from_two_panning_keyframes(self) -> None:
        lens = Lens(*SIZE, -0.06)
        xs, ys = np.meshgrid(np.arange(640.0), np.arange(360.0))
        undistorted = lens.undistort(np.stack([xs, ys], axis=-1))
        features = []
        for shift in (-80.0, 80.0):
            source = project(np.linalg.inv(pan(shift)), undistorted).astype(np.float32)
            image = cv2.remap(scene(), source.reshape(360, 640, 2), None, cv2.INTER_LINEAR)
            features.append(self.estimator.detect(image))
        estimate = self.estimator.estimate_lens(features)
        self.assertEqual(estimate.status, "estimated")
        self.assertAlmostEqual(estimate.k1, -0.06, delta=0.02)
        self.assertEqual(estimate.qualified_pairs, 1)
        self.assertEqual(estimate.folds_total, 4)
        self.assertEqual(estimate.folds_improved, 4)

    def test_single_pair_lens_requires_all_four_folds_to_improve(self) -> None:
        source = np.stack(
            np.meshgrid(np.linspace(20, 620, 20), np.linspace(20, 340, 20)), axis=-1
        ).reshape(-1, 2)
        descriptors = np.random.default_rng(11).integers(0, 256, (len(source), 32), dtype=np.uint8)
        features = [Features(project(pan(s), source), descriptors) for s in (0, 30)]
        calls = 0

        def scores(lens, _fold):
            nonlocal calls
            group = calls % 4
            calls += 1
            if lens.k1 == 0:
                return 1.0
            if lens.k1 == -0.06:
                return 0.2 if group < 3 else 1.05
            return 1.5

        with mock.patch.object(self.estimator, "_lens_fold_mse", side_effect=scores):
            estimate = self.estimator.estimate_lens(features)
        self.assertEqual((estimate.k1, estimate.status), (0.0, "inconclusive"))
        self.assertEqual(estimate.qualified_pairs, 1)
        self.assertEqual((estimate.folds_improved, estimate.folds_total), (3, 4))
        self.assertIn("inconsistente", estimate.reason)

    def test_single_pair_estimated_lens_warns_on_stderr(self) -> None:
        from camera_motion import LensEstimate

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            video = root / "clip.avi"
            writer = cv2.VideoWriter(str(video), cv2.VideoWriter_fourcc(*"MJPG"), 10, SIZE)
            self.assertTrue(writer.isOpened())
            try:
                for i in range(4):
                    writer.write(view(pan(i)))
            finally:
                writer.release()
            calib = root / "calibration"
            calib.mkdir()
            video_sha = hashlib.sha256(video.read_bytes()).hexdigest()
            manifest = {
                "video": {
                    "sha256": video_sha,
                    "width": SIZE[0],
                    "height": SIZE[1],
                    "fps": 10.0,
                    "frame_count": 4,
                },
                "keyframes": [],
            }
            save_manifest(calib / "manifest.json", manifest)
            estimator = MotionEstimator(SIZE)
            estimator.lens = Lens(*SIZE, -0.04)
            estimator.lens_estimation = LensEstimate(
                -0.04, "estimated", None, qualified_pairs=1, folds_total=4, folds_improved=4
            )
            keyframes = [self.keyframe(1, np.eye(3)), self.keyframe(4, pan(3))]
            stderr = io.StringIO()
            with (
                mock.patch(
                    "camera_motion.load_keyframes", return_value=(manifest, estimator, keyframes)
                ),
                mock.patch("camera_motion.drift_report", return_value={}),
                contextlib.redirect_stderr(stderr),
            ):
                process_video(video, calib, root / "out", write_video=False)
            self.assertIn("apenas 1 par qualificado", stderr.getvalue())

    def test_two_undistorted_keyframes_do_not_produce_an_accepted_lens(self) -> None:
        for shifts in ((0, 16), (0, 30)):
            with self.subTest(shifts=shifts):
                features = [self.estimator.detect(view(pan(s))) for s in shifts]
                estimate = self.estimator.estimate_lens(features)
                self.assertEqual((estimate.k1, estimate.status), (0.0, "inconclusive"))

    def test_medium_motion_without_distortion_has_no_accepted_automatic_lens(self) -> None:
        features = [self.estimator.detect(view(pan(s))) for s in (0, 8, 16)]
        estimate = self.estimator.estimate_lens(features)
        self.assertEqual((estimate.k1, estimate.status), (0.0, "inconclusive"))
        self.assertGreaterEqual(estimate.qualified_pairs, 2)
        self.assertEqual(estimate.folds_total, 4 * estimate.qualified_pairs)
        self.assertEqual(estimate.score_method, "spatial_cross_validation")

    def test_undistorted_textures_and_zoom_do_not_produce_an_accepted_lens(self) -> None:
        for seed, shifts, zooms in (
            (7, (0, 16, 32), (1.0, 1.0, 1.0)),
            (13, (0, 8, 16), (1.0, 1.0, 1.0)),
            (29, (0, 30, 60), (1.0, 1.0, 1.0)),
            (7, (0, 8, 16), (1.0, 1.02, 1.04)),
            (13, (0, 30, 60), (1.0, 1.04, 1.08)),
        ):
            with self.subTest(seed=seed, shifts=shifts, zooms=zooms):
                features = [
                    self.estimator.detect(view(pan(s, z), seed))
                    for s, z in zip(shifts, zooms, strict=True)
                ]
                estimate = self.estimator.estimate_lens(features)
                self.assertEqual((estimate.k1, estimate.status), (0.0, "inconclusive"))

    def test_spatial_holdouts_are_disjoint_and_only_training_points_fit_the_model(self) -> None:
        source = np.stack(
            np.meshgrid(np.linspace(20, 620, 20), np.linspace(20, 340, 20)), axis=-1
        ).reshape(-1, 2)
        target = project(pan(30), source)
        folds = self.estimator._lens_folds(source, target)
        self.assertEqual(len(folds), 4)
        seen = []
        for fold in folds:
            train_source, train_target, test_source, test_target = fold
            self.assertGreaterEqual(len(train_source), 30)
            self.assertGreaterEqual(len(test_source), 10)
            self.assertFalse(set(map(tuple, train_source)) & set(map(tuple, test_source)))
            self.assertFalse(set(map(tuple, train_target)) & set(map(tuple, test_target)))
            seen.extend(map(tuple, test_source))
            with (
                mock.patch("camera_motion.cv2.findHomography", wraps=cv2.findHomography) as fit,
                mock.patch("camera_motion.project", wraps=project) as predict,
            ):
                mse = self.estimator._lens_fold_mse(Lens(*SIZE), fold)
            np.testing.assert_allclose(fit.call_args.args[0], train_source, rtol=0, atol=1e-12)
            np.testing.assert_allclose(fit.call_args.args[1], train_target, rtol=0, atol=1e-12)
            np.testing.assert_allclose(predict.call_args.args[1], test_source, rtol=0, atol=1e-12)
            self.assertLess(mse, 1e-8)
        self.assertEqual(len(seen), len(set(seen)))
        self.assertEqual(set(seen), set(map(tuple, source)))

    def test_incomplete_spatial_evidence_is_inconclusive(self) -> None:
        source = np.stack(
            np.meshgrid(np.linspace(20, 60, 10), np.linspace(20, 60, 10)), axis=-1
        ).reshape(-1, 2)
        self.assertEqual(self.estimator._lens_folds(source, project(pan(30), source)), [])
        descriptors = np.random.default_rng(8).integers(0, 256, (len(source), 32), dtype=np.uint8)
        features = [Features(project(pan(s), source), descriptors) for s in (0, 30, 60)]
        with mock.patch.object(self.estimator, "_lens_fold_mse", side_effect=AssertionError):
            estimate = self.estimator.estimate_lens(features)
        self.assertEqual((estimate.k1, estimate.status), (0.0, "inconclusive"))
        self.assertEqual(estimate.qualified_pairs, 0)

    def test_large_aggregate_gain_is_rejected_when_only_half_the_folds_improve(self) -> None:
        source = np.stack(
            np.meshgrid(np.linspace(20, 620, 20), np.linspace(20, 340, 20)), axis=-1
        ).reshape(-1, 2)
        descriptors = np.random.default_rng(9).integers(0, 256, (len(source), 32), dtype=np.uint8)
        features = [Features(project(pan(s), source), descriptors) for s in (0, 30, 60)]
        calls = 0

        def scores(lens, fold):
            nonlocal calls
            group = calls % 4
            calls += 1
            if lens.k1 == 0:
                return 1.0
            if lens.k1 == -0.06:
                return 0.2 if group < 2 else 1.1
            return 1.5

        with mock.patch.object(self.estimator, "_lens_fold_mse", side_effect=scores):
            estimate = self.estimator.estimate_lens(features)
        self.assertEqual((estimate.k1, estimate.status), (0.0, "inconclusive"))
        self.assertGreater(estimate.relative_gain, 0.05)
        self.assertEqual(estimate.folds_improved / estimate.folds_total, 0.5)
        self.assertIn("inconsistente", estimate.reason)

    def test_automatic_lens_is_inconclusive_for_static_and_low_motion_images(self) -> None:
        for shifts in ((0, 0, 0), (0, 1, 2)):
            with self.subTest(shifts=shifts):
                features = [self.estimator.detect(view(pan(s))) for s in shifts]
                estimate = self.estimator.estimate_lens(features)
                self.assertEqual(estimate.k1, 0.0)
                self.assertEqual(estimate.status, "inconclusive")
                self.assertIn("insuficientes", estimate.reason)
                self.assertEqual(self.estimator.estimate_lens_k1(features), 0.0)

    def test_raw_pixel_scoring_does_not_invent_a_lens_for_an_undistorted_pan(self) -> None:
        features = [self.estimator.detect(view(pan(s))) for s in (0, 30, 60)]
        estimate = self.estimator.estimate_lens(features)
        self.assertEqual(estimate.k1, 0.0)
        self.assertEqual(estimate.status, "inconclusive")
        self.assertIn("melhoria insuficiente", estimate.reason)
        self.assertGreaterEqual(estimate.qualified_pairs, 2)

    def test_numerically_tied_exact_homographies_do_not_select_a_nonzero_lens(self) -> None:
        grid = np.stack(
            np.meshgrid(np.linspace(50, 500, 14), np.linspace(40, 300, 10)), axis=-1
        ).reshape(-1, 2)
        descriptors = np.random.default_rng(6).integers(0, 256, (len(grid), 32), dtype=np.uint8)
        features = [Features(project(pan(s), grid), descriptors) for s in (0, 30, 60)]
        estimate = self.estimator.estimate_lens(features)
        self.assertEqual((estimate.k1, estimate.status), (0.0, "inconclusive"))
        self.assertLess(estimate.baseline_mse_px2, 1e-8)

    def test_automatic_lens_handles_no_matches_and_preserves_explicit_values(self) -> None:
        empty = Features(np.empty((0, 2)), None)
        estimate = self.estimator.estimate_lens([empty] * 3)
        self.assertEqual((estimate.k1, estimate.status), (0.0, "inconclusive"))
        for k1 in (0.0, -0.06):
            explicit = MotionEstimator(SIZE, config=CameraMotionConfig(lens_k1=k1))
            with mock.patch.object(explicit, "_matches", side_effect=AssertionError):
                result = explicit.estimate_lens([empty] * 3)
                self.assertEqual((result.k1, result.status), (k1, "explicit"))

    def test_lens_at_the_search_boundary_is_not_accepted_as_an_estimate(self) -> None:
        lens = Lens(*SIZE, -0.12)
        grid = np.stack(
            np.meshgrid(np.linspace(50, 500, 14), np.linspace(40, 300, 10)), axis=-1
        ).reshape(-1, 2)
        descriptors = np.random.default_rng(5).integers(0, 256, (len(grid), 32), dtype=np.uint8)
        features = [Features(lens.distort(project(pan(s), grid)), descriptors) for s in (0, 30, 60)]
        estimate = self.estimator.estimate_lens(features)
        self.assertEqual((estimate.k1, estimate.status), (0.0, "inconclusive"))
        self.assertEqual(estimate.candidate_k1, -0.12)
        self.assertIn("limite", estimate.reason)

    def test_ignored_rectangles_produce_no_features(self) -> None:
        mask = FrameMask.from_rects(None, [PixelRect(0, 0, 320, 360)])
        features = MotionEstimator(SIZE, mask).detect(scene())
        self.assertGreater(len(features.points), 0)
        self.assertGreaterEqual(features.points[:, 0].min(), 320)

    def test_held_out_frame_is_not_used_as_its_own_keyframe(self) -> None:
        keyframes = [self.keyframe(i, pan(s)) for i, s in ((1, 0), (11, 20), (21, 40))]
        report = evaluate_held_out(self.estimator, keyframes, [[11]])
        self.assertEqual(report["frames"][0]["sources"], [1, 21])
        self.assertLess(report["clicked"]["max_metres"], 0.3)

    def test_single_source_too_far_or_too_weak_is_omitted(self) -> None:
        keyframes = [self.keyframe(1, np.eye(3))]
        features = self.estimator.detect(view(pan(10)))
        far = self.estimator.estimate(1000, features, keyframes)
        self.assertIsNone(far.matrix)
        self.assertIn("distante", far.reason)
        self.estimator.config = CameraMotionConfig(min_single_source_inliers=100_000)
        weak = self.estimator.estimate(5, features, keyframes)
        self.assertIsNone(weak.matrix)
        self.assertIn("fraca", weak.reason)

    def test_no_step_when_one_side_of_a_blend_fails(self) -> None:
        offset = np.array([[1, 0, 1.0], [0, 1, 0], [0, 0, 1]], dtype=np.float64)
        a = SideEstimate(1, REFERENCE, 500, 500)
        b = SideEstimate(101, offset @ REFERENCE, 500, 500)
        lost = SideEstimate(101, None, 0, 0)
        results = [
            FrameCalibration(i, offset @ REFERENCE, (a, b), 0.5, 2.0) for i in range(40, 43)
        ] + [FrameCalibration(i, REFERENCE, (a, lost), None, None) for i in range(43, 90)]
        faded = self.estimator.fade_single_source(results)
        x = [float(project(r.matrix, np.array([[320.0, 180.0]]))[0, 0]) for r in faded]
        self.assertLess(np.abs(np.diff(x)).max(), 0.1)
        self.assertAlmostEqual(x[-1], 52.5, places=6)

    def test_edge_disagreement_is_rejected(self) -> None:
        # Equal at the centre, metres apart towards the sides: the median stays low.
        first = self.keyframe(1, np.eye(3))
        last = self.keyframe(101, np.eye(3))
        stretch = np.array([[1.1, 0, -5.25], [0, 1, 0], [0, 0, 1]])
        last = Keyframe(101, stretch @ last.matrix, last.features, *[last.clicked_metres] * 2)
        self.estimator.config = CameraMotionConfig(
            max_disagreement_metres=5, max_corner_disagreement_metres=4
        )
        result = self.estimator.estimate(51, self.estimator.detect(view(np.eye(3))), [first, last])
        self.assertIsNone(result.matrix)
        self.assertIn("bordas", result.reason)

    def test_no_overlap_is_reported_without_infinity(self) -> None:
        first = self.keyframe(1, np.eye(3))
        last = self.keyframe(101, np.eye(3))
        away = np.array([[1, 0, 1000.0], [0, 1, 0], [0, 0, 1]])
        last = Keyframe(101, away @ last.matrix, last.features, *[last.clicked_metres] * 2)
        result = self.estimator.estimate(51, self.estimator.detect(view(np.eye(3))), [first, last])
        self.assertIsNone(result.disagreement_metres)
        self.assertIn("sobreposição", result.reason)

    def test_held_out_frame_leaks_neither_features_nor_lens(self) -> None:
        keyframes = [self.keyframe(i, pan(s)) for i, s in ((1, 0), (11, 20), (21, 40))]
        empty = Features(np.empty((0, 2)), None)
        keyframes[1] = replace(keyframes[1], features=empty, target_features=keyframes[1].features)
        with mock.patch.object(self.estimator, "estimate_lens_k1", return_value=0.0) as k1:
            report = evaluate_held_out(self.estimator, keyframes, [[11]])
        self.assertIsNotNone(report["clicked"])
        self.assertEqual(k1.call_args.args[0], [keyframes[0].features, keyframes[2].features])

    def test_loading_checks_the_video_and_the_frame_index(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            video = Path(folder) / "clip.mp4"
            video.write_bytes(b"other video")
            report = Path(folder) / "camera_calibration.json"
            payload = {
                "schema_version": 1,
                "video_sha256": "0" * 64,
                "lens": {"width": 640, "height": 360, "k1": 0.0},
                "frames": [{"frame_index": 1, "matrix_undistorted_pixel_to_metre": None}],
            }
            report.write_text(json.dumps(payload), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_camera_calibration(report, video)
            calibration = load_camera_calibration(report)
        with self.assertRaises(ValueError):
            calibration.entities_to_metre(0, [(1, 1, 5, 9)])

    def test_refuses_to_write_inside_the_calibration_folder(self) -> None:
        with tempfile.TemporaryDirectory() as folder, self.assertRaises(ValueError):
            process_video("clip.mp4", folder, Path(folder) / "out")

    def test_static_ground_jump_is_rejected_without_cascading_or_filling(self) -> None:
        offset = np.array([[1, 0, 0.33], [0, 1, 0], [0, 0, 1]])
        matrices = [REFERENCE, REFERENCE, offset @ REFERENCE, REFERENCE, REFERENCE]
        results = [FrameCalibration(i, m, (), 0.5, 0.0) for i, m in enumerate(matrices, 1)]
        checked, errors = reject_temporal_inconsistency(
            self.estimator, results, [None] + [np.eye(3)] * 4
        )
        self.assertEqual([r.matrix is None for r in checked], [False, False, True, False, False])
        self.assertAlmostEqual(errors[2], 0.33)
        self.assertAlmostEqual(errors[1], 0.0)
        self.assertIn("temporal", checked[2].reason)
        self.assertIsNotNone(results[2].matrix)  # Diagnostics use the unchanged input.

    def test_unidentifiable_step_jump_rejects_both_endpoints(self) -> None:
        offset = np.array([[1, 0, 0.33], [0, 1, 0], [0, 0, 1]])
        matrices = [REFERENCE, REFERENCE, offset @ REFERENCE, offset @ REFERENCE]
        results = [FrameCalibration(i, m, (), 0.5, 0.0) for i, m in enumerate(matrices, 1)]
        checked, errors = reject_temporal_inconsistency(
            self.estimator, results, [None] + [np.eye(3)] * 3
        )
        self.assertEqual([r.matrix is None for r in checked], [False, True, True, False])
        self.assertAlmostEqual(errors[2], 0.33)

    def test_single_bad_edge_drops_only_the_identifiable_outlier(self) -> None:
        # Frame 3 sits 0.16 m from frame 2 and 0.21 m from frame 4, while 2->4 is only 0.05 m.
        def shift(dx: float) -> np.ndarray:
            return np.array([[1, 0, dx], [0, 1, 0], [0, 0, 1]]) @ REFERENCE

        matrices = [shift(0.0), shift(0.0), shift(0.16), shift(-0.05), shift(-0.05)]
        results = [FrameCalibration(i, m, (), 0.5, 0.0) for i, m in enumerate(matrices, 1)]
        checked, _ = reject_temporal_inconsistency(
            self.estimator, results, [None] + [np.eye(3)] * 4
        )
        self.assertEqual([r.matrix is None for r in checked], [False, False, True, False, False])

    def test_ambiguous_symmetric_jump_rejects_both_endpoints(self) -> None:
        def shift(dx: float) -> np.ndarray:
            return np.array([[1, 0, dx], [0, 1, 0], [0, 0, 1]]) @ REFERENCE

        matrices = [shift(0.0), shift(0.11), shift(-0.11), shift(0.0)]
        results = [FrameCalibration(i, m, (), 0.5, 0.0) for i, m in enumerate(matrices, 1)]
        checked, _ = reject_temporal_inconsistency(
            self.estimator, results, [None] + [np.eye(3)] * 3
        )
        self.assertEqual([r.matrix is None for r in checked], [False, True, True, False])

    def test_uncorroborated_alternating_jumps_are_all_rejected(self) -> None:
        offset = np.array([[1, 0, 0.33], [0, 1, 0], [0, 0, 1]])
        matrices = [REFERENCE, offset @ REFERENCE, REFERENCE, offset @ REFERENCE, REFERENCE]
        results = [FrameCalibration(i, m, (), 0.5, 0.0) for i, m in enumerate(matrices, 1)]
        checked, _ = reject_temporal_inconsistency(
            self.estimator, results, [None] + [np.eye(3)] * 4
        )
        self.assertEqual([r.matrix is None for r in checked], [True, True, True, True, True])

    def test_isolated_short_spikes_reject_only_the_spike_frames(self) -> None:
        def shift(dx: float) -> np.ndarray:
            return np.array([[1, 0, dx], [0, 1, 0], [0, 0, 1]]) @ REFERENCE

        cases = (
            ([0.0, 0.0, 1.0, 1.0, 0.0, 0.0], [False, False, True, True, False, False]),
            ([0.0, 0.0, 1.0, 1.0, 1.0, 0.0, 0.0], [False, False, True, True, True, False, False]),
            ([0.0, 0.0, 1.0, -1.0, 2.0, 0.0, 0.0], [False, False, True, True, True, False, False]),
        )
        for offsets, expected_rejected in cases:
            with self.subTest(offsets=offsets):
                results = [
                    FrameCalibration(i, shift(dx), (), 0.5, 0.0) for i, dx in enumerate(offsets, 1)
                ]
                checked, _ = reject_temporal_inconsistency(
                    self.estimator, results, [None] + [np.eye(3)] * (len(offsets) - 1)
                )
                self.assertEqual([r.matrix is None for r in checked], expected_rejected)

    def test_short_off_pitch_runs_are_rejected_without_measurable_internal_edges(self) -> None:
        offset = np.array([[1, 0, 500.0], [0, 1, 0], [0, 0, 1]])
        off_pitch = offset @ REFERENCE
        for run_length in (2, 3):
            with self.subTest(run_length=run_length):
                matrices = [REFERENCE] * 12 + [off_pitch] * run_length + [REFERENCE] * 12
                results = [FrameCalibration(i, m, (), 0.5, 0.0) for i, m in enumerate(matrices, 1)]
                checked, errors = reject_temporal_inconsistency(
                    self.estimator, results, [None] + [np.eye(3)] * (len(results) - 1)
                )
                self.assertEqual(
                    [r.frame_index for r in checked if r.matrix is None],
                    list(range(13, 13 + run_length)),
                )
                self.assertEqual(errors[13 : 12 + run_length], [None] * (run_length - 1))

    def test_repeated_jumps_never_keep_displaced_frames(self) -> None:
        def shift(dx: float | None) -> np.ndarray | None:
            if dx is None:
                return None
            return np.array([[1, 0, dx], [0, 1, 0], [0, 0, 1]]) @ REFERENCE

        limit = self.estimator.config.max_continuity_metres
        for offsets in (
            [0.0, 0.0, 1.0, 1.0, 0.0, 1.0, 1.0, 1.0, 0.0, 0.0],
            [0.0, 0.0, 1.0, 1.0, 1.0, 1.0, 0.0, 1.0, 1.0, 1.0, 1.0, 0.0, 0.0],
            [0.0, 0.0, None, 1.0, 1.0, 0.0, 1.0, 1.0, None, 0.0, 0.0],
        ):
            with self.subTest(offsets=offsets):
                results = [
                    FrameCalibration(i, shift(dx), (), 0.5, 0.0) for i, dx in enumerate(offsets, 1)
                ]
                checked, _ = reject_temporal_inconsistency(
                    self.estimator, results, [None] + [np.eye(3)] * (len(offsets) - 1)
                )
                for index, (dx, result) in enumerate(zip(offsets, checked, strict=True)):
                    if dx is not None and abs(dx) > limit:
                        self.assertIsNone(
                            result.matrix,
                            f"displaced frame {index} (offset={dx}) survived in {offsets}",
                        )

        # A clean segment bounded only by None gaps (no bad edge) must not be dropped.
        gap_offsets: list[float | None] = [
            0.0,
            0.0,
            None,
            0.0,
            0.0,
            0.0,
            None,
            0.0,
            0.0,
            1.0,
            0.0,
            0.0,
        ]
        gap_results = [
            FrameCalibration(i, shift(dx), (), 0.5, 0.0) for i, dx in enumerate(gap_offsets, 1)
        ]
        gap_checked, _ = reject_temporal_inconsistency(
            self.estimator, gap_results, [None] + [np.eye(3)] * (len(gap_offsets) - 1)
        )
        self.assertTrue(all(gap_checked[i].matrix is not None for i in (3, 4, 5)))
        self.assertIsNone(gap_checked[9].matrix)

    def test_random_displaced_sequences_never_keep_frames_above_limit(self) -> None:
        limit = self.estimator.config.max_continuity_metres
        rng = random.Random(2026109)
        matrices_by_offset = {
            dx: np.array([[1, 0, dx], [0, 1, 0], [0, 0, 1]], dtype=np.float64) @ REFERENCE
            for dx in (0.0, 0.15, 0.25, -0.25, 0.5, -0.5, 1.0, -1.0, 2.0)
        }

        for mode in ("isolated_runs", "random"):
            for trial in range(250):
                length = rng.randint(8, 16)
                offsets = [0.0] * length
                if mode == "random":
                    for i in range(2, length - 2):
                        if rng.random() < 0.35:
                            offsets[i] = rng.choice((1.0, -1.0, 0.5, 2.0, 0.25, -0.25))
                else:
                    for _ in range(rng.randint(1, 2)):
                        start = rng.randint(2, length - 4)
                        width = rng.randint(1, 4)
                        value = rng.choice((1.0, -1.0, 0.5, 0.25))
                        for i in range(start, min(start + width, length - 2)):
                            offsets[i] = value
                results = [
                    FrameCalibration(i, matrices_by_offset[dx], (), 0.5, 0.0)
                    for i, dx in enumerate(offsets, 1)
                ]
                checked, _ = reject_temporal_inconsistency(
                    self.estimator, results, [None] + [np.eye(3)] * (length - 1)
                )
                surviving_bad = [
                    i
                    for i, (dx, r) in enumerate(zip(offsets, checked, strict=True))
                    if r.matrix is not None and abs(dx) > limit
                ]
                self.assertEqual(
                    surviving_bad,
                    [],
                    f"{mode} trial {trial}: bad frames {surviving_bad} survived in {offsets}",
                )

        # Mixed gaps + manual keyframes: manual anchors stay and bad non-manual edges drop.
        for trial in range(250):
            length = rng.randint(3, 16)
            offsets_opt: list[float | None] = [
                None if rng.random() < 0.08 else rng.choice((0.0, 0.0, 0.0, 0.15, 0.25, 1.0, -1.0))
                for _ in range(length)
            ]
            manual = {
                i for i, dx in enumerate(offsets_opt) if dx is not None and rng.random() < 0.15
            }
            results = []
            for i, dx in enumerate(offsets_opt):
                mat = None if dx is None else matrices_by_offset[dx]
                sides = (SideEstimate(i + 1, mat, 0, 0),) if i in manual else ()
                results.append(FrameCalibration(i + 1, mat, sides, 0.5, 0.0))
            checked, _ = reject_temporal_inconsistency(
                self.estimator, results, [None] + [np.eye(3)] * (length - 1)
            )
            for i in manual:
                self.assertIsNotNone(checked[i].matrix, f"trial {trial}: manual kf {i} nullified")
            for i in range(1, length):
                if (
                    checked[i - 1].matrix is not None
                    and checked[i].matrix is not None
                    and not (i - 1 in manual and i in manual)
                ):
                    self.assertLessEqual(
                        abs(offsets_opt[i] - offsets_opt[i - 1]),
                        limit + 1e-9,
                        f"trial {trial}: bad edge {i - 1}->{i} survived in {offsets_opt}",
                    )

    def test_temporal_rejection_never_nullifies_a_manual_keyframe(self) -> None:
        offset = np.array([[1, 0, 0.33], [0, 1, 0], [0, 0, 1]])
        kf1 = SideEstimate(1, REFERENCE, 0, 0)
        results = [
            FrameCalibration(1, REFERENCE, (kf1,), None, None),
            FrameCalibration(2, offset @ REFERENCE, (), 0.5, 0.0),
            FrameCalibration(3, offset @ REFERENCE, (), 0.5, 0.0),
        ]
        checked, _ = reject_temporal_inconsistency(
            self.estimator, results, [None, np.eye(3), np.eye(3)]
        )
        self.assertEqual([r.matrix is None for r in checked], [False, True, False])

        kf3 = SideEstimate(3, offset @ REFERENCE, 0, 0)
        surrounded = [
            FrameCalibration(1, REFERENCE, (), 0.5, 0.0),
            FrameCalibration(2, REFERENCE, (), 0.5, 0.0),
            FrameCalibration(3, offset @ REFERENCE, (kf3,), None, None),
            FrameCalibration(4, REFERENCE, (), 0.5, 0.0),
            FrameCalibration(5, REFERENCE, (), 0.5, 0.0),
        ]
        checked, _ = reject_temporal_inconsistency(
            self.estimator, surrounded, [None] + [np.eye(3)] * 4
        )
        self.assertEqual([r.matrix is None for r in checked], [False, True, False, True, False])

    def test_pan_is_compensated_before_testing_temporal_continuity(self) -> None:
        moved = pan(30, 1.08)
        results = [
            FrameCalibration(1, REFERENCE, (), 0.5, 0.0),
            FrameCalibration(2, REFERENCE @ np.linalg.inv(moved), (), 0.5, 0.0),
        ]
        checked, errors = reject_temporal_inconsistency(self.estimator, results, [None, moved])
        self.assertTrue(all(r.matrix is not None for r in checked))
        self.assertAlmostEqual(errors[1], 0, places=5)

    def test_single_source_requires_temporal_evidence_but_manual_anchor_does_not(self) -> None:
        side = SideEstimate(1, REFERENCE, 500, 500)
        results = [
            FrameCalibration(1, REFERENCE, (side,), None, None),
            FrameCalibration(2, REFERENCE, (side,), None, None),
        ]
        checked, errors = reject_temporal_inconsistency(self.estimator, results, [None, None])
        self.assertIsNotNone(checked[0].matrix)
        self.assertIsNone(checked[1].matrix)
        self.assertEqual(errors, [None, None])
        checked, _ = reject_temporal_inconsistency(self.estimator, results, [None, np.eye(3)])
        self.assertTrue(all(r.matrix is not None for r in checked))

    def test_fade_does_not_cross_an_uncalibrated_gap(self) -> None:
        a = SideEstimate(1, REFERENCE, 500, 500)
        results = [
            FrameCalibration(2, pan(1) @ REFERENCE, (a,), 0.5, 1),
            FrameCalibration(3, None, (), None, None),
            FrameCalibration(4, REFERENCE, (a,), None, None),
        ]
        faded = self.estimator.fade_single_source(results)
        np.testing.assert_array_equal(faded[2].matrix, REFERENCE)

    def test_motion_rejects_many_inliers_when_most_matches_disagree(self) -> None:
        points = np.stack(
            np.meshgrid(np.linspace(20, 620, 10), np.linspace(20, 340, 10)), axis=-1
        ).reshape(-1, 2)
        mask = np.r_[np.ones(30), np.zeros(70)].astype(np.uint8)
        estimator = MotionEstimator(SIZE, config=CameraMotionConfig(min_inlier_ratio=0.5))
        empty = Features(points, None)
        with (
            mock.patch.object(estimator, "_matches", return_value=(points, points)),
            mock.patch("camera_motion.cv2.findHomography", return_value=(np.eye(3), mask)),
        ):
            matrix, matches, inliers = estimator.motion(empty, empty)
        self.assertIsNone(matrix)
        self.assertEqual((matches, inliers), (100, 30))


class CameraMotionIntegrationTest(unittest.TestCase):
    def test_low_motion_video_with_eight_correct_clicks_uses_automatic_zero_fallback(self) -> None:
        self._check_automatic_lens_video(2)

    def test_medium_motion_video_with_eight_correct_clicks_uses_automatic_zero_fallback(
        self,
    ) -> None:
        # Lossy MJPG alters ORB features enough to hide the old false acceptance.
        self._check_automatic_lens_video(16, "FFV1")

    def _check_automatic_lens_video(self, span: float, codec: str = "MJPG") -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            video = root / "low-motion.avi"
            writer = cv2.VideoWriter(str(video), cv2.VideoWriter_fourcc(*codec), 10, SIZE)
            self.assertTrue(writer.isOpened())
            try:
                for i in range(13):
                    writer.write(view(pan(i * span / 12)))
            finally:
                writer.release()
            calibration_dir, validation_dir = root / "calibration", root / "validation"
            extract_keyframes(video, calibration_dir, frames=[1, 7, 13])
            extract_keyframes(video, validation_dir, frames=[4, 10])
            training = np.array([(x, y) for y in (15, 50) for x in (10, 25, 40, 55)])
            independent = np.array([(x, y) for y in (8, 60) for x in (65, 75, 85, 95)])
            for directory, metres in ((calibration_dir, training), (validation_dir, independent)):
                path, manifest = load_manifest(directory)
                for entry in manifest["keyframes"]:
                    index = entry["frame_index"]
                    matrix = REFERENCE @ np.linalg.inv(pan((index - 1) * span / 12))
                    pixels = project(np.linalg.inv(matrix), metres)
                    points = [
                        CalibrationPoint(str(i), tuple(p), tuple(m))
                        for i, (p, m) in enumerate(zip(pixels, metres, strict=True))
                    ]
                    destination = directory / f"calibration-{index}.json"
                    save_calibration(
                        destination,
                        calculate_homography(points),
                        frame_source=entry["image"],
                        frame_index=index,
                        image_size=SIZE,
                    )
                    entry.update(status="feito", calibration=destination.name)
                save_manifest(path, manifest)
            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr):
                report = process_video(
                    video, calibration_dir, root / "output", validation_dir=validation_dir
                )
            self.assertIn("inconclusiva", stderr.getvalue())
            self.assertEqual(report["lens"]["k1"], 0.0)
            self.assertEqual(report["lens_estimation"]["status"], "inconclusive")
            validation = report["independent_validation"]
            self.assertTrue(validation["complete"])
            self.assertTrue(validation["meets_error_targets"])
            self.assertLessEqual(validation["clicked"]["median_metres"], 1.0)
            self.assertLessEqual(validation["clicked"]["max_metres"], 2.0)
            self.assertEqual(report["summary"]["uncalibrated_frames"], 0)
            loaded = load_camera_calibration(root / "output" / "camera_calibration.json", video)
            self.assertEqual(loaded.lens.k1, 0.0)

    def test_video_report_validation_and_reload_use_final_matrices(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            video = root / "synthetic.avi"
            writer = cv2.VideoWriter(str(video), cv2.VideoWriter_fourcc(*"MJPG"), 10, SIZE)
            self.assertTrue(writer.isOpened())
            try:
                for index in range(1, 13):
                    writer.write(view(pan(index - 1)))
            finally:
                writer.release()
            reference_dir, validation_dir = root / "calibration", root / "validation"
            extract_keyframes(video, reference_dir, frames=[1, 12])
            extract_keyframes(video, validation_dir, frames=[4, 9])
            for directory in (reference_dir, validation_dir):
                path, manifest = load_manifest(directory)
                for entry in manifest["keyframes"]:
                    index = entry["frame_index"]
                    metres = np.array([[20, 15], [80, 15], [80, 50], [20, 50]])
                    matrix = REFERENCE @ np.linalg.inv(pan(index - 1))
                    pixels = project(np.linalg.inv(matrix), metres)
                    points = [
                        CalibrationPoint(str(i), tuple(p), tuple(m))
                        for i, (p, m) in enumerate(zip(pixels, metres, strict=True))
                    ]
                    calibration = calculate_homography(points)
                    destination = directory / f"calibration-{index}.json"
                    save_calibration(
                        destination,
                        calibration,
                        frame_source=entry["image"],
                        frame_index=index,
                        image_size=SIZE,
                    )
                    entry.update(status="feito", calibration=destination.name)
                save_manifest(path, manifest)
            original = (reference_dir / "manifest.json").read_bytes()
            report = process_video(
                video,
                reference_dir,
                root / "output",
                config=CameraMotionConfig(lens_k1=0.0),
                validation_dir=validation_dir,
            )
            self.assertEqual(report["summary"]["frames"], 12)
            self.assertEqual(report["summary"]["uncalibrated_frames"], 0)
            self.assertEqual(
                report["calibration_manifest_sha256"], hashlib.sha256(original).hexdigest()
            )
            validation = report["independent_validation"]
            self.assertTrue(validation["complete"])
            self.assertTrue(validation["meets_error_targets"])
            self.assertLess(validation["clicked"]["max_metres"], 0.2)
            self.assertEqual(original, (reference_dir / "manifest.json").read_bytes())
            self.assertEqual(report["frame_mask"], {"roi": None, "ignored": ()})
            self.assertEqual(report["lens_estimation"]["status"], "explicit")
            loaded = load_camera_calibration(root / "output" / "camera_calibration.json", video)
            self.assertEqual(len(loaded.entities_to_metre(5, [(100, 50, 120, 80)])), 1)
            capture = cv2.VideoCapture(str(root / "output" / "verification.mp4"))
            try:
                self.assertTrue(capture.isOpened())
                self.assertEqual(round(capture.get(cv2.CAP_PROP_FRAME_COUNT)), 12)
            finally:
                capture.release()
            # Final rejection must not be bypassed by the independent evaluation.
            estimator = MotionEstimator(SIZE, config=CameraMotionConfig(lens_k1=0.0))
            refs = [
                Keyframe(
                    i,
                    REFERENCE,
                    Features(np.empty((0, 2)), None),
                    np.empty((0, 2)),
                    np.empty((0, 2)),
                )
                for i in (1, 12)
            ]
            rejected = [
                FrameCalibration(i, None, (), None, None, "rejeitado") for i in range(1, 13)
            ]
            failed = evaluate_validation(
                estimator, rejected, refs, validation_dir, report["video_sha256"]
            )
            self.assertFalse(failed["complete"])
            self.assertFalse(failed["meets_error_targets"])
            self.assertIsNone(failed["clicked"])
            with self.assertRaisesRegex(ValueError, "quadros-chave"):
                evaluate_validation(
                    estimator, rejected, refs, reference_dir, report["video_sha256"]
                )
            with self.assertRaisesRegex(ValueError, "outro vídeo"):
                evaluate_validation(estimator, rejected, refs, validation_dir, "wrong")

    def test_invalid_validation_fails_before_processing_video(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            video = root / "synthetic.avi"
            writer = cv2.VideoWriter(str(video), cv2.VideoWriter_fourcc(*"MJPG"), 10, SIZE)
            self.assertTrue(writer.isOpened())
            try:
                for index in range(1, 7):
                    writer.write(view(pan(index - 1)))
            finally:
                writer.release()
            calibration_dir = root / "calibration"
            extract_keyframes(video, calibration_dir, frames=[1, 6])
            path, manifest = load_manifest(calibration_dir)
            for entry in manifest["keyframes"]:
                index = entry["frame_index"]
                metres = np.array([[20, 15], [80, 15], [80, 50], [20, 50]])
                matrix = REFERENCE @ np.linalg.inv(pan(index - 1))
                pixels = project(np.linalg.inv(matrix), metres)
                points = [
                    CalibrationPoint(str(i), tuple(p), tuple(m))
                    for i, (p, m) in enumerate(zip(pixels, metres, strict=True))
                ]
                destination = calibration_dir / f"calibration-{index}.json"
                save_calibration(
                    destination,
                    calculate_homography(points),
                    frame_source=entry["image"],
                    frame_index=index,
                    image_size=SIZE,
                )
                entry.update(status="feito", calibration=destination.name)
            save_manifest(path, manifest)

            overlap_dir = root / "overlap_validation"
            extract_keyframes(video, overlap_dir, frames=[1, 3])
            wrong_video_dir = root / "wrong_validation"
            extract_keyframes(video, wrong_video_dir, frames=[3])
            wpath, wmanifest = load_manifest(wrong_video_dir)
            wmanifest["video"]["sha256"] = "0" * 64
            save_manifest(wpath, wmanifest)

            for validation_dir, pattern in (
                (overlap_dir, "quadros-chave"),
                (wrong_video_dir, "outro vídeo"),
            ):
                with self.subTest(validation=validation_dir.name):
                    output = root / f"out_{validation_dir.name}"
                    with (
                        mock.patch("camera_motion.drift_report") as drift,
                        mock.patch("camera_motion.open_frames") as frames,
                        self.assertRaisesRegex(ValueError, pattern),
                    ):
                        process_video(
                            video,
                            calibration_dir,
                            output,
                            config=CameraMotionConfig(lens_k1=0.0),
                            write_video=False,
                            validation_dir=validation_dir,
                        )
                    drift.assert_not_called()
                    frames.assert_not_called()
                    self.assertFalse(output.exists())


class OutputCollisionTest(unittest.TestCase):
    def test_collisions_preserve_original_bytes_and_never_open_the_writer(self) -> None:
        for mode in ("direct", "relative", "symlink", "hardlink", "report"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                output = root / "result"
                output.mkdir()
                filename = "camera_calibration.json" if mode == "report" else "verification.mp4"
                original = (
                    output / filename
                    if mode in ("direct", "relative", "report")
                    else root / "source.mp4"
                )
                original.write_bytes(b"original video - must remain intact")
                if mode == "symlink":
                    try:
                        (output / filename).symlink_to(original)
                    except OSError as error:
                        self.skipTest(f"symlinks indisponíveis neste ambiente: {error}")
                elif mode == "hardlink":
                    os.link(original, output / filename)
                source = output / ".." / "result" / filename if mode == "relative" else original
                before = hashlib.sha256(original.read_bytes()).hexdigest()
                with (
                    mock.patch("camera_motion.load_keyframes") as load,
                    mock.patch("camera_motion.cv2.VideoWriter") as writer,
                    self.assertRaisesRegex(ValueError, "vídeo de entrada"),
                ):
                    process_video(source, root / "calibration", output)
                load.assert_not_called()
                writer.assert_not_called()
                self.assertEqual(hashlib.sha256(original.read_bytes()).hexdigest(), before)
                self.assertEqual(len(list(output.iterdir())), 1)

    def test_direct_writer_call_also_rejects_input_aliases(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder)
            video = output / "verification.mp4"
            video.write_bytes(b"keep original")
            with (
                mock.patch("camera_motion.cv2.VideoWriter") as writer,
                self.assertRaisesRegex(ValueError, "vídeo de entrada"),
            ):
                _write_verification(video, output, {}, MotionEstimator(SIZE), [])
            writer.assert_not_called()
            self.assertEqual(video.read_bytes(), b"keep original")

    def test_report_and_video_cannot_alias_each_other(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            video, report = root / "verification.mp4", root / "camera_calibration.json"
            video.write_bytes(b"existing output")
            os.link(video, report)
            with self.assertRaisesRegex(ValueError, "mesmo arquivo"):
                _check_output_collisions(root / "source.mp4", [report, video])
            self.assertEqual(report.read_bytes(), b"existing output")

    def test_no_video_checks_only_the_report_before_loading_calibration(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            original = root / "verification.mp4"
            original.write_bytes(b"keep original")
            (root / "calibration").mkdir()
            with (
                mock.patch(
                    "camera_motion.load_keyframes", side_effect=RuntimeError("reached loading")
                ),
                self.assertRaisesRegex(RuntimeError, "reached loading"),
            ):
                process_video(original, root / "calibration", root, write_video=False)
            self.assertEqual(original.read_bytes(), b"keep original")
            self.assertFalse((root / "camera_calibration.json").exists())

    def test_output_linked_to_calibration_validation_or_config_file_is_rejected(self) -> None:
        for mode in ("calib_hardlink", "calib_symlink", "validation_hardlink", "config_hardlink"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                video = root / "source.mp4"
                video.write_bytes(b"video bytes")
                calib = root / "calibration"
                calib.mkdir()
                calib_file = calib / "manifest.json"
                calib_file.write_bytes(b"precious calibration manifest")
                validation = root / "validation"
                validation.mkdir()
                validation_file = validation / "manifest.json"
                validation_file.write_bytes(b"precious validation manifest")
                config_file = root / "pipeline.json"
                config_file.write_text('{"camera_motion": {"lens_k1": 0.0}}\n', encoding="utf-8")
                output = root / "result"
                output.mkdir()
                report = output / "camera_calibration.json"

                target_map = {
                    "calib_hardlink": calib_file,
                    "calib_symlink": calib_file,
                    "validation_hardlink": validation_file,
                    "config_hardlink": config_file,
                }
                protected = target_map[mode]
                before = protected.read_bytes()
                if mode.endswith("symlink"):
                    try:
                        report.symlink_to(protected)
                    except OSError as error:
                        self.skipTest(f"symlinks indisponíveis neste ambiente: {error}")
                else:
                    os.link(protected, report)

                with (
                    mock.patch("camera_motion.load_keyframes") as load,
                    mock.patch("camera_motion.cv2.VideoWriter") as writer,
                ):
                    if mode == "config_hardlink":
                        stderr = io.StringIO()
                        with contextlib.redirect_stderr(stderr):
                            code = main(
                                [
                                    "--video",
                                    str(video),
                                    "--calibration",
                                    str(calib),
                                    "--output",
                                    str(output),
                                    "--config",
                                    str(config_file),
                                    "--no-video",
                                ]
                            )
                        self.assertEqual(code, 1)
                        self.assertIn("ERRO:", stderr.getvalue())
                    else:
                        with self.assertRaises(ValueError):
                            val_dir = validation if mode == "validation_hardlink" else None
                            process_video(
                                video,
                                calib,
                                output,
                                write_video=False,
                                validation_dir=val_dir,
                            )
                load.assert_not_called()
                writer.assert_not_called()
                self.assertEqual(protected.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()


def test_report_provenance_tracks_accepted_matrices(tmp_path):
    from exporter import CalibrationProvenance

    path = tmp_path / "camera_calibration.json"
    matrix = [[1, 0, 0], [0, 1, 0], [0, 0, 1]]
    sides = [
        {"keyframe": 1, "matches": 80, "inliers": 60},
        {"keyframe": 5, "matches": 70, "inliers": 0},
    ]
    frames = [
        {"sources": [{"keyframe": 1, "matches": 0, "inliers": 0}]},
        {"sources": sides, "next_keyframe_weight": 0.25, "disagreement_metres": 1.234},
        {"sources": sides},
        {"sources": sides, "next_keyframe_weight": 0.75},
    ]
    for index, frame in enumerate(frames, 1):
        frame["frame_index"] = index
        frame["matrix_undistorted_pixel_to_metre"] = matrix if index < 4 else None
    frames[1]["sources"] = [sides[0], {**sides[1], "inliers": 50}]
    report = {
        "schema_version": 1,
        "lens": {"width": 1920, "height": 1080, "k1": 0},
        "config": {"propagation_method": "orb_keyframe"},
        "frames": frames,
    }
    path.write_text(json.dumps(report), encoding="utf-8")
    assert load_camera_calibration(path, external=True).provenance == {
        1: CalibrationProvenance("keyframe"),
        2: CalibrationProvenance("propagated_blended", 1.234),
        3: CalibrationProvenance("propagated_single"),
    }

    report["config"]["propagation_method"] = "ground_flow"
    path.write_text(json.dumps(report), encoding="utf-8")
    assert load_camera_calibration(path, external=True).provenance == dict.fromkeys(
        (1, 2, 3), CalibrationProvenance()
    )

    del report["config"]
    path.write_text(json.dumps(report), encoding="utf-8")
    assert load_camera_calibration(path).provenance[1] == CalibrationProvenance()
    assert load_camera_calibration(path, external=True).provenance[1] == CalibrationProvenance(
        "precomputed"
    )
