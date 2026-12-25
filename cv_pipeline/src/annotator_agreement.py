"""Agreement between two annotators of identity ground truth: Cohen's kappa on same-person pairs.

Reproducible procedure (TA-151, see ``docs/guides/identity-evaluation.md``):

1. Both files must annotate the same segments (same ``segment_id``, ``start_frame``,
   ``end_frame`` and ``stratum``) and agree on shared clip metadata (such as video,
   calibration hashes and frame rate). Only ``visible`` entities are used; occluded ones are
   counted in the coverage. Every visible entity must carry finite ``x`` and ``y`` pitch
   coordinates.
2. Frames: in each segment, sampled frames are ``start_frame + k * step`` up to ``end_frame``,
   with ``step = floor(frame_rate + 0.5)`` (about one second, ties round up). Candidate pairs
   come from consecutive sampled frames, never across segments.
3. Common unit: the detections of the two annotators in a sampled frame are matched one to one by
   Hungarian assignment on the pitch distance, only pairs within ``match_distance_m`` count, ties
   follow the sorted annotator IDs (so the result does not depend on the order of the entities).
   A detection without partner is *not* a candidate; it is reported in the coverage figures
   (``matched_fraction``), which must be read together with kappa.
4. A candidate pair is a person ``i`` of the earlier frame and a person ``j`` of the later one,
   both matched in their frames, with the two positions within ``gate_m`` of each other in the
   positions of annotator A or of annotator B (a person cannot run farther than that in a
   second; the gate keeps the huge number of impossible negative pairs out of the table).
5. Each annotator labels the pair *same person* (same ID in both frames) or *different*. The 2x2
   table is ``both_same, a_same_b_diff, a_diff_b_same, both_diff``; the report gives the
   prevalence of "same" for each annotator, the raw agreement and kappa
   ``(po - pe) / (1 - pe)``.
6. Kappa is ``None`` with a ``kappa_status`` reason when there are no candidate pairs or when
   the expected agreement is 1 (both annotators always pick the same single label, i.e. every
   pair is ``both_same`` or every pair is ``both_diff``).
7. Uncertainty: percentile bootstrap over segments of the pooled table (descriptive, see
   ``identity_metrics.bootstrap_intervals``); draws with an undefined kappa are counted and
   skipped. Pooled agreement across mixed strata is conditional on the pilot's stratum mix;
   per-segment and per-stratum summaries are reported alongside it.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from chance_baseline import (
    DEFAULT_BASELINE_SEED,
    DEFAULT_BASELINE_TRIALS,
    build_position_baseline_report,
    position_hit_chance_trials,
)
from identity_metrics import (
    GroundTruth,
    IdentityMetricsError,
    Point,
    Segment,
    _bootstrap_warnings,
    linear_sum_assignment,
    percentile_interval,
)

DEFAULT_MATCH_DISTANCE_M = 2.5
DEFAULT_GATE_M = 8.0
_FAR = 1e6


_CLIP_SHARED_KEYS = (
    "video",
    "video_name",
    "video_sha256",
    "calibration_file",
    "calibration_sha256",
    "frame_rate",
    "transform",
    "position_transform",
    "anchor",
    "position_anchor",
)


def _visible(segment: Segment, frame: int) -> tuple[list[Point], int]:
    points = sorted(segment.frames[frame], key=lambda p: p.identity)
    visible = [p for p in points if p.state == "visible"]
    for p in visible:
        if not (math.isfinite(p.x) and math.isfinite(p.y)):
            raise IdentityMetricsError(
                f"segment {segment.segment_id!r}, frame {frame}: annotator agreement requires "
                "finite x and y pitch coordinates on every visible entity"
            )
    return visible, len(points) - len(visible)


def _match(a: list[Point], b: list[Point], tolerance: float) -> list[tuple[Point, Point]]:
    for p in (*a, *b):
        if not (math.isfinite(p.x) and math.isfinite(p.y)):
            raise IdentityMetricsError(
                "annotator agreement requires finite x and y pitch coordinates "
                "on every visible entity"
            )
    if not a or not b:
        return []
    ga = np.array([(p.x, p.y) for p in a])
    gb = np.array([(p.x, p.y) for p in b])
    delta = ga[:, None, :] - gb[None, :, :]
    dist = np.hypot(delta[..., 0], delta[..., 1])
    rows, cols = linear_sum_assignment(np.where(dist <= tolerance, dist, _FAR))
    return [(a[r], b[c]) for r, c in zip(rows, cols, strict=True) if dist[r, c] <= tolerance]


def _distance(p: Point, q: Point) -> float:
    return math.hypot(p.x - q.x, p.y - q.y)


def kappa_from_table(both_same: int, a_only: int, b_only: int, both_diff: int) -> dict[str, Any]:
    """Cohen's kappa and companion figures for the 2x2 table (policy for undefined: ``None``)."""
    n = both_same + a_only + b_only + both_diff
    result: dict[str, Any] = {
        "pairs": n,
        "table": {
            "both_same": both_same,
            "a_same_b_diff": a_only,
            "a_diff_b_same": b_only,
            "both_diff": both_diff,
        },
        "prevalence_same_a": None,
        "prevalence_same_b": None,
        "observed_agreement": None,
        "expected_agreement": None,
        "kappa": None,
        "kappa_status": "ok",
    }
    if n == 0:
        result["kappa_status"] = "undefined: no candidate pairs"
        return result
    same_a, same_b = both_same + a_only, both_same + b_only
    observed = (both_same + both_diff) / n
    expected = (same_a * same_b + (n - same_a) * (n - same_b)) / (n * n)
    result.update(
        prevalence_same_a=same_a / n,
        prevalence_same_b=same_b / n,
        observed_agreement=observed,
        expected_agreement=expected,
    )
    if expected >= 1.0:
        result["kappa_status"] = "undefined: expected agreement is 1"
        return result
    result["kappa"] = (observed - expected) / (1.0 - expected)
    return result


