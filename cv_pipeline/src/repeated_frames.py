"""Find frames that rate conversion repeated and link a run without them to the video (TA-246).

A clip converted from 23.976 to 30 fps shows one image in five twice. The copies are compressed
again, so they are close but not equal. The measure is the largest mean change of a 16x16 px
block, because a few moving players barely change the mean of the whole frame. A frame is a
copy when that change is small, and much smaller than the movement found within 0.1 s on *both*
sides. A longer still stretch is a pause or a still scene, and all of its frames stay.

The run numbers the kept frames 1, 2, ... at the content rate, which keeps the tracking contract
unchanged. The frame map, written beside the tracking JSON, gives the original frame and time.
See docs/research/ta246-quadros-repetidos.md for the measurements behind the limits.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from bisect import bisect_right
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, TypeVar

import cv2
import numpy as np

from camera_motion import CameraCalibration
from keyframes import sha256_file
from main import inspect_video
from video_io import FrameMask, open_frames

BLOCK_PIXELS = 16
MAX_COPY_CHANGE = 12.0  # grey levels: compression noise of a copy, not movement
MAX_COPY_RATIO = 0.3  # of the movement on the quieter side
MAX_COPY_SECONDS = 0.1  # longer still stretches are pauses or still scenes
MAX_COPY_RUN = 12  # bounds the window when the reported rate is absurd
MIN_COPY_SHARE = 0.02  # fewer copies are not a rate conversion and leave the run as it is
MAX_TIME_ERROR_SECONDS = 0.25  # above it the copies are not spread evenly: warn

FRAME_MAP_SCHEMA_VERSION = 1
MAX_FRAMES = 1_000_000
MAX_MAP_BYTES = 64 * 1024 * 1024

T = TypeVar("T")


def frame_changes(
    video_path: str | Path, frame_mask: FrameMask | None = None, last_frame: int | None = None
) -> list[float]:
    """Largest block change of frames 2, 3, ... from the frame before, read in sequence.

    Masked pixels (clock, watermark) are left out. Only two grey frames are in memory.
    """
    mask = frame_mask or FrameMask()
    unusable: np.ndarray | None = None
    changes: list[float] = []
    previous: np.ndarray | None = None
    with open_frames(video_path) as frames:
        for index, frame in frames:
            grey = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            if previous is None:
                if mask.roi is not None or mask.ignored:
                    unusable = mask.apply(np.ones_like(grey)) == 0
            else:
                difference = cv2.absdiff(grey, previous)
                if unusable is not None:
                    difference[unusable] = 0
                height, width = grey.shape
                size = max(1, width // BLOCK_PIXELS), max(1, height // BLOCK_PIXELS)
                blocks = cv2.resize(
                    difference.astype(np.float32), size, interpolation=cv2.INTER_AREA
                )
                changes.append(float(blocks.max()))
            previous = grey
            if index == last_frame:
                break
    return changes


def find_copies(changes: Sequence[float], fps: float) -> tuple[int, ...]:
    """1-based frames that repeat the one before; ``changes[0]`` belongs to frame 2."""
    if not (math.isfinite(fps) and fps > 0):
        raise ValueError(f"fps must be positive and finite, got {fps!r}")
    if not all(math.isfinite(value) and value >= 0 for value in changes):
        raise ValueError("Frame changes must be finite and non-negative")
    longest = max(1, math.floor(min(MAX_COPY_SECONDS * fps + 1e-6, MAX_COPY_RUN)))
    copies = []
    for i, value in enumerate(changes):
        before, after = changes[max(0, i - longest) : i], changes[i + 1 : i + 1 + longest]
        if value > MAX_COPY_CHANGE or not before or not after:
            continue
        limit = MAX_COPY_RATIO * min(max(before), max(after))
        if limit == 0 or value > limit:
            continue
        first = last = i
        while first > 0 and changes[first - 1] <= limit and last - first < longest:
            first -= 1
        while last + 1 < len(changes) and changes[last + 1] <= limit and last - first < longest:
            last += 1
        if last - first < longest:
            copies.append(i + 2)
    return tuple(copies)


@dataclass(frozen=True, slots=True)
class FrameMap:
    """Original frames ``1..frame_count`` at ``fps`` and the ones kept, both 1-based."""

    fps: float
    frame_count: int
    kept: tuple[int, ...]

    def __post_init__(self) -> None:
        if type(self.fps) not in (int, float) or not (math.isfinite(self.fps) and self.fps > 0):
            raise ValueError("The frame map needs a positive finite fps")
        if type(self.frame_count) is not int or not 1 <= self.frame_count <= MAX_FRAMES:
            raise ValueError(f"The frame map needs a frame count in 1..{MAX_FRAMES}")
        if any(type(frame) is not int for frame in self.kept):
            raise ValueError("The frame map must hold integer frame numbers")
        if (
            not self.kept
            or self.kept[0] != 1
            or self.kept[-1] > self.frame_count
            or any(b <= a for a, b in zip(self.kept, self.kept[1:], strict=False))
        ):
            raise ValueError(
                f"The kept frames must start at 1 and increase up to {self.frame_count}"
            )

    @property
    def content_fps(self) -> float:
        """Single rate of the kept frames that preserves the duration."""
        return self.fps * len(self.kept) / self.frame_count

    @property
    def max_time_error_seconds(self) -> float:
        """Largest distance between the time in the run and the time in the original video."""
        rate = self.content_fps
        return max(abs(new / rate - old / self.fps) for new, old in enumerate(self.kept, start=1))

    def calibration(self, original: CameraCalibration) -> CameraCalibration:
        """Same matrices under the run's numbering: each frame keeps the one of its image."""
        return replace(
            original,
            matrices={new: original.matrices[old] for new, old in enumerate(self.kept, start=1)},
            provenance={
                new: original.provenance[old]
                for new, old in enumerate(self.kept, start=1)
                if old in original.provenance
            },
        )

    def to_original(self, by_run_frame: Mapping[int, T]) -> dict[int, T]:
        """Values per original frame. A copy gets those of the kept frame with its image."""
        if set(by_run_frame) != set(range(1, len(self.kept) + 1)):
            raise ValueError("The frame map and the tracking result have different frames")
        return {
            old: by_run_frame[bisect_right(self.kept, old)]
            for old in range(1, self.frame_count + 1)
        }


