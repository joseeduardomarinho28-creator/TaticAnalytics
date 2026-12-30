"""Compare ways to choose the ball among saved candidates, without a model or video (TA-156).

This is an experiment: the pipeline does not use anything from this file.

Every selector gets the same candidates, after the useful area and the pitch filter, and its
choice then goes through the export rules of the pipeline (ball speed limit):

* ``current``: the most confident candidate, as the pipeline does;
* ``stationary_rule``: the same, plus the optional export rule of TA-141, with 6 s;
* ``path_causal``: dynamic programming over trajectories; frame N uses only frames 1 to N;
* ``path_whole``: the same, but each frame uses the whole clip, including the future.

``clips`` measures them against hand marks. ``stress`` uses synthetic set pieces and says nothing
about real accuracy: it only shows when a rule for stationary objects removes a ball at rest.
"""

from __future__ import annotations

import argparse
import itertools
import json
import math
import random
import sys
import tempfile
import time
from bisect import bisect_left
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from dataclasses import asdict, dataclass, replace
from functools import cache
from pathlib import Path
from typing import Any

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from measure_ball_detector import (
    DEFAULT_CONFIG,
    centre,
    frame_mask,
    load_marks,
    load_tracking,
    number,
    parse_json,
    ratio,
    read_complete,
    whole,
)

from calibration import CalibrationResult
from camera_motion import CameraCalibration, load_camera_calibration
from config import load_config
from export_rules import apply_export_rules
from exporter import EntityObservation
from field_model import FIELD_LENGTH, FIELD_WIDTH
from models import Detection, FrameResult
from pitch_filter import PitchFilter, project_pixel_to_metre
from possession_timeline import build_core_classpath, possession_timeline
from track_video import _is_usable_anchor
from validate_output import validate_payload

HIT_PX = 20.0
MAX_BALL_KMH = 100.0  # the limit of the export; not tuned here
STATIONARY_RULE_SECONDS = 6  # the experimental value of TA-141
SAME_PLACE_METRES = 0.5
MOVED_METRES = 2.0  # a path that went this far shows a ball in motion
STILL_SECONDS = 1.0
FILL_SECONDS = 0.5
BALL_ID = 1

# Marks painted on the pitch: penalty and centre spots, and the optional marks 9.15 m from the
# corner arcs. The distances are from the Laws of the Game; the 0.2 m outside the lines is from the
# marks seen in the two clips of TA-155.
_CORNER = 1.0 + 9.15
PAINTED_MARKS = (
    (11.0, FIELD_WIDTH / 2),
    (FIELD_LENGTH - 11.0, FIELD_WIDTH / 2),
    (FIELD_LENGTH / 2, FIELD_WIDTH / 2),
    *((x, y) for x in (_CORNER, FIELD_LENGTH - _CORNER) for y in (-0.2, FIELD_WIDTH + 0.2)),
    *((x, y) for x in (-0.2, FIELD_LENGTH + 0.2) for y in (_CORNER, FIELD_WIDTH - _CORNER)),
)

SET_PIECES = {"free kick": (30.0, 20.0), "corner": (0.3, 0.3), "penalty": (94.0, 34.0)}

Point = tuple[float, float]


@dataclass(frozen=True, slots=True)
class Spot:
    """One candidate that passed the filters, in metres (not clamped to the pitch) and pixels."""

    x: float
    y: float
    confidence: float
    pixel: Point = (0.0, 0.0)

    def __post_init__(self) -> None:
        if not all(map(math.isfinite, (self.x, self.y, self.confidence, *self.pixel))):
            raise ValueError(f"A candidate must have finite numbers: {self}")

    @property
    def place(self) -> Point:
        return self.x, self.y


Frames = Sequence[Sequence[Spot]]
Choice = dict[int, Spot]  # 0-based frame position -> chosen candidate


@dataclass(frozen=True, slots=True)
class PathConfig:
    """Costs of the path, in units of detector confidence.

    A candidate adds ``confidence - floor``. A place already seen in ``static_seconds`` other
    one-second intervals loses ``static_penalty``. Starting a path costs ``start_cost``, and
    being without a ball costs nothing. A path survives ``max_gap`` frames without candidates.
    ``margin`` is only for the causal version: how much worse than "no ball" may be shown.
    With ``trust_motion`` a ball that arrived in motion is not penalised for its own rest.
    """

    floor: float = 0.45
    start_cost: float = 2.0
    static_penalty: float = 1.0
    static_seconds: int = 3
    max_gap: int = 30
    margin: float = 0.0
    trust_motion: bool = True

    def __post_init__(self) -> None:
        for name in ("floor", "start_cost", "static_penalty", "margin"):
            number(getattr(self, name), name)
        if self.start_cost < 0 or self.static_penalty < 0:
            raise ValueError(f"The costs of a path must not be negative: {self}")
        for name in ("static_seconds", "max_gap"):
            whole(getattr(self, name), 1, None, name)
        if not isinstance(self.trust_motion, bool):
            raise ValueError(f"trust_motion must be true or false: {self.trust_motion!r}")


