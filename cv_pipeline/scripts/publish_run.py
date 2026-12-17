"""Publish a finished CV pipeline run to the local TaticAnalytics inbox (TA-181).

Usable standalone after ``scripts/run_pipeline.py`` and/or ``src/annotate_video.py``.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

_SRC_DIR = str(Path(__file__).resolve().parents[1] / "src")
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from inbox_publish import InboxPublishError, default_inbox_dir, publish_run  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Publish a finished tracking.json run into a new subfolder of the local "
            "TaticAnalytics inbox."
        )
    )
    parser.add_argument(
        "--tracking",
        required=True,
        type=Path,
        help="Path to the contract-v1 tracking.json produced by the pipeline",
    )
    parser.add_argument(
        "--video",
        required=True,
        type=Path,
        help="Path to the original source video (stored as reference, never copied)",
    )
    parser.add_argument(
        "--inbox-dir",
        type=Path,
        default=None,
        help=f"Destination inbox directory (default: {default_inbox_dir()})",
    )
    parser.add_argument(
        "--run-id",
        default=None,
        help="Optional explicit run folder name (must not already exist in the inbox)",
    )
    annotated_group = parser.add_mutually_exclusive_group()
    annotated_group.add_argument(
        "--annotated-video",
        type=Path,
        default=None,
        help="Optional local path to an annotated video (resolved against CWD, never copied)",
    )
    annotated_group.add_argument(
        "--annotated-video-relative",
        default=None,
        help=(
            "Optional explicit run-relative POSIX path to an annotated video placed inside "
            "the run folder (e.g. annotated.mp4 for Kaggle bundles)"
        ),
    )
    parser.add_argument(
        "--portable",
        action="store_true",
        help=(
            "Omit the host-specific absolute source_video.path (writes null while keeping "
            "file_name, file_size_bytes, and fingerprint_sha256 for relinking)"
        ),
    )
    parser.add_argument("--home-team", default=None, help="Optional home team name")
    parser.add_argument("--away-team", default=None, help="Optional away team name")
    parser.add_argument("--competition", default=None, help="Optional competition name")
    parser.add_argument(
        "--home-team-id",
        type=int,
        choices=(1, 2),
        default=None,
        help="Optional tracking team_id corresponding to the home team (1 or 2)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        result = publish_run(
            tracking_path=args.tracking,
            source_video=args.video,
            inbox_dir=args.inbox_dir,
            run_id=args.run_id,
            annotated_video=args.annotated_video,
            annotated_video_relative=args.annotated_video_relative,
            portable=args.portable,
            home_team=args.home_team,
            away_team=args.away_team,
            competition=args.competition,
            home_team_id=args.home_team_id,
        )
    except (InboxPublishError, ValueError, OSError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2
    print(result.format())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
