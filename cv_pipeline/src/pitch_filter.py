"""Discard detections outside the calibrated football pitch (TA-108).

Uses the per-frame calibration produced by ``camera_motion.py`` (loaded via
``camera_motion.load_camera_calibration``), whose matrices map *undistorted*
image pixels to field metres on the official 105 x 68 m pitch.

Rules:
- People (``person``, ``player``, ``goalkeeper``, ``referee``) are projected
  from their foot point ``((x1 + x2) / 2, y2)``; balls (``ball``,
  ``sports ball``) from their box centre ``((x1 + x2) / 2, (y1 + y2) / 2)``.
- Every pixel anchor is undistorted with ``calibration.lens.undistort`` before
  applying the frame homography. Points at or above the camera horizon
  (projective depth sign opposite to the ground plane) are rejected so crowd
  detections cannot wrap around onto the pitch.
- Detections within ``[-m, 105 + m] x [-m, 68 + m]`` (where ``m`` is
  ``pitch.margin_metres``) are accepted and clamped to ``[0, 105] x [0, 68]``;
  detections beyond the margin are discarded and counted.
- Uncalibrated frames (``calibration.matrices[frame_index] is None``) omit all
  entities and are counted explicitly; neighbouring matrices are never reused.
- Aerial balls: a ball high in the air projects away from the camera on the
  ground plane and may land outside ``[-m, 105 + m] x [-m, 68 + m]``. By
  default (``BALL_POLICY_GROUND_MARGIN``), balls follow the same ground margin
  as people so false positives on LED boards, stewards and stands are removed
  and positions remain compatible with ``export_rules`` / ``exporter``. Callers
  that track aerial balls in pixel space can opt into
  ``BALL_POLICY_KEEP_IN_FRAME`` (still omitting balls on uncalibrated frames).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from math import isfinite
from numbers import Integral, Real
from typing import Any

import numpy as np

from camera_motion import CameraCalibration, Lens
from config import PitchConfig
from exporter import EntityObservation, FrameObservation
from field_model import FIELD_LENGTH, FIELD_WIDTH
from models import BALL_CLASSES, PERSON_CLASS, Detection, Discard, Track, TrackState

OUTSIDE_FIELD = "outside_field"
UNCALIBRATED_FRAME = "uncalibrated_frame"

BALL_POLICY_GROUND_MARGIN = "ground_margin"
BALL_POLICY_KEEP_IN_FRAME = "keep_in_frame"
VALID_BALL_POLICIES = frozenset({BALL_POLICY_GROUND_MARGIN, BALL_POLICY_KEEP_IN_FRAME})

_HORIZON_DEPTH_EPS = 1e-9
_ENTITY_TYPES = {
    PERSON_CLASS: "player",
    "sports ball": "ball",
    "player": "player",
    "goalkeeper": "player",
    "referee": "referee",
    "ball": "ball",
}


@dataclass(frozen=True, slots=True)
class ProjectedPosition:
    """Ground-plane pitch coordinates (in metres) for one accepted detection."""

    raw_x_metres: float
    raw_y_metres: float
    x_metres: float
    y_metres: float
    clamped: bool
    anchor_px: tuple[float, float]


@dataclass(frozen=True, slots=True)
class PitchFilterDecision:
    """Outcome of testing one detection against a frame's pitch calibration."""

    accepted: bool
    reason: str | None
    position: ProjectedPosition | None
    raw_metres: tuple[float, float] | None = None


@dataclass(frozen=True, slots=True)
class FramePitchFilterResult:
    """Filtered tracks, clamped metre coordinates and discards for one frame."""

    frame_index: int
    calibrated: bool
    kept_tracks: tuple[Track, ...]
    positions: Mapping[int, ProjectedPosition]
    discarded: tuple[Discard, ...]
    total_input: int
    discarded_outside_field: int
    omitted_uncalibrated: int
    clamped_count: int


