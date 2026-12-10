from __future__ import annotations

import json
import sys
import tempfile
import unittest
from dataclasses import FrozenInstanceError
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from calibration import CalibrationPoint, CalibrationResult
from config import (
    FULL_PIPELINE_CONFIG,
    ConfigError,
    DetectionConfig,
    PipelineConfig,
    PitchConfig,
    TeamConfig,
    TrackingConfig,
    WeightsConfig,
    load_config,
)
from exporter import ExportContractError, export_tracking_json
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


def calibration(error=0.5, inlier_count=4):
    points = tuple(CalibrationPoint(str(i), (i, i), (i, i)) for i in range(4))
    inliers = tuple(i < inlier_count for i in range(len(points)))
    return CalibrationResult(SCALE.copy(), points, (error,) * 4, inliers, 1.0)


class DetectionTest(unittest.TestCase):
    def test_rejects_empty_box_and_bad_confidence(self):
        with self.assertRaisesRegex(ValueError, "positive width"):
            Detection((10, 10, 10, 20), "person", 0.5, "yolo")
        with self.assertRaisesRegex(ValueError, "confidence"):
            Detection((0, 0, 10, 20), "person", 1.5, "yolo")

    def test_rejects_nonfinite_box_coordinates(self):
        for box in ((float("nan"), 0, 5, 10), (0, 0, float("inf"), 10)):
            with self.subTest(box=box), self.assertRaisesRegex(ValueError, "finite"):
                person(box)

    def test_box_is_an_immutable_snapshot(self):
        for box in ([10, 20, 30, 40], np.array([10, 20, 30, 40])):
            detection = person(box)
            box[0] = 25
            self.assertEqual((10, 20, 30, 40), detection.xyxy_px)
            with self.assertRaises(FrozenInstanceError):
                detection.xyxy_px = (25, 20, 30, 40)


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

    def test_football_labels_preserve_the_original_class_and_use_the_correct_anchor(self):
        for label, expected_type, expected_y in (
            ("player", "player", 4),
            ("goalkeeper", "player", 4),
            ("referee", "referee", 4),
            ("ball", "ball", 3),
        ):
            with self.subTest(label=label):
                detection = Detection((10, 20, 30, 40), label, 0.5, "football")
                entity = Track(7, detection).to_observation(SCALE)
                self.assertEqual(label, detection.class_name)
                self.assertEqual(expected_type, entity.entity_type)
                self.assertAlmostEqual(2, entity.x_metres, places=4)
                self.assertAlmostEqual(expected_y, entity.y_metres, places=4)

    def test_rejects_incompatible_entity_overrides(self):
        for label, kind in (("sports ball", "player"), ("person", "ball"), ("referee", "player")):
            with self.subTest(label=label), self.assertRaisesRegex(ValueError, "entity type"):
                detection = Detection((10, 20, 30, 40), label, 0.5, "fixture")
                Track(7, detection).to_observation(SCALE, entity_type=kind)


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
        result = FrameResult(1, calibration(), (entity,))
        self.assertEqual(CALIBRATED, result.status)
        observation = result.to_frame_observation()
        self.assertEqual((entity,), tuple(observation.entities))
        self.assertTrue(observation.calibration_reliable)
        self.assertEqual(1, observation.frame_index)

    def test_failed_calibration_exports_an_empty_frame_and_honours_custom_limits(self):
        entity = Track(1, person()).to_observation(SCALE, team_id=1)
        failed_rmse = FrameResult(1, calibration(error=3), (entity,))
        failed_inliers = FrameResult(2, calibration(inlier_count=3), (entity,))
        pitch = PitchConfig(max_rmse_metres=3)
        accepted = FrameResult(3, calibration(error=3), (entity,), pitch_config=pitch)
        strict = FrameResult(4, calibration(), (entity,), pitch_config=PitchConfig(min_inliers=5))
        for failed in (failed_rmse, failed_inliers, strict):
            self.assertEqual(NO_CALIBRATION, failed.status)
            self.assertFalse(failed.to_frame_observation().calibration_reliable)
            self.assertEqual((), failed.to_frame_observation().entities)
        self.assertEqual(CALIBRATED, accepted.status)
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "tracking.json"
            args = dict(
                output_path=output, video_name="fixture.avi", frame_rate=10, resolution=(160, 120)
            )
            export_tracking_json(
                **args,
                frames=(
                    frame.to_frame_observation()
                    for frame in (failed_rmse, failed_inliers, accepted)
                ),
            )
            frames = json.loads(output.read_text(encoding="utf-8"))["frames"]
            self.assertEqual([1, 2, 3], [frame["frame_id"] for frame in frames])
            self.assertEqual([0, 0, 1], [len(frame["entities"]) for frame in frames])
            with self.assertRaisesRegex(ExportContractError, "expected frame index 1, got 3"):
                export_tracking_json(**args, frames=[accepted.to_frame_observation()])

    def test_rejects_invalid_frame_indices(self):
        for index in (0, -1, True, 2.0):
            with self.subTest(index=index), self.assertRaisesRegex(ValueError, "frame_index"):
                FrameResult(index, None)

    def test_snapshots_collections_and_calibration(self):
        entity = Track(1, person()).to_observation(SCALE, team_id=1)
        entities, discarded = [entity], [Discard(None, "outside field")]
        matrix = SCALE.copy()
        pixel = [1, 2]
        points = [CalibrationPoint("a", pixel, (3, 4))]
        errors, inliers = [0.5] * 4, [True] * 4
        calibrated = CalibrationResult(matrix, points, errors, inliers, 1.0)
        result = FrameResult(1, calibrated, entities, discarded)
        for values in (entities, discarded, pixel, points, errors, inliers):
            values.clear()
        matrix[:] = 0
        self.assertEqual((entity,), result.entities)
        self.assertEqual((Discard(None, "outside field"),), result.discarded)
        np.testing.assert_array_equal(result.calibration.matrix, SCALE)
        self.assertEqual((1, 2), result.calibration.points[0].pixel)
        self.assertEqual((0.5,) * 4, result.calibration.errors_metres)
        self.assertEqual((True,) * 4, result.calibration.inliers)
        with self.assertRaises(ValueError):
            result.calibration.matrix.setflags(write=True)


