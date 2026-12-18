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
    SPATIAL_BASELINE_METHOD,
    TEAM_BASELINE_METHOD,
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
        # sqrt(2) ~= 1.414m <= 2.5m. Every draw matches all 4 players, so chance_baseline == 1.0
        # and margin_over_baseline == 0.0.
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
            _gt([seg]), tracking, MetricsConfig(), baseline_trials=20, baseline_seed=7
        )

        cb = result["strata"]["corner"]["chance_baseline"]
        self.assertEqual(cb["status"], "ok")
        self.assertEqual(cb["method"], SPATIAL_BASELINE_METHOD)
        self.assertAlmostEqual(cb["threshold_m"], 2.5)
        self.assertEqual(cb["denominator"], 8)
        self.assertAlmostEqual(cb["observed"], 1.0)
        self.assertAlmostEqual(cb["chance_baseline"], 1.0)
        self.assertAlmostEqual(cb["standard_error"], 0.0)
        self.assertAlmostEqual(cb["margin_over_baseline"], 0.0)
        self.assertAlmostEqual(cb["uniform_bbox_baseline"], 1.0)
        self.assertEqual(cb["seed"], 7)
        self.assertEqual(cb["trials"], 20)

        summary = format_summary(result)
        self.assertIn("Pos hit <=2.50m (n=8):", summary)
        self.assertIn("chance 1.0000", summary)
        self.assertIn("margin +0.0000", summary)

    def test_two_tight_clusters_catch_clustering_where_uniform_bbox_fails(self) -> None:
        # Two tight 5m x 5m clusters (11 players at x=10..15, 11 at x=70..75), threshold 2.5m.
        # Uniform-in-bbox spans 65m x 5m so it severely underestimates chance (< 0.15), whereas
        # empirical_gt_pool draws from the players' own two-cluster distribution: even exact-point
        # collisions alone expect 1 - (21/22)^22 ~= 0.641, and with 2.5m radius it is higher still.
        cluster_a = [Point(f"a{i}", 10.0 + (i % 4) * 1.5, 30.0 + (i // 4) * 1.5) for i in range(11)]
        cluster_b = [Point(f"b{i}", 70.0 + (i % 4) * 1.5, 30.0 + (i // 4) * 1.5) for i in range(11)]
        pts = cluster_a + cluster_b
        seg = Segment(
            segment_id="two-clusters",
            start_frame=1,
            end_frame=1,
            stratum="set-piece",
            frames={1: pts},
        )
        result = evaluate(
            _gt([seg]), {1: pts}, MetricsConfig(), baseline_trials=50, baseline_seed=0
        )

        cb = result["strata"]["set-piece"]["chance_baseline"]
        self.assertEqual(cb["denominator"], 22)
        self.assertAlmostEqual(cb["observed"], 1.0)
        self.assertGreater(cb["chance_baseline"], 0.64)
        self.assertLess(cb["uniform_bbox_baseline"], 0.25)
        self.assertLess(cb["margin_over_baseline"], cb["uniform_bbox_margin"])

    def test_occluded_distractor_filter_excludes_ignored_predictions_from_baseline(self) -> None:
        # 1 visible GT at (10, 10) and 1 occluded GT at (80, 50). The only tracker prediction
        # sits on the occluded GT and is filtered out by _ignore_occluded, leaving 0 post-filter
        # predictions -> chance_baseline must be 0.0 (not biased upward by the ignored detection).
        gt_pts = [
            Point("vis", 10.0, 10.0, state="visible"),
            Point("occ", 80.0, 50.0, state="occluded"),
        ]
        pred_pts = [Point("t1", 80.0, 50.0)]
        seg = Segment(
            segment_id="occ", start_frame=1, end_frame=1, stratum="random", frames={1: gt_pts}
        )
        result = evaluate(
            _gt([seg]), {1: pred_pts}, MetricsConfig(), baseline_trials=20, baseline_seed=0
        )
        cb = result["segments"][0]["chance_baseline"]
        self.assertEqual(cb["denominator"], 1)
        self.assertAlmostEqual(cb["observed"], 0.0)
        self.assertAlmostEqual(cb["chance_baseline"], 0.0)

    def test_single_gt_point_degenerate_bbox_and_empty_segment(self) -> None:
        single = Segment(
            segment_id="one",
            start_frame=1,
            end_frame=1,
            stratum="edge",
            frames={1: [Point("p1", 52.5, 34.0)]},
        )
        empty = Segment(
            segment_id="empty",
            start_frame=2,
            end_frame=2,
            stratum="empty",
            frames={2: []},
        )
        result = evaluate(
            _gt([single, empty]),
            {1: [Point("t1", 52.5, 34.0)], 2: []},
            MetricsConfig(),
            baseline_trials=10,
            baseline_seed=5,
        )
        cb_one = result["segments"][0]["chance_baseline"]
        self.assertEqual(cb_one["seed"], 5)
        self.assertAlmostEqual(cb_one["chance_baseline"], 1.0)
        self.assertAlmostEqual(cb_one["uniform_bbox_baseline"], 1.0)

        cb_empty = result["segments"][1]["chance_baseline"]
        self.assertEqual(cb_empty["seed"], 6)
        self.assertEqual(cb_empty["denominator"], 0)
        self.assertIsNone(cb_empty["observed"])
        self.assertIsNone(cb_empty["chance_baseline"])
        self.assertEqual(cb_empty["status"], "undefined: zero denominator")

        # Pooled clip sums both segments: denominator 1 + 0 = 1.
        cb_clip = result["clip"]["chance_baseline"]
        self.assertEqual(cb_clip["denominator"], 1)
        self.assertEqual(cb_clip["seed"], 5)
        self.assertAlmostEqual(cb_clip["chance_baseline"], 1.0)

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
        a = position_hit_chance_matches(gt_frames, [3, 3, 3], 2.5, trials=20, seed=42)
        b = position_hit_chance_matches(gt_frames, [3, 3, 3], 2.5, trials=20, seed=42)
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
        self.assertEqual(pm["method"], SPATIAL_BASELINE_METHOD)
        self.assertAlmostEqual(pm["threshold_m"], 2.5)
        self.assertEqual(pm["denominator"], 6)
        self.assertAlmostEqual(pm["observed"], 1.0)
        self.assertAlmostEqual(pm["chance_baseline"], 1.0)
        self.assertAlmostEqual(pm["margin_over_baseline"], 0.0)


class TeamSeparationBaselineTest(unittest.TestCase):
    def test_swapped_labels_score_one_with_positive_margin(self) -> None:
        gt = [1, 1, 1, 1, 1, 2, 2, 2, 2, 2]
        pred = [2, 2, 2, 2, 2, 1, 1, 1, 1, 1]
        report = evaluate_team_separation(gt, pred, trials=200, seed=0)
        self.assertEqual(report["status"], "ok")
        self.assertEqual(report["method"], TEAM_BASELINE_METHOD)
        self.assertIsNone(report["threshold_m"])
        self.assertEqual(report["denominator"], 10)
        self.assertAlmostEqual(report["observed"], 1.0)
        self.assertGreaterEqual(report["chance_baseline"], 0.5)
        self.assertLess(report["chance_baseline"], 0.75)
        self.assertGreater(report["standard_error"], 0.0)
        self.assertAlmostEqual(
            report["margin_over_baseline"], 1.0 - report["chance_baseline"], places=12
        )

    def test_four_balanced_players_permutation_null_near_two_thirds(self) -> None:
        # For N=4 with [1, 1, 2, 2], C(4,2) = 6 permutations: 2 match perfectly (acc 1.0) and
        # 4 match 2/4 (acc 0.5), so exact expectation is (2*1.0 + 4*0.5)/6 = 2/3 ~= 0.6667.
        report = evaluate_team_separation([1, 1, 2, 2], [1, 1, 2, 2], trials=400, seed=0)
        self.assertAlmostEqual(report["chance_baseline"], 2.0 / 3.0, delta=0.04)

    def test_one_team_only_has_unit_chance_and_zero_margin(self) -> None:
        report = evaluate_team_separation([1, 1, 1, 1], [1, 1, 1, 1], trials=20, seed=0)
        self.assertEqual(report["status"], "ok")
        self.assertAlmostEqual(report["observed"], 1.0)
        self.assertAlmostEqual(report["chance_baseline"], 1.0)
        self.assertAlmostEqual(report["margin_over_baseline"], 0.0)

    def test_empty_team_evaluation_is_undefined(self) -> None:
        report = evaluate_team_separation([], [])
        self.assertEqual(report["denominator"], 0)
        self.assertIsNone(report["observed"])
        self.assertIsNone(report["chance_baseline"])
        self.assertIsNone(report["standard_error"])
        self.assertIn("undefined", report["status"])


if __name__ == "__main__":
    unittest.main()
