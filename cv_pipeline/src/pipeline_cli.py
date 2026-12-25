"""Shared CLI parser and entrypoint for the end-to-end CV pipeline (TA-63)."""

from __future__ import annotations

import argparse
import contextlib
import math
import shutil
import sys
import tempfile
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

from annotate_video import annotate_video
from config import FULL_PIPELINE_CONFIG, ConfigError, load_config
from exporter import ExportContractError
from inbox_publish import (
    FIXED_CAMERA_WARNING,
    InboxPublishError,
    default_inbox_dir,
    is_fixed_camera_report,
    publish_run,
)
from main import VideoInspectionError
from pipeline import DEFAULT_IMGSZ, run_pipeline
from pipeline_checkpoint import DEFAULT_BATCH_SIZE, DEFAULT_DEVICE
from pitch_filter import BALL_POLICY_GROUND_MARGIN, VALID_BALL_POLICIES
from track_video import DEFAULT_TRACKER, _parse_ignore_rect, load_ultralytics_detector
from video_io import FrameMask


def add_pipeline_arguments(
    parser: argparse.ArgumentParser, *, output_required: bool = True
) -> None:
    """Attach the shared end-to-end pipeline CLI flags to an argument parser."""
    parser.add_argument("--contract-version", type=int, choices=(1, 2), default=1)
    parser.add_argument(
        "--output",
        type=Path,
        required=output_required,
        help="Destination tracking JSON",
    )
    parser.add_argument(
        "--calibration",
        type=Path,
        help=(
            "TA-121 keyframe calibration folder/manifest.json or TA-109 camera_calibration.json; "
            "required unless camera_motion.propagation_method is fixed_camera"
        ),
    )
    parser.add_argument("--config", type=Path, help="Pipeline configuration JSON")
    parser.add_argument(
        "--model",
        help=f"Person weights (default: {FULL_PIPELINE_CONFIG.weights.person})",
    )
    ball_model = parser.add_mutually_exclusive_group()
    ball_model.add_argument(
        "--ball-model",
        help=f"Dedicated ball weights (default: {FULL_PIPELINE_CONFIG.weights.ball})",
    )
    ball_model.add_argument(
        "--no-ball-model",
        action="store_true",
        help="Use the primary model's ball detections only",
    )
    parser.add_argument(
        "--tracker", default=DEFAULT_TRACKER, help="Tracker YAML (default BoT-SORT)"
    )
    parser.add_argument("--imgsz", type=int, default=DEFAULT_IMGSZ, help="Inference image size")
    parser.add_argument("--conf", type=float, help="Detector confidence floor override")
    parser.add_argument(
        "--device",
        default=DEFAULT_DEVICE,
        help="Inference device: auto (GPU if available), cpu, cuda:0, mps",
    )
    parser.add_argument("--roi", help="Useful frame region: LEFT,TOP,RIGHT,BOTTOM")
    parser.add_argument(
        "--ignore-rect",
        "--ignore",
        dest="ignore_rect",
        action="append",
        default=[],
        help="Static UI overlay to mask: LEFT,TOP,RIGHT,BOTTOM (repeatable)",
    )
    parser.add_argument("--pitch-margin", type=float, help="Override pitch.margin_metres")
    parser.add_argument(
        "--ball-policy",
        choices=sorted(VALID_BALL_POLICIES),
        default=BALL_POLICY_GROUND_MARGIN,
        help="Ball pitch-filter policy (default: ground_margin)",
    )
    parser.add_argument(
        "--min-player-trail-frames",
        type=int,
        help="Override export.min_player_trail_frames",
    )
    parser.add_argument(
        "--max-frames",
        type=int,
        help="Optional cap on processed frames (e.g. 60-90 for quick local CPU verification)",
    )
    parser.add_argument(
        "--skip-repeated-frames",
        action="store_true",
        help=(
            "Detect frames repeated by rate conversion (downloads, screen recordings) and process "
            "the clip without them. Frame ids then count the kept frames, and a frame map beside "
            "the output gives the original ones; such a run has no player rings in the app"
        ),
    )
    parser.add_argument(
        "--work-dir",
        type=Path,
        help="Directory for calibration cache, batch checkpoints and progress.json",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=DEFAULT_BATCH_SIZE,
        help=(
            f"Frames per saved checkpoint batch when --work-dir is set "
            f"(default {DEFAULT_BATCH_SIZE})"
        ),
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help="Resume from completed calibration and batch checkpoints in --work-dir",
    )
    parser.add_argument("--summary-json", type=Path, help="Write detailed pipeline summary JSON")
    parser.add_argument(
        "--write-calibration-video",
        action="store_true",
        help="Also render camera_motion verification.mp4 when calibrating from keyframes",
    )
    parser.add_argument(
        "--progress-every",
        type=int,
        default=25,
        help="Print progress to stderr every N frames (0 disables)",
    )
    parser.add_argument(
        "--publish-inbox",
        action="store_true",
        help=(
            "Publish the finished run (tracking.json + match.json) to the local inbox "
            f"(default: {default_inbox_dir()})"
        ),
    )
    parser.add_argument(
        "--inbox-dir",
        type=Path,
        default=None,
        help="Destination inbox directory (implies --publish-inbox)",
    )
    parser.add_argument(
        "--run-id",
        default=None,
        help="Optional run folder name when publishing to the inbox",
    )
    parser.add_argument(
        "--fixed-camera-reviewed",
        action="store_true",
        help=(
            "Confirm that you watched the result of the fixed_camera method and the pitch lines "
            "match; without it the files are generated but not published"
        ),
    )
    annotated_group = parser.add_mutually_exclusive_group()
    annotated_group.add_argument(
        "--annotated-video",
        type=Path,
        default=None,
        help="Optional local annotated video path to reference in match.json when publishing",
    )
    annotated_group.add_argument(
        "--annotated-video-relative",
        default=None,
        help=(
            "Optional explicit run-relative path for an annotated video inside the run folder "
            "(e.g. annotated.mp4)"
        ),
    )
    annotated_group.add_argument(
        "--annotate",
        action="store_true",
        help=(
            "Render annotated.mp4 inside the published run folder before writing match.json "
            "(implies --publish-inbox)"
        ),
    )
    parser.add_argument(
        "--java-classpath",
        default=None,
        help=(
            "Optional compiled java_core classpath for possession calculation when "
            "--annotate is set"
        ),
    )
    parser.add_argument("--home-team", default=None, help="Optional home team name for match.json")
    parser.add_argument("--away-team", default=None, help="Optional away team name for match.json")
    parser.add_argument(
        "--competition", default=None, help="Optional competition name for match.json"
    )
    parser.add_argument(
        "--home-team-id",
        type=int,
        choices=(1, 2),
        default=None,
        help="Optional tracking team_id (1 or 2) corresponding to the home team in match.json",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run the end-to-end TaticAnalytics CV pipeline to produce tracking JSON."
    )
    parser.add_argument("--video", required=True, type=Path, help="Path to the input video")
    add_pipeline_arguments(parser, output_required=True)
    return parser


