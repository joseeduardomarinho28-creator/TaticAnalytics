import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from calibration import (
    CalibrationPoint,
    bbox_foot_to_metre,
    calculate_homography,
    field_geometry_issues,
    is_inside_field,
    load_calibration,
    orientation_issues,
    pixel_geometry_issues,
    pixel_to_metre,
    save_calibration,
)


class CalibrationTest(unittest.TestCase):
    def setUp(self):
        self.metre_points = np.float32(
            [[0, 0], [105, 0], [105, 68], [0, 68], [52.5, 0], [52.5, 68]]
        )
        pixel_corners = np.float32([[100, 100], [900, 120], [950, 650], [80, 680]])
        metre_corners = self.metre_points[:4]
        pixel_to_metre = cv2.getPerspectiveTransform(pixel_corners, metre_corners)
        self.pixel_points = cv2.perspectiveTransform(
            self.metre_points.reshape(-1, 1, 2), np.linalg.inv(pixel_to_metre)
        ).reshape(-1, 2)
        self.points = [
            CalibrationPoint(
                f"p{index}",
                tuple(float(value) for value in pixel),
                tuple(float(value) for value in metre),
            )
            for index, (pixel, metre) in enumerate(
                zip(self.pixel_points, self.metre_points, strict=True)
            )
        ]

    def test_calculates_pixel_to_metre_homography(self):
        result = calculate_homography(self.points)
        for pixel, expected in zip(self.pixel_points, self.metre_points, strict=True):
            actual = pixel_to_metre(result.matrix, *pixel)
            np.testing.assert_allclose(actual, expected, atol=0.02)
        self.assertLess(result.rmse_metres, 0.02)
        self.assertTrue(result.is_reliable())

    def test_uses_bottom_centre_of_bounding_box(self):
        result = calculate_homography(self.points)
        expected = pixel_to_metre(result.matrix, 500.0, 650.0)
        actual = bbox_foot_to_metre(result.matrix, 450.0, 400.0, 550.0, 650.0)
        np.testing.assert_allclose(actual, expected, atol=1e-6)

    def test_persists_complete_calibration(self):
        result = calculate_homography(self.points)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "calibration.json"
            save_calibration(
                path,
                result,
                frame_source="frame.jpg",
                frame_index=42,
                image_size=(1920, 1080),
            )
            payload = json.loads(path.read_text())
            loaded = load_calibration(path)
        self.assertEqual(1, payload["schema_version"])
        self.assertEqual(42, payload["frame_index"])
        self.assertEqual(6, len(payload["points"]))
        np.testing.assert_allclose(loaded.matrix, result.matrix)

    def test_rejects_too_few_points(self):
        with self.assertRaisesRegex(ValueError, "At least four"):
            calculate_homography(self.points[:3])

    def test_field_bounds(self):
        self.assertTrue(is_inside_field(0.0, 0.0))
        self.assertTrue(is_inside_field(105.0, 68.0))
        self.assertFalse(is_inside_field(-0.1, 34.0))
        self.assertTrue(is_inside_field(-0.1, 34.0, tolerance=0.2))

    def test_save_calibration_is_atomic_on_write_failure(self):
        result = calculate_homography(self.points)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "calibration.json"
            save_calibration(
                path,
                result,
                frame_source="frame.jpg",
                frame_index=1,
                image_size=(1920, 1080),
            )
            original_text = path.read_text(encoding="utf-8")

            with (
                mock.patch("calibration.os.replace", side_effect=OSError("disk full")),
                self.assertRaises(OSError),
            ):
                save_calibration(
                    path,
                    result,
                    frame_source="frame.jpg",
                    frame_index=2,
                    image_size=(1920, 1080),
                )

            self.assertEqual(original_text, path.read_text(encoding="utf-8"))
            self.assertEqual([path.name], [p.name for p in Path(directory).iterdir()])

    def test_orientation_issues_rejects_mirrored_and_rotated_calibrations(self):
        valid = calculate_homography(self.points)
        self.assertEqual([], orientation_issues(valid))

        # Top/bottom mirror (y -> 68 - y): RMSE is 0, 6/6 inliers, must be rejected.
        tb_points = [
            CalibrationPoint(p.name, p.pixel, (p.metre[0], 68.0 - p.metre[1])) for p in self.points
        ]
        tb_result = calculate_homography(tb_points)
        self.assertLess(tb_result.rmse_metres, 0.02)
        self.assertTrue(any("topo/base" in msg.lower() for msg in orientation_issues(tb_result)))

        # Left/right mirror (x -> 105 - x): RMSE is 0, 6/6 inliers, must be rejected.
        lr_points = [
            CalibrationPoint(p.name, p.pixel, (105.0 - p.metre[0], p.metre[1])) for p in self.points
        ]
        lr_result = calculate_homography(lr_points)
        self.assertLess(lr_result.rmse_metres, 0.02)
        self.assertTrue(
            any("esquerda/direita" in msg.lower() for msg in orientation_issues(lr_result))
        )

        # 180-degree rotation (both x and y inverted): det(J) > 0, RMSE 0, must still be rejected.
        rot_points = [
            CalibrationPoint(p.name, p.pixel, (105.0 - p.metre[0], 68.0 - p.metre[1]))
            for p in self.points
        ]
        rot_result = calculate_homography(rot_points)
        self.assertLess(rot_result.rmse_metres, 0.02)
        self.assertTrue(any("180" in msg for msg in orientation_issues(rot_result)))

    def test_geometry_issues_rejects_collinear_and_clustered_points(self):
        # 5 points on halfway line + 1 corner -> zero non-collinear quad
        collinear_metres = [
            (52.5, 0.0),
            (52.5, 24.85),
            (52.5, 34.0),
            (52.5, 43.15),
            (52.5, 68.0),
            (0.0, 0.0),
        ]
        self.assertTrue(field_geometry_issues(collinear_metres))

        # 6 points clustered inside the small goal area (5.5 m x 18.32 m)
        goal_area_metres = [
            (0.0, 24.84),
            (5.5, 24.84),
            (5.5, 43.16),
            (0.0, 43.16),
            (0.0, 30.34),
            (0.0, 37.66),
        ]
        self.assertTrue(field_geometry_issues(goal_area_metres))

        # Good realistic set: halfway line + left penalty box inner edge
        good_metres = [
            (52.5, 0.0),
            (52.5, 68.0),
            (52.5, 24.85),
            (52.5, 43.15),
            (16.5, 13.84),
            (16.5, 26.69),
            (16.5, 41.31),
        ]
        self.assertEqual([], field_geometry_issues(good_metres))

        # Clustered clicks in image pixels
        tiny_pixels = [(100.0, 100.0), (140.0, 100.0), (140.0, 140.0), (100.0, 140.0)]
        self.assertTrue(pixel_geometry_issues(tiny_pixels, (1920, 1080)))
        wide_pixels = [(180.0, 140.0), (1820.0, 160.0), (1900.0, 980.0), (40.0, 960.0)]
        self.assertEqual([], pixel_geometry_issues(wide_pixels, (1920, 1080)))


if __name__ == "__main__":
    unittest.main()
