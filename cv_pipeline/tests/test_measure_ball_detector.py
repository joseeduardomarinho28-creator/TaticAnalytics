"""Tests for cv_pipeline/scripts/measure_ball_detector.py (TA-155), on synthetic data only."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import sys
import tempfile
import unittest
import zipfile
from dataclasses import asdict
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import measure_ball_detector as measure

from camera_motion import CameraCalibration, Lens
from config import DetectionConfig
from models import Detection
from pitch_filter import PitchFilter

WIDTH, HEIGHT = 200, 120
# 2 px per metre, with the pitch corner at pixel (10, 10): x 10..220, y 10..146.
MATRIX = np.array([[0.5, 0.0, -5.0], [0.0, 0.5, -5.0], [0.0, 0.0, 1.0]])
SHA = "a" * 64
HEADER = {
    "version": 1,
    "video_sha256": SHA,
    "width": WIDTH,
    "height": HEIGHT,
    "frame_count": 6,
    "roi": [0, 10, WIDTH, HEIGHT],
    "ball_model_sha256": SHA,
    "detection": asdict(DetectionConfig()),
    "device": "cpu",
    "versions": {},
}
SOURCE = {"sha256": SHA, "width": WIDTH, "height": HEIGHT, "frame_count": 6}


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
        report = measure.score(
            marks, header=HEADER | {"frame_count": 4}, candidates=candidates, pitch=pitch(4)
        )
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
            marks,
            header=HEADER | {"frame_count": 2},
            candidates=candidates,
            pitch=pitch(2, missing=(2,)),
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

    def test_partial_detections_are_refused_or_declared(self) -> None:
        marks = {i: ((50.0, 50.0), "visible") for i in range(1, 7)}
        candidates = {1: [ball(50, 50)], 2: []}
        with self.assertRaisesRegex(ValueError, "2 of 6 frames"):
            measure.score(marks, header=HEADER, candidates=candidates)
        report = measure.score(marks, header=HEADER, candidates=candidates, allow_partial=True)
        self.assertTrue(report["partial"])
        self.assertEqual(report["marked_frames"], 2)
        self.assertEqual(report["processed_frames"], 2)
        self.assertEqual(report["marks_not_processed"], 4)
        with self.assertRaisesRegex(ValueError, "No marked frame"):
            measure.score(marks, header=HEADER, candidates={}, allow_partial=True)

    def test_candidates_in_absent_frames_are_wrong_in_every_stage(self) -> None:
        marks = {1: ((100.0, 60.0), "visible"), 2: (None, "absent"), 3: (None, "absent")}
        report = measure.score(
            marks,
            header=HEADER | {"frame_count": 3},
            candidates={1: [ball(100, 60)], 2: [ball(100, 60), ball(50, 60, 0.5)], 3: []},
            pitch=pitch(3),
        )
        for name in ("ceiling", "raw", "filtered"):
            stage = report["stages"][name]["all"]
            self.assertEqual(stage["precision"]["5"], 0.5, name)
            self.assertEqual(stage["recall"]["5"], 1.0, name)
            self.assertEqual(stage["detected_in_absent_frames"], 1, name)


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
        payload = {
            "frames": [{"frame_id": 1, "entities": entities}, {"frame_id": 2, "entities": edge}]
        }
        points, on_boundary = measure.exported_points(payload, calibration)
        np.testing.assert_allclose(points[1], (150, 80), atol=1e-6)
        self.assertEqual(on_boundary, 1)

    def test_marks_skip_frames_without_a_point_and_refuse_repeated_ones(self) -> None:
        rows = [
            {"frame": 1, "x": 5, "y": 6, "visibility": "blurred"},
            {"frame": 2, "x": None, "y": None, "visibility": None},
            {"frame": 3, "x": None, "y": None, "visibility": "occluded"},
            {"frame": 4, "x": None, "y": None, "visibility": "absent"},
        ]
        path = self.write("marks.json", {"version": 1, "source": SOURCE, "rows": rows})
        _, marks, without_point = measure.load_marks(path)
        self.assertEqual(without_point, 1)
        self.assertEqual(marks, {1: ((5.0, 6.0), "blurred"), 4: (None, "absent")})
        path = self.write(
            "twice.json", {"version": 1, "source": SOURCE, "rows": [rows[0], rows[0]]}
        )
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

    def refused(self, *command: object) -> str:
        """Run a command that must fail with a message, not a traceback, and return the message."""
        errors = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(errors):
            self.assertEqual(measure.main([str(part) for part in command]), 1)
        return errors.getvalue()

    def accepted(self, *command: object) -> str:
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(measure.main([str(part) for part in command]), 0)
        return output.getvalue()

    def marks(self, rows: list | None = None, **changes: object) -> Path:
        if rows is None:
            rows = [{"frame": i, "x": 100, "y": 60, "visibility": "visible"} for i in range(1, 7)]
        return self.write("marks.json", {"version": 1, "source": SOURCE, "rows": rows} | changes)

    def detections(self, *lines: object, header: dict | None = None, name: str = "raw") -> Path:
        path = self.folder / f"{name}.jsonl"
        rows = lines or [{"frame": i, "candidates": [[97, 57, 103, 63, 0.9]]} for i in range(1, 7)]
        text = "".join(
            json.dumps(row) + "\n" for row in (HEADER if header is None else header, *rows)
        )
        path.write_text(text, encoding="utf-8", newline="\n")
        return path

    def test_score_command_reports_what_was_left_out(self) -> None:
        rows = [
            {"frame": 1, "x": 100, "y": 60, "visibility": "visible"},
            {"frame": 2, "x": None, "y": None, "visibility": "occluded"},
        ]
        output = self.folder / "report.json"
        text = self.accepted(
            *("score", "--marks", self.marks(rows), "--detections", self.detections()),
            *("--output", output),
        )
        self.assertIn("1 of 6 frames scored; 4 without a mark, 1 marked without a point", text)
        report = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(report["stages"]["raw"]["all"]["recall"]["5"], 1.0)
        self.assertEqual((report["frames_without_mark"], report["marks_without_point"]), (4, 1))

    def test_score_command_refuses_partial_detections(self) -> None:
        partial = self.detections({"frame": 1, "candidates": []})
        command = ("score", "--marks", self.marks(), "--detections", partial)
        self.assertIn("1 of 6 frames", self.refused(*command))
        self.assertIn("PARTIAL", self.accepted(*command, "--allow-partial"))

    def test_malformed_detections_are_refused(self) -> None:
        def row(*candidate: object, frame: object = 1) -> dict:
            return {"frame": frame, "candidates": [list(candidate)]}

        marks = self.marks()
        lines = {
            "NaN": row(float("nan"), 50, 60, 60, 0.9),
            "infinite": row(50, 50, float("inf"), 60, 0.9),
            "boolean coordinate": row(True, 50, 60, 60, 0.9),
            "text": row("50", 50, 60, 60, 0.9),
            "inverted box": row(60, 50, 50, 60, 0.9),
            "outside the image": row(190, 50, 260, 60, 0.9),
            "confidence": row(50, 50, 60, 60, 1.5),
            "below the limit": row(50, 50, 60, 60, 0.1),
            "short box": row(50, 50, 60, 0.9),
            "boolean frame": row(50, 50, 60, 60, 0.9, frame=True),
            "float frame": row(50, 50, 60, 60, 0.9, frame=1.0),
            "no candidates": {"frame": 1},
            "candidates not a list": {"frame": 1, "candidates": 3},
            "not an object": [1],
        }
        for name, line in lines.items():
            with self.subTest(name):
                self.refused(
                    *("score", "--allow-partial", "--marks", marks),
                    *("--detections", self.detections(line)),
                )
        self.assertIn(
            "from 1 to 1",
            self.refused(
                *("score", "--marks", marks, "--detections"),
                self.detections(
                    *({"frame": i, "candidates": []} for i in (1, 2)),
                    header=HEADER | {"frame_count": 1},
                ),
            ),
        )

    def test_malformed_or_other_header_is_refused(self) -> None:
        marks = self.marks()
        for change in (
            {"version": 2},
            {"version": True},
            {"video_sha256": "v"},
            {"video_sha256": "b" * 64},
            {"width": -5},
            {"width": True},
            {"height": HEIGHT + 1},
            {"frame_count": "6"},
            {"roi": [0, 10, WIDTH]},
            {"roi": [True, 10, WIDTH, HEIGHT]},
            {"roi": [0, 10, WIDTH, HEIGHT + 1]},
            {"detection": {"unknown": 1}},
            {"detection": None},
        ):
            with self.subTest(change):
                raw = self.detections(header=HEADER | change)
                self.refused("score", "--marks", marks, "--detections", raw)

    def test_incomplete_header_is_refused_by_score_and_unpack(self) -> None:
        marks, folder = self.marks(), self.folder / "out"
        folder.mkdir()
        headers = {
            f"detection.{name}": HEADER
            | {"detection": {k: v for k, v in HEADER["detection"].items() if k != name}}
            for name in HEADER["detection"]
        }
        headers |= {name: {k: v for k, v in HEADER.items() if k != name} for name in HEADER}
        for name, header in headers.items():
            with self.subTest(name):
                raw = self.detections(header=header)
                message = self.refused("score", "--marks", marks, "--detections", raw)
                self.assertIn(name.removeprefix("detection."), message)
                archive = self.archive(**{"a.deteccoes.jsonl": raw.read_bytes()})
                self.refused("unpack", "--archive", archive, "--clips", "a", "--output-dir", folder)
                self.assertEqual(list(folder.iterdir()), [])

    def test_half_a_line_after_the_last_frame_is_refused_by_score_and_unpack(self) -> None:
        raw, folder = self.detections(), self.folder / "out"
        folder.mkdir()
        with raw.open("ab") as stream:
            stream.write(b'{"frame": 7, "cand')
        command = ("score", "--marks", self.marks(), "--detections", raw)
        self.assertIn("incomplete line", self.refused(*command))
        self.assertIn("incomplete line", self.refused(*command, "--allow-partial"))
        archive = self.archive(**{"a.deteccoes.jsonl": raw.read_bytes()})
        command = ("unpack", "--archive", archive, "--clips", "a", "--output-dir", folder)
        self.assertIn("incomplete line", self.refused(*command))
        self.assertEqual(list(folder.iterdir()), [])

    def test_malformed_marks_are_refused(self) -> None:
        raw = self.detections()
        good = {"frame": 1, "x": 50, "y": 50, "visibility": "visible"}
        for change in (
            {"frame": True},
            {"frame": 0},
            {"frame": 7},
            {"x": float("nan")},
            {"x": True},
            {"x": WIDTH},
            {"y": -1},
            {"y": None},
            {"x": None, "y": None},
            {"visibility": "absent"},
            {"visibility": None},
            {"visibility": "hidden"},
        ):
            with self.subTest(change):
                self.refused("score", "--marks", self.marks([good | change]), "--detections", raw)
        for change in (
            {"version": 2},
            {"rows": {}},
            {"source": {}},
            {"source": SOURCE | {"width": 0}},
            {"source": SOURCE | {"sha256": None}},
        ):
            with self.subTest(change):
                marks = self.marks(**({"rows": [good]} | change))
                self.refused("score", "--marks", marks, "--detections", raw)

    def run_files(self, frames: int = 6) -> dict[str, dict]:
        """Calibration, tracking file and summary of the same synthetic run."""
        return {
            "calibration": {
                "schema_version": 1,
                "video_sha256": SHA,
                "video": {"filename": "clip.mp4", "fps": 25.0},
                "config": {"propagation_method": "fixed_camera"},
                "lens": {"width": WIDTH, "height": HEIGHT, "k1": 0.0},
                "frames": [
                    {"frame_index": i, "matrix_undistorted_pixel_to_metre": MATRIX.tolist()}
                    for i in range(1, frames + 1)
                ],
            },
            "tracking": {
                "match_info": {
                    "video_name": "clip.mp4",
                    "frame_rate": 25.0,
                    "resolution": {"width": WIDTH, "height": HEIGHT},
                },
                "frames": [
                    {
                        "frame_id": i,
                        "timestamp": round(i / 25, 3),
                        "entities": [
                            {"id": 0, "type": "ball", "team_id": None, "x": 45.0, "y": 25.0}
                        ],
                    }
                    for i in range(1, frames + 1)
                ],
            },
            "summary": {
                "export_rules": {"max_ball_speed_kmh": 100.0},
                "calibrated_frames": frames,
                "calibration_kind": "fixed_camera",
            },
        }

    def score_run(self, files: dict[str, dict]) -> tuple:
        tracking = self.write("tracking.json", files["tracking"])
        digest = hashlib.sha256(tracking.read_bytes()).hexdigest()
        self.write("summary.json", {"export": {"sha256": digest}} | files["summary"])
        calibration = self.write("calibration.json", files["calibration"])
        return (
            *("score", "--marks", self.marks(), "--calibration", calibration),
            *("--tracking-json", tracking),
        )

    def test_tracking_of_the_same_run_is_scored(self) -> None:
        text = self.accepted(*self.score_run(self.run_files()))
        self.assertIn("| exported | all | 6 | 100.0 / 100.0 / 100.0 |", text)

    def test_tracking_of_another_run_or_video_is_refused(self) -> None:
        def change(name: str, *path: object, value: object) -> dict:
            files = self.run_files()
            target = files[name]
            for key in path[:-1]:
                target = target[key]
            target[path[-1]] = value
            return files

        cases = {
            "hash": change("summary", "export", value={"sha256": "b" * 64}),
            "video name": change("tracking", "match_info", "video_name", value="other.mp4"),
            "frame rate": change("calibration", "video", "fps", value=24.9),
            "resolution": change("tracking", "match_info", "resolution", "width", value=100),
            "calibrated frames": change("summary", "calibrated_frames", value=5),
            "fixed camera": change("summary", "calibration_kind", value="keyframes"),
            "entity.x_bounds": change("tracking", "frames", 0, "entities", 0, "x", value=500),
            "NaN": change("tracking", "frames", 0, "entities", 0, "x", value=float("nan")),
            "Missing field": change("summary", "export_rules", value={}),
        }
        short = self.run_files()
        short["tracking"]["frames"].pop()
        cases["frames is 5"] = short
        for message, files in cases.items():
            with self.subTest(message):
                self.assertIn(message, self.refused(*self.score_run(files)))

    def test_calibration_of_another_length_is_refused(self) -> None:
        self.assertIn("does not cover", self.refused(*self.score_run(self.run_files(frames=5))))

    def archive(self, **files: bytes) -> Path:
        path = self.folder / "result.zip"
        with zipfile.ZipFile(path, "w") as archive:
            for name, content in files.items():
                archive.writestr(name, content)
        return path

    def test_unpack_takes_only_the_expected_and_complete_files(self) -> None:
        good = self.detections().read_bytes()
        partial = self.detections({"frame": 1, "candidates": []}).read_bytes()
        name, folder = "a.deteccoes.jsonl", self.folder / "out"
        folder.mkdir()
        for case, files in {
            "extra file": {name: good, "run.py": b"x"},
            "path outside": {f"../{name}": good},
            "folder": {f"x/{name}": good},
            "missing": {},
            "incomplete": {name: partial},
            "not detections": {name: b"[]\n"},
        }.items():
            with self.subTest(case):
                archive = self.archive(**files)
                self.refused("unpack", "--archive", archive, "--clips", "a", "--output-dir", folder)
                self.assertEqual(list(folder.iterdir()), [])
                self.assertFalse((self.folder / name).exists())
        command = ("unpack", "--archive", self.archive(**{name: good}), "--clips")
        self.refused(*command, "../a", "--output-dir", folder)
        with mock.patch.object(measure, "MAX_UNPACKED_BYTES", 10):
            self.assertIn("larger", self.refused(*command, "a", "--output-dir", folder))
        self.accepted(*command, "a", "--output-dir", folder)
        self.assertEqual((folder / name).read_bytes(), good)
        self.assertIn("already exists", self.refused(*command, "a", "--output-dir", folder))


if __name__ == "__main__":
    unittest.main()
