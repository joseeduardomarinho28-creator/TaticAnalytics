from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from tracker_fixtures import TrackerYamlFixtureMixin

from config import PipelineConfig, TeamConfig, TrackingConfig
from exporter import FrameObservation, export_tracking_json
from models import Detection, Track, TrackState
from team_classifier import (
    BALL_COLOR,
    REFEREE_COLOR,
    TEAM_1_COLOR,
    TEAM_2_COLOR,
    TeamClassifier,
    annotate_team_frame,
    classify_video,
    extract_color_feature,
    extract_jersey_crop,
    feature_to_hsv_bgr,
    fit_two_means,
    is_fit_candidate,
    is_team_entity,
    main,
    resolve_entity_type,
)
from validate_output import validate_payload

SCALE = np.diag([0.1, 0.1, 1.0])


def _hsv_to_bgr(h_cv: int, s_cv: int, v_cv: int) -> tuple[int, int, int]:
    bgr = cv2.cvtColor(np.uint8([[[h_cv, s_cv, v_cv]]]), cv2.COLOR_HSV2BGR)[0, 0]
    return int(bgr[0]), int(bgr[1]), int(bgr[2])


def _draw_player(
    frame: np.ndarray,
    box: tuple[int, int, int, int],
    *,
    jersey_bgr: tuple[int, int, int],
    shorts_bgr: tuple[int, int, int] = (20, 20, 20),
    border_bgr: tuple[int, int, int] = (45, 130, 50),
) -> None:
    """Paint a synthetic player with distinct grass border, torso jersey, and shorts."""
    x1, y1, x2, y2 = box
    h = y2 - y1
    w = x2 - x1
    frame[y1:y2, x1:x2] = border_bgr
    jx1 = x1 + round(0.15 * w)
    jx2 = x2 - round(0.15 * w)
    jy1 = y1 + round(0.18 * h)
    jy2 = y1 + round(0.55 * h)
    frame[jy1:jy2, jx1:jx2] = jersey_bgr
    frame[jy2:y2, jx1:jx2] = shorts_bgr


def _track(
    tid: int,
    box: tuple[float, float, float, float],
    class_name: str = "player",
    state: TrackState = TrackState.CONFIRMED,
) -> Track:
    return Track(tid, Detection(box, class_name, 0.9, "fixture"), state)


def _boxes(xyxy: list[list[float]], cls: list[int], conf: list[float], ids: list[float] | None):
    return SimpleNamespace(
        xyxy=np.asarray(xyxy, dtype=np.float32),
        cls=np.asarray(cls, dtype=np.float32),
        conf=np.asarray(conf, dtype=np.float32),
        id=None if ids is None else np.asarray(ids, dtype=np.float32),
    )


class _FakeDetector:
    """Scripted Ultralytics-like detector for offline video classification tests."""

    def __init__(self, responses: list[Any], *, names: dict[int, str] | None = None) -> None:
        self.responses = list(responses)
        self.names = names or {0: "ball", 1: "goalkeeper", 2: "player", 3: "referee"}
        self.predictor: Any = None
        self._idx = 0
        self.calls = 0
        self.agnostic_nms: list[bool] = []

    def track(self, source: np.ndarray, **kwargs: Any) -> list[Any]:
        self.agnostic_nms.append(kwargs["agnostic_nms"])
        if self.predictor is None or not hasattr(self.predictor, "trackers"):
            self.predictor = SimpleNamespace(trackers=[str(kwargs["tracker"])], vid_path=[None])
            self._idx = 0
        self.calls += 1
        boxes = self.responses[self._idx] if self._idx < len(self.responses) else None
        self._idx += 1
        return [SimpleNamespace(names=self.names, boxes=boxes)]


class JerseyCropAndFeatureTest(unittest.TestCase):
    def test_crop_selects_torso_and_discards_grass_and_shorts(self) -> None:
        frame = np.full((120, 120, 3), (45, 130, 50), dtype=np.uint8)
        red_bgr = (20, 20, 220)
        _draw_player(frame, (20, 10, 60, 110), jersey_bgr=red_bgr, shorts_bgr=(240, 240, 240))

        crop = extract_jersey_crop(frame, (20.0, 10.0, 60.0, 110.0))
        self.assertEqual((30, 24, 3), crop.shape)
        self.assertTrue(np.all(crop == np.array(red_bgr, dtype=np.uint8)))

    def test_crop_handles_frame_boundaries_tiny_and_outside_boxes(self) -> None:
        frame = np.full((60, 80, 3), (10, 200, 10), dtype=np.uint8)
        tiny_crop = extract_jersey_crop(frame, (10.0, 10.0, 11.0, 11.0))
        self.assertGreater(tiny_crop.size, 0)

        outside = extract_jersey_crop(frame, (100.0, 100.0, 120.0, 140.0))
        self.assertEqual(0, outside.size)
        self.assertIsNone(extract_color_feature(outside))

    def test_circular_hue_groups_red_wraparound_together(self) -> None:
        red_low = np.full((10, 10, 3), _hsv_to_bgr(2, 220, 220), dtype=np.uint8)
        red_high = np.full((10, 10, 3), _hsv_to_bgr(178, 220, 220), dtype=np.uint8)
        blue = np.full((10, 10, 3), _hsv_to_bgr(115, 220, 220), dtype=np.uint8)

        f_red_low = extract_color_feature(red_low)
        f_red_high = extract_color_feature(red_high)
        f_blue = extract_color_feature(blue)
        assert f_red_low is not None and f_red_high is not None and f_blue is not None

        dist_reds = float(np.linalg.norm(f_red_low - f_red_high))
        dist_red_blue = float(np.linalg.norm(f_red_low - f_blue))
        self.assertLess(dist_reds, 0.15)
        self.assertGreater(dist_red_blue, 1.0)

        samples = np.vstack([f_red_low, f_red_high, f_red_low, f_red_high, f_blue, f_blue])
        _, labels, _ = fit_two_means(samples)
        self.assertEqual(labels[0], labels[1])
        self.assertNotEqual(labels[0], labels[4])

    def test_separates_white_vs_green_and_tolerates_shadow(self) -> None:
        white_sun = extract_color_feature(
            np.full((10, 10, 3), _hsv_to_bgr(95, 25, 220), dtype=np.uint8)
        )
        white_shadow = extract_color_feature(
            np.full((10, 10, 3), _hsv_to_bgr(95, 30, 165), dtype=np.uint8)
        )
        green_sun = extract_color_feature(
            np.full((10, 10, 3), _hsv_to_bgr(45, 115, 130), dtype=np.uint8)
        )
        green_shadow = extract_color_feature(
            np.full((10, 10, 3), _hsv_to_bgr(45, 110, 95), dtype=np.uint8)
        )
        assert (
            white_sun is not None
            and white_shadow is not None
            and green_sun is not None
            and green_shadow is not None
        )
        samples = np.vstack([white_sun, white_shadow, green_sun, green_shadow])
        _, labels, _ = fit_two_means(samples)
        self.assertEqual(labels[0], labels[1])
        self.assertEqual(labels[2], labels[3])
        self.assertNotEqual(labels[0], labels[2])

    def test_feature_to_hsv_bgr_roundtrip_is_reasonable(self) -> None:
        feat = extract_color_feature(np.full((8, 8, 3), _hsv_to_bgr(120, 230, 200), dtype=np.uint8))
        assert feat is not None
        (h_deg, sat, val), bgr = feature_to_hsv_bgr(feat)
        self.assertAlmostEqual(240.0, h_deg, delta=5.0)
        self.assertGreater(sat, 0.8)
        self.assertGreater(val, 0.7)
        self.assertGreater(bgr[0], bgr[2])  # blue dominates red


