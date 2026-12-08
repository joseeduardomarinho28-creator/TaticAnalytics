"""Pixel-to-metre homography calculation and calibration persistence."""

from __future__ import annotations

import itertools
import json
import os
import tempfile
import unicodedata
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from math import isfinite
from pathlib import Path

import cv2
import numpy as np

from config import PitchConfig
from field_model import FIELD_LENGTH, FIELD_POLYLINES, FIELD_WIDTH, FieldPoint

_DEFAULT_PITCH = PitchConfig()

DEFAULT_RANSAC_THRESHOLD_METRES = 1.25
DEFAULT_MAX_POINT_ERROR_METRES = 1.25
DEFAULT_MAX_LOO_ERROR_METRES = 3.0
MIN_POINTS_FOR_LOO_CHECK = 7

MIN_QUAD_TRIANGLE_AREA_M2 = 150.0
MIN_SPAN_X_METRES = 12.0
MIN_SPAN_Y_METRES = 20.0
MIN_QUAD_TRIANGLE_AREA_PX_RATIO = 0.015
_OVERLAY_COORD_LIMIT = 1e6


@dataclass(frozen=True)
class CalibrationPoint:
    name: str
    pixel: tuple[float, float]
    metre: tuple[float, float]
    quality: str = "A"

    def __post_init__(self) -> None:
        object.__setattr__(self, "pixel", tuple(self.pixel))
        object.__setattr__(self, "metre", tuple(self.metre))

    @classmethod
    def from_field_point(cls, point: FieldPoint, pixel: Sequence[float]) -> CalibrationPoint:
        return cls(point.name, (float(pixel[0]), float(pixel[1])), point.metre, point.quality)


@dataclass(frozen=True)
class CalibrationResult:
    matrix: np.ndarray
    points: tuple[CalibrationPoint, ...]
    errors_metres: tuple[float, ...]
    inliers: tuple[bool, ...]
    ransac_threshold_metres: float

    def __post_init__(self) -> None:
        # Immutable bytes keep the snapshot read-only even if callers try to set WRITEABLE.
        matrix = np.asarray(self.matrix, dtype=np.float64)
        snapshot = np.frombuffer(matrix.tobytes(), dtype=matrix.dtype).reshape(matrix.shape)
        object.__setattr__(self, "matrix", snapshot)
        object.__setattr__(self, "points", tuple(self.points))
        object.__setattr__(self, "errors_metres", tuple(self.errors_metres))
        object.__setattr__(self, "inliers", tuple(self.inliers))

    @property
    def rmse_metres(self) -> float:
        errors = np.asarray(self.errors_metres, dtype=np.float64)
        return float(np.sqrt(np.mean(np.square(errors))))

    @property
    def max_error_metres(self) -> float:
        return max(self.errors_metres, default=0.0)

    def is_reliable(
        self,
        max_rmse_metres: float = _DEFAULT_PITCH.max_rmse_metres,
        min_inliers: int = _DEFAULT_PITCH.min_inliers,
    ) -> bool:
        return bool(sum(self.inliers) >= min_inliers and self.rmse_metres <= max_rmse_metres)


def calculate_homography(
    points: Sequence[CalibrationPoint],
    ransac_threshold_metres: float = DEFAULT_RANSAC_THRESHOLD_METRES,
) -> CalibrationResult:
    if len(points) < 4:
        raise ValueError("At least four calibration points are required")
    if ransac_threshold_metres <= 0:
        raise ValueError("RANSAC threshold must be positive")

    pixels = np.asarray([point.pixel for point in points], dtype=np.float32)
    metres = np.asarray([point.metre for point in points], dtype=np.float32)
    if len(np.unique(pixels, axis=0)) < 4 or len(np.unique(metres, axis=0)) < 4:
        raise ValueError("Calibration requires at least four distinct point pairs")

    matrix, mask = cv2.findHomography(
        pixels, metres, method=cv2.RANSAC, ransacReprojThreshold=ransac_threshold_metres
    )
    if matrix is None or mask is None or not np.isfinite(matrix).all():
        raise ValueError("OpenCV could not calculate a valid homography")
    if abs(float(np.linalg.det(matrix))) < 1e-12:
        raise ValueError("Calculated homography is singular")

    projected = cv2.perspectiveTransform(pixels.reshape(-1, 1, 2), matrix).reshape(-1, 2)
    errors = np.linalg.norm(projected - metres, axis=1)
    return CalibrationResult(
        matrix=matrix,
        points=tuple(points),
        errors_metres=tuple(float(value) for value in errors),
        inliers=tuple(bool(value) for value in mask.reshape(-1)),
        ransac_threshold_metres=float(ransac_threshold_metres),
    )


