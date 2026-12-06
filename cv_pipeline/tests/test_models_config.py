from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from config import ConfigError, PipelineConfig, load_config
from models import (
    CALIBRATED,
    NO_CALIBRATION,
    Detection,
    Discard,
    FrameResult,
    Track,
    TrackState,
)

DEFAULT_CONFIG = Path(__file__).parents[1] / "configs" / "pipeline.default.json"
SCALE = np.diag([0.1, 0.1, 1.0])  # 10 pixels per metre


def person(box=(100.0, 200.0, 140.0, 300.0)) -> Detection:
    return Detection(box, "person", 0.9, "yolo")


class DetectionTest(unittest.TestCase):
    def test_rejects_empty_box_and_bad_confidence(self):
        with self.assertRaisesRegex(ValueError, "positive width"):
            Detection((10, 10, 10, 20), "person", 0.5, "yolo")
        with self.assertRaisesRegex(ValueError, "confidence"):
            Detection((0, 0, 10, 20), "person", 1.5, "yolo")


class TrackConversionTest(unittest.TestCase):
    def test_person_uses_foot_point(self):
        entity = Track(7, person()).to_observation(SCALE, team_id=2)
        self.assertEqual((7, "player", 2), (entity.tracker_id, entity.entity_type, entity.team_id))
        self.assertAlmostEqual(12.0, entity.x_metres, places=4)
        self.assertAlmostEqual(30.0, entity.y_metres, places=4)

    def test_referee_override_and_ball_center(self):
        referee = Track(3, person()).to_observation(SCALE, entity_type="referee")
        self.assertEqual("referee", referee.entity_type)
        ball = Track(1, Detection((10, 10, 20, 30), "sports ball", 0.4, "ball")).to_observation(
            SCALE
        )
        self.assertEqual(("ball", None), (ball.entity_type, ball.team_id))
        self.assertAlmostEqual(1.5, ball.x_metres, places=4)
        self.assertAlmostEqual(2.0, ball.y_metres, places=4)

    def test_rejects_lost_track_and_unknown_class(self):
        with self.assertRaisesRegex(ValueError, "only confirmed"):
            Track(1, person(), TrackState.LOST).to_observation(SCALE)
        with self.assertRaisesRegex(ValueError, "Cannot convert"):
            Track(1, Detection((0, 0, 5, 5), "car", 0.5, "yolo")).to_observation(SCALE)


class FrameResultTest(unittest.TestCase):
    def test_without_calibration_exports_an_unreliable_empty_frame(self):
        entity = Track(1, person()).to_observation(SCALE, team_id=1)
        result = FrameResult(4, None, (entity,), (Discard(None, "outside field"),))
        self.assertEqual(NO_CALIBRATION, result.status)
        observation = result.to_frame_observation()
        self.assertEqual((), tuple(observation.entities))
        self.assertFalse(observation.calibration_reliable)

    def test_calibrated_frame_keeps_entities(self):
        entity = Track(1, person()).to_observation(SCALE, team_id=1)
        result = FrameResult(1, object(), (entity,))  # type: ignore[arg-type]
        self.assertEqual(CALIBRATED, result.status)
        self.assertEqual((entity,), tuple(result.to_frame_observation().entities))


class ConfigTest(unittest.TestCase):
    def test_defaults_match_the_documented_file(self):
        self.assertEqual(PipelineConfig(), load_config(DEFAULT_CONFIG))

    def test_partial_override_keeps_other_defaults(self):
        config = PipelineConfig.from_mapping({"tracking": {"max_lost_frames": 10}})
        self.assertEqual(10, config.tracking.max_lost_frames)
        self.assertEqual(0.25, config.detection.person_confidence)

    def test_clear_errors(self):
        cases = {
            "Unknown configuration key.*tracking.max_lost": {"tracking": {"max_lost": 1}},
            "detection.person_confidence must be between 0 and 1, got 2": {
                "detection": {"person_confidence": 2}
            },
            "pitch.min_inliers must be at least 4": {"pitch": {"min_inliers": 3}},
            "tracking.max_lost_frames has an invalid type": {"tracking": {"max_lost_frames": "x"}},
            "weights must be an object": {"weights": "yolo.pt"},
            "weights.person must not be empty": {"weights": {"person": ""}},
        }
        for message, data in cases.items():
            with self.subTest(message), self.assertRaisesRegex(ConfigError, message):
                PipelineConfig.from_mapping(data)

    def test_load_reports_unreadable_and_invalid_json(self):
        with tempfile.TemporaryDirectory() as directory:
            bad = Path(directory) / "bad.json"
            bad.write_text("{", encoding="utf-8")
            with self.assertRaisesRegex(ConfigError, "not valid JSON"):
                load_config(bad)
            with self.assertRaisesRegex(ConfigError, "Cannot read"):
                load_config(Path(directory) / "missing.json")
            bad.write_text(json.dumps([1]), encoding="utf-8")
            with self.assertRaisesRegex(ConfigError, "must be a JSON object"):
                load_config(bad)


if __name__ == "__main__":
    unittest.main()
