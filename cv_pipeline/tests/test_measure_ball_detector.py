"""Tests for cv_pipeline/scripts/measure_ball_detector.py (TA-155), on synthetic data only."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import measure_ball_detector as measure

from camera_motion import CameraCalibration, Lens
from models import Detection
from pitch_filter import PitchFilter

WIDTH, HEIGHT = 200, 120
# 2 px per metre, with the pitch corner at pixel (10, 10): x 10..220, y 10..146.
MATRIX = np.array([[0.5, 0.0, -5.0], [0.0, 0.5, -5.0], [0.0, 0.0, 1.0]])
HEADER = {
    "version": 1,
    "video_sha256": "v",
    "width": WIDTH,
    "height": HEIGHT,
    "frame_count": 6,
    "roi": [0, 10, WIDTH, HEIGHT],
}


def ball(x: float, y: float, confidence: float = 0.9) -> Detection:
    return Detection((x - 3, y - 3, x + 3, y + 3), "ball", confidence, "ball_model")


def pitch(frames: int, missing: tuple[int, ...] = (), k1: float = 0.0) -> PitchFilter:
    matrices = {i: None if i in missing else MATRIX for i in range(1, frames + 1)}
    return PitchFilter(CameraCalibration(Lens(WIDTH, HEIGHT, k1), matrices))


class ScoreTest(unittest.TestCase):
    def test_separates_what_was_proposed_from_what_was_chosen(self) -> None:
        marks = {i: ((100.0, 60.0), "visible") for i in range(1, 5)}
        candidates = {
            1: [ball(103, 64)],  # 5 px away
            2: [ball(5, 60, 0.95), ball(100, 60, 0.5)],  # a surer ball outside the pitch
            3: [ball(100, 5, 0.95), ball(112, 60, 0.5)],  # a surer ball outside the useful area
            4: [],
        }
        report = measure.score(marks, header=HEADER, candidates=candidates, pitch=pitch(4))
        stages = {name: stage["all"] for name, stage in report["stages"].items()}

        self.assertEqual(stages["raw"]["recall"], {"5": 0.25, "10": 0.25, "20": 0.25})
        self.assertEqual(stages["raw"]["precision"]["5"], 1 / 3)
        self.assertEqual(stages["raw"]["far_from_ball"], 2)
        for name in ("ceiling", "filtered"):
            self.assertEqual(stages[name]["recall"], {"5": 0.5, "10": 0.5, "20": 0.75}, name)
            self.assertEqual(stages[name]["without_detection"], 1, name)
        self.assertEqual(report["candidates_per_frame"], {0: 1, 1: 1, 2: 2})

    def test_uncalibrated_frame_has_no_filtered_ball(self) -> None:
        marks = {1: ((100.0, 60.0), "visible"), 2: ((100.0, 60.0), "visible")}
        candidates = {1: [ball(100, 60)], 2: [ball(100, 60)]}
        report = measure.score(
            marks, header=HEADER, candidates=candidates, pitch=pitch(2, missing=(2,))
        )
        self.assertEqual(report["stages"]["raw"]["all"]["recall"]["5"], 1.0)
        self.assertEqual(report["stages"]["filtered"]["all"]["recall"]["5"], 0.5)
        self.assertEqual(report["calibrated_frames"], 1)

    def test_groups_by_visibility_and_counts_a_ball_in_an_absent_frame_as_wrong(self) -> None:
        marks = {
            1: ((50.0, 50.0), "visible"),
            2: ((50.0, 50.0), "occluded"),
            3: (None, "absent"),
        }
        stage = measure.stage_report(marks, {1: (50.0, 50.0), 3: (50.0, 50.0)})
        self.assertEqual(stage["all"]["recall"]["5"], 0.5)
        self.assertEqual(stage["all"]["precision"]["5"], 0.5)
        self.assertEqual(stage["all"]["far_from_ball"], 1)
        self.assertEqual(stage["visible"]["recall"]["5"], 1.0)
        self.assertEqual(stage["occluded"]["recall"]["5"], 0.0)
        self.assertIsNone(stage["absent"]["recall"]["5"])
        self.assertNotIn("blurred", stage)

    def test_longest_lost_runs_count_misses_and_wrong_balls(self) -> None:
        marks = {i: ((50.0, 50.0), "visible") for i in range(1, 9)}
        points = {1: (50.0, 50.0), 3: (150.0, 50.0), 5: (50.0, 50.0), 7: (50.0, 60.0)}
        lost = measure.stage_report(marks, points)["longest_lost"]
        self.assertEqual(
            [(r["first"], r["last"], r["without_detection"]) for r in lost],
            [(2, 4, 2), (6, 6, 1), (8, 8, 1)],
        )

    def test_only_processed_frames_are_scored(self) -> None:
        marks = {i: ((50.0, 50.0), "visible") for i in range(1, 9)}
        report = measure.score(marks, header=HEADER, candidates={1: [ball(50, 50)], 2: []})
        self.assertEqual(report["marked_frames"], 2)
        with self.assertRaisesRegex(ValueError, "No marked frame"):
            measure.score(marks, header=HEADER, candidates={})


class FilesTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def write(self, name: str, payload: dict) -> Path:
        path = self.folder / name
        path.write_text(json.dumps(payload), encoding="utf-8")
        return path

    def video(self, frames: int = 6) -> Path:
        path = self.folder / "clip.avi"
        writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 25, (WIDTH, HEIGHT))
        for i in range(frames):
            writer.write(np.full((HEIGHT, WIDTH, 3), 40 * i + 20, np.uint8))
        writer.release()
        return path

    def test_exported_ball_returns_to_its_pixel_through_the_lens(self) -> None:
        calibration = pitch(2, k1=-0.03).calibration
        x, y = calibration.entities_to_metre(1, [(150, 80, 150, 80)])[0]
        entities = [{"type": "player", "x": 1, "y": 1}, {"type": "ball", "x": x, "y": y}]
        edge = [{"type": "ball", "x": 0.0, "y": 20.0}]
        path = self.write(
            "tracking.json",
            {"frames": [{"frame_id": 1, "entities": entities}, {"frame_id": 2, "entities": edge}]},
        )
        points, on_boundary = measure.exported_points(path, calibration)
        np.testing.assert_allclose(points[1], (150, 80), atol=1e-6)
        self.assertEqual(on_boundary, 1)

    def test_marks_skip_frames_without_a_point_and_refuse_repeated_ones(self) -> None:
        rows = [
            {"frame": 1, "x": 5, "y": 6, "visibility": "blurred"},
            {"frame": 2, "x": None, "y": None, "visibility": None},
            {"frame": 3, "x": None, "y": None, "visibility": "occluded"},
            {"frame": 4, "x": None, "y": None, "visibility": "absent"},
        ]
        path = self.write("marks.json", {"source": {}, "rows": rows})
        _, marks = measure.load_marks(path)
        self.assertEqual(marks, {1: ((5.0, 6.0), "blurred"), 4: (None, "absent")})
        path = self.write("twice.json", {"source": {}, "rows": [rows[0], rows[0]]})
        with self.assertRaisesRegex(ValueError, "twice"):
            measure.load_marks(path)

    def test_detect_masks_the_frame_and_resumes_after_half_a_line(self) -> None:
        video, output = self.video(), self.folder / "out" / "raw.jsonl"
        seen: list[float] = []

        def find(frame):
            self.assertEqual(int(frame[:10].max()), 0)  # outside the useful area
            seen.append(float(frame[60].mean()))
            return [ball(100, 60, 0.7)]

        measure.detect(video, output, HEADER, find, limit=3, progress_every=0)
        with output.open("ab") as stream:
            stream.write(b'{"frame": 4, "cand')
        self.assertEqual(len(measure.detect(video, output, HEADER, find, progress_every=0)), 3)

        header, frames, _ = measure.read_detections(output)
        self.assertEqual(header, HEADER)
        self.assertEqual(list(frames), [1, 2, 3, 4, 5, 6])
        self.assertEqual(frames[6], [ball(100, 60, 0.7)])
        self.assertEqual(len(seen), 6)
        self.assertEqual(seen, sorted(seen))  # each frame once, in sequence

        with self.assertRaisesRegex(ValueError, "roi"):
            measure.detect(video, output, HEADER | {"roi": None}, find)

    def test_score_command_refuses_files_of_different_videos(self) -> None:
        rows = [{"frame": 1, "x": 50, "y": 50, "visibility": "visible"}]
        marks = self.write("marks.json", {"source": {"sha256": "v"}, "rows": rows})
        raw, output = self.folder / "raw.jsonl", self.folder / "report.json"
        line = json.dumps({"frame": 1, "candidates": [[47, 47, 53, 53, 0.9]]})

        def run(video: str) -> int:
            raw.write_text(
                json.dumps(HEADER | {"video_sha256": video}) + "\n" + line + "\n",
                encoding="utf-8",
                newline="\n",
            )
            command = ["score", "--marks", marks, "--detections", raw, "--output", output]
            with (
                contextlib.redirect_stdout(io.StringIO()),
                contextlib.redirect_stderr(io.StringIO()),
            ):
                return measure.main([str(part) for part in command])

        self.assertEqual(run("other"), 1)
        self.assertFalse(output.exists())
        self.assertEqual(run("v"), 0)
        stages = json.loads(output.read_text(encoding="utf-8"))["stages"]
        self.assertEqual(stages["raw"]["all"]["recall"]["5"], 1.0)


if __name__ == "__main__":
    unittest.main()
