from __future__ import annotations

import contextlib
import functools
import hashlib
import io
import json
import shutil
import sys
import tempfile
import unittest
from dataclasses import asdict, replace
from pathlib import Path
from types import SimpleNamespace
from typing import ClassVar
from unittest import mock

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from swap_report import replaced_after_first_read
from tracker_fixtures import TrackerYamlFixtureMixin

import main as main_cli
import pipeline_cli
from camera_motion import load_camera_calibration
from config import DetectionConfig, ExportConfig, PipelineConfig, PitchConfig, TeamConfig
from inbox_publish import InboxPublishError, publish_run, write_run_record
from keyframes import sha256_file
from pipeline import run_pipeline
from pipeline_checkpoint import resolve_device
from team_classifier import TeamClassifier
from validate_output import validate_file

# 640x360 synthetic frame mapped to a 105x68m pitch with margin:
# x_m = (u - 70) / 5.0  => u in [70, 595] covers [0, 105] m
# y_m = (v - 10) / 5.0  => v in [10, 350] covers [0, 68] m
_SCALE_MATRIX = np.array(
    [
        [0.2, 0.0, -14.0],
        [0.0, 0.2, -2.0],
        [0.0, 0.0, 1.0],
    ],
    dtype=np.float64,
)
_WIDTH = 640
_HEIGHT = 360
_FPS = 30.0


def _write_synthetic_video(
    path: Path,
    frame_count: int,
    *,
    t1_bgr: tuple[int, int, int] = (230, 40, 20),
    t2_bgr: tuple[int, int, int] = (20, 220, 230),
    ref_bgr: tuple[int, int, int] = (30, 30, 30),
) -> Path:
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), _FPS, (_WIDTH, _HEIGHT))
    if not writer.isOpened():
        raise unittest.SkipTest("OpenCV MJPG codec unavailable")
    for idx in range(frame_count):
        frame = np.full((_HEIGHT, _WIDTH, 3), (40, 120, 40), dtype=np.uint8)
        shift = idx
        # Team 1 player (id 10): box moves slowly right (~21.6 km/h)
        cv2.rectangle(frame, (150 + shift, 100), (190 + shift, 180), t1_bgr, -1)
        # Team 2 player (id 20): box moves slowly left (~21.6 km/h)
        cv2.rectangle(frame, (400 - shift, 160), (440 - shift, 240), t2_bgr, -1)
        # Referee (id 30)
        cv2.rectangle(frame, (280, 120), (316, 200), ref_bgr, -1)
        # Off-field spectator (id 99) at u=10..40 => x_m=-9m (outside pitch)
        cv2.rectangle(frame, (10, 100), (40, 180), (200, 200, 200), -1)
        writer.write(frame)
    writer.release()
    return path


def _write_camera_calibration(
    path: Path, video_path: Path, frame_count: int, *, uncalibrated: set[int] = frozenset()
) -> Path:
    frames = []
    for idx in range(1, frame_count + 1):
        frames.append(
            {
                "frame_index": idx,
                "matrix_undistorted_pixel_to_metre": (
                    None if idx in uncalibrated else _SCALE_MATRIX.tolist()
                ),
                "sources": [],
                "next_keyframe_weight": None,
                "disagreement_metres": None,
                "continuity_error_metres": None,
                "reason": "test_gap" if idx in uncalibrated else None,
            }
        )
    payload = {
        "schema_version": 1,
        "video_sha256": sha256_file(video_path),
        "video": {"fps": _FPS, "frame_count": frame_count},
        "config": {},
        "frame_mask": {"roi": None, "ignored": []},
        "lens": {"width": _WIDTH, "height": _HEIGHT, "k1": 0.0},
        "frames": frames,
    }
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _make_boxes(
    rows: list[tuple[tuple[float, float, float, float], int, float, int | None]],
) -> SimpleNamespace:
    if not rows:
        return SimpleNamespace(xyxy=[], cls=[], conf=[], id=None)
    return SimpleNamespace(
        xyxy=[list(r[0]) for r in rows],
        cls=[r[1] for r in rows],
        conf=[r[2] for r in rows],
        id=None if rows[0][3] is None else [r[3] for r in rows],
    )


class _FakeFootballDetector:
    names: ClassVar[dict[int, str]] = {0: "ball", 1: "goalkeeper", 2: "player", 3: "referee"}

    def __init__(self, frame_count: int, *, fail_on_call: int | None = None) -> None:
        self.frame_count = frame_count
        self.fail_on_call = fail_on_call
        self.calls = 0
        self.devices: list[str] = []
        self.agnostic_nms: list[bool] = []

    def track(self, frame, **kwargs):
        self.calls += 1
        self.agnostic_nms.append(kwargs["agnostic_nms"])
        self.devices.append(kwargs.get("device", ""))
        if self.fail_on_call is not None and self.calls == self.fail_on_call:
            raise RuntimeError("simulated interruption")
        # Use call index as frame offset; caller may resume from any frame.
        idx = self.calls - 1
        shift = min(idx, self.frame_count - 1)
        rows = [
            ((150.0 + shift, 100.0, 190.0 + shift, 180.0), 2, 0.92, 10),
            ((400.0 - shift, 160.0, 440.0 - shift, 240.0), 2, 0.89, 20),
            ((280.0, 120.0, 316.0, 200.0), 3, 0.85, 30),
            ((10.0, 100.0, 40.0, 180.0), 2, 0.95, 99),  # off-field, must be filtered
        ]
        return [SimpleNamespace(boxes=_make_boxes(rows), names=self.names)]


