"""Summarize per-frame camera calibration by keyframe interval and continuity limit (TA-216).

Reads only ``work/camera_motion/camera_calibration.json`` of a finished run and prints
two aggregated tables:

1. per interval between hand-calibrated keyframes: calibrated frames, median
   disagreement between the two keyframe propagations, median and p90 continuity
   step between neighbouring frames and median inliers of the weaker side;
2. an approximate simulation of ``camera_motion.max_continuity_metres``: how many
   frames would keep a homography for each limit, overall and per time window.

The simulation reuses the continuity errors saved in the report, which were measured
on the original estimates. It reproduces the rules of
``camera_motion.reject_temporal_inconsistency`` except the bridge rescue, which needs
the inter-frame motions and the rejected matrices the report does not keep, so it can
only reject a little more than the real check. Frames rejected for any other reason
stay rejected. Nothing is written next to the run.
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from typing import Any

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))
SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from measure_frame_stages import (  # noqa: E402
    CAL_OK,
    CAL_SINGLE_UNVERIFIED,
    CAL_TEMPORAL,
    _read_json,
    calibration_category,
)

# Same constant as camera_motion._TEMPORAL_MIN_TRUSTED_RUN_FRAMES.
MIN_TRUSTED_RUN_FRAMES = 10
DEFAULT_LIMITS = (0.2, 0.3, 0.5, 0.75, 1.0)
DEFAULT_WINDOWS = ((0.0, 5.0), (15.0, 20.0), (20.0, 25.0), (30.0, 35.0), (50.0, 55.0))


@dataclass(frozen=True)
class CalibFrame:
    frame_index: int
    category: str
    manual: bool
    blended: bool
    disagreement: float | None
    continuity: float | None
    min_inliers: int | None


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    return value if math.isfinite(value) else None


def parse_calibration(payload: Any) -> tuple[list[CalibFrame], float]:
    """Validate a ``camera_calibration.json`` payload and return its frames and fps."""
    if not isinstance(payload, dict) or not isinstance(payload.get("frames"), list):
        raise ValueError("Camera calibration must be an object with a 'frames' list")
    video = payload.get("video")
    fps = _number(video.get("fps")) if isinstance(video, dict) else None
    if fps is None or fps <= 0:
        raise ValueError("Camera calibration lacks a positive video.fps")
    frames = []
    for position, item in enumerate(payload["frames"], start=1):
        if not isinstance(item, dict):
            raise ValueError(f"Calibration frame {position} is not an object")
        index = item.get("frame_index")
        if isinstance(index, bool) or index != position:
            raise ValueError("Calibration frames must be consecutive, starting at 1")
        sources = item.get("sources")
        if not isinstance(sources, list) or not all(isinstance(s, dict) for s in sources):
            raise ValueError(f"Calibration frame {index} has invalid 'sources'")
        manual = any(s.get("keyframe") == index and s.get("matches") == 0 for s in sources)
        inliers = [s.get("inliers") for s in sources]
        valid_inliers = [
            v for v in inliers if isinstance(v, int) and not isinstance(v, bool) and v >= 0
        ]
        has_matrix = item.get("matrix_undistorted_pixel_to_metre") is not None
        frames.append(
            CalibFrame(
                frame_index=index,
                category=calibration_category(item.get("reason"), has_matrix),
                manual=manual,
                blended=item.get("next_keyframe_weight") is not None,
                disagreement=_number(item.get("disagreement_metres")),
                continuity=_number(item.get("continuity_error_metres")),
                min_inliers=min(valid_inliers) if valid_inliers else None,
            )
        )
    return frames, fps


def _percentile(values: Sequence[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[int(fraction * (len(ordered) - 1))]


def _median(values: Sequence[float]) -> float | None:
    return statistics.median(values) if values else None


def keyframe_intervals(frames: Sequence[CalibFrame], fps: float) -> list[dict]:
    """One row per pair of consecutive hand-calibrated keyframes (frames strictly between)."""
    keyframes = [f.frame_index for f in frames if f.manual]
    rows = []
    for start, end in pairwise(keyframes):
        inside = frames[start : end - 1]  # frame_index start+1 .. end-1
        steps = [f.continuity for f in inside if f.continuity is not None]
        rows.append(
            {
                "first_keyframe": start,
                "last_keyframe": end,
                "start_seconds": start / fps,
                "end_seconds": end / fps,
                "frames": len(inside),
                "calibrated": sum(f.category == CAL_OK for f in inside),
                "median_disagreement": _median(
                    [f.disagreement for f in inside if f.disagreement is not None]
                ),
                "median_continuity": _median(steps),
                "p90_continuity": _percentile(steps, 0.9),
                "median_min_inliers": _median(
                    [f.min_inliers for f in inside if f.min_inliers is not None]
                ),
            }
        )
    return rows


def simulate_limit(frames: Sequence[CalibFrame], limit: float) -> set[int]:
    """Frame positions (0-based) that would keep a homography with ``limit`` metres."""
    n = len(frames)
    # Frames that had a matrix before the temporal check.
    has = [f.category in (CAL_OK, CAL_TEMPORAL, CAL_SINGLE_UNVERIFIED) for f in frames]
    manual = [f.manual for f in frames]
    err = [f.continuity for f in frames]
    bad = [i for i in range(1, n) if err[i] is not None and err[i] > limit]
    bad_set = set(bad)
    runs = []
    i = 0
    while i < n:
        if not has[i]:
            i += 1
            continue
        start = i
        while i + 1 < n and has[i + 1] and err[i + 1] is not None and err[i + 1] <= limit:
            i += 1
        runs.append((start, i))
        i += 1
    rejected = {v for e in bad for v in (e - 1, e) if not manual[v]}
    for start, end in runs:
        length = end - start + 1
        trusted = (
            any(manual[k] for k in range(start, end + 1))
            or (start == 0 and end == n - 1)
            or ((start == 0 or end == n - 1) and length >= 2)
            or length >= MIN_TRUSTED_RUN_FRAMES
        )
        if not trusted and (start in bad_set or end + 1 in bad_set):
            rejected.update(v for v in range(start, end + 1) if not manual[v])
    for i, frame in enumerate(frames):
        single = has[i] and not frame.blended and not manual[i]
        if single and not any(e is not None for e in err[i : i + 2]):
            rejected.add(i)
    return {i for i in range(n) if has[i] and i not in rejected}


def limit_table(
    frames: Sequence[CalibFrame],
    fps: float,
    limits: Sequence[float],
    windows: Sequence[tuple[float, float]],
) -> list[dict]:
    rows = []
    for limit in limits:
        kept = simulate_limit(frames, limit)
        rows.append(
            {
                "limit_metres": limit,
                "calibrated": len(kept),
                "share": len(kept) / len(frames) if frames else 0.0,
                "windows": {
                    f"{a:g}-{b:g}": sum(1 for i in kept if a <= frames[i].frame_index / fps < b)
                    for a, b in windows
                },
            }
        )
    return rows


def _fmt(value: float | None, digits: int = 2) -> str:
    return "-" if value is None else f"{value:.{digits}f}"


def render_markdown(result: Mapping[str, Any]) -> str:
    lines = [
        f"Quadros: {result['frames']} | calibrados no relatório: {result['calibrated']}",
        "",
        "| Intervalo (quadros) | Tempo (s) | Calibrados | Discordância mediana (m) | "
        "Passo mediano (m) | Passo p90 (m) | Inliers medianos (lado fraco) |",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    for row in result["intervals"]:
        lines.append(
            f"| {row['first_keyframe']}-{row['last_keyframe']} | "
            f"{row['start_seconds']:.1f}-{row['end_seconds']:.1f} | "
            f"{row['calibrated']}/{row['frames']} | {_fmt(row['median_disagreement'])} | "
            f"{_fmt(row['median_continuity'])} | {_fmt(row['p90_continuity'])} | "
            f"{_fmt(row['median_min_inliers'], 0)} |"
        )
    names = list(result["limits"][0]["windows"]) if result["limits"] else []
    lines += [
        "",
        "| max_continuity_metres | Calibrados (simulação) | "
        + " | ".join(f"{name} s" for name in names)
        + " |",
        "|---:|---:|" + "---:|" * len(names),
    ]
    for row in result["limits"]:
        cells = " | ".join(str(row["windows"][name]) for name in names)
        lines.append(
            f"| {row['limit_metres']:.2f} | {row['calibrated']} ({row['share']:.0%}) | {cells} |"
        )
    summary = result.get("summary")
    if summary:
        lines += [
            "",
            f"Passos medidos: {summary['steps_measured']} | acima de cada limite: "
            f"{summary['steps_above']}",
        ]
        for name, label in (
            ("accepted", "Aceitos"),
            ("temporal_rejected", "Rejeitados (temporal)"),
        ):
            item = summary[name]
            lines.append(
                f"{label}: {item['frames']} quadros | discordância mediana "
                f"{_fmt(item['median_disagreement'])} m | passo mediano "
                f"{_fmt(item['median_continuity'], 3)} m | inliers medianos (lado fraco) "
                f"{_fmt(item['median_min_inliers'], 1)}"
            )
    return "\n".join(lines) + "\n"


def category_summary(frames: Sequence[CalibFrame], limits: Sequence[float]) -> dict:
    """Medians for accepted and temporally rejected frames, and steps above each limit.

    Hand-calibrated keyframes are left out: they have no propagation to measure.
    """
    steps = [f.continuity for f in frames if f.continuity is not None]
    out: dict[str, Any] = {
        "steps_measured": len(steps),
        "steps_above": {f"{limit:g}": sum(v > limit for v in steps) for limit in limits},
    }
    for name, category in (("accepted", CAL_OK), ("temporal_rejected", CAL_TEMPORAL)):
        chosen = [f for f in frames if f.category == category and not f.manual]
        out[name] = {
            "frames": len(chosen),
            "median_disagreement": _median(
                [f.disagreement for f in chosen if f.disagreement is not None]
            ),
            "median_continuity": _median(
                [f.continuity for f in chosen if f.continuity is not None]
            ),
            "median_min_inliers": _median(
                [f.min_inliers for f in chosen if f.min_inliers is not None]
            ),
        }
    return out


def analyze(
    frames: Sequence[CalibFrame],
    fps: float,
    limits: Sequence[float] = DEFAULT_LIMITS,
    windows: Sequence[tuple[float, float]] = DEFAULT_WINDOWS,
) -> dict:
    return {
        "frames": len(frames),
        "fps": fps,
        "calibrated": sum(f.category == CAL_OK for f in frames),
        "intervals": keyframe_intervals(frames, fps),
        "limits": limit_table(frames, fps, limits, windows),
        "summary": category_summary(frames, limits),
    }


def _parse_limits(text: str) -> tuple[float, ...]:
    values = tuple(float(v) for v in text.split(",") if v.strip())
    if not values or not all(math.isfinite(v) and v >= 0 for v in values):
        raise argparse.ArgumentTypeError("limits must be non-negative numbers")
    return values


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "run_dir", type=Path, help="Run directory with work/camera_motion/camera_calibration.json."
    )
    parser.add_argument("--limits", type=_parse_limits, default=DEFAULT_LIMITS)
    parser.add_argument("--json", type=Path, default=None, help="Write the aggregates here.")
    args = parser.parse_args(argv)
    root = args.run_dir
    path = root / "work" / "camera_motion" / "camera_calibration.json"
    frames, fps = parse_calibration(_read_json(path, root))
    result = analyze(frames, fps, args.limits)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.stdout.write(render_markdown(result))
    if args.json is not None:
        args.json.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