def _resolve_annotation_calibration(
    args: argparse.Namespace, summary: Any, effective_work_dir: Path | None
) -> Path | None:
    if getattr(summary, "calibration_kind", None) == "camera_calibration":
        return args.calibration
    if effective_work_dir is not None:
        candidate = effective_work_dir / "camera_motion" / "camera_calibration.json"
        if candidate.is_file():
            return candidate
    if args.calibration is not None and args.calibration.is_file():
        return args.calibration
    return None


def _withhold_fixed_camera(
    args: argparse.Namespace,
    camera_report: Path | None,
    annotate_fn: Callable[[Path, Path], Any] | None,
    *,
    temporary: bool,
) -> None:
    """Leave what the review needs beside the output, and say why nothing was published."""
    if temporary and args.calibration is None and camera_report is not None:
        kept = args.output.with_name(f"{args.output.stem}.camera_calibration.json")
        shutil.copyfile(camera_report, kept)
        camera_report = kept
    lines = [f"NOT PUBLISHED: {FIXED_CAMERA_WARNING}.", f"Tracking: {args.output}"]
    if camera_report is not None:
        lines.append(f"Camera calibration: {camera_report}")
    if annotate_fn is not None:
        annotated = args.output.with_name(f"{args.output.stem}.annotated.mp4")
        try:
            annotate_fn(args.output, annotated)
            lines.append(f"Annotated video: {annotated}")
        except Exception as error:  # Same rule as publish_run: the run itself is still good.
            lines.append(f"Annotation failed: {error}")
    lines.append(
        "Watch the verification or annotated video to the end. If the pitch lines match, publish "
        "with scripts/publish_run.py (--tracking, --video, --camera-calibration) and "
        "--fixed-camera-reviewed."
    )
    print("\n".join(lines), file=sys.stderr)


