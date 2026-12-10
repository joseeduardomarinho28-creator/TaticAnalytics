"""Track people and ball across a full video with persistent IDs.

Uses Ultralytics tracking (ByteTrack or BoT-SORT) through an injected detector
so unit tests run without PyTorch, weights, or network access. Draws confirmed
track IDs on every frame and writes an annotated video plus a tracking summary.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import statistics
import sys
import tempfile
import time
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from ball_detector import ball_class_ids, detect_ball_candidates, select_ball
from camera_motion import CameraCalibration, load_camera_calibration
from config import ConfigError, PipelineConfig, load_config
from main import VideoInspectionError, inspect_video
from models import BALL_CLASSES, PERSON_CLASSES, Detection, Track, TrackState
from pitch_filter import (
    BALL_POLICY_GROUND_MARGIN,
    VALID_BALL_POLICIES,
    PitchFilter,
    PitchFilterSummary,
)
from track_lifecycle import TrackLifecycle, format_lifecycle, summarize_lifecycle
from video_io import FrameMask, PixelRect, open_frames

DEFAULT_TRACKER = "botsort.yaml"
DEFAULT_TRACK_CONF = 0.1
DEFAULT_SHORT_TRACK_FRAMES = 15
BALL_TRACK_ID = 0  # there is one ball; tracker ids for people start at 1
_BUNDLED_TRACKERS = frozenset({"botsort.yaml", "bytetrack.yaml"})
_BALL_COLOR = (0, 140, 255)
_WIN_RESERVED_DEVICE_NAMES = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
)


@dataclass
class TrackTrackerState:
    seen_counts: dict[int, int] = field(default_factory=dict)
    streaks: dict[int, int] = field(default_factory=dict)
    first_frame: dict[int, int] = field(default_factory=dict)
    last_frame: dict[int, int] = field(default_factory=dict)
    classes: dict[int, Counter[str]] = field(default_factory=dict)
    confirmed: set[int] = field(default_factory=set)
    lifecycle: TrackLifecycle | None = None
    raw_seen: set[int] = field(default_factory=set)


@dataclass(frozen=True, slots=True)
class TrackStats:
    track_id: int
    class_name: str
    first_frame: int
    last_frame: int
    frames_seen: int
    confirmed: bool


@dataclass(frozen=True, slots=True)
class TrackingSummary:
    video_path: str
    output_path: str
    tracker: str
    total_frames: int
    fps: float
    resolution: tuple[int, int]
    frames_with_none_id: int
    total_observations: int
    median_tracks_per_frame: float
    max_tracks_per_frame: int
    mixed_class_ids: int
    elapsed_seconds: float
    tracks: tuple[TrackStats, ...]
    ball_frames: int = 0  # frames with a ball; frames without one omit it
    ball_source: str = "person_model"
    pitch_filter: PitchFilterSummary | None = None
    lifecycle: dict[str, Any] | None = None

    @property
    def ball_detection_rate(self) -> float:
        return self.ball_frames / self.total_frames if self.total_frames else 0.0

    @property
    def confirmed_ids(self) -> int:
        return sum(t.confirmed for t in self.tracks)

    @property
    def unique_ids_by_class(self) -> dict[str, int]:
        return dict(Counter(t.class_name for t in self.tracks))

    @property
    def confirmed_ids_by_class(self) -> dict[str, int]:
        return dict(Counter(t.class_name for t in self.tracks if t.confirmed))

    def to_dict(self) -> dict[str, Any]:
        lengths = [t.frames_seen for t in self.tracks]
        payload = {
            **asdict(self),
            "resolution": {"width": self.resolution[0], "height": self.resolution[1]},
            "ball_detection_rate": round(self.ball_detection_rate, 4),
            "unique_ids": len(self.tracks),
            "confirmed_ids": self.confirmed_ids,
            "short_tracks": sum(n < DEFAULT_SHORT_TRACK_FRAMES for n in lengths),
            "median_track_frames": float(statistics.median(lengths)) if lengths else 0.0,
            "max_track_frames": max(lengths, default=0),
            "unique_ids_by_class": self.unique_ids_by_class,
            "confirmed_ids_by_class": self.confirmed_ids_by_class,
            "elapsed_seconds": round(self.elapsed_seconds, 3),
            "tracks": [asdict(t) for t in self.tracks],
        }
        payload["pitch_filter"] = None if self.pitch_filter is None else self.pitch_filter.to_dict()
        return payload

    def format(self) -> str:
        d = self.to_dict()
        mean_ms = (self.elapsed_seconds / self.total_frames * 1000) if self.total_frames else 0.0
        by_cls = ", ".join(f"{k}={v}" for k, v in sorted(self.unique_ids_by_class.items()))
        w, h = self.resolution
        lines = [
            "TaticAnalytics — video tracking",
            f"Video: {self.video_path} ({self.total_frames}f, {w}x{h} @ {self.fps:.3f} fps)",
            f"Output: {self.output_path} | Tracker: {self.tracker}",
            f"IDs: {d['unique_ids']} (confirmed={d['confirmed_ids']}, "
            f"short<{DEFAULT_SHORT_TRACK_FRAMES}f={d['short_tracks']}, "
            f"mixed_class={self.mixed_class_ids})",
            f"By class: {by_cls or 'none'} | boxes.id None: {self.frames_with_none_id}",
            f"Length: median={d['median_track_frames']:.1f}f, max={d['max_track_frames']}f | "
            f"Tracks/f: median={self.median_tracks_per_frame:.1f}, "
            f"max={self.max_tracks_per_frame}, obs={self.total_observations}",
            f"Ball: {self.ball_frames}/{self.total_frames} frames "
            f"({self.ball_detection_rate:.1%}, {self.ball_source})",
            f"Elapsed: {self.elapsed_seconds:.2f} s ({mean_ms:.1f} ms/frame)",
        ]
        if self.pitch_filter is not None:
            lines.append(self.pitch_filter.format())
        if self.lifecycle is not None:
            lines.append(format_lifecycle(self.lifecycle))
        return "\n".join(lines)


def _to_list(values: Any) -> list[Any]:
    if values is None:
        return []
    values = values.cpu() if hasattr(values, "cpu") else values
    return list(values.tolist()) if hasattr(values, "tolist") else list(values)


def _is_person(class_name: str) -> bool:
    return class_name in PERSON_CLASSES


def _is_ball(class_name: str) -> bool:
    return class_name in BALL_CLASSES


def _extract_class_names(source: Any) -> dict[int, str]:
    if isinstance(source, Mapping):
        names: dict[int, str] = {}
        for key, value in source.items():
            if isinstance(key, bool):
                continue
            try:
                cls_id = int(key)
            except (TypeError, ValueError):
                continue
            names[cls_id] = str(value)
        return names
    if isinstance(source, Sequence) and not isinstance(source, (str, bytes, bytearray)):
        return {index: str(value) for index, value in enumerate(source)}
    return {}


def _detector_class_names(detector: Any) -> dict[int, str]:
    names = _extract_class_names(getattr(detector, "names", None))
    if names:
        return names
    inner = getattr(detector, "model", None)
    return _extract_class_names(getattr(inner, "names", None))


def resolve_tracked_classes(detector: Any) -> tuple[int, ...]:
    """Derive tracked class IDs from the loaded model's class names."""
    names = _detector_class_names(detector)
    expected = ", ".join(sorted(PERSON_CLASSES))
    if not names:
        raise ValueError(
            f"Model exposes no class names (expected at least one person class: {expected})"
        )
    person_ids = [cls_id for cls_id, name in sorted(names.items()) if _is_person(name)]
    if not person_ids:
        listed = ", ".join(f"{cls_id}: {name!r}" for cls_id, name in sorted(names.items()))
        raise ValueError(
            f"Model has no supported person class (expected one of: {expected}); "
            f"model classes: {listed}"
        )
    ball_ids = [cls_id for cls_id, name in sorted(names.items()) if _is_ball(name)]
    return tuple(sorted((*person_ids, *ball_ids)))


