"""Publish finished CV pipeline runs to a local inbox folder (TA-181).

Each published run lives in its own subfolder under the inbox directory
(default ``~/.taticanalytics/inbox``, configurable via ``TATIC_INBOX_DIR`` or
``--inbox-dir``) and contains:

- ``tracking.json``: verbatim copy of the contract-v1 tracking JSON.
- ``match.json``: small versioned descriptor written **last and atomically**;
  its presence (with a matching ``tracking_sha256``) is the completion signal
  for consumers.

Videos are never copied. External local videos are referenced by their local
path alongside a fast head+tail candidate fingerprint (foreign paths such as
Kaggle ``/kaggle/input/...`` are preserved verbatim as strings so consumers
can treat unavailable paths as unlinked and offer relinking). Explicit
run-relative annotated video paths can be declared with
``annotated_video_relative``.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import secrets
import shutil
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

INBOX_FORMAT_VERSION = 1
DEFAULT_INBOX_ENV_VAR = "TATIC_INBOX_DIR"
TRACKING_FILENAME = "tracking.json"
CALIBRATION_FILENAME = "calibration.json"
DESCRIPTOR_FILENAME = "match.json"
DEFAULT_ANNOTATED_FILENAME = "annotated.mp4"
_PROTOCOL_FILENAMES = frozenset({TRACKING_FILENAME.lower(), DESCRIPTOR_FILENAME.lower()})
FINGERPRINT_ALGORITHM = "head_tail_64k_v1"
FINGERPRINT_CHUNK_BYTES = 65_536
_INVALID_RUN_ID_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_SAFE_ANNOTATED_FILENAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_STEM_SANITIZE = re.compile(r"[^A-Za-z0-9._-]+")
_SHA256_HEX = re.compile(r"^[0-9a-f]{64}$")
_WINDOWS_RESERVED_NAMES = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)


FIXED_CAMERA_WARNING = (
    "fixed_camera is experimental: it can accept a wrong camera without any error, "
    "for example in clips with cuts or from other stadiums"
)
# Written beside the tracking file, which does not say how the camera was found. Every
# run_pipeline run writes it; the name is the one older fixed_camera records already have.
RUN_RECORD_SUFFIX = ".fixed_camera_run.json"
_OTHER_METHODS = frozenset({"orb_keyframe", "ground_flow", "precomputed"})


class InboxPublishError(RuntimeError):
    """Raised when a pipeline run cannot be safely published to the inbox."""


@dataclass(frozen=True, slots=True)
class SourceVideoDescriptor:
    path: str
    file_name: str
    file_size_bytes: int | None
    fingerprint_sha256: str | None
    fingerprint_algorithm: str | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "file_name": self.file_name,
            "file_size_bytes": self.file_size_bytes,
            "fingerprint_sha256": self.fingerprint_sha256,
            "fingerprint_algorithm": self.fingerprint_algorithm,
        }


@dataclass(frozen=True, slots=True)
class PublishResult:
    run_id: str
    inbox_dir: Path
    run_dir: Path
    tracking_path: Path
    descriptor_path: Path
    tracking_sha256: str
    descriptor: dict[str, Any]
    annotation_warning: str | None = None

    def format(self) -> str:
        lines = [
            "TaticAnalytics — inbox publish complete",
            f"Run ID: {self.run_id}",
            f"Run folder: {self.run_dir}",
            f"Tracking: {self.tracking_path} (sha256={self.tracking_sha256[:12]}...)",
            f"Descriptor: {self.descriptor_path}",
        ]
        if self.descriptor.get("annotated_video_path"):
            lines.append(f"Annotated video: {self.descriptor['annotated_video_path']}")
        if self.annotation_warning:
            lines.append(f"Warning: {self.annotation_warning}")
        return "\n".join(lines)


def default_inbox_dir() -> Path:
    """Return the configured inbox directory, defaulting to ``~/.taticanalytics/inbox``."""
    env_value = os.environ.get(DEFAULT_INBOX_ENV_VAR, "").strip()
    if env_value:
        return Path(env_value).expanduser()
    return Path.home() / ".taticanalytics" / "inbox"


def resolve_inbox_dir(inbox_dir: str | Path | None = None) -> Path:
    """Resolve an explicit inbox directory or fall back to ``default_inbox_dir()``."""
    if inbox_dir is not None:
        return Path(inbox_dir).expanduser()
    return default_inbox_dir()


def compute_sha256(path: Path) -> str:
    """Return the lowercase hex SHA-256 digest of a file."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def compute_video_fingerprint(
    path: Path, *, chunk_bytes: int = FINGERPRINT_CHUNK_BYTES
) -> tuple[int, str]:
    """Compute ``(file_size_bytes, fingerprint_sha256)`` without reading huge videos in full.

    Algorithm ``head_tail_64k_v1`` (candidate match only, not proof of identity):
    - If ``file_size <= 2 * chunk_bytes``: SHA-256 of the entire file.
    - Otherwise: SHA-256 of the first ``chunk_bytes`` concatenated with the last ``chunk_bytes``.
    """
    file_size = path.stat().st_size
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        if file_size <= 2 * chunk_bytes:
            digest.update(handle.read())
        else:
            digest.update(handle.read(chunk_bytes))
            handle.seek(file_size - chunk_bytes)
            digest.update(handle.read(chunk_bytes))
    return file_size, digest.hexdigest()


