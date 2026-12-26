"""Inspect a video or run the end-to-end CV pipeline to produce tracking JSON v1.

Without ``--output``, this validates the input video and reports metadata before
expensive models are loaded. With ``--output`` and ``--calibration``, it runs the
full end-to-end pipeline (calibration, tracking, dedicated ball, pitch filter,
team classification, export rules, contract-v1 JSON export, and validation).
"""

from __future__ import annotations

import argparse
import math
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2


class VideoInspectionError(RuntimeError):
    """Raised when a video cannot be opened or has invalid metadata."""


@dataclass(frozen=True)
class VideoMetadata:
    path: Path
    fps: float
    width: int
    height: int
    reported_frame_count: int
    decoded_frame_count: int | None = None

    @property
    def duration_seconds(self) -> float:
        frame_count = self.decoded_frame_count or self.reported_frame_count
        return frame_count / self.fps


def inspect_video(video_path: str | Path, verify_frame_count: bool = False) -> VideoMetadata:
    path = Path(video_path).expanduser().resolve()
    if not path.exists():
        raise VideoInspectionError(f"Video not found: {path}")
    if not path.is_file():
        raise VideoInspectionError(f"Video path is not a file: {path}")

    capture = cv2.VideoCapture(str(path))
    try:
        if not capture.isOpened():
            raise VideoInspectionError(
                f"OpenCV could not open the video: {path}. "
                "Check the file format, codec, and read permissions."
            )

        fps = float(capture.get(cv2.CAP_PROP_FPS))
        width = round(capture.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = round(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
        reported_frames = round(capture.get(cv2.CAP_PROP_FRAME_COUNT))

        if not math.isfinite(fps) or fps <= 0:
            raise VideoInspectionError(f"Video reports an invalid frame rate: {fps}")
        if width <= 0 or height <= 0:
            raise VideoInspectionError(f"Video reports an invalid resolution: {width}x{height}")
        if reported_frames <= 0:
            raise VideoInspectionError(f"Video reports an invalid frame count: {reported_frames}")

        decoded_frames = _count_decodable_frames(capture) if verify_frame_count else None
        if decoded_frames is not None and decoded_frames <= 0:
            raise VideoInspectionError("The video opened but no frame could be decoded")

        return VideoMetadata(
            path=path,
            fps=fps,
            width=width,
            height=height,
            reported_frame_count=reported_frames,
            decoded_frame_count=decoded_frames,
        )
    finally:
        capture.release()


def _count_decodable_frames(capture: cv2.VideoCapture) -> int:
    """Count from the current position; the caller has just opened the capture."""
    count = 0
    while True:
        success, _frame = capture.read()
        if not success:
            return count
        count += 1


def format_report(metadata: VideoMetadata) -> str:
    lines = [
        "TaticAnalytics — video inspection",
        f"Video: {metadata.path}",
        f"FPS: {metadata.fps:.3f}",
        f"Resolution: {metadata.width}x{metadata.height}",
        f"Reported frames: {metadata.reported_frame_count}",
        f"Duration: {metadata.duration_seconds:.3f} s",
    ]
    if metadata.decoded_frame_count is not None:
        lines.append(f"Decoded frames: {metadata.decoded_frame_count}")
        if metadata.decoded_frame_count != metadata.reported_frame_count:
            lines.append(
                "WARNING: container metadata and decoded frame count differ; "
                "use the decoded count when processing this video."
            )
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    from pipeline_cli import add_pipeline_arguments

    parser = argparse.ArgumentParser(
        description=(
            "Validate a video or run the end-to-end CV pipeline when --output is provided."
        )
    )
    parser.add_argument("--video", required=True, help="Path to the input video")
    parser.add_argument(
        "--verify-frame-count",
        action="store_true",
        help="Decode the entire video to verify its real frame count (inspection mode)",
    )
    add_pipeline_arguments(parser, output_required=False)
    return parser


def main(
    argv: list[str] | None = None,
    *,
    detector_factory: Callable[[str], Any] | None = None,
) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.output is not None or args.calibration is not None:
        if args.output is None:
            parser.error("--output is required when --calibration is set")
        if args.verify_frame_count:
            parser.error("--verify-frame-count is only available in video inspection mode")
        from pipeline_cli import run_from_args

        kwargs: dict[str, Any] = {}
        if detector_factory is not None:
            kwargs["detector_factory"] = detector_factory
        return run_from_args(args, parser, **kwargs)

    try:
        metadata = inspect_video(args.video, verify_frame_count=args.verify_frame_count)
    except VideoInspectionError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2
    print(format_report(metadata))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