def _majority_class(counts: Counter[str]) -> str:
    person_total = sum(n for name, n in counts.items() if _is_person(name))
    ball_total = sum(n for name, n in counts.items() if _is_ball(name))
    if person_total > ball_total:
        return next(name for name, _ in counts.most_common() if _is_person(name))
    if ball_total > person_total:
        return next(name for name, _ in counts.most_common() if _is_ball(name))
    return counts.most_common(1)[0][0]


def _is_usable_anchor(
    xyxy: tuple[float, float, float, float], class_name: str, w: int, h: int, mask: FrameMask
) -> bool:
    x1, y1, x2, y2 = xyxy
    x, y = (x1 + x2) / 2, (y1 + y2) / 2 if _is_ball(class_name) else y2
    return (
        math.isfinite(x)
        and math.isfinite(y)
        and 0 <= x <= w
        and 0 <= y <= h
        and mask.is_usable(min(x, w - 1e-6), min(y, h - 1e-6))
    )


def _looks_like_url(value: str | Path) -> bool:
    return isinstance(value, str) and "://" in value


def _strip_win_extended_prefix(text: str) -> str:
    if os.name != "nt":
        return text
    if text.startswith("\\\\?\\UNC\\"):
        return "\\\\" + text[8:]
    if text.startswith("\\\\?\\"):
        return text[4:]
    return text


def _normalize_component(part: str) -> str:
    if os.name == "nt":
        stripped = part.rstrip(". ")
        return os.path.normcase(stripped if stripped else part)
    return part


def _normalize_path_key(path: Path) -> str:
    resolved = Path(_strip_win_extended_prefix(str(path.expanduser().resolve())))
    if os.name != "nt":
        return str(resolved)
    parts = list(resolved.parts)
    if not parts:
        return os.path.normcase(str(resolved))
    normalized = [os.path.normcase(parts[0])] + [_normalize_component(p) for p in parts[1:]]
    return os.path.normcase(str(Path(*normalized)))


def _split_existing_ancestor(path: Path) -> tuple[Path, tuple[str, ...]]:
    cur = path.expanduser().resolve()
    tail: list[str] = []
    while not cur.exists():
        parent = cur.parent
        if parent == cur:
            break
        tail.append(_normalize_component(cur.name))
        cur = parent
    tail.reverse()
    return cur, tuple(tail)


def _paths_refer_to_same_target(first: Path, second: Path) -> bool:
    left, right = first.expanduser().resolve(), second.expanduser().resolve()
    if _normalize_path_key(left) == _normalize_path_key(right):
        return True
    try:
        if left.exists() and right.exists() and os.path.samefile(left, right):
            return True
    except OSError:
        pass
    left_anc, left_tail = _split_existing_ancestor(left)
    right_anc, right_tail = _split_existing_ancestor(right)
    if left_tail == right_tail and left_anc.exists() and right_anc.exists():
        try:
            if os.path.samefile(left_anc, right_anc):
                return True
        except OSError:
            pass
    return False


