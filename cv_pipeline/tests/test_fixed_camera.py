"""Synthetic checks of the optional fixed-camera method (TA-222): every pose is known."""

import io
import json
import math
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace
from typing import ClassVar
from unittest import mock

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tracker_fixtures import TrackerYamlFixtureMixin

import camera_motion
import fixed_camera as fixed
import pipeline_cli
from camera_motion import Lens, MotionEstimator, load_camera_calibration, process_video
from config import (
    CameraMotionConfig,
    ConfigError,
    DetectionConfig,
    ExportConfig,
    PipelineConfig,
    TeamConfig,
    load_config,
)
from exporter import CalibrationProvenance
from inbox_publish import _publish_calibration
from keyframes import sha256_file
from pipeline import run_pipeline
from pipeline_checkpoint import check_calibration_input, resolve_calibration
from video_io import FrameMask, PixelRect

SIZE = (1920, 1200)
POSITION = np.array([54.0, 142.0, 50.0])
LENS = Lens(*SIZE, -0.03)
MIDFIELD = np.array([*np.radians([5.0, 26.0, -0.2]), math.log(3150)])
LEFT_AREA = np.array([*np.radians([-15.0, 24.0, 0.2]), math.log(3400)])
METHOD = CameraMotionConfig(propagation_method="fixed_camera")
CONFIG_FILE = Path(__file__).resolve().parents[1] / "configs" / "camera.fixed_camera.json"


def turned(view, degrees: float) -> np.ndarray:
    return view + np.array([math.radians(degrees), 0, 0, 0])


def draw_lines(view, lens=LENS, position=POSITION) -> np.ndarray:
    """White-line evidence of a pose, drawn from the pitch model."""
    image = np.zeros((lens.height, lens.width), np.uint8)
    camera = fixed.camera_of(position, view, lens)
    template = fixed.pitch_template(0.25)
    centre = (lens.width / 2, lens.height / 2)
    ends = [template.points + s * 0.13 * template.tangents for s in (-1, 1)]
    ideal = [fixed.project_metres(camera, e)[0] for e in ends]
    near = np.all([np.abs(p - centre).max(axis=1) < 0.8 * lens.width for p in ideal], axis=0)
    a, b = (np.rint(lens.distort(p[near]) * 16).astype(int) for p in ideal)
    for start, end in zip(a.tolist(), b.tolist(), strict=True):
        cv2.line(image, start, end, 200, 3, cv2.LINE_AA, 4)
    return image


def worst_metres(first, second, position=POSITION, lens=LENS) -> float:
    """Largest distance between two poses over the pitch that the first one sees."""
    x, y = np.meshgrid(np.linspace(20, lens.width - 20, 12), np.linspace(20, lens.height - 20, 9))
    pixels = lens.undistort(np.c_[x.ravel(), y.ravel()])
    a, b = (fixed.camera_of(position, v, lens).to_ground(pixels) for v in (first, second))
    inside = ((a >= 0) & (a <= (105, 68))).all(axis=1)
    return float(np.linalg.norm(a - b, axis=1)[inside].max())


def tracks_between(old, new) -> tuple[np.ndarray, np.ndarray]:
    """Exact grass points of two poses, as Lucas-Kanade would report them."""
    grid = np.stack(np.meshgrid(np.linspace(100, 1800, 9), np.linspace(250, 1100, 7)), -1)
    grid = grid.reshape(-1, 2)
    metres = fixed.camera_of(POSITION, old, LENS).to_ground(LENS.undistort(grid))
    moved = fixed.project_metres(fixed.camera_of(POSITION, new, LENS), metres)[0]
    return grid.astype(np.float32), LENS.distort(moved).astype(np.float32)


