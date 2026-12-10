from __future__ import annotations

import sys
import tempfile
import unittest
from itertools import pairwise
from pathlib import Path
from types import SimpleNamespace
from typing import ClassVar

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from tracker_fixtures import TrackerYamlFixtureMixin

from ball_detector import (
    ball_class_ids,
    detect_ball,
    detect_ball_candidates,
    select_ball,
    tile_origins,
)
from config import ConfigError, DetectionConfig, PipelineConfig
from track_video import main, track_video
from video_io import FrameMask, PixelRect


def _result(rows: list[tuple[tuple[float, ...], float]]) -> list[SimpleNamespace]:
    boxes = SimpleNamespace(
        xyxy=np.asarray([box for box, _ in rows], dtype=np.float32).reshape(-1, 4),
        conf=np.asarray([score for _, score in rows], dtype=np.float32),
    )
    return [SimpleNamespace(boxes=boxes)]


class _FakeBallModel:
    """Returns one scripted list of (box, confidence) per ``predict`` call."""

    names: ClassVar[dict[int, str]] = {0: "ball"}

    def __init__(self, responses: list[list]) -> None:
        self.responses = responses
        self.calls: list[dict] = []

    def predict(self, image, **kwargs):
        self.calls.append({"shape": image.shape, **kwargs})
        index = len(self.calls) - 1
        return _result(self.responses[index] if index < len(self.responses) else [])


class _FakePersonModel:
    names: ClassVar[dict[int, str]] = {0: "ball", 2: "player"}

    def __init__(self) -> None:
        self.classes: list[int] = []

    def track(self, _frame, **kwargs):
        self.classes = kwargs["classes"]
        boxes = SimpleNamespace(
            xyxy=[[20, 30, 50, 90]],
            cls=[2],
            conf=[0.9],
            id=[1.0],  # one player, no ball
        )
        return [SimpleNamespace(boxes=boxes, names=self.names)]


class _FakePersonWithBallsModel:
    names: ClassVar[dict[int, str]] = {0: "ball", 2: "player"}

    def __init__(self, frames_balls: list[list[tuple[list[float], float, float]]]) -> None:
        self.frames_balls = frames_balls
        self.calls = 0

    def track(self, _frame, **kwargs):
        balls = self.frames_balls[self.calls] if self.calls < len(self.frames_balls) else []
        self.calls += 1
        xyxy = [[20.0, 30.0, 50.0, 90.0], *[box for box, _, _ in balls]]
        cls = [2, *[0 for _ in balls]]
        conf = [0.9, *[score for _, score, _ in balls]]
        ids = [1.0, *[tid for _, _, tid in balls]]
        boxes = SimpleNamespace(xyxy=xyxy, cls=cls, conf=conf, id=ids)
        return [SimpleNamespace(boxes=boxes, names=self.names)]


class _TileAwareBallModel:
    """Detects synthetic white square markers inside each crop.

    Markers cut by a crop edge are either missed or emitted as truncated edge boxes,
    reproducing the X=640 seam miss and truncated-box duplicate across overlapping tiles.
    """

    names: ClassVar[dict[int, str]] = {0: "ball"}

    def __init__(self, *, emit_truncated: bool = False) -> None:
        self.emit_truncated = emit_truncated
        self.calls: list[dict] = []

    def predict(self, image, **kwargs):
        self.calls.append({"shape": image.shape, **kwargs})
        h, w = image.shape[:2]
        mask = (image[:, :, 0] > 200).astype(np.uint8)
        count, _, stats, _ = cv2.connectedComponentsWithStats(mask)
        rows = []
        for idx in range(1, count):
            x = int(stats[idx, cv2.CC_STAT_LEFT])
            y = int(stats[idx, cv2.CC_STAT_TOP])
            bw = int(stats[idx, cv2.CC_STAT_WIDTH])
            bh = int(stats[idx, cv2.CC_STAT_HEIGHT])
            touches_border = x == 0 or y == 0 or (x + bw) >= w or (y + bh) >= h
            if touches_border:
                if self.emit_truncated:
                    # Higher score on the truncated half to verify unclipped preference.
                    rows.append(((float(x), float(y), float(x + bw), float(y + bh)), 0.85))
                continue
            rows.append(((float(x), float(y), float(x + bw), float(y + bh)), 0.80))
        return _result(rows)