def _validate_output_target(raw: str | Path, label: str) -> Path:
    if isinstance(raw, str) and not raw.strip():
        raise ValueError(f"{label} path must not be empty")
    dst = Path(raw).expanduser().resolve()
    if os.name == "nt":
        if str(dst).startswith("\\\\.\\"):
            raise ValueError(f"{label} path must be a regular file, not a device: {raw}")
        for part in dst.parts[1:]:
            if ":" in part:
                raise ValueError(f"{label} path must not use an alternate data stream: {raw}")
            stem = part.rstrip(". ").split(".", 1)[0].upper()
            if stem in _WIN_RESERVED_DEVICE_NAMES:
                raise ValueError(f"{label} path uses a reserved Windows device name: {raw}")
    if dst.exists() and dst.is_dir():
        raise ValueError(f"{label} path must be a file, not a directory: {dst}")
    if dst.exists() and not dst.is_file():
        raise ValueError(f"{label} path must be a regular file: {dst}")
    for parent in dst.parents:
        if parent.exists() and not parent.is_dir():
            raise ValueError(f"{label} parent path is not a directory: {parent}")
    return dst


def _resolve_tracker_yaml(tracker: str) -> Path:
    """Resolve a library-provided YAML; tests can replace this I/O boundary."""
    from ultralytics.utils.checks import check_yaml

    return Path(check_yaml(tracker))


def _find_tracker_source(tracker: str) -> Path | None:
    if _looks_like_url(tracker):
        return None
    candidate = Path(tracker)
    if candidate.is_file():
        return candidate
    try:
        resolved = _resolve_tracker_yaml(tracker)
    except (ImportError, OSError, ValueError, FileNotFoundError):
        return None
    return resolved if resolved.is_file() else None


def _collect_input_paths(
    *,
    video_path: str | Path,
    resolved_video_path: Path | None = None,
    config_path: str | Path | None = None,
    calibration_path: str | Path | None = None,
    model_path: str | Path | None = None,
    ball_model_path: str | Path | None = None,
    config: PipelineConfig | None = None,
    tracker: str | None = None,
    resolved_tracker_path: Path | None = None,
) -> list[tuple[str, Path]]:
    inputs: list[tuple[str, Path]] = [("input video", Path(video_path))]
    if resolved_video_path is not None:
        inputs.append(("input video", resolved_video_path))
    if config_path is not None:
        inputs.append(("configuration file", Path(config_path)))
    if calibration_path is not None:
        inputs.append(("camera calibration", Path(calibration_path)))
    if model_path is not None and not _looks_like_url(model_path):
        inputs.append(("model weights", Path(model_path)))
    if ball_model_path is not None and not _looks_like_url(ball_model_path):
        inputs.append(("ball model weights", Path(ball_model_path)))
    if config is not None:
        if not _looks_like_url(config.weights.person):
            inputs.append(("model weights", Path(config.weights.person)))
        if config.weights.ball is not None and not _looks_like_url(config.weights.ball):
            inputs.append(("ball model weights", Path(config.weights.ball)))
    if tracker is not None and not _looks_like_url(tracker):
        inputs.append(("tracker config", Path(tracker)))
    if resolved_tracker_path is not None:
        inputs.append(("tracker config", resolved_tracker_path))
    return inputs


def _validate_io_paths(
    *,
    video_path: str | Path,
    output_path: str | Path,
    summary_json: str | Path | None = None,
    resolved_video_path: Path | None = None,
    config_path: str | Path | None = None,
    calibration_path: str | Path | None = None,
    model_path: str | Path | None = None,
    ball_model_path: str | Path | None = None,
    config: PipelineConfig | None = None,
    tracker: str | None = None,
    resolved_tracker_path: Path | None = None,
) -> tuple[Path, Path | None]:
    out_dst = _validate_output_target(output_path, "Output video")
    summary_dst = (
        _validate_output_target(summary_json, "Summary JSON") if summary_json is not None else None
    )
    inputs = _collect_input_paths(
        video_path=video_path,
        resolved_video_path=resolved_video_path,
        config_path=config_path,
        calibration_path=calibration_path,
        model_path=model_path,
        ball_model_path=ball_model_path,
        config=config,
        tracker=tracker,
        resolved_tracker_path=resolved_tracker_path,
    )
    outputs: list[tuple[str, str | Path, Path]] = [("Output video", output_path, out_dst)]
    if summary_json is not None and summary_dst is not None:
        outputs.append(("Summary JSON", summary_json, summary_dst))

    for out_label, out_raw, dst in outputs:
        for in_label, in_path in inputs:
            if _paths_refer_to_same_target(in_path, Path(out_raw)):
                raise ValueError(f"{out_label} path must differ from {in_label}: {dst}")

    if summary_json is not None and summary_dst is not None:
        if _paths_refer_to_same_target(Path(output_path), Path(summary_json)):
            raise ValueError(f"Summary JSON path must differ from output video: {summary_dst}")
        if any(
            _paths_refer_to_same_target(Path(output_path), parent) for parent in summary_dst.parents
        ):
            raise ValueError(
                f"Summary JSON path cannot be nested inside output video path: {summary_dst}"
            )
        if any(
            _paths_refer_to_same_target(Path(summary_json), parent) for parent in out_dst.parents
        ):
            raise ValueError(
                f"Output video path cannot be nested inside summary JSON path: {out_dst}"
            )

    return out_dst, summary_dst


def _apply_default_permissions(path: Path) -> None:
    if os.name != "posix":
        return
    umask = os.umask(0o022)
    os.umask(umask)
    os.chmod(path, 0o666 & ~umask)


def _write_json_atomic(destination: Path, payload: dict[str, Any]) -> None:
    text = json.dumps(payload, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    destination.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=destination.parent,
            prefix=f".{destination.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            tmp_path = Path(handle.name)
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        _apply_default_permissions(tmp_path)
        os.replace(tmp_path, destination)
    except BaseException:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)
        raise


def _reset_detector_tracker(detector: Any) -> None:
    predictor = getattr(detector, "predictor", None)
    for attr in ("trackers", "vid_path"):
        if predictor is not None and hasattr(predictor, attr):
            delattr(predictor, attr)


