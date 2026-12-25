from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from itertools import pairwise
from pathlib import Path
from types import SimpleNamespace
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
from inbox_publish import InboxPublishError, publish_run
from keyframes import sha256_file
from pipeline import run_pipeline
from possession_timeline import Possession
from repeated_frames import (
    CONTENT_RATES,
    MAX_FRAMES,
    FrameMap,
    copy_candidates,
    detect_repeated_frames,
    frame_changes,
    frame_map_path,
    frame_map_payload,
    load_frame_map,
    main,
    uniform_conversion,
)
from validate_output import validate_file
from video_io import FrameMask, PixelRect


def _write_clip(path: Path, content: list[int], *, clock: bool = False) -> Path:
    """One frame per item; equal neighbours show the same players."""
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), _FPS, (_WIDTH, _HEIGHT))
    if not writer.isOpened():
        raise unittest.SkipTest("OpenCV MJPG codec unavailable")
    for position, image in enumerate(content):
        shift = 4 * (image % 30)
        frame = np.full((_HEIGHT, _WIDTH, 3), (40, 120, 40), dtype=np.uint8)
        cv2.rectangle(frame, (150 + shift, 100), (190 + shift, 180), (230, 40, 20), -1)
        cv2.rectangle(frame, (400 - shift, 160), (440 - shift, 240), (20, 220, 230), -1)
        cv2.rectangle(frame, (280, 120), (316, 200), (30, 30, 30), -1)
        if clock:
            frame[0:32, 0:32] = 255 * (position % 2)
        writer.write(frame)
    writer.release()
    return path


def _changes(content: list[int], real: float = 40.0, copy: float = 2.0) -> list[float]:
    """Changes of a clip where equal neighbours are copies."""
    return [copy if a == b else real for a, b in pairwise(content)]


def _converted(images: int) -> list[int]:
    """Every fourth image appears twice, as when 24 fps becomes 30 fps."""
    return [i for i in range(images) for _ in range(2 if i % 4 == 2 else 1)]