class DetectBallTest(unittest.TestCase):
    def test_tiles_cover_the_frame_with_overlap_and_minimum_crops(self) -> None:
        self.assertEqual([0, 640, 1280], tile_origins(1920, 640))
        self.assertEqual([0, 427, 853, 1280], tile_origins(1920, 640, 64))
        self.assertEqual([0, 440], tile_origins(1080, 640, 64))
        self.assertEqual([0], tile_origins(500, 640, 64))
        self.assertEqual([0], tile_origins(1920, 0, 64))
        origins = tile_origins(1920, 640, 64)
        for left, right in pairwise(origins):
            self.assertGreaterEqual((left + 640) - right, 64)
        for bad_overlap in (-1, 640, 700):
            with self.assertRaises(ValueError):
                tile_origins(1920, 640, bad_overlap)

    def test_returns_best_box_in_frame_pixels_using_its_own_threshold(self) -> None:
        responses = [[] for _ in range(8)]
        responses[0] = [((10, 10, 20, 20), 0.5)]
        responses[5] = [((5, 6, 15, 16), 0.8), ((100, 100, 110, 110), 0.3)]  # tile (427, 440)
        model = _FakeBallModel(responses)
        config = DetectionConfig(ball_confidence=0.9, dedicated_ball_confidence=0.4)
        ball = detect_ball(model, np.zeros((1080, 1920, 3), np.uint8), config)
        self.assertEqual((432.0, 446.0, 442.0, 456.0), ball.xyxy_px)
        self.assertAlmostEqual(0.8, ball.confidence, places=5)
        self.assertEqual(8, len(model.calls))
        self.assertEqual((640, 640, 3), model.calls[0]["shape"])
        self.assertEqual((0.4, 640), (model.calls[0]["conf"], model.calls[0]["imgsz"]))

    def test_ball_crossing_x640_seam_is_found_without_duplicates(self) -> None:
        frame = np.zeros((1080, 1920, 3), np.uint8)
        # Ball straddling the old X=640 seam (like frame 77: [632, 791, 644, 802]).
        frame[791:802, 632:644] = 255
        config = DetectionConfig()
        # Missed on the seam tile border, found cleanly on the overlapping tile.
        candidates = detect_ball_candidates(
            _TileAwareBallModel(emit_truncated=False), frame, config
        )
        self.assertEqual(1, len(candidates))
        self.assertEqual((632.0, 791.0, 644.0, 802.0), candidates[0].xyxy_px)

        # Even when the seam tile emits a higher-scoring truncated box, only the full box survives.
        candidates_dedup = detect_ball_candidates(
            _TileAwareBallModel(emit_truncated=True), frame, config
        )
        self.assertEqual(1, len(candidates_dedup))
        self.assertEqual((632.0, 791.0, 644.0, 802.0), candidates_dedup[0].xyxy_px)
        self.assertAlmostEqual(0.80, candidates_dedup[0].confidence, places=5)

    def test_deduplicates_overlap_region_while_keeping_distinct_candidates(self) -> None:
        frame = np.zeros((1080, 1920, 3), np.uint8)
        # Ball A sits in the 4-tile overlap band [427..640] x [440..640].
        # Ball B sits far away in a different tile.
        responses = [[] for _ in range(8)]
        responses[0] = [((500, 500, 510, 510), 0.72)]  # tile (0, 0) -> (500, 500, 510, 510)
        responses[1] = [((73, 500, 83, 510), 0.84)]  # tile (427, 0) -> (500, 500, 510, 510)
        responses[4] = [((501, 60, 511, 70), 0.78)]  # tile (0, 440) -> (501, 500, 511, 510)
        responses[7] = [((200, 100, 210, 110), 0.65)]  # tile (1280, 440) -> (1480, 540, 1490, 550)
        candidates = detect_ball_candidates(_FakeBallModel(responses), frame, DetectionConfig())
        self.assertEqual(2, len(candidates))
        self.assertEqual((500.0, 500.0, 510.0, 510.0), candidates[0].xyxy_px)
        self.assertAlmostEqual(0.84, candidates[0].confidence, places=5)
        self.assertEqual((1480.0, 540.0, 1490.0, 550.0), candidates[1].xyxy_px)
        self.assertAlmostEqual(0.65, candidates[1].confidence, places=5)

    def test_exposes_all_candidates_and_filters_before_selecting_winner(self) -> None:
        model = _FakeBallModel([[((50, 50, 60, 60), 0.95), ((500, 500, 510, 510), 0.80)]])
        config = DetectionConfig(ball_tile_size=0)
        frame = np.zeros((1080, 1920, 3), np.uint8)
        candidates = detect_ball_candidates(model, frame, config)
        self.assertEqual(2, len(candidates))
        self.assertAlmostEqual(0.95, candidates[0].confidence, places=5)
        self.assertAlmostEqual(0.80, candidates[1].confidence, places=5)

        chosen = select_ball(candidates, candidate_filter=lambda det: det.xyxy_px[0] > 100)
        self.assertIsNotNone(chosen)
        self.assertEqual((500.0, 500.0, 510.0, 510.0), chosen.xyxy_px)

        model2 = _FakeBallModel([[((50, 50, 60, 60), 0.95), ((500, 500, 510, 510), 0.80)]])
        chosen2 = detect_ball(
            model2, frame, config, candidate_filter=lambda det: det.xyxy_px[0] > 100
        )
        self.assertIsNotNone(chosen2)
        self.assertEqual((500.0, 500.0, 510.0, 510.0), chosen2.xyxy_px)

    def test_rejects_boxes_too_large_to_be_the_ball_and_weak_ones(self) -> None:
        # Frame width 1920 * 0.009 = 17.28 px; a fallen player scores high but is wider.
        model = _FakeBallModel([[((0, 0, 37, 19), 0.9), ((50, 50, 60, 60), 0.39)]])
        config = DetectionConfig(ball_tile_size=0, ball_imgsz=1280)
        self.assertIsNone(detect_ball(model, np.zeros((1080, 1920, 3), np.uint8), config))
        self.assertEqual((1080, 1920, 3), model.calls[0]["shape"])

    def test_requires_a_ball_class_and_valid_settings(self) -> None:
        with self.assertRaises(ValueError):
            ball_class_ids(SimpleNamespace(names={0: "player"}))
        for bad in (
            {"ball_tile_size": -1},
            {"ball_tile_overlap": -1},
            {"ball_tile_size": 640, "ball_tile_overlap": 640},
            {"ball_max_box_ratio": 2},
            {"ball_imgsz": 0},
        ):
            with self.assertRaises(ConfigError):
                DetectionConfig(**bad)