@dataclass(frozen=True, slots=True)
class PitchFilterSummary:
    """Aggregate pitch-filtering statistics across processed video frames."""

    margin_metres: float
    ball_policy: str
    total_frames: int
    calibrated_frames: int
    uncalibrated_frames: int
    total_detections: int
    kept_detections: int
    discarded_outside_field: int
    omitted_uncalibrated: int
    clamped_detections: int
    discarded_by_class: Mapping[str, int]
    omitted_uncalibrated_by_class: Mapping[str, int]
    kept_by_class: Mapping[str, int]
    stage: str = "post_tracker"

    def to_dict(self) -> dict[str, Any]:
        return {
            "margin_metres": self.margin_metres,
            "ball_policy": self.ball_policy,
            "stage": self.stage,
            "total_frames": self.total_frames,
            "calibrated_frames": self.calibrated_frames,
            "uncalibrated_frames": self.uncalibrated_frames,
            "total_detections": self.total_detections,
            "kept_detections": self.kept_detections,
            "discarded_outside_field": self.discarded_outside_field,
            "omitted_uncalibrated": self.omitted_uncalibrated,
            "clamped_detections": self.clamped_detections,
            "discarded_by_class": dict(sorted(self.discarded_by_class.items())),
            "omitted_uncalibrated_by_class": dict(
                sorted(self.omitted_uncalibrated_by_class.items())
            ),
            "kept_by_class": dict(sorted(self.kept_by_class.items())),
        }

    def format(self) -> str:
        by_cls = ", ".join(
            f"{cls}={count}" for cls, count in sorted(self.discarded_by_class.items())
        )
        cls_note = f" ({by_cls})" if by_cls else ""
        return (
            f"Pitch filter ({self.stage}, margin={self.margin_metres:g}m, "
            f"ball={self.ball_policy}): "
            f"total={self.total_detections}, kept={self.kept_detections} "
            f"(clamped={self.clamped_detections}), "
            f"discarded_outside={self.discarded_outside_field}{cls_note}, "
            f"omitted_uncalibrated={self.omitted_uncalibrated} "
            f"(uncalibrated_frames={self.uncalibrated_frames}/{self.total_frames})"
        )


def _validate_margin(margin_metres: float) -> float:
    if isinstance(margin_metres, bool) or not isinstance(margin_metres, Real):
        raise ValueError(
            f"margin_metres must be a finite non-negative number, got {margin_metres!r}"
        )
    value = float(margin_metres)
    if not isfinite(value) or value < 0.0:
        raise ValueError(f"margin_metres must be finite and non-negative, got {margin_metres!r}")
    return value


def _validate_ball_policy(ball_policy: str) -> str:
    if ball_policy not in VALID_BALL_POLICIES:
        allowed = ", ".join(sorted(VALID_BALL_POLICIES))
        raise ValueError(f"Unsupported ball_policy {ball_policy!r} (expected one of: {allowed})")
    return ball_policy


def _validate_frame_index(calibration: CameraCalibration, frame_index: int) -> np.ndarray | None:
    if isinstance(frame_index, bool) or not isinstance(frame_index, Integral):
        raise ValueError(f"frame_index must be a 1-based integer, got {frame_index!r}")
    index = int(frame_index)
    if index not in calibration.matrices:
        raise ValueError(f"Frame {index} is not in this calibration (indices start at 1)")
    return calibration.matrices[index]


def is_ball_class(class_name: str) -> bool:
    return class_name in BALL_CLASSES


def anchor_point(xyxy_px: Sequence[float], class_name: str) -> tuple[float, float]:
    """Return the pixel anchor: box centre for balls, foot point for people."""
    if len(xyxy_px) != 4:
        raise ValueError(f"Expected 4 box coordinates (x1, y1, x2, y2), got {len(xyxy_px)}")
    x1, y1, x2, y2 = (float(v) for v in xyxy_px)
    if not all(isfinite(v) for v in (x1, y1, x2, y2)):
        raise ValueError("Box coordinates must be finite numbers")
    cx = (x1 + x2) / 2.0
    cy = (y1 + y2) / 2.0 if is_ball_class(class_name) else y2
    return cx, cy