def _validate_run_relative_path(raw_path: str | Path, *, label: str) -> str:
    """Validate and normalize an explicit run-relative POSIX path."""
    text = str(raw_path).strip().replace("\\", "/")
    if not text:
        raise InboxPublishError(f"{label} must be a non-empty relative path")
    if text.startswith("/") or re.match(r"^[A-Za-z]:", text):
        raise InboxPublishError(f"{label} must be relative to the run folder, got: {raw_path!r}")
    posix = PurePosixPath(text)
    if any(part in {"..", ""} for part in posix.parts):
        raise InboxPublishError(f"{label} must not contain '..' segments: {raw_path!r}")
    normalized = posix.as_posix()
    if normalized in {".", ""}:
        raise InboxPublishError(f"{label} must point to a file inside the run folder: {raw_path!r}")
    return normalized


def _validate_annotated_filename(raw_name: str) -> str:
    """Validate an in-run annotated video filename strictly against Windows/protocol collisions."""
    if not isinstance(raw_name, str) or not raw_name:
        raise InboxPublishError(f"Invalid annotated_video_filename: {raw_name!r}")
    if raw_name != raw_name.strip() or raw_name.endswith(".") or raw_name.endswith(" "):
        raise InboxPublishError(
            f"annotated_video_filename must not have leading/trailing spaces or dots: {raw_name!r}"
        )
    if not _SAFE_ANNOTATED_FILENAME.match(raw_name) or ".." in raw_name:
        raise InboxPublishError(
            f"annotated_video_filename must be a safe plain filename: {raw_name!r}"
        )
    stem = raw_name.split(".", 1)[0].upper()
    if stem in _WINDOWS_RESERVED_NAMES:
        raise InboxPublishError(
            f"Invalid annotated_video_filename (Windows reserved device name): {raw_name!r}"
        )
    if raw_name.lower() in _PROTOCOL_FILENAMES:
        raise InboxPublishError(
            f"annotated_video_filename cannot collide with protocol file {raw_name!r}"
        )
    return raw_name


def is_run_complete(run_dir: str | Path) -> bool:
    """Return ``True`` only when ``run_dir`` has a valid ``match.json`` and matching tracking hash.

    Staged or downloaded runs are verified against ``tracking_sha256`` before
    being recognised as complete.
    """
    folder = Path(run_dir)
    descriptor_path = folder / DESCRIPTOR_FILENAME
    if not descriptor_path.is_file():
        return False
    try:
        payload = json.loads(descriptor_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError):
        return False
    if not isinstance(payload, dict):
        return False
    tracking_name = payload.get("tracking_file")
    declared_sha256 = payload.get("tracking_sha256")
    if not isinstance(tracking_name, str) or not isinstance(declared_sha256, str):
        return False
    if not _SHA256_HEX.match(declared_sha256):
        return False
    try:
        safe_tracking_name = _validate_run_relative_path(tracking_name, label="tracking_file")
    except InboxPublishError:
        return False
    tracking_path = folder / safe_tracking_name
    if not tracking_path.is_file():
        return False
    try:
        return compute_sha256(tracking_path) == declared_sha256
    except OSError:
        return False


