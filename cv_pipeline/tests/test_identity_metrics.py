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

    def test_min_frames_ignores_short_mismatches(self):
        a = follow("A", {f: 1 for f in range(1, 98)})
        b = follow("B", {f: 2 for f in range(1, 101)})
        c = follow("A", {f: 2 for f in range(98, 101)})  # ID 2 touches A for 3 frames only
        counts = run("AB", [a, b, c], min_frames=5)["clip"]["CLEAR"]
        self.assertEqual(counts["false_merge_ids"], 0)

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
    def test_bootstrap_intervals_contain_the_estimate_and_are_reproducible(self):
        segments = [gt_segment("A", 40, start=1 + 100 * k, segment_id=f"s{k}") for k in range(4)]
        ids = {f: (1 if k % 2 else 2) for k in range(4) for f in range(1 + 100 * k, 41 + 100 * k)}
        pred = tracking(follow("A", ids))
        truth = GroundTruth(segments)
        first = im.bootstrap_intervals(truth, pred, MetricsConfig(), samples=50, seed=1)
        again = im.bootstrap_intervals(truth, pred, MetricsConfig(), samples=50, seed=1)
        self.assertEqual(first, again)
        self.assertEqual(first["segments"], 4)
        low, high = first["intervals"]["IDF1"]
        self.assertLessEqual(low, high)
        self.assertAlmostEqual(low, 1.0)  # every segment is perfect on its own
        with self.assertRaises(IdentityMetricsError):
            im.bootstrap_intervals(truth, pred, samples=0)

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