def project_pixel_to_metre(
    matrix: np.ndarray, lens: Lens, x_px: float, y_px: float
) -> tuple[float, float] | None:
    """Undistort ``(x_px, y_px)`` and project it to pitch metres.

    Returns ``None`` when the matrix is singular/invalid or when the point lies
    at or above the camera's ground-plane horizon (projective depth sign
    opposite to ``det(matrix)``), preventing upper-stand detections from
    wrapping back into ``[0, 105] x [0, 68]``.
    """
    if not (isfinite(x_px) and isfinite(y_px)):
        return None
    h = np.asarray(matrix, dtype=np.float64)
    if h.shape != (3, 3) or not np.isfinite(h).all():
        raise ValueError("Homography matrix must be a finite 3 x 3 matrix")
    det = float(np.linalg.det(h))
    if not isfinite(det) or abs(det) < 1e-12:
        raise ValueError("Homography matrix is singular")

    undistorted = lens.undistort(np.array([[float(x_px), float(y_px)]], dtype=np.float64))[0]
    u, v = float(undistorted[0]), float(undistorted[1])
    if not (isfinite(u) and isfinite(v)):
        return None

    w = float(h[2, 0] * u + h[2, 1] * v + h[2, 2])
    ground_sign = 1.0 if det > 0.0 else -1.0
    if not isfinite(w) or w * ground_sign <= _HORIZON_DEPTH_EPS:
        return None

    x_m = float((h[0, 0] * u + h[0, 1] * v + h[0, 2]) / w)
    y_m = float((h[1, 0] * u + h[1, 1] * v + h[1, 2]) / w)
    if not (isfinite(x_m) and isfinite(y_m)):
        return None
    return x_m, y_m


def clamp_to_pitch(
    x_metres: float, y_metres: float, margin_metres: float
) -> tuple[float, float, bool] | None:
    """Accept ``[-m, 105 + m] x [-m, 68 + m]`` and clamp to ``[0, 105] x [0, 68]``.

    Returns ``(clamped_x, clamped_y, was_clamped)`` or ``None`` when outside
    the pitch margin.
    """
    margin = _validate_margin(margin_metres)
    if not (isfinite(x_metres) and isfinite(y_metres)):
        return None
    if (
        x_metres < -margin
        or x_metres > FIELD_LENGTH + margin
        or y_metres < -margin
        or y_metres > FIELD_WIDTH + margin
    ):
        return None
    clamped_x = min(max(float(x_metres), 0.0), FIELD_LENGTH)
    clamped_y = min(max(float(y_metres), 0.0), FIELD_WIDTH)
    was_clamped = (clamped_x != x_metres) or (clamped_y != y_metres)
    return clamped_x, clamped_y, was_clamped


def _anchor_in_image(anchor: tuple[float, float], lens: Lens) -> bool:
    x, y = anchor
    return 0.0 <= x <= float(lens.width) and 0.0 <= y <= float(lens.height)


def evaluate_box(
    calibration: CameraCalibration,
    frame_index: int,
    xyxy_px: Sequence[float],
    class_name: str,
    *,
    margin_metres: float | None = None,
    ball_policy: str = BALL_POLICY_GROUND_MARGIN,
) -> PitchFilterDecision:
    """Evaluate one bounding box against a frame's undistorted pitch calibration.

    Boxes whose anchor lies outside the calibrated image bounds
    ``[0, lens.width] x [0, lens.height]`` are rejected under every ball policy.
    """
    margin = (
        PitchConfig().margin_metres if margin_metres is None else _validate_margin(margin_metres)
    )
    policy = _validate_ball_policy(ball_policy)
    matrix = _validate_frame_index(calibration, frame_index)
    if matrix is None:
        return PitchFilterDecision(False, UNCALIBRATED_FRAME, None, None)

    anchor = anchor_point(xyxy_px, class_name)
    if not _anchor_in_image(anchor, calibration.lens):
        return PitchFilterDecision(False, OUTSIDE_FIELD, None, raw_metres=None)

    raw = project_pixel_to_metre(matrix, calibration.lens, anchor[0], anchor[1])
    if raw is not None:
        clamped = clamp_to_pitch(raw[0], raw[1], margin)
        if clamped is not None:
            cx, cy, was_clamped = clamped
            return PitchFilterDecision(
                True,
                None,
                ProjectedPosition(
                    raw_x_metres=raw[0],
                    raw_y_metres=raw[1],
                    x_metres=cx,
                    y_metres=cy,
                    clamped=was_clamped,
                    anchor_px=anchor,
                ),
                raw_metres=raw,
            )

    if is_ball_class(class_name) and policy == BALL_POLICY_KEEP_IN_FRAME:
        return PitchFilterDecision(True, None, None, raw_metres=raw)
    return PitchFilterDecision(False, OUTSIDE_FIELD, None, raw_metres=raw)


