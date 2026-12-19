"""Unit tests for pitch_coverage (TA-188)."""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from calibration import CalibrationResult
from exporter import EntityObservation
from models import FrameResult
from pitch_coverage import (
    OUTSIDE_PITCH,
    PitchGrid,
    analyze_pitch_coverage,
    find_stretches,
    load_batch_frames,
    render_markdown,
)

RELIABLE = CalibrationResult(np.eye(3), (), (0.0,) * 8, (True,) * 8, 1.0)
UNRELIABLE = CalibrationResult(None, (), (), (), 0.0)


def _player(tid: int, x: float, y: float) -> EntityObservation:
    return EntityObservation(
        tracker_id=tid,
        entity_type="player",
        team_id=1,
        x_metres=x,
        y_metres=y,
    )


def _ball(x: float, y: float) -> EntityObservation:
    return EntityObservation(
        tracker_id=0,
        entity_type="ball",
        team_id=None,
        x_metres=x,
        y_metres=y,
    )


class TestPitchGrid:
    def test_default_borders_and_interior(self) -> None:
        grid = PitchGrid()
        # Exact corners and bin boundaries
        assert grid.assign(0.0, 0.0) == "left_third_far"
        assert grid.assign(34.999, 33.999) == "left_third_far"
        assert grid.assign(35.0, 0.0) == "middle_third_far"
        assert grid.assign(70.0, 0.0) == "right_third_far"
        assert grid.assign(105.0, 0.0) == "right_third_far"
        assert grid.assign(0.0, 34.0) == "left_third_near"
        assert grid.assign(52.5, 34.0) == "middle_third_near"
        assert grid.assign(105.0, 68.0) == "right_third_near"

    def test_outside_pitch_and_non_finite(self) -> None:
        grid = PitchGrid()
        assert grid.assign(-0.01, 10.0) == OUTSIDE_PITCH
        assert grid.assign(105.01, 10.0) == OUTSIDE_PITCH
        assert grid.assign(50.0, -0.01) == OUTSIDE_PITCH
        assert grid.assign(50.0, 68.01) == OUTSIDE_PITCH
        assert grid.assign(math.nan, 10.0) == OUTSIDE_PITCH
        assert grid.assign(10.0, math.inf) == OUTSIDE_PITCH

    def test_near_side_orientation_flip(self) -> None:
        bottom_near = PitchGrid(near_side="bottom")
        top_near = PitchGrid(near_side="top")
        assert bottom_near.assign(50.0, 10.0) == "middle_third_far"
        assert bottom_near.assign(50.0, 50.0) == "middle_third_near"
        assert top_near.assign(50.0, 10.0) == "middle_third_near"
        assert top_near.assign(50.0, 50.0) == "middle_third_far"

    def test_configurable_grid_dimensions(self) -> None:
        grid = PitchGrid(x_bins=2, y_bins=3, pitch_length=100.0, pitch_width=60.0)
        assert len(grid.region_names()) == 6
        assert grid.assign(10.0, 5.0) == "x1_y1_far_to_near"
        assert grid.assign(60.0, 25.0) == "x2_y2_far_to_near"
        assert grid.assign(100.0, 60.0) == "x2_y3_far_to_near"
        assert grid.assign(101.0, 10.0) == OUTSIDE_PITCH


class TestNoDataVsZero:
    def test_all_uncalibrated_reports_no_data_not_zero(self) -> None:
        frames = [
            FrameResult(frame_index=1, calibration=UNRELIABLE, entities=(_player(1, 20.0, 50.0),)),
            FrameResult(frame_index=2, calibration=UNRELIABLE, entities=()),
        ]
        report = analyze_pitch_coverage(frames, fps=25.0, min_player_trail_frames=1)
        assert report["frames"]["calibrated"] == 0
        assert report["frames"]["uncalibrated_no_data"] == 2
        assert report["totals"]["players_detected"] is None
        assert report["totals"]["players_exported"] is None
        for rdata in report["regions"].values():
            assert rdata["status"] == "no_data"
            assert rdata["players"]["detections"] is None
            assert rdata["players"]["exported"] is None
            assert rdata["uncovered_player_frames"] is None
            assert rdata["uncovered_stretches"] is None

        md = render_markdown(report)
        assert "no data" in md

    def test_mixed_calibrated_and_uncalibrated_excludes_no_data_from_denominators(self) -> None:
        # Frames 1, 2 calibrated; 3, 4 uncalibrated; 5 calibrated.
        frames = [
            FrameResult(frame_index=1, calibration=RELIABLE, entities=(_player(1, 10.0, 50.0),)),
            FrameResult(frame_index=2, calibration=RELIABLE, entities=(_player(1, 10.1, 50.0),)),
            FrameResult(frame_index=3, calibration=UNRELIABLE, entities=()),
            FrameResult(frame_index=4, calibration=UNRELIABLE, entities=()),
            FrameResult(frame_index=5, calibration=RELIABLE, entities=(_player(1, 10.2, 50.0),)),
        ]
        report = analyze_pitch_coverage(frames, fps=10.0, min_player_trail_frames=1)
        assert report["frames"]["calibrated"] == 3
        assert report["frames"]["uncalibrated_no_data"] == 2
        assert report["frames"]["no_data_stretches"] == [
            {"start_frame": 3, "end_frame": 4, "frame_count": 2, "duration_seconds": 0.2}
        ]
        left_near = report["regions"]["left_third_near"]
        # 3 exported players across 3 calibrated frames => 1.0 per calibrated frame
        assert left_near["players"]["exported"] == 3
        assert left_near["players"]["exported_per_calibrated_frame"] == 1.0
        assert left_near["uncovered_player_frames"] == 0
        # right_third_far has 0 exported players on calibrated frames 1, 2 and 5 ->
        # two stretches split by no-data frames 3..4
        right_far = report["regions"]["right_third_far"]
        assert right_far["uncovered_player_frames"] == 3
        assert right_far["uncovered_stretches"] == [
            {"start_frame": 1, "end_frame": 2, "frame_count": 2, "duration_seconds": 0.2},
            {"start_frame": 5, "end_frame": 5, "frame_count": 1, "duration_seconds": 0.1},
        ]