def _segment_agreement(
    seg_a: Segment,
    seg_b: Segment,
    step: int,
    tolerance: float,
    gate: float,
    *,
    baseline_trials: int = DEFAULT_BASELINE_TRIALS,
    baseline_seed: int = DEFAULT_BASELINE_SEED,
) -> dict[str, Any]:
    table = [0, 0, 0, 0]
    cover = {"sampled_frames": 0, "entities_a": 0, "entities_b": 0, "matched": 0}
    cover.update(occluded_a=0, occluded_b=0)
    gt_frames: list[list[tuple[float, float]]] = []
    pred_counts: list[int] = []
    previous: list[tuple[Point, Point]] | None = None
    for frame in range(seg_a.start_frame, seg_a.end_frame + 1, step):
        a, occ_a = _visible(seg_a, frame)
        b, occ_b = _visible(seg_b, frame)
        gt_frames.append([(p.x, p.y) for p in a])
        pred_counts.append(len(b))
        pairs = _match(a, b, tolerance)
        cover["sampled_frames"] += 1
        cover["entities_a"] += len(a)
        cover["entities_b"] += len(b)
        cover["matched"] += len(pairs)
        cover["occluded_a"] += occ_a
        cover["occluded_b"] += occ_b
        if previous is not None:
            for ea, eb in previous:
                for fa, fb in pairs:
                    if _distance(ea, fa) > gate and _distance(eb, fb) > gate:
                        continue
                    same_a = ea.identity == fa.identity
                    same_b = eb.identity == fb.identity
                    table[(0 if same_a else 2) + (0 if same_b else 1)] += 1
        previous = pairs
    total = cover["entities_a"] + cover["entities_b"]
    cover["matched_fraction"] = 2 * cover["matched"] / total if total else None
    emp_trials, bbox_trials = position_hit_chance_trials(
        gt_frames,
        pred_counts,
        tolerance,
        trials=baseline_trials,
        seed=baseline_seed,
        assign_fn=linear_sum_assignment,
    )
    baseline = build_position_baseline_report(
        measure="annotator_matched_fraction",
        threshold_m=tolerance,
        denominator=total,
        observed_hits=float(cover["matched"]),
        chance_trial_hits=emp_trials,
        uniform_bbox_trial_hits=bbox_trials,
        seed=baseline_seed,
        trials=baseline_trials,
        hit_multiplier=2.0,
    )
    return {
        "table": table,
        "coverage": cover,
        "emp_trials": emp_trials,
        "bbox_trials": bbox_trials,
        "position_match_baseline": baseline,
    }