class TwoMeansTest(unittest.TestCase):
    def test_is_deterministic_under_input_permutation(self) -> None:
        cluster_a = np.array([[0.8, 0.05, 0.5], [0.78, -0.04, 0.48], [0.82, 0.02, 0.51]])
        cluster_b = np.array([[-0.5, -0.6, 0.45], [-0.48, -0.58, 0.44], [-0.52, -0.62, 0.47]])
        ordered = np.vstack([cluster_a, cluster_b])
        shuffled = ordered[[4, 1, 5, 0, 3, 2]]

        c1, _, inertia1 = fit_two_means(ordered)
        c2, _, inertia2 = fit_two_means(shuffled)
        np.testing.assert_allclose(c1, c2, atol=1e-6)
        self.assertAlmostEqual(inertia1, inertia2, places=6)

    def test_handles_identical_samples_without_nan(self) -> None:
        identical = np.full((6, 3), 0.3, dtype=np.float64)
        centroids, labels, inertia = fit_two_means(identical)
        self.assertTrue(np.all(np.isfinite(centroids)))
        self.assertEqual(0.0, inertia)
        self.assertEqual((6,), labels.shape)

    def test_rejects_insufficient_or_nonfinite_inputs(self) -> None:
        with self.assertRaisesRegex(ValueError, "at least 2"):
            fit_two_means(np.array([[0.1, 0.2, 0.3]]))
        with self.assertRaisesRegex(ValueError, "finite"):
            fit_two_means(np.array([[0.1, float("nan"), 0.3], [0.2, 0.3, 0.4]]))

    def test_fit_two_means_rejects_vivid_outlier_cluster_and_preserves_both_teams(self) -> None:
        rng = np.random.default_rng(0)
        white = rng.normal([-0.0257, 0.0521, 0.3336], 0.02, (300, 3))
        green = rng.normal([0.1036, 0.3725, 0.2778], 0.02, (300, 3))
        outliers = {
            "pink": np.tile([0.75, -0.45, 0.54], (30, 1)),
            "blue": np.tile([-0.55, -0.68, 0.52], (30, 1)),
            "purple": np.tile([0.15, -0.77, 0.47], (30, 1)),
            "orange": np.tile([0.74, 0.27, 0.54], (30, 1)),
        }
        for name, outlier in outliers.items():
            with self.subTest(outlier=name):
                samples = np.vstack([white, green, outlier])
                _, labels, _ = fit_two_means(samples)
                self.assertEqual((630,), labels.shape)
                white_labels = set(int(v) for v in labels[:300])
                green_labels = set(int(v) for v in labels[300:600])
                self.assertEqual(1, len(white_labels))
                self.assertEqual(1, len(green_labels))
                self.assertNotEqual(white_labels, green_labels)

    def test_fit_two_means_handles_multiple_distinct_vivid_outliers(self) -> None:
        rng = np.random.default_rng(7)
        white = rng.normal([-0.0257, 0.0521, 0.3336], 0.02, (300, 3))
        green = rng.normal([0.1036, 0.3725, 0.2778], 0.02, (300, 3))
        pink_gk = np.tile([0.75, -0.45, 0.54], (30, 1))
        blue_bib = np.tile([-0.55, -0.68, 0.52], (30, 1))
        orange_bib = np.tile([0.74, 0.27, 0.54], (30, 1))

        samples = np.vstack([white, green, pink_gk, blue_bib, orange_bib])
        _, labels, _ = fit_two_means(samples)
        white_labels = set(int(v) for v in labels[:300])
        green_labels = set(int(v) for v in labels[300:600])
        self.assertEqual(1, len(white_labels))
        self.assertEqual(1, len(green_labels))
        self.assertNotEqual(white_labels, green_labels)


