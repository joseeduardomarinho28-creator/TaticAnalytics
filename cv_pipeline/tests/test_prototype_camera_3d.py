"""Synthetic checks of the TA-218 research prototype: every expected value is known."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from prototype_camera_3d import (
    GRAVITY,
    Camera,
    View,
    _flight,
    ball_from_contacts,
    camera_from_homography,
    fit_ball_flight,
    fit_lens,
    fit_shared_position,
    rotation_angles,
    rotation_matrix,
)
from prototype_camera_motion_3d import (
    BAR_HEIGHT,
    GOAL_X,
    Lens,
    bright_line_height,
    cameras_from_report,
    fit_rotation_zoom,
    lens_motion,
    measure_players,
    physical_frame,
    project,
)

SIZE = (1920, 1200)
CENTRE = (960.0, 600.0)
POSITION = np.array([54.0, 141.0, 49.0])
CLICKS = np.array(
    [
        [52.5, 0, 0],
        [52.5, 68, 0],
        [52.5, 24.85, 0],
        [52.5, 43.15, 0],
        [88.5, 13.84, 0],
        [88.5, 54.16, 0],
        [88.5, 26.69, 0],
        [88.5, 41.31, 0],
    ]
)


def camera(pan=5.0, tilt=26.0, roll=-0.2, focal=3200.0) -> Camera:
    return Camera(focal, rotation_matrix(*np.radians([pan, tilt, roll])), POSITION, CENTRE)


class CameraModelTest(unittest.TestCase):
    def test_axes_match_the_field_contract(self):
        cam = camera(pan=0, roll=0)
        base = cam.project([[52.5, 34, 0]])[0]
        right, near, above = cam.project([[62.5, 34, 0], [52.5, 44, 0], [52.5, 34, 2]])
        self.assertGreater(right[0], base[0])
        self.assertGreater(near[1], base[1])
        self.assertLess(above[1], base[1])
        self.assertAlmostEqual(np.linalg.det(cam.rotation), 1)

    def test_angles_round_trip(self):
        angles = np.radians([-14.0, 24.0, 0.6])
        np.testing.assert_allclose(rotation_angles(rotation_matrix(*angles)), angles, atol=1e-12)

    def test_homography_gives_back_the_camera(self):
        truth = camera()
        found, focals = camera_from_homography(truth.ground_homography(), CENTRE)
        np.testing.assert_allclose(found.position, POSITION, atol=1e-5)
        np.testing.assert_allclose(focals, 3200, rtol=1e-6)
        np.testing.assert_allclose(found.rotation, truth.rotation, atol=1e-8)

    def test_ground_and_height_are_recovered(self):
        cam = camera()
        foot, top = cam.project([[70, 40, 0], [70, 40, 1.85]])
        np.testing.assert_allclose(cam.to_ground(foot)[0], [70, 40], atol=1e-8)
        self.assertAlmostEqual(cam.height_above(foot, top), 1.85, places=8)

    def test_a_jump_is_read_as_a_wrong_position(self):
        cam = camera()
        foot, top = cam.project([[52.5, 34, 0.5], [52.5, 34, 2.35]])
        moved = cam.to_ground(foot)[0] - [52.5, 34]
        self.assertLess(moved[1], -0.9)  # half a metre up looks like a metre away
        self.assertGreater(cam.height_above(foot, top), 1.85)


class SharedPositionTest(unittest.TestCase):
    def views(self, lens: Lens, noise: float = 0.0) -> tuple[list[View], list[Camera]]:
        rng = np.random.default_rng(3)
        cams = [camera(p, t, r, f) for p, t, r, f in ((4, 26, -0.2, 3150), (8, 25, 0, 3330))]
        mirrored = CLICKS * [-1, 1, 1] + [105, 0, 0]
        cams.append(camera(-6, 25.5, -0.3, 3400))
        views = [
            View(i, lens.distort(c.project(m)) + rng.normal(0, noise, (8, 2)), m)
            for i, (c, m) in enumerate(zip(cams, (CLICKS, CLICKS, mirrored), strict=True))
        ]
        return views, cams

    def test_exact_clicks_recover_every_parameter(self):
        views, cams = self.views(Lens(*SIZE, 0.0))
        bundle = fit_shared_position(views, CENTRE)
        for i, truth in enumerate(cams):
            np.testing.assert_allclose(bundle.cameras[i].position, POSITION, atol=1e-3)
            self.assertAlmostEqual(bundle.cameras[i].focal, truth.focal, delta=0.05)

    def test_noisy_clicks_stay_within_the_reported_uncertainty(self):
        views, _ = self.views(Lens(*SIZE, 0.0), noise=1.0)
        bundle = fit_shared_position(views, CENTRE)
        error = np.abs(bundle.cameras[0].position - POSITION)
        self.assertTrue((error < 4 * bundle.position_std).all())
        self.assertAlmostEqual(bundle.sigma_px, 1.0, delta=0.4)

    def test_lens_is_recovered(self):
        views, _ = self.views(Lens(*SIZE, -0.03))
        lens, bundle = fit_lens(views, SIZE)
        self.assertAlmostEqual(lens.k1, -0.03, delta=0.001)
        np.testing.assert_allclose(bundle.cameras[0].position, POSITION, atol=0.1)


class BallTest(unittest.TestCase):
    def test_flight_is_recovered_from_a_moving_camera(self):
        times = np.arange(0, 1.2, 1 / 30)
        state = np.array([50.0, 30.0, 0.11, 12.0, 6.0, 5.5])
        points = _flight(state, times, 0.0)
        cams = [camera(pan=5 + 3 * t, focal=3200 + 50 * t) for t in times]
        pixels = np.array([c.project(p)[0] for c, p in zip(cams, points, strict=True)])
        found, residual = fit_ball_flight(cams, times, pixels)
        np.testing.assert_allclose(found, state, atol=1e-3)
        self.assertLess(np.abs(residual).max(), 1e-4)

    def test_contacts_give_the_peak_from_the_time(self):
        cam = camera()
        first, last = cam.project([[40, 30, 0], [60, 35, 0]])
        start, end, peak = ball_from_contacts(first, last, 1.0, cam)
        np.testing.assert_allclose([*start, *end], [40, 30, 60, 35], atol=1e-6)
        self.assertAlmostEqual(peak, GRAVITY / 8)

    def test_drag_free_integration_matches_the_closed_form(self):
        times = np.array([0.0, 0.5, 1.0])
        state = np.array([0, 0, 1, 10, 0, 5.0])
        np.testing.assert_allclose(
            _flight(state, times, 1e-12), _flight(state, times, 0.0), atol=1e-6
        )


class MotionTest(unittest.TestCase):
    def pairs(self, known: Camera, target: Camera):
        rng = np.random.default_rng(5)
        ground = np.c_[rng.uniform(35, 75, 60), rng.uniform(5, 60, 60), np.zeros(60)]
        stands = np.c_[rng.uniform(35, 75, 60), rng.uniform(-40, -10, 60), rng.uniform(2, 15, 60)]
        points = np.r_[ground, stands]
        return known.project(points), target.project(points)

    def test_off_plane_matches_are_valid_and_outliers_are_tolerated(self):
        known, target = camera(4), camera(6, 25, -0.1, 3300)
        source, seen = self.pairs(known, target)
        seen[::10] += 40
        found = fit_rotation_zoom([(known, source, seen, 1.0)])
        self.assertAlmostEqual(found.focal, 3300, delta=1)
        np.testing.assert_allclose(found.project(CLICKS), target.project(CLICKS), atol=0.3)

    def test_frame_between_two_keyframes(self):
        before, after, truth = camera(4), camera(8, 25), camera(6, 25.5)
        pairs = {1: self.pairs(before, truth), 11: self.pairs(after, truth)}
        lens = Lens(*SIZE, 0.0)
        joint, sides, _ = physical_frame(5, pairs, {1: before, 11: after}, lens)
        self.assertEqual([s.keyframe_index for s in sides], [1, 11])
        np.testing.assert_allclose(joint.project(CLICKS), truth.project(CLICKS), atol=0.05)

    def test_lens_motion_keeps_the_same_pixels(self):
        lens = Lens(*SIZE, -0.03)
        motion = np.array([[1, 0.001, 4], [-0.001, 1, 2], [0, 0, 1.0]])
        grid = np.stack(np.meshgrid(np.linspace(0, 1919, 9), np.linspace(0, 1199, 7)), -1)
        grid = grid.reshape(-1, 2)
        converted = project(lens_motion(motion, lens, grid), lens.undistort(grid))
        np.testing.assert_allclose(lens.distort(converted), project(motion, grid), atol=0.1)

    def test_crossbar_height_is_measured_on_a_drawn_goal(self):
        cam = camera(pan=-14, tilt=24.3, focal=3500)
        lens = Lens(*SIZE, -0.02)
        image = np.full((SIZE[1], SIZE[0], 3), 80, np.uint8)
        ends = [[GOAL_X, 30.34, BAR_HEIGHT], [GOAL_X, 37.66, BAR_HEIGHT]]
        a, b = np.rint(lens.distort(cam.project(ends)) * 16).astype(int)
        cv2.line(image, a.tolist(), b.tolist(), (250, 250, 250), 4, cv2.LINE_AA, 4)
        found = bright_line_height(image, cam, lens, GOAL_X, 34.0, 1.8, 3.2)
        self.assertAlmostEqual(found, BAR_HEIGHT, delta=0.03)
        blank = np.full_like(image, 80)
        self.assertIsNone(bright_line_height(blank, cam, lens, GOAL_X, 34.0, 1.8, 3.2))

    def test_player_boxes_become_heights(self):
        cam, lens = camera(), Lens(*SIZE, -0.02)
        boxes = {}
        for index in range(1, 13):
            (x, y2), (_, y1) = lens.distort(cam.project([[52.5, 30 + index, h] for h in (0, 1.8)]))
            boxes[str(index)] = {"4": [x - 9, y1, x + 9, y2, 1]}
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "batch_000001_000012.json").write_text(json.dumps(boxes))
            found = measure_players(Path(folder), dict.fromkeys(range(1, 13), cam), lens, 1)
        self.assertEqual(found["per_track_median_m"]["n"], 1)
        self.assertAlmostEqual(found["per_track_median_m"]["median"], 1.8, delta=0.02)

    def test_cameras_survive_the_json_report(self):
        cam = camera()
        report = {
            "size": list(SIZE),
            "k1": -0.02,
            "position_x_y_height": POSITION.tolist(),
            "frames": {"7": [cam.focal, *np.degrees(rotation_angles(cam.rotation))]},
        }
        cameras, lens = cameras_from_report(report)
        self.assertEqual(lens.k1, -0.02)
        np.testing.assert_allclose(cameras[7].matrix, cam.matrix, atol=1e-6)


if __name__ == "__main__":
    unittest.main()