def _pool_parts(
    parts: list[dict[str, Any]],
    *,
    tolerance: float,
    baseline_trials: int,
    baseline_seed: int,
) -> dict[str, Any]:
    tables = np.array([p["table"] for p in parts])
    pooled = kappa_from_table(*(int(v) for v in tables.sum(axis=0)))
    cover = {
        k: sum(p["coverage"][k] for p in parts)
        for k in parts[0]["coverage"]
        if k != "matched_fraction"
    }
    total = cover["entities_a"] + cover["entities_b"]
    cover["matched_fraction"] = 2 * cover["matched"] / total if total else None
    pooled["coverage"] = cover
    defined = [p for p in parts if p["emp_trials"] is not None]
    excluded = len(parts) - len(defined)
    if not defined:
        emp_trials = None
        bbox_trials = np.sum([p["bbox_trials"] for p in parts], axis=0)
        base_denom = total
        base_matched = float(cover["matched"])
    else:
        emp_trials = np.sum([p["emp_trials"] for p in defined], axis=0)
        bbox_trials = np.sum([p["bbox_trials"] for p in defined], axis=0)
        base_denom = sum(p["coverage"]["entities_a"] + p["coverage"]["entities_b"] for p in defined)
        base_matched = float(sum(p["coverage"]["matched"] for p in defined))
    pooled["position_match_baseline"] = build_position_baseline_report(
        measure="annotator_matched_fraction",
        threshold_m=tolerance,
        denominator=base_denom,
        observed_hits=base_matched,
        chance_trial_hits=emp_trials,
        uniform_bbox_trial_hits=bbox_trials,
        seed=baseline_seed,
        trials=baseline_trials,
        hit_multiplier=2.0,
        excluded_single_frame_segments=excluded,
    )
    return pooled


def _check_shared_clip(first: GroundTruth, second: GroundTruth) -> None:
    for key in _CLIP_SHARED_KEYS:
        if key in first.clip and key in second.clip and first.clip[key] != second.clip[key]:
            raise IdentityMetricsError(
                f"clip.{key} differs between annotations "
                f"({first.clip[key]!r} vs {second.clip[key]!r})"
            )


def annotator_agreement(
    first: GroundTruth,
    second: GroundTruth,
    *,
    frame_rate: float | None = None,
    match_distance_m: float = DEFAULT_MATCH_DISTANCE_M,
    gate_m: float = DEFAULT_GATE_M,
    samples: int = 1000,
    seed: int = 0,
    level: float = 0.95,
    baseline_trials: int = DEFAULT_BASELINE_TRIALS,
    baseline_seed: int = DEFAULT_BASELINE_SEED,
) -> dict[str, Any]:
    """Cohen's kappa on same-person pairs between two annotations of the same segments."""
    _check_shared_clip(first, second)
    rate = frame_rate if frame_rate is not None else first.clip.get("frame_rate")
    if (
        isinstance(rate, bool)
        or not isinstance(rate, int | float)
        or not math.isfinite(rate)
        or not rate > 0
    ):
        raise IdentityMetricsError("frame_rate must be a finite positive number (argument or clip)")
    if (
        isinstance(match_distance_m, bool)
        or not isinstance(match_distance_m, int | float)
        or not math.isfinite(match_distance_m)
        or not match_distance_m > 0
        or isinstance(gate_m, bool)
        or not isinstance(gate_m, int | float)
        or not math.isfinite(gate_m)
        or not gate_m > 0
    ):
        raise IdentityMetricsError("match_distance_m and gate_m must be finite positive numbers")
    if (
        isinstance(samples, bool)
        or not isinstance(samples, int)
        or samples < 1
        or isinstance(level, bool)
        or not isinstance(level, int | float)
        or not math.isfinite(level)
        or not 0 < level < 1
    ):
        raise IdentityMetricsError("samples must be an integer >= 1 and level finite in (0, 1)")
    key = lambda s: (s.segment_id, s.start_frame, s.end_frame, s.stratum)  # noqa: E731
    left = sorted(first.segments, key=key)
    right = sorted(second.segments, key=key)
    if [key(s) for s in left] != [key(s) for s in right]:
        raise IdentityMetricsError("both annotations must cover the same segments and strata")
    step = max(1, math.floor(rate + 0.5))
    for segment in (*left, *right):
        if step % segment.step:
            raise IdentityMetricsError(
                f"agreement compares one frame in every {step}, but segment "
                f"{segment.segment_id!r} was sampled every {segment.step}: use an interval that "
                f"divides {step}"
            )
    segments = []
    for idx, (seg_a, seg_b) in enumerate(zip(left, right, strict=True)):
        part = _segment_agreement(
            seg_a,
            seg_b,
            step,
            match_distance_m,
            gate_m,
            baseline_trials=baseline_trials,
            baseline_seed=baseline_seed + idx,
        )
        report = kappa_from_table(*part["table"])
        report.update(
            segment_id=seg_a.segment_id,
            stratum=seg_a.stratum,
            coverage=part["coverage"],
            position_match_baseline=part["position_match_baseline"],
        )
        segments.append((seg_a.stratum, part, report))
    pooled = _pool_parts(
        [p for _, p, _ in segments],
        tolerance=match_distance_m,
        baseline_trials=baseline_trials,
        baseline_seed=baseline_seed,
    )
    by_stratum: dict[str, list[dict[str, Any]]] = {}
    for stratum, part, _ in segments:
        by_stratum.setdefault(stratum, []).append(part)
    strata = {
        name: _pool_parts(
            parts,
            tolerance=match_distance_m,
            baseline_trials=baseline_trials,
            baseline_seed=baseline_seed,
        )
        for name, parts in by_stratum.items()
    }
    tables = np.array([p["table"] for _, p, _ in segments])
    rng = np.random.default_rng(seed)
    draws, undefined = [], 0
    n = len(segments)
    for _ in range(samples):
        picked = rng.integers(0, n, n)
        kappa = kappa_from_table(*(int(v) for v in tables[picked].sum(axis=0)))["kappa"]
        if kappa is None:
            undefined += 1
        else:
            draws.append(kappa)
    interval = percentile_interval(draws, level) if draws else None
    return {
        "conditions": {"a": first.condition, "b": second.condition},
        "frame_step": step,
        "match_distance_m": match_distance_m,
        "gate_m": gate_m,
        "strata_mixed": len(strata) > 1,
        "pooled": pooled,
        "strata": strata,
        "segments": [r for _, _, r in segments],
        "bootstrap": {
            "method": (
                "percentile bootstrap over segments of the pooled table "
                "(descriptive; conditional on the pilot stratum mix)"
            ),
            "samples": samples,
            "seed": seed,
            "level": level,
            "segments": n,
            "undefined_draws": undefined,
            "kappa_interval": interval,
            "warnings": _bootstrap_warnings(n),
        },
    }


