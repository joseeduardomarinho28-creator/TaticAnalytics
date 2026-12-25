"""Versioned annotation sessions and frame navigation."""

import json
import os
import tempfile
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

VISIBILITIES = ("visible", "blurred", "occluded", "absent")
# "predicted" marks a point loaded from a model that nobody has confirmed yet.
ORIGINS = ("manual", "predicted")


def integer(value, low, high):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"Valor inteiro fora do intervalo {low} a {high}: {value!r}")
    return value


def atomic_write(path, write):
    path = Path(path)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="", dir=path.parent, delete=False
        ) as stream:
            temporary = Path(stream.name)
            write(stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def write_json(path, data):
    atomic_write(path, lambda stream: json.dump(data, stream, ensure_ascii=False, indent=2))


@dataclass(frozen=True)
class Source:
    kind: str
    path: str
    sha256: str
    width: int
    height: int
    frame_count: int

    def __post_init__(self):
        if self.kind not in ("video", "images") or not isinstance(self.path, str) or not self.path:
            raise ValueError("Origem inválida.")
        if (
            not isinstance(self.sha256, str)
            or len(self.sha256) != 64
            or any(char not in "0123456789abcdef" for char in self.sha256)
        ):
            raise ValueError("SHA-256 inválido.")
        for value in (self.width, self.height, self.frame_count):
            integer(value, 1, 2**31 - 1)

    def matches(self, other):
        return (self.kind, self.sha256, self.width, self.height, self.frame_count) == (
            other.kind,
            other.sha256,
            other.width,
            other.height,
            other.frame_count,
        )


@dataclass(frozen=True)
class Annotation:
    candidates: tuple[tuple[int, int], ...] = ()
    visibility: str = "visible"
    origin: str = "manual"


@dataclass(frozen=True)
class MaskRect:
    id: int
    start_frame: int
    duration: int
    x: int
    y: int
    width: int
    height: int


@dataclass
class Session:
    source: Source
    current_frame: int = 1
    ball: dict[int, Annotation] = field(default_factory=dict)
    masks: list[MaskRect] = field(default_factory=list)
    annotator: str = ""

    def snapshot(self):
        return replace(self, ball=self.ball.copy(), masks=self.masks.copy())

    def next_mask_id(self):
        return max((mask.id for mask in self.masks), default=0) + 1

    def edit_mask(self, mask, frame, position=None):
        if mask not in self.masks_at(frame):
            raise ValueError("Máscara inativa neste quadro.")
        end = mask.start_frame + mask.duration
        intervals = []
        if mask.start_frame < frame:
            intervals.append(replace(mask, duration=frame - mask.start_frame))
        start = frame + 1 if position is None else frame
        if start < end:
            x, y = position if position is not None else (mask.x, mask.y)
            intervals.append(
                replace(
                    mask,
                    id=self.next_mask_id(),
                    start_frame=start,
                    duration=end - start,
                    x=x,
                    y=y,
                )
            )
        updated = replace(self, masks=[item for item in self.masks if item != mask])
        for item in intervals:
            updated.add_mask(item)
        self.masks = updated.masks

    def frame(self, frame):
        return integer(frame, 1, self.source.frame_count)

    def set_ball(self, frame, annotation):
        self.frame(frame)
        if annotation.visibility not in VISIBILITIES or annotation.origin not in ORIGINS:
            raise ValueError("Visibilidade ou origem inválida.")
        if annotation.visibility == "absent" and annotation.candidates:
            raise ValueError("Um quadro sem bola não pode ter candidatos.")
        if annotation.origin == "predicted" and not annotation.candidates:
            raise ValueError("Um ponto previsto precisa de coordenadas.")
        for x, y in annotation.candidates:
            integer(x, 0, self.source.width - 1)
            integer(y, 0, self.source.height - 1)
        if not annotation.candidates and annotation.visibility == "visible":
            self.ball.pop(frame, None)
        else:
            self.ball[frame] = annotation

    def add_mask(self, mask):
        integer(mask.id, 1, 2**31 - 1)
        self.frame(mask.start_frame)
        integer(mask.duration, 1, self.source.frame_count - mask.start_frame + 1)
        integer(mask.x, 0, self.source.width - 1)
        integer(mask.y, 0, self.source.height - 1)
        integer(mask.width, 1, self.source.width - mask.x)
        integer(mask.height, 1, self.source.height - mask.y)
        if any(existing.id == mask.id for existing in self.masks):
            raise ValueError("Identificador de máscara duplicado.")
        self.masks.append(mask)

    def masks_at(self, frame):
        self.frame(frame)
        return [
            mask
            for mask in self.masks
            if mask.start_frame <= frame < mask.start_frame + mask.duration
        ]

    def next_frame(self, frame, *, multiple=False, predicted=False):
        self.frame(frame)
        for offset in range(1, self.source.frame_count):
            candidate = (frame + offset - 1) % self.source.frame_count + 1
            if predicted:
                if candidate in self.ball and self.ball[candidate].origin == "predicted":
                    return candidate
            elif multiple:
                if candidate in self.ball and len(self.ball[candidate].candidates) > 1:
                    return candidate
            elif candidate not in self.ball:
                return candidate
        return None

    def save(self, path):
        write_json(
            path,
            {
                "version": 1,
                "source": asdict(self.source),
                "current_frame": self.current_frame,
                "annotator": self.annotator,
                "annotations": {"ball": {frame: asdict(mark) for frame, mark in self.ball.items()}},
                "masks": [asdict(mask) for mask in self.masks],
            },
        )

    @classmethod
    def load(cls, path):
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            integer(data["version"], 1, 1)
            session = cls(Source(**data["source"]))
            session.current_frame = session.frame(data["current_frame"])
            session.annotator = data.get("annotator", "")
            if not isinstance(session.annotator, str):
                raise ValueError("Identificador de marcador inválido.")
            for frame, mark in data["annotations"]["ball"].items():
                session.set_ball(
                    int(frame),
                    Annotation(
                        tuple(tuple(point) for point in mark["candidates"]),
                        mark["visibility"],
                        mark.get("origin", "manual"),
                    ),
                )
            for mask in data["masks"]:
                session.add_mask(MaskRect(**mask))
        except (AttributeError, KeyError, TypeError, ValueError) as error:
            raise ValueError(f"Sessão inválida: {error}") from error
        return session
