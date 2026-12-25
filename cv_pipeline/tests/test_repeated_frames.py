from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))

from compare_calibrations import read_run
from measure_frame_stages import load_exported_players
from test_pipeline import (
    _FPS,
    _HEIGHT,
    _SCALE_MATRIX,
    _WIDTH,
    _FakeBallDetector,
    _FakeFootballDetector,
    _write_camera_calibration,
)
from tracker_fixtures import TrackerYamlFixtureMixin

import annotate_video
import identity_metrics
from camera_motion import load_camera_calibration
from config import DetectionConfig, ExportConfig, PipelineConfig, PitchConfig, TeamConfig
from inbox_publish import publish_run
from keyframes import sha256_file
from pipeline import run_pipeline
from possession_timeline import Possession
from repeated_frames import (
    FrameMap,
    find_copies,
    frame_changes,
    frame_map_path,
    load_frame_map,
    main,
)
from validate_output import validate_file
from video_io import FrameMask, PixelRect


def _write_clip(path: Path, content: list[int], *, clock: bool = False) -> Path:
    """One frame per item; equal neighbours show the same players (24 to 30 fps conversion)."""
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), _FPS, (_WIDTH, _HEIGHT))
    if not writer.isOpened():
        raise unittest.SkipTest("OpenCV MJPG codec unavailable")
    for position, shift in enumerate(content):
        frame = np.full((_HEIGHT, _WIDTH, 3), (40, 120, 40), dtype=np.uint8)
        cv2.rectangle(frame, (150 + shift, 100), (190 + shift, 180), (230, 40, 20), -1)
        cv2.rectangle(frame, (400 - shift, 160), (440 - shift, 240), (20, 220, 230), -1)
        cv2.rectangle(frame, (280, 120), (316, 200), (30, 30, 30), -1)
        if clock:
            frame[0:32, 0:32] = 255 * (position % 2)
        writer.write(frame)
    writer.release()
    return path


def _converted(images: int) -> list[int]:
    """Every fourth image appears twice, as when 24 fps becomes 30 fps."""
    return [i for i in range(images) for _ in range(2 if i % 4 == 2 else 1)]