class PoseTest(unittest.TestCase):
    def test_a_frame_is_found_by_search_and_the_next_one_by_motion(self):
        second = turned(MIDFIELD, 0.4)
        frames = [
            fixed.Evidence(1, draw_lines(MIDFIELD)),
            fixed.Evidence(2, draw_lines(second), tracks_between(MIDFIELD, second)),
        ]
        poses, motions = fixed.solve_frames(frames, POSITION, LENS)
        self.assertEqual([poses[i].origin for i in (1, 2)], ["search", "motion"])
        self.assertLess(worst_metres(MIDFIELD, poses[1].view), 0.15)
        self.assertLess(worst_metres(second, poses[2].view), 0.15)
        self.assertIsNone(motions[1])
        self.assertIsNotNone(motions[2])

    def test_empty_frame_has_no_pose_and_is_not_filled(self):
        blank = np.zeros((SIZE[1], SIZE[0]), np.uint8)
        still = tracks_between(MIDFIELD, MIDFIELD)
        frames = [fixed.Evidence(1, draw_lines(MIDFIELD)), fixed.Evidence(2, blank, still)]
        poses, _ = fixed.solve_frames(frames, POSITION, LENS)
        self.assertEqual(list(poses), [1])
        results = fixed.calibrate_frames(poses, POSITION, LENS, 2)
        self.assertIsNone(results[1].matrix)
        self.assertEqual(results[1].reason, "linhas do campo insuficientes")

    def test_one_line_alone_is_refused(self):
        lines = draw_lines(MIDFIELD)
        lines[:, :640] = 0
        lines[:, 760:] = 0  # the halfway line and a bit of the circle are left
        quality = fixed.measure_quality(fixed.Evidence(1, lines), POSITION, MIDFIELD, LENS)
        self.assertFalse(quality.accepted)

    def test_a_degenerate_fit_costs_one_frame_and_not_the_clip(self):
        frames = [fixed.Evidence(1, draw_lines(MIDFIELD))]
        with mock.patch.object(fixed, "relocate", side_effect=np.linalg.LinAlgError):
            self.assertEqual(fixed.solve_frames(frames, POSITION, LENS)[0], {})


class StartTest(unittest.TestCase):
    def test_position_and_lens_are_recovered_from_white_lines_only(self):
        frames = [
            fixed.Evidence(i + 1, draw_lines(turned(view, 2.0 * i - 4)))
            for i, view in enumerate((MIDFIELD, LEFT_AREA, MIDFIELD, LEFT_AREA, MIDFIELD))
        ]
        with mock.patch.object(fixed, "LINE_STARTS", fixed.LINE_STARTS[:1]):
            found = fixed.estimate_camera(frames, SIZE)
        self.assertLess(np.linalg.norm(found.position - POSITION), 0.6)
        self.assertAlmostEqual(found.lens.k1, LENS.k1, delta=0.004)

    def test_extra_views_recover_position_and_lens_when_uniform_sample_is_blank(self):
        # With 23 frames the first 12 samples have odd indices. Only the
        # intermediate frames contain enough evidence to fit the real solver.
        blank = np.zeros((SIZE[1], SIZE[0]), np.uint8)
        landmarks = {
            2 * (i + 1): draw_lines(turned(view, 2.0 * i - 4))
            for i, view in enumerate((MIDFIELD, LEFT_AREA, MIDFIELD, LEFT_AREA, MIDFIELD))
        }
        dense = [fixed.Evidence(i, landmarks.get(i, blank)) for i in range(1, 24)]
        with self.assertRaises(fixed.InsufficientLines):
            fixed.estimate_camera(dense[::2], SIZE)
        recovered = fixed.estimate_camera(dense, SIZE)
        self.assertGreaterEqual(len(recovered.frames), fixed.MIN_POSITION_FRAMES)
        self.assertTrue(set(recovered.frames).issubset(landmarks))
        self.assertLess(np.linalg.norm(recovered.position - POSITION), 0.6)
        self.assertAlmostEqual(recovered.lens.k1, LENS.k1, delta=0.004)

    def test_without_lines_it_stops_and_says_what_to_use(self):
        blank = np.zeros((SIZE[1], SIZE[0]), np.uint8)
        with self.assertRaisesRegex(ValueError, "quadros-chave"):
            fixed.estimate_camera([fixed.Evidence(i, blank) for i in range(1, 7)], SIZE)


