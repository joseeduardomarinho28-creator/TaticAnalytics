"""Tests for publishing finished CV pipeline runs to the local inbox (TA-181)."""

from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import cv2
import numpy as np

_ROOT = Path(__file__).resolve().parents[1]
_SRC_DIR = str(_ROOT / "src")
_SCRIPTS_DIR = str(_ROOT / "scripts")
for _entry in (_SRC_DIR, _SCRIPTS_DIR):
    if _entry not in sys.path:
        sys.path.insert(0, _entry)

import publish_run as publish_run_cli
from swap_report import replaced_after_first_read

import inbox_publish
import pipeline_cli
from exporter import FrameObservation, export_tracking_json
from inbox_publish import (
    DEFAULT_INBOX_ENV_VAR,
    DESCRIPTOR_FILENAME,
    FINGERPRINT_ALGORITHM,
    FINGERPRINT_CHUNK_BYTES,
    INBOX_FORMAT_VERSION,
    TRACKING_FILENAME,
    InboxPublishError,
    compute_sha256,
    compute_video_fingerprint,
    default_inbox_dir,
    is_run_complete,
    publish_run,
)

SAMPLE_TRACKING = {
    "match_info": {
        "video_name": "teste_partida.mp4",
        "frame_rate": 30.0,
        "resolution": {"width": 1920, "height": 1080},
    },
    "frames": [
        {
            "frame_id": 1,
            "timestamp": 0.033,
            "entities": [
                {"id": 0, "type": "ball", "team_id": None, "x": 52.5, "y": 34.0},
                {"id": 1, "type": "player", "team_id": 1, "x": 40.0, "y": 25.0},
            ],
        }
    ],
}
_MINIMAL_REPORT = '{"schema_version": 1, "lens": {"width": 640, "height": 360}, "frames": []}'


def _write_tracking(path: Path, payload: dict | None = None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload if payload is not None else SAMPLE_TRACKING, indent=2) + "\n",
        encoding="utf-8",
    )
    return path


class InboxPublishTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _calibration_inputs(self, folder: Path) -> tuple[Path, Path, dict]:
        example = _ROOT.parent / "docs/reference/examples/calibration-sidecar-v1.json"
        expected = json.loads(example.read_text(encoding="utf-8"))
        tracking = _write_tracking(
            folder / "tracking.json",
            {
                "match_info": {"frame_rate": 30, "resolution": {"width": 640, "height": 360}},
                "frames": [
                    {"frame_id": index, "timestamp": round(index / 30, 3), "entities": []}
                    for index in (1, 2)
                ],
            },
        )
        video = folder / "video.mp4"
        # A real one: the publisher asks the video for its rate (TA-246).
        clip = folder / "clip.avi"
        writer = cv2.VideoWriter(str(clip), cv2.VideoWriter_fourcc(*"MJPG"), 30, (640, 360))
        if not writer.isOpened():
            self.skipTest("OpenCV MJPG codec unavailable")
        for level in (0, 100):
            writer.write(np.full((360, 640, 3), level, np.uint8))
        writer.release()
        clip.replace(video)
        expected["video_sha256"] = compute_sha256(video)
        return tracking, video, expected

    def test_calibration_is_trimmed_deterministic_and_published_before_descriptor(self) -> None:
        tracking, video, expected = self._calibration_inputs(self.tmp_path)
        report = {
            **expected,
            "schema_version": 1,
            "video": {**expected["video"], "path": "private.mp4"},
            "frames": [{**frame, "diagnostic": "discard"} for frame in expected["frames"]],
        }
        camera = tracking.parent / "work/camera_motion/camera_calibration.json"
        camera.parent.mkdir(parents=True)
        camera.write_text(json.dumps(report), encoding="utf-8")
        write_json = inbox_publish._atomic_write_json
        writes = []

        def observed_write(path, payload, **kwargs):
            writes.append(path.name)
            if path.name == "match.json":
                self.assertTrue(path.with_name("calibration.json").is_file())
                self.assertEqual(payload["calibration_file"], "calibration.json")
            write_json(path, payload, **kwargs)

        with mock.patch.object(inbox_publish, "_atomic_write_json", side_effect=observed_write):
            runs = [
                publish_run(
                    tracking_path=tracking,
                    source_video=video,
                    inbox_dir=self.tmp_path / "inbox",
                    run_id=run_id,
                )
                for run_id in ("first", "second")
            ]
        self.assertEqual(writes, ["calibration.json", "match.json"] * 2)
        first, second = [(run.run_dir / "calibration.json").read_bytes() for run in runs]
        self.assertEqual(first, second)
        self.assertEqual(json.loads(first), expected)

    def test_old_report_without_k1_is_published_without_distortion(self) -> None:
        tracking, video, expected = self._calibration_inputs(self.tmp_path)
        camera = self.tmp_path / "old_report.json"
        lens = {key: expected["lens"][key] for key in ("width", "height")}
        camera.write_text(json.dumps({**expected, "lens": lens}), encoding="utf-8")
        result = publish_run(
            tracking_path=tracking,
            source_video=video,
            camera_calibration=camera,
            inbox_dir=self.tmp_path / "inbox",
        )
        published = json.loads((result.run_dir / "calibration.json").read_bytes())
        self.assertEqual({**lens, "k1": 0.0}, published["lens"])

    def test_bad_calibration_omitted_with_warning(self) -> None:
        tracking, video, expected = self._calibration_inputs(self.tmp_path)
        camera = self.tmp_path / "explicit.json"
        for index, contents in enumerate(
            [
                None,
                "{broken",
                json.dumps({**expected, "lens": {**expected["lens"], "k1": float("nan")}}),
                json.dumps({**expected, "video": {**expected["video"], "frame_count": 3}}),
                json.dumps({**expected, "video_sha256": "1" * 64}),
            ]
        ):
            with self.subTest(index=index), contextlib.redirect_stderr(io.StringIO()) as stderr:
                if contents is not None:
                    camera.write_text(contents, encoding="utf-8")
                result = publish_run(
                    tracking_path=tracking,
                    source_video=video,
                    camera_calibration=camera,
                    fixed_camera_reviewed=index < 3,  # Invalid reports need the review.
                    inbox_dir=self.tmp_path / "inbox",
                )
                self.assertIn("WARNING: Could not publish calibration sidecar", stderr.getvalue())
                self.assertNotIn(
                    "calibration_file", json.loads(result.descriptor_path.read_bytes())
                )
                self.assertFalse((result.run_dir / "calibration.json").exists())

    def test_explicit_camera_cli_and_descriptor_failure_cleanup(self) -> None:
        tracking, video, expected = self._calibration_inputs(self.tmp_path)
        camera = self.tmp_path / "explicit.json"
        camera.write_text(json.dumps(expected), encoding="utf-8")
        inbox = self.tmp_path / "inbox"
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(
                publish_run_cli.main(
                    [
                        "--tracking",
                        str(tracking),
                        "--video",
                        str(video),
                        "--camera-calibration",
                        str(camera),
                        "--inbox-dir",
                        str(inbox),
                        "--run-id",
                        "explicit",
                    ]
                ),
                0,
            )
        self.assertTrue((inbox / "explicit" / "calibration.json").is_file())
        write_json = inbox_publish._atomic_write_json

        def fail_descriptor(path, payload, **kwargs):
            if path.name == "match.json":
                self.assertTrue(path.with_name("calibration.json").is_file())
                raise OSError("could not write descriptor")
            write_json(path, payload, **kwargs)

        with (
            mock.patch.object(inbox_publish, "_atomic_write_json", side_effect=fail_descriptor),
            self.assertRaisesRegex(OSError, "could not write descriptor"),
        ):
            publish_run(
                tracking_path=tracking,
                source_video=video,
                camera_calibration=camera,
                inbox_dir=inbox,
                run_id="failed",
            )
        self.assertFalse((inbox / "failed" / "calibration.json").exists())
        self.assertFalse((inbox / "failed" / "match.json").exists())

    def test_default_inbox_dir_uses_home_and_env_override(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(DEFAULT_INBOX_ENV_VAR, None)
            self.assertEqual(default_inbox_dir(), Path.home() / ".taticanalytics" / "inbox")

        with mock.patch.dict(os.environ, {DEFAULT_INBOX_ENV_VAR: "/custom/tatic-inbox"}):
            self.assertEqual(default_inbox_dir(), Path("/custom/tatic-inbox"))

    def test_publish_run_writes_verbatim_tracking_and_descriptor(self) -> None:
        src_tracking = _write_tracking(self.tmp_path / "out" / "tracking.json")
        src_video = self.tmp_path / "videos" / "teste_partida.mp4"
        src_video.parent.mkdir(parents=True, exist_ok=True)
        src_video.write_bytes(b"small-video-bytes-for-test")
        annotated = self.tmp_path / "out" / "annotated.mp4"
        annotated.write_bytes(b"annotated-video-bytes")
        inbox = self.tmp_path / "inbox"
        fixed_time = dt.datetime(2026, 12, 17, 15, 30, 0, tzinfo=dt.timezone.utc)

        result = publish_run(
            tracking_path=src_tracking,
            source_video=src_video,
            inbox_dir=inbox,
            annotated_video=annotated,
            home_team="Time A",
            away_team="Time B",
            competition="Liga Local",
            home_team_id=1,
            now_utc=fixed_time,
        )

        self.assertEqual(result.run_dir.parent, inbox)
        self.assertTrue(is_run_complete(result.run_dir))
        self.assertEqual(result.tracking_path.read_bytes(), src_tracking.read_bytes())
        self.assertEqual(result.tracking_sha256, compute_sha256(src_tracking))
        self.assertFalse((result.run_dir / "teste_partida.mp4").exists())
        self.assertFalse((result.run_dir / "annotated.mp4").exists())

        descriptor = json.loads(result.descriptor_path.read_text(encoding="utf-8"))
        self.assertEqual(descriptor["format_version"], INBOX_FORMAT_VERSION)
        self.assertNotIn("calibration_file", descriptor)
        self.assertFalse((result.run_dir / "calibration.json").exists())
        self.assertEqual(descriptor["run_id"], result.run_id)
        self.assertEqual(descriptor["created_at"], "2026-12-17T15:30:00Z")
        self.assertEqual(descriptor["tracking_file"], TRACKING_FILENAME)
        self.assertEqual(descriptor["tracking_sha256"], result.tracking_sha256)
        self.assertEqual(
            descriptor["source_video"],
            {
                "path": str(src_video.resolve()),
                "file_name": "teste_partida.mp4",
                "file_size_bytes": len(b"small-video-bytes-for-test"),
                "fingerprint_sha256": hashlib.sha256(b"small-video-bytes-for-test").hexdigest(),
                "fingerprint_algorithm": FINGERPRINT_ALGORITHM,
            },
        )
        self.assertEqual(descriptor["annotated_video_path"], str(annotated.resolve()))
        self.assertEqual(descriptor["home_team"], "Time A")
        self.assertEqual(descriptor["away_team"], "Time B")
        self.assertEqual(descriptor["competition"], "Liga Local")
        self.assertEqual(descriptor["home_team_id"], 1)

    def test_video_fingerprint_uses_head_and_tail_for_large_files(self) -> None:
        video = self.tmp_path / "large.mp4"
        head = b"H" * FINGERPRINT_CHUNK_BYTES
        middle = b"M" * 50_000
        tail = b"T" * FINGERPRINT_CHUNK_BYTES
        video.write_bytes(head + middle + tail)

        size, digest = compute_video_fingerprint(video)
        self.assertEqual(size, len(head) + len(middle) + len(tail))
        self.assertEqual(digest, hashlib.sha256(head + tail).hexdigest())

        video.write_bytes(head + (b"X" * 50_000) + tail)
        self.assertEqual(compute_video_fingerprint(video), (size, digest))

        video.write_bytes(head + middle + (b"Z" * FINGERPRINT_CHUNK_BYTES))
        _, altered_digest = compute_video_fingerprint(video)
        self.assertNotEqual(altered_digest, digest)

    def test_foreign_linux_source_path_preserved_verbatim_on_windows(self) -> None:
        src_tracking = _write_tracking(self.tmp_path / "tracking.json")
        foreign_linux_path = "/kaggle/input/tatic-video/teste_partida.mp4"

        result = publish_run(
            tracking_path=src_tracking,
            source_video=foreign_linux_path,
            inbox_dir=self.tmp_path / "inbox",
            annotated_video_relative="annotated.mp4",
        )

        self.assertTrue(is_run_complete(result.run_dir))
        source = result.descriptor["source_video"]
        # Foreign Linux path is preserved as a string (never null, never mangled with drive letter).
        self.assertEqual(source["path"], foreign_linux_path)
        self.assertEqual(source["file_name"], "teste_partida.mp4")
        self.assertIsNone(source["file_size_bytes"])
        self.assertIsNone(source["fingerprint_sha256"])
        self.assertIsNone(source["fingerprint_algorithm"])
        self.assertEqual(result.descriptor["annotated_video_path"], "annotated.mp4")

    def test_annotated_video_relative_rejects_traversal_and_absolute_paths(self) -> None:
        src_tracking = _write_tracking(self.tmp_path / "tracking.json")
        src_video = self.tmp_path / "clip.mp4"
        src_video.write_bytes(b"clip")

        for bad_rel in ("../outside.mp4", "/abs/path.mp4", "C:/abs/path.mp4", ""):
            with (
                self.subTest(bad_rel=bad_rel),
                self.assertRaises(InboxPublishError),
            ):
                publish_run(
                    tracking_path=src_tracking,
                    source_video=src_video,
                    inbox_dir=self.tmp_path / "inbox",
                    annotated_video_relative=bad_rel,
                )

    def test_source_truncated_between_check_and_copy_fails_without_descriptor(self) -> None:
        src_tracking = _write_tracking(self.tmp_path / "tracking.json")
        src_video = self.tmp_path / "clip.mp4"
        src_video.write_bytes(b"clip")
        inbox = self.tmp_path / "inbox"
        real_copy = inbox_publish._atomic_copy_file

        def _swap_then_copy(src: Path, dst: Path) -> str:
            # Simulate a concurrent rerun truncating the source right before copy.
            src.write_text('{"match_info":', encoding="utf-8")
            return real_copy(src, dst)

        with (
            mock.patch.object(inbox_publish, "_atomic_copy_file", side_effect=_swap_then_copy),
            self.assertRaises(InboxPublishError),
        ):
            publish_run(
                tracking_path=src_tracking,
                source_video=src_video,
                inbox_dir=inbox,
                run_id="run-toctou",
            )

        run_dir = inbox / "run-toctou"
        self.assertFalse((run_dir / DESCRIPTOR_FILENAME).exists())
        self.assertFalse(is_run_complete(run_dir))

    def test_incomplete_run_is_never_marked_complete_on_descriptor_failure(self) -> None:
        src_tracking = _write_tracking(self.tmp_path / "tracking.json")
        src_video = self.tmp_path / "clip.mp4"
        src_video.write_bytes(b"clip")
        inbox = self.tmp_path / "inbox"

        def _boom(_dst: Path, _payload: dict) -> None:
            raise OSError("simulated disk full during match.json write")

        with (
            mock.patch.object(inbox_publish, "_atomic_write_json", side_effect=_boom),
            self.assertRaisesRegex(OSError, "simulated disk full"),
        ):
            publish_run(
                tracking_path=src_tracking,
                source_video=src_video,
                inbox_dir=inbox,
                run_id="run-partial",
            )

        run_dir = inbox / "run-partial"
        self.assertFalse((run_dir / DESCRIPTOR_FILENAME).exists())
        self.assertFalse(is_run_complete(run_dir))

    def test_is_run_complete_verifies_declared_tracking_hash(self) -> None:
        src_tracking = _write_tracking(self.tmp_path / "tracking.json")
        src_video = self.tmp_path / "clip.mp4"
        src_video.write_bytes(b"clip")
        result = publish_run(
            tracking_path=src_tracking,
            source_video=src_video,
            inbox_dir=self.tmp_path / "inbox",
            run_id="run-hash-check",
        )
        self.assertTrue(is_run_complete(result.run_dir))

        # Tamper with or truncate the staged tracking.json after publish.
        result.tracking_path.write_text('{"match_info": {}, "frames": []}', encoding="utf-8")
        self.assertFalse(is_run_complete(result.run_dir))

    def test_repeated_exports_create_distinct_folders_and_never_overwrite(self) -> None:
        src_tracking = _write_tracking(self.tmp_path / "tracking.json")
        src_video = self.tmp_path / "clip.mp4"
        src_video.write_bytes(b"clip")
        inbox = self.tmp_path / "inbox"
        fixed_time = dt.datetime(2026, 12, 17, 16, 0, 0, tzinfo=dt.timezone.utc)

        first = publish_run(
            tracking_path=src_tracking,
            source_video=src_video,
            inbox_dir=inbox,
            now_utc=fixed_time,
        )
        second = publish_run(
            tracking_path=src_tracking,
            source_video=src_video,
            inbox_dir=inbox,
            now_utc=fixed_time,
        )

        self.assertNotEqual(first.run_id, second.run_id)
        self.assertNotEqual(first.run_dir, second.run_dir)
        self.assertTrue(is_run_complete(first.run_dir))
        self.assertTrue(is_run_complete(second.run_dir))

        original_descriptor = first.descriptor_path.read_bytes()
        with self.assertRaisesRegex(InboxPublishError, "already exists"):
            publish_run(
                tracking_path=src_tracking,
                source_video=src_video,
                inbox_dir=inbox,
                run_id=first.run_id,
            )
        self.assertEqual(first.descriptor_path.read_bytes(), original_descriptor)

    def test_invalid_home_team_id_rejected(self) -> None:
        src_tracking = _write_tracking(self.tmp_path / "tracking.json")
        for bad_home_team_id in (0, 3, -1, True):
            with (
                self.subTest(bad_home_team_id=bad_home_team_id),
                self.assertRaisesRegex(InboxPublishError, "home_team_id"),
            ):
                publish_run(
                    tracking_path=src_tracking,
                    source_video=self.tmp_path / "clip.mp4",
                    inbox_dir=self.tmp_path / "inbox",
                    home_team_id=bad_home_team_id,  # type: ignore[arg-type]
                )

    def test_invalid_and_reserved_run_ids_rejected(self) -> None:
        src_tracking = _write_tracking(self.tmp_path / "tracking.json")
        bad_ids = (
            "",
            "   ",
            "..",
            "../escape",
            "a/b",
            "a:b",
            "trailing.",
            "CON",
            "nul",
            "COM1",
            "lpt9.run",
        )
        for bad_run_id in bad_ids:
            with (
                self.subTest(bad_run_id=bad_run_id),
                self.assertRaisesRegex(InboxPublishError, "run_id"),
            ):
                publish_run(
                    tracking_path=src_tracking,
                    source_video=self.tmp_path / "clip.mp4",
                    inbox_dir=self.tmp_path / "inbox",
                    run_id=bad_run_id,
                )

    def test_windows_paths_with_spaces_and_accents(self) -> None:
        video_dir = self.tmp_path / "Vídeos Análise" / "Temporada 2026"
        video_dir.mkdir(parents=True)
        src_video = video_dir / "Clipe São Paulo x Atlético.mp4"
        src_video.write_bytes(b"accented-video")
        src_tracking = _write_tracking(self.tmp_path / "Saída Análise" / "tracking.json")
        inbox = self.tmp_path / "Pasta Local — Inbox"

        result = publish_run(
            tracking_path=src_tracking,
            source_video=src_video,
            inbox_dir=inbox,
            home_team="São Paulo FC",
            away_team="Atlético-MG",
            competition="Campeonato Brasileiro — Série A",
            home_team_id=2,
        )

        raw_bytes = result.descriptor_path.read_bytes()
        self.assertFalse(raw_bytes.startswith(b"\xef\xbb\xbf"))
        descriptor = json.loads(raw_bytes.decode("utf-8"))
        self.assertEqual(descriptor["source_video"]["file_name"], "Clipe São Paulo x Atlético.mp4")
        self.assertIn("Vídeos Análise", descriptor["source_video"]["path"])
        self.assertEqual(descriptor["home_team"], "São Paulo FC")
        self.assertEqual(descriptor["away_team"], "Atlético-MG")
        self.assertEqual(descriptor["competition"], "Campeonato Brasileiro — Série A")
        self.assertEqual(descriptor["home_team_id"], 2)

    def test_publish_run_cli_and_duplicate_exit_code(self) -> None:
        src_tracking = _write_tracking(self.tmp_path / "tracking.json")
        src_video = self.tmp_path / "clip.mp4"
        src_video.write_bytes(b"clip")
        inbox = self.tmp_path / "inbox"

        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            code = publish_run_cli.main(
                [
                    "--tracking",
                    str(src_tracking),
                    "--video",
                    str(src_video),
                    "--annotated-video-relative",
                    "annotated.mp4",
                    "--inbox-dir",
                    str(inbox),
                    "--run-id",
                    "cli-run-1",
                    "--home-team",
                    "Casa",
                    "--away-team",
                    "Visitante",
                    "--home-team-id",
                    "1",
                ]
            )
        self.assertEqual(code, 0)
        self.assertIn("inbox publish complete", stdout.getvalue())
        self.assertTrue(is_run_complete(inbox / "cli-run-1"))
        descriptor = json.loads((inbox / "cli-run-1" / DESCRIPTOR_FILENAME).read_text("utf-8"))
        self.assertEqual(descriptor["source_video"]["path"], str(src_video.resolve()))
        self.assertEqual(descriptor["annotated_video_path"], "annotated.mp4")

        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            dup_code = publish_run_cli.main(
                [
                    "--tracking",
                    str(src_tracking),
                    "--video",
                    str(src_video),
                    "--inbox-dir",
                    str(inbox),
                    "--run-id",
                    "cli-run-1",
                ]
            )
        self.assertEqual(dup_code, 2)
        self.assertIn("ERROR:", stderr.getvalue())

    def test_pipeline_cli_publish_inbox_flag(self) -> None:
        output_tracking, src_video, stale = self._calibration_inputs(self.tmp_path / "out")
        output_tracking.with_name("camera_calibration.json").write_text(
            json.dumps(stale), encoding="utf-8"
        )
        inbox = self.tmp_path / "inbox"

        def _fake_run_pipeline(video_path: Path, _calibration: Path, output_path: Path, **_kwargs):
            return SimpleNamespace(format=lambda: f"Pipeline done for {video_path.name}")

        stdout = io.StringIO()
        with (
            mock.patch.object(pipeline_cli, "run_pipeline", side_effect=_fake_run_pipeline),
            contextlib.redirect_stdout(stdout),
        ):
            code = pipeline_cli.main(
                [
                    "--video",
                    str(src_video),
                    "--calibration",
                    str(output_tracking.with_name("camera_calibration.json")),
                    "--output",
                    str(output_tracking),
                    "--publish-inbox",
                    "--inbox-dir",
                    str(inbox),
                    "--run-id",
                    "pipeline-run-1",
                    "--home-team",
                    "Home FC",
                ]
            )

        self.assertEqual(code, 0)
        out = stdout.getvalue()
        self.assertIn(f"Pipeline done for {src_video.name}", out)
        self.assertIn("inbox publish complete", out)
        self.assertTrue(is_run_complete(inbox / "pipeline-run-1"))
        descriptor = json.loads((inbox / "pipeline-run-1" / DESCRIPTOR_FILENAME).read_text("utf-8"))
        self.assertEqual(descriptor["home_team"], "Home FC")
        self.assertNotIn("calibration_file", descriptor)

        with (
            mock.patch.object(
                pipeline_cli,
                "run_pipeline",
                return_value=SimpleNamespace(
                    calibration_kind="camera_calibration", format=lambda: "Pipeline done"
                ),
            ),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            code = pipeline_cli.main(
                [
                    "--video",
                    str(src_video),
                    "--calibration",
                    str(output_tracking.with_name("camera_calibration.json")),
                    "--output",
                    str(output_tracking),
                    "--inbox-dir",
                    str(inbox),
                    "--run-id",
                    "pipeline-run-2",
                ]
            )
        self.assertEqual(code, 0)
        self.assertTrue((inbox / "pipeline-run-2" / "calibration.json").is_file())

    def _pipeline(self, *extra: str, kind: str) -> tuple[int, str]:
        """Run the CLI with a fake pipeline that writes what the real one would."""
        tracking, video, report = self._calibration_inputs(self.tmp_path / "out")

        def fake_run(_video, _calibration, output, *, work_dir=None, **_kwargs):
            method = "fixed_camera" if _calibration is None else "precomputed"
            if _calibration is not None and inbox_publish.is_fixed_camera_report(_calibration):
                method = "fixed_camera"
            inbox_publish.write_run_record(Path(output), method, compute_sha256(Path(output)))
            if work_dir is not None and kind == "fixed_camera":
                path = Path(work_dir) / "camera_motion" / "camera_calibration.json"
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps({**report, "fixed_camera": {}}), encoding="utf-8")
            return SimpleNamespace(calibration_kind=kind, format=lambda: "Pipeline done")

        def fake_annotate(_video, _tracking, calibration, output, **_kwargs):
            self.assertTrue(Path(calibration).is_file())
            Path(output).write_bytes(b"annotated")

        stderr = io.StringIO()
        with (
            mock.patch.object(pipeline_cli, "run_pipeline", side_effect=fake_run),
            mock.patch.object(pipeline_cli, "annotate_video", side_effect=fake_annotate),
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(stderr),
        ):
            args = ["--video", str(video), "--output", str(tracking), *extra]
            code = pipeline_cli.main([*args, "--inbox-dir", str(self.tmp_path / "inbox")])
        return code, stderr.getvalue()

    def _published(self) -> list[Path]:
        return sorted((self.tmp_path / "inbox").glob("*"))

    def test_fixed_camera_is_only_published_after_an_explicit_review(self) -> None:
        config = ["--config", str(_ROOT / "configs" / "camera.fixed_camera.json")]
        out, work = self.tmp_path / "out", self.tmp_path / "elsewhere"
        for extra in ([], ["--annotate"], ["--work-dir", str(work)]):
            with self.subTest(extra=extra):
                code, stderr = self._pipeline(*config, *extra, kind="fixed_camera")
                self.assertEqual((code, self._published()), (0, []))
                self.assertIn("WARNING: fixed_camera is experimental", stderr)
                self.assertIn("NOT PUBLISHED", stderr)
                self.assertIn("--fixed-camera-reviewed", stderr)
        # --annotate without --work-dir: the temporary files needed for the review are kept.
        self.assertTrue((out / "tracking.annotated.mp4").is_file())
        self.assertTrue((out / "tracking.camera_calibration.json").is_file())

        # The standalone publisher knows the run even without its camera report.
        script = ["--tracking", str(out / "tracking.json"), "--video", str(out / "video.mp4")]
        script += ["--inbox-dir", str(self.tmp_path / "inbox")]
        with contextlib.redirect_stderr(io.StringIO()) as stderr:
            self.assertEqual(publish_run_cli.main(script), 2)
        self.assertIn("Not published: fixed_camera is experimental", stderr.getvalue())
        self.assertEqual(self._published(), [])

        review = [*config, "--work-dir", str(work), "--fixed-camera-reviewed"]
        self.assertEqual(self._pipeline(*review, kind="fixed_camera")[0], 0)
        self.assertEqual(len(self._published()), 1)
        self.assertTrue((self._published()[0] / "calibration.json").is_file())
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(publish_run_cli.main([*script, "--fixed-camera-reviewed"]), 0)
        self.assertEqual(len(self._published()), 2)

    def test_a_saved_fixed_camera_report_needs_the_review_in_every_publisher(self) -> None:
        tracking, video, report = self._calibration_inputs(self.tmp_path / "out")
        saved = self.tmp_path / "saved.json"
        beside = tracking.with_name("camera_calibration.json")
        for made_by in ({"fixed_camera": {}}, {"config": {"propagation_method": "fixed_camera"}}):
            text = json.dumps({**report, **made_by})
            saved.write_text(text, encoding="utf-8")
            beside.write_text(text, encoding="utf-8")
            for explicit in (saved, None):
                with (
                    self.subTest(made_by=made_by, explicit=explicit),
                    self.assertRaisesRegex(InboxPublishError, "--fixed-camera-reviewed"),
                ):
                    publish_run(
                        tracking_path=tracking,
                        source_video=video,
                        camera_calibration=explicit,
                        inbox_dir=self.tmp_path / "inbox",
                    )
            code, stderr = self._pipeline("--calibration", str(saved), kind="camera_calibration")
            self.assertEqual((code, self._published()), (0, []))
            self.assertIn("NOT PUBLISHED", stderr)

    def test_other_methods_publish_without_the_review_even_on_the_same_path(self) -> None:
        config = ["--config", str(_ROOT / "configs" / "camera.fixed_camera.json")]
        self._pipeline(*config, kind="fixed_camera")
        tracking, video, report = self._calibration_inputs(self.tmp_path / "out")
        payload = json.loads(tracking.read_text(encoding="utf-8"))
        tracking.write_text(json.dumps(payload), encoding="utf-8")  # Another run's bytes.
        orb = self.tmp_path / "orb.json"
        method = {"config": {"propagation_method": "orb_keyframe"}}
        orb.write_text(json.dumps({**report, **method}), encoding="utf-8")
        with contextlib.redirect_stderr(io.StringIO()) as stderr:
            publish_run(
                tracking_path=tracking,
                source_video=video,
                camera_calibration=orb,
                inbox_dir=self.tmp_path / "inbox",
            )
        code, warnings = self._pipeline("--calibration", str(orb), kind="camera_calibration")
        self.assertEqual((code, len(self._published())), (0, 2))
        self.assertEqual((stderr.getvalue(), warnings), ("", ""))

    def _fixed_report(self, path: Path, report: dict, **changes: object) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({**report, "fixed_camera": {}, **changes}), encoding="utf-8")
        return path

    def _publish(self, tracking: Path, video: Path, **options):
        return publish_run(
            tracking_path=tracking,
            source_video=video,
            inbox_dir=self.tmp_path / "inbox",
            **options,
        )

    def test_a_discovered_fixed_camera_report_blocks_and_is_named(self) -> None:
        tracking, video, report = self._calibration_inputs(self.tmp_path / "out")
        beside = tracking.with_name("camera_calibration.json")
        no_digest = {key: value for key, value in report.items() if key != "video_sha256"}
        cases = {
            "same video": report,
            "another video": {**report, "video_sha256": "0" * 64},
            "no digest": no_digest,
        }
        for name, content in cases.items():
            self._fixed_report(beside, content)
            with self.subTest(name), self.assertRaises(InboxPublishError) as raised:
                self._publish(tracking, video)
            self.assertIn(f"camera report {beside}", str(raised.exception))
            self.assertIn("move it elsewhere", str(raised.exception))
        # A report of another method in front does not hide the one in the work folder.
        beside.write_text(json.dumps(report), encoding="utf-8")
        work = self._fixed_report(
            tracking.parent / "work/camera_motion/camera_calibration.json", report
        )
        with self.assertRaises(InboxPublishError) as raised:
            self._publish(tracking, video)
        self.assertIn(f"camera report {work}", str(raised.exception))
        self.assertEqual(self._published(), [])

    def test_an_unreadable_report_blocks_until_reviewed(self) -> None:
        tracking, video, _ = self._calibration_inputs(self.tmp_path / "out")
        beside = tracking.with_name("camera_calibration.json")
        nested = b"[" * 100_000
        for content in (b"", b'{"fixed_camera":', b"\xff\xfe", b"[]", b"null", nested):
            beside.write_bytes(content)
            for explicit in (beside, None):
                with (
                    self.subTest(content=content[:20], explicit=explicit),
                    self.assertRaises(InboxPublishError) as raised,
                ):
                    self._publish(tracking, video, camera_calibration=explicit)
                self.assertIn(f"camera report {beside}", str(raised.exception))
                self.assertIn("cannot be read", str(raised.exception))
        with self.assertRaisesRegex(InboxPublishError, "cannot be read"):
            self._publish(tracking, video, camera_calibration=self.tmp_path / "missing.json")
        self.assertEqual(self._published(), [])
        # After the review it is published without the calibration, deeply nested JSON too.
        with contextlib.redirect_stderr(io.StringIO()) as stderr:
            result = self._publish(tracking, video, fixed_camera_reviewed=True)
        self.assertIn("Could not publish calibration sidecar", stderr.getvalue())
        self.assertFalse((result.run_dir / "calibration.json").exists())

    def test_an_invalid_report_blocks_and_a_legacy_one_still_publishes(self) -> None:
        tracking, video, report = self._calibration_inputs(self.tmp_path / "out")
        beside = tracking.with_name("camera_calibration.json")
        nan_lens = {**report["lens"], "k1": float("nan")}
        for content in ({}, {**report, "lens": nan_lens}, {**report, "frames": [{}]}):
            beside.write_text(json.dumps(content), encoding="utf-8")
            for explicit in (beside, None):
                with (
                    self.subTest(content=content, explicit=explicit),
                    self.assertRaises(InboxPublishError) as raised,
                ):
                    self._publish(tracking, video, camera_calibration=explicit)
                self.assertIn(f"camera report {beside}", str(raised.exception))
                self.assertIn("not a valid camera calibration", str(raised.exception))
        self.assertEqual(self._published(), [])

        no_lens = {key: value for key, value in report.items() if key != "lens"}
        no_k1 = {**report, "lens": {"width": 640, "height": 360}}
        for content, has_sidecar in ((no_lens, False), (no_k1, True)):
            beside.write_text(json.dumps(content), encoding="utf-8")
            with self.subTest(content=content), contextlib.redirect_stderr(io.StringIO()):
                result = self._publish(tracking, video)
            self.assertEqual((result.run_dir / "calibration.json").is_file(), has_sidecar)

    def _record(self, tracking: Path) -> Path:
        return tracking.with_name("tracking.json.fixed_camera_run.json")

    def test_the_record_of_another_method_ignores_the_discovered_reports_that_block(
        self,
    ) -> None:
        tracking, video, report = self._calibration_inputs(self.tmp_path / "out")
        beside = tracking.with_name("camera_calibration.json")
        work = tracking.parent / "work/camera_motion/camera_calibration.json"
        inbox_publish.write_run_record(tracking, "orb_keyframe", compute_sha256(tracking))
        fixed = json.dumps({**report, "fixed_camera": {}})
        for content in (fixed, "{broken", "{}"):
            beside.write_text(content, encoding="utf-8")
            with self.subTest(content=content[:20]):
                with contextlib.redirect_stderr(io.StringIO()) as stderr:
                    result = self._publish(tracking, video)
                self.assertIn(f"Ignored the camera report {beside}", stderr.getvalue())
                self.assertFalse((result.run_dir / "calibration.json").exists())
                # Passed by name, the current rules still apply.
                with self.assertRaisesRegex(InboxPublishError, "camera report"):
                    self._publish(tracking, video, camera_calibration=beside)
        # A stale fixed_camera report is never published, even after a review.
        beside.write_text(fixed, encoding="utf-8")
        work.parent.mkdir(parents=True)
        work.write_text(json.dumps(report), encoding="utf-8")
        for reviewed in (False, True):
            with self.subTest(reviewed=reviewed), contextlib.redirect_stderr(io.StringIO()):
                result = self._publish(tracking, video, fixed_camera_reviewed=reviewed)
            self.assertTrue((result.run_dir / "calibration.json").is_file())

    def test_a_record_that_proves_nothing_keeps_the_block(self) -> None:
        tracking, video, report = self._calibration_inputs(self.tmp_path / "out")
        beside = self._fixed_report(tracking.with_name("camera_calibration.json"), report)
        record = self._record(tracking)
        digest = compute_sha256(tracking)

        def blocked() -> str:
            with self.assertRaises(InboxPublishError) as raised:
                self._publish(tracking, video)
            self.assertIn(f"camera report {beside}", str(raised.exception))
            return str(raised.exception)

        blocked()  # No record.
        record.mkdir()
        blocked()
        record.rmdir()
        good = {"propagation_method": "orb_keyframe", "tracking_sha256": digest}
        malformed = (
            "{broken",
            "[]",
            "{}",
            {"tracking_sha256": digest},
            {"propagation_method": "orb_keyframe"},
            {**good, "propagation_method": None},
            {**good, "propagation_method": ["orb_keyframe"]},
            {**good, "propagation_method": "something_new"},
            {**good, "tracking_sha256": 1},
            {**good, "tracking_sha256": digest.upper()},
        )
        for content in malformed:
            text = content if isinstance(content, str) else json.dumps(content)
            record.write_text(text, encoding="utf-8")
            with self.subTest(content=content):
                self.assertIn(f"run record {record}", blocked())
        # The record of an earlier run with the same output name.
        record.write_text(json.dumps({**good, "tracking_sha256": "0" * 64}), encoding="utf-8")
        self.assertNotIn("run record", blocked())
        # The tracking file was edited after the run.
        record.write_text(json.dumps(good), encoding="utf-8")
        tracking.write_text(tracking.read_text(encoding="utf-8") + " ", encoding="utf-8")
        blocked()
        self.assertEqual(self._published(), [])

    def test_a_tracking_written_without_run_pipeline_keeps_the_block(self) -> None:
        tracking, video, report = self._calibration_inputs(self.tmp_path / "out")
        beside = self._fixed_report(tracking.with_name("camera_calibration.json"), report)
        inbox_publish.write_run_record(tracking, "orb_keyframe", compute_sha256(tracking))
        export_tracking_json(
            output_path=tracking,
            video_name="video.mp4",
            frame_rate=30.0,
            resolution=(640, 360),
            frames=[FrameObservation(), FrameObservation()],
        )
        with self.assertRaises(InboxPublishError) as raised:
            self._publish(tracking, video)
        self.assertIn(f"camera report {beside}", str(raised.exception))
        self.assertEqual(self._published(), [])

    def test_a_tracking_changed_during_publication_is_refused(self) -> None:
        tracking, video, report = self._calibration_inputs(self.tmp_path / "out")
        self._fixed_report(tracking.with_name("camera_calibration.json"), report)
        inbox_publish.write_run_record(tracking, "orb_keyframe", compute_sha256(tracking))
        copy = inbox_publish._atomic_copy_file

        def replaced_before_the_copy(source: Path, destination: Path) -> str:
            source.write_text(source.read_text(encoding="utf-8") + " ", encoding="utf-8")
            return copy(source, destination)

        with (
            mock.patch.object(
                inbox_publish, "_atomic_copy_file", side_effect=replaced_before_the_copy
            ),
            contextlib.redirect_stderr(io.StringIO()),
            self.assertRaisesRegex(InboxPublishError, "changed during publication"),
        ):
            self._publish(tracking, video)
        self.assertEqual(self._published(), [])

    def test_a_report_replaced_during_publication_is_not_the_one_published(self) -> None:
        tracking, video, report = self._calibration_inputs(self.tmp_path / "out")
        beside = tracking.with_name("camera_calibration.json")
        other = json.loads(json.dumps(report))
        other["frames"][0]["matrix_undistorted_pixel_to_metre"][0][2] += 5.0
        replacement = json.dumps({**other, "fixed_camera": {}})
        for explicit in (beside, None):
            beside.write_text(json.dumps(report), encoding="utf-8")
            with self.subTest(explicit=explicit), replaced_after_first_read(beside, replacement):
                result = self._publish(tracking, video, camera_calibration=explicit)
            self.assertEqual(beside.read_text(encoding="utf-8"), replacement)
            published = json.loads((result.run_dir / "calibration.json").read_bytes())
            self.assertEqual(published["frames"], report["frames"])

    def test_the_run_record_blocks_only_its_own_tracking_or_when_unreadable(self) -> None:
        tracking, video, _ = self._calibration_inputs(self.tmp_path / "out")
        inbox_publish.write_run_record(tracking, "fixed_camera", compute_sha256(tracking))
        record = tracking.with_name("tracking.json.fixed_camera_run.json")
        own = record.read_text(encoding="utf-8")
        broken = (own, own[:20], "[]", "{}", '{"tracking_sha256": 1}', "[" * 100_000)
        for text in broken:
            record.write_text(text, encoding="utf-8")
            with self.subTest(text=text[:30]), self.assertRaises(InboxPublishError) as raised:
                self._publish(tracking, video)
            self.assertIn(f"run record {record}", str(raised.exception))
        self.assertEqual(self._published(), [])
        record.write_text(own, encoding="utf-8")
        tracking.write_text(
            json.dumps(json.loads(tracking.read_text(encoding="utf-8"))), encoding="utf-8"
        )  # A later run with the same output name.
        self.assertTrue(self._publish(tracking, video).run_dir.is_dir())

    def test_publish_run_with_annotate_fn_writes_video_before_descriptor(self) -> None:
        src_tracking = _write_tracking(self.tmp_path / "out" / "tracking.json")
        src_video = self.tmp_path / "videos" / "match.mp4"
        src_video.parent.mkdir(parents=True, exist_ok=True)
        src_video.write_bytes(b"video-data")
        inbox = self.tmp_path / "inbox"
        observed: dict[str, bool] = {}

        def _fake_annotate(dst_tracking: Path, dst_annotated: Path) -> None:
            run_dir = dst_annotated.parent
            observed["tracking_present"] = dst_tracking.is_file()
            observed["descriptor_absent"] = not (run_dir / DESCRIPTOR_FILENAME).exists()
            observed["incomplete_during_annotate"] = not is_run_complete(run_dir)
            dst_annotated.write_bytes(b"h264-annotated-bytes")

        result = publish_run(
            tracking_path=src_tracking,
            source_video=src_video,
            inbox_dir=inbox,
            run_id="annotated-run-1",
            annotate_fn=_fake_annotate,
        )

        self.assertTrue(observed["tracking_present"])
        self.assertTrue(observed["descriptor_absent"])
        self.assertTrue(observed["incomplete_during_annotate"])
        self.assertTrue(is_run_complete(result.run_dir))
        self.assertIsNone(result.annotation_warning)
        self.assertTrue((result.run_dir / "annotated.mp4").is_file())
        descriptor = json.loads(result.descriptor_path.read_text(encoding="utf-8"))
        self.assertEqual(descriptor["annotated_video_path"], "annotated.mp4")

    def test_publish_run_annotation_failure_warns_and_publishes_without_video(self) -> None:
        src_tracking = _write_tracking(self.tmp_path / "out" / "tracking.json")
        src_video = self.tmp_path / "videos" / "match.mp4"
        src_video.parent.mkdir(parents=True, exist_ok=True)
        src_video.write_bytes(b"video-data")
        inbox = self.tmp_path / "inbox"

        def _failing_annotate(_dst_tracking: Path, dst_annotated: Path) -> None:
            dst_annotated.write_bytes(b"partial-half-written-video")
            raise RuntimeError("Java Core unavailable")

        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            result = publish_run(
                tracking_path=src_tracking,
                source_video=src_video,
                inbox_dir=inbox,
                run_id="failed-annotate-run",
                annotate_fn=_failing_annotate,
            )

        self.assertTrue(is_run_complete(result.run_dir))
        self.assertFalse((result.run_dir / "annotated.mp4").exists())
        self.assertIsNotNone(result.annotation_warning)
        self.assertIn("WARNING:", stderr.getvalue())
        self.assertIn("Java Core unavailable", stderr.getvalue())
        descriptor = json.loads(result.descriptor_path.read_text(encoding="utf-8"))
        self.assertIsNone(descriptor["annotated_video_path"])

    def test_publish_run_interrupted_during_annotation_leaves_incomplete_run(self) -> None:
        src_tracking = _write_tracking(self.tmp_path / "out" / "tracking.json")
        src_video = self.tmp_path / "videos" / "match.mp4"
        src_video.parent.mkdir(parents=True, exist_ok=True)
        src_video.write_bytes(b"video-data")
        inbox = self.tmp_path / "inbox"

        def _interrupted_annotate(_dst_tracking: Path, dst_annotated: Path) -> None:
            dst_annotated.write_bytes(b"partial-bytes-before-ctrl-c")
            raise KeyboardInterrupt()

        with self.assertRaises(KeyboardInterrupt):
            publish_run(
                tracking_path=src_tracking,
                source_video=src_video,
                inbox_dir=inbox,
                run_id="interrupted-run",
                annotate_fn=_interrupted_annotate,
            )

        run_dir = inbox / "interrupted-run"
        self.assertFalse((run_dir / DESCRIPTOR_FILENAME).exists())
        self.assertFalse((run_dir / "annotated.mp4").exists())
        self.assertFalse(is_run_complete(run_dir))

    def test_pipeline_cli_annotate_implies_publish_and_reuses_annotate_video(self) -> None:
        src_video = self.tmp_path / "match.mp4"
        src_video.write_bytes(b"video-data")
        calib_path = self.tmp_path / "camera_calibration.json"
        calib_path.write_text(_MINIMAL_REPORT, encoding="utf-8")
        output_tracking = self.tmp_path / "out" / "tracking.json"
        inbox = self.tmp_path / "inbox"
        recorded_calls: list[tuple[Path, Path, Path, Path, str | None]] = []

        def _fake_run_pipeline(video_path: Path, _calibration: Path, output_path: Path, **_kwargs):
            _write_tracking(output_path)
            return SimpleNamespace(
                calibration_kind="camera_calibration",
                format=lambda: f"Pipeline done for {video_path.name}",
            )

        def _fake_annotate_video(
            video_path: Path,
            tracking_path: Path,
            calibration_path: Path,
            output_path: Path,
            *,
            java_classpath: str | None = None,
        ):
            recorded_calls.append(
                (video_path, tracking_path, calibration_path, output_path, java_classpath)
            )
            self.assertFalse((output_path.parent / DESCRIPTOR_FILENAME).exists())
            output_path.write_bytes(b"annotated-mp4")
            return 1, {}

        stdout = io.StringIO()
        with (
            mock.patch.object(pipeline_cli, "run_pipeline", side_effect=_fake_run_pipeline),
            mock.patch.object(pipeline_cli, "annotate_video", side_effect=_fake_annotate_video),
            contextlib.redirect_stdout(stdout),
        ):
            code = pipeline_cli.main(
                [
                    "--video",
                    str(src_video),
                    "--calibration",
                    str(calib_path),
                    "--output",
                    str(output_tracking),
                    "--annotate",
                    "--inbox-dir",
                    str(inbox),
                    "--run-id",
                    "one-step-1",
                ]
            )

        self.assertEqual(code, 0)
        run_dir = inbox / "one-step-1"
        self.assertTrue(is_run_complete(run_dir))
        self.assertEqual(len(recorded_calls), 1)
        self.assertEqual(
            recorded_calls[0],
            (src_video, run_dir / TRACKING_FILENAME, calib_path, run_dir / "annotated.mp4", None),
        )
        descriptor = json.loads((run_dir / DESCRIPTOR_FILENAME).read_text(encoding="utf-8"))
        self.assertEqual(descriptor["annotated_video_path"], "annotated.mp4")

    def test_publish_run_catches_cv2_error_during_annotation(self) -> None:
        import cv2

        src_tracking = _write_tracking(self.tmp_path / "out" / "tracking.json")
        src_video = self.tmp_path / "videos" / "match.mp4"
        src_video.parent.mkdir(parents=True, exist_ok=True)
        src_video.write_bytes(b"video-data")
        inbox = self.tmp_path / "inbox"

        def _cv2_failing_annotate(_dst_tracking: Path, dst_annotated: Path) -> None:
            dst_annotated.write_bytes(b"partial")
            raise cv2.error("simulated OpenCV encoder error")

        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            result = publish_run(
                tracking_path=src_tracking,
                source_video=src_video,
                inbox_dir=inbox,
                run_id="cv2-error-run",
                annotate_fn=_cv2_failing_annotate,
            )

        self.assertTrue(is_run_complete(result.run_dir))
        self.assertFalse((result.run_dir / "annotated.mp4").exists())
        self.assertIsNotNone(result.annotation_warning)
        self.assertIn("WARNING:", stderr.getvalue())
        descriptor = json.loads(result.descriptor_path.read_text(encoding="utf-8"))
        self.assertIsNone(descriptor["annotated_video_path"])

    def test_pipeline_cli_annotate_preserves_keyframe_calibration_without_work_dir(self) -> None:
        src_video = self.tmp_path / "match.mp4"
        src_video.write_bytes(b"video-data")
        keyframe_dir = self.tmp_path / "keyframes"
        keyframe_dir.mkdir()
        (keyframe_dir / "manifest.json").write_text('{"keyframes": []}', encoding="utf-8")
        output_tracking = self.tmp_path / "out" / "tracking.json"
        inbox = self.tmp_path / "inbox"
        observed_calib_paths: list[Path] = []

        def _fake_run_pipeline(video_path: Path, _calibration: Path, output_path: Path, **kwargs):
            _write_tracking(output_path)
            work_dir = kwargs.get("work_dir")
            self.assertIsNotNone(work_dir)
            computed = Path(work_dir) / "camera_motion" / "camera_calibration.json"
            computed.parent.mkdir(parents=True, exist_ok=True)
            computed.write_text(_MINIMAL_REPORT, encoding="utf-8")
            return SimpleNamespace(
                calibration_kind="keyframes",
                format=lambda: f"Pipeline done for {video_path.name}",
            )

        def _fake_annotate_video(
            _video_path: Path,
            _tracking_path: Path,
            calibration_path: Path,
            output_path: Path,
            *,
            java_classpath: str | None = None,
        ):
            self.assertTrue(calibration_path.is_file())
            self.assertEqual(calibration_path.name, "camera_calibration.json")
            observed_calib_paths.append(calibration_path)
            output_path.write_bytes(b"annotated-mp4")
            return 1, {}

        stdout = io.StringIO()
        with (
            mock.patch.object(pipeline_cli, "run_pipeline", side_effect=_fake_run_pipeline),
            mock.patch.object(pipeline_cli, "annotate_video", side_effect=_fake_annotate_video),
            contextlib.redirect_stdout(stdout),
        ):
            code = pipeline_cli.main(
                [
                    "--video",
                    str(src_video),
                    "--calibration",
                    str(keyframe_dir),
                    "--output",
                    str(output_tracking),
                    "--annotate",
                    "--inbox-dir",
                    str(inbox),
                    "--run-id",
                    "keyframes-no-workdir",
                ]
            )

        self.assertEqual(code, 0)
        self.assertEqual(len(observed_calib_paths), 1)
        # Temporary work_dir must be cleaned up after pipeline_cli finishes.
        self.assertFalse(observed_calib_paths[0].exists())
        self.assertTrue(is_run_complete(inbox / "keyframes-no-workdir"))
        descriptor = json.loads(
            (inbox / "keyframes-no-workdir" / DESCRIPTOR_FILENAME).read_text(encoding="utf-8")
        )
        self.assertEqual(descriptor["annotated_video_path"], "annotated.mp4")

    def test_pipeline_cli_annotate_cleans_temp_work_dir_on_interrupt(self) -> None:
        src_video = self.tmp_path / "match.mp4"
        src_video.write_bytes(b"video-data")
        keyframe_dir = self.tmp_path / "keyframes"
        keyframe_dir.mkdir()
        (keyframe_dir / "manifest.json").write_text('{"keyframes": []}', encoding="utf-8")
        output_tracking = self.tmp_path / "out" / "tracking.json"
        inbox = self.tmp_path / "inbox"
        created_work_dirs: list[Path] = []

        def _fake_run_pipeline(video_path: Path, _calibration: Path, output_path: Path, **kwargs):
            _write_tracking(output_path)
            work_dir = Path(kwargs["work_dir"])
            created_work_dirs.append(work_dir)
            computed = work_dir / "camera_motion" / "camera_calibration.json"
            computed.parent.mkdir(parents=True, exist_ok=True)
            computed.write_text(_MINIMAL_REPORT, encoding="utf-8")
            return SimpleNamespace(
                calibration_kind="keyframes",
                format=lambda: f"Pipeline done for {video_path.name}",
            )

        def _interrupted_annotate(*_args, **_kwargs):
            raise KeyboardInterrupt()

        with (
            mock.patch.object(pipeline_cli, "run_pipeline", side_effect=_fake_run_pipeline),
            mock.patch.object(pipeline_cli, "annotate_video", side_effect=_interrupted_annotate),
            self.assertRaises(KeyboardInterrupt),
        ):
            pipeline_cli.main(
                [
                    "--video",
                    str(src_video),
                    "--calibration",
                    str(keyframe_dir),
                    "--output",
                    str(output_tracking),
                    "--annotate",
                    "--inbox-dir",
                    str(inbox),
                    "--run-id",
                    "keyframes-interrupted",
                ]
            )

        self.assertEqual(len(created_work_dirs), 1)
        self.assertFalse(created_work_dirs[0].exists())
        self.assertFalse(is_run_complete(inbox / "keyframes-interrupted"))

    def test_publish_run_rejects_protocol_or_path_annotated_filename(self) -> None:
        src_tracking = _write_tracking(self.tmp_path / "out" / "tracking.json")
        src_video = self.tmp_path / "videos" / "match.mp4"
        src_video.parent.mkdir(parents=True, exist_ok=True)
        src_video.write_bytes(b"video-data")
        inbox = self.tmp_path / "inbox"
        callback_called = False

        def _should_not_run(_t: Path, p: Path) -> None:
            nonlocal callback_called
            callback_called = True
            p.write_bytes(b"x")

        bad_names = (
            "tracking.json",
            "MATCH.JSON",
            "match.json.",
            "match.json ",
            " tracking.json",
            "tracking.json:stream",
            "annotated.mp4:ads",
            "CON.mp4",
            "nul.mp4",
            "sub/annotated.mp4",
            "sub\\annotated.mp4",
            "../out.mp4",
            "a..b.mp4",
            "bad*name.mp4",
            "",
        )
        for bad_name in bad_names:
            with self.assertRaises(InboxPublishError, msg=f"Should reject {bad_name!r}"):
                publish_run(
                    tracking_path=src_tracking,
                    source_video=src_video,
                    inbox_dir=inbox,
                    annotate_fn=_should_not_run,
                    annotated_video_filename=bad_name,
                )
        self.assertFalse(callback_called)


if __name__ == "__main__":
    unittest.main()
