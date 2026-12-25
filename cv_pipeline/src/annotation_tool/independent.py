"""Independent identity marks: who is on the pitch and where, without any tracker output.

Only the video and its camera calibration are read. Positions are kept as pixels, in the sampled
frames only, and become metres with the functions of the pipeline. Nothing is interpolated.
"""

from collections import defaultdict
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np

from .identities import (
    INDEPENDENT,
    INDEPENDENT_KIND,
    PERSON,
    POSITION_ANCHOR,
    ExcludedWindow,
    Segment,
    SegmentSession,
    _parse,
    _read,
    check_mode,
    export_files,
    identity_document,
    is_digest,
    read_calibration,
    use_pipeline_modules,
)
from .session import Source, integer, write_json

STATES = ("visible", "occluded", "absent")
DEFAULT_STEP, MAX_STEP = 10, 1000  # frames; identity_metrics.py has the same maximum
MAX_MARKS = 100_000  # 22 people in every frame of two minutes would be 79,200


@dataclass(frozen=True, slots=True)
class Mark:
    """One person in one sampled frame. ``point`` is the pixel of the feet; None when absent."""

    state: str
    point: tuple[int, int] | None = None


@dataclass
class IndependentSession(SegmentSession):
    source: Source
    current_frame: int = 1
    annotator: str = ""
    stratum_seed: int | None = None
    sample_step: int = DEFAULT_STEP
    calibration_path: str = ""
    calibration_sha256: str = ""
    segments: list[Segment] = field(default_factory=list)
    excluded: list[ExcludedWindow] = field(default_factory=list)
    marks: dict[tuple[int, str], Mark] = field(default_factory=dict)  # (frame, person) -> mark
    # Segments in which the annotator says that nobody is missing.
    confirmed: frozenset[int] = frozenset()
    calibration: object = field(default=None, compare=False, repr=False)

    def snapshot(self):
        return replace(self, segments=self.segments.copy(), marks=self.marks.copy())

    def attach(self, path):
        """Read the calibration and check everything in the session that depends on it."""
        path = Path(path).resolve()
        try:
            calibration, digest = read_calibration(path, self.source.sha256)
        except (AttributeError, KeyError, TypeError, ValueError, OverflowError) as error:
            raise ValueError(f"Calibração inválida: {error}") from error
        except RecursionError as error:
            raise ValueError("Calibração inválida: JSON aninhado demais") from error
        if self.calibration_sha256 and self.calibration_sha256 != digest:
            raise ValueError("A calibração é diferente da registrada na sessão.")
        if (calibration.lens.width, calibration.lens.height) != (
            self.source.width,
            self.source.height,
        ):
            raise ValueError("A calibração foi feita para outro tamanho de imagem.")
        checked = replace(
            self, segments=[], excluded=[], marks={}, confirmed=frozenset(), calibration=calibration
        )
        checked.restore_windows(self.segments, self.excluded)
        for (frame, person), mark in self.marks.items():
            checked.place(frame, person, mark.state, mark.point)
        for number in self.confirmed:
            segment = next((item for item in checked.segments if item.id == number), None)
            if segment is None:
                raise ValueError("Sessão inválida: confirmação de um trecho que não existe.")
            checked.confirm(segment)
        self.calibration = calibration
        self.calibration_path, self.calibration_sha256 = str(path), digest

    def inputs(self):
        """Files that an export must not replace."""
        return [self.calibration_path, self.source.path]

    # Segments and samples

    def first_bad(self, start, end):
        # Every frame counts, not only the samples: the interval must not decide which windows
        # of the protocol can be marked.
        for frame in range(start, end + 1):
            if self.calibration.matrices.get(frame) is None:
                return frame, "calibration"
        return None

    def set_step(self, step):
        integer(step, 1, MAX_STEP)
        if self.segments and step != self.sample_step:
            raise ValueError("O intervalo é fixo depois do primeiro trecho.")
        self.sample_step = step

    def samples(self, segment):
        return range(segment.start, segment.end + 1, self.sample_step)

    def sampled_segment(self, frame):
        """Segment in which ``frame`` is a sample, or None."""
        segment = self.segment_at(frame)
        return segment if segment and frame in self.samples(segment) else None

    def remove_segment(self, segment):
        super().remove_segment(segment)
        self.marks = {
            key: mark
            for key, mark in self.marks.items()
            if not segment.start <= key[0] <= segment.end
        }
        self.confirmed -= {segment.id}

    # Marks

    def metres(self, frame, point):
        """Position the pipeline would export for feet at this pixel, or None off the pitch."""
        use_pipeline_modules()
        from exporter import DEFAULT_CLAMP_TOLERANCE_METRES, exported_position

        x, y = point[0] + 0.5, point[1] + 0.5  # centre of the pixel
        found = self.calibration.entities_to_metre(frame, [(x, y, x, y)])
        if not found or not np.isfinite(found[0]).all():
            return None
        return exported_position(*found[0], DEFAULT_CLAMP_TOLERANCE_METRES)

    def pixel(self, frame, metres):
        """Where a position in metres is seen in ``frame``. Only for drawing."""
        use_pipeline_modules()
        from camera_motion import project

        matrix = self.calibration.matrices.get(frame)
        if matrix is None:
            return None
        found = self.calibration.lens.distort(project(np.linalg.inv(matrix), np.array([metres])))
        return tuple(map(float, found[0])) if np.isfinite(found).all() else None

    def people(self, segment):
        """Person -> {frame: mark} in a segment, in the order of their names."""
        found = defaultdict(dict)
        for (frame, person), mark in self.marks.items():
            if segment.start <= frame <= segment.end:
                found[person][frame] = mark
        return dict(sorted(found.items(), key=lambda item: int(item[0][1:])))

    def new_person(self):
        used = (int(person[1:]) for _, person in self.marks)
        return f"P{max(used, default=0) + 1:02d}"

    def _sample(self, frame):
        segment = self.sampled_segment(frame)
        if segment is None:
            raise ValueError(f"O quadro {frame} não é uma amostra de um trecho.")
        return segment

    def place(self, frame, person, state, point=None):
        segment = self._sample(frame)
        if not isinstance(person, str) or not PERSON.fullmatch(person):
            raise ValueError("Pessoa inválida.")
        if state not in STATES or (point is None) != (state == "absent"):
            raise ValueError("Estado inválido.")
        if point is not None:
            integer(point[0], 0, self.source.width - 1)
            integer(point[1], 0, self.source.height - 1)
            if self.metres(frame, point) is None:
                raise ValueError(
                    f"O ponto no quadro {frame} fica fora do campo. "
                    "Clique onde a pessoa toca o chão."
                )
        if len(self.marks) >= MAX_MARKS:
            raise ValueError(f"A sessão já tem {MAX_MARKS} marcações, o máximo permitido.")
        self.marks[frame, person] = Mark(state, point)
        self.confirmed -= {segment.id}

    def erase(self, frame, person):
        segment = self._sample(frame)
        self.marks.pop((frame, person), None)
        self.confirmed -= {segment.id}

    def erase_person(self, segment, person):
        inside = range(segment.start, segment.end + 1)
        self.marks = {
            key: mark
            for key, mark in self.marks.items()
            if key[1] != person or key[0] not in inside
        }
        self.confirmed -= {segment.id}

    def absent_in_pending(self, segment, person):
        """The person is not seen in any sample that has no answer yet."""
        for frame in self.pending_samples(segment, person):
            self.place(frame, person, "absent")

    def pending_samples(self, segment, person):
        marked = self.people(segment).get(person, {})
        return [frame for frame in self.samples(segment) if frame not in marked]

    def pending(self, segment):
        """(frame, person) without an answer."""
        samples = self.samples(segment)
        return [
            (frame, person)
            for person, marked in self.people(segment).items()
            for frame in samples
            if frame not in marked
        ]

    def confirm(self, segment):
        """The annotator says that everyone on the pitch is marked in every sample."""
        if pending := self.pending(segment):
            frame, person = pending[0]
            raise ValueError(
                f"Faltam {len(pending)} respostas neste trecho, como {person} no quadro {frame}."
            )
        self.confirmed |= {segment.id}

    # Persistence

    def save(self, path):
        write_json(
            path,
            {
                "kind": INDEPENDENT_KIND,
                "version": 1,
                "mode": INDEPENDENT,
                **self.common_fields(),
                "sample_step": self.sample_step,
                "calibration": {"path": self.calibration_path, "sha256": self.calibration_sha256},
                "marks": [
                    {"frame": frame, "person": person, "state": mark.state, "point": mark.point}
                    for (frame, person), mark in self.marks.items()
                ],
                "confirmed": sorted(self.confirmed),
            },
        )

    @classmethod
    def load(cls, path):
        """Read a session. ``attach`` completes the checks that need the calibration."""
        try:
            data = _parse(_read(Path(path)), Path(path).name)
            check_mode(data, INDEPENDENT_KIND, INDEPENDENT, data.get("mode"))
            session = cls(Source(**data["source"]))
            session.read_common(data)
            session.sample_step = integer(data["sample_step"], 1, MAX_STEP)
            calibration = data["calibration"]
            session.calibration_path = calibration["path"]
            session.calibration_sha256 = calibration["sha256"]
            if not isinstance(session.calibration_path, str):
                raise ValueError("texto inválido")
            if not is_digest(session.calibration_sha256):
                raise ValueError("SHA-256 da calibração inválido")
            for item in data["marks"]:
                key = integer(item["frame"], 1, session.source.frame_count), item["person"]
                if key in session.marks:
                    raise ValueError(f"marcação repetida no quadro {key[0]}")
                point = item["point"]
                if point is not None and (not isinstance(point, list) or len(point) != 2):
                    raise ValueError(f"ponto inválido no quadro {key[0]}")
                session.marks[key] = Mark(item["state"], None if point is None else tuple(point))
            session.confirmed = frozenset(
                integer(number, 1, 2**31 - 1) for number in data["confirmed"]
            )
        except (AttributeError, KeyError, TypeError, ValueError, RecursionError) as error:
            raise ValueError(f"Sessão inválida: {error}") from error
        return session


