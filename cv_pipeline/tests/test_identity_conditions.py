import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "src")]

import numpy as np

import identity_metrics as im
from annotator_agreement import annotator_agreement
from chance_baseline import count_distance_matches

RULE = {
    "rule": "ignore-unmatched-1",
    "max_distance_m": 5.0,
    "id_similarity": 0.5,
    "entity_types": ["player", "referee"],
}
CONDITIONED = {"mode": "conditioned", "predictions": RULE, "excluded_windows": []}


def independent(step):
    return {"mode": "independent", "sample_step": step, "excluded_windows": []}


def document(evaluation, frames, end, people=lambda _: {"a": (10.0, 10.0), "b": (50.0, 30.0)}):
    result = {
        "format": "tatic-identity-gt",
        "version": 1,
        "clip": {"frame_rate": 30},
        "segments": [
            {
                "segment_id": "s",
                "start_frame": 1,
                "end_frame": end,
                "stratum": "random",
                "frames": [
                    {
                        "frame_id": f,
                        "entities": [
                            {"gt_id": i, "x": x, "y": y} for i, (x, y) in people(f).items()
                        ],
                    }
                    for f in frames
                ],
            }
        ],
    }
    if evaluation is not None:
        result["evaluation"] = evaluation
    return result


def tracking(end, people):
    return {
        f: [im.Point(i, float(x), float(y)) for i, (x, y) in people(f).items()]
        for f in range(1, end + 1)
    }


