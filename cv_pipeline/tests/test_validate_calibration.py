import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from calibration import CalibrationPoint, calculate_homography, save_calibration
from camera_motion import CameraCalibration, Lens, project
from field_model import FIELD_POINTS
from keyframes import extract_keyframes, load_manifest, save_manifest
from validate_calibration import (
    KNOWN_DISTANCES,
    VALIDATION_FILENAME,
    ValidationPoint,
    _write_json_atomic,
    classify_clip_phase,
    classify_point_depth,
    classify_point_side,
    classify_segment_depth,
    classify_segment_side,
    collect_validation_clicks,
    evaluate_calibration,
    evaluate_camera_motion_held_out,
    evaluate_frame_points,
    evaluate_keyframe_leave_out,
    evaluate_matrix_orientation,
    evaluate_player_speeds,
    format_markdown_report,
    load_validation_dataset,
    main,
)


def _synthetic_homography(
    width: int = 1920, height: int = 1080, *, mirror_x: bool = False, mirror_y: bool = False
) -> np.ndarray:
    """Create a realistic perspective pixel->metre homography over a 105 x 68 m pitch."""
    metre_corners = np.float32([[0.0, 0.0], [105.0, 0.0], [105.0, 68.0], [0.0, 68.0]])
    px_corners = np.float32(
        [
            [width * 0.18, height * 0.20],
            [width * 0.82, height * 0.20],
            [width * 0.94, height * 0.86],
            [width * 0.06, height * 0.86],
        ]
    )
    if mirror_x:
        px_corners = px_corners[[1, 0, 3, 2]]
    if mirror_y:
        px_corners = px_corners[[3, 2, 1, 0]]
    return cv2.getPerspectiveTransform(px_corners, metre_corners).astype(np.float64)


def _metre_to_raw_pixel(
    matrix: np.ndarray, metre: tuple[float, float], lens: Lens | None = None
) -> tuple[float, float]:
    inv = np.linalg.inv(matrix)
    undist = project(inv, np.array([[metre[0], metre[1]]], dtype=np.float64))
    raw = undist[0] if lens is None else lens.distort(undist)[0]
    return float(raw[0]), float(raw[1])


def _write_synthetic_video(path: Path, *, frames: int = 6, width: int = 640, height: int = 360):
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 30.0, (width, height))
    assert writer.isOpened()
    try:
        for idx in range(frames):
            img = np.full((height, width, 3), (40 + idx * 10, 120, 40), dtype=np.uint8)
            writer.write(img)
    finally:
        writer.release()


class _DummyViewer(contextlib.AbstractContextManager):
    def __init__(self, *_args, **_kwargs) -> None:
        pass

    def reopen_frame(self) -> None:
        pass

    def reopen_map(self) -> None:
        pass

    def __exit__(self, *_exc) -> None:
        return None


class KnownDistancesCatalogTest(unittest.TestCase):
    def test_official_fifa_dimensions_match_field_model(self):
        by_id = {spec.id: spec for spec in KNOWN_DISTANCES}
        self.assertAlmostEqual(by_id["center_circle_radius_top"].official_metres, 9.15, places=3)
        self.assertAlmostEqual(
            by_id["center_circle_diameter_vertical"].official_metres, 18.30, places=3
        )
        self.assertAlmostEqual(by_id["left_penalty_depth_top"].official_metres, 16.50, places=3)
        self.assertAlmostEqual(by_id["left_penalty_width_inner"].official_metres, 40.32, places=3)
        self.assertAlmostEqual(by_id["left_goal_area_depth_top"].official_metres, 5.50, places=3)
        self.assertAlmostEqual(by_id["left_goal_area_width_inner"].official_metres, 18.32, places=3)
        self.assertAlmostEqual(
            by_id["left_penalty_mark_to_goal_center"].official_metres, 11.00, places=3
        )
        self.assertAlmostEqual(by_id["left_goal_width"].official_metres, 7.32, places=3)
        self.assertAlmostEqual(by_id["right_goal_width"].official_metres, 7.32, places=3)
        self.assertAlmostEqual(by_id["halfway_line_full"].official_metres, 68.00, places=3)
        self.assertAlmostEqual(by_id["sideline_top_left_half"].official_metres, 52.50, places=3)

    def test_region_and_phase_classifiers(self):
        self.assertEqual(classify_point_depth(13.84), "longe")
        self.assertEqual(classify_point_depth(34.0), "meio")
        self.assertEqual(classify_point_depth(54.16), "perto")
        self.assertEqual(classify_point_side(16.5), "esquerda")
        self.assertEqual(classify_point_side(52.5), "meio_campo")
        self.assertEqual(classify_point_side(88.5), "direita")

        self.assertEqual(classify_segment_depth(0.0, 24.85), "longe")
        self.assertEqual(classify_segment_depth(34.0, 34.0), "meio")
        self.assertEqual(classify_segment_depth(43.15, 68.0), "perto")
        self.assertEqual(classify_segment_depth(13.84, 54.16), "transversal")

        self.assertEqual(classify_segment_side(0.0, 16.5), "esquerda")
        self.assertEqual(classify_segment_side(52.5, 52.5), "meio_campo")
        self.assertEqual(classify_segment_side(88.5, 105.0), "direita")
        self.assertEqual(classify_segment_side(43.35, 61.65), "atravessa_meio")

        self.assertEqual(classify_clip_phase(1, 1200), "inicio")
        self.assertEqual(classify_clip_phase(600, 1200), "meio")
        self.assertEqual(classify_clip_phase(1150, 1200), "fim")


