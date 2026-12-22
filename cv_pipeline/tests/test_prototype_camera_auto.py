"""Synthetic checks of the TA-221 research prototype: every expected value is known."""

import argparse
import json
import math
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import prototype_camera_auto as auto

from camera_motion import Lens
from field_model import FIELD_POINTS
from video_io import FrameMask, PixelRect

SIZE = (1920, 1200)
POSITION = np.array([54.0, 142.0, 50.0])
LENS = Lens(*SIZE, -0.03)
MIDFIELD = np.array([*np.radians([5.0, 26.0, -0.2]), math.log(3150)])
LEFT_AREA = np.array([*np.radians([-15.0, 24.0, 0.2]), math.log(3400)])
EMPTY = np.empty((0, 2))


def draw_lines(view, lens=LENS, position=POSITION) -> np.ndarray:
    """White-line evidence of a pose, drawn from the pitch model."""
    image = np.zeros((SIZE[1], SIZE[0]), np.uint8)
    camera = auto.camera_of(position, view, lens)
    template = auto.pitch_template(0.25)
    ends = [template.points + s * 0.13 * template.tangents for s in (-1, 1)]
    ideal = [auto.project_metres(camera, e)[0] for e in ends]
    near = np.all([np.abs(p - (960, 600)).max(axis=1) < 1500 for p in ideal], axis=0)
    a, b = (np.rint(lens.distort(p[near]) * 16).astype(int) for p in ideal)
    for start, end in zip(a.tolist(), b.tolist(), strict=True):
        cv2.line(image, start, end, 200, 3, cv2.LINE_AA, 4)
    return image


def evidence(view, index=1, noise=0.0, tracks=(EMPTY, EMPTY)) -> auto.Evidence:
    camera, rng = auto.camera_of(POSITION, view, LENS), np.random.default_rng(index)

    def seen(metres):
        pixels = LENS.distort(auto.project_metres(camera, np.asarray(metres, float))[0])
        inside = ((pixels > 0) & (pixels < SIZE)).all(axis=1)
        return pixels + rng.normal(0, noise, pixels.shape), inside

    metres = np.array(list(auto.LANDMARKS.values()))
    pixels, inside = seen(metres)
    angles = np.radians([20, 60, 120, 160, 200, 340])
    circle, on_image = seen(np.c_[52.5 + 9.15 * np.cos(angles), 34 + 9.15 * np.sin(angles)])
    return auto.Evidence(
        index, draw_lines(view), tracks, (pixels[inside], metres[inside]), circle[on_image]
    )


def turned(view, degrees: float) -> np.ndarray:
    return view + np.array([math.radians(degrees), 0, 0, 0])


def worst_metres(first, second) -> float:
    cameras = (auto.camera_of(POSITION, v, LENS) for v in (first, second))
    return float(auto.ground_difference(*cameras, LENS).max())