class _PreTrackerPitchHook:
    """Filter Ultralytics raw detections by pitch bounds before tracker association.

    Inserts a callback at index 0 of ``detector.callbacks['on_predict_postprocess_end']``
    so off-field detections and uncalibrated frames are removed before Ultralytics'
    ``on_predict_postprocess_end`` invokes BoT-SORT or ByteTrack. Frames where the
    callback does not run fall back to filtering inside ``extract_tracks``.
    """

    def __init__(
        self,
        detector: Any,
        pitch_filter: PitchFilter | None,
        *,
        frame_width: int,
        frame_height: int,
        frame_mask: FrameMask,
        ball_confidence: float,
        class_names: Mapping[int, str],
        source: str = "yolo",
        preserve_visual_uncalibrated: bool = False,
    ) -> None:
        self.detector = detector
        self.pitch_filter = pitch_filter
        self.frame_width = frame_width
        self.frame_height = frame_height
        self.frame_mask = frame_mask
        self.ball_confidence = ball_confidence
        self.class_names = class_names
        self.source = source
        self.preserve_visual_uncalibrated = preserve_visual_uncalibrated
        self.ran_on_frame = False
        self._frame_index: int | None = None
        self._attached_lists: list[list[Any]] = []

    def __enter__(self) -> _PreTrackerPitchHook:
        if self.pitch_filter is None:
            return self
        callbacks = getattr(self.detector, "callbacks", None)
        if not isinstance(callbacks, Mapping):
            return self
        event_list = callbacks.get("on_predict_postprocess_end")
        if not isinstance(event_list, list):
            return self
        event_list.insert(0, self._callback)
        self._attached_lists.append(event_list)
        predictor = getattr(self.detector, "predictor", None)
        pred_callbacks = getattr(predictor, "callbacks", None) if predictor is not None else None
        if isinstance(pred_callbacks, Mapping):
            pred_list = pred_callbacks.get("on_predict_postprocess_end")
            if isinstance(pred_list, list) and pred_list is not event_list:
                pred_list.insert(0, self._callback)
                self._attached_lists.append(pred_list)
        return self

    def __exit__(self, *_exc: object) -> None:
        for cb_list in self._attached_lists:
            while self._callback in cb_list:
                cb_list.remove(self._callback)
        self._attached_lists.clear()

    def prepare_frame(self, frame_index: int) -> None:
        self._frame_index = frame_index
        self.ran_on_frame = False

    def _callback(self, predictor: Any) -> None:
        if self.pitch_filter is None or self._frame_index is None:
            return
        self.ran_on_frame = True
        self.pitch_filter.stage = "pre_tracker"
        frame_index = self._frame_index
        calibrated = self.pitch_filter.record_frame(frame_index)
        results = getattr(predictor, "results", None)
        if not results:
            return
        for idx, result in enumerate(results):
            boxes = getattr(result, "boxes", None)
            if boxes is None:
                continue
            xyxy_list = _to_list(getattr(boxes, "xyxy", None))
            if not xyxy_list:
                continue
            cls_list = _to_list(getattr(boxes, "cls", None))
            conf_list = _to_list(getattr(boxes, "conf", None))
            names = _extract_class_names(getattr(result, "names", None)) or self.class_names
            keep_indices: list[int] = []
            for row_idx, (box, cls_val, conf_val) in enumerate(
                zip(xyxy_list, cls_list, conf_list, strict=False)
            ):
                try:
                    cls_id = round(float(cls_val))
                    conf_f = float(conf_val)
                except (TypeError, ValueError):
                    continue
                cls_name = names.get(cls_id)
                if cls_name is None or not (_is_person(cls_name) or _is_ball(cls_name)):
                    continue
                try:
                    det = Detection(tuple(float(v) for v in box), cls_name, conf_f, self.source)
                except (TypeError, ValueError):
                    continue
                if not _is_usable_anchor(
                    det.xyxy_px, cls_name, self.frame_width, self.frame_height, self.frame_mask
                ):
                    continue
                if _is_ball(cls_name) and det.confidence < self.ball_confidence:
                    continue
                decision = self.pitch_filter.accept_detection(frame_index, det)
                if (
                    not calibrated and self.preserve_visual_uncalibrated and _is_person(cls_name)
                ) or (calibrated and decision.accepted):
                    keep_indices.append(row_idx)
            if len(keep_indices) != len(xyxy_list):
                results[idx] = result[keep_indices]


def _register(
    state: TrackTrackerState,
    tid: int,
    det: Detection,
    frame_index: int,
    min_confirmed_frames: int,
) -> Track:
    """Count one observation of ``tid`` and return its track.

    The ball passes ``min_confirmed_frames=1``: it is intermittent, and waiting for a
    streak would drop real detections each time it reappears.
    """
    state.first_frame.setdefault(tid, frame_index)
    state.seen_counts[tid] = state.seen_counts.get(tid, 0) + 1
    state.streaks[tid] = (
        state.streaks.get(tid, 0) + 1 if state.last_frame.get(tid) == frame_index - 1 else 1
    )
    state.last_frame[tid] = frame_index
    state.classes.setdefault(tid, Counter())[det.class_name] += 1
    if state.streaks[tid] >= min_confirmed_frames:
        state.confirmed.add(tid)
    tstate = TrackState.CONFIRMED if tid in state.confirmed else TrackState.TENTATIVE
    return Track(tid, det, tstate)