class TeamClassifierBehaviourTest(unittest.TestCase):
    def test_entity_role_rules(self) -> None:
        self.assertEqual("player", resolve_entity_type("person"))
        self.assertEqual("referee", resolve_entity_type("person", "referee"))
        self.assertEqual("player", resolve_entity_type("goalkeeper"))
        self.assertEqual("referee", resolve_entity_type("referee"))
        self.assertEqual("ball", resolve_entity_type("sports ball"))
        self.assertEqual("ball", resolve_entity_type("ball"))

        self.assertTrue(is_team_entity("player"))
        self.assertTrue(is_team_entity("goalkeeper"))
        self.assertFalse(is_team_entity("referee"))
        self.assertFalse(is_team_entity("person", "referee"))
        self.assertFalse(is_team_entity("sports ball"))

        self.assertTrue(is_fit_candidate("player"))
        self.assertTrue(is_fit_candidate("person"))
        self.assertFalse(is_fit_candidate("goalkeeper"))
        self.assertFalse(is_fit_candidate("referee"))
        self.assertFalse(is_fit_candidate("ball"))

    def test_mapping_is_fixed_once_and_cannot_be_refitted(self) -> None:
        clf = TeamClassifier(TeamConfig(fit_frames=2, min_samples_to_fit=4))
        frame = np.full((120, 260, 3), (45, 130, 50), dtype=np.uint8)
        red = _hsv_to_bgr(179, 230, 220)
        blue = _hsv_to_bgr(115, 230, 220)
        _draw_player(frame, (10, 10, 50, 110), jersey_bgr=red)
        _draw_player(frame, (70, 10, 110, 110), jersey_bgr=blue)
        _draw_player(frame, (130, 10, 170, 110), jersey_bgr=red)
        _draw_player(frame, (190, 10, 230, 110), jersey_bgr=blue)

        tracks = [
            _track(1, (10, 10, 50, 110)),
            _track(2, (70, 10, 110, 110)),
            _track(3, (130, 10, 170, 110)),
            _track(4, (190, 10, 230, 110)),
        ]
        self.assertFalse(clf.collect_fit_frame(frame, tracks))
        self.assertTrue(clf.collect_fit_frame(frame, tracks))
        self.assertTrue(clf.is_fitted)
        frozen = clf.centroids
        assert frozen is not None

        with self.assertRaisesRegex(RuntimeError, "already fixed"):
            clf.fit(np.array([[0.0, 0.0, 0.1], [1.0, 0.0, 0.9]]))

        # Later frame with swapped positions keeps the exact same color -> team mapping.
        swapped = np.full((120, 260, 3), (45, 130, 50), dtype=np.uint8)
        _draw_player(swapped, (10, 10, 50, 110), jersey_bgr=blue)
        _draw_player(swapped, (70, 10, 110, 110), jersey_bgr=red)
        self.assertEqual(frozen, clf.centroids)
        self.assertEqual(
            clf.classify_track(frame, _track(10, (10, 10, 50, 110))),
            clf.classify_track(swapped, _track(20, (70, 10, 110, 110))),
        )
        self.assertNotEqual(
            clf.classify_track(swapped, _track(21, (10, 10, 50, 110))),
            clf.classify_track(swapped, _track(20, (70, 10, 110, 110))),
        )

    def test_excludes_goalkeeper_referee_and_ball_from_fit_and_enforces_contract(self) -> None:
        clf = TeamClassifier(TeamConfig(fit_frames=1, min_samples_to_fit=4))
        frame = np.full((120, 400, 3), (45, 130, 50), dtype=np.uint8)
        white = _hsv_to_bgr(90, 20, 225)
        green = _hsv_to_bgr(45, 120, 115)
        orange_gk = _hsv_to_bgr(12, 240, 235)
        black_ref = _hsv_to_bgr(0, 10, 25)

        _draw_player(frame, (10, 10, 50, 110), jersey_bgr=white)
        _draw_player(frame, (60, 10, 100, 110), jersey_bgr=white)
        _draw_player(frame, (110, 10, 150, 110), jersey_bgr=green)
        _draw_player(frame, (160, 10, 200, 110), jersey_bgr=green)
        _draw_player(frame, (210, 10, 250, 110), jersey_bgr=orange_gk)
        _draw_player(frame, (260, 10, 300, 110), jersey_bgr=black_ref)
        frame[50:62, 330:342] = (255, 255, 255)

        tracks = [
            _track(1, (10, 10, 50, 110), "player"),
            _track(2, (60, 10, 100, 110), "player"),
            _track(3, (110, 10, 150, 110), "player"),
            _track(4, (160, 10, 200, 110), "player"),
            _track(5, (210, 10, 250, 110), "goalkeeper"),
            _track(6, (260, 10, 300, 110), "referee"),
            _track(7, (330, 50, 342, 62), "ball"),
        ]
        self.assertTrue(clf.collect_fit_frame(frame, tracks))
        # Only the 4 outfield players participated in fitting (not GK, ref, or ball).
        self.assertEqual(4, clf.fit_sample_count)

        teams = clf.classify_frame(frame, tracks)
        self.assertEqual(teams[1], teams[2])
        self.assertEqual(teams[3], teams[4])
        self.assertNotEqual(teams[1], teams[3])
        self.assertIn(teams[5], (1, 2))  # goalkeeper exported as player gets 1 or 2
        self.assertIsNone(teams[6])  # referee -> null
        self.assertIsNone(teams[7])  # ball -> null

        # Verify end-to-end compatibility with exporter & contract v1 validator.
        observations = [t.to_observation(SCALE, team_id=teams[t.track_id]) for t in tracks]
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "tracking.json"
            export_tracking_json(
                output_path=out,
                video_name="fixture.mp4",
                frame_rate=30.0,
                resolution=(400, 120),
                frames=[FrameObservation(observations, True, frame_index=1)],
            )
            payload = json.loads(out.read_text(encoding="utf-8"))
            report = validate_payload(payload)
            self.assertEqual([], report.errors)
            by_type = {e["type"]: e for e in payload["frames"][0]["entities"]}
            self.assertIsNone(by_type["referee"]["team_id"])
            self.assertIsNone(by_type["ball"]["team_id"])
            for entity in payload["frames"][0]["entities"]:
                if entity["type"] == "player":
                    self.assertIn(entity["team_id"], (1, 2))

    def test_track_team_stays_stable_per_tracker_id_under_occlusion_noise(self) -> None:
        clf = TeamClassifier(TeamConfig(fit_frames=1, min_samples_to_fit=2))
        red = _hsv_to_bgr(0, 230, 220)
        blue = _hsv_to_bgr(115, 230, 220)
        f_clean = np.full((120, 200, 3), (45, 130, 50), dtype=np.uint8)
        _draw_player(f_clean, (10, 10, 50, 110), jersey_bgr=red)
        _draw_player(f_clean, (110, 10, 150, 110), jersey_bgr=blue)

        t_red_tentative = _track(9, (10, 10, 50, 110), "player", TrackState.TENTATIVE)
        t_red_confirmed = _track(9, (10, 10, 50, 110), "player", TrackState.CONFIRMED)
        t_blue_confirmed = _track(10, (110, 10, 150, 110), "player", TrackState.CONFIRMED)

        clf.collect_fit_frame(f_clean, [t_red_confirmed, t_blue_confirmed])
        # Tentative observation records color without locking; confirmed locks it.
        self.assertIsNone(clf.classify_track(f_clean, t_red_tentative))
        self.assertNotIn(9, clf.locked_teams)
        self.assertIn(9, clf.pending_tracks)
        locked_team = clf.classify_track(f_clean, t_red_confirmed)
        self.assertIn(locked_team, (1, 2))
        self.assertEqual(locked_team, clf.locked_teams[9])
        self.assertNotIn(9, clf.pending_tracks)

        # Even if a later frame paints the opposite jersey over track 9, its team_id does not flip.
        f_occluded = np.full((120, 200, 3), (45, 130, 50), dtype=np.uint8)
        _draw_player(f_occluded, (10, 10, 50, 110), jersey_bgr=blue)
        self.assertEqual(locked_team, clf.classify_track(f_occluded, t_red_confirmed))

    def test_batch_resolution_uses_median_across_frames(self) -> None:
        clf = TeamClassifier(TeamConfig(fit_frames=1, min_samples_to_fit=2))
        red = _hsv_to_bgr(0, 230, 220)
        blue = _hsv_to_bgr(115, 230, 220)
        f_red = np.full((120, 200, 3), (45, 130, 50), dtype=np.uint8)
        _draw_player(f_red, (10, 10, 50, 110), jersey_bgr=red)
        _draw_player(f_red, (110, 10, 150, 110), jersey_bgr=blue)
        f_noise = np.full((120, 200, 3), (45, 130, 50), dtype=np.uint8)
        _draw_player(f_noise, (10, 10, 50, 110), jersey_bgr=blue)

        t1 = _track(1, (10, 10, 50, 110))
        t2 = _track(2, (110, 10, 150, 110))
        clf.collect_fit_frame(f_red, [t1, t2])
        # Track 1 has 1 noisy blue frame and 4 clean red frames -> median stays red's team.
        clf.observe_track(f_noise, t1)
        for _ in range(4):
            clf.observe_track(f_red, t1)
        clf.observe_track(f_red, t2)
        resolved = clf.resolve_track_teams()
        self.assertNotEqual(resolved[1], resolved[2])

    def test_vivid_goalkeeper_as_coco_person_does_not_merge_outfield_teams(self) -> None:
        white = _hsv_to_bgr(48, 27, 162)
        green = _hsv_to_bgr(39, 97, 116)
        gk_colors = {
            "pink": _hsv_to_bgr(165, 220, 230),
            "blue": _hsv_to_bgr(115, 220, 220),
            "purple": _hsv_to_bgr(140, 200, 200),
            "orange": _hsv_to_bgr(10, 200, 230),
            "yellow": _hsv_to_bgr(28, 230, 230),
        }
        for name, gk in gk_colors.items():
            with self.subTest(goalkeeper=name):
                cols = [white] * 10 + [green] * 10 + [gk]
                frame = np.full((120, 60 * len(cols), 3), (45, 130, 50), dtype=np.uint8)
                tracks: list[Track] = []
                for idx, jersey in enumerate(cols):
                    box = (60 * idx, 0, 60 * idx + 50, 120)
                    _draw_player(frame, box, jersey_bgr=jersey)
                    tracks.append(_track(idx + 1, box, "person", TrackState.CONFIRMED))

                clf = TeamClassifier()
                for _ in range(30):
                    clf.collect_fit_frame(frame, tracks)
                self.assertTrue(clf.is_fitted)
                for track in tracks:
                    clf.observe_track(frame, track)
                resolved = clf.resolve_track_teams()
                white_teams = {resolved[i] for i in range(1, 11)}
                green_teams = {resolved[i] for i in range(11, 21)}
                self.assertEqual(1, len(white_teams))
                self.assertEqual(1, len(green_teams))
                self.assertNotEqual(white_teams, green_teams)
                self.assertIn(resolved[21], (1, 2))

    def test_classify_track_before_fit_does_not_lock_tracks_to_team_1(self) -> None:
        red = _hsv_to_bgr(0, 230, 220)
        blue = _hsv_to_bgr(115, 230, 220)
        cols = [red, blue] * 6
        frame = np.full((120, 60 * len(cols), 3), (45, 130, 50), dtype=np.uint8)
        tracks: list[Track] = []
        for idx, jersey in enumerate(cols):
            box = (60 * idx, 0, 60 * idx + 50, 120)
            _draw_player(frame, box, jersey_bgr=jersey)
            tracks.append(_track(idx + 1, box, "person", TrackState.CONFIRMED))

        clf = TeamClassifier()
        assignments: dict[int, int | None] = {}
        seen_teams: dict[int, set[int]] = {i: set() for i in range(1, 13)}
        for frame_idx in range(1, 41):
            clf.collect_fit_frame(frame, tracks)
            assignments = clf.classify_frame(frame, tracks)
            for tid, team_id in assignments.items():
                if team_id is not None:
                    seen_teams[tid].add(team_id)
            if frame_idx < 30:
                self.assertFalse(clf.is_fitted)
                self.assertEqual({}, clf.locked_teams)
                self.assertTrue(all(v is None for v in assignments.values()))
                self.assertEqual(frozenset(range(1, 13)), clf.pending_tracks)
                self.assertEqual(frozenset(), clf.fallback_tracks)

        self.assertTrue(clf.is_fitted)
        self.assertEqual(12, len(clf.locked_teams))
        self.assertEqual(frozenset(), clf.pending_tracks)
        self.assertEqual(frozenset(), clf.fallback_tracks)
        for tid, teams in seen_teams.items():
            self.assertEqual(1, len(teams), f"track {tid} flipped teams: {teams}")
        red_teams = {assignments[i] for i in range(1, 13, 2)}
        blue_teams = {assignments[i] for i in range(2, 13, 2)}
        self.assertEqual(1, len(red_teams))
        self.assertEqual(1, len(blue_teams))
        self.assertNotEqual(red_teams, blue_teams)

    def test_online_unfitted_video_stays_pending_until_resolve_marks_fallback(self) -> None:
        red = _hsv_to_bgr(0, 230, 220)
        frame = np.full((120, 60 * 12, 3), (45, 130, 50), dtype=np.uint8)
        tracks: list[Track] = []
        for idx in range(12):
            box = (60 * idx, 0, 60 * idx + 50, 120)
            _draw_player(frame, box, jersey_bgr=red)
            tracks.append(_track(idx + 1, box, "person", TrackState.CONFIRMED))

        clf = TeamClassifier()
        for _ in range(35):
            self.assertFalse(clf.collect_fit_frame(frame, tracks))
            assignments = clf.classify_frame(frame, tracks)
            self.assertTrue(all(v is None for v in assignments.values()))
            self.assertEqual({}, clf.locked_teams)
            self.assertEqual(frozenset(range(1, 13)), clf.pending_tracks)
            self.assertEqual(frozenset(), clf.fallback_tracks)

        self.assertIsNone(clf.finalize_fit())
        self.assertIsNotNone(clf.fit_warning)
        resolved = clf.resolve_track_teams()
        self.assertEqual({i: 1 for i in range(1, 13)}, resolved)
        self.assertEqual(frozenset(range(1, 13)), clf.fallback_tracks)
        self.assertEqual(frozenset(), clf.pending_tracks)
        self.assertEqual({i: 1 for i in range(1, 13)}, clf.classify_frame(frame, tracks))

    def test_classify_track_without_usable_crop_does_not_lock_to_team_1(self) -> None:
        clf = TeamClassifier(TeamConfig(fit_frames=1, min_samples_to_fit=2))
        red = _hsv_to_bgr(0, 230, 220)
        blue = _hsv_to_bgr(115, 230, 220)
        frame = np.full((120, 200, 3), (45, 130, 50), dtype=np.uint8)
        _draw_player(frame, (10, 10, 50, 110), jersey_bgr=red)
        _draw_player(frame, (110, 10, 150, 110), jersey_bgr=blue)
        self.assertTrue(
            clf.collect_fit_frame(
                frame, [_track(1, (10, 10, 50, 110)), _track(2, (110, 10, 150, 110))]
            )
        )
        blue_team = clf.classify_track(frame, _track(2, (110, 10, 150, 110)))
        red_team = clf.classify_track(frame, _track(1, (10, 10, 50, 110)))
        self.assertNotEqual(red_team, blue_team)

        # Track 99 is first seen outside frame bounds: stays pending (None), must not emit 1.
        outside_track = _track(99, (250, 10, 290, 110), "player", TrackState.CONFIRMED)
        self.assertIsNone(clf.classify_track(frame, outside_track))
        self.assertNotIn(99, clf.locked_teams)
        self.assertIn(99, clf.pending_tracks)

        # Once track 99 enters frame with blue jersey (or red if blue happened to be 1), it locks.
        other_box = (110, 10, 150, 110) if blue_team == 2 else (10, 10, 50, 110)
        expected_team = 2
        inside_track = _track(99, other_box, "player", TrackState.CONFIRMED)
        self.assertEqual(expected_team, clf.classify_track(frame, inside_track))
        self.assertEqual(expected_team, clf.locked_teams[99])
        self.assertNotIn(99, clf.pending_tracks)

    def test_identical_uniforms_do_not_silently_fit_and_raise_warning(self) -> None:
        red = _hsv_to_bgr(0, 230, 220)
        frame = np.full((120, 60 * 12, 3), (45, 130, 50), dtype=np.uint8)
        tracks: list[Track] = []
        for idx in range(12):
            box = (60 * idx, 0, 60 * idx + 50, 120)
            _draw_player(frame, box, jersey_bgr=red)
            tracks.append(_track(idx + 1, box, "player", TrackState.CONFIRMED))

        clf = TeamClassifier(TeamConfig(fit_frames=1))
        self.assertFalse(clf.collect_fit_frame(frame, tracks))
        self.assertFalse(clf.is_fitted)
        self.assertIsNotNone(clf.fit_warning)
        self.assertIsNone(clf.finalize_fit())
        self.assertFalse(clf.is_fitted)
        self.assertIsNotNone(clf.fit_warning)

        feats = [clf.extract_feature(frame, t.detection.xyxy_px) for t in tracks]
        with self.assertRaisesRegex(ValueError, "separation"):
            clf.fit(np.vstack([f for f in feats if f is not None]))

    def test_single_team_initial_window_waits_and_fits_when_second_team_appears(self) -> None:
        red = _hsv_to_bgr(0, 230, 220)
        blue = _hsv_to_bgr(115, 230, 220)
        shades = [_hsv_to_bgr(0, 230, v) for v in (220, 215, 210, 200, 190, 180)]
        f_one = np.full((120, 60 * len(shades), 3), (45, 130, 50), dtype=np.uint8)
        t_one: list[Track] = []
        for idx, jersey in enumerate(shades):
            box = (60 * idx, 0, 60 * idx + 50, 120)
            _draw_player(f_one, box, jersey_bgr=jersey)
            t_one.append(_track(idx + 1, box, "player", TrackState.CONFIRMED))

        clf = TeamClassifier(TeamConfig(fit_frames=2, min_samples_to_fit=10))
        self.assertFalse(clf.collect_fit_frame(f_one, t_one))
        self.assertFalse(clf.collect_fit_frame(f_one, t_one))
        self.assertFalse(clf.is_fitted)
        self.assertIsNotNone(clf.fit_warning)

        # Now both teams appear: sliding window drops stale one-team frames and fits cleanly.
        both_cols = [red] * 3 + [blue] * 3
        f_both = np.full((120, 60 * len(both_cols), 3), (45, 130, 50), dtype=np.uint8)
        t_both: list[Track] = []
        for idx, jersey in enumerate(both_cols):
            box = (60 * idx, 0, 60 * idx + 50, 120)
            _draw_player(f_both, box, jersey_bgr=jersey)
            t_both.append(_track(100 + idx, box, "player", TrackState.CONFIRMED))

        fitted = clf.collect_fit_frame(f_both, t_both) or clf.collect_fit_frame(f_both, t_both)
        self.assertTrue(fitted)
        self.assertTrue(clf.is_fitted)
        self.assertIsNone(clf.fit_warning)
        assigned = clf.classify_frame(f_both, t_both)
        self.assertEqual(1, len({assigned[100], assigned[101], assigned[102]}))
        self.assertEqual(1, len({assigned[103], assigned[104], assigned[105]}))
        self.assertNotEqual(assigned[100], assigned[103])

    def test_single_team_plus_vivid_goalkeeper_does_not_falsely_fit(self) -> None:
        white = _hsv_to_bgr(48, 27, 162)
        pink_gk = _hsv_to_bgr(165, 220, 230)
        cols = [white] * 10 + [pink_gk]
        frame = np.full((120, 60 * len(cols), 3), (45, 130, 50), dtype=np.uint8)
        tracks: list[Track] = []
        for idx, jersey in enumerate(cols):
            box = (60 * idx, 0, 60 * idx + 50, 120)
            _draw_player(frame, box, jersey_bgr=jersey)
            tracks.append(_track(idx + 1, box, "person", TrackState.CONFIRMED))

        clf = TeamClassifier(TeamConfig(fit_frames=2, min_samples_to_fit=10))
        self.assertFalse(clf.collect_fit_frame(frame, tracks))
        self.assertFalse(clf.collect_fit_frame(frame, tracks))
        self.assertFalse(clf.is_fitted)
        self.assertIsNotNone(clf.fit_warning)

    def test_collect_fit_frame_ignores_tentative_tracks(self) -> None:
        red = _hsv_to_bgr(0, 230, 220)
        blue = _hsv_to_bgr(115, 230, 220)
        frame = np.full((120, 200, 3), (45, 130, 50), dtype=np.uint8)
        _draw_player(frame, (10, 10, 50, 110), jersey_bgr=red)
        _draw_player(frame, (110, 10, 150, 110), jersey_bgr=blue)
        tentative = [
            _track(1, (10, 10, 50, 110), "player", TrackState.TENTATIVE),
            _track(2, (110, 10, 150, 110), "player", TrackState.TENTATIVE),
        ]
        clf = TeamClassifier(TeamConfig(fit_frames=1, min_samples_to_fit=2))
        self.assertFalse(clf.collect_fit_frame(frame, tentative))
        self.assertEqual(0, clf.fit_sample_count)

    def test_fallback_tracks_are_marked_when_unfitted_or_missing_crops(self) -> None:
        clf = TeamClassifier(TeamConfig(fit_frames=1, min_samples_to_fit=2))
        red = _hsv_to_bgr(0, 230, 220)
        frame = np.full((120, 200, 3), (45, 130, 50), dtype=np.uint8)
        _draw_player(frame, (10, 10, 50, 110), jersey_bgr=red)
        t1 = _track(1, (10, 10, 50, 110))
        clf.observe_track(frame, t1)
        resolved = clf.resolve_track_teams()
        self.assertEqual(1, resolved[1])
        self.assertIn(1, clf.fallback_tracks)

    def test_track_without_valid_crop_enters_fallback_tracks_on_resolve(self) -> None:
        clf = TeamClassifier(TeamConfig(fit_frames=1, min_samples_to_fit=2))
        red = _hsv_to_bgr(0, 230, 220)
        blue = _hsv_to_bgr(115, 230, 220)
        frame = np.full((120, 200, 3), (45, 130, 50), dtype=np.uint8)
        _draw_player(frame, (10, 10, 50, 110), jersey_bgr=red)
        _draw_player(frame, (110, 10, 150, 110), jersey_bgr=blue)
        self.assertTrue(
            clf.collect_fit_frame(
                frame, [_track(1, (10, 10, 50, 110)), _track(2, (110, 10, 150, 110))]
            )
        )

        out_observed = _track(99, (250, 10, 290, 110), "player", TrackState.CONFIRMED)
        out_online = _track(100, (250, 10, 290, 110), "player", TrackState.CONFIRMED)
        out_referee = _track(101, (250, 10, 290, 110), "referee", TrackState.CONFIRMED)

        clf.observe_track(frame, out_observed)
        self.assertIsNone(clf.classify_track(frame, out_online))
        clf.observe_track(frame, out_referee)
        self.assertEqual(0, clf.track_sample_count(99))
        self.assertEqual(0, clf.track_sample_count(100))

        resolved = clf.resolve_track_teams()
        self.assertEqual(1, resolved[99])
        self.assertEqual(1, resolved[100])
        self.assertNotIn(101, resolved)
        self.assertIn(99, clf.fallback_tracks)
        self.assertIn(100, clf.fallback_tracks)
        self.assertNotIn(101, clf.fallback_tracks)