def run_from_args(
    args: argparse.Namespace,
    parser: argparse.ArgumentParser,
    *,
    detector_factory: Callable[[str], Any] = load_ultralytics_detector,
) -> int:
    try:
        config = (
            load_config(args.config, defaults=FULL_PIPELINE_CONFIG)
            if args.config
            else FULL_PIPELINE_CONFIG
        )
    except ConfigError as error:
        parser.error(str(error))
    if args.no_ball_model:
        config = replace(config, weights=replace(config.weights, ball=None))

    if args.calibration is None and config.camera_motion.propagation_method != "fixed_camera":
        parser.error("--calibration is required when running the end-to-end pipeline (--output)")
    if not str(args.tracker).strip() or args.imgsz <= 0 or args.progress_every < 0:
        parser.error("Invalid --tracker, --imgsz, or --progress-every")
    if args.conf is not None and (not math.isfinite(args.conf) or not 0.0 <= args.conf <= 1.0):
        parser.error("--conf must be finite and in [0, 1]")
    if args.pitch_margin is not None and (
        not math.isfinite(args.pitch_margin) or args.pitch_margin < 0.0
    ):
        parser.error("--pitch-margin must be finite and non-negative")
    if args.max_frames is not None and args.max_frames < 1:
        parser.error("--max-frames must be a positive integer")
    if args.min_player_trail_frames is not None and args.min_player_trail_frames < 1:
        parser.error("--min-player-trail-frames must be a positive integer")
    if args.batch_size < 1:
        parser.error("--batch-size must be a positive integer")
    if args.resume and args.work_dir is None:
        parser.error("--resume requires --work-dir")

    fixed_camera = args.calibration is None or is_fixed_camera_report(args.calibration)
    if fixed_camera:
        print(f"WARNING: {FIXED_CAMERA_WARNING}. Review the result.", file=sys.stderr)

    with contextlib.ExitStack() as stack:
        effective_work_dir = args.work_dir
        if args.annotate and effective_work_dir is None:
            effective_work_dir = Path(
                stack.enter_context(tempfile.TemporaryDirectory(prefix="ta189-work-"))
            )
        try:
            roi = _parse_ignore_rect(args.roi) if args.roi else None
            ignored = tuple(_parse_ignore_rect(raw) for raw in args.ignore_rect)
            frame_mask = FrameMask.from_rects(roi, ignored)
            summary = run_pipeline(
                args.video,
                args.calibration,
                args.output,
                detector_factory=detector_factory,
                config=config,
                config_path=args.config,
                model_path=args.model,
                ball_model_path=args.ball_model,
                tracker=args.tracker,
                imgsz=args.imgsz,
                conf=args.conf,
                device=args.device,
                frame_mask=frame_mask,
                pitch_margin_metres=args.pitch_margin,
                ball_policy=args.ball_policy,
                min_player_trail_frames=args.min_player_trail_frames,
                max_frames=args.max_frames,
                work_dir=effective_work_dir,
                batch_size=args.batch_size,
                resume=args.resume,
                summary_json=args.summary_json,
                write_calibration_video=args.write_calibration_video,
                contract_version=args.contract_version,
                progress_every=args.progress_every,
                skip_repeated_frames=args.skip_repeated_frames,
            )
        except (
            VideoInspectionError,
            ExportContractError,
            InboxPublishError,
            ConfigError,
            ValueError,
            OSError,
            RuntimeError,
            ImportError,
        ) as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        print(summary.format())
        if args.publish_inbox or args.inbox_dir is not None or args.annotate:
            calibration_kind = getattr(summary, "calibration_kind", None)
            camera_report = None
            if calibration_kind == "camera_calibration":
                camera_report = args.calibration
            elif effective_work_dir and calibration_kind in (
                "keyframes",
                "keyframes_cached",
                "fixed_camera",
                "fixed_camera_cached",
            ):
                camera_report = effective_work_dir / "camera_motion" / "camera_calibration.json"
            annotate_fn: Callable[[Path, Path], Any] | None = None
            if args.annotate:
                calibration_for_annotation = _resolve_annotation_calibration(
                    args, summary, effective_work_dir
                )

                def _render_annotated(dst_tracking: Path, dst_annotated: Path) -> Any:
                    if calibration_for_annotation is None:
                        raise ValueError(
                            "Annotated video requires camera_calibration.json or --work-dir "
                            "when calibrating from keyframes"
                        )
                    return annotate_video(
                        args.video,
                        dst_tracking,
                        calibration_for_annotation,
                        dst_annotated,
                        java_classpath=args.java_classpath,
                    )

                annotate_fn = _render_annotated
            try:
                if fixed_camera and not args.fixed_camera_reviewed:
                    _withhold_fixed_camera(
                        args, camera_report, annotate_fn, temporary=args.work_dir is None
                    )
                    return 0
                publish_result = publish_run(
                    tracking_path=args.output,
                    source_video=args.video,
                    camera_calibration=camera_report,
                    discover_camera_calibration=False,
                    inbox_dir=args.inbox_dir,
                    run_id=args.run_id,
                    annotated_video=args.annotated_video,
                    annotated_video_relative=args.annotated_video_relative,
                    annotate_fn=annotate_fn,
                    home_team=args.home_team,
                    away_team=args.away_team,
                    competition=args.competition,
                    home_team_id=args.home_team_id,
                    fixed_camera_reviewed=args.fixed_camera_reviewed,
                )
            except (InboxPublishError, ValueError, OSError) as error:
                print(f"ERROR: {error}", file=sys.stderr)
                return 2
            print(publish_result.format())
        return 0


def main(
    argv: list[str] | None = None,
    *,
    detector_factory: Callable[[str], Any] = load_ultralytics_detector,
) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return run_from_args(args, parser, detector_factory=detector_factory)


if __name__ == "__main__":
    raise SystemExit(main())
