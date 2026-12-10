"""Classify tracked players into team 1 or 2 using jersey color in circular HSV.

Extracts each player's torso (jersey) crop, reduces it to a circular-HSV feature
vector, fits a deterministic NumPy 2-means model on the initial video frames,
and locks the cluster-to-team mapping once for the entire video. Every exported
player receives ``team_id`` 1 or 2, stable per ``tracker_id``; referees and the
ball always receive ``None``.
"""

from __future__ import annotations

import argparse
import math
import os
import sys
import tempfile
import time
from collections import Counter, deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from camera_motion import CameraCalibration, load_camera_calibration
from config import ConfigError, PipelineConfig, TeamConfig, load_config
from main import VideoInspectionError, inspect_video
from models import BALL_CLASSES, PERSON_CLASS, Track, TrackState
from pitch_filter import (
    BALL_POLICY_GROUND_MARGIN,
    VALID_BALL_POLICIES,
    PitchFilter,
    PitchFilterSummary,
)
from track_video import (
    DEFAULT_TRACKER,
    TrackTrackerState,
    _apply_default_permissions,
    _detector_class_names,
    _effective_conf,
    _find_tracker_source,
    _majority_class,
    _parse_ignore_rect,
    _prepare_tracker_config,
    _PreTrackerPitchHook,
    _reset_detector_tracker,
    _validate_io_paths,
    _write_json_atomic,
    extract_tracks,
    load_ultralytics_detector,
    resolve_tracked_classes,
)
from video_io import FrameMask, open_frames

TEAM_1_COLOR = (245, 165, 35)  # vivid sky-blue in BGR (high contrast on green pitch)
TEAM_2_COLOR = (55, 65, 245)  # vivid coral-red in BGR
REFEREE_COLOR = (0, 230, 255)  # bright yellow in BGR
BALL_COLOR = (0, 140, 255)  # orange in BGR

_GOALKEEPER_CLASS = "goalkeeper"
_REFEREE_CLASS = "referee"
_ENTITY_BY_CLASS = {
    PERSON_CLASS: "player",
    "player": "player",
    _GOALKEEPER_CLASS: "player",
    _REFEREE_CLASS: "referee",
    "sports ball": "ball",
    "ball": "ball",
}


@dataclass(frozen=True, slots=True)
class TeamCentroids:
    """Frozen 2-means cluster centroids mapped once to ``team_id`` 1 and 2."""

    team_1: tuple[float, float, float]
    team_2: tuple[float, float, float]
    sample_count: int
    inertia: float
    value_weight: float
    centroid_distance: float = 0.0
    trimmed_samples: int = 0

    def to_dict(self) -> dict[str, Any]:
        t1_hsv, t1_bgr = feature_to_hsv_bgr(self.team_1, value_weight=self.value_weight)
        t2_hsv, t2_bgr = feature_to_hsv_bgr(self.team_2, value_weight=self.value_weight)
        return {
            "team_1": {
                "feature": [round(v, 4) for v in self.team_1],
                "approx_hsv": {
                    "hue_deg": round(t1_hsv[0], 1),
                    "saturation": round(t1_hsv[1], 3),
                    "value": round(t1_hsv[2], 3),
                },
                "approx_bgr": list(t1_bgr),
            },
            "team_2": {
                "feature": [round(v, 4) for v in self.team_2],
                "approx_hsv": {
                    "hue_deg": round(t2_hsv[0], 1),
                    "saturation": round(t2_hsv[1], 3),
                    "value": round(t2_hsv[2], 3),
                },
                "approx_bgr": list(t2_bgr),
            },
            "sample_count": self.sample_count,
            "trimmed_samples": self.trimmed_samples,
            "centroid_distance": round(self.centroid_distance, 4),
            "inertia": round(self.inertia, 6),
            "value_weight": self.value_weight,
        }


@dataclass(frozen=True, slots=True)
class TrackTeamStats:
    track_id: int
    class_name: str
    entity_type: str
    team_id: int | None
    frames_seen: int
    color_samples: int
    confirmed: bool
    team_fallback: bool = False


@dataclass(frozen=True, slots=True)
class TeamClassificationSummary:
    video_path: str
    output_path: str
    tracker: str
    total_frames: int
    fps: float
    resolution: tuple[int, int]
    fitted: bool
    fit_frames_used: int
    fit_sample_count: int
    centroids: TeamCentroids | None
    elapsed_seconds: float
    tracks: tuple[TrackTeamStats, ...]
    fit_warning: str | None = None
    pitch_filter: PitchFilterSummary | None = None

    @property
    def confirmed_by_team(self) -> dict[str, int]:
        counts: Counter[str] = Counter()
        for item in self.tracks:
            if not item.confirmed:
                continue
            if item.entity_type == "player":
                counts[f"team_{item.team_id}"] += 1
            else:
                counts[item.entity_type] += 1
        return dict(counts)

    def to_dict(self) -> dict[str, Any]:
        return {
            "video_path": self.video_path,
            "output_path": self.output_path,
            "tracker": self.tracker,
            "total_frames": self.total_frames,
            "fps": self.fps,
            "resolution": {"width": self.resolution[0], "height": self.resolution[1]},
            "fitted": self.fitted,
            "fit_frames_used": self.fit_frames_used,
            "fit_sample_count": self.fit_sample_count,
            "fit_warning": self.fit_warning,
            "centroids": None if self.centroids is None else self.centroids.to_dict(),
            "confirmed_ids": sum(t.confirmed for t in self.tracks),
            "confirmed_by_team": self.confirmed_by_team,
            "elapsed_seconds": round(self.elapsed_seconds, 3),
            "tracks": [asdict(t) for t in self.tracks],
            "pitch_filter": None if self.pitch_filter is None else self.pitch_filter.to_dict(),
        }

    def format(self) -> str:
        by_team = self.confirmed_by_team
        mean_ms = (self.elapsed_seconds / self.total_frames * 1000) if self.total_frames else 0.0
        w, h = self.resolution
        if self.fitted and self.centroids is not None:
            trim_note = (
                f", {self.centroids.trimmed_samples} outliers trimmed"
                if self.centroids.trimmed_samples
                else ""
            )
            status = (
                f"fitted ({self.fit_sample_count} samples in {self.fit_frames_used}f"
                f"{trim_note}, sep={self.centroids.centroid_distance:.3f})"
            )
        elif self.fitted:
            status = f"fitted ({self.fit_sample_count} samples in {self.fit_frames_used}f)"
        else:
            status = f"fallback ({self.fit_sample_count} samples)"
        lines = [
            "TaticAnalytics — team classification",
            f"Video: {self.video_path} ({self.total_frames}f, {w}x{h} @ {self.fps:.3f} fps)",
            f"Output: {self.output_path} | Tracker: {self.tracker}",
            f"Model: {status}",
            f"Confirmed tracks: T1={by_team.get('team_1', 0)}, "
            f"T2={by_team.get('team_2', 0)}, "
            f"referee={by_team.get('referee', 0)}, "
            f"ball={by_team.get('ball', 0)}",
            f"Elapsed: {self.elapsed_seconds:.2f} s ({mean_ms:.1f} ms/frame)",
        ]
        if self.pitch_filter is not None:
            lines.append(self.pitch_filter.format())
        if self.fit_warning:
            lines.append(f"WARNING: {self.fit_warning}")
        return "\n".join(lines)