GRID = {
    "floor": (0.35, 0.45, 0.55),
    "start_cost": (1.0, 2.0, 4.0),
    "static_penalty": (0.25, 0.5, 1.0),
    "static_seconds": (3, 6),
}
CAUSAL_GRID = GRID | {"margin": (0.0, 1.0)}


def check_frame_rate(frame_rate: float) -> None:
    if not (math.isfinite(frame_rate) and frame_rate > 0):
        raise ValueError(f"The frame rate must be a positive number: {frame_rate}")


def check_places(places: Iterable[Point]) -> None:
    for place in places:
        if not all(map(math.isfinite, place)):
            raise ValueError(f"A place must have finite coordinates: {place}")


@cache
def on_painted_mark(place: Point) -> bool:
    return any(math.dist(place, mark) < SAME_PLACE_METRES for mark in PAINTED_MARKS)


# --- selectors ------------------------------------------------------------------------


def most_confident(frames: Frames) -> Choice:
    return {
        t: max(spots, key=lambda spot: spot.confidence) for t, spots in enumerate(frames) if spots
    }


def sightings(
    frames: Frames, seen: Sequence[Sequence[Point]], frame_rate: float
) -> list[list[list[int]]]:
    """For each candidate, the first frame of every second with something in the same place.

    ``seen`` has every projected candidate, also those the pitch filter refuses: an object on the
    limit of the filter is still seen in the frames where it falls just outside.
    """
    check_frame_rate(frame_rate)
    check_places(itertools.chain.from_iterable(seen))
    cells: dict[tuple[int, int], dict[int, list[tuple[int, Point]]]] = {}

    def cell(place: Point) -> tuple[int, int]:
        return math.floor(place[0] / SAME_PLACE_METRES), math.floor(place[1] / SAME_PLACE_METRES)

    for t, places in enumerate(seen):
        for place in places:
            seconds = cells.setdefault(cell(place), {})
            seconds.setdefault(int(t / frame_rate), []).append((t, place))
    found = []
    for spots in frames:
        rows = []
        for spot in spots:
            i, j = cell(spot.place)
            first: dict[int, int] = {}
            for a, b in itertools.product((-1, 0, 1), repeat=2):
                for second, group in cells.get((i + a, j + b), {}).items():
                    for t, place in group:  # in time order
                        if math.dist(place, spot.place) < SAME_PLACE_METRES:
                            first[second] = min(t, first.get(second, t))
                            break
            rows.append(sorted(first.values()))
        found.append(rows)
    return found


@dataclass(slots=True)
class _Node:
    """Best path that ends in one candidate, and what that path knows about its own motion."""

    score: float
    t: int
    spot: Spot
    previous: _Node | None  # also set when the path restarted after "no ball"
    origin: Point
    moved: bool
    rest: Point  # where the ball is resting, and since when
    since: int


def best_path(
    frames: Frames,
    history: Sequence[Sequence[Sequence[int]]],
    frame_rate: float,
    config: PathConfig,
    *,
    causal: bool,
) -> Choice:
    """Choose at most one candidate per frame with dynamic programming (Viterbi).

    The state is a candidate, with a path that has or has not moved, or "no ball". What a path
    knows about its motion comes from its best predecessor, so the result is a very good path
    under these costs, not a proven optimum.
    """
    check_frame_rate(frame_rate)
    step = MAX_BALL_KMH / 3.6 / frame_rate
    recent: list[_Node] = []
    absent, absent_from = 0.0, None  # "no ball", and the last candidate before it
    chosen: Choice = {}

    for t, spots in enumerate(frames):
        recent = [node for node in recent if t - node.t <= config.max_gap]
        nodes: list[_Node] = []
        for spot, times in zip(spots, history[t], strict=True):
            painted = on_painted_mark(spot.place)
            best: dict[bool, _Node] = {}

            def offer(
                score: float,
                previous: _Node | None,
                linked: bool,
                *,
                spot: Spot = spot,
                times: Sequence[int] = times,
                painted: bool = painted,
                best: dict[bool, _Node] = best,
                t: int = t,
            ) -> None:
                origin, moved, rest, since = spot.place, False, spot.place, t
                if linked:
                    origin = previous.origin
                    moved = previous.moved or math.dist(origin, spot.place) >= MOVED_METRES
                    if math.dist(previous.rest, spot.place) < SAME_PLACE_METRES:
                        rest, since = previous.rest, previous.since
                if config.trust_motion and moved:
                    # Only what was there before the ball arrived counts against it, even earlier in
                    # the same second. A painted
                    # mark is always there, so a ball that came to it is given the benefit.
                    static = not painted and bisect_left(times, since) >= config.static_seconds
                else:
                    now = int(t / frame_rate)
                    others = sum(
                        int(s / frame_rate) != now and (s < t or not causal) for s in times
                    )
                    static = painted or others >= config.static_seconds
                score += spot.confidence - config.floor - config.static_penalty * static
                if moved not in best or score > best[moved].score:
                    best[moved] = _Node(score, t, spot, previous, origin, moved, rest, since)

            offer(absent - config.start_cost, absent_from, False)
            for node in recent:
                if math.dist(node.spot.place, spot.place) <= step * (t - node.t):
                    offer(node.score, node, True)
            nodes += best.values()

        top = max(nodes, key=lambda node: node.score, default=None)
        if causal and top is not None and top.score >= absent - config.margin:
            chosen[t] = top.spot
        # "No ball" in this frame is compared above; from here on it may follow this frame.
        if top is not None and top.score > absent:
            absent, absent_from = top.score, top
        recent += nodes

    if not causal:
        node = absent_from
        while node is not None:
            chosen[node.t] = node.spot
            node = node.previous
    return chosen


