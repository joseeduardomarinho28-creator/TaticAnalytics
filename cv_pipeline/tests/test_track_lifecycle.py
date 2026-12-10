from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from test_pipeline import _FakeFootballDetector, _write_camera_calibration, _write_synthetic_video
from tracker_fixtures import TrackerYamlFixtureMixin

from config import ConfigError, ExportConfig, PipelineConfig, TeamConfig, TrackingConfig
from pipeline import run_pipeline
from pipeline_checkpoint import META_FILENAME
from track_lifecycle import TrackLifecycle, summarize_lifecycle
from track_video import TrackTrackerState, extract_tracks
from video_io import FrameMask


class LifecycleTest(unittest.TestCase):
    def test_boundary_reopen_collision_and_zero(self):
        life = TrackLifecycle(2)
        self.assertEqual({7: 7}, life.update(1, [(7, "player")]))
        life.update(2, [])
        life.update(3, [])
        self.assertEqual({7: 7}, life.update(4, [(7, "player")]))
        for frame in (5, 6, 7):
            life.update(frame, [])
        self.assertEqual([7], life.event["expired"])
        self.assertEqual({7: 8}, life.update(8, [(7, "player")]))
        self.assertEqual([8], life.event["reopened"])
        self.assertEqual({8: 9}, life.update(9, [(8, "referee")]))
        for limit in (0, 2):
            life = TrackLifecycle(limit)
            life.update(1, [(1, "player")])
            life.update(limit + 3, [(1, "player")])
            self.assertEqual([1], life.event["expired"])
            self.assertEqual([2], life.event["reopened"])
        life = TrackLifecycle(0)
        life.update(1, [(1, "player")])
        self.assertEqual({1: 1}, life.update(2, [(1, "player")]))
        life.update(3, [])
        self.assertEqual([1], life.event["expired"])

    def test_unordered_raw_ids_and_resume_namespace(self):
        life = TrackLifecycle(2)
        self.assertEqual({20: 20, 10: 10}, life.update(1, [(20, "player"), (10, "player")]))
        resumed = TrackLifecycle(2, next_id=21)
        mapping = resumed.update(6, [(10, "player"), (20, "referee")])
        self.assertTrue(all(identity > 20 for identity in mapping.values()))
        self.assertEqual(2, len(set(mapping.values())))

    def test_fragmentation_warning_does_not_reject_observations(self):
        life = TrackLifecycle(60)
        life.update(1, [(i, "player") for i in range(1, 24)])
        report = summarize_lifecycle(
            [{"frame_index": 1, "lifecycle": life.event}],
            fps=30,
            limit=60,
            configured_seconds=2,
            configured_frames=None,
        )
        self.assertEqual(23, report["observed_unique_ids"]["player"])
        self.assertEqual(23, len(report["tracks"]))
        self.assertEqual(1, len(report["warnings"]))
        self.assertEqual(0, report["expired_by_absence"])

    def test_configuration(self):
        for fps in (25, 30, 60):
            self.assertEqual(2 * fps, TrackingConfig().lost_frames(fps))
        self.assertEqual(60, TrackingConfig(max_lost_seconds=2).lost_frames(29.97))
        self.assertEqual(0, TrackingConfig(max_lost_seconds=0).lost_frames(30))
        self.assertEqual(30, TrackingConfig(max_lost_frames=30).lost_frames(60))
        for field in ("max_lost_frames", "max_lost_seconds"):
            for value in (None, True, -1, "2", float("inf"), float("nan")):
                with self.subTest(field=field, value=value), self.assertRaises(ConfigError):
                    PipelineConfig.from_mapping({"tracking": {field: value}})
        for value in (0, -1, True, float("inf"), float("nan")):
            with self.assertRaises(ConfigError):
                TrackingConfig().lost_frames(value)
        with self.assertRaises(ConfigError):
            PipelineConfig.from_mapping(
                {
                    "tracking": {
                        "max_lost_frames": 60,
                        "max_lost_seconds": 2,
                    }
                }
            )
        with self.assertRaises(ConfigError):
            TrackingConfig(max_lost_frames=60, max_lost_seconds=2)

    def test_extract_empty_frames_reconfirmation_and_stationary_detections(self):
        state = TrackTrackerState(lifecycle=TrackLifecycle(0))

        def extract(frame, present=True, raw_id=1, confidence=0.9):
            result = (
                SimpleNamespace(
                    names={0: "player"},
                    boxes=SimpleNamespace(
                        xyxy=[[10, 10, 20, 30]],
                        cls=[0],
                        conf=[confidence],
                        id=[raw_id],
                    ),
                )
                if present
                else None
            )
            return extract_tracks(
                result,
                frame_index=frame,
                frame_width=100,
                frame_height=100,
                frame_mask=FrameMask(),
                state=state,
                min_confirmed_frames=2,
                person_confidence=0.25,
            )[0]

        self.assertEqual("tentative", extract(1)[0].state.value)
        self.assertEqual("confirmed", extract(2)[0].state.value)
        self.assertEqual([], extract(3, False))
        returned = extract(4)[0]
        self.assertEqual(2, returned.track_id)
        self.assertEqual("tentative", returned.state.value)
        self.assertEqual("confirmed", extract(5)[0].state.value)
        # Internal identity 2 must not admit an unrelated low-confidence raw ID 2.
        self.assertEqual([], extract(6, raw_id=2, confidence=0.1))
        self.assertEqual(3, extract(7, raw_id=2)[0].track_id)

    def test_persisted_events_and_no_eof_expiration(self):
        life = TrackLifecycle(1)
        records = []
        for frame, people in (
            (1, [(1, "player")]),
            (2, []),
            (3, []),
            (4, [(1, "player"), (8, "referee")]),
        ):
            life.update(frame, people)
            records.append({"frame_index": frame, "lifecycle": life.event})
        report = summarize_lifecycle(
            json.loads(json.dumps(records)),
            fps=30,
            limit=1,
            configured_seconds=None,
            configured_frames=1,
        )
        self.assertEqual(1, report["expired_by_absence"])
        self.assertEqual(1, report["reopened_raw_ids"])
        self.assertEqual({"player": 2, "referee": 1}, report["observed_unique_ids"])
        self.assertNotIn("expired_at_frame", report["tracks"][-1])