def resolve_entity_type(class_name: str, entity_type: str | None = None) -> str:
    """Resolve detector class + optional caller override to ``player``, ``referee`` or ``ball``."""
    kind = _ENTITY_BY_CLASS.get(class_name)
    if kind is None:
        raise ValueError(f"Unsupported detection class for team classification: '{class_name}'")
    if class_name == PERSON_CLASS and entity_type == _REFEREE_CLASS:
        return _REFEREE_CLASS
    if entity_type is not None and entity_type != kind:
        raise ValueError(f"Cannot use entity type '{entity_type}' for class '{class_name}'")
    return kind


def is_team_entity(class_name: str, entity_type: str | None = None) -> bool:
    """Return True when the entity must receive ``team_id`` 1 or 2 (players/goalkeepers)."""
    return resolve_entity_type(class_name, entity_type) == "player"


def is_fit_candidate(class_name: str, entity_type: str | None = None) -> bool:
    """Return True for outfield player classes eligible to fit the two team clusters."""
    return is_team_entity(class_name, entity_type) and class_name != _GOALKEEPER_CLASS


def extract_jersey_crop(
    frame: np.ndarray,
    xyxy_px: tuple[float, float, float, float],
    *,
    config: TeamConfig | None = None,
) -> np.ndarray:
    """Crop the jersey (torso) sub-region of a bounding box, discarding borders.

    Uses ``[crop_top_ratio, crop_bottom_ratio]`` of box height (default 20%-50%)
    and trims ``crop_horizontal_margin`` (default 20%) from left and right edges
    to reduce grass, shorts, and boot pollution.
    """
    if frame.ndim != 3 or frame.shape[2] != 3:
        raise ValueError(f"Expected a 3-channel BGR image, got shape {frame.shape}")
    cfg = config or TeamConfig()
    height, width = frame.shape[:2]
    x1, y1, x2, y2 = xyxy_px
    if not all(math.isfinite(v) for v in (x1, y1, x2, y2)) or x2 <= x1 or y2 <= y1:
        raise ValueError(f"Invalid bounding box: {xyxy_px}")

    bw = x2 - x1
    bh = y2 - y1
    tx1 = max(0, min(width, round(x1 + cfg.crop_horizontal_margin * bw)))
    tx2 = max(0, min(width, round(x2 - cfg.crop_horizontal_margin * bw)))
    ty1 = max(0, min(height, round(y1 + cfg.crop_top_ratio * bh)))
    ty2 = max(0, min(height, round(y1 + cfg.crop_bottom_ratio * bh)))

    if tx2 <= tx1:
        mid_x = 0.5 * (x1 + x2)
        if 0.0 <= mid_x < width:
            ix = min(width - 1, max(0, int(mid_x)))
            tx1, tx2 = ix, ix + 1
    if ty2 <= ty1:
        mid_y = y1 + 0.5 * (cfg.crop_top_ratio + cfg.crop_bottom_ratio) * bh
        if 0.0 <= mid_y < height:
            iy = min(height - 1, max(0, int(mid_y)))
            ty1, ty2 = iy, iy + 1

    if tx2 <= tx1 or ty2 <= ty1:
        return frame[0:0, 0:0]
    return frame[ty1:ty2, tx1:tx2]


def extract_color_feature(
    crop_bgr: np.ndarray, *, value_weight: float = TeamConfig().value_weight
) -> np.ndarray | None:
    """Reduce a BGR jersey crop to a 3D circular-HSV median feature vector.

    Maps OpenCV HSV pixels (``H`` in ``[0, 180)``, ``S`` and ``V`` in ``[0, 255]``)
    to cylindrical coordinates ``[s * cos(2*pi*H/180), s * sin(2*pi*H/180), w * v]``
    and takes the component-wise median. Hue wraps smoothly at 0/180 (red), low
    saturation attenuates noisy hue on white/gray/black kits, and ``value_weight``
    preserves light-vs-dark separation while reducing sensitivity to shadows.
    """
    if crop_bgr.size == 0:
        return None
    if crop_bgr.ndim != 3 or crop_bgr.shape[2] != 3:
        raise ValueError(f"Expected a 3-channel BGR crop, got shape {crop_bgr.shape}")
    if not math.isfinite(value_weight) or value_weight < 0:
        raise ValueError(f"value_weight must be finite and non-negative, got {value_weight}")

    hsv = cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2HSV)
    hue_rad = hsv[..., 0].astype(np.float64) * (2.0 * math.pi / 180.0)
    sat = hsv[..., 1].astype(np.float64) / 255.0
    val = hsv[..., 2].astype(np.float64) / 255.0

    cx = sat * np.cos(hue_rad)
    cy = sat * np.sin(hue_rad)
    vz = value_weight * val
    return np.array(
        [float(np.median(cx)), float(np.median(cy)), float(np.median(vz))],
        dtype=np.float64,
    )


