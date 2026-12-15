import contextlib
import io
import itertools
import json
import random
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

import identity_metrics as im
from identity_metrics import (
    GroundTruth,
    IdentityMetricsError,
    MetricsConfig,
    Point,
    Segment,
    evaluate,
    linear_sum_assignment,
    parse_ground_truth,
    tracking_from_payload,
)

# Players stand 20 m apart on the y axis, so a 5 m tolerance never confuses two of them.
PLAYERS = {"A": 10.0, "B": 30.0, "C": 50.0}


def gt_segment(names, frames=100, start=1, segment_id="s1"):
    """Players walking along x at 0.1 m per frame."""
    data = {
        f: [Point(n, 20.0 + 0.1 * f, PLAYERS[n]) for n in names]
        for f in range(start, start + frames)
    }
    return Segment(segment_id, start, start + frames - 1, data)


def follow(name, ids, offset=(0.0, 0.0)):
    """Tracker points for player ``name``; ``ids`` maps frame -> tracker ID (missing = lost)."""
    return {
        f: Point(str(i), 20.0 + 0.1 * f + offset[0], PLAYERS[name] + offset[1])
        for f, i in ids.items()
    }


def tracking(*parts):
    merged = {}
    for part in parts:
        for frame, point in part.items():
            merged.setdefault(frame, []).append(point)
    return merged


def run(names, parts, frames=100, **config):
    cfg = MetricsConfig(min_frames=config.pop("min_frames", 1), **config)
    ground_truth = GroundTruth([gt_segment(names, frames)])
    return evaluate(ground_truth, tracking(*parts), cfg)


def steady(name, ident, frames=100):
    return follow(name, {f: ident for f in range(1, frames + 1)})


class AssignmentTest(unittest.TestCase):
    def test_matches_brute_force(self):
        rng = random.Random(3)
        for _ in range(60):
            n, m = rng.randint(1, 5), rng.randint(1, 5)
            cost = np.array([[rng.random() * 10 for _ in range(m)] for _ in range(n)])
            rows, cols = linear_sum_assignment(cost)
            size = min(n, m)
            self.assertEqual(len(rows), size)
            if n <= m:
                best = min(
                    sum(cost[i, c] for i, c in enumerate(perm))
                    for perm in itertools.permutations(range(m), n)
                )
            else:
                best = min(
                    sum(cost[r, j] for j, r in enumerate(perm))
                    for perm in itertools.permutations(range(n), m)
                )
            self.assertAlmostEqual(cost[rows, cols].sum(), best)

    def test_empty(self):
        rows, cols = linear_sum_assignment(np.zeros((0, 3)))
        self.assertEqual((len(rows), len(cols)), (0, 0))

    def test_rejects_non_finite(self):
        with self.assertRaises(ValueError):
            linear_sum_assignment(np.array([[1.0, np.inf]]))


