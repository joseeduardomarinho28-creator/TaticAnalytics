"""Identity marks over an existing tracking run, without interface.

A run is a pipeline output folder: ``work/checkpoint_meta.json``, ``work/batches/*.json``
(tracker IDs and positions in metres), the pixel boxes of the same run, keyed by frame and
tracker ID, and the calibration that links both. The pipeline does not write the boxes; see
``docs/guides/annotation-tool.md``.
"""

import ctypes
import hashlib
import json
import math
import os
import re
import shutil
import stat
import sys
import tempfile
from collections import defaultdict
from dataclasses import asdict, dataclass, field, replace
from itertools import islice, pairwise
from pathlib import Path

import numpy as np

from .lock import FileLock
from .session import Source, integer, write_json

SESSION_KIND = "tatic-identity-session"
INDEPENDENT_KIND = "tatic-independent-session"
CONDITIONED, INDEPENDENT = "conditioned", "independent"  # as in identity_metrics.py
SESSION_SUFFIXES = (".identidades.json", ".independente.json", ".marcacao.json")
STRATA = ("random", "hard", "unspecified")
NOT_A_PERSON = "x"  # same value as in the TA-130 file
PERSON = re.compile(r"P[0-9]{2,6}")
CLASSES = {"player": "player", "goalkeeper": "player", "person": "player", "referee": "referee"}
PAIR_RADIUS_M = 4.0  # TA-130 listed the people this close to the event
MAX_PAIR_IDS = 16  # the TA-130 evaluator names them A to P
PROTOCOL_CELL, PROTOCOL_WINDOW = 150, 120  # frames; docs/guides/identity-evaluation.md, part 4

# Limits for untrusted files. The largest checked run has 36 files, 22 MB, 40,430 boxes, and
# 162,330 elements in one file.
MAX_FILE_BYTES = 32 * 2**20
MAX_TOTAL_BYTES = 256 * 2**20
MAX_FILES = 2_000
MAX_ELEMENTS = 2_000_000
MAX_BOXES = 500_000
MAX_TRACKS = 200  # in one frame
MAX_SEGMENTS = 1_000
MAX_TRACK_ID = 2**31 - 1
LOCAL_DRIVES = (2, 3, 5, 6)  # GetDriveType: removable, fixed, CD, RAM disk
# In the two checked runs (67,277 boxes) the largest error is 1.09 m, for people clamped to the
# pitch border, and exchanging two people never fits better.
MAX_FOOT_ERROR_M = 1.5
MAX_SWAP_GAIN_M = 0.05

# What a conditioned evaluation leaves out, fixed in the exported file before any candidate runs.
# The meaning is in identity_metrics.py, which refuses other values.
UNMATCHED_PREDICTIONS = {
    "rule": "ignore-unmatched-1",
    "max_distance_m": 5.0,
    "id_similarity": 0.5,
    "entity_types": ["player", "referee"],
}
POSITION_ANCHOR = "foot point (bottom centre of the box)"
BAD_FRAME = {
    "calibration": "não tem calibração",
    "people": "não tem pessoas no rastreamento",
}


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
    calibration_path: str
    sha256: str
    video_sha256: str
    calibration_sha256: str
    frames: dict[int, dict[int, Observation]]
    uncalibrated: frozenset[int] = frozenset()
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


# Reading files that may come from someone else


def _has_link(path, base=None):
    """Whether ``path``, or a folder above it up to ``base``, is a symbolic link or junction.

    It looks from the top down and stops at the first link, so no link is followed.
    """
    parts = [path, *path.parents]
    if base is not None:
        parts = parts[: parts.index(base)]
    return any(part.is_symlink() or part.is_junction() for part in reversed(parts))


def is_local(path):
    """Whether a path written in a session may be opened without the user choosing it.

    Only a plain path on a drive of this computer. The checks do not contact a server.
    """
    if not path or "\0" in path:
        return False
    path = Path(path)
    if not path.is_absolute() or str(path).startswith(("\\\\", "//")):
        return False
    if sys.platform == "win32":
        kind = ctypes.windll.kernel32.GetDriveTypeW(f"{path.drive}\\")
        if kind not in LOCAL_DRIVES:  # such as a mapped network drive
            return False
    return not _has_link(path)


