"""Measure where the position jitter behind the 40 km/h omissions comes from (TA-133).

Reads saved checkpoint batches, the camera calibration and, when available, the tracker
boxes, the raw detections and the video. No model runs and nothing in the pipeline changes:
the real ``apply_export_rules`` is replayed with one source of error removed at a time.

Sources, all expressed in metres for each observation:

- ``cadence``: repeated video frames. The rule divides by the nominal frame rate although
  the content advanced for longer.
- ``calibration``: fast wobble of the frame calibration, seen at a fixed pitch point.
- ``across`` / ``depth``: fast wobble of the foot point along the image x and y axes, that is
  the box sides and the box bottom.

"Fast" is what a centred 0.5 s local quadratic does not follow. The fit never crosses a
gap nor a persistent jump, so identity switches stay in ``remaining``. There is no ground
truth: fast real motion is counted as jitter and slow drift is not seen.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import nullcontext
from dataclasses import replace
from itertools import combinations, pairwise
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from measure_two_neighbour import (
    compute_metrics,
    extract_player_tracks,
    load_batch_frames,
    smooth_ma,
)

import export_rules
from calibration import homography_jacobian
from camera_motion import CameraCalibration, load_camera_calibration, project
from config import ExportConfig
from field_model import FIELD_LENGTH, FIELD_WIDTH
from models import FrameResult
from validate_output import MAX_SPEED_KMH

SOURCES = ("cadence", "calibration", "across", "depth")
HALF_WINDOW_SECONDS = 0.25
JUMP_FIT_FRAMES = 8
JUMP_METRES = 1.0
NEIGHBOUR_METRES = 2.0
DUPLICATE_RATIO = 0.3
MATCH_METRES = 1.0
BOOTSTRAP_SAMPLES = 2000

Key = tuple[int, int]  # (frame_index, tracker_id)
Positions = dict[Key, np.ndarray]


def find_duplicates(differences: Sequence[float]) -> set[int]:
    """1-based frames whose image barely differs from the previous one.

    ``differences[i]`` is the mean absolute grey difference between frames ``i`` and
    ``i + 1``. Each is compared with the median of its eight neighbours.
    """
    values = np.asarray(differences, dtype=float)
    found = set()
    for i, value in enumerate(values):
        around = np.r_[values[max(0, i - 4) : i], values[i + 1 : i + 5]]
        if len(around) and value < DUPLICATE_RATIO * np.median(around):
            found.add(i + 2)
    return found


def frame_differences(video: Path) -> list[float]:
    capture = cv2.VideoCapture(str(video))
    if not capture.isOpened():
        raise ValueError(f"Cannot open video: {video}")
    result, previous = [], None
    try:
        while True:
            ok, frame = capture.read()
            if not ok:
                return result
            small = cv2.resize(frame, (480, 270), interpolation=cv2.INTER_AREA)
            grey = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY).astype(np.float32)
            if previous is not None:
                result.append(float(np.abs(grey - previous).mean()))
            previous = grey
    finally:
        capture.release()


def content_times(count: int, fps: float, duplicates: set[int]) -> np.ndarray:
    """Content time in seconds of frames 1..count (index 0 unused); repeats do not advance."""
    advances = np.array([0.0, 0.0] + [float(f not in duplicates) for f in range(2, count + 1)])
    steps = advances.sum()
    return np.cumsum(advances) * ((count - 1) / fps / steps if steps else 0.0)


def local_quadratic(times: np.ndarray, values: np.ndarray, half: float) -> np.ndarray:
    """Centred local quadratic fit at every sample; short windows fall back to a line/mean."""
    n = len(times)
    out = np.empty_like(values, dtype=float)
    for i in range(n):
        lo = int(np.searchsorted(times, times[i] - half - 1e-9))
        hi = int(np.searchsorted(times, times[i] + half + 1e-9, side="right"))
        t = times[lo:hi] - times[i]
        distinct = len(np.unique(t))
        degree = 2 if distinct >= 5 else 1 if distinct >= 3 else 0
        design = np.vander(t / half, degree + 1, increasing=True)
        out[i] = np.linalg.lstsq(design, values[lo:hi], rcond=None)[0][0]
    return out


def split_runs(frames: Sequence[int], breaks: Iterable[int] = ()) -> list[slice]:
    """Slices of consecutive frames; ``breaks`` are positions that also start a new run."""
    cuts = {i for i in range(1, len(frames)) if frames[i] != frames[i - 1] + 1} | set(breaks)
    edges = [0, *sorted(cuts), len(frames)]
    return [slice(a, b) for a, b in pairwise(edges) if b > a]


def robust_value_at_zero(t: np.ndarray, values: np.ndarray) -> np.ndarray:
    """Theil-Sen line (median of the pairwise slopes) evaluated at ``t = 0``."""
    i, j = np.triu_indices(len(t), 1)
    slope = np.median((values[j] - values[i]) / (t[j] - t[i])[:, None], axis=0)
    return np.median(values - t[:, None] * slope, axis=0)


def persistent_jumps(
    frames: np.ndarray, xy: np.ndarray, threshold: float = JUMP_METRES
) -> list[int]:
    """Positions where the track moves to another place and stays there.

    Lines fitted to the eight observations before and after each step are extrapolated to the
    step. The fit is robust, so a one-frame spike moves neither line; an identity switch
    separates them.
    """
    found: list[tuple[float, int]] = []
    n = JUMP_FIT_FRAMES
    for run in split_runs(frames):
        for i in range(run.start + n, run.stop - n + 1):
            step = float(np.linalg.norm(xy[i] - xy[i - 1]))
            if step < threshold / 2:
                continue
            sides = []
            for a, b in ((i - n, i), (i, i + n)):
                t = np.arange(a, b) - (i - 0.5)
                sides.append(robust_value_at_zero(t, xy[a:b]))
            gap = float(np.linalg.norm(sides[1] - sides[0]))
            if gap >= threshold:
                found.append((gap, i))
    kept: list[int] = []
    for _, i in sorted(found, reverse=True):
        if all(abs(i - other) >= n for other in kept):
            kept.append(i)
    return sorted(kept)


def undistorted_foot(calibration: CameraCalibration, frame: int, xy: np.ndarray) -> np.ndarray:
    return project(np.linalg.inv(calibration.matrices[frame]), np.atleast_2d(xy))[0]


def calibration_wobble(
    calibration: CameraCalibration, times: np.ndarray, frame: int, points: np.ndarray, half: float
) -> np.ndarray:
    """Displacement in metres of fixed pitch ``points`` caused by the wobble at ``frame``.

    A fixed point draws a path in the image. The camera is assumed to move smoothly, so what
    the local quadratic does not follow is calibration error (or real shake: see ``beta``).
    """
    window = [frame]
    for direction in (-1, 1):
        f = frame + direction
        while (
            calibration.matrices.get(f) is not None and abs(times[f] - times[frame]) <= half + 1e-9
        ):
            window.append(f)
            f += direction
    window.sort()
    t = times[window] - times[frame]
    if len(np.unique(t)) < 5:
        return np.zeros_like(points)
    pixels = np.stack([project(np.linalg.inv(calibration.matrices[f]), points) for f in window])
    design = np.vander(t / half, 3, increasing=True)
    fitted = np.linalg.lstsq(design, pixels.reshape(len(window), -1), rcond=None)[0][0]
    return project(calibration.matrices[frame], fitted.reshape(-1, 2)) - points


def decompose(
    positions: Positions, calibration: CameraCalibration, times: np.ndarray
) -> tuple[dict[str, Positions], dict[int, list[int]]]:
    """Fast error of each spatial source per observation, and the persistent jumps."""
    half = HALF_WINDOW_SECONDS
    by_track: dict[int, list[int]] = defaultdict(list)
    by_frame: dict[int, list[int]] = defaultdict(list)
    for frame, tid in sorted(positions):
        by_track[tid].append(frame)
        by_frame[frame].append(tid)

    wobble: Positions = {}
    for frame, tids in by_frame.items():
        points = np.array([positions[frame, tid] for tid in tids])
        moved = calibration_wobble(calibration, times, frame, points, half)
        wobble.update({(frame, tid): move for tid, move in zip(tids, moved, strict=True)})

    parts: dict[str, Positions] = {"calibration": wobble, "across": {}, "depth": {}}
    jumps: dict[int, list[int]] = {}
    for tid, frame_list in by_track.items():
        frames = np.array(frame_list)
        xy = np.array([positions[f, tid] for f in frame_list])
        cut = persistent_jumps(frames, xy)
        jumps[tid] = [int(frames[i]) for i in cut]
        steady = xy - np.array([wobble[f, tid] for f in frame_list])
        for run in split_runs(frames, cut):
            rest = steady[run] - local_quadratic(times[frames[run]], steady[run], half)
            for frame, point, error in zip(frames[run], xy[run], rest, strict=True):
                key = int(frame), tid
                u, v = undistorted_foot(calibration, key[0], point)
                jacobian, _ = homography_jacobian(calibration.matrices[key[0]], u, v)
                du, dv = np.linalg.solve(jacobian, error)
                parts["across"][key] = jacobian[:, 0] * du
                parts["depth"][key] = jacobian[:, 1] * dv
    return parts, jumps


def calibration_beta(
    positions: Positions,
    parts: Mapping[str, Positions],
    jumps: Mapping[int, list[int]],
    times: np.ndarray,
) -> float:
    """Slope of the raw fast residual on the calibration wobble: 1 = error, 0 = real shake."""
    by_track: dict[int, list[int]] = defaultdict(list)
    for frame, tid in sorted(positions):
        by_track[tid].append(frame)
    cross = square = 0.0
    for tid, frame_list in by_track.items():
        frames = np.array(frame_list)
        cut = [frame_list.index(f) for f in jumps[tid]]
        for run in split_runs(frames, cut):
            for name, values in (("p", positions), ("c", parts["calibration"])):
                data = np.array([values[f, tid] for f in frame_list[run]])
                fast = data - local_quadratic(times[frames[run]], data, HALF_WINDOW_SECONDS)
                if name == "p":
                    raw = fast
                else:
                    cross += float((raw * fast).sum())
                    square += float((fast * fast).sum())
    return cross / square if square else math.nan


def elapsed_reachable(times: np.ndarray, fps: float) -> Callable[..., bool]:
    """``_reachable`` using content time, never stricter than the nominal frame count."""

    def reachable(start, end, frame_rate, max_speed_kmh=MAX_SPEED_KMH) -> bool:
        (i, a), (j, b) = start, end
        seconds = max(float(times[j] - times[i]), (j - i) / fps)
        return math.dist(a, b) * 3.6 / seconds <= max_speed_kmh

    return reachable


def with_positions(frames: Sequence[FrameResult], positions: Positions) -> list[FrameResult]:
    """Same frames with people moved to ``positions`` (kept inside the pitch, as the filter)."""
    result = []
    for frame in frames:
        entities = []
        for entity in frame.entities:
            new = positions.get((frame.frame_index, entity.tracker_id))
            if entity.entity_type != "ball" and new is not None:
                x = min(max(float(new[0]), 0.0), FIELD_LENGTH)
                y = min(max(float(new[1]), 0.0), FIELD_WIDTH)
                entity = replace(entity, x_metres=x, y_metres=y)
            entities.append(entity)
        result.append(replace(frame, entities=tuple(entities)))
    return result


def top_speed_kmh(tracks: Mapping[int, list[tuple[int, float, float]]], fps: float) -> float:
    """Highest displacement over 0.5 s of consecutive frames, as the Java Core measures it."""
    span = math.ceil(0.5 * fps - 1e-6)
    best = 0.0
    for obs in tracks.values():
        for a, b in zip(obs, obs[span:], strict=False):
            if b[0] - a[0] == span:
                best = max(best, math.dist(a[1:], b[1:]) * fps * 3.6 / span)
    return best


def average_window(fps: float, seconds: float) -> int:
    """Odd number of frames within ``seconds``, centred (1 ms tolerance, as the Java Core)."""
    return 2 * int((seconds / 2 + 0.001) * fps) + 1


def java_distance(tracks: Mapping[int, list[tuple[int, float, float]]], fps: float) -> float:
    """Total distance as ``DistanceSpeedStrategy``: 0.2 s centred average on each run."""
    total = 0.0
    for obs in tracks.values():
        xy = np.array([o[1:] for o in obs])
        for run in split_runs([o[0] for o in obs]):
            smooth = smooth_ma(xy[run], average_window(fps, 0.2))
            total += float(np.linalg.norm(np.diff(smooth, axis=0), axis=1).sum())
    return total


def replay(
    frames: Sequence[FrameResult],
    confidence: Mapping[Key, float],
    fps: float,
    times: np.ndarray | None = None,
) -> dict:
    """Run the real export rules; ``times`` replaces the nominal elapsed time."""
    swap = (
        nullcontext()
        if times is None
        else patch.object(export_rules, "_reachable", elapsed_reachable(times, fps))
    )
    with swap:
        exported, report = export_rules.apply_export_rules(
            frames,
            frame_rate=fps,
            player_confidence=confidence,
            clamp_tolerance_metres=1.0,
            min_player_trail_frames=ExportConfig().min_player_trail_frames,
        )
    omitted = [
        (frame.frame_index, item.track_id)
        for frame in exported
        for item in frame.discarded
        if item.reason == export_rules.SPEED_JUMP and item.entity_type == "player"
    ]
    tracks = extract_player_tracks(exported, dict(report.player_ids))
    metrics = compute_metrics(tracks, fps)
    # Fixed at seven frames in TA-158; replaced by the time window the Java Core uses.
    del metrics["smooth_02s_dist_m"], metrics["max_smooth_02s_speed_kmh"]
    metrics["java_distance_m"] = round(java_distance(tracks, fps), 2)
    metrics["top_speed_05s_kmh"] = round(top_speed_kmh(tracks, fps), 2)
    return {"omitted": omitted, "metrics": metrics}


def shapley(values: Mapping[frozenset[str], np.ndarray], sources: Sequence[str]) -> dict:
    """Order-independent share of the drop from ``{}`` to all ``sources`` removed."""
    n = len(sources)
    result = {}
    for source in sources:
        others = [s for s in sources if s != source]
        total = 0.0
        for size in range(n):
            weight = math.factorial(size) * math.factorial(n - size - 1) / math.factorial(n)
            for group in combinations(others, size):
                before = frozenset(group)
                total = total + weight * (values[before] - values[before | {source}])
        result[source] = total
    return result


def attribute(
    frames: Sequence[FrameResult],
    confidence: Mapping[Key, float],
    fps: float,
    positions: Positions,
    parts: Mapping[str, Positions],
    times: np.ndarray,
    sources: Sequence[str],
) -> tuple[dict, dict]:
    """Omissions per source, with 95% intervals from resampling whole tracks."""
    tids = sorted({tid for _, tid in positions})
    counts: dict[frozenset[str], np.ndarray] = {}
    runs = {}
    for size in range(len(sources) + 1):
        for group in combinations(sources, size):
            moved = {
                key: xy - sum((parts[s][key] for s in group if s != "cadence"), np.zeros(2))
                for key, xy in positions.items()
            }
            source_frames = with_positions(frames, moved) if set(group) - {"cadence"} else frames
            run = replay(source_frames, confidence, fps, times if "cadence" in group else None)
            per_track = Counter(tid for _, tid in run["omitted"])
            counts[frozenset(group)] = np.array([per_track[t] for t in tids], dtype=float)
            runs[frozenset(group)] = run
    shares = shapley(counts, sources)
    shares["remaining"] = counts[frozenset(sources)]
    baseline = counts[frozenset()]
    total = baseline.sum()
    picks = np.random.default_rng(133).integers(0, len(tids), (BOOTSTRAP_SAMPLES, len(tids)))
    sampled = baseline[picks].sum(axis=1)
    usable = sampled > 0
    table = {}
    for name, per_track in shares.items():
        row = {"omissions": round(float(per_track.sum()), 1)}
        if total:
            ratio = per_track[picks].sum(axis=1)[usable] / sampled[usable]
            row["percent"] = round(100 * float(per_track.sum() / total), 1)
            row["percent_ci95"] = [
                round(100 * float(q), 1) for q in np.quantile(ratio, (0.025, 0.975))
            ]
        if name != "remaining":
            row["omissions_if_only_this_removed"] = int(counts[frozenset({name})].sum())
        table[name] = row
    return table, runs


def describe_jumps(positions: Positions, jumps: Mapping[int, list[int]]) -> dict:
    """Persistent jumps, split by whether another tracked person is at either end."""
    by_frame: dict[int, dict[int, np.ndarray]] = defaultdict(dict)
    for (frame, tid), xy in positions.items():
        by_frame[frame][tid] = xy
    near = 0
    for tid, frames in jumps.items():
        for frame in frames:
            ends = [by_frame[frame - 1][tid], by_frame[frame][tid]]
            others = [
                xy for f in (frame - 1, frame) for other, xy in by_frame[f].items() if other != tid
            ]
            near += any(math.dist(a, b) <= NEIGHBOUR_METRES for a in ends for b in others)
    return {"total": sum(map(len, jumps.values())), "with_neighbour": near}


def moving_average(
    positions: Positions,
    fps: float,
    seconds: float,
    jumps: Mapping[int, list[int]] | None = None,
) -> Positions:
    """Centred average on each run of consecutive frames, window shrinking at the ends.

    With ``jumps`` the average does not cross them, so an identity switch stays visible.
    """
    window = average_window(fps, seconds)
    by_track: dict[int, list[int]] = defaultdict(list)
    for frame, tid in sorted(positions):
        by_track[tid].append(frame)
    result = {}
    for tid, frames in by_track.items():
        cut = [i for i, f in enumerate(frames) if f in (jumps or {}).get(tid, ())]
        for run in split_runs(frames, cut):
            smooth = smooth_ma(np.array([positions[f, tid] for f in frames[run]]), window)
            result.update({(f, tid): xy for f, xy in zip(frames[run], smooth, strict=True)})
    return result


def without_duplicates(
    frames: Sequence[FrameResult], confidence: Mapping[Key, float], duplicates: set[int]
) -> tuple[list[FrameResult], dict[Key, float], dict[int, int]]:
    """Drop repeated frames and renumber, as if the clip had been read at its content rate."""
    index: dict[int, int] = {}
    kept = []
    for frame in frames:
        if frame.frame_index not in duplicates:
            index[frame.frame_index] = len(index) + 1
            kept.append(replace(frame, frame_index=len(index)))
    moved = {(index[f], tid): value for (f, tid), value in confidence.items() if f in index}
    return kept, moved, index


def person_positions(frames: Sequence[FrameResult]) -> Positions:
    return {
        (frame.frame_index, e.tracker_id): np.array([e.x_metres, e.y_metres])
        for frame in frames
        for e in frame.entities
        if e.entity_type != "ball"
    }


def jumps_still_caught(omitted: Iterable[Key], jumps: Mapping[int, list[int]]) -> int:
    """Persistent jumps with an omission of the same track from the jump to 5 frames later."""
    found = set(omitted)
    return sum(
        any((f, tid) in found for f in range(j, j + 6))
        for tid, frames in jumps.items()
        for j in frames
    )


def compare_fixes(
    frames: Sequence[FrameResult],
    confidence: Mapping[Key, float],
    fps: float,
    duplicates: set[int],
    jumps: Mapping[int, list[int]],
) -> dict:
    """Omissions and distance for candidate corrections through the unmodified rule."""
    inputs = {"": (list(frames), dict(confidence), fps, jumps)}
    if duplicates:
        kept, conf, index = without_duplicates(frames, confidence, duplicates)
        # A repeated frame holds no new position: its jump belongs to the next one kept.
        moved = {
            tid: [index[next(f for f in range(j, len(frames) + 1) if f in index)] for j in js]
            for tid, js in jumps.items()
        }
        inputs["content_rate"] = (kept, conf, fps * len(kept) / len(frames), moved)
    result = {}
    for prefix, (base, conf, rate, cuts) in inputs.items():
        original = person_positions(base)
        candidates = {
            "as_is": original,
            "average_0.1s": moving_average(original, rate, 0.1),
            "average_0.2s": moving_average(original, rate, 0.2),
            "average_0.1s_split": moving_average(original, rate, 0.1, cuts),
            "average_0.2s_split": moving_average(original, rate, 0.2, cuts),
        }
        for label, used in candidates.items():
            run = replay(with_positions(base, used), conf, rate)
            shift = [float(np.linalg.norm(used[k] - original[k])) for k in original]
            result[f"{prefix}+{label}" if prefix else label] = {
                "speed_jump_player": len(run["omitted"]),
                **run["metrics"],
                "shift_p50_p95_max_m": [
                    round(float(q), 3) for q in np.quantile(shift, (0.5, 0.95, 1.0))
                ],
                "persistent_jumps_caught": jumps_still_caught(run["omitted"], cuts),
            }
    return result


def load_boxes(folder: Path) -> dict[Key, np.ndarray]:
    """Tracker boxes ``{frame: {track: [x1, y1, x2, y2, _]}}`` saved next to the batches."""
    result = {}
    for path in sorted(folder.glob("batch_*.json")):
        for frame, boxes in json.loads(path.read_text(encoding="utf-8")).items():
            for tid, box in boxes.items():
                values = np.array(box[:4], dtype=float)
                if values.shape != (4,) or not np.isfinite(values).all():
                    raise ValueError(f"Bad box for track {tid} at frame {frame}: {path}")
                result[int(frame), int(tid)] = values
    return result


def match_detections(
    path: Path, positions: Positions, calibration: CameraCalibration
) -> tuple[dict[Key, np.ndarray], Positions]:
    """Raw detector box and its position for each tracked person: one to one, nearest first."""
    payload = json.loads(path.read_text(encoding="utf-8"))
    people = {int(k) for k, name in payload["names"].items() if name not in ("ball", "sports ball")}
    by_frame: dict[int, list[int]] = defaultdict(list)
    for frame, tid in positions:
        by_frame[frame].append(tid)
    boxes, raw = {}, {}
    for record in payload["frames"]:
        frame = int(record["frame_index"])
        matrix = calibration.matrices.get(frame)
        found = [b for b, c in zip(record["xyxy"], record["cls"], strict=True) if int(c) in people]
        if matrix is None or not found or not by_frame[frame]:
            continue
        array = np.array(found, dtype=float)
        feet = np.column_stack([(array[:, 0] + array[:, 2]) / 2, array[:, 3]])
        metres = project(matrix, calibration.lens.undistort(feet))
        tids = by_frame[frame]
        gaps = np.linalg.norm(
            np.array([positions[frame, t] for t in tids])[:, None] - metres[None], axis=2
        )
        used_t, used_b = set(), set()
        for flat in np.argsort(gaps, axis=None):
            t, b = np.unravel_index(flat, gaps.shape)
            if gaps[t, b] > MATCH_METRES:
                break
            if t not in used_t and b not in used_b:
                used_t.add(t)
                used_b.add(b)
                boxes[frame, tids[t]] = array[b]
                raw[frame, tids[t]] = metres[b]
    return boxes, raw


def box_edges(
    boxes: Mapping[Key, np.ndarray], jumps: Mapping[int, list[int]], times: np.ndarray
) -> dict:
    """Fast wobble in pixels (robust sigma) of the box edges and how top and bottom relate."""
    by_track: dict[int, list[int]] = defaultdict(list)
    for frame, tid in sorted(boxes):
        by_track[tid].append(frame)
    rest = []
    for tid, frames in by_track.items():
        cut = [i for i, f in enumerate(frames) if f in jumps.get(tid, ())]
        for run in split_runs(frames, cut):
            data = np.array([boxes[f, tid] for f in frames[run]])
            t = times[np.array(frames[run])]
            if len(data) >= 8:
                rest.append(data - local_quadratic(t, data, HALF_WINDOW_SECONDS))
    left, top, right, bottom = np.vstack(rest).T

    def sigma(values: np.ndarray) -> float:
        return round(float(1.4826 * np.median(np.abs(values - np.median(values)))), 2)

    return {
        "sigma_px": {
            "left": sigma(left),
            "right": sigma(right),
            "centre_x": sigma((left + right) / 2),
            "top": sigma(top),
            "bottom": sigma(bottom),
        },
        "top_bottom_correlation": round(float(np.corrcoef(top, bottom)[0, 1]), 2),
    }


def box_steps_at_omissions(boxes: Mapping[Key, np.ndarray], omitted: Sequence[Key]) -> dict:
    """How the box changed in the step that started each omission, and whether it overlapped."""
    by_frame: dict[int, dict[int, np.ndarray]] = defaultdict(dict)
    for (frame, tid), box in boxes.items():
        by_frame[frame][tid] = box

    def overlaps(key: Key) -> bool:
        x1, y1, x2, y2 = boxes[key]
        area = (x2 - x1) * (y2 - y1)
        return any(
            max(0.0, min(x2, b[2]) - max(x1, b[0])) * max(0.0, min(y2, b[3]) - max(y1, b[1]))
            > 0.05 * area
            for tid, b in by_frame[key[0]].items()
            if tid != key[1]
        )

    known = set(omitted)
    starts = [
        (f, tid)
        for f, tid in omitted
        if (f - 1, tid) not in known and (f, tid) in boxes and (f - 1, tid) in boxes
    ]
    if not starts:
        return {"events": 0}
    steps = np.abs([boxes[f, tid] - boxes[f - 1, tid] for f, tid in starts])
    names = ("left", "top", "right", "bottom")
    medians = np.median(steps, axis=0)
    return {
        "events": len(starts),
        "median_step_px": {n: round(float(v), 1) for n, v in zip(names, medians, strict=True)},
        "percent_bottom_moves_over_twice_top": round(
            100 * float(np.mean(steps[:, 3] > 2 * steps[:, 1])), 1
        ),
        "percent_overlapped": round(100 * float(np.mean([overlaps(k) for k in starts])), 1),
        "percent_overlapped_all": round(100 * float(np.mean([overlaps(k) for k in boxes])), 1),
    }


def scales(
    positions: Positions,
    parts: Mapping[str, Positions],
    calibration: CameraCalibration,
    omitted: Iterable[Key],
) -> dict:
    """Robust size of each source and how one pixel projects, overall and at the omissions."""
    omitted = [key for key in omitted if key in parts["depth"]]

    def summary(keys: Iterable[Key]) -> dict:
        keys = list(keys)
        if not keys:
            return {}
        norms = {
            name: np.array([np.linalg.norm(values[k]) for k in keys])
            for name, values in parts.items()
        }
        pixel = []
        for frame, tid in keys:
            u, v = undistorted_foot(calibration, frame, positions[frame, tid])
            jacobian, _ = homography_jacobian(calibration.matrices[frame], u, v)
            pixel.append(np.linalg.norm(jacobian, axis=0))
        across, depth = np.median(np.array(pixel), axis=0)
        return {
            "error_cm_p50_p95": {
                name: [round(100 * float(q), 1) for q in np.quantile(v, (0.5, 0.95))]
                for name, v in norms.items()
            },
            "cm_per_pixel_across": round(100 * float(across), 1),
            "cm_per_pixel_depth": round(100 * float(depth), 1),
        }

    return {"all": summary(positions), "at_omissions": summary(omitted)}


def smooth_speeds(
    positions: Positions, parts: Mapping[str, Positions], times: np.ndarray, omitted: set[Key]
) -> dict:
    """Speed left after removing the fast error: how fast the person was really going."""
    smooth = {
        key: xy - parts["calibration"][key] - parts["across"][key] - parts["depth"][key]
        for key, xy in positions.items()
    }
    everyone, at_omission = [], []
    for (frame, tid), xy in smooth.items():
        before = smooth.get((frame - 3, tid))
        if before is None or times[frame] <= times[frame - 3]:
            continue
        speed = math.dist(xy, before) * 3.6 / float(times[frame] - times[frame - 3])
        everyone.append(speed)
        if (frame, tid) in omitted:
            at_omission.append(speed)

    def row(values: list[float]) -> dict:
        if not values:
            return {}
        p50, p90 = np.quantile(values, (0.5, 0.9))
        over = float(np.mean(np.array(values) > MAX_SPEED_KMH))
        return {
            "p50_kmh": round(float(p50), 1),
            "p90_kmh": round(float(p90), 1),
            "percent_over_limit": round(100 * over, 1),
        }

    return {"all": row(everyone), "at_omissions": row(at_omission)}


def measure(
    batches: Path,
    calibration_path: Path,
    fps: float,
    *,
    boxes: Path | None = None,
    detections: Path | None = None,
    duplicates: set[int] | None = None,
    other_calibrations: Sequence[Path] = (),
) -> dict:
    frames, confidence = load_batch_frames(batches)
    calibration = load_camera_calibration(calibration_path)
    duplicates = duplicates or set()
    if [f.frame_index for f in frames] != list(range(1, len(frames) + 1)):
        raise ValueError("The batches must hold every frame from 1 on")
    if len(calibration.matrices) != len(frames):
        raise ValueError("The calibration and the batches have different frame counts")
    times = content_times(len(frames), fps, duplicates)
    positions = person_positions(frames)
    missing = [key for key in positions if calibration.matrices[key[0]] is None]
    if missing:
        raise ValueError(f"Positions without calibration, wrong file? First: {missing[0]}")

    report: dict = {
        "frames": len(frames),
        "fps": fps,
        "repeated_frames": len(duplicates),
        "content_fps": round(fps * (len(frames) - 1 - len(duplicates)) / (len(frames) - 1), 2),
    }
    tracker_boxes = load_boxes(boxes) if boxes else {}
    if tracker_boxes:
        # The saved matrices must reproduce the saved metres, or every number below is wrong.
        errors = []
        for (frame, tid), xy in positions.items():
            x1, _, x2, y2 = tracker_boxes[frame, tid]
            foot = calibration.lens.undistort(np.array([[(x1 + x2) / 2, y2]]))
            errors.append(np.linalg.norm(project(calibration.matrices[frame], foot)[0] - xy))
        report["reprojection_check_m_p50_p95"] = [
            round(float(q), 4) for q in np.quantile(errors, (0.5, 0.95))
        ]
    parts, jumps = decompose(positions, calibration, times)
    sources = SOURCES if duplicates else SOURCES[1:]
    table, runs = attribute(frames, confidence, fps, positions, parts, times, sources)
    baseline = runs[frozenset()]
    omitted = set(baseline["omitted"])
    report["baseline"] = {"speed_jump_player": len(omitted), **baseline["metrics"]}
    report["by_source"] = table
    report["calibration_beta"] = round(calibration_beta(positions, parts, jumps, times), 2)
    near_jump = {(f, tid) for tid, js in jumps.items() for j in js for f in range(j, j + 30)}
    rest = runs[frozenset(sources)]["omitted"]
    report["persistent_jumps"] = {
        **describe_jumps(positions, jumps),
        "remaining_omissions_within_30_frames": sum(key in near_jump for key in rest),
    }
    report["scales"] = scales(positions, parts, calibration, omitted)
    report["smooth_speed"] = smooth_speeds(positions, parts, times, omitted)
    if tracker_boxes:
        used_boxes = {k: b for k, b in tracker_boxes.items() if k in positions}
        report["tracker_box_edges"] = box_edges(used_boxes, jumps, times)
        report["box_steps_at_omissions"] = box_steps_at_omissions(used_boxes, baseline["omitted"])
        for path in other_calibrations:
            other = load_camera_calibration(path)
            moved = {}
            for (frame, tid), xy in positions.items():
                matrix = other.matrices.get(frame)
                if matrix is None:
                    moved[frame, tid] = xy
                    continue
                x1, _, x2, y2 = tracker_boxes[frame, tid]
                foot = other.lens.undistort(np.array([[(x1 + x2) / 2, y2]]))
                moved[frame, tid] = project(matrix, foot)[0]
            run = replay(with_positions(frames, moved), confidence, fps)
            report.setdefault("other_calibrations", {})[path.parent.name] = {
                "speed_jump_player": len(run["omitted"]),
                **run["metrics"],
            }
    if detections:
        raw_boxes, raw = match_detections(detections, positions, calibration)
        run = replay(with_positions(frames, {**positions, **raw}), confidence, fps)
        report["raw_detector"] = {
            "matched_percent": round(100 * len(raw) / len(positions), 1),
            "speed_jump_player": len(run["omitted"]),
            **run["metrics"],
            "box_edges": box_edges(raw_boxes, jumps, times),
            "box_steps_at_omissions": box_steps_at_omissions(raw_boxes, baseline["omitted"]),
        }
    report["fixes"] = compare_fixes(frames, confidence, fps, duplicates, jumps)
    return report


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("batches", type=Path, help="Folder with batch_*.json")
    parser.add_argument("calibration", type=Path, help="camera_calibration.json of that run")
    parser.add_argument("--fps", type=float, required=True, help="frame_rate of tracking.json")
    parser.add_argument("--video", type=Path, help="Clip, to find repeated frames")
    parser.add_argument("--boxes", type=Path, help="Folder with the tracker boxes")
    parser.add_argument("--detections", type=Path, help="Raw detections JSON")
    parser.add_argument("--other-calibration", type=Path, action="append", default=[])
    parser.add_argument("--output", type=Path, help="Write the JSON report here (outside Git)")
    args = parser.parse_args(argv)
    if not (math.isfinite(args.fps) and args.fps > 0):
        parser.error("--fps must be positive")
    if args.other_calibration and not args.boxes:
        parser.error("--other-calibration needs --boxes")
    duplicates = find_duplicates(frame_differences(args.video)) if args.video else set()
    report = measure(
        args.batches,
        args.calibration,
        args.fps,
        boxes=args.boxes,
        detections=args.detections,
        duplicates=duplicates,
        other_calibrations=args.other_calibration,
    )
    text = json.dumps(report, indent=2, ensure_ascii=False)
    if args.output:
        args.output.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
