"""Identity metrics for tracking: HOTA, IDF1, ID switches, fragmentation, ID transfers (TA-151).

The formulas follow the TrackEval reference implementation (MIT license,
https://github.com/JonathonLuiten/TrackEval, ``metrics/hota.py``, ``identity.py`` and
``clear.py``; evaluated version: 1.3.0 for the validation runs of TA-151), which implements:

- HOTA: Luiten et al., "HOTA: A Higher Order Metric for Evaluating Multi-Object Tracking",
  IJCV 129, 2021 (arXiv 2009.07736).
- Identity metrics (IDF1, IDP, IDR): Ristani et al., "Performance Measures and a Data Set for
  Multi-Target, Multi-Camera Tracking", ECCV 2016 workshops (arXiv 1609.01775).
- CLEAR MOT (MOTA, MOTP, IDSW): Bernardin and Stiefelhagen, "Evaluating Multiple Object
  Tracking Performance: The CLEAR MOT Metrics", EURASIP JIVP 2008; fragmentation as in the
  MOTChallenge benchmark (Dendorfer et al., IJCV 2021).

Only numpy is needed. The module does not touch the tracker: it reads a ground truth (see
``docs/guides/identity-evaluation.md``) and a ``tracking.json`` v1 (or any mapping
``frame_id -> entities``) and reports the metrics.

Positions are in metres on the pitch. The similarity between a ground-truth and a predicted
entity is ``max(0, 1 - d / max_distance_m)`` (boxes are also supported with
``similarity="iou"``). This is a linear kernel, not the Gaussian kernel of GS-HOTA. HOTA
averages over similarity thresholds from 0.05 to 0.95; IDF1, IDSW and the other counts use one
threshold, ``id_similarity`` (0.5 by default, i.e. half of ``max_distance_m``). ``MOTP`` is the
mean similarity of the matched pairs (dimensionless, 1 is perfect), not a distance.

Not in TrackEval, added here because IDSW does not count a predicted ID that moves to a
different person: ``id_transfers`` (events), ``false_merge_ids`` (predicted IDs that
covered two or more ground-truth identities) and ``extra_ids`` (ground-truth identities
that were followed by more than one predicted ID).

Results do not depend on the order of the entities in a frame: ties are broken by the sorted
text of the identities (see ``docs/guides/identity-evaluation.md``).
"""

from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import math
import sys
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from itertools import pairwise
from pathlib import Path
from typing import Any

import numpy as np

from chance_baseline import (
    DEFAULT_BASELINE_SEED,
    DEFAULT_BASELINE_TRIALS,
    build_position_baseline_report,
    position_hit_chance_trials,
)

GT_FORMAT = "tatic-identity-gt"
GT_VERSION = 1
DEFAULT_ENTITY_TYPES = ("player", "referee")
DEFAULT_STRATUM = "unspecified"
ENTITY_STATES = ("visible", "occluded")
HOTA_ALPHAS = np.arange(0.05, 0.99, 0.05)
_EPS = float(np.finfo(float).eps)
_BIG = 1e10
MAX_REPORTED_MERGES = 50
DEFAULT_MAX_DISTANCE_M = 5.0
DEFAULT_ID_SIMILARITY = 0.5
DEFAULT_MIN_FRAMES = 5
UNMATCHED_RULE = {
    "rule": "ignore-unmatched-1",
    "max_distance_m": DEFAULT_MAX_DISTANCE_M,
    "id_similarity": DEFAULT_ID_SIMILARITY,  # with the distance above, a pair is within 2.5 m
    "entity_types": list(DEFAULT_ENTITY_TYPES),
}
MIN_MAX_DISTANCE_M = 1e-3  # smaller radii are out of scope (sub-millimetre tolerance)
MIN_ID_SIMILARITY = 1e-6  # smaller values are out of scope (they are below the epsilon slack)
INDEPENDENT, CONDITIONED, UNDECLARED = "independent", "conditioned", "undeclared"
# The only exclusion rule for predictions, written in the ground truth before any candidate runs.
EXCLUSION_REASONS = ("calibration", "people", "unfinished")
MAX_SAMPLE_STEP = 1000


class IdentityMetricsError(ValueError):
    """Invalid ground truth, tracking or configuration."""