class ConditionedTests(unittest.TestCase):
    def setUp(self):
        self.truth = im.parse_ground_truth(document(CONDITIONED, range(1, 11), 10))

    def test_unmatched_predictions_are_ignored_and_counted(self):
        def people(_):
            # 3 is a person the marked tracker missed or a false detection; 4 repeats person a.
            return {"1": (10, 10), "2": (50, 30), "3": (90, 60), "4": (11, 10)}

        result = im.evaluate(self.truth, tracking(10, people))
        report = result["strata"]["random"]
        self.assertEqual(report["excluded_predictions"], 20)
        self.assertEqual((report["CLEAR"]["FP"], report["Identity"]["IDF1"]), (0, 1.0))
        self.assertIn(">>> IGNORED PREDICTIONS: 20 of 40 (50.0%)", im.format_summary(result))
        for part in (result, result["clip"], report, result["segments"][0]):
            self.assertIn("CONDITIONED", part["condition"])
        self.assertIn(
            "CONDITIONED",
            im.bootstrap_intervals(self.truth, tracking(10, people), samples=2)["condition"],
        )

    def test_a_duplicate_does_not_create_switches(self):
        def people(frame):
            near, far = ("1", "2") if frame % 2 else ("2", "1")
            return {near: (10.1, 10), far: (10.4, 10), "9": (50, 30)}

        report = im.evaluate(self.truth, tracking(10, people))["strata"]["random"]
        self.assertEqual((report["CLEAR"]["IDSW"], report["excluded_predictions"]), (0, 10))

    def test_switches_are_those_of_the_evaluation_without_the_rule(self):
        def people(frame):
            return {"1" if frame < 5 else "7": (10, 10), "2": (50, 30), "3": (12, 11)}

        plain = im.parse_ground_truth(document(None, range(1, 11), 10))
        ruled, free = (
            im.evaluate(t, tracking(10, people))["clip"]["CLEAR"] for t in (self.truth, plain)
        )
        for key in ("IDSW", "id_transfers", "TP", "FN", "Frag"):
            self.assertEqual(ruled[key], free[key])
        self.assertEqual((ruled["FP"], free["FP"]), (0, 10))

    def test_continuity_does_not_drop_a_second_valid_pair(self):
        # In frame 2, ID 1 still fits a, but only ID 1 fits b: a-2 and b-1 keep both people.
        truth = im.parse_ground_truth(
            document(CONDITIONED, (1, 2), 2, lambda _: {"a": (10.0, 10.0), "b": (13.0, 10.0)})
        )

        def people(frame):
            return {"1": (10, 10)} if frame == 1 else {"1": (12, 10), "2": (8, 10)}

        report = im.evaluate(truth, tracking(2, people))["clip"]
        self.assertEqual(report["excluded_predictions"], 0)
        self.assertEqual(report["tracker_detections"], 3)
        # The recovered pair is a hit, as in the matching of the chance baseline.
        counts = {key: report["CLEAR"][key] for key in ("TP", "FN", "FP")}
        self.assertEqual(counts, {"TP": 3, "FN": 1, "FP": 0})  # b has no prediction in frame 1
        self.assertEqual(report["chance_baseline"]["observed"], 3 / 4)
        kept, _ = im._drop_unmatched(truth.segments[0], tracking(2, people), im.MetricsConfig())
        self.assertEqual({p.identity for p in kept[2]}, {"1", "2"})

    def test_recall_uses_as_many_pairs_as_the_chance_baseline(self):
        rng = np.random.default_rng(7)
        plain = document(None, range(1, 31), 30)
        for frame in plain["segments"][0]["frames"]:
            for entity in frame["entities"]:
                entity.update(x=float(rng.uniform(10, 16)), y=float(rng.uniform(10, 16)))
        ruled = im.parse_ground_truth({**plain, "evaluation": CONDITIONED})
        tracks = tracking(30, lambda _: {i: rng.uniform(9, 17, 2) for i in "12345"})
        report = im.evaluate(ruled, tracks)["clip"]
        expected = sum(
            count_distance_matches(
                np.array([(p.x, p.y) for p in people]),
                np.array([(p.x, p.y) for p in tracks[frame]]),
                2.5,
                assign_fn=im.linear_sum_assignment,
            )
            for frame, people in ruled.segments[0].frames.items()
        )
        self.assertEqual((report["CLEAR"]["TP"], report["CLEAR"]["FP"]), (expected, 0))
        self.assertEqual(report["excluded_predictions"], 150 - expected)

    def test_occluded_people_do_not_take_a_kept_prediction(self):
        data = document(CONDITIONED, (1, 2), 2, lambda _: {"a": (10.0, 10.0), "o": (12.0, 10.0)})
        for frame in data["segments"][0]["frames"]:
            frame["entities"][1]["state"] = "occluded"
        tracks = tracking(2, lambda _: {"1": (12, 10), "2": (13, 10)})
        report = im.evaluate(im.parse_ground_truth(data), tracks)["clip"]
        self.assertEqual((report["CLEAR"]["TP"], report["excluded_predictions"]), (2, 2))
        # Chance draws all four, also the two that would fit the occluded person.
        self.assertEqual(report["chance_baseline"]["predictions_drawn"], 4)
        del data["evaluation"]  # the other modes leave out what fits an occluded person
        report = im.evaluate(im.parse_ground_truth(data), tracks)["clip"]
        self.assertEqual(report["chance_baseline"]["predictions_drawn"], 2)

    def test_nothing_is_drawn_in_a_frame_without_visible_people(self):
        def seen(frame):
            return {} if frame > 6 else {"a": (10.0, 10.0), "b": (50.0, 30.0)}

        tracks = tracking(10, lambda _: {"1": (10, 10), "2": (50, 30), "3": (90, 60)})
        for evaluation in (CONDITIONED, None, independent(1)):
            truth = im.parse_ground_truth(document(evaluation, range(1, 11), 10, seen))
            result = im.evaluate(truth, tracks)
            for report in (result["clip"], result["strata"]["random"], result["segments"][0]):
                self.assertEqual(report["chance_baseline"]["predictions_drawn"], 18)
        empty = im.parse_ground_truth(document(CONDITIONED, (1, 2), 2, lambda _: {}))
        baseline = im.evaluate(empty, tracks)["clip"]["chance_baseline"]
        self.assertEqual(baseline["predictions_drawn"], 0)

    def test_chance_draws_every_prediction(self):
        def people(_):
            return {"1": (10, 10), "2": (50, 30), "3": (90, 60), "4": (90, 10)}

        plain = im.parse_ground_truth(document(None, range(1, 11), 10))
        chance = [
            im.evaluate(t, tracking(10, people))["clip"]["chance_baseline"]["chance_baseline"]
            for t in (self.truth, plain)
        ]
        self.assertEqual(chance[0], chance[1])
        report = im.evaluate(self.truth, tracking(10, people))["clip"]
        self.assertEqual(report["tracker_detections"], 20)
        self.assertEqual(report["chance_baseline"]["predictions_drawn"], 40)

    def test_the_rule_cannot_be_changed_when_running(self):
        for config in (
            im.MetricsConfig(max_distance_m=6),
            im.MetricsConfig(id_similarity=0.4),
            im.MetricsConfig(similarity="iou"),
        ):
            with self.assertRaisesRegex(im.IdentityMetricsError, "fixes its exclusions"):
                im.evaluate(self.truth, {}, config)


