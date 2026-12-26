"""Device selection, calibration resolution, and resumable batch checkpoints (TA-63)."""

from __future__ import annotations

import hashlib
import json
import tempfile
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any

from camera_motion import (
    FIXED_CAMERA_CACHE_VERSION,
    CameraCalibration,
    load_camera_calibration,
    process_video,
    warn_camera_cut,
)
from camera_motion import (
    REPORT_FILENAME as CAMERA_REPORT_FILENAME,
)
from camera_motion import (
    REPORT_SCHEMA_VERSION as CAMERA_SCHEMA_VERSION,
)
from config import PipelineConfig
from keyframes import MANIFEST_FILENAME, resolve_manifest_path, sha256_file
from track_video import _paths_refer_to_same_target, _write_json_atomic
from validate_output import CALIBRATION_SOURCES
from video_io import FrameMask

CHECKPOINT_SCHEMA_VERSION = 4
DEFAULT_BATCH_SIZE = 100
DEFAULT_DEVICE = "auto"
META_FILENAME = "checkpoint_meta.json"
PROGRESS_FILENAME = "progress.json"
BATCHES_DIRNAME = "batches"
CALIBRATION_ID_FILENAME = "calibration_sha256.json"


def resolve_device(requested: str = DEFAULT_DEVICE) -> str:
    """Select GPU automatically when ``requested == 'auto'``, else pass through."""
    cleaned = str(requested).strip()
    if not cleaned:
        raise ValueError("device must not be empty")
    if cleaned.lower() != "auto":
        return cleaned
    try:
        import torch
    except ImportError:
        return "cpu"
    if torch.cuda.is_available():
        return "cuda:0"
    mps = getattr(torch.backends, "mps", None)
    if mps is not None and mps.is_available():
        return "mps"
    return "cpu"


def detect_calibration_kind(path: Path) -> str:
    """Distinguish a TA-121 keyframe folder/manifest from a TA-109 camera calibration JSON."""
    if not path.exists():
        raise ValueError(f"Calibration path not found: {path}")
    if path.is_dir():
        if not (path / MANIFEST_FILENAME).is_file():
            raise ValueError(f"Calibration directory must contain manifest.json (TA-121): {path}")
        return "keyframes"
    if not path.is_file():
        raise ValueError(f"Calibration path must be a file or directory: {path}")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"Invalid calibration JSON {path}: {error}") from error
    if not isinstance(payload, dict):
        raise ValueError(f"Calibration JSON must be an object: {path}")
    if "keyframes" in payload:
        return "keyframes"
    if "frames" in payload and "lens" in payload:
        return "camera_calibration"
    raise ValueError(
        f"Unrecognized calibration JSON {path}: expected TA-121 manifest.json "
        "or TA-109 camera_calibration.json"
    )


def check_calibration_input(path: Path | None, config: PipelineConfig) -> str:
    """Kind of calibration a run will use. Rejects a path and a method that disagree."""
    fixed_camera = config.camera_motion.propagation_method == "fixed_camera"
    if path is None:
        if not fixed_camera:
            raise ValueError(
                "A calibration path is required, except with "
                "camera_motion.propagation_method = fixed_camera"
            )
        return "fixed_camera"
    kind = detect_calibration_kind(path)
    if fixed_camera and kind == "keyframes":
        raise ValueError(
            "camera_motion.propagation_method = fixed_camera does not use keyframes: "
            "omit the calibration path or choose another method"
        )
    return kind


def _mask_dict(frame_mask: FrameMask) -> dict[str, Any]:
    return {
        "roi": None if frame_mask.roi is None else asdict(frame_mask.roi),
        "ignored": [asdict(rect) for rect in frame_mask.ignored],
    }