def _number(value: Any, where: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        raise IdentityMetricsError(f"{where} must be a finite number")
    return float(value)


def _frame_number(value: Any, where: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise IdentityMetricsError(f"{where} must be an integer of 1 or more")
    return value


def _box(value: Any, where: str) -> tuple[float, float, float, float] | None:
    if value is None:
        return None
    if not isinstance(value, list | tuple) or len(value) != 4:
        raise IdentityMetricsError(f"{where} must be [x1, y1, x2, y2]")
    x1, y1, x2, y2 = (_number(item, where) for item in value)
    if x2 <= x1 or y2 <= y1:
        raise IdentityMetricsError(f"{where} must have x2 > x1 and y2 > y1")
    return (x1, y1, x2, y2)


def _identity_text(value: Any, where: str, kinds: dict[str, type] | None = None) -> str:
    """An ID is a non-empty string or an integer. ``1`` and ``"1"`` must not both occur."""
    if isinstance(value, bool) or not isinstance(value, str | int):
        raise IdentityMetricsError(f"{where} must be a non-empty string or an integer")
    text = str(value)
    if not text:
        raise IdentityMetricsError(f"{where} must not be empty")
    if kinds is not None:
        known = kinds.setdefault(text, type(value))
        if known is not type(value):
            raise IdentityMetricsError(
                f"{where}: {value!r} collides with the {known.__name__} form of the same ID"
            )
    return text


@dataclass(frozen=True, slots=True)
class Point:
    """One entity in one frame: an ID, a pitch position in metres and optionally a box.

    ``state`` is ``"visible"`` or ``"occluded"``. An occluded ground-truth entity is not scored
    (it is not a missed detection) and a prediction that matches it is ignored, not a false
    positive. ``x`` and ``y`` may be NaN only when a box is given (box-only, ``iou`` mode).
    """

    identity: str
    x: float
    y: float
    box: tuple[float, float, float, float] | None = None
    state: str = "visible"

    def __post_init__(self) -> None:
        if not isinstance(self.identity, str) or not self.identity:
            raise IdentityMetricsError("identity must be a non-empty string")
        if self.state not in ENTITY_STATES:
            raise IdentityMetricsError(f"state must be one of {ENTITY_STATES}")
        for name, value in (("x", self.x), ("y", self.y)):
            if isinstance(value, bool) or not isinstance(value, int | float):
                raise IdentityMetricsError(f"{name} must be a number")
        finite = math.isfinite(self.x) and math.isfinite(self.y)
        box_only = math.isnan(self.x) and math.isnan(self.y) and self.box is not None
        if not (finite or box_only):
            raise IdentityMetricsError("x and y must be finite (NaN only with a box)")
        if self.box is not None:
            _box(self.box, "box")


@dataclass(frozen=True, slots=True)
class Segment:
    """An annotated stretch: every ``step``-th frame from ``start_frame`` is annotated."""

    segment_id: str
    start_frame: int
    end_frame: int
    frames: dict[int, list[Point]]
    stratum: str = DEFAULT_STRATUM
    step: int = 1

    @property
    def frame_ids(self) -> range:
        return range(self.start_frame, self.end_frame + 1, self.step)


@dataclass(frozen=True, slots=True)
class GroundTruth:
    segments: list[Segment]
    clip: dict[str, Any] = field(default_factory=dict)
    evaluation: dict[str, Any] = field(default_factory=lambda: {"mode": UNDECLARED})

    @property
    def condition(self) -> str:
        """What a result against this ground truth covers. It goes with every number."""
        mode = self.evaluation["mode"]
        if mode == CONDITIONED:
            return (
                "CONDITIONED on the observations of the marked tracker: people it never saw are "
                "unknown and unmatched predictions are ignored. HOTA, IDF1, MOTA and detection "
                "numbers are not general quality"
            )
        if mode == INDEPENDENT:
            text = "INDEPENDENT marking, declared as made without seeing tracker output"
            if (step := self.evaluation["sample_step"]) > 1:
                text += (
                    f"; 1 of every {step} frames is annotated and scored, and changes undone "
                    "between two samples are not seen"
                )
            return text
        return "UNDECLARED: the ground truth does not say whether it was marked over tracker output"


@dataclass(frozen=True, slots=True)
class MetricsConfig:
    max_distance_m: float = DEFAULT_MAX_DISTANCE_M
    id_similarity: float = DEFAULT_ID_SIMILARITY
    min_frames: int = DEFAULT_MIN_FRAMES
    similarity: str = "distance"

    def __post_init__(self) -> None:
        if not (math.isfinite(self.max_distance_m) and self.max_distance_m >= MIN_MAX_DISTANCE_M):
            raise IdentityMetricsError(f"max_distance_m must be a number >= {MIN_MAX_DISTANCE_M}")
        if not MIN_ID_SIMILARITY <= self.id_similarity <= 1:
            raise IdentityMetricsError(f"id_similarity must be in [{MIN_ID_SIMILARITY}, 1]")
        if isinstance(self.min_frames, bool) or not isinstance(self.min_frames, int):
            raise IdentityMetricsError("min_frames must be an integer")
        if self.min_frames < 1:
            raise IdentityMetricsError("min_frames must be at least 1")
        if self.similarity not in ("distance", "iou"):
            raise IdentityMetricsError("similarity must be 'distance' or 'iou'")

    @property
    def id_distance_m(self) -> float:
        """Distance that corresponds to ``id_similarity`` (distance similarity only)."""
        return self.max_distance_m * (1.0 - self.id_similarity)


# ---------------------------------------------------------------------------
# Assignment (rectangular Hungarian algorithm, minimisation)
# ---------------------------------------------------------------------------


def linear_sum_assignment(cost: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Minimum-cost assignment for a rectangular matrix; returns sorted rows and their columns.

    Shortest augmenting path version of the Hungarian algorithm, O(n^2 m). It replaces
    ``scipy.optimize.linear_sum_assignment`` so the module only needs numpy.
    """
    cost = np.asarray(cost, dtype=float)
    if cost.ndim != 2:
        raise ValueError("cost must be a 2-D matrix")
    if not np.all(np.isfinite(cost)):
        raise ValueError("cost must be finite")
    n, m = cost.shape
    empty = np.zeros(0, dtype=int)
    if n == 0 or m == 0:
        return empty, empty
    transposed = n > m
    if transposed:
        cost = cost.T
        n, m = m, n
    u = np.zeros(n + 1)
    v = np.zeros(m + 1)
    owner = np.zeros(m + 1, dtype=int)  # owner[j] = 1-based row assigned to column j
    way = np.zeros(m + 1, dtype=int)
    for i in range(1, n + 1):
        owner[0] = i
        j0 = 0
        minv = np.full(m + 1, np.inf)
        used = np.zeros(m + 1, dtype=bool)
        while True:
            used[j0] = True
            i0 = owner[j0]
            cur = cost[i0 - 1] - u[i0] - v[1:]
            free = ~used[1:]
            improve = free & (cur < minv[1:])
            minv[1:][improve] = cur[improve]
            way[1:][improve] = j0
            candidates = np.where(free, minv[1:], np.inf)
            j1 = int(np.argmin(candidates)) + 1
            delta = candidates[j1 - 1]
            u[owner[used]] += delta
            v[used] -= delta
            minv[~used] -= delta
            j0 = j1
            if owner[j0] == 0:
                break
        while j0:
            j1 = way[j0]
            owner[j0] = owner[j1]
            j0 = j1
    cols = np.flatnonzero(owner[1:]) + 1
    rows = owner[cols] - 1
    cols = cols - 1
    if transposed:
        rows, cols = cols, rows
    order = np.argsort(rows, kind="stable")
    return rows[order], cols[order]


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------


def _mapping(value: Any, where: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise IdentityMetricsError(f"{where} must be an object")
    return value


def _list(value: Any, where: str) -> list[Any]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise IdentityMetricsError(f"{where} must be a list")
    return value


def _position(entity: Mapping[str, Any], box: Any, where: str) -> tuple[float, float]:
    has_xy = "x" in entity and "y" in entity
    if not has_xy and box is None:
        raise IdentityMetricsError(f"{where} needs x and y (metres) or a box")
    if not has_xy:
        return math.nan, math.nan
    return _number(entity["x"], f"{where}.x"), _number(entity["y"], f"{where}.y")


def _parse_exclusion(raw: Any, where: str) -> dict[str, Any]:
    raw = _mapping(raw, where)
    start = _frame_number(raw.get("start_frame"), f"{where}.start_frame")
    end = _frame_number(raw.get("end_frame"), f"{where}.end_frame")
    reason, bad = raw.get("reason"), raw.get("first_bad_frame")
    if reason not in EXCLUSION_REASONS:
        raise IdentityMetricsError(f"{where}.reason must be one of {EXCLUSION_REASONS}")
    stratum = raw.get("stratum")
    if not isinstance(stratum, str) or not stratum:
        raise IdentityMetricsError(f"{where}.stratum must be a non-empty string")
    if end < start:
        raise IdentityMetricsError(f"{where}: end_frame is before start_frame")
    if (bad is None) != (reason == "unfinished"):
        raise IdentityMetricsError(f"{where}.first_bad_frame does not fit the reason")
    if bad is not None and not start <= _frame_number(bad, f"{where}.first_bad_frame") <= end:
        raise IdentityMetricsError(f"{where}.first_bad_frame is outside the window")
    return {
        "start_frame": start,
        "end_frame": end,
        "stratum": stratum,
        "reason": reason,
        "first_bad_frame": bad,
    }


def _parse_evaluation(payload: Mapping[str, Any]) -> dict[str, Any]:
    """What the file declares about how it was marked. Nothing is guessed for a missing mode."""
    if "evaluation" not in payload:
        clip = payload.get("clip")
        if isinstance(clip, Mapping) and "tracking_sha256" in clip:
            raise IdentityMetricsError(
                "this ground truth was marked over a tracking but does not declare its "
                "condition; open the session in the annotation tool and export it again"
            )
        return {"mode": UNDECLARED}
    raw = _mapping(payload["evaluation"], "evaluation")
    mode = raw.get("mode")
    if mode not in (INDEPENDENT, CONDITIONED):
        raise IdentityMetricsError(f"evaluation.mode must be {INDEPENDENT!r} or {CONDITIONED!r}")
    result: dict[str, Any] = {"mode": mode}
    if mode == INDEPENDENT:
        known = {"mode", "sample_step", "excluded_windows"}
        step = _frame_number(raw.get("sample_step"), "evaluation.sample_step")
        if step > MAX_SAMPLE_STEP:
            raise IdentityMetricsError(f"evaluation.sample_step must be up to {MAX_SAMPLE_STEP}")
        result["sample_step"] = step
    else:
        known = {"mode", "predictions", "excluded_windows"}
        rule = dict(_mapping(raw.get("predictions"), "evaluation.predictions"))
        if rule != UNMATCHED_RULE:  # the file declares the rule, it does not choose it
            raise IdentityMetricsError(f"evaluation.predictions must be {UNMATCHED_RULE}")
        result["predictions"] = rule
    if unknown := raw.keys() - known:
        raise IdentityMetricsError(f"evaluation has unknown fields: {sorted(unknown)}")
    windows = raw.get("excluded_windows")
    if not isinstance(windows, list):
        raise IdentityMetricsError("evaluation.excluded_windows must be a list")
    result["excluded_windows"] = [
        _parse_exclusion(item, f"evaluation.excluded_windows[{i}]")
        for i, item in enumerate(windows)
    ]
    return result


def parse_ground_truth(payload: Mapping[str, Any]) -> GroundTruth:
    """Validate a ground-truth document (format in ``docs/guides/identity-evaluation.md``).

    Coverage is explicit: a segment annotates every frame from ``start_frame`` to ``end_frame``,
    so ``frames`` must list each of them (an empty ``entities`` list means nobody is on the
    pitch). An independent marking may declare ``evaluation.sample_step``: then ``frames`` lists
    exactly the frames ``start_frame + k * sample_step``, and only they are scored.
    Frames outside the segments are not evaluated. Segments must not overlap.
    """
    payload = _mapping(payload, "ground truth")
    if payload.get("format") != GT_FORMAT:
        raise IdentityMetricsError(f"format must be {GT_FORMAT!r}")
    if payload.get("version") != GT_VERSION:
        raise IdentityMetricsError(f"version must be {GT_VERSION}")
    evaluation = _parse_evaluation(payload)
    step = evaluation.get("sample_step", 1)
    raw_segments = payload.get("segments")
    if not isinstance(raw_segments, list) or not raw_segments:
        raise IdentityMetricsError("segments must be a non-empty list")
    segments: list[Segment] = []
    seen_names: set[str] = set()
    kinds: dict[str, type] = {}
    for index, raw in enumerate(raw_segments):
        where = f"segments[{index}]"
        raw = _mapping(raw, where)
        name = raw.get("segment_id")
        if not isinstance(name, str) or not name or name in seen_names:
            raise IdentityMetricsError(f"{where}.segment_id must be a unique non-empty string")
        seen_names.add(name)
        start = _frame_number(raw.get("start_frame"), f"{where}.start_frame")
        end = _frame_number(raw.get("end_frame"), f"{where}.end_frame")
        if end < start:
            raise IdentityMetricsError(f"{where}: end_frame is before start_frame")
        stratum = raw.get("stratum", DEFAULT_STRATUM)
        if not isinstance(stratum, str) or not stratum:
            raise IdentityMetricsError(f"{where}.stratum must be a non-empty string")
        frames: dict[int, list[Point]] = {}
        for k, frame in enumerate(_list(raw.get("frames"), f"{where}.frames")):
            fwhere = f"{where}.frames[{k}]"
            frame = _mapping(frame, fwhere)
            frame_id = _frame_number(frame.get("frame_id"), f"{fwhere}.frame_id")
            if not start <= frame_id <= end:
                raise IdentityMetricsError(f"{fwhere}: frame {frame_id} is outside the segment")
            if (frame_id - start) % step:
                raise IdentityMetricsError(f"{fwhere}: frame {frame_id} is not a declared sample")
            if frame_id in frames:
                raise IdentityMetricsError(f"{fwhere}: duplicate frame {frame_id}")
            points: list[Point] = []
            ids: set[str] = set()
            for e, entity in enumerate(_list(frame.get("entities"), f"{fwhere}.entities")):
                ewhere = f"{fwhere}.entities[{e}]"
                entity = _mapping(entity, ewhere)
                gt_id = _identity_text(entity.get("gt_id"), f"{ewhere}.gt_id", kinds)
                if gt_id in ids:
                    raise IdentityMetricsError(f"{ewhere}: gt_id {gt_id!r} repeated in the frame")
                ids.add(gt_id)
                state = entity.get("state", "visible")
                if state not in ENTITY_STATES:
                    raise IdentityMetricsError(f"{ewhere}.state must be one of {ENTITY_STATES}")
                box = _box(entity.get("box"), f"{ewhere}.box")
                x, y = _position(entity, box, ewhere)
                points.append(Point(gt_id, x, y, box, state))
            frames[frame_id] = points
        # Counted without a list: the bounds come from the file and may be huge.
        missing = (end - start) // step + 1 - len(frames)
        if missing:
            first = next(f for f in itertools.count(start, step) if f not in frames)
            raise IdentityMetricsError(
                f"{where}: {missing} frame(s) of the segment are not annotated "
                f"(first: {first}); list every frame from {start} to {end}"
                + (f" in steps of {step}" if step > 1 else "")
            )
        segments.append(Segment(name, start, end, frames, stratum, step))
    for window in evaluation.get("excluded_windows", ()):
        for segment in segments:
            if (
                window["start_frame"] <= segment.end_frame
                and segment.start_frame <= window["end_frame"]
            ):
                raise IdentityMetricsError(
                    f"segment {segment.segment_id!r} overlaps an excluded window"
                )
    ordered = sorted(segments, key=lambda s: s.start_frame)
    for before, after in pairwise(ordered):
        if after.start_frame <= before.end_frame:
            raise IdentityMetricsError(
                f"segments {before.segment_id!r} and {after.segment_id!r} overlap "
                f"({after.start_frame} <= {before.end_frame})"
            )
    clip = payload.get("clip")
    return GroundTruth(segments, dict(clip) if isinstance(clip, Mapping) else {}, evaluation)


def _unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    found = dict(pairs)
    if len(found) != len(pairs):
        raise IdentityMetricsError("the ground truth has a repeated JSON key")
    return found


def _ground_truth_from_bytes(content: bytes) -> GroundTruth:
    try:
        payload = json.loads(content.decode("utf-8"), object_pairs_hook=_unique_keys)
    except RecursionError as error:
        raise IdentityMetricsError("the ground truth JSON is nested too deeply") from error
    return parse_ground_truth(payload)


def load_ground_truth(path: str | Path) -> GroundTruth:
    return _ground_truth_from_bytes(Path(path).read_bytes())


def tracking_from_payload(
    payload: Mapping[str, Any], entity_types: Iterable[str] = DEFAULT_ENTITY_TYPES
) -> dict[int, list[Point]]:
    """Read a ``tracking.json`` v1 payload: ``frames[].entities[]`` with id, type, x, y."""
    types = frozenset(entity_types)
    frames = _mapping(payload, "tracking").get("frames")
    if not isinstance(frames, list):
        raise IdentityMetricsError("tracking must have a 'frames' list")
    result: dict[int, list[Point]] = {}
    kinds: dict[str, type] = {}
    for k, frame in enumerate(frames):
        frame = _mapping(frame, f"frames[{k}]")
        frame_id = _frame_number(frame.get("frame_id"), f"frames[{k}].frame_id")
        if frame_id in result:
            raise IdentityMetricsError(f"frames[{k}]: duplicate frame {frame_id}")
        points: list[Point] = []
        ids: set[str] = set()
        for e, entity in enumerate(_list(frame.get("entities"), f"frames[{k}].entities")):
            where = f"frames[{k}].entities[{e}]"
            entity = _mapping(entity, where)
            entity_type = entity.get("type")
            if entity_type is not None and not isinstance(entity_type, str):
                raise IdentityMetricsError(f"{where}.type must be a string")
            if entity_type not in types:
                continue
            identity = _identity_text(entity.get("id"), f"{where}.id", kinds)
            if identity in ids:
                raise IdentityMetricsError(f"{where}: id {identity} repeated in frame {frame_id}")
            ids.add(identity)
            box = _box(entity.get("box"), f"{where}.box")
            x, y = _position(entity, box, where)
            points.append(Point(identity, x, y, box))
        result[frame_id] = points
    return result


def load_tracking(
    path: str | Path,
    entity_types: Iterable[str] = DEFAULT_ENTITY_TYPES,
    video: str | Path | None = None,
) -> dict[int, list[Point]]:
    """Points per frame of the original video.

    A run that skipped repeated frames (TA-246) needs ``video``, to check its frame map. With
    ``video``, a run that lost its map is refused too, because its rate is not that of the video.
    """
    # Loads OpenCV: only when needed.
    from repeated_frames import check_original_rate, has_frame_map, load_frame_map

    with open(path, encoding="utf-8") as handle:
        payload = json.load(handle)
    frames = tracking_from_payload(payload, entity_types)
    if video is None:
        if has_frame_map(path):
            raise ValueError("The run skipped repeated frames: pass its original clip with --video")
        return frames
    frame_map = load_frame_map(path, video)
    if frame_map is not None:
        return frame_map.to_original(frames)
    try:
        frame_rate = float(payload["match_info"]["frame_rate"])
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError(f"The tracking result has no valid frame_rate: {path}") from error
    check_original_rate(frame_rate, video)
    return frames


def tracking_from_entities(frames: Mapping[int, Iterable[Any]]) -> dict[int, list[Point]]:
    """Adapter for tracker output: objects with ``tracker_id``, ``x_metres`` and ``y_metres``
    (``EntityObservation`` in ``exporter.py``), grouped by frame."""
    kinds: dict[str, type] = {}
    result: dict[int, list[Point]] = {}
    for frame_id, items in frames.items():
        _frame_number(frame_id, "frame id")
        points = [
            Point(
                _identity_text(e.tracker_id, "tracker_id", kinds),
                _number(e.x_metres, "x_metres"),
                _number(e.y_metres, "y_metres"),
            )
            for e in items
        ]
        if len({p.identity for p in points}) != len(points):
            raise IdentityMetricsError(f"frame {frame_id}: tracker_id repeated in the frame")
        result[frame_id] = points
    return result


# ---------------------------------------------------------------------------
# Per-sequence preparation
# ---------------------------------------------------------------------------


def _similarity(gt: Sequence[Point], pred: Sequence[Point], cfg: MetricsConfig) -> np.ndarray:
    if not gt or not pred:
        return np.zeros((len(gt), len(pred)))
    if cfg.similarity == "iou":
        if any(p.box is None for p in gt) or any(p.box is None for p in pred):
            raise IdentityMetricsError("similarity='iou' needs a box on every entity")
        a = np.array([p.box for p in gt], dtype=float)
        b = np.array([p.box for p in pred], dtype=float)
        left = np.maximum(a[:, None, 0], b[None, :, 0])
        top = np.maximum(a[:, None, 1], b[None, :, 1])
        right = np.minimum(a[:, None, 2], b[None, :, 2])
        bottom = np.minimum(a[:, None, 3], b[None, :, 3])
        inter = np.clip(right - left, 0, None) * np.clip(bottom - top, 0, None)
        area_a = (a[:, 2] - a[:, 0]) * (a[:, 3] - a[:, 1])
        area_b = (b[:, 2] - b[:, 0]) * (b[:, 3] - b[:, 1])
        return inter / (area_a[:, None] + area_b[None, :] - inter)
    if any(math.isnan(p.x) for p in (*gt, *pred)):
        raise IdentityMetricsError("similarity='distance' needs x and y on every entity")
    ga = np.array([(p.x, p.y) for p in gt], dtype=float)
    pb = np.array([(p.x, p.y) for p in pred], dtype=float)
    delta = ga[:, None, :] - pb[None, :, :]
    dist = np.hypot(delta[..., 0], delta[..., 1])
    return np.clip(1.0 - dist / cfg.max_distance_m, 0.0, 1.0)


@dataclass(slots=True)
class _Sequence:
    gt_ids: list[np.ndarray]
    tracker_ids: list[np.ndarray]
    similarity: list[np.ndarray]
    gt_names: list[str]
    tracker_names: list[str]
    num_gt_dets: int
    num_tracker_dets: int
    ignored_tracker_dets: int = 0


def _ignore_occluded(
    gt: list[Point], pred: list[Point], cfg: MetricsConfig
) -> tuple[list[Point], list[Point]]:
    """Drop occluded ground truth and unmatched predictions that fit it (TrackEval's distractors).

    Visible ground truth always has priority: predictions are matched one-to-one against visible
    entities first (similarity at least ``id_similarity``), and every prediction matched to a
    visible person is kept. Only the remaining unmatched predictions are matched one-to-one
    against occluded entities; those that match an occluded entity are dropped so they do not
    become false positives.
    """
    occluded = [p for p in gt if p.state == "occluded"]
    if not occluded:
        return gt, pred
    visible = [p for p in gt if p.state == "visible"]
    if not pred:
        return visible, pred
    kept: set[int] = set()
    if visible:
        vis_sim = _similarity(visible, pred, cfg)
        vis_score = np.where(vis_sim >= cfg.id_similarity - _EPS, vis_sim, 0.0)
        rows, cols = linear_sum_assignment(-vis_score)
        kept = {int(c) for r, c in zip(rows, cols, strict=True) if vis_score[r, c] > _EPS}
    remaining = [i for i in range(len(pred)) if i not in kept]
    drop: set[int] = set()
    if remaining:
        rem_pred = [pred[i] for i in remaining]
        occ_sim = _similarity(occluded, rem_pred, cfg)
        occ_score = np.where(occ_sim >= cfg.id_similarity - _EPS, occ_sim, 0.0)
        rows, cols = linear_sum_assignment(-occ_score)
        drop = {
            remaining[int(c)] for r, c in zip(rows, cols, strict=True) if occ_score[r, c] > _EPS
        }
    return visible, [p for i, p in enumerate(pred) if i not in drop]


def _drop_unmatched(
    segment: Segment, tracking: Mapping[int, Sequence[Point]], cfg: MetricsConfig
) -> tuple[dict[int, list[Point]], int]:
    """Predictions of a segment without those that match no visible person, and how many left.

    Rule ``ignore-unmatched-1`` of a conditioned ground truth: a leftover prediction may be a
    false positive or someone the marked tracker missed, and the file cannot tell. TrackEval does
    the same in KITTI's ignore regions. The matching is the one ``_clear`` repeats with
    ``most_pairs``, so every kept prediction is a true positive there.
    """
    kept: dict[int, list[Point]] = {}
    dropped = 0
    previous: dict[str, str] = {}
    for frame in segment.frame_ids:
        gt = _unique_sorted(segment.frames.get(frame, ()), f"ground truth, frame {frame}")
        gt = [p for p in gt if p.state == "visible"]
        pred = _unique_sorted(tracking.get(frame, ()), f"tracking, frame {frame}")
        kept[frame] = []
        if gt and pred:
            sim = _similarity(gt, pred, cfg)
            same = np.array([[previous.get(g.identity) == p.identity for p in pred] for g in gt])
            rows, cols = _match_pairs(sim, same, cfg, most_pairs=True)
            pairs = [(gt[r], pred[c]) for r, c in zip(rows, cols, strict=True)]
            previous = {g.identity: p.identity for g, p in pairs}
            kept[frame] = [p for _, p in pairs]
        dropped += len(pred) - len(kept[frame])
    return kept, dropped


def _match_pairs(
    sim: np.ndarray, continuing: np.ndarray, cfg: MetricsConfig, *, most_pairs: bool = False
) -> tuple[np.ndarray, np.ndarray]:
    """CLEAR matching of a frame: pairs within ``id_similarity``, preferring continuing ones.

    With ``most_pairs`` the number of pairs comes first, as in the chance baseline: one more pair
    is worth more than continuity in all of them.
    """
    score = 1000.0 * continuing + sim
    if most_pairs:
        score += 1001.0 * (min(sim.shape) + 1)
    score[sim < cfg.id_similarity - _EPS] = 0.0
    rows, cols = linear_sum_assignment(-score)
    keep = score[rows, cols] > _EPS
    return rows[keep], cols[keep]


def _unique_sorted(points: Iterable[Point], where: str) -> list[Point]:
    ordered = sorted(points, key=lambda p: p.identity)
    for first, second in pairwise(ordered):
        if first.identity == second.identity:
            raise IdentityMetricsError(f"{where}: ID {first.identity!r} repeated in the frame")
    return ordered


def _check_frame_ids(frame_ids: Sequence[int]) -> list[int]:
    ids = list(frame_ids)
    for value in ids:
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise IdentityMetricsError("frame_ids must be non-negative integers")
    for before, after in pairwise(ids):
        if after <= before:
            raise IdentityMetricsError("frame_ids must be strictly increasing (no repeats)")
    return ids


def _build_sequence(
    frame_ids: Sequence[int],
    gt_frames: Mapping[int, Sequence[Point]],
    tracking: Mapping[int, Sequence[Point]],
    cfg: MetricsConfig,
) -> _Sequence:
    ids = _check_frame_ids(frame_ids)
    prepared: list[tuple[list[Point], list[Point]]] = []
    ignored = 0
    for frame_id in ids:
        gt = _unique_sorted(gt_frames.get(frame_id, []), f"ground truth, frame {frame_id}")
        pred = _unique_sorted(tracking.get(frame_id, []), f"tracking, frame {frame_id}")
        before = len(pred)
        gt, pred = _ignore_occluded(gt, pred, cfg)
        ignored += before - len(pred)
        prepared.append((gt, pred))
    # Indices follow the sorted identities, so ties never depend on the order of appearance.
    gt_names = sorted({p.identity for gt, _ in prepared for p in gt})
    tr_names = sorted({p.identity for _, pred in prepared for p in pred})
    gt_index = {name: i for i, name in enumerate(gt_names)}
    tr_index = {name: i for i, name in enumerate(tr_names)}
    seq = _Sequence([], [], [], gt_names, tr_names, 0, 0, ignored)
    for gt, pred in prepared:
        seq.gt_ids.append(np.array([gt_index[p.identity] for p in gt], dtype=int))
        seq.tracker_ids.append(np.array([tr_index[p.identity] for p in pred], dtype=int))
        seq.similarity.append(_similarity(gt, pred, cfg))
        seq.num_gt_dets += len(gt)
        seq.num_tracker_dets += len(pred)
    return seq


_HOTA_INT = ("HOTA_TP", "HOTA_FN", "HOTA_FP")


def _hota_final(res: dict[str, Any]) -> None:
    tp, fn, fp = res["HOTA_TP"], res["HOTA_FN"], res["HOTA_FP"]
    res["DetRe"] = tp / np.maximum(1, tp + fn)
    res["DetPr"] = tp / np.maximum(1, tp + fp)
    res["DetA"] = tp / np.maximum(1, tp + fn + fp)
    res["HOTA"] = np.sqrt(res["DetA"] * res["AssA"])


def _hota(seq: _Sequence) -> dict[str, Any]:
    n = len(HOTA_ALPHAS)
    res: dict[str, Any] = {
        k: np.zeros(n) for k in (*_HOTA_INT, "AssA", "AssRe", "AssPr", "LocA", "HOTA")
    }
    if seq.num_tracker_dets == 0:
        res["HOTA_FN"][:] = seq.num_gt_dets
        res["LocA"][:] = 1.0
        _hota_final(res)
        return res
    if seq.num_gt_dets == 0:
        res["HOTA_FP"][:] = seq.num_tracker_dets
        res["LocA"][:] = 1.0
        _hota_final(res)
        return res

    ng, nt = len(seq.gt_names), len(seq.tracker_names)
    potential = np.zeros((ng, nt))
    gt_count = np.zeros((ng, 1))
    tr_count = np.zeros((1, nt))
    for g_ids, t_ids, sim in zip(seq.gt_ids, seq.tracker_ids, seq.similarity, strict=True):
        if len(g_ids) and len(t_ids):
            denom = sim.sum(0)[None, :] + sim.sum(1)[:, None] - sim
            sim_iou = np.zeros_like(sim)
            mask = denom > _EPS
            sim_iou[mask] = sim[mask] / denom[mask]
            potential[g_ids[:, None], t_ids[None, :]] += sim_iou
        gt_count[g_ids] += 1
        tr_count[0, t_ids] += 1
    alignment = potential / (gt_count + tr_count - potential)

    matches = [np.zeros((ng, nt)) for _ in HOTA_ALPHAS]
    for g_ids, t_ids, sim in zip(seq.gt_ids, seq.tracker_ids, seq.similarity, strict=True):
        if len(g_ids) == 0:
            res["HOTA_FP"] += len(t_ids)
            continue
        if len(t_ids) == 0:
            res["HOTA_FN"] += len(g_ids)
            continue
        score = alignment[g_ids[:, None], t_ids[None, :]] * sim
        rows, cols = linear_sum_assignment(-score)
        for a, alpha in enumerate(HOTA_ALPHAS):
            ok = sim[rows, cols] >= alpha - _EPS
            r, c = rows[ok], cols[ok]
            res["HOTA_TP"][a] += len(r)
            res["HOTA_FN"][a] += len(g_ids) - len(r)
            res["HOTA_FP"][a] += len(t_ids) - len(r)
            if len(r):
                res["LocA"][a] += sim[r, c].sum()
                matches[a][g_ids[r], t_ids[c]] += 1

    for a in range(len(HOTA_ALPHAS)):
        m = matches[a]
        tp = max(1.0, res["HOTA_TP"][a])
        ass_a = m / np.maximum(1, gt_count + tr_count - m)
        res["AssA"][a] = (m * ass_a).sum() / tp
        res["AssRe"][a] = (m * (m / np.maximum(1, gt_count))).sum() / tp
        res["AssPr"][a] = (m * (m / np.maximum(1, tr_count))).sum() / tp
    res["LocA"] = np.maximum(1e-10, res["LocA"]) / np.maximum(1e-10, res["HOTA_TP"])
    _hota_final(res)
    return res


def _identity(seq: _Sequence, cfg: MetricsConfig) -> dict[str, Any]:
    res: dict[str, Any] = {"IDTP": 0, "IDFN": 0, "IDFP": 0}
    if seq.num_tracker_dets == 0:
        res["IDFN"] = seq.num_gt_dets
        return res
    if seq.num_gt_dets == 0:
        res["IDFP"] = seq.num_tracker_dets
        return res
    ng, nt = len(seq.gt_names), len(seq.tracker_names)
    potential = np.zeros((ng, nt))
    gt_count = np.zeros(ng)
    tr_count = np.zeros(nt)
    for g_ids, t_ids, sim in zip(seq.gt_ids, seq.tracker_ids, seq.similarity, strict=True):
        gi, ti = np.nonzero(sim >= cfg.id_similarity - _EPS)
        potential[g_ids[gi], t_ids[ti]] += 1
        gt_count[g_ids] += 1
        tr_count[t_ids] += 1
    size = ng + nt
    fp = np.zeros((size, size))
    fn = np.zeros((size, size))
    fp[ng:, :nt] = _BIG
    fn[:ng, nt:] = _BIG
    for g in range(ng):
        fn[g, :nt] = gt_count[g]
        fn[g, nt + g] = gt_count[g]
    for t in range(nt):
        fp[:ng, t] = tr_count[t]
        fp[ng + t, t] = tr_count[t]
    fn[:ng, :nt] -= potential
    fp[:ng, :nt] -= potential
    rows, cols = linear_sum_assignment(fn + fp)
    res["IDFN"] = round(fn[rows, cols].sum())
    res["IDFP"] = round(fp[rows, cols].sum())
    res["IDTP"] = round(gt_count.sum()) - res["IDFN"]
    return res


def _clear(seq: _Sequence, cfg: MetricsConfig, *, most_pairs: bool = False) -> dict[str, Any]:
    """CLEAR counts plus the ID transfers of this module.

    Matching and IDSW follow TrackEval: the preference for keeping the previous frame's pairs
    (the 1000 bonus) survives frames in which one side is empty, and the last tracker ID of each
    person is remembered for any time. ``Frag`` is local
    (see ``docs/guides/identity-evaluation.md``):
    it counts a person who, after having been matched, was annotated but not matched in at least
    one frame and then matched again, whatever the cause of the loss (also frames with no
    prediction at all). Absence from the annotation does not count. TrackEval counts both
    differently when there are such gaps. ``most_pairs`` is for a conditioned ground truth: see
    ``_match_pairs``.
    """
    ng, nt = len(seq.gt_names), len(seq.tracker_names)
    res: dict[str, Any] = {
        "CLR_TP": 0,
        "CLR_FN": 0,
        "CLR_FP": 0,
        "IDSW": 0,
        "Frag": 0,
        "id_transfers": 0,
        "MOTP_sum": 0.0,
    }
    pair_frames = np.zeros((ng, nt), dtype=int)
    if seq.num_tracker_dets == 0 or seq.num_gt_dets == 0:
        res["CLR_FN"] = seq.num_gt_dets
        res["CLR_FP"] = seq.num_tracker_dets
        return {**res, "_pair_frames": pair_frames}

    prev_tracker = np.full(ng, -1)  # last tracker ID of each GT identity, any time ago
    prev_step_tracker = np.full(ng, -1)  # tracker ID at the last timestep with both sides
    tracker_last_gt = np.full(nt, -1)  # last GT identity of each tracker ID
    ever = np.zeros(ng, dtype=bool)  # matched at least once
    lost = np.zeros(ng, dtype=bool)  # matched before, then annotated but unmatched
    for g_ids, t_ids, sim in zip(seq.gt_ids, seq.tracker_ids, seq.similarity, strict=True):
        if len(g_ids) == 0:
            res["CLR_FP"] += len(t_ids)
            continue
        if len(t_ids) == 0:
            res["CLR_FN"] += len(g_ids)
            lost[g_ids[ever[g_ids]]] = True
            continue
        continuing = t_ids[None, :] == prev_step_tracker[g_ids[:, None]]
        rows, cols = _match_pairs(sim, continuing, cfg, most_pairs=most_pairs)
        m_gt, m_tr = g_ids[rows], t_ids[cols]

        previous = prev_tracker[m_gt]
        res["IDSW"] += int(np.sum((previous >= 0) & (previous != m_tr)))
        before = tracker_last_gt[m_tr]
        res["id_transfers"] += int(np.sum((before >= 0) & (before != m_gt)))
        tracker_last_gt[m_tr] = m_gt
        pair_frames[m_gt, m_tr] += 1

        res["Frag"] += int(np.sum(lost[m_gt]))
        lost[m_gt] = False
        unmatched = np.setdiff1d(g_ids, m_gt)
        lost[unmatched[ever[unmatched]]] = True
        ever[m_gt] = True
        prev_tracker[m_gt] = m_tr
        prev_step_tracker[:] = -1
        prev_step_tracker[m_gt] = m_tr

        res["CLR_TP"] += len(rows)
        res["CLR_FN"] += len(g_ids) - len(rows)
        res["CLR_FP"] += len(t_ids) - len(rows)
        if len(rows):
            res["MOTP_sum"] += float(sim[rows, cols].sum())
    return {**res, "_pair_frames": pair_frames}


def _min_samples(min_frames: int, step: int) -> int:
    """Matched samples that span at least ``min_frames`` video frames (equal when step is 1)."""
    return 1 + math.ceil((min_frames - 1) / step)


def _identity_errors(
    seq: _Sequence, pair_frames: np.ndarray, cfg: MetricsConfig, step: int = 1
) -> dict[str, Any]:
    solid = pair_frames >= _min_samples(cfg.min_frames, step)
    extra = int(np.maximum(solid.sum(axis=1) - 1, 0).sum())
    merged = np.flatnonzero(solid.sum(axis=0) >= 2)
    listing = [
        {
            "tracker_id": seq.tracker_names[t],
            "gt_ids": [seq.gt_names[g] for g in np.flatnonzero(solid[:, t])],
        }
        for t in merged[:MAX_REPORTED_MERGES]
    ]
    return {"extra_ids": extra, "false_merge_ids": len(merged), "false_merges": listing}


def evaluate_sequence(
    frame_ids: Sequence[int],
    gt_frames: Mapping[int, Sequence[Point]],
    tracking: Mapping[int, Sequence[Point]],
    config: MetricsConfig | None = None,
    *,
    sample_step: int = 1,
    most_pairs: bool = False,
) -> dict[str, Any]:
    """Metrics for one sequence of frames with its own set of ground-truth identities.

    ``sample_step`` is the distance between annotated frames; ``min_frames`` stays in video frames.
    ``most_pairs`` makes CLEAR count as many pairs as possible before it prefers continuity.
    """
    cfg = config or MetricsConfig()
    seq = _build_sequence(frame_ids, gt_frames, tracking, cfg)
    hota = _hota(seq)
    ident = _identity(seq, cfg)
    clear = _clear(seq, cfg, most_pairs=most_pairs)
    pair_frames = clear.pop("_pair_frames")
    return {
        "frames": len(frame_ids),
        "gt_detections": seq.num_gt_dets,
        "tracker_detections": seq.num_tracker_dets,
        "gt_ids": len(seq.gt_names),
        "tracker_ids": len(seq.tracker_names),
        "ignored_tracker_detections": seq.ignored_tracker_dets,
        "_hota": hota,
        "_identity": ident,
        "_clear": clear,
        "_errors": _identity_errors(seq, pair_frames, cfg, sample_step),
    }


# ---------------------------------------------------------------------------
# Combination and report
# ---------------------------------------------------------------------------


def _combine_hota(parts: Sequence[dict[str, Any]]) -> dict[str, Any]:
    res: dict[str, Any] = {k: sum(p[k] for p in parts) for k in _HOTA_INT}
    weight = res["HOTA_TP"]
    for key in ("AssA", "AssRe", "AssPr"):
        total = sum(p[key] * p["HOTA_TP"] for p in parts)
        res[key] = total / np.maximum(1, weight)
    loca = sum(p["LocA"] * p["HOTA_TP"] for p in parts)
    res["LocA"] = np.maximum(1e-10, loca) / np.maximum(1e-10, weight)
    _hota_final(res)
    return res


def _hota_report(res: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key in ("HOTA", "DetA", "AssA", "DetRe", "DetPr", "AssRe", "AssPr", "LocA"):
        out[key] = float(np.mean(res[key]))
    out["by_alpha"] = {
        key: [round(float(v), 6) for v in res[key]] for key in ("HOTA", "DetA", "AssA")
    }
    out["alphas"] = [round(float(a), 2) for a in HOTA_ALPHAS]
    out["TP_at_alpha"] = [int(v) for v in res["HOTA_TP"]]
    return out


def _identity_report(res: dict[str, Any]) -> dict[str, Any]:
    tp, fn, fp = res["IDTP"], res["IDFN"], res["IDFP"]
    return {
        "IDF1": tp / max(1.0, tp + 0.5 * fp + 0.5 * fn),
        "IDP": tp / max(1, tp + fp),
        "IDR": tp / max(1, tp + fn),
        "IDTP": int(tp),
        "IDFN": int(fn),
        "IDFP": int(fp),
    }


def _counts_report(clear: dict[str, Any], errors: dict[str, Any]) -> dict[str, Any]:
    tp, fn, fp = clear["CLR_TP"], clear["CLR_FN"], clear["CLR_FP"]
    gt = max(1, tp + fn)
    return {
        "MOTA": (tp - fp - clear["IDSW"]) / gt,
        "MOTP": clear["MOTP_sum"] / max(1, tp),
        "IDSW": int(clear["IDSW"]),
        "Frag": int(clear["Frag"]),
        "id_transfers": int(clear["id_transfers"]),
        "extra_ids": int(errors["extra_ids"]),
        "false_merge_ids": int(errors["false_merge_ids"]),
        "TP": int(tp),
        "FN": int(fn),
        "FP": int(fp),
    }


def _report(parts: Sequence[dict[str, Any]]) -> dict[str, Any]:
    hota = _combine_hota([p["_hota"] for p in parts])
    ident = {k: sum(p["_identity"][k] for p in parts) for k in ("IDTP", "IDFN", "IDFP")}
    clear = {
        k: sum(p["_clear"][k] for p in parts)
        for k in ("CLR_TP", "CLR_FN", "CLR_FP", "IDSW", "Frag", "id_transfers", "MOTP_sum")
    }
    errors = {
        "extra_ids": sum(p["_errors"]["extra_ids"] for p in parts),
        "false_merge_ids": sum(p["_errors"]["false_merge_ids"] for p in parts),
    }
    return {
        "frames": sum(p["frames"] for p in parts),
        "gt_detections": sum(p["gt_detections"] for p in parts),
        "tracker_detections": sum(p["tracker_detections"] for p in parts),
        "excluded_predictions": sum(p["excluded_predictions"] for p in parts),
        "HOTA": _hota_report(hota),
        "Identity": _identity_report(ident),
        "CLEAR": _counts_report(clear, errors),
    }


def _evaluate_segments(
    ground_truth: GroundTruth, tracking: Mapping[int, Sequence[Point]], cfg: MetricsConfig
) -> list[dict[str, Any]]:
    conditioned = ground_truth.evaluation["mode"] == CONDITIONED
    if conditioned:
        rule = UNMATCHED_RULE
        used = {"max_distance_m": cfg.max_distance_m, "id_similarity": cfg.id_similarity}
        if cfg.similarity != "distance" or any(rule[key] != used[key] for key in used):
            raise IdentityMetricsError(
                "a conditioned ground truth fixes its exclusions: use similarity 'distance', "
                f"max_distance_m {rule['max_distance_m']} and id_similarity "
                f"{rule['id_similarity']}"
            )
    parts = []
    for seg in ground_truth.segments:
        people, scored, excluded = seg.frames, tracking, 0
        if conditioned:
            scored, excluded = _drop_unmatched(seg, tracking, cfg)
            # Predictions on occluded people are already out: only visible ones keep a match.
            people = {f: [p for p in seen if p.state == "visible"] for f, seen in people.items()}
        part = evaluate_sequence(
            seg.frame_ids, people, scored, cfg, sample_step=seg.step, most_pairs=conditioned
        )
        parts.append({**part, "excluded_predictions": excluded})
    return parts


def tracking_from_ground_truth(ground_truth: GroundTruth) -> dict[int, list[Point]]:
    """Read a ground truth as if it were a tracking: used to compare two annotators.

    Segments never share frames (the parser rejects overlaps), so their frames can be merged.
    Occluded entities are left out, as they are not scored.
    """
    frames: dict[int, list[Point]] = {}
    for segment in ground_truth.segments:
        for frame_id, points in segment.frames.items():
            frames.setdefault(frame_id, []).extend(p for p in points if p.state == "visible")
    return frames


_BOOTSTRAP_FIELDS = {
    "HOTA": lambda r: r["HOTA"]["HOTA"],
    "DetA": lambda r: r["HOTA"]["DetA"],
    "AssA": lambda r: r["HOTA"]["AssA"],
    "IDF1": lambda r: r["Identity"]["IDF1"],
    "IDSW": lambda r: r["CLEAR"]["IDSW"],
    "id_transfers": lambda r: r["CLEAR"]["id_transfers"],
    "false_merge_ids": lambda r: r["CLEAR"]["false_merge_ids"],
}
SMALL_SAMPLE_SEGMENTS = 5


def percentile_interval(values: Sequence[float], level: float) -> list[float]:
    """Percentile interval at ``level`` (linear interpolation, numpy's default)."""
    low, high = (1 - level) / 2 * 100, (1 + level) / 2 * 100
    return [float(np.percentile(values, low)), float(np.percentile(values, high))]


def _stratum_positions(ground_truth: GroundTruth) -> dict[str, list[int]]:
    positions: dict[str, list[int]] = {}
    for index, segment in enumerate(ground_truth.segments):
        positions.setdefault(segment.stratum, []).append(index)
    return dict(sorted(positions.items()))


def _bootstrap_warnings(n: int) -> list[str]:
    if n == 1:
        return [
            "one segment: every resample is the same segment, so the interval has zero width "
            "and says nothing about uncertainty"
        ]
    if n < SMALL_SAMPLE_SEGMENTS:
        return [
            f"only {n} segments: the interval is descriptive; it does not have 95% coverage and "
            "the number of distinct resamples is small"
        ]
    return []


def _bootstrap(
    ground_truth: GroundTruth,
    trackings: Sequence[Mapping[int, Sequence[Point]]],
    config: MetricsConfig | None,
    samples: int,
    seed: int,
    level: float,
) -> dict[str, Any]:
    if isinstance(samples, bool) or not isinstance(samples, int) or samples < 1:
        raise IdentityMetricsError("samples must be an integer >= 1")
    if not 0 < level < 1:
        raise IdentityMetricsError("level must be in (0, 1)")
    cfg = config or MetricsConfig()
    parts = [_evaluate_segments(ground_truth, tracking, cfg) for tracking in trackings]
    strata: dict[str, Any] = {}
    for number, (name, positions) in enumerate(_stratum_positions(ground_truth).items()):
        n = len(positions)
        rng = np.random.default_rng([seed, number])
        draws: dict[str, list[float]] = {key: [] for key in _BOOTSTRAP_FIELDS}
        for _ in range(samples):
            picked = [positions[i] for i in rng.integers(0, n, n)]
            reports = [_report([p[i] for i in picked]) for p in parts]
            for key, getter in _BOOTSTRAP_FIELDS.items():
                value = float(getter(reports[0]))
                if len(reports) == 2:
                    value -= float(getter(reports[1]))
                draws[key].append(value)
        strata[name] = {
            "segments": n,
            "distinct_resamples": math.comb(2 * n - 1, n),
            "warnings": _bootstrap_warnings(n),
            "intervals": {key: percentile_interval(v, level) for key, v in draws.items()},
        }
    return {
        "method": "percentile bootstrap over segments, within each stratum (descriptive)",
        "samples": samples,
        "seed": seed,
        "level": level,
        "condition": ground_truth.condition,
        "strata": strata,
    }


def bootstrap_intervals(
    ground_truth: GroundTruth,
    tracking: Mapping[int, Sequence[Point]],
    config: MetricsConfig | None = None,
    *,
    samples: int = 1000,
    seed: int = 0,
    level: float = 0.95,
) -> dict[str, Any]:
    """Percentile bootstrap over segments, separately for each stratum.

    Segments are resampled with replacement and the pooled metrics are recomputed from their
    sufficient statistics. The unit is the segment (frames inside it are strongly correlated).
    This describes how much the numbers move with the choice of segments; it is **not** a
    confidence interval with guaranteed coverage. With one segment the interval has zero width,
    and with a few segments only ``C(2n-1, n)`` distinct resamples exist (``distinct_resamples``);
    ``warnings`` says so. Strata are never pooled.
    """
    return _bootstrap(ground_truth, [tracking], config, samples, seed, level)


def bootstrap_difference(
    ground_truth: GroundTruth,
    tracking_a: Mapping[int, Sequence[Point]],
    tracking_b: Mapping[int, Sequence[Point]],
    config: MetricsConfig | None = None,
    *,
    samples: int = 1000,
    seed: int = 0,
    level: float = 0.95,
) -> dict[str, Any]:
    """Paired bootstrap of ``metric(tracking_a) - metric(tracking_b)`` on the same segments.

    Both trackings use the same resampled segments in every draw. Same caveats as
    ``bootstrap_intervals``.
    """
    return _bootstrap(ground_truth, [tracking_a, tracking_b], config, samples, seed, level)


def _segment_chance_trials(
    segment: Segment,
    tracking: Mapping[int, Sequence[Point]],
    cfg: MetricsConfig,
    *,
    trials: int,
    seed: int,
    conditioned: bool = False,
) -> tuple[np.ndarray | None, np.ndarray, int] | None:
    """Hits by chance (empirical pool, bounding box) and how many predictions each trial draws."""
    if cfg.similarity != "distance":
        return None
    gt_frames: list[list[tuple[float, float]]] = []
    pred_counts: list[int] = []
    for frame in segment.frame_ids:
        gt_all = _unique_sorted(segment.frames[frame], f"ground truth frame {frame}")
        preds = _unique_sorted(tracking.get(frame, ()), f"tracking frame {frame}")
        if conditioned:  # every prediction is drawn, also those the rule ignores
            visible = [p for p in gt_all if p.state == "visible"]
        else:
            visible, preds = _ignore_occluded(gt_all, preds, cfg)
        gt_frames.append([(p.x, p.y) for p in visible])
        # Nothing can be hit in a frame without visible people, so nothing is drawn there.
        pred_counts.append(len(preds) if visible else 0)
    trial_hits = position_hit_chance_trials(
        gt_frames,
        pred_counts,
        cfg.id_distance_m,
        trials=trials,
        seed=seed,
        assign_fn=linear_sum_assignment,
    )
    return *trial_hits, sum(pred_counts)


def _position_baseline_for_report(
    report: Mapping[str, Any],
    chance_trials: tuple[np.ndarray | None, np.ndarray, int] | None,
    cfg: MetricsConfig,
    *,
    trials: int,
    seed: int,
    denominator: int | None = None,
    observed_hits: float | None = None,
    excluded_single_frame_segments: int = 0,
) -> dict[str, Any]:
    denom = int(report["gt_detections"]) if denominator is None else denominator
    obs = float(report["CLEAR"]["TP"]) if observed_hits is None else observed_hits
    if cfg.similarity != "distance" or chance_trials is None:
        baseline = build_position_baseline_report(
            measure="detection_recall_at_id_threshold",
            threshold_m=None,
            denominator=denom,
            observed_hits=obs,
            chance_trial_hits=None,
            uniform_bbox_trial_hits=None,
            seed=seed,
            trials=trials,
            status="not_applicable: iou mode has no pitch-coordinate spatial envelope",
            excluded_single_frame_segments=excluded_single_frame_segments,
        )
        return {**baseline, "predictions_drawn": 0}
    emp_trials, bbox_trials, drawn = chance_trials
    baseline = build_position_baseline_report(
        measure="detection_recall_at_id_threshold",
        threshold_m=cfg.id_distance_m,
        denominator=denom,
        observed_hits=obs,
        chance_trial_hits=emp_trials,
        uniform_bbox_trial_hits=bbox_trials,
        seed=seed,
        trials=trials,
        excluded_single_frame_segments=excluded_single_frame_segments,
    )
    return {**baseline, "predictions_drawn": drawn}


def _pool_position_baseline(
    report: Mapping[str, Any],
    indices: Sequence[int],
    segments: Sequence[Mapping[str, Any]],
    segment_chance_trials: Sequence[tuple[np.ndarray | None, np.ndarray, int] | None],
    cfg: MetricsConfig,
    *,
    trials: int,
    seed: int,
) -> dict[str, Any]:
    if cfg.similarity != "distance":
        return _position_baseline_for_report(report, None, cfg, trials=trials, seed=seed)
    defined = [
        i
        for i in indices
        if segment_chance_trials[i] is not None and segment_chance_trials[i][0] is not None
    ]
    excluded = len(indices) - len(defined)
    if not defined:
        bbox_sum = np.sum(
            [segment_chance_trials[i][1] for i in indices if segment_chance_trials[i] is not None],
            axis=0,
        )
        drawn = sum(segment_chance_trials[i][2] for i in indices if segment_chance_trials[i])
        return _position_baseline_for_report(
            report,
            (None, bbox_sum, drawn),
            cfg,
            trials=trials,
            seed=seed,
            excluded_single_frame_segments=excluded,
        )
    emp_sum = np.sum([segment_chance_trials[i][0] for i in defined], axis=0)
    bbox_sum = np.sum([segment_chance_trials[i][1] for i in defined], axis=0)
    denom = sum(int(segments[i]["gt_detections"]) for i in defined)
    obs = sum(float(segments[i]["CLEAR"]["TP"]) for i in defined)
    return _position_baseline_for_report(
        report,
        (emp_sum, bbox_sum, sum(segment_chance_trials[i][2] for i in defined)),
        cfg,
        trials=trials,
        seed=seed,
        denominator=denom,
        observed_hits=obs,
        excluded_single_frame_segments=excluded,
    )


def evaluate(
    ground_truth: GroundTruth,
    tracking: Mapping[int, Sequence[Point]],
    config: MetricsConfig | None = None,
    *,
    baseline_trials: int = DEFAULT_BASELINE_TRIALS,
    baseline_seed: int = DEFAULT_BASELINE_SEED,
) -> dict[str, Any]:
    """Evaluate a tracking against a ground truth: per segment, per stratum and pooled.

    Every segment is a TrackEval "sequence": its ground-truth identities are local to it, and
    only its frames are scored (tracker output elsewhere is ignored). ``strata`` pools the
    segments of each stratum the way TrackEval combines sequences (sums of counts, detections-
    weighted association scores). ``clip`` pools everything and is only meaningful when there is a
    single stratum (``strata_mixed`` is true otherwise): do not use it as a headline number.
    """
    cfg = config or MetricsConfig()
    parts = _evaluate_segments(ground_truth, tracking, cfg)
    conditioned = ground_truth.evaluation["mode"] == CONDITIONED
    segment_chance_trials = [
        _segment_chance_trials(
            seg,
            tracking,
            cfg,
            trials=baseline_trials,
            seed=baseline_seed + idx,
            conditioned=conditioned,
        )
        for idx, seg in enumerate(ground_truth.segments)
    ]
    condition = ground_truth.condition
    segments: list[dict[str, Any]] = []
    for idx, (seg, part) in enumerate(zip(ground_truth.segments, parts, strict=True)):
        report = _report([part])
        report.update(condition=condition, conditioned=conditioned)
        report["segment_id"] = seg.segment_id
        report["stratum"] = seg.stratum
        report["start_frame"] = seg.start_frame
        report["end_frame"] = seg.end_frame
        report["ignored_tracker_detections"] = part["ignored_tracker_detections"]
        report["false_merges"] = part["_errors"]["false_merges"]
        report["chance_baseline"] = _position_baseline_for_report(
            report,
            segment_chance_trials[idx],
            cfg,
            trials=baseline_trials,
            seed=baseline_seed + idx,
        )
        segments.append(report)
    strata: dict[str, Any] = {}
    for name, positions in _stratum_positions(ground_truth).items():
        report = _report([parts[i] for i in positions])
        report.update(condition=condition, conditioned=conditioned)
        report["segment_ids"] = [ground_truth.segments[i].segment_id for i in positions]
        report["false_merges"] = [
            {"segment_id": segments[i]["segment_id"], **m}
            for i in positions
            for m in segments[i]["false_merges"]
        ][:MAX_REPORTED_MERGES]
        report["chance_baseline"] = _pool_position_baseline(
            report,
            positions,
            segments,
            segment_chance_trials,
            cfg,
            trials=baseline_trials,
            seed=baseline_seed,
        )
        strata[name] = report
    clip = _report(parts)
    clip.update(condition=condition, conditioned=conditioned)
    clip["false_merges"] = [
        {"segment_id": s["segment_id"], **m} for s in segments for m in s["false_merges"]
    ][:MAX_REPORTED_MERGES]
    clip["chance_baseline"] = _pool_position_baseline(
        clip,
        range(len(segments)),
        segments,
        segment_chance_trials,
        cfg,
        trials=baseline_trials,
        seed=baseline_seed,
    )
    step = ground_truth.evaluation.get("sample_step", 1)
    return {
        "condition": condition,
        "evaluation": ground_truth.evaluation,
        "config": {
            "max_distance_m": cfg.max_distance_m,
            "id_similarity": cfg.id_similarity,
            "id_match_distance_m": cfg.id_distance_m if cfg.similarity == "distance" else None,
            "min_frames": cfg.min_frames,
            "min_matched_samples": _min_samples(cfg.min_frames, step),
            "similarity": cfg.similarity,
            "baseline_trials": baseline_trials,
            "baseline_seed": baseline_seed,
        },
        "strata_mixed": len(strata) > 1,
        "clip": clip,
        "strata": strata,
        "segments": segments,
    }


def _summary_block(label: str, report: Mapping[str, Any]) -> list[str]:
    h, i, c = report["HOTA"], report["Identity"], report["CLEAR"]
    lines = [
        f"[{label}] frames {report['frames']}  gt detections {report['gt_detections']}  "
        f"tracker detections {report['tracker_detections']}",
        f"Condition: {report['condition']}",
        f"HOTA {h['HOTA']:.4f}  DetA {h['DetA']:.4f}  AssA {h['AssA']:.4f}  LocA {h['LocA']:.4f}",
        f"IDF1 {i['IDF1']:.4f}  IDP {i['IDP']:.4f}  IDR {i['IDR']:.4f}",
        f"IDSW {c['IDSW']}  Frag {c['Frag']}  ID transfers {c['id_transfers']}  "
        f"false-merge IDs {c['false_merge_ids']}  extra IDs {c['extra_ids']}  "
        f"MOTA {c['MOTA']:.4f}",
    ]
    if report["conditioned"]:
        ignored = report["excluded_predictions"]
        total = ignored + report["tracker_detections"]
        lines.insert(
            1,
            f">>> IGNORED PREDICTIONS: {ignored} of {total} ({ignored / max(1, total):.1%}). "
            "False and duplicate detections are among them and are NOT counted as errors; "
            "compare this number between candidates",
        )
    if cb := report.get("chance_baseline"):
        if cb["status"] == "ok":
            lines.append(
                f"Pos hit <={cb['threshold_m']:.2f}m (n={cb['denominator']}): "
                f"observed {cb['observed']:.4f}  chance {cb['chance_baseline']:.4f}  "
                f"margin {cb['margin_over_baseline']:+.4f}  "
                f"({cb['method']}, {cb['predictions_drawn']} predictions drawn, "
                f"seed={cb['seed']}, trials={cb['trials']})"
            )
        else:
            lines.append(f"Pos hit baseline (n={cb['denominator']}): {cb['status']}")
    return lines


def format_summary(result: Mapping[str, Any]) -> str:
    """One block per stratum (strata are never pooled in the summary)."""
    lines: list[str] = []
    if digest := result.get("ground_truth_sha256"):
        lines.append(f"Ground truth SHA-256: {digest}")
    for window in result["evaluation"].get("excluded_windows", ()):
        bad = window["first_bad_frame"]
        lines.append(
            f"Excluded window {window['start_frame']} to {window['end_frame']} "
            f"(stratum {window['stratum']}): {window['reason']}"
            + (f", first at frame {bad}" if bad is not None else "")
        )
    for name, report in result["strata"].items():
        lines += _summary_block(f"stratum {name}: {len(report['segment_ids'])} segments", report)
        interval = result.get("bootstrap", {}).get("strata", {}).get(name)
        if interval:
            lines += [f"  warning: {w}" for w in interval["warnings"]]
            lines += [
                f"  {int(result['bootstrap']['level'] * 100)}% nominal percentile bootstrap {key}: "
                f"{low:.4f} to {high:.4f}"
                for key, (low, high) in interval["intervals"].items()
            ]
    return "\n".join(lines)


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--gt", type=Path, required=True, help="Identity ground-truth JSON")
    parser.add_argument("--tracking", type=Path, required=True, help="tracking.json (v1)")
    parser.add_argument(
        "--video", type=Path, help="Original clip, required by runs that skipped repeated frames"
    )
    parser.add_argument("--output", type=Path, help="Write the full report as JSON")
    parser.add_argument("--max-distance-m", type=float, default=DEFAULT_MAX_DISTANCE_M)
    parser.add_argument("--id-similarity", type=float, default=DEFAULT_ID_SIMILARITY)
    parser.add_argument("--min-frames", type=int, default=DEFAULT_MIN_FRAMES)
    parser.add_argument("--similarity", choices=("distance", "iou"), default="distance")
    parser.add_argument(
        "--bootstrap",
        type=int,
        default=0,
        metavar="N",
        help=(
            "Add descriptive 95%% nominal percentile bootstrap intervals (N resamples) per stratum"
        ),
    )
    parser.add_argument("--seed", type=int, default=0, help="Bootstrap seed (default: 0)")
    parser.add_argument(
        "--baseline-trials",
        type=int,
        default=DEFAULT_BASELINE_TRIALS,
        metavar="N",
        help=f"Random draws for the spatial chance baseline (default: {DEFAULT_BASELINE_TRIALS})",
    )
    parser.add_argument(
        "--baseline-seed",
        type=int,
        default=DEFAULT_BASELINE_SEED,
        help=f"Seed for the spatial chance baseline (default: {DEFAULT_BASELINE_SEED})",
    )
    parser.add_argument(
        "--entity-types",
        nargs="+",
        default=list(DEFAULT_ENTITY_TYPES),
        help="Tracking entity types to score (default: %(default)s)",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        config = MetricsConfig(
            args.max_distance_m, args.id_similarity, args.min_frames, args.similarity
        )
        content = args.gt.read_bytes()
        ground_truth = _ground_truth_from_bytes(content)
        rule = ground_truth.evaluation.get("predictions")
        if rule and set(args.entity_types) != set(rule["entity_types"]):
            raise IdentityMetricsError(
                f"a conditioned ground truth fixes --entity-types {' '.join(rule['entity_types'])}"
            )
        tracking = load_tracking(args.tracking, args.entity_types, args.video)
        result = evaluate(
            ground_truth,
            tracking,
            config,
            baseline_trials=args.baseline_trials,
            baseline_seed=args.baseline_seed,
        )
        result["ground_truth_sha256"] = hashlib.sha256(content).hexdigest()
        if args.bootstrap:
            result["bootstrap"] = bootstrap_intervals(
                ground_truth, tracking, config, samples=args.bootstrap, seed=args.seed
            )
    except (OSError, ValueError, TypeError, RuntimeError) as error:  # ValueError: also JSON
        print(f"ERROR: {error}", file=sys.stderr)
        return 2
    print(format_summary(result))
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
