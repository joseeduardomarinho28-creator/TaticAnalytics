"""Unit tests for cv_pipeline/scripts/measure_calibration_continuity.py (TA-216)."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from measure_calibration_continuity import (
    analyze,
    keyframe_intervals,
    main,
    parse_calibration,
    simulate_limit,
)

_MATRIX = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]


def _frame(
    index: int,
    *,
    keyframes: tuple[int, ...],
    continuity: float | None,
    reason: str | None = None,
    disagreement: float | None = 0.1,
    inliers: int = 500,
) -> dict:
    if index in keyframes:
        sources = [{"keyframe": index, "matches": 0, "inliers": 0}]
        weight = None
        disagreement = None
    else:
        before = max(k for k in keyframes if k < index)
        after = min(k for k in keyframes if k > index)
        sources = [
            {"keyframe": before, "matches": 900, "inliers": inliers},
            {"keyframe": after, "matches": 900, "inliers": inliers + 100},
        ]
        weight = (index - before) / (after - before)
    return {
        "frame_index": index,
        "matrix_undistorted_pixel_to_metre": None if reason else _MATRIX,
        "sources": sources,
        "next_keyframe_weight": weight,
        "disagreement_metres": disagreement,
        "continuity_error_metres": continuity,
        "reason": reason,
    }


def _payload(frames: list[dict], fps: float = 1.0) -> dict:
    return {"video": {"fps": fps}, "frames": frames}


class MeasureCalibrationContinuityTest(unittest.TestCase):
    def test_parse_rejects_bad_frame_sequences_and_fps(self) -> None:
        good = _frame(1, keyframes=(1, 3), continuity=None)
        with self.assertRaisesRegex(ValueError, "consecutive"):
            parse_calibration(_payload([good, good]))
        with self.assertRaisesRegex(ValueError, "consecutive"):
            parse_calibration(_payload([dict(good, frame_index=True)]))
        with self.assertRaisesRegex(ValueError, "fps"):
            parse_calibration(_payload([good], fps=0.0))
        with self.assertRaisesRegex(ValueError, "frames"):
            parse_calibration({"video": {"fps": 1.0}})

    def test_keyframe_intervals_aggregate_frames_between_keyframes(self) -> None:
        keyframes = (1, 4, 7)
        frames = [
            _frame(1, keyframes=keyframes, continuity=None),
            _frame(2, keyframes=keyframes, continuity=0.1, disagreement=0.2),
            _frame(3, keyframes=keyframes, continuity=0.3, disagreement=0.4, inliers=50),
            _frame(4, keyframes=keyframes, continuity=0.05),
            _frame(
                5,
                keyframes=keyframes,
                continuity=0.5,
                reason="inconsistência temporal (0.500 m entre quadros 4 e 5)",
            ),
            _frame(6, keyframes=keyframes, continuity=0.1),
            _frame(7, keyframes=keyframes, continuity=0.1),
        ]
        parsed, fps = parse_calibration(_payload(frames))
        rows = keyframe_intervals(parsed, fps)
        pairs = [(r["first_keyframe"], r["last_keyframe"]) for r in rows]
        self.assertEqual(pairs, [(1, 4), (4, 7)])
        self.assertEqual(rows[0]["frames"], 2)
        self.assertEqual(rows[0]["calibrated"], 2)
        self.assertAlmostEqual(rows[0]["median_disagreement"], 0.3)
        self.assertAlmostEqual(rows[0]["median_continuity"], 0.2)
        self.assertEqual(rows[0]["median_min_inliers"], 275)
        self.assertEqual(rows[1]["calibrated"], 1)

    def test_simulation_rejects_both_ends_of_a_large_step_but_never_a_keyframe(self) -> None:
        keyframes = (1, 30)
        steps = {i: 0.05 for i in range(2, 31)}
        steps[15] = 0.6  # one large step between frames 14 and 15
        frames = [
            _frame(
                i,
                keyframes=keyframes,
                continuity=steps.get(i),
                reason=(
                    "inconsistência temporal (0.600 m entre quadros 14 e 15)"
                    if i in (14, 15)
                    else None
                ),
            )
            for i in range(1, 31)
        ]
        parsed, _ = parse_calibration(_payload(frames))
        strict = simulate_limit(parsed, 0.2)
        self.assertNotIn(13, strict)  # frame 14, 0-based
        self.assertNotIn(14, strict)  # frame 15
        self.assertEqual(len(strict), 28)
        self.assertEqual(len(simulate_limit(parsed, 0.75)), 30)

    def test_simulation_keeps_other_rejections(self) -> None:
        keyframes = (1, 4)
        frames = [
            _frame(1, keyframes=keyframes, continuity=None),
            _frame(2, keyframes=keyframes, continuity=0.05, reason="poucas correspondências"),
            _frame(3, keyframes=keyframes, continuity=0.05),
            _frame(4, keyframes=keyframes, continuity=0.05),
        ]
        parsed, _ = parse_calibration(_payload(frames))
        self.assertEqual(simulate_limit(parsed, 10.0), {0, 2, 3})

    def test_short_untrusted_run_between_large_steps_is_rejected(self) -> None:
        keyframes = (1, 40)
        steps = {i: 0.05 for i in range(2, 41)}
        steps[20] = steps[23] = 0.6  # frames 20-22 form a short run bounded by large steps
        frames = [_frame(i, keyframes=keyframes, continuity=steps.get(i)) for i in range(1, 41)]
        parsed, _ = parse_calibration(_payload(frames))
        kept = simulate_limit(parsed, 0.2)
        for position in range(18, 23):  # frames 19..23
            self.assertNotIn(position, kept)
        self.assertEqual(len(kept), 35)

    def test_analyze_and_main_on_a_synthetic_run(self) -> None:
        keyframes = (1, 10)
        frames = [_frame(i, keyframes=keyframes, continuity=0.05) for i in range(1, 11)]
        frames[0]["continuity_error_metres"] = None
        result = analyze(*parse_calibration(_payload(frames)), limits=(0.2,), windows=((0, 5),))
        self.assertEqual(result["calibrated"], 10)
        self.assertEqual(result["limits"][0]["windows"], {"0-5": 4})
        summary = result["summary"]
        self.assertEqual(summary["steps_measured"], 9)
        self.assertEqual(summary["steps_above"], {"0.2": 0})
        self.assertEqual(summary["accepted"]["frames"], 8)  # keyframes left out
        self.assertEqual(summary["accepted"]["median_min_inliers"], 500)
        self.assertEqual(summary["temporal_rejected"]["frames"], 0)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            motion = root / "work" / "camera_motion"
            motion.mkdir(parents=True)
            (motion / "camera_calibration.json").write_text(
                json.dumps(_payload(frames)), encoding="utf-8"
            )
            out = root / "out.json"
            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout):
                self.assertEqual(main([str(root), "--limits", "0.2,0.5", "--json", str(out)]), 0)
            self.assertIn("Quadros: 10", stdout.getvalue())
            saved = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual([row["limit_metres"] for row in saved["limits"]], [0.2, 0.5])


if __name__ == "__main__":
    unittest.main()