def calibration_fingerprint(calibration: CameraCalibration) -> str:
    """Digest of what turns pixels into metres: lens, matrices and their provenance."""
    lens = calibration.lens
    frames = [
        [
            index,
            None if matrix is None else [[float(v) for v in row] for row in matrix],
            asdict(calibration.provenance[index]) if index in calibration.provenance else None,
        ]
        for index, matrix in sorted(calibration.matrices.items())
    ]
    content = json.dumps([[lens.width, lens.height, float(lens.k1)], frames], sort_keys=True)
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def _load_cached_calibration(report_path: Path, video_path: Path) -> CameraCalibration | None:
    """Cached report, only if it still holds the calibration that this work dir computed."""
    try:
        stored = json.loads(
            report_path.with_name(CALIBRATION_ID_FILENAME).read_text(encoding="utf-8")
        )
        calibration = load_camera_calibration(report_path, video_path=video_path)
    except (OSError, ValueError):
        return None
    if stored != {"calibration_sha256": calibration_fingerprint(calibration)}:
        return None
    return calibration


def _cached_camera_calibration_matches(
    report_path: Path,
    *,
    video_sha256: str,
    manifest_sha256: str | None,
    config: PipelineConfig,
    frame_mask: FrameMask,
) -> bool:
    if not report_path.is_file():
        return False
    try:
        payload = json.loads(report_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(payload, dict):
        return False
    if config.camera_motion.propagation_method == "fixed_camera":
        diagnostics = payload.get("fixed_camera")
        if not isinstance(diagnostics, dict) or "suspected_cut_frame" not in diagnostics:
            return False
        version = diagnostics.get("cache_version")
        if type(version) is not int or version != FIXED_CAMERA_CACHE_VERSION:
            return False
    return (
        payload.get("schema_version") == CAMERA_SCHEMA_VERSION
        and payload.get("video_sha256") == video_sha256
        and payload.get("calibration_manifest_sha256") == manifest_sha256
        and payload.get("config") == asdict(config.camera_motion)
        and payload.get("frame_mask") == _mask_dict(frame_mask)
    )


def resolve_calibration(
    *,
    calibration_path: Path | None,
    video_path: Path,
    video_sha256: str,
    config: PipelineConfig,
    frame_mask: FrameMask,
    work_dir: Path | None,
    resume: bool,
    write_calibration_video: bool,
    config_path: Path | None,
) -> tuple[CameraCalibration, str]:
    """Load a TA-109 calibration JSON or compute it from a TA-121 keyframe folder.

    Without a path the configured method must be ``fixed_camera``, which needs only the video.
    """
    kind = check_calibration_input(calibration_path, config)
    if kind == "camera_calibration":
        supplied = load_camera_calibration(calibration_path, video_path=video_path, external=True)
        warn_camera_cut(supplied.suspected_cut_frame, len(supplied.matrices))
        return supplied, kind

    if work_dir is not None:
        calib_out = work_dir / "camera_motion"
        cached = calib_out / CAMERA_REPORT_FILENAME
        if resume and _cached_camera_calibration_matches(
            cached,
            video_sha256=video_sha256,
            manifest_sha256=(
                None
                if calibration_path is None
                else sha256_file(resolve_manifest_path(calibration_path))
            ),
            config=config,
            frame_mask=frame_mask,
        ):
            reused = _load_cached_calibration(cached, video_path)
            if reused is not None:
                warn_camera_cut(reused.suspected_cut_frame, len(reused.matrices))
                return reused, f"{kind}_cached"
        process_video(
            video_path,
            calibration_path,
            calib_out,
            frame_mask=frame_mask,
            config=config.camera_motion,
            write_video=write_calibration_video,
            config_path=config_path,
        )
        calibration = load_camera_calibration(cached, video_path=video_path)
        _write_json_atomic(
            calib_out / CALIBRATION_ID_FILENAME,
            {"calibration_sha256": calibration_fingerprint(calibration)},
        )
        return calibration, kind

    with tempfile.TemporaryDirectory(prefix="ta63-calib-") as tmp_dir:
        calib_out = Path(tmp_dir)
        process_video(
            video_path,
            calibration_path,
            calib_out,
            frame_mask=frame_mask,
            config=config.camera_motion,
            write_video=False,
            config_path=config_path,
        )
        return (
            load_camera_calibration(calib_out / CAMERA_REPORT_FILENAME, video_path=video_path),
            kind,
        )


def _weight_fingerprint(weight: str | None) -> dict[str, Any] | None:
    if weight is None:
        return None
    candidate = Path(weight)
    if candidate.is_file():
        return {"name": candidate.name, "size": candidate.stat().st_size}
    return {"name": str(weight), "size": None}


def build_checkpoint_meta(
    *,
    video_sha256: str,
    calibration_path: Path | None,
    target_frames: int,
    batch_size: int,
    tracker: str,
    tracker_source: Path | None,
    imgsz: int,
    effective_conf: float,
    person_model: str,
    ball_model: str | None,
    frame_mask: FrameMask,
    pitch_margin: float,
    ball_policy: str,
    config: PipelineConfig,
) -> dict[str, Any]:
    """Build a deterministic fingerprint to verify compatibility on ``--resume``."""
    calibration_file = None if calibration_path is None else resolve_manifest_path(calibration_path)
    if calibration_file is not None and not calibration_file.is_file():
        raise FileNotFoundError(f"Calibration file not found: {calibration_file}")
    return {
        "schema_version": CHECKPOINT_SCHEMA_VERSION,
        "video_sha256": video_sha256,
        "calibration_sha256": None if calibration_file is None else sha256_file(calibration_file),
        "target_frames": target_frames,
        "batch_size": batch_size,
        "tracker": tracker,
        "tracker_sha256": sha256_file(tracker_source) if tracker_source is not None else None,
        "imgsz": imgsz,
        "effective_conf": effective_conf,
        "person_model": _weight_fingerprint(person_model),
        "ball_model": _weight_fingerprint(ball_model),
        "frame_mask": _mask_dict(frame_mask),
        "pitch_margin": pitch_margin,
        "ball_policy": ball_policy,
        "detection": asdict(config.detection),
        "tracking": asdict(config.tracking),
        "pitch": asdict(config.pitch),
        "team": asdict(config.team),
        "camera_motion": asdict(config.camera_motion),
    }


def batch_file_path(batches_dir: Path, start_frame: int, end_frame: int) -> Path:
    return batches_dir / f"batch_{start_frame:06d}_{end_frame:06d}.json"


def prepare_work_dir(
    work_dir: Path,
    checkpoint_meta: dict[str, Any],
    *,
    target_frames: int,
    batch_size: int,
    resume: bool,
) -> tuple[list[dict[str, Any]], str | None]:
    """Initialize checkpoint storage and load contiguous finished batches on resume.

    Returns the frames and the fingerprint of the calibration that produced them.
    """
    work_dir.mkdir(parents=True, exist_ok=True)
    batches_dir = work_dir / BATCHES_DIRNAME
    loaded: list[dict[str, Any]] = []
    calibration_sha256 = None
    if resume:
        loaded, calibration_sha256 = load_resumed_batches(
            work_dir,
            checkpoint_meta,
            target_frames=target_frames,
            batch_size=batch_size,
        )
    elif batches_dir.is_dir() and any(batches_dir.iterdir()):
        raise ValueError(
            f"Existing batch checkpoints in {batches_dir}. Use --resume or a new --work-dir."
        )
    batches_dir.mkdir(parents=True, exist_ok=True)
    if not (work_dir / META_FILENAME).is_file() or not resume:
        _write_json_atomic(work_dir / META_FILENAME, checkpoint_meta)
    return loaded, calibration_sha256


def check_resumed_calibration(
    work_dir: Path, calibration: CameraCalibration, batches_sha256: str | None
) -> None:
    """Refuse to mix metres of saved batches with those of a different calibration."""
    if batches_sha256 is not None and batches_sha256 != calibration_fingerprint(calibration):
        raise ValueError(
            f"The batches in {work_dir} were computed with a different calibration "
            "(lens or matrices changed). Use a new --work-dir."
        )


def _is_number(value: object, low: float, high: float) -> bool:
    return type(value) in (int, float) and low <= value <= high


def _is_index(value: object, expected: int) -> bool:
    """``True`` and ``1.0`` equal 1 in Python, but are not frame numbers."""
    return type(value) is int and value == expected


def _is_track(item: object) -> bool:
    """Structure of one saved detection. Older batches may lack the nullable fields."""
    if not isinstance(item, dict):
        return False
    feature = item.get("color_feature", False)
    return (
        type(item.get("track_id")) is int
        and item["track_id"] >= 0
        and isinstance(item.get("class_name"), str)
        and type(item.get("confirmed")) is bool
        and all(_is_number(item.get(key), -1000, 1000) for key in ("x_metres", "y_metres"))
        and (item.get("confidence") is None or _is_number(item["confidence"], 0, 1))
        and (item.get("clamped") is None or type(item["clamped"]) is bool)
        and (
            feature is None
            or (
                isinstance(feature, list)
                and len(feature) == 3
                and all(_is_number(value, -1e6, 1e6) for value in feature)
            )
        )
    )


def _is_provenance(value: object) -> bool:
    if value is None:
        return True
    if not isinstance(value, dict) or value.keys() != {"source", "disagreement_metres"}:
        return False
    distance = value["disagreement_metres"]
    return value["source"] in CALIBRATION_SOURCES and (
        distance is None or _is_number(distance, 0, 1000)
    )


def _is_lifecycle(event: dict[str, Any]) -> bool:
    return (
        all(
            isinstance(pair, list)
            and len(pair) == 2
            and type(pair[0]) is int
            and isinstance(pair[1], str)
            for pair in event["observed"]
        )
        and all(type(identity) is int for key in ("expired", "reopened") for identity in event[key])
        and type(event.get("restart", False)) is bool
        and type(event.get("restart_open_tracks", 0)) is int
    )


def _check_frame(item: dict[str, Any], path: Path) -> None:
    tracks = item.get("tracks")
    if (
        type(item.get("calibrated")) is not bool
        or not isinstance(tracks, list)
        or not all(_is_track(track) for track in tracks)
        or (tracks and not item["calibrated"])
        or not _is_provenance(item.get("calibration_provenance"))
        or not _is_lifecycle(item["lifecycle"])
    ):
        raise ValueError(
            f"Malformed detections for frame {item['frame_index']} in batch checkpoint {path}. "
            "Use a new --work-dir."
        )


def load_resumed_batches(
    work_dir: Path,
    expected_meta: dict[str, Any],
    *,
    target_frames: int,
    batch_size: int,
) -> tuple[list[dict[str, Any]], str | None]:
    """Verify checkpoint metadata and load all contiguous completed batches.

    Also returns the calibration fingerprint, which must be the same in every batch.
    """
    meta_path = work_dir / META_FILENAME
    if not meta_path.is_file():
        batches_dir = work_dir / BATCHES_DIRNAME
        if batches_dir.is_dir() and any(batches_dir.iterdir()):
            raise ValueError(f"Missing checkpoint metadata at {meta_path}. Use a new --work-dir.")
        return [], None
    try:
        stored_meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"Corrupted checkpoint metadata at {meta_path}: {error}") from error
    if not isinstance(stored_meta, dict):
        raise ValueError(f"Corrupted checkpoint metadata at {meta_path}: expected a JSON object")
    found, needed = stored_meta.get("schema_version"), expected_meta["schema_version"]
    if found != needed:
        raise ValueError(
            f"The checkpoint in {work_dir} uses format v{found}, which is incompatible with "
            f"v{needed} and cannot be resumed. Use a new --work-dir."
        )
    if stored_meta != expected_meta:
        diff_keys = sorted(
            key
            for key in set(expected_meta) | set(stored_meta)
            if key not in expected_meta
            or key not in stored_meta
            or expected_meta[key] != stored_meta[key]
        )
        raise ValueError(
            f"Existing checkpoint in {work_dir} does not match current run parameters "
            f"(changed: {', '.join(diff_keys)}). Use a new --work-dir."
        )

    batches_dir = work_dir / BATCHES_DIRNAME
    loaded: list[dict[str, Any]] = []
    calibration_sha256: str | None = None
    start = 1
    while start <= target_frames:
        end = min(target_frames, start + batch_size - 1)
        path = batch_file_path(batches_dir, start, end)
        if not path.is_file():
            break
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise ValueError(f"Corrupted batch checkpoint {path}: {error}") from error
        frames = payload.get("frames") if isinstance(payload, dict) else None
        if not isinstance(frames, list) or len(frames) != (end - start + 1):
            raise ValueError(f"Incomplete batch checkpoint {path}")
        if not all(
            _is_index(payload.get(key), index)
            for key, index in (("start_frame", start), ("end_frame", end))
        ):
            raise ValueError(f"Frame range mismatch in batch checkpoint {path}")
        batch_sha256 = payload.get("calibration_sha256")
        if not isinstance(batch_sha256, str) or calibration_sha256 not in (None, batch_sha256):
            raise ValueError(
                f"Batch checkpoint {path} is not bound to the same calibration as the others. "
                "Use a new --work-dir."
            )
        calibration_sha256 = batch_sha256
        for expected_idx, item in enumerate(frames, start=start):
            if not isinstance(item, dict) or not _is_index(item.get("frame_index"), expected_idx):
                raise ValueError(f"Frame index mismatch in batch checkpoint {path}")
            event = item.get("lifecycle")
            if not isinstance(event, dict) or any(
                not isinstance(event.get(key), list) for key in ("observed", "expired", "reopened")
            ):
                raise ValueError(f"Missing lifecycle data in {path}. Use a new --work-dir.")
            _check_frame(item, path)
        loaded.extend(frames)
        start = end + 1
    return loaded, calibration_sha256