def pixel_to_metre(matrix: np.ndarray, x_pixel: float, y_pixel: float) -> tuple[float, float]:
    point = np.asarray([[[x_pixel, y_pixel]]], dtype=np.float32)
    x_metre, y_metre = cv2.perspectiveTransform(point, _valid_matrix(matrix))[0][0]
    return float(x_metre), float(y_metre)


def bbox_foot_to_metre(
    matrix: np.ndarray, x1: float, y1: float, x2: float, y2: float
) -> tuple[float, float]:
    del y1
    return pixel_to_metre(matrix, (x1 + x2) / 2.0, y2)


def metre_to_pixel(matrix: np.ndarray, x_metre: float, y_metre: float) -> tuple[float, float]:
    inverse = np.linalg.inv(_valid_matrix(matrix))
    point = np.asarray([[[x_metre, y_metre]]], dtype=np.float32)
    x_pixel, y_pixel = cv2.perspectiveTransform(point, inverse)[0][0]
    return float(x_pixel), float(y_pixel)


def is_inside_field(x_metre: float, y_metre: float, tolerance: float = 0.0) -> bool:
    return (
        -tolerance <= x_metre <= FIELD_LENGTH + tolerance
        and -tolerance <= y_metre <= FIELD_WIDTH + tolerance
    )


def homography_jacobian(
    matrix: np.ndarray, x_pixel: float, y_pixel: float
) -> tuple[np.ndarray, float]:
    """Return the 2x2 Jacobian d(x_m, y_m)/d(x_px, y_px) and projective depth w."""
    h = _valid_matrix(matrix)
    u = float(x_pixel)
    v = float(y_pixel)
    w = float(h[2, 0] * u + h[2, 1] * v + h[2, 2])
    if not np.isfinite(w) or abs(w) <= 1e-12:
        return np.full((2, 2), np.nan, dtype=np.float64), w
    xm = float((h[0, 0] * u + h[0, 1] * v + h[0, 2]) / w)
    ym = float((h[1, 0] * u + h[1, 1] * v + h[1, 2]) / w)
    jac = np.array(
        [
            [(h[0, 0] - xm * h[2, 0]) / w, (h[0, 1] - xm * h[2, 1]) / w],
            [(h[1, 0] - ym * h[2, 0]) / w, (h[1, 1] - ym * h[2, 1]) / w],
        ],
        dtype=np.float64,
    )
    return jac, w