class TrackVideoBallTest(TrackerYamlFixtureMixin, unittest.TestCase):
    def _write_video(self, directory: str, frames: int) -> Path:
        path = Path(directory) / "synthetic.avi"
        writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 10.0, (1920, 1080))
        if not writer.isOpened():
            self.skipTest("OpenCV build does not provide the MJPG test codec")
        for _ in range(frames):
            writer.write(np.zeros((1080, 1920, 3), np.uint8))
        writer.release()
        return path

    def test_dedicated_ball_has_fixed_id_and_missing_frames_omit_it(self) -> None:
        config = PipelineConfig(detection=DetectionConfig(ball_tile_size=0))
        # Seen on frames 1 and 3 only; frame 2 must not repeat or interpolate it.
        model = _FakeBallModel([[((100, 100, 110, 110), 0.8)], [], [((300, 100, 310, 110), 0.8)]])
        person = _FakePersonModel()
        with tempfile.TemporaryDirectory() as d:
            summary = track_video(
                self._write_video(d, 3),
                Path(d) / "out.avi",
                detector=person,
                ball_detector=model,
                config=config,
            )
        self.assertEqual([2], person.classes)  # the person model's ball class is not tracked
        ball = next(t for t in summary.tracks if t.track_id == 0)
        self.assertEqual(
            ("ball", 1, 3, 2, True),
            (ball.class_name, ball.first_frame, ball.last_frame, ball.frames_seen, ball.confirmed),
        )
        self.assertEqual((2, "ball_model"), (summary.ball_frames, summary.ball_source))
        self.assertAlmostEqual(2 / 3, summary.to_dict()["ball_detection_rate"], places=4)
        self.assertEqual(5, summary.total_observations)

    def test_mask_and_external_filter_run_before_choosing_the_ball(self) -> None:
        config = PipelineConfig(detection=DetectionConfig(ball_tile_size=0))
        # Frame 1: 0.95 candidate sits inside ignored mask; 0.80 candidate is valid.
        # Frame 2: 0.95 candidate is rejected by external filter (e.g. TA-108 pitch filter);
        #          0.75 candidate passes.
        # Frame 3: external filter rejects all candidates (e.g. uncalibrated frame).
        model = _FakeBallModel(
            [
                [((10, 10, 20, 20), 0.95), ((500, 500, 510, 510), 0.80)],
                [((900, 100, 910, 110), 0.95), ((600, 500, 610, 510), 0.75)],
                [((700, 500, 710, 510), 0.90)],
            ]
        )
        mask = FrameMask(ignored=(PixelRect(0, 0, 100, 100),))
        seen_by_filter: list[tuple[int, float]] = []

        def external_filter(frame_index: int, det) -> bool:
            seen_by_filter.append((frame_index, round(det.confidence, 2)))
            if frame_index == 3:
                return False
            return det.xyxy_px[1] >= 400.0

        with tempfile.TemporaryDirectory() as d:
            summary = track_video(
                self._write_video(d, 3),
                Path(d) / "out.avi",
                detector=_FakePersonModel(),
                ball_detector=model,
                config=config,
                frame_mask=mask,
                ball_candidate_filter=external_filter,
            )
        self.assertEqual(2, summary.ball_frames)
        ball = next(t for t in summary.tracks if t.track_id == 0)
        self.assertEqual(
            (1, 2, 2, True), (ball.first_frame, ball.last_frame, ball.frames_seen, ball.confirmed)
        )
        # Frame 1's masked candidate (0.95) is rejected before reaching the external filter.
        self.assertEqual([(1, 0.8), (2, 0.95), (2, 0.75), (3, 0.9)], seen_by_filter)

    def test_external_ball_filter_applies_to_person_model_fallback(self) -> None:
        detector = _FakePersonWithBallsModel(
            [
                [
                    ([900.0, 100.0, 910.0, 110.0], 0.95, 42.0),
                    ([500.0, 500.0, 510.0, 510.0], 0.70, 43.0),
                ],
                [([900.0, 100.0, 910.0, 110.0], 0.95, 44.0)],
            ]
        )
        with tempfile.TemporaryDirectory() as d:
            summary = track_video(
                self._write_video(d, 2),
                Path(d) / "out.avi",
                detector=detector,
                ball_candidate_filter=lambda _frame_idx, det: det.xyxy_px[1] >= 400.0,
            )
        self.assertEqual((1, "person_model"), (summary.ball_frames, summary.ball_source))
        ball = next(t for t in summary.tracks if t.track_id == 0)
        self.assertEqual(
            (1, 1, 1, True), (ball.first_frame, ball.last_frame, ball.frames_seen, ball.confirmed)
        )

    def test_direct_api_protects_ball_model_path_from_summary_overwrite(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            weights = Path(d) / "ball.pt"
            weights.write_bytes(b"weights")
            with self.assertRaisesRegex(ValueError, "ball model weights"):
                track_video(
                    self._write_video(d, 1),
                    Path(d) / "out.avi",
                    detector=_FakePersonModel(),
                    ball_detector=_FakeBallModel([]),
                    ball_model_path=weights,
                    summary_json=weights,
                )
            self.assertEqual(b"weights", weights.read_bytes())

    def test_cli_loads_the_ball_model_given_by_flag(self) -> None:
        loaded: list[str] = []

        def factory(weights: str):
            loaded.append(weights)
            return _FakeBallModel([]) if weights == "ball.pt" else _FakePersonModel()

        with tempfile.TemporaryDirectory() as d:
            code = main(
                [
                    "--video",
                    str(self._write_video(d, 1)),
                    "--output",
                    str(Path(d) / "out.avi"),
                    "--ball-model",
                    "ball.pt",
                ],
                detector_factory=factory,
            )
        self.assertEqual(0, code)
        self.assertEqual(["yolo26n.pt", "ball.pt"], loaded)


if __name__ == "__main__":
    unittest.main()
