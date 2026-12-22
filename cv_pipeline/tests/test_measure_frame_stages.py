"""Unit tests for cv_pipeline/scripts/measure_frame_stages.py (TA-216), synthetic data only."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from measure_frame_stages import (
    CAL_FEW_MATCHES,
    CAL_KEYFRAMES,
    CAL_OK,
    CAL_OTHER,
    CAL_SINGLE_SOURCE,
    CAL_SINGLE_UNVERIFIED,
    CAL_TEMPORAL,
    CAL_UNKNOWN,
    CAUSE_CALIBRATION,
    CAUSE_EXPORT,
    CAUSE_NONE,
    CAUSE_NOT_SEEN,
    CAUSE_PITCH,
    CAUSE_UNCONFIRMED,
    build_frame_stages,
    calibration_category,
    load_batch_records,
    load_calibration_categories,
    load_exported_players,
    main,
    replay_export_rules,
    report,
    summarize,
)


def _track(track_id: int, *, class_name: str = "player", confirmed: bool = True) -> dict:
    return {
        "track_id": track_id,
        "class_name": class_name,
        "confidence": 0.9,
        "confirmed": confirmed,
        "x_metres": 50.0,
        "y_metres": 30.0,
        "color_feature": None,
    }


def _record(index: int, *, calibrated: bool, observed: int, tracks: list[dict]) -> dict:
    seen = [[i, "player"] for i in range(1, observed + 1)] + [[99, "referee"]]
    return {
        "lifecycle": {"observed": seen, "expired": [], "reopened": []},
        "frame_index": index,
        "calibrated": calibrated,
        "tracks": tracks if calibrated else [],
    }


def _write_run(root: Path) -> None:
    batches = root / "work" / "batches"
    batches.mkdir(parents=True)
    frames = [
        _record(1, calibrated=True, observed=2, tracks=[_track(1), _track(2)]),
        _record(2, calibrated=False, observed=2, tracks=[]),
    ]
    (batches / "batch_000001_000002.json").write_text(
        json.dumps({"start_frame": 1, "end_frame": 2, "frames": frames}), encoding="utf-8"
    )
    motion = root / "work" / "camera_motion"
    motion.mkdir(parents=True)
    identity = [[1, 0, 0], [0, 1, 0], [0, 0, 1]]
    (motion / "camera_calibration.json").write_text(
        json.dumps(
            {
                "frames": [
                    {"frame_index": 1, "matrix_undistorted_pixel_to_metre": identity},
                    {
                        "frame_index": 2,
                        "matrix_undistorted_pixel_to_metre": None,
                        "reason": "inconsistência temporal (0.300 m entre quadros 1 e 2)",
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    entities = [
        {"id": 1, "type": "player", "team_id": 1, "x": 1.0, "y": 1.0},
        {"id": 2, "type": "player", "team_id": 2, "x": 2.0, "y": 2.0},
        {"id": 0, "type": "ball", "x": 3.0, "y": 3.0},
    ]
    (root / "tracking.json").write_text(
        json.dumps(
            {
                "match_info": {"frame_rate": 2.0},
                "frames": [
                    {"frame_id": 1, "timestamp": 0.5, "entities": entities},
                    {"frame_id": 2, "timestamp": 1.0, "entities": []},
                ],
            }
        ),
        encoding="utf-8",
    )


_RED = [0.0, 0.6, 0.8]
_WHITE = [0.5, 0.05, 0.9]


def _replay_records(frames: int = 20) -> list[dict]:
    """Four confirmed players (two per team) walking slowly, plus a frame without calibration."""
    records = []
    for index in range(1, frames + 1):
        tracks = []
        for tid, colour in ((1, _RED), (2, _RED), (3, _WHITE), (4, _WHITE)):
            track = _track(tid)
            track["x_metres"] = 10.0 * tid + 0.05 * index
            track["y_metres"] = 30.0
            track["color_feature"] = list(colour)
            tracks.append(track)
        calibrated = index != frames
        records.append(_record(index, calibrated=calibrated, observed=4, tracks=tracks))
    return records


def _write_replay_calibration(path: Path, frames: int) -> None:
    identity = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "video_sha256": "0" * 64,
                "lens": {"width": 1920, "height": 1080, "k1": 0.0},
                "config": {"propagation_method": "orb_keyframe"},
                "frames": [
                    {
                        "frame_index": i,
                        "matrix_undistorted_pixel_to_metre": None if i == frames else identity,
                        "sources": [{"keyframe": i, "matches": 0, "inliers": 0}],
                        "next_keyframe_weight": None,
                        "disagreement_metres": None,
                        "reason": "poucas correspondências confiáveis" if i == frames else None,
                    }
                    for i in range(1, frames + 1)
                ],
            }
        ),
        encoding="utf-8",
    )


class MeasureFrameStagesTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_calibration_category_groups_reasons(self) -> None:
        assert calibration_category(None, True) == CAL_OK
        assert calibration_category(None, False) == CAL_UNKNOWN
        assert (
            calibration_category("inconsistência temporal (0.203 m entre quadros 1 e 2)", False)
            == CAL_TEMPORAL
        )
        # Double-encoded text still classifies because only ASCII fragments are matched.
        assert calibration_category("inconsistÃªncia temporal em trecho isolado", False) == (
            CAL_TEMPORAL
        )
        assert calibration_category("fonte única sem verificação temporal", False) == (
            CAL_SINGLE_UNVERIFIED
        )
        assert calibration_category("fonte Ãºnica sem verificaÃ§Ã£o temporal", False) == (
            CAL_SINGLE_UNVERIFIED
        )
        far = calibration_category("fonte única distante (161 quadros)", False)
        assert far == CAL_SINGLE_SOURCE
        assert calibration_category("fonte única fraca (72 inliers)", False) == CAL_SINGLE_SOURCE
        assert calibration_category("poucas correspondências confiáveis", False) == CAL_FEW_MATCHES
        assert calibration_category("quadros-chave discordam (2.10 m)", False) == CAL_KEYFRAMES
        assert calibration_category("mistura dos quadros-chave sem solução", False) == CAL_KEYFRAMES
        assert calibration_category("algo novo", False) == CAL_OTHER

    def test_cause_of_zero_follows_the_first_empty_stage(self) -> None:
        records = [
            _record(1, calibrated=True, observed=3, tracks=[_track(1), _track(2), _track(3)]),
            _record(2, calibrated=False, observed=22, tracks=[]),
            _record(3, calibrated=True, observed=0, tracks=[]),
            _record(4, calibrated=True, observed=2, tracks=[]),
            _record(5, calibrated=True, observed=2, tracks=[_track(1, confirmed=False)]),
            _record(6, calibrated=True, observed=2, tracks=[_track(1), _track(2)]),
        ]
        exported = {1: 3, 2: 0, 3: 0, 4: 0, 5: 0, 6: 0}
        rows = build_frame_stages(records, exported=exported)
        assert [r.cause_of_zero() for r in rows] == [
            CAUSE_NONE,
            CAUSE_CALIBRATION,
            CAUSE_NOT_SEEN,
            CAUSE_PITCH,
            CAUSE_UNCONFIRMED,
            CAUSE_EXPORT,
        ]
        assert rows[1].observed == 22 and rows[1].metres == 0
        assert rows[5].confirmed == 2

    def test_goalkeepers_count_as_players_and_referees_and_ball_do_not(self) -> None:
        tracks = [
            _track(1),
            _track(2, class_name="goalkeeper"),
            _track(3, class_name="referee"),
            _track(-1, class_name="ball"),
        ]
        rows = build_frame_stages([_record(1, calibrated=True, observed=2, tracks=tracks)])
        assert rows[0].metres == 2
        assert rows[0].observed == 2

    def test_replay_fills_rule_omissions_and_mismatch_count(self) -> None:
        records = [
            _record(1, calibrated=True, observed=2, tracks=[_track(1), _track(2)]),
            _record(2, calibrated=True, observed=2, tracks=[_track(1), _track(2)]),
        ]
        replay = {1: (Counter({"speed_jump": 1}), 1), 2: (Counter(), 2)}
        rows = build_frame_stages(records, exported={1: 1, 2: 1}, replay=replay)
        assert rows[0].rule_omissions["speed_jump"] == 1
        result = report(rows, fps=1.0, width=10.0)
        assert result["replay_mismatched_frames"] == 1
        assert result["overall"]["rule_omissions"] == {"speed_jump": 1}

    def test_summarize_windows_by_timestamp(self) -> None:
        records = [
            _record(i, calibrated=i <= 2, observed=4, tracks=[_track(1), _track(2)])
            for i in range(1, 5)
        ]
        rows = build_frame_stages(records, exported={1: 2, 2: 2, 3: 0, 4: 0})
        first = summarize(rows, 1.0, start=0.0, end=3.0)  # frames 1 and 2
        assert first["frames"] == 2
        assert first["calibrated_frames"] == 2
        assert first["mean_final"] == 2.0
        assert first["zero_final_frames"] == 0
        second = summarize(rows, 1.0, start=3.0, end=5.0)  # frames 3 and 4
        assert second["zero_causes"] == {CAUSE_CALIBRATION: 2}
        assert second["mean_observed_uncalibrated"] == 4.0
        result = report(rows, fps=1.0, width=2.0)
        assert [w["frames"] for w in result["windows"]] == [1, 2, 1]
        assert result["uncalibrated_frames_with_observed_players"] == 2

    def test_loaders_and_main_on_a_synthetic_run(self) -> None:
        _write_run(self.tmp_path)
        records = load_batch_records(self.tmp_path / "work" / "batches", self.tmp_path)
        assert [r["frame_index"] for r in records] == [1, 2]
        categories = load_calibration_categories(
            self.tmp_path / "work" / "camera_motion" / "camera_calibration.json", self.tmp_path
        )
        assert categories == {1: CAL_OK, 2: CAL_TEMPORAL}
        exported, fps = load_exported_players(self.tmp_path / "tracking.json", self.tmp_path)
        assert exported == {1: 2, 2: 0}
        assert fps == 2.0

        out = self.tmp_path / "out.json"
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            assert main([str(self.tmp_path), "--json", str(out)]) == 0
        result = json.loads(out.read_text(encoding="utf-8"))
        assert result["zero_frames"] == 1
        assert result["zero_causes"] == {CAUSE_CALIBRATION: 1}
        assert result["zero_calibration_categories"] == {CAL_TEMPORAL: 1}
        assert "Quadros: 2" in stdout.getvalue()

    def test_load_batch_records_rejects_repeated_frames(self) -> None:
        batches = self.tmp_path / "batches"
        batches.mkdir()
        frame = _record(1, calibrated=True, observed=1, tracks=[_track(1)])
        for name in ("batch_000001_000001.json", "batch_000001_000001b.json"):
            (batches / name).write_text(json.dumps({"frames": [frame]}), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "repeated"):
            load_batch_records(batches, self.tmp_path)

    def test_load_batch_records_rejects_bad_shapes(self) -> None:
        batches = self.tmp_path / "batches"
        batches.mkdir()
        (batches / "batch_1.json").write_text(
            json.dumps({"frames": [{"frame_index": True, "calibrated": True}]}), encoding="utf-8"
        )
        with self.assertRaisesRegex(ValueError, "integer index"):
            load_batch_records(batches, self.tmp_path)
        (batches / "batch_1.json").write_text(
            json.dumps({"frames": [{"frame_index": 1, "calibrated": "yes", "tracks": []}]}),
            encoding="utf-8",
        )
        with self.assertRaisesRegex(ValueError, "calibrated"):
            load_batch_records(batches, self.tmp_path)
        (batches / "batch_1.json").write_text("not json", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Invalid JSON"):
            load_batch_records(batches, self.tmp_path)

    def test_load_batch_records_rejects_paths_outside_the_root(self) -> None:
        inside = self.tmp_path / "root"
        outside = self.tmp_path / "elsewhere" / "batches"
        inside.mkdir()
        outside.mkdir(parents=True)
        with self.assertRaisesRegex(ValueError, "outside"):
            load_batch_records(outside, inside)

    def test_main_requires_fps_without_tracking(self) -> None:
        _write_run(self.tmp_path)
        (self.tmp_path / "tracking.json").unlink()
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            main([str(self.tmp_path)])
        with contextlib.redirect_stdout(io.StringIO()):
            assert main([str(self.tmp_path), "--fps", "2"]) == 0

    def test_calibration_and_tracking_loaders_reject_bad_or_repeated_frames(self) -> None:
        calib = self.tmp_path / "camera_calibration.json"
        tracking = self.tmp_path / "tracking.json"
        for frames in ([1, 1], [0], [-3]):
            calib.write_text(
                json.dumps(
                    {
                        "frames": [
                            {"frame_index": i, "matrix_undistorted_pixel_to_metre": None}
                            for i in frames
                        ]
                    }
                ),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "bad or repeated"):
                load_calibration_categories(calib, self.tmp_path)
            tracking.write_text(
                json.dumps({"frames": [{"frame_id": i, "entities": []} for i in frames]}),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "bad or repeated"):
                load_exported_players(tracking, self.tmp_path)

    def test_replay_export_rules_runs_the_real_classifier_and_rules(self) -> None:
        frames = 20
        calib = self.tmp_path / "camera_calibration.json"
        _write_replay_calibration(calib, frames)
        replay = replay_export_rules(
            _replay_records(frames), calib, fps=30.0, config_path=None, pitch_margin=None
        )
        self.assertEqual(sorted(replay), list(range(1, frames + 1)))
        omissions, players = replay[1]
        self.assertEqual(players, 4)
        self.assertEqual(sum(omissions.values()), 0)
        self.assertEqual(replay[frames][1], 0)  # no calibration, no players

    def test_main_replay_matches_the_exported_file(self) -> None:
        frames = 20
        batches = self.tmp_path / "work" / "batches"
        batches.mkdir(parents=True)
        (batches / "batch_000001_000020.json").write_text(
            json.dumps({"frames": _replay_records(frames)}), encoding="utf-8"
        )
        motion = self.tmp_path / "work" / "camera_motion"
        motion.mkdir(parents=True)
        _write_replay_calibration(motion / "camera_calibration.json", frames)
        player = {"id": 1, "type": "player", "team_id": 1, "x": 1.0, "y": 1.0}
        (self.tmp_path / "tracking.json").write_text(
            json.dumps(
                {
                    "match_info": {"frame_rate": 30.0},
                    "frames": [
                        {"frame_id": i, "entities": [player] * (4 if i < frames else 0)}
                        for i in range(1, frames + 1)
                    ],
                }
            ),
            encoding="utf-8",
        )
        out = self.tmp_path / "out.json"
        with contextlib.redirect_stdout(io.StringIO()):
            assert main([str(self.tmp_path), "--replay-export", "--json", str(out)]) == 0
        result = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(result["replay_mismatched_frames"], 0)
        self.assertEqual(result["zero_causes"], {CAUSE_CALIBRATION: 1})

    def test_replay_export_rules_limits_config_and_calibration_size(self) -> None:
        calib = self.tmp_path / "camera_calibration.json"
        _write_replay_calibration(calib, 3)
        config = self.tmp_path / "pipeline.json"
        config.write_text("{}", encoding="utf-8")
        with mock.patch("measure_frame_stages.MAX_INPUT_BYTES", 1):
            with self.assertRaisesRegex(ValueError, "larger than"):
                replay_export_rules(
                    _replay_records(3), calib, fps=30.0, config_path=config, pitch_margin=None
                )
            with self.assertRaisesRegex(ValueError, "larger than"):
                replay_export_rules(
                    _replay_records(3), calib, fps=30.0, config_path=None, pitch_margin=None
                )


if __name__ == "__main__":
    unittest.main()