def extract_tracks(
    result: Any,
    *,
    frame_index: int,
    frame_width: int,
    frame_height: int,
    frame_mask: FrameMask,
    state: TrackTrackerState,
    min_confirmed_frames: int,
    person_confidence: float = 0.0,
    ball_confidence: float = 0.0,
    source: str = "yolo",
    class_names: Mapping[int, str] | None = None,
    ball_candidate_filter: Callable[[int, Detection], bool] | None = None,
    pitch_filter: PitchFilter | None = None,
) -> tuple[list[Track], bool]:
    """Convert one Ultralytics result into validated ``Track`` instances.

    The ball ignores the tracker id: only the most confident ball box of the frame is
    kept, as ``BALL_TRACK_ID``, confirmed on its own (see ``_register``).
    """
    boxes = getattr(result, "boxes", None) if result is not None else None
    raw_ids = getattr(boxes, "id", None) if boxes is not None else None
    if raw_ids is None:
        if state.lifecycle is not None:
            state.lifecycle.update(frame_index, [])
        if pitch_filter is not None:
            pitch_filter.record_frame(frame_index)
        return [], True

    names = _extract_class_names(getattr(result, "names", None))
    if not names and class_names is not None:
        names = _extract_class_names(class_names)
    candidates: list[tuple[int, Detection]] = []
    ball_candidates: list[Detection] = []
    frame_ids: set[int] = set()
    rows = zip(
        _to_list(getattr(boxes, "xyxy", None)),
        _to_list(getattr(boxes, "cls", None)),
        _to_list(getattr(boxes, "conf", None)),
        _to_list(raw_ids),
        strict=False,
    )
    for box, cls_val, conf_val, id_val in rows:
        if id_val is None or not math.isfinite(float(id_val)):
            continue
        tid = round(float(id_val))
        cls_id = round(float(cls_val))
        cls_name = names.get(cls_id)
        if cls_name is None or not (_is_person(cls_name) or _is_ball(cls_name)):
            continue
        try:
            det = Detection(tuple(float(v) for v in box), cls_name, float(conf_val), source)
        except (TypeError, ValueError):
            continue
        if not _is_usable_anchor(det.xyxy_px, cls_name, frame_width, frame_height, frame_mask):
            continue
        if _is_ball(cls_name):
            if det.confidence >= ball_confidence:
                ball_candidates.append(det)
            continue
        if tid in frame_ids or (
            tid not in (state.raw_seen if state.lifecycle is not None else state.seen_counts)
            and det.confidence < person_confidence
        ):
            continue
        frame_ids.add(tid)
        candidates.append((tid, det))

    if pitch_filter is not None:
        _, kept_candidates = pitch_filter.filter_candidates(frame_index, candidates)
        accepted = [(tid, det) for tid, det, _ in kept_candidates]
        effective_ball_filter = pitch_filter.make_ball_candidate_filter(ball_candidate_filter)
    else:
        accepted = candidates
        effective_ball_filter = ball_candidate_filter

    visual = (
        candidates
        if state.lifecycle is not None
        and pitch_filter is not None
        and not pitch_filter.is_frame_calibrated(frame_index)
        else accepted
    )
    state.raw_seen.update(tid for tid, _ in visual)
    identity_map = (
        state.lifecycle.update(frame_index, [(tid, det.class_name) for tid, det in visual])
        if state.lifecycle is not None
        else {tid: tid for tid, _ in visual}
    )
    # Register visual observations even without a reliable calibration. Only the
    # returned list is pitch-filtered; the lifecycle never consumes export gaps.
    registered = {
        tid: _register(state, identity_map[tid], det, frame_index, min_confirmed_frames)
        for tid, det in visual
    }
    ball = select_ball(
        ball_candidates,
        candidate_filter=(
            None
            if effective_ball_filter is None
            else (lambda det: effective_ball_filter(frame_index, det))
        ),
    )

    tracks: list[Track] = []
    for tid, _det in accepted:
        tracks.append(registered[tid])
    if ball is not None:
        tracks.append(_register(state, BALL_TRACK_ID, ball, frame_index, 1))
    return tracks, False


def track_color(track_id: int, class_name: str) -> tuple[int, int, int]:
    if _is_ball(class_name):
        return _BALL_COLOR
    bgr = cv2.cvtColor(np.uint8([[[(track_id * 47) % 180, 220, 235]]]), cv2.COLOR_HSV2BGR)[0, 0]
    return int(bgr[0]), int(bgr[1]), int(bgr[2])


def annotate_frame(
    frame: np.ndarray,
    tracks: Sequence[Track],
    *,
    frame_index: int,
    tracker_name: str,
    uncalibrated: bool = False,
) -> np.ndarray:
    """Draw confirmed tracks, ID badges, and a compact frame HUD."""
    image = frame.copy()
    h, w = image.shape[:2]
    font = cv2.FONT_HERSHEY_SIMPLEX
    confirmed = [t for t in tracks if t.state is TrackState.CONFIRMED]
    for track in confirmed:
        x1, y1, x2, y2 = (round(v) for v in track.detection.xyxy_px)
        x1, x2 = max(0, min(w - 1, x1)), max(0, min(w - 1, x2))
        y1, y2 = max(0, min(h - 1, y1)), max(0, min(h - 1, y2))
        color = track_color(track.track_id, track.detection.class_name)
        cv2.rectangle(image, (x1, y1), (x2, y2), color, 2)
        label = f"{'B#' if _is_ball(track.detection.class_name) else '#'}{track.track_id}"
        (tw, th), base = cv2.getTextSize(label, font, 0.55, 2)
        top = y1 - th - base - 4 if y1 - th - base - 4 >= 0 else y1 + 2
        bot = min(h - 1, top + th + base + 4)
        cv2.rectangle(image, (x1, top), (min(w - 1, x1 + tw + 6), bot), color, -1)
        fg = (
            (0, 0, 0)
            if 0.114 * color[0] + 0.587 * color[1] + 0.299 * color[2] > 140
            else (255, 255, 255)
        )
        cv2.putText(image, label, (x1 + 3, bot - base - 2), font, 0.55, fg, 2, cv2.LINE_AA)

    suffix = " | NO CALIBRATION" if uncalibrated else ""
    hud = f"Frame {frame_index} | {Path(tracker_name).stem} | Tracks: {len(confirmed)}{suffix}"
    (hw, hh), hb = cv2.getTextSize(hud, font, 0.6, 2)
    cv2.rectangle(image, (8, 8), (min(w - 1, 20 + hw), min(h - 1, 18 + hh + hb)), (20, 20, 20), -1)
    hud_color = (80, 80, 255) if uncalibrated else (255, 255, 255)
    cv2.putText(image, hud, (14, 14 + hh), font, 0.6, hud_color, 2, cv2.LINE_AA)
    return image