def detect_repeated_frames(
    video_path: str | Path, fps: float, frame_count: int, frame_mask: FrameMask | None = None
) -> tuple[FrameMap | None, int]:
    """Map without the copies, and how many were found. ``None``: leave the run as it is."""
    copies = find_copies(frame_changes(video_path, frame_mask, frame_count), fps)
    if len(copies) < MIN_COPY_SHARE * frame_count:
        return None, len(copies)
    removed = set(copies)
    kept = tuple(i for i in range(1, frame_count + 1) if i not in removed)
    return FrameMap(fps, frame_count, kept), len(copies)


def frame_map_path(tracking_path: Path, tracking_sha256: str) -> Path:
    # One file per content: another run on the same output path cannot leave a wrong map.
    return tracking_path.with_name(f"{tracking_path.name}.{tracking_sha256[:16]}.frame_map.json")


def frame_map_payload(
    frame_map: FrameMap, tracking_sha256: str, video_sha256: str
) -> dict[str, Any]:
    return {
        "schema_version": FRAME_MAP_SCHEMA_VERSION,
        "tracking_sha256": tracking_sha256,
        "video_sha256": video_sha256,
        "original_fps": frame_map.fps,
        "original_frame_count": frame_map.frame_count,
        "content_fps": frame_map.content_fps,
        # Item k belongs to frame_id k + 1. Times follow the contract: frame / fps.
        "original_frames": list(frame_map.kept),
        "original_timestamps": [round(frame / frame_map.fps, 3) for frame in frame_map.kept],
    }


def load_frame_map(tracking_path: str | Path) -> FrameMap | None:
    """Map of this exact tracking content, or ``None`` when its frames are the original ones."""
    tracking = Path(tracking_path)
    digest = sha256_file(tracking)
    path = frame_map_path(tracking, digest)
    if not path.is_file():
        return None
    if path.stat().st_size > MAX_MAP_BYTES:
        raise ValueError(f"The frame map is too large: {path}")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        if type(payload["schema_version"]) is not int or (
            payload["schema_version"] != FRAME_MAP_SCHEMA_VERSION
        ):
            raise ValueError("unsupported schema_version")
        if payload["tracking_sha256"] != digest:
            raise ValueError("it belongs to another tracking file")
        return FrameMap(
            payload["original_fps"],
            payload["original_frame_count"],
            tuple(payload["original_frames"]),
        )
    except (KeyError, TypeError, ValueError, OverflowError, RecursionError) as error:
        raise ValueError(f"Invalid frame map {path}: {error}") from error


def main(argv: Sequence[str] | None = None) -> int:
    """Report the repeated frames of a clip without loading any model or writing files."""
    parser = argparse.ArgumentParser(description="Report frames repeated by rate conversion")
    parser.add_argument("--video", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        metadata = inspect_video(args.video)
        started = time.perf_counter()
        frame_map, found = detect_repeated_frames(
            metadata.path, metadata.fps, metadata.reported_frame_count
        )
    except (ValueError, OSError, RuntimeError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2
    total = metadata.reported_frame_count
    milliseconds = 1000 * (time.perf_counter() - started) / total
    print(f"{found} repeated of {total} frames ({milliseconds:.1f} ms per frame, with decoding)")
    if frame_map is None:
        print(f"Below {MIN_COPY_SHARE:.0%}: --skip-repeated-frames would not change the run")
    else:
        print(
            f"--skip-repeated-frames would process {len(frame_map.kept)} frames at "
            f"{frame_map.content_fps:.3f} fps (times differ by up to "
            f"{frame_map.max_time_error_seconds:.3f} s)"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