class _FakeBallDetector:
    names: ClassVar[dict[int, str]] = {0: "ball"}

    def __init__(self, *, omit_calls: set[int] = frozenset()) -> None:
        self.calls = 0
        self.omit_calls = omit_calls

    def predict(self, crop, **kwargs):
        self.calls += 1
        if self.calls in self.omit_calls:
            return [SimpleNamespace(boxes=SimpleNamespace(xyxy=np.empty((0, 4)), conf=np.empty(0)))]
        # Emit a higher-conf OFF-FIELD false positive (x=5..10 => x_m=-12.5m) AND a valid
        # on-field ball (x=250..254 => x_m=36.4m). PitchFilter must reject the off-field one
        # BEFORE select_ball chooses the winner.
        xyxy = np.array(
            [
                [5.0, 100.0, 9.0, 104.0],
                [250.0, 180.0, 254.0, 184.0],
            ],
            dtype=np.float64,
        )
        conf = np.array([0.95, 0.72], dtype=np.float64)
        return [SimpleNamespace(boxes=SimpleNamespace(xyxy=xyxy, conf=conf))]


def _record(tracking: Path) -> tuple[str, str | None]:
    path = tracking.with_name(tracking.name + ".fixed_camera_run.json")
    record = json.loads(path.read_text(encoding="utf-8"))
    return record["propagation_method"], record.get("tracking_sha256")


