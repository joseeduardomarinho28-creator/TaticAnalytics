from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from calibrate_click import compute_display_transform, resize_for_display
from calibration import calculate_homography, load_calibration
from field_model import FIELD_POINTS
from keyframes import (
    FIELD_MAP_FILENAME,
    POINT_CATALOG,
    POINT_DESCRIPTIONS,
    default_output_dir,
    extract_keyframes,
    load_manifest,
    parse_point_selection,
    reliability_issues,
    render_field_map,
    run_session,
    select_keyframe_indices,
    sha256_file,
    sha256_frame,
)
from video_io import FrameCountMismatchError

SAMPLE_POINT_NAMES = [
    "top_left_corner",
    "top_right_corner",
    "bottom_right_corner",
    "bottom_left_corner",
    "halfway_top",
    "halfway_bottom",
]


def _synthetic_clicks(width: int = 1920, height: int = 1080) -> list[tuple[float, float]]:
    """Generate exact pixel clicks for SAMPLE_POINT_NAMES under a known perspective."""
    metre_corners = np.float32([[0, 0], [105, 0], [105, 68], [0, 68]])
    pixel_corners = np.float32(
        [
            [width * 0.12, height * 0.18],
            [width * 0.88, height * 0.20],
            [width * 0.94, height * 0.86],
            [width * 0.06, height * 0.88],
        ]
    )
    h_p2m = cv2.getPerspectiveTransform(pixel_corners, metre_corners)
    h_m2p = np.linalg.inv(h_p2m)
    metres = np.float32([FIELD_POINTS[name].metre for name in SAMPLE_POINT_NAMES]).reshape(-1, 1, 2)
    pixels = cv2.perspectiveTransform(metres, h_m2p).reshape(-1, 2)
    return [(float(x), float(y)) for x, y in pixels]


class DisplayTransformTest(unittest.TestCase):
    def test_no_scaling_when_image_fits_screen(self):
        transform = compute_display_transform(800, 600, (1280, 720))
        self.assertEqual(1.0, transform.scale)
        self.assertEqual((800, 600), (transform.display_width, transform.display_height))
        self.assertEqual((123.5, 456.25), transform.to_original(123.5, 456.25))

    def test_scales_large_image_and_converts_clicks_to_original_pixels(self):
        image = np.zeros((1080, 1920, 3), dtype=np.uint8)
        for max_size in ((1280, 720), (1000, 800), (1600, 540)):
            with self.subTest(max_size=max_size):
                resized, transform = resize_for_display(image, max_size)
                self.assertLessEqual(transform.display_width, max_size[0])
                self.assertLessEqual(transform.display_height, max_size[1])
                self.assertEqual(
                    (transform.display_height, transform.display_width, 3), resized.shape
                )
                for ox, oy in ((0.0, 0.0), (960.0, 540.0), (1700.0, 900.0)):
                    dx, dy = transform.to_display(ox, oy)
                    rx, ry = transform.to_original(dx, dy)
                    self.assertAlmostEqual(ox, rx, delta=1e-6)
                    self.assertAlmostEqual(oy, ry, delta=1e-6)

    def test_clamps_out_of_bounds_display_clicks(self):
        transform = compute_display_transform(1920, 1080, (960, 540))
        self.assertEqual((0.0, 0.0), transform.to_original(-10, -5))
        self.assertEqual((1919.0, 1079.0), transform.to_original(2000, 2000))

    def test_scaled_clicks_produce_accurate_homography(self):
        from calibration import CalibrationPoint

        original_clicks = _synthetic_clicks(1920, 1080)
        transform = compute_display_transform(1920, 1080, (960, 540))
        # Simulate user clicking integer display coordinates and converting back to original pixels.
        recovered = [
            transform.to_original(*[round(v) for v in transform.to_display(x, y)])
            for x, y in original_clicks
        ]
        points = [
            CalibrationPoint.from_field_point(FIELD_POINTS[name], click)
            for name, click in zip(SAMPLE_POINT_NAMES, recovered, strict=True)
        ]
        result = calculate_homography(points)
        self.assertTrue(result.is_reliable())
        self.assertLess(result.rmse_metres, 0.15)


