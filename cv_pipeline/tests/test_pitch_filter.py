from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from camera_motion import REPORT_SCHEMA_VERSION, CameraCalibration, Lens
from config import PipelineConfig, PitchConfig, TrackingConfig
from exporter import export_tracking_json
from keyframes import sha256_file
from models import Detection, Track
from pitch_filter import (
    BALL_POLICY_GROUND_MARGIN,
    BALL_POLICY_KEEP_IN_FRAME,
    OUTSIDE_FIELD,
    UNCALIBRATED_FRAME,
    PitchFilter,
    anchor_point,
    clamp_to_pitch,
    evaluate_box,
    filter_frame_detections,
    project_pixel_to_metre,
    tracks_to_frame_observation,
)
from track_video import main as track_video_main
from track_video import track_video
from validate_output import validate_file

# 10 px per metre -> x_m = u / 10, y_m = v / 10
SCALE = np.array([[0.1, 0.0, 0.0], [0.0, 0.1, 0.0], [0.0, 0.0, 1.0]], dtype=np.float64)


def _boxes(xyxy: list[list[float]], cls: list[int], conf: list[float], ids: list[float] | None):
    return SimpleNamespace(
        xyxy=np.asarray(xyxy, dtype=np.float32),
        cls=np.asarray(cls, dtype=np.float32),
        conf=np.asarray(conf, dtype=np.float32),
        id=None if ids is None else np.asarray(ids, dtype=np.float32),
    )


class _FakeDetector:
    def __init__(self, responses: list[object], names: dict[int, str] | None = None) -> None:
        self.responses = list(responses)
        self.names = names or {0: "person", 32: "sports ball"}
        self.calls = 0

    def track(self, _frame: np.ndarray, **_kwargs: object) -> list[object]:
        boxes = self.responses[self.calls] if self.calls < len(self.responses) else None
        self.calls += 1
        return [SimpleNamespace(names=self.names, boxes=boxes)]


def _write_video(path: Path, width: int = 160, height: int = 120, frames: int = 4) -> Path:
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 10.0, (width, height))
    if not writer.isOpened():
        raise unittest.SkipTest("OpenCV build does not provide MJPG codec")
    for idx in range(frames):
        writer.write(np.full((height, width, 3), 30 + idx * 15, dtype=np.uint8))
    writer.release()
    return path


def _write_calibration_json(
    path: Path,
    video_path: Path,
    lens: Lens,
    matrices: dict[int, np.ndarray | None],
) -> Path:
    payload = {
        "schema_version": REPORT_SCHEMA_VERSION,
        "video_sha256": sha256_file(video_path),
        "lens": {"width": lens.width, "height": lens.height, "k1": lens.k1},
        "frames": [
            {
                "frame_index": idx,
                "matrix_undistorted_pixel_to_metre": None
                if matrices[idx] is None
                else matrices[idx].tolist(),
            }
            for idx in sorted(matrices)
        ],
    }
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


