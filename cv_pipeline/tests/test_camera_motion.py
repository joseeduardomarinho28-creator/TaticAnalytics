import sys
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from camera_motion import (
    CameraCalibration,
    Keyframe,
    Lens,
    MotionEstimator,
    evaluate_held_out,
    process_video,
    project,
)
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

    def test_refuses_to_write_inside_the_calibration_folder(self) -> None:
        with tempfile.TemporaryDirectory() as folder, self.assertRaises(ValueError):
            process_video("clip.mp4", folder, Path(folder) / "out")


if __name__ == "__main__":
    unittest.main()