def _read(path):
    if not stat.S_ISREG(path.stat().st_mode):
        raise ValueError(f"{path.name} não é um arquivo comum")
    with path.open("rb") as stream:
        content = stream.read(MAX_FILE_BYTES + 1)
    if len(content) > MAX_FILE_BYTES:
        raise ValueError(f"{path.name} passa de {MAX_FILE_BYTES // 2**20} MB")
    return content


def _unique_keys(pairs):
    found = dict(pairs)
    if len(found) != len(pairs):
        raise ValueError("chave repetida no JSON")
    return found


def _parse(content, name):
    # Every JSON value follows one of these, so this bounds the memory before parsing.
    if sum(map(content.count, (b",", b"[", b"{"))) > MAX_ELEMENTS:
        raise ValueError(f"{name} tem elementos demais")
    return json.loads(content, object_pairs_hook=_unique_keys)


def _json_files(root, pattern, folder="."):
    folder = root / folder
    if _has_link(folder, root):
        raise ValueError(f"{folder.name} é um link; use a pasta original")
    files = sorted(islice(folder.glob(pattern), MAX_FILES + 1))
    if len(files) > MAX_FILES:
        raise ValueError(f"{folder.name} tem mais de {MAX_FILES} arquivos")
    for file in files:
        if _has_link(file, root):
            raise ValueError(f"{file.name} é um link; use o arquivo original")
    return files


def _find(folder, *names):
    """First of the names inside the folder. A link is not used: the user must choose it."""
    folder = Path(folder).resolve()
    for path in (folder / name for name in names):
        if not _has_link(path, folder) and path.exists():
            return path
    return None


def find_boxes(folder):
    """Boxes stored inside the run folder, or None."""
    return _find(folder, "boxes", "boxes.json")


def find_calibration(folder):
    """Calibration stored inside the run folder, or None."""
    return _find(folder, "work/camera_motion/camera_calibration.json")


def _index(text, low, high):
    value = int(text)
    if str(value) != text:  # "01" and "1" would be the same key
        raise ValueError(f"número inválido: {text[:20]!r}")
    return integer(value, low, high)


def _load_boxes(documents, frame_count):
    boxes = {}
    for document in documents:
        for frame, items in document.items():
            frame = _index(frame, 1, frame_count)
            for track, box in items.items():
                key = frame, _index(track, 0, MAX_TRACK_ID)
                if key in boxes:
                    raise ValueError(f"caixa repetida do ID {key[1]} no quadro {frame}")
                # Side files may add a fifth value (matched or estimated box).
                if not isinstance(box, list) or len(box) not in (4, 5):
                    raise ValueError(f"caixa inválida do ID {key[1]} no quadro {frame}")
                x1, y1, x2, y2 = (_number(value, f"caixa no quadro {frame}") for value in box[:4])
                if x2 <= x1 or y2 <= y1:
                    raise ValueError(f"caixa vazia do ID {key[1]} no quadro {frame}")
                boxes[key] = (x1, y1, x2, y2)
                if len(boxes) > MAX_BOXES:
                    raise ValueError(f"há mais de {MAX_BOXES} caixas")
    return boxes


def _load_people(item, frame, boxes):
    if not isinstance(item["calibrated"], bool):
        raise ValueError(f"'calibrated' inválido no quadro {frame}")
    if not isinstance(item["tracks"], list) or len(item["tracks"]) > MAX_TRACKS:
        raise ValueError(f"lista de IDs inválida no quadro {frame}")
    people = {}
    for track in item["tracks"]:
        if track["class_name"] == "ball":
            continue
        if track["class_name"] not in CLASSES:
            raise ValueError(f"classe desconhecida no quadro {frame}")
        identity = integer(track["track_id"], 0, MAX_TRACK_ID)
        if identity in people:
            raise ValueError(f"ID {identity} repetido no quadro {frame}")
        if (frame, identity) not in boxes:
            raise ValueError(
                f"o ID {identity} no quadro {frame} não tem caixa; as caixas são de outra execução?"
            )
        people[identity] = Observation(
            track["class_name"],
            _number(track["x_metres"], f"posição no quadro {frame}"),
            _number(track["y_metres"], f"posição no quadro {frame}"),
            boxes[frame, identity],
        )
    return people if item["calibrated"] else {}