class FrameEvaluationTest(unittest.TestCase):
    def test_exact_projection_and_midpoint_penalty_mark_distance(self):
        matrix = _synthetic_homography()
        lens = Lens(1920, 1080, -0.03)
        names = [
            "top_left_corner",
            "halfway_top",
            "center_mark",
            "center_circle_top",
            "center_circle_bottom",
            "left_penalty_top_goal_line",
            "left_penalty_top_inner",
            "left_penalty_bottom_inner",
            "left_goal_area_top_goal_line",
            "left_goal_area_top_inner",
            "left_goal_area_bottom_inner",
            "left_goal_area_bottom_goal_line",
            "left_penalty_mark",
            "left_goalpost_top",
            "left_goalpost_bottom",
        ]
        vpoints = [
            ValidationPoint(
                name=n,
                pixel=_metre_to_raw_pixel(matrix, FIELD_POINTS[n].metre, lens=lens),
                metre=FIELD_POINTS[n].metre,
                quality=FIELD_POINTS[n].quality,
            )
            for n in names
        ]
        pt_rows, dist_rows, excluded = evaluate_frame_points(
            100, matrix, vpoints, lens=lens, total_frames=300
        )
        self.assertEqual(excluded, [])
        self.assertEqual(len(pt_rows), len(names))
        self.assertTrue(all(row["error_metres"] < 0.01 for row in pt_rows))
        by_id = {row["id"]: row for row in dist_rows}
        self.assertIn("left_penalty_mark_to_goal_center", by_id)
        self.assertIn("left_goal_width", by_id)
        self.assertIn("left_goal_area_depth_top", by_id)
        self.assertIn("center_circle_radius_top", by_id)
        self.assertAlmostEqual(
            by_id["left_penalty_mark_to_goal_center"]["measured_metres"], 11.0, places=2
        )
        self.assertTrue(all(row["abs_error_metres"] < 0.01 for row in dist_rows))

    def test_excludes_points_used_in_keyframe_calibration(self):
        matrix = _synthetic_homography()
        names = [
            "halfway_top",
            "center_mark",
            "center_circle_top",
            "left_goalpost_top",
            "left_goalpost_bottom",
        ]
        vpoints = [
            ValidationPoint(
                name=n,
                pixel=_metre_to_raw_pixel(matrix, FIELD_POINTS[n].metre),
                metre=FIELD_POINTS[n].metre,
            )
            for n in names
        ]
        pt_rows, dist_rows, excluded = evaluate_frame_points(
            1,
            matrix,
            vpoints,
            excluded_point_names=("halfway_top", "center_circle_top"),
        )
        self.assertEqual(excluded, ["center_circle_top", "halfway_top"])
        self.assertEqual(
            {row["name"] for row in pt_rows},
            {"center_mark", "left_goalpost_top", "left_goalpost_bottom"},
        )
        self.assertEqual([row["id"] for row in dist_rows], ["left_goal_width"])

    def test_detects_target_failure_on_perturbed_calibration(self):
        matrix = _synthetic_homography()
        # Scale metres by 1.25x on x so 16.5 m reads as 20.625 m (4.125 m error > 2 m)
        bad_matrix = np.diag([1.25, 1.0, 1.0]) @ matrix
        names = ["left_penalty_top_goal_line", "left_penalty_top_inner"]
        vpoints = [
            ValidationPoint(
                name=n,
                pixel=_metre_to_raw_pixel(matrix, FIELD_POINTS[n].metre),
                metre=FIELD_POINTS[n].metre,
            )
            for n in names
        ]
        _pt_rows, dist_rows, _ = evaluate_frame_points(10, bad_matrix, vpoints)
        self.assertEqual(len(dist_rows), 1)
        self.assertAlmostEqual(dist_rows[0]["abs_error_metres"], 4.125, places=2)
        self.assertAlmostEqual(dist_rows[0]["rel_error_pct"], 25.0, places=1)