class KeyframeSelectionTest(unittest.TestCase):
    def test_default_selects_twelve_spaced_one_based_indices(self):
        indices = select_keyframe_indices(1248)
        self.assertEqual(12, len(indices))
        self.assertEqual(1, indices[0])
        self.assertEqual(1248, indices[-1])
        self.assertEqual(sorted(set(indices)), indices)

    def test_supports_count_interval_and_explicit_frames(self):
        self.assertEqual([1], select_keyframe_indices(50, count=1))
        self.assertEqual([1, 2, 3, 4], select_keyframe_indices(4, count=12))
        self.assertEqual([1, 6, 11], select_keyframe_indices(12, interval=5))
        self.assertEqual([2, 5, 10], select_keyframe_indices(12, frames=[10, 2, 5]))

    def test_rejects_invalid_selection_arguments(self):
        with self.assertRaises(ValueError):
            select_keyframe_indices(100, count=5, interval=10)
        with self.assertRaises(ValueError):
            select_keyframe_indices(10, frames=[0, 5])
        with self.assertRaises(ValueError):
            select_keyframe_indices(10, frames=[2, 2])
        with self.assertRaises(ValueError):
            select_keyframe_indices(10, interval=0)


class FieldCatalogAndParsingTest(unittest.TestCase):
    def test_catalog_covers_every_field_point(self):
        self.assertEqual(set(FIELD_POINTS), set(POINT_DESCRIPTIONS))
        self.assertEqual(len(FIELD_POINTS), len(POINT_CATALOG))
        self.assertEqual(list(range(1, len(FIELD_POINTS) + 1)), [i for i, _, _ in POINT_CATALOG])

    def test_parses_numbers_names_and_previous_selection(self):
        parsed = parse_point_selection("1, 2, 4, 3, halfway_top, 6")
        self.assertEqual(SAMPLE_POINT_NAMES, parsed)
        self.assertEqual(SAMPLE_POINT_NAMES, parse_point_selection("", previous=parsed))
        self.assertEqual(4, len(parse_point_selection("1 2 3 4", allow_four=True)))
        with self.assertRaises(ValueError):
            parse_point_selection("1, 2, 3, 4", allow_four=False)
        with self.assertRaises(ValueError):
            parse_point_selection("1, 1, 2, 3, 4, 5")
        with self.assertRaises(ValueError):
            parse_point_selection("1, 2, 3, 4, 5, 999")

    def test_render_field_map_and_default_output_dir(self):
        field_map = render_field_map()
        self.assertEqual((780, 1180, 3), field_map.shape)
        self.assertEqual(np.uint8, field_map.dtype)
        self.assertGreater(int(field_map.std()), 10)
        out_dir = default_output_dir(Path("teste_partida.mp4"))
        self.assertEqual(Path.home() / ".taticanalytics" / "calibration" / "teste_partida", out_dir)


