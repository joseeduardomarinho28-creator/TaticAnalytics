from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tracker_fixtures import TrackerYamlFixtureMixin

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from config import DetectionConfig, PipelineConfig, TrackingConfig
from track_video import _find_tracker_source, _prepare_tracker_config


class TrackerPreparationTest(TrackerYamlFixtureMixin, unittest.TestCase):
    def test_seconds_and_legacy_frames_are_written_without_changing_templates(self):
        for tracker in ("botsort.yaml", "bytetrack.yaml"):
            source = self.tracker_templates[tracker]
            original = source.read_bytes()
            for fps in (25, 30, 60):
                for tracking, expected in (
                    (TrackingConfig(), 2 * fps),
                    (TrackingConfig(max_lost_frames=17), 17),
                    (TrackingConfig(max_lost_seconds=0), 0),
                ):
                    with self.subTest(tracker=tracker, fps=fps, tracking=tracking):
                        config = PipelineConfig(
                            tracking=tracking,
                            detection=DetectionConfig(person_confidence=0.6),
                        )
                        path, text = _prepare_tracker_config(tracker, config, 0.05, fps)
                        self.assertEqual(source, path)
                        for line in (
                            f"track_buffer: {expected}",
                            "track_high_thresh: 0.6",
                            "new_track_thresh: 0.6",
                            "track_low_thresh: 0.05",
                            "# preserved fixture marker",
                        ):
                            self.assertIn(line, text.splitlines())
                        self.assertEqual(original, source.read_bytes())

    def test_lookup_and_preparation_share_the_same_resolved_source(self):
        for name, source in self.tracker_templates.items():
            self.assertEqual(source, _find_tracker_source(name))
            prepared_source, text = _prepare_tracker_config(name, PipelineConfig(), 0.1)
            self.assertEqual(source, prepared_source)
            self.assertIn("track_buffer: 60", text.splitlines())


class TrackerResolutionFailureTest(unittest.TestCase):
    def test_missing_dependency_never_silently_drops_the_two_second_limit(self):
        with patch("track_video._resolve_tracker_yaml", side_effect=ImportError("not installed")):
            self.assertIsNone(_find_tracker_source("botsort.yaml"))
            for name in ("botsort.yaml", "bytetrack.yaml"):
                with self.subTest(tracker=name), self.assertRaisesRegex(ImportError, "override"):
                    _prepare_tracker_config(name, PipelineConfig(), 0.1, 30)
            with self.assertRaises(FileNotFoundError):
                _prepare_tracker_config("missing_tracker.yaml", PipelineConfig(), 0.1)
            # Existing fallback is safe only when every override matches the library defaults.
            self.assertEqual(
                (None, None),
                _prepare_tracker_config(
                    "botsort.yaml",
                    PipelineConfig(tracking=TrackingConfig(max_lost_frames=30)),
                    0.1,
                ),
            )

    def test_explicit_local_yaml_works_without_library_lookup_and_is_unchanged(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "custom.yaml"
            original = "tracker_type: botsort\ntrack_buffer: 30\n"
            path.write_text(original, encoding="utf-8")
            with patch("track_video._resolve_tracker_yaml", side_effect=AssertionError("lookup")):
                self.assertEqual(path, _find_tracker_source(str(path)))
                resolved, text = _prepare_tracker_config(str(path), PipelineConfig(), 0.1, 60)
            self.assertEqual(path, resolved)
            self.assertIn("track_buffer: 120", text.splitlines())
            self.assertEqual(original, path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
