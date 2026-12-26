"""Follow a panning/zooming camera by propagating keyframe calibrations (TA-109).

For each frame the fixed scenery is matched against the hand-calibrated
keyframes around it. With ``H_rc`` mapping keyframe pixels to frame pixels, the
frame calibration is ``M_ref @ inv(H_rc)``. All of this happens in pixels with
the lens distortion removed (one radial term ``k1``, estimated from the scenery
matches between keyframes, without clicks), so every matrix here maps
*undistorted* pixels to metres: use ``CameraCalibration``. The estimates of the previous and
next keyframes are blended linearly in time; temporal checks reject inconsistent steps.
A single keyframe is trusted only near in time and with many inliers, and the
correction of the neighbouring blended frames fades out over it
(``fade_single_source``). A frame without a reliable estimate has no matrix: callers must omit its
entities and never reuse a previous matrix.

Outputs default to ``~/.taticanalytics/camera_motion/<clip-stem>/`` (outside
Git). The keyframe calibration folder is only read.
"""

from __future__ import annotations

import argparse
import copy
import json
import sys
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from itertools import pairwise
from math import isfinite
from pathlib import Path

import cv2
import numpy as np

from calibration import _valid_matrix, load_calibration
from config import CameraMotionConfig, load_config
from exporter import CalibrationProvenance
from field_model import FIELD_LENGTH, FIELD_POINTS, FIELD_POLYLINES, FIELD_WIDTH
from keyframes import load_manifest, resolve_manifest_path, sha256_file, sha256_frame
from main import inspect_video
from video_io import FrameMask, PixelRect, open_frames

REPORT_SCHEMA_VERSION = 1
# Bump when fixed-camera estimation or its required diagnostics change.
# External v1 reports and manual checkpoint identities are independent of this version.
FIXED_CAMERA_CACHE_VERSION = 1
_K1_CANDIDATES = np.round(np.arange(-0.12, 0.1201, 0.01), 3)
_LENS_MIN_MOTION_DIAGONAL = 0.01
_LENS_MIN_PAIRS = 1
_LENS_MIN_GAIN_PX2 = 0.05
_LENS_MIN_RELATIVE_GAIN = 0.05
_LENS_MIN_IMPROVING_FOLDS = 0.75
_LENS_SINGLE_PAIR_MIN_IMPROVING_FOLDS = 1.0
_LENS_MIN_TRAIN_MATCHES = 30
_LENS_MIN_TEST_MATCHES = 10
_LENS_TIE_TOLERANCE_PX2 = 0.01
_LENS_TIE_RELATIVE_TOLERANCE = 0.01
_LENS_MAX_NEAR_MINIMUM_SPAN = 0.04
_LENS_MAX_ABS_K1 = 0.25  # same bound as docs/reference/calibration-sidecar-v1.md
_TEMPORAL_MAX_BRIDGE_FRAMES = 4
_TEMPORAL_MIN_TRUSTED_RUN_FRAMES = 10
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
class LensEstimate:
    """Evidence for k1, separate from the persisted geometric lens model.

    An inconclusive result uses zero as an assumption, not as a measured lens.
    MSE values are clipped reprojection errors in the original pixel coordinates.
    """

    k1: float
    status: str
    reason: str | None = None
    qualified_pairs: int = 0
    baseline_mse_px2: float | None = None
    best_mse_px2: float | None = None
    candidate_k1: float | None = None
    score_method: str | None = None
    folds_total: int = 0
    folds_improved: int = 0
    absolute_gain_px2: float | None = None
    relative_gain: float | None = None


