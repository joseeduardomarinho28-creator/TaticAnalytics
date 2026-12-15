import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

import annotator_agreement as aa
from identity_metrics import GroundTruth, IdentityMetricsError, Point, Segment


def annotation(swap_from=None, drop_b=False, frames=30, occluded=False, clip=None):
    """Two people on a line, 20 m apart. ``swap_from``: the labels exchange from that frame."""
    data = {}
    for f in range(1, frames + 1):
        a, b = Point("A", 20.0 + 0.1 * f, 10.0), Point("B", 20.0 + 0.1 * f, 30.0)
        if swap_from is not None and f >= swap_from:
            a, b = Point("B", a.x, a.y), Point("A", b.x, b.y)
        if drop_b:
            b = None
        if occluded and b is not None and f == 11:
            b = Point(b.identity, b.x, b.y, None, "occluded")
        data[f] = [p for p in (a, b) if p is not None]
    return GroundTruth(
        [Segment("s", 1, frames, data)], {"frame_rate": 10} if clip is None else clip
    )


class KappaTableTest(unittest.TestCase):
    def test_known_values(self):
        self.assertAlmostEqual(aa.kappa_from_table(10, 0, 0, 10)["kappa"], 1.0)
        self.assertAlmostEqual(aa.kappa_from_table(2, 2, 2, 2)["kappa"], 0.0)
        # po = 0.9, pa = 0.5, pb = 0.6 -> pe = 0.5 * 0.6 + 0.5 * 0.4 = 0.5, kappa 0.8
        result = aa.kappa_from_table(5, 0, 1, 4)
        self.assertAlmostEqual(result["observed_agreement"], 0.9)
        self.assertAlmostEqual(result["expected_agreement"], 0.5)
        self.assertAlmostEqual(result["kappa"], 0.8)
        self.assertAlmostEqual(result["prevalence_same_a"], 0.5)
        self.assertAlmostEqual(result["prevalence_same_b"], 0.6)

    def test_undefined_policy(self):
        empty = aa.kappa_from_table(0, 0, 0, 0)
        self.assertIsNone(empty["kappa"])
        self.assertIn("no candidate pairs", empty["kappa_status"])
        always = aa.kappa_from_table(7, 0, 0, 0)
        self.assertIsNone(always["kappa"])
        self.assertIn("expected agreement is 1", always["kappa_status"])
        self.assertEqual(always["observed_agreement"], 1.0)