def save_batch(
    work_dir: Path,
    start_frame: int,
    end_frame: int,
    frames: list[dict[str, Any]],
    calibration_sha256: str,
) -> None:
    """Persist one completed tracking batch atomically, bound to its calibration."""
    _write_json_atomic(
        batch_file_path(work_dir / BATCHES_DIRNAME, start_frame, end_frame),
        {
            "start_frame": start_frame,
            "end_frame": end_frame,
            "calibration_sha256": calibration_sha256,
            "frames": frames,
        },
    )


def write_progress(
    work_dir: Path | None,
    *,
    stage: str,
    completed_frames: int,
    total_frames: int,
    started_at: float,
    resumed_frames: int,
) -> None:
    """Write live progress and ETA to ``work_dir/progress.json``."""
    if work_dir is None:
        return
    elapsed = time.perf_counter() - started_at
    processed_now = max(0, completed_frames - resumed_frames)
    remaining = max(0, total_frames - completed_frames)
    eta = (elapsed / processed_now * remaining) if processed_now > 0 and remaining > 0 else 0.0
    _write_json_atomic(
        work_dir / PROGRESS_FILENAME,
        {
            "stage": stage,
            "completed_frames": completed_frames,
            "total_frames": total_frames,
            "resumed_frames": resumed_frames,
            "progress_percent": round(completed_frames * 100.0 / total_frames, 2)
            if total_frames
            else 100.0,
            "elapsed_seconds": round(elapsed, 2),
            "eta_seconds": round(eta, 2),
        },
    )