class PitchFilterUnitTest(unittest.TestCase):
    def test_anchor_uses_foot_point_for_people_and_center_for_balls(self) -> None:
        box = (100.0, 200.0, 140.0, 280.0)
        for person_cls in ("person", "player", "goalkeeper", "referee"):
            with self.subTest(cls=person_cls):
                self.assertEqual((120.0, 280.0), anchor_point(box, person_cls))
        for ball_cls in ("ball", "sports ball"):
            with self.subTest(cls=ball_cls):
                self.assertEqual((120.0, 240.0), anchor_point(box, ball_cls))

    def test_clamp_to_pitch_handles_interior_margin_and_outside(self) -> None:
        self.assertEqual((52.5, 34.0, False), clamp_to_pitch(52.5, 34.0, 1.0))
        self.assertEqual((0.0, 68.0, True), clamp_to_pitch(-1.0, 69.0, 1.0))
        self.assertEqual((105.0, 0.0, True), clamp_to_pitch(106.0, -0.5, 1.0))
        self.assertIsNone(clamp_to_pitch(-1.01, 34.0, 1.0))
        self.assertIsNone(clamp_to_pitch(106.01, 34.0, 1.0))
        self.assertIsNone(clamp_to_pitch(50.0, -1.01, 1.0))
        self.assertIsNone(clamp_to_pitch(50.0, 69.01, 1.0))
        self.assertIsNone(clamp_to_pitch(float("nan"), 10.0, 1.0))

        for bad_margin in (-0.1, float("nan"), float("inf"), True):
            with self.subTest(margin=bad_margin), self.assertRaises(ValueError):
                clamp_to_pitch(10.0, 10.0, bad_margin)

    def test_undistorts_pixels_before_homography_projection(self) -> None:
        # With k1 = -0.10 on a 1200x800 image, a point near the bottom-right corner
        # moves inward when undistorted.
        lens = Lens(1200, 800, k1=-0.10)
        cal = CameraCalibration(lens, {1: SCALE})
        raw_foot = (1080.0, 710.0)
        undist = lens.undistort(np.array([raw_foot]))[0]
        # Raw foot projects to (108.0, 71.0) -> outside 105+2 / 68+2.
        # Undistorted foot pulls inward inside the 2 m pitch margin and clamps to [0, 105]x[0, 68].
        self.assertGreater(raw_foot[0] * 0.1, 107.0)
        self.assertGreater(raw_foot[1] * 0.1, 70.0)
        self.assertLess(undist[0] * 0.1, 105.0)
        self.assertLess(undist[1] * 0.1, 70.0)

        box = (raw_foot[0] - 10.0, raw_foot[1] - 40.0, raw_foot[0] + 10.0, raw_foot[1])
        decision = evaluate_box(cal, 1, box, "person", margin_metres=2.0)
        self.assertTrue(decision.accepted)
        assert decision.position is not None
        self.assertAlmostEqual(float(undist[0] * 0.1), decision.position.raw_x_metres, places=4)
        self.assertAlmostEqual(float(undist[1] * 0.1), decision.position.raw_y_metres, places=4)
        self.assertEqual(68.0, decision.position.y_metres)
        self.assertTrue(decision.position.clamped)

        # Without distortion (k1=0), the exact same pixel is rejected.
        cal_flat = CameraCalibration(Lens(1200, 800, k1=0.0), {1: SCALE})
        self.assertFalse(evaluate_box(cal_flat, 1, box, "person", margin_metres=2.0).accepted)

    def test_rejects_points_at_or_above_horizon_and_is_sign_invariant(self) -> None:
        # Horizon at v = 100 where w(u, v) = (v - 100) / 100.
        # Ground plane (v > 100): w > 0, det(H) > 0, (500, 200) -> (52.5, 34.0).
        # Above horizon (v = 50): w = -0.5 < 0; naive projection wraps to (52.5, 64.0) inside pitch.
        h = np.array(
            [
                [0.1, 0.525, -102.5],
                [0.0, 0.44, -54.0],
                [0.0, 0.01, -1.0],
            ],
            dtype=np.float64,
        )
        lens = Lens(1000, 600, k1=0.0)
        # Verify naive cv2.perspectiveTransform would put (500, 50) inside the pitch!
        naive = cv2.perspectiveTransform(np.array([[[500.0, 50.0]]], dtype=np.float64), h)[0, 0]
        self.assertTrue(0.0 <= naive[0] <= 105.0 and 0.0 <= naive[1] <= 68.0)

        # Ground point (500, 200) must project validly to (52.5, 34.0).
        ground = project_pixel_to_metre(h, lens, 500.0, 200.0)
        assert ground is not None
        self.assertAlmostEqual(52.5, ground[0], places=4)
        self.assertAlmostEqual(34.0, ground[1], places=4)

        # Above-horizon point (500, 50) and on-horizon point (500, 100) must be rejected.
        self.assertIsNone(project_pixel_to_metre(h, lens, 500.0, 50.0))
        self.assertIsNone(project_pixel_to_metre(h, lens, 500.0, 100.0))

        # Multiplying H by -1 represents the exact same homography and must behave identically.
        ground_neg = project_pixel_to_metre(-h, lens, 500.0, 200.0)
        assert ground_neg is not None
        self.assertAlmostEqual(52.5, ground_neg[0], places=4)
        self.assertAlmostEqual(34.0, ground_neg[1], places=4)
        self.assertIsNone(project_pixel_to_metre(-h, lens, 500.0, 50.0))

    def test_uncalibrated_frame_omits_all_entities_and_never_reuses_neighbour(self) -> None:
        cal = CameraCalibration(Lens(1200, 800), {1: SCALE, 2: None, 3: SCALE})
        inside_person = Detection((500, 200, 540, 340), "person", 0.9, "yolo")
        inside_ball = Detection((515, 335, 535, 355), "sports ball", 0.7, "yolo")
        outside_person = Detection((500, 680, 540, 760), "person", 0.85, "yolo")

        for policy in (BALL_POLICY_GROUND_MARGIN, BALL_POLICY_KEEP_IN_FRAME):
            with self.subTest(ball_policy=policy):
                pf = PitchFilter(cal, margin_metres=1.0, ball_policy=policy)
                r1 = pf.filter_tracks(
                    1,
                    [
                        Track(1, inside_person),
                        Track(2, inside_ball),
                        Track(3, outside_person),
                    ],
                )
                r2 = pf.filter_tracks(2, [Track(1, inside_person), Track(2, inside_ball)])
                r3 = pf.filter_tracks(3, [Track(1, inside_person)])

                self.assertTrue(r1.calibrated)
                self.assertEqual([1, 2], [t.track_id for t in r1.kept_tracks])
                self.assertEqual(1, r1.discarded_outside_field)

                # Frame 2 has no calibration -> omit ALL entities (even ball under keep_in_frame).
                self.assertFalse(r2.calibrated)
                self.assertEqual((), r2.kept_tracks)
                self.assertEqual(2, r2.omitted_uncalibrated)
                self.assertEqual(
                    [UNCALIBRATED_FRAME, UNCALIBRATED_FRAME],
                    [d.reason for d in r2.discarded],
                )

                self.assertTrue(r3.calibrated)
                self.assertEqual([1], [t.track_id for t in r3.kept_tracks])

                summary = pf.summary()
                self.assertEqual(3, summary.total_frames)
                self.assertEqual(2, summary.calibrated_frames)
                self.assertEqual(1, summary.uncalibrated_frames)
                self.assertEqual(6, summary.total_detections)
                self.assertEqual(3, summary.kept_detections)
                self.assertEqual(1, summary.discarded_outside_field)
                self.assertEqual(2, summary.omitted_uncalibrated)

    def test_empty_uncalibrated_frame_is_still_counted_and_invalid_index_raises(self) -> None:
        cal = CameraCalibration(Lens(1200, 800), {1: None})
        pf = PitchFilter(cal, margin_metres=1.0)
        calibrated, kept = pf.filter_candidates(1, ())
        self.assertFalse(calibrated)
        self.assertEqual([], kept)
        self.assertEqual(1, pf.summary().uncalibrated_frames)
        self.assertEqual(0, pf.summary().total_detections)

        for bad_idx in (0, 2, -1, True):
            with self.subTest(index=bad_idx), self.assertRaises(ValueError):
                pf.filter_candidates(bad_idx, ())

    def test_ball_policies_handle_aerial_ball_outside_ground_margin(self) -> None:
        cal = CameraCalibration(Lens(1200, 800), {1: SCALE})
        # Ball centre at (525, -40) px -> (52.5, -4.0) m (e.g. aerial ball projected past far line)
        aerial_ball = Detection((515, -50, 535, -30), "sports ball", 0.6, "yolo")
        off_person = Detection((500, 680, 540, 760), "person", 0.8, "yolo")

        kept_gm, _, disc_gm = filter_frame_detections(
            [aerial_ball, off_person],
            cal,
            1,
            margin_metres=1.0,
            ball_policy=BALL_POLICY_GROUND_MARGIN,
        )
        self.assertEqual((), kept_gm)
        self.assertEqual(2, len(disc_gm))
        self.assertTrue(all(d.reason == OUTSIDE_FIELD for d in disc_gm))

        kept_kf, pos_kf, disc_kf = filter_frame_detections(
            [aerial_ball, off_person],
            cal,
            1,
            margin_metres=1.0,
            ball_policy=BALL_POLICY_KEEP_IN_FRAME,
        )
        self.assertEqual((aerial_ball,), kept_kf)
        self.assertEqual((None,), pos_kf)
        self.assertEqual(1, len(disc_kf))
        self.assertEqual("player", disc_kf[0].entity_type)

    def test_tracks_to_frame_observation_clamps_sideline_referee_and_validates_v1_contract(
        self,
    ) -> None:
        cal = CameraCalibration(Lens(1200, 800), {1: SCALE, 2: None})
        # Player inside, assistant referee 0.8 m outside near touchline (y=68.8 -> clamped to 68.0),
        # spectator 5 m outside near touchline (y=73.0 -> discarded).
        tracks = [
            Track(1, Detection((200, 100, 240, 200), "player", 0.9, "football")),
            Track(2, Detection((500, 600, 540, 688), "referee", 0.85, "football")),
            Track(3, Detection((600, 650, 640, 730), "person", 0.8, "yolo")),
        ]
        obs1, disc1 = tracks_to_frame_observation(
            tracks, cal, 1, margin_metres=1.0, team_ids={1: 1, 3: 2}
        )
        obs2, disc2 = tracks_to_frame_observation(
            tracks, cal, 2, margin_metres=1.0, team_ids={1: 1, 3: 2}
        )

        self.assertTrue(obs1.calibration_reliable)
        self.assertEqual(2, len(obs1.entities))
        self.assertEqual(
            ("player", 22.0, 20.0),
            (obs1.entities[0].entity_type, obs1.entities[0].x_metres, obs1.entities[0].y_metres),
        )
        self.assertEqual(
            ("referee", 52.0, 68.0),
            (obs1.entities[1].entity_type, obs1.entities[1].x_metres, obs1.entities[1].y_metres),
        )
        self.assertEqual(1, len(disc1))
        self.assertEqual(OUTSIDE_FIELD, disc1[0].reason)

        self.assertFalse(obs2.calibration_reliable)
        self.assertEqual((), obs2.entities)
        self.assertEqual(3, len(disc2))
        self.assertTrue(all(d.reason == UNCALIBRATED_FRAME for d in disc2))

        with tempfile.TemporaryDirectory() as directory:
            out_json = Path(directory) / "tracking.json"
            export_tracking_json(
                output_path=out_json,
                video_name="synthetic.mp4",
                frame_rate=30.0,
                resolution=(1200, 800),
                frames=[obs1, obs2],
            )
            report = validate_file(out_json)
            self.assertTrue(report.is_valid, report.format())