def main(argv: list[str] | None = None) -> int:
    import argparse
    import json
    import sys
    from pathlib import Path

    from identity_metrics import load_ground_truth

    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--a", type=Path, required=True, help="First annotator's ground truth")
    parser.add_argument("--b", type=Path, required=True, help="Second annotator's ground truth")
    parser.add_argument("--frame-rate", type=float, help="Default: clip.frame_rate of --a")
    parser.add_argument("--match-distance-m", type=float, default=DEFAULT_MATCH_DISTANCE_M)
    parser.add_argument("--gate-m", type=float, default=DEFAULT_GATE_M)
    parser.add_argument("--bootstrap", type=int, default=1000, metavar="N")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--baseline-trials", type=int, default=DEFAULT_BASELINE_TRIALS, metavar="N")
    parser.add_argument("--baseline-seed", type=int, default=DEFAULT_BASELINE_SEED)
    parser.add_argument("--output", type=Path, help="Write the full report as JSON")
    args = parser.parse_args(argv)
    try:
        result = annotator_agreement(
            load_ground_truth(args.a),
            load_ground_truth(args.b),
            frame_rate=args.frame_rate,
            match_distance_m=args.match_distance_m,
            gate_m=args.gate_m,
            samples=args.bootstrap,
            seed=args.seed,
            baseline_trials=args.baseline_trials,
            baseline_seed=args.baseline_seed,
        )
    except (OSError, ValueError, TypeError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2
    for name, condition in result["conditions"].items():
        print(f"Annotation {name}: {condition}")
    pooled = result["pooled"]
    print(
        f"pairs {pooled['pairs']}  raw agreement {pooled['observed_agreement']}  "
        f"kappa {pooled['kappa']}  ({pooled['kappa_status']})  "
        f"matched fraction {pooled['coverage']['matched_fraction']}"
    )
    pm = pooled["position_match_baseline"]
    if pm["status"] == "ok":
        print(
            f"position match <={pm['threshold_m']:.2f}m (n={pm['denominator']}): "
            f"observed {pm['observed']:.4f}  chance {pm['chance_baseline']:.4f}  "
            f"margin {pm['margin_over_baseline']:+.4f}  "
            f"({pm['method']}, seed={pm['seed']}, trials={pm['trials']})"
        )
    for warning in result["bootstrap"]["warnings"]:
        print(f"warning: {warning}")
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
