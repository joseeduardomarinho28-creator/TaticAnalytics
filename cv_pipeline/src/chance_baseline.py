"""Chance baselines for spatial hit-within-distance and team-separation evaluations (TA-186).

When players cluster in a small region of the pitch, a naive "percentage of detections within
threshold_m of ground truth" can look high even for random positions. This module computes a
seeded chance baseline on the same data so every reported proportion can be read alongside its
distance threshold, denominator, chance baseline, standard error, and margin over baseline.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from typing import Any

import numpy as np

DEFAULT_BASELINE_SEED = 0
DEFAULT_BASELINE_TRIALS = 50
SPATIAL_BASELINE_METHOD = "empirical_gt_pool"
UNIFORM_BBOX_METHOD = "uniform_in_segment_gt_bbox"
TEAM_BASELINE_METHOD = "random_permutation_of_predicted_labels_best_mapping"
_FAR = 1e6


def _default_assign(cost: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    from identity_metrics import linear_sum_assignment

    return linear_sum_assignment(cost)


def _standard_error(values: np.ndarray) -> float:
    if len(values) <= 1:
        return 0.0
    return float(np.std(values, ddof=1) / math.sqrt(len(values)))


def spatial_envelope(
    gt_frames: Sequence[Sequence[tuple[float, float]]],
) -> tuple[float, float, float, float] | None:
    """Return ``(min_x, max_x, min_y, max_y)`` over all GT points, or ``None`` if empty."""
    xs: list[float] = []
    ys: list[float] = []
    for frame in gt_frames:
        for x, y in frame:
            if math.isfinite(x) and math.isfinite(y):
                xs.append(float(x))
                ys.append(float(y))
    if not xs:
        return None
    return (min(xs), max(xs), min(ys), max(ys))


def count_distance_matches(
    gt_xy: np.ndarray,
    pred_xy: np.ndarray,
    threshold_m: float,
    *,
    assign_fn: Callable[[np.ndarray], tuple[np.ndarray, np.ndarray]] | None = None,
) -> int:
    """Count one-to-one matches within ``threshold_m`` (inclusive) via Hungarian assignment."""
    if len(gt_xy) == 0 or len(pred_xy) == 0:
        return 0
    delta = gt_xy[:, None, :] - pred_xy[None, :, :]
    dist = np.hypot(delta[..., 0], delta[..., 1])
    within = dist <= threshold_m
    if not np.any(within):
        return 0
    if len(gt_xy) == 1 or len(pred_xy) == 1:
        return 1
    cost = np.where(within, dist, _FAR)
    assign = assign_fn or _default_assign
    rows, cols = assign(cost)
    return int(np.sum(within[rows, cols]))


def position_hit_chance_trials(
    gt_frames: Sequence[Sequence[tuple[float, float]]],
    pred_counts: Sequence[int],
    threshold_m: float,
    *,
    trials: int = DEFAULT_BASELINE_TRIALS,
    seed: int = DEFAULT_BASELINE_SEED,
    assign_fn: Callable[[np.ndarray], tuple[np.ndarray, np.ndarray]] | None = None,
) -> tuple[np.ndarray | None, np.ndarray]:
    """Per-trial matched counts for both the leave-one-frame-out GT pool and uniform-bbox nulls.

    Primary null (``empirical_gt_pool``): for each frame ``i``, pools all finite GT positions from
    all *other* frames ``j != i`` in the segment and draws ``pred_counts[i]`` synthetic positions
    with replacement from that pool (excluding frame ``i`` to prevent same-frame zero-distance
    leakage). Returns ``None`` for the empirical array when fewer than two frames have GT points.

    Secondary null (``uniform_in_segment_gt_bbox``): draws ``pred_counts[i]`` synthetic positions
    uniformly inside the segment's axis-aligned GT bounding box.
    """
    if len(gt_frames) != len(pred_counts):
        raise ValueError("gt_frames and pred_counts must have the same length")
    if isinstance(trials, bool) or not isinstance(trials, int) or trials < 1:
        raise ValueError("trials must be an integer >= 1")
    if (
        isinstance(threshold_m, bool)
        or not isinstance(threshold_m, int | float)
        or not math.isfinite(threshold_m)
        or threshold_m <= 0
    ):
        raise ValueError("threshold_m must be a finite positive number")
    envelope = spatial_envelope(gt_frames)
    if envelope is None:
        zeros = np.zeros(trials, dtype=float)
        return zeros, zeros.copy()

    min_x, max_x, min_y, max_y = envelope
    gt_arrays = [
        np.array(frame, dtype=float) if frame else np.empty((0, 2), dtype=float)
        for frame in gt_frames
    ]
    non_empty_indices = [idx for idx, arr in enumerate(gt_arrays) if len(arr) > 0]
    has_lofo_pool = len(non_empty_indices) >= 2
    other_pools: list[np.ndarray | None] = []
    for idx in range(len(gt_arrays)):
        others = [gt_arrays[j] for j in non_empty_indices if j != idx]
        other_pools.append(np.vstack(others) if others else None)

    rng = np.random.default_rng(seed)
    emp_hits: np.ndarray | None = np.zeros(trials, dtype=float) if has_lofo_pool else None
    bbox_hits = np.zeros(trials, dtype=float)

    for t in range(trials):
        e_total = 0
        b_total = 0
        for idx, (gt_xy, count) in enumerate(zip(gt_arrays, pred_counts, strict=True)):
            if count <= 0 or len(gt_xy) == 0:
                continue
            pool = other_pools[idx]
            if emp_hits is not None and pool is not None:
                emp_idx = rng.integers(0, len(pool), size=count)
                emp_pred = pool[emp_idx]
                e_total += count_distance_matches(gt_xy, emp_pred, threshold_m, assign_fn=assign_fn)

            xs = rng.uniform(min_x, max_x, size=count)
            ys = rng.uniform(min_y, max_y, size=count)
            bbox_pred = np.column_stack((xs, ys))
            b_total += count_distance_matches(gt_xy, bbox_pred, threshold_m, assign_fn=assign_fn)
        if emp_hits is not None:
            emp_hits[t] = e_total
        bbox_hits[t] = b_total

    return emp_hits, bbox_hits


def position_hit_chance_matches(
    gt_frames: Sequence[Sequence[tuple[float, float]]],
    pred_counts: Sequence[int],
    threshold_m: float,
    *,
    trials: int = DEFAULT_BASELINE_TRIALS,
    seed: int = DEFAULT_BASELINE_SEED,
    assign_fn: Callable[[np.ndarray], tuple[np.ndarray, np.ndarray]] | None = None,
) -> float | None:
    """Mean matched count over ``trials`` draws from the leave-one-frame-out GT pool."""
    emp_hits, _ = position_hit_chance_trials(
        gt_frames,
        pred_counts,
        threshold_m,
        trials=trials,
        seed=seed,
        assign_fn=assign_fn,
    )
    return None if emp_hits is None else float(np.mean(emp_hits))


def build_position_baseline_report(
    *,
    measure: str,
    threshold_m: float | None,
    denominator: int,
    observed_hits: float | None,
    chance_trial_hits: np.ndarray | None,
    uniform_bbox_trial_hits: np.ndarray | None = None,
    seed: int = DEFAULT_BASELINE_SEED,
    trials: int = DEFAULT_BASELINE_TRIALS,
    method: str = SPATIAL_BASELINE_METHOD,
    status: str = "ok",
    hit_multiplier: float = 1.0,
    excluded_single_frame_segments: int = 0,
) -> dict[str, Any]:
    """Assemble a standardized chance-baseline report dict."""
    note = (
        f"{excluded_single_frame_segments} single-frame segment(s) excluded from empirical pool"
        if excluded_single_frame_segments > 0
        else None
    )
    if status != "ok" or denominator <= 0 or observed_hits is None:
        observed = (
            None
            if observed_hits is None or denominator <= 0
            else (hit_multiplier * observed_hits) / denominator
        )
        return {
            "measure": measure,
            "threshold_m": threshold_m,
            "denominator": denominator,
            "observed": observed,
            "chance_baseline": None,
            "standard_error": None,
            "margin_over_baseline": None,
            "uniform_bbox_baseline": None,
            "uniform_bbox_margin": None,
            "method": method if status == "ok" else None,
            "seed": seed if status == "ok" else None,
            "trials": trials if status == "ok" else None,
            "status": status if status != "ok" else "undefined: zero denominator",
            "excluded_single_frame_segments": excluded_single_frame_segments,
            "note": note,
        }
    observed = (hit_multiplier * observed_hits) / denominator
    bbox_baseline: float | None = None
    bbox_margin: float | None = None
    if uniform_bbox_trial_hits is not None:
        bbox_rates = (hit_multiplier * uniform_bbox_trial_hits) / denominator
        bbox_baseline = float(np.mean(bbox_rates))
        bbox_margin = observed - bbox_baseline

    if chance_trial_hits is None:
        return {
            "measure": measure,
            "threshold_m": threshold_m,
            "denominator": denominator,
            "observed": observed,
            "chance_baseline": None,
            "standard_error": None,
            "margin_over_baseline": None,
            "uniform_bbox_baseline": bbox_baseline,
            "uniform_bbox_margin": bbox_margin,
            "method": method,
            "seed": seed,
            "trials": trials,
            "status": "undefined: single-frame pool",
            "excluded_single_frame_segments": excluded_single_frame_segments,
            "note": note,
        }

    emp_rates = (hit_multiplier * chance_trial_hits) / denominator
    chance = float(np.mean(emp_rates))
    se = _standard_error(emp_rates)

    return {
        "measure": measure,
        "threshold_m": threshold_m,
        "denominator": denominator,
        "observed": observed,
        "chance_baseline": chance,
        "standard_error": se,
        "margin_over_baseline": observed - chance,
        "uniform_bbox_baseline": bbox_baseline,
        "uniform_bbox_margin": bbox_margin,
        "method": method,
        "seed": seed,
        "trials": trials,
        "status": "ok",
        "excluded_single_frame_segments": excluded_single_frame_segments,
        "note": note,
    }


def _best_two_team_accuracy(gt: np.ndarray, pred: np.ndarray) -> float:
    """Best accuracy over the two possible team-ID permutations (1<->1 or 1<->2)."""
    direct = float(np.mean(gt == pred))
    swapped = float(np.mean(gt != pred))
    return max(direct, swapped)


def evaluate_team_separation(
    ground_truth_teams: Sequence[int],
    predicted_teams: Sequence[int],
    *,
    trials: int = DEFAULT_BASELINE_TRIALS,
    seed: int = DEFAULT_BASELINE_SEED,
) -> dict[str, Any]:
    """Evaluate 2-team label separation with a permutation chance baseline.

    Because unsupervised team IDs (1 and 2) are arbitrary up to a global swap, both the observed
    accuracy and the chance baseline take the best of the two label mappings. The null draws
    random permutations of the observed ``predicted_teams`` vector, preserving its exact marginal
    label counts.
    """
    if len(ground_truth_teams) != len(predicted_teams):
        raise ValueError("ground_truth_teams and predicted_teams must have the same length")
    if isinstance(trials, bool) or not isinstance(trials, int) or trials < 1:
        raise ValueError("trials must be an integer >= 1")
    for label in (*ground_truth_teams, *predicted_teams):
        if isinstance(label, bool) or label not in (1, 2):
            raise ValueError("team labels must be 1 or 2")
    n = len(ground_truth_teams)
    if n == 0:
        return {
            "measure": "team_separation_accuracy",
            "threshold_m": None,
            "denominator": 0,
            "observed": None,
            "chance_baseline": None,
            "standard_error": None,
            "margin_over_baseline": None,
            "method": TEAM_BASELINE_METHOD,
            "seed": seed,
            "trials": trials,
            "status": "undefined: zero denominator",
        }
    gt = np.array(ground_truth_teams, dtype=int)
    pred = np.array(predicted_teams, dtype=int)
    observed = _best_two_team_accuracy(gt, pred)
    rng = np.random.default_rng(seed)
    chance_scores = np.array(
        [_best_two_team_accuracy(gt, rng.permutation(pred)) for _ in range(trials)],
        dtype=float,
    )
    chance = float(np.mean(chance_scores))
    return {
        "measure": "team_separation_accuracy",
        "threshold_m": None,
        "denominator": n,
        "observed": observed,
        "chance_baseline": chance,
        "standard_error": _standard_error(chance_scores),
        "margin_over_baseline": observed - chance,
        "method": TEAM_BASELINE_METHOD,
        "seed": seed,
        "trials": trials,
        "status": "ok",
    }