class MetricsTest(unittest.TestCase):
    def test_perfect_tracking(self):
        result = run("AB", [steady("A", 1), steady("B", 2)])
        clip = result["clip"]
        self.assertAlmostEqual(clip["HOTA"]["HOTA"], 1.0)
        self.assertAlmostEqual(clip["HOTA"]["DetA"], 1.0)
        self.assertAlmostEqual(clip["HOTA"]["AssA"], 1.0)
        self.assertAlmostEqual(clip["Identity"]["IDF1"], 1.0)
        counts = clip["CLEAR"]
        self.assertEqual(
            (counts["IDSW"], counts["Frag"], counts["id_transfers"], counts["false_merge_ids"]),
            (0, 0, 0, 0),
        )
        self.assertEqual((counts["FN"], counts["FP"], counts["TP"]), (0, 0, 200))
        self.assertAlmostEqual(counts["MOTA"], 1.0)

    def test_fragmented_id(self):
        # Player A is followed by ID 1 and then by ID 9; hand computation: IDTP 150, IDFN 50,
        # IDFP 50, IDF1 0.75; AssA (50 * 0.5 + 50 * 0.5 + 100 * 1) / 200 = 0.75.
        first = follow("A", {f: 1 for f in range(1, 51)})
        second = follow("A", {f: 9 for f in range(51, 101)})
        result = run("AB", [first, second, steady("B", 2)])
        clip = result["clip"]
        self.assertEqual(clip["CLEAR"]["IDSW"], 1)
        self.assertEqual(clip["CLEAR"]["extra_ids"], 1)
        self.assertEqual(clip["CLEAR"]["id_transfers"], 0)
        self.assertEqual(clip["CLEAR"]["false_merge_ids"], 0)
        self.assertEqual(clip["CLEAR"]["Frag"], 0)
        self.assertEqual(
            (clip["Identity"]["IDTP"], clip["Identity"]["IDFN"], clip["Identity"]["IDFP"]),
            (150, 50, 50),
        )
        self.assertAlmostEqual(clip["Identity"]["IDF1"], 0.75)
        self.assertAlmostEqual(clip["HOTA"]["DetA"], 1.0)
        self.assertAlmostEqual(clip["HOTA"]["AssA"], 0.75)
        # AssRe divides by the ground-truth length, AssPr by the predicted ID length:
        # (50 * 0.5 + 50 * 0.5 + 100) / 200 and (50 * 1 + 50 * 1 + 100) / 200.
        self.assertAlmostEqual(clip["HOTA"]["AssRe"], 0.75)
        self.assertAlmostEqual(clip["HOTA"]["AssPr"], 1.0)
        self.assertAlmostEqual(clip["HOTA"]["HOTA"], 0.75**0.5)

    def test_gap_counts_fragmentation_not_id_switch(self):
        ids = {f: 1 for f in range(1, 101) if not 41 <= f <= 50}
        result = run("A", [follow("A", ids)])
        counts = result["clip"]["CLEAR"]
        self.assertEqual((counts["IDSW"], counts["Frag"], counts["FN"]), (0, 1, 10))
        self.assertEqual(counts["id_transfers"], 0)

    def test_ground_truth_gap_is_not_a_tracker_fragment(self):
        # The annotation has no A in frames 41-50 (for example, hidden), the tracker keeps ID 1.
        segment = gt_segment("A")
        for frame in range(41, 51):
            segment.frames[frame] = []
        result = evaluate(
            GroundTruth([segment]), tracking(steady("A", 1)), MetricsConfig(min_frames=1)
        )
        counts = result["clip"]["CLEAR"]
        self.assertEqual((counts["Frag"], counts["IDSW"], counts["FP"]), (0, 0, 10))

    def test_swapped_ids_are_transfers(self):
        # At frame 51 the IDs of A and B are exchanged. Hand computation: IDF1 0.5.
        a = {f: (1 if f <= 50 else 2) for f in range(1, 101)}
        b = {f: (2 if f <= 50 else 1) for f in range(1, 101)}
        result = run("AB", [follow("A", a), follow("B", b)])
        clip = result["clip"]
        self.assertEqual(clip["CLEAR"]["IDSW"], 2)
        self.assertEqual(clip["CLEAR"]["id_transfers"], 2)
        self.assertEqual(clip["CLEAR"]["false_merge_ids"], 2)
        self.assertEqual(clip["CLEAR"]["extra_ids"], 2)
        self.assertAlmostEqual(clip["Identity"]["IDF1"], 0.5)
        merges = result["segments"][0]["false_merges"]
        self.assertEqual(sorted(m["tracker_id"] for m in merges), ["1", "2"])
        self.assertEqual(sorted(merges[0]["gt_ids"]), ["A", "B"])

    def test_false_merge_is_invisible_to_idsw(self):
        # ID 1 follows A, then jumps to B, who was untracked before. IDSW is 0, but the ID
        # moved to another person, which the transfer count and the merge count must show.
        a = follow("A", {f: 1 for f in range(1, 51)})
        b = follow("B", {f: 1 for f in range(51, 101)})
        result = run("AB", [a, b])
        counts = result["clip"]["CLEAR"]
        self.assertEqual(counts["IDSW"], 0)
        self.assertEqual(counts["id_transfers"], 1)
        self.assertEqual(counts["false_merge_ids"], 1)
        self.assertEqual(counts["extra_ids"], 0)
        merge = result["segments"][0]["false_merges"][0]
        self.assertEqual((merge["tracker_id"], sorted(merge["gt_ids"])), ("1", ["A", "B"]))

    def test_two_players_in_one_id(self):
        # One ID covers A and B in turns while they share the frames: the two merges show up.
        a = follow("A", {f: 1 for f in range(1, 101) if f % 2})
        b = follow("B", {f: 1 for f in range(1, 101) if not f % 2})
        counts = run("AB", [a, b])["clip"]["CLEAR"]
        self.assertEqual(counts["false_merge_ids"], 1)
        self.assertGreaterEqual(counts["id_transfers"], 90)

    def test_min_frames_threshold_is_inclusive(self):
        # ID 2 follows B in frames 1-95 and A in the last frames; B continues as ID 3.
        def case(frames_on_a):
            first = 101 - frames_on_a
            a = follow("A", {f: 1 if f < first else 2 for f in range(1, 101)})
            b = follow("B", {f: 2 if f < first else 3 for f in range(1, 101)})
            return run("AB", [a, b], min_frames=5)["clip"]["CLEAR"]

        self.assertEqual(case(4)["false_merge_ids"], 0)
        self.assertEqual(case(5)["false_merge_ids"], 1)  # exactly min_frames counts
        self.assertEqual(case(5)["extra_ids"], 2)

    def test_false_positives_and_misses(self):
        # 20 frames of a spurious track and 10 frames where B is lost.
        parts = [
            steady("A", 1),
            follow("B", {f: 2 for f in range(1, 101) if not 11 <= f <= 20}),
            {f: Point("77", 90.0, 60.0) for f in range(31, 51)},
        ]
        clip = run("AB", parts)["clip"]
        self.assertEqual(
            (clip["CLEAR"]["TP"], clip["CLEAR"]["FN"], clip["CLEAR"]["FP"]), (190, 10, 20)
        )
        self.assertAlmostEqual(clip["HOTA"]["DetA"], 190 / 220)
        self.assertAlmostEqual(clip["HOTA"]["DetRe"], 190 / 200)
        self.assertAlmostEqual(clip["HOTA"]["DetPr"], 190 / 210)
        self.assertAlmostEqual(clip["CLEAR"]["MOTA"], (190 - 20) / 200)
        self.assertEqual(clip["CLEAR"]["IDSW"], 0)
        self.assertAlmostEqual(clip["Identity"]["IDP"], 190 / 210)
        self.assertAlmostEqual(clip["Identity"]["IDR"], 190 / 200)

    def test_empty_tracking_and_empty_ground_truth(self):
        clip = run("A", [])["clip"]
        self.assertEqual(clip["HOTA"]["HOTA"], 0.0)
        self.assertEqual(clip["CLEAR"]["FN"], 100)
        self.assertEqual(clip["Identity"]["IDF1"], 0.0)
        clip = run([], [steady("A", 1)])["clip"]
        self.assertEqual(clip["CLEAR"]["FP"], 100)
        self.assertEqual(clip["HOTA"]["DetA"], 0.0)

    def test_distance_similarity_across_alphas(self):
        # A 1 m offset with 5 m tolerance gives similarity 0.8: matched for alpha up to 0.80.
        result = run("A", [follow("A", {f: 1 for f in range(1, 101)}, offset=(0.0, 1.0))])
        hota = result["clip"]["HOTA"]
        self.assertEqual(hota["alphas"][0], 0.05)
        self.assertEqual(sum(1 for v in hota["by_alpha"]["DetA"] if v == 1.0), 16)
        self.assertAlmostEqual(hota["HOTA"], 16 / 19)
        self.assertAlmostEqual(
            hota["LocA"], (16 * 0.8 + 3 * 1.0) / 19, places=6
        )  # empty alphas -> 1
        self.assertAlmostEqual(result["clip"]["Identity"]["IDF1"], 1.0)

    def test_far_offset_is_not_a_match(self):
        # 2.6 m is past id_similarity 0.5 (2.5 m): no identity match, but HOTA still sees alphas.
        result = run("A", [follow("A", {f: 1 for f in range(1, 101)}, offset=(0.0, 2.6))])
        self.assertEqual(result["clip"]["Identity"]["IDTP"], 0)
        self.assertEqual(result["clip"]["CLEAR"]["TP"], 0)
        self.assertGreater(result["clip"]["HOTA"]["HOTA"], 0.0)

    def test_iou_similarity(self):
        box = (0.0, 0.0, 10.0, 10.0)
        gt = [Point("A", math_nan(), math_nan(), box)]
        shifted = [Point("1", 0.0, 0.0, (5.0, 0.0, 15.0, 10.0))]  # IoU 1/3
        segment = Segment("s", 1, 1, {1: gt})
        result = evaluate(
            GroundTruth([segment]), {1: shifted}, MetricsConfig(similarity="iou", id_similarity=0.3)
        )
        self.assertEqual(result["clip"]["CLEAR"]["TP"], 1)
        hota = result["clip"]["HOTA"]["by_alpha"]["DetA"]
        self.assertEqual(sum(1 for v in hota if v == 1.0), 6)  # alpha 0.05 .. 0.30
        with self.assertRaises(IdentityMetricsError):
            evaluate(
                GroundTruth([segment]), {1: [Point("1", 0.0, 0.0)]}, MetricsConfig(similarity="iou")
            )

    def test_segments_are_scored_only_inside_and_pooled(self):
        seg1 = gt_segment("A", 40, start=1, segment_id="s1")
        seg2 = gt_segment("A", 40, start=201, segment_id="s2")
        # ID 1 in the first segment, ID 2 in the second; a decoy outside any segment is ignored.
        pred = tracking(
            follow("A", {f: 1 for f in range(1, 41)}),
            follow("A", {f: 2 for f in range(201, 241)}),
            {f: Point("5", 90.0, 60.0) for f in range(100, 150)},
        )
        result = evaluate(GroundTruth([seg1, seg2]), pred, MetricsConfig(min_frames=1))
        self.assertEqual([s["segment_id"] for s in result["segments"]], ["s1", "s2"])
        for segment in result["segments"]:
            self.assertAlmostEqual(segment["HOTA"]["HOTA"], 1.0)
        clip = result["clip"]
        self.assertEqual((clip["frames"], clip["gt_detections"]), (80, 80))
        self.assertEqual(clip["CLEAR"]["FP"], 0)
        self.assertAlmostEqual(clip["HOTA"]["HOTA"], 1.0)
        self.assertEqual(clip["CLEAR"]["IDSW"], 0)  # identities are local to a segment


