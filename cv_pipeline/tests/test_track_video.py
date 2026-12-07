from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from config import DetectionConfig, PipelineConfig, TrackingConfig, WeightsConfig
from models import TrackState
from track_video import TrackTrackerState, annotate_frame, extract_tracks, main, track_video
from video_io import FrameMask, PixelRect


def _boxes(xyxy: list[list[float]], cls: list[int], conf: list[float], ids: list[float] | None):
    return SimpleNamespace(
        xyxy=np.asarray(xyxy, dtype=np.float32),
        cls=np.asarray(cls, dtype=np.float32),
        conf=np.asarray(conf, dtype=np.float32),
        id=None if ids is None else np.asarray(ids, dtype=np.float32),
    )


class _FakeDetector:
    """Scripted detector mimicking Ultralytics ``YOLO.track`` without PyTorch."""

    def __init__(self, responses: list[Any], *, fail_on_call: int | None = None) -> None:
        self.responses = list(responses)
        self.fail_on_call = fail_on_call
        self.calls: list[dict[str, object]] = []
        self.predictor: Any = None
        self._run_index = 0

    def track(self, source: np.ndarray, **kwargs: Any) -> list[Any]:
        tracker = str(kwargs["tracker"])
        if (
            self.predictor is None
            or not hasattr(self.predictor, "trackers")
            or not kwargs["persist"]
        ):
            self.predictor = SimpleNamespace(trackers=[tracker], vid_path=[None])
            self._run_index = 0
        call_index = len(self.calls)
        text = Path(tracker).read_text(encoding="utf-8") if Path(tracker).is_file() else ""
        self.calls.append(
            {
                **kwargs,
                "frame": source.copy(),
                "active_tracker": self.predictor.trackers[0],
                "tracker_text": text,
            }
        )
        if self.fail_on_call is not None and call_index == self.fail_on_call:
            raise RuntimeError("simulated detector failure")
        boxes = self.responses[self._run_index] if self._run_index < len(self.responses) else None
        self._run_index += 1
        return [SimpleNamespace(names={0: "person", 32: "sports ball"}, boxes=boxes)]


