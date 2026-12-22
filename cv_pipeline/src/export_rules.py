"""Producer-side export rules applied after calibration and before ``exporter`` (TA-122, TA-125).

The contract v1 stays backwards-compatible: whatever would break it is left out, never
moved, interpolated or invented. Movement and per-frame limits come from ``validate_output``;
the producer id ranges come from ``exporter.EXPORT_REFEREE_ID_BASE``.

Identity is ``tracker_id`` for people (players and referees) and a single one for the
ball. A reused input id, even after a gap, is still the same identity here.
TA-60 segments expired visual tracks upstream, before team voting and these rules.

1. Each person gets one type for the whole sequence: the majority of its observations
   (tie: player). An observation turned into a player takes the track's usual team.
2. Positions the exporter would discard as outside the field are omitted.
3. Player tracks with fewer than ``min_player_trail_frames`` positions are omitted.
4. Ball speed (limit ``max_ball_speed_kmh``, 100 km/h by default, TA-129): compared only
   with the ball detected in the immediately previous frame.
   The optional stationary-ball filter runs after speed checks without changing their
   references (TA-141).
5. Player and referee speed (40 km/h): compared with the last *exported* position of the
   identity over the elapsed time. The first reference is the earliest position that one of the
   next two observations agrees with; positions before it are omitted. When none is
   ever confirmed, the first one is the reference.
6. The player limit applies to what rules 4 and 5 leave: the lowest confidence players
   go (ties: higher tracker id). A position out by the limit is never a reference,
   takes no part in the choice of a start and is reported as ``player_limit``, even if
   it also precedes the start. A referee observation turned into a player may lack a
   confidence, which then counts as 0.
7. Players are renumbered 1, 2, ... by first export, up to ``MAX_PLAYER_ID`` (999_999).
   Ids are never recycled: running out raises ``PlayerIdRangeError``. Referees are
   renumbered densely 0, 1, ... by first export (also never recycled), which the exporter
   offsets into the referee range starting at ``EXPORT_REFEREE_ID_BASE`` (1_000_000).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from math import hypot, isfinite
from numbers import Real

from config import ExportConfig, validate_stationary_ball_min_seconds
from exporter import (
    DEFAULT_CLAMP_TOLERANCE_METRES,
    ENTITY_TYPES,
    EXPORT_REFEREE_ID_BASE,
    EntityObservation,
    exported_position,
)
from models import Discard, FrameResult
from validate_output import MAX_BALL_SPEED_KMH, MAX_PLAYERS_PER_FRAME, MAX_SPEED_KMH

OUTSIDE_FIELD = "outside_field"
MISSING_TEAM = "missing_team"
SHORT_TRAIL = "short_trail"
SPEED_JUMP = "speed_jump"
STATIONARY_BALL = "stationary_ball"
UNCONFIRMED_START = "unconfirmed_start"
PLAYER_LIMIT = "player_limit"
_CONFIRMATION_WINDOW = 2
MAX_PLAYER_ID = EXPORT_REFEREE_ID_BASE - 1
_BALL = ("ball", 0)

_Slot = tuple[int, int]  # (frame position, entity position)
_Point = tuple[float, float]


class PlayerIdRangeError(ValueError):
    """Raised when the sequence needs more player ids than the contract range holds."""


@dataclass(frozen=True, slots=True)
class ExportRulesReport:
    """Omissions as ``{reason: {entity type: count}}`` and exported id mappings.

    ``player_ids`` maps original player tracker ids to ``1..MAX_PLAYER_ID``.
    ``referee_ids`` maps original referee tracker ids to exported referee ids
    starting at ``EXPORT_REFEREE_ID_BASE`` (in ``FrameResult``, their ``tracker_id``
    is dense from ``0`` so ``exporter`` offsets it into that range).
    ``max_ball_speed_kmh`` is the ball limit applied.
    ``stationary_ball_min_seconds`` is the minimum number of one-second intervals
    with nearby ball observations (0 when disabled).
    ``retyped`` counts observations whose type was changed to their track's majority.
    """

    omitted: Mapping[str, Mapping[str, int]]
    player_ids: Mapping[int, int]
    retyped: int = 0
    referee_ids: Mapping[int, int] = field(default_factory=dict)
    max_ball_speed_kmh: float = MAX_BALL_SPEED_KMH
    stationary_ball_min_seconds: int = ExportConfig().stationary_ball_min_seconds

    @property
    def total_omitted(self) -> int:
        return sum(self.count(reason) for reason in self.omitted)

    def count(self, reason: str) -> int:
        return sum(self.omitted.get(reason, {}).values())


def apply_export_rules(
    frames: Iterable[FrameResult],
    *,
    frame_rate: float,
    player_confidence: Mapping[tuple[int, int], float] | None = None,
    clamp_tolerance_metres: float = DEFAULT_CLAMP_TOLERANCE_METRES,
    min_player_trail_frames: int = ExportConfig().min_player_trail_frames,
    require_player_teams: bool = False,
    max_ball_speed_kmh: float = MAX_BALL_SPEED_KMH,
    stationary_ball_min_seconds: int = ExportConfig().stationary_ball_min_seconds,
    two_neighbour_jump_check: bool = False,
    two_neighbour_continuity_check: bool = False,
) -> tuple[tuple[FrameResult, ...], ExportRulesReport]:
    """Filter and renumber a whole sequence.

    ``frames`` are numbered 1, 2, 3, ... as the exporter requires. ``player_confidence``
    maps ``(frame_index, tracker_id)`` to the detector confidence and is only needed in
    frames with more players than the limit. It may be missing for a referee observation
    turned into a player, which then ranks as 0; a value that is given must be valid.
    ``clamp_tolerance_metres`` and ``max_ball_speed_kmh`` must be the ones given to the
    exporter. Omissions are
    appended to ``FrameResult.discarded`` with the original tracker id. Frames without
    reliable calibration come out empty. With ``require_player_teams``, player tracks
    without a valid team after type voting are omitted.
    """
    if not (_is_finite(frame_rate) and frame_rate > 0):
        raise ValueError("frame_rate must be a positive finite number")
    if not (_is_finite(clamp_tolerance_metres) and clamp_tolerance_metres >= 0):
        raise ValueError("clamp_tolerance_metres must be finite and non-negative")
    if not (_is_integer(min_player_trail_frames) and min_player_trail_frames >= 1):
        raise ValueError("min_player_trail_frames must be a positive integer")
    if not (_is_finite(max_ball_speed_kmh) and max_ball_speed_kmh > 0):
        raise ValueError("max_ball_speed_kmh must be a positive finite number")
    validate_stationary_ball_min_seconds(stationary_ball_min_seconds)
    if not isinstance(two_neighbour_jump_check, bool):
        raise ValueError("two_neighbour_jump_check must be a boolean")
    if not isinstance(two_neighbour_continuity_check, bool):
        raise ValueError("two_neighbour_continuity_check must be a boolean")
    if two_neighbour_continuity_check and not two_neighbour_jump_check:
        raise ValueError("two_neighbour_continuity_check requires two_neighbour_jump_check")
    frames = tuple(frames)
    original = _validated_entities(frames)
    entities, retyped = _stable_types(original)
    # Referee observations turned into players have the lowest priority when unrated.
    confidence = {
        (frame.frame_index, new.tracker_id): 0.0
        for frame, before, after in zip(frames, original, entities, strict=True)
        for old, new in zip(before, after, strict=True)
        if old.entity_type == "referee" and new.entity_type == "player"
    }
    confidence.update(player_confidence or {})
    omitted: dict[_Slot, str] = {}
    if require_player_teams:
        missing_teams = {
            entity.tracker_id
            for frame in entities
            for entity in frame
            if entity.entity_type == "player"
            and not (_is_integer(entity.team_id) and entity.team_id in (1, 2))
        }
        omitted = {
            (position, i): MISSING_TEAM
            for position, frame in enumerate(entities)
            for i, entity in enumerate(frame)
            if entity.entity_type == "player" and entity.tracker_id in missing_teams
        }
    points = _field_positions(frames, entities, clamp_tolerance_metres, omitted)
    _omit_short_trails(entities, points, min_player_trail_frames, omitted)
    omitted = _filter_movement_and_limit(
        frames,
        entities,
        points,
        omitted,
        confidence,
        frame_rate,
        max_ball_speed_kmh,
        two_neighbour_jump_check=two_neighbour_jump_check,
        two_neighbour_continuity_check=two_neighbour_continuity_check,
    )
    if stationary_ball_min_seconds:
        _omit_stationary_ball(
            frames,
            entities,
            points,
            omitted,
            frame_rate,
            stationary_ball_min_seconds,
            clamp_tolerance_metres,
        )

    player_ids: dict[int, int] = {}
    referee_tracker_ids: dict[int, int] = {}
    counts: dict[str, Counter[str]] = {}
    results = []
    for position, frame in enumerate(frames):
        current = entities[position]
        exported = []
        for i, entity in enumerate(current):
            if (position, i) in omitted:
                continue
            if entity.entity_type == "player":
                new_id = player_ids.get(entity.tracker_id)
                if new_id is None:
                    if len(player_ids) >= MAX_PLAYER_ID:
                        raise PlayerIdRangeError(
                            f"Frame {frame.frame_index}: more than {MAX_PLAYER_ID} player "
                            f"identities (tracker id {entity.tracker_id} has none left). "
                            "Export a shorter clip, reduce tracker fragmentation or raise "
                            f"export.min_player_trail_frames (now {min_player_trail_frames})."
                        )
                    new_id = player_ids[entity.tracker_id] = len(player_ids) + 1
                entity = replace(entity, tracker_id=new_id)
            elif entity.entity_type == "referee":
                new_id = referee_tracker_ids.get(entity.tracker_id)
                if new_id is None:
                    new_id = referee_tracker_ids[entity.tracker_id] = len(referee_tracker_ids)
                entity = replace(entity, tracker_id=new_id)
            exported.append(entity)

        discarded = list(frame.discarded)
        for i, entity in enumerate(current):
            reason = omitted.get((position, i))
            if reason is not None:
                discarded.append(Discard(entity.tracker_id, reason, entity.entity_type))
                counts.setdefault(reason, Counter())[entity.entity_type] += 1
        results.append(replace(frame, entities=tuple(exported), discarded=tuple(discarded)))

    referee_ids = {
        tracker_id: EXPORT_REFEREE_ID_BASE + dense_id
        for tracker_id, dense_id in referee_tracker_ids.items()
    }
    report = ExportRulesReport(
        {k: dict(v) for k, v in counts.items()},
        player_ids,
        retyped,
        referee_ids,
        max_ball_speed_kmh,
        stationary_ball_min_seconds,
    )
    return tuple(results), report


def _is_finite(value: object) -> bool:
    return isinstance(value, Real) and not isinstance(value, bool) and isfinite(value)


def _is_integer(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _validated_entities(frames: tuple[FrameResult, ...]) -> list[tuple[EntityObservation, ...]]:
    """Return the entities of each frame, empty when its calibration is unreliable."""
    result = []
    for expected, frame in enumerate(frames, start=1):
        if frame.frame_index != expected:
            raise ValueError(f"frame_index must be consecutive: expected {expected}")
        entities = frame.entities if frame.calibration_reliable else ()
        for entity in entities:
            if entity.entity_type not in ENTITY_TYPES:
                raise ValueError(f"Frame {expected}: unsupported type {entity.entity_type!r}")
            lowest = 1 if entity.entity_type == "player" else 0
            if not (_is_integer(entity.tracker_id) and entity.tracker_id >= lowest):
                raise ValueError(
                    f"Frame {expected}: {entity.entity_type} tracker_id must be an integer "
                    f">= {lowest}, got {entity.tracker_id!r}"
                )
        result.append(entities)
    return result


def _stable_types(
    frames: list[tuple[EntityObservation, ...]],
) -> tuple[list[tuple[EntityObservation, ...]], int]:
    types: dict[int, Counter[str]] = {}
    teams: dict[int, Counter[int | None]] = {}
    for entities in frames:
        for entity in entities:
            if entity.entity_type == "ball":
                continue
            types.setdefault(entity.tracker_id, Counter())[entity.entity_type] += 1
            if entity.entity_type == "player":
                teams.setdefault(entity.tracker_id, Counter())[entity.team_id] += 1

    retyped = 0
    result = []
    for entities in frames:
        stable = []
        for entity in entities:
            if entity.entity_type != "ball":
                votes = types[entity.tracker_id]
                kind = "player" if votes["player"] >= votes["referee"] else "referee"
                if kind != entity.entity_type:
                    team = None
                    if kind == "player":
                        team = teams[entity.tracker_id].most_common(1)[0][0]
                    entity = replace(entity, entity_type=kind, team_id=team)
                    retyped += 1
            stable.append(entity)
        result.append(tuple(stable))
    return result, retyped


def _identity(entity: EntityObservation) -> tuple[str, int]:
    if entity.entity_type == "ball":
        return _BALL
    return "person", entity.tracker_id


def _field_positions(
    frames: tuple[FrameResult, ...],
    entities: list[tuple[EntityObservation, ...]],
    tolerance: float,
    omitted: dict[_Slot, str],
) -> dict[_Slot, _Point]:
    points: dict[_Slot, _Point] = {}
    for position, frame in enumerate(frames):
        seen: set[tuple[str, int]] = set()
        for i, entity in enumerate(entities[position]):
            if (position, i) in omitted:
                continue
            point = exported_position(entity.x_metres, entity.y_metres, tolerance)
            if point is None:
                omitted[position, i] = OUTSIDE_FIELD
                continue
            key = _identity(entity)
            if key in seen:
                raise ValueError(f"Frame {frame.frame_index}: identity {key} is duplicated")
            seen.add(key)
            points[position, i] = point
    return points


def _omit_short_trails(
    entities: list[tuple[EntityObservation, ...]],
    points: Mapping[_Slot, _Point],
    minimum: int,
    omitted: dict[_Slot, str],
) -> None:
    trails: dict[int, list[_Slot]] = {}
    for position, i in points:
        entity = entities[position][i]
        if entity.entity_type == "player":
            trails.setdefault(entity.tracker_id, []).append((position, i))
    for slots in trails.values():
        if len(slots) < minimum:
            omitted.update(dict.fromkeys(slots, SHORT_TRAIL))


def _omit_stationary_ball(
    frames: tuple[FrameResult, ...],
    entities: list[tuple[EntityObservation, ...]],
    points: Mapping[_Slot, _Point],
    omitted: dict[_Slot, str],
    frame_rate: float,
    minimum: int,
    clamp_tolerance_metres: float,
) -> None:
    """Count intervals with nearby observations, with a same-frame proximity veto."""
    radius = 0.5
    protection_radius = 3.0
    balls: dict[_Slot, _Point] = {}
    people: dict[int, list[_Point]] = {}
    cells: dict[tuple[int, int], dict[int, set[_Point]]] = {}
    for (position, index), point in points.items():
        if entities[position][index].entity_type != "ball":
            people.setdefault(position, []).append(point)
            continue
        balls[position, index] = point
        x, y = point
        cell = int(x // radius), int(y // radius)
        second = int((frames[position].frame_index - 1) / frame_rate)
        cells.setdefault(cell, {}).setdefault(second, set()).add(point)

    # A player without a team is still evidence that a restart may be in progress.
    for (position, index), reason in omitted.items():
        if reason == MISSING_TEAM:
            entity = entities[position][index]
            point = exported_position(entity.x_metres, entity.y_metres, clamp_tolerance_metres)
            if point is not None:
                people.setdefault(position, []).append(point)

    for (position, index), (x, y) in balls.items():
        slot = position, index
        nearby_people = people.get(position)
        if (
            slot in omitted
            or not nearby_people
            or any(hypot(px - x, py - y) <= protection_radius for px, py in nearby_people)
        ):
            continue
        cell_x, cell_y = int(x // radius), int(y // radius)
        seconds = {
            second
            for dx in (-1, 0, 1)
            for dy in (-1, 0, 1)
            for second, samples in cells.get((cell_x + dx, cell_y + dy), {}).items()
            if any(hypot(bx - x, by - y) < radius for bx, by in samples)
        }
        if len(seconds) >= minimum:
            omitted[slot] = STATIONARY_BALL


def _reachable(
    start: tuple[int, _Point],
    end: tuple[int, _Point],
    frame_rate: float,
    max_speed_kmh: float = MAX_SPEED_KMH,
) -> bool:
    # Same expression as the validator, divided by the number of elapsed frames.
    (start_index, (start_x, start_y)), (end_index, (end_x, end_y)) = start, end
    distance = hypot(end_x - start_x, end_y - start_y)
    return distance * frame_rate * 3.6 / (end_index - start_index) <= max_speed_kmh


def _filter_movement_and_limit(
    frames: tuple[FrameResult, ...],
    entities: list[tuple[EntityObservation, ...]],
    points: Mapping[_Slot, _Point],
    omitted: Mapping[_Slot, str],
    confidence: Mapping[tuple[int, int], float],
    frame_rate: float,
    max_ball_speed_kmh: float,
    *,
    two_neighbour_jump_check: bool = False,
    two_neighbour_continuity_check: bool = False,
) -> dict[_Slot, str]:
    """Add the speed, start and player limit omissions to ``omitted``.

    The limit depends on who fails the movement rules, and the starts (or two-neighbour
    checks when ``two_neighbour_jump_check`` is enabled) must ignore who is out by the
    limit, so the pass repeats until they ignored exactly those. If that ever alternated,
    the ignored positions would accumulate until none of the ones out by the limit took
    part.
    """
    if two_neighbour_jump_check:
        return _filter_two_neighbour_and_limit(
            frames,
            entities,
            points,
            omitted,
            confidence,
            frame_rate,
            max_ball_speed_kmh,
            continuity=two_neighbour_continuity_check,
        )
    ignored: set[_Slot] = set()
    tried: list[set[_Slot]] = []
    while True:
        starts = _trail_starts(frames, entities, points, {*omitted, *ignored}, frame_rate)
        result, over = _movement_pass(
            frames,
            entities,
            points,
            omitted,
            starts,
            confidence,
            frame_rate,
            max_ball_speed_kmh,
        )
        if over == ignored or (over in tried and over <= ignored):
            return result
        tried.append(ignored)
        ignored = ignored | over if over in tried else over


def _filter_two_neighbour_and_limit(
    frames: tuple[FrameResult, ...],
    entities: list[tuple[EntityObservation, ...]],
    points: Mapping[_Slot, _Point],
    omitted: Mapping[_Slot, str],
    confidence: Mapping[tuple[int, int], float],
    frame_rate: float,
    max_ball_speed_kmh: float,
    *,
    continuity: bool = False,
) -> dict[_Slot, str]:
    """Apply ball speed, two-neighbour person jump check, and player cap until fixed point.

    Omissions only grow monotonically, so the loop always terminates deterministically
    and every surviving person observation satisfies both the cap and the two-neighbour
    speed check.
    """
    result = dict(omitted)
    previous_ball: tuple[int, _Point] | None = None
    for position, frame in enumerate(frames):
        for i, entity in enumerate(entities[position]):
            slot = position, i
            if slot in result or entity.entity_type != "ball":
                continue
            now = frame.frame_index, points[slot]
            adjacent = previous_ball and previous_ball[0] == frame.frame_index - 1
            if adjacent and not _reachable(previous_ball, now, frame_rate, max_ball_speed_kmh):
                result[slot] = SPEED_JUMP
            previous_ball = now

    while True:
        changed = False
        jumps = _two_neighbour_jumps(
            frames, entities, points, set(result), frame_rate, continuity=continuity
        )
        if jumps:
            for slot in jumps:
                result[slot] = SPEED_JUMP
            changed = True

        for position, frame in enumerate(frames):
            current = entities[position]
            candidates = [
                i
                for i, entity in enumerate(current)
                if entity.entity_type == "player" and (position, i) not in result
            ]
            if len(candidates) > MAX_PLAYERS_PER_FRAME:
                for i in _ranked(frame.frame_index, candidates, current, confidence)[
                    MAX_PLAYERS_PER_FRAME:
                ]:
                    result[position, i] = PLAYER_LIMIT
                    changed = True

        if not changed:
            return result


def _two_neighbour_jumps(
    frames: tuple[FrameResult, ...],
    entities: list[tuple[EntityObservation, ...]],
    points: Mapping[_Slot, _Point],
    ignored: set[_Slot],
    frame_rate: float,
    *,
    continuity: bool = False,
) -> set[_Slot]:
    """Return person slots whose speed exceeds the limit against both immediate neighbours.

    Isolated opt-in alternative to the last-exported-position check (TA-158):
    - Single-observation trails have no neighbours to contradict them and are kept.
    - First observation is omitted if it exceeds the limit to its right neighbour.
    - Last observation is omitted if it exceeds the limit from its left neighbour.
    - Interior observations are omitted only if they exceed the limit against both
      immediate neighbours.

    With ``continuity`` (TA-191) the surviving trail is then checked as a whole (see
    ``_break_stretches``): survivors that a last-position pass over this trail would not keep
    are recovered only where they create no step above the limit between neighbours. The
    result is not guaranteed to contain everything the default rules export.
    """
    trails: dict[tuple[str, int], list[tuple[_Slot, tuple[int, _Point]]]] = {}
    for position, frame in enumerate(frames):
        for i, entity in enumerate(entities[position]):
            slot = position, i
            if entity.entity_type != "ball" and slot not in ignored:
                trails.setdefault(_identity(entity), []).append(
                    (slot, (frame.frame_index, points[slot]))
                )

    jumps: set[_Slot] = set()
    for trail in trails.values():
        count = len(trail)
        if count <= 1:
            continue
        for index, (slot, sample) in enumerate(trail):
            left_ok = index > 0 and _reachable(trail[index - 1][1], sample, frame_rate)
            right_ok = index + 1 < count and _reachable(sample, trail[index + 1][1], frame_rate)
            if not left_ok and not right_ok:
                jumps.add(slot)
    if continuity:
        for trail in trails.values():
            jumps |= _break_stretches([item for item in trail if item[0] not in jumps], frame_rate)
    return jumps


def _break_stretches(
    trail: list[tuple[_Slot, tuple[int, _Point]]], frame_rate: float
) -> set[_Slot]:
    """Slots to omit so the trail has no step above the limit between neighbours (TA-191).

    Observations that a last-position pass over this (already two-neighbour filtered)
    trail would keep (``anchored``) are never omitted by this step. They are recomputed
    here, so they can differ from what the default rules export: the first survivor is
    the initial reference and the player limit has not been applied yet. Any other
    observation survives only if it is reachable from the observation kept before it and
    from the anchored one that follows, so recovering it creates no step. This step can
    therefore omit an observation the default rules export (measured once on ``noruega``).
    """
    anchored: set[_Slot] = set()
    reference: tuple[int, _Point] | None = None
    for slot, sample in trail:
        if reference is None or _reachable(reference, sample, frame_rate):
            anchored.add(slot)
            reference = sample

    kept: list[tuple[_Slot, tuple[int, _Point]]] = []
    for item in trail:
        if item[0] in anchored:
            while (
                kept
                and kept[-1][0] not in anchored
                and not _reachable(kept[-1][1], item[1], frame_rate)
            ):
                kept.pop()
            kept.append(item)
        elif not kept or _reachable(kept[-1][1], item[1], frame_rate):
            kept.append(item)
    return {slot for slot, _ in trail} - {slot for slot, _ in kept}


def _movement_pass(
    frames: tuple[FrameResult, ...],
    entities: list[tuple[EntityObservation, ...]],
    points: Mapping[_Slot, _Point],
    omitted: Mapping[_Slot, str],
    starts: Mapping[tuple[str, int], int],
    confidence: Mapping[tuple[int, int], float],
    frame_rate: float,
    max_ball_speed_kmh: float,
) -> tuple[dict[_Slot, str], set[_Slot]]:
    """One pass in frame order; also returns the positions out by the player limit."""
    result = dict(omitted)
    over: set[_Slot] = set()
    references: dict[tuple[str, int], tuple[int, _Point]] = {}
    previous_ball: tuple[int, _Point] | None = None
    for position, frame in enumerate(frames):
        current = entities[position]
        kept: list[int] = []
        for i, entity in enumerate(current):
            slot = position, i
            if slot in result:
                continue
            key = _identity(entity)
            now = frame.frame_index, points[slot]
            if key == _BALL:
                adjacent = previous_ball and previous_ball[0] == frame.frame_index - 1
                if adjacent and not _reachable(previous_ball, now, frame_rate, max_ball_speed_kmh):
                    result[slot] = SPEED_JUMP
                previous_ball = now
            elif position < starts.get(key, 0):
                result[slot] = UNCONFIRMED_START
            elif key in references and not _reachable(references[key], now, frame_rate):
                result[slot] = SPEED_JUMP
            else:
                kept.append(i)

        # Unconfirmed positions are ranked too, to tell which are also out by the limit,
        # but they take no place.
        candidates = [
            i
            for i, e in enumerate(current)
            if e.entity_type == "player"
            and (i in kept or result.get((position, i)) == UNCONFIRMED_START)
        ]
        if len(candidates) > MAX_PLAYERS_PER_FRAME:
            places = MAX_PLAYERS_PER_FRAME
            for i in _ranked(frame.frame_index, candidates, current, confidence):
                if not places:
                    result[position, i] = PLAYER_LIMIT
                    over.add((position, i))
                elif i in kept:
                    places -= 1

        for i in kept:
            if (position, i) not in result:
                references[_identity(current[i])] = frame.frame_index, points[position, i]
    return result, over


def _trail_starts(
    frames: tuple[FrameResult, ...],
    entities: list[tuple[EntityObservation, ...]],
    points: Mapping[_Slot, _Point],
    ignored: set[_Slot],
    frame_rate: float,
) -> dict[tuple[str, int], int]:
    """Frame position of the first reference of each player and referee."""
    trails: dict[tuple[str, int], list[tuple[int, tuple[int, _Point]]]] = {}
    for position, frame in enumerate(frames):
        for i, entity in enumerate(entities[position]):
            if entity.entity_type != "ball" and (position, i) not in ignored:
                trails.setdefault(_identity(entity), []).append(
                    (position, (frame.frame_index, points[position, i]))
                )

    starts = {}
    for key, trail in trails.items():
        starts[key] = next(
            (
                position
                for index, (position, sample) in enumerate(trail)
                if any(
                    _reachable(sample, later, frame_rate)
                    for _, later in trail[index + 1 : index + 1 + _CONFIRMATION_WINDOW]
                )
            ),
            trail[0][0],
        )
    return starts


def _ranked(
    frame_index: int,
    players: list[int],
    entities: tuple[EntityObservation, ...],
    confidence: Mapping[tuple[int, int], float],
) -> list[int]:
    def rank(i: int) -> tuple[float, int]:
        tracker_id = entities[i].tracker_id
        value = confidence.get((frame_index, tracker_id))
        if not (_is_finite(value) and 0.0 <= value <= 1.0):
            raise ValueError(
                f"Frame {frame_index}: player {tracker_id} needs a confidence in [0, 1]"
            )
        return -value, tracker_id

    return sorted(players, key=rank)