@dataclass(frozen=True)
class CameraCalibration:
    """Per-frame calibration of a clip, as written by ``process_video``."""

    lens: Lens
    matrices: dict[int, np.ndarray | None]  # undistorted pixel -> metre
    provenance: dict[int, CalibrationProvenance] = field(default_factory=dict)
    fixed_camera: bool = False  # Whether the report says fixed_camera made it.
    suspected_cut_frame: int | None = None

    def entities_to_metre(
        self, frame_index: int, boxes: Sequence[Sequence[float]]
    ) -> list[tuple[float, float]]:
        """Foot positions of ``(x1, y1, x2, y2)`` boxes; empty for an uncalibrated frame.

        Frame indices start at 1; an index outside the clip raises ``ValueError``.
        """
        if frame_index not in self.matrices:
            raise ValueError(f"Frame {frame_index} is not in this calibration (indices start at 1)")
        matrix = self.matrices[frame_index]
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
    inliers: np.ndarray | None = None  # clicks used by the fit; None means all
    # Detected without the hand calibration, as for any video frame (drift measurement).
    target_features: Features | None = None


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
        self.lens_estimation = LensEstimate(
            self.lens.k1,
            "explicit" if self.config.lens_k1 is not None else "inconclusive",
            None if self.config.lens_k1 is not None else "estimação ainda não executada",
        )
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
        candidates = [
            p[0] for p in pairs if len(p) == 2 and p[0].distance < self.config.ratio * p[1].distance
        ]
        # Repeated structures must not count the same target feature many times.
        unique = {}
        for match in sorted(candidates, key=lambda m: m.distance):
            unique.setdefault(match.trainIdx, match)
        good = list(unique.values())
        return (
            source.points[[m.queryIdx for m in good]].reshape(-1, 2),
            target.points[[m.trainIdx for m in good]].reshape(-1, 2),
        )

    def estimate_lens_k1(self, features: Sequence[Features]) -> float:
        """Compatibility interface: return k1, using zero when evidence is inconclusive."""
        return self.estimate_lens(features).k1

    def _lens_folds(
        self, source: np.ndarray, target: np.ndarray
    ) -> list[tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]]:
        """Four spatial holdouts fixed in raw coordinates, independent of candidate k1.

        Checkerboard groups of a 4x4 grid keep held-out cells distributed across
        the image. Drop an entire pair if any fold lacks sufficient evidence.
        """
        cells = np.clip((source / np.asarray(self.image_size) * 4).astype(int), 0, 3)
        groups = (cells[:, 0] + 2 * cells[:, 1]) % 4
        folds = []
        for group in range(4):
            test = groups == group
            if test.sum() < _LENS_MIN_TEST_MATCHES or (~test).sum() < _LENS_MIN_TRAIN_MATCHES:
                return []
            folds.append((source[~test], target[~test], source[test], target[test]))
        return folds

    def _lens_fold_mse(
        self, lens: Lens, fold: tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]
    ) -> float:
        """Fit on training correspondences and score only the spatial holdout."""
        train_source, train_target, test_source, test_target = fold
        limit = 1.5 * self.config.ransac_threshold_px
        cv2.setRNGSeed(0)
        homography, _ = cv2.findHomography(
            lens.undistort(train_source),
            lens.undistort(train_target),
            cv2.RANSAC,
            self.config.ransac_threshold_px,
            maxIters=5000,
        )
        if homography is None or not np.isfinite(homography).all():
            return limit**2
        predicted = lens.distort(project(homography, lens.undistort(test_source)))
        error = np.linalg.norm(predicted - test_target, axis=1)
        error = np.where(np.isfinite(error), error, limit)
        return float(np.mean(np.minimum(error, limit) ** 2))

    def estimate_lens(self, features: Sequence[Features]) -> LensEstimate:
        """Estimate a lens only with measurable motion and an identifiable minimum.

        Score only held-out spatial correspondences in raw pixels: training error
        can reward fitting noise and distorted coordinates reward compression.
        This method has no side effects, including during held-out evaluation.
        """
        if self.config.lens_k1 is not None:
            return LensEstimate(self.config.lens_k1, "explicit")
        qualified_pairs = 0
        folds = []
        minimum_motion = _LENS_MIN_MOTION_DIAGONAL * np.hypot(*self.image_size)
        for step in (1, 2):
            for first, second in zip(features, features[step:], strict=False):
                source, target = self._matches(first, second)
                if (
                    len(source) >= self.config.min_inliers
                    and np.median(np.linalg.norm(target - source, axis=1)) >= minimum_motion
                ):
                    pair_folds = self._lens_folds(source, target)
                    if pair_folds:
                        qualified_pairs += 1
                        folds.extend(pair_folds)
        if qualified_pairs < _LENS_MIN_PAIRS:
            return LensEstimate(
                0.0,
                "inconclusive",
                "movimento ou correspondências espaciais insuficientes",
                qualified_pairs,
                score_method="spatial_cross_validation",
                folds_total=len(folds),
            )
        fold_scores = np.asarray(
            [
                [self._lens_fold_mse(Lens(*self.image_size, float(k1)), fold) for fold in folds]
                for k1 in _K1_CANDIDATES
            ]
        )
        scores = np.average(fold_scores, axis=1, weights=[len(fold[2]) for fold in folds])
        best_index = int(np.argmin(scores))
        candidate = float(_K1_CANDIDATES[best_index])
        best = float(scores[best_index])
        zero_index = int(np.flatnonzero(_K1_CANDIDATES == 0.0)[0])
        baseline = float(scores[zero_index])
        gain = baseline - best
        relative_gain = gain / baseline if baseline > 0 else 0.0
        improved = int(np.count_nonzero(fold_scores[best_index] < fold_scores[zero_index] - 1e-12))
        min_improving_ratio = (
            _LENS_SINGLE_PAIR_MIN_IMPROVING_FOLDS
            if qualified_pairs == 1
            else _LENS_MIN_IMPROVING_FOLDS
        )
        reason = None
        if best_index in (0, len(scores) - 1):
            reason = "mínimo no limite da busca"
        elif gain < max(_LENS_MIN_GAIN_PX2, _LENS_MIN_RELATIVE_GAIN * baseline):
            reason = "melhoria insuficiente em relação a k1=0"
        elif improved / len(folds) < min_improving_ratio:
            reason = "melhoria inconsistente entre partições espaciais"
        else:
            tolerance = max(_LENS_TIE_TOLERANCE_PX2, _LENS_TIE_RELATIVE_TOLERANCE * best)
            near = _K1_CANDIDATES[scores <= best + tolerance]
            if float(np.ptp(near)) > _LENS_MAX_NEAR_MINIMUM_SPAN + 1e-12:
                reason = "mínimo ambíguo: candidatos praticamente empatados"
        return LensEstimate(
            0.0 if reason else candidate,
            "inconclusive" if reason else "estimated",
            reason,
            qualified_pairs,
            baseline,
            best,
            candidate,
            score_method="spatial_cross_validation",
            folds_total=len(folds),
            folds_improved=improved,
            absolute_gain_px2=gain,
            relative_gain=relative_gain,
        )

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
        accepted = inlier_mask.ravel() > 0
        inside = dst[accepted]
        inliers = len(inside)
        width, height = self.image_size
        if inliers < self.config.min_inliers or inliers / matches < self.config.min_inlier_ratio:
            return None, matches, inliers
        # Inliers packed in one corner cannot constrain the rest of the frame.
        hull = cv2.contourArea(cv2.convexHull(inside.astype(np.float32)))
        source_hull = cv2.contourArea(cv2.convexHull(src[accepted].astype(np.float32)))
        if min(hull, source_hull) < self.config.min_inlier_area_ratio * width * height:
            return None, matches, inliers
        if abs(homography[2, 2]) < 1e-12:
            return None, matches, inliers
        homography = homography / homography[2, 2]
        if (
            np.linalg.det(homography) <= 0
            or np.linalg.cond(homography) > 1e12
            or not len(self._grid)
            or (_depth(homography, self.lens.undistort(self._grid)) <= 1e-6).any()
        ):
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
            side = usable[0]
            distance = abs(frame_index - side.keyframe_index)
            reason = None
            if distance > self.config.max_single_source_frames:
                reason = f"fonte única distante ({distance} quadros)"
            elif side.inliers < self.config.min_single_source_inliers:
                reason = f"fonte única fraca ({side.inliers} inliers)"
            matrix = None if reason else side.matrix
            return FrameCalibration(frame_index, matrix, sides, None, None, reason)
        first, second = usable
        weight = (frame_index - first.keyframe_index) / (
            second.keyframe_index - first.keyframe_index
        )
        matrix, disagreement, worst = self.blend(first.matrix, second.matrix, weight)
        reason = None
        if disagreement is None:
            reason = "quadros-chave sem sobreposição no campo"
        elif disagreement > self.config.max_disagreement_metres:
            reason = f"quadros-chave discordam ({disagreement:.2f} m)"
        elif worst > self.config.max_corner_disagreement_metres:
            reason = f"quadros-chave discordam nas bordas ({worst:.2f} m)"
        elif matrix is None:
            reason = "mistura dos quadros-chave sem solução"
        matrix = None if reason else matrix
        return FrameCalibration(frame_index, matrix, sides, weight, disagreement, reason)

    def blend(
        self, first: np.ndarray, second: np.ndarray, weight: float
    ) -> tuple[np.ndarray | None, float | None, float | None]:
        """Mix two calibrations over the pitch pixels.

        Also return their median and largest distance there, or ``None`` for both
        when they do not overlap on the pitch.
        """
        grid = self.lens.undistort(self._grid)
        a, b = project(first, grid), project(second, grid)
        on_pitch = _near_pitch(a) & _near_pitch(b)
        if on_pitch.sum() < 8:
            return None, None, None
        distance = np.linalg.norm(a - b, axis=1)[on_pitch]
        mixed = (1 - weight) * a[on_pitch] + weight * b[on_pitch]
        matrix, _ = cv2.findHomography(grid[on_pitch], mixed, 0)
        return matrix, float(np.median(distance)), float(distance.max())

    def fade_single_source(self, results: Sequence[FrameCalibration]) -> list[FrameCalibration]:
        """Remove the step where a blended stretch turns into a single keyframe.

        A blended frame differs from each of its sides by a metre-to-metre
        correction. Single-source frames receive the correction of the nearest
        blended frames sharing their keyframe, fading to nothing over
        ``single_source_fade_frames``. ``results`` are consecutive frames.
        """
        fade = self.config.single_source_fade_frames
        output = list(results)
        grid = self.lens.undistort(self._grid)
        for position, result in enumerate(results):
            usable = [s for s in result.sides if s.matrix is not None]
            if result.matrix is None or result.next_weight is not None or len(usable) != 1:
                continue
            keyframe = usable[0].keyframe_index
            if keyframe == result.frame_index:
                continue
            corrections = []
            for step in (-1, 1):
                for distance in range(1, fade + 1):
                    other = position + step * distance
                    if not 0 <= other < len(results):
                        break
                    blended = results[other]
                    if blended.matrix is None:
                        break  # Never carry a correction across an uncalibrated gap.
                    if blended.next_weight is None:
                        continue
                    side = next((s for s in blended.sides if s.keyframe_index == keyframe), None)
                    if side is None or side.matrix is None:
                        continue
                    correction = blended.matrix @ np.linalg.inv(side.matrix)
                    corrections.append((1 - distance / (fade + 1), correction))
                    break
            if not corrections:
                continue
            metres = project(result.matrix, grid)
            on_pitch = _near_pitch(metres)
            if on_pitch.sum() < 8:
                continue
            base = metres[on_pitch]
            total = max(1.0, sum(w for w, _ in corrections))
            target = base + sum(w / total * (project(c, base) - base) for w, c in corrections)
            matrix, _ = cv2.findHomography(grid[on_pitch], target, 0)
            if matrix is not None:
                output[position] = replace(result, matrix=matrix)
        return output


