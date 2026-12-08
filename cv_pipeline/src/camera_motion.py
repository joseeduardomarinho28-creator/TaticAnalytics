"""Follow a panning/zooming camera by propagating keyframe calibrations (TA-109).

For each frame the fixed scenery is matched against the hand-calibrated
keyframes around it. With ``H_rc`` mapping keyframe pixels to frame pixels, the
frame calibration is ``M_ref @ inv(H_rc)``. All of this happens in pixels with
the lens distortion removed (one radial term ``k1``, estimated from the scenery
matches between keyframes, without clicks), so every matrix here maps
*undistorted* pixels to metres: use ``CameraCalibration``. The estimates of the previous and
next keyframes are blended linearly in time, so switching keyframes never jumps.
A frame without a reliable estimate has no matrix: callers must omit its
entities and never reuse a previous matrix.

Outputs default to ``~/.taticanalytics/camera_motion/<clip-stem>/`` (outside
Git). The keyframe calibration folder is only read.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from itertools import pairwise
from math import isfinite
from pathlib import Path

import cv2
import numpy as np

from calibration import load_calibration
from config import CameraMotionConfig, load_config
from field_model import FIELD_LENGTH, FIELD_POINTS, FIELD_POLYLINES, FIELD_WIDTH
from keyframes import load_manifest, sha256_file, sha256_frame
from video_io import FrameMask, PixelRect, open_frames

REPORT_SCHEMA_VERSION = 1
_K1_CANDIDATES = np.round(np.arange(-0.12, 0.1201, 0.01), 3)
REPORT_FILENAME = "camera_calibration.json"
VIDEO_FILENAME = "verification.mp4"
_FIELD_METRES = np.asarray([point.metre for point in FIELD_POINTS.values()], dtype=np.float64)
# Ground strips outside the pitch where the LED boards stand: (x0, y0, x1, y1) in metres.
_BOARD_STRIPS = ((-6, -7, 111, -1), (-7, -6, -1, 74), (106, -6, 112, 74))


@dataclass(frozen=True)
class Lens:
    """One-term radial model: ``undistorted = c + (p - c) * (1 + k1 * r**2)``.

    ``r`` is the distance to the image centre ``c`` in units of half the width.
    """

    width: int
    height: int
    k1: float = 0.0

    def _normalise(self, points: np.ndarray) -> tuple[np.ndarray, np.ndarray, float]:
        centre = np.array([self.width / 2, self.height / 2])
        scale = self.width / 2
        return (np.asarray(points, dtype=np.float64).reshape(-1, 2) - centre) / scale, centre, scale

    def undistort(self, points: np.ndarray) -> np.ndarray:
        q, centre, scale = self._normalise(points)
        return centre + q * (1 + self.k1 * (q**2).sum(axis=1, keepdims=True)) * scale

    def distort(self, points: np.ndarray) -> np.ndarray:
        """Inverse of ``undistort``; far outside the image the model is held constant."""
        u, centre, scale = self._normalise(points)
        q = u.copy()
        for _ in range(20):
            radius2 = np.minimum((q**2).sum(axis=1, keepdims=True), 2.5)
            q = u / (1 + self.k1 * radius2)
        return centre + q * scale


@dataclass(frozen=True)
class CameraCalibration:
    """Per-frame calibration of a clip, as written by ``process_video``."""

    lens: Lens
    matrices: dict[int, np.ndarray | None]  # undistorted pixel -> metre

    def entities_to_metre(
        self, frame_index: int, boxes: Sequence[Sequence[float]]
    ) -> list[tuple[float, float]]:
        """Foot positions of ``(x1, y1, x2, y2)`` boxes; empty for an uncalibrated frame."""
        matrix = self.matrices.get(frame_index)
        if matrix is None or not len(boxes):
            return []
        feet = np.array([((x1 + x2) / 2, y2) for x1, _, x2, y2 in boxes], dtype=np.float64)
        return [(float(x), float(y)) for x, y in project(matrix, self.lens.undistort(feet))]


@dataclass(frozen=True)
class Features:
    points: np.ndarray  # (n, 2) pixels
    descriptors: np.ndarray | None


@dataclass(frozen=True)
class Keyframe:
    frame_index: int
    matrix: np.ndarray  # undistorted pixel -> metre, from the hand clicks
    features: Features
    clicked_pixels: np.ndarray
    clicked_metres: np.ndarray


@dataclass(frozen=True)
class SideEstimate:
    """Calibration of one frame propagated from one keyframe."""

    keyframe_index: int
    matrix: np.ndarray | None
    matches: int
    inliers: int


@dataclass(frozen=True)
class FrameCalibration:
    frame_index: int
    matrix: np.ndarray | None  # None means "sem calibração"
    sides: tuple[SideEstimate, ...]
    next_weight: float | None  # weight of the later keyframe when two were blended
    disagreement_metres: float | None
    reason: str | None = None


def project(matrix: np.ndarray, points: np.ndarray) -> np.ndarray:
    pts = np.asarray(points, dtype=np.float64).reshape(-1, 1, 2)
    return cv2.perspectiveTransform(pts, np.asarray(matrix, dtype=np.float64)).reshape(-1, 2)


def _depth(matrix: np.ndarray, points: np.ndarray) -> np.ndarray:
    return np.c_[points, np.ones(len(points))] @ matrix[2]


def visible_pixels(
    matrix: np.ndarray, metres: np.ndarray, lens: Lens, frame_mask: FrameMask
) -> tuple[np.ndarray, np.ndarray]:
    """Return ``(visible, raw pixels)`` for pitch points under a calibration."""
    inverse = np.linalg.inv(matrix)
    depth = _depth(inverse, metres)
    # The pitch is in front of the camera where the depth sign matches the lower image centre.
    anchor = project(matrix, np.array([[lens.width / 2, lens.height * 0.6]]))
    sign = np.sign(_depth(inverse, anchor)[0])
    pixels = lens.distort(project(inverse, metres))
    visible = np.array(
        [
            d * sign > 0 and x < lens.width and y < lens.height and frame_mask.is_usable(x, y)
            for d, (x, y) in zip(depth, pixels, strict=True)
        ],
        dtype=bool,
    )
    return visible, pixels


def draw_overlay(image: np.ndarray, matrix: np.ndarray, lens: Lens) -> np.ndarray:
    """Pitch lines and the (0,0) marker, bent by the lens like the real lines."""
    output = image.copy()
    inverse = np.linalg.inv(matrix)
    anchor = project(matrix, np.array([[lens.width / 2, lens.height * 0.6]]))
    sign = np.sign(_depth(inverse, anchor)[0])
    for polyline in FIELD_POLYLINES:
        dense = np.concatenate([np.linspace(a, b, 40) for a, b in pairwise(np.array(polyline))])
        undistorted = project(inverse, dense)
        # Skip points behind the camera or so far out that the lens model means nothing.
        near = np.linalg.norm(undistorted - (lens.width / 2, lens.height / 2), axis=1)
        keep = (_depth(inverse, dense) * sign > 0) & (near < lens.width)
        pixels = np.rint(lens.distort(undistorted).clip(-8000, 8000)).astype(np.int32)
        for k in range(len(pixels) - 1):
            if keep[k] and keep[k + 1]:
                cv2.line(output, pixels[k].tolist(), pixels[k + 1].tolist(), (0, 255, 255), 2)
    origin = lens.distort(project(inverse, np.array([[0.0, 0.0]])))[0]
    if _depth(inverse, np.array([[0.0, 0.0]]))[0] * sign > 0 and np.abs(origin).max() < 8000:
        x, y = (round(float(v)) for v in origin)
        cv2.circle(output, (x, y), 7, (0, 0, 255), -1)
        cv2.putText(output, "(0,0)", (x + 9, y - 9), 0, 0.7, (0, 0, 255), 2, cv2.LINE_AA)
    return output


def player_mask(image: np.ndarray) -> np.ndarray:
    """255 everywhere except around small non-grass blobs standing on the grass."""
    mask = np.full(image.shape[:2], 255, dtype=np.uint8)
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    grass = cv2.inRange(hsv, (30, 50, 40), (90, 255, 255))
    contours, hierarchy = cv2.findContours(grass, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    if hierarchy is None:
        return mask
    for contour, (_, _, _, parent) in zip(contours, hierarchy[0], strict=True):
        if parent < 0:
            continue  # only holes inside the grass
        x, y, width, height = cv2.boundingRect(contour)
        if 8 <= height <= 130 and width <= 90:
            cv2.rectangle(mask, (x - 6, y - 6), (x + width + 6, y + height + 6), 0, -1)
    return mask


def board_mask(matrix: np.ndarray, image_size: tuple[int, int]) -> np.ndarray:
    """255 everywhere except where the LED boards around a calibrated frame stand."""
    width, height = image_size
    mask = np.full((height, width), 255, dtype=np.uint8)
    inverse = np.linalg.inv(matrix)
    anchor = project(matrix, np.array([[width / 2, height * 0.6]]))
    sign = np.sign(_depth(inverse, anchor)[0])
    lift = np.array([0, round(height * 0.033)])  # boards rise above their ground strip
    for x0, y0, x1, y1 in _BOARD_STRIPS:
        corners = np.array([(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)], dtype=np.float64)
        edge = np.concatenate([np.linspace(a, b, 60) for a, b in pairwise(corners)])
        front = edge[_depth(inverse, edge) * sign > 0]
        if len(front) < 3:
            continue
        polygon = np.rint(project(inverse, front).clip(-8000, 8000)).astype(np.int32)
        cv2.fillPoly(mask, [polygon], 0)
        cv2.fillPoly(mask, [polygon - lift.astype(np.int32)], 0)
    return mask


class MotionEstimator:
    """Detect scenery features and propagate keyframe calibrations to other frames."""

    def __init__(
        self,
        image_size: tuple[int, int],
        frame_mask: FrameMask | None = None,
        config: CameraMotionConfig | None = None,
    ) -> None:
        self.image_size = (int(image_size[0]), int(image_size[1]))
        self.frame_mask = frame_mask or FrameMask()
        self.config = config or CameraMotionConfig()
        width, height = self.image_size
        self.lens = Lens(width, height, self.config.lens_k1 or 0.0)
        self.frame_mask.validate(width, height)
        white = np.full((height, width, 3), 255, dtype=np.uint8)
        self._static = self.frame_mask.apply(white)[:, :, 0]
        self._orb = cv2.ORB_create(self.config.features)
        grid = np.stack(
            np.meshgrid(np.linspace(0, width - 1, 17), np.linspace(0, height - 1, 11)), axis=-1
        ).reshape(-1, 2)
        self._grid = grid[[self._static[int(y), int(x)] > 0 for x, y in grid]]

    def detect(self, image: np.ndarray, matrix: np.ndarray | None = None) -> Features:
        """Features outside the interface, the players and, if calibrated, the LED boards."""
        if (image.shape[1], image.shape[0]) != self.image_size:
            raise ValueError(f"Frame size differs from {self.image_size}")
        mask = cv2.bitwise_and(self._static, player_mask(image))
        if matrix is not None:
            mask = cv2.bitwise_and(mask, board_mask(matrix, self.image_size))
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        keypoints, descriptors = self._orb.detectAndCompute(gray, mask)
        points = np.asarray([kp.pt for kp in keypoints], dtype=np.float64).reshape(-1, 2)
        return Features(points, descriptors)

    def _matches(self, source: Features, target: Features) -> tuple[np.ndarray, np.ndarray]:
        """Raw pixel pairs that pass the ratio test."""
        empty = np.empty((0, 2))
        if source.descriptors is None or target.descriptors is None or len(target.points) < 2:
            return empty, empty
        pairs = cv2.BFMatcher(cv2.NORM_HAMMING).knnMatch(
            source.descriptors, target.descriptors, k=2
        )
        good = [
            p[0] for p in pairs if len(p) == 2 and p[0].distance < self.config.ratio * p[1].distance
        ]
        return (
            source.points[[m.queryIdx for m in good]].reshape(-1, 2),
            target.points[[m.trainIdx for m in good]].reshape(-1, 2),
        )

    def estimate_lens_k1(self, features: Sequence[Features]) -> float:
        """``k1`` under which keyframe pairs are best explained by a homography.

        A rotating, zooming camera relates two views exactly by a homography once
        the distortion is removed. Returns 0 when no pair has enough matches.
        """
        pairs = []
        for step in (1, 2):
            for first, second in zip(features, features[step:], strict=False):
                source, target = self._matches(first, second)
                if len(source) >= self.config.min_inliers:
                    pairs.append((source, target))
        if not pairs:
            return 0.0
        limit = 1.5 * self.config.ransac_threshold_px
        scores = []
        for k1 in _K1_CANDIDATES:
            lens = Lens(*self.image_size, float(k1))
            score = 0.0
            for source, target in pairs:
                a, b = lens.undistort(source), lens.undistort(target)
                cv2.setRNGSeed(0)
                homography, _ = cv2.findHomography(
                    a, b, cv2.RANSAC, self.config.ransac_threshold_px, maxIters=5000
                )
                if homography is None:
                    score += len(a) * limit**2
                    continue
                error = np.linalg.norm(project(homography, a) - b, axis=1)
                score += float((np.minimum(error, limit) ** 2).sum())
            scores.append(score)
        return float(_K1_CANDIDATES[int(np.argmin(scores))])

    def motion(self, source: Features, target: Features) -> tuple[np.ndarray | None, int, int]:
        """Return ``(H or None, matches, inliers)``; H relates undistorted pixels."""
        raw_source, raw_target = self._matches(source, target)
        matches = len(raw_source)
        if matches < max(4, self.config.min_inliers):
            return None, matches, 0
        src, dst = self.lens.undistort(raw_source), self.lens.undistort(raw_target)
        homography, inlier_mask = cv2.findHomography(
            src, dst, cv2.RANSAC, self.config.ransac_threshold_px, maxIters=5000, confidence=0.999
        )
        if homography is None or inlier_mask is None or not np.isfinite(homography).all():
            return None, matches, 0
        inside = dst[inlier_mask.ravel() > 0]
        inliers = len(inside)
        width, height = self.image_size
        if inliers < self.config.min_inliers:
            return None, matches, inliers
        # Inliers packed in one corner cannot constrain the rest of the frame.
        hull = cv2.contourArea(cv2.convexHull(inside.astype(np.float32)))
        determinant = float(np.linalg.det(homography))
        if hull < self.config.min_inlier_area_ratio * width * height or determinant <= 0:
            return None, matches, inliers
        return homography, matches, inliers

    def propagate(self, keyframe: Keyframe, target: Features) -> SideEstimate:
        homography, matches, inliers = self.motion(keyframe.features, target)
        matrix = None
        if homography is not None:
            matrix = keyframe.matrix @ np.linalg.inv(homography)
            matrix = matrix / matrix[2, 2]
        return SideEstimate(keyframe.frame_index, matrix, matches, inliers)

    def estimate(
        self, frame_index: int, target: Features, keyframes: Sequence[Keyframe]
    ) -> FrameCalibration:
        """Calibrate one frame from the keyframes bracketing it (sorted by frame index)."""
        exact = next((k for k in keyframes if k.frame_index == frame_index), None)
        if exact is not None:
            side = SideEstimate(frame_index, exact.matrix, 0, 0)
            return FrameCalibration(frame_index, exact.matrix, (side,), None, None)
        previous = [k for k in keyframes if k.frame_index < frame_index][-1:]
        following = [k for k in keyframes if k.frame_index > frame_index][:1]
        sides = tuple(self.propagate(k, target) for k in previous + following)
        usable = [side for side in sides if side.matrix is not None]
        if not usable:
            return FrameCalibration(
                frame_index, None, sides, None, None, "poucas correspondências confiáveis"
            )
        if len(usable) == 1:
            return FrameCalibration(frame_index, usable[0].matrix, sides, None, None)
        first, second = usable
        weight = (frame_index - first.keyframe_index) / (
            second.keyframe_index - first.keyframe_index
        )
        matrix, disagreement = self.blend(first.matrix, second.matrix, weight)
        if matrix is None or disagreement > self.config.max_disagreement_metres:
            reason = f"quadros-chave discordam ({disagreement:.2f} m)"
            return FrameCalibration(frame_index, None, sides, weight, disagreement, reason)
        return FrameCalibration(frame_index, matrix, sides, weight, disagreement)

    def blend(
        self, first: np.ndarray, second: np.ndarray, weight: float
    ) -> tuple[np.ndarray | None, float]:
        """Mix two calibrations over the pitch pixels; also return their median distance."""
        grid = self.lens.undistort(self._grid)
        a, b = project(first, grid), project(second, grid)
        low, high = np.array([-5.0, -5.0]), np.array([FIELD_LENGTH + 5, FIELD_WIDTH + 5])
        on_pitch = ((a >= low) & (a <= high) & (b >= low) & (b <= high)).all(axis=1)
        if on_pitch.sum() < 8:
            return None, float("inf")
        disagreement = float(np.median(np.linalg.norm(a - b, axis=1)[on_pitch]))
        mixed = (1 - weight) * a[on_pitch] + weight * b[on_pitch]
        matrix, _ = cv2.findHomography(grid[on_pitch], mixed, 0)
        return matrix, disagreement


def load_keyframes(
    calibration_dir: str | Path, estimator_mask: FrameMask, config: CameraMotionConfig
) -> tuple[dict, MotionEstimator, list[Keyframe]]:
    """Read the accepted keyframes of a TA-121 calibration folder (read only)."""
    manifest_path, manifest = load_manifest(calibration_dir)
    video = manifest["video"]
    estimator = MotionEstimator((video["width"], video["height"]), estimator_mask, config)
    loaded = []
    for entry in sorted(manifest["keyframes"], key=lambda item: item["frame_index"]):
        if entry["status"] != "feito":
            continue
        image = cv2.imread(str(manifest_path.parent / entry["image"]))
        if image is None or sha256_frame(image) != entry["frame_sha256"]:
            raise ValueError(f"Quadro-chave {entry['frame_index']} ausente ou alterado")
        result = load_calibration(manifest_path.parent / entry["calibration"])
        loaded.append((entry["frame_index"], result, estimator.detect(image, result.matrix)))
    if not loaded:
        raise ValueError("Nenhum quadro-chave calibrado no manifesto")
    if estimator.config.lens_k1 is None:
        k1 = estimator.estimate_lens_k1([features for _, _, features in loaded])
        estimator.lens = Lens(*estimator.image_size, k1)

    keyframes = []
    for index, result, features in loaded:
        pixels = np.asarray([p.pixel for p in result.points], dtype=np.float64)
        metres = np.asarray([p.metre for p in result.points], dtype=np.float64)
        inliers = np.asarray(result.inliers, dtype=bool)
        matrix, _ = cv2.findHomography(
            estimator.lens.undistort(pixels[inliers]), metres[inliers], 0
        )
        if matrix is None:
            raise ValueError(f"Não foi possível ajustar o quadro-chave {index}")
        keyframes.append(Keyframe(index, matrix, features, pixels, metres))
    return manifest, estimator, keyframes


def _stats(values: Iterable[float]) -> dict | None:
    data = np.asarray(list(values), dtype=np.float64)
    if not len(data):
        return None
    return {
        "median_metres": round(float(np.median(data)), 3),
        "mean_metres": round(float(data.mean()), 3),
        "max_metres": round(float(data.max()), 3),
        "points": len(data),
    }


def evaluate_held_out(
    estimator: MotionEstimator, keyframes: Sequence[Keyframe], held_out: Sequence[Sequence[int]]
) -> dict:
    """Measure drift on calibrated frames removed from the keyframe set.

    Each group in ``held_out`` is removed together. ``clicked`` compares with the
    hand-clicked landmarks; ``visible`` compares every pitch landmark visible in
    the frame with where the frame's own hand calibration puts it.
    """
    by_index = {k.frame_index: k for k in keyframes}
    rows, clicked, visible = [], [], []
    for group in held_out:
        remaining = [k for k in keyframes if k.frame_index not in set(group)]
        for index in group:
            truth = by_index[index]
            result = estimator.estimate(index, truth.features, remaining)
            row = {
                "frame_index": index,
                "sources": [s.keyframe_index for s in result.sides],
                "inliers": [s.inliers for s in result.sides],
                # Without a later (or earlier) keyframe the estimate is an extrapolation.
                "extrapolated": len(result.sides) < 2,
            }
            if result.matrix is None:
                rows.append(row | {"clicked": None, "visible": None, "reason": result.reason})
                continue
            clicks = estimator.lens.undistort(truth.clicked_pixels)
            a = np.linalg.norm(project(result.matrix, clicks) - truth.clicked_metres, axis=1)
            seen, pixels = visible_pixels(
                truth.matrix, _FIELD_METRES, estimator.lens, estimator.frame_mask
            )
            seen_pixels = estimator.lens.undistort(pixels[seen])
            b = np.linalg.norm(
                project(result.matrix, seen_pixels) - project(truth.matrix, seen_pixels), axis=1
            )
            clicked.extend(a)
            visible.extend(b)
            rows.append(row | {"clicked": _stats(a), "visible": _stats(b)})
    return {"frames": rows, "clicked": _stats(clicked), "visible": _stats(visible)}


def drift_report(estimator: MotionEstimator, keyframes: Sequence[Keyframe]) -> dict:
    indices = [k.frame_index for k in keyframes]
    return {
        "leave_one_out": evaluate_held_out(estimator, keyframes, [[i] for i in indices]),
        "alternate_even_positions": evaluate_held_out(estimator, keyframes, [indices[1::2]]),
        "alternate_odd_positions": evaluate_held_out(estimator, keyframes, [indices[0::2]]),
    }


def continuity_error(
    estimator: MotionEstimator,
    previous: np.ndarray,
    current: np.ndarray,
    homography: np.ndarray,
) -> float:
    """Apparent displacement (metres) of static ground between two consecutive frames."""
    pixels = estimator.lens.undistort(estimator._grid)
    before = project(previous, pixels)
    on_pitch = ((before >= 0) & (before <= (FIELD_LENGTH, FIELD_WIDTH))).all(axis=1)
    if not on_pitch.any():
        return float("nan")
    after = project(current, project(homography, pixels[on_pitch]))
    return float(np.median(np.linalg.norm(after - before[on_pitch], axis=1)))


def load_camera_calibration(path: str | Path) -> CameraCalibration:
    """Read the lens and the per-frame matrices (None = omit that frame's entities)."""
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if payload.get("schema_version") != REPORT_SCHEMA_VERSION:
        raise ValueError("Unsupported camera calibration schema version")
    matrices = {}
    for item in payload["frames"]:
        matrix = item["matrix_undistorted_pixel_to_metre"]
        matrices[item["frame_index"]] = None if matrix is None else np.asarray(matrix)
    return CameraCalibration(Lens(**payload["lens"]), matrices)


def _frame_record(result: FrameCalibration, continuity: float | None) -> dict:
    return {
        "frame_index": result.frame_index,
        "matrix_undistorted_pixel_to_metre": None
        if result.matrix is None
        else result.matrix.tolist(),
        "sources": [
            {"keyframe": s.keyframe_index, "matches": s.matches, "inliers": s.inliers}
            for s in result.sides
        ],
        "next_keyframe_weight": result.next_weight,
        "disagreement_metres": result.disagreement_metres,
        "continuity_error_metres": continuity,
        "reason": result.reason,
    }


def _annotate(frame: np.ndarray, result: FrameCalibration, lens: Lens) -> np.ndarray:
    if result.matrix is None:
        output, text, color = frame.copy(), "SEM CALIBRACAO", (0, 0, 255)
    else:
        output = draw_overlay(frame, result.matrix, lens)
        text, color = "calibrado", (255, 255, 255)
    sources = " ".join(f"kf{s.keyframe_index}:{s.inliers}" for s in result.sides)
    weight = "" if result.next_weight is None else f" peso={result.next_weight:.2f}"
    label = f"quadro {result.frame_index} | {text} | {sources}{weight}"
    cv2.putText(output, label, (110, 40), cv2.FONT_HERSHEY_SIMPLEX, 0.9, color, 2, cv2.LINE_AA)
    return output


def process_video(
    video_path: str | Path,
    calibration_dir: str | Path,
    output_dir: str | Path,
    *,
    frame_mask: FrameMask | None = None,
    config: CameraMotionConfig | None = None,
    write_video: bool = True,
) -> dict:
    """Calibrate every frame, measure drift, and write the report and verification video."""
    video_path, output = Path(video_path), Path(output_dir).expanduser()
    source = Path(calibration_dir).expanduser().resolve()
    if output.resolve().is_relative_to(source if source.is_dir() else source.parent):
        raise ValueError("A saída não pode ficar dentro da pasta de calibração (somente leitura)")
    mask = frame_mask or FrameMask()
    manifest, estimator, keyframes = load_keyframes(source, mask, config or CameraMotionConfig())
    if sha256_file(video_path) != manifest["video"]["sha256"]:
        raise ValueError("O vídeo não é o mesmo usado para extrair os quadros-chave")
    output.mkdir(parents=True, exist_ok=True)
    drift = drift_report(estimator, keyframes)

    writer = None
    if write_video:
        writer = cv2.VideoWriter(
            str(output / VIDEO_FILENAME),
            cv2.VideoWriter_fourcc(*"mp4v"),
            manifest["video"]["fps"],
            estimator.image_size,
        )
        if not writer.isOpened():
            raise OSError("OpenCV não conseguiu criar o vídeo de verificação")
    records: list[dict] = []
    previous: tuple[FrameCalibration, Features] | None = None
    try:
        with open_frames(video_path) as stream:
            for index, frame in stream:
                features = estimator.detect(frame)
                result = estimator.estimate(index, features, keyframes)
                continuity = None
                if previous and previous[0].matrix is not None and result.matrix is not None:
                    homography, _, _ = estimator.motion(previous[1], features)
                    if homography is not None:
                        value = continuity_error(
                            estimator, previous[0].matrix, result.matrix, homography
                        )
                        continuity = value if isfinite(value) else None
                previous = (result, features)
                records.append(_frame_record(result, continuity))
                if writer:
                    writer.write(_annotate(frame, result, estimator.lens))
                if index % 100 == 0:
                    print(f"quadro {index}/{manifest['video']['frame_count']}", flush=True)
    finally:
        if writer:
            writer.release()

    steps = [r["continuity_error_metres"] for r in records if r["continuity_error_metres"]]
    uncalibrated = [
        r["frame_index"] for r in records if r["matrix_undistorted_pixel_to_metre"] is None
    ]
    summary = {
        "frames": len(records),
        "calibrated_frames": len(records) - len(uncalibrated),
        "uncalibrated_frames": len(uncalibrated),
        "uncalibrated_frame_indices": uncalibrated,
        "single_source_frames": sum(
            r["matrix_undistorted_pixel_to_metre"] is not None and r["next_keyframe_weight"] is None
            for r in records
        ),
        "keyframes": [k.frame_index for k in keyframes],
        "continuity_median_metres": round(float(np.median(steps)), 4) if steps else None,
        "continuity_p99_metres": round(float(np.percentile(steps, 99)), 4) if steps else None,
        "continuity_max_metres": round(float(np.max(steps)), 4) if steps else None,
    }
    report = {
        "schema_version": REPORT_SCHEMA_VERSION,
        "video_sha256": manifest["video"]["sha256"],
        "lens": asdict(estimator.lens),
        "summary": summary,
        "drift": drift,
        "frames": records,
    }
    (output / REPORT_FILENAME).write_text(
        json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return report


def _parse_rect(raw: str) -> PixelRect:
    try:
        return PixelRect(*(int(value) for value in raw.split(",")))
    except (TypeError, ValueError) as error:
        raise argparse.ArgumentTypeError(f"Use left,top,right,bottom: {error}") from error


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Propaga a calibração dos quadros-chave por todo o vídeo."
    )
    parser.add_argument("--video", required=True)
    parser.add_argument("--calibration", required=True, help="Pasta com o manifest.json (TA-121)")
    parser.add_argument("--output", help="Padrão: ~/.taticanalytics/camera_motion/<clipe>")
    parser.add_argument("--roi", type=_parse_rect, help="Área útil: left,top,right,bottom")
    parser.add_argument(
        "--ignore",
        type=_parse_rect,
        action="append",
        default=[],
        help="Retângulo a ignorar (marca d'água, botões); pode repetir",
    )
    parser.add_argument("--config", help="JSON de configuração do pipeline")
    parser.add_argument("--no-video", action="store_true", help="Não gerar o vídeo de verificação")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    output = args.output or (
        Path.home() / ".taticanalytics" / "camera_motion" / Path(args.video).stem
    )
    try:
        config = load_config(args.config).camera_motion if args.config else None
        report = process_video(
            args.video,
            args.calibration,
            output,
            frame_mask=FrameMask.from_rects(args.roi, args.ignore),
            config=config,
            write_video=not args.no_video,
        )
    except (OSError, ValueError, RuntimeError) as error:
        print(f"ERRO: {error}", file=sys.stderr)
        return 1
    summary: Mapping = report["summary"]
    print(f"Distorção de lente k1: {report['lens']['k1']}")
    print(
        f"Quadros: {summary['frames']} | calibrados: {summary['calibrated_frames']} | "
        f"sem calibração: {summary['uncalibrated_frames']}"
    )
    for name, result in report["drift"].items():
        print(f"{name}: cliques {result['clicked']} | visíveis {result['visible']}")
    print(f"Saída em: {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
