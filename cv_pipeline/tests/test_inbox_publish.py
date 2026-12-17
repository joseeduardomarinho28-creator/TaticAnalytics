"""Tests for publishing finished CV pipeline runs to the local inbox (TA-181)."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

_ROOT = Path(__file__).resolve().parents[1]
_SRC_DIR = str(_ROOT / "src")
_SCRIPTS_DIR = str(_ROOT / "scripts")
for _entry in (_SRC_DIR, _SCRIPTS_DIR):
    if _entry not in sys.path:
        sys.path.insert(0, _entry)

import publish_run as publish_run_cli

import inbox_publish
import pipeline_cli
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


def _write_tracking(path: Path, payload: dict | None = None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload if payload is not None else SAMPLE_TRACKING, indent=2) + "\n",
        encoding="utf-8",
    )
    return path


def test_default_inbox_dir_uses_home_and_env_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(DEFAULT_INBOX_ENV_VAR, raising=False)
    assert default_inbox_dir() == Path.home() / ".taticanalytics" / "inbox"

    monkeypatch.setenv(DEFAULT_INBOX_ENV_VAR, "/custom/tatic-inbox")
    assert default_inbox_dir() == Path("/custom/tatic-inbox")


def test_publish_run_writes_verbatim_tracking_and_descriptor(tmp_path: Path) -> None:
    src_tracking = _write_tracking(tmp_path / "out" / "tracking.json")
    src_video = tmp_path / "videos" / "teste_partida.mp4"
    src_video.parent.mkdir(parents=True, exist_ok=True)
    src_video.write_bytes(b"small-video-bytes-for-test")
    annotated = tmp_path / "out" / "annotated.mp4"
    annotated.write_bytes(b"annotated-video-bytes")
    inbox = tmp_path / "inbox"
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

    assert result.run_dir.parent == inbox
    assert is_run_complete(result.run_dir)
    # Contract-v1 tracking.json is copied verbatim.
    assert result.tracking_path.read_bytes() == src_tracking.read_bytes()
    assert result.tracking_sha256 == compute_sha256(src_tracking)
    # Videos are never copied into the run folder.
    assert not (result.run_dir / "teste_partida.mp4").exists()
    assert not (result.run_dir / "annotated.mp4").exists()

    descriptor = json.loads(result.descriptor_path.read_text(encoding="utf-8"))
    assert descriptor["format_version"] == INBOX_FORMAT_VERSION
    assert descriptor["run_id"] == result.run_id
    assert descriptor["created_at"] == "2026-12-17T15:30:00Z"
    assert descriptor["tracking_file"] == TRACKING_FILENAME
    assert descriptor["tracking_sha256"] == result.tracking_sha256
    assert descriptor["source_video"] == {
        "path": str(src_video.resolve()),
        "file_name": "teste_partida.mp4",
        "file_size_bytes": len(b"small-video-bytes-for-test"),
        "fingerprint_sha256": hashlib.sha256(b"small-video-bytes-for-test").hexdigest(),
        "fingerprint_algorithm": FINGERPRINT_ALGORITHM,
    }
    assert descriptor["annotated_video_path"] == str(annotated.resolve())
    assert descriptor["home_team"] == "Time A"
    assert descriptor["away_team"] == "Time B"
    assert descriptor["competition"] == "Liga Local"
    assert descriptor["home_team_id"] == 1


def test_video_fingerprint_uses_head_and_tail_for_large_files(tmp_path: Path) -> None:
    video = tmp_path / "large.mp4"
    head = b"H" * FINGERPRINT_CHUNK_BYTES
    middle = b"M" * 50_000
    tail = b"T" * FINGERPRINT_CHUNK_BYTES
    video.write_bytes(head + middle + tail)

    size, digest = compute_video_fingerprint(video)
    assert size == len(head) + len(middle) + len(tail)
    assert digest == hashlib.sha256(head + tail).hexdigest()

    # Changing only the middle does not alter the head+tail fingerprint.
    video.write_bytes(head + (b"X" * 50_000) + tail)
    assert compute_video_fingerprint(video) == (size, digest)

    # Changing the tail alters the fingerprint.
    video.write_bytes(head + middle + (b"Z" * FINGERPRINT_CHUNK_BYTES))
    _, altered_digest = compute_video_fingerprint(video)
    assert altered_digest != digest


def test_publish_run_with_missing_source_video_stores_reference_only(tmp_path: Path) -> None:
    src_tracking = _write_tracking(tmp_path / "tracking.json")
    missing_video = tmp_path / "not_downloaded_yet.mp4"

    result = publish_run(
        tracking_path=src_tracking,
        source_video=missing_video,
        inbox_dir=tmp_path / "inbox",
    )

    source = result.descriptor["source_video"]
    assert source["path"] == str(missing_video)
    assert source["file_name"] == "not_downloaded_yet.mp4"
    assert source["file_size_bytes"] is None
    assert source["fingerprint_sha256"] is None
    assert source["fingerprint_algorithm"] is None


def test_publish_run_preserves_relative_annotated_video_path(tmp_path: Path) -> None:
    src_tracking = _write_tracking(tmp_path / "tracking.json")
    src_video = tmp_path / "clip.mp4"
    src_video.write_bytes(b"clip")

    result = publish_run(
        tracking_path=src_tracking,
        source_video=src_video,
        inbox_dir=tmp_path / "inbox",
        annotated_video=Path("annotated.mp4"),
    )

    assert result.descriptor["annotated_video_path"] == "annotated.mp4"


def test_incomplete_run_is_never_marked_complete_on_descriptor_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src_tracking = _write_tracking(tmp_path / "tracking.json")
    src_video = tmp_path / "clip.mp4"
    src_video.write_bytes(b"clip")
    inbox = tmp_path / "inbox"

    def _boom(_dst: Path, _payload: dict) -> None:
        raise OSError("simulated disk full during match.json write")

    monkeypatch.setattr(inbox_publish, "_atomic_write_json", _boom)

    with pytest.raises(OSError, match="simulated disk full"):
        publish_run(
            tracking_path=src_tracking,
            source_video=src_video,
            inbox_dir=inbox,
            run_id="run-partial",
        )

    run_dir = inbox / "run-partial"
    assert not (run_dir / DESCRIPTOR_FILENAME).exists()
    assert not is_run_complete(run_dir)


def test_is_run_complete_rejects_missing_or_corrupt_descriptor(tmp_path: Path) -> None:
    run_dir = tmp_path / "incomplete"
    run_dir.mkdir()
    _write_tracking(run_dir / TRACKING_FILENAME)
    assert not is_run_complete(run_dir)

    (run_dir / DESCRIPTOR_FILENAME).write_text("{not valid json", encoding="utf-8")
    assert not is_run_complete(run_dir)


def test_repeated_exports_create_distinct_folders_and_never_overwrite(tmp_path: Path) -> None:
    src_tracking = _write_tracking(tmp_path / "tracking.json")
    src_video = tmp_path / "clip.mp4"
    src_video.write_bytes(b"clip")
    inbox = tmp_path / "inbox"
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

    assert first.run_id != second.run_id
    assert first.run_dir != second.run_dir
    assert is_run_complete(first.run_dir)
    assert is_run_complete(second.run_dir)

    # Explicit duplicate run_id must fail and leave the existing run untouched.
    original_descriptor = first.descriptor_path.read_bytes()
    with pytest.raises(InboxPublishError, match="already exists"):
        publish_run(
            tracking_path=src_tracking,
            source_video=src_video,
            inbox_dir=inbox,
            run_id=first.run_id,
        )
    assert first.descriptor_path.read_bytes() == original_descriptor


@pytest.mark.parametrize("bad_home_team_id", [0, 3, -1, True])
def test_invalid_home_team_id_rejected(tmp_path: Path, bad_home_team_id: object) -> None:
    src_tracking = _write_tracking(tmp_path / "tracking.json")
    with pytest.raises(InboxPublishError, match="home_team_id"):
        publish_run(
            tracking_path=src_tracking,
            source_video=tmp_path / "clip.mp4",
            inbox_dir=tmp_path / "inbox",
            home_team_id=bad_home_team_id,  # type: ignore[arg-type]
        )


@pytest.mark.parametrize("bad_run_id", ["", "   ", "..", "../escape", "a/b", "a:b", "trailing."])
def test_invalid_run_id_rejected(tmp_path: Path, bad_run_id: str) -> None:
    src_tracking = _write_tracking(tmp_path / "tracking.json")
    with pytest.raises(InboxPublishError, match="run_id"):
        publish_run(
            tracking_path=src_tracking,
            source_video=tmp_path / "clip.mp4",
            inbox_dir=tmp_path / "inbox",
            run_id=bad_run_id,
        )


def test_windows_paths_with_spaces_and_accents(tmp_path: Path) -> None:
    video_dir = tmp_path / "Vídeos Análise" / "Temporada 2026"
    video_dir.mkdir(parents=True)
    src_video = video_dir / "Clipe São Paulo x Atlético.mp4"
    src_video.write_bytes(b"accented-video")
    src_tracking = _write_tracking(tmp_path / "Saída Análise" / "tracking.json")
    inbox = tmp_path / "Pasta Local — Inbox"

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
    assert not raw_bytes.startswith(b"\xef\xbb\xbf")
    descriptor = json.loads(raw_bytes.decode("utf-8"))
    assert descriptor["source_video"]["file_name"] == "Clipe São Paulo x Atlético.mp4"
    assert "Vídeos Análise" in descriptor["source_video"]["path"]
    assert descriptor["home_team"] == "São Paulo FC"
    assert descriptor["away_team"] == "Atlético-MG"
    assert descriptor["competition"] == "Campeonato Brasileiro — Série A"
    assert descriptor["home_team_id"] == 2


def test_publish_run_cli_and_duplicate_exit_code(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    src_tracking = _write_tracking(tmp_path / "tracking.json")
    src_video = tmp_path / "clip.mp4"
    src_video.write_bytes(b"clip")
    inbox = tmp_path / "inbox"

    code = publish_run_cli.main(
        [
            "--tracking",
            str(src_tracking),
            "--video",
            str(src_video),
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
    assert code == 0
    assert "inbox publish complete" in capsys.readouterr().out
    assert is_run_complete(inbox / "cli-run-1")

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
    assert dup_code == 2
    assert "ERROR:" in capsys.readouterr().err


def test_pipeline_cli_publish_inbox_flag(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    src_video = tmp_path / "match.mp4"
    src_video.write_bytes(b"video-data")
    output_tracking = tmp_path / "out" / "tracking.json"
    inbox = tmp_path / "inbox"

    def _fake_run_pipeline(video_path: Path, _calibration: Path, output_path: Path, **_kwargs):
        _write_tracking(output_path)
        return SimpleNamespace(format=lambda: f"Pipeline done for {video_path.name}")

    monkeypatch.setattr(pipeline_cli, "run_pipeline", _fake_run_pipeline)

    code = pipeline_cli.main(
        [
            "--video",
            str(src_video),
            "--calibration",
            str(tmp_path / "calib.json"),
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

    assert code == 0
    out = capsys.readouterr().out
    assert "Pipeline done for match.mp4" in out
    assert "inbox publish complete" in out
    assert is_run_complete(inbox / "pipeline-run-1")
    descriptor = json.loads((inbox / "pipeline-run-1" / DESCRIPTOR_FILENAME).read_text("utf-8"))
    assert descriptor["home_team"] == "Home FC"
