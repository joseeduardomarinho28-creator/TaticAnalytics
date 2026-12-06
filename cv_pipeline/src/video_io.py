"""Read a video frame by frame and describe which pixels the pipeline may trust.

Screen recordings carry watermarks, clocks and banners that detectors and camera
tracking must not treat as pitch content. ``FrameMask`` keeps that knowledge in
one place so every stage excludes the same pixels.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from main import VideoInspectionError, inspect_video


class FrameCountMismatchError(VideoInspectionError):
    """Raised when the decoded frame count differs from the container metadata."""


@dataclass(frozen=True, slots=True)
class PixelRect:
    """Axis-aligned rectangle in frame pixels: left/top inclusive, right/bottom exclusive."""

    left: int
    top: int
    right: int
    bottom: int

    def __post_init__(self) -> None:
        if self.left < 0 or self.top < 0 or self.right <= self.left or self.bottom <= self.top:
            raise ValueError(
                f"Invalid rectangle ({self.left}, {self.top}, {self.right}, {self.bottom}): "
                "expected 0 <= left < right and 0 <= top < bottom"
            )

    def contains(self, x: float, y: float) -> bool:
        return self.left <= x < self.right and self.top <= y < self.bottom


@dataclass(frozen=True, slots=True)
class FrameMask:
    """Useful region of interest (ROI) plus rectangles to ignore inside or outside it."""

    roi: PixelRect | None = None
    ignored: tuple[PixelRect, ...] = ()

    @classmethod
    def from_rects(cls, roi: PixelRect | None, ignored: Sequence[PixelRect] = ()) -> FrameMask:
        return cls(roi=roi, ignored=tuple(ignored))

    def validate(self, width: int, height: int) -> None:
        """Reject rectangles that do not fit the video resolution."""
        named = [("ROI", self.roi)] if self.roi else []
        named += [(f"ignored rectangle {i + 1}", rect) for i, rect in enumerate(self.ignored)]
        for name, rect in named:
            if rect.right > width or rect.bottom > height:
                raise ValueError(
                    f"The {name} {rect} exceeds the {width}x{height} frame; "
                    "adjust it to the video resolution."
                )

    def is_usable(self, x: float, y: float) -> bool:
        """True when a pixel is inside the ROI and outside every ignored rectangle."""
        if self.roi is not None and not self.roi.contains(x, y):
            return False
        return not any(rect.contains(x, y) for rect in self.ignored)

    def apply(self, frame: np.ndarray) -> np.ndarray:
        """Return a copy with everything outside the ROI and inside ignored rectangles zeroed."""
        height, width = frame.shape[:2]
        self.validate(width, height)
        usable = np.zeros((height, width), dtype=bool)
        if self.roi is None:
            usable[:, :] = True
        else:
            usable[self.roi.top : self.roi.bottom, self.roi.left : self.roi.right] = True
        for rect in self.ignored:
            usable[rect.top : rect.bottom, rect.left : rect.right] = False
        masked = frame.copy()
        masked[~usable] = 0
        return masked


def iter_frames(video_path: str | Path) -> Iterator[tuple[int, np.ndarray]]:
    """Yield ``(index, BGR frame)`` with 1-based indices, as the contract's ``frame_id``.

    After the last frame it raises ``FrameCountMismatchError`` if the number of
    decoded frames differs from the container metadata, so a silently dropped
    or truncated stream cannot shift the timestamps of the exported JSON.
    """
    metadata = inspect_video(video_path)
    capture = cv2.VideoCapture(str(metadata.path))
    try:
        if not capture.isOpened():
            raise VideoInspectionError(f"OpenCV could not open the video: {metadata.path}")
        index = 0
        while True:
            success, frame = capture.read()
            if not success:
                break
            index += 1
            yield index, frame
    finally:
        capture.release()
    if index != metadata.reported_frame_count:
        raise FrameCountMismatchError(
            f"Decoded {index} frames but the metadata of {metadata.path} reports "
            f"{metadata.reported_frame_count}. Re-encode the video or fix its container."
        )