class OrientationAndLeaveOutTest(unittest.TestCase):
    def test_orientation_check_passes_normal_and_catches_mirrored(self):
        normal = _synthetic_homography()
        self.assertEqual(evaluate_matrix_orientation(normal, (1920, 1080)), [])

        mx = _synthetic_homography(mirror_x=True)
        self.assertTrue(evaluate_matrix_orientation(mx, (1920, 1080)))

        my = _synthetic_homography(mirror_y=True)
        self.assertTrue(evaluate_matrix_orientation(my, (1920, 1080)))

        rot180 = _synthetic_homography(mirror_x=True, mirror_y=True)
        self.assertTrue(evaluate_matrix_orientation(rot180, (1920, 1080)))

    def test_keyframe_leave_out_runs_on_eight_point_keyframe(self):
        matrix = _synthetic_homography()
        names = [
            "top_left_corner",
            "halfway_top",
            "halfway_bottom",
            "center_circle_top",
            "center_circle_bottom",
            "left_penalty_top_inner",
            "left_penalty_bottom_inner",
            "left_arc_top",
        ]
        cal_pts = [
            CalibrationPoint.from_field_point(
                FIELD_POINTS[n], _metre_to_raw_pixel(matrix, FIELD_POINTS[n].metre)
            )
            for n in names
        ]
        cal = calculate_homography(cal_pts)
        summary = evaluate_keyframe_leave_out({1: cal}, total_frames=100)
        self.assertIsNotNone(summary["points"]["overall"])
        self.assertIsNotNone(summary["distances"]["overall"])
        self.assertLess(summary["points"]["overall"]["max_metres"], 0.05)
        self.assertLess(summary["distances"]["overall"]["max_metres"], 0.05)


class PlayerSpeedCheckTest(unittest.TestCase):
    def test_distinguishes_plausible_sprint_from_spike(self):
        matrix = _synthetic_homography()
        lens = Lens(1920, 1080, 0.0)
        fps = 30.0
        n_frames = 35
        matrices = {i: matrix for i in range(1, n_frames + 1)}
        camera_cal = CameraCalibration(lens, matrices)

        # Player 1 runs smoothly at 7.0 m/s = 25.2 km/h along y=34 m
        # Player 2 jumps 2.0 m in a single frame (216 km/h spike) at frame 10
        frames_payload = []
        for fi in range(1, n_frames + 1):
            x1_m = 20.0 + (fi - 1) * (7.0 / fps)
            px1, py1 = _metre_to_raw_pixel(matrix, (x1_m, 34.0))
            x2_m = 40.0 if fi < 10 else 42.0
            px2, py2 = _metre_to_raw_pixel(matrix, (x2_m, 40.0))
            frames_payload.append(
                {
                    "frame_index": fi,
                    "detections": [
                        {
                            "track_id": 1,
                            "class_name": "person",
                            "xyxy_px": [px1 - 10, py1 - 40, px1 + 10, py1],
                        },
                        {
                            "track_id": 2,
                            "class_name": "person",
                            "xyxy_px": [px2 - 10, py2 - 40, px2 + 10, py2],
                        },
                    ],
                }
            )
        continuity = {fi: (0.25 if fi == 10 else 0.01) for fi in range(1, n_frames + 1)}
        stats = evaluate_player_speeds(
            camera_cal,
            {"frames": frames_payload},
            fps=fps,
            continuity_by_frame=continuity,
        )
        self.assertEqual(stats["spikes_above_threshold"], 1)
        self.assertEqual(stats["spikes_with_high_continuity_015m"], 1)
        self.assertAlmostEqual(stats["top_spikes"][0]["speed_kmh"], 216.0, places=0)
        by_tid = {row["track_id"]: row for row in stats["top_tracks_windowed"]}
        self.assertAlmostEqual(by_tid[1]["speed_kmh"], 25.2, places=1)