def orientation_issues(result: CalibrationResult) -> list[str]:
    """Detect mirrored or inverted homographies inconsistent with the v1 field contract."""
    active = [point for point, inlier in zip(result.points, result.inliers, strict=True) if inlier]
    if len(active) < 4:
        active = list(result.points)
    if not active:
        return []

    h = _valid_matrix(result.matrix)
    ws = [float(h[2, 0] * pt.pixel[0] + h[2, 1] * pt.pixel[1] + h[2, 2]) for pt in active]
    if any(not np.isfinite(w) or abs(w) <= 1e-9 for w in ws) or (min(ws) <= 0.0 < max(ws)):
        return [
            "orientação inconsistente (linha do horizonte atravessa os cliques; "
            "confira se todos os pontos correspondem ao lado correto do campo)"
        ]

    mean_u = float(np.mean([pt.pixel[0] for pt in active]))
    mean_v = float(np.mean([pt.pixel[1] for pt in active]))
    jac, w_center = homography_jacobian(h, mean_u, mean_v)
    if not np.isfinite(jac).all() or abs(w_center) <= 1e-9 or (w_center * ws[0] <= 0.0):
        return [
            "orientação inconsistente no centro dos cliques (projeção inválida; "
            "confira os pontos escolhidos)"
        ]

    dx_du = float(jac[0, 0])
    dy_dv = float(jac[1, 1])
    det_j = float(jac[0, 0] * jac[1, 1] - jac[0, 1] * jac[1, 0])

    issues: list[str] = []
    if dx_du <= 0.0 and dy_dv <= 0.0:
        issues.append(
            "orientação invertida em 180° (x não cresce para a direita e y não cresce para baixo; "
            "confira a origem (0,0) no canto superior esquerdo visto da câmera principal)"
        )
    elif dx_du <= 0.0:
        issues.append(
            "orientação espelhada na horizontal (esquerda/direita trocadas: x em metros não cresce "
            "para a direita; confira se usou os pontos do lado esquerdo 12-25 ou direito 26-39)"
        )
    elif dy_dv <= 0.0:
        issues.append(
            "orientação espelhada na vertical (topo/base trocados: y em metros não cresce para "
            "baixo; confira a origem (0,0) no canto superior esquerdo visto da câmera principal)"
        )
    elif det_j <= 0.0:
        issues.append(
            "orientação espelhada ou invertida no campo visível (determinante negativo; "
            "confira a correspondência dos pontos e a origem (0,0) no canto superior esquerdo)"
        )
    else:
        for pt in active:
            pt_jac, _ = homography_jacobian(h, pt.pixel[0], pt.pixel[1])
            pt_det = float(pt_jac[0, 0] * pt_jac[1, 1] - pt_jac[0, 1] * pt_jac[1, 0])
            if not np.isfinite(pt_det) or pt_det <= 0.0:
                issues.append(
                    "orientação inconsistente em parte do campo visível; "
                    "confira se nenhum ponto foi trocado ou clicado fora de ordem"
                )
                break
    return issues


def _triangle_area(a: tuple[float, float], b: tuple[float, float], c: tuple[float, float]) -> float:
    return 0.5 * abs((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]))


def _best_quad_min_triangle_area(coords: Sequence[tuple[float, float]]) -> float:
    if len(coords) < 4:
        return 0.0
    best = 0.0
    for quad in itertools.combinations(range(len(coords)), 4):
        min_tri = min(
            _triangle_area(coords[i], coords[j], coords[k])
            for i, j, k in itertools.combinations(quad, 3)
        )
        if min_tri > best:
            best = min_tri
    return best


def field_geometry_issues(metre_points: Sequence[tuple[float, float]]) -> list[str]:
    """Reject collinear or tightly clustered pitch landmarks before or after clicking."""
    if len(metre_points) < 4:
        return ["selecione pelo menos 4 pontos distintos no campo"]
    xs = [float(p[0]) for p in metre_points]
    ys = [float(p[1]) for p in metre_points]
    span_x = max(xs) - min(xs)
    span_y = max(ys) - min(ys)
    best_min_tri = _best_quad_min_triangle_area(metre_points)

    issues: list[str] = []
    if best_min_tri < MIN_QUAD_TRIANGLE_AREA_M2:
        if best_min_tri < 1.0:
            issues.append(
                "pontos alinhados no campo (sem 4 pontos fora da mesma reta); "
                "inclua pontos em linhas e regiões diferentes do campo"
            )
        else:
            issues.append(
                f"pontos muito concentrados ou quase alinhados no campo "
                f"(triângulo útil mínimo de {best_min_tri:.0f} m²; exigido "
                f"{MIN_QUAD_TRIANGLE_AREA_M2:.0f} m²): espalhe os pontos entre áreas diferentes"
            )
    if span_x < MIN_SPAN_X_METRES:
        issues.append(
            f"espalhamento horizontal insuficiente ({span_x:.1f} m; mínimo "
            f"{MIN_SPAN_X_METRES:.0f} m): combine pontos mais à esquerda e mais à direita"
        )
    if span_y < MIN_SPAN_Y_METRES:
        issues.append(
            f"espalhamento vertical insuficiente ({span_y:.1f} m; mínimo "
            f"{MIN_SPAN_Y_METRES:.0f} m): combine pontos próximos às laterais superior e inferior"
        )
    return issues


