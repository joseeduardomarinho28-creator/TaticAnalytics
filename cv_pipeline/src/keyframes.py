"""Extract keyframes from a clip and run batch click-calibration sessions.

Outputs default to ``~/.taticanalytics/calibration/<clip-stem>/`` (outside Git)
with lossless PNG frames, a numbered pitch reference map, and an atomically
updated ``manifest.json`` so sessions can pause and resume without losing work.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
from collections.abc import Callable, Sequence
from math import cos, pi, sin
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from calibrate_click import (
    LiveSelectionViewer,
    ascii_text,
    collect_clicks,
    get_max_display_size,
    show_zoomable_window_and_wait,
)
from calibration import (
    DEFAULT_MAX_LOO_ERROR_METRES,
    DEFAULT_MAX_POINT_ERROR_METRES,
    DEFAULT_RANSAC_THRESHOLD_METRES,
    CalibrationPoint,
    CalibrationResult,
    DiscrepantPoint,
    calculate_homography,
    draw_calibration_points,
    draw_field_overlay,
    field_geometry_issues,
    find_discrepant_points,
    orientation_issues,
    pixel_geometry_issues,
    save_calibration,
)
from config import PitchConfig
from field_model import FIELD_LENGTH, FIELD_POINTS, FIELD_POLYLINES, FIELD_WIDTH
from main import inspect_video
from video_io import open_frames

MANIFEST_SCHEMA_VERSION = 1
MANIFEST_FILENAME = "manifest.json"
FIELD_MAP_FILENAME = "mapa_pontos_campo.png"
BACKUPS_DIRNAME = "backups"
DEFAULT_KEYFRAME_COUNT = 12
VALID_STATES = ("pendente", "feito", "pulado", "rejeitado")
_DEFAULT_PITCH = PitchConfig()

POINT_DESCRIPTIONS: dict[str, str] = {
    "top_left_corner": "Canto superior esquerdo (escanteio)",
    "top_right_corner": "Canto superior direito (escanteio)",
    "bottom_left_corner": "Canto inferior esquerdo (escanteio)",
    "bottom_right_corner": "Canto inferior direito (escanteio)",
    "halfway_top": "Linha do meio-campo na lateral superior",
    "halfway_bottom": "Linha do meio-campo na lateral inferior",
    "center_mark": "Marca central (centro do campo)",
    "center_circle_top": "Círculo central: topo com a linha do meio",
    "center_circle_bottom": "Círculo central: base com a linha do meio",
    "center_circle_left": "Círculo central: borda esquerda",
    "center_circle_right": "Círculo central: borda direita",
    "left_penalty_top_goal_line": "Grande área esquerda: topo na linha de fundo",
    "left_penalty_top_inner": "Grande área esquerda: quina superior interna",
    "left_penalty_bottom_inner": "Grande área esquerda: quina inferior interna",
    "left_penalty_bottom_goal_line": "Grande área esquerda: base na linha de fundo",
    "left_goal_area_top_goal_line": "Pequena área esquerda: topo na linha de fundo",
    "left_goal_area_top_inner": "Pequena área esquerda: quina superior interna",
    "left_goal_area_bottom_inner": "Pequena área esquerda: quina inferior interna",
    "left_goal_area_bottom_goal_line": "Pequena área esquerda: base na linha de fundo",
    "left_penalty_mark": "Marca do pênalti esquerda",
    "left_arc_top": "Meia-lua esquerda: encontro superior com a área",
    "left_arc_bottom": "Meia-lua esquerda: encontro inferior com a área",
    "left_arc_center": "Meia-lua esquerda: ponto mais avançado",
    "left_goalpost_top": "Trave esquerda: poste superior (base na linha)",
    "left_goalpost_bottom": "Trave esquerda: poste inferior (base na linha)",
    "right_penalty_top_goal_line": "Grande área direita: topo na linha de fundo",
    "right_penalty_top_inner": "Grande área direita: quina superior interna",
    "right_penalty_bottom_inner": "Grande área direita: quina inferior interna",
    "right_penalty_bottom_goal_line": "Grande área direita: base na linha de fundo",
    "right_goal_area_top_goal_line": "Pequena área direita: topo na linha de fundo",
    "right_goal_area_top_inner": "Pequena área direita: quina superior interna",
    "right_goal_area_bottom_inner": "Pequena área direita: quina inferior interna",
    "right_goal_area_bottom_goal_line": "Pequena área direita: base na linha de fundo",
    "right_penalty_mark": "Marca do pênalti direita",
    "right_arc_top": "Meia-lua direita: encontro superior com a área",
    "right_arc_bottom": "Meia-lua direita: encontro inferior com a área",
    "right_arc_center": "Meia-lua direita: ponto mais avançado",
    "right_goalpost_top": "Trave direita: poste superior (base na linha)",
    "right_goalpost_bottom": "Trave direita: poste inferior (base na linha)",
}

POINT_CATALOG: tuple[tuple[int, str, str], ...] = tuple(
    (idx, name, POINT_DESCRIPTIONS[name]) for idx, name in enumerate(FIELD_POINTS, start=1)
)
INDEX_TO_NAME: dict[int, str] = {idx: name for idx, name, _ in POINT_CATALOG}
NAME_TO_INDEX: dict[str, int] = {name: idx for idx, name, _ in POINT_CATALOG}
CLICK_LABELS: dict[str, str] = {
    name: f"#{idx} {desc} ({name})" for idx, name, desc in POINT_CATALOG
}
OVERLAY_LABELS: dict[str, str] = {name: f"#{idx} {name}" for idx, name, _ in POINT_CATALOG}

ASCII_FIELD_MAP = """\
Mapa dos pontos do campo (105 m x 68 m, vista da câmera principal)
(0,0)                               (52.5,0)                              (105,0)
1--------------------------------------5--------------------------------------2
|                                      |                                      |
12---------13                          |                          27---------26
|           |                          |                          |           |
16---17     21                         8                         35     31---30
24    |     |  \\                     /   \\                     /  |     |    38
|    20     |   23             10  (   7   )  11             37   |    34     |
25    |     |  /                     \\   /                     \\  |     |    39
19---18     22                         9                         36     32---33
|           |                          |                          |           |
15---------14                          |                          28---------29
|                                      |                                      |
3--------------------------------------6--------------------------------------4
(0,68)                              (52.5,68)                             (105,68)
Qualidade A (preferir): cantos, quinas e interseções.  B: marcas/traves.  C: 10, 11."""


def default_output_dir(video_path: str | Path) -> Path:
    return Path.home() / ".taticanalytics" / "calibration" / Path(video_path).stem


def sha256_file(path: Path, chunk_bytes: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(chunk_bytes):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_frame(frame: np.ndarray) -> str:
    return hashlib.sha256(frame.tobytes()).hexdigest()


def select_keyframe_indices(
    total_frames: int,
    *,
    count: int | None = None,
    interval: int | None = None,
    frames: Sequence[int] | None = None,
) -> list[int]:
    """Return sorted 1-based frame indices for extraction."""
    if total_frames < 1:
        raise ValueError("O vídeo precisa ter pelo menos 1 quadro")
    chosen_modes = sum(opt is not None for opt in (count, interval, frames))
    if chosen_modes > 1:
        raise ValueError("Escolha apenas um modo: --count, --interval ou --frames")

    if frames is not None:
        if not frames:
            raise ValueError("Informe pelo menos um índice em --frames")
        parsed: list[int] = []
        seen: set[int] = set()
        for value in frames:
            if isinstance(value, bool) or not isinstance(value, int):
                raise ValueError(f"Índice de quadro inválido: {value!r}")
            if not 1 <= value <= total_frames:
                raise ValueError(f"Índice de quadro {value} fora do intervalo 1..{total_frames}")
            if value in seen:
                raise ValueError(f"Índice de quadro repetido: {value}")
            seen.add(value)
            parsed.append(value)
        return sorted(parsed)

    if interval is not None:
        if isinstance(interval, bool) or not isinstance(interval, int) or interval < 1:
            raise ValueError("--interval deve ser um número inteiro maior ou igual a 1")
        return list(range(1, total_frames + 1, interval))

    target_count = DEFAULT_KEYFRAME_COUNT if count is None else count
    if isinstance(target_count, bool) or not isinstance(target_count, int) or target_count < 1:
        raise ValueError("--count deve ser um número inteiro maior ou igual a 1")
    if target_count == 1:
        return [1]
    if target_count >= total_frames:
        return list(range(1, total_frames + 1))
    return sorted(
        {round(1 + i * (total_frames - 1) / (target_count - 1)) for i in range(target_count)}
    )


def render_field_map(width: int = 1180, height: int = 780) -> np.ndarray:
    """Render a numbered 105 x 68 m pitch diagram to help choose landmarks."""
    canvas = np.full((height, width, 3), (36, 98, 42), dtype=np.uint8)
    margin_x, margin_top, margin_bottom = 85, 65, 85
    scale = min(
        (width - 2 * margin_x) / FIELD_LENGTH,
        (height - margin_top - margin_bottom) / FIELD_WIDTH,
    )
    offset_x = (width - FIELD_LENGTH * scale) / 2.0
    offset_y = margin_top + (height - margin_top - margin_bottom - FIELD_WIDTH * scale) / 2.0

    def to_px(xm: float, ym: float) -> tuple[int, int]:
        return round(offset_x + xm * scale), round(offset_y + ym * scale)

    for polyline in FIELD_POLYLINES:
        pts = np.asarray([to_px(x, y) for x, y in polyline], dtype=np.int32)
        cv2.polylines(canvas, [pts], False, (240, 240, 240), 2, cv2.LINE_AA)

    for penalty_x, start_deg, end_deg in ((11.0, -53.1, 53.1), (94.0, 126.9, 233.1)):
        arc = [
            to_px(
                penalty_x + 9.15 * cos(pi * deg / 180.0),
                34.0 + 9.15 * sin(pi * deg / 180.0),
            )
            for deg in np.linspace(start_deg, end_deg, 32)
        ]
        cv2.polylines(canvas, [np.asarray(arc, dtype=np.int32)], False, (240, 240, 240), 2)

    colors = {"A": (0, 230, 255), "B": (0, 165, 255), "C": (80, 90, 255)}
    for idx, name, _desc in POINT_CATALOG:
        point = FIELD_POINTS[name]
        cx, cy = to_px(point.x, point.y)
        color = colors.get(point.quality, (255, 255, 255))
        cv2.circle(canvas, (cx, cy), 12, (18, 18, 18), -1, cv2.LINE_AA)
        cv2.circle(canvas, (cx, cy), 10, color, -1, cv2.LINE_AA)
        text = str(idx)
        tx = cx - (8 if idx >= 10 else 4)
        cv2.putText(
            canvas, text, (tx, cy + 4), cv2.FONT_HERSHEY_SIMPLEX, 0.43, (15, 15, 15), 1, cv2.LINE_AA
        )

    cv2.putText(
        canvas,
        ascii_text("Mapa de referencia dos pontos (105m x 68m) - Origem (0,0) no ponto 1"),
        (28, 36),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.65,
        (255, 255, 255),
        2,
        cv2.LINE_AA,
    )
    cv2.putText(
        canvas,
        ascii_text("Cores por qualidade: Amarelo = A (preferir) | Laranja = B | Vermelho = C"),
        (28, height - 28),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.55,
        (230, 230, 230),
        1,
        cv2.LINE_AA,
    )
    return canvas


def resolve_manifest_path(target: str | Path) -> Path:
    path = Path(target).expanduser()
    if path.is_dir():
        return path / MANIFEST_FILENAME
    return path


def load_manifest(target: str | Path) -> tuple[Path, dict[str, Any]]:
    manifest_path = resolve_manifest_path(target)
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Manifesto não encontrado: {manifest_path}")
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        backups_dir = manifest_path.parent / BACKUPS_DIRNAME
        hint = (
            f" Verifique se há cópia anterior em {backups_dir}."
            if backups_dir.is_dir()
            else " Extraia novamente com --force se necessário."
        )
        raise ValueError(
            f"Manifesto corrompido ou ilegível ({manifest_path}): {error}.{hint}"
        ) from error
    if not isinstance(data, dict):
        raise ValueError(f"Manifesto corrompido ({manifest_path}): raiz JSON deve ser um objeto.")
    if data.get("schema_version") != MANIFEST_SCHEMA_VERSION:
        raise ValueError(f"Versão de manifesto não suportada: {data.get('schema_version')!r}")
    if not isinstance(data.get("keyframes"), list):
        raise ValueError(f"Manifesto corrompido ({manifest_path}): campo 'keyframes' inválido.")
    return manifest_path, data


def save_manifest(manifest_path: Path, data: dict[str, Any]) -> None:
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    content = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=".manifest-", suffix=".tmp", dir=manifest_path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, manifest_path)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise


def _write_image_atomic(destination: Path, image: np.ndarray) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    suffix = destination.suffix or ".png"
    fd, tmp_name = tempfile.mkstemp(prefix=".img-", suffix=suffix, dir=destination.parent)
    os.close(fd)
    try:
        if not cv2.imwrite(tmp_name, image):
            raise OSError(f"Não foi possível gravar a imagem em {destination}")
        os.replace(tmp_name, destination)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise


def _unique_backup_dir(base_dir: Path, label: str) -> Path:
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    root = base_dir / BACKUPS_DIRNAME
    root.mkdir(parents=True, exist_ok=True)
    candidate = root / f"{stamp}_{label}"
    counter = 2
    while candidate.exists():
        candidate = root / f"{stamp}_{label}_{counter}"
        counter += 1
    candidate.mkdir(parents=True, exist_ok=False)
    return candidate


def _backup_for_extract(destination: Path) -> Path:
    backup_dir = _unique_backup_dir(destination, "extract")
    manifest_path = destination / MANIFEST_FILENAME
    if manifest_path.is_file():
        shutil.copy2(manifest_path, backup_dir / MANIFEST_FILENAME)
    calibrations_dir = destination / "calibrations"
    if calibrations_dir.is_dir():
        shutil.move(str(calibrations_dir), str(backup_dir / "calibrations"))
    frames_dir = destination / "frames"
    if frames_dir.is_dir():
        shutil.copytree(frames_dir, backup_dir / "frames")
    return backup_dir


def _backup_frame_calibration(base_dir: Path, entry: dict[str, Any], action: str) -> Path:
    frame_index = entry["frame_index"]
    backup_dir = _unique_backup_dir(base_dir, f"frame_{frame_index:06d}_{action}")
    manifest_path = base_dir / MANIFEST_FILENAME
    if manifest_path.is_file():
        shutil.copy2(manifest_path, backup_dir / MANIFEST_FILENAME)
    for key in ("calibration", "overlay"):
        rel = entry.get(key)
        if rel:
            src = base_dir / rel
            if src.is_file():
                shutil.copy2(src, backup_dir / src.name)
    return backup_dir


def _confirm_sim(prompt_fn: Callable[[str], str], message: str) -> bool:
    try:
        answer = prompt_fn(message).strip().lower()
    except (KeyboardInterrupt, EOFError):
        return False
    return answer == "sim"


def extract_keyframes(
    video_path: str | Path,
    output_dir: str | Path | None = None,
    *,
    count: int | None = None,
    interval: int | None = None,
    frames: Sequence[int] | None = None,
    force: bool = False,
    append: bool = False,
    prompt_fn: Callable[[str], str] = input,
) -> Path:
    """Extract selected keyframes as lossless PNGs and write ``manifest.json``."""
    if force and append:
        raise ValueError("--force e --append não podem ser usados juntos")
    metadata = inspect_video(video_path)
    indices = select_keyframe_indices(
        metadata.reported_frame_count, count=count, interval=interval, frames=frames
    )
    destination = Path(output_dir).expanduser() if output_dir else default_output_dir(metadata.path)
    manifest_path = destination / MANIFEST_FILENAME
    existing = None
    if manifest_path.exists() and append:
        _, existing = load_manifest(manifest_path)
        if existing["video"]["sha256"] != sha256_file(metadata.path):
            raise ValueError("Não é possível acrescentar quadros de outro vídeo")
        previous = {entry["frame_index"] for entry in existing["keyframes"]}
        indices = [index for index in indices if index not in previous]
        if not indices:
            return manifest_path
    elif manifest_path.exists():
        if not force:
            raise FileExistsError(
                f"Já existe um manifesto em {manifest_path}. "
                "Use --force para sobrescrever (com backup automático e confirmação) "
                "ou informe outra pasta em --output."
            )
        try:
            _, old_manifest = load_manifest(manifest_path)
            print(
                f"AVISO: manifesto existente em {manifest_path}: "
                f"{format_status_summary(old_manifest)}"
            )
        except ValueError as err:
            print(f"AVISO: manifesto existente parece corrompido ({err}).")
        if not _confirm_sim(
            prompt_fn,
            "Sobrescrever este manifesto e mover calibrações antigas para backups/? "
            "Digite 'sim' para confirmar: ",
        ):
            raise RuntimeError("Extração cancelada pelo usuário; nenhum arquivo foi alterado.")
        backup_dir = _backup_for_extract(destination)
        print(f"Backup automático salvo em: {backup_dir}")

    frames_dir = destination / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    video_hash = sha256_file(metadata.path)
    target_set = set(indices)
    entries: list[dict[str, Any]] = []

    with open_frames(metadata.path) as stream:
        for frame_index, frame in stream:
            if frame_index not in target_set:
                continue
            rel_image = f"frames/frame_{frame_index:06d}.png"
            image_path = destination / rel_image
            _write_image_atomic(image_path, frame)
            entries.append(
                {
                    "frame_index": frame_index,
                    "timestamp_seconds": round((frame_index - 1) / metadata.fps, 3),
                    "image": rel_image,
                    "frame_sha256": sha256_frame(frame),
                    "video_sha256": video_hash,
                    "calibration": None,
                    "overlay": None,
                    "status": "pendente",
                    "rmse_metres": None,
                    "max_error_metres": None,
                    "inliers": None,
                    "rejection_reason": None,
                }
            )

    if len(entries) != len(indices):
        raise RuntimeError(f"Esperados {len(indices)} quadros-chave, mas salvos {len(entries)}")

    _write_image_atomic(destination / FIELD_MAP_FILENAME, render_field_map())

    mode = "frames" if frames is not None else ("interval" if interval is not None else "count")
    mode_value: Any = (
        list(indices)
        if mode == "frames"
        else (interval if mode == "interval" else (count or DEFAULT_KEYFRAME_COUNT))
    )
    manifest = {
        "schema_version": MANIFEST_SCHEMA_VERSION,
        "video": {
            "path": str(metadata.path),
            "filename": metadata.path.name,
            "sha256": video_hash,
            "fps": metadata.fps,
            "width": metadata.width,
            "height": metadata.height,
            "frame_count": metadata.reported_frame_count,
        },
        "selection": {"mode": mode, "value": mode_value},
        "field_map": FIELD_MAP_FILENAME,
        "last_points": [],
        "keyframes": entries,
    }
    if existing is not None:
        manifest = existing
        manifest["keyframes"] = sorted(
            existing["keyframes"] + entries, key=lambda entry: entry["frame_index"]
        )
        manifest["selection"] = {
            "mode": "frames",
            "value": [entry["frame_index"] for entry in manifest["keyframes"]],
        }
    save_manifest(manifest_path, manifest)
    return manifest_path


def format_point_list() -> str:
    sections = (
        ("Cantos e meio-campo", range(1, 12)),
        ("Área esquerda", range(12, 26)),
        ("Área direita", range(26, 40)),
    )
    lines: list[str] = []
    by_index = {idx: (name, desc) for idx, name, desc in POINT_CATALOG}
    for title, indices in sections:
        lines.append(f"\n[{title}]")
        for idx in indices:
            name, desc = by_index[idx]
            point = FIELD_POINTS[name]
            lines.append(f"  {idx:2d}. [{point.quality}] {desc:<48} ({name})")
    return "\n".join(lines)


def format_selected_points(names: Sequence[str]) -> str:
    return ", ".join(f"#{NAME_TO_INDEX[name]} {name}" for name in names)


def parse_point_selection(
    raw: str, *, allow_four: bool = False, previous: Sequence[str] | None = None
) -> list[str]:
    text = raw.strip()
    if not text:
        if previous:
            names = list(previous)
        else:
            raise ValueError("Informe os números ou nomes dos pontos separados por vírgula")
    else:
        tokens = [token for token in re.split(r"[\s,;]+", text) if token]
        names = []
        unknown: list[str] = []
        for token in tokens:
            if token.isdigit():
                number = int(token)
                if number in INDEX_TO_NAME:
                    names.append(INDEX_TO_NAME[number])
                else:
                    unknown.append(token)
            elif token in FIELD_POINTS:
                names.append(token)
            else:
                unknown.append(token)
        if unknown:
            raise ValueError(f"Ponto(s) desconhecido(s): {', '.join(unknown)}")

    if len(names) != len(set(names)):
        raise ValueError("Cada ponto do campo só pode ser escolhido uma vez")
    minimum = 4 if allow_four else 6
    if not minimum <= len(names) <= 8:
        raise ValueError(f"Escolha entre {minimum} e 8 pontos (recebidos: {len(names)})")
    return names


def _format_discrepant_point(item: DiscrepantPoint) -> str:
    idx = NAME_TO_INDEX.get(item.name)
    label = f"#{idx} {item.name}" if idx is not None else f"#{item.position + 1} {item.name}"
    details: list[str] = []
    if item.is_outlier:
        details.append("OUTLIER")
    if item.error_metres > item.limit_metres or not np.isfinite(item.error_metres):
        details.append(f"erro {item.error_metres:.2f} m > {item.limit_metres:.2f} m")
    else:
        details.append(f"erro {item.error_metres:.2f} m")
    if item.loo_error_metres is not None and item.loo_limit_metres is not None:
        details.append(
            f"ao excluir o ponto: {item.loo_error_metres:.2f} m > {item.loo_limit_metres:.2f} m"
        )
    return f"{label} ({', '.join(details)})"


def _format_discrepant_issue(discrepant: Sequence[DiscrepantPoint]) -> str:
    formatted = ", ".join(_format_discrepant_point(item) for item in discrepant)
    prefix = "ponto discrepante" if len(discrepant) == 1 else "pontos discrepantes"
    return f"{prefix}: {formatted} — refaça os cliques com R ou pule o quadro com P"


def reliability_issues(
    result: CalibrationResult,
    *,
    max_rmse_metres: float = _DEFAULT_PITCH.max_rmse_metres,
    min_inliers: int = _DEFAULT_PITCH.min_inliers,
    max_point_error_metres: float = DEFAULT_MAX_POINT_ERROR_METRES,
    max_loo_error_metres: float | None = DEFAULT_MAX_LOO_ERROR_METRES,
    image_size: tuple[int, int] | None = None,
) -> list[str]:
    issues: list[str] = []
    inlier_count = sum(result.inliers)
    if inlier_count < min_inliers:
        issues.append(f"apenas {inlier_count} inliers (mínimo exigido: {min_inliers})")
    if result.rmse_metres > max_rmse_metres:
        issues.append(
            f"RMSE de {result.rmse_metres:.3f} m acima do limite de {max_rmse_metres:.3f} m"
        )
    discrepant = find_discrepant_points(
        result,
        max_point_error_metres=max_point_error_metres,
        max_loo_error_metres=max_loo_error_metres,
    )
    if discrepant:
        issues.append(_format_discrepant_issue(discrepant))
    issues.extend(orientation_issues(result))

    active = [point for point, inlier in zip(result.points, result.inliers, strict=True) if inlier]
    if len(active) < 4:
        active = list(result.points)
    issues.extend(field_geometry_issues([pt.metre for pt in active]))
    if image_size is not None:
        issues.extend(pixel_geometry_issues([pt.pixel for pt in active], image_size))
    return issues


def evaluate_calibration(
    image: np.ndarray,
    names: Sequence[str],
    clicks: Sequence[tuple[float, float]],
    *,
    ransac_threshold: float = DEFAULT_RANSAC_THRESHOLD_METRES,
    max_rmse_metres: float = _DEFAULT_PITCH.max_rmse_metres,
    min_inliers: int = _DEFAULT_PITCH.min_inliers,
    max_point_error_metres: float = DEFAULT_MAX_POINT_ERROR_METRES,
    max_loo_error_metres: float | None = DEFAULT_MAX_LOO_ERROR_METRES,
) -> tuple[CalibrationResult, np.ndarray, list[str]]:
    points = [
        CalibrationPoint.from_field_point(FIELD_POINTS[name], click)
        for name, click in zip(names, clicks, strict=True)
    ]
    result = calculate_homography(points, ransac_threshold)
    height, width = image.shape[:2]
    discrepant = find_discrepant_points(
        result,
        max_point_error_metres=max_point_error_metres,
        max_loo_error_metres=max_loo_error_metres,
    )
    issues = reliability_issues(
        result,
        max_rmse_metres=max_rmse_metres,
        min_inliers=min_inliers,
        max_point_error_metres=max_point_error_metres,
        max_loo_error_metres=max_loo_error_metres,
        image_size=(width, height),
    )
    overlay = draw_field_overlay(image, result.matrix)
    overlay = draw_calibration_points(
        overlay,
        result,
        labels=OVERLAY_LABELS,
        flagged_indices={item.position for item in discrepant},
    )
    return result, overlay, issues


def _default_preview_frame(
    image: np.ndarray, header: str, max_display_size: tuple[int, int] | None
) -> str:
    return show_zoomable_window_and_wait(
        "TaticAnalytics - Quadro",
        image,
        [
            header,
            "Veja as linhas | Roda/+/-: zoom | ENTER: pontos | M: mapa | P: pular | ESC: sair",
        ],
        {
            10: "continue",
            13: "continue",
            32: "continue",
            ord("m"): "map",
            ord("M"): "map",
            ord("p"): "skip",
            ord("P"): "skip",
            27: "quit",
            ord("q"): "quit",
            ord("Q"): "quit",
        },
        max_display_size=max_display_size,
    )


def _default_show_field_map(max_display_size: tuple[int, int] | None) -> None:
    show_zoomable_window_and_wait(
        "TaticAnalytics - Mapa do campo",
        render_field_map(),
        ["Mapa dos 39 pontos | Pressione ENTER, ESPACO ou ESC para fechar"],
        {10: "close", 13: "close", 32: "close", 27: "close"},
        max_display_size=max_display_size,
        close_action="close",
    )


def _default_review_overlay(
    overlay: np.ndarray,
    result: CalibrationResult,
    issues: Sequence[str],
    header: str,
    max_display_size: tuple[int, int] | None,
) -> str:
    metrics = (
        f"RMSE: {result.rmse_metres:.3f} m | Max: {result.max_error_metres:.3f} m | "
        f"Inliers: {sum(result.inliers)}/{len(result.inliers)}"
    )
    if len(result.points) == 4:
        metrics += " | AVISO: 4 pontos sempre dao RMSE 0 (prefira 6-8)"
    base_keys = {
        ord("r"): "redo",
        ord("R"): "redo",
        ord("j"): "reject",
        ord("J"): "reject",
        ord("p"): "skip",
        ord("P"): "skip",
        27: "quit",
    }
    if issues:
        banner = [
            f"{header} - REJEITADA (nao confiavel): {'; '.join(issues)}",
            metrics,
            "Roda/+/-: zoom | R: repetir quadro | J: marcar rejeitado | P: pular | ESC: sair",
        ]
        return show_zoomable_window_and_wait(
            "TaticAnalytics - Revisao",
            overlay,
            banner,
            base_keys,
            max_display_size=max_display_size,
            bg_color=(25, 25, 110),
            text_color=(255, 255, 255),
        )

    banner = [
        f"{header} - CONFIAVEL | {metrics}",
        "Confira linhas amarelas, rotulos dos cliques e marcador (0,0) vermelho no topo esquerdo",
        "ENTER: salvar | Roda/+/-: zoom | R: repetir | J: rejeitar | P: pular | ESC: sair",
    ]
    return show_zoomable_window_and_wait(
        "TaticAnalytics - Revisao",
        overlay,
        banner,
        {10: "accept", 13: "accept", **base_keys},
        max_display_size=max_display_size,
        bg_color=(20, 75, 25),
        text_color=(255, 255, 255),
    )


def format_status_summary(manifest: dict[str, Any]) -> str:
    counts = {state: 0 for state in VALID_STATES}
    for item in manifest["keyframes"]:
        state = item.get("status", "pendente")
        counts[state] = counts.get(state, 0) + 1
    total = len(manifest["keyframes"])
    return (
        f"Resumo ({total} quadros): {counts['feito']} feito(s), "
        f"{counts['pendente']} pendente(s), {counts['pulado']} pulado(s), "
        f"{counts['rejeitado']} rejeitado(s)."
    )


def _print_errors(
    result: CalibrationResult,
    issues: Sequence[str],
    *,
    max_point_error_metres: float = DEFAULT_MAX_POINT_ERROR_METRES,
    max_loo_error_metres: float | None = DEFAULT_MAX_LOO_ERROR_METRES,
) -> None:
    discrepant_by_pos = {
        item.position: item
        for item in find_discrepant_points(
            result,
            max_point_error_metres=max_point_error_metres,
            max_loo_error_metres=max_loo_error_metres,
        )
    }
    print("\nErro por ponto (em metros):")
    for pos, (point, error, inlier) in enumerate(
        zip(result.points, result.errors_metres, result.inliers, strict=True)
    ):
        idx = NAME_TO_INDEX.get(point.name, 0)
        item = discrepant_by_pos.get(pos)
        if not inlier:
            flag = "OUTLIER"
        elif item is not None and item.loo_error_metres is not None:
            flag = f"DISCREPANTE (LOO {item.loo_error_metres:.2f} m)"
        elif item is not None:
            flag = f"DISCREPANTE (> {item.limit_metres:.2f} m)"
        else:
            flag = "inlier"
        print(f"  #{idx:2d} {point.name:34} {error:6.3f} m  {flag}")
    print(
        f"RMSE: {result.rmse_metres:.3f} m | Máximo: {result.max_error_metres:.3f} m | "
        f"Inliers: {sum(result.inliers)}/{len(result.inliers)}"
    )
    if len(result.points) == 4:
        print(
            "AVISO: com apenas 4 pontos o RMSE é matematicamente sempre 0 e NÃO detecta "
            "erro de clique. Prefira 6 a 8 pontos e confira visualmente todas as linhas!"
        )
    if issues:
        print(f"CALIBRAÇÃO NÃO CONFIÁVEL (rejeitada automaticamente): {'; '.join(issues)}")


def run_session(
    target: str | Path,
    *,
    frames: Sequence[int] | None = None,
    include_skipped: bool = False,
    include_rejected: bool = False,
    allow_four: bool = False,
    ransac_threshold: float = DEFAULT_RANSAC_THRESHOLD_METRES,
    max_rmse_metres: float = _DEFAULT_PITCH.max_rmse_metres,
    min_inliers: int = _DEFAULT_PITCH.min_inliers,
    max_point_error_metres: float = DEFAULT_MAX_POINT_ERROR_METRES,
    max_loo_error_metres: float | None = DEFAULT_MAX_LOO_ERROR_METRES,
    max_display_size: tuple[int, int] | None = None,
    prompt_fn: Callable[[str], str] = input,
    preview_fn: Callable[[np.ndarray, str], str] | None = None,
    click_fn: Callable[[np.ndarray, list[str], str], tuple[str, list[tuple[float, float]]]]
    | None = None,
    review_fn: Callable[[np.ndarray, CalibrationResult, Sequence[str], str], str] | None = None,
    show_map_fn: Callable[[], None] | None = None,
    selection_viewer_factory: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Run an interactive, resumable batch calibration session over a manifest."""
    manifest_path, manifest = load_manifest(target)
    base_dir = manifest_path.parent

    if frames is not None:
        wanted = set(frames)
        available = {item["frame_index"] for item in manifest["keyframes"]}
        missing = sorted(wanted - available)
        if missing:
            raise ValueError(f"Quadro(s) não encontrado(s) no manifesto: {missing}")
        queue = [item for item in manifest["keyframes"] if item["frame_index"] in wanted]
    else:
        allowed_states = {"pendente"}
        if include_skipped:
            allowed_states.add("pulado")
        if include_rejected:
            allowed_states.add("rejeitado")
        queue = [item for item in manifest["keyframes"] if item["status"] in allowed_states]

    if not queue:
        print("Nenhum quadro pendente para calibrar.")
        print(format_status_summary(manifest))
        return manifest

    done_targets = [item for item in queue if item.get("status") == "feito"]
    if done_targets:
        summary_done = ", ".join(
            f"frame {item['frame_index']} (RMSE={item['rmse_metres']:.3f}m)"
            if item.get("rmse_metres") is not None
            else f"frame {item['frame_index']}"
            for item in done_targets
        )
        print(f"AVISO: os seguintes quadros já estão calibrados como 'feito': {summary_done}")
        if not _confirm_sim(
            prompt_fn,
            "Um backup automático será criado antes de qualquer alteração. "
            "Digite 'sim' para recalibrar estes quadros: ",
        ):
            print("Sessão cancelada; nenhuma calibração foi alterada.")
            return manifest

    use_live_viewer = preview_fn is None or selection_viewer_factory is not None
    viewer_factory = selection_viewer_factory or LiveSelectionViewer
    field_map_image = render_field_map() if use_live_viewer else None
    show_map = show_map_fn or (lambda: _default_show_field_map(max_display_size))
    click = click_fn or (
        lambda img, pts, hdr: collect_clicks(
            img,
            pts,
            max_display_size=max_display_size,
            labels=CLICK_LABELS,
            header=hdr,
            allow_actions=True,
        )
    )
    review = review_fn or (
        lambda ov, res, iss, hdr: _default_review_overlay(ov, res, iss, hdr, max_display_size)
    )

    print(ASCII_FIELD_MAP)
    print(f"\nMapa visual também salvo em: {base_dir / FIELD_MAP_FILENAME}")
    print(f"Quadros nesta sessão: {len(queue)} | {format_status_summary(manifest)}")
    if allow_four:
        print(
            "AVISO: --allow-four ativo. Com 4 pontos o RMSE é sempre 0 e não acusa clique errado; "
            "prefira sempre 6 a 8 pontos."
        )

    last_points: list[str] = [
        name for name in manifest.get("last_points", []) if name in FIELD_POINTS
    ]

    def _pause() -> dict[str, Any]:
        save_manifest(manifest_path, manifest)
        print(f"\nSessão pausada. {format_status_summary(manifest)}")
        return manifest

    def _skip(item: dict[str, Any]) -> None:
        if item.get("status") == "feito":
            print(
                f"Quadro {item['frame_index']} mantido como feito (calibração anterior preservada)."
            )
            return
        item["status"] = "pulado"
        save_manifest(manifest_path, manifest)
        print(
            f"Quadro {item['frame_index']} marcado como pulado "
            "(para retomar depois, use --include-skipped)."
        )

    def _prompt_points_loop(
        entry: dict[str, Any], live_viewer: Any | None
    ) -> tuple[str, list[str]]:
        while True:
            if last_points:
                print(f"Seleção anterior: {format_selected_points(last_points)}")
                print(
                    "Confira no quadro se todos esses pontos ainda aparecem antes de apertar ENTER."
                )
                prompt_msg = (
                    "Digite 6-8 números/nomes, ENTER para reutilizar "
                    "(l=lista, m=mapa, v=ver quadro, p=pular, s=sair): "
                )
            else:
                prompt_msg = (
                    "Digite 6-8 números/nomes separados por vírgula "
                    "(l=lista, m=mapa, v=ver quadro, p=pular, s=sair): "
                )
            raw = prompt_fn(prompt_msg).strip()
            low = raw.lower()
            if low in {"l", "lista"}:
                print(ASCII_FIELD_MAP)
                print(format_point_list())
                continue
            if low in {"m", "mapa"}:
                if live_viewer is not None:
                    live_viewer.reopen_map()
                else:
                    show_map()
                continue
            if low in {"v", "ver"}:
                if live_viewer is not None:
                    live_viewer.reopen_frame()
                    continue
                return "preview", []
            if low in {"p", "pular"}:
                _skip(entry)
                return "skip", []
            if low in {"s", "sair", "q"}:
                return "quit", []
            try:
                chosen = parse_point_selection(
                    raw, allow_four=allow_four, previous=last_points or None
                )
            except ValueError as error:
                print(f"Entrada inválida: {error}")
                continue
            geom_issues = field_geometry_issues([FIELD_POINTS[name].metre for name in chosen])
            if geom_issues:
                print(f"Seleção inadequada: {'; '.join(geom_issues)}")
                print("Escolha outros pontos antes de clicar.")
                continue
            return "ok", chosen

    try:
        for pos, entry in enumerate(queue, start=1):
            frame_index = entry["frame_index"]
            image_path = base_dir / entry["image"]
            image = cv2.imread(str(image_path))
            if image is None:
                raise FileNotFoundError(f"Não foi possível abrir o quadro: {image_path}")
            if sha256_frame(image) != entry["frame_sha256"]:
                raise ValueError(
                    f"Hash do quadro {frame_index} diverge do manifesto ({image_path}). "
                    "Extraia os quadros novamente antes de calibrar."
                )

            header = (
                f"Quadro {pos}/{len(queue)} | frame {frame_index} "
                f"({entry['timestamp_seconds']:.2f}s)"
            )
            print(f"\n=== {header} ===")

            need_preview = not use_live_viewer
            while True:
                if use_live_viewer:
                    assert field_map_image is not None
                    with viewer_factory(
                        image, header, field_map_image, max_display_size=max_display_size
                    ) as live_viewer:
                        sel_action, chosen_names = _prompt_points_loop(entry, live_viewer)
                else:
                    assert preview_fn is not None
                    if need_preview:
                        preview_action = preview_fn(image, header)
                        while preview_action == "map":
                            show_map()
                            preview_action = preview_fn(image, header)
                        if preview_action == "quit":
                            return _pause()
                        if preview_action == "skip":
                            _skip(entry)
                            break
                        need_preview = False
                    sel_action, chosen_names = _prompt_points_loop(entry, None)

                if sel_action == "preview":
                    need_preview = True
                    continue
                if sel_action == "quit":
                    return _pause()
                if sel_action == "skip":
                    break

                last_points = list(chosen_names)
                manifest["last_points"] = last_points

                click_action, clicks = click(image, chosen_names, header)
                if click_action == "quit":
                    return _pause()
                if click_action == "skip":
                    _skip(entry)
                    break
                if click_action == "change_points":
                    continue

                try:
                    result, overlay, issues = evaluate_calibration(
                        image,
                        chosen_names,
                        clicks,
                        ransac_threshold=ransac_threshold,
                        max_rmse_metres=max_rmse_metres,
                        min_inliers=min_inliers,
                        max_point_error_metres=max_point_error_metres,
                        max_loo_error_metres=max_loo_error_metres,
                    )
                except ValueError as error:
                    reason = f"homografia inválida: {error}"
                    print(f"\nCalibração rejeitada: {reason}")
                    print("Dica: escolha pontos bem espalhados pelo campo (não alinhados).")
                    choice = (
                        prompt_fn("Ação (r=repetir, j=marcar rejeitado, p=pular, s=sair): ")
                        .strip()
                        .lower()
                    )
                    if choice in {"j", "rejeitar"}:
                        if entry.get("status") == "feito":
                            if not _confirm_sim(
                                prompt_fn,
                                f"O quadro {frame_index} já está salvo como 'feito'. "
                                "Substituir por REJEITADO (com backup)? Digite 'sim': ",
                            ):
                                print("Calibração anterior preservada.")
                                continue
                            backup_dir = _backup_frame_calibration(base_dir, entry, "rejeitado")
                            print(f"Backup automático salvo em: {backup_dir}")
                            if entry.get("calibration"):
                                (base_dir / entry["calibration"]).unlink(missing_ok=True)
                        entry.update(
                            {"status": "rejeitado", "calibration": None, "rejection_reason": reason}
                        )
                        save_manifest(manifest_path, manifest)
                        break
                    if choice in {"p", "pular"}:
                        _skip(entry)
                        break
                    if choice in {"s", "sair", "q"}:
                        return _pause()
                    continue

                _print_errors(
                    result,
                    issues,
                    max_point_error_metres=max_point_error_metres,
                    max_loo_error_metres=max_loo_error_metres,
                )
                while True:
                    decision = review(overlay, result, issues, header)
                    if decision == "accept" and issues:
                        decision = "redo"
                    if (
                        decision == "reject"
                        and entry.get("status") == "feito"
                        and not _confirm_sim(
                            prompt_fn,
                            f"O quadro {frame_index} já tem calibração salva "
                            f"(RMSE={entry.get('rmse_metres')} m). Deseja realmente substituir por "
                            "REJEITADO (um backup será salvo antes)? Digite 'sim' para confirmar: ",
                        )
                    ):
                        print("Rejeição cancelada; voltando à revisão do quadro.")
                        continue
                    break

                if decision == "quit":
                    return _pause()
                if decision == "redo":
                    continue
                if decision == "skip":
                    _skip(entry)
                    break

                calib_dir = base_dir / "calibrations"
                calib_dir.mkdir(parents=True, exist_ok=True)
                rel_overlay = f"calibrations/frame_{frame_index:06d}.overlay.jpg"

                if decision == "reject":
                    if entry.get("status") == "feito" or entry.get("calibration"):
                        backup_dir = _backup_frame_calibration(base_dir, entry, "rejeitado")
                        print(f"Backup automático salvo em: {backup_dir}")
                    _write_image_atomic(base_dir / rel_overlay, overlay)
                    if entry.get("calibration"):
                        (base_dir / entry["calibration"]).unlink(missing_ok=True)
                    reason = "; ".join(issues) if issues else "rejeitado na inspeção visual"
                    entry.update(
                        {
                            "status": "rejeitado",
                            "calibration": None,
                            "overlay": rel_overlay,
                            "rmse_metres": round(result.rmse_metres, 4),
                            "max_error_metres": round(result.max_error_metres, 4),
                            "inliers": sum(result.inliers),
                            "rejection_reason": reason,
                        }
                    )
                    save_manifest(manifest_path, manifest)
                    print(f"Quadro {frame_index} marcado como rejeitado ({reason}).")
                    break

                if entry.get("status") == "feito" or entry.get("calibration"):
                    backup_dir = _backup_frame_calibration(base_dir, entry, "sobrescrito")
                    print(f"Backup automático da calibração anterior salvo em: {backup_dir}")

                _write_image_atomic(base_dir / rel_overlay, overlay)
                rel_calib = f"calibrations/frame_{frame_index:06d}.json"
                save_calibration(
                    base_dir / rel_calib,
                    result,
                    frame_source=entry["image"],
                    frame_index=frame_index,
                    image_size=(image.shape[1], image.shape[0]),
                )
                entry.update(
                    {
                        "status": "feito",
                        "calibration": rel_calib,
                        "overlay": rel_overlay,
                        "rmse_metres": round(result.rmse_metres, 4),
                        "max_error_metres": round(result.max_error_metres, 4),
                        "inliers": sum(result.inliers),
                        "rejection_reason": None,
                    }
                )
                save_manifest(manifest_path, manifest)
                print(f"Calibração salva em {base_dir / rel_calib}")
                break
    except (KeyboardInterrupt, EOFError):
        save_manifest(manifest_path, manifest)
        print(f"\nSessão interrompida com segurança. {format_status_summary(manifest)}")
        return manifest

    print(f"\nSessão concluída. {format_status_summary(manifest)}")
    return manifest