def math_nan():
    return float("nan")


class UncertaintyTest(unittest.TestCase):
    def two_segments(self):
        """Segment s0 is tracked perfectly, segment s1 has no prediction at all."""
        s0 = gt_segment("A", 40, start=1, segment_id="s0")
        s1 = gt_segment("A", 40, start=101, segment_id="s1")
        return GroundTruth([s0, s1]), tracking(follow("A", {f: 1 for f in range(1, 41)}))

    def test_bootstrap_known_percentiles(self):
        # Pooled IDF1 is 1 for {s0, s0}, 2/3 for {s0, s1} and 0 for {s1, s1}, with
        # probabilities 1/4, 1/2 and 1/4: the 2.5% and 97.5% percentiles are exactly 0 and 1.
        truth, pred = self.two_segments()
        result = im.bootstrap_intervals(truth, pred, MetricsConfig(), samples=2000, seed=1)
        stratum = result["strata"][im.DEFAULT_STRATUM]
        self.assertEqual(stratum["intervals"]["IDF1"], [0.0, 1.0])
        self.assertEqual((stratum["segments"], stratum["distinct_resamples"]), (2, 3))
        self.assertEqual((result["seed"], result["samples"]), (1, 2000))
        again = im.bootstrap_intervals(truth, pred, MetricsConfig(), samples=2000, seed=1)
        self.assertEqual(result, again)

    def test_percentile_interval_helper(self):
        low, high = im.percentile_interval(list(range(101)), 0.9)
        self.assertAlmostEqual(low, 5.0)
        self.assertAlmostEqual(high, 95.0)

    def test_bootstrap_warns_for_few_segments(self):
        truth, pred = self.two_segments()
        stratum = im.bootstrap_intervals(truth, pred, samples=20)["strata"][im.DEFAULT_STRATUM]
        self.assertIn("descriptive", stratum["warnings"][0])
        single = GroundTruth([gt_segment("A", 40)])
        stratum = im.bootstrap_intervals(single, tracking(steady("A", 1, 40)), samples=20)[
            "strata"
        ][im.DEFAULT_STRATUM]
        self.assertEqual(stratum["distinct_resamples"], 1)
        self.assertIn("zero width", stratum["warnings"][0])
        low, high = stratum["intervals"]["HOTA"]
        self.assertEqual(low, high)
        many = GroundTruth(
            [gt_segment("A", 5, start=1 + 10 * k, segment_id=f"s{k}") for k in range(5)]
        )
        stratum = im.bootstrap_intervals(many, {}, samples=5)["strata"][im.DEFAULT_STRATUM]
        self.assertEqual((stratum["warnings"], stratum["distinct_resamples"]), ([], 126))

    def test_bootstrap_validates_arguments(self):
        truth, pred = self.two_segments()
        for kwargs in ({"samples": 0}, {"samples": True}, {"level": 1.0}, {"level": 0}):
            with self.subTest(kwargs=kwargs), self.assertRaises(IdentityMetricsError):
                im.bootstrap_intervals(truth, pred, **kwargs)

    def test_bootstrap_is_separate_per_stratum(self):
        good = gt_segment("A", 40, start=1, segment_id="good")
        bad = gt_segment("A", 40, start=101, segment_id="bad")
        truth = GroundTruth(
            [
                Segment(good.segment_id, 1, 40, good.frames, "random"),
                Segment(bad.segment_id, 101, 140, bad.frames, "hard"),
            ]
        )
        pred = tracking(follow("A", {f: 1 for f in range(1, 41)}))
        result = im.bootstrap_intervals(truth, pred, samples=30)
        self.assertEqual(sorted(result["strata"]), ["hard", "random"])
        self.assertEqual(result["strata"]["random"]["intervals"]["IDF1"], [1.0, 1.0])
        self.assertEqual(result["strata"]["hard"]["intervals"]["IDF1"], [0.0, 0.0])

    def test_paired_difference(self):
        # tracking a is perfect on both segments, b misses s1: a - b is 0, 1/3 or 1 in IDF1.
        truth, perfect = self.two_segments()
        both = tracking(
            follow("A", {f: 1 for f in range(1, 41)}), follow("A", {f: 1 for f in range(101, 141)})
        )
        result = im.bootstrap_difference(truth, both, perfect, samples=2000, seed=3)
        interval = result["strata"][im.DEFAULT_STRATUM]["intervals"]["IDF1"]
        self.assertEqual(interval, [0.0, 1.0])

    def test_bootstrap_of_a_tracking_does_not_change_the_estimate(self):
        truth, pred = self.two_segments()
        before = evaluate(truth, pred)
        im.bootstrap_intervals(truth, pred, samples=5)
        self.assertEqual(before, evaluate(truth, pred))

    def test_annotators_can_be_compared_as_ground_truth_against_tracking(self):
        first = GroundTruth([gt_segment("AB", 30)])
        second = GroundTruth([gt_segment("AB", 30)])
        for frame in range(16, 31):  # the second annotator swaps A and B halfway
            a, b = second.segments[0].frames[frame]
            second.segments[0].frames[frame] = [
                Point("B", a.x, a.y),
                Point("A", b.x, b.y),
            ]
        result = evaluate(first, im.tracking_from_ground_truth(second), MetricsConfig(min_frames=1))
        self.assertAlmostEqual(result["clip"]["Identity"]["IDF1"], 0.5)
        self.assertEqual(result["clip"]["CLEAR"]["id_transfers"], 2)


