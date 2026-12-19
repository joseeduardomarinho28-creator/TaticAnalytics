"""Pitch-region coverage reporting for already processed CV pipeline clips (TA-188).

Reads confirmed detections from checkpoint batches (or ``FrameResult`` sequences),
runs ``apply_export_rules`` to obtain exported positions and per-observation
discard reasons, and aggregates player (and ball) coverage over a configurable
pitch grid.

Honesty about "no data":
- Uncalibrated frames (``not frame.calibration.is_reliable()``) have no pitch
  coordinates and are reported as ``no data`` (``None`` in Python/JSON), never
  as zero. They are excluded from per-calibrated-frame averages and break
  uncovered stretches rather than inflating them.
- A region with zero raw player detections and zero exported players across the
  entire clip is also reported as ``status: "no_data"`` with ``None`` player
  averages and stretches, rather than ``0.00`` or 100% uncovered. Ball counts
  are kept independent.
- Saved checkpoint batches do not store per-frame camera homographies or
  visible-pitch polygons. Therefore, on calibrated frames this module cannot
  distinguish a region outside the camera's field of view from a visible region
  where nobody was detected. That limitation is surfaced explicitly in the
  report.
- There is no ground truth of true player counts per region, so outputs report
  counts, shares, per-calibrated-frame averages, and stretches without exported
  players — never accuracy or recall.
"""

from __future__ import annotations

import itertools
import json
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from math import isfinite
from pathlib import Path
from typing import Literal

import numpy as np

from calibration import CalibrationResult
from config import ExportConfig
from export_rules import apply_export_rules
from exporter import DEFAULT_CLAMP_TOLERANCE_METRES, EntityObservation
from field_model import FIELD_LENGTH, FIELD_WIDTH
from models import FrameResult

NearSide = Literal["bottom", "top"]
SCHEMA_VERSION = "1.1"

_RELIABLE = CalibrationResult(np.eye(3), (), (0.0,) * 8, (True,) * 8, 1.0)
_UNRELIABLE = CalibrationResult(None, (), (), (), 0.0)

OUTSIDE_PITCH = "outside_pitch"


def _is_valid_positive_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 1


def _is_valid_positive_float(value: object) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and isfinite(value)
        and value > 0
    )


