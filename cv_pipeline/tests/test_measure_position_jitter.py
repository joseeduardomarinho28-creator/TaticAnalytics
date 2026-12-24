"""Tests for cv_pipeline/scripts/measure_position_jitter.py (TA-133), on synthetic data only."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import measure_position_jitter as jitter

FPS = 30.0
COUNT = 90
# 20 px per metre across and 10 px per metre in depth.
MATRIX = np.array([[0.05, 0.0, 0.0], [0.0, 0.1, 0.0], [0.0, 0.0, 1.0]])


def write_clip(folder: Path, tracks, matrices=None, boxes=None) -> tuple[Path, Path]:
    """Save ``tracks`` (id -> xy per frame) as one batch with its calibration."""
    batches = folder / "batches"
    batches.mkdir()
    count = len(next(iter(tracks.values())))
    records = [
        {
            "frame_index": i + 1,
            "calibrated": True,
            "tracks": [
                {
                    "track_id": tid,
                    "class_name": "player",
                    "confidence": 0.9,
                    "confirmed": True,
                    "x_metres": float(xy[i][0]),
                    "y_metres": float(xy[i][1]),
                }
                for tid, xy in tracks.items()
            ],
        }
        for i in range(count)
    ]
    (batches / "batch_000001.json").write_text(json.dumps({"frames": records}), encoding="utf-8")
    calibration = folder / "camera_calibration.json"
    frames = [
        {
            "frame_index": i + 1,
            "matrix_undistorted_pixel_to_metre": (
                MATRIX if matrices is None else matrices[i]
            ).tolist(),
        }
        for i in range(count)
    ]
    calibration.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "lens": {"width": 1920, "height": 1080, "k1": 0.0},
                "frames": frames,
            }
        ),
        encoding="utf-8",
    )
    if boxes:
        target = folder / "boxes"
        target.mkdir()
        (target / "batch_000001.json").write_text(json.dumps(boxes), encoding="utf-8")
    return batches, calibration


def running(count: int = COUNT, speed: float = 6.0) -> np.ndarray:
    t = np.arange(count) / FPS
    return np.column_stack([20 + speed * t, np.full(count, 30.0)])


def spikes(count: int = COUNT) -> np.ndarray:
    values = np.zeros(count)
    values[10:-10:12] = 0.6
    return values


class JitterSourceTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)

    def shares(self, *args, **kwargs) -> dict:
        report = jitter.measure(*write_clip(self.folder, *args), FPS, **kwargs)
        self.assertGreater(report["baseline"]["speed_jump_player"], 0)
        return {k: v["omissions"] for k, v in report["by_source"].items()} | {"report": report}

    def test_depth_noise_is_attributed_to_the_box_bottom(self) -> None:
        xy = running()
        xy[:, 1] += spikes()
        shares = self.shares({1: xy})
        self.assertEqual(shares["remaining"], 0)
        self.assertGreater(shares["depth"], 0)
        self.assertEqual(shares["across"], 0)
        self.assertEqual(shares["calibration"], 0)

    def test_side_noise_is_attributed_to_the_box_sides(self) -> None:
        xy = running()
        xy[:, 0] += spikes()
        shares = self.shares({1: xy})
        self.assertGreater(shares["across"], 0)
        self.assertEqual(shares["depth"], 0)

    def test_calibration_wobble_is_attributed_to_the_calibration(self) -> None:
        matrices = []
        for offset in spikes():
            matrix = MATRIX.copy()
            matrix[1, 2] += offset
            matrices.append(matrix)
        xy = running()
        xy[:, 1] += spikes()  # the same boxes seen through the wobbling matrices
        shares = self.shares({1: xy}, matrices)
        self.assertGreater(shares["calibration"], 0)
        self.assertLess(abs(shares["depth"]), 0.2 * shares["calibration"])
        self.assertGreater(shares["report"]["calibration_beta"], 0.9)

    def test_real_camera_shake_has_no_beta(self) -> None:
        matrices = []
        for offset in spikes():
            matrix = MATRIX.copy()
            matrix[1, 2] += offset
            matrices.append(matrix)
        xy = running()
        xy[:, 1] += np.random.default_rng(1).normal(0, 0.01, COUNT)
        batches, calibration = write_clip(self.folder, {1: xy}, matrices)
        beta = jitter.measure(batches, calibration, FPS)["calibration_beta"]
        self.assertLess(abs(beta), 0.1)

    def test_identity_switch_stays_in_remaining(self) -> None:
        xy = running(speed=2.0)
        xy[45:, 1] += 5.0
        shares = self.shares({1: xy})
        self.assertGreater(shares["remaining"], 0)
        self.assertAlmostEqual(shares["depth"], 0, delta=1)
        self.assertEqual(shares["report"]["persistent_jumps"]["total"], 1)

    def test_repeated_frames_are_attributed_to_the_cadence(self) -> None:
        # 24 fps content shown at 30: 10 m/s looks like 45 km/h between two different frames.
        duplicates = {f for f in range(2, COUNT + 1) if f % 5 == 0}
        content = jitter.content_times(COUNT, FPS, duplicates)[1:]
        xy = np.column_stack([20 + 10 * content, np.full(COUNT, 30.0)])
        shares = self.shares({1: xy}, duplicates=duplicates)
        self.assertGreater(shares["cadence"], 0)
        self.assertEqual(shares["remaining"], 0)
        self.assertEqual(shares["report"]["fixes"]["content_rate+as_is"]["speed_jump_player"], 0)

    def test_shares_add_up_to_the_baseline(self) -> None:
        rng = np.random.default_rng(0)
        tracks = {i: running() + rng.normal(0, 0.12, (COUNT, 2)) + [0, 5 * i] for i in range(1, 4)}
        report = jitter.measure(*write_clip(self.folder, tracks), FPS)
        total = sum(row["omissions"] for row in report["by_source"].values())
        self.assertAlmostEqual(total, report["baseline"]["speed_jump_player"], delta=0.5)

    def test_boxes_must_reproduce_the_saved_metres(self) -> None:
        xy = running()
        boxes = {
            str(i + 1): {"1": [x * 20 - 8, y * 10 - 40, x * 20 + 8, y * 10, 1]}
            for i, (x, y) in enumerate(xy)
        }
        batches, calibration = write_clip(self.folder, {1: xy}, None, boxes)
        report = jitter.measure(
            batches,
            calibration,
            FPS,
            boxes=self.folder / "boxes",
            other_calibrations=[calibration],
        )
        self.assertEqual(report["reprojection_check_m_p50_p95"], [0.0, 0.0])
        self.assertEqual(report["other_calibrations"][self.folder.name]["speed_jump_player"], 0)

    def test_rejects_a_calibration_from_another_clip(self) -> None:
        batches, calibration = write_clip(self.folder, {1: running()})
        payload = json.loads(calibration.read_text(encoding="utf-8"))
        payload["frames"].pop()
        calibration.write_text(json.dumps(payload), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "different frame counts"):
            jitter.measure(batches, calibration, FPS)


class HelperTests(unittest.TestCase):
    def test_find_duplicates(self) -> None:
        differences = [1.0, 1.1, 0.01, 0.9, 1.0, 1.2, 1.0, 0.02, 1.0]
        self.assertEqual(jitter.find_duplicates(differences), {4, 9})

    def test_content_times_keep_the_clip_length(self) -> None:
        times = jitter.content_times(6, 10.0, {3})
        self.assertAlmostEqual(times[6], 0.5)
        self.assertEqual(times[2], times[3])

    def test_local_quadratic_keeps_a_curve(self) -> None:
        t = np.arange(30) / FPS
        curve = np.column_stack([t, 3 * t**2])
        np.testing.assert_allclose(jitter.local_quadratic(t, curve, 0.25), curve, atol=1e-9)

    def test_spike_is_not_a_persistent_jump(self) -> None:
        xy = running()
        xy[40, 1] += 3.0
        self.assertEqual(jitter.persistent_jumps(np.arange(1, COUNT + 1), xy), [])
        xy = running()
        xy[40:, 1] += 3.0
        self.assertEqual(jitter.persistent_jumps(np.arange(1, COUNT + 1), xy), [40])

    def test_average_window_follows_the_frame_rate(self) -> None:
        windows = [jitter.average_window(fps, 0.2) for fps in (24.15, 29.08, 30.0, 60.0)]
        self.assertEqual(windows, [5, 5, 7, 13])
        self.assertEqual([jitter.average_window(fps, 0.1) for fps in (24.15, 30.0)], [3, 3])

    def test_average_does_not_cross_a_jump_when_split(self) -> None:
        xy = running(speed=0.0)
        xy[40:, 1] += 3.0
        positions = {(i + 1, 1): point for i, point in enumerate(xy)}
        mixed = jitter.moving_average(positions, FPS, 0.2)
        split = jitter.moving_average(positions, FPS, 0.2, {1: [41]})
        self.assertAlmostEqual(split[41, 1][1], 33.0)
        self.assertLess(mixed[41, 1][1], 32.9)


if __name__ == "__main__":
    unittest.main()