class CoverageTest(unittest.TestCase):
    def doc(self, segments):
        return {"format": "tatic-identity-gt", "version": 1, "segments": segments}

    def segment(self, name, start, end, stratum=None, frames=None, entity=None):
        entity = entity or {"gt_id": "A", "x": 1.0, "y": 2.0}
        frames = range(start, end + 1) if frames is None else frames
        raw = {
            "segment_id": name,
            "start_frame": start,
            "end_frame": end,
            "frames": [{"frame_id": f, "entities": [dict(entity)]} for f in frames],
        }
        if stratum:
            raw["stratum"] = stratum
        return raw

    def test_every_frame_of_a_segment_must_be_listed(self):
        with self.assertRaisesRegex(IdentityMetricsError, "not annotated"):
            parse_ground_truth(self.doc([self.segment("s", 1, 300, frames=[1])]))

    def test_overlapping_segments_are_rejected(self):
        payload = self.doc([self.segment("a", 1, 50), self.segment("b", 50, 80)])
        with self.assertRaisesRegex(IdentityMetricsError, "overlap"):
            parse_ground_truth(payload)
        adjacent = self.doc([self.segment("a", 1, 50), self.segment("b", 51, 80)])
        self.assertEqual(len(parse_ground_truth(adjacent).segments), 2)

    def test_stratum_is_kept_and_defaults(self):
        truth = parse_ground_truth(
            self.doc([self.segment("a", 1, 3, "random"), self.segment("b", 11, 13)])
        )
        self.assertEqual([s.stratum for s in truth.segments], ["random", im.DEFAULT_STRATUM])
        bad = self.doc([self.segment("a", 1, 3, "")])
        bad["segments"][0]["stratum"] = ""
        with self.assertRaises(IdentityMetricsError):
            parse_ground_truth(bad)

    def test_prediction_in_a_frame_that_is_not_annotated_is_not_a_false_positive(self):
        segment = gt_segment("A", 40)  # frames 1-40
        pred = tracking(steady("A", 1, 100), {f: Point("9", 90.0, 60.0) for f in range(41, 101)})
        counts = evaluate(GroundTruth([segment]), pred, MetricsConfig())["clip"]["CLEAR"]
        self.assertEqual((counts["TP"], counts["FP"], counts["FN"]), (40, 0, 0))

    def test_annotated_empty_frame_makes_predictions_false_positives(self):
        segment = gt_segment("A", 40)
        segment.frames[40] = []
        counts = evaluate(GroundTruth([segment]), tracking(steady("A", 1, 40)), MetricsConfig())
        self.assertEqual(counts["clip"]["CLEAR"]["FP"], 1)

    def occluded_case(self, follows_during_occlusion):
        segment = gt_segment("AB", 100)
        for frame in range(41, 61):
            segment.frames[frame] = [
                Point(p.identity, p.x, p.y, None, "occluded" if p.identity == "B" else "visible")
                for p in segment.frames[frame]
            ]
        window = range(1, 101) if follows_during_occlusion else [*range(1, 41), *range(61, 101)]
        parts = [steady("A", 1), follow("B", {f: 2 for f in window})]
        return evaluate(GroundTruth([segment]), tracking(*parts), MetricsConfig(min_frames=1))

    def test_occluded_person_is_neither_missed_nor_a_false_positive(self):
        for follows in (True, False):
            with self.subTest(follows=follows):
                result = self.occluded_case(follows)
                counts = result["clip"]["CLEAR"]
                self.assertEqual((counts["TP"], counts["FP"], counts["FN"]), (180, 0, 0))
                self.assertEqual(counts["IDSW"], 0)
                self.assertAlmostEqual(result["clip"]["Identity"]["IDF1"], 1.0)
                self.assertEqual(
                    result["segments"][0]["ignored_tracker_detections"], 20 if follows else 0
                )

    def test_occluded_does_not_hide_a_prediction_that_fits_a_visible_person_better(self):
        # B is occluded at the position of prediction 2, but prediction 1 is on visible A.
        gt = {1: [Point("A", 0.0, 0.0), Point("B", 1.0, 0.0, None, "occluded")]}
        pred = {1: [Point("1", 0.0, 0.0), Point("2", 1.0, 0.0), Point("3", 50.0, 50.0)]}
        result = evaluate(GroundTruth([Segment("s", 1, 1, gt)]), pred, MetricsConfig())
        counts = result["clip"]["CLEAR"]
        self.assertEqual((counts["TP"], counts["FP"], counts["FN"]), (1, 1, 0))

    def test_invalid_entity_state(self):
        payload = self.doc(
            [self.segment("a", 1, 2, entity={"gt_id": "A", "x": 1, "y": 1, "state": "gone"})]
        )
        with self.assertRaises(IdentityMetricsError):
            parse_ground_truth(payload)