@dataclass(frozen=True, slots=True)
class PitchGrid:
    """Configurable rectangular grid over a football pitch in metres.

    In the CV/Java v1 contract (``field_model.py``), the origin ``(0, 0)`` is
    the top-left corner as seen by the main camera: ``x`` increases to the
    right along the pitch length (``0..pitch_length``) and ``y`` increases
    downward along the pitch width (``0..pitch_width``).

    With ``near_side="bottom"`` (default for a standard touchline camera),
    larger ``y`` values are closer to the camera (``near``) and smaller ``y``
    values are farther from the camera (``far``).
    """

    x_bins: int = 3
    y_bins: int = 2
    pitch_length: float = FIELD_LENGTH
    pitch_width: float = FIELD_WIDTH
    near_side: NearSide = "bottom"

    def __post_init__(self) -> None:
        if not _is_valid_positive_int(self.x_bins):
            raise ValueError("x_bins must be a positive integer")
        if not _is_valid_positive_int(self.y_bins):
            raise ValueError("y_bins must be a positive integer")
        if not _is_valid_positive_float(self.pitch_length):
            raise ValueError("pitch_length must be positive and finite")
        if not _is_valid_positive_float(self.pitch_width):
            raise ValueError("pitch_width must be positive and finite")
        if self.near_side not in ("bottom", "top"):
            raise ValueError("near_side must be 'bottom' or 'top'")

    @property
    def x_labels(self) -> tuple[str, ...]:
        if self.x_bins == 3:
            return ("left_third", "middle_third", "right_third")
        return tuple(f"x{i + 1}" for i in range(self.x_bins))

    @property
    def y_labels(self) -> tuple[str, ...]:
        if self.y_bins == 2:
            if self.near_side == "bottom":
                return ("far", "near")
            return ("near", "far")
        if self.near_side == "bottom":
            return tuple(f"y{i + 1}_far_to_near" for i in range(self.y_bins))
        return tuple(f"y{i + 1}_near_to_far" for i in range(self.y_bins))

    def region_names(self) -> tuple[str, ...]:
        """Ordered list of all grid region names (row-major: y then x)."""
        return tuple(
            f"{x_label}_{y_label}" for y_label in self.y_labels for x_label in self.x_labels
        )

    def region_bounds(self) -> dict[str, dict[str, list[float]]]:
        """Return exact ``{region: {"x": [x0, x1], "y": [y0, y1]}}`` in metres."""
        dx = self.pitch_length / self.x_bins
        dy = self.pitch_width / self.y_bins
        bounds: dict[str, dict[str, list[float]]] = {}
        for yi, y_label in enumerate(self.y_labels):
            y0 = yi * dy
            y1 = self.pitch_width if yi == self.y_bins - 1 else (yi + 1) * dy
            for xi, x_label in enumerate(self.x_labels):
                x0 = xi * dx
                x1 = self.pitch_length if xi == self.x_bins - 1 else (xi + 1) * dx
                bounds[f"{x_label}_{y_label}"] = {"x": [x0, x1], "y": [y0, y1]}
        return bounds

    def assign(self, x_metres: float, y_metres: float) -> str:
        """Assign a pitch coordinate to a region name, or ``OUTSIDE_PITCH``.

        Bins are half-open ``[start, end)`` except the last bin along each axis
        which is closed ``[start, end]`` so points on ``x == pitch_length`` or
        ``y == pitch_width`` belong to the last bin. Non-finite coordinates or
        points outside ``[0, pitch_length] x [0, pitch_width]`` return
        ``OUTSIDE_PITCH``.
        """
        if not (isfinite(x_metres) and isfinite(y_metres)):
            return OUTSIDE_PITCH
        if (
            x_metres < 0.0
            or x_metres > self.pitch_length
            or y_metres < 0.0
            or y_metres > self.pitch_width
        ):
            return OUTSIDE_PITCH

        xi = int(x_metres / (self.pitch_length / self.x_bins))
        if xi >= self.x_bins:
            xi = self.x_bins - 1
        yi = int(y_metres / (self.pitch_width / self.y_bins))
        if yi >= self.y_bins:
            yi = self.y_bins - 1
        return f"{self.x_labels[xi]}_{self.y_labels[yi]}"


@dataclass(frozen=True, slots=True)
class Stretch:
    """Contiguous frame range (inclusive) and its duration in seconds."""

    start_frame: int
    end_frame: int
    frame_count: int
    duration_seconds: float

    def to_dict(self) -> dict[str, int | float]:
        return {
            "start_frame": self.start_frame,
            "end_frame": self.end_frame,
            "frame_count": self.frame_count,
            "duration_seconds": round(self.duration_seconds, 3),
        }


def find_stretches(frame_indices: Sequence[int], fps: float) -> list[Stretch]:
    """Group sorted frame indices into contiguous stretches (gap > 1 splits)."""
    if not frame_indices:
        return []
    stretches: list[Stretch] = []
    start = frame_indices[0]
    prev = frame_indices[0]
    for fidx in frame_indices[1:]:
        if fidx == prev + 1:
            prev = fidx
            continue
        count = prev - start + 1
        stretches.append(
            Stretch(
                start_frame=start,
                end_frame=prev,
                frame_count=count,
                duration_seconds=count / fps,
            )
        )
        start = fidx
        prev = fidx
    count = prev - start + 1
    stretches.append(
        Stretch(
            start_frame=start,
            end_frame=prev,
            frame_count=count,
            duration_seconds=count / fps,
        )
    )
    return stretches


def find_missing_frame_gaps(sorted_frame_indices: Sequence[int], fps: float) -> list[Stretch]:
    """Find missing integer frame-index gaps between loaded frames (e.g. missing batches)."""
    if len(sorted_frame_indices) < 2:
        return []
    gaps: list[Stretch] = []
    for prev, curr in itertools.pairwise(sorted_frame_indices):
        if curr > prev + 1:
            start = prev + 1
            end = curr - 1
            count = end - start + 1
            gaps.append(
                Stretch(
                    start_frame=start,
                    end_frame=end,
                    frame_count=count,
                    duration_seconds=count / fps,
                )
            )
    return gaps


