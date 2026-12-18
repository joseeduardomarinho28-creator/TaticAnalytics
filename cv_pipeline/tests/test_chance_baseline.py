"""Hand-computed unit tests for chance baselines (TA-186)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import numpy as np

from annotator_agreement import annotator_agreement
from chance_baseline import (
    SPATIAL_BASELINE_METHOD,
    TEAM_BASELINE_METHOD,
    count_distance_matches,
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
    linear_sum_assignment,
)


def _gt(segments: list[Segment], frame_rate: float = 10.0) -> GroundTruth:
    return GroundTruth(clip={"frame_rate": frame_rate}, segments=segments)


class PositionChanceBaselineTest(unittest.TestCase):
    def test_clustered_players_produce_exact_unit_chance_and_zero_margin(self) -> None:
        # Four players inside a 1m x 1m box over 2 frames: max distance between any two points
        # in the box is sqrt(2) ~= 1.414m <= 2.5m. Every leave-one-frame-out draw matches all 4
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
        # Two tight 5m x 5m clusters (11 players at x=10..15, 11 at x=70..75) over 2 frames
        # (shifted by 0.4m in frame 2 so no exact same-coordinate coincidence), threshold 2.5m.
        # Uniform-in-bbox spans ~65m x 5m so it underestimates chance (< 0.25), whereas
        # leave-one-frame-out empirical_gt_pool still draws from the two tight clusters (> 0.64).
        f1 = [Point(f"a{i}", 10.0 + (i % 4) * 1.5, 30.0 + (i // 4) * 1.5) for i in range(11)] + [
            Point(f"b{i}", 70.0 + (i % 4) * 1.5, 30.0 + (i // 4) * 1.5) for i in range(11)
        ]
        f2 = [Point(p.identity, p.x + 0.4, p.y + 0.4) for p in f1]
        seg = Segment(
            segment_id="two-clusters",
            start_frame=1,
            end_frame=2,
            stratum="set-piece",
            frames={1: f1, 2: f2},
        )
        result = evaluate(
            _gt([seg]), {1: f1, 2: f2}, MetricsConfig(), baseline_trials=50, baseline_seed=0
        )

        cb = result["strata"]["set-piece"]["chance_baseline"]
        self.assertEqual(cb["status"], "ok")
        self.assertEqual(cb["denominator"], 44)
        self.assertAlmostEqual(cb["observed"], 1.0)
        self.assertGreater(cb["chance_baseline"], 0.64)
        self.assertLess(cb["uniform_bbox_baseline"], 0.25)
        self.assertLess(cb["margin_over_baseline"], cb["uniform_bbox_margin"])

    def test_corners_moving_across_frames_has_near_zero_chance(self) -> None:
        # Four players near the four pitch corners, shifting by 6m between frames so no point in
        # another frame is within 2.5m of any point in the current frame: leave-one-frame-out
        # chance must be < 0.1 (exact 0.0).
        f1 = [
            Point("p1", 0.0, 0.0),
            Point("p2", 105.0, 0.0),
            Point("p3", 0.0, 68.0),
            Point("p4", 105.0, 68.0),
        ]
        f2 = [
            Point("p1", 6.0, 0.0),
            Point("p2", 99.0, 0.0),
            Point("p3", 6.0, 68.0),
            Point("p4", 99.0, 68.0),
        ]
        f3 = [
            Point("p1", 12.0, 0.0),
            Point("p2", 93.0, 0.0),
            Point("p3", 12.0, 68.0),
            Point("p4", 93.0, 68.0),
        ]
        seg = Segment(
            segment_id="corners",
            start_frame=1,
            end_frame=3,
            stratum="open",
            frames={1: f1, 2: f2, 3: f3},
        )
        result = evaluate(
            _gt([seg]), {1: f1, 2: f2, 3: f3}, MetricsConfig(), baseline_trials=50, baseline_seed=0
        )
        cb = result["strata"]["open"]["chance_baseline"]
        self.assertEqual(cb["status"], "ok")
        self.assertLess(cb["chance_baseline"], 0.1)
        self.assertAlmostEqual(cb["chance_baseline"], 0.0)

    def test_spread_out_22_players_moving_has_low_chance(self) -> None:
        # 22 players spread across a 105m x 68m pitch, moving 4m along x each frame so other-frame
        # positions are outside the 2.5m threshold.
        base = [Point(f"p{i}", 5.0 + (i % 6) * 16.0, 8.0 + (i // 6) * 16.0) for i in range(22)]
        f1 = base
        f2 = [Point(p.identity, p.x + 4.0, p.y) for p in base]
        f3 = [Point(p.identity, p.x + 8.0, p.y) for p in base]
        seg = Segment(
            segment_id="spread22",
            start_frame=1,
            end_frame=3,
            stratum="open",
            frames={1: f1, 2: f2, 3: f3},
        )
        result = evaluate(
            _gt([seg]), {1: f1, 2: f2, 3: f3}, MetricsConfig(), baseline_trials=50, baseline_seed=0
        )
        cb = result["strata"]["open"]["chance_baseline"]
        self.assertEqual(cb["status"], "ok")
        self.assertLess(cb["chance_baseline"], 0.1)

    def test_single_frame_segment_reports_undefined_single_frame_pool(self) -> None:
        # A single-frame segment has no other frames for leave-one-frame-out, so empirical_gt_pool
        # must report undefined rather than leaking the frame's own GT points.
        pts = [Point(f"p{i}", 5.0 + (i % 6) * 16.0, 8.0 + (i // 6) * 16.0) for i in range(22)]
        seg = Segment(
            segment_id="one-frame", start_frame=1, end_frame=1, stratum="open", frames={1: pts}
        )
        result = evaluate(
            _gt([seg]), {1: pts}, MetricsConfig(), baseline_trials=20, baseline_seed=0
        )
        cb = result["strata"]["open"]["chance_baseline"]
        self.assertEqual(cb["status"], "undefined: single-frame pool")
        self.assertEqual(cb["denominator"], 22)
        self.assertAlmostEqual(cb["observed"], 1.0)
        self.assertIsNone(cb["chance_baseline"])
        self.assertIsNone(cb["standard_error"])
        self.assertIsNone(cb["margin_over_baseline"])
        self.assertIsNotNone(cb["uniform_bbox_baseline"])
        self.assertLess(cb["uniform_bbox_baseline"], 0.2)

    def test_occluded_distractor_filter_excludes_ignored_predictions_from_baseline(self) -> None:
        # 1 visible GT at (10, 10) and 1 occluded GT at (80, 50) across 2 frames. The only tracker
        # prediction sits on the occluded GT and is filtered out by _ignore_occluded, leaving 0
        # post-filter predictions -> chance_baseline must be 0.0.
        gt_pts = [
            Point("vis", 10.0, 10.0, state="visible"),
            Point("occ", 80.0, 50.0, state="occluded"),
        ]
        pred_pts = [Point("t1", 80.0, 50.0)]
        seg = Segment(
            segment_id="occ",
            start_frame=1,
            end_frame=2,
            stratum="random",
            frames={1: gt_pts, 2: gt_pts},
        )
        result = evaluate(
            _gt([seg]),
            {1: pred_pts, 2: pred_pts},
            MetricsConfig(),
            baseline_trials=20,
            baseline_seed=0,
        )
        cb = result["segments"][0]["chance_baseline"]
        self.assertEqual(cb["status"], "ok")
        self.assertEqual(cb["denominator"], 2)
        self.assertAlmostEqual(cb["observed"], 0.0)
        self.assertAlmostEqual(cb["chance_baseline"], 0.0)

    def test_single_gt_point_degenerate_bbox_and_empty_segment(self) -> None:
        p = [Point("p1", 52.5, 34.0)]
        single = Segment(
            segment_id="one",
            start_frame=1,
            end_frame=2,
            stratum="edge",
            frames={1: p, 2: p},
        )
        empty = Segment(
            segment_id="empty",
            start_frame=3,
            end_frame=3,
            stratum="empty",
            frames={3: []},
        )
        result = evaluate(
            _gt([single, empty]),
            {1: p, 2: p, 3: []},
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

        # Pooled clip sums both segments: denominator 2 + 0 = 2.
        cb_clip = result["clip"]["chance_baseline"]
        self.assertEqual(cb_clip["denominator"], 2)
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

    def test_fast_path_matches_plain_hungarian_over_random_cases(self) -> None:
        rng = np.random.default_rng(0)
        for _ in range(300):
            n_gt = int(rng.integers(0, 6))
            n_pred = int(rng.integers(0, 6))
            gt_xy = rng.uniform(0.0, 10.0, size=(n_gt, 2))
            pred_xy = rng.uniform(0.0, 10.0, size=(n_pred, 2))
            threshold = float(rng.uniform(0.5, 5.0))

            fast = count_distance_matches(
                gt_xy, pred_xy, threshold, assign_fn=linear_sum_assignment
            )
            if n_gt == 0 or n_pred == 0:
                plain = 0
            else:
                delta = gt_xy[:, None, :] - pred_xy[None, :, :]
                dist = np.hypot(delta[..., 0], delta[..., 1])
                rows, cols = linear_sum_assignment(np.where(dist <= threshold, dist, 1e6))
                plain = int(np.sum(dist[rows, cols] <= threshold))
            self.assertEqual(fast, plain)

    def test_mixed_multi_and_single_frame_segments_pool_defined_segments_with_note(self) -> None:
        pts_cluster = [Point("p1", 50.0, 30.0), Point("p2", 51.0, 30.0)]
        multi = Segment(
            segment_id="multi",
            start_frame=1,
            end_frame=2,
            stratum="mixed",
            frames={1: pts_cluster, 2: pts_cluster},
        )
        single = Segment(
            segment_id="single",
            start_frame=3,
            end_frame=3,
            stratum="mixed",
            frames={3: pts_cluster},
        )
        tracking = {1: pts_cluster, 2: pts_cluster, 3: pts_cluster}
        result = evaluate(
            _gt([multi, single]), tracking, MetricsConfig(), baseline_trials=20, baseline_seed=0
        )
        self.assertEqual(
            result["segments"][1]["chance_baseline"]["status"], "undefined: single-frame pool"
        )
        for agg in (
            result["strata"]["mixed"]["chance_baseline"],
            result["clip"]["chance_baseline"],
        ):
            self.assertEqual(agg["status"], "ok")
            self.assertEqual(agg["denominator"], 4)
            self.assertAlmostEqual(agg["chance_baseline"], 1.0)
            self.assertEqual(agg["excluded_single_frame_segments"], 1)
            self.assertIn("1 single-frame segment", agg["note"])

        agr = annotator_agreement(
            _gt([multi, single], frame_rate=1.0),
            _gt([multi, single], frame_rate=1.0),
            match_distance_m=2.5,
            samples=5,
            baseline_trials=20,
            baseline_seed=0,
        )
        for agg in (
            agr["strata"]["mixed"]["position_match_baseline"],
            agr["pooled"]["position_match_baseline"],
        ):
            self.assertEqual(agg["status"], "ok")
            self.assertEqual(agg["denominator"], 8)
            self.assertAlmostEqual(agg["chance_baseline"], 1.0)
            self.assertEqual(agg["excluded_single_frame_segments"], 1)
            self.assertIn("1 single-frame segment", agg["note"])


class AnnotatorAgreementBaselineTest(unittest.TestCase):
    def test_clustered_annotator_match_fraction_has_unit_chance(self) -> None:
        pts = [
            Point("a1", 20.0, 20.0),
            Point("a2", 21.0, 20.0),
            Point("a3", 20.0, 21.0),
        ]
        seg_a = Segment(
            segment_id="s1", start_frame=1, end_frame=2, stratum="crowd", frames={1: pts, 2: pts}
        )
        seg_b = Segment(
            segment_id="s1", start_frame=1, end_frame=2, stratum="crowd", frames={1: pts, 2: pts}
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
        self.assertEqual(pm["denominator"], 12)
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
