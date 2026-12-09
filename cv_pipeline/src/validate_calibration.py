"""Validate pixel-to-metre field calibration using known official pitch distances (TA-59).

Provides two CLI subcommands:

- ``collect``: interactive zoomable click collector for ground-truth validation
  landmarks on selected frames (supports any number of points per frame without
  fitting a homography, saving atomically outside Git).
- ``evaluate``: quantitative validation of single-frame keyframe calibrations
  (TA-58/TA-121) and per-frame propagated calibrations (TA-109 ``camera_motion``)
  against official 105 x 68 m pitch distances, independent point-position drift,
  mirroring/orientation checks, and optional player-speed plausibility checks.
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import re
import sys
import tempfile
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import asdict, dataclass, replace
from math import hypot, isfinite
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
    CalibrationPoint,
    CalibrationResult,
    _valid_matrix,
    draw_field_overlay,
    field_geometry_issues,
    homography_jacobian,
    load_calibration,
    orientation_issues,
    pixel_to_metre,
)
from camera_motion import (
    CameraCalibration,
    Lens,
    _fit_clicks,
    draw_overlay,
    load_camera_calibration,
    load_keyframes,
    project,
)
from config import CameraMotionConfig
from field_model import CENTER_X, CENTER_Y, FIELD_LENGTH, FIELD_POINTS, FIELD_WIDTH
from keyframes import (
    ASCII_FIELD_MAP,
    CLICK_LABELS,
    INDEX_TO_NAME,
    NAME_TO_INDEX,
    format_point_list,
    format_selected_points,
    load_manifest,
    render_field_map,
    select_keyframe_indices,
    sha256_file,
    sha256_frame,
)
from main import inspect_video
from video_io import FrameMask, PixelRect, open_frames

VALIDATION_SCHEMA_VERSION = 1
VALIDATION_FILENAME = "validation_points.json"
DEFAULT_TARGET_MEDIAN_METRES = 1.0
DEFAULT_TARGET_MAX_METRES = 2.0
DEFAULT_SPIKE_THRESHOLD_KMH = 40.0
DEFAULT_SPEED_WINDOW_SECONDS = 0.5
DEFAULT_MIN_TRACK_FRAMES = 30
DEFAULT_FIELD_MARGIN_METRES = 1.0

CATEGORY_LABELS: dict[str, str] = {
    "circulo_central": "Círculo central (raio 9,15 m / diâmetro 18,30 m)",
    "grande_area": "Grande área (16,5 x 40,32 m e meia-lua)",
    "pequena_area": "Pequena área (5,5 x 18,32 m)",
    "marca_penalti": "Marca do pênalti (11,0 m do gol / 9,15 m do arco)",
    "gol": "Gol (7,32 m)",
    "linha_meio": "Linha do meio-campo (68,0 m e segmentos)",
    "laterais_fundo": "Laterais, linha de fundo e referências cruzadas",
}

DEPTH_REGION_LABELS: dict[str, str] = {
    "longe": "Longe da câmera (y < 34 m)",
    "meio": "Faixa central (y = 34 m)",
    "perto": "Perto da câmera (y > 34 m)",
    "transversal": "Transversal (cruza y = 34 m)",
}

SIDE_REGION_LABELS: dict[str, str] = {
    "esquerda": "Lado esquerdo (x < 52,5 m)",
    "meio_campo": "Linha do meio (x = 52,5 m)",
    "direita": "Lado direito (x > 52,5 m)",
    "atravessa_meio": "Cruza o meio-campo",
}

PHASE_LABELS: dict[str, str] = {
    "inicio": "Início do clipe",
    "meio": "Meio do clipe",
    "fim": "Fim do clipe",
}


EndpointRef = str | tuple[str, str]


@dataclass(frozen=True)
class KnownDistanceSpec:
    """Official pitch distance derived from ``field_model.FIELD_POINTS``."""

    id: str
    category: str
    label: str
    point_a: EndpointRef
    point_b: EndpointRef
    official_metres: float
    depth_region: str
    side_region: str

    @property
    def required_points(self) -> tuple[str, ...]:
        names: list[str] = []
        for endpoint in (self.point_a, self.point_b):
            if isinstance(endpoint, tuple):
                names.extend(endpoint)
            else:
                names.append(endpoint)
        return tuple(dict.fromkeys(names))


@dataclass(frozen=True)
class ValidationPoint:
    name: str
    pixel: tuple[float, float]
    metre: tuple[float, float]
    quality: str = "A"


@dataclass(frozen=True)
class ValidationFrame:
    frame_index: int
    timestamp_seconds: float | None
    frame_sha256: str | None
    points: tuple[ValidationPoint, ...]


@dataclass(frozen=True)
class ValidationDataset:
    source: str
    video_sha256: str | None
    video_frame_count: int | None
    video_fps: float | None
    frames: tuple[ValidationFrame, ...]


def _endpoint_official_metre(endpoint: EndpointRef) -> tuple[float, float]:
    if isinstance(endpoint, tuple):
        p1 = FIELD_POINTS[endpoint[0]]
        p2 = FIELD_POINTS[endpoint[1]]
        return (0.5 * (p1.x + p2.x), 0.5 * (p1.y + p2.y))
    pt = FIELD_POINTS[endpoint]
    return pt.metre


def classify_point_depth(y_metre: float, *, eps: float = 1e-6) -> str:
    """Classify a single field y-coordinate as far from camera, middle, or near."""
    if y_metre < CENTER_Y - eps:
        return "longe"
    if y_metre > CENTER_Y + eps:
        return "perto"
    return "meio"


def classify_point_side(x_metre: float, *, eps: float = 1e-6) -> str:
    """Classify a single field x-coordinate as left, halfway line, or right."""
    if x_metre < CENTER_X - eps:
        return "esquerda"
    if x_metre > CENTER_X + eps:
        return "direita"
    return "meio_campo"


def classify_segment_depth(y1: float, y2: float, *, eps: float = 1e-6) -> str:
    """Classify a pitch segment's depth relative to the main camera."""
    lo, hi = min(y1, y2), max(y1, y2)
    if hi <= CENTER_Y + eps and lo < CENTER_Y - eps:
        return "longe"
    if lo >= CENTER_Y - eps and hi > CENTER_Y + eps:
        return "perto"
    if abs(lo - CENTER_Y) <= eps and abs(hi - CENTER_Y) <= eps:
        return "meio"
    return "transversal"


def classify_segment_side(x1: float, x2: float, *, eps: float = 1e-6) -> str:
    """Classify a pitch segment's horizontal side on the 105 m pitch."""
    lo, hi = min(x1, x2), max(x1, x2)
    if hi <= CENTER_X + eps and lo < CENTER_X - eps:
        return "esquerda"
    if lo >= CENTER_X - eps and hi > CENTER_X + eps:
        return "direita"
    if abs(lo - CENTER_X) <= eps and abs(hi - CENTER_X) <= eps:
        return "meio_campo"
    return "atravessa_meio"


def classify_clip_phase(frame_index: int, total_frames: int | None) -> str:
    """Bucket a 1-based frame index into beginning, middle, or end of the clip."""
    if total_frames is None or total_frames < 3:
        return "meio"
    ratio = (frame_index - 1) / max(1, total_frames - 1)
    if ratio < 1.0 / 3.0:
        return "inicio"
    if ratio <= 2.0 / 3.0:
        return "meio"
    return "fim"


def _spec(
    spec_id: str,
    category: str,
    label: str,
    point_a: EndpointRef,
    point_b: EndpointRef,
) -> KnownDistanceSpec:
    ax, ay = _endpoint_official_metre(point_a)
    bx, by = _endpoint_official_metre(point_b)
    return KnownDistanceSpec(
        id=spec_id,
        category=category,
        label=label,
        point_a=point_a,
        point_b=point_b,
        official_metres=round(hypot(bx - ax, by - ay), 6),
        depth_region=classify_segment_depth(ay, by),
        side_region=classify_segment_side(ax, bx),
    )