class GapSemanticsTest(unittest.TestCase):
    def evaluate_points(self, gt, pred, frames):
        cfg = MetricsConfig(min_frames=1)
        return im.evaluate_sequence(frames, gt, pred, cfg)["_clear"]

    def test_long_loss_without_any_prediction_is_a_fragmentation(self):
        # TrackEval 1.3.0 gives Frag 0 here (it skips frames with no prediction).
        gt = {f: [Point("a", 0.0, 0.0)] for f in range(40)}
        pred = {f: [Point("x", 0.0, 0.0)] for f in (*range(0, 1), *range(39, 40))}
        clear = self.evaluate_points(gt, pred, range(40))
        self.assertEqual((clear["Frag"], clear["IDSW"], clear["CLR_FN"]), (1, 0, 38))

    def test_interruption_with_the_person_absent_from_the_annotation_afterwards(self):
        # matched, annotated but unmatched, absent from the annotation, matched again.
        gt = {0: [Point("a", 0.0, 0.0)], 1: [Point("a", 0.0, 0.0)], 3: [Point("a", 0.0, 0.0)]}
        pred = {0: [Point("x", 0.0, 0.0)], 3: [Point("x", 0.0, 0.0)]}
        self.assertEqual(self.evaluate_points(gt, pred, range(4))["Frag"], 1)

    def test_annotation_gap_is_not_a_fragmentation(self):
        # TrackEval 1.3.0 counts 1 here: it also treats an annotation gap as an interruption.
        gt = {0: [Point("a", 0.0, 0.0)], 9: [Point("b", 0.0, 0.0)], 19: [Point("a", 0.0, 0.0)]}
        pred = {f: [Point("x", 0.0, 0.0)] for f in (0, 9, 19)}
        clear = self.evaluate_points(gt, pred, range(20))
        self.assertEqual(clear["Frag"], 0)
        self.assertEqual((clear["IDSW"], clear["id_transfers"]), (0, 2))  # x: a -> b -> a

    def test_continuity_survives_a_frame_without_predictions(self):
        # Two people at the same place. In frame 0 only prediction y exists and goes to a (the
        # first by ID). After an empty frame, x and y both appear: y must stay with a. Ties
        # alone would give a to x. (TrackEval 1.3.0 also keeps the pairing across the empty frame.)
        gt = {f: [Point("a", 0.0, 0.0), Point("b", 0.0, 0.0)] for f in range(3)}
        pred = {
            0: [Point("y", 0.0, 0.0)],
            2: [Point("y", 0.0, 0.0), Point("x", 0.0, 0.0)],
        }
        clear = self.evaluate_points(gt, pred, range(3))
        self.assertEqual((clear["IDSW"], clear["id_transfers"]), (0, 0))
        self.assertEqual(clear["Frag"], 1)  # a was annotated but unmatched in frame 1

    def test_matching_prefers_the_previous_pairs_over_a_slightly_better_swap(self):
        a, b = (0.0, 0.0), (2.0, 0.0)
        gt = {f: [Point("A", *a), Point("B", *b)] for f in (1, 2)}
        pred = {
            1: [Point("1", *a), Point("2", *b)],
            # Without the preference, 1 -> B and 2 -> A has the larger total similarity.
            2: [Point("1", 1.1, 0.0), Point("2", 0.2, 0.0)],
        }
        clear = self.evaluate_points(gt, pred, [1, 2])
        self.assertEqual((clear["IDSW"], clear["id_transfers"], clear["CLR_TP"]), (0, 0, 4))

    def test_identity_threshold_is_inclusive(self):
        # 2.5 m with a 5 m tolerance is exactly similarity 0.5.
        result = run("A", [follow("A", {f: 1 for f in range(1, 101)}, offset=(0.0, 2.5))])
        self.assertEqual(result["clip"]["Identity"]["IDTP"], 100)
        self.assertEqual(result["clip"]["CLEAR"]["TP"], 100)


class OrderIndependenceTest(unittest.TestCase):
    def scenario(self):
        # Coincident people and predictions, so that many assignments tie.
        gt, pred = {}, {}
        for f in range(1, 31):
            gt[f] = [Point(n, 0.0, 0.0) for n in ("a", "b", "c")]
            if f % 7 == 0:
                continue
            ids = ("x", "y", "z") if f < 15 else ("z", "y", "x")
            pred[f] = [Point(i, 0.0, 0.0) for i in ids] + [Point("w", 1.0, 0.0)]
        return gt, pred

    def test_results_do_not_depend_on_entity_order(self):
        gt, pred = self.scenario()
        truth = lambda frames: GroundTruth([Segment("s", 1, 30, frames)])  # noqa: E731
        reference = evaluate(truth(gt), pred, MetricsConfig(min_frames=1))
        rng = random.Random(5)
        for _ in range(8):
            gt2 = {f: rng.sample(v, len(v)) for f, v in gt.items()}
            pred2 = {f: rng.sample(v, len(v)) for f, v in pred.items()}
            self.assertEqual(evaluate(truth(gt2), pred2, MetricsConfig(min_frames=1)), reference)

    def test_reordered_frames_mapping_gives_the_same_result(self):
        gt, pred = self.scenario()
        truth = GroundTruth([Segment("s", 1, 30, dict(reversed(list(gt.items()))))])
        reference = evaluate(GroundTruth([Segment("s", 1, 30, gt)]), pred, MetricsConfig())
        self.assertEqual(
            evaluate(truth, dict(reversed(list(pred.items()))), MetricsConfig()), reference
        )

    def test_ties_resolve_to_the_lowest_index(self):
        for size in (2, 3, 5):
            rows, cols = linear_sum_assignment(np.zeros((size, size)))
            self.assertEqual(list(cols), list(range(size)))
        rows, cols = linear_sum_assignment(np.array([[1.0, 1.0], [1.0, 1.0]]))
        self.assertEqual((list(rows), list(cols)), ([0, 1], [0, 1]))