# --- export rules and gaps ------------------------------------------------------------

_RELIABLE = CalibrationResult(np.eye(3), (), (0.0,) * 100, (True,) * 100, 1.0)


def export_choice(
    choice: Choice,
    total: int,
    frame_rate: float,
    *,
    people: Sequence[Sequence[EntityObservation]] | None = None,
    stationary_seconds: int = 0,
) -> dict[int, Point]:
    """Apply the pipeline's export rules; return the exported metres of each kept ball."""
    results = []
    for t in range(total):
        entities = list(people[t]) if people is not None else []
        if t in choice:
            entities.append(EntityObservation(BALL_ID, "ball", None, *choice[t].place))
        results.append(FrameResult(t + 1, _RELIABLE, tuple(entities)))
    ruled, _ = apply_export_rules(
        results,
        frame_rate=frame_rate,
        min_player_trail_frames=1,  # the people already went through the rules
        max_ball_speed_kmh=MAX_BALL_KMH,
        stationary_ball_min_seconds=stationary_seconds,
    )
    return {
        t: (entity.x_metres, entity.y_metres)
        for t, frame in enumerate(ruled)
        for entity in frame.entities
        if entity.entity_type == "ball"
    }


def fill_gaps(places: Mapping[int, Point], frame_rate: float) -> dict[int, Point]:
    """Estimate the ball in short gaps, on a straight line in metres. These are not detections.

    The line needs the ball after the gap, so even the causal version gives it with a delay.
    """
    check_frame_rate(frame_rate)
    check_places(places.values())
    step = MAX_BALL_KMH / 3.6 / frame_rate
    filled = {}
    for a, b in itertools.pairwise(sorted(places)):
        if not 1 < b - a <= FILL_SECONDS * frame_rate:
            continue
        (xa, ya), (xb, yb) = places[a], places[b]
        if math.dist((xa, ya), (xb, yb)) > step * (b - a):
            continue
        for t in range(a + 1, b):
            part = (t - a) / (b - a)
            filled[t] = xa + part * (xb - xa), ya + part * (yb - ya)
    return filled


# --- clips ----------------------------------------------------------------------------


@dataclass(slots=True)
class Clip:
    name: str
    frame_rate: float
    frames: list[list[Spot]]
    history: list[list[list[int]]]
    marks: dict[int, tuple[Point | None, str]]  # 0-based here
    mark_places: dict[int, Point]
    people: list[tuple[EntityObservation, ...]]
    calibration: CameraCalibration
    tracking: dict
    margin: float  # metres accepted outside the pitch


