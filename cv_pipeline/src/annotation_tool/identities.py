"""Identity marks over an existing tracking run, without interface.

A run is a pipeline output folder: ``work/checkpoint_meta.json``, ``work/batches/*.json``
(tracker IDs and positions in metres) and the pixel boxes of the same run, keyed by frame and
tracker ID. The pipeline does not write the boxes; see ``docs/guides/annotation-tool.md``.
"""

import hashlib
import json
import math
import re
from collections import defaultdict
from dataclasses import asdict, dataclass, field, replace
from itertools import pairwise
from pathlib import Path

from .session import Source, atomic_write, integer, write_json

SESSION_KIND = "tatic-identity-session"
STRATA = ("random", "hard", "unspecified")
NOT_A_PERSON = "x"  # same value as in the TA-130 file
PERSON = re.compile(r"P[0-9]{2,6}")
CLASSES = {"player": "player", "goalkeeper": "player", "person": "player", "referee": "referee"}
PAIR_RADIUS_M = 4.0  # TA-130 listed the people this close to the event
MAX_PAIR_IDS = 16  # the TA-130 evaluator names them A to P


def is_digest(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


@dataclass(frozen=True, slots=True)
class Observation:
    class_name: str
    x: float
    y: float
    box: tuple[float, float, float, float]


@dataclass
class Run:
    path: str
    boxes_path: str
    sha256: str
    video_sha256: str
    calibration_sha256: str
    frames: dict[int, dict[int, Observation]]
    cache: dict = field(default_factory=dict)

    def tracks(self, start, end):
        """Frames in which each tracker ID was observed, from ``start`` to ``end``."""
        if (start, end) not in self.cache:
            found = defaultdict(list)
            for frame in range(start, end + 1):
                for track in self.frames.get(frame, ()):
                    found[track].append(frame)
            self.cache[start, end] = dict(found)
        return self.cache[start, end]


def _number(value, where):
    if type(value) not in (int, float) or not abs(value) <= 1e6:
        raise ValueError(f"{where}: número inválido")
    return float(value)


def find_boxes(folder):
    """Boxes stored inside the run folder, or None."""
    for candidate in (Path(folder, "boxes"), Path(folder, "boxes.json")):
        if candidate.exists():
            return candidate
    return None


def _load_boxes(files, read):
    boxes = {}
    for file in files:
        for frame, items in read(file).items():
            for track, box in items.items():
                key = int(frame), int(track)
                if key in boxes:
                    raise ValueError(f"caixa repetida do ID {key[1]} no quadro {key[0]}")
                if not isinstance(box, list) or len(box) < 4:
                    raise ValueError(f"caixa inválida do ID {key[1]} no quadro {key[0]}")
                # Side files may add a fifth value (matched or estimated box).
                x1, y1, x2, y2 = (_number(value, f"caixa no quadro {key[0]}") for value in box[:4])
                if x2 <= x1 or y2 <= y1:
                    raise ValueError(f"caixa vazia do ID {key[1]} no quadro {key[0]}")
                boxes[key] = (x1, y1, x2, y2)
    return boxes


def load_run(folder, boxes_path, frame_count):
    """Read and check a run. Every person position must have the box of the same frame and ID."""
    folder, boxes_path = Path(folder).resolve(), Path(boxes_path).resolve()
    batch_files = sorted(folder.glob("work/batches/batch_*.json"))
    if not batch_files:
        raise ValueError("A pasta não é uma execução do pipeline: falta work/batches.")
    box_files = sorted(boxes_path.glob("*.json")) if boxes_path.is_dir() else [boxes_path]
    if not box_files:
        raise ValueError("A pasta de caixas está vazia.")
    fingerprint = hashlib.sha256()

    def read(file):
        content = file.read_bytes()
        fingerprint.update(hashlib.sha256(content).digest())
        return json.loads(content)

    try:
        meta = read(folder / "work" / "checkpoint_meta.json")
        video, calibration = meta["video_sha256"], meta["calibration_sha256"]
        if not is_digest(video) or not is_digest(calibration):
            raise ValueError("SHA-256 do vídeo ou da calibração inválido")
        boxes = {}
        batches = [read(file) for file in batch_files]
        boxes = _load_boxes(box_files, read)
        frames, seen = {}, set()
        for batch in batches:
            for item in batch["frames"]:
                frame = integer(item["frame_index"], 1, frame_count)
                if frame in seen:
                    raise ValueError(f"quadro {frame} repetido")
                seen.add(frame)
                people = {}
                for track in item["tracks"]:
                    if track["class_name"] == "ball":
                        continue
                    if track["class_name"] not in CLASSES:
                        raise ValueError(f"classe desconhecida no quadro {frame}")
                    identity = integer(track["track_id"], 0, 2**31 - 1)
                    if identity in people:
                        raise ValueError(f"ID {identity} repetido no quadro {frame}")
                    if (frame, identity) not in boxes:
                        raise ValueError(
                            f"o ID {identity} no quadro {frame} não tem caixa; "
                            "as caixas são de outra execução?"
                        )
                    people[identity] = Observation(
                        track["class_name"],
                        _number(track["x_metres"], f"posição no quadro {frame}"),
                        _number(track["y_metres"], f"posição no quadro {frame}"),
                        boxes[frame, identity],
                    )
                # No calibration or no people: nothing is known about the frame.
                if item["calibrated"] is True and people:
                    frames[frame] = people
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError) as error:
        raise ValueError(f"Rastreamento inválido: {error}") from error
    except RecursionError as error:
        raise ValueError("Rastreamento inválido: JSON aninhado demais") from error
    return Run(str(folder), str(boxes_path), fingerprint.hexdigest(), video, calibration, frames)