def _near_pitch(metres: np.ndarray) -> np.ndarray:
    low, high = np.array([-5.0, -5.0]), np.array([FIELD_LENGTH + 5, FIELD_WIDTH + 5])
    return ((metres >= low) & (metres <= high)).all(axis=1)


def _fit_clicks(
    lens: Lens, pixels: np.ndarray, metres: np.ndarray, inliers: np.ndarray | None
) -> np.ndarray:
    used = slice(None) if inliers is None else inliers
    matrix, _ = cv2.findHomography(lens.undistort(pixels[used]), metres[used], 0)
    if matrix is None:
        raise ValueError("Não foi possível ajustar um quadro-chave")
    return matrix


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
        if not result.is_reliable():
            raise ValueError(f"Quadro-chave {entry['frame_index']} sem calibração confiável")
        features = estimator.detect(image, result.matrix)
        loaded.append((entry["frame_index"], result, features, estimator.detect(image)))
    if not loaded:
        raise ValueError("Nenhum quadro-chave calibrado no manifesto")
    if estimator.config.lens_k1 is None:
        estimator.lens_estimation = estimator.estimate_lens(
            [features for _, _, features, _ in loaded]
        )
        estimator.lens = Lens(*estimator.image_size, estimator.lens_estimation.k1)

    keyframes = []
    for index, result, features, target in loaded:
        pixels = np.asarray([p.pixel for p in result.points], dtype=np.float64)
        metres = np.asarray([p.metre for p in result.points], dtype=np.float64)
        inliers = np.asarray(result.inliers, dtype=bool)
        matrix = _valid_matrix(_fit_clicks(estimator.lens, pixels, metres, inliers))
        keyframes.append(Keyframe(index, matrix, features, pixels, metres, inliers, target))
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

    Each group in ``held_out`` is removed together, and nothing from it is used:
    an estimated ``k1`` comes from the remaining keyframes, and the target frame
    is detected without its hand calibration. ``clicked`` compares with the
    hand-clicked landmarks; ``visible`` compares every pitch landmark visible in
    the frame with where the frame's own hand calibration puts it.
    """
    rows, clicked, visible = [], [], []
    for group in held_out:
        remaining = [k for k in keyframes if k.frame_index not in set(group)]
        removed = [k for k in keyframes if k.frame_index in set(group)]
        model = estimator
        if estimator.config.lens_k1 is None:
            k1 = estimator.estimate_lens_k1([k.features for k in remaining])
            if k1 != estimator.lens.k1:
                model = copy.copy(estimator)
                model.lens = Lens(*estimator.image_size, k1)
                remaining, removed = (
                    [
                        replace(
                            k,
                            matrix=_fit_clicks(
                                model.lens, k.clicked_pixels, k.clicked_metres, k.inliers
                            ),
                        )
                        for k in keyframes_
                    ]
                    for keyframes_ in (remaining, removed)
                )
        by_index = {k.frame_index: k for k in removed}
        for index in group:
            truth = by_index[index]
            result = model.estimate(index, truth.target_features or truth.features, remaining)
            row = {
                "frame_index": index,
                "lens_k1": model.lens.k1,
                "sources": [s.keyframe_index for s in result.sides],
                "inliers": [s.inliers for s in result.sides],
                # Without a later (or earlier) keyframe the estimate is an extrapolation.
                "extrapolated": len(result.sides) < 2,
            }
            if result.matrix is None:
                rows.append(row | {"clicked": None, "visible": None, "reason": result.reason})
                continue
            clicks = model.lens.undistort(truth.clicked_pixels)
            a = np.linalg.norm(project(result.matrix, clicks) - truth.clicked_metres, axis=1)
            seen, pixels = visible_pixels(truth.matrix, _FIELD_METRES, model.lens, model.frame_mask)
            seen_pixels = model.lens.undistort(pixels[seen])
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


def _is_manual_keyframe(result: FrameCalibration) -> bool:
    return any(side.keyframe_index == result.frame_index for side in result.sides)


def _clean_runs(
    results: Sequence[FrameCalibration], errors: Sequence[float | None], limit: float
) -> list[tuple[int, int]]:
    """Maximal contiguous runs of calibrated frames linked by errors within ``limit``."""
    n = len(results)
    runs: list[tuple[int, int]] = []
    i = 0
    while i < n:
        if results[i].matrix is None:
            i += 1
            continue
        start = i
        while (
            i + 1 < n
            and results[i + 1].matrix is not None
            and errors[i + 1] is not None
            and errors[i + 1] <= limit
        ):
            i += 1
        runs.append((start, i))
        i += 1
    return runs


def _is_trusted_run(start: int, end: int, n: int, manual: Sequence[bool]) -> bool:
    """Return whether a clean run is corroborated enough to anchor selective rescue.

    Runs containing a manual keyframe are always trusted. A run bounded on both
    sides by temporal faults (bad transitions or missing frames/motions) must
    span at least ``_TEMPORAL_MIN_TRUSTED_RUN_FRAMES`` frames so short bad
    plateaus cannot masquerade as good anchors. Runs reaching a clip boundary
    need at least one corroborating good edge (length >= 2).
    """
    if any(manual[k] for k in range(start, end + 1)):
        return True
    length = end - start + 1
    if start == 0 and end == n - 1:
        return True
    if start == 0 or end == n - 1:
        return length >= 2
    return length >= _TEMPORAL_MIN_TRUSTED_RUN_FRAMES


def reject_temporal_inconsistency(
    estimator: MotionEstimator,
    results: Sequence[FrameCalibration],
    motions: Sequence[np.ndarray | None],
) -> tuple[list[FrameCalibration], list[float | None]]:
    """Reject inconsistent frames, rescuing neighbours only on isolated unambiguous spikes.

    Compute all checks against the original estimates, so rejecting one frame
    cannot cascade through the clip. Hand-calibrated keyframes are never
    nullified. By default every non-manual endpoint of a bad transition and any
    short untrusted run touching a bad transition are rejected. Neighbours are
    rescued only when two trusted clean runs corroborate each other across an
    isolated short disturbance (within ``_TEMPORAL_MAX_BRIDGE_FRAMES``) or when
    a single bad edge between trusted runs has strictly one valid single-frame
    bridge. Ambiguous ties, step changes, and repeated-jump bursts reject
    conservatively. No matrix is copied or interpolated into a rejected frame.
    A propagated single-source estimate also needs at least one measurable,
    consistent neighbour. Missing temporal evidence is never reported as zero error.
    """
    if len(results) != len(motions):
        raise ValueError("Cada quadro precisa de uma entrada de movimento")
    n = len(results)
    limit = estimator.config.max_continuity_metres
    errors: list[float | None] = [None] * n
    for i in range(1, n):
        before, current, motion = results[i - 1].matrix, results[i].matrix, motions[i]
        if before is None or current is None or motion is None:
            continue
        value = continuity_error(estimator, before, current, motion)
        if isfinite(value):
            errors[i] = value

    manual = [_is_manual_keyframe(r) for r in results]
    bad_edges = [i for i in range(1, n) if errors[i] is not None and errors[i] > limit]
    bad_set = set(bad_edges)

    bridge_cache: dict[tuple[int, int], float | None] = {}

    def bridged_error(a: int, b: int) -> float | None:
        key = (a, b)
        if key in bridge_cache:
            return bridge_cache[key]
        if not (0 <= a < b < n) or b - a > _TEMPORAL_MAX_BRIDGE_FRAMES:
            bridge_cache[key] = None
            return None
        if results[a].matrix is None or results[b].matrix is None:
            bridge_cache[key] = None
            return None
        if b - a == 1:
            bridge_cache[key] = errors[b]
            return errors[b]
        homography = np.eye(3, dtype=np.float64)
        for k in range(a + 1, b + 1):
            motion = motions[k]
            if motion is None:
                bridge_cache[key] = None
                return None
            homography = motion @ homography
        val = continuity_error(estimator, results[a].matrix, results[b].matrix, homography)
        result_val = val if isfinite(val) else None
        bridge_cache[key] = result_val
        return result_val

    reasons: dict[int, str] = {}
    if bad_edges:
        runs = _clean_runs(results, errors, limit)
        run_of: dict[int, tuple[int, int]] = {}
        trusted_runs: list[tuple[int, int]] = []
        rejected: set[int] = {v for e in bad_edges for v in (e - 1, e) if not manual[v]}

        for start, end in runs:
            for v in range(start, end + 1):
                run_of[v] = (start, end)
            if _is_trusted_run(start, end, n, manual):
                trusted_runs.append((start, end))
            elif start in bad_set or (end + 1) in bad_set:
                for v in range(start, end + 1):
                    if not manual[v]:
                        rejected.add(v)

        for (l_start, a), (b, r_end) in pairwise(trusted_runs):
            if any(results[k].matrix is None for k in range(a, b + 1)):
                continue
            if not any(e in bad_set for e in range(a + 1, b + 1)):
                continue
            if b == a + 1:
                err_l = bridged_error(a - 1, b) if a - 1 >= 0 else None
                err_r = bridged_error(a, b + 1) if b + 1 < n else None
                ok_l = err_l is not None and err_l <= limit
                ok_r = err_r is not None and err_r <= limit
                if ok_l and not ok_r and not manual[a] and a - 1 >= l_start:
                    rejected.discard(b)
                elif ok_r and not ok_l and not manual[b] and b + 1 <= r_end:
                    rejected.discard(a)
            elif b - a <= _TEMPORAL_MAX_BRIDGE_FRAMES:
                err = bridged_error(a, b)
                if err is not None and err <= limit:
                    rejected.discard(a)
                    rejected.discard(b)
                    for v in range(a + 1, b):
                        if not manual[v]:
                            rejected.add(v)

        for v in sorted(rejected):
            if manual[v]:
                continue
            touching = [e for e in (v, v + 1) if e in bad_set]
            if not touching and v in run_of:
                r_start, r_end = run_of[v]
                touching = [e for e in (r_start, r_end + 1) if e in bad_set]
            if not touching:
                reasons[v] = "inconsistência temporal em trecho isolado"
                continue
            worst_e = max(touching, key=lambda e: errors[e] or 0.0)
            value = errors[worst_e]
            reason = f"inconsistência temporal ({value:.3f} m entre quadros "
            reason += f"{results[worst_e - 1].frame_index} e {results[worst_e].frame_index})"
            reasons[v] = reason

    for i, result in enumerate(results):
        single = result.matrix is not None and result.next_weight is None
        if single and not manual[i]:
            neighbours = errors[i : min(i + 2, len(errors))]
            if not any(e is not None for e in neighbours):
                reasons.setdefault(i, "fonte única sem verificação temporal")
    return (
        [
            replace(r, matrix=None, reason=reasons[i]) if i in reasons else r
            for i, r in enumerate(results)
        ],
        errors,
    )


def _load_validation(
    validation_dir: str | Path,
    keyframes: Sequence[Keyframe],
    video_hash: str,
) -> list[tuple[int, np.ndarray | None, np.ndarray | None]]:
    """Validate and preload independent click frames without leaking them into calibration."""
    path, manifest = load_manifest(validation_dir)
    if manifest["video"]["sha256"] != video_hash:
        raise ValueError("A validação pertence a outro vídeo")
    reference_indices = {k.frame_index for k in keyframes}
    if reference_indices.intersection(e["frame_index"] for e in manifest["keyframes"]):
        raise ValueError("Quadros de validação não podem ser quadros-chave de calibração")
    entries: list[tuple[int, np.ndarray | None, np.ndarray | None]] = []
    for entry in manifest["keyframes"]:
        index = entry["frame_index"]
        if entry["status"] != "feito":
            entries.append((index, None, None))
            continue
        image = cv2.imread(str(path.parent / entry["image"]))
        if image is None or sha256_frame(image) != entry["frame_sha256"]:
            raise ValueError(f"Quadro de validação {index} ausente ou alterado")
        truth = load_calibration(path.parent / entry["calibration"])
        pixels = np.array([p.pixel for p in truth.points])
        metres = np.array([p.metre for p in truth.points])
        entries.append((index, pixels, metres))
    return entries


def _score_validation(
    estimator: MotionEstimator,
    results: Sequence[FrameCalibration],
    entries: Sequence[tuple[int, np.ndarray | None, np.ndarray | None]],
) -> dict:
    by_index = {r.frame_index: r for r in results}
    rows, errors = [], []
    for index, pixels, metres in entries:
        if pixels is None or metres is None:
            rows.append({"frame_index": index, "clicked": None, "reason": "cliques pendentes"})
            continue
        result = by_index[index]
        if result.matrix is None:
            rows.append({"frame_index": index, "clicked": None, "reason": result.reason})
            continue
        # Include every click, even those excluded by the validation frame's own fit.
        error = np.linalg.norm(
            project(result.matrix, estimator.lens.undistort(pixels)) - metres, axis=1
        )
        errors.extend(error)
        rows.append({"frame_index": index, "clicked": _stats(error), "reason": None})
    stats = _stats(errors)
    complete = bool(rows) and all(row["clicked"] is not None for row in rows)
    return {
        "truth": "independent_manual_clicks",
        "frames": rows,
        "clicked": stats,
        "complete": complete,
        "meets_error_targets": bool(
            complete and len(errors) and np.median(errors) <= 1.0 and np.max(errors) <= 2.0
        ),
    }


def evaluate_validation(
    estimator: MotionEstimator,
    results: Sequence[FrameCalibration],
    keyframes: Sequence[Keyframe],
    validation_dir: str | Path,
    video_hash: str,
) -> dict:
    """Score independent clicks against the final matrices, after temporal rejection.

    Validation frames never enter feature matching, lens estimation, blending or
    calibration fitting. The TA-121 folder is just a reusable click collector.
    Only the raw clicks and their known field coordinates are used as truth.
    """
    entries = _load_validation(validation_dir, keyframes, video_hash)
    return _score_validation(estimator, results, entries)


def load_camera_calibration(
    path: str | Path,
    video_path: str | Path | None = None,
    *,
    external: bool = False,
    allow_missing_lens: bool = False,
    content: bytes | None = None,
) -> CameraCalibration:
    """Read the lens and the per-frame matrices (None = omit that frame's entities).

    Pass ``video_path`` to make sure the calibration belongs to that video.
    ``allow_missing_lens`` accepts an old report without ``lens``, meaning no distortion.
    ``content`` are the bytes already read from ``path``; the file is then not read again.
    """
    if content is None:
        content = Path(path).read_bytes()
    payload = json.loads(content.decode("utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"The camera calibration must be a JSON object: {path}")
    if payload.get("schema_version") != REPORT_SCHEMA_VERSION:
        raise ValueError("Unsupported camera calibration schema version")
    required = ("lens", "frames") if video_path is None else ("video_sha256", "lens", "frames")
    if allow_missing_lens:
        payload.setdefault("lens", {"width": 1, "height": 1})
    for name in required:
        if name not in payload:
            raise ValueError(f"The camera calibration has no field '{name}': {path}")
    if not isinstance(payload["frames"], list):
        raise ValueError(f"The camera calibration field 'frames' must be a list: {path}")
    if video_path is not None and sha256_file(Path(video_path)) != payload["video_sha256"]:
        raise ValueError("O vídeo não é o mesmo desta calibração")
    matrices = {}
    provenance = {}
    config = payload.get("config")
    method = config.get("propagation_method") if isinstance(config, dict) else None
    for item in payload["frames"]:
        position = len(matrices) + 1
        if not isinstance(item, dict):
            raise ValueError(f"Calibration frame {position} must be a JSON object: {path}")
        for name in ("frame_index", "matrix_undistorted_pixel_to_metre"):
            if name not in item:
                raise ValueError(f"Calibration frame {position} has no field '{name}': {path}")
        matrix = item["matrix_undistorted_pixel_to_metre"]
        index = item["frame_index"]
        if isinstance(index, bool) or not isinstance(index, int) or index != len(matrices) + 1:
            raise ValueError("Calibration frames must be consecutive, starting at 1")
        matrices[index] = None if matrix is None else _read_matrix(matrix, index)
        if matrices[index] is not None:
            provenance[index] = _report_provenance(item, method, external=external)
    fixed_camera = "fixed_camera" in payload or method == "fixed_camera"
    diagnostics = payload.get("fixed_camera")
    cut = diagnostics.get("suspected_cut_frame") if isinstance(diagnostics, dict) else None
    if (
        type(cut) is not int
        or not 1 <= cut <= len(matrices)
        or any(matrices[i] is not None for i in range(cut, len(matrices) + 1))
    ):
        cut = None
    return CameraCalibration(_read_lens(payload["lens"]), matrices, provenance, fixed_camera, cut)


def warn_camera_cut(cut: int | None, frame_count: int) -> None:
    """Report a truncated shot once, keeping stdout free for machine-readable results."""
    if cut is not None:
        print(
            f"AVISO: possível corte de câmera no quadro {cut}. "
            f"Sem calibração desse quadro até o fim do vídeo (quadro {frame_count}). "
            "Separe as tomadas e calibre cada trecho antes de analisar suas posições.",
            file=sys.stderr,
        )


def _read_matrix(data: object, index: int) -> np.ndarray:
    """Matrix of a report (untrusted input): three rows of three finite numbers."""
    if (
        not isinstance(data, list)
        or not all(isinstance(row, list) for row in data)
        or not all(type(value) in (int, float) for row in data for value in row)
    ):
        raise ValueError(f"Calibration frame {index} has a malformed matrix")
    try:
        return _valid_matrix(data)
    except (ValueError, OverflowError) as error:
        raise ValueError(f"Calibration frame {index} has an invalid matrix: {error}") from error


def _read_lens(data: object) -> Lens:
    """Lens of a report (untrusted input). A bad ``k1`` must not turn into wrong metres."""
    if not isinstance(data, dict) or not {"width", "height"} <= data.keys():
        raise ValueError("The calibration lens needs a width and a height")
    if data.keys() - {"width", "height", "k1"}:
        raise ValueError("Unsupported lens parameters in the camera calibration")
    width, height, k1 = data["width"], data["height"], data.get("k1", 0.0)
    if any(type(side) is not int or side < 1 for side in (width, height)):
        raise ValueError("The calibration lens has an invalid image size")
    if type(k1) not in (int, float) or not abs(k1) <= _LENS_MAX_ABS_K1:
        raise ValueError("The calibration lens has an invalid k1")
    return Lens(width, height, k1)


def _report_provenance(item: dict, method: object, *, external: bool) -> CalibrationProvenance:
    if method == "orb_keyframe":
        sides = item.get("sources")
        if isinstance(sides, list) and sides and all(isinstance(side, dict) for side in sides):
            if (
                len(sides) == 1
                and sides[0].get("keyframe") == item["frame_index"]
                and sides[0].get("matches") == 0
            ):
                return CalibrationProvenance("keyframe")
            weight = item.get("next_keyframe_weight")
            if type(weight) in (int, float) and 0 < weight < 1 and len(sides) == 2:
                disagreement = item.get("disagreement_metres")
                if type(disagreement) not in (int, float) or not 0 <= disagreement <= 1000:
                    disagreement = None
                return CalibrationProvenance("propagated_blended", disagreement)
            if weight is None and any(
                type(side.get("inliers")) is int
                and side["inliers"] > 0
                and side.get("keyframe") != item["frame_index"]
                for side in sides
            ):
                return CalibrationProvenance("propagated_single")
    if external and method is None:
        return CalibrationProvenance("precomputed")
    return CalibrationProvenance()


def uncalibrated_ranges(results: Sequence[FrameCalibration], fps: float) -> list[dict]:
    """Consecutive invalid ranges and clip-relative times for manual review."""
    ranges: list[dict] = []
    for result in results:
        if result.matrix is not None:
            continue
        if ranges and ranges[-1]["last_frame"] == result.frame_index - 1:
            ranges[-1]["last_frame"] = result.frame_index
        else:
            ranges.append({"first_frame": result.frame_index, "last_frame": result.frame_index})
    for item in ranges:
        item["start_seconds"] = round((item["first_frame"] - 1) / fps, 3)
        item["end_seconds"] = round(item["last_frame"] / fps, 3)
    return ranges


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
    if result.reason:
        # OpenCV's built-in font is ASCII-only.
        from calibrate_click import ascii_text

        cv2.putText(
            output,
            ascii_text(result.reason),
            (110, 75),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.65,
            color,
            2,
            cv2.LINE_AA,
        )
    return output


def _same_file(first: Path, second: Path) -> bool:
    """Compare aliases as well as existing files, including symlinks and hard links."""
    first, second = first.expanduser(), second.expanduser()
    if first.resolve() == second.resolve():
        return True
    try:
        return first.samefile(second)
    except FileNotFoundError:
        return False


def _protected_dir_base(path: Path) -> Path:
    resolved = path.expanduser().resolve()
    return resolved.parent if resolved.is_file() else resolved


def _check_output_collisions(
    video_path: Path,
    targets: Sequence[Path],
    *,
    protected_dirs: Sequence[tuple[Path, str]] = (),
    protected_files: Sequence[tuple[Path, str]] = (),
) -> None:
    """Reject destructive aliases before creating a directory or opening a writer."""
    resolved_dirs = [(_protected_dir_base(directory), label) for directory, label in protected_dirs]
    for index, target in enumerate(targets):
        expanded = target.expanduser()
        if _same_file(video_path, expanded):
            raise ValueError(f"A saída {target} aponta para o vídeo de entrada")
        if any(_same_file(expanded, earlier) for earlier in targets[:index]):
            raise ValueError(f"Os arquivos de saída apontam para o mesmo arquivo: {target}")
    for target in targets:
        expanded = target.expanduser()
        for protected_file, label in protected_files:
            if _same_file(protected_file, expanded):
                raise ValueError(f"A saída {target} aponta para {label}")
        resolved_target = expanded.resolve()
        for base_dir, label in resolved_dirs:
            if resolved_target.is_relative_to(base_dir):
                raise ValueError(f"A saída {target} aponta para dentro da {label}")
            if expanded.exists() and base_dir.is_dir():
                for existing in base_dir.rglob("*"):
                    if existing.is_file() and _same_file(expanded, existing):
                        raise ValueError(f"A saída {target} aponta para um arquivo da {label}")


def _write_verification(
    video_path: Path,
    output: Path,
    manifest: Mapping,
    estimator: MotionEstimator,
    results: Sequence[FrameCalibration],
    *,
    protected_dirs: Sequence[tuple[Path, str]] = (),
    protected_files: Sequence[tuple[Path, str]] = (),
) -> None:
    _check_output_collisions(
        video_path,
        [output / VIDEO_FILENAME],
        protected_dirs=protected_dirs,
        protected_files=protected_files,
    )
    writer = cv2.VideoWriter(
        str(output / VIDEO_FILENAME),
        cv2.VideoWriter_fourcc(*"mp4v"),
        manifest["video"]["fps"],
        estimator.image_size,
    )
    if not writer.isOpened():
        raise OSError("OpenCV não conseguiu criar o vídeo de verificação")
    try:
        with open_frames(video_path) as stream:
            for (_, frame), result in zip(stream, results, strict=True):
                writer.write(_annotate(frame, result, estimator.lens))
    finally:
        writer.release()


def _video_manifest(video_path: Path) -> dict:
    """The part of a TA-121 manifest that a method without keyframes needs."""
    metadata = inspect_video(video_path)
    return {
        "video": {
            "path": str(metadata.path),
            "filename": metadata.path.name,
            "sha256": sha256_file(metadata.path),
            "fps": metadata.fps,
            "width": metadata.width,
            "height": metadata.height,
            "frame_count": metadata.reported_frame_count,
        },
        "keyframes": [],
    }


def process_video(
    video_path: str | Path,
    calibration_dir: str | Path | None,
    output_dir: str | Path,
    *,
    frame_mask: FrameMask | None = None,
    config: CameraMotionConfig | None = None,
    write_video: bool = True,
    validation_dir: str | Path | None = None,
    config_path: str | Path | None = None,
) -> dict:
    """Calibrate every frame, measure drift, and write the report and verification video.

    ``calibration_dir`` is the keyframe folder. It must be ``None`` with ``fixed_camera``,
    the only method that needs no clicks.
    """
    fixed_camera = config is not None and config.propagation_method == "fixed_camera"
    if fixed_camera != (calibration_dir is None):
        raise ValueError(
            "O método fixed_camera não usa quadros-chave: retire a pasta de calibração"
            if fixed_camera
            else "Informe a pasta de calibração com os quadros-chave"
        )
    video_path, output = Path(video_path).expanduser(), Path(output_dir).expanduser()
    targets = [output / REPORT_FILENAME]
    if write_video:
        targets.append(output / VIDEO_FILENAME)
    source = None if calibration_dir is None else Path(calibration_dir).expanduser().resolve()
    protected_dirs: list[tuple[Path, str]] = []
    if source is not None:
        protected_dirs.append((source, "pasta de calibração (somente leitura)"))
    protected_files: list[tuple[Path, str]] = []
    if validation_dir is not None:
        validation_source = Path(validation_dir).expanduser().resolve()
        validation_base = _protected_dir_base(validation_source)
        protected_dirs.append((validation_source, "pasta de validação"))
    else:
        validation_base = None
    if config_path is not None:
        protected_files.append((Path(config_path).expanduser(), "o arquivo de configuração"))

    _check_output_collisions(
        video_path, targets, protected_dirs=protected_dirs, protected_files=protected_files
    )
    if source is not None and output.resolve().is_relative_to(_protected_dir_base(source)):
        raise ValueError("A saída não pode ficar dentro da pasta de calibração (somente leitura)")
    if validation_base is not None and output.resolve().is_relative_to(validation_base):
        raise ValueError("A saída não pode ficar dentro da pasta de validação")

    mask = frame_mask or FrameMask()
    if source is None:
        manifest, manifest_hash, keyframes = _video_manifest(video_path), None, []
        size = (manifest["video"]["width"], manifest["video"]["height"])
        estimator = MotionEstimator(size, mask, config)
    else:
        manifest, estimator, keyframes = load_keyframes(
            source, mask, config or CameraMotionConfig()
        )
        manifest_hash = sha256_file(resolve_manifest_path(source))
        if sha256_file(video_path) != manifest["video"]["sha256"]:
            raise ValueError("O vídeo não é o mesmo usado para extrair os quadros-chave")
    preloaded_validation = (
        None
        if validation_dir is None
        else _load_validation(validation_dir, keyframes, manifest["video"]["sha256"])
    )
    # With fixed_camera the lens is estimated together with the camera, below.
    if not fixed_camera and estimator.lens_estimation.status == "inconclusive":
        print(
            f"AVISO: estimação da lente inconclusiva ({estimator.lens_estimation.reason}); "
            "usando k1=0 como hipótese. Valide com cliques independentes.",
            file=sys.stderr,
        )
    elif (
        estimator.lens_estimation.status == "estimated"
        and estimator.lens_estimation.qualified_pairs == 1
    ):
        print(
            "AVISO: lente estimada com apenas 1 par qualificado de quadros-chave "
            "(todas as 4 partições vêm do mesmo par; menos robusta que >=3 quadros-chave). "
            "Valide com cliques independentes ou fixe camera_motion.lens_k1.",
            file=sys.stderr,
        )
    output.mkdir(parents=True, exist_ok=True)
    ground_flow = estimator.config.propagation_method == "ground_flow"
    # The legacy leave-out diagnostic uses ORB keyframe propagation. Do not
    # mislabel that algorithm's results as measurements of ground flow.
    drift = {} if ground_flow or fixed_camera else drift_report(estimator, keyframes)

    results: list[FrameCalibration] = []
    motions: list[np.ndarray | None] = []  # homography from the previous frame
    previous: Features | None = None
    ground_diagnostics = None
    extra: dict = {}  # keys that exist only for an optional method
    if fixed_camera:
        from fixed_camera import process_fixed_camera

        results, continuity, extra["fixed_camera"] = process_fixed_camera(
            video_path, estimator, manifest["video"]["frame_count"]
        )
        extra["fixed_camera"]["cache_version"] = FIXED_CAMERA_CACHE_VERSION
    elif ground_flow:
        from ground_flow import process_ground_flow

        results, continuity, ground_diagnostics = process_ground_flow(
            video_path, estimator, keyframes
        )
    else:
        with open_frames(video_path) as stream:
            for index, frame in stream:
                features = estimator.detect(frame)
                results.append(estimator.estimate(index, features, keyframes))
                motions.append(
                    None if previous is None else estimator.motion(previous, features)[0]
                )
                previous = features
                if index % 100 == 0:
                    print(f"quadro {index}/{manifest['video']['frame_count']}", flush=True)
        results = estimator.fade_single_source(results)
        results, continuity = reject_temporal_inconsistency(estimator, results, motions)
    records = [_frame_record(r, e) for r, e in zip(results, continuity, strict=True)]
    validation = (
        None
        if preloaded_validation is None
        else _score_validation(estimator, results, preloaded_validation)
    )
    if write_video:
        _write_verification(
            video_path,
            output,
            manifest,
            estimator,
            results,
            protected_dirs=protected_dirs,
            protected_files=protected_files,
        )

    steps = [e for e in continuity if e is not None]
    uncalibrated = [
        r["frame_index"] for r in records if r["matrix_undistorted_pixel_to_metre"] is None
    ]
    summary = {
        "frames": len(records),
        "calibrated_frames": len(records) - len(uncalibrated),
        "uncalibrated_frames": len(uncalibrated),
        "uncalibrated_frame_indices": uncalibrated,
        "uncalibrated_ranges": uncalibrated_ranges(results, manifest["video"]["fps"]),
        "temporal_rejected_frames": sum(bool(r.reason and "temporal" in r.reason) for r in results),
        "pending_keyframes": [
            e["frame_index"] for e in manifest["keyframes"] if e["status"] != "feito"
        ],
        "single_source_frames": sum(
            r["matrix_undistorted_pixel_to_metre"] is not None
            and r["next_keyframe_weight"] is None
            and r["frame_index"] not in {k.frame_index for k in keyframes}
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
        "calibration_manifest_sha256": manifest_hash,
        "video": manifest["video"],
        "config": asdict(estimator.config),
        "frame_mask": asdict(mask),
        "lens": asdict(estimator.lens),
        "lens_estimation": asdict(estimator.lens_estimation),
        "summary": summary,
        "drift": drift,
        "drift_truth": (
            f"not evaluated for {estimator.config.propagation_method}; see independent_validation"
            if ground_flow or fixed_camera
            else "clicked landmarks; visible landmarks use the held-out fitted matrix"
        ),
        "independent_validation": validation,
        "ground_flow": ground_diagnostics,
        **extra,
        "frames": records,
    }
    _check_output_collisions(
        video_path, targets, protected_dirs=protected_dirs, protected_files=protected_files
    )
    (output / REPORT_FILENAME).write_text(
        json.dumps(report, indent=1, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8"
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
    parser.add_argument(
        "--calibration",
        help="Pasta com o manifest.json (TA-121); obrigatória, exceto no método fixed_camera",
    )
    parser.add_argument("--validation", help="Pasta TA-121 com cliques de validação independentes")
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
        if config is not None and config.propagation_method == "fixed_camera":
            print(
                "AVISO: fixed_camera é experimental e pode aceitar uma câmera errada sem erro, "
                "por exemplo em clipes com cortes ou de outros estádios. Confira o vídeo de "
                "verificação.",
                file=sys.stderr,
            )
        report = process_video(
            args.video,
            args.calibration,
            output,
            frame_mask=FrameMask.from_rects(args.roi, args.ignore),
            config=config,
            write_video=not args.no_video,
            validation_dir=args.validation,
            config_path=args.config,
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
    validation = report["independent_validation"]
    if validation is None:
        print("Validação independente pendente: forneça --validation com novos cliques.")
    else:
        print(f"Validação independente: {validation['clicked']}")
        print(f"Completa: {validation['complete']} | metas: {validation['meets_error_targets']}")
    if summary["uncalibrated_ranges"]:
        print(f"Trechos para revisar: {summary['uncalibrated_ranges']}")
    print(f"Saída em: {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
