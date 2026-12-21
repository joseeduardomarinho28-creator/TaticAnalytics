"""Immutable data classes passed between the pipeline stages.

Pixel data (``Detection``, ``Track``) stays separate from metre data
(``EntityObservation`` from ``exporter``), so a position is never mixed up
between units.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from math import isfinite
from numbers import Integral

import numpy as np

from calibration import CalibrationResult, bbox_foot_to_metre, pixel_to_metre
from config import PitchConfig
from exporter import CalibrationProvenance, EntityObservation, FrameObservation

PERSON_CLASS = "person"
BALL_CLASS = "sports ball"
PERSON_CLASSES = frozenset({PERSON_CLASS, "player", "goalkeeper", "referee"})
BALL_CLASSES = frozenset({BALL_CLASS, "ball"})
_ENTITY_TYPES = {
    PERSON_CLASS: "player",
    BALL_CLASS: "ball",
    "player": "player",
    "goalkeeper": "player",
    "referee": "referee",
    "ball": "ball",
}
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
        box = tuple(self.xyxy_px)
        if len(box) != 4 or not all(isfinite(value) for value in box):
            raise ValueError("Detection box must contain four finite coordinates")
        left, top, right, bottom = box
        if right <= left or bottom <= top:
            raise ValueError(f"Detection box {self.xyxy_px} must have positive width and height")
        if not 0.0 <= self.confidence <= 1.0:
            raise ValueError(f"Detection confidence must be in [0, 1], got {self.confidence}")
        object.__setattr__(self, "xyxy_px", box)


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
        """Convert to metres. A COCO person can be refined to a referee by the caller."""
        if self.state is not TrackState.CONFIRMED:
            raise ValueError(f"Track {self.track_id} is {self.state.value}; only confirmed convert")
        label = self.detection.class_name
        kind = _ENTITY_TYPES.get(label)
        if kind is None:
            raise ValueError(f"Cannot convert class '{label}' to an entity")
        if label == PERSON_CLASS and entity_type == "referee":
            kind = entity_type
        elif entity_type is not None and entity_type != kind:
            raise ValueError(f"Cannot use entity type '{entity_type}' for class '{label}'")
        box = self.detection.xyxy_px
        if kind == "ball":
            position = pixel_to_metre(matrix, (box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
        else:
            position = bbox_foot_to_metre(matrix, *box)
        return EntityObservation(self.track_id, kind, team_id, position[0], position[1])


@dataclass(frozen=True, slots=True)
class Discard:
    """An entity left out of a frame, with the reason kept for diagnosis."""

    track_id: int | None
    reason: str
    entity_type: str | None = None  # player and referee may share a tracker id


@dataclass(frozen=True, slots=True)
class FrameResult:
    """Everything the pipeline decided for one frame; ``frame_index`` is 1-based."""

    frame_index: int
    calibration: CalibrationResult | None
    entities: tuple[EntityObservation, ...] = ()
    discarded: tuple[Discard, ...] = ()
    pitch_config: PitchConfig = field(default=PitchConfig(), kw_only=True)
    provenance: CalibrationProvenance = field(default=CalibrationProvenance(), kw_only=True)
    calibration_reliable: bool = field(init=False)

    def __post_init__(self) -> None:
        if (
            isinstance(self.frame_index, bool)
            or not isinstance(self.frame_index, Integral)
            or self.frame_index < 1
        ):
            raise ValueError("frame_index must be a positive integer")
        object.__setattr__(self, "frame_index", int(self.frame_index))
        object.__setattr__(self, "entities", tuple(self.entities))
        object.__setattr__(self, "discarded", tuple(self.discarded))
        reliable = self.calibration is not None and self.calibration.is_reliable(
            max_rmse_metres=self.pitch_config.max_rmse_metres,
            min_inliers=self.pitch_config.min_inliers,
        )
        object.__setattr__(self, "calibration_reliable", reliable)

    @property
    def status(self) -> str:
        return CALIBRATED if self.calibration_reliable else NO_CALIBRATION

    def to_frame_observation(self) -> FrameObservation:
        return FrameObservation(
            self.entities if self.calibration_reliable else (),
            self.calibration_reliable,
            frame_index=self.frame_index,
            provenance=self.provenance,
        )
