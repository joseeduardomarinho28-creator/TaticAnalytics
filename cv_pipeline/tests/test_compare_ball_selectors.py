"""Tests for cv_pipeline/scripts/compare_ball_selectors.py (TA-156), on synthetic data only."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import math
import sys
import tempfile
import unittest
from dataclasses import asdict, replace
from pathlib import Path
from unittest import mock

import numpy as np

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import compare_ball_selectors as selectors
from compare_ball_selectors import PathConfig, Spot

from camera_motion import CameraCalibration, Lens
from config import DetectionConfig
from models import Detection
from pitch_filter import PitchFilter
from validate_output import validate_payload

FPS = 25.0
CONFIG = PathConfig()


def path(frames, config=CONFIG, *, causal=True, seen=None):
    seen = seen or [[spot.place for spot in spots] for spots in frames]
    history = selectors.sightings(frames, seen, FPS)
    return selectors.best_path(frames, history, FPS, config, causal=causal)


def rolling(t: int, confidence: float = 0.7) -> Spot:
    return Spot(20 + 0.3 * t, 30.0, confidence)


class PathTest(unittest.TestCase):
    def test_moving_ball_wins_over_a_surer_static_spare_ball(self) -> None:
        spare = Spot(60.0, 68.5, 0.8)
        frames = [[spare, rolling(t)] for t in range(250)]
        self.assertTrue(all(spot is spare for spot in selectors.most_confident(frames).values()))
        for causal in (True, False):
            choice = path(frames, causal=causal)
            late = [choice[t] for t in range(150, 250)]
            self.assertTrue(all(spot is not spare for spot in late), causal)

    def test_static_spare_ball_alone_is_no_ball(self) -> None:
        frames = [[Spot(60.0, 68.5, 0.8)] for _ in range(250)]
        self.assertEqual(path(frames, causal=False), {})
        # The causal version cannot know at first that the object will never move.
        self.assertLess(max(path(frames)), 5 * FPS)

    def test_real_ball_at_rest_is_kept_after_it_arrives_in_motion(self) -> None:
        stop = Spot(50.0, 30.0, 0.7)
        frames = [[rolling(t)] for t in range(100)] + [[stop] for _ in range(500)]
        for causal in (True, False):
            choice = path(frames, causal=causal)
            self.assertTrue(all(t in choice for t in range(100, 600)), causal)
        without = path(frames, replace(CONFIG, trust_motion=False))
        self.assertNotIn(599, without)

    def test_real_ball_placed_without_being_seen_is_lost(self) -> None:
        """Known limit: nothing separates it from a spare ball."""
        frames = [[rolling(t)] for t in range(100)] + [[] for _ in range(100)]
        frames += [[Spot(80.0, 10.0, 0.7)] for _ in range(500)]
        self.assertNotIn(699, path(frames))

    def test_painted_mark_needs_motion(self) -> None:
        mark = Spot(94.0, 34.0, 0.7)
        self.assertEqual(path([[mark]] * 20), {})
        arriving = [[Spot(94.0 - 0.3 * (40 - t), 34.0, 0.7)] for t in range(40)]
        choice = path(arriving + [[mark]] * 200)
        self.assertIs(choice[239], mark)
        self.assertTrue(selectors.on_painted_mark((10.1, -0.2)))
        self.assertFalse(selectors.on_painted_mark((30.0, 20.0)))

    def test_gap_keeps_the_path_and_invents_nothing(self) -> None:
        frames = [[] if 50 <= t < 65 else [rolling(t)] for t in range(100)]
        for causal in (True, False):
            choice = path(frames, causal=causal)
            self.assertFalse(set(range(50, 65)) & set(choice), causal)
            self.assertIn(65, choice, causal)
        long_gap = replace(CONFIG, max_gap=10)
        self.assertNotIn(65, path(frames, long_gap))  # starting again has a cost

    def test_impossible_speed_does_not_join_a_path(self) -> None:
        frames = [[rolling(t)] for t in range(50)]
        frames[30] = [Spot(90.0, 60.0, 0.9)]
        for causal in (True, False):
            choice = path(frames, causal=causal)
            self.assertNotIn(30, choice, causal)
            self.assertIn(31, choice, causal)

    def test_causal_choice_does_not_change_with_the_future(self) -> None:
        piece = selectors.set_piece(seconds=5)
        frames = piece.frames
        whole = path(frames)
        for end in (60, 200, 300):
            self.assertEqual(path(frames[:end]), {t: s for t, s in whole.items() if t < end})

    def test_no_frames_and_no_candidates(self) -> None:
        for causal in (True, False):
            self.assertEqual(path([], causal=causal), {})
            self.assertEqual(path([[], []], causal=causal), {})

    def test_nan_is_refused(self) -> None:
        for values in ((math.nan, 1.0, 0.5), (1.0, math.inf, 0.5), (1.0, 1.0, math.nan)):
            with self.assertRaises(ValueError):
                Spot(*values)
        with self.assertRaises(ValueError):
            Spot(1.0, 1.0, 0.5, (math.nan, 0.0))
        for rate in (math.nan, 0.0, -1.0):
            with self.assertRaises(ValueError):
                selectors.best_path([], [], rate, CONFIG, causal=True)

    def test_invalid_costs_are_refused(self) -> None:
        for name in ("floor", "start_cost", "static_penalty", "margin"):
            for value in (math.nan, math.inf, "1", True):
                with self.subTest(name, value=value), self.assertRaises(ValueError):
                    PathConfig(**{name: value})
        for values in (
            {"start_cost": -1.0},
            {"static_penalty": -1.0},
            {"static_seconds": 0},
            {"static_seconds": 1.5},
            {"max_gap": 0},
            {"trust_motion": 1},
        ):
            with self.subTest(values), self.assertRaises(ValueError):
                PathConfig(**values)


class SightingsTest(unittest.TestCase):
    def test_invalid_input_is_refused(self) -> None:
        for rate in (0.0, -25.0, math.nan, math.inf):
            with self.subTest(rate), self.assertRaises(ValueError):
                selectors.sightings([], [], rate)
        with self.assertRaises(ValueError):
            selectors.sightings([[]], [[(math.nan, 1.0)]], FPS)

    def test_counts_seconds_not_frames_and_uses_refused_places(self) -> None:
        frames = [[] for _ in range(100)]
        frames[99] = [Spot(10.0, 68.99, 0.5)]
        seen = [[(10.0, 69.01)] if t in (0, 1, 2, 60) else [] for t in range(100)]
        seen[99] = [(10.0, 68.99)]
        seen[30] = [(10.6, 68.99)]  # another place
        self.assertEqual(selectors.sightings(frames, seen, FPS)[99], [[0, 60, 99]])


class ExportTest(unittest.TestCase):
    def test_speed_rule_compares_with_the_previous_choice(self) -> None:
        choice = {0: Spot(10, 10, 0.9), 1: Spot(90, 10, 0.9), 2: Spot(10.2, 10, 0.9)}
        choice[3] = Spot(10.3, 10, 0.9)
        self.assertEqual(sorted(selectors.export_choice(choice, 4, FPS)), [0, 3])

    def test_fills_only_short_and_possible_gaps(self) -> None:
        self.assertEqual(selectors.fill_gaps({0: (0.0, 0.0), 2: (1.0, 0.0)}, FPS), {1: (0.5, 0.0)})
        self.assertEqual(selectors.fill_gaps({0: (0.0, 0.0), 2: (50.0, 0.0)}, FPS), {})
        self.assertEqual(selectors.fill_gaps({0: (0.0, 0.0), 40: (1.0, 0.0)}, FPS), {})

    def test_filling_refuses_invalid_input(self) -> None:
        for bad in ((math.nan, 0.0), (0.0, math.inf)):
            for places in ({0: bad, 2: (1.0, 0.0)}, {0: (1.0, 0.0), 2: bad}, {0: bad}):
                with self.subTest(places), self.assertRaises(ValueError):
                    selectors.fill_gaps(places, FPS)
        for rate in (0.0, -25.0, math.nan, math.inf):
            with self.subTest(rate), self.assertRaises(ValueError):
                selectors.fill_gaps({0: (0.0, 0.0), 2: (1.0, 0.0)}, rate)

    def test_still_stretches_need_one_second(self) -> None:
        places = {t: (10.0, 10.0) for t in range(30)}
        places |= {t: (10.0 + t, 10.0) for t in range(30, 60)}
        places |= {t: (90.0, 10.0) for t in range(60, 70)}
        self.assertEqual(selectors.still_frames(places, FPS), [(0, 29)])


class StressTest(unittest.TestCase):
    def test_needs_at_least_one_seed(self) -> None:
        for seeds in ("0", "-2"):
            errors = io.StringIO()
            with contextlib.redirect_stderr(errors), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(selectors.main(["stress", "--seeds", seeds]), 1)
            self.assertIn("seeds", errors.getvalue())

    def test_set_piece_shows_both_sides(self) -> None:
        rolls = selectors.rest_scenario("free kick", False, 10, {"path": (CONFIG, True)}, seeds=1)
        self.assertGreater(rolls["retention"]["path"], 0.95)
        self.assertLess(rolls["retention"]["stationary_rule, taker at 5 m"], 0.5)
        self.assertEqual(
            rolls["retention"]["stationary_rule, taker at 2 m"], rolls["retention"]["current"]
        )
        self.assertLess(rolls["wrong"]["path"], rolls["wrong"]["current"])
        self.assertIn("free kick", selectors.format_stress([rolls]))


WIDTH, HEIGHT = 200, 120
MATRIX = np.array([[0.5, 0.0, -5.0], [0.0, 0.5, -5.0], [0.0, 0.0, 1.0]])  # 2 px per metre


class ClipTest(unittest.TestCase):
    def test_only_usable_candidates_can_be_chosen_but_all_are_history(self) -> None:
        header = {"width": WIDTH, "height": HEIGHT, "roi": [0, 10, WIDTH, HEIGHT]}
        pitch = PitchFilter(CameraCalibration(Lens(WIDTH, HEIGHT, 0.0), {1: MATRIX, 2: None}))
        balls = [
            Detection((x - 3, y - 3, x + 3, y + 3), "ball", 0.9, "ball_model")
            for x, y in ((100, 60), (5, 60))
        ]
        spots, places = selectors.usable_spots(1, balls, header, pitch)
        self.assertEqual([spot.pixel for spot in spots], [(100.0, 60.0)])
        self.assertEqual(spots[0].place, (45.0, 25.0))
        self.assertEqual(places, [(45.0, 25.0), (-2.5, 25.0)])
        self.assertEqual(selectors.usable_spots(2, balls, header, pitch), ([], []))

    def clip(self) -> selectors.Clip:
        """The marked ball rolls beside a surer spare ball; frame 151 has no candidate."""
        calibration = CameraCalibration(
            Lens(WIDTH, HEIGHT, 0.0), {i: MATRIX for i in range(1, 201)}
        )
        frames, marks, places = [], {}, {}
        for t in range(200):
            ball = (10 + 0.2 * t, 30.0)
            pixel = (2 * ball[0] + 10, 70.0)
            frames.append([Spot(*ball, 0.7, pixel), Spot(80.0, 5.0, 0.9, (170.0, 20.0))])
            marks[t], places[t] = (pixel, "visible"), ball
        frames[150] = []
        return selectors.Clip(
            name="synthetic",
            frame_rate=FPS,
            frames=frames,
            history=selectors.sightings(frames, [[s.place for s in f] for f in frames], FPS),
            marks=marks,
            mark_places=places,
            people=[()] * 200,
            calibration=calibration,
            tracking={},
            margin=1.0,
        )

    def test_evaluates_hits_wrong_balls_and_filled_gaps_apart(self) -> None:
        clip = self.clip()
        choice = selectors.most_confident(clip.frames)
        row = selectors.evaluate(clip, choice, selectors.export_choice(choice, 200, FPS), set())
        self.assertEqual((row["hits"], row["wrong"], row["wrong_on_fixed_places"]), (0, 199, 199))

        choice, kept = selectors.run_path(clip, CONFIG, causal=False)
        row = selectors.evaluate(clip, choice, kept, {0, 150})
        self.assertEqual((row["hits"], row["wrong"]), (199, 0))
        self.assertEqual((row["filled"], row["filled_hits"]), (1, 1))  # not in the hits
        self.assertEqual(row["lost_from_current"], 1)

        # Without calibration there is no pixel to compare: the frame is not filled.
        matrices = {**clip.calibration.matrices, 151: None}
        clip.calibration = CameraCalibration(clip.calibration.lens, matrices)
        self.assertEqual(selectors.evaluate(clip, choice, kept, set())["filled"], 0)

    def test_a_ball_in_an_absent_frame_is_wrong(self) -> None:
        clip = self.clip()
        for t in (10, 150):
            clip.marks[t] = None, "absent"
        choice, kept = selectors.run_path(clip, CONFIG, causal=False)
        row = selectors.evaluate(clip, choice, kept, set())
        self.assertEqual((row["hits"], row["wrong"], row["recall"]), (198, 1, 1.0))
        self.assertEqual((row["filled"], row["filled_hits"]), (1, 0))

    def test_place_without_a_pixel_is_no_hit(self) -> None:
        horizon = np.array([[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.01, 1.0]])
        calibration = CameraCalibration(Lens(WIDTH, HEIGHT, 0.0), {1: horizon})
        # The inverse has w = 1 - 0.01 y, which is zero at y = 100.
        self.assertIsNone(selectors.to_pixel(calibration, 1, (10.0, 100.0)))

    def tracking(self, **ball: float) -> dict:
        player = {"id": 1, "type": "player", "team_id": 1, "x": 10.0, "y": 30.0}
        frames = [
            {"frame_id": t + 1, "timestamp": round((t + 1) / FPS, 3), "entities": [player]}
            for t in range(3)
        ]
        if ball:
            frames[0]["entities"] = [player, {"id": 0, "type": "ball", "team_id": None, **ball}]
        info = {
            "video_name": "synthetic.mp4",
            "frame_rate": FPS,
            "resolution": {"width": WIDTH, "height": HEIGHT},
        }
        return {"match_info": info, "frames": frames}

    def test_tracking_with_another_ball_follows_the_contract(self) -> None:
        payload = selectors.with_ball(self.tracking(x=50.0, y=50.0), {1: (10.0, 68.4)})
        report = validate_payload(payload)
        self.assertTrue(report.is_valid, [error.format() for error in report.errors])
        balls = [[e for e in f["entities"] if e["type"] == "ball"] for f in payload["frames"]]
        self.assertEqual(
            balls, [[], [{"id": 0, "type": "ball", "team_id": None, "x": 10.0, "y": 68.0}], []]
        )
        with self.assertRaises(ValueError):
            selectors.with_ball(self.tracking(), {1: (math.nan, 1.0)})
        with self.assertRaisesRegex(ValueError, "v1"):
            selectors.with_ball({"schema_version": 2, **self.tracking()}, {})

    def test_agreement_is_also_given_without_the_frames_of_nobody(self) -> None:
        found, truth = [None, None, 1, 2], [None, 1, 1, 1]
        self.assertEqual(
            selectors.agreement(found, truth),
            {"possession_agreement": 0.5, "possession_agreement_held": 1 / 3},
        )
        self.assertIsNone(selectors.agreement([None], [None])["possession_agreement_held"])

    def test_replay_is_compared_with_the_real_export(self) -> None:
        clip = self.clip()
        clip.frames = [[Spot(50.0, 50.0, 0.9)], [], []]
        clip.tracking = self.tracking(x=50.0, y=50.0)
        self.assertEqual(selectors.matches_export(clip), (3, 3))
        clip.tracking = self.tracking(x=60.0, y=50.0)
        self.assertEqual(selectors.matches_export(clip), (2, 3))

    def test_cross_tuning_uses_the_parameters_of_the_other_clip(self) -> None:
        clips = [replace(self.clip(), name=name) for name in ("a", "b")]
        own = {"a": PathConfig(floor=0.35), "b": PathConfig(floor=0.55)}
        row = {"f1": 0.5}

        class Pool:  # the grid itself is tested above
            def __init__(self, **_: object) -> None: ...
            def __enter__(self) -> Pool:
                return self

            def __exit__(self, *_: object) -> None: ...
            def map(self, _: object, clips: list) -> list:
                return [((own[c.name], [(CONFIG, row)]),) * 2 for c in clips]

        with mock.patch.object(selectors, "ProcessPoolExecutor", Pool):
            rows, _ = selectors.compare(clips)
        floors = {(r["clip"], r["selector"]): r["config"]["floor"] for r in rows if r["config"]}
        for name in ("path_causal", "path_whole"):
            self.assertEqual(floors["a", f"{name}/in-sample"], 0.35)
            self.assertEqual(floors["a", f"{name}/tuned on b"], 0.55)
            self.assertEqual(floors["b", f"{name}/tuned on a"], 0.35)

    def test_tuning_returns_the_best_of_the_grid(self) -> None:
        best, rows = selectors.tune(self.clip(), causal=False)
        self.assertEqual(len(rows), math.prod(len(v) for v in selectors.GRID.values()))
        top = max(row["f1"] for _, row in rows)
        self.assertEqual(next(row["f1"] for config, row in rows if config == best), top)


class InputTest(unittest.TestCase):
    def test_command_refuses_malformed_and_nan_files(self) -> None:
        digest = hashlib.sha256(b"video").hexdigest()
        size = {"width": WIDTH, "height": HEIGHT, "frame_count": 1}
        mark = {"frame": 1, "x": 5, "y": 5, "visibility": "visible"}
        marks = {"version": 1, "source": {"sha256": digest, **size}, "rows": [mark]}
        header = {
            "version": 1,
            "video_sha256": digest,
            **size,
            "roi": None,
            "ball_model_sha256": digest,
            "detection": asdict(DetectionConfig()),
            "device": "cpu",
            "versions": {},
        }
        good = json.dumps(header) + '\n{"frame": 1, "candidates": [[1, 1, 5, 5, 0.9]]}\n'
        other = json.dumps(header | {"video_sha256": "b" * 64}) + "\n" + good.split("\n")[1] + "\n"
        cases = {
            "NaN is not a valid number": good.replace("0.9", "NaN"),
            "Invalid JSON": good.replace("[[1", "[[1,,"),
            "different videos": other,
            "camera_calibration.json": good,  # everything is fine until the missing run
        }
        for message, content in cases.items():
            with self.subTest(message), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                (root / "marks.json").write_text(json.dumps(marks), encoding="utf-8")
                (root / "clip.jsonl").write_bytes(content.encode())
                errors = io.StringIO()
                with contextlib.redirect_stderr(errors):
                    code = selectors.main(
                        ["clips", "--clip"]
                        + [str(root / name) for name in ("marks.json", "clip.jsonl", "run")]
                    )
                self.assertEqual(code, 1)
                self.assertIn(message, errors.getvalue())


if __name__ == "__main__":
    unittest.main()