def load_clip(marks_path: Path, detections: Path, run: Path, config: Path) -> Clip:
    source, marks, _ = load_marks(marks_path)
    header, candidates = read_complete(detections)
    saved = tuple(header[k] for k in ("video_sha256", "width", "height", "frame_count"))
    if saved != tuple(source[k] for k in ("sha256", "width", "height", "frame_count")):
        raise ValueError("The marks and the detections are from different videos")
    path = run / "work" / "camera_motion" / "camera_calibration.json"
    content = path.read_bytes()
    camera = parse_json(content, path)
    if camera.get("video_sha256") != source["sha256"]:
        raise ValueError("The marks and the calibration are from different videos")
    calibration = load_camera_calibration(path, content=content)
    if len(calibration.matrices) != source["frame_count"]:
        raise ValueError("The calibration does not cover the frames of the marked video")
    settings = load_config(config)
    if settings.export.max_ball_speed_kmh != MAX_BALL_KMH:
        raise ValueError(f"This comparison needs export.max_ball_speed_kmh = {MAX_BALL_KMH:g}")
    pitch = PitchFilter(calibration, pitch_config=settings.pitch)
    pitch.validate_resolution(source["width"], source["height"])
    tracking = load_tracking(run / "tracking.json", run / "summary.json", camera, calibration)

    frames, seen = [], []
    for index in range(1, source["frame_count"] + 1):
        spots, places = usable_spots(index, candidates[index], header, pitch)
        frames.append(spots)
        seen.append(places)
    mark_places = {}
    for index, (point, _) in marks.items():
        matrix = calibration.matrices[index]
        if point is not None and matrix is not None:
            place = project_pixel_to_metre(matrix, calibration.lens, *point)
            if place is not None:
                mark_places[index - 1] = place
    people = [
        tuple(
            EntityObservation(e["id"], e["type"], e["team_id"], e["x"], e["y"], 1.0)
            for e in frame["entities"]
            if e["type"] != "ball"
        )
        for frame in tracking["frames"]
    ]
    frame_rate = float(tracking["match_info"]["frame_rate"])
    return Clip(
        name=detections.name.split(".")[0],
        frame_rate=frame_rate,
        frames=frames,
        history=sightings(frames, seen, frame_rate),
        marks={index - 1: mark for index, mark in marks.items()},
        mark_places=mark_places,
        people=people,
        calibration=calibration,
        tracking=tracking,
        margin=pitch.margin_metres,
    )


def usable_spots(
    index: int, candidates: Sequence[Detection], header: Mapping[str, Any], pitch: PitchFilter
) -> tuple[list[Spot], list[Point]]:
    """Candidates that pass the filters of the pipeline, and the places of all the others too."""
    matrix = pitch.calibration.matrices[index]
    spots, places = [], []
    if matrix is None:
        return spots, places
    mask = frame_mask(header)
    for ball in candidates:
        pixel = centre(ball)
        place = project_pixel_to_metre(matrix, pitch.calibration.lens, *pixel)
        if place is None:
            continue
        places.append(place)
        usable = _is_usable_anchor(
            ball.xyxy_px, ball.class_name, header["width"], header["height"], mask
        )
        if usable and pitch.evaluate_detection(index, ball).accepted:
            spots.append(Spot(*place, ball.confidence, pixel))
    return spots, places


def to_pixel(calibration: CameraCalibration, index: int, place: Point) -> Point | None:
    """Pixel of a place on the ground, or ``None`` when it is on the horizon of the camera."""
    u, v, w = np.linalg.inv(calibration.matrices[index]) @ (*place, 1.0)
    if abs(w) < 1e-12:
        return None
    pixel = calibration.lens.distort(np.array([[u / w, v / w]]))[0]
    return (float(pixel[0]), float(pixel[1])) if np.isfinite(pixel).all() else None


def still_frames(places: Mapping[int, Point], frame_rate: float) -> list[tuple[int, int]]:
    """Stretches, first and last frame, where the marked ball rests for at least one second.

    Each stretch is measured from its own first frame, so a ball that drifts slowly gives two.
    """
    found = []
    order = sorted(places)
    i = 0
    while i < len(order):
        j = i
        while (
            j + 1 < len(order)
            and order[j + 1] == order[j] + 1
            and math.dist(places[order[i]], places[order[j + 1]]) < SAME_PLACE_METRES
        ):
            j += 1
        if order[j] - order[i] + 1 >= STILL_SECONDS * frame_rate:
            found.append((order[i], order[j]))
        i = j + 1
    return found


def is_hit(clip: Clip, t: int, pixel: Point | None) -> bool:
    point = clip.marks[t][0]
    return point is not None and pixel is not None and math.dist(point, pixel) <= HIT_PX


def f1(recall: float | None, precision: float | None) -> float:
    return 2 * recall * precision / (recall + precision) if recall and precision else 0.0


def basic(clip: Clip, choice: Choice, kept: Mapping[int, Point]) -> dict:
    """Coverage, precision and F1 of the exported balls. Frames without a mark do not count."""
    with_ball = sum(point is not None for point, _ in clip.marks.values())
    given = [t for t in kept if t in clip.marks]
    hits = sum(is_hit(clip, t, choice[t].pixel) for t in given)
    recall, precision = ratio(hits, with_ball), ratio(hits, len(given))
    return {
        "hits": hits,
        "wrong": len(given) - hits,
        "recall": recall,
        "precision": precision,
        "f1": f1(recall, precision),
    }