def validate_work_dir(
    work_dir: Path,
    *,
    video_path: Path,
    calibration_path: Path | None,
    output_path: Path,
    summary_path: Path | None,
    config_path: Path | None,
) -> Path:
    """Reject work directories that overlap protected inputs or output files."""
    resolved = work_dir.expanduser().resolve()
    if resolved.exists() and not resolved.is_dir():
        raise ValueError(f"Work directory path must be a directory, not a file: {resolved}")
    protected = [("input video", video_path.expanduser().resolve())]
    if calibration_path is not None:
        protected.append(("calibration", calibration_path.expanduser().resolve()))
    if config_path is not None:
        protected.append(("configuration file", config_path.expanduser().resolve()))
    for label, target in protected:
        if _paths_refer_to_same_target(resolved, target):
            raise ValueError(f"Work directory must differ from {label}: {resolved}")
        if target.is_dir() and resolved.is_relative_to(target):
            raise ValueError(f"Work directory must not be inside {label}: {resolved}")
        if target.is_file() and target.parent == resolved:
            raise ValueError(f"Work directory must not directly contain {label}: {resolved}")
    for label, out in [("output JSON", output_path), ("summary JSON", summary_path)]:
        if out is not None and _paths_refer_to_same_target(resolved, out):
            raise ValueError(f"Work directory must differ from {label}: {resolved}")
    return resolved
