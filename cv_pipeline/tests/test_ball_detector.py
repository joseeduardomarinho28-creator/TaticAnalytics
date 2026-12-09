from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import ClassVar

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from ball_detector import ball_class_ids, detect_ball, tile_origins
from config import ConfigError, DetectionConfig, PipelineConfig
from track_video import main, track_video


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


class DetectBallTest(unittest.TestCase):
    def test_tiles_cover_the_frame_with_the_fewest_crops(self) -> None:
        self.assertEqual([0, 640, 1280], tile_origins(1920, 640))
        self.assertEqual([0, 440], tile_origins(1080, 640))
        self.assertEqual([0], tile_origins(500, 640))
        self.assertEqual([0], tile_origins(1920, 0))

    def test_returns_best_box_in_frame_pixels_using_its_own_threshold(self) -> None:
        responses = [[] for _ in range(6)]
        responses[0] = [((10, 10, 20, 20), 0.5)]
        responses[4] = [((5, 6, 15, 16), 0.8), ((100, 100, 110, 110), 0.3)]  # tile (640, 440)
        model = _FakeBallModel(responses)
        config = DetectionConfig(ball_confidence=0.9, dedicated_ball_confidence=0.4)
        ball = detect_ball(model, np.zeros((1080, 1920, 3), np.uint8), config)
        self.assertEqual((645.0, 446.0, 655.0, 456.0), ball.xyxy_px)
        self.assertAlmostEqual(0.8, ball.confidence, places=5)
        self.assertEqual(6, len(model.calls))
        self.assertEqual((640, 640, 3), model.calls[0]["shape"])
        self.assertEqual((0.4, 640), (model.calls[0]["conf"], model.calls[0]["imgsz"]))

    def test_rejects_boxes_too_large_to_be_the_ball_and_weak_ones(self) -> None:
        # Frame width 1920 * 0.009 = 17.28 px; a fallen player scores high but is wider.
        model = _FakeBallModel([[((0, 0, 37, 19), 0.9), ((50, 50, 60, 60), 0.39)]])
        config = DetectionConfig(ball_tile_size=0, ball_imgsz=1280)
        self.assertIsNone(detect_ball(model, np.zeros((1080, 1920, 3), np.uint8), config))
        self.assertEqual((1080, 1920, 3), model.calls[0]["shape"])

    def test_requires_a_ball_class_and_valid_settings(self) -> None:
        with self.assertRaises(ValueError):
            ball_class_ids(SimpleNamespace(names={0: "player"}))
        for bad in ({"ball_tile_size": -1}, {"ball_max_box_ratio": 2}, {"ball_imgsz": 0}):
            with self.assertRaises(ConfigError):
                DetectionConfig(**bad)


class TrackVideoBallTest(unittest.TestCase):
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