def _validate_run_id(run_id: str) -> str:
    cleaned = run_id.strip()
    if not cleaned:
        raise InboxPublishError("run_id must be a non-empty string")
    if cleaned in {".", ".."} or ".." in cleaned:
        raise InboxPublishError(f"Invalid run_id (path traversal not allowed): {run_id!r}")
    if _INVALID_RUN_ID_CHARS.search(cleaned):
        raise InboxPublishError(f"Invalid run_id (unsupported path characters): {run_id!r}")
    if cleaned.endswith(".") or cleaned.endswith(" "):
        raise InboxPublishError(f"Invalid run_id (trailing dot or space): {run_id!r}")
    stem = cleaned.split(".", 1)[0].upper()
    if stem in _WINDOWS_RESERVED_NAMES:
        raise InboxPublishError(f"Invalid run_id (Windows reserved device name): {run_id!r}")
    return cleaned


def _generate_run_id(source_video: str | Path, now_utc: dt.datetime) -> str:
    stamp = now_utc.strftime("%Y%m%dT%H%M%SZ")
    raw_stem = Path(source_video).stem
    safe_stem = _STEM_SANITIZE.sub("-", raw_stem).strip("-._")[:40]
    suffix = secrets.token_hex(4)
    if safe_stem:
        return f"{stamp}-{safe_stem}-{suffix}"
    return f"{stamp}-{suffix}"


def _normalize_optional_text(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


def _validate_home_team_id(home_team_id: int | None) -> int | None:
    if home_team_id is None:
        return None
    if isinstance(home_team_id, bool) or home_team_id not in (1, 2):
        raise InboxPublishError(f"home_team_id must be 1, 2, or None; got {home_team_id!r}")
    return home_team_id


def _format_local_video_reference(video_path: str | Path, run_dir: Path) -> str:
    """Return run-relative POSIX if inside ``run_dir``, else preserve foreign or resolved path."""
    raw = str(video_path).strip()
    candidate = Path(video_path).expanduser()
    if candidate.exists():
        resolved = candidate.resolve()
        resolved_run_dir = run_dir.resolve()
        try:
            return resolved.relative_to(resolved_run_dir).as_posix()
        except ValueError:
            return str(resolved)
    # Preserve foreign POSIX absolute paths (e.g. /kaggle/input/... on Windows) verbatim.
    if raw.startswith("/"):
        return raw
    if candidate.is_absolute():
        return raw
    return str(candidate.resolve())


def _describe_source_video(source_video: str | Path, run_dir: Path) -> SourceVideoDescriptor:
    raw = str(source_video).strip()
    if not raw:
        raise InboxPublishError("source_video must be a non-empty path")
    candidate = Path(source_video).expanduser()
    reference = _format_local_video_reference(raw, run_dir)
    file_name = PurePosixPath(raw).name if raw.startswith("/") else (candidate.name or raw)
    if candidate.is_file():
        file_size, fingerprint = compute_video_fingerprint(candidate)
        return SourceVideoDescriptor(
            path=reference,
            file_name=file_name,
            file_size_bytes=file_size,
            fingerprint_sha256=fingerprint,
            fingerprint_algorithm=FINGERPRINT_ALGORITHM,
        )
    return SourceVideoDescriptor(
        path=reference,
        file_name=file_name,
        file_size_bytes=None,
        fingerprint_sha256=None,
        fingerprint_algorithm=None,
    )


def _atomic_copy_file(src: Path, dst: Path) -> str:
    """Copy ``src`` to ``dst`` atomically inside ``dst.parent`` and return its SHA-256."""
    fd, tmp_name = tempfile.mkstemp(prefix=f".{dst.name}.", suffix=".tmp", dir=dst.parent)
    tmp_path = Path(tmp_name)
    digest = hashlib.sha256()
    try:
        with os.fdopen(fd, "wb") as out_handle, src.open("rb") as in_handle:
            for chunk in iter(lambda: in_handle.read(1024 * 1024), b""):
                out_handle.write(chunk)
                digest.update(chunk)
            out_handle.flush()
            os.fsync(out_handle.fileno())
        os.replace(tmp_path, dst)
        return digest.hexdigest()
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def _atomic_write_json(dst: Path, payload: dict[str, Any], *, compact: bool = False) -> None:
    """Write ``payload`` as UTF-8 JSON without BOM atomically via temp file + ``os.replace``."""
    serialized = (
        json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        if compact
        else json.dumps(payload, ensure_ascii=False, indent=2)
    ) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=f".{dst.name}.", suffix=".tmp", dir=dst.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(serialized)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, dst)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def _verify_tracking_json_readable(tracking_path: Path) -> dict[str, Any]:
    if not tracking_path.is_file():
        raise InboxPublishError(f"Tracking JSON not found: {tracking_path}")
    try:
        payload = json.loads(tracking_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError) as error:
        raise InboxPublishError(
            f"Tracking JSON is not readable valid JSON: {tracking_path} ({error})"
        ) from error
    if not isinstance(payload, dict) or "match_info" not in payload or "frames" not in payload:
        raise InboxPublishError(
            f"Tracking JSON does not look like a contract-v1 document: {tracking_path}"
        )
    return payload