class SampledTests(unittest.TestCase):
    def test_only_samples_are_scored(self):
        truth = im.parse_ground_truth(document(independent(10), range(1, 41, 10), 40))

        def people(frame):
            return {"1": (10, 10), "2": (50, 30)} if frame % 10 == 1 else {"3": (90, 60)}

        result = im.evaluate(truth, tracking(40, people))
        self.assertEqual(result["clip"]["frames"], 4)
        self.assertEqual(result["clip"]["Identity"]["IDF1"], 1.0)
        self.assertIn("1 of every 10 frames", im.format_summary(result))

    def test_samples_must_be_exactly_the_declared_ones(self):
        for frames, reason in (((1, 21, 31), "not annotated"), ((1, 11, 12, 21, 31), "sample")):
            with self.assertRaisesRegex(im.IdentityMetricsError, reason):
                im.parse_ground_truth(document(independent(10), frames, 40))
        with self.assertRaisesRegex(im.IdentityMetricsError, "not annotated"):
            im.parse_ground_truth(document(None, range(1, 41, 10), 40))

    def test_a_huge_segment_is_refused_without_listing_its_frames(self):
        for evaluation in (None, independent(10)):
            for end in (10**12 + 1, 10**30 + 1):
                with self.assertRaisesRegex(im.IdentityMetricsError, r"first: \d+\)"):
                    im.parse_ground_truth(document(evaluation, (1,), end))

    def test_min_frames_stays_in_video_frames(self):
        for step, expected in ((1, 5), (2, 3), (4, 2), (10, 2)):
            self.assertEqual(im._min_samples(5, step), expected)
        self.assertEqual(im._min_samples(1, 10), 1)
        truth = im.parse_ground_truth(document(independent(10), range(1, 41, 10), 40))

        def people(frame):  # one ID follows a for two samples and then b for two samples
            return {"1": (10, 10) if frame < 20 else (50, 30)}

        result = im.evaluate(truth, tracking(40, people))
        self.assertEqual(result["config"]["min_matched_samples"], 2)
        self.assertEqual(result["clip"]["CLEAR"]["false_merge_ids"], 1)

    def test_agreement_needs_the_compared_frames(self):
        first, second = (
            im.parse_ground_truth(document(independent(n), range(1, 92, n), 91)) for n in (10, 15)
        )
        result = annotator_agreement(first, second, samples=5)
        self.assertEqual(result["pooled"]["coverage"]["matched_fraction"], 1.0)
        self.assertIn("INDEPENDENT", result["conditions"]["b"])
        other = im.parse_ground_truth(document(independent(9), range(1, 92, 9), 91))
        with self.assertRaisesRegex(im.IdentityMetricsError, "divides 30"):
            annotator_agreement(first, other)