def to_entity_observation(
    track: Track,
    position: ProjectedPosition,
    *,
    team_id: int | None = None,
    entity_type: str | None = None,
) -> EntityObservation:
    """Convert a confirmed ``Track`` and its calibrated ``ProjectedPosition`` to an observation."""
    if track.state is not TrackState.CONFIRMED:
        raise ValueError(
            f"Track {track.track_id} is {track.state.value}; only confirmed tracks convert"
        )
    label = track.detection.class_name
    kind = _ENTITY_TYPES.get(label)
    if kind is None:
        raise ValueError(f"Cannot convert class '{label}' to an entity")
    if label == PERSON_CLASS and entity_type == "referee":
        kind = entity_type
    elif entity_type is not None and entity_type != kind:
        raise ValueError(f"Cannot use entity type '{entity_type}' for class '{label}'")
    return EntityObservation(
        tracker_id=track.track_id,
        entity_type=kind,
        team_id=team_id,
        x_metres=position.x_metres,
        y_metres=position.y_metres,
        confidence=float(track.detection.confidence),
        clamped=position.clamped,
    )


def filter_frame_detections(
    detections: Sequence[Detection],
    calibration: CameraCalibration,
    frame_index: int,
    *,
    margin_metres: float | None = None,
    ball_policy: str = BALL_POLICY_GROUND_MARGIN,
) -> tuple[tuple[Detection, ...], tuple[ProjectedPosition | None, ...], tuple[Discard, ...]]:
    """Pure single-frame pitch filter for raw ``Detection`` instances."""
    margin = (
        PitchConfig().margin_metres if margin_metres is None else _validate_margin(margin_metres)
    )
    policy = _validate_ball_policy(ball_policy)
    matrix = _validate_frame_index(calibration, frame_index)
    if matrix is None:
        discarded = tuple(
            Discard(None, UNCALIBRATED_FRAME, _ENTITY_TYPES.get(det.class_name))
            for det in detections
        )
        return (), (), discarded

    kept: list[Detection] = []
    positions: list[ProjectedPosition | None] = []
    discarded_list: list[Discard] = []
    for det in detections:
        decision = evaluate_box(
            calibration,
            frame_index,
            det.xyxy_px,
            det.class_name,
            margin_metres=margin,
            ball_policy=policy,
        )
        if decision.accepted:
            kept.append(det)
            positions.append(decision.position)
        else:
            discarded_list.append(
                Discard(
                    None,
                    decision.reason or OUTSIDE_FIELD,
                    _ENTITY_TYPES.get(det.class_name),
                )
            )
    return tuple(kept), tuple(positions), tuple(discarded_list)


def tracks_to_frame_observation(
    tracks: Sequence[Track],
    calibration: CameraCalibration,
    frame_index: int,
    *,
    margin_metres: float | None = None,
    ball_policy: str = BALL_POLICY_GROUND_MARGIN,
    team_ids: Mapping[int, int | None] | None = None,
    entity_types: Mapping[int, str] | None = None,
) -> tuple[FrameObservation, tuple[Discard, ...]]:
    """Filter confirmed tracks for one frame and build a contract-ready ``FrameObservation``.

    Uncalibrated frames always return ``FrameObservation((), calibration_reliable=False, ...)``.
    """
    margin = (
        PitchConfig().margin_metres if margin_metres is None else _validate_margin(margin_metres)
    )
    policy = _validate_ball_policy(ball_policy)
    matrix = _validate_frame_index(calibration, frame_index)
    if matrix is None:
        discarded = tuple(
            Discard(
                track.track_id,
                UNCALIBRATED_FRAME,
                (entity_types or {}).get(
                    track.track_id, _ENTITY_TYPES.get(track.detection.class_name)
                ),
            )
            for track in tracks
        )
        return (
            FrameObservation((), calibration_reliable=False, frame_index=int(frame_index)),
            discarded,
        )

    entities: list[EntityObservation] = []
    discarded_list: list[Discard] = []
    for track in tracks:
        override = entity_types.get(track.track_id) if entity_types is not None else None
        kind = override or _ENTITY_TYPES.get(track.detection.class_name)
        decision = evaluate_box(
            calibration,
            frame_index,
            track.detection.xyxy_px,
            track.detection.class_name,
            margin_metres=margin,
            ball_policy=policy,
        )
        if not decision.accepted or decision.position is None:
            discarded_list.append(Discard(track.track_id, decision.reason or OUTSIDE_FIELD, kind))
            continue
        team_id = team_ids.get(track.track_id) if team_ids is not None else None
        entities.append(
            to_entity_observation(
                track,
                decision.position,
                team_id=team_id,
                entity_type=override,
            )
        )
    return (
        FrameObservation(
            tuple(entities),
            calibration_reliable=True,
            frame_index=int(frame_index),
        ),
        tuple(discarded_list),
    )