class FindCopiesTest(unittest.TestCase):
    def test_finds_recompressed_copies_between_moving_frames(self) -> None:
        self.assertEqual((4, 9), find_copies([40, 38, 7, 41, 39, 42, 40, 0, 37, 40], 30.0))

    def test_60_fps_copies_come_in_runs_of_one_and_two(self) -> None:
        self.assertEqual((3, 5, 6, 8), find_copies([30, 1, 30, 1, 2, 30, 1, 30], 60.0))

    def test_keeps_every_frame_of_a_pause_or_still_scene(self) -> None:
        for name, changes in {
            "pause": [40, 40, *[0.0] * 20, 40, 40],
            "just over 0.1 s": [40, 40, 0, 0, 0, 0, 40, 40],
            "still scene with noise": [0.4, 0.5, 0.3, 0.6, 0.4, 0.5],
            "all equal": [0.0] * 30,
            "player interface over a pause": [40, *[0.1] * 5, 30, *[0.1] * 6, 40],
        }.items():
            with self.subTest(name):
                self.assertEqual((), find_copies(changes, 30.0))

    def test_keeps_slow_frames_and_the_ends_of_the_clip(self) -> None:
        self.assertEqual((), find_copies([20, 18, 8, 17, 21], 30.0))
        self.assertEqual((), find_copies([60, 60, 13, 60, 60], 30.0))
        self.assertEqual((), find_copies([0, 40, 40, 0], 30.0))
        self.assertEqual((), find_copies([], 30.0))

    def test_rejects_invalid_numbers_and_bounds_the_window(self) -> None:
        for fps in (0.0, -1.0, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                find_copies([1.0], fps)
        for value in (float("nan"), float("inf"), -1.0):
            with self.assertRaises(ValueError):
                find_copies([1.0, value], 30.0)
        self.assertEqual((), find_copies([40, *[0.0] * 13, 40], 90_000.0))


class FrameMapTest(unittest.TestCase):
    def test_original_frames_get_the_values_of_the_image_they_show(self) -> None:
        frame_map = FrameMap(30.0, 5, (1, 2, 4))
        self.assertEqual(
            {1: "a", 2: "b", 3: "b", 4: "c", 5: "c"},
            frame_map.to_original({1: "a", 2: "b", 3: "c"}),
        )
        self.assertAlmostEqual(18.0, frame_map.content_fps)
        with self.assertRaisesRegex(ValueError, "different frames"):
            frame_map.to_original({1: "a", 2: "b"})

    def test_rejects_impossible_maps(self) -> None:
        for fps, count, kept in (
            (float("nan"), 3, (1, 2)),
            (True, 3, (1, 2)),
            ("30", 3, (1, 2)),
            (30.0, 0, (1,)),
            (30.0, 10**9, (1,)),
            (30.0, 3, ()),
            (30.0, 3, (2, 3)),
            (30.0, 3, (1, 1)),
            (30.0, 3, (1, 3, 2)),
            (30.0, 3, (1, 4)),
            (30.0, 3, (1, 2.0)),
            (30.0, 3, (True, 2)),
        ):
            with self.subTest(fps=fps, count=count, kept=kept), self.assertRaises(ValueError):
                FrameMap(fps, count, kept)

    def test_untrusted_file(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            tracking = Path(folder) / "tracking.json"
            tracking.write_text("{}", encoding="utf-8")
            digest = sha256_file(tracking)
            path = frame_map_path(tracking, digest)
            self.assertIsNone(load_frame_map(tracking))
            good = {
                "schema_version": 1,
                "tracking_sha256": digest,
                "original_fps": 30.0,
                "original_frame_count": 3,
                "original_frames": [1, 3],
            }
            path.write_text(json.dumps(good), encoding="utf-8")
            self.assertEqual(FrameMap(30.0, 3, (1, 3)), load_frame_map(tracking))
            for bad in (
                "[]",
                "{",
                "[" * 100_000,
                json.dumps({**good, "schema_version": 2}),
                json.dumps({**good, "tracking_sha256": "0" * 64}),
                json.dumps({**good, "original_fps": float("nan")}),
                json.dumps({**good, "original_frames": 7}),
                json.dumps({**good, "original_frames": [[1]]}),
                json.dumps({**good, "original_frames": [3, 1]}),
            ):
                path.write_text(bad, encoding="utf-8")
                with self.subTest(bad[:60]), self.assertRaisesRegex(ValueError, "Invalid frame"):
                    load_frame_map(tracking)
            # The map belongs to one content: another run on the same path does not inherit it.
            tracking.write_text("{ }", encoding="utf-8")
            self.assertIsNone(load_frame_map(tracking))


class SkipRepeatedFramesTest(TrackerYamlFixtureMixin, unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.config = PipelineConfig(
            detection=DetectionConfig(ball_tile_size=0, ball_max_box_ratio=0.05),
            pitch=PitchConfig(margin_metres=1.0),
            export=ExportConfig(min_player_trail_frames=5),
            team=TeamConfig(fit_frames=5, min_samples_to_fit=4),
        )

    def _prepare(self, content: list[int], uncalibrated: frozenset[int] = frozenset()) -> None:
        self.video = _write_clip(self.root / "clip.avi", content)
        self.calib = _write_camera_calibration(
            self.root / "camera_calibration.json",
            self.video,
            len(content),
            uncalibrated=uncalibrated,
        )
        # A different matrix per original frame: 1 cm of offset for each frame number.
        payload = json.loads(self.calib.read_text(encoding="utf-8"))
        for frame in payload["frames"]:
            if frame["matrix_undistorted_pixel_to_metre"] is not None:
                matrix = _SCALE_MATRIX.copy()
                matrix[1, 2] += 0.01 * frame["frame_index"]
                frame["matrix_undistorted_pixel_to_metre"] = matrix.tolist()
        self.calib.write_text(json.dumps(payload), encoding="utf-8")

    def _run(self, name: str, **options):
        output = self.root / name
        options.setdefault("detector", _FakeFootballDetector(1000))
        summary = run_pipeline(
            self.video,
            self.calib,
            output,
            ball_detector=_FakeBallDetector(),
            config=self.config,
            device="cpu",
            progress_every=0,
            **options,
        )
        return output, summary

    def test_video_without_copies_gives_the_same_bytes(self) -> None:
        self._prepare(list(range(24)))
        plain, plain_summary = self._run("plain.json")
        skipped, summary = self._run("skipped.json", skip_repeated_frames=True)
        self.assertEqual(plain.read_bytes(), skipped.read_bytes())
        self.assertEqual([], list(self.root.glob("*.frame_map.json")))
        self.assertNotIn("repeated_frames", plain_summary.to_dict())
        self.assertEqual(0, summary.to_dict()["repeated_frames"]["skipped"])

    def test_a_pause_gives_the_same_bytes(self) -> None:
        self._prepare([*range(12), *[11] * 10, *range(12, 20)])
        plain, _ = self._run("plain.json")
        skipped, _ = self._run("skipped.json", skip_repeated_frames=True)
        self.assertEqual(plain.read_bytes(), skipped.read_bytes())

    def test_run_without_copies_stays_linked_to_the_original_video(self) -> None:
        content = _converted(24)
        kept = [i for i in range(1, len(content) + 1) if i == 1 or content[i - 1] != content[i - 2]]
        self._prepare(content, uncalibrated=frozenset({kept[9]}))
        video_sha256 = sha256_file(self.video)
        detector = _FakeFootballDetector(1000)
        output, summary = self._run("tracking.json", detector=detector, skip_repeated_frames=True)

        self.assertEqual(24, detector.calls)
        self.assertTrue(validate_file(output).is_valid)
        document = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(list(range(1, 25)), [f["frame_id"] for f in document["frames"]])
        self.assertAlmostEqual(24.0, document["match_info"]["frame_rate"])
        # Calibration: the uncalibrated original frame and every matrix follow their image.
        self.assertEqual([], document["frames"][9]["entities"])
        for frame, original in zip(document["frames"], kept, strict=True):
            for entity in frame["entities"]:
                if entity["type"] == "referee":
                    self.assertAlmostEqual(38.0 + 0.01 * original, entity["y"], places=2)

        report = summary.to_dict()["repeated_frames"]
        self.assertEqual(len(content) - 24, report["skipped"])
        path = Path(report["frame_map"])
        payload = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(kept, payload["original_frames"])
        self.assertEqual([round(i / 30, 3) for i in kept], payload["original_timestamps"])
        self.assertEqual(video_sha256, payload["video_sha256"])
        self.assertEqual(video_sha256, sha256_file(self.video))
        self.assertIn("Repeated frames", summary.format())

        # Ground truth: the original frame numbers, copies included.
        tracking = identity_metrics.load_tracking(output)
        self.assertEqual(set(range(1, len(content) + 1)), set(tracking))
        by_image = {f["frame_id"]: f["entities"] for f in document["frames"]}
        for original, image in enumerate(content, start=1):
            expected = [e["x"] for e in by_image[image + 1] if e["type"] != "ball"]
            self.assertEqual(expected, [p.x for p in tracking[original]])

    def test_max_frames_counts_original_frames(self) -> None:
        self._prepare(_converted(24))
        _, summary = self._run("tracking.json", skip_repeated_frames=True, max_frames=20)
        self.assertEqual(16, summary.total_frames)

    def test_resume_requires_the_same_kept_frames(self) -> None:
        self._prepare(_converted(24))
        work = {"work_dir": self.root / "work", "batch_size": 5}
        with self.assertRaisesRegex(RuntimeError, "interruption"):
            self._run(
                "tracking.json",
                detector=_FakeFootballDetector(1000, fail_on_call=12),
                skip_repeated_frames=True,
                **work,
            )
        with self.assertRaisesRegex(ValueError, "kept_frames"):
            self._run("tracking.json", resume=True, **work)
        _, summary = self._run("tracking.json", resume=True, skip_repeated_frames=True, **work)
        self.assertEqual((10, 24), (summary.resumed_frames, summary.total_frames))

    def test_publishing_leaves_out_the_calibration_that_the_rings_need(self) -> None:
        self._prepare(_converted(24))
        output, _ = self._run("tracking.json", skip_repeated_frames=True)
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors):
            result = publish_run(
                tracking_path=output,
                source_video=self.video,
                camera_calibration=self.calib,
                inbox_dir=self.root / "inbox",
            )
        self.assertNotIn("calibration_file", result.descriptor)
        self.assertFalse((result.run_dir / "calibration.json").exists())
        self.assertIn("player rings", errors.getvalue())
        self.assertIsNotNone(load_frame_map(result.tracking_path))

    def test_annotated_video_draws_each_original_frame_with_its_image(self) -> None:
        content = _converted(24)
        self._prepare(content)
        output, _ = self._run("tracking.json", skip_repeated_frames=True)
        timeline = {i: Possession(float(i), 0.0, None) for i in range(1, 25)}
        with (
            mock.patch.object(annotate_video, "possession_timeline", return_value=timeline),
            mock.patch.object(annotate_video, "render", return_value=0) as render,
        ):
            annotate_video.annotate_video(
                self.video, output, self.calib, self.root / "annotated.mp4"
            )
        _, frames, possession, calibration, _ = render.call_args.args
        self.assertEqual(30.0, render.call_args.kwargs["frame_rate"])
        document = json.loads(output.read_text(encoding="utf-8"))
        for original, image in enumerate(content, start=1):
            self.assertEqual(document["frames"][image]["entities"], frames[original])
            self.assertEqual(image + 1, possession[original].team_1_seconds)
        original = load_camera_calibration(self.calib, video_path=self.video)
        np.testing.assert_array_equal(original.matrices[30], calibration.matrices[30])

    def test_scripts_that_join_by_original_frame_refuse_the_run(self) -> None:
        self._prepare(_converted(24))
        output, _ = self._run("tracking.json", skip_repeated_frames=True)
        with self.assertRaisesRegex(ValueError, "renumbered"):
            read_run(output.parent)
        with self.assertRaisesRegex(ValueError, "renumbered"):
            load_exported_players(output, output.parent)

    def test_command_reports_without_writing(self) -> None:
        video = _write_clip(self.root / "clip.avi", _converted(24))
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(0, main(["--video", str(video)]))
        self.assertIn("6 repeated of 30 frames", output.getvalue())
        self.assertIn("24.000 fps", output.getvalue())
        self.assertEqual([video], list(self.root.iterdir()))
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(2, main(["--video", str(self.root / "missing.mp4")]))

    def test_masked_clock_does_not_hide_the_copies(self) -> None:
        video = _write_clip(self.root / "clock.avi", _converted(24), clock=True)
        self.assertEqual((), find_copies(frame_changes(video), _FPS))
        mask = FrameMask(ignored=(PixelRect(0, 0, 48, 48),))
        self.assertEqual(6, len(find_copies(frame_changes(video, mask), _FPS)))


if __name__ == "__main__":
    unittest.main()