def pixel_geometry_issues(
    pixel_points: Sequence[tuple[float, float]], image_size: tuple[int, int]
) -> list[str]:
    """Reject clicks that are nearly collinear or cramped into a tiny part of the image."""
    width, height = int(image_size[0]), int(image_size[1])
    frame_area = float(width * height)
    if frame_area <= 0 or len(pixel_points) < 4:
        return []
    best_min_tri = _best_quad_min_triangle_area(pixel_points)
    ratio = best_min_tri / frame_area
    if ratio < MIN_QUAD_TRIANGLE_AREA_PX_RATIO:
        return [
            f"cliques quase alinhados ou concentrados em uma região muito pequena da imagem "
            f"({ratio * 100:.1f}% do quadro; mínimo "
            f"{MIN_QUAD_TRIANGLE_AREA_PX_RATIO * 100:.1f}%): distribua os cliques pelo quadro"
        ]
    return []


@dataclass(frozen=True)
class DiscrepantPoint:
    """Calibration point flagged as outlier, above per-point error limit, or LOO-inconsistent."""

    position: int
    name: str
    error_metres: float
    limit_metres: float
    is_outlier: bool
    loo_error_metres: float | None = None
    loo_limit_metres: float | None = None


def leave_one_out_errors(
    points: Sequence[CalibrationPoint],
    *,
    min_points: int = MIN_POINTS_FOR_LOO_CHECK,
) -> tuple[float | None, ...]:
    """Estimate each point's error (in metres) from a homography fitted without that point.

    Returns ``None`` for points whose leave-one-out subset is degenerate (e.g., collinear)
    or when ``len(points) < min_points``.
    """
    n = len(points)
    if n < max(5, min_points):
        return (None,) * n

    pixels_all = np.asarray([pt.pixel for pt in points], dtype=np.float32)
    metres_all = np.asarray([pt.metre for pt in points], dtype=np.float32)
    errors: list[float | None] = []
    for idx in range(n):
        keep = [j for j in range(n) if j != idx]
        sub_metres_list = [points[j].metre for j in keep]
        if field_geometry_issues(sub_metres_list):
            errors.append(None)
            continue
        sub_pixels = pixels_all[keep]
        sub_metres = metres_all[keep]
        if len(np.unique(sub_pixels, axis=0)) < 4 or len(np.unique(sub_metres, axis=0)) < 4:
            errors.append(None)
            continue
        h_sub, _ = cv2.findHomography(sub_pixels, sub_metres, method=0)
        if (
            h_sub is None
            or not np.isfinite(h_sub).all()
            or abs(float(np.linalg.det(h_sub))) < 1e-12
        ):
            errors.append(None)
            continue
        sub_ws = [
            float(h_sub[2, 0] * points[j].pixel[0] + h_sub[2, 1] * points[j].pixel[1] + h_sub[2, 2])
            for j in keep
        ]
        if any(not isfinite(w) or abs(w) <= 1e-9 for w in sub_ws) or (
            min(sub_ws) <= 0.0 < max(sub_ws)
        ):
            errors.append(None)
            continue
        pt = points[idx]
        w_pt = float(h_sub[2, 0] * pt.pixel[0] + h_sub[2, 1] * pt.pixel[1] + h_sub[2, 2])
        if not isfinite(w_pt) or abs(w_pt) <= 1e-9 or (w_pt * sub_ws[0] <= 0.0):
            errors.append(float("inf"))
            continue
        pred_x, pred_y = pixel_to_metre(h_sub, pt.pixel[0], pt.pixel[1])
        dist = float(np.hypot(pred_x - pt.metre[0], pred_y - pt.metre[1]))
        errors.append(dist if isfinite(dist) else float("inf"))
    return tuple(errors)