def _parse_frame_list(raw: str) -> list[int]:
    tokens = [token.strip() for token in raw.split(",") if token.strip()]
    if not tokens:
        raise argparse.ArgumentTypeError("Informe pelo menos um índice de quadro")
    values: list[int] = []
    for token in tokens:
        if not token.isdigit():
            raise argparse.ArgumentTypeError(f"Índice inválido: {token!r}")
        values.append(int(token))
    return values


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Extrai quadros-chave de um vídeo e executa calibração em lote por cliques."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    extract = sub.add_parser("extract", help="Extrai quadros-chave e cria o manifesto")
    extract.add_argument("--video", required=True, help="Caminho do vídeo de entrada")
    extract.add_argument(
        "--output",
        help="Pasta de saída (padrão: ~/.taticanalytics/calibration/<nome-do-clipe>)",
    )
    group = extract.add_mutually_exclusive_group()
    group.add_argument(
        "--count",
        type=int,
        help=f"Quantidade espaçada de quadros (padrão: {DEFAULT_KEYFRAME_COUNT})",
    )
    group.add_argument("--interval", type=int, help="Extrair 1 quadro a cada N quadros")
    group.add_argument(
        "--frames",
        type=_parse_frame_list,
        help="Lista de índices 1-based separados por vírgula (ex.: 1,120,450)",
    )
    extract.add_argument(
        "--force",
        action="store_true",
        help="Sobrescrever manifesto existente (faz backup automático e exige confirmação)",
    )
    extract.add_argument(
        "--append",
        action="store_true",
        help="Acrescentar quadros do mesmo vídeo, preservando imagens e calibrações existentes",
    )

    calib = sub.add_parser("calibrate", help="Inicia ou retoma sessão interativa de calibração")
    calib.add_argument("target", help="Pasta do clipe ou caminho para o manifest.json")
    calib.add_argument("--frames", type=_parse_frame_list, help="Calibrar apenas estes índices")
    calib.add_argument("--include-skipped", action="store_true", help="Incluir quadros pulados")
    calib.add_argument("--include-rejected", action="store_true", help="Incluir quadros rejeitados")
    calib.add_argument(
        "--allow-four",
        action="store_true",
        help="Permitir 4 ou 5 pontos (NÃO recomendado: 4 pontos sempre dão RMSE 0)",
    )
    calib.add_argument("--ransac-threshold", type=float, default=DEFAULT_RANSAC_THRESHOLD_METRES)
    calib.add_argument("--max-rmse", type=float, default=_DEFAULT_PITCH.max_rmse_metres)
    calib.add_argument("--min-inliers", type=int, default=_DEFAULT_PITCH.min_inliers)
    calib.add_argument(
        "--max-point-error",
        type=float,
        default=DEFAULT_MAX_POINT_ERROR_METRES,
        help="Erro individual máximo permitido por ponto em metros",
    )
    calib.add_argument(
        "--max-loo-error",
        type=float,
        default=DEFAULT_MAX_LOO_ERROR_METRES,
        help="Erro máximo em metros ao excluir um ponto por vez (com 7-8 pontos)",
    )
    calib.add_argument("--max-display-width", type=int, help="Largura máxima da janela em pixels")
    calib.add_argument("--max-display-height", type=int, help="Altura máxima da janela em pixels")

    status = sub.add_parser("status", help="Mostra o resumo de progresso de um manifesto")
    status.add_argument("target", help="Pasta do clipe ou caminho para o manifest.json")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "extract":
            manifest_path = extract_keyframes(
                args.video,
                args.output,
                count=args.count,
                interval=args.interval,
                frames=args.frames,
                force=args.force,
                append=args.append,
            )
            _, manifest = load_manifest(manifest_path)
            print(f"Manifesto criado em: {manifest_path}")
            print(f"Pasta dos quadros: {manifest_path.parent}")
            print(format_status_summary(manifest))
            return 0

        if args.command == "status":
            manifest_path, manifest = load_manifest(args.target)
            print(f"Manifesto: {manifest_path}")
            print(format_status_summary(manifest))
            for item in manifest["keyframes"]:
                extra = (
                    f" | RMSE={item['rmse_metres']:.3f}m" if item["rmse_metres"] is not None else ""
                )
                if item.get("rejection_reason"):
                    extra += f" | motivo={item['rejection_reason']}"
                print(
                    f"  frame {item['frame_index']:4d} ({item['timestamp_seconds']:6.2f}s): "
                    f"{item['status']}{extra}"
                )
            return 0

        max_size: tuple[int, int] | None = None
        if args.max_display_width or args.max_display_height:
            default_w, default_h = get_max_display_size()
            max_size = (
                args.max_display_width or default_w,
                args.max_display_height or default_h,
            )
        run_session(
            args.target,
            frames=args.frames,
            include_skipped=args.include_skipped,
            include_rejected=args.include_rejected,
            allow_four=args.allow_four,
            ransac_threshold=args.ransac_threshold,
            max_rmse_metres=args.max_rmse,
            min_inliers=args.min_inliers,
            max_point_error_metres=args.max_point_error,
            max_loo_error_metres=args.max_loo_error,
            max_display_size=max_size,
        )
        return 0
    except cv2.error as error:
        if "not implemented" in str(error).lower():
            print(
                "ERRO: Este ambiente parece usar opencv-python-headless (sem suporte a janelas). "
                "Use um venv com opencv-python (com janela), conforme cv_pipeline/README.md.",
                file=sys.stderr,
            )
            return 2
        raise
    except (FileNotFoundError, FileExistsError, ValueError, RuntimeError, OSError) as error:
        print(f"ERRO: {error}", file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError):
        print("\nOperação interrompida pelo usuário.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