def feature_to_hsv_bgr(
    feature: Sequence[float] | np.ndarray,
    *,
    value_weight: float = TeamConfig().value_weight,
) -> tuple[tuple[float, float, float], tuple[int, int, int]]:
    """Convert a circular-HSV feature vector back to approximate ``(H_deg, S, V)`` and BGR."""
    cx, cy, vz = float(feature[0]), float(feature[1]), float(feature[2])
    sat = min(1.0, math.hypot(cx, cy))
    hue_deg = (math.degrees(math.atan2(cy, cx)) % 360.0) if sat > 1e-6 else 0.0
    val = min(1.0, max(0.0, vz / value_weight)) if value_weight > 0 else 0.7
    h_cv = round(hue_deg / 2.0) % 180
    s_cv = round(sat * 255.0)
    v_cv = round(val * 255.0)
    bgr = cv2.cvtColor(np.uint8([[[h_cv, s_cv, v_cv]]]), cv2.COLOR_HSV2BGR)[0, 0]
    return (hue_deg, sat, val), (int(bgr[0]), int(bgr[1]), int(bgr[2]))


def _run_lloyd_2means(
    points: np.ndarray, initial: np.ndarray, *, max_iter: int, tol: float
) -> tuple[np.ndarray, np.ndarray, float]:
    centroids = initial.astype(np.float64, copy=True)
    for _ in range(max_iter):
        d0 = np.sum((points - centroids[0]) ** 2, axis=1)
        d1 = np.sum((points - centroids[1]) ** 2, axis=1)
        labels = (d1 < d0).astype(np.int64)
        updated = centroids.copy()
        for cluster_idx in (0, 1):
            mask = labels == cluster_idx
            if np.any(mask):
                updated[cluster_idx] = points[mask].mean(axis=0)
            else:
                other = 1 - cluster_idx
                other_dist = d1 if other == 1 else d0
                updated[cluster_idx] = points[int(np.argmax(other_dist))]
        if np.allclose(updated, centroids, atol=tol, rtol=0.0):
            centroids = updated
            break
        centroids = updated

    d0 = np.sum((points - centroids[0]) ** 2, axis=1)
    d1 = np.sum((points - centroids[1]) ** 2, axis=1)
    labels = (d1 < d0).astype(np.int64)
    inertia = float(np.sum(np.minimum(d0, d1)))
    return centroids, labels, inertia