def find_discrepant_points(
    result: CalibrationResult,
    *,
    max_point_error_metres: float = DEFAULT_MAX_POINT_ERROR_METRES,
    max_loo_error_metres: float | None = DEFAULT_MAX_LOO_ERROR_METRES,
    min_points_for_loo: int = MIN_POINTS_FOR_LOO_CHECK,
) -> list[DiscrepantPoint]:
    """Return every calibration point flagged as outlier, above error limit, or LOO-discrepant."""
    if not isfinite(max_point_error_metres) or max_point_error_metres <= 0:
        raise ValueError("Max point error threshold must be a positive finite number")
    if max_loo_error_metres is not None and (
        not isfinite(max_loo_error_metres) or max_loo_error_metres <= 0
    ):
        raise ValueError("Max leave-one-out error threshold must be a positive finite number")

    loo_values = (
        leave_one_out_errors(result.points, min_points=min_points_for_loo)
        if max_loo_error_metres is not None
        else (None,) * len(result.points)
    )
    discrepant: list[DiscrepantPoint] = []
    for pos, (point, error, inlier, loo_error) in enumerate(
        zip(result.points, result.errors_metres, result.inliers, loo_values, strict=True)
    ):
        is_outlier = not inlier
        exceeds_point = (not isfinite(error)) or error > max_point_error_metres
        exceeds_loo = (
            max_loo_error_metres is not None
            and loo_error is not None
            and ((not isfinite(loo_error)) or loo_error > max_loo_error_metres)
        )
        if is_outlier or exceeds_point or exceeds_loo:
            discrepant.append(
                DiscrepantPoint(
                    position=pos,
                    name=point.name,
                    error_metres=float(error),
                    limit_metres=float(max_point_error_metres),
                    is_outlier=is_outlier,
                    loo_error_metres=loo_error if exceeds_loo else None,
                    loo_limit_metres=float(max_loo_error_metres) if exceeds_loo else None,
                )
            )
    return discrepant


def _ascii_label(text: str) -> str:
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")


def draw_calibration_points(
    image: np.ndarray,
    result: CalibrationResult,
    *,
    labels: dict[str, str] | None = None,
    flagged_indices: Collection[int] | None = None,
) -> np.ndarray:
    """Draw clicked calibration points with their number and name for visual verification."""
    output = image.copy()
    height, width = output.shape[:2]
    font = cv2.FONT_HERSHEY_SIMPLEX
    scale = 0.52
    thickness = 1
    flagged = set(flagged_indices) if flagged_indices is not None else set()
    for idx, (point, inlier) in enumerate(zip(result.points, result.inliers, strict=True), start=1):
        px = round(point.pixel[0])
        py = round(point.pixel[1])
        if not (0 <= px < width and 0 <= py < height):
            continue
        is_ok = inlier and ((idx - 1) not in flagged)
        color = (0, 255, 0) if is_ok else (0, 80, 255)
        cv2.circle(output, (px, py), 6, (0, 0, 0), -1, cv2.LINE_AA)
        cv2.circle(output, (px, py), 4, color, -1, cv2.LINE_AA)
        cv2.drawMarker(output, (px, py), (0, 0, 0), cv2.MARKER_CROSS, 12, 1)

        raw_label = (
            labels[point.name] if labels and point.name in labels else f"#{idx} {point.name}"
        )
        text = _ascii_label(raw_label)
        (tw, th), baseline = cv2.getTextSize(text, font, scale, thickness)
        tx = min(max(px + 9, 4), max(4, width - tw - 8))
        ty = min(max(py - 8, th + 6), max(th + 6, height - baseline - 6))
        cv2.rectangle(
            output,
            (tx - 3, ty - th - 3),
            (tx + tw + 3, ty + baseline + 2),
            (18, 18, 18),
            -1,
        )
        cv2.putText(output, text, (tx, ty), font, scale, color, thickness, cv2.LINE_AA)
    return output