def independent_truth(session, fps):
    """The document read by ``identity_metrics.py``, with the confirmed segments only."""
    segments = []
    complete = [segment for segment in session.segments if segment.id in session.confirmed]
    for segment in complete:
        people = session.people(segment)
        frames = []
        for frame in session.samples(segment):
            entities = []
            for person, marked in people.items():
                if (mark := marked[frame]).state != "absent":
                    x, y = session.metres(frame, mark.point)
                    entities.append({"gt_id": person, "x": x, "y": y, "state": mark.state})
            frames.append({"frame_id": frame, "entities": entities})
        segments.append(
            {
                "segment_id": f"{Path(session.source.path).stem}-{segment.id}",
                "start_frame": segment.start,
                "end_frame": segment.end,
                "stratum": segment.stratum,
                "frames": frames,
            }
        )
    return identity_document(
        session,
        fps,
        segments,
        complete,
        session.calibration_sha256,
        {"mode": INDEPENDENT, "sample_step": session.sample_step},
        {
            "position_anchor": POSITION_ANCHOR,
            "position_source": "clicked by the annotator on the foot point, without tracker output",
            "coverage": "everyone the annotator saw on the pitch, in the sampled frames only",
            "tool": "TaticAnalytics annotation tool, independent mode 1",
        },
    )


def export_independent(session, fps, path, protected=()):
    export_files(session, (path,), lambda: (independent_truth(session, fps),), protected)