class ConfigTest(unittest.TestCase):
    def test_defaults_match_the_documented_file(self):
        self.assertEqual(FULL_PIPELINE_CONFIG, load_config(DEFAULT_CONFIG))
        self.assertEqual("yolo26n.pt", PipelineConfig().weights.person)
        self.assertIsNone(PipelineConfig().weights.ball)

    def test_partial_override_keeps_other_defaults(self):
        config = PipelineConfig.from_mapping({"tracking": {"max_lost_frames": 10}})
        self.assertEqual(10, config.tracking.max_lost_frames)
        self.assertEqual(0.25, config.detection.person_confidence)

    def test_partial_file_respects_command_defaults_and_explicit_null(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            path.write_text('{"weights": {"person": "custom.pt"}}', encoding="utf-8")
            self.assertEqual(WeightsConfig("custom.pt"), load_config(path).weights)
            self.assertEqual(
                WeightsConfig("custom.pt", "football-ball-detection-v2.pt"),
                load_config(path, defaults=FULL_PIPELINE_CONFIG).weights,
            )

            path.write_text('{"weights": {"ball": null}}', encoding="utf-8")
            self.assertEqual(
                WeightsConfig("football-player-detection-v9.pt"),
                load_config(path, defaults=FULL_PIPELINE_CONFIG).weights,
            )

    def test_mapping_and_direct_construction_reject_the_same_invalid_values(self):
        cases = (
            ("detection", DetectionConfig, "person_confidence", float("nan")),
            ("detection", DetectionConfig, "ball_confidence", True),
            ("detection", DetectionConfig, "nms_iou", float("-inf")),
            ("detection", DetectionConfig, "agnostic_nms", 1),
            ("tracking", TrackingConfig, "max_lost_frames", True),
            ("tracking", TrackingConfig, "max_lost_frames", 1.5),
            ("tracking", TrackingConfig, "min_confirmed_frames", "3"),
            ("pitch", PitchConfig, "margin_metres", float("inf")),
            ("pitch", PitchConfig, "max_rmse_metres", float("inf")),
            ("pitch", PitchConfig, "min_inliers", 4.0),
            ("weights", WeightsConfig, "person", 123),
            ("weights", WeightsConfig, "person", "  "),
            ("weights", WeightsConfig, "ball", ""),
            ("team", TeamConfig, "crop_top_ratio", -0.1),
            ("team", TeamConfig, "crop_bottom_ratio", 0.2),
            ("team", TeamConfig, "crop_horizontal_margin", 0.5),
            ("team", TeamConfig, "fit_frames", 0),
            ("team", TeamConfig, "min_samples_to_fit", 1),
            ("team", TeamConfig, "value_weight", -0.5),
            ("team", TeamConfig, "min_cluster_fraction", -0.1),
            ("team", TeamConfig, "min_cluster_fraction", 0.5),
            ("team", TeamConfig, "min_centroid_distance", -0.1),
            ("team", TeamConfig, "min_centroid_distance", float("nan")),
        )
        for section, kind, name, value in cases:
            message = rf"{section}\.{name}"
            with self.subTest(section=section, name=name, value=value):
                with self.assertRaisesRegex(ConfigError, message):
                    PipelineConfig.from_mapping({section: {name: value}})
                with self.assertRaisesRegex(ConfigError, message):
                    PipelineConfig(**{section: kind(**{name: value})})
        with self.assertRaisesRegex(ConfigError, "tracking must be"):
            PipelineConfig(tracking={})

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

    def test_load_rejects_invalid_utf8_duplicate_keys_and_nonfinite_json_numbers(self):
        cases = (
            (b"\xff", "Cannot read"),
            (b'{"pitch":{"margin_metres":1,"margin_metres":2}}', "Duplicate.*margin_metres"),
            (b'{"detection":{"person_confidence":NaN}}', "detection.person_confidence"),
            (b'{"pitch":{"max_rmse_metres":1e999}}', "pitch.max_rmse_metres"),
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "invalid-config.json"
            for content, message in cases:
                with self.subTest(content=content):
                    path.write_bytes(content)
                    with self.assertRaisesRegex(ConfigError, message) as error:
                        load_config(path)
                    self.assertIn(str(path), str(error.exception))


if __name__ == "__main__":
    unittest.main()
