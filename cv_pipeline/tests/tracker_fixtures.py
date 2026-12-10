"""Temporary tracker templates for simulated detectors; no ML dependencies.

Only the library YAML lookup is replaced. The production configuration preparation,
threshold overrides, path protection and temporary tracker files still run normally.
These minimal templates are deliberately not usable as production tracker defaults.
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from unittest.mock import patch


class TrackerYamlFixtureMixin:
    def setUp(self) -> None:
        super().setUp()
        directory = tempfile.TemporaryDirectory(prefix="ta-tracker-fixtures-")
        self.addCleanup(directory.cleanup)
        self.tracker_templates = {}
        for kind in ("botsort", "bytetrack"):
            path = Path(directory.name) / f"{kind}.yaml"
            path.write_text(
                f"tracker_type: {kind}\ntrack_buffer: 30\n"
                "track_high_thresh: 0.25\nnew_track_thresh: 0.25\n"
                "track_low_thresh: 0.1\n# preserved fixture marker\n",
                encoding="utf-8",
            )
            self.tracker_templates[path.name] = path
        resolver = patch(
            "track_video._resolve_tracker_yaml", side_effect=self.resolve_tracker_fixture
        )
        resolver.start()
        self.addCleanup(resolver.stop)

    def resolve_tracker_fixture(self, name: str) -> Path:
        try:
            return self.tracker_templates[name]
        except KeyError as error:
            raise FileNotFoundError(f"Tracker fixture not found: {name}") from error
