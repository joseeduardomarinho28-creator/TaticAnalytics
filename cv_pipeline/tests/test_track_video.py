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

from config import DetectionConfig, PipelineConfig, TrackingConfig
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


if __name__ == "__main__":
    unittest.main()