class CopyCandidatesTest(unittest.TestCase):
    def test_finds_recompressed_copies_between_moving_frames(self) -> None:
        self.assertEqual((4, 9), copy_candidates([40, 38, 7, 41, 39, 42, 40, 0, 37, 40], 30.0))

    def test_60_fps_copies_come_in_runs_of_one_and_two(self) -> None:
        self.assertEqual((3, 5, 6, 8), copy_candidates([30, 1, 30, 1, 2, 30, 1, 30], 60.0))

    def test_keeps_every_frame_of_a_pause_or_still_scene(self) -> None:
        for name, changes in {
            "pause": [40, 40, *[0.0] * 20, 40, 40],
            "just over 0.1 s": [40, 40, 0, 0, 0, 0, 40, 40],
            "still scene with noise": [0.4, 0.5, 0.3, 0.6, 0.4, 0.5],
            "all equal": [0.0] * 30,
            "player interface over a pause": [40, *[0.1] * 5, 30, *[0.1] * 6, 40],
        }.items():
            with self.subTest(name):
                self.assertEqual((), copy_candidates(changes, 30.0))

    def test_keeps_slow_frames_and_the_ends_of_the_clip(self) -> None:
        self.assertEqual((), copy_candidates([20, 18, 8, 17, 21], 30.0))
        self.assertEqual((), copy_candidates([60, 60, 13, 60, 60], 30.0))
        self.assertEqual((), copy_candidates([0, 40, 40, 0], 30.0))
        self.assertEqual((), copy_candidates([], 30.0))

    def test_rejects_invalid_numbers_and_bounds_the_window(self) -> None:
        for fps in (0.0, -1.0, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                copy_candidates([1.0], fps)
        for value in (float("nan"), float("inf"), -1.0):
            with self.assertRaises(ValueError):
                copy_candidates([1.0, value], 30.0)
        self.assertEqual((), copy_candidates([40, *[0.0] * 13, 40], 90_000.0))


class UniformConversionTest(unittest.TestCase):
    def test_keeps_the_real_time_of_standard_conversions(self) -> None:
        for source in CONTENT_RATES:
            for fps in (25.0, 30000 / 1001, 30.0, 50.0, 60.0):
                if source > 0.98 * fps:
                    continue
                count = 600
                content = [int(i * source / fps + 0.3) for i in range(count)]
                with self.subTest(source=source, fps=fps):
                    kept, rate = uniform_conversion(_changes(content), fps)
                    # Copies at the ends have movement on one side only and stay.
                    self.assertIn(len(kept) - len(set(content)), range(4))
                    self.assertAlmostEqual(source, rate, delta=0.05)

    def test_slow_movement_is_not_removed(self) -> None:
        # The reviewer's clip lost eight real frames.
        slow = [20.0, 20.0, 4.0, 20.0] * 8
        self.assertEqual((tuple(range(1, 34)), 30.0), uniform_conversion(slow, 30.0))
        with self.assertRaisesRegex(ValueError, "not in the regular cadence"):
            uniform_conversion(slow * 10, 30.0)

    def test_few_copies_leave_every_frame(self) -> None:
        content = _converted(40)
        everything = tuple(range(1, len(content) + 1))
        self.assertEqual((everything, 30.0), uniform_conversion(_changes(content), 30.0))
        long = [*_changes(_converted(80)), *[40.0] * 2000]
        self.assertEqual(len(long) + 1, len(uniform_conversion(long, 30.0)[0]))

    def test_refuses_what_a_single_rate_cannot_describe(self) -> None:
        converted = _changes(_converted(160))
        native = [40.0] * 20
        for name, changes in {
            "native start": [*native, *converted],
            "native middle": [*converted, *native, *converted],
            "native end": [*converted, *native],
            "long pause": [*converted, *[0.0] * 60, *converted],
            "two rates": [
                *converted,
                *_changes([int(i * 15 / 30) for i in range(120)]),
            ],
            "copies every 3 or 7 frames": [
                *([2.0, 40.0, 40.0] + [2.0] + [40.0] * 6) * 30,
            ],
            "copies every 4 or 6 frames": [
                *([2.0] + [40.0] * 3 + [2.0] + [40.0] * 5) * 30,
            ],
            "ten native frames in the middle": [*converted, *[40.0] * 10, *converted],
            "ten native frames at the start": [*[40.0] * 10, *converted],
            "ten native frames at the end": [*converted, *[40.0] * 10],
            "irregular": [2.0 if i % 13 in (1, 3, 9) else 40.0 for i in range(300)],
        }.items():
            with self.subTest(name), self.assertRaisesRegex(ValueError, "regular cadence"):
                uniform_conversion(changes, 30.0)

    def test_one_odd_interval_in_a_hundred(self) -> None:
        # teste_partida has one interval of 3 frames among 228.
        def clip(odd: int) -> list[float]:
            intervals = [5] * 40 + ([3] + [5] * 50) * odd + [5] * 40
            return [40.0, 40.0, *(v for n in intervals for v in [2.0] + [40.0] * (n - 1))]

        self.assertAlmostEqual(24.0, uniform_conversion(clip(1), 30.0)[1], delta=0.05)
        with self.assertRaisesRegex(ValueError, "regular cadence"):
            uniform_conversion(clip(2), 30.0)

    def test_exact_cadence_is_a_conversion_whatever_its_origin(self) -> None:
        # Known limit: real movement that stalls like this has the same changes as a conversion.
        kept, rate = uniform_conversion([30.0, 30.0, 30.0, 4.0, 30.0] * 30, 30.0)
        self.assertEqual((121, 24.0), (len(kept), rate))

    def test_short_pause_keeps_its_frames(self) -> None:
        converted = _changes(_converted(80))
        kept, rate = uniform_conversion([*converted, *[0.0] * 12, 40.0, *converted], 30.0)
        start = len(converted) + 1
        self.assertTrue(set(range(start, start + 13)) <= set(kept))
        self.assertAlmostEqual(24.0, rate, delta=0.05)

    def test_pause_of_three_frames_keeps_its_duration(self) -> None:
        converted = _changes(_converted(80))
        changes = [*converted, 40.0, 0.0, 0.0, 0.0, 40.0, *converted]
        pause = set(range(len(converted) + 3, len(converted) + 6))
        self.assertTrue(pause <= set(copy_candidates(changes, 30.0)))
        kept, _ = uniform_conversion(changes, 30.0)
        self.assertLessEqual(len(pause - set(kept)), 1)

    def test_noisier_copies_are_removed_only_where_the_cadence_expects_them(self) -> None:
        content = _converted(160)
        changes = _changes(content)
        copies = [i for i, value in enumerate(changes) if value == 2.0]
        for i in copies[3::5]:
            changes[i] = 16.0
        changes[copies[10] + 2] = 16.0  # Real movement, as small as those copies.
        kept, _ = uniform_conversion(changes, 30.0)
        self.assertEqual(160, len(kept))
        self.assertIn(copies[10] + 4, kept)


class FrameMapTest(unittest.TestCase):
    def test_original_frames_get_the_values_of_the_image_they_show(self) -> None:
        frame_map = FrameMap(30.0, 6, (1, 2, 3, 5, 6), 24.0)
        self.assertEqual(
            {1: "a", 2: "b", 3: "c", 4: "c", 5: "d", 6: "e"},
            frame_map.to_original(dict(enumerate("abcde", start=1))),
        )
        with self.assertRaisesRegex(ValueError, "different frames"):
            frame_map.to_original({1: "a", 2: "b"})

    def test_rejects_impossible_maps(self) -> None:
        good = (30.0, 6, (1, 2, 3, 5, 6), 24.0)
        FrameMap(*good)
        nan, inf = float("nan"), float("inf")
        for position, values in enumerate(
            (
                (nan, inf, True, "30", 0.0, -30.0, 24.0),
                (0, 10**9, 7, 6.0, True),
                (
                    (),
                    (2, 3, 5, 6),
                    (1, 1, 3, 5, 6),
                    (1, 3, 2, 5, 6),
                    (1, 2, 3, 5, 7),
                    (1, 2, 3, 5),
                    (1, 2.0, 3, 5, 6),
                    (True, 2, 3, 5, 6),
                ),
                (nan, inf, 1e-300, 0.0, -24.0, True, "24", 24.5, 30.0, 60.0),
            )
        ):
            for value in values:
                arguments = [*good]
                arguments[position] = value
                with self.subTest(arguments=arguments), self.assertRaises(ValueError):
                    FrameMap(*arguments)
        # Only half of the clip follows the declared rate.
        with self.assertRaisesRegex(ValueError, "do not follow the content rate"):
            FrameMap(30.0, 200, tuple(i for i in range(1, 201) if i > 100 or i % 5), 24.0)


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
        payload["video"].update(width=_WIDTH, height=_HEIGHT)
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
        content = _converted(64)
        kept = [i for i in range(1, len(content) + 1) if i == 1 or content[i - 1] != content[i - 2]]
        self._prepare(content, uncalibrated=frozenset({kept[9]}))
        video_sha256 = sha256_file(self.video)
        detector = _FakeFootballDetector(1000)
        output, summary = self._run("tracking.json", detector=detector, skip_repeated_frames=True)

        self.assertEqual(64, detector.calls)
        self.assertTrue(validate_file(output).is_valid)
        document = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(list(range(1, 65)), [f["frame_id"] for f in document["frames"]])
        self.assertAlmostEqual(24.0, document["match_info"]["frame_rate"])
        # Calibration: the uncalibrated original frame and every matrix follow their image.
        self.assertEqual([], document["frames"][9]["entities"])
        for frame, original in zip(document["frames"], kept, strict=True):
            for entity in frame["entities"]:
                if entity["type"] == "referee":
                    self.assertAlmostEqual(38.0 + 0.01 * original, entity["y"], places=2)

        report = summary.to_dict()["repeated_frames"]
        self.assertEqual(len(content) - 64, report["skipped"])
        path = Path(report["frame_map"])
        payload = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(kept, payload["original_frames"])
        self.assertEqual([round(i / 30, 3) for i in kept], payload["original_timestamps"])
        self.assertEqual(video_sha256, payload["video_sha256"])
        self.assertEqual(video_sha256, sha256_file(self.video))
        self.assertIn("Repeated frames", summary.format())

        # Ground truth: the original frame numbers, copies included.
        tracking = identity_metrics.load_tracking(output, video=self.video)
        with self.assertRaisesRegex(ValueError, "pass its original clip"):
            identity_metrics.load_tracking(output)
        self.assertEqual(set(range(1, len(content) + 1)), set(tracking))
        by_image = {f["frame_id"]: f["entities"] for f in document["frames"]}
        for original, image in enumerate(content, start=1):
            expected = [e["x"] for e in by_image[image + 1] if e["type"] != "ball"]
            self.assertEqual(expected, [p.x for p in tracking[original]])

    def test_max_frames_counts_original_frames(self) -> None:
        self._prepare(_converted(64))
        _, summary = self._run("tracking.json", skip_repeated_frames=True, max_frames=78)
        self.assertEqual(63, summary.total_frames)

    def test_resume_requires_the_same_kept_frames(self) -> None:
        self._prepare(_converted(64))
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
        self.assertEqual((10, 64), (summary.resumed_frames, summary.total_frames))

    def test_publishing_leaves_out_the_calibration_that_the_rings_need(self) -> None:
        self._prepare(_converted(64))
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
        self.assertIsNotNone(load_frame_map(result.tracking_path, self.video))

    def _publish(self, tracking: Path, calibration: Path) -> tuple[object, str]:
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors):
            result = publish_run(
                tracking_path=tracking,
                source_video=self.video,
                camera_calibration=calibration,
                inbox_dir=self.root / "inbox",
            )
        return result, errors.getvalue()

    def test_run_that_lost_its_map_never_gets_a_calibration(self) -> None:
        self._prepare(_converted(64))
        output, summary = self._run("tracking.json", skip_repeated_frames=True)
        Path(summary.repeated_frames["frame_map"]).unlink()
        # A report renumbered like the run passes every check that does not look at the video.
        report = json.loads(self.calib.read_text(encoding="utf-8"))
        report["video"].update(fps=summary.repeated_frames["content_fps"], frame_count=64)
        report["frames"] = report["frames"][:64]
        renumbered = self.root / "renumbered.json"
        renumbered.write_text(json.dumps(report), encoding="utf-8")
        for calibration in (self.calib, renumbered):
            result, errors = self._publish(output, calibration)
            with self.subTest(calibration.name):
                self.assertNotIn("calibration_file", result.descriptor)
                self.assertFalse((result.run_dir / "calibration.json").exists())
                self.assertIn("Could not publish calibration", errors)
        self.assertIn("are not those of the video", errors)
        with self.assertRaisesRegex(ValueError, "are not those of the video"):
            annotate_video.annotate_video(
                self.video, output, self.calib, self.root / "annotated.mp4"
            )

    def test_map_is_not_used_without_the_video(self) -> None:
        self._prepare(_converted(64))
        output, _ = self._run("tracking.json", skip_repeated_frames=True)
        self.video = self.root / "moved.avi"
        result, errors = self._publish(output, self.calib)
        self.assertEqual([], list(result.run_dir.glob("*.frame_map.json")))
        self.assertNotIn("calibration_file", result.descriptor)
        self.assertFalse((result.run_dir / "calibration.json").exists())
        self.assertIn("not available to check the frame map", errors)

    def test_ground_truth_refuses_a_run_that_lost_its_map(self) -> None:
        self._prepare(_converted(64))
        output, summary = self._run("tracking.json", skip_repeated_frames=True)
        Path(summary.repeated_frames["frame_map"]).unlink()
        with self.assertRaisesRegex(ValueError, "are not those of the video"):
            identity_metrics.load_tracking(output, video=self.video)
        document = json.loads(output.read_text(encoding="utf-8"))
        del document["match_info"]["frame_rate"]
        output.write_text(json.dumps(document), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "frame_rate"):
            identity_metrics.load_tracking(output, video=self.video)

    def test_ground_truth_accepts_a_normal_run_with_its_video(self) -> None:
        self._prepare(list(range(24)))
        output, _ = self._run("tracking.json")
        self.assertEqual(
            identity_metrics.load_tracking(output),
            identity_metrics.load_tracking(output, video=self.video),
        )

    def test_normal_run_keeps_its_calibration(self) -> None:
        self._prepare(list(range(24)))
        output, _ = self._run("tracking.json", skip_repeated_frames=True)
        result, _ = self._publish(output, self.calib)
        self.assertEqual("calibration.json", result.descriptor["calibration_file"])

    def test_invalid_map_is_refused_before_anything_is_written(self) -> None:
        self._prepare(_converted(64))
        output, summary = self._run("tracking.json", skip_repeated_frames=True)
        path = Path(summary.repeated_frames["frame_map"])
        good = json.loads(path.read_text(encoding="utf-8"))
        self.assertIsNotNone(load_frame_map(output, self.video))
        nan = float("nan")
        changes = [
            {"schema_version": 2},
            {"schema_version": True},
            {"tracking_sha256": "0" * 64},
            {"video_sha256": "0" * 64},
            {"original_fps": nan},
            {"original_fps": 60.0},
            {"original_frame_count": 10**9},
            {"content_fps": nan},
            {"content_fps": float("inf")},
            {"content_fps": 25.0},
            {"original_frames": 7},
            {"original_frames": [[1]]},
            {"original_frames": good["original_frames"][:-1]},
            {"original_timestamps": good["original_timestamps"][:-1]},
            {"original_timestamps": [nan, *good["original_timestamps"][1:]]},
            {"original_timestamps": [0.5, *good["original_timestamps"][1:]]},
        ]
        broken = [json.dumps({**good, **change}) for change in changes]
        broken += [json.dumps({k: v for k, v in good.items() if k != key}) for key in good]
        for content in ("[]", "{", "[" * 100_000, *broken):
            path.write_text(content, encoding="utf-8")
            with self.subTest(content[:40]):
                with self.assertRaisesRegex(ValueError, "Invalid frame map"):
                    load_frame_map(output, self.video)
                with self.assertRaisesRegex(InboxPublishError, "Invalid frame map"):
                    self._publish(output, self.calib)
        self.assertFalse((self.root / "inbox").exists())
        path.write_text(json.dumps({**good, "video_sha256": "x"}), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "identify the video"):
            load_frame_map(output, self.video)
        # The map belongs to one content: another run on the same path does not inherit it.
        output.write_text("{ }", encoding="utf-8")
        self.assertIsNone(load_frame_map(output, self.video))

    def test_map_must_agree_with_the_tracking_file(self) -> None:
        self._prepare(_converted(64))
        output, _ = self._run("tracking.json", skip_repeated_frames=True)
        good = load_frame_map(output, self.video)
        document = json.loads(output.read_text(encoding="utf-8"))
        for name, change in {
            "rate": lambda d: d["match_info"].update(frame_rate=30),
            "count": lambda d: d["frames"].pop(),
            "ids": lambda d: d["frames"][5].update(frame_id=9),
        }.items():
            copy = json.loads(json.dumps(document))
            change(copy)
            tracking = self.root / f"{name}.json"
            tracking.write_text(json.dumps(copy), encoding="utf-8")
            digest = sha256_file(tracking)
            payload = frame_map_payload(good, digest, sha256_file(self.video))
            frame_map_path(tracking, digest).write_text(json.dumps(payload), encoding="utf-8")
            with self.subTest(name), self.assertRaisesRegex(ValueError, "tracking file"):
                load_frame_map(tracking, self.video)

    def test_localized_conversion_stops_before_loading_models(self) -> None:
        self._prepare([*_converted(64), *range(64, 120)])
        detector = _FakeFootballDetector(1000)
        with self.assertRaisesRegex(ValueError, "without --skip-repeated-frames"):
            self._run("tracking.json", detector=detector, skip_repeated_frames=True)
        self.assertEqual(0, detector.calls)
        self.assertFalse((self.root / "tracking.json").exists())

    def test_refuses_variable_or_invalid_container_times(self) -> None:
        video = _write_clip(self.root / "clip.avi", _converted(64))
        real = cv2.VideoCapture
        times = [1000 * i / _FPS for i in range(80)]

        def detect(values: list[float]) -> int:
            position = iter(values)

            def capture(path: str) -> SimpleNamespace:
                source = real(path)
                return SimpleNamespace(
                    isOpened=source.isOpened,
                    read=source.read,
                    release=source.release,
                    get=lambda key: (
                        next(position) if key == cv2.CAP_PROP_POS_MSEC else source.get(key)
                    ),
                )

            with mock.patch("video_io.cv2.VideoCapture", side_effect=capture):
                return detect_repeated_frames(video, _FPS, 80)[1]

        self.assertEqual(16, detect(times))
        self.assertEqual(16, detect([value + 500 for value in times]))
        self.assertEqual(16, detect([float(round(value)) for value in times]))  # Matroska.
        for name, values in {
            "gap": [*times[:40], *(value + 100 for value in times[40:])],
            "alternating 12 ms": [t + 12 * (-1) ** i for i, t in enumerate(times)],
            "one late frame": [*times[:40], times[40] + 12, *times[41:]],
            "nan": [*times[:40], float("nan"), *times[41:]],
            "infinite": [*times[:40], float("inf"), *times[41:]],
            "no times": [0.0] * 80,
            "all nan": [float("nan")] * 80,
        }.items():
            with self.subTest(name), self.assertRaisesRegex(ValueError, "variable or invalid"):
                detect(values)

    def test_limits_the_number_of_frames_before_reading(self) -> None:
        with (
            mock.patch("repeated_frames.frame_changes") as scan,
            self.assertRaisesRegex(ValueError, "clips of 1"),
        ):
            detect_repeated_frames(self.root / "clip.avi", 30.0, MAX_FRAMES + 1)
        scan.assert_not_called()

    def test_movement_that_only_changes_hue_is_movement(self) -> None:
        path = self.root / "hue.avi"
        writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), _FPS, (640, 360))
        if not writer.isOpened():
            raise unittest.SkipTest("OpenCV MJPG codec unavailable")
        for i in range(9):
            frame = np.full((360, 640, 3), 128, np.uint8)
            frame[100:200, 48 + 16 * i : 144 + 16 * i] = (218, 96, 152)  # Same grey level.
            writer.write(frame)
        writer.release()
        self.assertGreater(min(frame_changes(path)), 60)

    def test_annotated_video_draws_each_original_frame_with_its_image(self) -> None:
        content = _converted(64)
        self._prepare(content)
        output, _ = self._run("tracking.json", skip_repeated_frames=True)
        timeline = {i: Possession(float(i), 0.0, None) for i in range(1, 65)}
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
        np.testing.assert_array_equal(original.matrices[80], calibration.matrices[80])

    def test_scripts_that_join_by_original_frame_refuse_the_run(self) -> None:
        self._prepare(_converted(64))
        output, _ = self._run("tracking.json", skip_repeated_frames=True)
        with self.assertRaisesRegex(ValueError, "renumbered"):
            read_run(output.parent)
        with self.assertRaisesRegex(ValueError, "renumbered"):
            load_exported_players(output, output.parent)

    def test_command_reports_without_writing(self) -> None:
        video = _write_clip(self.root / "clip.avi", _converted(64))
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(0, main(["--video", str(video)]))
        self.assertIn("16 repeated of 80 frames", output.getvalue())
        self.assertIn("24.000 fps", output.getvalue())
        self.assertEqual([video], list(self.root.iterdir()))
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(2, main(["--video", str(self.root / "missing.mp4")]))

    def test_masked_clock_does_not_hide_the_copies(self) -> None:
        video = _write_clip(self.root / "clock.avi", _converted(64), clock=True)
        self.assertEqual((), copy_candidates(frame_changes(video), _FPS))
        mask = FrameMask(ignored=(PixelRect(0, 0, 48, 48),))
        self.assertEqual(16, len(copy_candidates(frame_changes(video, mask), _FPS)))


if __name__ == "__main__":
    unittest.main()