def _build_known_distances() -> tuple[KnownDistanceSpec, ...]:
    specs: list[KnownDistanceSpec] = [
        # Center circle (radius 9.15 m, diameter 18.30 m)
        _spec(
            "center_circle_radius_top",
            "circulo_central",
            "Raio do círculo central (topo)",
            "center_mark",
            "center_circle_top",
        ),
        _spec(
            "center_circle_radius_bottom",
            "circulo_central",
            "Raio do círculo central (base)",
            "center_mark",
            "center_circle_bottom",
        ),
        _spec(
            "center_circle_radius_left",
            "circulo_central",
            "Raio do círculo central (esquerda)",
            "center_mark",
            "center_circle_left",
        ),
        _spec(
            "center_circle_radius_right",
            "circulo_central",
            "Raio do círculo central (direita)",
            "center_mark",
            "center_circle_right",
        ),
        _spec(
            "center_circle_diameter_vertical",
            "circulo_central",
            "Diâmetro do círculo central (linha do meio)",
            "center_circle_top",
            "center_circle_bottom",
        ),
        _spec(
            "center_circle_diameter_horizontal",
            "circulo_central",
            "Diâmetro do círculo central (horizontal)",
            "center_circle_left",
            "center_circle_right",
        ),
        # Halfway line (68.0 m and segments)
        _spec(
            "halfway_line_full",
            "linha_meio",
            "Linha do meio-campo completa",
            "halfway_top",
            "halfway_bottom",
        ),
        _spec(
            "halfway_top_to_circle",
            "linha_meio",
            "Lateral superior ao topo do círculo central",
            "halfway_top",
            "center_circle_top",
        ),
        _spec(
            "halfway_bottom_to_circle",
            "linha_meio",
            "Lateral inferior à base do círculo central",
            "halfway_bottom",
            "center_circle_bottom",
        ),
        _spec(
            "halfway_top_to_center",
            "linha_meio",
            "Lateral superior à marca central",
            "halfway_top",
            "center_mark",
        ),
        _spec(
            "halfway_bottom_to_center",
            "linha_meio",
            "Lateral inferior à marca central",
            "halfway_bottom",
            "center_mark",
        ),
        # Sidelines (half-length 52.5 m)
        _spec(
            "sideline_top_left_half",
            "laterais_fundo",
            "Lateral superior (metade esquerda)",
            "top_left_corner",
            "halfway_top",
        ),
        _spec(
            "sideline_top_right_half",
            "laterais_fundo",
            "Lateral superior (metade direita)",
            "halfway_top",
            "top_right_corner",
        ),
        _spec(
            "sideline_bottom_left_half",
            "laterais_fundo",
            "Lateral inferior (metade esquerda)",
            "bottom_left_corner",
            "halfway_bottom",
        ),
        _spec(
            "sideline_bottom_right_half",
            "laterais_fundo",
            "Lateral inferior (metade direita)",
            "halfway_bottom",
            "bottom_right_corner",
        ),
    ]

    for side, side_pt in (("left", "esquerda"), ("right", "direita")):
        corner_top = f"top_{side}_corner"
        specs.extend(
            [
                # Penalty area (16.5 m x 40.32 m) and penalty arc segments
                _spec(
                    f"{side}_penalty_depth_top",
                    "grande_area",
                    f"Profundidade da grande área {side_pt} (topo)",
                    f"{side}_penalty_top_goal_line",
                    f"{side}_penalty_top_inner",
                ),
                _spec(
                    f"{side}_penalty_depth_bottom",
                    "grande_area",
                    f"Profundidade da grande área {side_pt} (base)",
                    f"{side}_penalty_bottom_goal_line",
                    f"{side}_penalty_bottom_inner",
                ),
                _spec(
                    f"{side}_penalty_width_inner",
                    "grande_area",
                    f"Largura da grande área {side_pt} (linha frontal)",
                    f"{side}_penalty_top_inner",
                    f"{side}_penalty_bottom_inner",
                ),
                _spec(
                    f"{side}_penalty_width_goal_line",
                    "grande_area",
                    f"Largura da grande área {side_pt} (linha de fundo)",
                    f"{side}_penalty_top_goal_line",
                    f"{side}_penalty_bottom_goal_line",
                ),
                _spec(
                    f"{side}_penalty_top_to_arc_top",
                    "grande_area",
                    f"Quina superior da grande área {side_pt} à meia-lua",
                    f"{side}_penalty_top_inner",
                    f"{side}_arc_top",
                ),
                _spec(
                    f"{side}_penalty_bottom_to_arc_bottom",
                    "grande_area",
                    f"Quina inferior da grande área {side_pt} à meia-lua",
                    f"{side}_penalty_bottom_inner",
                    f"{side}_arc_bottom",
                ),
                _spec(
                    f"{side}_arc_chord",
                    "grande_area",
                    f"Abertura da meia-lua {side_pt} na linha da área",
                    f"{side}_arc_top",
                    f"{side}_arc_bottom",
                ),
                _spec(
                    f"{side}_arc_top_to_center",
                    "grande_area",
                    f"Meia-lua {side_pt}: encontro superior ao ápice",
                    f"{side}_arc_top",
                    f"{side}_arc_center",
                ),
                _spec(
                    f"{side}_arc_bottom_to_center",
                    "grande_area",
                    f"Meia-lua {side_pt}: encontro inferior ao ápice",
                    f"{side}_arc_bottom",
                    f"{side}_arc_center",
                ),
                # Goal area (5.5 m x 18.32 m)
                _spec(
                    f"{side}_goal_area_depth_top",
                    "pequena_area",
                    f"Profundidade da pequena área {side_pt} (topo)",
                    f"{side}_goal_area_top_goal_line",
                    f"{side}_goal_area_top_inner",
                ),
                _spec(
                    f"{side}_goal_area_depth_bottom",
                    "pequena_area",
                    f"Profundidade da pequena área {side_pt} (base)",
                    f"{side}_goal_area_bottom_goal_line",
                    f"{side}_goal_area_bottom_inner",
                ),
                _spec(
                    f"{side}_goal_area_width_inner",
                    "pequena_area",
                    f"Largura da pequena área {side_pt} (linha frontal)",
                    f"{side}_goal_area_top_inner",
                    f"{side}_goal_area_bottom_inner",
                ),
                _spec(
                    f"{side}_goal_area_width_goal_line",
                    "pequena_area",
                    f"Largura da pequena área {side_pt} (linha de fundo)",
                    f"{side}_goal_area_top_goal_line",
                    f"{side}_goal_area_bottom_goal_line",
                ),
                # Penalty mark (11.0 m from goal line, 9.15 m to arc)
                _spec(
                    f"{side}_penalty_mark_to_goal_center",
                    "marca_penalti",
                    f"Marca do pênalti {side_pt} ao centro do gol",
                    f"{side}_penalty_mark",
                    (f"{side}_goalpost_top", f"{side}_goalpost_bottom"),
                ),
                _spec(
                    f"{side}_penalty_mark_to_arc_center",
                    "marca_penalti",
                    f"Marca do pênalti {side_pt} ao ápice da meia-lua",
                    f"{side}_penalty_mark",
                    f"{side}_arc_center",
                ),
                _spec(
                    f"{side}_penalty_mark_to_arc_top",
                    "marca_penalti",
                    f"Marca do pênalti {side_pt} ao encontro superior da meia-lua",
                    f"{side}_penalty_mark",
                    f"{side}_arc_top",
                ),
                _spec(
                    f"{side}_penalty_mark_to_arc_bottom",
                    "marca_penalti",
                    f"Marca do pênalti {side_pt} ao encontro inferior da meia-lua",
                    f"{side}_penalty_mark",
                    f"{side}_arc_bottom",
                ),
                # Goal width (7.32 m)
                _spec(
                    f"{side}_goal_width",
                    "gol",
                    f"Largura do gol {side_pt}",
                    f"{side}_goalpost_top",
                    f"{side}_goalpost_bottom",
                ),
                # Goal line & cross-pitch reference segments
                _spec(
                    f"{side}_goal_line_corner_to_penalty",
                    "laterais_fundo",
                    f"Escanteio superior à grande área {side_pt} (linha de fundo)",
                    corner_top,
                    f"{side}_penalty_top_goal_line",
                ),
                _spec(
                    f"{side}_goal_line_penalty_to_goal_area_top",
                    "laterais_fundo",
                    f"Grande área à pequena área {side_pt} (fundo, topo)",
                    f"{side}_penalty_top_goal_line",
                    f"{side}_goal_area_top_goal_line",
                ),
                _spec(
                    f"{side}_goal_line_penalty_to_goal_area_bottom",
                    "laterais_fundo",
                    f"Grande área à pequena área {side_pt} (fundo, base)",
                    f"{side}_penalty_bottom_goal_line",
                    f"{side}_goal_area_bottom_goal_line",
                ),
                _spec(
                    f"center_{side}_to_{side}_arc_center",
                    "laterais_fundo",
                    f"Círculo central ({side_pt}) ao ápice da meia-lua {side_pt}",
                    f"center_circle_{side}",
                    f"{side}_arc_center",
                ),
                _spec(
                    f"halfway_top_to_{side}_penalty_top",
                    "laterais_fundo",
                    f"Meio-campo (topo) à quina superior da grande área {side_pt}",
                    "halfway_top",
                    f"{side}_penalty_top_inner",
                ),
            ]
        )

    return tuple(specs)


KNOWN_DISTANCES: tuple[KnownDistanceSpec, ...] = _build_known_distances()


def _stats_metres(values: Sequence[float]) -> dict[str, Any] | None:
    if not values:
        return None
    arr = np.asarray(values, dtype=np.float64)
    return {
        "count": len(arr),
        "median_metres": round(float(np.median(arr)), 4),
        "mean_metres": round(float(np.mean(arr)), 4),
        "p95_metres": round(float(np.percentile(arr, 95)), 4),
        "max_metres": round(float(np.max(arr)), 4),
    }


def _distance_stats(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any] | None:
    if not rows:
        return None
    abs_err = np.asarray([row["abs_error_metres"] for row in rows], dtype=np.float64)
    rel_pct = np.asarray([row["rel_error_pct"] for row in rows], dtype=np.float64)
    signed = np.asarray([row["signed_error_metres"] for row in rows], dtype=np.float64)
    return {
        "count": len(rows),
        "median_metres": round(float(np.median(abs_err)), 4),
        "mean_metres": round(float(np.mean(abs_err)), 4),
        "p95_metres": round(float(np.percentile(abs_err, 95)), 4),
        "max_metres": round(float(np.max(abs_err)), 4),
        "median_rel_pct": round(float(np.median(rel_pct)), 3),
        "mean_rel_pct": round(float(np.mean(rel_pct)), 3),
        "max_rel_pct": round(float(np.max(rel_pct)), 3),
        "mean_signed_metres": round(float(np.mean(signed)), 4),
    }


def _meets_targets(
    stats: Mapping[str, Any] | None,
    *,
    target_median: float = DEFAULT_TARGET_MEDIAN_METRES,
    target_max: float = DEFAULT_TARGET_MAX_METRES,
) -> bool | None:
    if stats is None:
        return None
    return bool(stats["median_metres"] <= target_median and stats["max_metres"] <= target_max)


