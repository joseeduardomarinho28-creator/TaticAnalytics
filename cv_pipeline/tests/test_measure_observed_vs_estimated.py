"""Unit tests for cv_pipeline/scripts/measure_observed_vs_estimated.py (TA-195)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from measure_observed_vs_estimated import (  # noqa: E402
    SamplePoint,
    analyze_clip,
    compute_player_metrics,
    is_boundary_clamped,
    load_camera_calibration_provenance,
)


def test_is_boundary_clamped() -> None:
    assert is_boundary_clamped(0.0, 34.0) is True
    assert is_boundary_clamped(105.0, 34.0) is True
    assert is_boundary_clamped(50.0, 0.0) is True
    assert is_boundary_clamped(50.0, 68.0) is True
    assert is_boundary_clamped(50.0, 34.0) is False
    assert is_boundary_clamped(0.5, 67.5) is False


def test_load_camera_calibration_provenance(tmp_path: Path) -> None:
    calib_path = tmp_path / "camera_calibration.json"
    calib_path.write_text(
        json.dumps(
            {
                "frames": [
                    {
                        "frame_index": 1,
                        "matrix_undistorted_pixel_to_metre": [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
                        "sources": [{"keyframe": 1, "matches": 0, "inliers": 0}],
                    },
                    {
                        "frame_index": 2,
                        "matrix_undistorted_pixel_to_metre": [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
                        "sources": [{"keyframe": 1, "matches": 50, "inliers": 40}],
                    },
                    {
                        "frame_index": 3,
                        "matrix_undistorted_pixel_to_metre": [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
                        "sources": [
                            {"keyframe": 1, "matches": 50, "inliers": 40},
                            {"keyframe": 10, "matches": 50, "inliers": 40},
                        ],
                    },
                    {
                        "frame_index": 4,
                        "matrix_undistorted_pixel_to_metre": None,
                        "sources": [],
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    prov = load_camera_calibration_provenance(calib_path)
    assert prov == {
        1: "keyframe_direct",
        2: "propagated_single",
        3: "propagated_blended",
        4: "uncalibrated",
    }


def test_compute_player_metrics_distance_and_clamping() -> None:
    # 10 frames at 10 fps (0.1 s step), moving 0.5 m per frame along x (5 m/s)
    samples = [
        SamplePoint(
            frame_index=i,
            timestamp=round(i * 0.1, 3),
            x=10.0 + i * 0.5,
            y=68.0 if i >= 8 else 30.0,
            clamped=(i >= 8),
            propagated=(i > 1),
        )
        for i in range(1, 11)
    ]
    metrics = compute_player_metrics(samples)
    assert metrics["total_distance_m"] > 0.0
    assert metrics["clamped_distance_m"] > 0.0
    assert metrics["clamped_distance_m"] < metrics["total_distance_m"]
    assert metrics["heatmap_seconds"] == 0.9
    assert metrics["clamped_heatmap_seconds"] == 0.3
    assert metrics["max_speed_ms"] is not None
    assert metrics["sprint_count"] == 0


def test_analyze_clip_end_to_end(tmp_path: Path) -> None:
    batches_dir = tmp_path / "batches"
    batches_dir.mkdir()
    frames = []
    for fidx in range(1, 21):
        frames.append(
            {
                "frame_index": fidx,
                "calibrated": True,
                "lifecycle": {"observed": [[1, "player"]], "expired": [], "reopened": []},
                "tracks": [
                    {
                        "track_id": 1,
                        "class_name": "player",
                        "confidence": 0.9 if fidx > 2 else 0.4,
                        "confirmed": True,
                        "x_metres": 20.0 + fidx * 0.1,
                        "y_metres": 68.0 if fidx <= 3 else 68.0 - (fidx - 3) * 0.1,
                        "color_feature": [1.0, 2.0, 3.0],
                    }
                ],
            }
        )
    (batches_dir / "batch_000001_000020.json").write_text(
        json.dumps({"start_frame": 1, "end_frame": 20, "frames": frames}),
        encoding="utf-8",
    )

    report = analyze_clip(batches_dir, fps=30.0, min_player_trail_frames=5)
    assert report["total_frames"] == 20
    assert report["calibrated_frames"] == 20
    exp = report["exported_positions"]
    assert exp["player_observed_in_frame"] == 20
    assert exp["player_estimated_interpolated_or_predicted"] == 0
    assert exp["player_boundary_clamped_proxy"] == 3
    assert exp["player_low_conf_proxy"] == 2