class TrackVideoTest(unittest.TestCase):
    WIDTH = 160
    HEIGHT = 120

    def _write_video(self, directory: str, frames: int = 5) -> Path:
        path = Path(directory) / "synthetic.avi"
        writer = cv2.VideoWriter(
            str(path), cv2.VideoWriter_fourcc(*"MJPG"), 10.0, (self.WIDTH, self.HEIGHT)
        )
        if not writer.isOpened():
            self.skipTest("OpenCV build does not provide the MJPG test codec")
        for index in range(frames):
            writer.write(np.full((self.HEIGHT, self.WIDTH, 3), 40 + index * 20, dtype=np.uint8))
        writer.release()
        return path

    def _extract(
        self, result: Any, state: TrackTrackerState, *, frame: int = 1, mask=None, min_c=2
    ):
        return extract_tracks(
            result,
            frame_index=frame,
            frame_width=self.WIDTH,
            frame_height=self.HEIGHT,
            frame_mask=mask or FrameMask(),
            state=state,
            min_confirmed_frames=min_c,
        )

    def test_rejects_same_output_as_input_video_without_modifying_file(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            video = self._write_video(directory, frames=3)
            original = video.read_bytes()
            hardlink = Path(directory) / "hardlink.avi"
            os.link(video, hardlink)
            candidates = [video, video.parent / "." / video.name, hardlink]
            if os.name == "nt":
                candidates.append(video.with_name(video.name.upper()))

            for candidate in candidates:
                with self.subTest(output=str(candidate)):
                    with self.assertRaises(ValueError):
                        track_video(video, candidate, detector=_FakeDetector([]))
                    self.assertEqual(original, video.read_bytes())

            called = False

            def fail_factory(_w: str) -> _FakeDetector:
                nonlocal called
                called = True
                return _FakeDetector([])

            code = main(
                ["--video", str(video), "--output", str(hardlink)], detector_factory=fail_factory
            )
            self.assertEqual(2, code)
            self.assertFalse(called)
            self.assertEqual(original, video.read_bytes())

    def test_resets_tracker_state_between_runs_with_same_detector(self) -> None:
        boxes = _boxes([[20, 30, 50, 90]], [0], [0.85], ids=[1.0])
        detector = _FakeDetector([boxes] * 3)
        with tempfile.TemporaryDirectory() as d:
            video = self._write_video(d, frames=3)
            yaml_a, yaml_b = Path(d) / "a.yaml", Path(d) / "b.yaml"
            yaml_a.write_text("tracker_type: botsort\ntrack_buffer: 30\n", encoding="utf-8")
            yaml_b.write_text("tracker_type: bytetrack\ntrack_buffer: 30\n", encoding="utf-8")

            first = track_video(video, Path(d) / "o1.avi", detector=detector, tracker=str(yaml_a))
            second = track_video(
                video,
                Path(d) / "o2.avi",
                detector=detector,
                tracker=str(yaml_b),
                config=PipelineConfig(tracking=TrackingConfig(max_lost_frames=75)),
            )
            self.assertEqual((3, 3), (first.total_observations, second.total_observations))
            self.assertIn("tracker_type: botsort", str(detector.calls[0]["tracker_text"]))
            self.assertIn("tracker_type: bytetrack", str(detector.calls[3]["tracker_text"]))
            self.assertIn("track_buffer: 75", str(detector.calls[3]["tracker_text"]))
            self.assertNotEqual(
                detector.calls[0]["active_tracker"], detector.calls[3]["active_tracker"]
            )

    def test_applies_yaml_overrides_thresholds_and_forbids_silent_drop(self) -> None:
        f1 = _boxes(
            [[20, 30, 50, 90], [60, 30, 90, 90], [100, 40, 110, 50]],
            [0, 0, 32],
            [0.7, 0.4, 0.3],
            ids=[1.0, 2.0, 3.0],
        )
        f2 = _boxes([[22, 30, 52, 90]], [0], [0.15], ids=[1.0])
        detector = _FakeDetector([f1, f2])
        with tempfile.TemporaryDirectory() as d:
            video = self._write_video(d, frames=2)
            yaml_path = Path(d) / "custom.yaml"
            yaml_path.write_text(
                "tracker_type: botsort\ntrack_high_thresh: 0.25\n"
                "track_low_thresh: 0.1\nnew_track_thresh: 0.25\ntrack_buffer: 60\n",
                encoding="utf-8",
            )
            cfg = PipelineConfig(
                detection=DetectionConfig(person_confidence=0.6, ball_confidence=0.5),
                tracking=TrackingConfig(max_lost_frames=30, min_confirmed_frames=2),
            )
            summary = track_video(
                video,
                Path(d) / "o.avi",
                detector=detector,
                config=cfg,
                tracker=str(yaml_path),
                imgsz=640,
                device="cuda:0",
            )
            yaml_used = str(detector.calls[0]["tracker_text"])
            for expected in (
                "track_buffer: 30",
                "track_high_thresh: 0.6",
                "new_track_thresh: 0.6",
                "track_low_thresh: 0.1",
            ):
                self.assertIn(expected, yaml_used)
            self.assertEqual(
                ([0, 32], 640, "cuda:0", 0.1),
                (
                    detector.calls[0]["classes"],
                    detector.calls[0]["imgsz"],
                    detector.calls[0]["device"],
                    detector.calls[0]["conf"],
                ),
            )
            self.assertEqual([1], [t.track_id for t in summary.tracks])
            self.assertTrue(summary.tracks[0].confirmed)

            low_det = _FakeDetector([None, None])
            track_video(
                video,
                Path(d) / "low.avi",
                detector=low_det,
                tracker=str(yaml_path),
                config=PipelineConfig(detection=DetectionConfig(ball_confidence=0.05)),
            )
            self.assertEqual(0.05, low_det.calls[0]["conf"])

            with self.assertRaises(ImportError):
                track_video(
                    video,
                    Path(d) / "o2.avi",
                    detector=_FakeDetector([]),
                    tracker="botsort.yaml",
                    config=PipelineConfig(tracking=TrackingConfig(max_lost_frames=45)),
                )

    def test_extract_tracks_handles_invalid_boxes_duplicates_and_anchors(self) -> None:
        state = TrackTrackerState()
        mask = FrameMask(ignored=(PixelRect(0, 70, 160, 120),))
        self.assertEqual(([], True), self._extract(None, state, mask=mask))
        raw_only = SimpleNamespace(
            names={0: "person"}, boxes=_boxes([[10, 20, 40, 60]], [0], [0.6], None)
        )
        self.assertEqual(([], True), self._extract(raw_only, state, mask=mask))

        mixed = SimpleNamespace(
            names={0: "person", 32: "sports ball"},
            boxes=SimpleNamespace(
                xyxy=[
                    [10, 20, 40, 60],
                    [12, 20, 42, 60],
                    [50, 20, 70, 80],
                    [80, 40, 100, 80],
                    [10, 20, 40, 60],
                    [10, 20, 40, 60],
                    [10, 20, 40, 60],
                    [50, 20, 50, 60],
                    [10, 20, 40, 60],
                ],
                cls=[0, 0, 0, 32, 0, 0, 0, 0, 0],
                conf=[0.8, 0.9, 0.9, 0.7, 1.2, -0.1, float("nan"), 0.8, 0.8],
                id=[5.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0, 11.0, None],
            ),
        )
        tracks, had_none = self._extract(mixed, state, mask=mask)
        self.assertFalse(had_none)
        self.assertEqual([5, 7], [t.track_id for t in tracks])
        self.assertEqual(1, state.seen_counts[5])

    def test_consecutive_confirmation_and_confirmed_only_rendering(self) -> None:
        both = _boxes([[10, 10, 40, 60], [80, 10, 110, 60]], [0, 0], [0.8, 0.8], ids=[1.0, 2.0])
        only2 = _boxes([[80, 10, 110, 60]], [0], [0.8], ids=[2.0])
        responses = [both, only2, both, None, both]
        with tempfile.TemporaryDirectory() as d:
            video = self._write_video(d, frames=5)
            s3 = track_video(
                video,
                Path(d) / "o3.avi",
                detector=_FakeDetector(responses),
                config=PipelineConfig(tracking=TrackingConfig(min_confirmed_frames=3)),
            )
            by_id = {t.track_id: t for t in s3.tracks}
            self.assertFalse(by_id[1].confirmed)
            self.assertTrue(by_id[2].confirmed)
            self.assertEqual(1, s3.confirmed_ids)

            s4 = track_video(
                video,
                Path(d) / "o4.avi",
                detector=_FakeDetector(responses),
                config=PipelineConfig(tracking=TrackingConfig(min_confirmed_frames=4)),
            )
            self.assertEqual(0, s4.confirmed_ids)

        blank = np.zeros((self.HEIGHT, self.WIDTH, 3), dtype=np.uint8)
        state = TrackTrackerState()
        res = SimpleNamespace(
            names={0: "person"}, boxes=_boxes([[40, 50, 90, 100]], [0], [0.9], [9.0])
        )
        tentative, _ = self._extract(res, state, frame=1, min_c=2)
        confirmed, _ = self._extract(res, state, frame=2, min_c=2)
        self.assertEqual(
            (TrackState.TENTATIVE, TrackState.CONFIRMED), (tentative[0].state, confirmed[0].state)
        )
        drawn_t = annotate_frame(blank, tentative, frame_index=1, tracker_name="botsort.yaml")
        drawn_c = annotate_frame(blank, confirmed, frame_index=2, tracker_name="botsort.yaml")
        self.assertEqual(0, int(drawn_t[50:101, 40:91].sum()))
        self.assertEqual(0, int(blank.sum()))
        self.assertGreater(int(drawn_c[50:101, 40:91].sum()), 0)

    def test_tracks_majority_class_and_reports_mixed_class_ids(self) -> None:
        responses = [
            _boxes([[20, 30, 50, 90]], [32], [0.8], [1.0]),
            _boxes([[20, 30, 50, 90]], [0], [0.8], [1.0]),
            _boxes([[20, 30, 50, 90]], [0], [0.8], [1.0]),
        ]
        with tempfile.TemporaryDirectory() as d:
            summary = track_video(
                self._write_video(d, frames=3),
                Path(d) / "o.avi",
                detector=_FakeDetector(responses),
                config=PipelineConfig(tracking=TrackingConfig(min_confirmed_frames=2)),
            )
            self.assertEqual(
                (1, "person", {"person": 1}),
                (
                    summary.mixed_class_ids,
                    summary.tracks[0].class_name,
                    summary.unique_ids_by_class,
                ),
            )

    def test_mid_video_failure_preserves_existing_output_and_releases_writer(self) -> None:
        detector = _FakeDetector(
            [_boxes([[20, 30, 50, 90]], [0], [0.85], [1.0])] * 4, fail_on_call=2
        )
        released = False
        real_writer = cv2.VideoWriter

        class _SpyWriter:
            def __init__(self, *args: Any, **kwargs: Any) -> None:
                self._inner = real_writer(*args, **kwargs)

            def isOpened(self) -> bool:
                return self._inner.isOpened()

            def write(self, frame: np.ndarray) -> None:
                self._inner.write(frame)

            def release(self) -> None:
                nonlocal released
                released = True
                self._inner.release()

        with tempfile.TemporaryDirectory() as d:
            video = self._write_video(d, frames=4)
            output = Path(d) / "existing.avi"
            output.write_bytes(b"original-output")
            with patch("track_video.cv2.VideoWriter", _SpyWriter), self.assertRaises(RuntimeError):
                track_video(video, output, detector=detector)
            self.assertTrue(released)
            self.assertEqual(b"original-output", output.read_bytes())
            self.assertEqual({video.name, output.name}, {p.name for p in Path(d).iterdir()})

    def test_validates_frame_mask_and_applies_it_before_inference_and_via_cli(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            video = self._write_video(d, frames=2)
            bad_det = _FakeDetector([])
            with (
                patch("track_video.cv2.VideoWriter") as writer_cls,
                self.assertRaises(ValueError),
            ):
                track_video(
                    video,
                    Path(d) / "bad.avi",
                    detector=bad_det,
                    frame_mask=FrameMask(ignored=(PixelRect(0, 0, 999, 999),)),
                )
            writer_cls.assert_not_called()
            self.assertEqual([], bad_det.calls)
            self.assertEqual({video.name}, {p.name for p in Path(d).iterdir()})

            detector = _FakeDetector(
                [_boxes([[5, 5, 25, 30], [80, 30, 110, 90]], [0, 0], [0.9, 0.85], [1.0, 2.0])] * 2
            )
            summary_path = Path(d) / "summary.json"
            code = main(
                [
                    "--video",
                    str(video),
                    "--output",
                    str(Path(d) / "masked.avi"),
                    "--conf",
                    "0.35",
                    "--ignore-rect",
                    "0,0,40,40",
                    "--summary-json",
                    str(summary_path),
                    "--progress-every",
                    "0",
                ],
                detector_factory=lambda _w: detector,
            )
            self.assertEqual(0, code)
            self.assertEqual(0.35, detector.calls[0]["conf"])
            inferred = detector.calls[0]["frame"]
            assert isinstance(inferred, np.ndarray)
            self.assertEqual(0, int(inferred[0:40, 0:40].sum()))
            self.assertGreater(int(inferred[50:100, 60:120].sum()), 0)
            payload = json.loads(summary_path.read_text(encoding="utf-8"))
            self.assertEqual(
                ("botsort.yaml", [2]),
                (payload["tracker"], [t["track_id"] for t in payload["tracks"]]),
            )

    def test_cli_rejects_missing_video_before_loading_detector(self) -> None:
        called = False

        def fail_if_called(_w: str) -> _FakeDetector:
            nonlocal called
            called = True
            return _FakeDetector([])

        self.assertEqual(
            2, main(["--video", "/nonexistent/ta55-missing.mp4"], detector_factory=fail_if_called)
        )
        self.assertFalse(called)

    def test_rejects_summary_json_colliding_with_video_or_output_before_loading_detector(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            video = self._write_video(d, frames=3)
            video_bytes = video.read_bytes()
            video_hardlink = root / "video_hardlink.avi"
            os.link(video, video_hardlink)

            existing_out = root / "existing_out.avi"
            existing_out.write_bytes(b"existing-video-bytes")
            out_hardlink = root / "out_hardlink.avi"
            os.link(existing_out, out_hardlink)

            fresh_out = root / "fresh_out.avi"
            video_aliases: list[Path] = [
                video,
                root / "." / video.name,
                video_hardlink,
            ]
            fresh_out_aliases: list[Path] = [
                fresh_out,
                root / "." / fresh_out.name,
            ]
            if os.name == "nt":
                video_aliases.extend(
                    [
                        video.with_name(video.name.upper()),
                        Path(f"{video}."),
                        Path(f"{video} "),
                        Path(f"\\\\?\\{video.resolve()}"),
                    ]
                )
                fresh_out_aliases.extend(
                    [
                        fresh_out.with_name(fresh_out.name.upper()),
                        Path(f"{fresh_out}."),
                        Path(f"{fresh_out} "),
                        Path(f"\\\\?\\{fresh_out.resolve()}"),
                    ]
                )
                resolved_video = video.resolve()
                if resolved_video.drive and len(resolved_video.drive) == 2:
                    unc_video = Path(
                        f"\\\\localhost\\{resolved_video.drive[0]}${str(resolved_video)[2:]}"
                    )
                    if unc_video.exists():
                        video_aliases.append(unc_video)
                resolved_fresh = fresh_out.resolve()
                if resolved_fresh.drive and len(resolved_fresh.drive) == 2:
                    unc_parent = Path(
                        f"\\\\localhost\\{resolved_fresh.drive[0]}${str(resolved_fresh.parent)[2:]}"
                    )
                    if unc_parent.exists():
                        fresh_out_aliases.append(unc_parent / fresh_out.name)

            cases: list[tuple[str, Path, Path]] = []
            for alias in video_aliases:
                cases.append((f"summary==video({alias})", fresh_out, alias))
            for alias in fresh_out_aliases:
                cases.append((f"summary==fresh_output({alias})", fresh_out, alias))
            cases.append(("summary==existing_output", existing_out, existing_out))
            cases.append(("summary==existing_output_hardlink", existing_out, out_hardlink))

            for label, out_target, summary_target in cases:
                with self.subTest(case=label):
                    det = _FakeDetector([])
                    with (
                        patch("track_video.cv2.VideoWriter") as writer_cls,
                        self.assertRaises(ValueError),
                    ):
                        track_video(
                            video,
                            out_target,
                            detector=det,
                            summary_json=summary_target,
                        )
                    writer_cls.assert_not_called()
                    self.assertEqual([], det.calls)
                    self.assertEqual(video_bytes, video.read_bytes())
                    self.assertEqual(b"existing-video-bytes", existing_out.read_bytes())
                    self.assertFalse(fresh_out.exists())

                    called = False

                    def fail_factory(_w: str) -> _FakeDetector:
                        nonlocal called
                        called = True
                        return _FakeDetector([])

                    code = main(
                        [
                            "--video",
                            str(video),
                            "--output",
                            str(out_target),
                            "--summary-json",
                            str(summary_target),
                        ],
                        detector_factory=fail_factory,
                    )
                    self.assertEqual(2, code)
                    self.assertFalse(called)
                    self.assertEqual(video_bytes, video.read_bytes())
                    self.assertEqual(b"existing-video-bytes", existing_out.read_bytes())
                    self.assertFalse(fresh_out.exists())

    def test_rejects_output_or_summary_colliding_with_config_weights_or_tracker(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            video = self._write_video(d, frames=2)
            video_bytes = video.read_bytes()

            cfg_person = root / "cfg_person.pt"
            cfg_person.write_bytes(b"synthetic-person-weights")
            cfg_ball = root / "cfg_ball.pt"
            cfg_ball.write_bytes(b"synthetic-ball-weights")
            cli_model = root / "cli_model.pt"
            cli_model.write_bytes(b"synthetic-cli-model")
            tracker_yaml = root / "custom_tracker.yaml"
            tracker_yaml.write_text("tracker_type: botsort\ntrack_buffer: 30\n", encoding="utf-8")
            config_file = root / "pipeline.json"
            config_file.write_text(
                json.dumps(
                    {
                        "weights": {
                            "person": str(cfg_person),
                            "ball": str(cfg_ball),
                        }
                    }
                ),
                encoding="utf-8",
            )

            protected_files = {
                "config": config_file,
                "cli_model": cli_model,
                "cfg_person": cfg_person,
                "cfg_ball": cfg_ball,
                "tracker": tracker_yaml,
            }
            snapshots = {name: path.read_bytes() for name, path in protected_files.items()}
            hardlinks: dict[str, Path] = {}
            for name, path in protected_files.items():
                link = root / f"hl_{name}{path.suffix}"
                os.link(path, link)
                hardlinks[name] = link

            cfg = PipelineConfig(weights=WeightsConfig(person=str(cfg_person), ball=str(cfg_ball)))
            safe_out = root / "safe_out.avi"
            safe_summary = root / "safe_summary.json"

            for name, path in protected_files.items():
                for target_kind, target in (("direct", path), ("hardlink", hardlinks[name])):
                    for role, out_arg, summary_arg in (
                        ("output", target, safe_summary),
                        ("summary", safe_out, target),
                    ):
                        with self.subTest(role=role, input=name, kind=target_kind):
                            det = _FakeDetector([])
                            with (
                                patch("track_video.cv2.VideoWriter") as writer_cls,
                                self.assertRaises(ValueError),
                            ):
                                track_video(
                                    video,
                                    out_arg,
                                    detector=det,
                                    config=cfg,
                                    tracker=str(tracker_yaml),
                                    summary_json=summary_arg,
                                    config_path=config_file,
                                    model_path=cli_model,
                                )
                            writer_cls.assert_not_called()
                            self.assertEqual([], det.calls)

                            called = False

                            def fail_factory(_w: str) -> _FakeDetector:
                                nonlocal called
                                called = True
                                return _FakeDetector([])

                            code = main(
                                [
                                    "--video",
                                    str(video),
                                    "--config",
                                    str(config_file),
                                    "--model",
                                    str(cli_model),
                                    "--tracker",
                                    str(tracker_yaml),
                                    "--output",
                                    str(out_arg),
                                    "--summary-json",
                                    str(summary_arg),
                                ],
                                detector_factory=fail_factory,
                            )
                            self.assertEqual(2, code)
                            self.assertFalse(called)
                            self.assertEqual(video_bytes, video.read_bytes())
                            self.assertFalse(safe_out.exists())
                            self.assertFalse(safe_summary.exists())
                            for check_name, expected in snapshots.items():
                                self.assertEqual(expected, protected_files[check_name].read_bytes())

    def test_rejects_directory_and_invalid_parent_destinations_before_loading_detector(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            video = self._write_video(d, frames=2)
            safe_out = root / "safe_out.avi"
            safe_summary = root / "safe_summary.json"
            existing_dir = root / "subdir"
            existing_dir.mkdir()

            bad_cases: list[tuple[str, str | Path, str | Path | None]] = [
                ("output_is_dir", existing_dir, safe_summary),
                ("summary_is_dir", safe_out, existing_dir),
                ("output_parent_is_file", video / "child.avi", safe_summary),
                ("summary_parent_is_file", safe_out, video / "child.json"),
                ("output_empty_str", "", safe_summary),
                ("summary_empty_str", safe_out, ""),
            ]
            for label, out_arg, summary_arg in bad_cases:
                with self.subTest(case=label):
                    det = _FakeDetector([])
                    with (
                        patch("track_video.cv2.VideoWriter") as writer_cls,
                        self.assertRaises(ValueError),
                    ):
                        track_video(video, out_arg, detector=det, summary_json=summary_arg)
                    writer_cls.assert_not_called()

                    called = False

                    def fail_factory(_w: str) -> _FakeDetector:
                        nonlocal called
                        called = True
                        return _FakeDetector([])

                    argv = ["--video", str(video), "--output", str(out_arg)]
                    if summary_arg is not None:
                        argv.extend(["--summary-json", str(summary_arg)])
                    code = main(argv, detector_factory=fail_factory)
                    self.assertEqual(2, code)
                    self.assertFalse(called)

    def test_summary_json_is_written_atomically_and_replace_failure_cleans_temps(self) -> None:
        boxes = _boxes([[20, 30, 50, 90]], [0], [0.85], [1.0])
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            video = self._write_video(d, frames=3)
            output = root / "out.avi"
            summary_path = root / "summary.json"

            # Direct function call writes valid JSON atomically without leaving temp files.
            summary = track_video(
                video,
                output,
                detector=_FakeDetector([boxes] * 3),
                summary_json=summary_path,
            )
            self.assertEqual(3, summary.total_observations)
            payload = json.loads(summary_path.read_text(encoding="utf-8"))
            self.assertEqual(3, payload["total_observations"])
            self.assertEqual(
                {video.name, output.name, summary_path.name}, {p.name for p in root.iterdir()}
            )

            # Failure during video os.replace keeps old video & summary intact and removes temp.
            output.write_bytes(b"keep-video")
            summary_path.write_text('{"keep": true}\n', encoding="utf-8")
            with (
                patch("track_video.os.replace", side_effect=PermissionError("locked video")),
                self.assertRaises(PermissionError),
            ):
                track_video(
                    video,
                    output,
                    detector=_FakeDetector([boxes] * 3),
                    summary_json=summary_path,
                )
            self.assertEqual(b"keep-video", output.read_bytes())
            self.assertEqual('{"keep": true}\n', summary_path.read_text(encoding="utf-8"))
            self.assertEqual(
                {video.name, output.name, summary_path.name}, {p.name for p in root.iterdir()}
            )

            # Failure during JSON os.replace keeps old JSON intact and removes the temp file.
            real_replace = os.replace
            replace_calls = 0

            def fail_on_json_replace(src: Any, dst: Any) -> None:
                nonlocal replace_calls
                replace_calls += 1
                if replace_calls == 2:
                    raise PermissionError("locked json")
                real_replace(src, dst)

            with (
                patch("track_video.os.replace", side_effect=fail_on_json_replace),
                self.assertRaises(PermissionError),
            ):
                track_video(
                    video,
                    output,
                    detector=_FakeDetector([boxes] * 3),
                    summary_json=summary_path,
                )
            self.assertEqual(2, replace_calls)
            self.assertEqual('{"keep": true}\n', summary_path.read_text(encoding="utf-8"))
            self.assertEqual(
                {video.name, output.name, summary_path.name}, {p.name for p in root.iterdir()}
            )

    def test_posix_default_permissions_respect_umask(self) -> None:
        from track_video import _apply_default_permissions

        target = Path("/tmp/dummy.mp4")
        for umask_val, expected_mode in ((0o022, 0o644), (0o077, 0o600)):
            with self.subTest(umask=oct(umask_val)):
                with (
                    patch("track_video.os.name", "posix"),
                    patch("track_video.os.umask", side_effect=[umask_val, 0o022]) as mock_umask,
                    patch("track_video.os.chmod") as mock_chmod,
                ):
                    _apply_default_permissions(target)
                self.assertEqual(2, mock_umask.call_count)
                mock_chmod.assert_called_once_with(target, expected_mode)

    def test_cli_protects_default_output_nonexistent_inputs_resolved_tracker_and_mid_fail_json(
        self,
    ) -> None:
        boxes = _boxes([[20, 30, 50, 90]], [0], [0.85], [1.0])
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            video = self._write_video(d, frames=3)
            video_bytes = video.read_bytes()

            # Non-existent default output colliding with --summary-json, plus non-existent
            # default weights ("yolo26n.pt") and tracker ("botsort.yaml") in cwd.
            previous_cwd = Path.cwd()
            try:
                os.chdir(root)
                for label, argv in (
                    (
                        "default_output_vs_summary",
                        ["--video", str(video), "--summary-json", "output/tracked.mp4"],
                    ),
                    (
                        "output_vs_default_weights",
                        ["--video", str(video), "--output", "yolo26n.pt"],
                    ),
                    (
                        "summary_vs_default_weights",
                        [
                            "--video",
                            str(video),
                            "--output",
                            "ok.avi",
                            "--summary-json",
                            "yolo26n.pt",
                        ],
                    ),
                    (
                        "output_vs_default_tracker",
                        ["--video", str(video), "--output", "botsort.yaml"],
                    ),
                    (
                        "summary_vs_default_tracker",
                        [
                            "--video",
                            str(video),
                            "--output",
                            "ok.avi",
                            "--summary-json",
                            "botsort.yaml",
                        ],
                    ),
                    (
                        "missing_custom_tracker",
                        [
                            "--video",
                            str(video),
                            "--output",
                            "ok.avi",
                            "--tracker",
                            "missing_tracker.yaml",
                        ],
                    ),
                ):
                    with self.subTest(case=label):
                        called = False

                        def fail_factory(_w: str) -> _FakeDetector:
                            nonlocal called
                            called = True
                            return _FakeDetector([])

                        code = main(argv, detector_factory=fail_factory)
                        self.assertEqual(2, code)
                        self.assertFalse(called)
                        self.assertEqual(video_bytes, video.read_bytes())
                        self.assertFalse((root / "output").exists())
                        self.assertFalse((root / "ok.avi").exists())
            finally:
                os.chdir(previous_cwd)

            # Resolved bundled tracker path (e.g. inside ultralytics) is also protected.
            bundled = root / "bundled_botsort.yaml"
            bundled.write_text("tracker_type: botsort\ntrack_buffer: 30\n", encoding="utf-8")
            with patch("track_video._find_tracker_source", return_value=bundled):
                for label, out_arg, sum_arg in (
                    ("output_vs_resolved_tracker", bundled, root / "s.json"),
                    ("summary_vs_resolved_tracker", root / "o.avi", bundled),
                ):
                    with self.subTest(case=label):
                        with self.assertRaises(ValueError):
                            track_video(
                                video,
                                out_arg,
                                detector=_FakeDetector([]),
                                summary_json=sum_arg,
                            )
                        self.assertEqual(
                            "tracker_type: botsort\ntrack_buffer: 30\n",
                            bundled.read_text(encoding="utf-8"),
                        )

            # Mid-video failure preserves both existing output video and existing summary JSON.
            existing_out = root / "existing.avi"
            existing_out.write_bytes(b"keep-old-video")
            existing_summary = root / "existing_summary.json"
            existing_summary.write_text('{"old": 1}\n', encoding="utf-8")
            with self.assertRaises(RuntimeError):
                track_video(
                    video,
                    existing_out,
                    detector=_FakeDetector([boxes] * 3, fail_on_call=1),
                    summary_json=existing_summary,
                )
            self.assertEqual(b"keep-old-video", existing_out.read_bytes())
            self.assertEqual('{"old": 1}\n', existing_summary.read_text(encoding="utf-8"))

    def test_windows_junction_aliases_are_rejected_for_video_output_and_summary(self) -> None:
        if os.name != "nt":
            self.skipTest("NTFS directory junctions are Windows-specific")
        import subprocess

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            real_dir = root / "real_dir"
            real_dir.mkdir()
            junction_dir = root / "junction_dir"
            proc = subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(junction_dir), str(real_dir)],
                capture_output=True,
                text=True,
                check=False,
            )
            if proc.returncode != 0:
                self.skipTest(f"Could not create NTFS junction: {proc.stderr or proc.stdout}")
            try:
                video = self._write_video(str(real_dir), frames=2)
                video_bytes = video.read_bytes()
                junc_video = junction_dir / video.name
                out_real = real_dir / "out.avi"
                out_junc = junction_dir / "out.avi"

                for label, vid_arg, out_arg, sum_arg in (
                    ("summary_via_junction_vs_video", video, out_real, junc_video),
                    ("video_via_junction_vs_summary", junc_video, out_real, video),
                    ("output_via_junction_vs_summary", video, out_junc, out_real),
                    ("summary_via_junction_vs_output", video, out_real, out_junc),
                ):
                    with self.subTest(case=label):
                        called = False

                        def fail_factory(_w: str) -> _FakeDetector:
                            nonlocal called
                            called = True
                            return _FakeDetector([])

                        code = main(
                            [
                                "--video",
                                str(vid_arg),
                                "--output",
                                str(out_arg),
                                "--summary-json",
                                str(sum_arg),
                            ],
                            detector_factory=fail_factory,
                        )
                        self.assertEqual(2, code)
                        self.assertFalse(called)
                        self.assertEqual(video_bytes, video.read_bytes())
                        self.assertFalse(out_real.exists())
            finally:
                if junction_dir.exists():
                    os.rmdir(junction_dir)


if __name__ == "__main__":
    unittest.main()