def _check_alignment(frames, calibration):
    """Geometric consistency test: an equal ID number alone does not tie a box to a position.

    It does not prove who the person is, and boxes of another run that fit as well would pass.
    The foot of the box, through the calibration of the run, must land on the saved position,
    and no two people of a frame may fit better with their boxes exchanged.
    """
    for frame, people in frames.items():
        feet = calibration.entities_to_metre(frame, [seen.box for seen in people.values()])
        if len(feet) != len(people):
            raise ValueError(f"a calibração não tem o quadro {frame}, que o rastreamento usa")
        saved = np.array([(seen.x, seen.y) for seen in people.values()])
        away = np.linalg.norm(np.array(feet)[:, None] - saved[None], axis=2)
        own = np.diag(away)
        exchanged = own[:, None] + own[None] - away - away.T > MAX_SWAP_GAIN_M
        wrong = ~(own <= MAX_FOOT_ERROR_M) | exchanged.any(axis=1)
        if wrong.any():
            raise ValueError(
                f"a caixa do ID {list(people)[int(wrong.argmax())]} no quadro {frame} não "
                "corresponde à posição dele; as caixas são de outra execução?"
            )


def use_pipeline_modules():
    """The pipeline modules import each other by name. They are loaded only when needed."""
    source = str(Path(__file__).resolve().parents[1])
    if source not in sys.path:
        sys.path.append(source)


def read_calibration(path, video_sha256):
    """Camera calibration of a video, checked, and its SHA-256."""
    use_pipeline_modules()
    from camera_motion import load_camera_calibration

    content = _read(path)
    if _parse(content, path.name).get("video_sha256") != video_sha256:
        raise ValueError(f"{path.name} é de outro vídeo")
    return load_camera_calibration(path, content=content), hashlib.sha256(content).hexdigest()


def load_run(folder, boxes_path, frame_count, calibration_path=None, expected=""):
    """Read and check a run. Every person position must have a box that fits it.

    ``expected`` is the SHA-256 a session recorded: another content is refused before it is
    parsed.
    """
    folder, boxes_path = Path(folder).resolve(), Path(boxes_path).resolve()
    calibration_path = calibration_path or find_calibration(folder)
    if calibration_path is None:
        raise ValueError(
            "Falta a calibração desta execução (camera_calibration.json). "
            "Sem ela não dá para conferir se as caixas combinam com as posições."
        )
    calibration_path = Path(calibration_path).resolve()
    try:
        batch_files = _json_files(folder, "batch_*.json", "work/batches")
        if not batch_files:
            raise ValueError("a pasta não é uma execução do pipeline: falta work/batches")
        box_files = _json_files(boxes_path, "*.json") if boxes_path.is_dir() else [boxes_path]
        if not box_files:
            raise ValueError("a pasta de caixas está vazia")
        meta_files = _json_files(folder, "checkpoint_meta.json", "work")
        if not meta_files:
            raise ValueError("falta work/checkpoint_meta.json")
        # First only the bytes: nothing is parsed before the fingerprint is known.
        fingerprint, digests, total = hashlib.sha256(), {}, 0
        for file in (*meta_files, *batch_files, *box_files):
            content = _read(file)
            total += len(content)
            if total > MAX_TOTAL_BYTES:
                raise ValueError(f"os arquivos passam de {MAX_TOTAL_BYTES // 2**20} MB")
            digests[file] = hashlib.sha256(content).digest()
            fingerprint.update(digests[file])
        if expected and fingerprint.hexdigest() != expected:
            raise ValueError("o conteúdo é diferente do registrado na sessão")

        def read(file):
            content = _read(file)
            if hashlib.sha256(content).digest() != digests[file]:
                raise ValueError(f"{file.name} mudou durante a leitura")
            return _parse(content, file.name)

        meta = read(meta_files[0])
        video, calibration = meta["video_sha256"], meta["calibration_sha256"]
        if not is_digest(video) or not is_digest(calibration):
            raise ValueError("SHA-256 do vídeo ou da calibração inválido")
        cameras, digest = read_calibration(calibration_path, video)
        if digest != calibration:
            raise ValueError(f"{calibration_path.name} não é a calibração usada nesta execução")
        boxes = _load_boxes(map(read, box_files), frame_count)
        frames, seen, uncalibrated = {}, set(), set()
        for file in batch_files:  # one at a time in memory
            batch = read(file)
            if not isinstance(batch["frames"], list):
                raise ValueError(f"{file.name} não tem uma lista de quadros")
            for item in batch["frames"]:
                frame = integer(item["frame_index"], 1, frame_count)
                if frame in seen:
                    raise ValueError(f"quadro {frame} repetido")
                seen.add(frame)
                # No calibration or no people: nothing is known about the frame.
                if people := _load_people(item, frame, boxes):
                    frames[frame] = people
                elif not item["calibrated"]:
                    uncalibrated.add(frame)
        _check_alignment(frames, cameras)
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError) as error:
        raise ValueError(f"Rastreamento inválido: {error}") from error
    except RecursionError as error:
        raise ValueError("Rastreamento inválido: JSON aninhado demais") from error
    return Run(
        str(folder),
        str(boxes_path),
        str(calibration_path),
        fingerprint.hexdigest(),
        video,
        calibration,
        frames,
        frozenset(uncalibrated),
    )


