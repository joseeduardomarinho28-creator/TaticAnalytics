"""Predicted ball points from a CSV, to be checked in the window. The file is untrusted."""

import csv
import io
import math

from .session import Annotation

# A full match at 30 FPS has about 170,000 frames; one row per frame is far below both.
MAX_BYTES = 16 * 1024 * 1024
MAX_ROWS = 500_000

TRACKNET = ["Frame", "Visibility", "X", "Y"]  # TrackNetV3: the first frame is 0


def read_predictions(path, source):
    """`{frame: (x, y)}` with frames from 1, or a ValueError naming the first bad line."""
    with open(path, "rb") as stream:
        content = stream.read(MAX_BYTES + 1)
    if len(content) > MAX_BYTES:
        raise ValueError(f"O CSV passa do limite de {MAX_BYTES // 2**20} MB.")
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise ValueError("O CSV não está em UTF-8.") from error
    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    try:
        return _parse(reader, source)
    except csv.Error as error:
        raise ValueError(f"Linha {reader.line_num}: CSV inválido: {error}") from error


def _parse(reader, source):
    header = next(reader, [])
    tracknet = header == TRACKNET
    if not tracknet and (len(set(header)) != len(header) or not {"frame", "x", "y"} <= set(header)):
        raise ValueError(
            "Cabeçalho não reconhecido. Use colunas frame,x,y (primeiro quadro 1) "
            "ou Frame,Visibility,X,Y (TrackNet, primeiro quadro 0)."
        )
    names = ("Frame", "X", "Y") if tracknet else ("frame", "x", "y")
    columns = [header.index(name) for name in names]
    points, seen = {}, set()
    for count, row in enumerate(reader, 1):
        if count > MAX_ROWS:
            raise ValueError(f"O CSV passa do limite de {MAX_ROWS} linhas.")
        if not row:
            continue
        where = f"Linha {reader.line_num}"
        if len(row) != len(header):
            raise ValueError(f"{where}: esperadas {len(header)} colunas, há {len(row)}.")
        number, x, y = (row[column].strip() for column in columns)
        try:
            frame = int(number) + tracknet
        except ValueError:
            frame = 0
        if not 1 <= frame <= source.frame_count:
            raise ValueError(
                f"{where}: quadro inválido ou fora da origem ({source.frame_count} quadros)."
            )
        if frame in seen:
            raise ValueError(f"{where}: quadro repetido. Há um ponto por quadro.")
        seen.add(frame)
        if tracknet:
            visibility = row[header.index("Visibility")].strip()
            if visibility not in ("0", "1", "2", "3"):
                raise ValueError(f"{where}: Visibility deve ser 0, 1, 2 ou 3.")
            if visibility == "0":
                continue
        elif not x and not y:
            continue
        try:
            x, y = float(x), float(y)
        except ValueError as error:
            raise ValueError(f"{where}: coordenada inválida.") from error
        if not (math.isfinite(x) and math.isfinite(y)):
            raise ValueError(f"{where}: ponto fora do quadro.")
        if not (0 <= x < source.width and 0 <= y < source.height):
            raise ValueError(f"{where}: ponto fora do quadro {source.width} x {source.height}.")
        points[frame] = int(x), int(y)
    if not points:
        raise ValueError("O CSV não tem nenhum ponto.")
    return points


def apply_predictions(session, points):
    """Put the points on frames without a confirmed mark. Returns (loaded, kept)."""
    loaded = 0
    for frame, point in points.items():
        mark = session.ball.get(frame)
        if mark is None or mark.origin == "predicted":
            session.set_ball(frame, Annotation((point,), origin="predicted"))
            loaded += 1
    return loaded, len(points) - loaded