class TimeTest(unittest.TestCase):
    def check(self, poses, motions, cut=None):
        """The time check exactly as ``process_fixed_camera`` runs it."""
        estimator = MotionEstimator(SIZE, FrameMask(), METHOD)
        start = fixed.CameraEstimate(POSITION, LENS, [1], [0.0])
        with (
            mock.patch.object(fixed, "sample_evidence", return_value=([], cut)),
            mock.patch.object(fixed, "prefix_samples", return_value=[]),
            mock.patch.object(fixed, "estimate_camera", return_value=start),
            mock.patch.object(fixed, "solve_frames", return_value=(poses, motions)),
        ):
            found = fixed.process_fixed_camera("unused.mp4", estimator, 60)
        self.assertEqual(estimator.lens, LENS)
        return found

    def setUp(self):
        quality = fixed.Quality(100, 100, 3, 2, 1.0, 0.1)
        self.views = {i: turned(MIDFIELD, 0.05 * i) for i in range(1, 61)}
        self.poses = {i: fixed.Pose(v, quality, "motion") for i, v in self.views.items()}
        self.motions = {1: None} | {
            i: fixed.ground_motion(tracks_between(self.views[i - 1], self.views[i]), LENS)
            for i in range(2, 61)
        }
        self.quality = quality

    def test_segments_never_compare_across_gaps(self):
        rows = [
            SimpleNamespace(frame_index=i, matrix=m) for i, m in enumerate([1, 1, None, 1, 1], 1)
        ]
        a, gap, b = fixed.stability_segments(rows, [None, 0.2, 5, 7, 0.3])
        self.assertEqual(a["steps_over_20cm"], 0)
        self.assertIsNone(gap["p95_m"])
        self.assertEqual((b["max_m"], b["steps_over_20cm"]), (0.3, 1))

    def test_retry_only_samples_the_first_shot(self):
        estimator = MotionEstimator(SIZE, FrameMask(), METHOD)
        start = fixed.CameraEstimate(POSITION, LENS, [1], [0.0])
        with (
            mock.patch.object(fixed, "sample_evidence", return_value=([], 31)),
            mock.patch.object(fixed, "prefix_samples", return_value=[]) as read,
            mock.patch.object(
                fixed, "estimate_camera", side_effect=[fixed.InsufficientLines(), start]
            ),
            mock.patch.object(fixed, "solve_frames", return_value=(self.poses, self.motions)),
        ):
            _, _, info = fixed.process_fixed_camera("test", estimator, 60)
        self.assertTrue(info["retried_initialization"])
        self.assertEqual([c.args[2:] for c in read.call_args_list], [(30, 12), (30, 23)])

    def test_mirror_and_singular_pose_leave_no_matrix(self):
        for matrix in (np.array([[-0.05, 0, 100], [0, 0.05, 0], [0, 0, 1]]), np.zeros((3, 3))):
            with mock.patch.object(fixed.Camera, "ground_homography", return_value=matrix):
                result = fixed.calibrate_frames(self.poses, POSITION, LENS, 1)[0]
                self.assertIsNone(result.matrix)
                self.assertTrue(result.reason)

    def test_cut_ends_the_shot_even_with_good_later_poses(self):
        with redirect_stderr(io.StringIO()) as warning:
            results, errors, info = self.check(self.poses, self.motions, 31)
        self.assertEqual(warning.getvalue().count("possível corte"), 1)
        self.assertIn("quadro 31", warning.getvalue())
        self.assertIn("Sem calibração", warning.getvalue())
        self.assertIn("quadro 60", warning.getvalue())
        self.assertEqual(info["suspected_cut_frame"], 31)
        self.assertEqual(len(errors), 60)
        self.assertEqual([r.frame_index for r in results if r.matrix is None], list(range(31, 61)))

    def test_no_cut_warning_for_missing_motion(self):
        with redirect_stderr(io.StringIO()) as warning:
            self.check(self.poses, self.motions | {30: None, 31: None})
        self.assertNotIn("corte", warning.getvalue())

    def test_cut_and_pan(self):
        a = np.random.default_rng(42).integers(40, 130, (180, 320, 3), dtype=np.uint8)
        self.assertFalse(fixed.likely_cut(a, np.roll(a, 2, axis=1)))
        self.assertTrue(fixed.likely_cut(a, np.full_like(a, 230)))

    def test_isolated_jump_is_refused_and_not_filled(self):
        self.poses[30] = fixed.Pose(turned(self.views[30], 0.6), self.quality, "motion")
        results, errors, _ = self.check(self.poses, self.motions)
        self.assertGreater(errors[29], 1.0)
        self.assertEqual([r.frame_index for r in results if r.matrix is None], [30])

    def test_frame_without_any_measured_neighbour_is_refused(self):
        results, _, _ = self.check(self.poses, self.motions | {30: None, 31: None})
        self.assertEqual([r.frame_index for r in results if r.matrix is None], [30])

    def test_a_clip_without_accepted_frames_is_an_error(self):
        with self.assertRaisesRegex(ValueError, "nenhum quadro"):
            self.check({}, {})


