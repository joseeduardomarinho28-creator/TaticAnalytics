"""Count players per frame at each pipeline stage of a finished run (TA-216).

Reads only files a run already wrote, never the video, and changes nothing:

- ``work/batches/batch_*.json``: tracker output (``lifecycle.observed``), whether the
  frame had a calibration, the tracks with a position in metres inside the pitch
  margin, and which of them were confirmed;
- ``work/camera_motion/camera_calibration.json`` (optional): why a frame has no
  homography;
- ``tracking.json`` (optional): the players actually exported.

With ``--replay-export`` the export rules are run again on the batches, exactly as
``pipeline.run_pipeline`` does after tracking, to count per frame what each rule
removed. The replay is checked against ``tracking.json`` frame by frame.

Stages, for players (detector classes ``player`` and ``goalkeeper``):

1. ``observed``: identities the tracker returned in the frame. In uncalibrated frames
   this is every usable detection; in calibrated frames the pre-tracker pitch filter
   already ran, so it equals the next stage's input.
2. ``calibrated``: whether the frame had a homography.
3. ``metres``: tracks with a position in metres accepted by the pitch filter.
4. ``confirmed``: those tracks already confirmed by the tracker.
5. one column per export rule, then ``exported``.

Only aggregated numbers are printed; nothing about the match leaves the machine.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from pitch_coverage import ensure_within_root  # noqa: E402
from repeated_frames import load_frame_map  # noqa: E402

PLAYER_CLASSES = frozenset({"player", "goalkeeper"})
MAX_INPUT_BYTES = 512 * 1024 * 1024
DEFAULT_WINDOW_SECONDS = 5.0

# Calibration categories, matched on ASCII fragments of camera_motion's reasons so a
# report written with a different text encoding still classifies.
CAL_OK = "calibrated"
CAL_TEMPORAL = "temporal_inconsistency"
CAL_SINGLE_UNVERIFIED = "single_source_unverified"
CAL_SINGLE_SOURCE = "single_source_far_or_weak"
CAL_FEW_MATCHES = "few_matches"
CAL_KEYFRAMES = "keyframes_disagree"
CAL_OTHER = "other"
CAL_UNKNOWN = "unknown"

CAUSE_CALIBRATION = "no_calibration"
CAUSE_NOT_SEEN = "not_seen_by_tracker"
CAUSE_PITCH = "outside_pitch_or_filtered"
CAUSE_UNCONFIRMED = "unconfirmed_tracks"
CAUSE_EXPORT = "export_rules"
CAUSE_NONE = "has_players"


def calibration_category(reason: object, has_matrix: bool) -> str:
    """Group a ``camera_calibration.json`` frame by why it has (no) homography."""
    if has_matrix:
        return CAL_OK
    if not isinstance(reason, str) or not reason:
        return CAL_UNKNOWN
    text = reason.lower()
    if text.startswith("inconsist"):
        return CAL_TEMPORAL
    if text.startswith("fonte") and "sem verifica" in text:
        return CAL_SINGLE_UNVERIFIED
    if text.startswith("fonte"):
        return CAL_SINGLE_SOURCE
    if text.startswith("poucas corresp"):
        return CAL_FEW_MATCHES
    if text.startswith("quadros-chave") or text.startswith("mistura"):
        return CAL_KEYFRAMES
    return CAL_OTHER


def _check_size(path: Path) -> None:
    if path.stat().st_size > MAX_INPUT_BYTES:
        raise ValueError(f"{path} is larger than {MAX_INPUT_BYTES} bytes")


def _read_json(path: Path, root: Path) -> Any:
    resolved = ensure_within_root(path, root)
    _check_size(resolved)
    try:
        return json.loads(resolved.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"Invalid JSON file {path}: {exc}") from exc


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def load_batch_records(batches_dir: Path, root: Path) -> list[dict[str, Any]]:
    """Return the raw checkpoint records ordered by frame, validating their shape."""
    resolved_dir = ensure_within_root(batches_dir, root)
    files = sorted(resolved_dir.glob("batch_*.json"))
    if not files:
        raise FileNotFoundError(f"No batch_*.json files found in {batches_dir}")
    records: dict[int, dict[str, Any]] = {}
    for path in files:
        payload = _read_json(path, root)
        frames = payload.get("frames") if isinstance(payload, dict) else None
        if not isinstance(frames, list):
            raise ValueError(f"Invalid batch file {path}: expected an object with 'frames'")
        for rec in frames:
            if not isinstance(rec, dict) or not _is_int(rec.get("frame_index")):
                raise ValueError(f"Invalid batch file {path}: frame without integer index")
            index = rec["frame_index"]
            if index < 1 or index in records:
                raise ValueError(f"Invalid batch file {path}: bad or repeated frame {index}")
            if not isinstance(rec.get("calibrated"), bool):
                raise ValueError(f"Invalid batch file {path}: frame {index} lacks 'calibrated'")
            tracks = rec.get("tracks")
            lifecycle = rec.get("lifecycle")
            if not isinstance(tracks, list) or not all(isinstance(t, dict) for t in tracks):
                raise ValueError(f"Invalid batch file {path}: frame {index} 'tracks'")
            if not isinstance(lifecycle, dict) or not isinstance(lifecycle.get("observed"), list):
                raise ValueError(f"Invalid batch file {path}: frame {index} 'lifecycle'")
            records[index] = rec
    return [records[i] for i in sorted(records)]


def load_calibration_categories(path: Path, root: Path) -> dict[int, str]:
    """Map frame index to ``calibration_category`` from ``camera_calibration.json``."""
    payload = _read_json(path, root)
    frames = payload.get("frames") if isinstance(payload, dict) else None
    if not isinstance(frames, list):
        raise ValueError(f"Invalid camera calibration {path}: missing 'frames'")
    out: dict[int, str] = {}
    for item in frames:
        if not isinstance(item, dict) or not _is_int(item.get("frame_index")):
            raise ValueError(f"Invalid camera calibration {path}: frame without index")
        index = item["frame_index"]
        if index < 1 or index in out:
            raise ValueError(f"Invalid camera calibration {path}: bad or repeated frame {index}")
        has_matrix = item.get("matrix_undistorted_pixel_to_metre") is not None
        out[index] = calibration_category(item.get("reason"), has_matrix)
    return out


def load_exported_players(path: Path, root: Path) -> tuple[dict[int, int], float | None]:
    """Players per ``frame_id`` in an exported ``tracking.json`` and its frame rate."""
    payload = _read_json(path, root)
    if load_frame_map(path) is not None:
        raise ValueError(f"The run of {path} skipped repeated frames: its frames are renumbered")
    frames = payload.get("frames") if isinstance(payload, dict) else None
    if not isinstance(frames, list):
        raise ValueError(f"Invalid tracking file {path}: missing 'frames'")
    counts: dict[int, int] = {}
    for frame in frames:
        if not isinstance(frame, dict) or not _is_int(frame.get("frame_id")):
            raise ValueError(f"Invalid tracking file {path}: frame without integer id")
        if frame["frame_id"] < 1 or frame["frame_id"] in counts:
            raise ValueError(
                f"Invalid tracking file {path}: bad or repeated frame {frame['frame_id']}"
            )
        entities = frame.get("entities")
        if not isinstance(entities, list):
            raise ValueError(f"Invalid tracking file {path}: frame without 'entities'")
        counts[frame["frame_id"]] = sum(
            1 for e in entities if isinstance(e, dict) and e.get("type") == "player"
        )
    info = payload.get("match_info")
    rate = info.get("frame_rate") if isinstance(info, dict) else None
    fps = float(rate) if isinstance(rate, (int, float)) and not isinstance(rate, bool) else None
    if fps is not None and not (math.isfinite(fps) and fps > 0):
        fps = None
    return counts, fps


@dataclass
class FrameStages:
    frame_index: int
    observed: int
    calibrated: bool
    calibration: str
    metres: int
    confirmed: int
    rule_omissions: Counter[str] = field(default_factory=Counter)
    replayed: int | None = None
    exported: int | None = None

    @property
    def final(self) -> int | None:
        """Players at the end of the chain: the file when given, else the replay."""
        return self.exported if self.exported is not None else self.replayed

    def cause_of_zero(self) -> str:
        """First stage at which this frame has no player left."""
        final = self.final
        if final is not None and final > 0:
            return CAUSE_NONE
        if not self.calibrated:
            return CAUSE_CALIBRATION
        if self.observed == 0:
            return CAUSE_NOT_SEEN
        if self.metres == 0:
            return CAUSE_PITCH
        if self.confirmed == 0:
            return CAUSE_UNCONFIRMED
        if final is None:
            return CAUSE_NONE
        return CAUSE_EXPORT


def build_frame_stages(
    records: Sequence[Mapping[str, Any]],
    *,
    calibration: Mapping[int, str] | None = None,
    exported: Mapping[int, int] | None = None,
    replay: Mapping[int, tuple[Counter[str], int]] | None = None,
) -> list[FrameStages]:
    rows = []
    for rec in records:
        index = int(rec["frame_index"])
        observed = sum(
            1
            for item in rec["lifecycle"]["observed"]
            if isinstance(item, (list, tuple)) and len(item) == 2 and item[1] in PLAYER_CLASSES
        )
        players = [t for t in rec["tracks"] if t.get("class_name") in PLAYER_CLASSES]
        calibrated = bool(rec["calibrated"])
        if calibration is not None:
            category = calibration.get(index, CAL_UNKNOWN)
        else:
            category = CAL_OK if calibrated else CAL_UNKNOWN
        row = FrameStages(
            frame_index=index,
            observed=observed,
            calibrated=calibrated,
            calibration=category,
            metres=len(players),
            confirmed=sum(1 for t in players if t.get("confirmed") is True),
        )
        if replay is not None and index in replay:
            row.rule_omissions, row.replayed = replay[index]
        if exported is not None:
            row.exported = exported.get(index)
        rows.append(row)
    return rows


def _mean(values: Iterable[float]) -> float | None:
    values = list(values)
    return sum(values) / len(values) if values else None


def summarize(rows: Sequence[FrameStages], fps: float, *, start: float, end: float) -> dict:
    """Aggregate the frames whose timestamp ``frame_index / fps`` lies in ``[start, end)``."""
    chosen = [r for r in rows if start <= r.frame_index / fps < end]
    rules = sorted({reason for r in chosen for reason in r.rule_omissions})
    finals = [r.final for r in chosen if r.final is not None]
    return {
        "start_seconds": start,
        "end_seconds": end,
        "frames": len(chosen),
        "calibrated_frames": sum(r.calibrated for r in chosen),
        "mean_observed": _mean(r.observed for r in chosen),
        "mean_observed_uncalibrated": _mean(r.observed for r in chosen if not r.calibrated),
        "mean_metres": _mean(r.metres for r in chosen),
        "mean_confirmed": _mean(r.confirmed for r in chosen),
        "rule_omissions": {
            reason: sum(r.rule_omissions[reason] for r in chosen) for reason in rules
        },
        "mean_final": _mean(finals),
        "zero_final_frames": sum(1 for v in finals if v == 0),
        "zero_causes": dict(Counter(r.cause_of_zero() for r in chosen if r.final == 0)),
        "calibration": dict(Counter(r.calibration for r in chosen)),
    }


def windows(rows: Sequence[FrameStages], fps: float, width: float) -> list[dict]:
    if not rows:
        return []
    last = max(r.frame_index for r in rows) / fps
    count = max(1, math.ceil((last + 1e-9) / width))
    return [summarize(rows, fps, start=i * width, end=(i + 1) * width) for i in range(count)]


def replay_export_rules(
    records: Sequence[dict[str, Any]],
    calibration_path: Path,
    *,
    fps: float,
    config_path: Path | None,
    pitch_margin: float | None,
) -> dict[int, tuple[Counter[str], int]]:
    """Run team classification and the export rules again, as ``run_pipeline`` does."""
    from camera_motion import load_camera_calibration
    from config import FULL_PIPELINE_CONFIG, load_config
    from export_rules import apply_export_rules
    from pipeline import _classify_and_build_frames

    if config_path is None:
        cfg = FULL_PIPELINE_CONFIG
    else:
        _check_size(config_path)
        cfg = load_config(config_path, defaults=FULL_PIPELINE_CONFIG)
    margin = cfg.pitch.margin_metres if pitch_margin is None else pitch_margin
    _check_size(calibration_path)
    calibration = load_camera_calibration(calibration_path)
    _, frames, confidence, _ = _classify_and_build_frames(list(records), calibration, cfg)
    ruled, _ = apply_export_rules(
        frames,
        frame_rate=fps,
        player_confidence=confidence,
        clamp_tolerance_metres=margin,
        min_player_trail_frames=cfg.export.min_player_trail_frames,
        require_player_teams=True,
        max_ball_speed_kmh=cfg.export.max_ball_speed_kmh,
        stationary_ball_min_seconds=cfg.export.stationary_ball_min_seconds,
    )
    out: dict[int, tuple[Counter[str], int]] = {}
    for frame in ruled:
        omissions = Counter(d.reason for d in frame.discarded if d.entity_type == "player")
        players = sum(1 for e in frame.entities if e.entity_type == "player")
        out[frame.frame_index] = (omissions, players)
    return out


def report(rows: Sequence[FrameStages], fps: float, width: float) -> dict:
    zero = [r for r in rows if r.final == 0]
    mismatches = sum(
        1
        for r in rows
        if r.replayed is not None and r.exported is not None and r.replayed != r.exported
    )
    uncal_seen = [r for r in rows if not r.calibrated and r.observed > 0]
    return {
        "frames": len(rows),
        "fps": fps,
        "overall": summarize(rows, fps, start=0.0, end=math.inf),
        "zero_frames": len(zero),
        "zero_causes": dict(Counter(r.cause_of_zero() for r in zero)),
        "zero_calibration_categories": dict(
            Counter(r.calibration for r in zero if not r.calibrated)
        ),
        "uncalibrated_frames_with_observed_players": len(uncal_seen),
        "replay_mismatched_frames": mismatches,
        "windows": windows(rows, fps, width),
    }


def _fmt(value: float | None) -> str:
    return "-" if value is None else f"{value:.1f}"


def render_markdown(result: Mapping[str, Any]) -> str:
    lines = [
        f"Quadros: {result['frames']} | sem jogador ao final: {result['zero_frames']}",
        f"Causa do zero: {result['zero_causes']}",
        f"Calibração nos quadros zerados: {result['zero_calibration_categories']}",
        "Quadros sem calibração em que o rastreador via jogadores: "
        f"{result['uncalibrated_frames_with_observed_players']}",
        f"Quadros em que a reexecução difere do arquivo: {result['replay_mismatched_frames']}",
        "",
        "| Janela (s) | Quadros | Calibrados | Vistos | Em metros | Confirmados | "
        "Exportados | Zerados | Omitidos por regra |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---|",
    ]
    for w in result["windows"]:
        lines.append(
            f"| {w['start_seconds']:g}-{w['end_seconds']:g} | {w['frames']} | "
            f"{w['calibrated_frames']} | {_fmt(w['mean_observed'])} | {_fmt(w['mean_metres'])} | "
            f"{_fmt(w['mean_confirmed'])} | {_fmt(w['mean_final'])} | "
            f"{w['zero_final_frames']} | {w['rule_omissions'] or '-'} |"
        )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "run_dir", type=Path, help="Run directory with work/batches (and tracking.json)."
    )
    parser.add_argument("--fps", type=float, default=None, help="Default: tracking.json.")
    parser.add_argument("--window-seconds", type=float, default=DEFAULT_WINDOW_SECONDS)
    parser.add_argument(
        "--replay-export", action="store_true", help="Count omissions per export rule."
    )
    parser.add_argument("--config", type=Path, default=None, help="Pipeline config used.")
    parser.add_argument("--pitch-margin", type=float, default=None)
    parser.add_argument("--json", type=Path, default=None, help="Write the aggregates here.")
    args = parser.parse_args(argv)

    if not (math.isfinite(args.window_seconds) and args.window_seconds > 0):
        parser.error("--window-seconds must be positive")
    root = args.run_dir
    records = load_batch_records(root / "work" / "batches", root)
    calib_path = root / "work" / "camera_motion" / "camera_calibration.json"
    calibration = load_calibration_categories(calib_path, root) if calib_path.is_file() else None
    tracking_path = root / "tracking.json"
    exported, file_fps = (
        load_exported_players(tracking_path, root) if tracking_path.is_file() else (None, None)
    )
    fps = args.fps if args.fps is not None else file_fps
    if fps is None or not (math.isfinite(fps) and fps > 0):
        parser.error("--fps is required when tracking.json gives no frame rate")
    replay = None
    if args.replay_export:
        if not calib_path.is_file():
            parser.error("--replay-export needs work/camera_motion/camera_calibration.json")
        replay = replay_export_rules(
            records,
            ensure_within_root(calib_path, root),
            fps=fps,
            config_path=args.config,
            pitch_margin=args.pitch_margin,
        )
    rows = build_frame_stages(records, calibration=calibration, exported=exported, replay=replay)
    result = report(rows, fps, args.window_seconds)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.stdout.write(render_markdown(result))
    if args.json is not None:
        args.json.write_text(
            json.dumps(result, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