@dataclass(frozen=True)
class Segment:
    id: int
    start: int
    end: int
    stratum: str = "unspecified"


@dataclass(frozen=True)
class Piece:
    """Stretch of one tracker ID that belongs to one person (None: not marked yet)."""

    segment: Segment
    track: int
    start: int  # first and last frame in which the ID was observed
    end: int
    person: str | None


@dataclass
class IdentitySession:
    source: Source
    current_frame: int = 1
    annotator: str = ""
    stratum_seed: int | None = None
    run_path: str = ""
    boxes_path: str = ""
    run_sha256: str = ""
    segments: list[Segment] = field(default_factory=list)
    # (segment id, tracker ID) -> ((first frame, person), ...). A missing key is unmarked.
    marks: dict[tuple[int, int], tuple[tuple[int, str | None], ...]] = field(default_factory=dict)
    run: Run | None = field(default=None, compare=False, repr=False)

    def snapshot(self):
        return replace(self, segments=self.segments.copy(), marks=self.marks.copy())

    def attach(self, run):
        if run.video_sha256 != self.source.sha256:
            raise ValueError("O rastreamento foi feito em outro vídeo.")
        if self.run_sha256 and self.run_sha256 != run.sha256:
            raise ValueError("O rastreamento é diferente do registrado na sessão.")
        checked = replace(self, segments=[], marks={}, run=run)
        for segment in self.segments:
            checked.add_segment(segment.start, segment.end, segment.stratum, segment.id)
        for (segment_id, track), cuts in self.marks.items():
            segment = next((item for item in self.segments if item.id == segment_id), None)
            if segment is None or track not in run.tracks(segment.start, segment.end):
                raise ValueError(f"Sessão inválida: marcação do ID {track} fora dos trechos")
            starts = [start for start, _ in cuts]
            if (
                not starts
                or starts[0] != segment.start
                or starts[-1] > segment.end
                or any(after <= before for before, after in pairwise(starts))
            ):
                raise ValueError(f"Sessão inválida: divisões do ID {track}")
            checked.marks[segment_id, track] = cuts
        for segment in checked.segments:
            checked.check_people(segment)
        self.run = run
        self.run_path, self.boxes_path, self.run_sha256 = run.path, run.boxes_path, run.sha256

    # Segments

    def segment_at(self, frame):
        return next((item for item in self.segments if item.start <= frame <= item.end), None)

    def add_segment(self, start, end, stratum="unspecified", segment_id=None):
        integer(start, 1, self.source.frame_count)
        integer(end, 1, self.source.frame_count)
        if end < start:
            raise ValueError("O fim do trecho vem antes do início.")
        if stratum not in STRATA:
            raise ValueError("Estrato inválido.")
        for other in self.segments:
            if start <= other.end and other.start <= end:
                raise ValueError(f"O trecho cruza outro, de {other.start} a {other.end}.")
        empty = next((f for f in range(start, end + 1) if f not in self.run.frames), None)
        if empty is not None:
            raise ValueError(
                f"O quadro {empty} não tem calibração ou pessoas no rastreamento. "
                "Escolha um trecho sem ele."
            )
        if segment_id is None:
            segment_id = max((item.id for item in self.segments), default=0) + 1
        if any(item.id == segment_id for item in self.segments):
            raise ValueError("Identificador de trecho duplicado.")
        segment = Segment(segment_id, start, end, stratum)
        self.segments = sorted([*self.segments, segment], key=lambda item: item.start)
        return segment

    def remove_segment(self, segment):
        self.segments = [item for item in self.segments if item != segment]
        self.marks = {key: cuts for key, cuts in self.marks.items() if key[0] != segment.id}

    # Pieces

    def cuts(self, segment, track):
        return self.marks.get((segment.id, track), ((segment.start, None),))

    def pieces(self, segment):
        found = []
        for track, frames in self.run.tracks(segment.start, segment.end).items():
            cuts = self.cuts(segment, track)
            ends = [start - 1 for start, _ in cuts[1:]] + [segment.end]
            for (start, person), end in zip(cuts, ends, strict=True):
                inside = [frame for frame in frames if start <= frame <= end]
                if inside:
                    found.append(Piece(segment, track, inside[0], inside[-1], person))
        return sorted(found, key=lambda piece: (piece.start, piece.track))

    def person_at(self, segment, frame, track):
        return next(p for start, p in reversed(self.cuts(segment, track)) if start <= frame)

    def people_at(self, segment, frame):
        """Tracker ID -> person, for the IDs marked as a person in this frame."""
        people = {}
        for track in self.run.frames[frame]:
            person = self.person_at(segment, frame, track)
            if person not in (None, NOT_A_PERSON):
                people[track] = person
        return people

    def check_people(self, segment):
        """A person is in one place: two IDs in the same frame cannot be the same person."""
        for frame in range(segment.start, segment.end + 1):
            owners = {}
            for track, person in self.people_at(segment, frame).items():
                if person in owners:
                    raise ValueError(
                        f"{person} já está no ID {owners[person]} no quadro {frame}, junto do "
                        f"ID {track}. Separe o ID onde a pessoa muda ou marque a caixa repetida "
                        "como não pessoa."
                    )
                owners[person] = track

    def _target(self, frame, track):
        segment = self.segment_at(frame)
        if segment is None:
            raise ValueError("O quadro está fora dos trechos.")
        if track not in self.run.frames[frame]:
            raise ValueError(f"O ID {track} não aparece neste quadro.")
        cuts = self.cuts(segment, track)
        index = max(i for i, (start, _) in enumerate(cuts) if start <= frame)
        return segment, cuts, index

    def _replace_cuts(self, segment, track, cuts):
        updated = replace(self, marks={**self.marks, (segment.id, track): cuts})
        updated.check_people(segment)
        self.marks = updated.marks

    def assign(self, frame, track, person):
        """Say who the ID is, in the piece around ``frame``. None removes the mark."""
        if person not in (None, NOT_A_PERSON) and not PERSON.fullmatch(person):
            raise ValueError("Pessoa inválida.")
        segment, cuts, index = self._target(frame, track)
        current = cuts[index][1]
        if None not in (current, person) and current != person:
            raise ValueError(f"O ID {track} já está marcado. Use Delete antes de trocar.")
        changed = (cuts[index][0], person)
        self._replace_cuts(segment, track, (*cuts[:index], changed, *cuts[index + 1 :]))

    def split(self, frame, track):
        """From ``frame`` on, the ID follows someone else, still to be marked."""
        segment, cuts, index = self._target(frame, track)
        start, _ = cuts[index]
        frames = self.run.tracks(segment.start, segment.end)[track]
        if not any(start <= other < frame for other in frames):
            raise ValueError("Vá ao primeiro quadro em que o ID já está na outra pessoa.")
        cut = (frame, None)
        self._replace_cuts(segment, track, (*cuts[: index + 1], cut, *cuts[index + 1 :]))

    def join(self, frame, track):
        """Undo the split that starts the piece around ``frame``."""
        segment, cuts, index = self._target(frame, track)
        if index == 0:
            raise ValueError("Este pedaço do ID não começa em uma separação.")
        self._replace_cuts(segment, track, (*cuts[:index], *cuts[index + 1 :]))

    def new_person(self):
        used = [
            int(person[1:])
            for cuts in self.marks.values()
            for _, person in cuts
            if person not in (None, NOT_A_PERSON)
        ]
        return f"P{max(used, default=0) + 1:02d}"

    def pending(self, segment):
        return [piece for piece in self.pieces(segment) if piece.person is None]

    def next_pending(self, frame, track=None):
        """Frame and ID of the next unmarked piece. Pieces seen in ``frame`` come first."""
        targets = []
        for segment in self.segments:
            for piece in self.pending(segment):
                here = piece.start <= frame <= piece.end and piece.track in self.run.frames[frame]
                targets.append((frame if here else piece.start, piece.track))
        after = [target for target in targets if target > (frame, -1 if track is None else track)]
        return min(after or targets, default=None)

    # Persistence

    def save(self, path):
        write_json(
            path,
            {
                "kind": SESSION_KIND,
                "version": 1,
                "source": asdict(self.source),
                "current_frame": self.current_frame,
                "annotator": self.annotator,
                "stratum_seed": self.stratum_seed,
                "tracking": {
                    "path": self.run_path,
                    "boxes_path": self.boxes_path,
                    "sha256": self.run_sha256,
                },
                "segments": [asdict(segment) for segment in self.segments],
                "marks": [
                    {
                        "segment": segment,
                        "track_id": track,
                        "pieces": [{"start": start, "person": person} for start, person in cuts],
                    }
                    for (segment, track), cuts in self.marks.items()
                ],
            },
        )

    @classmethod
    def load(cls, path):
        """Read a session. ``attach`` completes the checks that need the run."""
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            if data["kind"] != SESSION_KIND:
                raise ValueError("o arquivo é de outro modo")
            integer(data["version"], 1, 1)
            session = cls(Source(**data["source"]))
            session.current_frame = integer(data["current_frame"], 1, session.source.frame_count)
            session.annotator = data["annotator"]
            session.stratum_seed = data["stratum_seed"]
            tracking = data["tracking"]
            session.run_path, session.boxes_path = tracking["path"], tracking["boxes_path"]
            session.run_sha256 = tracking["sha256"]
            texts = (session.annotator, session.run_path, session.boxes_path)
            if not all(isinstance(text, str) for text in texts):
                raise ValueError("texto inválido")
            if not is_digest(session.run_sha256):
                raise ValueError("SHA-256 do rastreamento inválido")
            if session.stratum_seed is not None:
                integer(session.stratum_seed, 0, 2**63 - 1)
            for item in data["segments"]:
                segment = Segment(**item)
                integer(segment.id, 1, 2**31 - 1)
                session.segments.append(segment)
            for item in data["marks"]:
                key = (integer(item["segment"], 1, 2**31 - 1), integer(item["track_id"], 0, 2**31))
                if key in session.marks:
                    raise ValueError(f"marcação repetida do ID {key[1]}")
                cuts = []
                for piece in item["pieces"]:
                    person = piece["person"]
                    if person not in (None, NOT_A_PERSON) and not PERSON.fullmatch(person):
                        raise ValueError(f"pessoa inválida no ID {key[1]}")
                    start = integer(piece["start"], 1, session.source.frame_count)
                    cuts.append((start, person))
                session.marks[key] = tuple(cuts)
        except (AttributeError, KeyError, TypeError, ValueError, RecursionError) as error:
            raise ValueError(f"Sessão inválida: {error}") from error
        return session


