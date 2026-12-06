"""Immutable data classes passed between the pipeline stages.

Pixel data (``Detection``, ``Track``) stays separate from metre data
(``EntityObservation`` from ``exporter``), so a position is never mixed up
between units.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

import numpy as np

from calibration import CalibrationResult, bbox_foot_to_metre, pixel_to_metre
from exporter import EntityObservation, FrameObservation

PERSON_CLASS = "person"
BALL_CLASS = "sports ball"
NO_CALIBRATION = "no_calibration"
CALIBRATED = "calibrated"


@dataclass(frozen=True, slots=True)
class Detection:
    """One detector box in input-frame pixels; ``xyxy_px`` is [left, top, right, bottom]."""

    xyxy_px: tuple[float, float, float, float]
    class_name: str
    confidence: float
    source: str

    def __post_init__(self) -> None:
        left, top, right, bottom = self.xyxy_px
        if right <= left or bottom <= top:
            raise ValueError(f"Detection box {self.xyxy_px} must have positive width and height")
        if not 0.0 <= self.confidence <= 1.0:
            raise ValueError(f"Detection confidence must be in [0, 1], got {self.confidence}")


class TrackState(Enum):
    TENTATIVE = "tentative"
    CONFIRMED = "confirmed"
    LOST = "lost"


@dataclass(frozen=True, slots=True)
class Track:
    """A detection with the identity given by the tracker."""

    track_id: int
    detection: Detection
    state: TrackState = TrackState.CONFIRMED

    def to_observation(
        self,
        matrix: np.ndarray,
        team_id: int | None = None,
        entity_type: str | None = None,
    ) -> EntityObservation:
        """Convert to metres. ``entity_type`` is needed to tell a referee from a player."""
        if self.state is not TrackState.CONFIRMED:
            raise ValueError(f"Track {self.track_id} is {self.state.value}; only confirmed convert")
        box = self.detection.xyxy_px
        if self.detection.class_name == BALL_CLASS:
            kind = entity_type or "ball"
            position = pixel_to_metre(matrix, (box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
        elif self.detection.class_name == PERSON_CLASS:
            kind = entity_type or "player"
            position = bbox_foot_to_metre(matrix, *box)
        else:
            raise ValueError(f"Cannot convert class '{self.detection.class_name}' to an entity")
        return EntityObservation(self.track_id, kind, team_id, position[0], position[1])


@dataclass(frozen=True, slots=True)
class Discard:
    """An entity left out of a frame, with the reason kept for diagnosis."""

    track_id: int | None
    reason: str


@dataclass(frozen=True, slots=True)
class FrameResult:
    """Everything the pipeline decided for one frame; ``frame_index`` is 1-based."""

    frame_index: int
    calibration: CalibrationResult | None
    entities: tuple[EntityObservation, ...] = ()
    discarded: tuple[Discard, ...] = ()

    @property
    def status(self) -> str:
        return CALIBRATED if self.calibration is not None else NO_CALIBRATION

    def to_frame_observation(self) -> FrameObservation:
        calibrated = self.calibration is not None
        return FrameObservation(self.entities if calibrated else (), calibrated)