def evaluate(clip: Clip, choice: Choice, kept: Mapping[int, Point], base: set[int]) -> dict:
    hits = {t for t in kept if t in clip.marks and is_hit(clip, t, choice[t].pixel)}
    spare = 0
    for t in kept:
        if t in clip.marks and t not in hits:
            times = clip.history[t][clip.frames[t].index(choice[t])]
            spare += len(times) >= STATIONARY_RULE_SECONDS
    still = [t for a, b in still_frames(clip.mark_places, clip.frame_rate) for t in range(a, b + 1)]
    filled = fill_gaps({t: choice[t].place for t in kept}, clip.frame_rate)
    # A frame without calibration has no pixel for a place in metres.
    filled = {
        t: place
        for t, place in filled.items()
        if t in clip.marks and clip.calibration.matrices[t + 1] is not None
    }
    filled_hits = sum(
        is_hit(clip, t, to_pixel(clip.calibration, t + 1, place)) for t, place in filled.items()
    )
    return basic(clip, choice, kept) | {
        "wrong_on_fixed_places": spare,
        "lost_from_current": len(base - hits),
        "still_frames": len(still),
        "still_with_candidate": sum(
            any(is_hit(clip, t, spot.pixel) for spot in clip.frames[t]) for t in still
        ),
        "still_hits": sum(t in hits for t in still),
        "filled": len(filled),
        "filled_hits": filled_hits,
    }


def run_path(clip: Clip, config: PathConfig, *, causal: bool) -> tuple[Choice, dict[int, Point]]:
    choice = best_path(clip.frames, clip.history, clip.frame_rate, config, causal=causal)
    return choice, export_choice(choice, len(clip.frames), clip.frame_rate)


def tune(clip: Clip, *, causal: bool) -> tuple[PathConfig, list[tuple[PathConfig, dict]]]:
    """Best F1 of the grid on one clip. The first of equal results wins."""
    grid = CAUSAL_GRID if causal else GRID
    rows = []
    for values in itertools.product(*grid.values()):
        config = PathConfig(**dict(zip(grid, values, strict=True)))
        rows.append((config, basic(clip, *run_path(clip, config, causal=causal))))
    return max(rows, key=lambda row: row[1]["f1"])[0], rows


def tune_both(clip: Clip) -> tuple[Any, Any]:
    return tune(clip, causal=True), tune(clip, causal=False)


def compare(clips: Sequence[Clip]) -> tuple[list[dict], dict[tuple[str, str], dict[int, Point]]]:
    """One row per clip and selector, and the exported metres of each for the possession."""
    rows: list[dict] = []
    outputs: dict[tuple[str, str], dict[int, Point]] = {}
    # At most two processes: this also has to run on a small laptop.
    tuned: dict[bool, dict[str, tuple[PathConfig, list]]] = {True: {}, False: {}}
    with ProcessPoolExecutor(max_workers=min(2, len(clips))) as pool:
        for clip, found in zip(clips, pool.map(tune_both, clips), strict=True):
            tuned[True][clip.name], tuned[False][clip.name] = found
    for clip in clips:
        total = len(clip.frames)

        def add(
            name: str,
            select: Callable[[], Choice],
            *,
            clip: Clip = clip,
            total: int = total,
            config: PathConfig | None = None,
            base: set[int] | None = None,
            **rules: Any,
        ) -> set[int]:
            start = time.perf_counter()
            choice = select()
            seconds = time.perf_counter() - start
            kept = export_choice(choice, total, clip.frame_rate, **rules)
            row = evaluate(clip, choice, kept, base or set())
            row |= {"clip": clip.name, "selector": name, "ms": 1000 * seconds}
            row["config"] = None if config is None else asdict(config)
            rows.append(row)
            outputs[clip.name, name] = kept
            return {t for t in kept if t in clip.marks and is_hit(clip, t, choice[t].pixel)}

        current = add("current", lambda frames=clip.frames: most_confident(frames))

        def add_path(
            name: str,
            config: PathConfig,
            causal: bool,
            *,
            clip: Clip = clip,
            add: Callable[..., set[int]] = add,
            base: set[int] = current,
        ) -> None:
            add(
                name,
                lambda: best_path(
                    clip.frames, clip.history, clip.frame_rate, config, causal=causal
                ),
                config=config,
                base=base,
            )

        add(
            "stationary_rule",
            lambda frames=clip.frames: most_confident(frames),
            people=clip.people,
            base=current,
            stationary_seconds=STATIONARY_RULE_SECONDS,
        )
        for causal, name in ((True, "path_causal"), (False, "path_whole")):
            best = tuned[causal][clip.name][0]
            add_path(f"{name}/in-sample", best, causal)
            for other in clips:
                if other.name != clip.name:
                    add_path(f"{name}/tuned on {other.name}", tuned[causal][other.name][0], causal)
            # The defaults follow the rules of PR #428, which were chosen on these same two clips:
            # not independent either. The variants show what each part gives.
            for label, config in (
                ("default", PathConfig()),
                ("default, no static penalty", PathConfig(static_penalty=0.0)),
                ("default, no trust in motion", PathConfig(trust_motion=False)),
            ):
                add_path(f"{name}/{label}", config, causal)
            scores = [row["f1"] for _, row in tuned[causal][clip.name][1]]
            rows[-3]["grid_f1"] = min(scores), float(np.median(scores)), max(scores)
    return rows, outputs


