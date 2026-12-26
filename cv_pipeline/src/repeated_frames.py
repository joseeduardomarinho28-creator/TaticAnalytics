"""Find frames that rate conversion repeated and link a run without them to the video (TA-246).

A clip converted from 23.976 to 30 fps shows one image in five twice. The copies are compressed
again, so they are close but not equal. The measure is the largest mean change of a 16x16 px
block in any colour channel, because a few moving players barely change the whole frame.

A small change alone proves nothing: it may be slow or low-contrast movement. Frames are removed
only when the copies follow one rate conversion from the start to the end of the clip: each
interval between copies must be one that the conversion produces, and with the rest numbered at
a standard content rate, the frames keep their real time within ``MAX_CLOCK_DRIFT_SECONDS``
while there is movement. Pauses keep all of their frames, which may move the clock up to
``MAX_TOTAL_DRIFT_SECONDS`` in the clip. Copies that do not fit are refused, because speeds and
possession would be computed with wrong times. Too few copies leave the run as it is.

The run numbers the kept frames 1, 2, ... at the content rate, which keeps the tracking contract
unchanged. The frame map, written beside the tracking JSON, gives the original frame and time.
See docs/research/ta246-quadros-repetidos.md for the measurements behind the limits.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
import time
from bisect import bisect_right
from collections.abc import Mapping, Sequence, Set
from dataclasses import dataclass, replace
from itertools import pairwise
from pathlib import Path
from typing import Any, TypeVar

import cv2
import numpy as np

from camera_motion import CameraCalibration
from keyframes import sha256_file
from main import inspect_video
from video_io import FrameMask, open_frames

BLOCK_PIXELS = 16
MAX_COPY_CHANGE = 12.0  # of 255: compression noise of a copy, not movement
MAX_COPY_RATIO = 0.3  # of the movement on the quieter side
WEAK_COPY_CHANGE = 20.0  # looser limits, only where the cadence predicts a copy
WEAK_COPY_RATIO = 0.5
MAX_COPY_SECONDS = 0.1  # longer still stretches are pauses or still scenes
MAX_COPY_RUN = 12  # bounds the window when the reported rate is absurd
MIN_COPIES = 15  # fewer cannot show a cadence and leave the run as it is
MIN_COPY_SHARE = 0.02  # likewise; also the smallest rate difference considered
MAX_CLOCK_DRIFT_SECONDS = 0.1  # spread of (time in the run - time in the video) in movement
MAX_TOTAL_DRIFT_SECONDS = 0.25  # the same in the whole clip, with the pauses
EXACT_INTERVAL_ERROR_FRAMES = 0.75  # at least half of the intervals between copies
MAX_INTERVAL_ERROR_FRAMES = 1.5  # any interval, against that of the conversion
MAX_ODD_INTERVAL_ERROR_FRAMES = 2.5  # allowed once in every ODD_INTERVAL_EVERY intervals
ODD_INTERVAL_EVERY = 100
MAX_TIMESTAMP_ERROR_FRAMES = 1.5  # container times against frame / fps
MAX_TIMESTAMP_INTERVAL_ERROR_MS = 1.5  # containers that round to 1 ms stay below 1
CONTENT_RATES = (24000 / 1001, 24.0, 25.0, 30000 / 1001, 30.0, 48.0, 50.0, 60000 / 1001, 60.0)

FRAME_MAP_SCHEMA_VERSION = 1
MAX_FRAMES = 1_000_000
MAX_RATE_DIFFERENCE = 0.001  # fps, as in the published calibration
MAX_MAP_BYTES = 64 * 1024 * 1024

T = TypeVar("T")

REFUSED = "Run without --skip-repeated-frames, or cut a clip where the conversion is uniform."


def frame_changes(
    video_path: str | Path,
    frame_mask: FrameMask | None = None,
    last_frame: int | None = None,
    timestamps_ms: list[float] | None = None,
) -> list[float]:
    """Largest block change of frames 2, 3, ... from the frame before, read in sequence.

    All colour channels count: players may differ from the grass only in hue. Masked pixels
    (clock, watermark) are left out. Only two frames are in memory.
    """
    mask = frame_mask or FrameMask()
    unusable: np.ndarray | None = None
    changes: list[float] = []
    previous: np.ndarray | None = None
    with open_frames(video_path, timestamps_ms) as frames:
        for index, frame in frames:
            height, width = frame.shape[:2]
            if previous is None:
                if mask.roi is not None or mask.ignored:
                    unusable = mask.apply(np.ones((height, width), np.uint8)) == 0
            else:
                difference = cv2.absdiff(frame, previous)
                if unusable is not None:
                    difference[unusable] = 0
                size = max(1, width // BLOCK_PIXELS), max(1, height // BLOCK_PIXELS)
                blocks = cv2.resize(
                    difference.astype(np.float32), size, interpolation=cv2.INTER_AREA
                )
                changes.append(float(blocks.max()))
            previous = frame
            if index == last_frame:
                break
    return changes


def _longest_copy_run(fps: float) -> int:
    return max(1, math.floor(min(MAX_COPY_SECONDS * fps + 1e-6, MAX_COPY_RUN)))


def copy_candidates(
    changes: Sequence[float],
    fps: float,
    max_change: float = MAX_COPY_CHANGE,
    max_ratio: float = MAX_COPY_RATIO,
) -> tuple[int, ...]:
    """1-based frames that look like the one before; ``changes[0]`` belongs to frame 2.

    The change must be small, and much smaller than the movement within 0.1 s on *both* sides.
    """
    if not (math.isfinite(fps) and fps > 0):
        raise ValueError(f"fps must be positive and finite, got {fps!r}")
    if not all(math.isfinite(value) and value >= 0 for value in changes):
        raise ValueError("Frame changes must be finite and non-negative")
    longest = _longest_copy_run(fps)
    copies = []
    for i, value in enumerate(changes):
        before, after = changes[max(0, i - longest) : i], changes[i + 1 : i + 1 + longest]
        if value > max_change or not before or not after:
            continue
        limit = max_ratio * min(max(before), max(after))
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


def _clock_offsets(kept: Sequence[int], fps: float, content_fps: float) -> list[float]:
    """Time in the run minus time in the original video, for each kept frame."""
    return [new / content_fps - old / fps for new, old in enumerate(kept, start=1)]


def _drift_in_movement(
    changes: Sequence[float], kept: Sequence[int], offsets: Sequence[float], longest: int
) -> float:
    """Largest spread of the offsets between two pauses.

    A pause has more than ``longest`` small changes in a row and no removed frame.
    """
    drift = 0.0
    start = still = 0
    for i in range(1, len(kept) + 1):
        if i < len(kept) and kept[i] == kept[i - 1] + 1 and changes[kept[i] - 2] <= MAX_COPY_CHANGE:
            still += 1
            continue
        end = i - still if still > longest else i  # Without the pause that ends here.
        if still > longest or i == len(kept):
            part = offsets[start:end]
            drift = max(drift, max(part) - min(part))
            start = i - 1
        still = 0
    return drift


def _without_long_runs(copies: Sequence[int], longest: int) -> tuple[int, ...]:
    """Leave out runs that the conversion cannot produce: they are short pauses."""
    runs: list[list[int]] = []
    for frame in copies:
        if runs and frame == runs[-1][-1] + 1:
            runs[-1].append(frame)
        else:
            runs.append([frame])
    return tuple(frame for run in runs if len(run) <= longest for frame in run)


def _fill_cadence(
    copies: Sequence[int], weak: Set[int], changes: Sequence[float], period: float
) -> tuple[int, ...]:
    """Add the weak copy nearest to where a copy every ``period`` frames is missing."""
    total = len(changes) + 1
    before = copies[0] - period * math.ceil(copies[0] / period)
    after = copies[-1] + period * math.ceil((total - copies[-1]) / period)
    anchors = [before, *copies, after]
    filled = set(copies)
    for left, right in pairwise(anchors):
        steps = round((right - left) / period)
        for step in range(1, steps):
            expected = left + step * (right - left) / steps
            near = range(math.ceil(expected - 1), math.floor(expected + 1) + 1)
            options = [frame for frame in near if frame in weak and frame not in filled]
            if options:
                filled.add(min(options, key=lambda frame: changes[frame - 2]))
    return tuple(sorted(filled))


def _has_pause(changes: Sequence[float], first: int, last: int, longest: int) -> bool:
    """More than ``longest`` small changes in a row in the kept frames ``first..last``."""
    still = 0
    for frame in range(max(first, 2), last + 1):
        still = still + 1 if changes[frame - 2] <= MAX_COPY_CHANGE else 0
        if still > longest:
            return True
    return False


def _regular_intervals(
    copies: Sequence[int], changes: Sequence[float], period: float, longest: int
) -> bool:
    """Whether copies come every ``period`` frames all along the clip, not only on average.

    A longer interval needs a pause in it, where copies cannot be told from the still frames.
    """
    total = len(changes) + 1
    odd = exact = 0
    for left, right in pairwise(copies):
        error = right - left - period
        if error > MAX_INTERVAL_ERROR_FRAMES and _has_pause(changes, left + 1, right - 1, longest):
            continue
        if abs(error) > MAX_ODD_INTERVAL_ERROR_FRAMES:
            return False
        odd += abs(error) > MAX_INTERVAL_ERROR_FRAMES
        exact += abs(error) <= EXACT_INTERVAL_ERROR_FRAMES
    # Copies in the first and last frames have movement on one side only and are not found.
    edge = period + longest + MAX_INTERVAL_ERROR_FRAMES
    for size, first, last in (
        (copies[0] - 1, 1, copies[0] - 1),
        (total - copies[-1], copies[-1] + 1, total),
    ):
        if size > edge and not _has_pause(changes, first, last, longest):
            return False
    intervals = len(copies) - 1
    return odd <= intervals // ODD_INTERVAL_EVERY and exact >= intervals / 2


def uniform_conversion(changes: Sequence[float], fps: float) -> tuple[tuple[int, ...], float]:
    """Kept frames and content rate of a clip converted as a whole.

    Every frame at ``fps`` means that there are too few copies to act on. Raises ``ValueError``
    when there are copies but no single rate gives each kept frame its real time.
    """
    frame_count = len(changes) + 1
    copies = copy_candidates(changes, fps)
    enough = max(MIN_COPIES, MIN_COPY_SHARE * frame_count)
    if len(copies) < enough:
        return tuple(range(1, frame_count + 1)), fps
    weak = frozenset(copy_candidates(changes, fps, WEAK_COPY_CHANGE, WEAK_COPY_RATIO))
    closest = ""
    closest_drift = math.inf
    best: tuple[int, float, float, tuple[int, ...]] | None = None
    for rate in CONTENT_RATES:
        if rate > (1 - MIN_COPY_SHARE) * fps:
            continue
        longest = math.ceil(fps / rate) - 1
        regular = _without_long_runs(copies, longest)
        if len(regular) < enough:
            continue
        # A short pause gets back at most the copy that the conversion made in it.
        period = fps / (fps - rate)
        filled = _fill_cadence(regular, weak, changes, period)
        removed = set(filled)
        kept = tuple(i for i in range(1, frame_count + 1) if i not in removed)
        offsets = _clock_offsets(kept, fps, rate)
        total = max(offsets) - min(offsets)
        drift = _drift_in_movement(changes, kept, offsets, _longest_copy_run(fps))
        if total < closest_drift:
            closest_drift = total
            closest = f" (at {rate:.3f} fps, times drift {total:.2f} s, {drift:.2f} s in movement)"
        if total > MAX_TOTAL_DRIFT_SECONDS or drift > MAX_CLOCK_DRIFT_SECONDS:
            continue
        if not _regular_intervals(filled, changes, period, _longest_copy_run(fps)):
            continue
        # 48 fps also fits a 24 to 60 fps clip, by leaving copies in: prefer fewer kept frames.
        if best is None or (len(kept), total) < best[:2]:
            best = len(kept), total, rate, kept
    if best is None:
        raise ValueError(
            f"{len(copies)} of {frame_count} frames look repeated, but not in the regular cadence "
            f"of one rate conversion{closest}. They may be real slow movement, a conversion in "
            f"only part of the clip, a pause or a variable rate, and the speeds and possession "
            f"would be wrong. {REFUSED}"
        )
    return best[3], best[2]


def _check_constant_rate(timestamps_ms: Sequence[float], fps: float) -> None:
    """Refuse containers whose times are not ``frame / fps``, as the pipeline assumes."""
    first = timestamps_ms[0] if timestamps_ms else math.nan
    for position, value in enumerate(timestamps_ms):
        error = (value - first) * fps / 1000 - position
        interval = value - timestamps_ms[position - 1] if position else 1000 / fps
        if not (  # Also catches NaN.
            abs(error) <= MAX_TIMESTAMP_ERROR_FRAMES
            and abs(interval - 1000 / fps) <= MAX_TIMESTAMP_INTERVAL_ERROR_MS
        ):
            raise ValueError(
                f"The video has repeated frames and a variable or invalid frame rate: "
                f"frame {position + 1} comes {interval:.1f} ms after the one before and "
                f"{error:+.1f} frames away from {fps:.3f} fps, so the speeds "
                f"and possession would be wrong. {REFUSED}"
            )


@dataclass(frozen=True, slots=True)
class FrameMap:
    """Original frames ``1..frame_count`` at ``fps`` and the ones kept, at ``content_fps``."""

    fps: float
    frame_count: int
    kept: tuple[int, ...]
    content_fps: float

    def __post_init__(self) -> None:
        for rate in (self.fps, self.content_fps):
            if type(rate) not in (int, float) or not (math.isfinite(rate) and rate > 0):
                raise ValueError("The frame map needs positive finite rates")
        if self.content_fps not in CONTENT_RATES or self.content_fps >= self.fps:
            raise ValueError("The content rate must be a standard one below the original rate")
        if type(self.frame_count) is not int or not 1 <= self.frame_count <= MAX_FRAMES:
            raise ValueError(f"The frame map needs a frame count in 1..{MAX_FRAMES}")
        if any(type(frame) is not int for frame in self.kept):
            raise ValueError("The frame map must hold integer frame numbers")
        if (
            not self.kept
            or self.kept[0] != 1
            or self.kept[-1] != self.frame_count  # The ends of a clip are never copies.
            or any(b <= a for a, b in pairwise(self.kept))
        ):
            raise ValueError(f"The kept frames must increase from 1 to {self.frame_count}")

        offsets = _clock_offsets(self.kept, self.fps, self.content_fps)
        if max(offsets) - min(offsets) > MAX_TOTAL_DRIFT_SECONDS:
            raise ValueError("The kept frames do not follow the content rate")

    @property
    def max_time_error_seconds(self) -> float:
        """Largest distance between the time in the run and the time in the original video."""
        return max(map(abs, _clock_offsets(self.kept, self.fps, self.content_fps)))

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
    """Map without the copies, and how many look repeated. ``None``: leave the run as it is.

    Raises ``ValueError`` for a clip with copies that no single rate explains.
    """
    if not 1 <= frame_count <= MAX_FRAMES:
        raise ValueError(f"Repeated frames can be skipped in clips of 1..{MAX_FRAMES} frames")
    timestamps_ms: list[float] = []
    changes = frame_changes(video_path, frame_mask, frame_count, timestamps_ms)
    kept, content_fps = uniform_conversion(changes, fps)
    if len(kept) == frame_count:
        return None, len(copy_candidates(changes, fps))
    _check_constant_rate(timestamps_ms, fps)
    return FrameMap(fps, frame_count, kept, content_fps), frame_count - len(kept)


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
        "original_timestamps": _original_timestamps(frame_map),
    }


def _original_timestamps(frame_map: FrameMap) -> list[float]:
    return [round(frame / frame_map.fps, 3) for frame in frame_map.kept]


def check_original_rate(frame_rate: float, video_path: str | Path) -> None:
    """Refuse a tracking result whose frames cannot be those of the video.

    A run that skipped frames has a rate at least 2% lower, so it is caught without its map.
    """
    fps = inspect_video(video_path).fps
    if not abs(frame_rate - fps) <= MAX_RATE_DIFFERENCE:
        raise ValueError(
            f"The tracking result has {frame_rate:.3f} fps and the video {fps:.3f}: its frames "
            "are not those of the video (a run that skipped repeated frames, without its map?)"
        )


def has_frame_map(tracking_path: str | Path) -> bool:
    """Whether there is a map for this exact tracking content, valid or not."""
    tracking = Path(tracking_path)
    return frame_map_path(tracking, sha256_file(tracking)).is_file()


def load_frame_map(tracking_path: str | Path, video_path: str | Path) -> FrameMap | None:
    """Map of this exact tracking content, or ``None`` when there is no map for it.

    The map is untrusted: it must agree with itself, with the tracking result and with the video.
    Without the video nothing proves that its frame numbers are right, so it cannot be used.
    """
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
        frame_map = FrameMap(
            payload["original_fps"],
            payload["original_frame_count"],
            tuple(payload["original_frames"]),
            payload["content_fps"],
        )
        if payload["original_timestamps"] != _original_timestamps(frame_map):
            raise ValueError("its times are not frame / fps")
        video_sha256 = payload["video_sha256"]
        if not isinstance(video_sha256, str) or not re.fullmatch("[0-9a-f]{64}", video_sha256):
            raise ValueError("it does not identify the video")
        document = json.loads(tracking.read_text(encoding="utf-8"))
        if document["match_info"]["frame_rate"] != frame_map.content_fps or (
            [frame["frame_id"] for frame in document["frames"]]
            != list(range(1, len(frame_map.kept) + 1))
        ):
            raise ValueError("its frames or rate are not those of the tracking file")
        if sha256_file(Path(video_path)) != video_sha256:
            raise ValueError("it belongs to another video")
        metadata = inspect_video(video_path)
        if metadata.fps != frame_map.fps or metadata.reported_frame_count < frame_map.frame_count:
            raise ValueError("its rate or frame count is not that of the video")
        return frame_map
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
        print("Too few to be a rate conversion: --skip-repeated-frames would not change the run")
    else:
        print(
            f"--skip-repeated-frames would process {len(frame_map.kept)} frames at "
            f"{frame_map.content_fps:.3f} fps (times differ by up to "
            f"{frame_map.max_time_error_seconds:.3f} s)"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