class ConfigTest(unittest.TestCase):
    def test_the_default_did_not_change(self):
        self.assertEqual(CameraMotionConfig().propagation_method, "orb_keyframe")
        self.assertNotIn("fixed_camera", asdict(CameraMotionConfig()))

    def test_the_example_file_turns_the_method_on_and_changes_nothing_else(self):
        self.assertEqual(load_config(CONFIG_FILE), PipelineConfig(camera_motion=METHOD))

    def test_a_manual_lens_is_refused_instead_of_ignored(self):
        with self.assertRaisesRegex(ConfigError, "lens_k1"):
            CameraMotionConfig(propagation_method="fixed_camera", lens_k1=-0.03)

    def test_method_and_calibration_path_must_agree(self):
        on, off = PipelineConfig(camera_motion=METHOD), PipelineConfig()
        with tempfile.TemporaryDirectory() as folder:
            keyframes = Path(folder)
            (keyframes / "manifest.json").write_text("{}", encoding="utf-8")
            self.assertEqual(check_calibration_input(None, on), "fixed_camera")
            self.assertEqual(check_calibration_input(keyframes, off), "keyframes")
            for path, config in ((None, off), (keyframes, on)):
                with self.subTest(path=path), self.assertRaises(ValueError):
                    check_calibration_input(path, config)
            for path, config in ((None, None), (keyframes, METHOD)):
                with self.subTest(process=path), self.assertRaises(ValueError):
                    process_video("missing.mp4", path, keyframes / "out", config=config)

    def test_both_command_lines_still_ask_for_the_calibration_by_default(self):
        for main, extra in ((pipeline_cli.main, ["--output", "o.json"]), (camera_motion.main, [])):
            stderr = io.StringIO()
            with self.subTest(main=main.__module__), redirect_stderr(stderr):
                try:
                    code = main(["--video", "missing.mp4", *extra])
                except SystemExit as error:
                    code = error.code
                self.assertNotEqual(code, 0)
                self.assertRegex(stderr.getvalue(), "calibration is required|pasta de calibração")


class LensInputTest(unittest.TestCase):
    def load(self, lens):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "camera_calibration.json"
            frames = [{"frame_index": 1, "matrix_undistorted_pixel_to_metre": None}]
            payload = {"schema_version": 1, "lens": lens, "frames": frames}
            path.write_text(json.dumps(payload), encoding="utf-8")
            return load_camera_calibration(path).lens

    def test_old_files_still_load(self):
        self.assertEqual(self.load({"width": 640, "height": 360, "k1": 0}), Lens(640, 360, 0))
        self.assertEqual(self.load({"width": 640, "height": 360}), Lens(640, 360))

    def test_a_lens_that_would_give_wrong_metres_is_refused(self):
        good = {"width": 640, "height": 360, "k1": -0.03}
        for bad in (
            None,
            {"k1": 0.0},
            good | {"k1": float("nan")},
            good | {"k1": "0"},
            good | {"k1": None},
            good | {"k1": True},
            good | {"k1": 3},
            good | {"k2": 0.1},
            good | {"width": 0},
            good | {"height": 360.5},
        ):
            with self.subTest(lens=bad), self.assertRaises(ValueError):
                self.load(bad)