def matches_export(clip: Clip) -> tuple[int, int]:
    """Check the replay: frames where ``current`` equals the real export, and all frames."""
    choice = most_confident(clip.frames)
    kept = export_choice(choice, len(clip.frames), clip.frame_rate)
    real = {
        frame["frame_id"] - 1: (entity["x"], entity["y"])
        for frame in clip.tracking["frames"]
        for entity in frame["entities"]
        if entity["type"] == "ball"
    }
    same = 0
    for t in range(len(clip.frames)):
        a, b = kept.get(t), real.get(t)
        if a is not None:
            a = tuple(
                min(max(v, 0.0), limit)
                for v, limit in zip(a, (FIELD_LENGTH, FIELD_WIDTH), strict=True)
            )
        same += (a is None and b is None) or (
            a is not None and b is not None and math.dist(a, b) < 0.02
        )
    return same, len(clip.frames)


# --- possession -----------------------------------------------------------------------


def with_ball(tracking: Mapping[str, Any], places: Mapping[int, Point]) -> dict:
    """Copy of the tracking with another ball. A ball just outside goes to the boundary."""
    if "schema_version" in tracking:
        raise ValueError("Only tracking files of contract v1 are supported")
    check_places(places.values())
    frames = []
    for frame in tracking["frames"]:
        entities = [e for e in frame["entities"] if e["type"] != "ball"]
        place = places.get(frame["frame_id"] - 1)
        if place is not None:
            x = round(min(max(place[0], 0.0), FIELD_LENGTH), 2)
            y = round(min(max(place[1], 0.0), FIELD_WIDTH), 2)
            entities.append({"id": 0, "type": "ball", "team_id": None, "x": x, "y": y})
        frames.append(frame | {"entities": entities})
    return dict(tracking) | {"frames": frames}


def agreement(found: Sequence[int | None], truth: Sequence[int | None]) -> dict:
    """Share of the frames with the same team, or nobody, holding the ball.

    Nobody holds it in most frames, so ``held`` leaves out the frames where ``truth`` is nobody.
    """
    pairs = list(zip(found, truth, strict=True))
    held = [(a, b) for a, b in pairs if b is not None]
    return {
        "possession_agreement": ratio(sum(a == b for a, b in pairs), len(pairs)),
        "possession_agreement_held": ratio(sum(a == b for a, b in held), len(held)),
    }


def add_possession(
    clips: Sequence[Clip], rows: list[dict], outputs: Mapping[tuple[str, str], dict[int, Point]]
) -> None:
    """Possession of the Java Core for each selector, against the one of the marked ball.

    The marked ball also goes through the speed rule, which takes out some of its frames.
    """
    classpath = build_core_classpath()

    def holders(clip: Clip, places: Mapping[int, Point]) -> tuple[list[int | None], list[float]]:
        payload = with_ball(clip.tracking, places)
        result = validate_payload(payload, max_ball_speed_kmh=MAX_BALL_KMH)
        if not result.is_valid:
            raise ValueError(f"Invalid tracking for the possession: {result.errors[0].format()}")
        with tempfile.TemporaryDirectory(prefix="ta156-") as folder:
            path = Path(folder) / "tracking.json"
            path.write_text(json.dumps(payload, allow_nan=False), encoding="utf-8")
            timeline = possession_timeline(path, classpath)
        last = timeline[max(timeline)]
        return (
            [timeline[index].holder_team for index in sorted(timeline)],
            [round(last.team_1_seconds, 1), round(last.team_2_seconds, 1)],
        )

    for clip in clips:
        marked = {
            t: Spot(*place, 1.0)
            for t, place in clip.mark_places.items()
            if -clip.margin <= place[0] <= FIELD_LENGTH + clip.margin
            and -clip.margin <= place[1] <= FIELD_WIDTH + clip.margin
        }
        kept = export_choice(marked, len(clip.frames), clip.frame_rate)
        truth, seconds = holders(clip, kept)
        nobody = agreement([None] * len(truth), truth)["possession_agreement"]
        print(
            f"{clip.name}: possession of the marked ball {seconds} s; the speed rule took out "
            f"{len(marked) - len(kept)} marks; without any ball the agreement is {percent(nobody)}%"
        )
        own = [row for row in rows if row["clip"] == clip.name]
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = pool.map(
                lambda row, clip=clip: holders(clip, outputs[clip.name, row["selector"]]), own
            )
            for row, (found, row_seconds) in zip(own, results, strict=True):
                row |= agreement(found, truth) | {
                    "possession_seconds": row_seconds,
                    "possession_seconds_marked_ball": seconds,
                    "possession_agreement_without_ball": nobody,
                }