def load_ultralytics_detector(weights: str) -> Any:
    """Lazy-load an Ultralytics YOLO model so tests never import torch."""
    from ultralytics import YOLO

    return YOLO(weights)


def _update_yaml_lines(text: str, overrides: dict[str, int | float]) -> str:
    seen: set[str] = set()
    lines: list[str] = []
    for raw in text.splitlines():
        s = raw.strip()
        key = s.split(":", 1)[0].strip() if s and not s.startswith("#") and ":" in s else None
        if key in overrides:
            lines.append(f"{key}: {overrides[key]}")
            seen.add(key)
        else:
            lines.append(raw)
    lines.extend(f"{k}: {v}" for k, v in overrides.items() if k not in seen)
    return "\n".join(lines) + "\n"


def _effective_conf(config: PipelineConfig, conf: float | None) -> float:
    return (
        min(
            DEFAULT_TRACK_CONF,
            config.detection.person_confidence,
            config.detection.ball_confidence,
        )
        if conf is None
        else conf
    )


def _prepare_tracker_config(
    tracker: str, config: PipelineConfig, effective_conf: float, fps: float = 30.0
) -> tuple[Path | None, str | None]:
    person_conf = config.detection.person_confidence
    low_thresh = min(DEFAULT_TRACK_CONF, effective_conf, person_conf)
    overrides: dict[str, int | float] = {
        "track_buffer": config.tracking.lost_frames(fps),
        "track_high_thresh": person_conf,
        "new_track_thresh": person_conf,
        "track_low_thresh": low_thresh,
    }
    candidate = Path(tracker)
    if candidate.is_file():
        source_path = candidate
    else:
        try:
            source_path = _resolve_tracker_yaml(tracker)
        except ImportError as error:
            if tracker not in _BUNDLED_TRACKERS:
                raise FileNotFoundError(f"Tracker config not found: {tracker}") from error
            if (
                config.tracking.lost_frames(fps) == 30
                and person_conf == 0.25
                and low_thresh == DEFAULT_TRACK_CONF
            ):
                return None, None
            raise ImportError(
                f"Cannot override bundled tracker '{tracker}' without ultralytics"
            ) from error
    return source_path, _update_yaml_lines(source_path.read_text(encoding="utf-8"), overrides)