# Exports


def complete_segments(session):
    return [segment for segment in session.segments if not session.pending(segment)]


def _paths(session, segment):
    """Person -> [(frame, tracker ID)], in frame order."""
    paths = defaultdict(list)
    for frame in range(segment.start, segment.end + 1):
        for track, person in session.people_at(segment, frame).items():
            paths[person].append((frame, track))
    return paths


def ground_truth(session, fps):
    """The document read by ``identity_metrics.py``, with the finished segments only.

    It holds only what the tracker observed. A person the tracker lost for some frames is left
    out of them and listed in ``untracked_gaps``: no position is made up.
    """
    segments = []
    for segment in complete_segments(session):
        frames = []
        for frame in range(segment.start, segment.end + 1):
            entities = []
            for track, person in session.people_at(segment, frame).items():
                seen = session.run.frames[frame][track]
                entities.append(
                    {
                        "gt_id": person,
                        "x": seen.x,
                        "y": seen.y,
                        "box": list(seen.box),
                        "state": "visible",
                    }
                )
            entities.sort(key=lambda entity: entity["gt_id"])
            frames.append({"frame_id": frame, "entities": entities})
        gaps = [
            {"gt_id": person, "start_frame": before + 1, "end_frame": after - 1}
            for person, path in sorted(_paths(session, segment).items())
            for (before, _), (after, _) in pairwise(path)
            if after - before > 1
        ]
        segments.append(
            {
                "segment_id": f"{Path(session.source.path).stem}-{segment.id}",
                "start_frame": segment.start,
                "end_frame": segment.end,
                "stratum": segment.stratum,
                "untracked_gaps": gaps,
                "frames": frames,
            }
        )
    if not segments:
        raise ValueError("Nenhum trecho está completo.")
    return {
        "format": "tatic-identity-gt",
        "version": 1,
        "clip": {
            "video_name": Path(session.source.path).name,
            "video_sha256": session.source.sha256,
            "frame_rate": fps,
            "frame_count": session.source.frame_count,
            "calibration_file": "camera_calibration.json",
            "calibration_sha256": session.run.calibration_sha256,
            "position_transform": "per-frame homography of camera_calibration.json",
            "position_anchor": "foot point (bottom centre of the box)",
            "frame_mapping": "frame_id = zero-based video frame index + 1",
            "classes": {
                kind: [name for name, target in CLASSES.items() if target == kind]
                for kind in ("player", "referee")
            },
            "interpolation": "none",
            "coverage": "people observed by the tracker; see untracked_gaps",
            "tracking_sha256": session.run_sha256,
            "annotator": session.annotator or None,
            "tool": "TaticAnalytics annotation tool, identity mode 1",
            "stratum_seed": session.stratum_seed,
        },
        "segments": segments,
    }