class CollectAndEndToEndCliTest(unittest.TestCase):
    def test_atomic_json_preserves_previous_version_on_replace_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / VALIDATION_FILENAME
            _write_json_atomic(path, {"frames": [1]})
            before = path.read_bytes()
            with (
                patch("validate_calibration.os.replace", side_effect=OSError("replace failed")),
                self.assertRaisesRegex(OSError, "replace failed"),
            ):
                _write_json_atomic(path, {"frames": [1, 2]})
            self.assertEqual(path.read_bytes(), before)
            self.assertEqual(list(path.parent.iterdir()), [path])
            _write_json_atomic(path, {"frames": [1, 2]})
            self.assertEqual(json.loads(path.read_bytes()), {"frames": [1, 2]})

    def test_collect_rejects_calibration_outputs_before_inspecting_video(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(io.StringIO()):
            root = Path(tmp)
            cal_dir = root / "calibration"
            cal_dir.mkdir()
            other_cal_dir = root / "other_calibration"
            other_cal_dir.mkdir()
            (other_cal_dir / "manifest.json").write_text("{}", encoding="utf-8")
            protected_points = other_cal_dir / VALIDATION_FILENAME
            protected_points.write_bytes(b"original dataset")
            args = ["collect", "--video", str(root / "clip.avi"), "--frames", "1"]

            with patch("validate_calibration.inspect_video") as inspect:
                with self.assertRaises(SystemExit) as error:
                    main([*args, "--output", str(other_cal_dir)])
                self.assertEqual(error.exception.code, 2)
                for dest in (cal_dir, cal_dir / "nested", other_cal_dir):
                    with self.subTest(dest=dest):
                        self.assertEqual(
                            main([*args, "--calibration", str(cal_dir), "--output", str(dest)]),
                            1,
                        )
                inspect.assert_not_called()

            self.assertEqual(protected_points.read_bytes(), b"original dataset")
            self.assertEqual(list(cal_dir.iterdir()), [])

    def test_collect_rejects_invalid_frame_points_before_opening_video(self):
        base_args = [
            "collect",
            "--video",
            "clip.avi",
            "--calibration",
            "calibration",
            "--frames",
            "1,2",
        ]
        for presets in (
            ["1,5,8"],
            ["x:5,8"],
            ["0:5,8"],
            ["3:5,8"],
            ["1:5,5"],
            ["1:5"],
            ["1:5,unknown"],
            ["1:5,8", "1:5,8"],
        ):
            with (
                self.subTest(presets=presets),
                patch("validate_calibration.collect_validation_clicks") as collect,
                contextlib.redirect_stderr(io.StringIO()) as stderr,
            ):
                args = [arg for preset in presets for arg in ("--frame-points", preset)]
                self.assertEqual(main([*base_args, *args]), 1)
                self.assertTrue(stderr.getvalue().startswith("ERRO:"))
                collect.assert_not_called()

    def test_noisy_tangency_is_reported_while_noisy_intersection_fails(self):
        frames = [
            {
                "frame_index": 1,
                "matrix_undistorted_pixel_to_metre": np.eye(3).tolist(),
            },
        ]
        names = ["center_circle_left", "center_mark", "center_circle_top"]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cam_path = root / "camera_calibration.json"
            cam_path.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "lens": {"width": 105, "height": 68, "k1": 0.0},
                        "frames": frames,
                    }
                ),
                encoding="utf-8",
            )
            val_path = root / VALIDATION_FILENAME
            for noise, expected_pass in ((0.1, True), (5.0, False)):
                with self.subTest(intersection_noise=noise):
                    clicks = []
                    for name, offset in zip(names, (-8.0, 0.0, noise), strict=True):
                        x, y = FIELD_POINTS[name].metre
                        clicks.append({"name": name, "pixel": [x + offset, y - abs(offset)]})
                    val_path.write_text(
                        json.dumps(
                            {
                                "schema_version": 1,
                                "frames": [{"frame_index": 1, "points": clicks}],
                            }
                        ),
                        encoding="utf-8",
                    )
                    report = evaluate_calibration(
                        camera_calibration_path=cam_path, validation_path=val_path
                    )
                    summary = report["camera_motion_independent"]
                    for kind, count in (("points", 2), ("distances", 1)):
                        self.assertEqual(summary[kind]["overall"]["count"], count)
                        self.assertIs(summary[kind]["meets_targets"], expected_pass)
                        tangent = summary["tangency"][kind]
                        self.assertGreater(tangent["overall"]["max_metres"], 2)
                        self.assertNotIn("meets_targets", tangent)

            md_path = root / "report.md"
            buffer = io.BytesIO()
            with (
                io.TextIOWrapper(buffer, encoding="cp1252") as stdout,
                contextlib.redirect_stdout(stdout),
            ):
                self.assertEqual(
                    main(
                        [
                            "evaluate",
                            "--camera-calibration",
                            str(cam_path),
                            "--validation",
                            str(val_path),
                            "--markdown-output",
                            str(md_path),
                        ]
                    ),
                    0,
                )
                stdout.flush()
                self.assertIn(b"mediana <= 1,0 m", buffer.getvalue())
            self.assertIn("mediana ≤ 1,0 m", md_path.read_text(encoding="utf-8"))

    def test_collect_resume_and_evaluate_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            video = root / "clip.avi"
            _write_synthetic_video(video, frames=6, width=640, height=360)

            calib_dir = root / "calibration"
            manifest_path = extract_keyframes(video, calib_dir, frames=[1, 6])
            _, manifest = load_manifest(manifest_path)

            matrix = _synthetic_homography(width=640, height=360)
            kf_names = [
                "halfway_top",
                "halfway_bottom",
                "center_circle_top",
                "center_circle_bottom",
                "left_penalty_top_inner",
                "left_penalty_bottom_inner",
                "left_arc_top",
                "left_arc_bottom",
            ]
            for entry in manifest["keyframes"]:
                fi = entry["frame_index"]
                pts = [
                    CalibrationPoint.from_field_point(
                        FIELD_POINTS[n], _metre_to_raw_pixel(matrix, FIELD_POINTS[n].metre)
                    )
                    for n in kf_names
                ]
                res = calculate_homography(pts)
                rel_cal = f"calibrations/frame_{fi:06d}.json"
                save_calibration(
                    calib_dir / rel_cal,
                    res,
                    frame_source=entry["image"],
                    frame_index=fi,
                    image_size=(640, 360),
                )
                entry["calibration"] = rel_cal
                entry["status"] = "feito"
            save_manifest(manifest_path, manifest)

            # Build camera_calibration.json matching the video
            cam_path = root / "camera_calibration.json"
            cam_payload = {
                "schema_version": 1,
                "video_sha256": manifest["video"]["sha256"],
                "video": manifest["video"],
                "lens": {"width": 640, "height": 360, "k1": 0.0},
                "summary": {"keyframes": [1, 6]},
                "frames": [
                    {
                        "frame_index": fi,
                        "matrix_undistorted_pixel_to_metre": matrix.tolist(),
                        "continuity_error_metres": 0.0 if fi > 1 else None,
                    }
                    for fi in range(1, 7)
                ],
            }
            cam_path.write_text(json.dumps(cam_payload), encoding="utf-8")

            # Collect validation clicks on keyframe 1 (unseen points) and non-keyframe 3
            val_dir = root / "validation"
            prompts = iter(["", ""])  # accept presets for frame 1 and frame 3

            def fake_collect(_img, names, **_kwargs):
                clicks = [_metre_to_raw_pixel(matrix, FIELD_POINTS[n].metre) for n in names]
                return "confirm", clicks

            saved_path = collect_validation_clicks(
                video,
                val_dir,
                frames=[1, 3],
                frame_points={
                    1: [
                        "halfway_top",
                        "left_goalpost_top",
                        "left_goalpost_bottom",
                        "left_penalty_mark",
                    ],
                    3: [
                        "left_goalpost_top",
                        "left_goalpost_bottom",
                        "left_penalty_mark",
                        "center_mark",
                        "center_circle_top",
                    ],
                },
                calibration_dir=calib_dir,
                prompt_fn=lambda _p: next(prompts),
                collect_fn=fake_collect,
                review_fn=lambda *_args: "accept",
                viewer_factory=_DummyViewer,
            )
            self.assertEqual(saved_path, val_dir / VALIDATION_FILENAME)
            dataset = load_validation_dataset(saved_path)
            self.assertEqual([fr.frame_index for fr in dataset.frames], [1, 3])
            # Frame 1 preset included halfway_top (used in calibration), so it must be filtered out
            self.assertNotIn("halfway_top", [p.name for p in dataset.frames[0].points])

            # Resuming with same frames should not prompt again
            collect_validation_clicks(
                video,
                val_dir,
                frames=[1, 3],
                prompt_fn=lambda _p: (_ for _ in ()).throw(AssertionError("should not prompt")),
                collect_fn=fake_collect,
                review_fn=lambda *_args: "accept",
                viewer_factory=_DummyViewer,
            )

            # Evaluate end-to-end
            report = evaluate_calibration(
                calibration_dir=calib_dir,
                camera_calibration_path=cam_path,
                validation_path=val_dir,
                video_path=video,
                overlay_dir=root / "overlays",
            )
            self.assertTrue(
                report["single_frame_independent"]["raw_homography_k1_0"]["distances"][
                    "meets_targets"
                ]
            )
            self.assertTrue(report["camera_motion_independent"]["distances"]["meets_targets"])
            self.assertEqual(report["camera_motion_independent"]["evaluated_non_keyframes"], [3])
            self.assertEqual(report["camera_motion_independent"]["skipped_keyframes"], [1])
            self.assertEqual(report["orientation"]["camera_motion"]["passed"], 6)
            self.assertGreaterEqual(len(report["visual_overlays"]), 2)
            md = format_markdown_report(report)
            self.assertIn("Relatório de validação da calibração (TA-59)", md)
            self.assertIn("Largura do gol esquerda", md)

            # CLI rejects writing report into protected calibration dir
            rc = main(
                [
                    "evaluate",
                    "--calibration",
                    str(calib_dir),
                    "--json-output",
                    str(calib_dir / "report.json"),
                ]
            )
            self.assertEqual(rc, 1)

    def test_held_out_keyframes_evaluation_handles_static_textured_clip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            video = root / "textured.avi"
            width, height = 640, 360
            rng = np.random.default_rng(42)
            base = rng.integers(30, 225, size=(height, width, 3), dtype=np.uint8)
            writer = cv2.VideoWriter(
                str(video), cv2.VideoWriter_fourcc(*"MJPG"), 30.0, (width, height)
            )
            assert writer.isOpened()
            try:
                for _ in range(3):
                    writer.write(base)
            finally:
                writer.release()

            calib_dir = root / "calibration"
            manifest_path = extract_keyframes(video, calib_dir, frames=[1, 2, 3])
            _, manifest = load_manifest(manifest_path)

            matrix = _synthetic_homography(width=width, height=height)
            kf_names = [
                "halfway_top",
                "halfway_bottom",
                "center_circle_top",
                "center_circle_bottom",
                "left_penalty_top_inner",
                "left_penalty_bottom_inner",
                "left_arc_top",
                "left_arc_bottom",
            ]
            for entry in manifest["keyframes"]:
                fi = entry["frame_index"]
                pts = [
                    CalibrationPoint.from_field_point(
                        FIELD_POINTS[n], _metre_to_raw_pixel(matrix, FIELD_POINTS[n].metre)
                    )
                    for n in kf_names
                ]
                res = calculate_homography(pts)
                rel_cal = f"calibrations/frame_{fi:06d}.json"
                save_calibration(
                    calib_dir / rel_cal,
                    res,
                    frame_source=entry["image"],
                    frame_index=fi,
                    image_size=(width, height),
                )
                entry["calibration"] = rel_cal
                entry["status"] = "feito"
            save_manifest(manifest_path, manifest)

            held = evaluate_camera_motion_held_out(calib_dir)
            self.assertEqual(held["keyframes_evaluated"], [1, 2, 3])
            self.assertEqual(held["uncalibrated_keyframes"], [])
            self.assertEqual(held["extrapolated_keyframes"], [1, 3])
            self.assertLess(held["distances"]["overall"]["max_metres"], 0.1)
            self.assertLess(held["points"]["overall"]["max_metres"], 0.1)


if __name__ == "__main__":
    unittest.main()