def track_video(
    video_path: str | Path,
    output_path: str | Path,
    *,
    detector: Any,
    config: PipelineConfig | None = None,
    tracker: str = DEFAULT_TRACKER,
    imgsz: int = 1280,
    conf: float | None = None,
    device: str = "cpu",
    frame_mask: FrameMask | None = None,
    progress_every: int = 0,
    summary_json: str | Path | None = None,
    config_path: str | Path | None = None,
    model_path: str | Path | None = None,
    ball_detector: Any = None,
    ball_model_path: str | Path | None = None,
    ball_candidate_filter: Callable[[int, Detection], bool] | None = None,
    calibration: CameraCalibration | None = None,
    calibration_path: str | Path | None = None,
    pitch_margin_metres: float | None = None,
    ball_policy: str = BALL_POLICY_GROUND_MARGIN,
) -> TrackingSummary:
    """Run persistent multi-object tracking across every frame of a video.

    With ``ball_detector``, the ball comes only from it (see ``ball_detector``) and the
    ball classes of ``detector`` are not tracked. ``ball_candidate_filter`` is an optional
    ``(frame_index, candidate) -> bool`` hook evaluated after frame-mask validation and
    before choosing the highest-confidence ball (e.g., for pitch-bounds filtering in TA-108).
    """
    cfg = config or PipelineConfig()
    mask = frame_mask or FrameMask()
    metadata = inspect_video(video_path)
    mask.validate(metadata.width, metadata.height)
    effective_conf = _effective_conf(cfg, conf)
    resolved_tracker = _find_tracker_source(tracker)
    out_path, summary_path = _validate_io_paths(
        video_path=video_path,
        output_path=output_path,
        summary_json=summary_json,
        resolved_video_path=metadata.path,
        config_path=config_path,
        calibration_path=calibration_path,
        model_path=model_path,
        ball_model_path=ball_model_path,
        config=cfg,
        tracker=tracker,
        resolved_tracker_path=resolved_tracker,
    )
    tracker_source, tracker_yaml_text = _prepare_tracker_config(
        tracker, cfg, effective_conf, metadata.fps
    )
    if tracker_source is not None and tracker_source != resolved_tracker:
        _validate_io_paths(
            video_path=video_path,
            output_path=output_path,
            summary_json=summary_json,
            resolved_video_path=metadata.path,
            config_path=config_path,
            calibration_path=calibration_path,
            model_path=model_path,
            ball_model_path=ball_model_path,
            config=cfg,
            tracker=tracker,
            resolved_tracker_path=tracker_source,
        )
    loaded_calibration = calibration
    if loaded_calibration is None and calibration_path is not None:
        loaded_calibration = load_camera_calibration(calibration_path, video_path=metadata.path)
    active_pitch_filter: PitchFilter | None = None
    if loaded_calibration is not None:
        active_pitch_filter = PitchFilter(
            loaded_calibration,
            margin_metres=pitch_margin_metres,
            pitch_config=cfg.pitch,
            ball_policy=ball_policy,
        )
        active_pitch_filter.validate_resolution(metadata.width, metadata.height)
    tracked_classes = resolve_tracked_classes(detector)
    model_names = _detector_class_names(detector)
    if ball_detector is not None:
        ball_class_ids(ball_detector)  # fail before processing
        tracked_classes = tuple(i for i in tracked_classes if not _is_ball(model_names[i]))
    _reset_detector_tracker(detector)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        dir=out_path.parent, prefix=f".{out_path.stem}-", suffix=out_path.suffix
    )
    os.close(fd)
    tmp_path = Path(tmp_name)

    fourcc = cv2.VideoWriter_fourcc(*("MJPG" if out_path.suffix.lower() == ".avi" else "mp4v"))
    writer = cv2.VideoWriter(str(tmp_path), fourcc, metadata.fps, (metadata.width, metadata.height))
    if not writer.isOpened():
        tmp_path.unlink(missing_ok=True)
        raise OSError(f"OpenCV could not create output video: {out_path}")

    state = TrackTrackerState(lifecycle=TrackLifecycle(cfg.tracking.lost_frames(metadata.fps)))
    lifecycle_records: list[dict[str, Any]] = []
    counts: list[int] = []
    frames_with_none_id = total_observations = total_frames = ball_frames = 0
    apply_mask = mask.roi is not None or bool(mask.ignored)
    start = time.perf_counter()
    succeeded = False

    dedicated_ball_filter = (
        active_pitch_filter.make_ball_candidate_filter(ball_candidate_filter)
        if active_pitch_filter is not None
        else ball_candidate_filter
    )

    try:
        with (
            tempfile.TemporaryDirectory() as tmp_dir,
            _PreTrackerPitchHook(
                detector,
                active_pitch_filter,
                frame_width=metadata.width,
                frame_height=metadata.height,
                frame_mask=mask,
                ball_confidence=cfg.detection.ball_confidence,
                class_names=model_names,
                preserve_visual_uncalibrated=True,
            ) as pre_hook,
        ):
            if tracker_source is not None and tracker_yaml_text is not None:
                custom = Path(tmp_dir) / f"ta55-{tracker_source.name}"
                custom.write_text(tracker_yaml_text, encoding="utf-8")
                tracker_arg = str(custom)
            else:
                tracker_arg = tracker
            with open_frames(metadata.path) as frames:
                for frame_index, frame in frames:
                    total_frames = frame_index
                    if active_pitch_filter is not None:
                        active_pitch_filter.record_frame(frame_index)
                    pre_hook.prepare_frame(frame_index)
                    masked_frame = mask.apply(frame) if apply_mask else frame
                    results = detector.track(
                        masked_frame,
                        persist=True,
                        tracker=tracker_arg,
                        imgsz=imgsz,
                        conf=effective_conf,
                        classes=list(tracked_classes),
                        agnostic_nms=cfg.detection.agnostic_nms,
                        device=device,
                        verbose=False,
                    )
                    tracks, had_none_id = extract_tracks(
                        results[0] if results else None,
                        frame_index=frame_index,
                        frame_width=metadata.width,
                        frame_height=metadata.height,
                        frame_mask=mask,
                        state=state,
                        min_confirmed_frames=cfg.tracking.min_confirmed_frames,
                        person_confidence=cfg.detection.person_confidence,
                        ball_confidence=cfg.detection.ball_confidence,
                        class_names=model_names,
                        ball_candidate_filter=ball_candidate_filter,
                        pitch_filter=None if pre_hook.ran_on_frame else active_pitch_filter,
                    )
                    lifecycle_records.append(
                        {"frame_index": frame_index, "lifecycle": state.lifecycle.event}
                    )
                    frame_uncalibrated = (
                        active_pitch_filter is not None
                        and not active_pitch_filter.is_frame_calibrated(frame_index)
                    )
                    if not frame_uncalibrated:
                        frames_with_none_id += int(had_none_id)
                    if ball_detector is not None:
                        candidates = detect_ball_candidates(
                            ball_detector,
                            masked_frame,
                            cfg.detection,
                            device=device,
                        )
                        ball = select_ball(
                            candidates,
                            candidate_filter=lambda det, fi=frame_index: (
                                _is_usable_anchor(
                                    det.xyxy_px,
                                    det.class_name,
                                    metadata.width,
                                    metadata.height,
                                    mask,
                                )
                                and (
                                    dedicated_ball_filter is None or dedicated_ball_filter(fi, det)
                                )
                            ),
                        )
                        if ball is not None:
                            tracks.append(_register(state, BALL_TRACK_ID, ball, frame_index, 1))
                    ball_frames += any(_is_ball(t.detection.class_name) for t in tracks)
                    counts.append(len(tracks))
                    total_observations += len(tracks)
                    writer.write(
                        annotate_frame(
                            frame,
                            tracks,
                            frame_index=frame_index,
                            tracker_name=tracker,
                            uncalibrated=frame_uncalibrated,
                        )
                    )
                    if progress_every and frame_index % progress_every == 0:
                        elapsed = time.perf_counter() - start
                        print(
                            f"[{frame_index}/{metadata.reported_frame_count}] {elapsed:.1f}s "
                            f"tracks={len(tracks)} unique={len(state.seen_counts)}",
                            file=sys.stderr,
                            flush=True,
                        )
        succeeded = True
    finally:
        writer.release()
        if succeeded:
            try:
                _apply_default_permissions(tmp_path)
                os.replace(tmp_path, out_path)
            except BaseException:
                tmp_path.unlink(missing_ok=True)
                raise
        else:
            tmp_path.unlink(missing_ok=True)

    track_stats = tuple(
        TrackStats(
            tid,
            _majority_class(state.classes[tid]),
            state.first_frame[tid],
            state.last_frame[tid],
            state.seen_counts[tid],
            tid in state.confirmed,
        )
        for tid in sorted(state.seen_counts)
    )
    summary = TrackingSummary(
        str(metadata.path),
        str(out_path),
        tracker,
        total_frames,
        metadata.fps,
        (metadata.width, metadata.height),
        frames_with_none_id,
        total_observations,
        float(statistics.median(counts)) if counts else 0.0,
        max(counts, default=0),
        sum(len(c) > 1 for c in state.classes.values()),
        time.perf_counter() - start,
        track_stats,
        ball_frames=ball_frames,
        ball_source="ball_model" if ball_detector is not None else "person_model",
        pitch_filter=active_pitch_filter.summary() if active_pitch_filter is not None else None,
        lifecycle=summarize_lifecycle(
            lifecycle_records,
            fps=metadata.fps,
            limit=cfg.tracking.lost_frames(metadata.fps),
            configured_seconds=(
                2.0
                if cfg.tracking.max_lost_seconds is None and cfg.tracking.max_lost_frames is None
                else cfg.tracking.max_lost_seconds
            ),
            configured_frames=cfg.tracking.max_lost_frames,
        ),
    )
    if summary_path is not None:
        _write_json_atomic(summary_path, summary.to_dict())
    return summary