def _question(session, before, after, track_before, track_after, same_person):
    people = session.run.frames[before]
    centre = people[track_before]

    def distance(track):
        return math.hypot(people[track].x - centre.x, people[track].y - centre.y)

    involved = {track_before, track_after} & people.keys()
    near = [track for track in people if track in involved or distance(track) <= PAIR_RADIUS_M]
    near.sort(key=lambda track: (track not in involved, distance(track), track))
    ids = near[:MAX_PAIR_IDS]
    answer = chr(ord("A") + ids.index(track_before)) if same_person else "outro"
    return {
        "choques": [],
        "antes": before,
        "depois": after,
        "ids_antes": ids,
        "ids_depois": [track_after],
        "respostas": {"0": answer},
    }


def ta130_pairs(session):
    """The finished segments in the TA-130 file: ``pedacos`` (pieces) and ``perguntas`` (pairs).

    There is one pair for each time a person changes ID or comes back after a loss, and one
    answered ``outro`` when an ID moves to somebody not seen before in the segment.
    """
    pieces, pairs = [], []
    for segment in complete_segments(session):
        found = session.pieces(segment)
        pieces += [
            {"id": piece.track, "f0": piece.start, "f1": piece.end, "pessoa": piece.person}
            for piece in found
        ]
        paths = _paths(session, segment)
        for path in paths.values():
            for (before, track_before), (after, track_after) in pairwise(path):
                if track_before != track_after or after - before > 1:
                    pairs.append(_question(session, before, after, track_before, track_after, True))
        by_track = defaultdict(list)
        for piece in found:
            by_track[piece.track].append(piece)
        for track, stretch in by_track.items():
            for old, new in pairwise(stretch):
                if (
                    NOT_A_PERSON not in (old.person, new.person)
                    and old.person != new.person
                    and paths[new.person][0] == (new.start, track)
                ):
                    pairs.append(_question(session, old.end, new.start, track, track, False))
    pairs.sort(key=lambda pair: (pair["antes"], pair["depois"], pair["ids_depois"]))
    return {
        "pedacos": pieces,
        "perguntas": [{"n": number, **pair} for number, pair in enumerate(pairs, 1)],
    }


def export_identities(session, fps, gt_path, pairs_path):
    for path, document in (
        (gt_path, ground_truth(session, fps)),
        (pairs_path, ta130_pairs(session)),
    ):
        atomic_write(
            path,
            lambda stream, data=document: json.dump(
                data, stream, ensure_ascii=False, allow_nan=False
            ),
        )