class InputTest(unittest.TestCase):
    def test_invalid_landmarks_are_refused(self):
        for bad in (
            [],
            {"2": [1, 2]},
            {"x": [1, 2, 0.5]},
            {"2": [float("nan"), 2, 0.5]},
            {"2": [1, 1e9, 0.5]},
            {"2": [1, 2, True]},
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                auto.parse_landmarks(bad, SIZE)

    def test_weak_and_unknown_ids_are_ignored(self):
        points = {"2": [10, 20, 0.9], "29": [1, 1, 0.1], "7": [5, 5, 0.9], "38": [3, 4, 0.9]}
        (pixels, metres), circle = auto.parse_landmarks(points, SIZE)
        self.assertEqual(pixels.tolist(), [[10, 20]])
        self.assertEqual(metres.tolist(), [[52.5, 0]])
        self.assertEqual(circle.tolist(), [[3, 4]])

    def test_records_must_be_consecutive_and_complete(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "d.jsonl"
            for indices in ((1, 3), (1,), (True, 2)):
                rows = [json.dumps({"frame_index": i, "pnl_points": {}}) for i in indices]
                path.write_text("\n".join(rows), encoding="utf-8")
                with self.subTest(indices=indices), self.assertRaises(ValueError):
                    auto.load_landmarks(path, 2, SIZE)

    def test_saved_camera_is_validated(self):
        good = {"position": [54, 142, 50], "k1": -0.03, "size": list(SIZE)}
        self.assertEqual(auto.parse_camera(good, SIZE)[1], LENS)
        for change in (
            {"position": [54, 142, -50]},
            {"position": [54, 142, float("inf")]},
            {"position": "54"},
            {"k1": 3},
            {"size": [10, 10]},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                auto.parse_camera(good | change, SIZE)

    def test_landmark_positions_exist_in_the_pitch_model(self):
        known = {p.metre for p in FIELD_POINTS.values()}
        self.assertLessEqual(set(auto.LANDMARKS.values()), known)
        self.assertFalse(set(auto.LANDMARKS) & set(auto.CIRCLE_IDS))


class PoseTest(unittest.TestCase):
    def test_landmarks_give_the_pose_without_a_start(self):
        found = auto.view_from_landmarks(evidence(MIDFIELD), POSITION, LENS)
        self.assertLess(worst_metres(MIDFIELD, found), 0.05)

    def test_points_on_a_single_line_are_not_enough(self):
        e = evidence(MIDFIELD)
        line = e.landmarks[1][:, 0] == 52.5
        only = replace(e, landmarks=tuple(v[line] for v in e.landmarks), circle=EMPTY)
        self.assertIsNone(auto.view_from_landmarks(only, POSITION, LENS))

    def test_white_lines_correct_biased_landmarks(self):
        e = evidence(MIDFIELD)
        e = replace(e, landmarks=(e.landmarks[0] + (5, -4), e.landmarks[1]), circle=e.circle + 4)
        start = auto.view_from_landmarks(e, POSITION, LENS)
        self.assertGreater(worst_metres(MIDFIELD, start), 0.3)
        found, quality = auto.refine(e, POSITION, start, LENS)
        self.assertTrue(quality.accepted)
        self.assertLess(worst_metres(MIDFIELD, found), 0.15)

    def test_only_the_area_is_enough_when_the_position_is_known(self):
        e = replace(evidence(LEFT_AREA), landmarks=(EMPTY, EMPTY), circle=EMPTY)
        camera = auto.camera_of(POSITION, LEFT_AREA, LENS)
        e = auto.without_midfield(e, camera, LENS)
        found = auto.relocate(e, POSITION, LENS)
        self.assertIsNotNone(found)
        self.assertLess(worst_metres(LEFT_AREA, found[0]), 0.2)

    def test_nothing_is_invented_on_an_empty_frame(self):
        blank = auto.Evidence(
            1, np.zeros((SIZE[1], SIZE[0]), np.uint8), (EMPTY, EMPTY), (EMPTY, EMPTY), EMPTY
        )
        views, _, _, motions = auto.solve_frames(iter([blank]), POSITION, LENS)
        self.assertEqual((views, motions), ({}, {1: None}))

    def test_one_line_alone_is_refused(self):
        e = evidence(MIDFIELD)
        lines = np.zeros_like(e.lines)
        lines[:, 640:760] = e.lines[:, 640:760]  # the halfway line and a bit of the circle
        quality = auto.measure_quality(replace(e, lines=lines), POSITION, MIDFIELD, LENS)
        self.assertFalse(quality.accepted)


class PositionTest(unittest.TestCase):
    def test_position_and_lens_are_recovered(self):
        frames = []
        for i in range(12):
            change = [math.radians(i - 6), math.radians(i % 3 - 1), 0, 0.02 * (i % 4)]
            view = MIDFIELD + np.array(change)
            frames.append(evidence(view, i + 1, noise=1.5))
        found = auto.estimate_position(frames, SIZE)
        self.assertLess(np.linalg.norm(np.array(found["position"]) - POSITION), 0.6)
        self.assertAlmostEqual(found["k1"], LENS.k1, delta=0.004)

    def test_position_is_found_with_white_lines_only(self):
        frames = []
        for i, start in enumerate((MIDFIELD, LEFT_AREA, MIDFIELD, LEFT_AREA, MIDFIELD)):
            e = evidence(turned(start, 2.0 * i - 4), i + 1)
            frames.append(replace(e, landmarks=(EMPTY, EMPTY), circle=EMPTY))
        with mock.patch.object(auto, "LINE_STARTS", auto.LINE_STARTS[:1]):
            found = auto.estimate_position_from_lines(frames, SIZE)
        self.assertLess(np.linalg.norm(np.array(found["position"]) - POSITION), 0.6)
        self.assertAlmostEqual(found["k1"], LENS.k1, delta=0.004)

    def test_clip_without_midfield_asks_for_a_known_camera(self):
        frames = [
            replace(evidence(LEFT_AREA, i), landmarks=(EMPTY, EMPTY), circle=EMPTY) for i in (1, 2)
        ]
        with self.assertRaisesRegex(ValueError, "--camera"):
            auto.estimate_position(frames, SIZE)


class TimeTest(unittest.TestCase):
    def setUp(self):
        self.mask = FrameMask(roi=PixelRect(0, 0, *SIZE))
        self.estimator = auto.make_estimator(SIZE, self.mask, LENS)
        self.views = {i: turned(MIDFIELD, 0.05 * i) for i in range(1, 61)}

    def motions(self):
        grid = np.stack(np.meshgrid(np.linspace(100, 1800, 9), np.linspace(250, 1100, 7)), -1)
        grid, found = grid.reshape(-1, 2), {1: None}
        for i in range(2, 61):
            old, new = (auto.camera_of(POSITION, self.views[k], LENS) for k in (i - 1, i))
            moved = auto.project_metres(new, old.to_ground(LENS.undistort(grid)))[0]
            tracks = (grid.astype(np.float32), LENS.distort(moved).astype(np.float32))
            found[i] = auto.ground_motion(tracks, LENS)
        return found

    def test_isolated_jump_is_refused_and_not_filled(self):
        motions = self.motions()
        self.views[30] = turned(self.views[30], 0.6)
        results, errors = auto.check_time(self.estimator, self.views, POSITION, LENS, motions, 60)
        self.assertGreater(errors[29], 1.0)
        self.assertEqual([r.frame_index for r in results if r.matrix is None], [30])
        summary = auto.summarise(results, errors, 30.0)
        self.assertEqual((summary["accepted"], summary["longest_gap_frames"]), (59, 1))

    def test_frame_without_any_measured_neighbour_is_refused(self):
        motions = self.motions() | {30: None, 31: None}
        results, _ = auto.check_time(self.estimator, self.views, POSITION, LENS, motions, 60)
        self.assertEqual([r.frame_index for r in results if r.matrix is None], [30])

    def test_limits_are_the_ones_of_the_pipeline(self):
        self.assertEqual(self.estimator.config, auto.CameraMotionConfig(lens_k1=LENS.k1))

    def test_compare_keeps_the_poses_and_reports_each_measure_apart(self):
        grass = self.motions()
        orb = [{"index": i, "motion": m} for i, m in grass.items()]
        shift = np.array([[1.0, 0, 60], [0, 1, 0], [0, 0, 1]])
        orb[29] = {"index": 30, "motion": shift @ grass[30]}
        stream = [auto.Evidence(i, None, (i, i), (EMPTY, EMPTY), EMPTY) for i in grass]
        clip = {"size": SIZE, "frames": 60, "video_sha256": "synthetic"}
        frames = [{"frame_index": i, "view": v.tolist()} for i, v in self.views.items()]
        with tempfile.TemporaryDirectory() as folder:
            args = argparse.Namespace(
                output=Path(folder), work=Path(folder), matches=Path(folder), fps=30.0
            )
            path = Path(folder) / "camera_calibration.json"
            auto.write_calibration(path, clip, POSITION, LENS, frames)
            with (
                mock.patch("prototype_camera_motion_3d.load_matches", return_value=orb),
                mock.patch("prototype_camera_motion_3d.lens_motion", side_effect=lambda m, *_: m),
                mock.patch.object(auto, "read_evidence", return_value=stream),
                mock.patch.object(auto, "ground_motion", side_effect=lambda t, _: grass[t[0]]),
            ):
                report = auto.compare(args, clip, {}, self.mask)
                with self.assertRaises(ValueError):
                    auto.compare(args, clip | {"video_sha256": "other"}, {}, self.mask)
        self.assertEqual(report["limit_m"], 0.2)
        self.assertEqual(report["grass_tracks"]["accepted"], 60)
        self.assertEqual(report["orb"]["steps_above_limit"], 1)
        self.assertLess(report["orb"]["accepted"], 60)

    def test_follow_uses_the_motion_of_the_grass(self):
        old, new = (auto.camera_of(POSITION, self.views[k], LENS) for k in (1, 20))
        metres = np.c_[np.linspace(40, 65, 60), np.tile([10, 30, 50], 20)]
        tracks = [LENS.distort(auto.project_metres(c, metres)[0]) for c in (old, new)]
        found = auto.follow(self.views[1], tracks, POSITION, LENS)
        self.assertLess(worst_metres(self.views[20], found), 0.02)


class VideoTest(unittest.TestCase):
    def picture(self, shift=0):
        image = np.full((400, 640, 3), (60, 140, 60), np.uint8)
        noise = np.random.default_rng(1).integers(0, 30, (400, 640, 1), np.uint8)
        image = np.roll(image + noise, shift, axis=1)
        cv2.line(image, (300 + shift, 0), (300 + shift, 399), (240, 240, 240), 4)
        image[:80] = 230  # stands
        return image

    def test_only_marks_surrounded_by_grass_survive(self):
        mask = FrameMask(roi=PixelRect(0, 0, 640, 300))
        found = auto.white_lines(self.picture(), mask)
        self.assertGreater(found[200, 300], 60)
        self.assertEqual(found[:70].max(), 0)
        self.assertEqual(found[300:].max(), 0)

    def test_extract_and_read_back(self):
        frames = [(1, self.picture()), (2, self.picture(6))]
        mask = FrameMask(roi=PixelRect(0, 0, 640, 400))
        with tempfile.TemporaryDirectory() as folder:
            video = Path(folder) / "clip.bin"
            video.write_bytes(b"synthetic")
            stream = mock.MagicMock()
            stream.__enter__.return_value = iter(frames)
            with mock.patch.object(auto, "open_frames", return_value=stream):
                auto.extract(video, Path(folder), mask)
            clip = auto.load_clip(Path(folder))
            self.assertEqual((clip["frames"], clip["size"]), (2, (640, 400)))
            landmarks = {i: ((EMPTY, EMPTY), EMPTY) for i in (1, 2)}
            first, second = auto.read_evidence(Path(folder), landmarks)
        self.assertEqual(len(first.tracks[0]), 0)
        np.testing.assert_array_equal(first.lines, auto.white_lines(frames[0][1], mask))
        moved = np.median(second.tracks[1] - second.tracks[0], axis=0)
        np.testing.assert_allclose(moved, [6, 0], atol=0.3)


if __name__ == "__main__":
    unittest.main()