class TestUncoveredStretches:
    def test_start_middle_end_and_whole_clip(self) -> None:
        # 6 calibrated frames:
        # left_third_near covered on frames 3 and 4 -> uncovered at start (1..2) and end (5..6)
        # middle_third_near covered on frames 1, 2, 5, 6 -> uncovered in middle (3..4)
        # right_third_far never covered -> whole clip (1..6)
        frames = [
            FrameResult(frame_index=1, calibration=RELIABLE, entities=(_player(2, 50.0, 50.0),)),
            FrameResult(frame_index=2, calibration=RELIABLE, entities=(_player(2, 50.1, 50.0),)),
            FrameResult(frame_index=3, calibration=RELIABLE, entities=(_player(1, 10.0, 50.0),)),
            FrameResult(frame_index=4, calibration=RELIABLE, entities=(_player(1, 10.1, 50.0),)),
            FrameResult(frame_index=5, calibration=RELIABLE, entities=(_player(2, 50.2, 50.0),)),
            FrameResult(frame_index=6, calibration=RELIABLE, entities=(_player(2, 50.3, 50.0),)),
        ]
        report = analyze_pitch_coverage(frames, fps=20.0, min_player_trail_frames=1)
        assert report["regions"]["left_third_near"]["uncovered_stretches"] == [
            {"start_frame": 1, "end_frame": 2, "frame_count": 2, "duration_seconds": 0.1},
            {"start_frame": 5, "end_frame": 6, "frame_count": 2, "duration_seconds": 0.1},
        ]
        assert report["regions"]["middle_third_near"]["uncovered_stretches"] == [
            {"start_frame": 3, "end_frame": 4, "frame_count": 2, "duration_seconds": 0.1},
        ]
        assert report["regions"]["right_third_far"]["uncovered_stretches"] == [
            {"start_frame": 1, "end_frame": 6, "frame_count": 6, "duration_seconds": 0.3},
        ]
        assert report["regions"]["right_third_far"]["longest_uncovered_stretch_frames"] == 6

    def test_find_stretches_empty(self) -> None:
        assert find_stretches([], fps=30.0) == []


class TestExportDropsAndBall:
    def test_drops_attributed_by_region_and_ball_reported_separately(self) -> None:
        # Player 1 has a 1-frame trail -> dropped by short_trail (min_player_trail_frames=2)
        # Player 2 is outside pitch -> dropped by outside_field in outside_pitch
        # Ball is in middle_third_near for 2 frames
        frames = [
            FrameResult(
                frame_index=1,
                calibration=RELIABLE,
                entities=(
                    _player(1, 10.0, 10.0),
                    _player(2, -5.0, 10.0),
                    _ball(50.0, 50.0),
                ),
            ),
            FrameResult(
                frame_index=2,
                calibration=RELIABLE,
                entities=(_ball(50.5, 50.0),),
            ),
        ]
        report = analyze_pitch_coverage(frames, fps=30.0, min_player_trail_frames=2)
        left_far = report["regions"]["left_third_far"]
        assert left_far["players"]["detections"] == 1
        assert left_far["players"]["exported"] == 0
        assert left_far["players"]["dropped_by_reason"] == {"short_trail": 1}

        assert report["outside_pitch"]["players"]["detections"] == 1
        assert report["outside_pitch"]["players"]["dropped_by_reason"] == {"outside_field": 1}

        mid_near = report["regions"]["middle_third_near"]
        assert mid_near["ball"]["detections"] == 2
        assert mid_near["ball"]["exported"] == 2


class TestLoadBatchFrames:
    def test_loads_confirmed_tracks_only(self, tmp_path: Path) -> None:
        batch = {
            "start_frame": 1,
            "end_frame": 2,
            "frames": [
                {
                    "frame_index": 1,
                    "calibrated": True,
                    "tracks": [
                        {
                            "track_id": 1,
                            "class_name": "player",
                            "confidence": 0.9,
                            "confirmed": True,
                            "x_metres": 20.0,
                            "y_metres": 50.0,
                        },
                        {
                            "track_id": 2,
                            "class_name": "player",
                            "confidence": 0.8,
                            "confirmed": False,
                            "x_metres": 30.0,
                            "y_metres": 50.0,
                        },
                    ],
                },
                {
                    "frame_index": 2,
                    "calibrated": False,
                    "tracks": [],
                },
            ],
        }
        (tmp_path / "batch_000001_000002.json").write_text(json.dumps(batch), encoding="utf-8")
        frames, conf = load_batch_frames(tmp_path)
        assert len(frames) == 2
        assert frames[0].calibration.is_reliable()
        assert len(frames[0].entities) == 1
        assert conf[(1, 1)] == 0.9
        assert not frames[1].calibration.is_reliable()
