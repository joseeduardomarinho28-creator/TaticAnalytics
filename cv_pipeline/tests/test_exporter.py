import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from exporter import (
    EXPORT_REFEREE_ID_BASE,
    CalibrationProvenance,
    EntityObservation,
    ExportContractError,
    FrameObservation,
    TrackingJsonExporter,
    export_tracking_json,
)
from validate_output import validate_file


class TrackingJsonExporterTest(unittest.TestCase):
    def setUp(self):
        self.exporter = TrackingJsonExporter(
            video_name="trecho_mvp.mp4",
            frame_rate=30,
            resolution=(1920, 1080),
        )

    def test_exports_exact_contract_and_empty_frames(self):
        self.exporter.add_frame(
            [
                EntityObservation(99, "ball", None, 38.234, 30.456),
                EntityObservation(7, "player", 1, 30.234, 12.806),
                EntityObservation(3, "referee", None, 48.0, 40.1),
            ]
        )
        self.exporter.add_frame([])
        self.exporter.add_frame(
            [EntityObservation(7, "player", 1, 30.3, 12.8)],
            calibration_reliable=False,
        )

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "custom-name.json"
            summary = self.exporter.write(output)
            with output.open(encoding="utf-8") as stream:
                payload = json.load(stream)
            report = validate_file(output)

        self.assertEqual({"match_info", "frames"}, set(payload))
        self.assertEqual(
            {"video_name", "frame_rate", "resolution"},
            set(payload["match_info"]),
        )
        self.assertEqual([1, 2, 3], [frame["frame_id"] for frame in payload["frames"]])
        self.assertEqual([0.033, 0.067, 0.1], [frame["timestamp"] for frame in payload["frames"]])
        self.assertEqual([], payload["frames"][1]["entities"])
        self.assertEqual([], payload["frames"][2]["entities"])
        self.assertEqual(
            {"id": 0, "type": "ball", "team_id": None, "x": 38.23, "y": 30.46},
            payload["frames"][0]["entities"][0],
        )
        self.assertEqual(EXPORT_REFEREE_ID_BASE + 3, payload["frames"][0]["entities"][2]["id"])
        self.assertEqual(3, summary.total_frames)
        self.assertEqual(2, summary.empty_frames)
        self.assertGreater(summary.file_size_bytes, 0)
        self.assertTrue(report.is_valid, report.format())

    def test_exports_large_player_ids_and_referees_from_one_million_without_collision(self):
        self.exporter.add_frame(
            [
                EntityObservation(1000, "player", 1, 10.0, 10.0),
                EntityObservation(999_999, "player", 2, 20.0, 20.0),
                EntityObservation(0, "referee", None, 48.0, 40.1),
                EntityObservation(1, "referee", None, 50.0, 40.1),
            ]
        )
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "tracking.json"
            self.exporter.write(output)
            payload = json.loads(output.read_text(encoding="utf-8"))
            report = validate_file(output)

        self.assertEqual(
            [
                ("player", 1000),
                ("player", 999_999),
                ("referee", 1_000_000),
                ("referee", 1_000_001),
            ],
            [(entity["type"], entity["id"]) for entity in payload["frames"][0]["entities"]],
        )
        self.assertTrue(report.is_valid, report.format())

    def test_rejects_player_and_referee_sharing_id_across_a_frame_gap(self):
        self.exporter.add_frame([EntityObservation(1_000_000, "player", 1, 10.0, 10.0)])
        self.exporter.add_frame([])
        self.exporter.add_frame([EntityObservation(0, "referee", None, 48.0, 40.1)])
        with (
            tempfile.TemporaryDirectory() as directory,
            self.assertRaisesRegex(ExportContractError, "failed validation"),
        ):
            self.exporter.write(Path(directory) / "tracking.json")

    def test_clamps_small_violations_and_discards_large_ones(self):
        self.exporter.add_frame(
            [
                EntityObservation(1, "player", 1, -0.4, 68.7),
                EntityObservation(2, "player", 2, 107.01, 30.0),
                EntityObservation(3, "player", 2, 50.0, -2.01),
            ]
        )

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "tracking.json"
            summary = self.exporter.write(output)
            payload = json.loads(output.read_text(encoding="utf-8"))

        self.assertEqual(1, len(payload["frames"][0]["entities"]))
        self.assertEqual(0.0, payload["frames"][0]["entities"][0]["x"])
        self.assertEqual(68.0, payload["frames"][0]["entities"][0]["y"])
        self.assertEqual(2, summary.clamped_coordinates)
        self.assertEqual(2, summary.discarded_entities)

    def test_converts_zero_based_team_ids_when_explicitly_requested(self):
        exporter = TrackingJsonExporter(
            video_name="video.mp4",
            frame_rate=25,
            resolution=(1280, 720),
            team_ids_zero_based=True,
        )
        exporter.add_frame(
            [
                EntityObservation(1, "player", 0, 10.0, 10.0),
                EntityObservation(2, "player", 1, 20.0, 20.0),
            ]
        )
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "tracking.json"
            exporter.write(output)
            payload = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual([1, 2], [entity["team_id"] for entity in payload["frames"][0]["entities"]])

    def test_rejects_duplicate_ids_after_normalization(self):
        with self.assertRaisesRegex(ExportContractError, "duplicated"):
            self.exporter.add_frame(
                [
                    EntityObservation(1, "player", 1, 10.0, 10.0),
                    EntityObservation(1, "player", 2, 20.0, 20.0),
                ]
            )

    def test_rejected_frame_does_not_mutate_export_state(self):
        with self.assertRaises(ExportContractError):
            self.exporter.add_frame(
                [
                    EntityObservation(1, "player", 1, -0.5, 10.0),
                    EntityObservation(1, "player", 2, 20.0, 20.0),
                ]
            )
        self.exporter.add_frame([EntityObservation(2, "player", 2, 20.0, 20.0)])
        with tempfile.TemporaryDirectory() as directory:
            summary = self.exporter.write(Path(directory) / "tracking.json")
        self.assertEqual(1, summary.total_frames)
        self.assertEqual(0, summary.clamped_coordinates)
        self.assertEqual(1, summary.unique_entity_ids)

    def test_rejects_multiple_balls(self):
        with self.assertRaisesRegex(ExportContractError, "at most one ball"):
            self.exporter.add_frame(
                [
                    EntityObservation(8, "ball", None, 10.0, 10.0),
                    EntityObservation(9, "ball", None, 20.0, 20.0),
                ]
            )

    def test_rejects_invalid_identity_and_non_finite_coordinates(self):
        invalid = (
            EntityObservation(0, "player", 1, 10.0, 10.0),
            EntityObservation(1, "player", 0, 10.0, 10.0),
            EntityObservation(1, "coach", None, 10.0, 10.0),
            EntityObservation(1, "player", 1, float("nan"), 10.0),
            EntityObservation(1, "player", 1, 10**1000, 10.0),
            EntityObservation(1, "referee", 1, 10.0, 10.0),
        )
        for entity in invalid:
            with self.subTest(entity=entity), self.assertRaises(ExportContractError):
                exporter = TrackingJsonExporter(
                    video_name="video.mp4",
                    frame_rate=30,
                    resolution=(1920, 1080),
                )
                exporter.add_frame([entity])

    def test_rejects_unknown_observation_fields(self):
        with self.assertRaisesRegex(ExportContractError, "unexpected"):
            self.exporter.add_frame(
                [
                    {
                        "tracker_id": 1,
                        "type": "player",
                        "team_id": 1,
                        "x": 10,
                        "y": 20,
                        "confidence": 0.9,
                    }
                ]
            )

    def test_requires_at_least_one_frame(self):
        with (
            tempfile.TemporaryDirectory() as directory,
            self.assertRaisesRegex(ExportContractError, "At least one frame"),
        ):
            self.exporter.write(Path(directory) / "tracking.json")

    def test_rejects_missing_decoded_frames_when_expected_count_is_known(self):
        exporter = TrackingJsonExporter(
            video_name="video.mp4",
            frame_rate=30,
            resolution=(1920, 1080),
            expected_total_frames=2,
        )
        exporter.add_frame([])
        with (
            tempfile.TemporaryDirectory() as directory,
            self.assertRaisesRegex(ExportContractError, "expected 2, got 1"),
        ):
            exporter.write(Path(directory) / "tracking.json")

    def test_failed_final_validation_preserves_existing_output(self):
        exporter = TrackingJsonExporter(
            video_name="video.mp4",
            frame_rate=30,
            resolution=(1920, 1080),
        )
        exporter.add_frame([EntityObservation(1, "player", 1, 10.0, 10.0)])
        exporter.add_frame([EntityObservation(1, "player", 1, 11.0, 10.0)])
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "tracking.json"
            output.write_text("existing valid artifact", encoding="utf-8")
            with self.assertRaisesRegex(ExportContractError, "failed validation"):
                exporter.write(output)
            preserved = output.read_text(encoding="utf-8")
        self.assertEqual("existing valid artifact", preserved)

    def test_convenience_api_accepts_generators(self):
        frames = (
            FrameObservation([EntityObservation(index, "player", 1, index, 10.0)])
            for index in range(1, 4)
        )
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "nested" / "result.json"
            summary = export_tracking_json(
                output_path=output,
                video_name="video.mp4",
                frame_rate=30,
                resolution=(1920, 1080),
                frames=frames,
            )
            self.assertTrue(output.exists())
        self.assertEqual(3, summary.total_frames)

    def test_cli_exports_to_configurable_destination(self):
        input_payload = {
            "video_name": "video.mp4",
            "frame_rate": 30,
            "resolution": {"width": 1920, "height": 1080},
            "frames": [
                {
                    "entities": [
                        {
                            "tracker_id": 4,
                            "type": "player",
                            "team_id": 0,
                            "x": 10.0,
                            "y": 20.0,
                        },
                        {
                            "tracker_id": 5,
                            "type": "player",
                            "team_id": 0,
                            "x": -0.5,
                            "y": 20.0,
                        },
                    ]
                },
                {"calibration_reliable": False, "entities": []},
            ],
        }
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "observations.json"
            output = Path(directory) / "chosen-output.json"
            config = Path(directory) / "pipeline.json"
            source.write_text(json.dumps(input_payload), encoding="utf-8")
            config.write_text('{"pitch":{"margin_metres":0}}', encoding="utf-8")
            command = [
                sys.executable,
                str(Path(__file__).parents[1] / "src" / "exporter.py"),
                "--input",
                str(source),
                "--output",
                str(output),
                "--team-ids-zero-based",
                "--config",
                str(config),
            ]
            process = subprocess.run(command, capture_output=True, text=True, check=False)
            self.assertEqual(0, process.returncode, process.stderr)
            payload = json.loads(output.read_text(encoding="utf-8"))
            overridden = subprocess.run(
                [*command, "--clamp-tolerance-metres", "1"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(0, overridden.returncode, overridden.stderr)
            with_override = json.loads(output.read_text(encoding="utf-8"))

        self.assertIn("Total frames: 2", process.stdout)
        self.assertEqual(1, len(payload["frames"][0]["entities"]))
        self.assertEqual(1, payload["frames"][0]["entities"][0]["team_id"])
        self.assertEqual(2, len(with_override["frames"][0]["entities"]))


if __name__ == "__main__":
    unittest.main()


def test_v2_adds_quality_without_changing_v1(tmp_path):
    frames = [
        FrameObservation(
            (
                EntityObservation(9, "player", 1, 0.001, 2, 0.8765, False),
                EntityObservation(8, "referee", None, -0.2, 5),
                EntityObservation(3, "ball", None, 4, 5, 0.54321, True),
                EntityObservation(4, "player", 2, 0, 3),
            ),
            provenance=CalibrationProvenance("propagated_blended", 0.537),
        ),
        FrameObservation(),
        FrameObservation(calibration_reliable=False),
    ]
    for version in (1, 2):
        output = tmp_path / f"v{version}.json"
        export_tracking_json(
            output_path=output,
            video_name="test.mp4",
            frame_rate=25,
            resolution=(1920, 1080),
            frames=frames,
            contract_version=version,
        )
        assert validate_file(output).is_valid
    payload = json.loads((tmp_path / "v2.json").read_bytes())
    assert payload.pop("schema_version") == 2
    first, second, third = payload["frames"]
    assert first.pop("calibration") == {
        "source": "propagated_blended",
        "disagreement_metres": 0.54,
    }
    assert second.pop("calibration") == {"source": "unknown", "disagreement_metres": None}
    assert third.pop("calibration") is None
    assert third["entities"] == []
    assert [e.pop("confidence") for e in first["entities"]] == [0.876, None, 0.543, None]
    assert [e.pop("clamped") for e in first["entities"]] == [False, True, True, None]
    stripped = tmp_path / "stripped.json"
    stripped.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    assert stripped.read_bytes() == (tmp_path / "v1.json").read_bytes()
