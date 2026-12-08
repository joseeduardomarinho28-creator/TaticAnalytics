import json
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
    evaluate_held_out,
    evaluate_validation,
    load_camera_calibration,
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


def scene() -> np.ndarray:
    rng = np.random.default_rng(7)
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


def view(homography: np.ndarray) -> np.ndarray:
    return cv2.warpPerspective(scene(), homography, SIZE)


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
        self.assertEqual([r.matrix is None for r in checked], [False, True, True, True, False])
        self.assertAlmostEqual(errors[2], 0.33)
        self.assertAlmostEqual(errors[1], 0.0)
        self.assertIn("temporal", checked[2].reason)
        self.assertIsNotNone(results[2].matrix)  # Diagnostics use the unchanged input.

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
            validation = report["independent_validation"]
            self.assertTrue(validation["complete"])
            self.assertTrue(validation["meets_error_targets"])
            self.assertLess(validation["clicked"]["max_metres"], 0.2)
            self.assertEqual(original, (reference_dir / "manifest.json").read_bytes())
            self.assertEqual(report["frame_mask"], {"roi": None, "ignored": ()})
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


if __name__ == "__main__":
    unittest.main()