@dataclass(frozen=True)
class Segment:
    id: int
    start: int
    end: int
    stratum: str = "unspecified"


@dataclass(frozen=True)
class ExcludedWindow:
    """A window of the protocol that cannot be marked. It is reported, never replaced."""

    start: int
    end: int
    stratum: str
    first_bad_frame: int
    reason: str


def check_mode(data, kind, mode, found):
    """Refuse the session of another window: the two options are never converted."""
    names = {
        SESSION_KIND: "avaliação condicionada ao rastreamento (identity_app)",
        INDEPENDENT_KIND: "marcação independente (independent_app)",
    }
    if data["kind"] != kind:
        other = names.get(data["kind"]) if isinstance(data["kind"], str) else None
        raise ValueError(
            f"o arquivo é de {other}. Uma opção não pode ser convertida na outra"
            if other
            else "o arquivo é de outro modo"
        )
    if found != mode:
        raise ValueError("o modo registrado não corresponde ao tipo da sessão")
    integer(data["version"], 1, 1)


class SegmentSession:
    """What both kinds of identity session share: segments and excluded windows.

    A subclass has ``source``, ``current_frame``, ``annotator``, ``stratum_seed``, ``segments``,
    ``excluded``, and ``first_bad``: the first frame that cannot be marked and the reason, or None.
    """

    def segment_at(self, frame):
        return next((item for item in self.segments if item.start <= frame <= item.end), None)

    def excluded_at(self, frame):
        return next((item for item in self.excluded if item.start <= frame <= item.end), None)

    def _check_window(self, start, end, stratum):
        integer(start, 1, self.source.frame_count)
        integer(end, 1, self.source.frame_count)
        if end < start:
            raise ValueError("O fim do trecho vem antes do início.")
        if stratum not in STRATA:
            raise ValueError("Estrato inválido.")
        if len(self.segments) + len(self.excluded) >= MAX_SEGMENTS:
            raise ValueError(f"A sessão já tem {MAX_SEGMENTS} trechos, o máximo permitido.")
        for other in self.segments:
            if start <= other.end and other.start <= end:
                raise ValueError(f"O trecho cruza outro, de {other.start} a {other.end}.")
        for other in self.excluded:
            if start <= other.end and other.start <= end:
                raise ValueError(
                    f"O trecho cruza a janela excluída de {other.start} a {other.end}. "
                    "Uma janela excluída não pode ser encurtada nem trocada."
                )

    def add_segment(self, start, end, stratum="unspecified", segment_id=None):
        self._check_window(start, end, stratum)
        if bad := self.first_bad(start, end):
            raise ValueError(
                f"O quadro {bad[0]} {BAD_FRAME[bad[1]]}. Escolha um trecho sem ele. Se for uma "
                "janela do protocolo, não encurte nem troque: registre-a como excluída."
            )
        if segment_id is None:
            segment_id = max((item.id for item in self.segments), default=0) + 1
        if any(item.id == segment_id for item in self.segments):
            raise ValueError("Identificador de trecho duplicado.")
        segment = Segment(segment_id, start, end, stratum)
        self.segments = sorted([*self.segments, segment], key=lambda item: item.start)
        return segment

    def exclude_window(self, start, end, stratum):
        """Record a drawn window that cannot be marked, with the first frame that prevents it."""
        self._check_window(start, end, stratum)
        if stratum == "unspecified" or not self.follows_protocol(start, end):
            raise ValueError("Só uma janela do protocolo, com estrato, é registrada como excluída.")
        bad = self.first_bad(start, end)
        if bad is None:
            raise ValueError("Esta janela pode ser marcada; não há motivo para excluí-la.")
        self.excluded = sorted(
            [*self.excluded, ExcludedWindow(start, end, stratum, *bad)],
            key=lambda item: item.start,
        )

    @staticmethod
    def follows_protocol(start, end):
        """Whether the frames are a window of the evaluation protocol."""
        return start % PROTOCOL_CELL == 1 and end - start + 1 == PROTOCOL_WINDOW

    def remove_segment(self, segment):
        self.segments = [item for item in self.segments if item != segment]

    def remove_exclusion(self, window):
        self.excluded = [item for item in self.excluded if item != window]

    def restore_windows(self, segments, excluded):
        """Add the windows of a file again, one at a time, so each one passes every check."""
        for segment in segments:
            self.add_segment(segment.start, segment.end, segment.stratum, segment.id)
        for window in excluded:
            self.exclude_window(window.start, window.end, window.stratum)
        if self.excluded != sorted(excluded, key=lambda item: item.start):
            raise ValueError("Sessão inválida: o motivo de uma janela excluída não confere.")

    # Persistence

    def common_fields(self):
        return {
            "source": asdict(self.source),
            "current_frame": self.current_frame,
            "annotator": self.annotator,
            "stratum_seed": self.stratum_seed,
            "segments": [asdict(segment) for segment in self.segments],
            "excluded_windows": [asdict(window) for window in self.excluded],
        }

    def read_common(self, data):
        self.current_frame = integer(data["current_frame"], 1, self.source.frame_count)
        self.annotator = data["annotator"]
        self.stratum_seed = data["stratum_seed"]
        if not isinstance(self.annotator, str):
            raise ValueError("texto inválido")
        if self.stratum_seed is not None:
            integer(self.stratum_seed, 0, 2**63 - 1)
        excluded = data.get("excluded_windows", [])  # missing in the first sessions
        if len(data["segments"]) + len(excluded) > MAX_SEGMENTS:
            raise ValueError("trechos demais")
        self.segments = [Segment(**item) for item in data["segments"]]
        for segment in self.segments:
            integer(segment.id, 1, 2**31 - 1)
        self.excluded = [ExcludedWindow(**item) for item in excluded]
        for window in self.excluded:
            for frame in (window.start, window.end, window.first_bad_frame):
                integer(frame, 1, self.source.frame_count)