def _kmeans_pp_init_2(points: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    n = points.shape[0]
    first_idx = int(rng.integers(0, n))
    first = points[first_idx]
    sq_dists = np.sum((points - first) ** 2, axis=1)
    total = float(np.sum(sq_dists))
    if total <= 0.0 or not math.isfinite(total):
        second_idx = (first_idx + 1) % n
    else:
        probs = sq_dists / total
        second_idx = int(rng.choice(n, p=probs))
    return np.vstack([points[first_idx], points[second_idx]])


def _fit_raw_two_means(
    points: np.ndarray, *, max_iter: int, tol: float, n_init: int, seed: int
) -> tuple[np.ndarray, np.ndarray, float]:
    # Initialization 0: deterministic farthest-pair from global mean.
    global_mean = points.mean(axis=0)
    idx0 = int(np.argmax(np.sum((points - global_mean) ** 2, axis=1)))
    idx1 = int(np.argmax(np.sum((points - points[idx0]) ** 2, axis=1)))
    if idx1 == idx0:
        idx1 = (idx0 + 1) % points.shape[0]
    best_centroids, best_labels, best_inertia = _run_lloyd_2means(
        points, np.vstack([points[idx0], points[idx1]]), max_iter=max_iter, tol=tol
    )

    rng = np.random.default_rng(seed)
    for _ in range(n_init - 1):
        init = _kmeans_pp_init_2(points, rng)
        centroids, labels, inertia = _run_lloyd_2means(points, init, max_iter=max_iter, tol=tol)
        if inertia + 1e-12 < best_inertia:
            best_centroids, best_labels, best_inertia = centroids, labels, inertia

    return best_centroids, best_labels, best_inertia


def _fit_two_means_robust(
    samples: Sequence[Sequence[float]] | np.ndarray,
    *,
    max_iter: int = 100,
    tol: float = 1e-6,
    n_init: int = 10,
    seed: int = 0,
    min_cluster_fraction: float = 0.2,
    max_trimmed_fraction: float = 0.4,
) -> tuple[np.ndarray, np.ndarray, float, tuple[int, int], int]:
    """Fit outlier-resistant 2-means and return centroids, labels, inertia, counts, and trims."""
    points = np.asarray(samples, dtype=np.float64)
    if points.ndim != 2 or points.shape[0] < 2 or points.shape[1] < 1:
        raise ValueError(
            f"Expected a 2D array with at least 2 samples for 2-means, got shape {points.shape}"
        )
    if not np.all(np.isfinite(points)):
        raise ValueError("All 2-means sample coordinates must be finite")
    if max_iter < 1 or n_init < 1:
        raise ValueError("max_iter and n_init must be positive integers")
    if not math.isfinite(min_cluster_fraction) or not 0.0 <= min_cluster_fraction < 0.5:
        raise ValueError(f"min_cluster_fraction must be in [0, 0.5), got {min_cluster_fraction}")
    if not math.isfinite(max_trimmed_fraction) or not 0.0 <= max_trimmed_fraction < 1.0:
        raise ValueError(f"max_trimmed_fraction must be in [0, 1), got {max_trimmed_fraction}")

    total_n = points.shape[0]
    min_kept = max(2, math.ceil(total_n * (1.0 - max_trimmed_fraction)))
    working = points

    while True:
        best_centroids, working_labels, best_inertia = _fit_raw_two_means(
            working, max_iter=max_iter, tol=tol, n_init=n_init, seed=seed
        )
        if min_cluster_fraction <= 0.0:
            break
        counts = np.bincount(working_labels, minlength=2)
        minor_idx = int(np.argmin(counts))
        minor_count = int(counts[minor_idx])
        if minor_count == 0 or (minor_count / working.shape[0]) >= min_cluster_fraction:
            break
        remaining = working.shape[0] - minor_count
        if remaining < min_kept:
            break
        working = working[working_labels != minor_idx]

    # Canonical ordering along the axis with the largest separation between centroids.
    # Deterministic within a clip (independent of sample order), though team 1 vs 2
    # can swap across different clips of the same match if lighting shifts the dominant axis.
    diff = np.abs(best_centroids[0] - best_centroids[1])
    if float(np.max(diff)) > 0.0:
        axis = int(np.argmax(diff))
        if best_centroids[0, axis] > best_centroids[1, axis]:
            best_centroids = best_centroids[[1, 0]]
            working_labels = 1 - working_labels

    inlier_counts_arr = np.bincount(working_labels, minlength=2)
    inlier_counts = (int(inlier_counts_arr[0]), int(inlier_counts_arr[1]))
    trimmed_count = total_n - int(working.shape[0])

    # Assign labels for all original points against the clean inlier centroids.
    d0 = np.sum((points - best_centroids[0]) ** 2, axis=1)
    d1 = np.sum((points - best_centroids[1]) ** 2, axis=1)
    all_labels = (d1 < d0).astype(np.int64)
    return best_centroids, all_labels, best_inertia, inlier_counts, trimmed_count


def fit_two_means(
    samples: Sequence[Sequence[float]] | np.ndarray,
    *,
    max_iter: int = 100,
    tol: float = 1e-6,
    n_init: int = 10,
    seed: int = 0,
    min_cluster_fraction: float = 0.2,
    max_trimmed_fraction: float = 0.4,
) -> tuple[np.ndarray, np.ndarray, float]:
    """Fit deterministic, outlier-resistant 2-means in pure NumPy.

    Combines a deterministic farthest-pair initialization with seeded k-means++
    restarts, iteratively rejecting tiny outlier clusters (such as a vividly
    colored goalkeeper or bib) that hold less than ``min_cluster_fraction`` of
    the working samples. Centroids are ordered canonically along the axis of
    maximum separation so the cluster 0 / 1 mapping is deterministic within one
    clip regardless of sample order (not anchored to home/away across clips).
    """
    centroids, labels, inertia, _counts, _trimmed = _fit_two_means_robust(
        samples,
        max_iter=max_iter,
        tol=tol,
        n_init=n_init,
        seed=seed,
        min_cluster_fraction=min_cluster_fraction,
        max_trimmed_fraction=max_trimmed_fraction,
    )
    return centroids, labels, inertia


class TeamClassifier:
    """Assigns stable ``team_id`` (1 or 2) to tracked players for one video.

    The cluster-to-team mapping is fitted once from confirmed initial-frame
    observations and frozen for the rest of the video. Ball and referee tracks
    always receive ``None``.
    """

    def __init__(self, config: TeamConfig | None = None) -> None:
        self.config = config or TeamConfig()
        self._centroids: TeamCentroids | None = None
        self._fit_frames_seen = 0
        self._fit_batches: deque[list[np.ndarray]] = deque()
        self._fit_sample_count = 0
        self._fit_warning: str | None = None
        self._track_features: dict[int, list[np.ndarray]] = {}
        self._locked_teams: dict[int, int] = {}
        self._fallback_tracks: set[int] = set()

    @property
    def is_fitted(self) -> bool:
        return self._centroids is not None

    @property
    def centroids(self) -> TeamCentroids | None:
        return self._centroids

    @property
    def fit_frames_seen(self) -> int:
        return self._fit_frames_seen

    @property
    def fit_sample_count(self) -> int:
        return (
            self._centroids.sample_count if self._centroids is not None else self._fit_sample_count
        )

    @property
    def fit_warning(self) -> str | None:
        return self._fit_warning

    @property
    def locked_teams(self) -> dict[int, int]:
        return dict(self._locked_teams)

    @property
    def fallback_tracks(self) -> frozenset[int]:
        return frozenset(self._fallback_tracks)

    @property
    def pending_tracks(self) -> frozenset[int]:
        return frozenset(tid for tid in self._track_features if tid not in self._locked_teams)

    def track_sample_count(self, track_id: int) -> int:
        return len(self._track_features.get(track_id, ()))

    def extract_feature(
        self, frame: np.ndarray, xyxy_px: tuple[float, float, float, float]
    ) -> np.ndarray | None:
        crop = extract_jersey_crop(frame, xyxy_px, config=self.config)
        return extract_color_feature(crop, value_weight=self.config.value_weight)

    def _collect_window_samples(self) -> np.ndarray:
        return np.vstack([feat for batch in self._fit_batches for feat in batch])

    def _evaluate_candidate_fit(
        self, points: np.ndarray
    ) -> tuple[TeamCentroids | None, str | None]:
        centroids, _labels, inertia, inlier_counts, trimmed = _fit_two_means_robust(
            points,
            min_cluster_fraction=self.config.min_cluster_fraction,
        )
        centroid_distance = float(np.linalg.norm(centroids[0] - centroids[1]))
        inlier_total = inlier_counts[0] + inlier_counts[1]
        minor_fraction = (min(inlier_counts) / inlier_total) if inlier_total > 0 else 0.0

        if centroid_distance < self.config.min_centroid_distance:
            return (
                None,
                "Insufficient color separation between team clusters "
                f"(distance={centroid_distance:.3f} < {self.config.min_centroid_distance:.3f}); "
                "initial window may contain only one team or nearly identical jerseys",
            )
        if minor_fraction < self.config.min_cluster_fraction:
            return (
                None,
                "Unbalanced team color clusters after outlier rejection "
                f"(minor cluster share={minor_fraction:.3f} < "
                f"{self.config.min_cluster_fraction:.3f}); "
                "ensure both teams are visible in the fit window",
            )

        return (
            TeamCentroids(
                team_1=(float(centroids[0, 0]), float(centroids[0, 1]), float(centroids[0, 2])),
                team_2=(float(centroids[1, 0]), float(centroids[1, 1]), float(centroids[1, 2])),
                sample_count=int(points.shape[0]),
                inertia=inertia,
                value_weight=self.config.value_weight,
                centroid_distance=centroid_distance,
                trimmed_samples=trimmed,
            ),
            None,
        )

    def fit(self, features: Sequence[Sequence[float]] | np.ndarray) -> TeamCentroids:
        """Fit outlier-resistant 2-means once and permanently lock cluster -> team_id."""
        if self._centroids is not None:
            raise RuntimeError("TeamClassifier mapping is already fixed for this video")
        points = np.asarray(features, dtype=np.float64)
        if points.ndim != 2 or points.shape[1] != 3:
            raise ValueError(f"Expected features of shape (N, 3), got {points.shape}")
        candidate, warning = self._evaluate_candidate_fit(points)
        if candidate is None:
            self._fit_warning = warning
            raise ValueError(warning or "Could not fit two distinct team clusters")
        self._centroids = candidate
        self._fit_warning = None
        return self._centroids

    def collect_fit_features(self, features: Sequence[Sequence[float] | np.ndarray]) -> bool:
        """Feed pre-extracted confirmed outfield player features for one calibrated frame."""
        if self._centroids is not None:
            return True
        self._fit_frames_seen += 1
        batch: list[np.ndarray] = []
        for raw in features:
            vec = np.asarray(raw, dtype=np.float64)
            if vec.shape != (3,) or not np.all(np.isfinite(vec)):
                raise ValueError(f"Expected a finite 3D feature vector, got {raw!r}")
            batch.append(vec)

        self._fit_batches.append(batch)
        self._fit_sample_count += len(batch)
        while (
            len(self._fit_batches) > self.config.fit_frames
            and self._fit_sample_count - len(self._fit_batches[0]) >= self.config.min_samples_to_fit
        ):
            dropped = self._fit_batches.popleft()
            self._fit_sample_count -= len(dropped)

        if (
            self._fit_frames_seen >= self.config.fit_frames
            and self._fit_sample_count >= self.config.min_samples_to_fit
            and (batch or self._fit_frames_seen == self.config.fit_frames)
        ):
            candidate, warning = self._evaluate_candidate_fit(self._collect_window_samples())
            if candidate is not None:
                self._centroids = candidate
                self._fit_warning = None
                return True
            self._fit_warning = warning
        return False

    def collect_fit_frame(
        self,
        frame: np.ndarray,
        tracks: Sequence[Track],
        *,
        entity_types: Mapping[int, str] | None = None,
    ) -> bool:
        """Collect confirmed player features and fit once two distinct teams are separable."""
        if self._centroids is not None:
            return True
        batch: list[np.ndarray] = []
        for track in tracks:
            if track.state is not TrackState.CONFIRMED:
                continue
            override = entity_types.get(track.track_id) if entity_types else None
            if not is_fit_candidate(track.detection.class_name, override):
                continue
            feature = self.extract_feature(frame, track.detection.xyxy_px)
            if feature is not None:
                batch.append(feature)
        return self.collect_fit_features(batch)

    def finalize_fit(self) -> TeamCentroids | None:
        """Fit on collected samples if the initial window ended without locking."""
        if self._centroids is not None:
            return self._centroids
        if self._fit_sample_count < 2:
            self._fit_warning = (
                "Insufficient confirmed player color samples to fit team clusters "
                f"(need at least 2, got {self._fit_sample_count})"
            )
            return None
        candidate, warning = self._evaluate_candidate_fit(self._collect_window_samples())
        if candidate is None:
            self._fit_warning = warning
            return None
        self._centroids = candidate
        self._fit_warning = None
        return self._centroids

    def predict_feature(self, feature: Sequence[float] | np.ndarray) -> int:
        """Map one circular-HSV feature vector to ``1`` or ``2`` using frozen centroids."""
        if self._centroids is None:
            raise RuntimeError("TeamClassifier must be fitted before predicting features")
        vec = np.asarray(feature, dtype=np.float64)
        if vec.shape != (3,) or not np.all(np.isfinite(vec)):
            raise ValueError(f"Expected a finite 3D feature vector, got {feature!r}")
        c1 = np.asarray(self._centroids.team_1, dtype=np.float64)
        c2 = np.asarray(self._centroids.team_2, dtype=np.float64)
        d1 = float(np.sum((vec - c1) ** 2))
        d2 = float(np.sum((vec - c2) ** 2))
        return 1 if d1 <= d2 else 2

    def observe_track_feature(
        self,
        track_id: int,
        class_name: str,
        feature: Sequence[float] | np.ndarray | None,
        *,
        entity_type: str | None = None,
    ) -> None:
        """Record a pre-extracted player track jersey feature without locking yet."""
        if not is_team_entity(class_name, entity_type):
            return
        samples = self._track_features.setdefault(track_id, [])
        if feature is not None:
            vec = np.asarray(feature, dtype=np.float64)
            if vec.shape != (3,) or not np.all(np.isfinite(vec)):
                raise ValueError(f"Expected a finite 3D feature vector, got {feature!r}")
            samples.append(vec)

    def observe_track(
        self,
        frame: np.ndarray,
        track: Track,
        *,
        entity_type: str | None = None,
    ) -> None:
        """Record a player track's jersey color feature without locking yet."""
        if not is_team_entity(track.detection.class_name, entity_type):
            return
        feature = self.extract_feature(frame, track.detection.xyxy_px)
        self.observe_track_feature(
            track.track_id, track.detection.class_name, feature, entity_type=entity_type
        )

    def resolve_track_teams(self, *, allow_fallback: bool = True) -> dict[int, int]:
        """Lock one stable team per player, optionally leaving unclassified tracks unlocked."""
        for track_id, features in sorted(self._track_features.items()):
            if track_id in self._locked_teams:
                continue
            if self._centroids is None or not features:
                self._fallback_tracks.add(track_id)
                if allow_fallback:
                    self._locked_teams[track_id] = 1
                continue
            median_feature = np.median(np.vstack(features), axis=0)
            self._locked_teams[track_id] = self.predict_feature(median_feature)
            self._fallback_tracks.discard(track_id)
        return dict(self._locked_teams)

    def classify_track(
        self,
        frame: np.ndarray,
        track: Track,
        *,
        entity_type: str | None = None,
    ) -> int | None:
        """Return locked ``team_id`` (1 or 2) for players, or ``None`` if non-team or pending.

        Accumulates color features for player tracks and returns ``None`` while the
        model is unfitted, the track has no usable jersey crop yet, or the track is
        not yet confirmed (listing the track in ``pending_tracks``). Once fitted,
        confirmed, and sampled, locks and returns a single permanent ``team_id`` per
        ``tracker_id``. Call ``finalize_fit()`` and ``resolve_track_teams()`` at the
        end of the clip to settle any remaining pending tracks to ``1`` or ``2``
        (marking fallbacks in ``fallback_tracks``).
        """
        if not is_team_entity(track.detection.class_name, entity_type):
            return None

        tid = track.track_id
        if tid in self._locked_teams:
            return self._locked_teams[tid]

        samples = self._track_features.setdefault(tid, [])
        feature = self.extract_feature(frame, track.detection.xyxy_px)
        if feature is not None:
            samples.append(feature)

        if self._centroids is None or not samples or track.state is not TrackState.CONFIRMED:
            return None

        median_feature = np.median(np.vstack(samples), axis=0)
        team_id = self.predict_feature(median_feature)
        self._locked_teams[tid] = team_id
        self._fallback_tracks.discard(tid)
        return team_id

    def classify_frame(
        self,
        frame: np.ndarray,
        tracks: Sequence[Track],
        *,
        entity_types: Mapping[int, str] | None = None,
    ) -> dict[int, int | None]:
        """Classify every track in a frame, returning ``{track_id: team_id | None}``."""
        assignments: dict[int, int | None] = {}
        for track in tracks:
            override = entity_types.get(track.track_id) if entity_types else None
            assignments[track.track_id] = self.classify_track(frame, track, entity_type=override)
        return assignments


def team_display_color(team_id: int | None, class_name: str) -> tuple[int, int, int]:
    """Return high-contrast BGR color for rendering annotated video boxes."""
    if class_name in BALL_CLASSES:
        return BALL_COLOR
    if team_id == 1:
        return TEAM_1_COLOR
    if team_id == 2:
        return TEAM_2_COLOR
    return REFEREE_COLOR


def _badge_label(track: Track, team_id: int | None) -> str:
    cname = track.detection.class_name
    if cname in BALL_CLASSES:
        return f"B#{track.track_id}"
    if team_id is None:
        return f"REF #{track.track_id}"
    if cname == _GOALKEEPER_CLASS:
        return f"T{team_id} GK#{track.track_id}"
    return f"T{team_id} #{track.track_id}"


def annotate_team_frame(
    frame: np.ndarray,
    tracks: Sequence[Track],
    team_ids: Mapping[int, int | None],
    *,
    frame_index: int,
    tracker_name: str,
    centroids: TeamCentroids | None = None,
    uncalibrated: bool = False,
) -> np.ndarray:
    """Draw confirmed tracks colored by ``team_id`` with a compact HUD."""
    image = frame.copy()
    h, w = image.shape[:2]
    font = cv2.FONT_HERSHEY_SIMPLEX
    confirmed = [t for t in tracks if t.state is TrackState.CONFIRMED]
    t1_count = t2_count = ref_count = ball_count = 0

    for track in confirmed:
        x1, y1, x2, y2 = (round(v) for v in track.detection.xyxy_px)
        x1, x2 = max(0, min(w - 1, x1)), max(0, min(w - 1, x2))
        y1, y2 = max(0, min(h - 1, y1)), max(0, min(h - 1, y2))
        tid = team_ids.get(track.track_id)
        if track.detection.class_name in BALL_CLASSES:
            ball_count += 1
        elif tid == 1:
            t1_count += 1
        elif tid == 2:
            t2_count += 1
        else:
            ref_count += 1

        color = team_display_color(tid, track.detection.class_name)
        cv2.rectangle(image, (x1, y1), (x2, y2), color, 2)
        label = _badge_label(track, tid)
        (tw, th), base = cv2.getTextSize(label, font, 0.52, 2)
        top = y1 - th - base - 4 if y1 - th - base - 4 >= 0 else y1 + 2
        bot = min(h - 1, top + th + base + 4)
        cv2.rectangle(image, (x1, top), (min(w - 1, x1 + tw + 6), bot), color, -1)
        fg = (
            (0, 0, 0)
            if 0.114 * color[0] + 0.587 * color[1] + 0.299 * color[2] > 140
            else (255, 255, 255)
        )
        cv2.putText(image, label, (x1 + 3, bot - base - 2), font, 0.52, fg, 2, cv2.LINE_AA)

    suffix = " | NO CALIBRATION" if uncalibrated else ""
    hud = (
        f"Frame {frame_index} | {Path(tracker_name).stem} | "
        f"T1: {t1_count}  T2: {t2_count}  Ref: {ref_count}  Ball: {ball_count}{suffix}"
    )
    (hw, hh), hb = cv2.getTextSize(hud, font, 0.58, 2)
    extra_w = 56 if centroids is not None else 0
    cv2.rectangle(
        image, (8, 8), (min(w - 1, 20 + hw + extra_w), min(h - 1, 18 + hh + hb)), (20, 20, 20), -1
    )
    hud_color = (80, 80, 255) if uncalibrated else (255, 255, 255)
    cv2.putText(image, hud, (14, 14 + hh), font, 0.58, hud_color, 2, cv2.LINE_AA)
    if centroids is not None:
        _, bgr1 = feature_to_hsv_bgr(centroids.team_1, value_weight=centroids.value_weight)
        _, bgr2 = feature_to_hsv_bgr(centroids.team_2, value_weight=centroids.value_weight)
        sx = min(w - 48, 24 + hw)
        sy1, sy2 = 12, min(h - 1, 14 + hh)
        cv2.rectangle(image, (sx, sy1), (min(w - 1, sx + 18), sy2), bgr1, -1)
        cv2.rectangle(image, (sx, sy1), (min(w - 1, sx + 18), sy2), TEAM_1_COLOR, 2)
        cv2.rectangle(image, (sx + 24, sy1), (min(w - 1, sx + 42), sy2), bgr2, -1)
        cv2.rectangle(image, (sx + 24, sy1), (min(w - 1, sx + 42), sy2), TEAM_2_COLOR, 2)
    return image


def classify_video(
    video_path: str | Path,
    output_path: str | Path,
    *,
    detector: Any,
    config: PipelineConfig | None = None,
    tracker: str = DEFAULT_TRACKER,
    imgsz: int = 1280,
    conf: float | None = None,
    device: str = "cpu",
    frame_mask: FrameMask | None = None,
    max_frames: int | None = None,
    progress_every: int = 0,
    summary_json: str | Path | None = None,
    config_path: str | Path | None = None,
    model_path: str | Path | None = None,
    calibration: CameraCalibration | None = None,
    calibration_path: str | Path | None = None,
    pitch_margin_metres: float | None = None,
    ball_policy: str = BALL_POLICY_GROUND_MARGIN,
) -> TeamClassificationSummary:
    """Track, fit 2-means on initial frames, lock per-track teams, and write annotated video."""
    if max_frames is not None and (isinstance(max_frames, bool) or max_frames < 1):
        raise ValueError(f"max_frames must be a positive integer, got {max_frames!r}")

    cfg = config or PipelineConfig()
    mask = frame_mask or FrameMask()
    metadata = inspect_video(video_path)
    mask.validate(metadata.width, metadata.height)
    effective_conf = _effective_conf(cfg, conf)
    resolved_tracker = _find_tracker_source(tracker)
    out_path, summary_path = _validate_io_paths(
        video_path=video_path,
        output_path=output_path,
        summary_json=summary_json,
        resolved_video_path=metadata.path,
        config_path=config_path,
        calibration_path=calibration_path,
        model_path=model_path,
        config=cfg,
        tracker=tracker,
        resolved_tracker_path=resolved_tracker,
    )
    tracker_source, tracker_yaml_text = _prepare_tracker_config(
        tracker, cfg, effective_conf, metadata.fps
    )
    if tracker_source is not None and tracker_source != resolved_tracker:
        _validate_io_paths(
            video_path=video_path,
            output_path=output_path,
            summary_json=summary_json,
            resolved_video_path=metadata.path,
            config_path=config_path,
            calibration_path=calibration_path,
            model_path=model_path,
            config=cfg,
            tracker=tracker,
            resolved_tracker_path=tracker_source,
        )
    loaded_calibration = calibration
    if loaded_calibration is None and calibration_path is not None:
        loaded_calibration = load_camera_calibration(calibration_path, video_path=metadata.path)
    active_pitch_filter: PitchFilter | None = None
    if loaded_calibration is not None:
        active_pitch_filter = PitchFilter(
            loaded_calibration,
            margin_metres=pitch_margin_metres,
            pitch_config=cfg.pitch,
            ball_policy=ball_policy,
        )
        active_pitch_filter.validate_resolution(metadata.width, metadata.height)

    tracked_classes = resolve_tracked_classes(detector)
    model_names = _detector_class_names(detector)
    _reset_detector_tracker(detector)

    state = TrackTrackerState()
    classifier = TeamClassifier(cfg.team)
    per_frame_tracks: list[tuple[int, list[Track]]] = []
    uncalibrated_frames: set[int] = set()
    apply_mask = mask.roi is not None or bool(mask.ignored)
    start = time.perf_counter()

    # Pass 1: run tracking once, collect initial-frame fit samples and per-track jersey features.
    with (
        tempfile.TemporaryDirectory() as tmp_dir,
        _PreTrackerPitchHook(
            detector,
            active_pitch_filter,
            frame_width=metadata.width,
            frame_height=metadata.height,
            frame_mask=mask,
            ball_confidence=cfg.detection.ball_confidence,
            class_names=model_names,
        ) as pre_hook,
    ):
        if tracker_source is not None and tracker_yaml_text is not None:
            custom = Path(tmp_dir) / f"ta57-{tracker_source.name}"
            custom.write_text(tracker_yaml_text, encoding="utf-8")
            tracker_arg = str(custom)
        else:
            tracker_arg = tracker
        with open_frames(metadata.path) as frames:
            for frame_index, frame in frames:
                if max_frames is not None and frame_index > max_frames:
                    break
                if active_pitch_filter is not None:
                    active_pitch_filter.record_frame(frame_index)
                pre_hook.prepare_frame(frame_index)
                results = detector.track(
                    mask.apply(frame) if apply_mask else frame,
                    persist=True,
                    tracker=tracker_arg,
                    imgsz=imgsz,
                    conf=effective_conf,
                    classes=list(tracked_classes),
                    agnostic_nms=cfg.detection.agnostic_nms,
                    device=device,
                    verbose=False,
                )
                tracks, _had_none_id = extract_tracks(
                    results[0] if results else None,
                    frame_index=frame_index,
                    frame_width=metadata.width,
                    frame_height=metadata.height,
                    frame_mask=mask,
                    state=state,
                    min_confirmed_frames=cfg.tracking.min_confirmed_frames,
                    person_confidence=cfg.detection.person_confidence,
                    ball_confidence=cfg.detection.ball_confidence,
                    class_names=model_names,
                    pitch_filter=None if pre_hook.ran_on_frame else active_pitch_filter,
                )
                frame_uncalibrated = (
                    active_pitch_filter is not None
                    and not active_pitch_filter.is_frame_calibrated(frame_index)
                )
                if frame_uncalibrated:
                    uncalibrated_frames.add(frame_index)
                elif not classifier.is_fitted:
                    classifier.collect_fit_frame(frame, tracks)
                for track in tracks:
                    classifier.observe_track(frame, track)
                per_frame_tracks.append((frame_index, tracks))
                if progress_every and frame_index % progress_every == 0:
                    elapsed = time.perf_counter() - start
                    total_target = max_frames or metadata.reported_frame_count
                    print(
                        f"[pass 1 {frame_index}/{total_target}] {elapsed:.1f}s "
                        f"tracks={len(tracks)} fitted={classifier.is_fitted}",
                        file=sys.stderr,
                        flush=True,
                    )

    classifier.finalize_fit()
    if classifier.fit_warning:
        print(f"WARNING: {classifier.fit_warning}", file=sys.stderr, flush=True)
    locked_teams = classifier.resolve_track_teams()

    # Pass 2: render annotated video with fixed per-track team colors, atomic replace.
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        dir=out_path.parent, prefix=f".{out_path.stem}-", suffix=out_path.suffix
    )
    os.close(fd)
    tmp_path = Path(tmp_name)

    fourcc = cv2.VideoWriter_fourcc(*("MJPG" if out_path.suffix.lower() == ".avi" else "mp4v"))
    writer = cv2.VideoWriter(str(tmp_path), fourcc, metadata.fps, (metadata.width, metadata.height))
    if not writer.isOpened():
        tmp_path.unlink(missing_ok=True)
        raise OSError(f"OpenCV could not create output video: {out_path}")

    succeeded = False
    try:
        frame_lookup = dict(per_frame_tracks)
        with open_frames(metadata.path) as frames:
            for frame_index, frame in frames:
                if max_frames is not None and frame_index > max_frames:
                    break
                tracks = frame_lookup.get(frame_index, [])
                frame_team_ids: dict[int, int | None] = {}
                for track in tracks:
                    if is_team_entity(track.detection.class_name):
                        frame_team_ids[track.track_id] = locked_teams.get(track.track_id, 1)
                    else:
                        frame_team_ids[track.track_id] = None
                writer.write(
                    annotate_team_frame(
                        frame,
                        tracks,
                        frame_team_ids,
                        frame_index=frame_index,
                        tracker_name=tracker,
                        centroids=classifier.centroids,
                        uncalibrated=frame_index in uncalibrated_frames,
                    )
                )
        succeeded = True
    finally:
        writer.release()
        if succeeded:
            try:
                _apply_default_permissions(tmp_path)
                os.replace(tmp_path, out_path)
            except BaseException:
                tmp_path.unlink(missing_ok=True)
                raise
        else:
            tmp_path.unlink(missing_ok=True)

    track_stats = tuple(
        _build_track_stats(tid, state, classifier, locked_teams)
        for tid in sorted(state.seen_counts)
    )
    summary = TeamClassificationSummary(
        video_path=str(metadata.path),
        output_path=str(out_path),
        tracker=tracker,
        total_frames=len(per_frame_tracks),
        fps=metadata.fps,
        resolution=(metadata.width, metadata.height),
        fitted=classifier.is_fitted,
        fit_frames_used=classifier.fit_frames_seen,
        fit_sample_count=classifier.fit_sample_count,
        centroids=classifier.centroids,
        elapsed_seconds=time.perf_counter() - start,
        tracks=track_stats,
        fit_warning=classifier.fit_warning,
        pitch_filter=active_pitch_filter.summary() if active_pitch_filter is not None else None,
    )
    if summary_path is not None:
        _write_json_atomic(summary_path, summary.to_dict())
    return summary


