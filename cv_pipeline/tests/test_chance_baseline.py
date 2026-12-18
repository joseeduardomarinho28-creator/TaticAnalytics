"""Hand-computed unit tests for chance baselines (TA-186)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from annotator_agreement import annotator_agreement
from chance_baseline import (
    evaluate_team_separation,
    position_hit_chance_matches,
)
from identity_metrics import (
    GroundTruth,
    MetricsConfig,
    Point,
    Segment,
    evaluate,
    format_summary,
)


def _gt(segments: list[Segment], frame_rate: float = 10.0) -> GroundTruth:
    return GroundTruth(clip={"frame_rate": frame_rate}, segments=segments)


class PositionChanceBaselineTest(unittest.TestCase):
    def test_clustered_players_produce_exact_unit_chance_and_zero_margin(self) -> None:
        # Four players inside a 1m x 1m box: max distance between any two points in the box is
        # sqrt(2) ~= 1.414m <= 2.5m. Every random draw inside the bounding box matches all 4
        # players, so chance_baseline == 1.0 and margin_over_baseline == 0.0.
        pts = [
            Point("p1", 50.0, 30.0),
            Point("p2", 51.0, 30.0),
            Point("p3", 50.0, 31.0),
            Point("p4", 51.0, 31.0),
        ]
        seg = Segment(
            segment_id="clustered",
            start_frame=1,
            end_frame=2,
            stratum="corner",
            frames={1: pts, 2: pts},
        )
        tracking = {1: pts, 2: pts}
        result = evaluate(
            _gt([seg]), tracking, MetricsConfig(), baseline_trials=10, baseline_seed=7
        )

        cb = result["strata"]["corner"]["chance_baseline"]
        self.assertEqual(cb["status"], "ok")
        self.assertAlmostEqual(cb["threshold_m"], 2.5)
        self.assertEqual(cb["denominator"], 8)
        self.assertAlmostEqual(cb["observed"], 1.0)
        self.assertAlmostEqual(cb["chance_baseline"], 1.0)
        self.assertAlmostEqual(cb["margin_over_baseline"], 0.0)
        self.assertEqual(cb["seed"], 7)
        self.assertEqual(cb["trials"], 10)

        summary = format_summary(result)
        self.assertIn("Pos hit <=2.50m (n=8):", summary)
        self.assertIn("chance 1.0000", summary)
        self.assertIn("margin +0.0000", summary)

    def test_spread_players_produce_low_chance_and_large_margin(self) -> None:
        # Four players at the corners of a 105m x 68m pitch: random points in the full pitch
        # rarely fall within 2.5m of any corner.
        pts = [
            Point("p1", 0.0, 0.0),
            Point("p2", 105.0, 0.0),
            Point("p3", 0.0, 68.0),
            Point("p4", 105.0, 68.0),
        ]
        seg = Segment(
            segment_id="spread",
            start_frame=1,
            end_frame=3,
            stratum="open",
            frames={1: pts, 2: pts, 3: pts},
        )
        tracking = {1: pts, 2: pts, 3: pts}
        result = evaluate(
            _gt([seg]), tracking, MetricsConfig(), baseline_trials=20, baseline_seed=0
        )

        cb = result["strata"]["open"]["chance_baseline"]
        self.assertEqual(cb["status"], "ok")
        self.assertEqual(cb["denominator"], 12)
        self.assertAlmostEqual(cb["observed"], 1.0)
        self.assertLess(cb["chance_baseline"], 0.05)
        self.assertGreater(cb["margin_over_baseline"], 0.95)

    def test_iou_mode_reports_not_applicable_baseline(self) -> None:
        pts = [Point("p1", float("nan"), float("nan"), box=(0.0, 0.0, 10.0, 20.0))]
        seg = Segment(
            segment_id="box-seg", start_frame=1, end_frame=1, stratum="random", frames={1: pts}
        )
        cfg = MetricsConfig(similarity="iou")
        result = evaluate(_gt([seg]), {1: pts}, cfg)

        cb = result["strata"]["random"]["chance_baseline"]
        self.assertIsNone(cb["threshold_m"])
        self.assertEqual(cb["denominator"], 1)
        self.assertAlmostEqual(cb["observed"], 1.0)
        self.assertIsNone(cb["chance_baseline"])
        self.assertIsNone(cb["margin_over_baseline"])
        self.assertIn("not_applicable", cb["status"])

    def test_deterministic_with_fixed_seed(self) -> None:
        gt_frames = [[(10.0, 10.0), (20.0, 20.0), (30.0, 30.0)]] * 3
        a = position_hit_chance_matches(gt_frames, [3, 3, 3], 2.5, trials=15, seed=42)
        b = position_hit_chance_matches(gt_frames, [3, 3, 3], 2.5, trials=15, seed=42)
        self.assertEqual(a, b)


class AnnotatorAgreementBaselineTest(unittest.TestCase):
    def test_clustered_annotator_match_fraction_has_unit_chance(self) -> None:
        pts = [
            Point("a1", 20.0, 20.0),
            Point("a2", 21.0, 20.0),
            Point("a3", 20.0, 21.0),
        ]
        seg_a = Segment(
            segment_id="s1", start_frame=1, end_frame=1, stratum="crowd", frames={1: pts}
        )
        seg_b = Segment(
            segment_id="s1", start_frame=1, end_frame=1, stratum="crowd", frames={1: pts}
        )
        report = annotator_agreement(
            _gt([seg_a], frame_rate=1.0),
            _gt([seg_b], frame_rate=1.0),
            match_distance_m=2.5,
            samples=5,
            baseline_trials=10,
            baseline_seed=3,
        )
        pm = report["pooled"]["position_match_baseline"]
        self.assertEqual(pm["status"], "ok")
        self.assertAlmostEqual(pm["threshold_m"], 2.5)
        self.assertEqual(pm["denominator"], 6)
        self.assertAlmostEqual(pm["observed"], 1.0)
        self.assertAlmostEqual(pm["chance_baseline"], 1.0)
        self.assertAlmostEqual(pm["margin_over_baseline"], 0.0)


class TeamSeparationBaselineTest(unittest.TestCase):
    def test_swapped_labels_score_one_with_positive_margin(self) -> None:
        gt = [1, 1, 1, 1, 1, 2, 2, 2, 2, 2]
        pred = [2, 2, 2, 2, 2, 1, 1, 1, 1, 1]
        report = evaluate_team_separation(gt, pred, trials=50, seed=0)
        self.assertEqual(report["status"], "ok")
        self.assertIsNone(report["threshold_m"])
        self.assertEqual(report["denominator"], 10)
        self.assertAlmostEqual(report["observed"], 1.0)
        self.assertGreaterEqual(report["chance_baseline"], 0.5)
        self.assertLess(report["chance_baseline"], 0.75)
        self.assertAlmostEqual(
            report["margin_over_baseline"], 1.0 - report["chance_baseline"], places=12
        )

    def test_two_players_random_best_permutation_near_075(self) -> None:
        # For N=2 with labels [1, 2], random 50/50 guesses give best-permutation accuracy
        # 1.0 with probability 0.5 ([1,2] or [2,1]) and 0.5 with probability 0.5 ([1,1] or [2,2]),
        # so the exact expectation is 0.75.
        report = evaluate_team_separation([1, 2], [1, 2], trials=400, seed=0)
        self.assertAlmostEqual(report["chance_baseline"], 0.75, delta=0.05)

    def test_empty_team_evaluation_is_undefined(self) -> None:
        report = evaluate_team_separation([], [])
        self.assertEqual(report["denominator"], 0)
        self.assertIsNone(report["observed"])
        self.assertIsNone(report["chance_baseline"])
        self.assertIn("undefined", report["status"])


if __name__ == "__main__":
    unittest.main()