class LifecyclePipelineTest(TrackerYamlFixtureMixin, unittest.TestCase):
    def test_gap_splits_people_but_calibration_gap_does_not(self):
        class GapDetector(_FakeFootballDetector):
            def track(self, frame, **kwargs):
                results = super().track(frame, **kwargs)
                if self.calls in {7, 8}:
                    results[0].boxes.id = None
                return results

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            video = _write_synthetic_video(root / "clip.avi", 20)
            calibration = _write_camera_calibration(
                root / "camera.json", video, 20, uncalibrated={13, 14, 15}
            )
            config = PipelineConfig(
                tracking=TrackingConfig(max_lost_frames=1, min_confirmed_frames=2),
                export=ExportConfig(min_player_trail_frames=2),
                team=TeamConfig(fit_frames=4, min_samples_to_fit=4),
            )
            kwargs = dict(
                config=config, device="cpu", work_dir=root / "work", batch_size=5, progress_every=0
            )
            summary = run_pipeline(
                video, calibration, root / "tracking.json", detector=GapDetector(20), **kwargs
            )
            self.assertTrue(summary.validation_valid)
            report = summary.lifecycle
            # Includes the off-field observation diagnostic, never exported.
            self.assertEqual(4, report["expired_by_absence"])
            self.assertEqual(3, report["reopened_raw_ids"])
            self.assertEqual({"player": 4, "referee": 2}, report["exported_unique_ids"])
            payload = json.loads((root / "tracking.json").read_text())
            for index in (6, 7, 12, 13, 14):
                self.assertEqual([], payload["frames"][index]["entities"])
            cached = run_pipeline(
                video,
                calibration,
                root / "cached.json",
                detector=GapDetector(20),
                resume=True,
                **kwargs,
            )
            self.assertEqual(report, cached.lifecycle)

    def test_resume_breaks_and_old_schema_rejection(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            video = _write_synthetic_video(root / "clip.avi", 20)
            calibration = _write_camera_calibration(root / "camera.json", video, 20)
            config = PipelineConfig(
                export=ExportConfig(min_player_trail_frames=2),
                team=TeamConfig(fit_frames=4, min_samples_to_fit=4),
            )
            kwargs = dict(
                config=config, device="cpu", work_dir=root / "work", batch_size=5, progress_every=0
            )
            with self.assertRaisesRegex(RuntimeError, "interruption"):
                run_pipeline(
                    video,
                    calibration,
                    root / "output.json",
                    detector=_FakeFootballDetector(20, fail_on_call=8),
                    **kwargs,
                )
            summary = run_pipeline(
                video,
                calibration,
                root / "output.json",
                detector=_FakeFootballDetector(20),
                resume=True,
                **kwargs,
            )
            self.assertEqual([6], summary.lifecycle["restart_frames"])
            self.assertEqual(0, summary.lifecycle["expired_by_absence"])
            self.assertGreater(summary.lifecycle["restart_open_tracks"], 0)
            batches = sorted((root / "work" / "batches").glob("*.json"))
            records = [
                record for batch in batches for record in json.loads(batch.read_text())["frames"]
            ]
            before = {
                identity
                for record in records[:5]
                for identity, _ in record["lifecycle"]["observed"]
            }
            after = {
                identity
                for record in records[5:]
                for identity, _ in record["lifecycle"]["observed"]
            }
            self.assertTrue(before.isdisjoint(after))
            meta_path = root / "work" / META_FILENAME
            meta = json.loads(meta_path.read_text())
            meta["schema_version"] = 2
            meta_path.write_text(json.dumps(meta))
            with self.assertRaisesRegex(ValueError, "new --work-dir"):
                run_pipeline(
                    video,
                    calibration,
                    root / "output.json",
                    detector=_FakeFootballDetector(20),
                    resume=True,
                    **kwargs,
                )


if __name__ == "__main__":
    unittest.main()
