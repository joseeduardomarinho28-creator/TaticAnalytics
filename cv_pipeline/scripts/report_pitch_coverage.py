"""Report player and ball coverage by pitch region from checkpoint batches (TA-188)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from exporter import DEFAULT_CLAMP_TOLERANCE_METRES
from field_model import FIELD_LENGTH, FIELD_WIDTH
from pitch_coverage import (
    PitchGrid,
    analyze_pitch_coverage,
    ensure_within_root,
    load_batch_frames,
    render_markdown,
)


def _resolve_batches_dir(input_dir: Path, authorized_root: Path) -> Path:
    candidate = input_dir / "work" / "batches"
    if candidate.is_dir():
        return ensure_within_root(candidate, authorized_root)
    return ensure_within_root(input_dir, authorized_root)


def _detect_fps(input_dir: Path, authorized_root: Path) -> float | None:
    """Auto-detect frame_rate only from tracking.json directly inside the user-provided root."""
    tracking_path = input_dir / "tracking.json"
    if not tracking_path.is_file():
        return None
    resolved = ensure_within_root(tracking_path, authorized_root)
    try:
        payload = json.loads(resolved.read_text(encoding="utf-8"))
        fps = payload.get("match_info", {}).get("frame_rate")
        if isinstance(fps, (int, float)) and not isinstance(fps, bool) and fps > 0:
            return float(fps)
    except (OSError, ValueError, TypeError):
        return None
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Report player and ball coverage by pitch region from saved checkpoint batches."
    )
    parser.add_argument(
        "input_dir",
        type=Path,
        help="Directory containing batch_*.json files (or a run directory with work/batches).",
    )
    parser.add_argument(
        "--fps",
        type=float,
        default=None,
        help=(
            "Video frame rate. Defaults to tracking.json match_info.frame_rate "
            "inside input_dir if found, else 30.0."
        ),
    )
    parser.add_argument(
        "--clip-name", type=str, default=None, help="Label for the clip in outputs."
    )
    parser.add_argument(
        "--x-bins", type=int, default=3, help="Number of bins along pitch length (x)."
    )
    parser.add_argument(
        "--y-bins", type=int, default=2, help="Number of bins along pitch width (y)."
    )
    parser.add_argument(
        "--near-side",
        choices=("bottom", "top"),
        default="bottom",
        help="Which y edge is closer to the camera ('bottom' = y=68m, 'top' = y=0m).",
    )
    parser.add_argument("--pitch-length", type=float, default=FIELD_LENGTH)
    parser.add_argument("--pitch-width", type=float, default=FIELD_WIDTH)
    parser.add_argument(
        "--clamp-tolerance-metres",
        type=float,
        default=DEFAULT_CLAMP_TOLERANCE_METRES,
    )
    parser.add_argument("--min-player-trail-frames", type=int, default=None)
    parser.add_argument(
        "--json-out", type=Path, default=None, help="Write JSON report to this path."
    )
    parser.add_argument(
        "--md-out", type=Path, default=None, help="Write Markdown report to this path."
    )
    parser.add_argument(
        "--format",
        choices=("markdown", "json"),
        default="markdown",
        help="Format printed to stdout (default: markdown).",
    )
    args = parser.parse_args(argv)

    authorized_root = args.input_dir.resolve(strict=True)
    batches_dir = _resolve_batches_dir(args.input_dir, authorized_root)
    fps = (
        args.fps if args.fps is not None else (_detect_fps(args.input_dir, authorized_root) or 30.0)
    )
    clip_name = args.clip_name or args.input_dir.name

    frames, confidence = load_batch_frames(batches_dir, authorized_root=authorized_root)
    grid = PitchGrid(
        x_bins=args.x_bins,
        y_bins=args.y_bins,
        pitch_length=args.pitch_length,
        pitch_width=args.pitch_width,
        near_side=args.near_side,
    )
    report = analyze_pitch_coverage(
        frames,
        fps=fps,
        grid=grid,
        player_confidence=confidence,
        clamp_tolerance_metres=args.clamp_tolerance_metres,
        min_player_trail_frames=args.min_player_trail_frames,
        clip_name=clip_name,
    )

    json_text = json.dumps(report, indent=2)
    md_text = render_markdown(report)

    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json_text + "\n", encoding="utf-8")
    if args.md_out is not None:
        args.md_out.parent.mkdir(parents=True, exist_ok=True)
        args.md_out.write_text(md_text, encoding="utf-8")

    print(json_text if args.format == "json" else md_text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