class PipelineEndToEndTest(TrackerYamlFixtureMixin, unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.frame_count = 20
        self.video = _write_synthetic_video(self.root / "clip.avi", self.frame_count)
        self.calib = _write_camera_calibration(
            self.root / "camera_calibration.json",
            self.video,
            self.frame_count,
            uncalibrated={10},
        )
        self.config = PipelineConfig(
            detection=DetectionConfig(ball_tile_size=0, ball_max_box_ratio=0.05),
            pitch=PitchConfig(margin_metres=1.0),
            export=ExportConfig(min_player_trail_frames=5),
            team=TeamConfig(fit_frames=5, min_samples_to_fit=4),
        )

    def test_end_to_end_connects_all_stages_and_respects_v1_contract(self) -> None:
        out_json = self.root / "tracking.json"
        summary_json = self.root / "summary.json"
        ball_det = _FakeBallDetector(omit_calls={5})
        summary = run_pipeline(
            self.video,
            self.calib,
            out_json,
            detector=_FakeFootballDetector(self.frame_count),
            ball_detector=ball_det,
            config=self.config,
            device="cpu",
            summary_json=summary_json,
            progress_every=0,
        )

        self.assertTrue(summary.validation_valid)
        self.assertEqual(0, summary.validation_errors)
        self.assertEqual(100.0, summary.to_dict()["export_rules"]["max_ball_speed_kmh"])
        self.assertEqual(self.frame_count, summary.total_frames)
        self.assertEqual(self.frame_count - 1, summary.calibrated_frames)
        self.assertEqual(1, summary.uncalibrated_frames)
        self.assertTrue(summary.team_fitted)
        self.assertEqual(0, summary.team_omitted_tracks)
        # Ball omitted on uncalibrated frame 10 (never invoked) and on call 5 (no detection).
        self.assertEqual(self.frame_count - 1, ball_det.calls)
        self.assertEqual(self.frame_count - 2, summary.ball_frames)

        report = validate_file(out_json)
        self.assertTrue(report.is_valid, report.format())
        payload = json.loads(out_json.read_text(encoding="utf-8"))
        self.assertEqual(self.frame_count, len(payload["frames"]))
        # Frame 10 was uncalibrated => entities must be empty.
        self.assertEqual([], payload["frames"][9]["entities"])
        # Frame 5 had no ball => ball id 0 must be omitted.
        self.assertFalse(any(e["type"] == "ball" for e in payload["frames"][4]["entities"]))
        # Frame 15 must have 2 players (distinct teams 1 & 2, dense ids 1..2), 1 referee
        # (id >= 1_000_000, team_id null), and 1 ball (id 0, team_id null, on-field ~36.4m).
        entities_f15 = payload["frames"][14]["entities"]
        players = [e for e in entities_f15 if e["type"] == "player"]
        refs = [e for e in entities_f15 if e["type"] == "referee"]
        balls = [e for e in entities_f15 if e["type"] == "ball"]
        self.assertEqual(2, len(players))
        self.assertEqual({1, 2}, {p["id"] for p in players})
        self.assertEqual({1, 2}, {p["team_id"] for p in players})
        self.assertEqual(1, len(refs))
        self.assertGreaterEqual(refs[0]["id"], 1_000_000)
        self.assertIsNone(refs[0]["team_id"])
        self.assertEqual(1, len(balls))
        self.assertEqual(0, balls[0]["id"])
        self.assertIsNone(balls[0]["team_id"])
        self.assertAlmostEqual(36.4, balls[0]["x"], places=1)
        self.assertTrue(summary_json.is_file())
        self.assertIn("Validation: VALID", summary.format())
        self.assertEqual(_record(out_json), ("precomputed", sha256_file(out_json)))

    def test_the_run_record_names_the_method_of_the_calibration_used(self) -> None:
        out_json = self.root / "tracking.json"
        payload = json.loads(self.calib.read_text(encoding="utf-8"))
        self.calib.write_text(json.dumps({**payload, "fixed_camera": {}}), encoding="utf-8")
        options = {"config": self.config, "device": "cpu", "progress_every": 0}
        work_dir = self.root / "work"
        for resume in (False, True):
            with self.subTest(resume=resume):
                run_pipeline(
                    self.video,
                    self.calib,
                    out_json,
                    detector=_FakeFootballDetector(self.frame_count),
                    work_dir=work_dir,
                    resume=resume,
                    **options,
                )
                self.assertEqual(_record(out_json), ("fixed_camera", sha256_file(out_json)))

    def _fixed_camera_run(self, out_json: Path) -> None:
        payload = json.loads(self.calib.read_text(encoding="utf-8"))
        self.calib.write_text(json.dumps({**payload, "fixed_camera": {}}), encoding="utf-8")
        run_pipeline(
            self.video,
            self.calib,
            out_json,
            detector=_FakeFootballDetector(self.frame_count),
            config=self.config,
            device="cpu",
            progress_every=0,
        )

    def _assert_not_publishable(self, tracking: Path) -> None:
        with self.assertRaisesRegex(InboxPublishError, "--fixed-camera-reviewed"):
            publish_run(
                tracking_path=tracking,
                source_video=self.video,
                discover_camera_calibration=False,
                inbox_dir=self.root / "inbox",
            )

    def test_the_first_fixed_camera_run_creates_the_output_directory(self) -> None:
        out_json = self.root / "new" / "deeper" / "tracking.json"
        self._fixed_camera_run(out_json)
        self.assertEqual(_record(out_json), ("fixed_camera", sha256_file(out_json)))
        self._assert_not_publishable(out_json)

    def test_the_record_takes_the_digest_of_the_bytes_this_run_wrote(self) -> None:
        out_json = self.root / "tracking.json"
        own: list[bytes] = []

        def replaced_by_another_run(path, **kwargs):
            report = validate_file(path, **kwargs)
            own.append(Path(path).read_bytes())
            Path(path).write_bytes(own[0] + b" ")
            return report

        with mock.patch("pipeline.validate_file", side_effect=replaced_by_another_run):
            self._fixed_camera_run(out_json)
        self.assertEqual(_record(out_json)[1], hashlib.sha256(own[0]).hexdigest())

        # A run of another method finishes last: its record replaces this one, but cannot
        # release the fixed_camera content, even with no camera report to be found.
        out_json.write_bytes(own[0])
        write_run_record(out_json, "orb_keyframe", "0" * 64)
        self._assert_not_publishable(out_json)
        write_run_record(out_json, "orb_keyframe", sha256_file(out_json))
        self._assert_not_publishable(out_json)

    def test_a_fixed_camera_run_that_dies_after_exporting_stays_blocked(self) -> None:
        out_json = self.root / "tracking.json"
        with (
            mock.patch("pipeline.validate_file", side_effect=OSError("disk gone")),
            self.assertRaisesRegex(OSError, "disk gone"),
        ):
            self._fixed_camera_run(out_json)
        self.assertTrue(out_json.is_file())
        self._assert_not_publishable(out_json)

    def test_a_precomputed_report_replaced_after_loading_keeps_its_method(self) -> None:
        plain = self.calib.read_text(encoding="utf-8")
        fixed = json.dumps({**json.loads(plain), "fixed_camera": {}})
        out_json = self.root / "tracking.json"
        for loaded, replacement, method in (
            (fixed, plain, "fixed_camera"),
            (plain, fixed, "precomputed"),
        ):
            self.calib.write_text(loaded, encoding="utf-8")
            # The kind of input is detected first, from a separate read of the same file.
            with (
                self.subTest(method=method),
                mock.patch(
                    "pipeline_checkpoint.detect_calibration_kind",
                    return_value="camera_calibration",
                ),
                replaced_after_first_read(self.calib, replacement),
            ):
                run_pipeline(
                    self.video,
                    self.calib,
                    out_json,
                    detector=_FakeFootballDetector(self.frame_count),
                    config=self.config,
                    device="cpu",
                    progress_every=0,
                )
                self.assertEqual(self.calib.read_text(encoding="utf-8"), replacement)
                self.assertEqual(_record(out_json)[0], method)

    def test_single_team_fails_before_export(self) -> None:
        same_color_video = _write_synthetic_video(
            self.root / "same_color.avi",
            self.frame_count,
            t1_bgr=(230, 40, 20),
            t2_bgr=(230, 40, 20),
        )
        same_calib = _write_camera_calibration(
            self.root / "same_calib.json", same_color_video, self.frame_count
        )
        out_json = self.root / "fallback.json"
        summary_json = self.root / "summary.json"
        with self.assertRaisesRegex(ValueError, "Could not fit two team color clusters"):
            run_pipeline(
                same_color_video,
                same_calib,
                out_json,
                detector=_FakeFootballDetector(self.frame_count),
                config=self.config,
                device="cpu",
                summary_json=summary_json,
                progress_every=0,
            )
        self.assertFalse(out_json.exists())
        self.assertFalse(summary_json.exists())

    def test_player_track_without_a_jersey_crop_is_omitted_and_counted(self) -> None:
        out_json = self.root / "tracking.json"
        original_extract = TeamClassifier.extract_feature

        def extract_feature(classifier, frame, box):
            if box[0] == 500:
                return None
            return original_extract(classifier, frame, box)

        # Add one more player with no crop throughout the clip.
        detector = _FakeFootballDetector(self.frame_count)
        original_track = detector.track

        def track(frame, **kwargs):
            result = original_track(frame, **kwargs)
            boxes = result[0].boxes
            boxes.xyxy.append([500.0, 100.0, 540.0, 180.0])
            boxes.cls.append(2)
            boxes.conf.append(0.9)
            boxes.id.append(40)
            return result

        with (
            mock.patch.object(detector, "track", side_effect=track),
            mock.patch.object(
                TeamClassifier,
                "extract_feature",
                autospec=True,
                side_effect=extract_feature,
            ),
        ):
            summary = run_pipeline(
                self.video,
                self.calib,
                out_json,
                detector=detector,
                config=self.config,
                device="cpu",
                progress_every=0,
            )

        self.assertTrue(summary.team_fitted)
        self.assertEqual(1, summary.to_dict()["team_classification"]["omitted_tracks"])
        confirmed_frames = summary.calibrated_frames - self.config.tracking.min_confirmed_frames + 1
        self.assertEqual({"player": confirmed_frames}, summary.export_rules.omitted["missing_team"])
        self.assertTrue(validate_file(out_json).is_valid)
        self.assertEqual({10, 20}, set(summary.export_rules.player_ids))

    def test_batch_checkpoint_resume_recovers_after_interruption_and_skips_completed(self) -> None:
        work_dir = self.root / "work"
        out_json = self.root / "resumed.json"

        # Run 1: fails on frame 11 after batches 1..5 and 6..10 have been persisted.
        with self.assertRaisesRegex(RuntimeError, "simulated interruption"):
            run_pipeline(
                self.video,
                self.calib,
                out_json,
                detector=_FakeFootballDetector(self.frame_count, fail_on_call=11),
                config=self.config,
                device="cpu",
                work_dir=work_dir,
                batch_size=5,
                progress_every=0,
            )
        self.assertFalse(out_json.exists())
        for filename in ("batch_000001_000005.json", "batch_000006_000010.json"):
            batch_path = work_dir / "batches" / filename
            batch = json.loads(batch_path.read_bytes())
            for frame in batch["frames"]:
                frame.pop("calibration_provenance", None)
                for item in frame["tracks"]:
                    item.pop("clamped")
            batch_path.write_text(json.dumps(batch), encoding="utf-8")

        # Run 2: resume finishes frames 11..20 without re-running 1..10.
        det_resume = _FakeFootballDetector(self.frame_count)
        summary = run_pipeline(
            self.video,
            self.calib,
            out_json,
            detector=det_resume,
            config=self.config,
            device="cpu",
            work_dir=work_dir,
            batch_size=5,
            resume=True,
            progress_every=0,
        )
        self.assertEqual(10, summary.resumed_frames)
        self.assertEqual(10, det_resume.calls)
        self.assertEqual([True] * 10, det_resume.agnostic_nms)
        self.assertTrue(validate_file(out_json).is_valid)
        progress = json.loads((work_dir / "progress.json").read_text(encoding="utf-8"))
        self.assertEqual("completed", progress["stage"])
        self.assertEqual(100.0, progress["progress_percent"])

        # Run 3: re-running with --resume when all batches exist makes 0 detector calls.
        det_zero = _FakeFootballDetector(self.frame_count)
        v1 = out_json.read_bytes()
        summary_cached = run_pipeline(
            self.video,
            self.calib,
            out_json,
            detector=det_zero,
            config=self.config,
            device="cpu",
            work_dir=work_dir,
            batch_size=5,
            resume=True,
            contract_version=2,
            progress_every=0,
        )
        self.assertEqual(self.frame_count, summary_cached.resumed_frames)
        self.assertEqual(0, det_zero.calls)
        self.assertTrue(validate_file(out_json).is_valid)
        v2 = json.loads(out_json.read_bytes())
        self.assertEqual(2, v2.pop("schema_version"))
        clamp_values = {"historical": [], "new": []}
        for frame in v2["frames"]:
            frame.pop("calibration")
            batch_kind = "historical" if frame["frame_id"] <= 10 else "new"
            for entity in frame["entities"]:
                self.assertIsNotNone(entity.pop("confidence"))
                clamp_values[batch_kind].append(entity.pop("clamped"))
        self.assertTrue(clamp_values["historical"])
        self.assertTrue(clamp_values["new"])
        self.assertTrue(all(value is None for value in clamp_values["historical"]))
        self.assertTrue(all(isinstance(value, bool) for value in clamp_values["new"]))
        stripped = self.root / "stripped.json"
        stripped.write_text(
            json.dumps(v2, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
            encoding="utf-8",
        )
        self.assertEqual(v1, stripped.read_bytes())

        # Incompatible parameter change on --resume must fail fast.
        with self.assertRaisesRegex(ValueError, "does not match current run parameters"):
            run_pipeline(
                self.video,
                self.calib,
                out_json,
                detector=det_zero,
                config=self.config,
                imgsz=640,
                device="cpu",
                work_dir=work_dir,
                batch_size=5,
                resume=True,
                progress_every=0,
            )

    def test_resume_rejects_changed_calibration_team_and_tracker_before_calibration(self) -> None:
        tracker = self.root / "tracker.yaml"
        tracker.write_text("tracker_type: botsort\nmatch_thresh: 0.8\n", encoding="utf-8")
        config = self.config
        work_dir = self.root / "work"
        out_json = self.root / "tracking.json"
        kwargs = {
            "tracker": str(tracker),
            "device": "cpu",
            "work_dir": work_dir,
            "batch_size": 5,
            "progress_every": 0,
        }
        with self.assertRaisesRegex(RuntimeError, "simulated interruption"):
            run_pipeline(
                self.video,
                self.calib,
                out_json,
                config=config,
                detector=_FakeFootballDetector(self.frame_count, fail_on_call=6),
                **kwargs,
            )
        meta = json.loads((work_dir / "checkpoint_meta.json").read_text(encoding="utf-8"))
        self.assertEqual(sha256_file(self.calib), meta["calibration_sha256"])
        self.assertEqual(asdict(config.team), meta["team"])
        self.assertEqual(sha256_file(tracker), meta["tracker_sha256"])
        self.assertIs(True, meta["detection"]["agnostic_nms"])

        changed_calib = self.root / "changed_calibration.json"
        changed_calib.write_bytes(self.calib.read_bytes() + b"\n")
        changed_team = replace(config, team=replace(config.team, crop_top_ratio=0.25))
        per_class = replace(config, detection=replace(config.detection, agnostic_nms=False))
        changes = [
            ("detection", self.calib, per_class),
            ("calibration_sha256", changed_calib, config),
            ("team", self.calib, changed_team),
            ("tracker_sha256", self.calib, config),
        ]
        with mock.patch("pipeline.resolve_calibration") as calibrate:
            for field, calibration, current_config in changes:
                with self.subTest(field=field):
                    if field == "tracker_sha256":
                        tracker.write_text(
                            "tracker_type: botsort\nmatch_thresh: 0.7\n", encoding="utf-8"
                        )
                    with self.assertRaisesRegex(ValueError, rf"changed: {field}"):
                        run_pipeline(
                            self.video,
                            calibration,
                            out_json,
                            config=current_config,
                            detector=_FakeFootballDetector(self.frame_count),
                            resume=True,
                            **kwargs,
                        )
            calibrate.assert_not_called()

    def test_checkpoint_batches_survive_run_without_resume(self) -> None:
        work_dir = self.root / "work"
        out_json = self.root / "tracking.json"
        kwargs = {
            "config": self.config,
            "device": "cpu",
            "work_dir": work_dir,
            "batch_size": 5,
            "progress_every": 0,
        }
        with self.assertRaisesRegex(RuntimeError, "simulated interruption"):
            run_pipeline(
                self.video,
                self.calib,
                out_json,
                detector=_FakeFootballDetector(self.frame_count, fail_on_call=6),
                **kwargs,
            )
        batch = work_dir / "batches" / "batch_000001_000005.json"
        saved_batch = batch.read_bytes()
        with (
            mock.patch("pipeline.resolve_calibration") as calibrate,
            self.assertRaisesRegex(ValueError, "Existing batch checkpoints.*--resume"),
        ):
            run_pipeline(
                self.video,
                self.calib,
                out_json,
                detector=_FakeFootballDetector(self.frame_count),
                **kwargs,
            )
        calibrate.assert_not_called()
        self.assertEqual(saved_batch, batch.read_bytes())

    def test_missing_default_person_or_ball_weights_fail_before_calibration(self) -> None:
        person = self.root / "person.pt"
        ball = self.root / "ball.pt"
        config = replace(
            self.config, weights=replace(self.config.weights, person=str(person), ball=str(ball))
        )
        with mock.patch("pipeline.resolve_calibration") as calibrate:
            with self.assertRaisesRegex(FileNotFoundError, "Person model weights not found"):
                run_pipeline(
                    self.video, self.calib, self.root / "out.json", config=config, device="cpu"
                )
            person.touch()
            with self.assertRaisesRegex(FileNotFoundError, "Ball model weights not found"):
                run_pipeline(
                    self.video, self.calib, self.root / "out.json", config=config, device="cpu"
                )
        calibrate.assert_not_called()

    def test_ball_model_without_ball_class_fails_before_calibration(self) -> None:
        with (
            mock.patch("pipeline.resolve_calibration") as calibrate,
            self.assertRaisesRegex(ValueError, "Ball model has no ball class"),
        ):
            run_pipeline(
                self.video,
                self.calib,
                self.root / "out.json",
                detector=_FakeFootballDetector(self.frame_count),
                ball_detector=SimpleNamespace(names={0: "player"}),
                config=self.config,
                device="cpu",
            )
        calibrate.assert_not_called()

    def test_ball_rate_counts_only_frames_with_exported_balls(self) -> None:
        out_json = self.root / "tracking.json"
        ball_detector = _FakeBallDetector()
        predict = ball_detector.predict

        def predict_with_jump(*args, **kwargs):
            results = predict(*args, **kwargs)
            if ball_detector.calls == 2:
                results[0].boxes.xyxy[1, [0, 2]] += 50
            return results

        with mock.patch.object(ball_detector, "predict", side_effect=predict_with_jump):
            summary = run_pipeline(
                self.video,
                self.calib,
                out_json,
                detector=_FakeFootballDetector(self.frame_count),
                ball_detector=ball_detector,
                config=self.config,
                device="cpu",
                progress_every=0,
            )

        payload = json.loads(out_json.read_text(encoding="utf-8"))
        exported_balls = sum(
            any(entity["type"] == "ball" for entity in frame["entities"])
            for frame in payload["frames"]
        )
        self.assertGreater(ball_detector.calls, exported_balls)
        self.assertEqual(exported_balls, summary.ball_frames)
        self.assertEqual(
            round(exported_balls / self.frame_count, 4), summary.to_dict()["ball_detection_rate"]
        )

    def test_keyframe_calibration_dir_runs_camera_motion_and_caches_on_resume(self) -> None:
        kf_dir = self.root / "keyframes"
        kf_dir.mkdir()
        (kf_dir / "manifest.json").write_text(
            json.dumps({"keyframes": [], "video": {"sha256": sha256_file(self.video)}}),
            encoding="utf-8",
        )
        work_dir = self.root / "kf_work"
        out_json = self.root / "kf_tracking.json"
        call_count = 0

        def fake_process_video(video_path, calib_dir, output_dir, **kwargs):
            nonlocal call_count
            call_count += 1
            out = Path(output_dir)
            out.mkdir(parents=True, exist_ok=True)
            report_path = out / "camera_calibration.json"
            _write_camera_calibration(report_path, Path(video_path), self.frame_count)
            payload = json.loads(report_path.read_text(encoding="utf-8"))
            payload["config"] = asdict(self.config.camera_motion)
            payload["calibration_manifest_sha256"] = sha256_file(kf_dir / "manifest.json")
            report_path.write_text(json.dumps(payload), encoding="utf-8")
            return payload

        with mock.patch("pipeline_checkpoint.process_video", side_effect=fake_process_video):
            first = run_pipeline(
                self.video,
                kf_dir,
                out_json,
                detector=_FakeFootballDetector(self.frame_count),
                config=self.config,
                device="cpu",
                work_dir=work_dir,
                batch_size=10,
                progress_every=0,
            )
            second = run_pipeline(
                self.video,
                kf_dir,
                out_json,
                detector=_FakeFootballDetector(self.frame_count),
                config=self.config,
                device="cpu",
                work_dir=work_dir,
                batch_size=10,
                resume=True,
                progress_every=0,
            )
        self.assertEqual(1, call_count)
        self.assertEqual("keyframes", first.calibration_kind)
        self.assertEqual("keyframes_cached", second.calibration_kind)
        meta = json.loads((work_dir / "checkpoint_meta.json").read_text(encoding="utf-8"))
        self.assertEqual(sha256_file(kf_dir / "manifest.json"), meta["calibration_sha256"])
        # The resumed run, from the cached calibration, records the method too.
        self.assertEqual(_record(out_json), ("orb_keyframe", sha256_file(out_json)))

    def _keyframe_run(self, *, k1: float = 0.0, fail_on_call: int | None = None):
        """One run from keyframes; ``k1`` is what calibrating again would give now."""
        kf_dir, work_dir = self.root / "keyframes", self.root / "kf_work"
        kf_dir.mkdir(exist_ok=True)
        (kf_dir / "manifest.json").write_text('{"keyframes": []}', encoding="utf-8")

        def fake_process_video(video_path, calib_dir, output_dir, **kwargs):
            report = Path(output_dir) / "camera_calibration.json"
            report.parent.mkdir(parents=True, exist_ok=True)
            _write_camera_calibration(report, Path(video_path), self.frame_count)
            payload = json.loads(report.read_text(encoding="utf-8"))
            payload["config"] = asdict(self.config.camera_motion)
            payload["calibration_manifest_sha256"] = sha256_file(kf_dir / "manifest.json")
            payload["lens"]["k1"] = k1
            report.write_text(json.dumps(payload), encoding="utf-8")

        with mock.patch(
            "pipeline_checkpoint.process_video", side_effect=fake_process_video
        ) as calibrate:
            summary = run_pipeline(
                self.video,
                kf_dir,
                self.root / "kf.json",
                detector=_FakeFootballDetector(self.frame_count, fail_on_call=fail_on_call),
                config=self.config,
                device="cpu",
                work_dir=work_dir,
                batch_size=5,
                resume=work_dir.exists(),
                progress_every=0,
            )
        return summary, calibrate.call_count

    def test_resume_does_not_accept_a_replaced_calibration_report(self) -> None:
        self._keyframe_run()
        report = self.root / "kf_work" / "camera_motion" / "camera_calibration.json"
        original, tracking = report.read_bytes(), (self.root / "kf.json").read_bytes()
        for change in ("lens", "matrix", "malformed"):
            payload = json.loads(original)
            if change == "lens":
                payload["lens"]["k1"] = -0.03
            elif change == "matrix":
                payload["frames"][0]["matrix_undistorted_pixel_to_metre"][0][2] += 5.0
            else:
                del payload["frames"][0]["frame_index"]
            report.write_text(json.dumps(payload), encoding="utf-8")
            with self.subTest(change=change):
                summary, calibrations = self._keyframe_run()
                self.assertEqual((1, "keyframes"), (calibrations, summary.calibration_kind))
                self.assertEqual(self.frame_count, summary.resumed_frames)
                self.assertEqual(original, report.read_bytes())
                self.assertEqual(tracking, (self.root / "kf.json").read_bytes())

    def test_resume_never_mixes_two_calibrations_after_the_cache_is_lost(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "simulated interruption"):
            self._keyframe_run(fail_on_call=11)
        shutil.rmtree(self.root / "kf_work" / "camera_motion")
        batches = sorted((self.root / "kf_work" / "batches").iterdir())
        saved = [path.read_bytes() for path in batches]
        for _ in range(2):  # The refused calibration must not become a valid cache.
            with self.assertRaisesRegex(ValueError, "different calibration"):
                self._keyframe_run(k1=-0.03)
        self.assertEqual(saved, [path.read_bytes() for path in batches])
        self.assertFalse((self.root / "kf.json").exists())
        shutil.rmtree(self.root / "kf_work" / "camera_motion")
        self.assertEqual(10, self._keyframe_run()[0].resumed_frames)

    def test_resume_refuses_malformed_batches(self) -> None:
        self._keyframe_run()
        path = self.root / "kf_work" / "batches" / "batch_000006_000010.json"
        original = path.read_text(encoding="utf-8")

        def track(key, value):
            return lambda batch: batch["frames"][0]["tracks"][0].update({key: value})

        def frame(key, value):
            return lambda batch: batch["frames"][0].update({key: value})

        changes = {
            "tracks not a list": frame("tracks", {}),
            "track not an object": frame("tracks", [1]),
            "calibrated": frame("calibrated", 1),
            "tracks without calibration": frame("calibrated", False),
            "provenance": frame("calibration_provenance", {"source": "x"}),
            "lifecycle": frame("lifecycle", {"observed": [1], "expired": [], "reopened": []}),
            "track id": track("track_id", "1"),
            "class": track("class_name", None),
            "confirmed": track("confirmed", "yes"),
            "nan position": track("x_metres", float("nan")),
            "huge position": track("y_metres", 10**400),
            "confidence": track("confidence", 2),
            "clamped": track("clamped", 1),
            "color": track("color_feature", [0.1, "a", 0.2]),
            "no calibration": lambda batch: batch.pop("calibration_sha256"),
            "other calibration": lambda batch: batch.update(calibration_sha256="0" * 64),
        }
        for label, change in changes.items():
            batch = json.loads(original)
            change(batch)
            path.write_text(json.dumps(batch), encoding="utf-8")
            with self.subTest(label), self.assertRaisesRegex(ValueError, "[Bb]atch checkpoint"):
                self._keyframe_run()

    def test_resume_requires_exact_integers_in_the_first_batch(self) -> None:
        self._keyframe_run()
        path = self.root / "kf_work" / "batches" / "batch_000001_000005.json"
        original = path.read_text(encoding="utf-8")
        for key in ("frame_index", "start_frame", "end_frame"):
            for value in (True, 1.0, 5.0, "1", None, 2):
                batch = json.loads(original)
                target = batch["frames"][0] if key == "frame_index" else batch
                target[key] = value
                path.write_text(json.dumps(batch), encoding="utf-8")
                with (
                    self.subTest(key=key, value=value),
                    self.assertRaisesRegex(ValueError, "mismatch in batch checkpoint"),
                ):
                    self._keyframe_run()

    def test_resume_says_that_an_older_checkpoint_format_is_incompatible(self) -> None:
        self._keyframe_run()
        path = self.root / "kf_work" / "checkpoint_meta.json"
        meta = json.loads(path.read_text(encoding="utf-8"))
        path.write_text(json.dumps(meta | {"schema_version": 3}), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "v3, which is incompatible with v4.*--work-dir"):
            self._keyframe_run()

    def test_cli_reports_a_malformed_calibration_without_a_traceback(self) -> None:
        good = json.loads(self.calib.read_text(encoding="utf-8"))
        path = self.root / "bad.json"
        no_index = [{"matrix_undistorted_pixel_to_metre": None}]
        no_matrix = [{"frame_index": 1}]
        bad_matrix = [{"frame_index": 1, "matrix_undistorted_pixel_to_metre": {"a": 1}}]
        cases = [[], [good], {**good, "frames": {}}, {**good, "frames": [1]}]
        cases += [{**good, "frames": frames} for frames in (no_index, no_matrix, bad_matrix)]
        for name in ("schema_version", "video_sha256", "lens", "frames"):
            cases.append({key: value for key, value in good.items() if key != name})
        (self.root / "ball.pt").write_bytes(b"fake")
        run = functools.partial(
            run_pipeline,
            detector=_FakeFootballDetector(self.frame_count),
            ball_detector=_FakeBallDetector(),
        )
        for case in cases:
            path.write_text(json.dumps(case), encoding="utf-8")
            stderr = io.StringIO()
            with (
                self.subTest(case=str(case)[:60]),
                mock.patch("pipeline_cli.run_pipeline", run),
                contextlib.redirect_stderr(stderr),
            ):
                with self.assertRaisesRegex(ValueError, "[Cc]alibration"):
                    load_camera_calibration(path, self.video)
                code = pipeline_cli.main(
                    [
                        *("--video", str(self.video), "--calibration", str(path)),
                        *("--output", str(self.root / "never.json")),
                        *("--ball-model", str(self.root / "ball.pt")),
                    ]
                )
                self.assertEqual(2, code)
                self.assertRegex(stderr.getvalue(), "ERROR: .*[Cc]alibration")

    def test_resolve_device_auto_prefers_cuda_then_mps_then_cpu(self) -> None:
        self.assertEqual("cpu", resolve_device("cpu"))
        self.assertEqual("cuda:1", resolve_device("cuda:1"))

        fake_cuda = SimpleNamespace(
            cuda=SimpleNamespace(is_available=lambda: True),
            backends=SimpleNamespace(mps=SimpleNamespace(is_available=lambda: False)),
        )
        with mock.patch.dict(sys.modules, {"torch": fake_cuda}):
            self.assertEqual("cuda:0", resolve_device("auto"))

        fake_mps = SimpleNamespace(
            cuda=SimpleNamespace(is_available=lambda: False),
            backends=SimpleNamespace(mps=SimpleNamespace(is_available=lambda: True)),
        )
        with mock.patch.dict(sys.modules, {"torch": fake_mps}):
            self.assertEqual("mps", resolve_device("auto"))

        fake_cpu = SimpleNamespace(
            cuda=SimpleNamespace(is_available=lambda: False),
            backends=SimpleNamespace(mps=SimpleNamespace(is_available=lambda: False)),
        )
        with mock.patch.dict(sys.modules, {"torch": fake_cpu}):
            self.assertEqual("cpu", resolve_device("auto"))

    def test_rejects_output_and_work_dir_collisions(self) -> None:
        with self.assertRaisesRegex(ValueError, "must differ from"):
            run_pipeline(
                self.video,
                self.calib,
                self.video,
                detector=_FakeFootballDetector(self.frame_count),
                config=self.config,
                device="cpu",
            )
        with self.assertRaisesRegex(ValueError, "Work directory"):
            run_pipeline(
                self.video,
                self.calib,
                self.root / "out.json",
                detector=_FakeFootballDetector(self.frame_count),
                config=self.config,
                device="cpu",
                work_dir=self.root,
            )

    def test_main_and_pipeline_cli_entrypoints(self) -> None:
        out_json = self.root / "cli_out.json"
        stdout = io.StringIO()
        with mock.patch("sys.stdout", stdout):
            rc = main_cli.main(
                [
                    "--video",
                    str(self.video),
                    "--calibration",
                    str(self.calib),
                    "--output",
                    str(out_json),
                    "--model",
                    "yolo26n.pt",
                    "--no-ball-model",
                    "--device",
                    "cpu",
                    "--min-player-trail-frames",
                    "5",
                    "--progress-every",
                    "0",
                ],
                detector_factory=lambda _w: _FakeFootballDetector(self.frame_count),
            )
        self.assertEqual(0, rc)
        self.assertIn("Validation: VALID", stdout.getvalue())
        self.assertIn("person=yolo26n.pt | ball=person_model", stdout.getvalue())
        self.assertTrue(validate_file(out_json).is_valid)

        # pipeline_cli rejects --resume without --work-dir
        stderr = io.StringIO()
        with mock.patch("sys.stderr", stderr), self.assertRaises(SystemExit) as cm:
            pipeline_cli.main(
                [
                    "--video",
                    str(self.video),
                    "--calibration",
                    str(self.calib),
                    "--output",
                    str(out_json),
                    "--resume",
                ]
            )
        self.assertEqual(2, cm.exception.code)
        self.assertIn("--resume requires --work-dir", stderr.getvalue())

    def test_verify_frame_count_is_only_available_in_inspection_mode(self) -> None:
        stderr = io.StringIO()
        with mock.patch("sys.stderr", stderr), self.assertRaises(SystemExit) as cm:
            main_cli.main(
                [
                    "--video",
                    str(self.video),
                    "--calibration",
                    str(self.calib),
                    "--output",
                    str(self.root / "out.json"),
                    "--verify-frame-count",
                ]
            )
        self.assertEqual(2, cm.exception.code)
        self.assertIn(
            "--verify-frame-count is only available in video inspection mode", stderr.getvalue()
        )

    def test_pipeline_cli_defaults_to_the_ta54_models(self) -> None:
        factory = mock.Mock(
            side_effect=[_FakeFootballDetector(self.frame_count), _FakeBallDetector()]
        )
        with mock.patch("sys.stdout", io.StringIO()):
            status = pipeline_cli.main(
                [
                    "--video",
                    str(self.video),
                    "--calibration",
                    str(self.calib),
                    "--output",
                    str(self.root / "tracking.json"),
                    "--device",
                    "cpu",
                    "--progress-every",
                    "0",
                ],
                detector_factory=factory,
            )
        self.assertEqual(0, status)
        self.assertEqual(
            [
                mock.call("football-player-detection-v9.pt"),
                mock.call("football-ball-detection-v2.pt"),
            ],
            factory.call_args_list,
        )


if __name__ == "__main__":
    unittest.main()
