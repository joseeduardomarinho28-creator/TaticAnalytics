"""Producer-side export rules applied after calibration and before ``exporter`` (TA-122).

The contract v1 and ``validate_output`` stay unchanged: whatever would break them is
left out, never moved, interpolated or invented. The limits come from the validator.

Identity is ``(type, tracker_id)``; the ball is a single identity whatever its tracker
id. A reused tracker id, even after a gap, is still the same identity.

1. Positions the exporter would discard as outside the field are omitted first.
2. Speed: each position is compared with the last *accepted* one of its identity over
   the time elapsed between them, so a rejected position never becomes a reference
   and the allowed distance grows while a trail is rejected. The first reference is
   the earliest position that one of the next two observations agrees with; positions
   before it are omitted. When none is ever confirmed, the first one is the reference.
3. Players above the limit lose the lowest confidence ones (ties: higher tracker id).
4. Players are renumbered 1, 2, ... by first export, below the referee range. Ids are
   never recycled: once the range is full, new identities are omitted. Referees keep
   their tracker id, which the exporter offsets into their own range.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from math import hypot, isfinite

from exporter import DEFAULT_CLAMP_TOLERANCE_METRES, EntityObservation, exported_position
from models import Discard, FrameResult
from validate_output import MAX_PLAYERS_PER_FRAME, MAX_SPEED_KMH, REFEREE_ID_BASE

OUTSIDE_FIELD = "outside_field"
SPEED_JUMP = "speed_jump"
UNCONFIRMED_START = "unconfirmed_start"
PLAYER_LIMIT = "player_limit"
ID_RANGE_FULL = "player_id_range_full"
_CONFIRMATION_WINDOW = 2
_MAX_PLAYER_ID = REFEREE_ID_BASE - 1


@dataclass(frozen=True, slots=True)
class ExportRulesReport:
    """Omissions as ``{reason: {entity type: count}}`` and the player id mapping."""

    omitted: Mapping[str, Mapping[str, int]]
    player_ids: Mapping[int, int]

    @property
    def total_omitted(self) -> int:
        return sum(self.count(reason) for reason in self.omitted)

    def count(self, reason: str) -> int:
        return sum(self.omitted.get(reason, {}).values())


@dataclass(frozen=True, slots=True)
class _Sample:
    slot: tuple[int, int]  # (frame position, entity position)
    frame_index: int
    x: float
    y: float


def apply_export_rules(
    frames: Iterable[FrameResult],
    *,
    frame_rate: float,
    player_confidence: Mapping[tuple[int, int], float] | None = None,
    clamp_tolerance_metres: float = DEFAULT_CLAMP_TOLERANCE_METRES,
) -> tuple[tuple[FrameResult, ...], ExportRulesReport]:
    """Filter and renumber a whole sequence.

    ``player_confidence`` maps ``(frame_index, tracker_id)`` to the detector confidence
    and is only needed in frames above the player limit. ``clamp_tolerance_metres`` must
    be the one given to the exporter. Omissions are appended to ``FrameResult.discarded``
    with the original tracker id. Frames without reliable calibration come out empty.
    """
    if not (isfinite(frame_rate) and frame_rate > 0):
        raise ValueError("frame_rate must be a positive finite number")
    frames = tuple(frames)
    confidence = player_confidence or {}
    omitted: dict[tuple[int, int], str] = {}
    trails = _collect_trails(frames, clamp_tolerance_metres, omitted)
    for trail in trails.values():
        omitted.update(_speed_omissions(trail, frame_rate))

    player_ids: dict[int, int] = {}
    counts: dict[str, Counter[str]] = {}
    results = []
    for position, frame in enumerate(frames):
        entities = frame.entities if frame.calibration_reliable else ()
        kept = {i: e for i, e in enumerate(entities) if (position, i) not in omitted}
        players = [i for i, e in kept.items() if e.entity_type == "player"]
        if len(player_ids) >= _MAX_PLAYER_ID:
            for i in [i for i in players if kept[i].tracker_id not in player_ids]:
                omitted[position, i] = ID_RANGE_FULL
                players.remove(i)
                del kept[i]
        for i in _over_limit(frame.frame_index, players, kept, confidence):
            omitted[position, i] = PLAYER_LIMIT
            del kept[i]

        exported = []
        for i, entity in kept.items():
            if entity.entity_type == "player":
                new_id = player_ids.get(entity.tracker_id)
                if new_id is None:
                    if len(player_ids) >= _MAX_PLAYER_ID:
                        omitted[position, i] = ID_RANGE_FULL
                        continue
                    new_id = player_ids[entity.tracker_id] = len(player_ids) + 1
                entity = replace(entity, tracker_id=new_id)
            exported.append(entity)

        discarded = list(frame.discarded)
        for i, entity in enumerate(entities):
            reason = omitted.get((position, i))
            if reason is not None:
                discarded.append(Discard(entity.tracker_id, reason))
                counts.setdefault(reason, Counter())[entity.entity_type] += 1
        results.append(replace(frame, entities=tuple(exported), discarded=tuple(discarded)))

    report = ExportRulesReport({k: dict(v) for k, v in counts.items()}, player_ids)
    return tuple(results), report


def _collect_trails(
    frames: tuple[FrameResult, ...],
    tolerance: float,
    omitted: dict[tuple[int, int], str],
) -> dict[tuple[str, int], list[_Sample]]:
    trails: dict[tuple[str, int], list[_Sample]] = {}
    previous_index = 0
    for position, frame in enumerate(frames):
        if frame.frame_index <= previous_index:
            raise ValueError("frames must be in strictly increasing frame_index order")
        previous_index = frame.frame_index
        if not frame.calibration_reliable:
            continue
        seen: set[tuple[str, int]] = set()
        for i, entity in enumerate(frame.entities):
            key = _identity(entity)
            if key in seen:
                raise ValueError(f"Frame {frame.frame_index}: identity {key} is duplicated")
            seen.add(key)
            point = exported_position(entity.x_metres, entity.y_metres, tolerance)
            if point is None:
                omitted[position, i] = OUTSIDE_FIELD
                continue
            sample = _Sample((position, i), frame.frame_index, *point)
            trails.setdefault(key, []).append(sample)
    return trails


def _identity(entity: EntityObservation) -> tuple[str, int]:
    if entity.entity_type == "ball":
        return "ball", 0
    return entity.entity_type, entity.tracker_id


def _reachable(start: _Sample, end: _Sample, frame_rate: float) -> bool:
    # Same expression as the validator, divided by the number of elapsed frames.
    distance = hypot(end.x - start.x, end.y - start.y)
    speed_kmh = distance * frame_rate * 3.6 / (end.frame_index - start.frame_index)
    return speed_kmh <= MAX_SPEED_KMH


def _speed_omissions(trail: list[_Sample], frame_rate: float) -> dict[tuple[int, int], str]:
    first = next(
        (
            index
            for index, sample in enumerate(trail)
            if any(
                _reachable(sample, later, frame_rate)
                for later in trail[index + 1 : index + 1 + _CONFIRMATION_WINDOW]
            )
        ),
        0,
    )
    omitted = {sample.slot: UNCONFIRMED_START for sample in trail[:first]}
    reference = trail[first]
    for sample in trail[first + 1 :]:
        if _reachable(reference, sample, frame_rate):
            reference = sample
        else:
            omitted[sample.slot] = SPEED_JUMP
    return omitted


def _over_limit(
    frame_index: int,
    players: list[int],
    kept: Mapping[int, EntityObservation],
    confidence: Mapping[tuple[int, int], float],
) -> list[int]:
    if len(players) <= MAX_PLAYERS_PER_FRAME:
        return []

    def rank(i: int) -> tuple[float, int]:
        tracker_id = kept[i].tracker_id
        value = confidence.get((frame_index, tracker_id))
        if value is None or not 0.0 <= value <= 1.0:
            raise ValueError(
                f"Frame {frame_index}: player {tracker_id} needs a confidence in [0, 1]"
            )
        return -value, tracker_id

    return sorted(players, key=rank)[MAX_PLAYERS_PER_FRAME:]