# --- synthetic set pieces -------------------------------------------------------------


@dataclass(slots=True)
class SetPiece:
    frames: list[list[Spot]]
    people: list[tuple[EntityObservation, ...]]
    ball: dict[int, Spot]  # the match ball, where it was detected
    rest: range  # frames where it waits for the kick


def set_piece(
    *,
    place: Point = (30.0, 20.0),
    seconds: float = 10.0,
    carried: bool = False,
    taker_metres: float = 5.0,
    frame_rate: float = 29.0,
    seed: int = 0,
) -> SetPiece:
    """Open play, a ball at rest and the kick, with a spare ball beside the pitch all the time.

    ``carried``: the ball is not seen for 5 s and appears at rest, as when a player places it.
    Otherwise it rolls to ``place``. A painted mark at ``place`` is seen until the ball covers it.
    The spare ball has the median confidence of the likely spare ball in the Argentina clip.
    """
    rng = random.Random(seed)
    second = round(frame_rate)
    before, hidden, rest = 8 * second, 5 * second * carried, round(seconds * frame_rate)
    direction = -1.0 if place[0] > FIELD_LENGTH / 2 else 1.0
    stop = before + hidden
    total = stop + rest + 2 * second
    piece = SetPiece([], [], {}, range(stop, stop + rest))
    on_mark = on_painted_mark(place)
    for t in range(total):
        spots = [Spot(60 + rng.gauss(0, 0.03), 68.5 + rng.gauss(0, 0.03), 0.76)]
        if t < before:
            # 8 m/s towards the place, or passing 6 m from it when it is carried later.
            x = place[0] + direction * 8.0 * (before - t) / frame_rate
            position: Point | None = (x, place[1] + 6.0 * carried)
        elif t < stop:
            position = None
        elif t < stop + rest:
            position = place
        else:
            position = place[0] + direction * 20.0 * (t - stop - rest) / frame_rate, place[1]
        if position is not None and rng.random() < 0.85:
            confidence = min(max(rng.gauss(0.78, 0.08), 0.4), 0.99)
            jitter = rng.gauss(0, 0.03), rng.gauss(0, 0.03)
            ball = Spot(position[0] + jitter[0], position[1] + jitter[1], confidence)
            piece.ball[t] = ball
            spots.append(ball)
        if on_mark and t < stop:
            spots.append(Spot(*place, 0.53))
        # The taker waits and only comes close in the last second.
        away = taker_metres if t < stop + rest - second else 0.5
        piece.people.append(
            (EntityObservation(2, "player", 1, place[0] + direction * away, place[1], 1.0),)
        )
        piece.frames.append(spots)
    return piece


def rest_scenario(
    kind: str,
    carried: bool,
    seconds: float,
    configs: Mapping[str, tuple[PathConfig, bool]],
    seeds: int,
) -> dict:
    """What each selector exports of a ball at rest, and how often it exports something else.

    ``retention`` is over the frames at rest where the ball was detected; ``wrong`` is over all.
    """
    whole(seeds, 1, None, "seeds")
    frame_rate = 29.0
    place = SET_PIECES[kind]
    kept: dict[str, list[float]] = defaultdict(list)
    wrong: dict[str, list[float]] = defaultdict(list)

    def note(name: str, piece: SetPiece, choice: Choice, **rules: Any) -> None:
        out = export_choice(choice, len(piece.frames), frame_rate, **rules)
        waiting = [t for t in piece.rest if t in piece.ball]
        good = sum(t in out and choice[t] is piece.ball[t] for t in waiting)
        kept[name].append(good / len(waiting))
        other = sum(choice[t] is not piece.ball.get(t) for t in out)
        wrong[name].append(other / len(piece.frames))

    for seed in range(seeds):
        piece = set_piece(
            place=place, carried=carried, seconds=seconds, seed=seed, frame_rate=frame_rate
        )
        note("current", piece, most_confident(piece.frames))
        near = [
            tuple(replace(p, x_metres=place[0] + 2.0) for p in people) for people in piece.people
        ]
        for name, people in (
            ("stationary_rule, taker at 5 m", piece.people),
            ("stationary_rule, taker at 2 m", near),
        ):
            choice = most_confident(piece.frames)
            rules = {"people": people, "stationary_seconds": STATIONARY_RULE_SECONDS}
            note(name, piece, choice, **rules)
        seen = [[spot.place for spot in spots] for spots in piece.frames]
        history = sightings(piece.frames, seen, frame_rate)
        for name, (config, causal) in configs.items():
            choice = best_path(piece.frames, history, frame_rate, config, causal=causal)
            note(name, piece, choice)
    return {
        "set_piece": kind,
        "arrival": "placed by hand, not seen" if carried else "rolls to the place",
        "seconds": seconds,
        "retention": {name: sum(v) / len(v) for name, v in kept.items()},
        "wrong": {name: sum(v) / len(v) for name, v in wrong.items()},
    }