class ClassifyVideoAndCLITest(TrackerYamlFixtureMixin, unittest.TestCase):
    WIDTH = 240
    HEIGHT = 120

    def _write_two_team_video(self, directory: str, frames: int = 5) -> Path:
        path = Path(directory) / "match.avi"
        writer = cv2.VideoWriter(
            str(path), cv2.VideoWriter_fourcc(*"MJPG"), 10.0, (self.WIDTH, self.HEIGHT)
        )
        if not writer.isOpened():
            self.skipTest("OpenCV build does not provide the MJPG test codec")
        red = _hsv_to_bgr(2, 230, 220)
        blue = _hsv_to_bgr(115, 230, 220)
        black = _hsv_to_bgr(0, 10, 25)
        for _ in range(frames):
            img = np.full((self.HEIGHT, self.WIDTH, 3), (45, 130, 50), dtype=np.uint8)
            _draw_player(img, (15, 10, 55, 110), jersey_bgr=red)
            _draw_player(img, (75, 10, 115, 110), jersey_bgr=blue)
            _draw_player(img, (135, 10, 175, 110), jersey_bgr=black)
            img[55:67, 200:212] = (255, 255, 255)
            writer.write(img)
        writer.release()
        return path

    def test_classify_video_writes_annotated_video_and_summary(self) -> None:
        frame_boxes = _boxes(
            [
                [15, 10, 55, 110],
                [75, 10, 115, 110],
                [135, 10, 175, 110],
                [200, 55, 212, 67],
            ],
            [2, 2, 3, 0],
            [0.9, 0.9, 0.85, 0.6],
            ids=[1.0, 2.0, 3.0, 4.0],
        )
        detector = _FakeDetector([frame_boxes] * 4)
        cfg = PipelineConfig(
            tracking=TrackingConfig(min_confirmed_frames=2),
            team=TeamConfig(fit_frames=2, min_samples_to_fit=4),
        )
        with tempfile.TemporaryDirectory() as directory:
            video = self._write_two_team_video(directory, frames=4)
            out_video = Path(directory) / "teams.avi"
            summary_path = Path(directory) / "summary.json"
            yaml_path = Path(directory) / "tracker.yaml"
            yaml_path.write_text("tracker_type: botsort\ntrack_buffer: 30\n", encoding="utf-8")

            summary = classify_video(
                video,
                out_video,
                detector=detector,
                config=cfg,
                tracker=str(yaml_path),
                summary_json=summary_path,
            )
            self.assertTrue(out_video.is_file())
            self.assertTrue(summary_path.is_file())
            self.assertTrue(summary.fitted)
            self.assertEqual(4, summary.total_frames)
            self.assertEqual(4, detector.calls)
            self.assertEqual([True] * 4, detector.agnostic_nms)

            by_id = {t.track_id: t for t in summary.tracks}
            self.assertIn(by_id[1].team_id, (1, 2))
            self.assertIn(by_id[2].team_id, (1, 2))
            self.assertNotEqual(by_id[1].team_id, by_id[2].team_id)
            self.assertIsNone(by_id[3].team_id)  # referee
            self.assertIsNone(by_id[0].team_id)  # ball, always id 0

            payload = json.loads(summary_path.read_text(encoding="utf-8"))
            self.assertEqual(1, payload["confirmed_by_team"]["team_1"])
            self.assertEqual(1, payload["confirmed_by_team"]["team_2"])
            self.assertEqual(1, payload["confirmed_by_team"]["referee"])
            self.assertEqual(1, payload["confirmed_by_team"]["ball"])
            self.assertIn("TaticAnalytics — team classification", summary.format())

    def test_annotate_team_frame_draws_distinct_colors(self) -> None:
        base = np.zeros((120, 240, 3), dtype=np.uint8)
        tracks = [
            _track(1, (10, 20, 40, 100), "player"),
            _track(2, (60, 20, 90, 100), "player"),
            _track(3, (110, 20, 140, 100), "referee"),
            _track(4, (160, 50, 175, 65), "ball"),
        ]
        annotated = annotate_team_frame(
            base,
            tracks,
            {1: 1, 2: 2, 3: None, 4: None},
            frame_index=1,
            tracker_name="botsort.yaml",
        )
        self.assertEqual(TEAM_1_COLOR, tuple(int(c) for c in annotated[100, 10]))
        self.assertEqual(TEAM_2_COLOR, tuple(int(c) for c in annotated[100, 60]))
        self.assertEqual(REFEREE_COLOR, tuple(int(c) for c in annotated[100, 110]))
        self.assertEqual(BALL_COLOR, tuple(int(c) for c in annotated[65, 160]))

    def test_cli_runs_with_injected_detector_and_respects_max_frames(self) -> None:
        frame_boxes = _boxes([[15, 10, 55, 110]], [2], [0.9], ids=[1.0])
        detector = _FakeDetector([frame_boxes] * 5)
        with tempfile.TemporaryDirectory() as directory:
            video = self._write_two_team_video(directory, frames=5)
            out_video = Path(directory) / "cli_out.avi"
            yaml_path = Path(directory) / "tracker.yaml"
            yaml_path.write_text("tracker_type: botsort\ntrack_buffer: 30\n", encoding="utf-8")
            rc = main(
                [
                    "--video",
                    str(video),
                    "--output",
                    str(out_video),
                    "--tracker",
                    str(yaml_path),
                    "--max-frames",
                    "2",
                ],
                detector_factory=lambda _weights: detector,
            )
            self.assertEqual(0, rc)
            self.assertEqual(2, detector.calls)
            self.assertTrue(out_video.is_file())

    def test_sparse_video_falls_back_cleanly_without_crashing(self) -> None:
        empty_det = _FakeDetector([None, None])
        single_box = _boxes([[15, 10, 55, 110]], [2], [0.9], ids=[1.0])
        single_det = _FakeDetector([single_box, None])
        with tempfile.TemporaryDirectory() as directory:
            video = self._write_two_team_video(directory, frames=2)
            yaml_path = Path(directory) / "tracker.yaml"
            yaml_path.write_text("tracker_type: botsort\ntrack_buffer: 30\n", encoding="utf-8")

            empty_summary = classify_video(
                video, Path(directory) / "empty.avi", detector=empty_det, tracker=str(yaml_path)
            )
            self.assertFalse(empty_summary.fitted)
            self.assertEqual((), empty_summary.tracks)

            single_summary = classify_video(
                video,
                Path(directory) / "single.avi",
                detector=single_det,
                config=PipelineConfig(tracking=TrackingConfig(min_confirmed_frames=1)),
                tracker=str(yaml_path),
            )
            self.assertFalse(single_summary.fitted)
            self.assertEqual(1, len(single_summary.tracks))
            self.assertEqual(1, single_summary.tracks[0].team_id)
            self.assertTrue(single_summary.tracks[0].team_fallback)
            self.assertIsNotNone(single_summary.fit_warning)
            self.assertIn("WARNING:", single_summary.format())

    def test_classify_video_warns_clearly_when_only_one_team_is_present(self) -> None:
        one_team_boxes = _boxes(
            [[15, 10, 55, 110], [15, 10, 55, 110]],
            [2, 2],
            [0.9, 0.9],
            ids=[1.0, 2.0],
        )
        detector = _FakeDetector([one_team_boxes] * 4)
        cfg = PipelineConfig(
            tracking=TrackingConfig(min_confirmed_frames=1),
            team=TeamConfig(fit_frames=2, min_samples_to_fit=4),
        )
        with tempfile.TemporaryDirectory() as directory:
            video = self._write_two_team_video(directory, frames=4)
            out_video = Path(directory) / "one_team.avi"
            summary_path = Path(directory) / "one_team.json"
            yaml_path = Path(directory) / "tracker.yaml"
            yaml_path.write_text("tracker_type: botsort\ntrack_buffer: 30\n", encoding="utf-8")

            summary = classify_video(
                video,
                out_video,
                detector=detector,
                config=cfg,
                tracker=str(yaml_path),
                summary_json=summary_path,
            )
            self.assertFalse(summary.fitted)
            self.assertIsNotNone(summary.fit_warning)
            self.assertIn("WARNING:", summary.format())
            payload = json.loads(summary_path.read_text(encoding="utf-8"))
            self.assertFalse(payload["fitted"])
            self.assertIsNotNone(payload["fit_warning"])
            self.assertTrue(all(t["team_fallback"] for t in payload["tracks"]))

    def test_feature_replay_matches_frame_collection(self) -> None:
        cfg = TeamConfig(fit_frames=2, min_samples_to_fit=4)
        frame = np.full((120, 160, 3), (40, 120, 40), dtype=np.uint8)
        _draw_player(frame, (15, 10, 55, 110), jersey_bgr=_hsv_to_bgr(110, 220, 230))
        _draw_player(frame, (95, 10, 135, 110), jersey_bgr=_hsv_to_bgr(10, 220, 230))
        tracks = [
            _track(1, (15.0, 10.0, 55.0, 110.0), "player"),
            _track(2, (95.0, 10.0, 135.0, 110.0), "player"),
            _track(3, (60.0, 10.0, 90.0, 110.0), "referee"),
        ]
        direct = TeamClassifier(cfg)
        replayed = TeamClassifier(cfg)
        for _ in range(2):
            direct.collect_fit_frame(frame, tracks)
            feats = [
                f
                for t in tracks
                if is_fit_candidate(t.detection.class_name)
                and (f := replayed.extract_feature(frame, t.detection.xyxy_px)) is not None
            ]
            replayed.collect_fit_features(feats)
            for t in tracks:
                direct.observe_track(frame, t)
                replayed.observe_track_feature(
                    t.track_id,
                    t.detection.class_name,
                    replayed.extract_feature(frame, t.detection.xyxy_px),
                )
        self.assertEqual(direct.finalize_fit(), replayed.finalize_fit())
        self.assertEqual(direct.resolve_track_teams(), replayed.resolve_track_teams())

    def test_cli_rejects_output_overwriting_input_video(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            video = self._write_two_team_video(directory, frames=2)
            rc = main(
                ["--video", str(video), "--output", str(video)],
                detector_factory=lambda _w: _FakeDetector([]),
            )
            self.assertEqual(2, rc)


if __name__ == "__main__":
    unittest.main()