def draw_field_overlay(
    image: np.ndarray,
    matrix: np.ndarray,
    color: tuple[int, int, int] = (0, 255, 255),
    thickness: int = 2,
) -> np.ndarray:
    output = image.copy()
    inverse = np.linalg.inv(_valid_matrix(matrix))
    for polyline in FIELD_POLYLINES:
        metres = np.asarray(polyline, dtype=np.float32).reshape(-1, 1, 2)
        pixels = cv2.perspectiveTransform(metres, inverse).reshape(-1, 2)
        if np.isfinite(pixels).all() and np.max(np.abs(pixels)) < _OVERLAY_COORD_LIMIT:
            cv2.polylines(output, [np.rint(pixels).astype(np.int32)], False, color, thickness)

    origin = metre_to_pixel(matrix, 0.0, 0.0)
    if np.isfinite(origin).all() and max(abs(origin[0]), abs(origin[1])) < _OVERLAY_COORD_LIMIT:
        origin_int = tuple(np.rint(origin).astype(int))
        cv2.circle(output, origin_int, 7, (0, 0, 255), -1)
        cv2.putText(
            output,
            "(0,0)",
            (origin_int[0] + 9, origin_int[1] - 9),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.7,
            (0, 0, 255),
            2,
            cv2.LINE_AA,
        )
    return output


def save_calibration(
    path: str | Path,
    result: CalibrationResult,
    *,
    frame_source: str,
    frame_index: int,
    image_size: tuple[int, int],
) -> None:
    payload = {
        "schema_version": 1,
        "frame_source": frame_source,
        "frame_index": int(frame_index),
        "image_size": {"width": int(image_size[0]), "height": int(image_size[1])},
        "coordinate_system": {
            "unit": "metre",
            "origin": "top_left",
            "x_axis": "right",
            "y_axis": "down",
            "field_length": FIELD_LENGTH,
            "field_width": FIELD_WIDTH,
        },
        "ransac_threshold_metres": result.ransac_threshold_metres,
        "matrix_pixel_to_metre": result.matrix.tolist(),
        "rmse_metres": result.rmse_metres,
        "max_error_metres": result.max_error_metres,
        "points": [
            {
                "name": point.name,
                "pixel": [float(value) for value in point.pixel],
                "metre": [float(value) for value in point.metre],
                "quality": point.quality,
                "error_metres": error,
                "inlier": inlier,
            }
            for point, error, inlier in zip(
                result.points,
                result.errors_metres,
                result.inliers,
                strict=True,
            )
        ],
    }
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    content = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=".calib-", suffix=".tmp", dir=destination.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, destination)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise


def load_calibration(path: str | Path) -> CalibrationResult:
    source = Path(path)
    try:
        payload = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(
            f"Arquivo de calibração inválido ou corrompido ({source}): {error}"
        ) from error
    if not isinstance(payload, dict) or payload.get("schema_version") != 1:
        raise ValueError("Unsupported calibration schema version")
    try:
        points = tuple(
            CalibrationPoint(
                item["name"], tuple(item["pixel"]), tuple(item["metre"]), item.get("quality", "A")
            )
            for item in payload["points"]
        )
        result = CalibrationResult(
            matrix=_valid_matrix(np.asarray(payload["matrix_pixel_to_metre"], dtype=np.float64)),
            points=points,
            errors_metres=tuple(float(item["error_metres"]) for item in payload["points"]),
            inliers=tuple(bool(item["inlier"]) for item in payload["points"]),
            ransac_threshold_metres=float(payload["ransac_threshold_metres"]),
        )
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError(f"Conteúdo de calibração inválido ({source}): {error}") from error
    return result


def _valid_matrix(matrix: np.ndarray) -> np.ndarray:
    value = np.asarray(matrix, dtype=np.float64)
    if value.shape != (3, 3) or not np.isfinite(value).all():
        raise ValueError("Homography matrix must be a finite 3 x 3 matrix")
    if abs(float(np.linalg.det(value))) < 1e-12:
        raise ValueError("Homography matrix is singular")
    return value