@dataclass(frozen=True)
class Piece:
    """Stretch of one tracker ID that belongs to one person (None: not marked yet)."""

    segment: Segment
    track: int
    start: int  # first and last frame in which the ID was observed
    end: int
    person: str | None


@dataclass
class IdentitySession(SegmentSession):
    """Conditioned option: marks over what one tracker observed."""

    source: Source
    current_frame: int = 1
    annotator: str = ""
    stratum_seed: int | None = None
    run_path: str = ""
    boxes_path: str = ""
    calibration_path: str = ""
    run_sha256: str = ""
    segments: list[Segment] = field(default_factory=list)
    excluded: list[ExcludedWindow] = field(default_factory=list)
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
        checked = replace(self, segments=[], excluded=[], marks={}, run=run)
        checked.restore_windows(self.segments, self.excluded)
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
        self.calibration_path = run.calibration_path

    def inputs(self):
        """Files that an export must not replace."""
        run = self.run
        return [run.path, run.boxes_path, run.calibration_path, self.source.path]

    def first_bad(self, start, end):
        for frame in range(start, end + 1):
            if frame not in self.run.frames:
                calibrated = frame not in self.run.uncalibrated
                return frame, "people" if calibrated else "calibration"
        return None

    def remove_segment(self, segment):
        super().remove_segment(segment)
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

    def join_loses(self, frame, track):
        """Mark that undoing the split before ``frame`` would discard, or None."""
        _, cuts, index = self._target(frame, track)
        if index == 0:
            raise ValueError("Este pedaço do ID não começa em uma separação.")
        return cuts[index][1] if cuts[index][1] != cuts[index - 1][1] else None

    def join(self, frame, track, *, discard=False):
        """Undo the split that starts the piece around ``frame``. The part before it prevails."""
        lost = self.join_loses(frame, track)
        if lost is not None and not discard:
            raise ValueError(f"Juntar apagaria a marcação {lost} do ID {track}.")
        segment, cuts, index = self._target(frame, track)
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
                "mode": CONDITIONED,
                **self.common_fields(),
                "tracking": {
                    "path": self.run_path,
                    "boxes_path": self.boxes_path,
                    "calibration_path": self.calibration_path,
                    "sha256": self.run_sha256,
                },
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
            data = _parse(_read(Path(path)), Path(path).name)
            # The first sessions have no mode: they were always marked over a tracking.
            check_mode(data, SESSION_KIND, CONDITIONED, data.get("mode", CONDITIONED))
            session = cls(Source(**data["source"]))
            session.read_common(data)
            tracking = data["tracking"]
            session.run_path, session.boxes_path = tracking["path"], tracking["boxes_path"]
            session.calibration_path = tracking["calibration_path"]
            session.run_sha256 = tracking["sha256"]
            texts = session.run_path, session.boxes_path, session.calibration_path
            if not all(isinstance(text, str) for text in texts):
                raise ValueError("texto inválido")
            if not is_digest(session.run_sha256):
                raise ValueError("SHA-256 do rastreamento inválido")
            for item in data["marks"]:
                key = (
                    integer(item["segment"], 1, 2**31 - 1),
                    integer(item["track_id"], 0, MAX_TRACK_ID),
                )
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