def _build_track_stats(
    tid: int,
    state: TrackTrackerState,
    classifier: TeamClassifier,
    locked_teams: Mapping[int, int],
) -> TrackTeamStats:
    majority_cls = _majority_class(state.classes[tid])
    entity_type = resolve_entity_type(majority_cls)
    is_player = entity_type == "player"
    team_id = locked_teams.get(tid, 1) if is_player else None
    team_fallback = is_player and (tid not in locked_teams or tid in classifier.fallback_tracks)
    sample_count = classifier.track_sample_count(tid)
    return TrackTeamStats(
        track_id=tid,
        class_name=majority_cls,
        entity_type=entity_type,
        team_id=team_id,
        frames_seen=state.seen_counts[tid],
        color_samples=sample_count,
        confirmed=tid in state.confirmed,
        team_fallback=team_fallback,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--video", required=True, type=Path)
    parser.add_argument("--output", type=Path, default=Path("output/teams.mp4"))
    parser.add_argument("--config", type=Path)
    parser.add_argument("--model")
    parser.add_argument("--tracker", default=DEFAULT_TRACKER)
    parser.add_argument("--imgsz", type=int, default=1280)
    parser.add_argument("--conf", type=float)
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--ignore-rect", action="append", default=[], help="LEFT,TOP,RIGHT,BOTTOM")
    parser.add_argument(
        "--calibration",
        type=Path,
        help="Per-frame camera_calibration.json (TA-109) to discard off-field detections",
    )
    parser.add_argument(
        "--pitch-margin",
        type=float,
        help="Override pitch.margin_metres when --calibration is set",
    )
    parser.add_argument(
        "--ball-policy",
        choices=sorted(VALID_BALL_POLICIES),
        help="Ball handling when --calibration is set (default: ground_margin)",
    )
    parser.add_argument("--max-frames", type=int, help="Optional cap on decoded frames")
    parser.add_argument("--summary-json", type=Path)
    parser.add_argument("--progress-every", type=int, default=100)
    return parser


def main(
    argv: list[str] | None = None,
    *,
    detector_factory: Callable[[str], Any] = load_ultralytics_detector,
) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        config = load_config(args.config) if args.config else PipelineConfig()
    except ConfigError as error:
        parser.error(str(error))

    if not str(args.tracker).strip() or args.imgsz <= 0 or args.progress_every < 0:
        parser.error("Invalid --tracker, --imgsz, or --progress-every")
    if args.conf is not None and (not math.isfinite(args.conf) or not 0.0 <= args.conf <= 1.0):
        parser.error("--conf must be finite and in [0, 1]")
    if args.max_frames is not None and args.max_frames < 1:
        parser.error("--max-frames must be a positive integer")
    if args.pitch_margin is not None:
        if args.calibration is None:
            parser.error("--pitch-margin requires --calibration")
        if not math.isfinite(args.pitch_margin) or args.pitch_margin < 0.0:
            parser.error("--pitch-margin must be finite and non-negative")
    if args.ball_policy is not None and args.calibration is None:
        parser.error("--ball-policy requires --calibration")
    ball_policy = args.ball_policy or BALL_POLICY_GROUND_MARGIN

    try:
        frame_mask = FrameMask(ignored=tuple(_parse_ignore_rect(raw) for raw in args.ignore_rect))
        metadata = inspect_video(args.video)
        frame_mask.validate(metadata.width, metadata.height)
        effective_conf = _effective_conf(config, args.conf)
        resolved_tracker = _find_tracker_source(args.tracker)
        _validate_io_paths(
            video_path=args.video,
            output_path=args.output,
            summary_json=args.summary_json,
            resolved_video_path=metadata.path,
            config_path=args.config,
            calibration_path=args.calibration,
            model_path=args.model,
            config=config,
            tracker=args.tracker,
            resolved_tracker_path=resolved_tracker,
        )
        _prepare_tracker_config(args.tracker, config, effective_conf, metadata.fps)
        calibration: CameraCalibration | None = None
        if args.calibration is not None:
            calibration = load_camera_calibration(args.calibration, video_path=metadata.path)
            PitchFilter(
                calibration,
                margin_metres=args.pitch_margin,
                pitch_config=config.pitch,
                ball_policy=ball_policy,
            ).validate_resolution(metadata.width, metadata.height)
        summary = classify_video(
            args.video,
            args.output,
            detector=detector_factory(args.model or config.weights.person),
            config=config,
            tracker=args.tracker,
            imgsz=args.imgsz,
            conf=args.conf,
            device=args.device,
            frame_mask=frame_mask,
            max_frames=args.max_frames,
            progress_every=args.progress_every,
            summary_json=args.summary_json,
            config_path=args.config,
            model_path=args.model,
            calibration=calibration,
            calibration_path=args.calibration,
            pitch_margin_metres=args.pitch_margin,
            ball_policy=ball_policy,
        )
        print(summary.format())
    except (VideoInspectionError, ValueError, OSError, RuntimeError, ImportError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