def ensure_within_root(path: Path, authorized_root: Path) -> Path:
    """Resolve ``path`` and reject symlinks/junctions escaping ``authorized_root``."""
    resolved_root = authorized_root.resolve(strict=True)
    resolved_path = path.resolve(strict=True)
    if not resolved_path.is_relative_to(resolved_root):
        raise ValueError(
            f"Path {path} resolves outside authorized input directory {authorized_root}"
        )
    return resolved_path


def _stabilized_person_types(frames: Sequence[FrameResult]) -> dict[int, str]:
    """Replicate ``export_rules._stable_types`` majority vote (tie -> player)."""
    votes: dict[int, Counter[str]] = defaultdict(Counter)
    for frame in frames:
        for ent in frame.entities:
            if ent.entity_type in ("player", "referee"):
                votes[ent.tracker_id][ent.entity_type] += 1
    stable: dict[int, str] = {}
    for tid, counts in votes.items():
        stable[tid] = "referee" if counts["referee"] > counts["player"] else "player"
    return stable


def load_batch_frames(
    batches_dir: Path,
    *,
    authorized_root: Path | None = None,
) -> tuple[list[FrameResult], dict[tuple[int, int], float]]:
    """Load confirmed observations from checkpoint ``batch_*.json`` files.

    Validates that every matched file resolves inside ``authorized_root`` (or
    ``batches_dir`` if omitted), rejects corrupt JSON/schema errors with the
    file path and reason, and rejects duplicate ``frame_index`` values.
    """
    root = authorized_root if authorized_root is not None else batches_dir
    resolved_batches_dir = ensure_within_root(batches_dir, root)
    batch_files = sorted(resolved_batches_dir.glob("batch_*.json"))
    if not batch_files:
        raise FileNotFoundError(f"No batch_*.json files found in {batches_dir}")

    records: list[tuple[Path, dict[str, object]]] = []
    seen_frames: dict[int, Path] = {}
    for path in batch_files:
        resolved = ensure_within_root(path, root)
        try:
            payload = json.loads(resolved.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError(f"Invalid batch file {path}: {exc}") from exc
        if not isinstance(payload, dict) or not isinstance(payload.get("frames"), list):
            raise ValueError(
                f"Invalid batch file {path}: expected top-level object with 'frames' list"
            )
        for rec in payload["frames"]:
            if not isinstance(rec, dict) or "frame_index" not in rec:
                raise ValueError(
                    f"Invalid batch file {path}: frame entry missing required 'frame_index'"
                )
            fidx_raw = rec["frame_index"]
            if isinstance(fidx_raw, bool) or not isinstance(fidx_raw, int):
                raise ValueError(
                    f"Invalid batch file {path}: 'frame_index' must be an integer, got {fidx_raw!r}"
                )
            if fidx_raw in seen_frames:
                raise ValueError(
                    f"Duplicate frame_index {fidx_raw} in {path} "
                    f"(already seen in {seen_frames[fidx_raw]})"
                )
            seen_frames[fidx_raw] = path
            records.append((path, rec))

    records.sort(key=lambda item: int(item[1]["frame_index"]))

    frames: list[FrameResult] = []
    confidence: dict[tuple[int, int], float] = {}
    for path, rec in records:
        fidx = int(rec["frame_index"])
        calibrated = bool(rec.get("calibrated", True))
        tracks = rec.get("tracks", [])
        if not isinstance(tracks, list):
            raise ValueError(f"Invalid batch file {path}: frame {fidx} 'tracks' must be a list")
        entities: list[EntityObservation] = []
        seen: set[tuple[str, int]] = set()
        for item in tracks:
            if not isinstance(item, dict):
                raise ValueError(
                    f"Invalid batch file {path}: frame {fidx} track entry must be an object"
                )
            if not item.get("confirmed", False):
                continue
            try:
                cname = item["class_name"]
                x_m = float(item["x_metres"])
                y_m = float(item["y_metres"])
                tid = 0 if cname == "ball" else int(item["track_id"])
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError(
                    f"Invalid batch file {path}: frame {fidx} malformed track entry ({exc})"
                ) from exc
            if cname == "ball":
                etype, team_id = "ball", None
            elif cname == "referee":
                etype, team_id = "referee", None
            else:
                etype, team_id = "player", 1
            key = ("ball", 0) if etype == "ball" else ("person", tid)
            if key in seen:
                continue
            seen.add(key)
            entities.append(
                EntityObservation(
                    tracker_id=tid,
                    entity_type=etype,
                    team_id=team_id,
                    x_metres=x_m,
                    y_metres=y_m,
                )
            )
            if etype == "player":
                confidence[(fidx, tid)] = float(item.get("confidence", 0.5))
        frames.append(
            FrameResult(
                frame_index=fidx,
                calibration=_RELIABLE if calibrated else _UNRELIABLE,
                entities=tuple(entities),
            )
        )
    return frames, confidence


def analyze_pitch_coverage(
    frames: Iterable[FrameResult],
    *,
    fps: float,
    grid: PitchGrid | None = None,
    player_confidence: Mapping[tuple[int, int], float] | None = None,
    clamp_tolerance_metres: float = DEFAULT_CLAMP_TOLERANCE_METRES,
    min_player_trail_frames: int | None = None,
    clip_name: str | None = None,
) -> dict[str, object]:
    """Compute per-region player and ball coverage, export drops, and uncovered stretches."""
    if not _is_valid_positive_float(fps):
        raise ValueError("fps must be a positive finite number")
    grid = grid or PitchGrid()
    min_trail = (
        ExportConfig().min_player_trail_frames
        if min_player_trail_frames is None
        else min_player_trail_frames
    )

    frame_list = sorted(frames, key=lambda f: f.frame_index)
    seen_indices: set[int] = set()
    for fr in frame_list:
        if fr.frame_index in seen_indices:
            raise ValueError(f"Duplicate frame_index {fr.frame_index} in input frames")
        seen_indices.add(fr.frame_index)

    total_frames = len(frame_list)
    all_frame_indices = [f.frame_index for f in frame_list]
    missing_gaps = find_missing_frame_gaps(all_frame_indices, fps)
    missing_frame_count = sum(g.frame_count for g in missing_gaps)

    # apply_export_rules requires consecutive 1..N frame indices; pad any missing
    # frame gaps with uncalibrated placeholder frames while keeping missing_frame_gaps
    # reported separately.
    if frame_list:
        by_index = {f.frame_index: f for f in frame_list}
        max_fidx = frame_list[-1].frame_index
        dense_frames = [
            by_index.get(
                fidx,
                FrameResult(frame_index=fidx, calibration=_UNRELIABLE, entities=()),
            )
            for fidx in range(1, max_fidx + 1)
        ]
    else:
        dense_frames = []

    exported_dense, export_report = apply_export_rules(
        dense_frames,
        frame_rate=fps,
        player_confidence=player_confidence,
        clamp_tolerance_metres=clamp_tolerance_metres,
        min_player_trail_frames=min_trail,
    )
    exported_by_index = {f.frame_index: f for f in exported_dense}
    exported_frames = [exported_by_index[f.frame_index] for f in frame_list]
    stable_types = _stabilized_person_types(frame_list)

    region_names = list(grid.region_names())

    calibrated_frame_indices: list[int] = []
    uncalibrated_frame_indices: list[int] = []

    det_player: Counter[str] = Counter()
    det_ball: Counter[str] = Counter()
    exp_player: Counter[str] = Counter()
    exp_ball: Counter[str] = Counter()
    drop_player_by_region: dict[str, Counter[str]] = defaultdict(Counter)
    drop_ball_by_region: dict[str, Counter[str]] = defaultdict(Counter)
    reclassified_from_player: Counter[str] = Counter()
    reclassified_to_player: Counter[str] = Counter()

    # Track per-calibrated-frame exported counts to find stretches without exported players.
    region_exported_frames: dict[str, set[int]] = {r: set() for r in region_names}

    for raw_frame, exp_frame in zip(frame_list, exported_frames, strict=True):
        fidx = raw_frame.frame_index
        if not raw_frame.calibration.is_reliable():
            uncalibrated_frame_indices.append(fidx)
            continue
        calibrated_frame_indices.append(fidx)

        # Map original tracker_id -> region for attributing discards.
        raw_player_region: dict[int, str] = {}
        raw_ball_region: str | None = None

        for ent in raw_frame.entities:
            region = grid.assign(ent.x_metres, ent.y_metres)
            if ent.entity_type == "player":
                det_player[region] += 1
                raw_player_region[ent.tracker_id] = region
                if stable_types.get(ent.tracker_id) == "referee":
                    reclassified_from_player[region] += 1
            elif ent.entity_type == "ball":
                det_ball[region] += 1
                raw_ball_region = region
            elif ent.entity_type == "referee":
                raw_player_region.setdefault(ent.tracker_id, region)
                if stable_types.get(ent.tracker_id) == "player":
                    reclassified_to_player[region] += 1

        for ent in exp_frame.entities:
            region = grid.assign(ent.x_metres, ent.y_metres)
            if ent.entity_type == "player":
                exp_player[region] += 1
                if region in region_exported_frames:
                    region_exported_frames[region].add(fidx)
            elif ent.entity_type == "ball":
                exp_ball[region] += 1

        for disc in exp_frame.discarded:
            if disc.entity_type == "player":
                region = raw_player_region.get(disc.track_id, OUTSIDE_PITCH)
                drop_player_by_region[region][disc.reason] += 1
            elif disc.entity_type == "ball":
                region = raw_ball_region if raw_ball_region is not None else OUTSIDE_PITCH
                drop_ball_by_region[region][disc.reason] += 1

    calibrated_count = len(calibrated_frame_indices)
    uncalibrated_count = len(uncalibrated_frame_indices)
    has_data = calibrated_count > 0

    total_det_players_in_pitch = sum(det_player[r] for r in region_names)
    total_exp_players_in_pitch = sum(exp_player[r] for r in region_names)
    total_det_players = sum(det_player.values())
    total_exp_players = sum(exp_player.values())
    total_det_ball = sum(det_ball.values())
    total_exp_ball = sum(exp_ball.values())

    regions_out: dict[str, dict[str, object]] = {}
    for region in region_names:
        if not has_data:
            regions_out[region] = {
                "status": "no_data",
                "players": {
                    "detections": None,
                    "detection_share": None,
                    "detections_per_calibrated_frame": None,
                    "reclassified_from_player": None,
                    "reclassified_to_player": None,
                    "exported": None,
                    "exported_share": None,
                    "exported_per_calibrated_frame": None,
                    "dropped_total": None,
                    "dropped_by_reason": None,
                },
                "ball": {
                    "detections": None,
                    "exported": None,
                    "dropped_total": None,
                    "dropped_by_reason": None,
                },
                "uncovered_player_frames": None,
                "uncovered_player_frame_share": None,
                "uncovered_stretches": None,
                "longest_uncovered_stretch_frames": None,
                "longest_uncovered_stretch_seconds": None,
            }
            continue

        b_drops = dict(sorted(drop_ball_by_region[region].items()))
        ball_block = {
            "detections": det_ball[region],
            "exported": exp_ball[region],
            "dropped_total": sum(b_drops.values()),
            "dropped_by_reason": b_drops,
        }

        p_det = det_player[region]
        p_exp = exp_player[region]
        p_reclass_in = reclassified_to_player[region]
        p_drops = dict(sorted(drop_player_by_region[region].items()))
        p_dropped_total = sum(p_drops.values())
        if p_det == 0 and p_exp == 0 and p_reclass_in == 0 and p_dropped_total == 0:
            regions_out[region] = {
                "status": "no_data",
                "players": {
                    "detections": None,
                    "detection_share": None,
                    "detections_per_calibrated_frame": None,
                    "reclassified_from_player": None,
                    "reclassified_to_player": None,
                    "exported": None,
                    "exported_share": None,
                    "exported_per_calibrated_frame": None,
                    "dropped_total": None,
                    "dropped_by_reason": None,
                },
                "ball": ball_block,
                "uncovered_player_frames": None,
                "uncovered_player_frame_share": None,
                "uncovered_stretches": None,
                "longest_uncovered_stretch_frames": None,
                "longest_uncovered_stretch_seconds": None,
            }
            continue

        covered_set = region_exported_frames[region]
        uncovered_indices = [f for f in calibrated_frame_indices if f not in covered_set]
        stretches = find_stretches(uncovered_indices, fps)
        longest_frames = max((s.frame_count for s in stretches), default=0)
        longest_secs = round(longest_frames / fps, 3)

        regions_out[region] = {
            "status": "calibrated_data",
            "players": {
                "detections": p_det,
                "detection_share": (
                    round(p_det / total_det_players_in_pitch, 4)
                    if total_det_players_in_pitch > 0
                    else None
                ),
                "detections_per_calibrated_frame": round(p_det / calibrated_count, 3),
                "reclassified_from_player": reclassified_from_player[region],
                "reclassified_to_player": p_reclass_in,
                "exported": p_exp,
                "exported_share": (
                    round(p_exp / total_exp_players_in_pitch, 4)
                    if total_exp_players_in_pitch > 0
                    else None
                ),
                "exported_per_calibrated_frame": round(p_exp / calibrated_count, 3),
                "dropped_total": p_dropped_total,
                "dropped_by_reason": p_drops,
            },
            "ball": ball_block,
            "uncovered_player_frames": len(uncovered_indices),
            "uncovered_player_frame_share": round(len(uncovered_indices) / calibrated_count, 4),
            "uncovered_stretches": [s.to_dict() for s in stretches],
            "longest_uncovered_stretch_frames": longest_frames,
            "longest_uncovered_stretch_seconds": longest_secs,
        }

    outside_out: dict[str, object]
    if not has_data:
        outside_out = {
            "status": "no_data",
            "players": {
                "detections": None,
                "reclassified_from_player": None,
                "reclassified_to_player": None,
                "exported": None,
                "dropped_total": None,
                "dropped_by_reason": None,
            },
            "ball": {
                "detections": None,
                "exported": None,
                "dropped_total": None,
                "dropped_by_reason": None,
            },
        }
    else:
        outside_out = {
            "status": "calibrated_data",
            "players": {
                "detections": det_player[OUTSIDE_PITCH],
                "reclassified_from_player": reclassified_from_player[OUTSIDE_PITCH],
                "reclassified_to_player": reclassified_to_player[OUTSIDE_PITCH],
                "exported": exp_player[OUTSIDE_PITCH],
                "dropped_total": sum(drop_player_by_region[OUTSIDE_PITCH].values()),
                "dropped_by_reason": dict(sorted(drop_player_by_region[OUTSIDE_PITCH].items())),
            },
            "ball": {
                "detections": det_ball[OUTSIDE_PITCH],
                "exported": exp_ball[OUTSIDE_PITCH],
                "dropped_total": sum(drop_ball_by_region[OUTSIDE_PITCH].values()),
                "dropped_by_reason": dict(sorted(drop_ball_by_region[OUTSIDE_PITCH].items())),
            },
        }

    no_data_stretches = find_stretches(uncalibrated_frame_indices, fps)

    return {
        "schema_version": SCHEMA_VERSION,
        "clip": clip_name,
        "fps": fps,
        "frames": {
            "total": total_frames,
            "calibrated": calibrated_count,
            "uncalibrated_no_data": uncalibrated_count,
            "calibrated_share": (
                round(calibrated_count / total_frames, 4) if total_frames > 0 else None
            ),
            "no_data_stretches": [s.to_dict() for s in no_data_stretches],
            "missing_frame_count": missing_frame_count,
            "missing_frame_gaps": [g.to_dict() for g in missing_gaps],
        },
        "grid": {
            "x_bins": grid.x_bins,
            "y_bins": grid.y_bins,
            "pitch_length": grid.pitch_length,
            "pitch_width": grid.pitch_width,
            "near_side": grid.near_side,
            "near_far_definition": (
                "CV/Java v1 contract: y=0 is top of main camera image (far touchline), "
                f"y={grid.pitch_width} is bottom (near touchline). near_side='{grid.near_side}'. "
                "Depends on the clip's calibration orientation."
            ),
            "region_bounds_metres": grid.region_bounds(),
        },
        "data_honesty": {
            "has_ground_truth": False,
            "visibility_distinguishable": False,
            "no_data_semantics": (
                "Uncalibrated frames have no pitch coordinates and are reported as "
                "null / 'no data', never as zero. Regions with zero raw and zero "
                "exported player records across the entire clip are also reported "
                "as status='no_data' (null player metrics), never as 0.00. On "
                "calibrated frames, saved checkpoint batches do not store per-frame "
                "camera homographies or visible-pitch polygons, so a calibrated frame "
                "without an exported player in a region may be outside the camera "
                "view, empty of players, missed by the detector, or filtered out."
            ),
            "class_reconciliation": (
                "detections count the original track class; exported and dropped "
                "count the stabilised class after apply_export_rules majority voting. "
                "Balance per region: detections - reclassified_from_player + "
                "reclassified_to_player == exported + dropped_total."
            ),
        },
        "totals": {
            "players_detected": total_det_players if has_data else None,
            "players_detected_in_pitch": total_det_players_in_pitch if has_data else None,
            "players_detected_outside_pitch": det_player[OUTSIDE_PITCH] if has_data else None,
            "players_exported": total_exp_players if has_data else None,
            "players_exported_in_pitch": total_exp_players_in_pitch if has_data else None,
            "players_exported_outside_pitch": exp_player[OUTSIDE_PITCH] if has_data else None,
            "ball_detected": total_det_ball if has_data else None,
            "ball_exported": total_exp_ball if has_data else None,
            "export_omitted_summary": {
                reason: dict(counts) for reason, counts in export_report.omitted.items()
            }
            if has_data
            else None,
        },
        "regions": regions_out,
        "outside_pitch": outside_out,
    }


def _fmt_num(value: int | float | None, fmt: str = "") -> str:
    if value is None:
        return "no data"
    if fmt:
        return format(value, fmt)
    return str(value)


def _fmt_pct(value: float | None) -> str:
    if value is None:
        return "no data"
    return f"{value * 100:.1f}%"


def render_markdown(report: Mapping[str, object]) -> str:
    """Render a short human-readable Markdown summary from a coverage report."""
    clip = report.get("clip") or "unnamed clip"
    fps = report["fps"]
    frames = report["frames"]
    grid = report["grid"]
    totals = report["totals"]
    regions = report["regions"]
    outside = report["outside_pitch"]

    lines: list[str] = [
        f"# Pitch Region Coverage — {clip}",
        "",
        "## Clip summary",
        "",
        f"- **Frames:** {frames['total']} loaded | "
        f"{frames['calibrated']} calibrated ({_fmt_pct(frames['calibrated_share'])}) | "
        f"{frames['uncalibrated_no_data']} uncalibrated (`no data`)",
        f"- **FPS:** {fps:.3f}",
        f"- **Grid:** {grid['x_bins']} (x) x {grid['y_bins']} (y) on "
        f"{grid['pitch_length']} x {grid['pitch_width']} m (`near_side={grid['near_side']}`)",
        f"- **Players (calibrated frames):** "
        f"{_fmt_num(totals['players_detected'])} detected "
        f"({_fmt_num(totals['players_detected_in_pitch'])} in pitch, "
        f"{_fmt_num(totals['players_detected_outside_pitch'])} outside pitch), "
        f"{_fmt_num(totals['players_exported'])} exported",
        f"- **Ball (calibrated frames):** "
        f"{_fmt_num(totals['ball_detected'])} detected, "
        f"{_fmt_num(totals['ball_exported'])} exported",
    ]
    if frames.get("missing_frame_count", 0) > 0:
        lines.append(
            f"- **Missing frame gaps (e.g. missing batches):** "
            f"{frames['missing_frame_count']} frames across "
            f"{len(frames['missing_frame_gaps'])} gap(s)"
        )

    lines.extend(
        [
            "",
            "## Player coverage by region",
            "",
            "| Region | Detections | Det/cal. frame | Exported | Exp/cal. frame "
            "| Share (in-pitch exp) | Reclass (-/+) | Dropped "
            "| Calibrated frames without exported player "
            "| Longest stretch without exported player |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )

    for region_name, data in regions.items():
        if data["status"] == "no_data":
            label = "no data" if frames["calibrated"] == 0 else "no data (no player recorded)"
            lines.append(
                f"| `{region_name}` | {label} | no data | no data | no data "
                "| no data | no data | no data | no data | no data |"
            )
            continue
        p = data["players"]
        longest = (
            f"{data['longest_uncovered_stretch_frames']} f "
            f"({data['longest_uncovered_stretch_seconds']:.2f} s)"
        )
        uncovered = (
            f"{data['uncovered_player_frames']} ({_fmt_pct(data['uncovered_player_frame_share'])})"
        )
        reclass = f"-{p['reclassified_from_player']}/+{p['reclassified_to_player']}"
        lines.append(
            f"| `{region_name}` | {p['detections']} | {p['detections_per_calibrated_frame']:.2f} | "
            f"{p['exported']} | {p['exported_per_calibrated_frame']:.2f} | "
            f"{_fmt_pct(p['exported_share'])} | {reclass} | {p['dropped_total']} | "
            f"{uncovered} | {longest} |"
        )

    lines.extend(
        [
            "",
            "## Export drops by region (players)",
            "",
        ]
    )
    if frames["calibrated"] == 0:
        lines.append("- `no data` (no calibrated frames in clip).")
    else:
        any_drops = False
        for region_name, data in regions.items():
            if data["status"] == "no_data":
                continue
            reasons = data["players"]["dropped_by_reason"]
            if reasons:
                any_drops = True
                detail = ", ".join(f"`{k}`: {v}" for k, v in reasons.items())
                lines.append(f"- `{region_name}`: {detail}")
        out_reasons = outside["players"]["dropped_by_reason"]
        if out_reasons:
            any_drops = True
            detail = ", ".join(f"`{k}`: {v}" for k, v in out_reasons.items())
            lines.append(f"- `{OUTSIDE_PITCH}`: {detail}")
        if not any_drops:
            lines.append("- None.")

    lines.extend(
        [
            "",
            "## Ball coverage by region",
            "",
            "| Region | Detections | Exported | Dropped |",
            "|---|---:|---:|---:|",
        ]
    )
    for region_name, data in regions.items():
        if frames["calibrated"] == 0:
            lines.append(f"| `{region_name}` | no data | no data | no data |")
        else:
            b = data["ball"]
            lines.append(
                f"| `{region_name}` | {b['detections']} | {b['exported']} | {b['dropped_total']} |"
            )

    if frames["uncalibrated_no_data"] > 0:
        no_data_stretches = frames["no_data_stretches"]
        longest_nd = max((s["frame_count"] for s in no_data_stretches), default=0)
        lines.extend(
            [
                "",
                "## Uncalibrated (`no data`) stretches",
                "",
                f"- {len(no_data_stretches)} stretch(es), "
                f"{frames['uncalibrated_no_data']} frames total, "
                f"longest: {longest_nd} frames ({longest_nd / fps:.2f} s).",
            ]
        )

    lines.extend(
        [
            "",
            "## Caveats",
            "",
            "- **No ground truth:** numbers are counts, in-pitch shares, and per-calibrated-frame "
            "averages, not accuracy or recall.",
            "- **No-data vs zero:** uncalibrated frames and regions with zero player "
            "records across the entire clip are reported as `no data` (`null`), never "
            "`0.00`. On calibrated frames, saved batches do not store camera visibility "
            "polygons, so a calibrated frame without an exported player in a region has "
            "unknown visibility (it may be outside the camera view, empty, missed by "
            "the detector, or filtered out).",
            "- **Class reconciliation:** detections use the original class; exported and dropped "
            "use the stabilised class after `apply_export_rules` majority voting "
            "(`detections - reclass_from_player + reclass_to_player == exported + dropped`).",
            "- **Denominators:** regional shares exclude `outside_pitch`; per-frame averages "
            "divide by all calibrated frames in the clip.",
            f"- **Near/far orientation:** `{grid['near_side']}` is treated as near side; "
            "this depends on the clip's calibration.",
        ]
    )
    return "\n".join(lines) + "\n"
