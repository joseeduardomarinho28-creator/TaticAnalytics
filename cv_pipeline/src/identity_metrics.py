"""Identity metrics for tracking: HOTA, IDF1, ID switches, fragmentation, ID transfers (TA-151).

The formulas follow the TrackEval reference implementation (MIT license,
https://github.com/JonathonLuiten/TrackEval, ``metrics/hota.py``, ``identity.py`` and
``clear.py``), which implements HOTA (Luiten et al., IJCV 2021, arXiv 2009.07736),
the identity metrics of Ristani et al. (ECCV 2016 workshops) and CLEAR MOT
(Bernardin and Stiefelhagen, 2008). Only numpy is needed. The module does not touch the
tracker: it reads a ground truth (see ``docs/identity-evaluation.md``) and a
``tracking.json`` v1 (or any mapping ``frame_id -> entities``) and reports the metrics.

Positions are in metres on the pitch. The similarity between a ground-truth and a
predicted entity is ``max(0, 1 - d / max_distance_m)``, the distance analogue of IoU
(boxes are also supported with ``similarity="iou"``). HOTA averages over similarity
thresholds from 0.05 to 0.95; IDF1, IDSW and the other counts use one threshold,
``id_similarity`` (0.5 by default, i.e. half of ``max_distance_m``).

Not in TrackEval, added here because IDSW does not count a predicted ID that moves to a
different person: ``id_transfers`` (events), ``false_merge_ids`` (predicted IDs that
covered two or more ground-truth identities) and ``extra_ids`` (ground-truth identities
that were followed by more than one predicted ID).
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

GT_FORMAT = "tatic-identity-gt"
GT_VERSION = 1
DEFAULT_ENTITY_TYPES = ("player", "referee")
HOTA_ALPHAS = np.arange(0.05, 0.99, 0.05)
_EPS = float(np.finfo(float).eps)
_BIG = 1e10
MAX_REPORTED_MERGES = 50
DEFAULT_MAX_DISTANCE_M = 5.0
DEFAULT_ID_SIMILARITY = 0.5
DEFAULT_MIN_FRAMES = 5


class IdentityMetricsError(ValueError):
    """Invalid ground truth, tracking or configuration."""


@dataclass(frozen=True, slots=True)
class Point:
    """One entity in one frame: an ID, a pitch position in metres and optionally a box."""

    identity: str
    x: float
    y: float
    box: tuple[float, float, float, float] | None = None


@dataclass(frozen=True, slots=True)
class Segment:
    segment_id: str
    start_frame: int
    end_frame: int
    frames: dict[int, list[Point]]


@dataclass(frozen=True, slots=True)
class GroundTruth:
    segments: list[Segment]
    clip: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class MetricsConfig:
    max_distance_m: float = 5.0
    id_similarity: float = 0.5
    min_frames: int = 5
    similarity: str = "distance"

    def __post_init__(self) -> None:
        if not (math.isfinite(self.max_distance_m) and self.max_distance_m > 0):
            raise IdentityMetricsError("max_distance_m must be a positive number")
        if not 0 < self.id_similarity <= 1:
            raise IdentityMetricsError("id_similarity must be in (0, 1]")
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


def _number(value: Any, where: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        raise IdentityMetricsError(f"{where} must be a finite number")
    return float(value)


def _frame_id(value: Any, where: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise IdentityMetricsError(f"{where} must be an integer")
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


def parse_ground_truth(payload: Mapping[str, Any]) -> GroundTruth:
    """Validate a ground-truth document (format in ``docs/identity-evaluation.md``)."""
    if not isinstance(payload, Mapping):
        raise IdentityMetricsError("ground truth must be a JSON object")
    if payload.get("format") != GT_FORMAT:
        raise IdentityMetricsError(f"format must be {GT_FORMAT!r}")
    if payload.get("version") != GT_VERSION:
        raise IdentityMetricsError(f"version must be {GT_VERSION}")
    raw_segments = payload.get("segments")
    if not isinstance(raw_segments, list) or not raw_segments:
        raise IdentityMetricsError("segments must be a non-empty list")
    segments: list[Segment] = []
    seen_names: set[str] = set()
    for index, raw in enumerate(raw_segments):
        where = f"segments[{index}]"
        if not isinstance(raw, Mapping):
            raise IdentityMetricsError(f"{where} must be an object")
        name = raw.get("segment_id")
        if not isinstance(name, str) or not name or name in seen_names:
            raise IdentityMetricsError(f"{where}.segment_id must be a unique non-empty string")
        seen_names.add(name)
        start = _frame_id(raw.get("start_frame"), f"{where}.start_frame")
        end = _frame_id(raw.get("end_frame"), f"{where}.end_frame")
        if end < start:
            raise IdentityMetricsError(f"{where}: end_frame is before start_frame")
        frames: dict[int, list[Point]] = {}
        for k, frame in enumerate(raw.get("frames") or []):
            fwhere = f"{where}.frames[{k}]"
            if not isinstance(frame, Mapping):
                raise IdentityMetricsError(f"{fwhere} must be an object")
            frame_id = _frame_id(frame.get("frame_id"), f"{fwhere}.frame_id")
            if not start <= frame_id <= end:
                raise IdentityMetricsError(f"{fwhere}: frame {frame_id} is outside the segment")
            if frame_id in frames:
                raise IdentityMetricsError(f"{fwhere}: duplicate frame {frame_id}")
            points: list[Point] = []
            ids: set[str] = set()
            for e, entity in enumerate(frame.get("entities") or []):
                ewhere = f"{fwhere}.entities[{e}]"
                if not isinstance(entity, Mapping):
                    raise IdentityMetricsError(f"{ewhere} must be an object")
                gt_id = entity.get("gt_id")
                if isinstance(gt_id, bool) or not isinstance(gt_id, str | int) or gt_id == "":
                    raise IdentityMetricsError(f"{ewhere}.gt_id must be a non-empty string or int")
                gt_id = str(gt_id)
                if gt_id in ids:
                    raise IdentityMetricsError(f"{ewhere}: gt_id {gt_id!r} repeated in the frame")
                ids.add(gt_id)
                box = _box(entity.get("box"), f"{ewhere}.box")
                has_xy = "x" in entity and "y" in entity
                if not has_xy and box is None:
                    raise IdentityMetricsError(f"{ewhere} needs x and y (metres) or a box")
                x = _number(entity["x"], f"{ewhere}.x") if has_xy else math.nan
                y = _number(entity["y"], f"{ewhere}.y") if has_xy else math.nan
                points.append(Point(gt_id, x, y, box))
            frames[frame_id] = points
        segments.append(Segment(name, start, end, frames))
    clip = payload.get("clip")
    return GroundTruth(segments, dict(clip) if isinstance(clip, Mapping) else {})


def load_ground_truth(path: str | Path) -> GroundTruth:
    with open(path, encoding="utf-8") as handle:
        return parse_ground_truth(json.load(handle))


def tracking_from_payload(
    payload: Mapping[str, Any], entity_types: Iterable[str] = DEFAULT_ENTITY_TYPES
) -> dict[int, list[Point]]:
    """Read a ``tracking.json`` v1 payload: ``frames[].entities[]`` with id, type, x, y."""
    types = frozenset(entity_types)
    frames = payload.get("frames") if isinstance(payload, Mapping) else None
    if not isinstance(frames, list):
        raise IdentityMetricsError("tracking must have a 'frames' list")
    result: dict[int, list[Point]] = {}
    for k, frame in enumerate(frames):
        frame_id = _frame_id(frame.get("frame_id"), f"frames[{k}].frame_id")
        if frame_id in result:
            raise IdentityMetricsError(f"frames[{k}]: duplicate frame {frame_id}")
        points: list[Point] = []
        ids: set[str] = set()
        for e, entity in enumerate(frame.get("entities") or []):
            if entity.get("type") not in types:
                continue
            identity = str(entity.get("id"))
            if identity in ids:
                raise IdentityMetricsError(
                    f"frames[{k}].entities[{e}]: id {identity} repeated in frame {frame_id}"
                )
            ids.add(identity)
            box = _box(entity.get("box"), f"frames[{k}].entities[{e}].box")
            x = _number(entity.get("x"), f"frames[{k}].entities[{e}].x")
            y = _number(entity.get("y"), f"frames[{k}].entities[{e}].y")
            points.append(Point(identity, x, y, box))
        result[frame_id] = points
    return result


def load_tracking(
    path: str | Path, entity_types: Iterable[str] = DEFAULT_ENTITY_TYPES
) -> dict[int, list[Point]]:
    with open(path, encoding="utf-8") as handle:
        return tracking_from_payload(json.load(handle), entity_types)


def tracking_from_entities(frames: Mapping[int, Iterable[Any]]) -> dict[int, list[Point]]:
    """Adapter for tracker output: objects with ``tracker_id``, ``x_metres`` and ``y_metres``
    (``EntityObservation`` in ``exporter.py``), grouped by frame."""
    return {
        frame_id: [Point(str(e.tracker_id), float(e.x_metres), float(e.y_metres)) for e in items]
        for frame_id, items in frames.items()
    }


# ---------------------------------------------------------------------------
# Per-sequence metrics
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
    if any(math.isnan(p.x) for p in gt):
        raise IdentityMetricsError("similarity='distance' needs x and y on every entity")
    ga = np.array([(p.x, p.y) for p in gt], dtype=float)
    pb = np.array([(p.x, p.y) for p in pred], dtype=float)
    dist = np.linalg.norm(ga[:, None, :] - pb[None, :, :], axis=2)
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


def _build_sequence(
    frame_ids: Sequence[int],
    gt_frames: Mapping[int, Sequence[Point]],
    tracking: Mapping[int, Sequence[Point]],
    cfg: MetricsConfig,
) -> _Sequence:
    gt_index: dict[str, int] = {}
    tr_index: dict[str, int] = {}
    seq = _Sequence([], [], [], [], [], 0, 0)
    for frame_id in frame_ids:
        gt = gt_frames.get(frame_id, [])
        pred = tracking.get(frame_id, [])
        g = np.array([gt_index.setdefault(p.identity, len(gt_index)) for p in gt], dtype=int)
        t = np.array([tr_index.setdefault(p.identity, len(tr_index)) for p in pred], dtype=int)
        seq.gt_ids.append(g)
        seq.tracker_ids.append(t)
        seq.similarity.append(_similarity(gt, pred, cfg))
        seq.num_gt_dets += len(gt)
        seq.num_tracker_dets += len(pred)
    seq.gt_names = list(gt_index)
    seq.tracker_names = list(tr_index)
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


def _clear(seq: _Sequence, cfg: MetricsConfig) -> dict[str, Any]:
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
    prev_step_tracker = np.full(ng, -1)  # tracker ID in the previous timestep
    tracker_last_gt = np.full(nt, -1)  # last GT identity of each tracker ID
    present_before = np.zeros(ng, dtype=bool)  # GT identities present in the previous timestep
    for g_ids, t_ids, sim in zip(seq.gt_ids, seq.tracker_ids, seq.similarity, strict=True):
        if len(g_ids) == 0:
            res["CLR_FP"] += len(t_ids)
            prev_step_tracker[:] = -1
            present_before[:] = False
            continue
        if len(t_ids) == 0:
            res["CLR_FN"] += len(g_ids)
            prev_step_tracker[:] = -1
            present_before[:] = False
            present_before[g_ids] = True
            continue
        continuing = t_ids[None, :] == prev_step_tracker[g_ids[:, None]]
        score = 1000.0 * continuing + sim
        score[sim < cfg.id_similarity - _EPS] = 0.0
        rows, cols = linear_sum_assignment(-score)
        keep = score[rows, cols] > _EPS
        rows, cols = rows[keep], cols[keep]
        m_gt, m_tr = g_ids[rows], t_ids[cols]

        previous = prev_tracker[m_gt]
        res["IDSW"] += int(np.sum((previous >= 0) & (previous != m_tr)))
        before = tracker_last_gt[m_tr]
        res["id_transfers"] += int(np.sum((before >= 0) & (before != m_gt)))
        tracker_last_gt[m_tr] = m_gt
        pair_frames[m_gt, m_tr] += 1

        # An interruption: tracked before, present but not matched in the previous timestep.
        resumed = (prev_step_tracker[m_gt] < 0) & (previous >= 0) & present_before[m_gt]
        res["Frag"] += int(np.sum(resumed))
        present_before[:] = False
        present_before[g_ids] = True
        prev_tracker[m_gt] = m_tr
        prev_step_tracker[:] = -1
        prev_step_tracker[m_gt] = m_tr

        res["CLR_TP"] += len(rows)
        res["CLR_FN"] += len(g_ids) - len(rows)
        res["CLR_FP"] += len(t_ids) - len(rows)
        if len(rows):
            res["MOTP_sum"] += float(sim[rows, cols].sum())
    return {**res, "_pair_frames": pair_frames}


def _identity_errors(seq: _Sequence, pair_frames: np.ndarray, cfg: MetricsConfig) -> dict[str, Any]:
    solid = pair_frames >= cfg.min_frames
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
) -> dict[str, Any]:
    """Metrics for one sequence of frames with its own set of ground-truth identities."""
    cfg = config or MetricsConfig()
    seq = _build_sequence(frame_ids, gt_frames, tracking, cfg)
    hota = _hota(seq)
    ident = _identity(seq, cfg)
    clear = _clear(seq, cfg)
    pair_frames = clear.pop("_pair_frames")
    return {
        "frames": len(frame_ids),
        "gt_detections": seq.num_gt_dets,
        "tracker_detections": seq.num_tracker_dets,
        "gt_ids": len(seq.gt_names),
        "tracker_ids": len(seq.tracker_names),
        "_hota": hota,
        "_identity": ident,
        "_clear": clear,
        "_errors": _identity_errors(seq, pair_frames, cfg),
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
        "HOTA": _hota_report(hota),
        "Identity": _identity_report(ident),
        "CLEAR": _counts_report(clear, errors),
    }


def _evaluate_segments(
    ground_truth: GroundTruth, tracking: Mapping[int, Sequence[Point]], cfg: MetricsConfig
) -> list[dict[str, Any]]:
    return [
        evaluate_sequence(range(seg.start_frame, seg.end_frame + 1), seg.frames, tracking, cfg)
        for seg in ground_truth.segments
    ]


def tracking_from_ground_truth(ground_truth: GroundTruth) -> dict[int, list[Point]]:
    """Read a ground truth as if it were a tracking: used to compare two annotators.

    Segments never share frames, so their frames can be merged into one mapping.
    """
    frames: dict[int, list[Point]] = {}
    for segment in ground_truth.segments:
        for frame_id, points in segment.frames.items():
            frames.setdefault(frame_id, []).extend(points)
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


def bootstrap_intervals(
    ground_truth: GroundTruth,
    tracking: Mapping[int, Sequence[Point]],
    config: MetricsConfig | None = None,
    *,
    samples: int = 1000,
    seed: int = 0,
    level: float = 0.95,
) -> dict[str, Any]:
    """Percentile bootstrap over segments (the unit of independence), pooled like ``evaluate``.

    With a handful of segments the interval is wide, and that is the point: it tells how much
    of a difference between two trackers could come from the choice of segments.
    """
    if samples < 1 or not 0 < level < 1:
        raise IdentityMetricsError("samples must be >= 1 and level in (0, 1)")
    parts = _evaluate_segments(ground_truth, tracking, config or MetricsConfig())
    rng = np.random.default_rng(seed)
    draws: dict[str, list[float]] = {name: [] for name in _BOOTSTRAP_FIELDS}
    for _ in range(samples):
        picked = rng.integers(0, len(parts), len(parts))
        report = _report([parts[i] for i in picked])
        for name, getter in _BOOTSTRAP_FIELDS.items():
            draws[name].append(float(getter(report)))
    low, high = (1 - level) / 2 * 100, (1 + level) / 2 * 100
    return {
        "samples": samples,
        "segments": len(parts),
        "level": level,
        "intervals": {
            name: [float(np.percentile(v, low)), float(np.percentile(v, high))]
            for name, v in draws.items()
        },
    }


def evaluate(
    ground_truth: GroundTruth,
    tracking: Mapping[int, Sequence[Point]],
    config: MetricsConfig | None = None,
) -> dict[str, Any]:
    """Evaluate a tracking against a ground truth, per segment and pooled for the clip.

    Every segment is a TrackEval "sequence": its ground-truth identities are local to it, and
    only its frames are scored (tracker output elsewhere is ignored). The clip numbers pool
    the segments the way TrackEval combines sequences (sums of counts, detections-weighted
    association scores).
    """
    cfg = config or MetricsConfig()
    parts = _evaluate_segments(ground_truth, tracking, cfg)
    segments: list[dict[str, Any]] = []
    for seg, part in zip(ground_truth.segments, parts, strict=True):
        report = _report([part])
        report["segment_id"] = seg.segment_id
        report["start_frame"] = seg.start_frame
        report["end_frame"] = seg.end_frame
        report["false_merges"] = part["_errors"]["false_merges"]
        segments.append(report)
    clip = _report(parts)
    clip["false_merges"] = [
        {"segment_id": s["segment_id"], **m} for s in segments for m in s["false_merges"]
    ][:MAX_REPORTED_MERGES]
    return {
        "config": {
            "max_distance_m": cfg.max_distance_m,
            "id_similarity": cfg.id_similarity,
            "id_match_distance_m": cfg.id_distance_m if cfg.similarity == "distance" else None,
            "min_frames": cfg.min_frames,
            "similarity": cfg.similarity,
        },
        "clip": clip,
        "segments": segments,
    }


def format_summary(result: Mapping[str, Any]) -> str:
    clip = result["clip"]
    h, i, c = clip["HOTA"], clip["Identity"], clip["CLEAR"]
    return "\n".join(
        [
            f"frames {clip['frames']}  gt detections {clip['gt_detections']}  "
            f"tracker detections {clip['tracker_detections']}",
            f"HOTA {h['HOTA']:.4f}  DetA {h['DetA']:.4f}  AssA {h['AssA']:.4f}  "
            f"LocA {h['LocA']:.4f}",
            f"IDF1 {i['IDF1']:.4f}  IDP {i['IDP']:.4f}  IDR {i['IDR']:.4f}",
            f"IDSW {c['IDSW']}  Frag {c['Frag']}  ID transfers {c['id_transfers']}  "
            f"false-merge IDs {c['false_merge_ids']}  extra IDs {c['extra_ids']}  "
            f"MOTA {c['MOTA']:.4f}",
        ]
        + [
            f"95% interval {name}: {low:.4f} to {high:.4f}"
            for name, (low, high) in result.get("bootstrap", {}).get("intervals", {}).items()
        ]
    )


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--gt", type=Path, required=True, help="Identity ground-truth JSON")
    parser.add_argument("--tracking", type=Path, required=True, help="tracking.json (v1)")
    parser.add_argument("--output", type=Path, help="Write the full report as JSON")
    parser.add_argument("--max-distance-m", type=float, default=DEFAULT_MAX_DISTANCE_M)
    parser.add_argument("--id-similarity", type=float, default=DEFAULT_ID_SIMILARITY)
    parser.add_argument(
        "--bootstrap",
        type=int,
        default=0,
        metavar="N",
        help="Add 95%% intervals from N bootstrap resamples of the segments",
    )
    parser.add_argument("--min-frames", type=int, default=DEFAULT_MIN_FRAMES)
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
        config = MetricsConfig(args.max_distance_m, args.id_similarity, args.min_frames)
        ground_truth = load_ground_truth(args.gt)
        tracking = load_tracking(args.tracking, args.entity_types)
        result = evaluate(ground_truth, tracking, config)
        if args.bootstrap:
            result["bootstrap"] = bootstrap_intervals(
                ground_truth, tracking, config, samples=args.bootstrap
            )
    except (OSError, json.JSONDecodeError, IdentityMetricsError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2
    print(format_summary(result))
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