class AgreementTest(unittest.TestCase):
    def test_identical_annotations_with_a_wide_gate(self):
        result = aa.annotator_agreement(annotation(), annotation(), gate_m=50.0, samples=20)
        pooled = result["pooled"]
        self.assertEqual(result["frame_step"], 10)
        self.assertEqual(
            pooled["table"],
            {"both_same": 4, "a_same_b_diff": 0, "a_diff_b_same": 0, "both_diff": 4},
        )
        self.assertAlmostEqual(pooled["kappa"], 1.0)
        self.assertEqual(pooled["coverage"]["matched_fraction"], 1.0)
        self.assertEqual(pooled["coverage"]["sampled_frames"], 3)

    def test_default_gate_leaves_only_same_person_pairs_and_kappa_is_undefined(self):
        result = aa.annotator_agreement(annotation(), annotation(), samples=5)
        self.assertEqual(result["pooled"]["pairs"], 4)
        self.assertIsNone(result["pooled"]["kappa"])
        self.assertEqual(result["bootstrap"]["undefined_draws"], 5)
        self.assertIsNone(result["bootstrap"]["kappa_interval"])

    def test_labels_swapped_halfway_give_kappa_zero(self):
        # Hand-computed table: 2 + 2 + 2 + 2 candidate pairs, po = pe = 0.5.
        result = aa.annotator_agreement(
            annotation(), annotation(swap_from=16), gate_m=50.0, samples=50, seed=2
        )
        pooled = result["pooled"]
        self.assertEqual(
            pooled["table"],
            {"both_same": 2, "a_same_b_diff": 2, "a_diff_b_same": 2, "both_diff": 2},
        )
        self.assertAlmostEqual(pooled["kappa"], 0.0)
        self.assertEqual(result["bootstrap"]["warnings"][0][:8], "one segm")

    def test_unmatched_and_occluded_entities_show_in_the_coverage(self):
        result = aa.annotator_agreement(annotation(), annotation(drop_b=True), gate_m=50.0)
        cover = result["pooled"]["coverage"]
        self.assertEqual((cover["entities_a"], cover["entities_b"], cover["matched"]), (6, 3, 3))
        self.assertAlmostEqual(cover["matched_fraction"], 6 / 9)
        occluded = aa.annotator_agreement(annotation(occluded=True), annotation())
        self.assertEqual(occluded["pooled"]["coverage"]["occluded_a"], 1)

    def test_result_does_not_depend_on_entity_order(self):
        reference = aa.annotator_agreement(annotation(), annotation(swap_from=16), gate_m=50.0)
        shuffled = annotation(swap_from=16)
        for points in shuffled.segments[0].frames.values():
            points.reverse()
        again = aa.annotator_agreement(annotation(), shuffled, gate_m=50.0)
        self.assertEqual(reference, again)

    def test_frame_step_rounds_half_up(self):
        for rate, step in ((29.97, 30), (25, 25), (2.5, 3), (0.2, 1)):
            result = aa.annotator_agreement(annotation(), annotation(), frame_rate=rate, samples=1)
            self.assertEqual(result["frame_step"], step, rate)

    def test_rejects_bad_inputs(self):
        other = annotation()
        other.segments[0] = Segment("t", 1, 30, other.segments[0].frames)
        for first, second, kwargs in (
            (annotation(), other, {}),
            (annotation(clip={}), annotation(), {}),
            (annotation(), annotation(), {"frame_rate": 0}),
            (annotation(), annotation(), {"gate_m": 0}),
            (annotation(), annotation(), {"samples": 0}),
        ):
            with self.subTest(kwargs=kwargs), self.assertRaises(IdentityMetricsError):
                aa.annotator_agreement(first, second, **kwargs)

    def test_command_line(self):
        def payload(swap):
            truth = annotation(swap_from=swap)
            return {
                "format": "tatic-identity-gt",
                "version": 1,
                "clip": {"frame_rate": 10},
                "segments": [
                    {
                        "segment_id": "s",
                        "start_frame": 1,
                        "end_frame": 30,
                        "frames": [
                            {
                                "frame_id": f,
                                "entities": [
                                    {"gt_id": p.identity, "x": p.x, "y": p.y} for p in points
                                ],
                            }
                            for f, points in truth.segments[0].frames.items()
                        ],
                    }
                ],
            }

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "a.json").write_text(json.dumps(payload(None)), encoding="utf-8")
            (root / "b.json").write_text(json.dumps(payload(16)), encoding="utf-8")
            out = root / "out.json"
            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout):
                code = aa.main(
                    [
                        *("--a", str(root / "a.json"), "--b", str(root / "b.json")),
                        *("--gate-m", "50", "--bootstrap", "10", "--output", str(out)),
                    ]
                )
            self.assertEqual(code, 0)
            self.assertIn("kappa 0.0", stdout.getvalue())
            self.assertEqual(json.loads(out.read_text(encoding="utf-8"))["pooled"]["pairs"], 8)
            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr):
                code = aa.main(["--a", str(root / "no.json"), "--b", str(root / "b.json")])
            self.assertEqual(code, 2)

    def test_validation_rejects_non_finite_mismatched_strata_metadata_and_box_only(self):
        a = GroundTruth(
            [Segment("s1", 1, 2, {1: [Point("a", 0.0, 0.0)], 2: [Point("a", 0.0, 0.0)]}, "random")],
            {"frame_rate": 1, "calibration_sha256": "abc"},
        )
        b_same = GroundTruth(
            [Segment("s1", 1, 2, {1: [Point("x", 0.0, 0.0)], 2: [Point("x", 0.0, 0.0)]}, "random")],
            {"frame_rate": 1, "calibration_sha256": "abc"},
        )
        for kwargs in (
            {"frame_rate": float("inf")},
            {"match_distance_m": float("inf")},
            {"gate_m": float("nan")},
            {"level": float("nan")},
        ):
            with self.subTest(kwargs=kwargs), self.assertRaises(IdentityMetricsError):
                aa.annotator_agreement(a, b_same, **kwargs)

        b_stratum = GroundTruth(
            [Segment("s1", 1, 2, {1: [Point("x", 0.0, 0.0)], 2: [Point("x", 0.0, 0.0)]}, "hard")],
            {"frame_rate": 1, "calibration_sha256": "abc"},
        )
        with self.assertRaisesRegex(IdentityMetricsError, "strata"):
            aa.annotator_agreement(a, b_stratum)

        b_meta = GroundTruth(
            [Segment("s1", 1, 2, {1: [Point("x", 0.0, 0.0)], 2: [Point("x", 0.0, 0.0)]}, "random")],
            {"frame_rate": 1, "calibration_sha256": "xyz"},
        )
        with self.assertRaisesRegex(IdentityMetricsError, "calibration_sha256"):
            aa.annotator_agreement(a, b_meta)

        box_only = Point("a", float("nan"), float("nan"), (0.0, 0.0, 1.0, 1.0))
        with self.assertRaisesRegex(IdentityMetricsError, "finite x and y"):
            aa._match([box_only], [Point("x", 0.0, 0.0)], 2.5)
        a_box = GroundTruth(
            [Segment("s1", 1, 2, {1: [box_only], 2: [Point("a", 0.0, 0.0)]}, "random")],
            {"frame_rate": 1},
        )
        with self.assertRaisesRegex(IdentityMetricsError, "finite x and y"):
            aa.annotator_agreement(a_box, b_same)

    def test_mixed_strata_preserved_and_single_constant_annotator_defined(self):
        # Single constant annotator (A always "same") with varying B -> pe = 0.5 < 1, kappa = 0.0.
        tab = aa.kappa_from_table(both_same=2, a_only=2, b_only=0, both_diff=0)
        self.assertEqual(tab["kappa"], 0.0)
        self.assertEqual(tab["kappa_status"], "ok")

        seg_r = Segment(
            "r1", 1, 2, {1: [Point("a", 0.0, 0.0)], 2: [Point("a", 0.0, 0.0)]}, "random"
        )
        seg_h = Segment(
            "h1", 10, 11, {10: [Point("a", 0.0, 0.0)], 11: [Point("a", 0.0, 0.0)]}, "hard"
        )
        gt = GroundTruth([seg_r, seg_h], {"frame_rate": 1})
        res = aa.annotator_agreement(gt, gt, samples=10)
        self.assertTrue(res["strata_mixed"])
        self.assertEqual(sorted(res["strata"]), ["hard", "random"])
        self.assertEqual([s["stratum"] for s in res["segments"]], ["hard", "random"])


if __name__ == "__main__":
    unittest.main()