def _parse_ignore_rect(raw: str) -> PixelRect:
    parts = [part.strip() for part in raw.split(",")]
    if len(parts) != 4:
        raise ValueError(f"Expected LEFT,TOP,RIGHT,BOTTOM for --ignore-rect, got {raw!r}")
    return PixelRect(*(int(part) for part in parts))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--video", required=True, type=Path)
    parser.add_argument("--output", type=Path, default=Path("output/tracked.mp4"))
    parser.add_argument("--config", type=Path)
    parser.add_argument("--model")
    parser.add_argument("--ball-model", help="Dedicated ball weights (overrides weights.ball)")
    parser.add_argument("--tracker", default=DEFAULT_TRACKER)
    parser.add_argument("--imgsz", type=int, default=1280)
    parser.add_argument("--conf", type=float)
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--ignore-rect", action="append", default=[], help="LEFT,TOP,RIGHT,BOTTOM")
    parser.add_argument(
        "--calibration",
        type=Path,
        help="Per-frame camera_calibration.json (TA-109) to discard off-field detections",
    )
    parser.add_argument(
        "--pitch-margin",
        type=float,
        help="Override pitch.margin_metres when --calibration is set",
    )
    parser.add_argument(
        "--ball-policy",
        choices=sorted(VALID_BALL_POLICIES),
        help="Ball handling when --calibration is set (default: ground_margin)",
    )
    parser.add_argument("--summary-json", type=Path)
    parser.add_argument("--progress-every", type=int, default=100)
    return parser


def main(
    argv: list[str] | None = None,
    *,
    detector_factory: Callable[[str], Any] = load_ultralytics_detector,
) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        config = load_config(args.config) if args.config else PipelineConfig()
    except ConfigError as error:
        parser.error(str(error))

    if not str(args.tracker).strip() or args.imgsz <= 0 or args.progress_every < 0:
        parser.error("Invalid --tracker, --imgsz, or --progress-every")
    if args.conf is not None and (not math.isfinite(args.conf) or not 0.0 <= args.conf <= 1.0):
        parser.error("--conf must be finite and in [0, 1]")
    if args.pitch_margin is not None:
        if args.calibration is None:
            parser.error("--pitch-margin requires --calibration")
        if not math.isfinite(args.pitch_margin) or args.pitch_margin < 0.0:
            parser.error("--pitch-margin must be finite and non-negative")
    if args.ball_policy is not None and args.calibration is None:
        parser.error("--ball-policy requires --calibration")
    ball_policy = args.ball_policy or BALL_POLICY_GROUND_MARGIN

    ball_weights = args.ball_model or config.weights.ball

    try:
        frame_mask = FrameMask(ignored=tuple(_parse_ignore_rect(raw) for raw in args.ignore_rect))
        metadata = inspect_video(args.video)
        frame_mask.validate(metadata.width, metadata.height)
        effective_conf = _effective_conf(config, args.conf)
        resolved_tracker = _find_tracker_source(args.tracker)
        _validate_io_paths(
            video_path=args.video,
            output_path=args.output,
            summary_json=args.summary_json,
            resolved_video_path=metadata.path,
            config_path=args.config,
            calibration_path=args.calibration,
            model_path=args.model,
            ball_model_path=args.ball_model,
            config=config,
            tracker=args.tracker,
            resolved_tracker_path=resolved_tracker,
        )
        _prepare_tracker_config(args.tracker, config, effective_conf, metadata.fps)
        calibration: CameraCalibration | None = None
        if args.calibration is not None:
            calibration = load_camera_calibration(args.calibration, video_path=metadata.path)
            PitchFilter(
                calibration,
                margin_metres=args.pitch_margin,
                pitch_config=config.pitch,
                ball_policy=ball_policy,
            ).validate_resolution(metadata.width, metadata.height)
        summary = track_video(
            args.video,
            args.output,
            detector=detector_factory(args.model or config.weights.person),
            config=config,
            tracker=args.tracker,
            imgsz=args.imgsz,
            conf=args.conf,
            device=args.device,
            frame_mask=frame_mask,
            progress_every=args.progress_every,
            summary_json=args.summary_json,
            config_path=args.config,
            model_path=args.model,
            ball_detector=detector_factory(ball_weights) if ball_weights else None,
            ball_model_path=ball_weights,
            calibration=calibration,
            calibration_path=args.calibration,
            pitch_margin_metres=args.pitch_margin,
            ball_policy=ball_policy,
        )
        print(summary.format())
    except (VideoInspectionError, ValueError, OSError, RuntimeError, ImportError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