class InputContractTest(unittest.TestCase):
    def gt_with(self, *ids):
        return {
            "format": "tatic-identity-gt",
            "version": 1,
            "segments": [
                {
                    "segment_id": "s",
                    "start_frame": 1,
                    "end_frame": len(ids),
                    "frames": [
                        {"frame_id": i + 1, "entities": [{"gt_id": g, "x": 1.0, "y": 1.0}]}
                        for i, g in enumerate(ids)
                    ],
                }
            ],
        }

    def track_with(self, *entities):
        return {"frames": [{"frame_id": 1, "entities": list(entities)}]}

    def player(self, ident, **extra):
        return {"id": ident, "type": "player", "x": 1.0, "y": 1.0, **extra}

    def test_ground_truth_ids(self):
        self.assertEqual(len(parse_ground_truth(self.gt_with(1, 1, 2)).segments), 1)
        for ids in ((1, "1"), (None,), (1.5,), (True,), ([1],), ({"a": 1},), ("",)):
            with self.subTest(ids=ids), self.assertRaises(IdentityMetricsError):
                parse_ground_truth(self.gt_with(*ids))

    def test_tracking_ids(self):
        self.assertEqual(len(tracking_from_payload(self.track_with(self.player(3)))[1]), 1)
        self.assertEqual(len(tracking_from_payload(self.track_with(self.player("a")))[1]), 1)
        for ident in (None, 1.5, True, [1], {"a": 1}, ""):
            with self.subTest(ident=ident), self.assertRaises(IdentityMetricsError):
                tracking_from_payload(self.track_with(self.player(ident)))
        missing = self.player(1)
        del missing["id"]
        with self.assertRaises(IdentityMetricsError):
            tracking_from_payload(self.track_with(missing))
        collision = {
            "frames": [
                {"frame_id": 1, "entities": [self.player(1)]},
                {"frame_id": 2, "entities": [self.player("1")]},
            ]
        }
        with self.assertRaisesRegex(IdentityMetricsError, "collides"):
            tracking_from_payload(collision)

    def test_non_player_entities_with_bad_ids_are_ignored(self):
        ball = {"id": None, "type": "ball", "x": 1.0, "y": 1.0}
        self.assertEqual(tracking_from_payload(self.track_with(ball))[1], [])

    def test_malformed_tracking_structure(self):
        bad = [
            [],
            {"frames": [1]},
            {"frames": [{"frame_id": 1, "entities": {"a": 1}}]},
            {"frames": [{"frame_id": 1, "entities": [3]}]},
            {"frames": [{"frame_id": 0, "entities": []}]},
            {"frames": [{"frame_id": 1.0, "entities": []}]},
            {"frames": [{"frame_id": True, "entities": []}]},
            self.track_with({"id": 1, "type": "player", "x": float("nan"), "y": 1.0}),
            self.track_with({"id": 1, "type": "player", "x": float("inf"), "y": 1.0}),
            self.track_with({"id": 1, "type": "player", "x": 1.0}),
        ]
        for payload in bad:
            with self.subTest(payload=payload), self.assertRaises(IdentityMetricsError):
                tracking_from_payload(payload)

    def test_malformed_ground_truth_structure(self):
        for mutate in (
            lambda d: d.update(segments=[3]),
            lambda d: d["segments"][0].update(frames={"a": 1}),
            lambda d: d["segments"][0].update(frames=[5]),
            lambda d: d["segments"][0]["frames"][0].update(entities=7),
            lambda d: d["segments"][0].update(start_frame=0),
            lambda d: d["segments"][0].update(start_frame=True),
            lambda d: d["segments"][0].update(segment_id=3),
        ):
            payload = self.gt_with("a", "a")
            mutate(payload)
            with self.subTest(payload=payload), self.assertRaises(IdentityMetricsError):
                parse_ground_truth(payload)

    def test_points_must_be_valid(self):
        for args in (
            ("", 1.0, 1.0),
            ("a", math_nan(), 1.0),
            ("a", math_nan(), math_nan()),  # no box
            ("a", float("inf"), 1.0),
            ("a", True, 1.0),
            ("a", "1", 1.0),
        ):
            with self.subTest(args=args), self.assertRaises(IdentityMetricsError):
                Point(*args)
        with self.assertRaises(IdentityMetricsError):
            Point("a", 1.0, 1.0, (5.0, 5.0, 1.0, 1.0))
        with self.assertRaises(IdentityMetricsError):
            Point("a", 1.0, 1.0, state="gone")

    def test_frames_must_increase_without_repeats(self):
        gt = {i: [Point("a", 0.0, 0.0)] for i in range(3)}
        pred = {i: [Point("x", 0.0, 0.0)] for i in range(3)}
        self.assertEqual(im.evaluate_sequence([0, 1, 2], gt, pred)["frames"], 3)
        for frames in ([0, 2, 1], [0, 0, 1], [0, 1.5], [0, True, 2], [-1], [1, "2"]):
            with self.subTest(frames=frames), self.assertRaises(IdentityMetricsError):
                im.evaluate_sequence(frames, gt, pred)

    def test_non_string_entity_type_is_rejected(self):
        with self.assertRaises(IdentityMetricsError):
            im.tracking_from_payload({"frames": [{"frame_id": 1, "entities": [{"type": []}]}]})

    def test_occluded_entity_never_steals_a_visible_prediction(self):
        # Coincident occluded and visible GT: visible GT must keep the prediction.
        res1 = im.evaluate_sequence(
            [1],
            {1: [Point("a", 0.0, 0.0, state="occluded"), Point("b", 0.0, 0.0)]},
            {1: [Point("p", 0.0, 0.0)]},
        )
        self.assertEqual(res1["_clear"]["CLR_TP"], 1)
        self.assertEqual(res1["_clear"]["CLR_FN"], 0)
        self.assertEqual(res1["ignored_tracker_detections"], 0)

        # Visible at x=0, occluded at x=2, predictions at x=0.9 and x=-2.4:
        # x=0.9 is closer to visible (sim=0.82) than x=-2.4 (sim=0.52), so visible keeps x=0.9.
        res2 = im.evaluate_sequence(
            [1],
            {1: [Point("a", 2.0, 0.0, state="occluded"), Point("b", 0.0, 0.0)]},
            {1: [Point("p", 0.9, 0.0), Point("q", -2.4, 0.0)]},
        )
        self.assertEqual(res2["_clear"]["CLR_TP"], 1)
        self.assertEqual(res2["_clear"]["CLR_FP"], 1)
        self.assertAlmostEqual(res2["_clear"]["MOTP_sum"], 0.82)
        self.assertEqual(res2["ignored_tracker_detections"], 0)

    def test_tie_breaking_favours_lowest_sorted_id(self):
        # Equidistant GTs "a" and "b" with one prediction "p": "p" always matches "a"
        # regardless of input order, so in frame 2 when "p" follows "a" there is no IDSW/transfer.
        gt_ab = {
            1: [Point("a", 0.0, 0.0), Point("b", 2.0, 0.0)],
            2: [Point("a", 0.0, 0.0), Point("b", 10.0, 0.0)],
        }
        gt_ba = {
            1: [Point("b", 2.0, 0.0), Point("a", 0.0, 0.0)],
            2: [Point("b", 10.0, 0.0), Point("a", 0.0, 0.0)],
        }
        pred = {1: [Point("p", 1.0, 0.0)], 2: [Point("p", 0.0, 0.0)]}
        r1 = im.evaluate_sequence([1, 2], gt_ab, pred)
        r2 = im.evaluate_sequence([1, 2], gt_ba, pred)
        self.assertEqual(r1["_clear"]["IDSW"], 0)
        self.assertEqual(r1["_clear"]["id_transfers"], 0)
        self.assertEqual(r1["_clear"], r2["_clear"])
        for key, arr in r1["_hota"].items():
            self.assertEqual(arr.tolist(), r2["_hota"][key].tolist())

    def test_duplicate_ids_in_a_frame_are_rejected_by_the_public_api(self):
        gt = {0: [Point("a", 0.0, 0.0)]}
        pred = {0: [Point("x", 0.0, 0.0), Point("x", 5.0, 0.0)]}
        with self.assertRaisesRegex(IdentityMetricsError, "repeated"):
            im.evaluate_sequence([0], gt, pred)

    def test_tracker_observation_adapter_validates(self):
        class Observation:
            def __init__(self, tracker_id, x, y):
                self.tracker_id, self.x_metres, self.y_metres = tracker_id, x, y

        ok = im.tracking_from_entities({1: [Observation(3, 1.0, 2.0)]})
        self.assertEqual(ok[1][0].identity, "3")
        for frames in (
            {1: [Observation(3, float("nan"), 2.0)]},
            {1: [Observation(None, 1.0, 2.0)]},
            {1: [Observation(1.5, 1.0, 2.0)]},
            {1: [Observation(3, 1.0, 2.0), Observation(3, 4.0, 2.0)]},
            {0: [Observation(3, 1.0, 2.0)]},
        ):
            with self.subTest(frames=frames), self.assertRaises(IdentityMetricsError):
                im.tracking_from_entities(frames)

    def test_extreme_configuration_is_rejected(self):
        for kwargs in (
            {"max_distance_m": 1e-180},
            {"max_distance_m": float("nan")},
            {"id_similarity": 1e-17},
            {"id_similarity": 1.5},
            {"min_frames": True},
            {"min_frames": 2.5},
        ):
            with self.subTest(kwargs=kwargs), self.assertRaises(IdentityMetricsError):
                MetricsConfig(**kwargs)

    def test_tiny_offsets_still_count_as_a_perfect_match(self):
        gt = {1: [Point("a", 0.0, 0.0)]}
        pred = {1: [Point("x", 1e-170, 0.0)]}
        result = evaluate(GroundTruth([Segment("s", 1, 1, gt)]), pred, MetricsConfig())
        self.assertAlmostEqual(result["clip"]["HOTA"]["LocA"], 1.0)

    def test_command_line_reports_malformed_files(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "bad.json").write_text("{not json", encoding="utf-8")
            (root / "list.json").write_text('{"frames": [1]}', encoding="utf-8")
            gt = root / "gt.json"
            gt.write_text(json.dumps(self.gt_with("a")), encoding="utf-8")
            for name in ("bad.json", "list.json"):
                stderr = io.StringIO()
                with contextlib.redirect_stderr(stderr):
                    code = im.main(["--gt", str(gt), "--tracking", str(root / name)])
                self.assertEqual(code, 2, name)
                self.assertIn("ERROR", stderr.getvalue())