class ExtractAndSessionTest(unittest.TestCase):
    WIDTH = 320
    HEIGHT = 180
    FRAME_COUNT = 8

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)
        self.video_path = self.root / "clip.avi"
        writer = cv2.VideoWriter(
            str(self.video_path),
            cv2.VideoWriter_fourcc(*"MJPG"),
            10.0,
            (self.WIDTH, self.HEIGHT),
        )
        if not writer.isOpened():
            self.skipTest("OpenCV build does not provide the MJPG test codec")
        for idx in range(self.FRAME_COUNT):
            frame = np.full((self.HEIGHT, self.WIDTH, 3), (30 + 20 * idx, 120, 40), dtype=np.uint8)
            cv2.putText(frame, str(idx + 1), (20, 90), cv2.FONT_HERSHEY_SIMPLEX, 2, (255, 255, 255))
            writer.write(frame)
        writer.release()

    def test_extracts_frames_hashes_map_and_protects_manifest(self):
        out_dir = self.root / "out"
        manifest_path = extract_keyframes(self.video_path, out_dir, count=4)
        _, manifest = load_manifest(manifest_path)

        self.assertEqual(sha256_file(self.video_path), manifest["video"]["sha256"])
        self.assertTrue((out_dir / FIELD_MAP_FILENAME).is_file())
        self.assertEqual([1, 3, 6, 8], [item["frame_index"] for item in manifest["keyframes"]])
        for item in manifest["keyframes"]:
            self.assertEqual("pendente", item["status"])
            self.assertIsNone(item["calibration"])
            self.assertEqual(manifest["video"]["sha256"], item["video_sha256"])
            reloaded = cv2.imread(str(out_dir / item["image"]))
            self.assertIsNotNone(reloaded)
            self.assertEqual(item["frame_sha256"], sha256_frame(reloaded))

        with self.assertRaises(FileExistsError):
            extract_keyframes(self.video_path, out_dir, count=4, force=False)
        extract_keyframes(self.video_path, out_dir, frames=[1, 8], force=True)
        _, updated = load_manifest(manifest_path)
        self.assertEqual([1, 8], [item["frame_index"] for item in updated["keyframes"]])

    def test_extract_propagates_frame_count_mismatch(self):
        metadata = mock.Mock(
            path=self.video_path,
            fps=10.0,
            width=self.WIDTH,
            height=self.HEIGHT,
            reported_frame_count=12,
        )
        with (
            mock.patch("keyframes.inspect_video", return_value=metadata),
            mock.patch("video_io.inspect_video", return_value=metadata),
            self.assertRaises(FrameCountMismatchError),
        ):
            extract_keyframes(self.video_path, self.root / "bad", count=2)

    def test_session_workflow_reuse_unreliable_retry_skip_quit_and_resume(self):
        out_dir = self.root / "session"
        manifest_path = extract_keyframes(self.video_path, out_dir, count=4)
        good_clicks = _synthetic_clicks(self.WIDTH, self.HEIGHT)
        bad_clicks = list(good_clicks)
        # Corrupt two clicks heavily so RMSE exceeds 1.0 m and calibration is unreliable.
        bad_clicks[4] = (good_clicks[4][0] + 60.0, good_clicks[4][1] + 50.0)
        bad_clicks[5] = (good_clicks[5][0] - 55.0, good_clicks[5][1] - 45.0)

        prompts = iter(["l", "m", "1, 2, 4, 3, 5, 6", "", ""])
        preview_actions = iter(["continue", "continue", "skip", "quit"])
        click_calls = iter(
            [
                ("confirm", good_clicks),  # frame 1: good
                ("confirm", bad_clicks),  # frame 3 attempt 1: unreliable
                ("confirm", good_clicks),  # frame 3 attempt 2: good
            ]
        )
        seen_issues: list[list[str]] = []
        review_decisions = iter(["accept", "accept", "accept"])
        map_shown = []

        def fake_review(_overlay, result, issues, _header):
            seen_issues.append(list(issues))
            decision = next(review_decisions)
            if issues:
                self.assertFalse(result.is_reliable())
            return decision

        run_session(
            out_dir,
            prompt_fn=lambda _msg: next(prompts),
            preview_fn=lambda _img, _hdr: next(preview_actions),
            click_fn=lambda _img, _pts, _hdr: next(click_calls),
            review_fn=fake_review,
            show_map_fn=lambda: map_shown.append(True),
        )

        self.assertEqual([True], map_shown)
        # Attempt 2 had reliability issues and was blocked from accepting despite "accept".
        self.assertEqual([], seen_issues[0])
        self.assertTrue(any("RMSE" in msg or "inliers" in msg for msg in seen_issues[1]))
        self.assertEqual([], seen_issues[2])

        _, mid_manifest = load_manifest(manifest_path)
        statuses = {item["frame_index"]: item["status"] for item in mid_manifest["keyframes"]}
        self.assertEqual({1: "feito", 3: "feito", 6: "pulado", 8: "pendente"}, statuses)
        self.assertEqual(SAMPLE_POINT_NAMES, mid_manifest["last_points"])
        loaded_calib = load_calibration(out_dir / mid_manifest["keyframes"][0]["calibration"])
        self.assertTrue(loaded_calib.is_reliable())

        # Resume session: only frame 8 should be visited; reject it visually.
        resumed_frames: list[str] = []
        run_session(
            manifest_path,
            prompt_fn=lambda _msg: "",  # reuses persisted last_points
            preview_fn=lambda _img, hdr: resumed_frames.append(hdr) or "continue",
            click_fn=lambda _img, _pts, _hdr: ("confirm", good_clicks),
            review_fn=lambda _ov, _res, _iss, _hdr: "reject",
            show_map_fn=lambda: None,
        )
        self.assertEqual(1, len(resumed_frames))
        self.assertIn("frame 8", resumed_frames[0])
        _, final_manifest = load_manifest(manifest_path)
        frame8 = final_manifest["keyframes"][-1]
        self.assertEqual("rejeitado", frame8["status"])
        self.assertIsNone(frame8["calibration"])
        self.assertIn("inspeção visual", frame8["rejection_reason"])

    def test_detects_corrupted_frame_hash_and_singular_homography(self):
        out_dir = self.root / "edge"
        manifest_path = extract_keyframes(self.video_path, out_dir, frames=[1, 2])

        # Frame 1: collinear clicks trigger ValueError; user marks rejected.
        collinear = [(10.0 * i, 50.0) for i in range(1, 7)]
        prompts = iter(["1, 2, 4, 3, 5, 6", "j"])
        run_session(
            manifest_path,
            frames=[1],
            prompt_fn=lambda _msg: next(prompts),
            preview_fn=lambda _img, _hdr: "continue",
            click_fn=lambda _img, _pts, _hdr: ("confirm", collinear),
            review_fn=lambda *_args: "accept",
            show_map_fn=lambda: None,
        )
        _, manifest = load_manifest(manifest_path)
        self.assertEqual("rejeitado", manifest["keyframes"][0]["status"])
        self.assertIn("homografia inválida", manifest["keyframes"][0]["rejection_reason"])

        # Frame 2: corrupt image on disk and ensure hash mismatch is caught.
        frame2_path = out_dir / manifest["keyframes"][1]["image"]
        tampered = np.zeros((self.HEIGHT, self.WIDTH, 3), dtype=np.uint8)
        cv2.imwrite(str(frame2_path), tampered)
        with self.assertRaisesRegex(ValueError, "Hash do quadro 2 diverge"):
            run_session(
                manifest_path,
                frames=[2],
                prompt_fn=lambda _msg: "s",
                preview_fn=lambda _img, _hdr: "quit",
                click_fn=lambda *_args: ("quit", []),
                review_fn=lambda *_args: "quit",
                show_map_fn=lambda: None,
            )

    def test_reliability_issues_explains_low_inliers_and_high_rmse(self):
        from calibration import CalibrationPoint, CalibrationResult

        pts = tuple(
            CalibrationPoint.from_field_point(FIELD_POINTS[name], (10.0 * i, 20.0 * i))
            for i, name in enumerate(SAMPLE_POINT_NAMES)
        )
        bad = CalibrationResult(
            matrix=np.eye(3, dtype=np.float64),
            points=pts,
            errors_metres=(2.5, 2.0, 1.5, 0.2, 0.1, 0.1),
            inliers=(False, False, False, True, True, True),
            ransac_threshold_metres=1.0,
        )
        issues = reliability_issues(bad, max_rmse_metres=1.0, min_inliers=4)
        self.assertEqual(2, len(issues))
        self.assertTrue(any("inliers" in item for item in issues))
        self.assertTrue(any("RMSE" in item for item in issues))


if __name__ == "__main__":
    unittest.main()