def identity_document(session, fps, segments, complete, calibration_sha256, evaluation, clip):
    """The parts of the ground truth file that do not depend on how the marks were made.

    Segments left out because they are not finished are declared with the excluded windows.
    """
    if not segments:
        raise ValueError("Nenhum trecho está completo.")
    excluded = [
        {
            "start_frame": item.start,
            "end_frame": item.end,
            "stratum": item.stratum,
            "reason": getattr(item, "reason", "unfinished"),
            "first_bad_frame": getattr(item, "first_bad_frame", None),
        }
        for item in (*session.excluded, *(s for s in session.segments if s not in complete))
    ]
    return {
        "format": "tatic-identity-gt",
        "version": 1,
        "evaluation": {**evaluation, "excluded_windows": excluded},
        "clip": {
            "video_name": Path(session.source.path).name,
            "video_sha256": session.source.sha256,
            "frame_rate": fps,
            "frame_count": session.source.frame_count,
            "calibration_file": "camera_calibration.json",
            "calibration_sha256": calibration_sha256,
            "position_transform": "per-frame homography of camera_calibration.json",
            "frame_mapping": "frame_id = zero-based video frame index + 1",
            "classes": {
                kind: [name for name, target in CLASSES.items() if target == kind]
                for kind in ("player", "referee")
            },
            "interpolation": "none",
            "annotator": session.annotator or None,
            "stratum_seed": session.stratum_seed,
            **clip,
        },
        "segments": segments,
    }


def ground_truth(session, fps):
    """The document read by ``identity_metrics.py``, with the finished segments only.

    It holds only what the tracker observed: no position is made up. ``untracked_gaps`` lists
    only the frames a person is missing between two observations. Misses before the first one,
    after the last one, or of someone never observed are not known and not listed.
    """
    segments, complete = [], complete_segments(session)
    for segment in complete:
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
    return identity_document(
        session,
        fps,
        segments,
        complete,
        session.run.calibration_sha256,
        {"mode": CONDITIONED, "predictions": UNMATCHED_PREDICTIONS},
        {
            # The same anchor text in both options: annotator_agreement.py compares it.
            "position_anchor": POSITION_ANCHOR,
            "coverage": (
                "only people observed by the marked tracker; untracked_gaps lists only the "
                "misses between two observations of a person in the segment"
            ),
            "tracking_sha256": session.run_sha256,
            "tool": "TaticAnalytics annotation tool, identity mode 2",
        },
    )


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
    answered ``outro`` when an ID moves to somebody not seen before in the segment. A stretch
    marked as not a person breaks that second kind: an ID that goes from a person to ``x`` and
    then to somebody new makes no pair, because the ``x`` box is not the person before. The
    TA-130 evaluator skips ``x`` pieces and ``outro`` answers, so its numbers do not change.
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


