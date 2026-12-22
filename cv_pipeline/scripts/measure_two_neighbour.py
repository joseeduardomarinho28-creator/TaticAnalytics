"""Measure TA-158 two-neighbour jump check on local checkpoint batches (no model/GPU)."""

from __future__ import annotations

import argparse
import itertools
import json
import math
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from calibration import CalibrationResult
from config import ExportConfig
from export_rules import SPEED_JUMP, UNCONFIRMED_START, apply_export_rules
from exporter import EntityObservation
from models import FrameResult

RELIABLE = CalibrationResult(np.eye(3), (), (0.0,) * 8, (True,) * 8, 1.0)
UNRELIABLE = CalibrationResult(None, (), (), (), 0.0)


def load_batch_frames(batches_dir: Path) -> tuple[list[FrameResult], dict[tuple[int, int], float]]:
    """Load confirmed observations from checkpoint batch JSONs into FrameResults."""
    records = []
    for path in sorted(batches_dir.glob("batch_*.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        records.extend(payload["frames"])
    records.sort(key=lambda r: r["frame_index"])

    frames: list[FrameResult] = []
    confidence: dict[tuple[int, int], float] = {}
    for rec in records:
        fidx = int(rec["frame_index"])
        calibrated = bool(rec.get("calibrated", True))
        entities: list[EntityObservation] = []
        seen: set[tuple[str, int]] = set()
        for item in rec.get("tracks", []):
            if not item.get("confirmed", False):
                continue
            cname = item["class_name"]
            if cname == "ball":
                etype, tid, team_id = "ball", 0, None
            elif cname == "referee":
                etype, tid, team_id = "referee", int(item["track_id"]), None
            else:
                etype, tid, team_id = "player", int(item["track_id"]), 1
            key = ("ball", 0) if etype == "ball" else ("person", tid)
            if key in seen:
                continue
            seen.add(key)
            entities.append(
                EntityObservation(
                    tracker_id=tid,
                    entity_type=etype,
                    team_id=team_id,
                    x_metres=float(item["x_metres"]),
                    y_metres=float(item["y_metres"]),
                )
            )
            if etype == "player":
                confidence[(fidx, tid)] = float(item.get("confidence", 0.5))
        frames.append(
            FrameResult(
                frame_index=fidx,
                calibration=RELIABLE if calibrated else UNRELIABLE,
                entities=tuple(entities),
            )
        )
    return frames, confidence


def extract_player_tracks(
    frames: tuple[FrameResult, ...], id_map: dict[int, int]
) -> dict[int, list[tuple[int, float, float]]]:
    inv = {new_id: orig_id for orig_id, new_id in id_map.items()}
    tracks: dict[int, list[tuple[int, float, float]]] = defaultdict(list)
    for fr in frames:
        for entity in fr.entities:
            if entity.entity_type == "player":
                tracks[inv[entity.tracker_id]].append(
                    (fr.frame_index, entity.x_metres, entity.y_metres)
                )
    return tracks


def smooth_ma(pts: np.ndarray, window: int = 7) -> np.ndarray:
    """Centered moving average with window shrunk symmetrically at segment edges."""
    n = len(pts)
    radius = window // 2
    out = np.empty_like(pts)
    for i in range(n):
        half = min(radius, i, n - 1 - i)
        out[i] = pts[i - half : i + half + 1].mean(axis=0)
    return out


def compute_metrics(
    tracks: dict[int, list[tuple[int, float, float]]], fps: float
) -> dict[str, float | int]:
    total_raw_m = 0.0
    total_smooth_m = 0.0
    max_raw_kmh = 0.0
    max_smooth_kmh = 0.0
    consec_over_40 = 0
    total_obs = 0
    total_gaps = 0

    for obs in tracks.values():
        total_obs += len(obs)
        if len(obs) < 2:
            continue
        segs: list[list[tuple[int, float, float]]] = [[obs[0]]]
        for prev, curr in itertools.pairwise(obs):
            if curr[0] != prev[0] + 1:
                total_gaps += 1
                segs.append([])
            segs[-1].append(curr)
        for seg in segs:
            if len(seg) < 2:
                continue
            pts = np.array([[p[1], p[2]] for p in seg], dtype=float)
            diffs = np.linalg.norm(np.diff(pts, axis=0), axis=1)
            total_raw_m += float(diffs.sum())
            speeds = diffs * fps * 3.6
            max_raw_kmh = max(max_raw_kmh, float(speeds.max()))
            consec_over_40 += int((speeds > 40.0).sum())

            sm = smooth_ma(pts, window=7)
            sdiffs = np.linalg.norm(np.diff(sm, axis=0), axis=1)
            total_smooth_m += float(sdiffs.sum())
            sspeeds = sdiffs * fps * 3.6
            max_smooth_kmh = max(max_smooth_kmh, float(sspeeds.max()))

    return {
        "player_obs": total_obs,
        "gaps": total_gaps,
        "raw_dist_m": round(total_raw_m, 2),
        "smooth_02s_dist_m": round(total_smooth_m, 2),
        "max_raw_speed_kmh": round(max_raw_kmh, 2),
        "max_smooth_02s_speed_kmh": round(max_smooth_kmh, 2),
        "consec_steps_over_40_kmh": consec_over_40,
    }


def measure_match(
    batches_dir: Path, *, fps: float, clamp_tolerance_metres: float
) -> dict[str, object]:
    frames, conf = load_batch_frames(batches_dir)
    min_trail = ExportConfig().min_player_trail_frames
    before_frames, before_rep = apply_export_rules(
        frames,
        frame_rate=fps,
        player_confidence=conf,
        clamp_tolerance_metres=clamp_tolerance_metres,
        min_player_trail_frames=min_trail,
        two_neighbour_jump_check=False,
    )
    after_frames, after_rep = apply_export_rules(
        frames,
        frame_rate=fps,
        player_confidence=conf,
        clamp_tolerance_metres=clamp_tolerance_metres,
        min_player_trail_frames=min_trail,
        two_neighbour_jump_check=True,
    )
    refined_frames, refined_rep = apply_export_rules(
        frames,
        frame_rate=fps,
        player_confidence=conf,
        clamp_tolerance_metres=clamp_tolerance_metres,
        min_player_trail_frames=min_trail,
        two_neighbour_jump_check=True,
        two_neighbour_continuity_check=True,
    )

    before_tracks = extract_player_tracks(before_frames, dict(before_rep.player_ids))
    before_set = {(tid, f) for tid, obs in before_tracks.items() for f, _, _ in obs}

    def compare(candidate_frames, candidate_rep) -> dict[str, object]:
        tracks = extract_player_tracks(candidate_frames, dict(candidate_rep.player_ids))
        kept = {(tid, f) for tid, obs in tracks.items() for f, _, _ in obs}
        recovered = kept - before_set
        pos = {(tid, f): (x, y) for tid, obs in tracks.items() for f, x, y in obs}
        step_over_40 = 0
        plausible = 0
        for tid, f in recovered:
            x, y = pos[(tid, f)]
            bad = any(
                (tid, nf) in pos
                and math.hypot(x - pos[(tid, nf)][0], y - pos[(tid, nf)][1]) * fps * 3.6 > 40.0
                for nf in (f - 1, f + 1)
            )
            if bad:
                step_over_40 += 1
            else:
                plausible += 1
        return {
            "speed_jump_player": candidate_rep.omitted.get(SPEED_JUMP, {}).get("player", 0),
            "unconfirmed_start_player": candidate_rep.omitted.get(UNCONFIRMED_START, {}).get(
                "player", 0
            ),
            "recovered": len(recovered),
            "recovered_kinematically_plausible": plausible,
            "recovered_step_over_40_kmh": step_over_40,
            "newly_dropped": len(before_set - kept),
            "metrics": compute_metrics(tracks, fps),
        }

    two_neighbour = compare(after_frames, after_rep)
    refined = compare(refined_frames, refined_rep)
    return {
        "frames": len(frames),
        "before_speed_jump_player": before_rep.omitted.get(SPEED_JUMP, {}).get("player", 0),
        "before_unconfirmed_start_player": before_rep.omitted.get(UNCONFIRMED_START, {}).get(
            "player", 0
        ),
        "after_speed_jump_player": two_neighbour["speed_jump_player"],
        "after_unconfirmed_start_player": two_neighbour["unconfirmed_start_player"],
        "recovered": two_neighbour["recovered"],
        "recovered_kinematically_plausible": two_neighbour["recovered_kinematically_plausible"],
        "recovered_step_over_40_kmh": two_neighbour["recovered_step_over_40_kmh"],
        "newly_dropped": two_neighbour["newly_dropped"],
        "before": compute_metrics(before_tracks, fps),
        "after": two_neighbour["metrics"],
        # TA-191: same inputs with the continuity refinement; the keys above are unchanged.
        "refined": refined,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Measure TA-158 two-neighbour jump check.")
    parser.add_argument("batches_dir", type=Path, help="Directory containing batch_*.json files")
    parser.add_argument("--fps", type=float, default=30.0)
    parser.add_argument("--clamp-tolerance-metres", type=float, default=1.0)
    args = parser.parse_args()
    result = measure_match(
        args.batches_dir, fps=args.fps, clamp_tolerance_metres=args.clamp_tolerance_metres
    )
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
