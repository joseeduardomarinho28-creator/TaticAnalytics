"""Measure observed vs estimated position provenance on saved CV pipeline batches (TA-195).

Reads saved ``work/batches/batch_*.json`` checkpoints (and optional
``work/camera_motion/camera_calibration.json``), runs ``apply_export_rules`` to
reproduce the exported tracking sequence, and reports:

1. Direct architectural provenance: exported positions that come from a
   detector observation in that frame (100% in the current observation-only
   pipeline) vs omitted/uncalibrated frames.
2. Boundary-clamped positions (proxy for ``pitch_filter.ProjectedPosition.clamped``
   via exact pitch-edge coordinates ``x in {0.0, 105.0}`` or ``y in {0.0, 68.0}``).
3. Calibration provenance when ``camera_calibration.json`` is available
   (direct manual keyframe vs propagated/blended homography vs uncalibrated).
4. Low-confidence and post-gap re-acquisition proxies (explicitly labelled as
   proxies, never ground truth).
5. Impact on Java-core-equivalent metrics (distance, max sustained speed,
   sprints, heatmap dwell time) implemented from ``java_core/README.md``.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from config import ExportConfig  # noqa: E402
from export_rules import apply_export_rules  # noqa: E402
from field_model import FIELD_LENGTH, FIELD_WIDTH  # noqa: E402
from pitch_coverage import PitchGrid, load_batch_frames  # noqa: E402

CLAMP_EPS = 1e-9
LOW_PLAYER_CONF_THRESHOLD = 0.50
LOW_BALL_CONF_THRESHOLD = 0.30
DISTANCE_SMOOTH_HALF_WINDOW_S = 0.1
MAX_SPEED_WINDOW_S = 0.5
TIMESTAMP_TOLERANCE_S = 0.001
SPRINT_SPEED_THRESHOLD_MS = 7.0
SPRINT_MIN_DURATION_S = 1.0
SPRINT_MAX_GAP_S = 0.5


def is_boundary_clamped(
    x_metres: float,
    y_metres: float,
    *,
    field_length: float = FIELD_LENGTH,
    field_width: float = FIELD_WIDTH,
    eps: float = CLAMP_EPS,
) -> bool:
    """Proxy for ``ProjectedPosition.clamped`` using exact pitch-edge coordinates."""
    return (
        abs(x_metres) <= eps
        or abs(x_metres - field_length) <= eps
        or abs(y_metres) <= eps
        or abs(y_metres - field_width) <= eps
    )


def load_camera_calibration_provenance(path: Path) -> dict[int, str]:
    """Classify each frame in ``camera_calibration.json`` by homography provenance.

    Returns ``{frame_index: category}`` where category is one of:
    - ``"keyframe_direct"``: hand-clicked keyframe (single source with ``keyframe == frame_index``
      and ``matches == 0``)
    - ``"propagated_single"``: propagated from one keyframe
    - ``"propagated_blended"``: linearly blended between two keyframes
    - ``"uncalibrated"``: ``matrix_undistorted_pixel_to_metre is None``
    """
    payload = json.loads(path.read_text(encoding="utf-8"))
    result: dict[int, str] = {}
    for entry in payload.get("frames", []):
        fidx = int(entry["frame_index"])
        if entry.get("matrix_undistorted_pixel_to_metre") is None:
            result[fidx] = "uncalibrated"
            continue
        sources = entry.get("sources") or []
        if (
            len(sources) == 1
            and int(sources[0].get("keyframe", -1)) == fidx
            and int(sources[0].get("matches", -1)) == 0
        ):
            result[fidx] = "keyframe_direct"
        elif len(sources) >= 2:
            result[fidx] = "propagated_blended"
        else:
            result[fidx] = "propagated_single"
    return result


@dataclass(frozen=True, slots=True)
class SamplePoint:
    frame_index: int
    timestamp: float
    x: float
    y: float
    clamped: bool
    propagated: bool


def _contiguous_runs(samples: Sequence[SamplePoint]) -> list[list[SamplePoint]]:
    if not samples:
        return []
    runs: list[list[SamplePoint]] = [[samples[0]]]
    for sample in samples[1:]:
        if sample.frame_index == runs[-1][-1].frame_index + 1:
            runs[-1].append(sample)
        else:
            runs.append([sample])
    return runs


def _smooth_run(run: Sequence[SamplePoint]) -> list[tuple[float, float]]:
    """Centered 0.2 s equal-weight moving average (matching ``java_core/README.md``)."""
    n = len(run)
    smoothed: list[tuple[float, float]] = []
    left = 0
    right = 0
    for i in range(n):
        t = run[i].timestamp
        while (
            left < i
            and t - run[left].timestamp > DISTANCE_SMOOTH_HALF_WINDOW_S + TIMESTAMP_TOLERANCE_S
        ):
            left += 1
        while (
            right + 1 < n
            and run[right + 1].timestamp - t
            <= DISTANCE_SMOOTH_HALF_WINDOW_S + TIMESTAMP_TOLERANCE_S
        ):
            right += 1
        count = right - left + 1
        sx = sum(run[k].x for k in range(left, right + 1)) / count
        sy = sum(run[k].y for k in range(left, right + 1)) / count
        smoothed.append((sx, sy))
    return smoothed


def compute_player_metrics(samples: Sequence[SamplePoint]) -> dict[str, Any]:
    """Compute distance, max sustained speed, sprints, and heatmap dwell time.

    Faithful lightweight reimplementation of ``java_core/README.md`` definitions,
    also tracking the share touching boundary-clamped or propagated-homography samples.
    """
    runs = _contiguous_runs(samples)
    total_distance = 0.0
    clamped_distance = 0.0
    propagated_distance = 0.0

    heatmap_seconds = 0.0
    clamped_heatmap_seconds = 0.0
    propagated_heatmap_seconds = 0.0

    max_speed: float | None = None
    max_speed_touches_clamped = False
    max_speed_touches_propagated = False

    # Build smoothed speed series for sprint detection
    sprint_count = 0
    clamped_sprints = 0
    propagated_sprints = 0

    for run in runs:
        if len(run) < 2:
            continue
        smoothed = _smooth_run(run)
        speeds: list[
            tuple[float, float, bool, bool]
        ] = []  # (timestamp, speed_ms, clamped, propagated)
        for i in range(1, len(run)):
            dt = run[i].timestamp - run[i - 1].timestamp
            if dt <= 0:
                continue
            step = math.hypot(
                smoothed[i][0] - smoothed[i - 1][0], smoothed[i][1] - smoothed[i - 1][1]
            )
            step_clamped = run[i].clamped or run[i - 1].clamped
            step_prop = run[i].propagated or run[i - 1].propagated
            total_distance += step
            if step_clamped:
                clamped_distance += step
            if step_prop:
                propagated_distance += step

            heatmap_seconds += dt
            if run[i].clamped:
                clamped_heatmap_seconds += dt
            if run[i].propagated:
                propagated_heatmap_seconds += dt

            speeds.append((run[i].timestamp, step / dt, step_clamped, step_prop))

        # Max sustained speed over shortest window reaching 0.5 s (1 ms tolerance)
        j = 0
        for i in range(len(run)):
            while (
                j < len(run)
                and (run[j].timestamp - run[i].timestamp) + TIMESTAMP_TOLERANCE_S
                < MAX_SPEED_WINDOW_S
            ):
                j += 1
            if j >= len(run):
                break
            dt = run[j].timestamp - run[i].timestamp
            if dt <= 0:
                continue
            disp = math.hypot(run[j].x - run[i].x, run[j].y - run[i].y)
            spd = disp / dt
            if max_speed is None or spd > max_speed:
                max_speed = spd
                max_speed_touches_clamped = any(run[k].clamped for k in range(i, j + 1))
                max_speed_touches_propagated = any(run[k].propagated for k in range(i, j + 1))

        # Sprint efforts within this run (gaps <= SPRINT_MAX_GAP_S bridged without adding time)
        in_effort = False
        effort_duration = 0.0
        gap_duration = 0.0
        effort_clamped = False
        effort_prop = False
        prev_t = run[0].timestamp
        for t, spd, s_clamped, s_prop in speeds:
            dt = t - prev_t
            prev_t = t
            if spd >= SPRINT_SPEED_THRESHOLD_MS:
                if not in_effort:
                    in_effort = True
                    effort_duration = dt
                    gap_duration = 0.0
                    effort_clamped = s_clamped
                    effort_prop = s_prop
                else:
                    effort_duration += dt
                    gap_duration = 0.0
                    effort_clamped = effort_clamped or s_clamped
                    effort_prop = effort_prop or s_prop
            elif in_effort:
                gap_duration += dt
                if gap_duration > SPRINT_MAX_GAP_S:
                    if effort_duration >= SPRINT_MIN_DURATION_S:
                        sprint_count += 1
                        if effort_clamped:
                            clamped_sprints += 1
                        if effort_prop:
                            propagated_sprints += 1
                    in_effort = False
                    effort_duration = 0.0
                    gap_duration = 0.0
        if in_effort and effort_duration >= SPRINT_MIN_DURATION_S:
            sprint_count += 1
            if effort_clamped:
                clamped_sprints += 1
            if effort_prop:
                propagated_sprints += 1

    return {
        "total_distance_m": round(total_distance, 2),
        "clamped_distance_m": round(clamped_distance, 2),
        "propagated_distance_m": round(propagated_distance, 2),
        "heatmap_seconds": round(heatmap_seconds, 3),
        "clamped_heatmap_seconds": round(clamped_heatmap_seconds, 3),
        "propagated_heatmap_seconds": round(propagated_heatmap_seconds, 3),
        "max_speed_ms": None if max_speed is None else round(max_speed, 3),
        "max_speed_touches_clamped": max_speed_touches_clamped,
        "max_speed_touches_propagated": max_speed_touches_propagated,
        "sprint_count": sprint_count,
        "clamped_sprints": clamped_sprints,
        "propagated_sprints": propagated_sprints,
    }


def analyze_clip(
    batches_dir: Path,
    *,
    fps: float,
    camera_calibration_path: Path | None = None,
    clamp_tolerance_metres: float = 1.0,
    min_player_trail_frames: int = ExportConfig().min_player_trail_frames,
    stretch_seconds: float = 10.0,
) -> dict[str, Any]:
    """Analyze exported position provenance and metric impact on a clip's batches."""
    frames, confidence = load_batch_frames(batches_dir)
    ruled_frames, rules_report = apply_export_rules(
        frames,
        frame_rate=fps,
        player_confidence=confidence,
        clamp_tolerance_metres=clamp_tolerance_metres,
        min_player_trail_frames=min_player_trail_frames,
        require_player_teams=False,
    )
    calib_prov = (
        load_camera_calibration_provenance(camera_calibration_path)
        if camera_calibration_path is not None and camera_calibration_path.is_file()
        else {}
    )
    # Reverse map exported player_id -> original tracker_id for confidence lookup
    inv_player_ids = {exp_id: orig_id for orig_id, exp_id in rules_report.player_ids.items()}
    grid = PitchGrid()

    total_frames = len(ruled_frames)
    calibrated_frames = sum(1 for fr in ruled_frames if fr.calibration_reliable)

    player_obs = 0
    player_clamped = 0
    player_low_conf = 0
    player_post_gap = 0
    player_propagated = 0
    ball_obs = 0
    ball_clamped = 0
    ball_propagated = 0

    per_region: dict[str, Counter[str]] = {name: Counter() for name in grid.region_names()}
    per_stretch: dict[int, Counter[str]] = defaultdict(Counter)
    player_samples: dict[int, list[SamplePoint]] = defaultdict(list)
    last_seen_player: dict[int, int] = {}

    for fr in ruled_frames:
        fidx = fr.frame_index
        ts = round(fidx / fps, 3)
        stretch_idx = int((fidx - 1) / (fps * stretch_seconds))
        prov = calib_prov.get(fidx, "unknown")
        is_prop = prov in ("propagated_single", "propagated_blended")

        for ent in fr.entities:
            clamped = is_boundary_clamped(ent.x_metres, ent.y_metres)
            region = grid.assign(ent.x_metres, ent.y_metres)
            if ent.entity_type == "player":
                player_obs += 1
                orig_tid = inv_player_ids.get(ent.tracker_id, ent.tracker_id)
                conf = confidence.get((fidx, orig_tid), 1.0)
                low_conf = conf < LOW_PLAYER_CONF_THRESHOLD
                prev_f = last_seen_player.get(ent.tracker_id)
                post_gap = prev_f is not None and fidx > prev_f + 1
                last_seen_player[ent.tracker_id] = fidx

                if clamped:
                    player_clamped += 1
                if low_conf:
                    player_low_conf += 1
                if post_gap:
                    player_post_gap += 1
                if is_prop:
                    player_propagated += 1

                if region in per_region:
                    per_region[region]["player_obs"] += 1
                    if clamped:
                        per_region[region]["player_clamped"] += 1
                    if low_conf:
                        per_region[region]["player_low_conf"] += 1
                    if is_prop:
                        per_region[region]["player_propagated"] += 1

                per_stretch[stretch_idx]["player_obs"] += 1
                if clamped:
                    per_stretch[stretch_idx]["player_clamped"] += 1
                if low_conf:
                    per_stretch[stretch_idx]["player_low_conf"] += 1
                if is_prop:
                    per_stretch[stretch_idx]["player_propagated"] += 1

                player_samples[ent.tracker_id].append(
                    SamplePoint(
                        frame_index=fidx,
                        timestamp=ts,
                        x=ent.x_metres,
                        y=ent.y_metres,
                        clamped=clamped,
                        propagated=is_prop,
                    )
                )
            elif ent.entity_type == "ball":
                ball_obs += 1
                if clamped:
                    ball_clamped += 1
                if is_prop:
                    ball_propagated += 1
                if region in per_region:
                    per_region[region]["ball_obs"] += 1
                    if clamped:
                        per_region[region]["ball_clamped"] += 1

    # Aggregate Java-core-equivalent metrics across all exported players
    total_dist = 0.0
    clamped_dist = 0.0
    prop_dist = 0.0
    total_heat = 0.0
    clamped_heat = 0.0
    prop_heat = 0.0
    total_sprints = 0
    clamped_sprints = 0
    prop_sprints = 0
    players_with_max_speed = 0
    max_speed_clamped_players = 0
    max_speed_prop_players = 0

    per_player_summary: list[dict[str, Any]] = []
    for pid, samples in sorted(player_samples.items()):
        m = compute_player_metrics(samples)
        total_dist += m["total_distance_m"]
        clamped_dist += m["clamped_distance_m"]
        prop_dist += m["propagated_distance_m"]
        total_heat += m["heatmap_seconds"]
        clamped_heat += m["clamped_heatmap_seconds"]
        prop_heat += m["propagated_heatmap_seconds"]
        total_sprints += m["sprint_count"]
        clamped_sprints += m["clamped_sprints"]
        prop_sprints += m["propagated_sprints"]
        if m["max_speed_ms"] is not None:
            players_with_max_speed += 1
            if m["max_speed_touches_clamped"]:
                max_speed_clamped_players += 1
            if m["max_speed_touches_propagated"]:
                max_speed_prop_players += 1
        c_cnt = sum(1 for s in samples if s.clamped)
        per_player_summary.append(
            {
                "player_id": pid,
                "observations": len(samples),
                "clamped": c_cnt,
                "clamped_pct": round(100.0 * c_cnt / len(samples), 2),
                "distance_m": m["total_distance_m"],
                "clamped_distance_m": m["clamped_distance_m"],
            }
        )

    calib_counts = dict(Counter(calib_prov.values())) if calib_prov else None

    return {
        "total_frames": total_frames,
        "calibrated_frames": calibrated_frames,
        "uncalibrated_frames": total_frames - calibrated_frames,
        "fps": fps,
        "calibration_provenance_frames": calib_counts,
        "exported_positions": {
            "player_observed_in_frame": player_obs,
            "player_estimated_interpolated_or_predicted": 0,
            "player_boundary_clamped_proxy": player_clamped,
            "player_boundary_clamped_pct": round(100.0 * player_clamped / player_obs, 2)
            if player_obs
            else 0.0,
            "player_low_conf_proxy": player_low_conf,
            "player_low_conf_pct": round(100.0 * player_low_conf / player_obs, 2)
            if player_obs
            else 0.0,
            "player_post_gap_proxy": player_post_gap,
            "player_post_gap_pct": round(100.0 * player_post_gap / player_obs, 2)
            if player_obs
            else 0.0,
            "player_propagated_homography": player_propagated if calib_prov else None,
            "player_propagated_homography_pct": (
                round(100.0 * player_propagated / player_obs, 2)
                if calib_prov and player_obs
                else None
            ),
            "ball_observed_in_frame": ball_obs,
            "ball_estimated_interpolated_or_predicted": 0,
            "ball_boundary_clamped_proxy": ball_clamped,
            "ball_boundary_clamped_pct": round(100.0 * ball_clamped / ball_obs, 2)
            if ball_obs
            else 0.0,
            "ball_propagated_homography": ball_propagated if calib_prov else None,
        },
        "by_region": {name: dict(counts) for name, counts in per_region.items()},
        "by_stretch_10s": {
            f"{idx * int(stretch_seconds)}-{(idx + 1) * int(stretch_seconds)}s": dict(counts)
            for idx, counts in sorted(per_stretch.items())
        },
        "metrics_impact": {
            "total_distance_m": round(total_dist, 2),
            "clamped_distance_m": round(clamped_dist, 2),
            "clamped_distance_pct": round(100.0 * clamped_dist / total_dist, 2)
            if total_dist
            else 0.0,
            "propagated_distance_m": round(prop_dist, 2) if calib_prov else None,
            "propagated_distance_pct": round(100.0 * prop_dist / total_dist, 2)
            if calib_prov and total_dist
            else None,
            "heatmap_seconds": round(total_heat, 2),
            "clamped_heatmap_seconds": round(clamped_heat, 2),
            "clamped_heatmap_pct": round(100.0 * clamped_heat / total_heat, 2)
            if total_heat
            else 0.0,
            "propagated_heatmap_pct": round(100.0 * prop_heat / total_heat, 2)
            if calib_prov and total_heat
            else None,
            "players_with_max_speed": players_with_max_speed,
            "max_speed_touches_clamped_players": max_speed_clamped_players,
            "max_speed_touches_propagated_players": max_speed_prop_players if calib_prov else None,
            "total_sprints": total_sprints,
            "clamped_sprints": clamped_sprints,
            "propagated_sprints": prop_sprints if calib_prov else None,
        },
        "top_clamped_players": sorted(
            [p for p in per_player_summary if p["clamped"] > 0],
            key=lambda p: p["clamped"],
            reverse=True,
        )[:10],
        "exported_player_count": len(per_player_summary),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Measure observed vs estimated position provenance on saved CV batches (TA-195)."
        )
    )
    parser.add_argument(
        "--batches", type=Path, required=True, help="Path to work/batches directory"
    )
    parser.add_argument("--fps", type=float, required=True, help="Clip frame rate in fps")
    parser.add_argument(
        "--camera-calibration",
        type=Path,
        default=None,
        help="Optional path to work/camera_motion/camera_calibration.json",
    )
    parser.add_argument("--output", type=Path, default=None, help="Optional JSON output path")
    args = parser.parse_args(argv)

    report = analyze_clip(
        args.batches,
        fps=args.fps,
        camera_calibration_path=args.camera_calibration,
    )
    text = json.dumps(report, indent=2, ensure_ascii=False)
    if args.output is not None:
        args.output.write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