class StrataTest(unittest.TestCase):
    def test_strata_are_reported_separately_and_not_pooled_in_the_summary(self):
        good = gt_segment("A", 40, start=1, segment_id="g")
        bad = gt_segment("A", 40, start=101, segment_id="b")
        truth = GroundTruth(
            [Segment("g", 1, 40, good.frames, "random"), Segment("b", 101, 140, bad.frames, "hard")]
        )
        pred = tracking(follow("A", {f: 1 for f in range(1, 41)}))
        result = evaluate(truth, pred, MetricsConfig())
        self.assertTrue(result["strata_mixed"])
        self.assertAlmostEqual(result["strata"]["random"]["Identity"]["IDF1"], 1.0)
        self.assertAlmostEqual(result["strata"]["hard"]["Identity"]["IDF1"], 0.0)
        self.assertEqual(result["strata"]["hard"]["segment_ids"], ["b"])
        self.assertEqual([s["stratum"] for s in result["segments"]], ["random", "hard"])
        self.assertAlmostEqual(result["clip"]["Identity"]["IDF1"], 2 * 40 / (2 * 40 + 40))
        result["bootstrap"] = im.bootstrap_intervals(truth, pred, samples=10)
        text = im.format_summary(result)
        self.assertIn("[stratum random: 1 segments]", text)
        self.assertIn("[stratum hard: 1 segments]", text)
        self.assertIn("zero width", text)
        self.assertNotIn("clip", text.lower().replace("clip ", ""))

    def test_single_stratum_is_not_mixed(self):
        result = run("A", [steady("A", 1)])
        self.assertFalse(result["strata_mixed"])
        self.assertEqual(list(result["strata"]), [im.DEFAULT_STRATUM])

    def test_command_line_writes_strata_and_bootstrap(self):
        gt = {
            "format": "tatic-identity-gt",
            "version": 1,
            "segments": [
                {
                    "segment_id": name,
                    "start_frame": start,
                    "end_frame": start + 1,
                    "stratum": name,
                    "frames": [
                        {"frame_id": f, "entities": [{"gt_id": "A", "x": 1.0, "y": 2.0}]}
                        for f in (start, start + 1)
                    ],
                }
                for name, start in (("random", 1), ("hard", 11))
            ],
        }
        trk = {
            "frames": [
                {"frame_id": f, "entities": [{"id": 4, "type": "player", "x": 1.0, "y": 2.0}]}
                for f in (1, 2)
            ]
        }
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "gt.json").write_text(json.dumps(gt), encoding="utf-8")
            (root / "t.json").write_text(json.dumps(trk), encoding="utf-8")
            out = root / "o.json"
            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout):
                code = im.main(
                    [
                        *("--gt", str(root / "gt.json"), "--tracking", str(root / "t.json")),
                        *("--bootstrap", "20", "--seed", "4", "--output", str(out)),
                    ]
                )
            self.assertEqual(code, 0)
            report = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(sorted(report["strata"]), ["hard", "random"])
            self.assertEqual(report["bootstrap"]["seed"], 4)
            self.assertEqual(sorted(report["bootstrap"]["strata"]), ["hard", "random"])
            self.assertIn("[stratum hard", stdout.getvalue())