class TrackVideoPitchFilterIntegrationTest(unittest.TestCase):
    def test_track_video_filters_off_field_and_omits_uncalibrated_frames_end_to_end(self) -> None:
        # Video 160x120; 1 px = 1 m -> field [0..105] x [0..68] sits at u in [0..105], v in [0..68].
        eye = np.eye(3, dtype=np.float64)
        # Track 1 inside pitch: foot (50, 40) -> (50, 40) m.
        # Track 2 on sideline within 1 m margin: foot (50, 68.8) -> clamped to (50, 68) m.
        # Track 3 outside pitch (bench): foot (50, 85) -> (50, 85) m -> discarded!
        frame_boxes = _boxes(
            [
                [40, 10, 60, 40],
                [40, 38, 60, 68.8],
                [40, 55, 60, 85],
            ],
            [0, 0, 0],
            [0.9, 0.85, 0.95],
            ids=[1.0, 2.0, 3.0],
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            video = _write_video(root / "clip.avi", width=160, height=120, frames=4)
            cal_path = _write_calibration_json(
                root / "camera_calibration.json",
                video,
                Lens(160, 120, k1=0.0),
                {1: eye, 2: eye, 3: None, 4: eye},
            )
            summary_path = root / "summary.json"
            out_video = root / "tracked.avi"
            cfg_path = root / "cfg.json"
            cfg_path.write_text(
                json.dumps(
                    {
                        "pitch": {"margin_metres": 1.0},
                        "tracking": {"min_confirmed_frames": 2},
                    }
                ),
                encoding="utf-8",
            )
            code = track_video_main(
                [
                    "--video",
                    str(video),
                    "--output",
                    str(out_video),
                    "--config",
                    str(cfg_path),
                    "--calibration",
                    str(cal_path),
                    "--summary-json",
                    str(summary_path),
                    "--progress-every",
                    "0",
                ],
                detector_factory=lambda _w: _FakeDetector([frame_boxes] * 4),
            )
            self.assertEqual(0, code)
            payload = json.loads(summary_path.read_text(encoding="utf-8"))
            # Track 3 (bench) never enters summary.tracks; track 1 and 2 appear on frames 1, 2, 4.
            self.assertEqual([1, 2], [t["track_id"] for t in payload["tracks"]])
            self.assertEqual(6, payload["total_observations"])
            pf = payload["pitch_filter"]
            self.assertEqual(1.0, pf["margin_metres"])
            self.assertEqual(4, pf["total_frames"])
            self.assertEqual(3, pf["calibrated_frames"])
            self.assertEqual(1, pf["uncalibrated_frames"])
            self.assertEqual(12, pf["total_detections"])
            self.assertEqual(6, pf["kept_detections"])
            self.assertEqual(3, pf["clamped_detections"])
            self.assertEqual(3, pf["discarded_outside_field"])
            self.assertEqual(3, pf["omitted_uncalibrated"])

    def test_track_video_cli_rejects_bad_calibration_collisions_and_mismatch_before_detector(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            video = _write_video(root / "clip.avi", width=160, height=120, frames=2)
            other_video = _write_video(root / "other.avi", width=160, height=120, frames=2)
            other_video.write_bytes(other_video.read_bytes() + b"extra")
            eye = np.eye(3, dtype=np.float64)
            good_cal = _write_calibration_json(
                root / "good_cal.json", video, Lens(160, 120), {1: eye, 2: eye}
            )
            wrong_sha_cal = _write_calibration_json(
                root / "wrong_sha.json", other_video, Lens(160, 120), {1: eye, 2: eye}
            )
            wrong_res_cal = _write_calibration_json(
                root / "wrong_res.json", video, Lens(320, 240), {1: eye, 2: eye}
            )
            good_cal_bytes = good_cal.read_bytes()

            bad_invocations = [
                # Output colliding with --calibration
                ["--video", str(video), "--output", str(good_cal), "--calibration", str(good_cal)],
                # Summary colliding with --calibration
                [
                    "--video",
                    str(video),
                    "--output",
                    str(root / "o.avi"),
                    "--summary-json",
                    str(good_cal),
                    "--calibration",
                    str(good_cal),
                ],
                # Calibration from a different video (SHA-256 mismatch)
                [
                    "--video",
                    str(video),
                    "--output",
                    str(root / "o.avi"),
                    "--calibration",
                    str(wrong_sha_cal),
                ],
                # Calibration with wrong lens resolution
                [
                    "--video",
                    str(video),
                    "--output",
                    str(root / "o.avi"),
                    "--calibration",
                    str(wrong_res_cal),
                ],
            ]
            for argv in bad_invocations:
                with self.subTest(argv=argv):
                    called = False

                    def fail_factory(_w: str) -> _FakeDetector:
                        nonlocal called
                        called = True
                        return _FakeDetector([])

                    code = track_video_main(argv, detector_factory=fail_factory)
                    self.assertEqual(2, code)
                    self.assertFalse(called)
                    self.assertEqual(good_cal_bytes, good_cal.read_bytes())

            # --pitch-margin and --ball-policy without --calibration fail in argparse
            for flag_argv in (
                ["--video", str(video), "--pitch-margin", "1.0"],
                ["--video", str(video), "--ball-policy", BALL_POLICY_KEEP_IN_FRAME],
            ):
                with self.subTest(argv=flag_argv), self.assertRaises(SystemExit) as ctx:
                    track_video_main(flag_argv)
                self.assertEqual(2, ctx.exception.code)

            # --ball-policy keep_in_frame keeps an off-field ball while discarding off-field people
            aerial_boxes = _boxes(
                [[40, 10, 60, 40], [40, 55, 60, 95], [45, 85, 55, 95]],
                [0, 0, 32],
                [0.9, 0.9, 0.7],
                ids=[1.0, 2.0, 3.0],
            )
            ball_summary = root / "ball_policy_summary.json"
            code = track_video_main(
                [
                    "--video",
                    str(video),
                    "--output",
                    str(root / "ball_policy.avi"),
                    "--calibration",
                    str(good_cal),
                    "--pitch-margin",
                    "1.0",
                    "--ball-policy",
                    BALL_POLICY_KEEP_IN_FRAME,
                    "--summary-json",
                    str(ball_summary),
                    "--progress-every",
                    "0",
                ],
                detector_factory=lambda _w: _FakeDetector([aerial_boxes, aerial_boxes]),
            )
            self.assertEqual(0, code)
            bp_payload = json.loads(ball_summary.read_text(encoding="utf-8"))
            self.assertEqual([1, 3], [t["track_id"] for t in bp_payload["tracks"]])
            self.assertEqual(BALL_POLICY_KEEP_IN_FRAME, bp_payload["pitch_filter"]["ball_policy"])
            self.assertEqual(2, bp_payload["pitch_filter"]["discarded_outside_field"])

            # Direct API also rejects mismatched resolution before opening writer
            with (
                patch("track_video.cv2.VideoWriter") as writer_cls,
                self.assertRaisesRegex(ValueError, "resolution"),
            ):
                track_video(
                    video,
                    root / "out.avi",
                    detector=_FakeDetector([]),
                    calibration=CameraCalibration(Lens(320, 240), {1: eye, 2: eye}),
                    config=PipelineConfig(
                        pitch=PitchConfig(margin_metres=1.0),
                        tracking=TrackingConfig(min_confirmed_frames=2),
                    ),
                )
            writer_cls.assert_not_called()


if __name__ == "__main__":
    unittest.main()