def stress(configs: Mapping[str, tuple[PathConfig, bool]], seeds: int) -> list[dict]:
    whole(seeds, 1, None, "seeds")
    cases = itertools.product(SET_PIECES, (False, True), (10, 30))
    with ProcessPoolExecutor(max_workers=2) as pool:
        jobs = [pool.submit(rest_scenario, *case, configs, seeds) for case in cases]
        return [job.result() for job in jobs]


# --- command line ---------------------------------------------------------------------


def percent(value: float | None) -> str:
    return "-" if value is None else f"{100 * value:.1f}"


def format_clips(rows: Sequence[Mapping[str, Any]]) -> str:
    lines = [
        "| Clip | Selector | Hits | Coverage % | Precision % | F1 % | Wrong (on fixed places) "
        "| Lost from current | Still ball: hits / with candidate / frames "
        "| Filled: hits / frames | Possession agreement %: all / held frames | ms |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        lines.append(
            f"| {r['clip']} | {r['selector']} | {r['hits']} | {percent(r['recall'])} "
            f"| {percent(r['precision'])} | {percent(r['f1'])} "
            f"| {r['wrong']} ({r['wrong_on_fixed_places']}) | {r['lost_from_current']} "
            f"| {r['still_hits']} / {r['still_with_candidate']} / {r['still_frames']} "
            f"| {r['filled_hits']} / {r['filled']} "
            f"| {percent(r.get('possession_agreement'))} "
            f"/ {percent(r.get('possession_agreement_held'))} | {r['ms']:.0f} |"
        )
    return "\n".join(lines)


def format_stress(rows: Sequence[Mapping[str, Any]]) -> str:
    names = list(rows[0]["retention"])
    lines = [
        "| Set piece | Arrival | Rest (s) | " + " | ".join(names) + " |",
        "|---|---|---|" + "---|" * len(names),
    ]
    for r in rows:
        values = " | ".join(
            f"{100 * r['retention'][name]:.0f} ({100 * r['wrong'][name]:.0f})" for name in names
        )
        lines.append(f"| {r['set_piece']} | {r['arrival']} | {r['seconds']} | {values} |")
    return "\n".join(lines)


def run_clips(args: argparse.Namespace) -> int:
    clips = [load_clip(*map(Path, paths), args.config) for paths in args.clip]
    if len({clip.name for clip in clips}) != len(clips):
        raise ValueError("The same clip was given twice")
    for clip in clips:
        same, total = matches_export(clip)
        print(f"{clip.name}: the replay of 'current' equals the real export in {same}/{total}")
        for first, last in still_frames(clip.mark_places, clip.frame_rate):
            x, y = clip.mark_places[first]
            print(f"  marked ball at rest: frames {first + 1}-{last + 1}, ({x:.1f}; {y:.1f}) m")
    rows, outputs = compare(clips)
    if args.possession:
        add_possession(clips, rows, outputs)
    print(format_clips(rows))
    if args.output is not None:
        args.output.write_text(json.dumps(rows, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    return 0


def run_stress(args: argparse.Namespace) -> int:
    default = PathConfig()
    rows = stress(
        {
            "path_causal": (default, True),
            "path_whole": (default, False),
            "path_causal, penalty 0.25": (replace(default, static_penalty=0.25), True),
            "path_whole, penalty 0.25": (replace(default, static_penalty=0.25), False),
            "path_causal, no trust in motion": (replace(default, trust_motion=False), True),
        },
        seeds=args.seeds,
    )
    print("SYNTHETIC: % of the detected frames at rest that are exported (% of all frames wrong)")
    print(format_stress(rows))
    if args.output is not None:
        args.output.write_text(json.dumps(rows, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = parser.add_subparsers(dest="command", required=True)
    real = commands.add_parser("clips", help="compare the selectors on marked clips")
    real.add_argument(
        "--clip",
        nargs=3,
        action="append",
        required=True,
        metavar=("MARKS", "DETECTIONS", "RUN"),
        help="marks, detections of measure_ball_detector.py and folder of a run; repeat per clip",
    )
    real.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    real.add_argument("--possession", action="store_true", help="needs Java and Maven")
    real.add_argument("--output", type=Path, help="JSON report")
    real.set_defaults(run=run_clips)
    fake = commands.add_parser("stress", help="synthetic set pieces")
    fake.add_argument("--seeds", type=int, default=3)
    fake.add_argument("--output", type=Path, help="JSON report")
    fake.set_defaults(run=run_stress)
    args = parser.parse_args(argv)
    try:
        return args.run(args)
    except (OSError, ValueError, RuntimeError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