def _read_report_bytes(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except OSError:
        return None


def _parse_camera_report(content: bytes | None) -> dict[str, Any] | None:
    """Return the report's JSON object, or ``None`` when it cannot be read as one."""
    if content is None:
        return None
    try:
        report = json.loads(content.decode("utf-8"))
    except (ValueError, RecursionError):
        return None
    return report if isinstance(report, dict) else None


def _says_fixed_camera(report: dict[str, Any]) -> bool:
    config = report.get("config")
    return "fixed_camera" in report or (
        isinstance(config, dict) and config.get("propagation_method") == "fixed_camera"
    )


def is_fixed_camera_report(path: str | Path | None) -> bool:
    """Whether a camera report says that ``fixed_camera`` (TA-222) made it."""
    if path is None:
        return False
    report = _parse_camera_report(_read_report_bytes(Path(path).expanduser()))
    return report is not None and _says_fixed_camera(report)


def _camera_report_block(path: Path, content: bytes | None) -> str | None:
    """Why this report stops an unreviewed publication, or ``None`` when it does not."""
    report = _parse_camera_report(content)
    if report is None:
        problem = ", which cannot be read as a JSON object, so its method is unknown"
    elif _says_fixed_camera(report):
        problem = ", which was made by fixed_camera"
    else:
        from camera_motion import load_camera_calibration  # Loads OpenCV: only when needed.

        try:
            load_camera_calibration(path, allow_missing_lens=True, content=content)
        except (OSError, ValueError, KeyError, TypeError, OverflowError, RecursionError) as error:
            problem = f", which is not a valid camera calibration ({error}), so it proves nothing"
        else:
            return None
    return (
        f"Blocked by the camera report {path}{problem}. If it was not made by the run that "
        "wrote this tracking file, move it elsewhere or pass the right report with "
        "--camera-calibration."
    )


def _run_record_path(tracking_path: Path) -> Path:
    return tracking_path.with_name(tracking_path.name + RUN_RECORD_SUFFIX)


def _fixed_camera_mark(tracking_path: Path, tracking_sha256: str) -> Path:
    # One file per content, so that a run on the same output path cannot replace it.
    return tracking_path.with_name(f"{tracking_path.name}.{tracking_sha256[:16]}.fixed_camera")


def mark_fixed_camera_content(tracking_path: Path, tracking_sha256: str) -> None:
    """Block this content before it is visible at ``tracking_path``."""
    _atomic_write_json(
        _fixed_camera_mark(tracking_path, tracking_sha256), {"tracking_sha256": tracking_sha256}
    )


def write_run_record(tracking_path: Path, method: str, tracking_sha256: str) -> None:
    """Record the calibration method of the run that wrote these tracking bytes.

    ``tracking_sha256`` comes from the bytes the run wrote, never from reading the path again,
    which another run may have replaced meanwhile.
    """
    _atomic_write_json(
        _run_record_path(tracking_path),
        {"propagation_method": method, "tracking_sha256": tracking_sha256},
    )


def _read_run_record(tracking_path: Path, tracking_sha256: str) -> str | None:
    """Method recorded for this tracking content.

    ``None``: there is no record of this content (absent, or left by another run).
    ``"unreadable"``: there is a record, but it cannot be trusted.
    """
    record_path = _run_record_path(tracking_path)
    if not record_path.is_file():
        return None
    try:
        record = json.loads(record_path.read_text(encoding="utf-8"))
        digest, method = record["tracking_sha256"], record["propagation_method"]
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return "unreadable"
    if not isinstance(digest, str) or _SHA256_HEX.fullmatch(digest) is None:
        return "unreadable"
    if not isinstance(method, str) or method not in _OTHER_METHODS | {"fixed_camera"}:
        return "unreadable"
    return method if digest == tracking_sha256 else None


def _frame_map_path(tracking_path: Path, tracking_sha256: str) -> Path:
    from repeated_frames import frame_map_path  # Loads OpenCV: only when needed.

    return frame_map_path(tracking_path, tracking_sha256)


def _check_frame_map(tracking_path: Path, source_video: str | Path) -> bool:
    """Whether the run has a frame map (TA-246) that matches the video.

    An invalid map is refused. Without the video the map cannot be checked, so it is not used:
    the run goes without it and, as the video is also needed for that, without calibration.
    """
    from repeated_frames import has_frame_map, load_frame_map  # Loads OpenCV: only when needed.

    video = Path(source_video).expanduser()
    try:
        if not video.is_file():
            if has_frame_map(tracking_path):
                print(
                    "WARNING: This run skipped repeated frames and its video is not available to "
                    "check the frame map: published without the map, calibration and player rings",
                    file=sys.stderr,
                )
            return False
        return load_frame_map(tracking_path, video) is not None
    except (OSError, ValueError, RuntimeError) as error:
        raise InboxPublishError(f"Not published: {error}") from error


def _publish_calibration(
    content: bytes | None, destination: Path, tracking: dict[str, Any], source_video: Path
) -> None:
    if content is None:
        raise OSError("the camera report cannot be read")
    report = json.loads(content.decode("utf-8"))
    video = report["video"]
    tracking_info = tracking["match_info"]
    frame_count = len(tracking["frames"])
    if (
        video["frame_count"] != frame_count
        or len(report["frames"]) != frame_count
        or not all(
            calibration["frame_index"] == frame["frame_id"] == index
            for index, (calibration, frame) in enumerate(
                zip(report["frames"], tracking["frames"], strict=True), start=1
            )
        )
        or any(video[key] != tracking_info["resolution"][key] for key in ("width", "height"))
        or not abs(video["fps"] - tracking_info["frame_rate"]) <= 0.001
    ):
        raise ValueError("camera report does not match the tracking frames, FPS or resolution")
    if compute_sha256(source_video) != report["video_sha256"]:
        raise ValueError("camera report does not match the original video digest")
    from repeated_frames import check_original_rate  # Loads OpenCV: only when needed.

    # The report could repeat the rate of a run that skipped frames (TA-246). Ask the video.
    check_original_rate(tracking_info["frame_rate"], source_video)
    _atomic_write_json(
        destination,
        {
            "schema_version": 1,
            "video_sha256": report["video_sha256"],
            "video": {
                key: report["video"][key] for key in ("width", "height", "fps", "frame_count")
            },
            # Old reports have no k1, which means no distortion. The sidecar requires it.
            "lens": {
                "width": report["lens"]["width"],
                "height": report["lens"]["height"],
                "k1": report["lens"].get("k1", 0.0),
            },
            "frames": [
                {
                    "frame_index": frame["frame_index"],
                    "matrix_undistorted_pixel_to_metre": frame["matrix_undistorted_pixel_to_metre"],
                }
                for frame in report["frames"]
            ],
        },
        compact=True,
    )


def publish_run(
    *,
    tracking_path: str | Path,
    source_video: str | Path,
    camera_calibration: str | Path | None = None,
    discover_camera_calibration: bool = True,
    inbox_dir: str | Path | None = None,
    run_id: str | None = None,
    annotated_video: str | Path | None = None,
    annotated_video_relative: str | Path | None = None,
    annotate_fn: Callable[[Path, Path], Any] | None = None,
    annotated_video_filename: str = DEFAULT_ANNOTATED_FILENAME,
    home_team: str | None = None,
    away_team: str | None = None,
    competition: str | None = None,
    home_team_id: int | None = None,
    fixed_camera_reviewed: bool = False,
    now_utc: dt.datetime | None = None,
) -> PublishResult:
    """Publish a finished pipeline run into a new subfolder of the local inbox.

    Never overwrites an existing run folder. Copies ``tracking.json`` first,
    validates the copied bytes, optionally renders an annotated video inside
    the run folder via ``annotate_fn``, and writes ``match.json`` last and
    atomically so consumers never observe a half-published or corrupted run
    as complete. If ``annotate_fn`` raises any ``Exception`` (including
    ``cv2.error``), any partial annotated file is removed, a warning is
    printed to stderr, and the run is still published with
    ``annotated_video_path: null``. Interrupts (``BaseException`` such as
    ``KeyboardInterrupt``) propagate and leave the run without ``match.json``.

    A run calibrated with ``fixed_camera`` is refused, before anything is written, unless
    ``fixed_camera_reviewed`` says that a person looked at the result. Without it, a camera
    report that cannot be read or fails ``load_camera_calibration``, passed or discovered, is
    refused too. A discovered report of those kinds is ignored only when the run record of
    this exact tracking file names another method.
    """
    annotated_modes = sum(
        mode is not None for mode in (annotated_video, annotated_video_relative, annotate_fn)
    )
    if annotated_modes > 1:
        raise InboxPublishError(
            "Pass at most one of annotated_video, annotated_video_relative, or annotate_fn"
        )
    src_tracking = Path(tracking_path).expanduser()
    if not src_tracking.is_file():
        raise InboxPublishError(f"Tracking JSON not found: {src_tracking}")
    validated_home_team_id = _validate_home_team_id(home_team_id)

    tracking_digest = compute_sha256(src_tracking)
    recorded_method = _read_run_record(src_tracking, tracking_digest)
    calibration = None
    reports: list[Path] = []
    contents: dict[Path, bytes | None] = {}  # Each report is read once, here.
    if camera_calibration is not None:
        calibration = Path(camera_calibration).expanduser()
        reports = [calibration]
        contents[calibration] = _read_report_bytes(calibration)
    elif discover_camera_calibration:
        for candidate in (
            src_tracking.with_name("camera_calibration.json"),
            src_tracking.parent / "work/camera_motion/camera_calibration.json",
        ):
            if not candidate.is_file():
                continue
            contents[candidate] = _read_report_bytes(candidate)
            if recorded_method in _OTHER_METHODS and _camera_report_block(
                candidate, contents[candidate]
            ):
                print(
                    f"WARNING: Ignored the camera report {candidate}: the run record says this "
                    f"tracking file was made with {recorded_method}",
                    file=sys.stderr,
                )
                continue
            reports.append(candidate)
        calibration = next(iter(reports), None)
    if not fixed_camera_reviewed:
        # Every remaining report counts: nothing proves which one wrote this tracking file.
        blocked_by = [
            reason
            for report in reports
            if (reason := _camera_report_block(report, contents[report]))
        ]
        mark = _fixed_camera_mark(src_tracking, tracking_digest)
        if mark.exists():
            blocked_by.append(
                f"Blocked by the mark {mark}: a fixed_camera run wrote this tracking content."
            )
        if recorded_method in ("fixed_camera", "unreadable"):
            blocked_by.append(
                f"Blocked by the run record {_run_record_path(src_tracking)}, which says "
                "fixed_camera made this tracking file or cannot be read."
            )
        if blocked_by:
            raise InboxPublishError(
                f"Not published: {FIXED_CAMERA_WARNING}. {' '.join(blocked_by)} Otherwise, watch "
                "the verification or annotated video to the end and, if the pitch lines match, "
                "publish with --fixed-camera-reviewed"
            )

    skipped_frames = _check_frame_map(src_tracking, source_video)

    annotated_rel_normalized: str | None = None
    if annotated_video_relative is not None:
        annotated_rel_normalized = _validate_run_relative_path(
            annotated_video_relative, label="annotated_video_relative"
        )
    generated_annotated_rel: str | None = None
    if annotate_fn is not None:
        generated_annotated_rel = _validate_annotated_filename(annotated_video_filename)

    timestamp = (now_utc or dt.datetime.now(dt.timezone.utc)).astimezone(dt.timezone.utc)
    created_at = timestamp.strftime("%Y-%m-%dT%H:%M:%SZ")

    resolved_inbox = resolve_inbox_dir(inbox_dir)
    resolved_inbox.mkdir(parents=True, exist_ok=True)

    if run_id is not None:
        effective_run_id = _validate_run_id(run_id)
        run_dir = resolved_inbox / effective_run_id
        try:
            run_dir.mkdir(exist_ok=False)
        except FileExistsError as error:
            raise InboxPublishError(
                f"Run folder already exists and will not be overwritten: {run_dir}"
            ) from error
    else:
        for _ in range(16):
            effective_run_id = _generate_run_id(source_video, timestamp)
            run_dir = resolved_inbox / effective_run_id
            try:
                run_dir.mkdir(exist_ok=False)
                break
            except FileExistsError:
                continue
        else:
            raise InboxPublishError(f"Could not allocate a unique run folder in {resolved_inbox}")

    dst_tracking = run_dir / TRACKING_FILENAME
    dst_descriptor = run_dir / DESCRIPTOR_FILENAME
    dst_calibration = run_dir / CALIBRATION_FILENAME
    src_frame_map = _frame_map_path(src_tracking, tracking_digest)
    dst_frame_map = _frame_map_path(dst_tracking, tracking_digest)
    dst_annotated: Path | None = (
        run_dir / generated_annotated_rel if generated_annotated_rel is not None else None
    )
    annotation_warning: str | None = None

    try:
        tracking_sha256 = _atomic_copy_file(src_tracking, dst_tracking)
        # Validate the copied bytes (not the source) to eliminate TOCTOU races.
        tracking = _verify_tracking_json_readable(dst_tracking)
        # Every check above was made on tracking_digest: publish those bytes or nothing.
        if tracking_sha256 != tracking_digest:
            dst_tracking.unlink()
            raise InboxPublishError(f"Tracking JSON changed during publication: {src_tracking}")
        # TA-246: without the map, nobody could tell which original frames these are.
        if skipped_frames:
            _atomic_copy_file(src_frame_map, dst_frame_map)
            if not _check_frame_map(dst_tracking, source_video):  # The copied bytes, as above.
                raise InboxPublishError(f"The video changed during publication: {source_video}")

        source_descriptor = _describe_source_video(source_video, run_dir)
        annotated_ref: str | None = annotated_rel_normalized
        if annotate_fn is not None and dst_annotated is not None:
            try:
                annotate_fn(dst_tracking, dst_annotated)
                if not dst_annotated.is_file() or dst_annotated.stat().st_size == 0:
                    raise RuntimeError(f"Annotated video was not created: {dst_annotated.name}")
            except Exception as error:
                dst_annotated.unlink(missing_ok=True)
                annotation_warning = (
                    f"Annotation failed ({error}); published run without annotated video."
                )
                print(f"WARNING: {annotation_warning}", file=sys.stderr)
                annotated_ref = None
            else:
                annotated_ref = generated_annotated_rel
        elif annotated_ref is None and annotated_video is not None and str(annotated_video).strip():
            annotated_ref = _format_local_video_reference(annotated_video, run_dir)

        descriptor: dict[str, Any] = {
            "format_version": INBOX_FORMAT_VERSION,
            "run_id": effective_run_id,
            "created_at": created_at,
            "tracking_file": TRACKING_FILENAME,
            "tracking_sha256": tracking_sha256,
            "source_video": source_descriptor.to_dict(),
            "annotated_video_path": annotated_ref,
            "home_team": _normalize_optional_text(home_team),
            "away_team": _normalize_optional_text(away_team),
            "competition": _normalize_optional_text(competition),
            "home_team_id": validated_home_team_id,
        }
        if calibration is not None and skipped_frames:
            print(
                "WARNING: This run skipped repeated frames, so its frame ids are not those of the "
                "video: published without calibration and player rings",
                file=sys.stderr,
            )
        elif calibration is not None:
            try:
                _publish_calibration(
                    contents[calibration],
                    dst_calibration,
                    tracking,
                    Path(source_video).expanduser(),
                )
            except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
                print(f"WARNING: Could not publish calibration sidecar: {error}", file=sys.stderr)
            else:
                descriptor["calibration_file"] = CALIBRATION_FILENAME
        _atomic_write_json(dst_descriptor, descriptor)
    except BaseException:
        # Ensure match.json is never left behind on a failed or interrupted publish.
        dst_descriptor.unlink(missing_ok=True)
        dst_calibration.unlink(missing_ok=True)
        dst_frame_map.unlink(missing_ok=True)
        if dst_annotated is not None:
            dst_annotated.unlink(missing_ok=True)
        # If tracking validation failed on the copied file, remove the invalid copy too.
        if dst_tracking.exists():
            try:
                _verify_tracking_json_readable(dst_tracking)
            except InboxPublishError:
                dst_tracking.unlink(missing_ok=True)
        if run_dir.exists() and not any(run_dir.iterdir()):
            shutil.rmtree(run_dir, ignore_errors=True)
        raise

    return PublishResult(
        run_id=effective_run_id,
        inbox_dir=resolved_inbox,
        run_dir=run_dir,
        tracking_path=dst_tracking,
        descriptor_path=dst_descriptor,
        tracking_sha256=tracking_sha256,
        descriptor=descriptor,
        annotation_warning=annotation_warning,
    )