def _group_distance_rows(
    rows: Sequence[Mapping[str, Any]],
    key: str,
    *,
    target_median: float,
    target_max: float,
) -> dict[str, dict[str, Any]]:
    grouped: dict[str, list[Mapping[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(str(row[key]), []).append(row)
    summary: dict[str, dict[str, Any]] = {}
    for group_key, items in sorted(grouped.items()):
        stats = _distance_stats(items)
        assert stats is not None
        summary[group_key] = stats | {
            "meets_targets": _meets_targets(
                stats, target_median=target_median, target_max=target_max
            )
        }
    return summary


def _group_point_rows(
    rows: Sequence[Mapping[str, Any]],
    key: str,
    *,
    target_median: float,
    target_max: float,
) -> dict[str, dict[str, Any]]:
    grouped: dict[str, list[float]] = {}
    for row in rows:
        grouped.setdefault(str(row[key]), []).append(float(row["error_metres"]))
    summary: dict[str, dict[str, Any]] = {}
    for group_key, values in sorted(grouped.items()):
        stats = _stats_metres(values)
        assert stats is not None
        summary[group_key] = stats | {
            "meets_targets": _meets_targets(
                stats, target_median=target_median, target_max=target_max
            )
        }
    return summary


def _project_pixel(
    matrix: np.ndarray, pixel: tuple[float, float], lens: Lens | None = None
) -> tuple[float, float]:
    if lens is None:
        return pixel_to_metre(matrix, pixel[0], pixel[1])
    undistorted = lens.undistort(np.array([[pixel[0], pixel[1]]], dtype=np.float64))
    projected = project(matrix, undistorted)[0]
    return float(projected[0]), float(projected[1])


def _resolve_projected_endpoint(
    endpoint: EndpointRef, projected: Mapping[str, tuple[float, float]]
) -> tuple[float, float]:
    if isinstance(endpoint, tuple):
        p1 = projected[endpoint[0]]
        p2 = projected[endpoint[1]]
        return (0.5 * (p1[0] + p2[0]), 0.5 * (p1[1] + p2[1]))
    return projected[endpoint]


def evaluate_frame_points(
    frame_index: int,
    matrix: np.ndarray,
    points: Sequence[ValidationPoint],
    *,
    lens: Lens | None = None,
    excluded_point_names: Sequence[str] = (),
    specs: Sequence[KnownDistanceSpec] = KNOWN_DISTANCES,
    total_frames: int | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    """Measure independent point-position errors and known distances on one frame.

    Any point whose name appears in ``excluded_point_names`` is skipped so points
    used to fit the frame's calibration never leak into validation metrics.
    """
    excluded = set(excluded_point_names)
    used_excluded: list[str] = []
    projected: dict[str, tuple[float, float]] = {}
    point_rows: list[dict[str, Any]] = []
    phase = classify_clip_phase(frame_index, total_frames)

    for pt in points:
        if pt.name in excluded:
            used_excluded.append(pt.name)
            continue
        mx, my = _project_pixel(matrix, pt.pixel, lens=lens)
        projected[pt.name] = (mx, my)
        err = float(hypot(mx - pt.metre[0], my - pt.metre[1]))
        point_rows.append(
            {
                "frame_index": frame_index,
                "phase": phase,
                "name": pt.name,
                "quality": pt.quality,
                "pixel": [round(float(pt.pixel[0]), 2), round(float(pt.pixel[1]), 2)],
                "official_metre": [round(float(pt.metre[0]), 3), round(float(pt.metre[1]), 3)],
                "predicted_metre": [round(mx, 4), round(my, 4)],
                "error_metres": round(err, 4),
                "depth_region": classify_point_depth(pt.metre[1]),
                "side_region": classify_point_side(pt.metre[0]),
            }
        )

    distance_rows: list[dict[str, Any]] = []
    for spec in specs:
        if not all(name in projected for name in spec.required_points):
            continue
        pa = _resolve_projected_endpoint(spec.point_a, projected)
        pb = _resolve_projected_endpoint(spec.point_b, projected)
        measured = float(hypot(pb[0] - pa[0], pb[1] - pa[1]))
        signed_err = measured - spec.official_metres
        abs_err = abs(signed_err)
        rel_pct = (abs_err / spec.official_metres) * 100.0 if spec.official_metres > 0 else 0.0
        distance_rows.append(
            {
                "frame_index": frame_index,
                "phase": phase,
                "id": spec.id,
                "category": spec.category,
                "label": spec.label,
                "required_points": list(spec.required_points),
                "official_metres": round(spec.official_metres, 4),
                "measured_metres": round(measured, 4),
                "signed_error_metres": round(signed_err, 4),
                "abs_error_metres": round(abs_err, 4),
                "rel_error_pct": round(rel_pct, 3),
                "depth_region": spec.depth_region,
                "side_region": spec.side_region,
            }
        )

    return point_rows, distance_rows, sorted(set(used_excluded))


def _summarize_evaluation(
    point_rows: Sequence[Mapping[str, Any]],
    distance_rows: Sequence[Mapping[str, Any]],
    *,
    target_median: float = DEFAULT_TARGET_MEDIAN_METRES,
    target_max: float = DEFAULT_TARGET_MAX_METRES,
    worst_limit: int = 10,
) -> dict[str, Any]:
    tangent_names = {name for name, point in FIELD_POINTS.items() if point.is_tangency}
    tangent_points = [row for row in point_rows if row["name"] in tangent_names]
    tangent_distances = [
        row for row in distance_rows if tangent_names.intersection(row["required_points"])
    ]
    point_rows = [row for row in point_rows if row["name"] not in tangent_names]
    distance_rows = [
        row for row in distance_rows if not tangent_names.intersection(row["required_points"])
    ]
    dist_overall = _distance_stats(distance_rows)
    pt_overall = _stats_metres([float(r["error_metres"]) for r in point_rows])
    worst_distances = sorted(
        distance_rows, key=lambda r: float(r["abs_error_metres"]), reverse=True
    )[:worst_limit]
    worst_points = sorted(point_rows, key=lambda r: float(r["error_metres"]), reverse=True)[
        :worst_limit
    ]
    return {
        "tangency": {
            "distances": {
                "overall": _distance_stats(tangent_distances),
                "measurements": tangent_distances,
            },
            "points": {
                "overall": _stats_metres([float(row["error_metres"]) for row in tangent_points]),
                "measurements": tangent_points,
            },
        },
        "distances": {
            "overall": dist_overall,
            "meets_targets": _meets_targets(
                dist_overall, target_median=target_median, target_max=target_max
            ),
            "by_category": _group_distance_rows(
                distance_rows, "category", target_median=target_median, target_max=target_max
            ),
            "by_depth_region": _group_distance_rows(
                distance_rows,
                "depth_region",
                target_median=target_median,
                target_max=target_max,
            ),
            "by_side_region": _group_distance_rows(
                distance_rows,
                "side_region",
                target_median=target_median,
                target_max=target_max,
            ),
            "by_phase": _group_distance_rows(
                distance_rows, "phase", target_median=target_median, target_max=target_max
            ),
            "by_frame": _group_distance_rows(
                distance_rows,
                "frame_index",
                target_median=target_median,
                target_max=target_max,
            ),
            "worst_cases": list(worst_distances),
            "measurements": list(distance_rows),
        },
        "points": {
            "overall": pt_overall,
            "meets_targets": _meets_targets(
                pt_overall, target_median=target_median, target_max=target_max
            ),
            "by_depth_region": _group_point_rows(
                point_rows, "depth_region", target_median=target_median, target_max=target_max
            ),
            "by_side_region": _group_point_rows(
                point_rows, "side_region", target_median=target_median, target_max=target_max
            ),
            "by_phase": _group_point_rows(
                point_rows, "phase", target_median=target_median, target_max=target_max
            ),
            "by_frame": _group_point_rows(
                point_rows, "frame_index", target_median=target_median, target_max=target_max
            ),
            "worst_cases": list(worst_points),
            "measurements": list(point_rows),
        },
    }


def load_keyframe_calibrations(
    calibration_dir: str | Path,
) -> tuple[dict[str, Any], dict[int, CalibrationResult]]:
    """Read accepted keyframe calibrations from a TA-121 folder (read only)."""
    manifest_path, manifest = load_manifest(calibration_dir)
    calibrations: dict[int, CalibrationResult] = {}
    for entry in sorted(manifest["keyframes"], key=lambda item: item["frame_index"]):
        if entry.get("status") != "feito" or not entry.get("calibration"):
            continue
        calibrations[int(entry["frame_index"])] = load_calibration(
            manifest_path.parent / entry["calibration"]
        )
    return manifest, calibrations


def load_validation_dataset(path: str | Path) -> ValidationDataset:
    """Load validation clicks from either ``validation_points.json`` or a TA-121 folder."""
    source = Path(path).expanduser()
    if source.is_dir():
        if (source / VALIDATION_FILENAME).is_file():
            source = source / VALIDATION_FILENAME
        elif (source / "manifest.json").is_file():
            return _load_ta121_as_validation(source)
        else:
            raise FileNotFoundError(
                f"Nenhum {VALIDATION_FILENAME} ou manifest.json encontrado em {source}"
            )
    if source.name == "manifest.json":
        return _load_ta121_as_validation(source)

    payload = json.loads(source.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or payload.get("schema_version") != VALIDATION_SCHEMA_VERSION:
        raise ValueError(f"Arquivo de validação inválido ou versão não suportada: {source}")
    video = payload.get("video") or {}
    frames: list[ValidationFrame] = []
    for item in payload.get("frames", []):
        pts: list[ValidationPoint] = []
        for raw_pt in item.get("points", []):
            name = str(raw_pt["name"])
            if name not in FIELD_POINTS:
                raise ValueError(f"Ponto de campo desconhecido na validação: {name}")
            fp = FIELD_POINTS[name]
            px = raw_pt["pixel"]
            pts.append(
                ValidationPoint(
                    name=name,
                    pixel=(float(px[0]), float(px[1])),
                    metre=fp.metre,
                    quality=fp.quality,
                )
            )
        if not pts:
            continue
        frames.append(
            ValidationFrame(
                frame_index=int(item["frame_index"]),
                timestamp_seconds=(
                    None
                    if item.get("timestamp_seconds") is None
                    else float(item["timestamp_seconds"])
                ),
                frame_sha256=item.get("frame_sha256"),
                points=tuple(pts),
            )
        )
    frames.sort(key=lambda fr: fr.frame_index)
    return ValidationDataset(
        source=str(source),
        video_sha256=video.get("sha256"),
        video_frame_count=(None if video.get("frame_count") is None else int(video["frame_count"])),
        video_fps=None if video.get("fps") is None else float(video["fps"]),
        frames=tuple(frames),
    )


def _load_ta121_as_validation(target: Path) -> ValidationDataset:
    manifest_path, manifest = load_manifest(target)
    video = manifest.get("video") or {}
    frames: list[ValidationFrame] = []
    for entry in sorted(manifest["keyframes"], key=lambda item: item["frame_index"]):
        if entry.get("status") != "feito" or not entry.get("calibration"):
            continue
        cal = load_calibration(manifest_path.parent / entry["calibration"])
        pts = tuple(
            ValidationPoint(
                name=pt.name,
                pixel=pt.pixel,
                metre=FIELD_POINTS[pt.name].metre if pt.name in FIELD_POINTS else pt.metre,
                quality=pt.quality,
            )
            for pt in cal.points
        )
        frames.append(
            ValidationFrame(
                frame_index=int(entry["frame_index"]),
                timestamp_seconds=(
                    None
                    if entry.get("timestamp_seconds") is None
                    else float(entry["timestamp_seconds"])
                ),
                frame_sha256=entry.get("frame_sha256"),
                points=pts,
            )
        )
    return ValidationDataset(
        source=str(manifest_path),
        video_sha256=video.get("sha256"),
        video_frame_count=(None if video.get("frame_count") is None else int(video["frame_count"])),
        video_fps=None if video.get("fps") is None else float(video["fps"]),
        frames=tuple(frames),
    )


def evaluate_keyframe_leave_out(
    calibrations: Mapping[int, CalibrationResult],
    *,
    lens: Lens | None = None,
    total_frames: int | None = None,
    target_median: float = DEFAULT_TARGET_MEDIAN_METRES,
    target_max: float = DEFAULT_TARGET_MAX_METRES,
) -> dict[str, Any]:
    """Internal cross-validation on keyframe clicks (leave-one-out & leave-pair-out).

    Fits a homography without the held-out point(s) whenever the remaining subset
    still satisfies ``field_geometry_issues`` (>= 4 non-collinear points). This
    provides a held-out check on existing keyframes without replacing independent
    clicks on unseen landmarks or non-keyframe frames.
    """
    loo_point_rows: list[dict[str, Any]] = []
    lpo_distance_rows: list[dict[str, Any]] = []
    skipped_pairs = 0

    for frame_index, cal in sorted(calibrations.items()):
        phase = classify_clip_phase(frame_index, total_frames)
        inlier_pts = [pt for pt, ok in zip(cal.points, cal.inliers, strict=True) if ok]
        if len(inlier_pts) < 5:
            continue
        by_name = {pt.name: pt for pt in inlier_pts}

        # Leave-one-out point error
        for idx, pt in enumerate(inlier_pts):
            keep = [p for j, p in enumerate(inlier_pts) if j != idx]
            if field_geometry_issues([p.metre for p in keep]):
                continue
            mat = _fit_subset(keep, lens=lens)
            if mat is None:
                continue
            mx, my = _project_pixel(mat, pt.pixel, lens=lens)
            err = float(hypot(mx - pt.metre[0], my - pt.metre[1]))
            if not isfinite(err):
                continue
            loo_point_rows.append(
                {
                    "frame_index": frame_index,
                    "phase": phase,
                    "name": pt.name,
                    "quality": pt.quality,
                    "pixel": [round(float(pt.pixel[0]), 2), round(float(pt.pixel[1]), 2)],
                    "official_metre": [round(pt.metre[0], 3), round(pt.metre[1], 3)],
                    "predicted_metre": [round(mx, 4), round(my, 4)],
                    "error_metres": round(err, 4),
                    "depth_region": classify_point_depth(pt.metre[1]),
                    "side_region": classify_point_side(pt.metre[0]),
                }
            )

        # Leave-pair-out known distances (only 2-point specs whose endpoints were both clicked)
        if len(inlier_pts) < 6:
            continue
        for spec in KNOWN_DISTANCES:
            req = spec.required_points
            if len(req) != 2 or not all(name in by_name for name in req):
                continue
            held = set(req)
            keep = [p for p in inlier_pts if p.name not in held]
            if len(keep) < 4 or field_geometry_issues([p.metre for p in keep]):
                skipped_pairs += 1
                continue
            mat = _fit_subset(keep, lens=lens)
            if mat is None:
                skipped_pairs += 1
                continue
            pa = _project_pixel(mat, by_name[req[0]].pixel, lens=lens)
            pb = _project_pixel(mat, by_name[req[1]].pixel, lens=lens)
            measured = float(hypot(pb[0] - pa[0], pb[1] - pa[1]))
            if not isfinite(measured):
                skipped_pairs += 1
                continue
            signed_err = measured - spec.official_metres
            abs_err = abs(signed_err)
            rel_pct = (abs_err / spec.official_metres) * 100.0
            lpo_distance_rows.append(
                {
                    "frame_index": frame_index,
                    "phase": phase,
                    "id": spec.id,
                    "category": spec.category,
                    "label": spec.label,
                    "required_points": list(req),
                    "official_metres": round(spec.official_metres, 4),
                    "measured_metres": round(measured, 4),
                    "signed_error_metres": round(signed_err, 4),
                    "abs_error_metres": round(abs_err, 4),
                    "rel_error_pct": round(rel_pct, 3),
                    "depth_region": spec.depth_region,
                    "side_region": spec.side_region,
                }
            )

    summary = _summarize_evaluation(
        loo_point_rows,
        lpo_distance_rows,
        target_median=target_median,
        target_max=target_max,
    )
    summary["method"] = "keyframe_internal_leave_out"
    summary["lens_k1"] = 0.0 if lens is None else lens.k1
    summary["skipped_degenerate_pairs"] = skipped_pairs
    return summary


def _fit_subset(
    points: Sequence[CalibrationPoint], *, lens: Lens | None = None
) -> np.ndarray | None:
    pixels = np.asarray([pt.pixel for pt in points], dtype=np.float64)
    metres = np.asarray([pt.metre for pt in points], dtype=np.float64)
    src = pixels if lens is None else lens.undistort(pixels)
    mat, _ = cv2.findHomography(src, metres, method=0)
    if mat is None or not np.isfinite(mat).all() or abs(float(np.linalg.det(mat))) < 1e-12:
        return None
    ws = [float(mat[2, 0] * x + mat[2, 1] * y + mat[2, 2]) for x, y in src]
    if any(not isfinite(w) or abs(w) <= 1e-9 for w in ws) or (min(ws) <= 0.0 < max(ws)):
        return None
    return mat


def evaluate_matrix_orientation(
    matrix: np.ndarray,
    image_size: tuple[int, int],
    *,
    lens: Lens | None = None,
) -> list[str]:
    """Check whether a pixel-to-metre homography is unmirrored and well-oriented.

    Samples visible points on the pitch interior and verifies that x increases to
    the right (dx/du > 0), y increases downward (dy/dv > 0), det(J) > 0, and
    projective depth keeps a single sign across the pitch.
    """
    width, height = int(image_size[0]), int(image_size[1])
    h = _valid_matrix(matrix)
    grid_x = np.linspace(width * 0.15, width * 0.85, 7)
    grid_y = np.linspace(height * 0.15, height * 0.85, 5)
    raw_pts = np.array([(x, y) for y in grid_y for x in grid_x], dtype=np.float64)
    eval_pts = raw_pts if lens is None else lens.undistort(raw_pts)

    on_pitch: list[tuple[float, float]] = []
    for u, v in eval_pts:
        xm, ym = _project_pixel(h, (float(u), float(v)), lens=None)
        if -5.0 <= xm <= FIELD_LENGTH + 5.0 and -5.0 <= ym <= FIELD_WIDTH + 5.0:
            on_pitch.append((float(u), float(v)))
    if not on_pitch:
        return ["nenhum ponto amostral da imagem projeta sobre o campo"]

    ws = [float(h[2, 0] * u + h[2, 1] * v + h[2, 2]) for u, v in on_pitch]
    if any(not isfinite(w) or abs(w) <= 1e-9 for w in ws) or (min(ws) <= 0.0 < max(ws)):
        return ["linha do horizonte atravessa o campo visível (sinal de w inconsistente)"]

    dx_du_vals: list[float] = []
    dy_dv_vals: list[float] = []
    det_vals: list[float] = []
    for u, v in on_pitch:
        jac, _ = homography_jacobian(h, u, v)
        if not np.isfinite(jac).all():
            return ["jacobiano não finito sobre o campo visível"]
        dx_du_vals.append(float(jac[0, 0]))
        dy_dv_vals.append(float(jac[1, 1]))
        det_vals.append(float(jac[0, 0] * jac[1, 1] - jac[0, 1] * jac[1, 0]))

    issues: list[str] = []
    if float(np.median(dx_du_vals)) <= 0.0:
        issues.append("orientação espelhada na horizontal (dx/du <= 0)")
    if float(np.median(dy_dv_vals)) <= 0.0:
        issues.append("orientação espelhada na vertical (dy/dv <= 0)")
    if any(det <= 0.0 for det in det_vals):
        issues.append("determinante do jacobiano não positivo em parte do campo (espelhamento)")
    return issues


def check_orientation_report(
    *,
    calibrations: Mapping[int, CalibrationResult] | None = None,
    camera_calibration: CameraCalibration | None = None,
    image_size: tuple[int, int] | None = None,
) -> dict[str, Any]:
    """Run orientation/mirroring checks across keyframes and per-frame matrices."""
    report: dict[str, Any] = {}
    if calibrations:
        kf_issues: dict[int, list[str]] = {}
        for fi, cal in sorted(calibrations.items()):
            issues = orientation_issues(cal)
            if issues:
                kf_issues[fi] = issues
        report["keyframes"] = {
            "checked": len(calibrations),
            "passed": len(calibrations) - len(kf_issues),
            "failed_frames": kf_issues,
        }
    if camera_calibration is not None:
        size = image_size or (camera_calibration.lens.width, camera_calibration.lens.height)
        cm_issues: dict[int, list[str]] = {}
        checked = 0
        for fi, mat in sorted(camera_calibration.matrices.items()):
            if mat is None:
                continue
            checked += 1
            issues = evaluate_matrix_orientation(mat, size, lens=camera_calibration.lens)
            if issues:
                cm_issues[fi] = issues
        report["camera_motion"] = {
            "checked": checked,
            "passed": checked - len(cm_issues),
            "failed_frames": cm_issues,
        }
    return report


def evaluate_player_speeds(
    camera_calibration: CameraCalibration,
    tracks_payload: Mapping[str, Any],
    *,
    fps: float = 30.0,
    continuity_by_frame: Mapping[int, float | None] | None = None,
    spike_threshold_kmh: float = DEFAULT_SPIKE_THRESHOLD_KMH,
    window_seconds: float = DEFAULT_SPEED_WINDOW_SECONDS,
    min_track_frames: int = DEFAULT_MIN_TRACK_FRAMES,
    field_margin_metres: float = DEFAULT_FIELD_MARGIN_METRES,
) -> dict[str, Any]:
    """Check physical plausibility of projected player speeds and investigate spikes.

    Accepts tracking JSONs with ``frames: [{frame_index, detections: [{track_id,
    class_name, xyxy_px}]}]`` (as emitted by tracking scripts) or ``entities`` with
    pixel boxes. Separates single-frame spikes from sustained windowed sprints and
    cross-references spikes with ``continuity_error_metres`` to distinguish camera
    propagation jumps from detector/tracker jitter.
    """
    if fps <= 0:
        raise ValueError("fps must be positive")
    window_frames = max(1, round(window_seconds * fps))
    person_classes = {"person", "player", "goalkeeper"}

    last_pos: dict[int, tuple[int, float, float]] = {}
    per_track: dict[int, list[tuple[int, float, float]]] = {}
    step_speeds: list[float] = []
    spikes: list[dict[str, Any]] = []

    for frame_entry in tracks_payload.get("frames", []):
        fi = int(frame_entry["frame_index"])
        mat = camera_calibration.matrices.get(fi)
        if mat is None:
            continue
        detections = frame_entry.get("detections") or []
        for det in detections:
            cls_name = str(det.get("class_name", "")).lower()
            if cls_name not in person_classes:
                continue
            tid = det.get("track_id")
            if tid is None:
                continue
            tid_int = int(tid)
            x1, _y1, x2, y2 = (float(v) for v in det["xyxy_px"])
            xm, ym = _project_pixel(mat, ((x1 + x2) / 2.0, y2), lens=camera_calibration.lens)
            if not (
                -field_margin_metres <= xm <= FIELD_LENGTH + field_margin_metres
                and -field_margin_metres <= ym <= FIELD_WIDTH + field_margin_metres
            ):
                continue
            per_track.setdefault(tid_int, []).append((fi, xm, ym))
            if tid_int in last_pos:
                prev_fi, prev_x, prev_y = last_pos[tid_int]
                if fi - prev_fi == 1:
                    step_m = float(hypot(xm - prev_x, ym - prev_y))
                    kmh = step_m * fps * 3.6
                    step_speeds.append(kmh)
                    if kmh > spike_threshold_kmh:
                        cont_m = (
                            None if continuity_by_frame is None else continuity_by_frame.get(fi)
                        )
                        spikes.append(
                            {
                                "track_id": tid_int,
                                "from_frame": prev_fi,
                                "to_frame": fi,
                                "step_metres": round(step_m, 4),
                                "speed_kmh": round(kmh, 2),
                                "continuity_error_metres": (
                                    None if cont_m is None else round(float(cont_m), 4)
                                ),
                                "continuity_equiv_kmh": (
                                    None if cont_m is None else round(float(cont_m) * fps * 3.6, 2)
                                ),
                            }
                        )
            last_pos[tid_int] = (fi, xm, ym)

    window_speeds: list[float] = []
    best_per_track: dict[int, dict[str, Any]] = {}
    for tid, pts in per_track.items():
        if len(pts) < min_track_frames:
            continue
        by_f = {f: (x, y) for f, x, y in pts}
        for f, x, y in pts:
            f2 = f + window_frames
            if f2 not in by_f:
                continue
            x2, y2 = by_f[f2]
            dist_m = float(hypot(x2 - x, y2 - y))
            kmh = (dist_m / (window_frames / fps)) * 3.6
            window_speeds.append(kmh)
            prev_best = best_per_track.get(tid)
            if prev_best is None or kmh > prev_best["speed_kmh"]:
                best_per_track[tid] = {
                    "track_id": tid,
                    "from_frame": f,
                    "to_frame": f2,
                    "distance_metres": round(dist_m, 3),
                    "speed_kmh": round(kmh, 2),
                }

    def _speed_summary(vals: Sequence[float]) -> dict[str, Any] | None:
        if not vals:
            return None
        arr = np.asarray(vals, dtype=np.float64)
        return {
            "count": len(arr),
            "median_kmh": round(float(np.median(arr)), 2),
            "mean_kmh": round(float(np.mean(arr)), 2),
            "p95_kmh": round(float(np.percentile(arr, 95)), 2),
            "p99_kmh": round(float(np.percentile(arr, 99)), 2),
            "max_kmh": round(float(np.max(arr)), 2),
        }

    spikes_sorted = sorted(spikes, key=lambda item: item["speed_kmh"], reverse=True)
    top_tracks = sorted(best_per_track.values(), key=lambda item: item["speed_kmh"], reverse=True)

    # Summarize continuity-implied ground speed over calibrated transitions
    cal_cont_kmh: list[float] = []
    if continuity_by_frame:
        for fi, mat in camera_calibration.matrices.items():
            if mat is None or camera_calibration.matrices.get(fi - 1) is None:
                continue
            err = continuity_by_frame.get(fi)
            if err is not None and isfinite(err):
                cal_cont_kmh.append(float(err) * fps * 3.6)

    return {
        "fps": fps,
        "spike_threshold_kmh": spike_threshold_kmh,
        "window_seconds": window_seconds,
        "window_frames": window_frames,
        "min_track_frames": min_track_frames,
        "tracks_evaluated": len(best_per_track),
        "frame_to_frame": _speed_summary(step_speeds),
        "spikes_above_threshold": len(spikes),
        "spike_rate_pct": (
            round(100.0 * len(spikes) / len(step_speeds), 3) if step_speeds else 0.0
        ),
        "spikes_with_high_continuity_015m": sum(
            1
            for s in spikes
            if s["continuity_error_metres"] is not None and s["continuity_error_metres"] >= 0.15
        ),
        "top_spikes": spikes_sorted[:10],
        "windowed": _speed_summary(window_speeds),
        "top_tracks_windowed": top_tracks[:10],
        "calibrated_continuity_speed": _speed_summary(cal_cont_kmh),
    }


def _frame_mask_from_payload(payload: Mapping[str, Any] | None) -> FrameMask:
    if not payload or not payload.get("frame_mask"):
        return FrameMask()
    raw = payload["frame_mask"]
    roi_raw = raw.get("roi")
    roi = None if roi_raw is None else PixelRect(**roi_raw)
    ignored = tuple(PixelRect(**item) for item in raw.get("ignored", ()))
    return FrameMask(roi=roi, ignored=ignored)


def _camera_config_from_payload(payload: Mapping[str, Any] | None) -> CameraMotionConfig:
    if not payload or not payload.get("config"):
        return CameraMotionConfig()
    return CameraMotionConfig(**payload["config"])


def evaluate_camera_motion_held_out(
    calibration_dir: str | Path,
    *,
    frame_mask: FrameMask | None = None,
    config: CameraMotionConfig | None = None,
    target_median: float = DEFAULT_TARGET_MEDIAN_METRES,
    target_max: float = DEFAULT_TARGET_MAX_METRES,
) -> dict[str, Any]:
    """Leave-one-keyframe-out validation of ``camera_motion`` on real keyframe clicks.

    Each keyframe is removed from the reference set (and from ``k1`` estimation);
    its propagated matrix is estimated strictly from the remaining keyframes and
    evaluated on all of that keyframe's own clicked points and known distances.
    """
    if config is not None and config.propagation_method != "orb_keyframe":
        raise ValueError(
            "Leave-one-keyframe-out disponível apenas para orb_keyframe; "
            "use quadros independentes para ground_flow"
        )
    manifest, calibrations = load_keyframe_calibrations(calibration_dir)
    _, estimator, keyframes = load_keyframes(
        calibration_dir, frame_mask or FrameMask(), config or CameraMotionConfig()
    )
    total_frames = (manifest.get("video") or {}).get("frame_count")

    pt_rows: list[dict[str, Any]] = []
    dist_rows: list[dict[str, Any]] = []
    uncalibrated_frames: list[int] = []
    extrapolated_frames: list[int] = []

    for held in keyframes:
        remaining = [k for k in keyframes if k.frame_index != held.frame_index]
        model = estimator
        if estimator.config.lens_k1 is None:
            k1 = estimator.estimate_lens_k1([k.features for k in remaining])
            if k1 != estimator.lens.k1:
                model = copy.copy(estimator)
                model.lens = Lens(*estimator.image_size, k1)
                remaining = [
                    replace(
                        k,
                        matrix=_fit_clicks(
                            model.lens, k.clicked_pixels, k.clicked_metres, k.inliers
                        ),
                    )
                    for k in remaining
                ]
        result = model.estimate(held.frame_index, held.target_features or held.features, remaining)
        if len(result.sides) < 2:
            extrapolated_frames.append(held.frame_index)
        if result.matrix is None:
            uncalibrated_frames.append(held.frame_index)
            continue
        cal = calibrations[held.frame_index]
        vpoints = [
            ValidationPoint(
                name=pt.name,
                pixel=pt.pixel,
                metre=FIELD_POINTS[pt.name].metre if pt.name in FIELD_POINTS else pt.metre,
                quality=pt.quality,
            )
            for pt in cal.points
        ]
        f_pts, f_dists, _ = evaluate_frame_points(
            held.frame_index,
            result.matrix,
            vpoints,
            lens=model.lens,
            excluded_point_names=(),
            total_frames=total_frames,
        )
        pt_rows.extend(f_pts)
        dist_rows.extend(f_dists)

    summary = _summarize_evaluation(
        pt_rows,
        dist_rows,
        target_median=target_median,
        target_max=target_max,
    )
    summary["method"] = "camera_motion_leave_one_keyframe_out"
    summary["keyframes_evaluated"] = [
        k.frame_index for k in keyframes if k.frame_index not in uncalibrated_frames
    ]
    summary["uncalibrated_keyframes"] = uncalibrated_frames
    summary["extrapolated_keyframes"] = extrapolated_frames
    return summary


def evaluate_session_annotations(
    camera: CameraCalibration,
    payload: Mapping[str, Any],
    *,
    camera_payload: Mapping[str, Any],
    camera_sha256: str,
    independent: Mapping[str, Any] | None,
    fps: float,
) -> dict[str, Any]:
    """Audit saved raw clicks without fitting, filling gaps or smoothing speeds.

    This explicit session gate supplements the general distance validator. A
    successful aggregate statistic never hides a missing frame or a bad pair.
    Visual acceptance is bound to the exact camera JSON, not a previous run.
    """
    if payload.get("video_sha256") != camera_payload.get("video_sha256"):
        raise ValueError("As anotações da sessão pertencem a outro vídeo")
    matrices = camera.matrices
    indices = sorted(matrices)
    if not indices or fps <= 0:
        raise ValueError("Sessão sem quadros ou FPS válido")
    missing = [i for i in range(1, indices[-1] + 1) if matrices.get(i) is None]
    longest, run = 0, 0
    for i in range(1, indices[-1] + 1):
        run = run + 1 if matrices.get(i) is None else 0
        longest = max(longest, run)
    coverage = 100 * (indices[-1] - len(missing)) / indices[-1]
    distances = []
    for number, row in enumerate(payload.get("distances", []), 1):
        fi = int(row["frame_index"])
        names, pixels = row["points"], row["pixels"]
        if len(names) != 2 or len(pixels) != 2:
            raise ValueError("Cada medida precisa de dois pontos e dois pixels")
        if any(name not in FIELD_POINTS for name in names):
            raise ValueError("Ponto de distância desconhecido")
        pts = [
            ValidationPoint(name, tuple(pixel), FIELD_POINTS[name].metre)
            for name, pixel in zip(names, pixels, strict=True)
        ]
        if not np.isfinite(np.asarray(pixels, dtype=float)).all():
            raise ValueError("Pixel não finito nas medidas")
        item = {"frame_index": fi, "region": row.get("region"), "passed": False}
        if matrices.get(fi) is None:
            item["reason"] = "quadro sem calibração"
        else:
            spec = _spec(str(number), "sessao", " / ".join(names), names[0], names[1])
            if spec.official_metres <= 0:
                raise ValueError("Distância oficial deve ser positiva")
            _, measured, _ = evaluate_frame_points(
                fi, matrices[fi], pts, lens=camera.lens, specs=[spec], total_frames=indices[-1]
            )
            item.update(measured[0])
            item["passed"] = item["rel_error_pct"] <= 5.0
        distances.append(item)
    trajectory = payload.get("trajectory") or {}
    first, last = int(trajectory.get("start_frame", 0)), int(trajectory.get("end_frame", -1))
    samples = trajectory.get("samples") or []
    frames = [int(s["frame_index"]) for s in samples]
    consecutive = first >= 1 and frames == list(range(first, last + 1)) and last - first >= fps
    track_frames = []
    for sample in samples:
        x, y = (float(v) for v in sample["pixel"])
        if not np.isfinite([x, y]).all():
            raise ValueError("Pixel não finito na trajetória")
        # Minimal box preserves the annotated foot point exactly. These are
        # manual measurements, never represented as detector output.
        track_frames.append(
            {
                "frame_index": int(sample["frame_index"]),
                "detections": [
                    {"track_id": 1, "class_name": "player", "xyxy_px": [x - 0.5, y - 1, x + 0.5, y]}
                ],
            }
        )
    continuity = {
        int(row["frame_index"]): row.get("continuity_error_metres")
        for row in camera_payload.get("frames", [])
    }
    speeds = evaluate_player_speeds(
        camera, {"frames": track_frames}, fps=fps, continuity_by_frame=continuity
    )
    missing_trajectory = [i for i in frames if matrices.get(i) is None]
    points_by_frame = ((independent or {}).get("points") or {}).get("by_frame") or {}
    independent_complete = (
        independent is not None
        and not independent.get("uncalibrated_validation_frames")
        and not independent.get("skipped_keyframes")
        and len(points_by_frame) >= 6
        and all(
            row.get("count", 0) >= 6 and row["median_metres"] <= 1.0 and row["max_metres"] <= 2.0
            for row in points_by_frame.values()
        )
    )
    phases = {classify_clip_phase(int(r["frame_index"]), indices[-1]) for r in distances}
    regions_by_phase = {
        phase: {
            r.get("region")
            for r in distances
            if classify_clip_phase(int(r["frame_index"]), indices[-1]) == phase
        }
        for phase in phases
    }
    review_frames = [
        int(r["frame_index"])
        for r in payload.get("orientation_reviews", [])
        if r.get("accepted") is True and r.get("camera_sha256") == camera_sha256
    ]
    review_phases = {
        classify_clip_phase(i, indices[-1]) for i in review_frames if matrices.get(i) is not None
    }
    criteria = {
        "coverage_at_least_95_pct": coverage >= 95,
        "longest_gap_at_most_0_5_s": longest / fps <= 0.5,
        "six_independent_frames_within_1m_median_2m_max": independent_complete,
        "nine_distances_each_within_5_pct": len(distances) >= 9
        and all(r["passed"] for r in distances),
        "near_and_far_at_start_middle_end": len(regions_by_phase) == 3
        and all({"near", "far"} <= regions for regions in regions_by_phase.values()),
        "continuous_trajectory_at_least_1_s": consecutive
        and not missing_trajectory
        and (speeds.get("frame_to_frame") or {}).get("count") == len(samples) - 1,
        "no_unresolved_raw_speed_over_40_kmh": bool(speeds.get("frame_to_frame"))
        and speeds["spikes_above_threshold"] == 0,
        "orientation_reviews_match_current_camera": len(review_phases) == 3,
    }
    return {
        "passed": all(criteria.values()),
        "criteria": criteria,
        "coverage_pct": round(coverage, 3),
        "longest_gap_seconds": round(longest / fps, 4),
        "uncalibrated_frames": missing,
        "distances": distances,
        "trajectory_missing_frames": missing_trajectory,
        "trajectory_speeds": speeds,
        "orientation_review_frames": review_frames,
        "spike_review_notes": payload.get("spike_review_notes", []),
        "lens_note": (
            "k1=0 is an assumption when lens estimation is inconclusive; "
            "not proof of zero distortion."
        ),
        "scope": (
            "Session checks only; full-video visual review and data provenance "
            "must also be reviewed."
        ),
    }


def evaluate_calibration(
    *,
    calibration_dir: str | Path | None = None,
    camera_calibration_path: str | Path | None = None,
    validation_path: str | Path | None = None,
    video_path: str | Path | None = None,
    tracks_path: str | Path | None = None,
    annotations_path: str | Path | None = None,
    overlay_dir: str | Path | None = None,
    include_held_out_keyframes: bool = False,
    target_median: float = DEFAULT_TARGET_MEDIAN_METRES,
    target_max: float = DEFAULT_TARGET_MAX_METRES,
) -> dict[str, Any]:
    """Run full TA-59 calibration validation and return a structured report."""
    if calibration_dir is None and camera_calibration_path is None:
        raise ValueError("Informe --calibration e/ou --camera-calibration")

    video_hash = sha256_file(Path(video_path).expanduser()) if video_path is not None else None
    manifest: dict[str, Any] | None = None
    calibrations: dict[int, CalibrationResult] = {}
    total_frames: int | None = None
    fps: float = 30.0
    image_size: tuple[int, int] | None = None

    if calibration_dir is not None:
        manifest, calibrations = load_keyframe_calibrations(calibration_dir)
        vid = manifest.get("video") or {}
        if video_hash is not None and vid.get("sha256") and vid["sha256"] != video_hash:
            raise ValueError("O vídeo informado não corresponde ao manifesto de calibração")
        total_frames = vid.get("frame_count")
        fps = float(vid.get("fps", fps))
        if vid.get("width") and vid.get("height"):
            image_size = (int(vid["width"]), int(vid["height"]))

    camera_cal: CameraCalibration | None = None
    camera_payload: dict[str, Any] | None = None
    keyframe_indices: set[int] = set(calibrations.keys())
    continuity_by_frame: dict[int, float | None] = {}

    if camera_calibration_path is not None:
        cam_path = Path(camera_calibration_path).expanduser()
        camera_payload = json.loads(cam_path.read_text(encoding="utf-8"))
        camera_cal = load_camera_calibration(cam_path, video_path=video_path)
        keyframe_indices.update(
            int(i) for i in camera_payload.get("summary", {}).get("keyframes", ())
        )
        total_frames = total_frames or len(camera_cal.matrices)
        if camera_payload.get("video", {}).get("fps"):
            fps = float(camera_payload["video"]["fps"])
        image_size = image_size or (camera_cal.lens.width, camera_cal.lens.height)
        for rec in camera_payload.get("frames", []):
            continuity_by_frame[int(rec["frame_index"])] = rec.get("continuity_error_metres")

    dataset: ValidationDataset | None = None
    if validation_path is not None:
        dataset = load_validation_dataset(validation_path)
        if video_hash is not None and dataset.video_sha256 and dataset.video_sha256 != video_hash:
            raise ValueError("Os cliques de validação pertencem a outro vídeo")
        if (
            camera_payload is not None
            and dataset.video_sha256
            and camera_payload.get("video_sha256")
            and dataset.video_sha256 != camera_payload["video_sha256"]
        ):
            raise ValueError("Os cliques de validação pertencem a outro vídeo (camera_motion)")
        total_frames = total_frames or dataset.video_frame_count

    report: dict[str, Any] = {
        "schema_version": VALIDATION_SCHEMA_VERSION,
        "targets": {
            "median_metres": target_median,
            "max_metres": target_max,
        },
        "inputs": {
            "calibration_dir": None if calibration_dir is None else str(calibration_dir),
            "camera_calibration": (
                None if camera_calibration_path is None else str(camera_calibration_path)
            ),
            "validation": None if validation_path is None else str(validation_path),
            "video": None if video_path is None else str(video_path),
            "tracks": None if tracks_path is None else str(tracks_path),
        },
        "lens": None if camera_cal is None else asdict(camera_cal.lens),
    }

    # 1. Keyframe single-frame validation on independent (unseen) validation clicks
    if calibrations and dataset is not None:
        kf_pt_rows: list[dict[str, Any]] = []
        kf_dist_rows: list[dict[str, Any]] = []
        kf_undist_pt_rows: list[dict[str, Any]] = []
        kf_undist_dist_rows: list[dict[str, Any]] = []
        excluded_report: dict[int, list[str]] = {}
        matched_keyframes: list[int] = []

        for vframe in dataset.frames:
            if vframe.frame_index not in calibrations:
                continue
            matched_keyframes.append(vframe.frame_index)
            cal = calibrations[vframe.frame_index]
            used_names = [pt.name for pt in cal.points]
            pts_r, dists_r, excl = evaluate_frame_points(
                vframe.frame_index,
                cal.matrix,
                vframe.points,
                lens=None,
                excluded_point_names=used_names,
                total_frames=total_frames,
            )
            kf_pt_rows.extend(pts_r)
            kf_dist_rows.extend(dists_r)
            if excl:
                excluded_report[vframe.frame_index] = excl

            if camera_cal is not None and camera_cal.matrices.get(vframe.frame_index) is not None:
                mat_u = camera_cal.matrices[vframe.frame_index]
                assert mat_u is not None
                pts_u, dists_u, _ = evaluate_frame_points(
                    vframe.frame_index,
                    mat_u,
                    vframe.points,
                    lens=camera_cal.lens,
                    excluded_point_names=used_names,
                    total_frames=total_frames,
                )
                kf_undist_pt_rows.extend(pts_u)
                kf_undist_dist_rows.extend(dists_u)

        report["single_frame_independent"] = {
            "matched_keyframes": matched_keyframes,
            "excluded_calibration_points": excluded_report,
            "raw_homography_k1_0": _summarize_evaluation(
                kf_pt_rows,
                kf_dist_rows,
                target_median=target_median,
                target_max=target_max,
            ),
            "undistorted_keyframe_matrix": (
                None
                if not kf_undist_pt_rows and not kf_undist_dist_rows
                else _summarize_evaluation(
                    kf_undist_pt_rows,
                    kf_undist_dist_rows,
                    target_median=target_median,
                    target_max=target_max,
                )
            ),
        }

    # 2. Internal leave-one-out / leave-pair-out on keyframe clicks (always available)
    if calibrations:
        report["keyframe_leave_out_raw"] = evaluate_keyframe_leave_out(
            calibrations,
            lens=None,
            total_frames=total_frames,
            target_median=target_median,
            target_max=target_max,
        )
        if camera_cal is not None and camera_cal.lens.k1 != 0.0:
            report["keyframe_leave_out_undistorted"] = evaluate_keyframe_leave_out(
                calibrations,
                lens=camera_cal.lens,
                total_frames=total_frames,
                target_median=target_median,
                target_max=target_max,
            )

    # 2b. Optional leave-one-keyframe-out propagation validation via camera_motion
    if include_held_out_keyframes and calibration_dir is not None:
        report["camera_motion_held_out_keyframes"] = evaluate_camera_motion_held_out(
            calibration_dir,
            frame_mask=_frame_mask_from_payload(camera_payload),
            config=_camera_config_from_payload(camera_payload),
            target_median=target_median,
            target_max=target_max,
        )

    # 3. Across-clip camera_motion validation on non-keyframe validation clicks
    if camera_cal is not None and dataset is not None:
        clip_pt_rows: list[dict[str, Any]] = []
        clip_dist_rows: list[dict[str, Any]] = []
        evaluated_frames: list[int] = []
        skipped_keyframes: list[int] = []
        uncalibrated_validation_frames: list[int] = []

        for vframe in dataset.frames:
            if vframe.frame_index in keyframe_indices:
                skipped_keyframes.append(vframe.frame_index)
                continue
            if vframe.frame_index not in camera_cal.matrices:
                raise ValueError(
                    f"Quadro de validação {vframe.frame_index} fora do intervalo da calibração"
                )
            mat = camera_cal.matrices[vframe.frame_index]
            if mat is None:
                uncalibrated_validation_frames.append(vframe.frame_index)
                continue
            evaluated_frames.append(vframe.frame_index)
            pts_r, dists_r, _ = evaluate_frame_points(
                vframe.frame_index,
                mat,
                vframe.points,
                lens=camera_cal.lens,
                excluded_point_names=(),
                total_frames=total_frames,
            )
            clip_pt_rows.extend(pts_r)
            clip_dist_rows.extend(dists_r)

        clip_summary = _summarize_evaluation(
            clip_pt_rows,
            clip_dist_rows,
            target_median=target_median,
            target_max=target_max,
        )
        clip_summary["evaluated_non_keyframes"] = evaluated_frames
        clip_summary["skipped_keyframes"] = skipped_keyframes
        clip_summary["uncalibrated_validation_frames"] = uncalibrated_validation_frames
        report["camera_motion_independent"] = clip_summary

    # 4. Orientation / mirroring checks
    report["orientation"] = check_orientation_report(
        calibrations=calibrations if calibrations else None,
        camera_calibration=camera_cal,
        image_size=image_size,
    )

    # 5. Optional visual overlay export for mirroring verification (beginning / middle / end)
    if overlay_dir is not None and video_path is not None and (camera_cal or calibrations):
        report["visual_overlays"] = export_mirror_check_overlays(
            video_path,
            overlay_dir,
            camera_calibration=camera_cal,
            calibrations=calibrations if calibrations else None,
            frame_indices=_choose_overlay_frames(dataset, camera_cal, calibrations),
        )

    # 6. Optional player speed plausibility & propagation-spike check
    if tracks_path is not None and camera_cal is not None:
        tracks_payload = json.loads(Path(tracks_path).expanduser().read_text(encoding="utf-8"))
        report["player_speeds"] = evaluate_player_speeds(
            camera_cal,
            tracks_payload,
            fps=fps,
            continuity_by_frame=continuity_by_frame,
        )

    if annotations_path is not None:
        if camera_cal is None or camera_payload is None:
            raise ValueError("--annotations requer --camera-calibration")
        annotations = json.loads(Path(annotations_path).expanduser().read_text(encoding="utf-8"))
        report["session_acceptance"] = evaluate_session_annotations(
            camera_cal,
            annotations,
            camera_payload=camera_payload,
            camera_sha256=sha256_file(Path(camera_calibration_path).expanduser()),
            independent=report.get("camera_motion_independent"),
            fps=fps,
        )

    return report


def _choose_overlay_frames(
    dataset: ValidationDataset | None,
    camera_cal: CameraCalibration | None,
    calibrations: Mapping[int, CalibrationResult],
) -> list[int]:
    if dataset is not None and len(dataset.frames) >= 3:
        indices = [fr.frame_index for fr in dataset.frames]
        return [indices[0], indices[len(indices) // 2], indices[-1]]
    if camera_cal is not None:
        valid = sorted(fi for fi, mat in camera_cal.matrices.items() if mat is not None)
        if len(valid) >= 3:
            return [valid[0], valid[len(valid) // 2], valid[-1]]
        return valid
    keys = sorted(calibrations.keys())
    if len(keys) >= 3:
        return [keys[0], keys[len(keys) // 2], keys[-1]]
    return keys


def export_mirror_check_overlays(
    video_path: str | Path,
    output_dir: str | Path,
    *,
    camera_calibration: CameraCalibration | None = None,
    calibrations: Mapping[int, CalibrationResult] | None = None,
    frame_indices: Sequence[int],
) -> list[dict[str, Any]]:
    """Save pitch-overlay images with the red (0,0) marker for mirroring checks."""
    dest = Path(output_dir).expanduser()
    dest.mkdir(parents=True, exist_ok=True)
    targets = set(int(i) for i in frame_indices)
    saved: list[dict[str, Any]] = []
    if not targets:
        return saved

    with open_frames(video_path) as stream:
        for fi, frame in stream:
            if fi not in targets:
                continue
            if camera_calibration is not None and camera_calibration.matrices.get(fi) is not None:
                mat = camera_calibration.matrices[fi]
                assert mat is not None
                overlay = draw_overlay(frame, mat, camera_calibration.lens)
                source_kind = "camera_motion"
            elif calibrations is not None and fi in calibrations:
                overlay = draw_field_overlay(frame, calibrations[fi].matrix)
                source_kind = "keyframe"
            else:
                continue
            out_path = dest / f"mirror_check_frame_{fi:06d}.jpg"
            if not cv2.imwrite(str(out_path), overlay):
                raise OSError(f"Não foi possível salvar sobreposição em {out_path}")
            saved.append({"frame_index": fi, "source": source_kind, "path": str(out_path)})
            if len(saved) == len(targets):
                break
    return saved


def _fmt_metres(value: float | None) -> str:
    if value is None:
        return "—"
    return f"{value:.3f} m".replace(".", ",")


def _fmt_pct(value: float | None) -> str:
    if value is None:
        return "—"
    return f"{value:.2f}%".replace(".", ",")


def _fmt_pass(flag: bool | None) -> str:
    if flag is None:
        return "—"
    return "Sim" if flag else "**Não**"


def _render_distance_table(
    title: str,
    groups: Mapping[str, Mapping[str, Any]],
    labels: Mapping[str, str] | None = None,
) -> list[str]:
    if not groups:
        return []
    lines = [
        f"#### {title}",
        "",
        "| Grupo | N | Mediana | Média | Máximo | Erro % (med / máx) | Meta (≤1 / ≤2 m) |",
        "| --- | ---: | ---: | ---: | ---: | ---: | :---: |",
    ]
    for key, stats in groups.items():
        name = labels.get(key, str(key)) if labels else str(key)
        rel = f"{_fmt_pct(stats['median_rel_pct'])} / {_fmt_pct(stats['max_rel_pct'])}"
        lines.append(
            f"| {name} | {stats['count']} | {_fmt_metres(stats['median_metres'])} | "
            f"{_fmt_metres(stats['mean_metres'])} | {_fmt_metres(stats['max_metres'])} | "
            f"{rel} | {_fmt_pass(stats['meets_targets'])} |"
        )
    lines.append("")
    return lines


def _render_point_table(
    title: str,
    groups: Mapping[str, Mapping[str, Any]],
    labels: Mapping[str, str] | None = None,
) -> list[str]:
    if not groups:
        return []
    lines = [
        f"#### {title}",
        "",
        "| Grupo | N | Mediana | Média | Máximo | Meta (≤1 / ≤2 m) |",
        "| --- | ---: | ---: | ---: | ---: | :---: |",
    ]
    for key, stats in groups.items():
        name = labels.get(key, str(key)) if labels else str(key)
        lines.append(
            f"| {name} | {stats['count']} | {_fmt_metres(stats['median_metres'])} | "
            f"{_fmt_metres(stats['mean_metres'])} | {_fmt_metres(stats['max_metres'])} | "
            f"{_fmt_pass(stats['meets_targets'])} |"
        )
    lines.append("")
    return lines


def format_markdown_report(report: Mapping[str, Any]) -> str:
    """Format a TA-59 validation report as Markdown tables."""
    lines: list[str] = ["## Relatório de validação da calibração (TA-59)", ""]
    targets = report.get("targets", {})
    target_med = f"{targets.get('median_metres', 1.0):.1f}".replace(".", ",")
    target_mx = f"{targets.get('max_metres', 2.0):.1f}".replace(".", ",")
    lines.append(f"Meta do projeto: mediana ≤ {target_med} m e máximo ≤ {target_mx} m.")
    lines.append("")

    def _emit_section(heading: str, section: Mapping[str, Any]) -> None:
        dist = section["distances"]
        pts = section["points"]
        lines.append(f"### {heading}")
        lines.append("")
        if dist["overall"]:
            ov = dist["overall"]
            lines.append(
                f"- **Distâncias conhecidas ({ov['count']} medidas):** mediana "
                f"**{_fmt_metres(ov['median_metres'])}**, média "
                f"{_fmt_metres(ov['mean_metres'])}, máximo "
                f"**{_fmt_metres(ov['max_metres'])}** "
                f"(erro relativo mediano {_fmt_pct(ov['median_rel_pct'])}, "
                f"máximo {_fmt_pct(ov['max_rel_pct'])}) — "
                f"meta atingida: {_fmt_pass(dist['meets_targets'])}."
            )
        if pts["overall"]:
            pov = pts["overall"]
            lines.append(
                f"- **Posição de pontos / deriva ({pov['count']} pontos):** mediana "
                f"**{_fmt_metres(pov['median_metres'])}**, média "
                f"{_fmt_metres(pov['mean_metres'])}, máximo "
                f"**{_fmt_metres(pov['max_metres'])}** — "
                f"meta atingida: {_fmt_pass(pts['meets_targets'])}."
            )
        tangency = section.get("tangency", {})
        for key, label in (
            ("points", "Pontos de tangência"),
            ("distances", "Distâncias com tangência"),
        ):
            if stats := tangency.get(key, {}).get("overall"):
                lines.append(
                    f"- **{label} ({stats['count']}, fora do veredito):** mediana "
                    f"{_fmt_metres(stats['median_metres'])}, média "
                    f"{_fmt_metres(stats['mean_metres'])}, máximo "
                    f"{_fmt_metres(stats['max_metres'])}."
                )
        lines.append("")
        lines.extend(
            _render_distance_table("Por tipo de distância", dist["by_category"], CATEGORY_LABELS)
        )
        lines.extend(
            _render_distance_table(
                "Por distância da câmera (profundidade)",
                dist["by_depth_region"],
                DEPTH_REGION_LABELS,
            )
        )
        lines.extend(
            _render_distance_table(
                "Por lado do campo (esquerda / direita)",
                dist["by_side_region"],
                SIDE_REGION_LABELS,
            )
        )
        lines.extend(_render_distance_table("Por trecho do clipe", dist["by_phase"], PHASE_LABELS))
        lines.extend(
            _render_point_table(
                "Erro de posição de pontos por profundidade",
                pts["by_depth_region"],
                DEPTH_REGION_LABELS,
            )
        )
        lines.extend(
            _render_point_table(
                "Erro de posição de pontos por lado do campo",
                pts["by_side_region"],
                SIDE_REGION_LABELS,
            )
        )
        if dist["worst_cases"]:
            lines.append("#### Piores casos (distâncias)")
            lines.append("")
            lines.append("| Quadro | Medida | Oficial | Medido | Erro | Erro % | Região |")
            lines.append("| ---: | --- | ---: | ---: | ---: | ---: | --- |")
            for row in dist["worst_cases"][:8]:
                reg = f"{row['depth_region']} / {row['side_region']}"
                lines.append(
                    f"| {row['frame_index']} | {row['label']} | "
                    f"{_fmt_metres(row['official_metres'])} | "
                    f"{_fmt_metres(row['measured_metres'])} | "
                    f"{_fmt_metres(row['abs_error_metres'])} | "
                    f"{_fmt_pct(row['rel_error_pct'])} | {reg} |"
                )
            lines.append("")

    if "single_frame_independent" in report:
        sf = report["single_frame_independent"]
        _emit_section(
            "Quadro-chave (calibração por quadro, pontos fora do ajuste — homografia bruta)",
            sf["raw_homography_k1_0"],
        )
        if sf.get("undistorted_keyframe_matrix"):
            _emit_section(
                "Quadro-chave (pontos fora do ajuste — matriz com correção de lente k1)",
                sf["undistorted_keyframe_matrix"],
            )

    if "camera_motion_independent" in report:
        _emit_section(
            "Ao longo do clipe (camera_motion em quadros fora dos quadros-chave)",
            report["camera_motion_independent"],
        )

    if "camera_motion_held_out_keyframes" in report:
        _emit_section(
            "Ao longo do clipe (camera_motion leave-one-keyframe-out nos cliques reais)",
            report["camera_motion_held_out_keyframes"],
        )

    if "keyframe_leave_out_raw" in report:
        _emit_section(
            "Validação cruzada interna nos quadros-chave (leave-one-out / leave-pair-out)",
            report["keyframe_leave_out_raw"],
        )

    orient = report.get("orientation") or {}
    if orient:
        lines.append("### Verificação de orientação (espelhamento)")
        lines.append("")
        for key, item in orient.items():
            lines.append(
                f"- `{key}`: **{item['passed']}/{item['checked']}** quadros com orientação "
                "consistente (`dx/du > 0`, `dy/dv > 0`, `det(J) > 0`)."
            )
        lines.append("")

    speeds = report.get("player_speeds")
    if speeds:
        lines.append("### Sanidade de velocidade de jogadores")
        lines.append("")
        win = speeds.get("windowed")
        f2f = speeds.get("frame_to_frame")
        if win:
            lines.append(
                f"- **Velocidade em janela de {speeds['window_seconds']:.1f} s** "
                f"({speeds['tracks_evaluated']} trilhas ≥ {speeds['min_track_frames']} quadros): "
                f"mediana {win['median_kmh']:.1f} km/h, p95 {win['p95_kmh']:.1f} km/h, "
                f"p99 {win['p99_kmh']:.1f} km/h, máximo **{win['max_kmh']:.1f} km/h**."
            )
        if f2f:
            lines.append(
                f"- **Passo quadro a quadro:** mediana {f2f['median_kmh']:.1f} km/h, "
                f"p95 {f2f['p95_kmh']:.1f} km/h, p99 {f2f['p99_kmh']:.1f} km/h, "
                f"máximo {f2f['max_kmh']:.1f} km/h; picos > "
                f"{speeds['spike_threshold_kmh']:.0f} km/h: "
                f"{speeds['spikes_above_threshold']} ({speeds['spike_rate_pct']:.2f}%), "
                f"dos quais {speeds['spikes_with_high_continuity_015m']} coincidem com "
                "continuidade ≥ 0,15 m."
            )
        lines.append("")

    if session := report.get("session_acceptance"):
        lines.extend(
            [
                "### Aceite da sessão",
                "",
                f"Resultado: {'APROVADO' if session['passed'] else 'PENDENTE'}.",
                f"Cobertura: {session['coverage_pct']}%; "
                f"maior lacuna: {session['longest_gap_seconds']} s.",
                "",
            ]
        )
        for name, passed in session["criteria"].items():
            lines.append(f"- {'PASS' if passed else 'PENDENTE'}: {name}")
        lines.extend(["", session["lens_note"], session["scope"], ""])
    return "\n".join(lines).rstrip() + "\n"


def _write_json_atomic(destination: Path, payload: Mapping[str, Any]) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    content = json.dumps(payload, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=".val-", suffix=".tmp", dir=destination.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, destination)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise


def _parse_validation_points_input(
    raw: str, *, default_names: Sequence[str] | None = None
) -> list[str]:
    text = raw.strip()
    if not text:
        if default_names:
            names = list(default_names)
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
        raise ValueError("Cada ponto do campo só pode ser escolhido uma vez no mesmo quadro")
    if len(names) < 2:
        raise ValueError("Escolha pelo menos 2 pontos para medir uma distância")
    return names


def _parse_frame_points_arg(entries: Sequence[str]) -> dict[int, list[str]]:
    parsed: dict[int, list[str]] = {}
    for raw in entries:
        if ":" not in raw:
            raise ValueError(
                f"Use o formato QUADRO:p1,p2,... em --frame-points (recebido: {raw!r})"
            )
        frame_raw, pts_raw = raw.split(":", 1)
        try:
            frame_index = int(frame_raw)
        except ValueError as error:
            raise ValueError(f"Quadro inválido em --frame-points: {frame_raw!r}") from error
        if frame_index < 1 or frame_index in parsed:
            raise ValueError(f"Quadro inválido ou repetido em --frame-points: {frame_index}")
        parsed[frame_index] = _parse_validation_points_input(pts_raw)
    return parsed


def _draw_validation_clicks(
    image: np.ndarray, names: Sequence[str], clicks: Sequence[tuple[float, float]]
) -> np.ndarray:
    output = image.copy()
    height, width = output.shape[:2]
    for idx, (name, (ox, oy)) in enumerate(zip(names, clicks, strict=True), start=1):
        px, py = round(ox), round(oy)
        if not (0 <= px < width and 0 <= py < height):
            continue
        cv2.circle(output, (px, py), 6, (0, 0, 0), -1, cv2.LINE_AA)
        cv2.circle(output, (px, py), 4, (0, 255, 0), -1, cv2.LINE_AA)
        cv2.drawMarker(output, (px, py), (0, 0, 0), cv2.MARKER_CROSS, 12, 1)
        num = NAME_TO_INDEX.get(name, idx)
        label = ascii_text(f"#{num} {name}")
        (tw, th), baseline = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)
        tx = min(max(px + 9, 4), max(4, width - tw - 8))
        ty = min(max(py - 8, th + 6), max(th + 6, height - baseline - 6))
        cv2.rectangle(
            output, (tx - 3, ty - th - 3), (tx + tw + 3, ty + baseline + 2), (18, 18, 18), -1
        )
        cv2.putText(
            output, label, (tx, ty), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 0), 1, cv2.LINE_AA
        )
    return output


def _default_review_clicks(
    review_img: np.ndarray,
    header: str,
    count: int,
    max_display: tuple[int, int] | None,
) -> str:
    return show_zoomable_window_and_wait(
        "TaticAnalytics - Conferir cliques de validacao",
        review_img,
        [
            f"{header} | {count} pontos marcados (sem sobreposicao de calibracao)",
            "ENTER: salvar | Roda/+/-: zoom | R: refazer | C: trocar pontos | P: pular | ESC: sair",
        ],
        {
            10: "accept",
            13: "accept",
            ord("r"): "redo",
            ord("R"): "redo",
            ord("c"): "change",
            ord("C"): "change",
            ord("p"): "skip",
            ord("P"): "skip",
            27: "quit",
        },
        max_display_size=max_display,
        bg_color=(20, 75, 25),
        text_color=(255, 255, 255),
    )


def collect_validation_clicks(
    video_path: str | Path,
    output_dir: str | Path,
    *,
    frames: Sequence[int],
    frame_points: Mapping[int, Sequence[str]] | None = None,
    calibration_dir: str | Path | None = None,
    overwrite_frames: bool = False,
    prompt_fn: Callable[[str], str] = input,
    collect_fn: Callable[..., Any] = collect_clicks,
    review_fn: Callable[
        [np.ndarray, str, int, tuple[int, int] | None], str
    ] = _default_review_clicks,
    viewer_factory: Callable[
        [np.ndarray, str, np.ndarray], AbstractContextManager[Any]
    ] = LiveSelectionViewer,
) -> Path:
    """Interactively collect independent validation clicks and save atomically.

    Unlike ``keyframes.py calibrate``, this collector accepts any number of points
    (>= 2) per frame and does not fit or display any calibration homography, so
    validation clicks remain strictly independent of the model being evaluated.
    """
    dest_dir = Path(output_dir).expanduser()
    json_path = dest_dir / VALIDATION_FILENAME
    if (dest_dir / "manifest.json").exists():
        raise ValueError(f"Pasta de saída contém manifest.json de calibração: {dest_dir}")
    _ensure_no_output_collision(
        [json_path],
        [Path(video_path), Path(calibration_dir) if calibration_dir is not None else None],
    )
    metadata = inspect_video(video_path)
    indices = select_keyframe_indices(metadata.reported_frame_count, frames=frames)
    video_hash = sha256_file(metadata.path)

    excluded_by_frame: dict[int, set[str]] = {}
    if calibration_dir is not None:
        _, kf_cals = load_keyframe_calibrations(calibration_dir)
        for fi, cal in kf_cals.items():
            excluded_by_frame[fi] = {pt.name for pt in cal.points}

    dest_dir.mkdir(parents=True, exist_ok=True)
    existing_by_frame: dict[int, dict[str, Any]] = {}
    if json_path.is_file():
        existing_payload = json.loads(json_path.read_text(encoding="utf-8"))
        if existing_payload.get("video", {}).get("sha256") != video_hash:
            raise ValueError(f"{json_path} pertence a outro vídeo")
        for item in existing_payload.get("frames", []):
            existing_by_frame[int(item["frame_index"])] = item

    pending = [fi for fi in indices if overwrite_frames or fi not in existing_by_frame]
    if not pending:
        print(f"Todos os {len(indices)} quadros solicitados já estão salvos em {json_path}.")
        return json_path

    # Extract only the pending frames into memory (fast single sequential pass)
    target_set = set(pending)
    decoded: dict[int, np.ndarray] = {}
    with open_frames(metadata.path) as stream:
        for fi, frame in stream:
            if fi in target_set:
                decoded[fi] = frame.copy()
                if len(decoded) == len(target_set):
                    break

    field_map = render_field_map()
    max_display = get_max_display_size()
    print(ASCII_FIELD_MAP)
    print(f"\nColeta de pontos independentes de validação ({len(pending)} quadro(s) pendente(s))")
    print("Importante: nenhuma projeção da calibração é exibida, para manter independência.\n")

    def _persist() -> None:
        payload = {
            "schema_version": VALIDATION_SCHEMA_VERSION,
            "video": {
                "path": str(metadata.path),
                "filename": metadata.path.name,
                "sha256": video_hash,
                "fps": metadata.fps,
                "width": metadata.width,
                "height": metadata.height,
                "frame_count": metadata.reported_frame_count,
            },
            "frames": [existing_by_frame[fi] for fi in sorted(existing_by_frame)],
        }
        _write_json_atomic(json_path, payload)

    previous_names: list[str] = []
    for pos, fi in enumerate(pending, start=1):
        frame = decoded[fi]
        ts = round((fi - 1) / metadata.fps, 3)
        header = f"Validacao {pos}/{len(pending)} | quadro {fi} ({ts:.2f}s)"
        excluded = excluded_by_frame.get(fi, set())
        preset = list(frame_points[fi]) if (frame_points and fi in frame_points) else None
        if preset and excluded:
            preset = [name for name in preset if name not in excluded]
        default_names = preset or [n for n in previous_names if n not in excluded]

        print(f"\n=== {header} ===")
        if excluded:
            excl_nums = sorted(NAME_TO_INDEX[n] for n in excluded if n in NAME_TO_INDEX)
            print(
                f"NOTA: quadro {fi} é quadro-chave; pontos usados no ajuste "
                f"({excl_nums}) devem ficar FORA desta coleta."
            )

        selected: list[str] | None = None
        action_outer = "continue"
        while True:
            if selected is None:
                with viewer_factory(frame, header, field_map) as viewer:
                    while True:
                        if default_names:
                            print(
                                f"Sugestão ({len(default_names)} pontos): "
                                f"{format_selected_points(default_names)}"
                            )
                            prompt = (
                                "Enter aceita a sugestão, ou digite números/nomes "
                                "(l=lista, m=mapa, v=quadro, p=pular, s=sair): "
                            )
                        else:
                            prompt = (
                                "Digite números/nomes dos pontos visíveis "
                                "(l=lista, m=mapa, v=quadro, p=pular, s=sair): "
                            )
                        try:
                            raw = prompt_fn(prompt).strip()
                        except (EOFError, KeyboardInterrupt):
                            action_outer = "quit"
                            break
                        low = raw.lower()
                        if low == "l":
                            print(ASCII_FIELD_MAP)
                            print(format_point_list())
                            continue
                        if low == "m":
                            viewer.reopen_map()
                            continue
                        if low == "v":
                            viewer.reopen_frame()
                            continue
                        if low == "p":
                            action_outer = "skip"
                            break
                        if low == "s":
                            action_outer = "quit"
                            break
                        try:
                            chosen = _parse_validation_points_input(
                                raw, default_names=default_names
                            )
                        except ValueError as err:
                            print(f"Seleção inválida: {err}")
                            continue
                        overlap = [n for n in chosen if n in excluded]
                        if overlap:
                            print(
                                "Seleção inválida: remova pontos usados na calibração deste "
                                f"quadro-chave: {', '.join(overlap)}"
                            )
                            continue
                        selected = chosen
                        break
                if action_outer in ("skip", "quit"):
                    break

            assert selected is not None
            result_action, clicks = collect_fn(
                frame,
                selected,
                max_display_size=max_display,
                labels=CLICK_LABELS,
                header=header,
                allow_actions=True,
            )
            if result_action == "change_points":
                default_names = list(selected)
                selected = None
                continue
            if result_action == "skip":
                action_outer = "skip"
                break
            if result_action == "quit":
                action_outer = "quit"
                break
            if result_action != "confirm" or len(clicks) != len(selected):
                action_outer = "quit"
                break

            review_img = _draw_validation_clicks(frame, selected, clicks)
            review_action = review_fn(review_img, header, len(clicks), max_display)
            if review_action == "redo":
                continue
            if review_action == "change":
                default_names = list(selected)
                selected = None
                continue
            if review_action == "skip":
                action_outer = "skip"
                break
            if review_action != "accept":
                action_outer = "quit"
                break

            existing_by_frame[fi] = {
                "frame_index": fi,
                "timestamp_seconds": ts,
                "frame_sha256": sha256_frame(frame),
                "points": [
                    {
                        "name": name,
                        "pixel": [round(float(px), 2), round(float(py), 2)],
                        "metre": [float(FIELD_POINTS[name].x), float(FIELD_POINTS[name].y)],
                        "quality": FIELD_POINTS[name].quality,
                    }
                    for name, (px, py) in zip(selected, clicks, strict=True)
                ],
            }
            _persist()
            previous_names = list(selected)
            print(f"Quadro {fi} salvo ({len(selected)} pontos) em {json_path}.")
            break

        if action_outer == "quit":
            print(f"Sessão encerrada. Progresso salvo em {json_path}.")
            break

    return json_path


def _parse_int_list(raw: str) -> list[int]:
    tokens = [tok for tok in re.split(r"[\s,;]+", raw.strip()) if tok]
    if not tokens:
        raise argparse.ArgumentTypeError("Informe ao menos um índice de quadro")
    try:
        return [int(tok) for tok in tokens]
    except ValueError as error:
        raise argparse.ArgumentTypeError(f"Índice de quadro inválido: {error}") from error


def _same_path(a: Path, b: Path) -> bool:
    a, b = a.expanduser(), b.expanduser()
    if a.resolve() == b.resolve():
        return True
    try:
        return a.samefile(b)
    except FileNotFoundError:
        return False


def _ensure_no_output_collision(
    outputs: Sequence[Path | None], protected_inputs: Sequence[Path | None]
) -> None:
    clean_out = [p.expanduser() for p in outputs if p is not None]
    clean_in = [p.expanduser() for p in protected_inputs if p is not None]
    for idx, out in enumerate(clean_out):
        for earlier in clean_out[:idx]:
            if _same_path(out, earlier):
                raise ValueError(f"Arquivos de saída colidem: {out}")
        resolved_out = out.resolve()
        for inp in clean_in:
            if _same_path(out, inp):
                raise ValueError(f"A saída {out} aponta para uma entrada protegida ({inp})")
            resolved_in = inp.resolve()
            if resolved_in.is_dir() and resolved_out.is_relative_to(resolved_in):
                raise ValueError(f"A saída {out} não pode ficar dentro da entrada ({inp})")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Validação métrica da calibração do campo (TA-59)."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_col = sub.add_parser("collect", help="Coletar cliques independentes de validação")
    p_col.add_argument("--video", required=True, help="Caminho para o clipe de vídeo")
    p_col.add_argument(
        "--frames",
        required=True,
        type=_parse_int_list,
        help="Índices 1-based separados por vírgula (ex.: 57,284,568,738,1191)",
    )
    p_col.add_argument(
        "--output",
        help="Pasta de saída (padrão: ~/.taticanalytics/validation/<clipe>)",
    )
    p_col.add_argument(
        "--calibration",
        required=True,
        help="Pasta TA-121 de quadros-chave (impede selecionar pontos usados no ajuste do quadro)",
    )
    p_col.add_argument(
        "--frame-points",
        action="append",
        default=[],
        help="Sugestão por quadro no formato QUADRO:p1,p2,... (repetível)",
    )
    p_col.add_argument(
        "--overwrite",
        action="store_true",
        help="Recoleta quadros que já estejam no arquivo de validação",
    )

    p_eval = sub.add_parser("evaluate", help="Calcular erros em metros nas distâncias conhecidas")
    p_eval.add_argument("--calibration", help="Pasta TA-121 de quadros-chave (somente leitura)")
    p_eval.add_argument(
        "--camera-calibration",
        help="Arquivo camera_calibration.json gerado por camera_motion.py",
    )
    p_eval.add_argument(
        "--validation",
        help="Arquivo validation_points.json ou pasta TA-121 com cliques independentes",
    )
    p_eval.add_argument("--video", help="Vídeo original (verifica SHA-256 e gera sobreposições)")
    p_eval.add_argument(
        "--tracks", help="JSON de tracking para checagem de velocidade de jogadores"
    )
    p_eval.add_argument(
        "--overlay-dir",
        help="Pasta externa opcional para salvar imagens de sobreposição contra espelhamento",
    )
    p_eval.add_argument(
        "--annotations", help="Anotações de sessão: nove medidas e trajetória bruta"
    )
    p_eval.add_argument(
        "--require-session-pass",
        action="store_true",
        help="Retorna código 2 se os critérios da sessão não forem aprovados",
    )
    p_eval.add_argument("--json-output", help="Caminho opcional para salvar o relatório JSON")
    p_eval.add_argument(
        "--markdown-output", help="Caminho opcional para salvar o relatório Markdown"
    )
    p_eval.add_argument(
        "--held-out-keyframes",
        action="store_true",
        help="Executa validação leave-one-keyframe-out do camera_motion nos quadros-chave",
    )
    p_eval.add_argument("--target-median", type=float, default=DEFAULT_TARGET_MEDIAN_METRES)
    p_eval.add_argument("--target-max", type=float, default=DEFAULT_TARGET_MAX_METRES)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "collect":
            output = args.output or (
                Path.home() / ".taticanalytics" / "validation" / Path(args.video).stem
            )
            frame_points = _parse_frame_points_arg(args.frame_points)
            if unknown_frames := sorted(frame_points.keys() - set(args.frames)):
                raise ValueError(
                    f"Quadros em --frame-points ausentes de --frames: {unknown_frames}"
                )
            collect_validation_clicks(
                args.video,
                output,
                frames=args.frames,
                frame_points=frame_points,
                calibration_dir=args.calibration,
                overwrite_frames=args.overwrite,
            )
            return 0

        if args.command == "evaluate":
            if args.require_session_pass and not args.annotations:
                raise ValueError("--require-session-pass requer --annotations")
            _ensure_no_output_collision(
                [
                    Path(args.json_output) if args.json_output else None,
                    Path(args.markdown_output) if args.markdown_output else None,
                    Path(args.overlay_dir) if args.overlay_dir else None,
                ],
                [
                    Path(args.calibration) if args.calibration else None,
                    Path(args.camera_calibration) if args.camera_calibration else None,
                    Path(args.validation) if args.validation else None,
                    Path(args.video) if args.video else None,
                    Path(args.tracks) if args.tracks else None,
                    Path(args.annotations) if args.annotations else None,
                ],
            )
            report = evaluate_calibration(
                calibration_dir=args.calibration,
                camera_calibration_path=args.camera_calibration,
                validation_path=args.validation,
                video_path=args.video,
                tracks_path=args.tracks,
                annotations_path=args.annotations,
                overlay_dir=args.overlay_dir,
                include_held_out_keyframes=args.held_out_keyframes,
                target_median=args.target_median,
                target_max=args.target_max,
            )
            md = format_markdown_report(report)
            if args.json_output:
                _write_json_atomic(Path(args.json_output).expanduser(), report)
            if args.markdown_output:
                md_path = Path(args.markdown_output).expanduser()
                md_path.parent.mkdir(parents=True, exist_ok=True)
                md_path.write_text(md, encoding="utf-8")
            if encoding := sys.stdout.encoding:
                try:
                    md.encode(encoding)
                except UnicodeEncodeError:
                    console_md = md.replace("≤", "<=").replace("≥", ">=")
                    md = console_md.encode(encoding, errors="backslashreplace").decode(encoding)
            print(md)
            return (
                2 if args.require_session_pass and not report["session_acceptance"]["passed"] else 0
            )
    except (OSError, ValueError, RuntimeError) as error:
        print(f"ERRO: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