def _is_session(path):
    """Whether a file holds a session of any mode, whatever its name. Exports never do."""
    try:
        data = _parse(_read(path), path.name)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return False  # no session can be opened from it
    except (ValueError, RecursionError) as error:
        raise ValueError(
            f"Não dá para conferir se {path.name} é uma sessão ({error}). Escolha outro nome."
        ) from error
    return isinstance(data, dict) and {"source", "current_frame"} <= data.keys()


def check_destinations(session, paths, protected=()):
    """Refuse to export over anything that was marked or read. Raises ``ValueError``."""
    sources = [Path(source).resolve() for source in (*session.inputs(), *protected)]
    for path in (Path(path).resolve() for path in paths):
        if path.suffix.lower() != ".json":
            raise ValueError("Escolha um arquivo .json.")
        if path.name.lower().endswith(SESSION_SUFFIXES):
            raise ValueError(f"{path.name} é nome de sessão de marcação. Escolha outro.")
        if path.exists() and not path.is_file():
            raise ValueError(f"{path.name} não é um arquivo.")
        for source in sources:
            if path.is_relative_to(source) or (
                path.exists() and source.exists() and path.samefile(source)
            ):
                raise ValueError(
                    f"{path.name} faz parte da sessão, do vídeo ou do rastreamento. "
                    "Escolha outro lugar."
                )
        if path.exists() and _is_session(path):
            raise ValueError(f"{path.name} é uma sessão de marcação. Escolha outro nome.")


def _replace_together(files):
    """Write all the files or none. ``files`` is ((path, document), ...) in one folder.

    The previous files leave before the new ones arrive, the last one first. So even a power cut
    leaves a file missing, never a new one beside an old one.
    """
    folder = Path(tempfile.mkdtemp(prefix=".gabarito-", dir=files[0][0].parent))
    moved, placed = [], []
    try:
        for path, document in files:
            with (folder / f"novo-{path.name}").open("w", encoding="utf-8") as stream:
                json.dump(document, stream, ensure_ascii=False, allow_nan=False)
                stream.flush()
                os.fsync(stream.fileno())
        for path, _ in reversed(files):
            if path.exists():
                os.replace(path, folder / f"anterior-{path.name}")
                moved.append(path)
        for path, _ in files:
            os.replace(folder / f"novo-{path.name}", path)
            placed.append(path)
    except BaseException as error:
        try:
            for path in placed:
                path.unlink()
            for path in reversed(moved):
                os.replace(folder / f"anterior-{path.name}", path)
        except OSError as failure:
            raise OSError(
                f"A exportação falhou e os arquivos anteriores ficaram em {folder}: {failure}"
            ) from error
        shutil.rmtree(folder, ignore_errors=True)
        raise
    shutil.rmtree(folder, ignore_errors=True)


def export_files(session, paths, build, protected=()):
    """Write the documents of ``build`` to ``paths``, all or none, never over an input."""
    paths = [Path(path).resolve() for path in paths]
    if len(set(paths)) < len(paths) or len({path.parent for path in paths}) > 1:
        raise ValueError("Os dois arquivos precisam de nomes diferentes na mesma pasta.")
    locks = []
    try:
        for path in paths:
            busy = f"Outra janela está exportando para {path.name}. Espere e exporte de novo."
            locks.append(FileLock(path, busy))
        check_destinations(session, paths, protected)
        _replace_together(tuple(zip(paths, build(), strict=True)))
    finally:
        for lock in locks:
            lock.release()


def export_identities(session, fps, gt_path, pairs_path, protected=()):
    export_files(
        session,
        (gt_path, pairs_path),
        lambda: (ground_truth(session, fps), ta130_pairs(session)),
        protected,
    )