class LoadingTest(unittest.TestCase):
    def payload(self, **changes):
        base = {
            "format": "tatic-identity-gt",
            "version": 1,
            "segments": [
                {
                    "segment_id": "s1",
                    "start_frame": 10,
                    "end_frame": 12,
                    "frames": [
                        {"frame_id": 10, "entities": [{"gt_id": "A", "x": 1.0, "y": 2.0}]},
                        {"frame_id": 11, "entities": []},
                        {"frame_id": 12, "entities": []},
                    ],
                }
            ],
        }
        base.update(changes)
        return base

    def test_parses_a_valid_ground_truth(self):
        ground_truth = parse_ground_truth(self.payload())
        segment = ground_truth.segments[0]
        self.assertEqual((segment.start_frame, segment.end_frame), (10, 12))
        self.assertEqual(segment.frames[10][0].identity, "A")

    def test_rejects_invalid_ground_truth(self):
        def with_frame(frame):
            payload = self.payload()
            payload["segments"][0]["frames"] = [frame]
            return payload

        bad = [
            self.payload(format="other"),
            self.payload(version=2),
            self.payload(segments=[]),
            with_frame({"frame_id": 99, "entities": []}),
            with_frame({"frame_id": 10, "entities": [{"gt_id": "A", "x": 1, "y": 1}] * 2}),
            with_frame({"frame_id": 10, "entities": [{"gt_id": "A", "x": "1", "y": 1}]}),
            with_frame({"frame_id": 10, "entities": [{"gt_id": "", "x": 1, "y": 1}]}),
            with_frame({"frame_id": 10, "entities": [{"gt_id": "A"}]}),
        ]
        for payload in bad:
            with self.subTest(payload=payload), self.assertRaises(IdentityMetricsError):
                parse_ground_truth(payload)

    def test_tracking_payload_filters_types_and_rejects_duplicates(self):
        payload = {
            "frames": [
                {
                    "frame_id": 1,
                    "entities": [
                        {"id": 0, "type": "ball", "x": 1.0, "y": 1.0},
                        {"id": 3, "type": "player", "x": 5.0, "y": 6.0},
                        {"id": 1001, "type": "referee", "x": 7.0, "y": 8.0},
                    ],
                }
            ]
        }
        result = tracking_from_payload(payload)
        self.assertEqual([p.identity for p in result[1]], ["3", "1001"])
        self.assertEqual(len(tracking_from_payload(payload, ["ball"])[1]), 1)
        payload["frames"][0]["entities"].append({"id": 3, "type": "player", "x": 1.0, "y": 1.0})
        with self.assertRaises(IdentityMetricsError):
            tracking_from_payload(payload)

    def test_config_validation(self):
        for kwargs in ({"max_distance_m": 0}, {"id_similarity": 0}, {"min_frames": 0}):
            with self.subTest(kwargs=kwargs), self.assertRaises(IdentityMetricsError):
                MetricsConfig(**kwargs)

    def test_command_line_end_to_end(self):
        gt = self.payload()
        gt["segments"][0]["frames"] = [
            {"frame_id": f, "entities": [{"gt_id": "A", "x": 1.0, "y": 2.0}]} for f in (10, 11, 12)
        ]
        tracking_payload = {
            "frames": [
                {"frame_id": f, "entities": [{"id": 4, "type": "player", "x": 1.2, "y": 2.0}]}
                for f in range(1, 20)
            ]
        }
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "gt.json").write_text(json.dumps(gt), encoding="utf-8")
            (root / "tracking.json").write_text(json.dumps(tracking_payload), encoding="utf-8")
            out = root / "report" / "metrics.json"
            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout):
                code = im.main(
                    [
                        "--gt",
                        str(root / "gt.json"),
                        "--tracking",
                        str(root / "tracking.json"),
                        "--output",
                        str(out),
                    ]
                )
            self.assertEqual(code, 0)
            self.assertIn("HOTA", stdout.getvalue())
            report = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(report["clip"]["CLEAR"]["TP"], 3)
            self.assertEqual(report["clip"]["CLEAR"]["FP"], 0)  # frames outside the segment ignored
            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr):
                code = im.main(
                    ["--gt", str(root / "missing.json"), "--tracking", str(root / "tracking.json")]
                )
            self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