class DeclarationTests(unittest.TestCase):
    def test_a_file_without_a_mode_is_undeclared(self):
        truth = im.parse_ground_truth(document(None, range(1, 4), 3))
        self.assertIn("Condition: UNDECLARED", im.format_summary(im.evaluate(truth, {})))

    def test_a_marked_tracking_without_a_mode_is_refused(self):
        data = document(None, range(1, 4), 3)
        data["clip"]["tracking_sha256"] = "a" * 64
        with self.assertRaisesRegex(im.IdentityMetricsError, "export it again"):
            im.parse_ground_truth(data)

    def test_rejects_bad_declarations(self):
        window = {
            "start_frame": 151,
            "end_frame": 270,
            "stratum": "random",
            "reason": "people",
            "first_bad_frame": 160,
        }
        good = {**CONDITIONED, "excluded_windows": [window]}
        self.assertEqual(
            im.parse_ground_truth(document(good, (1, 2), 2)).evaluation["excluded_windows"],
            [window],
        )
        for bad in (
            None,
            {},
            {**CONDITIONED, "mode": "independent"},
            {**CONDITIONED, "mode": ["conditioned"]},
            {**CONDITIONED, "sample_step": 2},
            {**CONDITIONED, "predictions": {**RULE, "rule": "none"}},
            {**CONDITIONED, "predictions": {**RULE, "max_distance_m": 0}},
            {**CONDITIONED, "predictions": {**RULE, "max_distance_m": 50.0}},
            {**CONDITIONED, "predictions": {**RULE, "id_similarity": 0.1}},
            {**CONDITIONED, "predictions": {**RULE, "entity_types": ["player"]}},
            {**CONDITIONED, "predictions": {**RULE, "entity_types": []}},
            {**CONDITIONED, "excluded_windows": None},
            {**CONDITIONED, "excluded_windows": [{**window, "reason": "hard to mark"}]},
            {**CONDITIONED, "excluded_windows": [{**window, "first_bad_frame": None}]},
            {**CONDITIONED, "excluded_windows": [{**window, "start_frame": 2}]},
            independent(0),
            independent(True),
            independent(1001),
        ):
            with self.subTest(bad=bad), self.assertRaises(im.IdentityMetricsError):
                data = document(CONDITIONED, (1, 2), 2)
                data["evaluation"] = bad
                im.parse_ground_truth(data)

    def run_main(self, content, *options):
        with tempfile.TemporaryDirectory() as folder:
            gt, tracks, output = (Path(folder, n) for n in ("gt.json", "t.json", "out.json"))
            gt.write_text(content, encoding="utf-8")
            tracks.write_text('{"frames": []}', encoding="utf-8")
            command = ["--gt", str(gt), "--tracking", str(tracks), "--output", str(output)]
            printed, errors = StringIO(), StringIO()
            with redirect_stdout(printed), redirect_stderr(errors):
                code = im.main([*command, *options])
            result = json.loads(output.read_text("utf-8")) if output.exists() else None
            return code, printed.getvalue(), errors.getvalue(), result

    def test_command_line(self):
        content = json.dumps(document(CONDITIONED, (1, 2), 2))
        code, printed, _, result = self.run_main(content)
        self.assertEqual(code, 0)
        self.assertEqual(result["evaluation"], CONDITIONED)
        self.assertIn(result["ground_truth_sha256"], printed)
        for options in (("--entity-types", "player"), ("--max-distance-m", "4")):
            code, _, error, result = self.run_main(content, *options)
            self.assertEqual((code, result), (2, None))
            self.assertIn("fixes", error)

    def test_repeated_keys_and_deep_nesting_are_refused(self):
        content = json.dumps(document(CONDITIONED, (1, 2), 2))
        twice = content[:-1] + ', "evaluation": ' + json.dumps(independent(1)) + "}"
        for text in (twice, "[" * 200_000):
            code, _, error, _ = self.run_main(text)
            self.assertEqual(code, 2)
            self.assertTrue(error.startswith("ERROR"))


if __name__ == "__main__":
    unittest.main()