class PitchFilter:
    """Stateful per-frame pitch filter that accumulates totals and discard statistics."""

    def __init__(
        self,
        calibration: CameraCalibration,
        *,
        margin_metres: float | None = None,
        pitch_config: PitchConfig | None = None,
        ball_policy: str = BALL_POLICY_GROUND_MARGIN,
        stage: str = "post_tracker",
    ) -> None:
        if margin_metres is not None:
            resolved_margin = _validate_margin(margin_metres)
        elif pitch_config is not None:
            resolved_margin = _validate_margin(pitch_config.margin_metres)
        else:
            resolved_margin = PitchConfig().margin_metres
        self.calibration = calibration
        self.margin_metres = resolved_margin
        self.ball_policy = _validate_ball_policy(ball_policy)
        self.stage = stage

        self._recorded_frames: set[int] = set()
        self._total_frames = 0
        self._calibrated_frames = 0
        self._uncalibrated_frames = 0
        self._total_detections = 0
        self._kept_detections = 0
        self._discarded_outside_field = 0
        self._omitted_uncalibrated = 0
        self._clamped_detections = 0
        self._discarded_by_class: Counter[str] = Counter()
        self._omitted_uncalibrated_by_class: Counter[str] = Counter()
        self._kept_by_class: Counter[str] = Counter()

    def validate_resolution(self, width: int, height: int) -> None:
        """Ensure the calibration lens dimensions match the decoded video frames."""
        if (self.calibration.lens.width, self.calibration.lens.height) != (int(width), int(height)):
            raise ValueError(
                f"Calibration resolution ({self.calibration.lens.width}x"
                f"{self.calibration.lens.height}) does not match video resolution "
                f"({int(width)}x{int(height)})"
            )

    def is_frame_calibrated(self, frame_index: int) -> bool:
        return _validate_frame_index(self.calibration, frame_index) is not None

    def record_frame(self, frame_index: int) -> bool:
        """Record ``frame_index`` in frame totals once and return whether it is calibrated."""
        matrix = _validate_frame_index(self.calibration, frame_index)
        idx = int(frame_index)
        if idx not in self._recorded_frames:
            self._recorded_frames.add(idx)
            self._total_frames += 1
            if matrix is None:
                self._uncalibrated_frames += 1
            else:
                self._calibrated_frames += 1
        return matrix is not None

    def evaluate_detection(self, frame_index: int, detection: Detection) -> PitchFilterDecision:
        return evaluate_box(
            self.calibration,
            frame_index,
            detection.xyxy_px,
            detection.class_name,
            margin_metres=self.margin_metres,
            ball_policy=self.ball_policy,
        )

    def accept_detection(self, frame_index: int, detection: Detection) -> PitchFilterDecision:
        """Evaluate one detection, update summary counters, and return the decision."""
        calibrated = self.record_frame(frame_index)
        self._total_detections += 1
        if not calibrated:
            self._omitted_uncalibrated += 1
            self._omitted_uncalibrated_by_class[detection.class_name] += 1
            return PitchFilterDecision(False, UNCALIBRATED_FRAME, None, None)

        decision = evaluate_box(
            self.calibration,
            frame_index,
            detection.xyxy_px,
            detection.class_name,
            margin_metres=self.margin_metres,
            ball_policy=self.ball_policy,
        )
        if decision.accepted:
            self._kept_detections += 1
            self._kept_by_class[detection.class_name] += 1
            if decision.position is not None and decision.position.clamped:
                self._clamped_detections += 1
        else:
            self._discarded_outside_field += 1
            self._discarded_by_class[detection.class_name] += 1
        return decision

    def make_ball_candidate_filter(
        self,
        extra_filter: Callable[[int, Detection], bool] | None = None,
    ) -> Callable[[int, Detection], bool]:
        """Build a TA-56 ``ball_candidate_filter(frame_index, candidate) -> bool`` hook."""

        def _filter(frame_index: int, candidate: Detection) -> bool:
            if not self.accept_detection(frame_index, candidate).accepted:
                return False
            return extra_filter is None or extra_filter(frame_index, candidate)

        return _filter

    def filter_candidates(
        self,
        frame_index: int,
        candidates: Sequence[tuple[int, Detection]],
    ) -> tuple[bool, list[tuple[int, Detection, ProjectedPosition | None]]]:
        """Filter ``(track_id, Detection)`` candidates for one frame and update summary counts.

        Always records the frame even when ``candidates`` is empty. Uncalibrated
        frames emit no candidates and never reuse a neighbouring frame's matrix.
        """
        calibrated = self.record_frame(frame_index)
        if not calibrated:
            for _, det in candidates:
                self.accept_detection(frame_index, det)
            return False, []

        kept: list[tuple[int, Detection, ProjectedPosition | None]] = []
        for track_id, det in candidates:
            decision = self.accept_detection(frame_index, det)
            if decision.accepted:
                kept.append((track_id, det, decision.position))
        return True, kept

    def filter_tracks(self, frame_index: int, tracks: Sequence[Track]) -> FramePitchFilterResult:
        """Filter ``Track`` instances for one frame and update summary counts."""
        calibrated = self.record_frame(frame_index)
        if not calibrated:
            discarded_list: list[Discard] = []
            for track in tracks:
                self.accept_detection(frame_index, track.detection)
                discarded_list.append(
                    Discard(
                        track.track_id,
                        UNCALIBRATED_FRAME,
                        _ENTITY_TYPES.get(track.detection.class_name),
                    )
                )
            return FramePitchFilterResult(
                frame_index=int(frame_index),
                calibrated=False,
                kept_tracks=(),
                positions={},
                discarded=tuple(discarded_list),
                total_input=len(tracks),
                discarded_outside_field=0,
                omitted_uncalibrated=len(tracks),
                clamped_count=0,
            )

        kept_tracks: list[Track] = []
        positions: dict[int, ProjectedPosition] = {}
        discarded_list = []
        discarded_outside = 0
        clamped_count = 0

        for track in tracks:
            det = track.detection
            decision = self.accept_detection(frame_index, det)
            if decision.accepted:
                kept_tracks.append(track)
                if decision.position is not None:
                    positions[track.track_id] = decision.position
                    if decision.position.clamped:
                        clamped_count += 1
            else:
                discarded_outside += 1
                discarded_list.append(
                    Discard(
                        track.track_id,
                        decision.reason or OUTSIDE_FIELD,
                        _ENTITY_TYPES.get(det.class_name),
                    )
                )

        return FramePitchFilterResult(
            frame_index=int(frame_index),
            calibrated=True,
            kept_tracks=tuple(kept_tracks),
            positions=positions,
            discarded=tuple(discarded_list),
            total_input=len(tracks),
            discarded_outside_field=discarded_outside,
            omitted_uncalibrated=0,
            clamped_count=clamped_count,
        )

    def summary(self) -> PitchFilterSummary:
        return PitchFilterSummary(
            margin_metres=self.margin_metres,
            ball_policy=self.ball_policy,
            total_frames=self._total_frames,
            calibrated_frames=self._calibrated_frames,
            uncalibrated_frames=self._uncalibrated_frames,
            total_detections=self._total_detections,
            kept_detections=self._kept_detections,
            discarded_outside_field=self._discarded_outside_field,
            omitted_uncalibrated=self._omitted_uncalibrated,
            clamped_detections=self._clamped_detections,
            discarded_by_class=dict(self._discarded_by_class),
            omitted_uncalibrated_by_class=dict(self._omitted_uncalibrated_by_class),
            kept_by_class=dict(self._kept_by_class),
            stage=self.stage,
        )