# A rendered clip that goes through the real video, calibration and export code.

CLIP_FRAMES = 8
PEOPLE = {
    10: (31.0, 22.0),
    20: (36.0, 48.0),
    11: (39.0, 30.0),
    21: (55.0, 8.0),
}  # the last one near the right edge
BALL = (20.0, 60.0)  # near the left edge
SHIRTS = {1: (230, 40, 20), 2: (20, 220, 230)}  # BGR


def clip_camera(index: int) -> fixed.Camera:
    return fixed.camera_of(POSITION, turned(LEFT_AREA, 0.7 * index), LENS)


def to_pixel(index: int, metres) -> np.ndarray:
    ideal = fixed.project_metres(clip_camera(index), np.array([metres], float))[0]
    return LENS.distort(ideal)[0]


def player_box(index: int, track: int) -> tuple[float, float, float, float]:
    x, y = to_pixel(index, PEOPLE[track])
    return (x - 14, y - 60, x + 14, y)


def render_clip(path: Path) -> None:
    """Textured pitch seen through the distorted lens, plus two coloured teams."""
    scale, margin = 24, 12  # texture pixels per metre, metres around the pitch
    shape = (68 + 2 * margin) * scale, (105 + 2 * margin) * scale
    noise = np.random.default_rng(7).integers(0, 40, (shape[0] // 24, shape[1] // 24), np.uint8)
    noise = cv2.resize(noise, shape[::-1], interpolation=cv2.INTER_CUBIC)
    texture = np.dstack([60 + noise // 3, 125 + noise, 55 + noise // 3]).astype(np.uint8)
    for line in fixed.FIELD_POLYLINES:
        points = np.rint((np.array(line) + margin) * scale).astype(np.int32)
        cv2.polylines(texture, [points], False, (245, 245, 245), 4, cv2.LINE_AA)
    width, height = SIZE
    x, y = np.meshgrid(np.arange(width), np.arange(height))
    pixels = LENS.undistort(np.c_[x.ravel(), y.ravel()])
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 25.0, SIZE)
    if not writer.isOpened():
        raise unittest.SkipTest("OpenCV MJPG codec unavailable")
    for index in range(1, CLIP_FRAMES + 1):
        ground = (clip_camera(index).to_ground(pixels) + margin) * scale
        columns, rows = (ground[:, k].reshape(height, width).astype(np.float32) for k in (0, 1))
        frame = cv2.remap(texture, columns, rows, cv2.INTER_LINEAR, borderValue=(90, 90, 90))
        for track in PEOPLE:
            left, top, right, bottom = (round(v) for v in player_box(index, track))
            cv2.rectangle(frame, (left, top), (right, bottom), SHIRTS[track // 10], -1)
        writer.write(frame)
    writer.release()


class _People:
    names: ClassVar[dict[int, str]] = {0: "ball", 1: "player"}

    def __init__(self) -> None:
        self.index = 0

    def track(self, _frame, **_kwargs):
        self.index += 1
        x, y = to_pixel(self.index, BALL)
        boxes = [list(player_box(self.index, t)) for t in PEOPLE] + [[x - 4, y - 4, x + 4, y + 4]]
        found = SimpleNamespace(xyxy=boxes, cls=[1] * 4 + [0], conf=[0.9] * 5, id=[*PEOPLE, 90])
        return [SimpleNamespace(boxes=found, names=self.names)]


class EndToEndTest(TrackerYamlFixtureMixin, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.root = Path(folder.name)
        cls.video = cls.root / "clip.avi"
        render_clip(cls.video)
        cls.config = PipelineConfig(
            detection=DetectionConfig(ball_tile_size=0, ball_max_box_ratio=0.05),
            export=ExportConfig(min_player_trail_frames=2),
            team=TeamConfig(fit_frames=5, min_samples_to_fit=4),
            camera_motion=METHOD,
        )
        cls.work = cls.root / "work"
        # Eight similar views say little about the position, so this clip starts close to it.
        # StartTest covers the real first guess, with more varied views.
        starts = mock.patch.object(fixed, "LINE_STARTS", ((53.0, 138.0, 48.0),))
        sample = mock.patch.object(fixed, "SAMPLE_FRAMES", 5)
        with starts, sample, redirect_stdout(io.StringIO()):
            resolve_calibration(
                calibration_path=None,
                video_path=cls.video,
                video_sha256=sha256_file(cls.video),
                config=cls.config,
                frame_mask=FrameMask(),
                work_dir=cls.work,
                resume=False,
                write_calibration_video=True,
                config_path=None,
            )
        cls.path = cls.work / "camera_motion" / "camera_calibration.json"
        cls.report = json.loads(cls.path.read_text(encoding="utf-8"))

    def run_with(self, config, calibration, output, **kwargs):
        return run_pipeline(
            self.video,
            calibration,
            self.root / output,
            detector=_People(),
            config=config,
            device="cpu",
            progress_every=0,
            **kwargs,
        )

    def exported(self, output):
        """Largest error in metres of the people and of the ball in the exported JSON."""
        frames = json.loads((self.root / output).read_text(encoding="utf-8"))["frames"]
        errors = {"player": [], "ball": []}
        for frame in frames:
            for e in frame["entities"]:
                truths = [BALL] if e["type"] == "ball" else list(PEOPLE.values())
                distance = [math.dist(t, (e["x"], e["y"])) for t in truths]
                errors[e["type"]].append(min(distance))
        self.assertTrue(errors["player"] and errors["ball"])
        return {kind: max(values) for kind, values in errors.items()}

    def test_report_keeps_the_format_and_says_how_it_was_made(self):
        report = self.report
        self.assertEqual(report["schema_version"], 1)
        self.assertEqual(report["video_sha256"], sha256_file(self.video))
        self.assertIsNone(report["calibration_manifest_sha256"])
        self.assertEqual(report["video"]["frame_count"], CLIP_FRAMES)
        self.assertEqual(report["lens_estimation"]["score_method"], "fixed_camera")
        self.assertAlmostEqual(report["lens"]["k1"], LENS.k1, delta=0.01)
        self.assertEqual(report["summary"]["calibrated_frames"], CLIP_FRAMES)
        self.assertEqual(report["fixed_camera"]["motion_measure"], "grass_lk")
        calibration = load_camera_calibration(self.path, self.video, external=True)
        self.assertEqual(set(calibration.provenance.values()), {CalibrationProvenance("unknown")})

    def test_players_and_ball_are_exported_with_the_lens(self):
        summary = self.run_with(self.config, None, "tracking.json", work_dir=self.work, resume=True)
        self.assertEqual(summary.calibration_kind, "fixed_camera_cached")
        self.assertEqual(summary.calibration_source, "fixed_camera")
        errors = self.exported("tracking.json")
        self.assertLess(errors["player"], 0.1)
        self.assertLess(errors["ball"], 0.1)

        # The desktop reads the lens from the published sidecar.
        tracking = json.loads((self.root / "tracking.json").read_text(encoding="utf-8"))
        sidecar = self.root / "calibration.json"
        _publish_calibration(self.path.read_bytes(), sidecar, tracking, self.video)
        published = json.loads(sidecar.read_text(encoding="utf-8"))
        self.assertEqual(published["lens"], self.report["lens"])
        self.assertEqual(
            [f["matrix_undistorted_pixel_to_metre"] for f in published["frames"]],
            [f["matrix_undistorted_pixel_to_metre"] for f in self.report["frames"]],
        )

        # The saved file gives the same result as an external calibration, in any method.
        plain = PipelineConfig(
            detection=self.config.detection, export=self.config.export, team=self.config.team
        )
        self.run_with(plain, self.path, "external.json")
        same = [(self.root / name).read_bytes() for name in ("tracking.json", "external.json")]
        self.assertEqual(*same)

        # Dropping k1 from the same file moves them: the check above depends on the lens.
        flat = self.root / "flat.json"
        lens = self.report["lens"] | {"k1": 0.0}
        flat.write_text(json.dumps(self.report | {"lens": lens}), encoding="utf-8")
        self.run_with(plain, flat, "flat_tracking.json")
        errors = self.exported("flat_tracking.json")
        self.assertGreater(errors["player"], 0.5)
        self.assertGreater(errors["ball"], 0.5)

    def test_supplied_cut_report_warns_only_for_an_uncalibrated_tail(self):
        payload = json.loads(self.path.read_text(encoding="utf-8"))
        payload["fixed_camera"]["suspected_cut_frame"] = 6
        path = self.root / "cut.json"
        for missing in (False, True):
            if missing:
                for row in payload["frames"][5:]:
                    row["matrix_undistorted_pixel_to_metre"] = None
            path.write_text(json.dumps(payload), encoding="utf-8")
            with redirect_stderr(io.StringIO()) as warning:
                resolve_calibration(
                    calibration_path=path,
                    video_path=self.video,
                    video_sha256=sha256_file(self.video),
                    config=PipelineConfig(),
                    frame_mask=FrameMask(),
                    work_dir=None,
                    resume=False,
                    write_calibration_video=False,
                    config_path=None,
                )
            self.assertEqual(warning.getvalue().count("possível corte"), int(missing))

    def test_resume_recomputes_legacy_fixed_camera_before_reusing_batches(self):
        import shutil

        from pipeline_checkpoint import calibration_fingerprint, check_resumed_calibration

        work = self.root / "legacy-cache"
        folder = work / "camera_motion"
        shutil.copytree(self.path.parent, folder)
        cached = folder / self.path.name
        original = load_camera_calibration(cached, self.video)
        old_hash = calibration_fingerprint(original)
        current = self.report["fixed_camera"]
        self.assertEqual(current["cache_version"], camera_motion.FIXED_CAMERA_CACHE_VERSION)
        updated = json.loads(self.path.read_text(encoding="utf-8"))
        updated["fixed_camera"]["suspected_cut_frame"] = CLIP_FRAMES
        updated["frames"][-1]["matrix_undistorted_pixel_to_metre"] = None

        def resolve():
            return resolve_calibration(
                calibration_path=None,
                video_path=self.video,
                video_sha256=sha256_file(self.video),
                config=self.config,
                frame_mask=FrameMask(),
                work_dir=work,
                resume=True,
                write_calibration_video=False,
                config_path=None,
            )

        for version in (None, -1, True):
            legacy = dict(current)
            if version is None:
                del legacy["cache_version"]
                del legacy["suspected_cut_frame"]
            else:
                legacy["cache_version"] = version
            cached.write_text(json.dumps(self.report | {"fixed_camera": legacy}), encoding="utf-8")
            with mock.patch("pipeline_checkpoint.process_video") as regenerate:
                regenerate.side_effect = lambda *a, **kw: cached.write_text(
                    json.dumps(updated), encoding="utf-8"
                )
                recalculated, kind = resolve()
                regenerate.assert_called_once()
            self.assertEqual(kind, "fixed_camera")
            self.assertIsNone(recalculated.matrices[CLIP_FRAMES])
            with self.assertRaisesRegex(ValueError, "different calibration"):
                check_resumed_calibration(work, recalculated, old_hash)
            with redirect_stderr(io.StringIO()) as warning:
                _, kind = resolve()
            self.assertEqual(kind, "fixed_camera_cached")
            self.assertEqual(warning.getvalue().count("possível corte"), 1)
            # Restore the matching identity of the old matrices for the next case.
            shutil.copyfile(
                self.path.parent / "calibration_sha256.json", folder / "calibration_sha256.json"
            )

    def test_mask_is_respected(self):
        mask = FrameMask(roi=PixelRect(0, 0, 1920, 600))
        first = next(iter(fixed.read_evidence(self.video, mask)))
        self.assertGreater(first.lines[:600].max(), 0)
        self.assertEqual(first.lines[600:].max(), 0)


if __name__ == "__main__":
    unittest.main()
