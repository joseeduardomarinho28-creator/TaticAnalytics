"""Chance baselines for spatial hit-within-distance and team-separation evaluations (TA-186).

When players cluster in a small region of the pitch, a naive "percentage of detections within
threshold_m of ground truth" can look high even for random positions. This module computes a
seeded chance baseline on the same data so every reported proportion can be read alongside its
distance threshold, denominator, chance baseline, and margin over baseline.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from typing import Any

import numpy as np

DEFAULT_BASELINE_SEED = 0
DEFAULT_BASELINE_TRIALS = 20
SPATIAL_BASELINE_METHOD = "uniform_in_segment_gt_bbox"
TEAM_BASELINE_METHOD = "random_balanced_binary_best_permutation"
_FAR = 1e6


def _default_assign(cost: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    from identity_metrics import linear_sum_assignment

    return linear_sum_assignment(cost)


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
    cost = np.where(dist <= threshold_m, dist, _FAR)
    assign = assign_fn or _default_assign
    rows, cols = assign(cost)
    return int(np.sum(dist[rows, cols] <= threshold_m))


def position_hit_chance_matches(
    gt_frames: Sequence[Sequence[tuple[float, float]]],
    pred_counts: Sequence[int],
    threshold_m: float,
    *,
    trials: int = DEFAULT_BASELINE_TRIALS,
    seed: int = DEFAULT_BASELINE_SEED,
    assign_fn: Callable[[np.ndarray], tuple[np.ndarray, np.ndarray]] | None = None,
) -> float:
    """Mean matched count over ``trials`` random draws inside the segment's GT bounding box.

    For each trial and each frame, draws ``pred_counts[i]`` synthetic positions uniformly inside
    the axis-aligned bounding box of all ground-truth positions in ``gt_frames``, then counts
    one-to-one matches within ``threshold_m``.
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
        return 0.0
    min_x, max_x, min_y, max_y = envelope
    gt_arrays = [
        np.array(frame, dtype=float) if frame else np.empty((0, 2), dtype=float)
        for frame in gt_frames
    ]
    rng = np.random.default_rng(seed)
    total_matches = 0
    for _ in range(trials):
        for gt_xy, count in zip(gt_arrays, pred_counts, strict=True):
            if count <= 0 or len(gt_xy) == 0:
                continue
            xs = rng.uniform(min_x, max_x, size=count)
            ys = rng.uniform(min_y, max_y, size=count)
            pred_xy = np.column_stack((xs, ys))
            total_matches += count_distance_matches(
                gt_xy, pred_xy, threshold_m, assign_fn=assign_fn
            )
    return total_matches / trials


def build_position_baseline_report(
    *,
    measure: str,
    threshold_m: float | None,
    denominator: int,
    observed_hits: float | None,
    chance_hits: float | None,
    seed: int = DEFAULT_BASELINE_SEED,
    trials: int = DEFAULT_BASELINE_TRIALS,
    method: str = SPATIAL_BASELINE_METHOD,
    status: str = "ok",
    hit_multiplier: float = 1.0,
) -> dict[str, Any]:
    """Assemble a standardized chance-baseline report dict."""
    if status != "ok" or denominator <= 0 or observed_hits is None or chance_hits is None:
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
            "margin_over_baseline": None,
            "method": method if status == "ok" else None,
            "seed": seed if status == "ok" else None,
            "trials": trials if status == "ok" else None,
            "status": status if status != "ok" else "undefined: zero denominator",
        }
    observed = (hit_multiplier * observed_hits) / denominator
    chance = (hit_multiplier * chance_hits) / denominator
    return {
        "measure": measure,
        "threshold_m": threshold_m,
        "denominator": denominator,
        "observed": observed,
        "chance_baseline": chance,
        "margin_over_baseline": observed - chance,
        "method": method,
        "seed": seed,
        "trials": trials,
        "status": "ok",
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
    """Evaluate 2-team label separation with a seeded chance baseline.

    Because unsupervised team IDs (1 and 2) are arbitrary up to a global swap, both the observed
    accuracy and the chance baseline use the best of the two label permutations.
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
    chance_scores = [_best_two_team_accuracy(gt, rng.integers(1, 3, size=n)) for _ in range(trials)]
    chance = float(np.mean(chance_scores))
    return {
        "measure": "team_separation_accuracy",
        "threshold_m": None,
        "denominator": n,
        "observed": observed,
        "chance_baseline": chance,
        "margin_over_baseline": observed - chance,
        "method": TEAM_BASELINE_METHOD,
        "seed": seed,
        "trials": trials,
        "status": "ok",
    }
