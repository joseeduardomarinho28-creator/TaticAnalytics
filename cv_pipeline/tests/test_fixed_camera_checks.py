"""The TA-222 measuring scripts and the Colab notebook. No real video or data."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from argparse import Namespace
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "scripts")]

import compare_calibrations
import measure_fixed_camera as measure

from camera_motion import Lens, project
from field_model import FIELD_POLYLINES

LENS = Lens(1920, 1080, -0.03)
# Ground seen from the near side, without a horizon in the frame.
MATRIX = np.linalg.inv(np.array([[14.0, -2, 300], [0, 9, 200], [0, -0.004, 1.0]]))


def report(path: Path, matrices, **extra) -> Path:
    frames = [
        {
            "frame_index": i,
            "matrix_undistorted_pixel_to_metre": None if m is None else m.tolist(),
        }
        for i, m in enumerate(matrices, 1)
    ]
    lens = {"width": LENS.width, "height": LENS.height, "k1": LENS.k1}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"schema_version": 1, "lens": lens, "frames": frames} | extra), encoding="utf-8"
    )
    return path


class MeasureTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.shifted = np.array([[1, 0, 3.0], [0, 1, 0], [0, 0, 1]]) @ MATRIX

    def test_ground_error_is_the_distance_on_the_grass(self):
        self.assertEqual(measure.ground_error(MATRIX, LENS, MATRIX, LENS), (0.0, 0.0))
        middle, worst = measure.ground_error(MATRIX, LENS, self.shifted, LENS)
        self.assertAlmostEqual(middle, 3.0)
        self.assertAlmostEqual(worst, 3.0)
        self.assertTrue(measure.is_wrong((middle, worst)))
        self.assertTrue(measure.is_wrong((float("nan"), 0.0)))
        self.assertFalse(measure.is_wrong((1.0, 2.0)))

    def test_cuts_counts_wrong_frames_in_each_stretch(self):
        first = report(self.root / "a.json", [MATRIX] * 3)
        second = report(self.root / "b.json", [self.shifted] * 3)
        order = self.root / "order.json"
        order.write_text(json.dumps({"order": [[0, 1], [0, 2], [1, 1], [1, 2]]}), encoding="utf-8")
        joined = report(self.root / "c.json", [MATRIX, None, MATRIX, self.shifted])
        args = Namespace(order=order, reference=[first, second], calibration=joined)
        a, b = measure.cuts(args)["segments"]
        self.assertEqual((a["frames"], a["accepted"], a["wrong"]), ([1, 2], 1, 0))
        self.assertEqual((b["frames"], b["accepted"], b["wrong_ranges"]), ([3, 4], 2, [[3, 3]]))

    def test_marked_lines_use_our_pitch_and_a_perfect_camera_scores_zero(self):
        lines = measure._gsr_lines()
        for name in ("Side line top", "Big rect. left main", "Small rect. right top"):
            ends = {tuple(np.round(lines[name][k], 2)) for k in (0, -1)}
            corners = {tuple(np.round(p, 2)) for line in FIELD_POLYLINES for p in line}
            self.assertLessEqual(ends, corners, name)
        self.assertAlmostEqual(float(lines["Circle left"][:, 0].min()), 16.5, places=1)
        self.assertAlmostEqual(float(lines["Circle right"][:, 0].max()), 88.5, places=1)

        def mark(metres):
            pixels = LENS.distort(project(np.linalg.inv(MATRIX), np.array(metres, float)))
            return [{"x": x / LENS.width, "y": y / LENS.height} for x, y in pixels]

        foot = mark([(50.0, 40.0)])[0]
        x, y = foot["x"] * LENS.width, foot["y"] * LENS.height
        person = {
            "image_id": "1",
            "supercategory": "object",
            "category_id": 1,
            "bbox_image": {"x": x - 10, "y": y - 50, "w": 20, "h": 50},
            "bbox_pitch": {"x_bottom_middle": -2.5, "y_bottom_middle": 9.0},
        }
        pitch = {
            "image_id": "1",
            "supercategory": "pitch",
            "lines": {"Middle line": mark([(52.5, 20), (52.5, 40)]), "Goal left crossbar": [{}]},
        }
        labels = self.root / "labels.json"
        images = [{"image_id": "1", "file_name": "000001.jpg"}]
        labels.write_text(
            json.dumps({"images": images, "annotations": [person, pitch]}), encoding="utf-8"
        )
        calibration = report(self.root / "d.json", [MATRIX, None])
        result = measure.gsr(Namespace(labels=labels, calibration=calibration))
        self.assertEqual((result["accepted"], result["line_points"]), (1, 2))
        self.assertLess(result["line_p95_px"], 1.0)
        self.assertAlmostEqual(result["people_median_m"], 3.0, places=2)
        self.assertEqual(result["frames_above_2_m"], [[1, 1]])


class CompareRunsTest(unittest.TestCase):
    def run_folder(self, root: Path, name: str, players, calibrated) -> Path:
        frames = [
            {
                "frame_id": i,
                "entities": [{"type": "player"}] * n + ([{"type": "ball"}] if n > 1 else []),
            }
            for i, n in enumerate(players, 1)
        ]
        report(
            root / name / compare_calibrations.CALIBRATION,
            [MATRIX if ok else None for ok in calibrated],
        )
        (root / name / "tracking.json").write_text(json.dumps({"frames": frames}), encoding="utf-8")
        return root / name

    def test_counts_all_frames_and_the_common_ones(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            now = self.run_folder(root, "atual", [2, 0, 1], [True, False, True])
            new = self.run_folder(root, "fixa", [2, 4, 3], [True, True, True])
            with redirect_stdout(io.StringIO()) as out:
                args = [str(now), str(new), "--no-possession", "--json", str(root / "r.json")]
                self.assertEqual(compare_calibrations.main(args), 0)
            self.assertIn("uncalibrated_frames", out.getvalue())
            a, b = json.loads((root / "r.json").read_text(encoding="utf-8"))
            self.assertEqual((a["uncalibrated_frames"], a["players_mean"]), (1, 1))
            self.assertEqual((a["players_mean_common"], b["players_mean_common"]), (1.5, 2.5))
            self.assertEqual((a["ball_frames"], b["ball_frames"], b["common_frames"]), (1, 3, 2))
            self.run_folder(root, "fixa", [2, 4], [True, True])
            with redirect_stderr(io.StringIO()):
                self.assertEqual(compare_calibrations.main(args), 2)


class NotebookTest(unittest.TestCase):
    def test_notebook_has_no_output_and_every_cell_compiles(self):
        path = ROOT / "notebooks" / "ta222_camera_fixa_colab.ipynb"
        text = path.read_text(encoding="utf-8")
        cells = [c for c in json.loads(text)["cells"] if c["cell_type"] == "code"]
        for cell in cells:
            self.assertEqual((cell["outputs"], cell["execution_count"]), ([], None))
            compile("".join(cell["source"]), path.name, "exec")
        self.assertNotIn("drive.mount", text)


if __name__ == "__main__":
    unittest.main()
