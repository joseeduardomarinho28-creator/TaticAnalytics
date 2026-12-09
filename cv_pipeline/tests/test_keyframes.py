from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from calibrate_click import (
    Viewport,
    collect_clicks,
    compute_display_transform,
    resize_for_display,
)
from calibration import (
    DEFAULT_MAX_LOO_ERROR_METRES,
    DEFAULT_MAX_POINT_ERROR_METRES,
    DEFAULT_RANSAC_THRESHOLD_METRES,
    calculate_homography,
    draw_field_overlay,
    load_calibration,
    metre_to_pixel,
)
from field_model import FIELD_POINTS
from keyframes import (
    FIELD_MAP_FILENAME,
    POINT_CATALOG,
    POINT_DESCRIPTIONS,
    build_parser,
    default_output_dir,
    evaluate_calibration,
    extract_keyframes,
    load_manifest,
    parse_point_selection,
    reliability_issues,
    render_field_map,
    run_session,
    save_manifest,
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

    def test_append_preserves_completed_entries_and_existing_files(self):
        destination = self.root / "append"
        path = extract_keyframes(self.video_path, destination, frames=[1, 8])
        _, manifest = load_manifest(path)
        manifest["keyframes"][0].update(status="feito", calibration="saved.json")
        manifest["last_points"] = SAMPLE_POINT_NAMES
        save_manifest(path, manifest)
        (destination / "saved.json").write_text("keep calibration", encoding="utf-8")
        image = destination / manifest["keyframes"][0]["image"]
        before = image.read_bytes()
        extract_keyframes(self.video_path, destination, frames=[1, 4, 8], append=True)
        _, updated = load_manifest(path)
        self.assertEqual([e["frame_index"] for e in updated["keyframes"]], [1, 4, 8])
        self.assertEqual(updated["keyframes"][0], manifest["keyframes"][0])
        self.assertEqual(updated["last_points"], SAMPLE_POINT_NAMES)
        self.assertEqual(image.read_bytes(), before)
        self.assertEqual((destination / "saved.json").read_text(), "keep calibration")
        saved = path.read_bytes()
        extract_keyframes(self.video_path, destination, frames=[1, 4], append=True)
        self.assertEqual(path.read_bytes(), saved)

    def test_append_refuses_another_video_and_force(self):
        destination = self.root / "append-wrong"
        path = extract_keyframes(self.video_path, destination, frames=[1])
        _, manifest = load_manifest(path)
        manifest["video"]["sha256"] = "wrong"
        save_manifest(path, manifest)
        before = path.read_bytes()
        with self.assertRaisesRegex(ValueError, "outro vídeo"):
            extract_keyframes(self.video_path, destination, frames=[4], append=True)
        self.assertEqual(path.read_bytes(), before)
        with self.assertRaisesRegex(ValueError, "--force"):
            extract_keyframes(self.video_path, destination, frames=[4], append=True, force=True)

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
        # Declining confirmation keeps existing manifest intact.
        with self.assertRaises(RuntimeError):
            extract_keyframes(
                self.video_path, out_dir, frames=[1, 8], force=True, prompt_fn=lambda _m: "nao"
            )
        _, preserved = load_manifest(manifest_path)
        self.assertEqual([1, 3, 6, 8], [item["frame_index"] for item in preserved["keyframes"]])

        # Confirming force creates a backup (including old calibrations) and removes orphans.
        calib_dir = out_dir / "calibrations"
        calib_dir.mkdir(exist_ok=True)
        orphan = calib_dir / "frame_000003.json"
        orphan.write_text('{"old": true}\n', encoding="utf-8")

        extract_keyframes(
            self.video_path, out_dir, frames=[1, 8], force=True, prompt_fn=lambda _m: "sim"
        )
        _, updated = load_manifest(manifest_path)
        self.assertEqual([1, 8], [item["frame_index"] for item in updated["keyframes"]])
        self.assertFalse(orphan.exists())
        backups = list((out_dir / "backups").iterdir())
        self.assertEqual(1, len(backups))
        self.assertTrue((backups[0] / "manifest.json").is_file())
        self.assertTrue((backups[0] / "calibrations" / "frame_000003.json").is_file())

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
        self.assertGreaterEqual(len(issues), 3)
        self.assertTrue(any("inliers" in item for item in issues))
        self.assertTrue(any("RMSE" in item for item in issues))
        self.assertTrue(any("discrepante" in item.lower() for item in issues))

    def test_reliability_issues_blocks_outlier_individual_error_and_loo_with_pt_guidance(self):
        from calibration import CalibrationPoint, CalibrationResult

        metre_corners = np.float32([[0, 0], [105, 0], [105, 68], [0, 68]])
        pixel_corners = np.float32(
            [
                [1920 * 0.12, 1080 * 0.18],
                [1920 * 0.88, 1080 * 0.20],
                [1920 * 0.94, 1080 * 0.86],
                [1920 * 0.06, 1080 * 0.88],
            ]
        )
        h_p2m = cv2.getPerspectiveTransform(pixel_corners, metre_corners)
        names_8 = [
            "top_left_corner",
            "halfway_top",
            "center_circle_top",
            "center_circle_bottom",
            "left_penalty_top_inner",
            "left_penalty_bottom_inner",
            "left_arc_top",
            "left_arc_bottom",
        ]
        exact_clicks = [metre_to_pixel(h_p2m, *FIELD_POINTS[n].metre) for n in names_8]

        # Case A: 1 outlier with RMSE <= 1.0 m and 7/8 inliers -> blocks and names #5 halfway_top.
        out_clicks = list(exact_clicks)
        out_clicks[1] = (out_clicks[1][0] - 35.0, out_clicks[1][1] - 10.0)
        image = np.zeros((1080, 1920, 3), dtype=np.uint8)
        out_res, _ov, out_issues = evaluate_calibration(image, names_8, out_clicks)
        self.assertLessEqual(out_res.rmse_metres, 1.0)
        self.assertEqual(7, sum(out_res.inliers))
        joined_out = " ".join(out_issues)
        self.assertIn("#5", joined_out)
        self.assertIn("halfway_top", joined_out)
        self.assertIn("OUTLIER", joined_out)
        self.assertIn("m", joined_out)
        self.assertIn("R", joined_out)
        self.assertIn("pule", joined_out.lower())

        # Case B: All inliers & low RMSE, but 1 point exceeds max_point_error_metres.
        exact_pts = tuple(
            CalibrationPoint.from_field_point(FIELD_POINTS[n], px)
            for n, px in zip(names_8, exact_clicks, strict=True)
        )
        clean = calculate_homography(exact_pts)
        high_single = CalibrationResult(
            matrix=clean.matrix,
            points=clean.points,
            errors_metres=(0.1, 1.60, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1),
            inliers=(True,) * 8,
            ransac_threshold_metres=DEFAULT_RANSAC_THRESHOLD_METRES,
        )
        err_issues = reliability_issues(high_single, image_size=(1920, 1080))
        joined_err = " ".join(err_issues)
        self.assertIn("#5", joined_err)
        self.assertIn("halfway_top", joined_err)
        self.assertIn("1.60", joined_err)
        self.assertIn("R", joined_err)
        self.assertIn("pule", joined_err.lower())

        # Case C: Hidden error (all 8 inliers, each <= 1.25 m, RMSE <= 1.0 m, LOO > 3.0 m).
        hidden_clicks = list(exact_clicks)
        hidden_clicks[1] = (hidden_clicks[1][0] - 35.0, hidden_clicks[1][1] + 20.0)
        hid_res, _hov, hid_issues = evaluate_calibration(image, names_8, hidden_clicks)
        self.assertTrue(all(hid_res.inliers))
        self.assertLessEqual(hid_res.max_error_metres, DEFAULT_MAX_POINT_ERROR_METRES)
        joined_hid = " ".join(hid_issues)
        self.assertIn("#5", joined_hid)
        self.assertIn("halfway_top", joined_hid)
        self.assertIn("R", joined_hid)
        self.assertIn("pule", joined_hid.lower())

    def test_session_blocks_accept_when_single_click_is_discrepant_despite_low_rmse(self):
        out_dir = self.root / "discrepant_guard"
        manifest_path = extract_keyframes(self.video_path, out_dir, frames=[1])

        metre_corners = np.float32([[0, 0], [105, 0], [105, 68], [0, 68]])
        pixel_corners = np.float32(
            [
                [self.WIDTH * 0.12, self.HEIGHT * 0.18],
                [self.WIDTH * 0.88, self.HEIGHT * 0.20],
                [self.WIDTH * 0.94, self.HEIGHT * 0.86],
                [self.WIDTH * 0.06, self.HEIGHT * 0.88],
            ]
        )
        h_p2m = cv2.getPerspectiveTransform(pixel_corners, metre_corners)
        names_8 = [
            "top_left_corner",
            "halfway_top",
            "center_circle_top",
            "center_circle_bottom",
            "left_penalty_top_inner",
            "left_penalty_bottom_inner",
            "left_arc_top",
            "left_arc_bottom",
        ]
        good_clicks = [metre_to_pixel(h_p2m, *FIELD_POINTS[n].metre) for n in names_8]
        bad_clicks = list(good_clicks)
        # Displace #5 halfway_top (scaled to 320x180) so it becomes an OUTLIER with RMSE <= 1.0 m.
        bad_clicks[1] = (bad_clicks[1][0] - 35.0 / 6.0, bad_clicks[1][1] - 10.0 / 6.0)

        prompts = iter(["1, 5, 8, 9, 13, 14, 21, 22", ""])
        click_calls = iter([("confirm", bad_clicks), ("confirm", good_clicks)])
        seen_issues: list[list[str]] = []

        def fake_review(_ov, res, issues, _hdr):
            seen_issues.append(list(issues))
            if len(seen_issues) == 1:
                self.assertLessEqual(res.rmse_metres, 1.0)
                self.assertGreaterEqual(sum(res.inliers), 4)
            # Always tries to accept; discrepant attempt MUST be blocked and forced to redo.
            return "accept"

        run_session(
            manifest_path,
            prompt_fn=lambda _m: next(prompts),
            preview_fn=lambda _i, _h: "continue",
            click_fn=lambda _i, _p, _h: next(click_calls),
            review_fn=fake_review,
            show_map_fn=lambda: None,
        )
        self.assertEqual(2, len(seen_issues))
        self.assertTrue(seen_issues[0])
        joined = " ".join(seen_issues[0])
        self.assertIn("#5", joined)
        self.assertIn("halfway_top", joined)
        self.assertIn("R", joined)
        self.assertIn("pule", joined.lower())
        self.assertEqual([], seen_issues[1])
        _, manifest = load_manifest(manifest_path)
        self.assertEqual("feito", manifest["keyframes"][0]["status"])

    def test_cli_uses_calibration_threshold_constants_and_allows_overrides(self):
        parser = build_parser()
        defaults = parser.parse_args(["calibrate", "dummy"])
        self.assertEqual(DEFAULT_RANSAC_THRESHOLD_METRES, defaults.ransac_threshold)
        self.assertEqual(DEFAULT_MAX_POINT_ERROR_METRES, defaults.max_point_error)
        self.assertEqual(DEFAULT_MAX_LOO_ERROR_METRES, defaults.max_loo_error)

        custom = parser.parse_args(
            [
                "calibrate",
                "dummy",
                "--ransac-threshold",
                "1.5",
                "--max-point-error",
                "1.1",
                "--max-loo-error",
                "2.5",
            ]
        )
        self.assertEqual(1.5, custom.ransac_threshold)
        self.assertEqual(1.1, custom.max_point_error)
        self.assertEqual(2.5, custom.max_loo_error)

    def test_evaluate_calibration_rejects_mirrored_and_degenerate_and_draws_clicks(self):
        image = np.zeros((1080, 1920, 3), dtype=np.uint8)
        good_clicks = _synthetic_clicks(1920, 1080)
        res, overlay, issues = evaluate_calibration(image, SAMPLE_POINT_NAMES, good_clicks)
        self.assertEqual([], issues)
        base_overlay = draw_field_overlay(image, res.matrix)
        # Clicked points with labels must be drawn on top of the field overlay (A1 visual check).
        self.assertGreater(int(np.abs(overlay.astype(int) - base_overlay.astype(int)).sum()), 0)

        # A1: Top/bottom mirrored -> RMSE ~ 0, 6/6 inliers, must still be rejected.
        tb_names = [
            "bottom_left_corner",
            "bottom_right_corner",
            "top_right_corner",
            "top_left_corner",
            "halfway_bottom",
            "halfway_top",
        ]
        tb_res, _tb_ov, tb_issues = evaluate_calibration(image, tb_names, good_clicks)
        self.assertLess(tb_res.rmse_metres, 0.05)
        self.assertTrue(any("topo/base" in msg.lower() for msg in tb_issues))

        # A2: 5 on halfway line + 1 corner -> RMSE ~ 0, must still be rejected.
        src_m = np.float32([[0, 0], [65, 0], [65, 68], [0, 68]])
        dst_px = np.float32([[180, 140], [1820, 160], [1900, 980], [40, 960]])
        h_m2p = cv2.getPerspectiveTransform(src_m, dst_px)
        collinear_names = [
            "halfway_top",
            "halfway_bottom",
            "center_mark",
            "center_circle_top",
            "center_circle_bottom",
            "top_left_corner",
        ]
        collinear_m = np.float32([FIELD_POINTS[n].metre for n in collinear_names]).reshape(-1, 1, 2)
        collinear_px = [
            (float(x), float(y))
            for x, y in cv2.perspectiveTransform(collinear_m, h_m2p).reshape(-1, 2)
        ]
        _c_res, _c_ov, c_issues = evaluate_calibration(image, collinear_names, collinear_px)
        self.assertTrue(c_issues)

        # A2: 6 points only in small goal area -> must be rejected.
        goal_names = [
            "left_goal_area_top_goal_line",
            "left_goal_area_top_inner",
            "left_goal_area_bottom_inner",
            "left_goal_area_bottom_goal_line",
            "left_goalpost_top",
            "left_goalpost_bottom",
        ]
        goal_m = np.float32([FIELD_POINTS[n].metre for n in goal_names]).reshape(-1, 1, 2)
        goal_px = [
            (float(x), float(y)) for x, y in cv2.perspectiveTransform(goal_m, h_m2p).reshape(-1, 2)
        ]
        _g_res, _g_ov, g_issues = evaluate_calibration(image, goal_names, goal_px)
        self.assertTrue(g_issues)

    def test_corrupted_manifest_raises_clear_portuguese_error(self):
        out_dir = self.root / "corrupt"
        manifest_path = extract_keyframes(self.video_path, out_dir, count=2)
        manifest_path.write_text('{"schema_version": 1, "keyframes": [', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "corrompido"):
            load_manifest(manifest_path)

    def test_live_viewer_stays_open_during_point_selection_and_closes_cleanly(self):
        out_dir = self.root / "live_viewer"
        manifest_path = extract_keyframes(self.video_path, out_dir, frames=[1])
        good_clicks = _synthetic_clicks(self.WIDTH, self.HEIGHT)
        events: list[str] = []

        class FakeLiveViewer:
            def __init__(self, _image, _header, _field_map, **_kwargs):
                self.is_open = False

            def __enter__(self):
                self.is_open = True
                events.append("open")
                return self

            def __exit__(self, *_exc):
                self.is_open = False
                events.append("close")

            def reopen_frame(self):
                events.append("reopen_frame")

            def reopen_map(self):
                events.append("reopen_map")

        active_viewer: list[FakeLiveViewer] = []

        def factory(image, header, field_map, **kwargs):
            viewer = FakeLiveViewer(image, header, field_map, **kwargs)
            active_viewer.append(viewer)
            return viewer

        prompts = iter(["m", "v", "1, 2, 4, 3, 5, 6"])

        def fake_prompt(_msg):
            self.assertTrue(active_viewer[-1].is_open)
            events.append("prompt")
            return next(prompts)

        def fake_click(_img, _pts, _hdr):
            self.assertFalse(active_viewer[-1].is_open)
            events.append("click")
            return "confirm", good_clicks

        run_session(
            manifest_path,
            prompt_fn=fake_prompt,
            click_fn=fake_click,
            review_fn=lambda *_a: "accept",
            selection_viewer_factory=factory,
        )
        self.assertEqual(
            ["open", "prompt", "reopen_map", "prompt", "reopen_frame", "prompt", "close", "click"],
            events,
        )

    def test_recalibrating_done_frame_protects_work_with_confirmation_and_backup(self):
        out_dir = self.root / "protect_done"
        manifest_path = extract_keyframes(self.video_path, out_dir, frames=[1])
        good_clicks = _synthetic_clicks(self.WIDTH, self.HEIGHT)

        # First pass: calibrate frame 1 as "feito".
        run_session(
            manifest_path,
            prompt_fn=lambda _m: "1, 2, 4, 3, 5, 6",
            preview_fn=lambda _i, _h: "continue",
            click_fn=lambda _i, _p, _h: ("confirm", good_clicks),
            review_fn=lambda *_a: "accept",
            show_map_fn=lambda: None,
        )
        calib_path = out_dir / "calibrations" / "frame_000001.json"
        original_calib = calib_path.read_text(encoding="utf-8")

        # 1. Declining confirmation on --frames [1] leaves everything untouched.
        run_session(
            manifest_path,
            frames=[1],
            prompt_fn=lambda _m: "nao",
            preview_fn=lambda _i, _h: "continue",
            click_fn=lambda _i, _p, _h: ("confirm", good_clicks),
            review_fn=lambda *_a: "accept",
            show_map_fn=lambda: None,
        )
        _, m1 = load_manifest(manifest_path)
        self.assertEqual("feito", m1["keyframes"][0]["status"])
        self.assertEqual(original_calib, calib_path.read_text(encoding="utf-8"))

        # 2. Confirming --frames [1] and pressing P keeps "feito" and calibration intact.
        run_session(
            manifest_path,
            frames=[1],
            prompt_fn=lambda _m: "sim",
            preview_fn=lambda _i, _h: "skip",
            click_fn=lambda _i, _p, _h: ("skip", []),
            review_fn=lambda *_a: "skip",
            show_map_fn=lambda: None,
        )
        _, m2 = load_manifest(manifest_path)
        self.assertEqual("feito", m2["keyframes"][0]["status"])
        self.assertEqual(original_calib, calib_path.read_text(encoding="utf-8"))

        # 3. Confirming --frames [1] and accepting creates automatic backup before overwriting.
        prompts_overwrite = iter(["sim", ""])
        run_session(
            manifest_path,
            frames=[1],
            prompt_fn=lambda _m: next(prompts_overwrite),
            preview_fn=lambda _i, _h: "continue",
            click_fn=lambda _i, _p, _h: ("confirm", good_clicks),
            review_fn=lambda *_a: "accept",
            show_map_fn=lambda: None,
        )
        backups = list((out_dir / "backups").iterdir())
        self.assertGreaterEqual(len(backups), 1)
        self.assertTrue((backups[0] / "frame_000001.json").is_file())

        # 4. Rejecting a done frame requires confirmation; denying keeps calibration intact.
        prompts_reject_deny = iter(["sim", "", "nao"])
        decisions_deny = iter(["reject", "quit"])
        run_session(
            manifest_path,
            frames=[1],
            prompt_fn=lambda _m: next(prompts_reject_deny),
            preview_fn=lambda _i, _h: "continue",
            click_fn=lambda _i, _p, _h: ("confirm", good_clicks),
            review_fn=lambda *_a: next(decisions_deny),
            show_map_fn=lambda: None,
        )
        _, m3 = load_manifest(manifest_path)
        self.assertEqual("feito", m3["keyframes"][0]["status"])
        self.assertTrue(calib_path.is_file())

        # 5. Confirming rejection backs up the old calibration before marking rejected.
        prompts_reject_ok = iter(["sim", "", "sim"])
        run_session(
            manifest_path,
            frames=[1],
            prompt_fn=lambda _m: next(prompts_reject_ok),
            preview_fn=lambda _i, _h: "continue",
            click_fn=lambda _i, _p, _h: ("confirm", good_clicks),
            review_fn=lambda *_a: "reject",
            show_map_fn=lambda: None,
        )
        _, m4 = load_manifest(manifest_path)
        self.assertEqual("rejeitado", m4["keyframes"][0]["status"])
        self.assertIsNone(m4["keyframes"][0]["calibration"])
        self.assertFalse(calib_path.exists())
        reject_backups = [p for p in (out_dir / "backups").iterdir() if "rejeitado" in p.name]
        self.assertEqual(1, len(reject_backups))
        self.assertTrue((reject_backups[0] / "frame_000001.json").is_file())

    def test_session_blocks_degenerate_selection_before_clicking_and_blocks_mirrored_accept(self):
        out_dir = self.root / "guards"
        manifest_path = extract_keyframes(self.video_path, out_dir, frames=[1])
        good_clicks = _synthetic_clicks(self.WIDTH, self.HEIGHT)
        # Swap top and bottom clicks -> mirrored homography with RMSE ~ 0.
        mirrored_clicks = [
            good_clicks[3],
            good_clicks[2],
            good_clicks[1],
            good_clicks[0],
            good_clicks[5],
            good_clicks[4],
        ]
        # First prompt picks 5 on halfway line + 1 corner -> must be rejected BEFORE click_fn.
        prompts = iter(["5, 6, 7, 8, 9, 1", "1, 2, 4, 3, 5, 6", ""])
        click_calls = iter([("confirm", mirrored_clicks), ("confirm", good_clicks)])
        seen_issues: list[list[str]] = []

        def fake_review(_ov, _res, issues, _hdr):
            seen_issues.append(list(issues))
            # Always tries to accept; mirrored attempt MUST be blocked and forced to redo.
            return "accept"

        run_session(
            manifest_path,
            prompt_fn=lambda _m: next(prompts),
            preview_fn=lambda _i, _h: "continue",
            click_fn=lambda _i, _p, _h: next(click_calls),
            review_fn=fake_review,
            show_map_fn=lambda: None,
        )
        self.assertEqual(2, len(seen_issues))
        self.assertTrue(any("topo/base" in msg.lower() for msg in seen_issues[0]))
        self.assertEqual([], seen_issues[1])
        _, manifest = load_manifest(manifest_path)
        self.assertEqual("feito", manifest["keyframes"][0]["status"])

    def test_handles_keyboard_interrupt_and_eof_safely(self):
        for exc_type in (KeyboardInterrupt, EOFError):
            with self.subTest(exc_type=exc_type.__name__):
                out_dir = self.root / f"interrupt_{exc_type.__name__}"
                manifest_path = extract_keyframes(self.video_path, out_dir, frames=[1, 2])
                good_clicks = _synthetic_clicks(self.WIDTH, self.HEIGHT)
                call_count = 0

                def fake_prompt(_msg, err_cls=exc_type):
                    nonlocal call_count
                    call_count += 1
                    if call_count == 1:
                        return "1, 2, 4, 3, 5, 6"
                    raise err_cls()

                manifest = run_session(
                    manifest_path,
                    prompt_fn=fake_prompt,
                    preview_fn=lambda _i, _h: "continue",
                    click_fn=lambda _i, _p, _h, clicks=good_clicks: ("confirm", clicks),
                    review_fn=lambda *_a: "accept",
                    show_map_fn=lambda: None,
                )
                self.assertEqual("feito", manifest["keyframes"][0]["status"])
                self.assertEqual("pendente", manifest["keyframes"][1]["status"])
                _, reloaded = load_manifest(manifest_path)
                self.assertEqual("feito", reloaded["keyframes"][0]["status"])


class ViewportAndClickCallbackTest(unittest.TestCase):
    def test_viewport_zoom_anchors_cursor_and_pan_clamps(self):
        vp = Viewport.from_transform(compute_display_transform(1920, 1080, (960, 540)))
        ox_before, oy_before = vp.to_original(300.0, 200.0)
        zoomed = vp.zoom_at(2.5, 300.0, 200.0)
        self.assertAlmostEqual(2.5, zoomed.zoom, places=6)
        ox_after, oy_after = zoomed.to_original(300.0, 200.0)
        self.assertAlmostEqual(ox_before, ox_after, delta=1e-4)
        self.assertAlmostEqual(oy_before, oy_after, delta=1e-4)

        dx, dy = zoomed.to_display(ox_after, oy_after)
        self.assertAlmostEqual(300.0, dx, delta=1e-4)
        self.assertAlmostEqual(200.0, dy, delta=1e-4)

        panned = zoomed.pan_by_display(10000.0, 10000.0)
        x0, y0, vw, vh = panned.view_rect()
        self.assertGreaterEqual(x0, 0.0)
        self.assertGreaterEqual(y0, 0.0)
        self.assertLessEqual(x0 + vw, 1920.0 + 1e-6)
        self.assertLessEqual(y0 + vh, 1080.0 + 1e-6)

        img = np.zeros((1080, 1920, 3), dtype=np.uint8)
        rendered = zoomed.render(img)
        self.assertEqual((540, 960, 3), rendered.shape)

    def test_collect_clicks_subtracts_banner_height_and_confirms_skip_or_esc(self):
        image = np.zeros((1080, 1920, 3), dtype=np.uint8)
        captured_cb = {}
        rendered_heights: list[int] = []
        keys = iter([0, 0, ord("p"), ord("x"), 27, ord("x"), 13])

        def fake_set_mouse(_win, cb):
            captured_cb["fn"] = cb

        def fake_imshow(_win, canvas):
            rendered_heights.append(canvas.shape[0])

        step = 0

        def fake_wait_key(_delay):
            nonlocal step
            step += 1
            cb = captured_cb["fn"]
            banner_h = rendered_heights[-1] - 540
            if step == 1:
                # Click inside banner must be ignored.
                cb(cv2.EVENT_LBUTTONDOWN, 100, banner_h - 5, 0, None)
                # Click at image display (200, 100) -> window y = banner_h + 100.
                cb(cv2.EVENT_LBUTTONDOWN, 200, banner_h + 100, 0, None)
            elif step == 2:
                # Second point at display (400, 250).
                cb(cv2.EVENT_LBUTTONDOWN, 400, banner_h + 250, 0, None)
            return next(keys)

        with (
            mock.patch("calibrate_click.cv2.namedWindow"),
            mock.patch("calibrate_click.cv2.resizeWindow"),
            mock.patch("calibrate_click.cv2.setMouseCallback", side_effect=fake_set_mouse),
            mock.patch("calibrate_click.cv2.imshow", side_effect=fake_imshow),
            mock.patch("calibrate_click.cv2.waitKey", side_effect=fake_wait_key),
            mock.patch("calibrate_click.cv2.getWindowProperty", return_value=1.0),
            mock.patch("calibrate_click.cv2.destroyWindow"),
        ):
            action, clicks = collect_clicks(
                image,
                ["top_left_corner", "top_right_corner"],
                max_display_size=(960, 700),
                header="Quadro 1/1",
                allow_actions=True,
            )

        self.assertEqual("confirm", action)
        self.assertEqual(2, len(clicks))
        # Scale is 0.5 -> display (200, 100) must map to original (400, 200), NOT +banner.
        self.assertAlmostEqual(400.0, clicks[0][0], delta=1.0)
        self.assertAlmostEqual(200.0, clicks[0][1], delta=1.0)
        self.assertAlmostEqual(800.0, clicks[1][0], delta=1.0)
        self.assertAlmostEqual(500.0, clicks[1][1], delta=1.0)

    def test_collect_clicks_zoom_wheel_maps_click_to_original_pixels(self):
        image = np.zeros((1080, 1920, 3), dtype=np.uint8)
        captured_cb = {}
        rendered_heights: list[int] = []
        keys = iter([0, 13])

        def fake_set_mouse(_win, cb):
            captured_cb["fn"] = cb

        def fake_imshow(_win, canvas):
            rendered_heights.append(canvas.shape[0])

        step = 0

        def fake_wait_key(_delay):
            nonlocal step
            step += 1
            if step == 1:
                cb = captured_cb["fn"]
                banner_h = rendered_heights[-1] - 540
                # Zoom in twice anchored at display (300, 200) -> original (600, 400).
                cb(cv2.EVENT_MOUSEWHEEL, 300, banner_h + 200, 120 << 16, None)
                cb(cv2.EVENT_MOUSEWHEEL, 300, banner_h + 200, 120 << 16, None)
                # Click at the exact anchored display position -> must still map to (600, 400).
                cb(cv2.EVENT_LBUTTONDOWN, 300, banner_h + 200, 0, None)
            return next(keys)

        with (
            mock.patch("calibrate_click.cv2.namedWindow"),
            mock.patch("calibrate_click.cv2.resizeWindow"),
            mock.patch("calibrate_click.cv2.setMouseCallback", side_effect=fake_set_mouse),
            mock.patch("calibrate_click.cv2.imshow", side_effect=fake_imshow),
            mock.patch("calibrate_click.cv2.waitKey", side_effect=fake_wait_key),
            mock.patch("calibrate_click.cv2.getWindowProperty", return_value=1.0),
            mock.patch("calibrate_click.cv2.destroyWindow"),
        ):
            action, clicks = collect_clicks(
                image,
                ["top_left_corner"],
                max_display_size=(960, 700),
                header="Quadro 1/1",
                allow_actions=True,
            )

        self.assertEqual("confirm", action)
        self.assertAlmostEqual(600.0, clicks[0][0], delta=1.0)
        self.assertAlmostEqual(400.0, clicks[0][1], delta=1.0)


if __name__ == "__main__":
    unittest.main()
