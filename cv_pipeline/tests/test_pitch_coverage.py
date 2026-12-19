"""Unit tests for pitch_coverage (TA-188)."""

from __future__ import annotations

import json
import math
import os
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from calibration import CalibrationResult
from exporter import EntityObservation
from models import FrameResult
from pitch_coverage import (
    OUTSIDE_PITCH,
    SCHEMA_VERSION,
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


def _referee(tid: int, x: float, y: float) -> EntityObservation:
    return EntityObservation(
        tracker_id=tid,
        entity_type="referee",
        team_id=None,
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


class TestPitchGrid(unittest.TestCase):
    def test_default_borders_and_interior(self) -> None:
        grid = PitchGrid()
        self.assertEqual(grid.assign(0.0, 0.0), "left_third_far")
        self.assertEqual(grid.assign(34.999, 33.999), "left_third_far")
        self.assertEqual(grid.assign(35.0, 0.0), "middle_third_far")
        self.assertEqual(grid.assign(70.0, 0.0), "right_third_far")
        self.assertEqual(grid.assign(105.0, 0.0), "right_third_far")
        self.assertEqual(grid.assign(0.0, 34.0), "left_third_near")
        self.assertEqual(grid.assign(52.5, 34.0), "middle_third_near")
        self.assertEqual(grid.assign(105.0, 68.0), "right_third_near")

    def test_outside_pitch_and_non_finite(self) -> None:
        grid = PitchGrid()
        self.assertEqual(grid.assign(-0.01, 10.0), OUTSIDE_PITCH)
        self.assertEqual(grid.assign(105.01, 10.0), OUTSIDE_PITCH)
        self.assertEqual(grid.assign(50.0, -0.01), OUTSIDE_PITCH)
        self.assertEqual(grid.assign(50.0, 68.01), OUTSIDE_PITCH)
        self.assertEqual(grid.assign(math.nan, 10.0), OUTSIDE_PITCH)
        self.assertEqual(grid.assign(10.0, math.inf), OUTSIDE_PITCH)

    def test_near_side_orientation_flip(self) -> None:
        bottom_near = PitchGrid(near_side="bottom")
        top_near = PitchGrid(near_side="top")
        self.assertEqual(bottom_near.assign(50.0, 10.0), "middle_third_far")
        self.assertEqual(bottom_near.assign(50.0, 50.0), "middle_third_near")
        self.assertEqual(top_near.assign(50.0, 10.0), "middle_third_near")
        self.assertEqual(top_near.assign(50.0, 50.0), "middle_third_far")

    def test_configurable_grid_dimensions(self) -> None:
        grid = PitchGrid(x_bins=2, y_bins=3, pitch_length=100.0, pitch_width=60.0)
        self.assertEqual(len(grid.region_names()), 6)
        self.assertEqual(grid.assign(10.0, 5.0), "x1_y1_far_to_near")
        self.assertEqual(grid.assign(60.0, 25.0), "x2_y2_far_to_near")
        self.assertEqual(grid.assign(100.0, 60.0), "x2_y3_far_to_near")
        self.assertEqual(grid.assign(101.0, 10.0), OUTSIDE_PITCH)

    def test_grid_validation_rejects_bool_nan_inf_and_non_positive(self) -> None:
        with self.assertRaises(ValueError):
            PitchGrid(x_bins=True)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            PitchGrid(y_bins=False)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            PitchGrid(pitch_length=True)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            PitchGrid(pitch_length=math.nan)
        with self.assertRaises(ValueError):
            PitchGrid(pitch_width=math.inf)
        with self.assertRaises(ValueError):
            PitchGrid(x_bins=0)


class TestNoDataVsZero(unittest.TestCase):
    def test_all_uncalibrated_reports_no_data_not_zero(self) -> None:
        frames = [
            FrameResult(frame_index=1, calibration=UNRELIABLE, entities=(_player(1, 20.0, 50.0),)),
            FrameResult(frame_index=2, calibration=UNRELIABLE, entities=()),
        ]
        report = analyze_pitch_coverage(frames, fps=25.0, min_player_trail_frames=1)
        self.assertEqual(report["schema_version"], SCHEMA_VERSION)
        self.assertEqual(report["frames"]["calibrated"], 0)
        self.assertEqual(report["frames"]["uncalibrated_no_data"], 2)
        self.assertIsNone(report["totals"]["players_detected"])
        self.assertIsNone(report["totals"]["players_exported"])
        self.assertIsNone(report["outside_pitch"]["players"]["dropped_total"])
        for rdata in report["regions"].values():
            self.assertEqual(rdata["status"], "no_data")
            self.assertIsNone(rdata["players"]["detections"])
            self.assertIsNone(rdata["players"]["exported"])
            self.assertIsNone(rdata["uncovered_player_frames"])
            self.assertIsNone(rdata["uncovered_stretches"])

        md = render_markdown(report)
        self.assertIn("no data", md)

    def test_region_with_no_player_recorded_is_no_data_while_ball_is_independent(self) -> None:
        frames = [
            FrameResult(
                frame_index=1,
                calibration=RELIABLE,
                entities=(_player(1, 10.0, 50.0), _ball(90.0, 10.0)),
            ),
            FrameResult(
                frame_index=2,
                calibration=RELIABLE,
                entities=(_player(1, 10.1, 50.0),),
            ),
        ]
        report = analyze_pitch_coverage(frames, fps=10.0, min_player_trail_frames=1)
        right_far = report["regions"]["right_third_far"]
        self.assertEqual(right_far["status"], "no_data")
        self.assertIsNone(right_far["players"]["detections"])
        self.assertIsNone(right_far["players"]["exported"])
        self.assertIsNone(right_far["players"]["exported_per_calibrated_frame"])
        self.assertIsNone(right_far["uncovered_player_frames"])
        self.assertIsNone(right_far["uncovered_stretches"])
        self.assertEqual(right_far["ball"]["detections"], 1)
        self.assertEqual(right_far["ball"]["exported"], 1)

        md = render_markdown(report)
        self.assertIn("no data (no player recorded)", md)

    def test_mixed_calibrated_and_uncalibrated_excludes_no_data_from_denominators(self) -> None:
        frames = [
            FrameResult(
                frame_index=1,
                calibration=RELIABLE,
                entities=(_player(1, 10.0, 50.0), _player(9, 90.0, 10.0)),
            ),
            FrameResult(frame_index=2, calibration=RELIABLE, entities=(_player(1, 10.1, 50.0),)),
            FrameResult(frame_index=3, calibration=UNRELIABLE, entities=()),
            FrameResult(frame_index=4, calibration=UNRELIABLE, entities=()),
            FrameResult(frame_index=5, calibration=RELIABLE, entities=(_player(1, 10.2, 50.0),)),
        ]
        report = analyze_pitch_coverage(frames, fps=10.0, min_player_trail_frames=2)
        self.assertEqual(report["frames"]["calibrated"], 3)
        self.assertEqual(report["frames"]["uncalibrated_no_data"], 2)
        self.assertEqual(
            report["frames"]["no_data_stretches"],
            [{"start_frame": 3, "end_frame": 4, "frame_count": 2, "duration_seconds": 0.2}],
        )
        left_near = report["regions"]["left_third_near"]
        self.assertEqual(left_near["players"]["exported"], 3)
        self.assertEqual(left_near["players"]["exported_per_calibrated_frame"], 1.0)
        self.assertEqual(left_near["uncovered_player_frames"], 0)
        right_far = report["regions"]["right_third_far"]
        self.assertEqual(right_far["status"], "calibrated_data")
        self.assertEqual(right_far["uncovered_player_frames"], 3)
        self.assertEqual(
            right_far["uncovered_stretches"],
            [
                {"start_frame": 1, "end_frame": 2, "frame_count": 2, "duration_seconds": 0.2},
                {"start_frame": 5, "end_frame": 5, "frame_count": 1, "duration_seconds": 0.1},
            ],
        )


class TestUncoveredStretches(unittest.TestCase):
    def test_start_middle_end_and_whole_clip_with_dropped_player(self) -> None:
        frames = [
            FrameResult(
                frame_index=1,
                calibration=RELIABLE,
                entities=(_player(2, 50.0, 50.0), _player(9, 90.0, 10.0)),
            ),
            FrameResult(frame_index=2, calibration=RELIABLE, entities=(_player(2, 50.1, 50.0),)),
            FrameResult(frame_index=3, calibration=RELIABLE, entities=(_player(1, 10.0, 50.0),)),
            FrameResult(frame_index=4, calibration=RELIABLE, entities=(_player(1, 10.1, 50.0),)),
            FrameResult(frame_index=5, calibration=RELIABLE, entities=(_player(2, 50.2, 50.0),)),
            FrameResult(frame_index=6, calibration=RELIABLE, entities=(_player(2, 50.3, 50.0),)),
        ]
        report = analyze_pitch_coverage(frames, fps=20.0, min_player_trail_frames=2)
        self.assertEqual(
            report["regions"]["left_third_near"]["uncovered_stretches"],
            [
                {"start_frame": 1, "end_frame": 2, "frame_count": 2, "duration_seconds": 0.1},
                {"start_frame": 5, "end_frame": 6, "frame_count": 2, "duration_seconds": 0.1},
            ],
        )
        self.assertEqual(
            report["regions"]["middle_third_near"]["uncovered_stretches"],
            [{"start_frame": 3, "end_frame": 4, "frame_count": 2, "duration_seconds": 0.1}],
        )
        self.assertEqual(
            report["regions"]["right_third_far"]["uncovered_stretches"],
            [{"start_frame": 1, "end_frame": 6, "frame_count": 6, "duration_seconds": 0.3}],
        )
        self.assertEqual(
            report["regions"]["right_third_far"]["longest_uncovered_stretch_frames"], 6
        )

    def test_find_stretches_empty(self) -> None:
        self.assertEqual(find_stretches([], fps=30.0), [])


class TestReconciliationSharesAndOrientation(unittest.TestCase):
    def test_class_reconciliation_and_in_pitch_shares_exclude_outside_pitch(self) -> None:
        frames = [
            FrameResult(
                frame_index=1,
                calibration=RELIABLE,
                entities=(
                    _player(1, 10.0, 10.0),
                    _referee(2, 50.0, 50.0),
                    _player(3, -5.0, 10.0),
                ),
            ),
            FrameResult(
                frame_index=2,
                calibration=RELIABLE,
                entities=(_referee(1, 10.1, 10.0), _player(2, 50.1, 50.0)),
            ),
            FrameResult(
                frame_index=3,
                calibration=RELIABLE,
                entities=(_referee(1, 10.2, 10.0), _player(2, 50.2, 50.0)),
            ),
        ]
        report = analyze_pitch_coverage(frames, fps=30.0, min_player_trail_frames=1)
        left_far = report["regions"]["left_third_far"]["players"]
        mid_near = report["regions"]["middle_third_near"]["players"]

        self.assertEqual(left_far["detections"], 1)
        self.assertEqual(left_far["reclassified_from_player"], 1)
        self.assertEqual(left_far["reclassified_to_player"], 0)
        self.assertEqual(left_far["exported"], 0)
        self.assertEqual(left_far["dropped_total"], 0)

        self.assertEqual(mid_near["detections"], 2)
        self.assertEqual(mid_near["reclassified_from_player"], 0)
        self.assertEqual(mid_near["reclassified_to_player"], 1)
        self.assertEqual(mid_near["exported"], 3)

        self.assertEqual(report["totals"]["players_detected"], 4)
        self.assertEqual(report["totals"]["players_detected_in_pitch"], 3)
        self.assertEqual(report["totals"]["players_detected_outside_pitch"], 1)
        self.assertEqual(left_far["detection_share"], round(1 / 3, 4))
        self.assertEqual(mid_near["detection_share"], round(2 / 3, 4))

    def test_end_to_end_flipped_calibration_near_side_top(self) -> None:
        frames = [
            FrameResult(frame_index=1, calibration=RELIABLE, entities=(_player(1, 50.0, 10.0),)),
            FrameResult(frame_index=2, calibration=RELIABLE, entities=(_player(1, 50.1, 10.0),)),
        ]
        report = analyze_pitch_coverage(
            frames,
            fps=30.0,
            grid=PitchGrid(near_side="top"),
            min_player_trail_frames=1,
        )
        self.assertEqual(report["regions"]["middle_third_near"]["players"]["exported"], 2)
        self.assertEqual(report["regions"]["middle_third_far"]["status"], "no_data")

    def test_referee_promoted_to_player_and_discarded_in_otherwise_empty_region(self) -> None:
        # Track 1 is majority player (frames 1, 2 in left_third_near), with a single
        # referee observation on frame 3 in right_third_far that is promoted to player
        # and then discarded as speed_jump (teleports ~90m in 1/30s).
        frames = [
            FrameResult(frame_index=1, calibration=RELIABLE, entities=(_player(1, 10.0, 50.0),)),
            FrameResult(frame_index=2, calibration=RELIABLE, entities=(_player(1, 10.1, 50.0),)),
            FrameResult(frame_index=3, calibration=RELIABLE, entities=(_referee(1, 95.0, 10.0),)),
        ]
        report = analyze_pitch_coverage(frames, fps=30.0, min_player_trail_frames=1)
        right_far = report["regions"]["right_third_far"]
        self.assertEqual(right_far["status"], "calibrated_data")
        p = right_far["players"]
        self.assertEqual(p["detections"], 0)
        self.assertEqual(p["reclassified_from_player"], 0)
        self.assertEqual(p["reclassified_to_player"], 1)
        self.assertEqual(p["exported"], 0)
        self.assertEqual(p["dropped_total"], 1)
        self.assertEqual(p["dropped_by_reason"], {"speed_jump": 1})
        # Reconciliation holds: 0 - 0 + 1 == 0 + 1
        self.assertEqual(
            p["detections"] - p["reclassified_from_player"] + p["reclassified_to_player"],
            p["exported"] + p["dropped_total"],
        )
        # Sum of discards across all regions + outside_pitch matches totals
        total_regional_drops = (
            sum(
                r["players"]["dropped_total"]
                for r in report["regions"].values()
                if r["status"] == "calibrated_data"
            )
            + report["outside_pitch"]["players"]["dropped_total"]
        )
        self.assertEqual(total_regional_drops, 1)


class TestLoaderRobustness(unittest.TestCase):
    def test_loads_confirmed_tracks_and_detects_missing_batch_gap(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            batch1 = {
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
                    {"frame_index": 2, "calibrated": False, "tracks": []},
                ],
            }
            batch3 = {
                "start_frame": 5,
                "end_frame": 5,
                "frames": [{"frame_index": 5, "calibrated": True, "tracks": []}],
            }
            (tmp_path / "batch_000001_000002.json").write_text(json.dumps(batch1), encoding="utf-8")
            (tmp_path / "batch_000005_000005.json").write_text(json.dumps(batch3), encoding="utf-8")

            frames, conf = load_batch_frames(tmp_path)
            self.assertEqual(len(frames), 3)
            self.assertEqual(conf[(1, 1)], 0.9)

            report = analyze_pitch_coverage(frames, fps=10.0, min_player_trail_frames=1)
            self.assertEqual(report["frames"]["missing_frame_count"], 2)
            self.assertEqual(
                report["frames"]["missing_frame_gaps"],
                [{"start_frame": 3, "end_frame": 4, "frame_count": 2, "duration_seconds": 0.2}],
            )

    def test_rejects_duplicate_frame_indices(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            batch = {
                "frames": [
                    {"frame_index": 1, "calibrated": True, "tracks": []},
                    {"frame_index": 1, "calibrated": True, "tracks": []},
                ]
            }
            (tmp_path / "batch_000001_000001.json").write_text(json.dumps(batch), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Duplicate frame_index 1"):
                load_batch_frames(tmp_path)

    def test_rejects_corrupt_batch_file_with_path_and_reason(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            bad = tmp_path / "batch_000001_000001.json"
            bad.write_text("{not valid json", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, r"batch_000001_000001\.json"):
                load_batch_frames(tmp_path)

    def test_rejects_symlink_escaping_authorized_root(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            outside = tmp_path / "outside.json"
            outside.write_text(json.dumps({"frames": []}), encoding="utf-8")
            batches = tmp_path / "batches"
            batches.mkdir()
            link = batches / "batch_000001_000001.json"
            try:
                os.symlink(outside, link)
            except (OSError, NotImplementedError):
                self.skipTest("OS/user permissions do not allow creating symlinks")
            with self.assertRaisesRegex(ValueError, "outside authorized input directory"):
                load_batch_frames(batches)
