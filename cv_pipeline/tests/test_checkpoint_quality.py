import json
import sys
from pathlib import Path
from unittest.mock import Mock

import numpy as np

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

import pipeline
from camera_motion import CameraCalibration, Lens
from config import PipelineConfig
from exporter import export_tracking_json
from pipeline_checkpoint import load_resumed_batches, save_batch


def test_checkpoint_quality_survives_reconstruction_and_renumbering(tmp_path, monkeypatch):
    classifier = Mock(is_fitted=True)
    classifier.resolve_track_teams.return_value = {10: 1}
    monkeypatch.setattr(pipeline, "TeamClassifier", Mock(return_value=classifier))
    meta = {"schema_version": 3}
    (tmp_path / "checkpoint_meta.json").write_text(json.dumps(meta), encoding="utf-8")
    (tmp_path / "batches").mkdir()

    def track(track_id, kind, **quality):
        return {
            "track_id": track_id,
            "class_name": kind,
            "confirmed": True,
            "color_feature": None,
            "x_metres": 20,
            "y_metres": 15,
            **quality,
        }

    def frame(index, tracks, **quality):
        return {
            "frame_index": index,
            "calibrated": True,
            "lifecycle": {"observed": [], "expired": [], "reopened": []},
            "tracks": tracks,
            **quality,
        }

    records = [
        frame(1, [track(10, "player")]),
        frame(
            2,
            [
                track(10, "player", confidence=0.7, clamped=False),
                track(20, "referee", confidence=0.8, clamped=True),
                track(30, "ball", confidence=0.9, clamped=False),
            ],
            calibration_provenance={"source": "keyframe", "disagreement_metres": None},
        ),
        frame(3, [track(10, "referee", confidence=0.42, clamped=True)]),
    ]
    save_batch(tmp_path, 1, 3, records, "a" * 64)
    restored, digest = load_resumed_batches(tmp_path, meta, target_frames=3, batch_size=3)
    assert digest == "a" * 64
    calibration = CameraCalibration(Lens(1920, 1080, 0), {index: np.eye(3) for index in (1, 2, 3)})
    _, frames, scores, _ = pipeline._classify_and_build_frames(
        restored, calibration, PipelineConfig()
    )
    assert scores[(1, 10)] == 0.0
    assert frames[0].entities[0].confidence is None
    ruled, _ = pipeline.apply_export_rules(
        frames, frame_rate=25, player_confidence=scores, min_player_trail_frames=1
    )
    path = tmp_path / "tracking.json"
    export_tracking_json(
        output_path=path,
        video_name="test.mp4",
        frame_rate=25,
        resolution=(1920, 1080),
        frames=(f.to_frame_observation() for f in ruled),
        contract_version=2,
    )
    old, new, retyped = json.loads(path.read_bytes())["frames"]
    assert old["calibration"] == {"source": "unknown", "disagreement_metres": None}
    assert old["entities"][0]["confidence"] is None
    assert old["entities"][0]["clamped"] is None
    assert new["calibration"] == {"source": "keyframe", "disagreement_metres": None}
    assert {e["type"]: (e["id"], e["confidence"], e["clamped"]) for e in new["entities"]} == {
        "player": (1, 0.7, False),
        "referee": (1000000, 0.8, True),
        "ball": (0, 0.9, False),
    }
    assert retyped["entities"] == [
        {
            "id": 1,
            "type": "player",
            "team_id": 1,
            "x": 20.0,
            "y": 15.0,
            "confidence": 0.42,
            "clamped": True,
        }
    ]
