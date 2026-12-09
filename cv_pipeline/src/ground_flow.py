"""Incremental pitch-plane motion with independent spatial holdouts.

Only two decoded images are retained. Edges map undistorted pixels to the next
frame. Independent test tracks never fit the edge homography, and missing edges
break composition. Absolute coordinates always come from manual keyframes.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

import cv2
import numpy as np

from camera_motion import (
    FrameCalibration,
    Keyframe,
    MotionEstimator,
    SideEstimate,
    _depth,
    board_mask,
    player_mask,
    project,
)
from field_model import FIELD_LENGTH, FIELD_WIDTH
from video_io import open_frames

MAX_FORWARD_BACKWARD_PX = 0.5
RANSAC_PX = 1.0
MIN_TEST_TRACKS = 10
MAX_CORNERS = 1500


@dataclass(frozen=True)
class GroundEdge:
    matrix: np.ndarray | None
    test_source: np.ndarray
    test_target: np.ndarray
    tracks: int = 0
    inliers: int = 0
    test_median_px: float | None = None
    reason: str | None = None
    model: str | None = None


def empty_edge(reason: str, tracks: int = 0) -> GroundEdge:
    return GroundEdge(None, np.empty((0, 2)), np.empty((0, 2)), tracks, reason=reason)


def pitch_mask(estimator: MotionEstimator, image: np.ndarray, matrix: np.ndarray) -> np.ndarray:
    """Feature-selection mask only: this approximation is never an output calibration."""
    mask = np.zeros(image.shape[:2], dtype=np.uint8)
    corners = np.array([[0, 0], [FIELD_LENGTH, 0], [FIELD_LENGTH, FIELD_WIDTH], [0, FIELD_WIDTH]])
    inverse = np.linalg.inv(matrix)
    if (_depth(inverse, corners) <= 0).any():
        return mask
    pixels = estimator.lens.distort(project(inverse, corners))
    if not np.isfinite(pixels).all():
        return mask
    cv2.fillPoly(mask, [np.rint(pixels).clip(-8000, 8000).astype(np.int32)], 255)
    mask = cv2.bitwise_and(mask, estimator._static)
    mask = cv2.bitwise_and(mask, player_mask(image))
    return cv2.bitwise_and(mask, board_mask(matrix, estimator.image_size))


def holdout_partition(source: np.ndarray, width: int, height: int) -> np.ndarray:
    """Withhold every fourth track within each spatial cell, before fitting.

    Both sets cover the image. Withholding entire cells can leave only one
    painted line in the fit when the pitch has very little corner texture.
    """
    cells = np.floor(source / (width / 4, height / 4)).astype(int).clip(0, 3)
    ids = cells[:, 0] + 4 * cells[:, 1]
    held = np.zeros(len(source), dtype=bool)
    for cell in np.unique(ids):
        indices = np.flatnonzero(ids == cell)
        order = np.lexsort((source[indices, 0], source[indices, 1]))
        held[indices[order[::4]]] = True
    return held


def fit_edge(estimator: MotionEstimator, source: np.ndarray, target: np.ndarray) -> GroundEdge:
    """Fit on spatially stratified tracks; evaluate disjoint tracks from each cell."""
    width, height = estimator.image_size
    held = holdout_partition(source, width, height)
    train = ~held
    minimum = estimator.config.min_inliers
    if train.sum() < minimum or held.sum() < MIN_TEST_TRACKS:
        return empty_edge("poucos pontos independentes no gramado", len(source))
    src, dst = estimator.lens.undistort(source), estimator.lens.undistort(target)
    homography, hmask = cv2.findHomography(
        src[train], dst[train], cv2.RANSAC, RANSAC_PX, maxIters=5000, confidence=0.999
    )
    affine, amask = cv2.estimateAffinePartial2D(
        src[train],
        dst[train],
        method=cv2.RANSAC,
        ransacReprojThreshold=RANSAC_PX,
        maxIters=5000,
        confidence=0.999,
    )
    full_affine, full_mask = cv2.estimateAffine2D(
        src[train],
        dst[train],
        method=cv2.RANSAC,
        ransacReprojThreshold=RANSAC_PX,
        maxIters=5000,
        confidence=0.999,
    )
    # Preserve perspective when supported by independent tracks. Fall back to
    # fewer degrees of freedom when pitch texture cannot constrain a homography.
    candidates = [
        ("homography", homography, hmask),
        ("affine", None if full_affine is None else np.vstack([full_affine, [0, 0, 1]]), full_mask),
        ("similarity", None if affine is None else np.vstack([affine, [0, 0, 1]]), amask),
    ]
    for model, h, mask in candidates:
        if h is None or mask is None or not np.isfinite(h).all() or abs(h[2, 2]) < 1e-12:
            continue
        h = h / h[2, 2]
        accepted = mask.ravel() > 0
        inliers = int(accepted.sum())
        if inliers < minimum or inliers / train.sum() < 0.5:
            continue
        area = min(
            cv2.contourArea(cv2.convexHull(pts[train][accepted].astype(np.float32)))
            for pts in (src, dst)
        )
        if (
            area < estimator.config.min_inlier_area_ratio * width * height
            or np.linalg.det(h) <= 0
            or np.linalg.cond(h) > 1e12
            or (_depth(h, estimator.lens.undistort(estimator._grid)) <= 1e-6).any()
        ):
            continue
        error = np.linalg.norm(project(h, src[held]) - dst[held], axis=1)
        median = float(np.median(error))
        # A minority of test tracks can belong to animated pixels missed by the
        # player mask. Keep ALL of them for the metre check; never fit on them.
        if median <= RANSAC_PX and np.mean(error <= 2 * RANSAC_PX) >= 0.75:
            return GroundEdge(h, src[held], dst[held], len(source), inliers, median, model=model)
    return empty_edge("movimento não confirmado nos pontos separados", len(source))


def track_edge(
    estimator: MotionEstimator,
    previous: np.ndarray,
    current: np.ndarray,
    approximate_matrix: np.ndarray,
) -> GroundEdge:
    mask = pitch_mask(estimator, previous, approximate_matrix)
    gray0, gray1 = (cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) for image in (previous, current))
    points = cv2.goodFeaturesToTrack(
        gray0, MAX_CORNERS, qualityLevel=0.01, minDistance=10, mask=mask
    )
    if points is None or len(points) < estimator.config.min_inliers + MIN_TEST_TRACKS:
        return empty_edge("gramado sem pontos suficientes")
    forward, status, _ = cv2.calcOpticalFlowPyrLK(gray0, gray1, points, None)
    if forward is None or status is None:
        return empty_edge("fluxo óptico indisponível")
    backward, back_status, _ = cv2.calcOpticalFlowPyrLK(gray1, gray0, forward, None)
    if backward is None or back_status is None:
        return empty_edge("fluxo óptico inverso indisponível")
    valid = (
        (status.ravel() > 0)
        & (back_status.ravel() > 0)
        & (np.linalg.norm(backward - points, axis=2).ravel() <= MAX_FORWARD_BACKWARD_PX)
        & np.isfinite(forward).all(axis=(1, 2))
    )
    src, dst = points[valid].reshape(-1, 2), forward[valid].reshape(-1, 2)
    width, height = estimator.image_size
    inside = ((dst >= 0) & (dst < (width, height))).all(axis=1)
    src, dst = src[inside], dst[inside]
    target_mask = cv2.bitwise_and(player_mask(current), estimator._static)
    px = np.rint(dst).astype(int).clip((0, 0), (width - 1, height - 1))
    keep = target_mask[px[:, 1], px[:, 0]] > 0
    return fit_edge(estimator, src[keep], dst[keep])


def compose_results(
    estimator: MotionEstimator, keyframes: list[Keyframe], edges: list[GroundEdge]
) -> list[FrameCalibration]:
    """Propagate from both ends of each connected interval, never across a lost edge."""
    count = len(edges)
    manual = {k.frame_index: k for k in keyframes}
    forward: list[SideEstimate | None] = [None] * count
    backward: list[SideEstimate | None] = [None] * count
    for sequence, direction in ((forward, 1), (backward, -1)):
        side = None
        for i in range(count) if direction == 1 else range(count - 1, -1, -1):
            index = i + 1
            if index in manual:
                side = SideEstimate(index, manual[index].matrix, 0, 0)
            elif side is not None:
                edge = edges[i] if direction == 1 else edges[i + 1]
                if (
                    edge.matrix is None
                    or abs(index - side.keyframe_index) > estimator.config.max_single_source_frames
                ):
                    side = None
                else:
                    h = np.linalg.inv(edge.matrix) if direction == 1 else edge.matrix
                    m = side.matrix @ h
                    if abs(m[2, 2]) < 1e-12 or not np.isfinite(m).all():
                        side = None
                    else:
                        side = SideEstimate(
                            side.keyframe_index,
                            m / m[2, 2],
                            edge.tracks,
                            min(side.inliers or edge.inliers, edge.inliers),
                        )
            sequence[i] = side
    results = []
    for i in range(count):
        index = i + 1
        if index in manual:
            m = manual[index].matrix
            results.append(FrameCalibration(index, m, (SideEstimate(index, m, 0, 0),), None, None))
            continue
        sides = tuple(s for s in (forward[i], backward[i]) if s is not None)
        if not sides:
            results.append(FrameCalibration(index, None, sides, None, None, "fluxo perdido"))
        elif len(sides) == 1:
            results.append(FrameCalibration(index, sides[0].matrix, sides, None, None))
        else:
            a, b = sides
            weight = (index - a.keyframe_index) / (b.keyframe_index - a.keyframe_index)
            matrix, median, worst = estimator.blend(a.matrix, b.matrix, weight)
            reason = None
            if median is None or matrix is None:
                reason = "âncoras sem sobreposição"
            elif median > estimator.config.max_disagreement_metres:
                reason = "âncoras discordam no gramado"
            elif worst > estimator.config.max_corner_disagreement_metres:
                reason = "âncoras discordam nas bordas"
            results.append(
                FrameCalibration(index, None if reason else matrix, sides, weight, median, reason)
            )
    return results


def check_continuity(
    estimator: MotionEstimator,
    results: list[FrameCalibration],
    edges: list[GroundEdge],
    manual_indices: set[int],
) -> tuple[list[FrameCalibration], list[float | None]]:
    """Verify in metres on tracks withheld from every motion fit (no tautological check)."""
    errors: list[float | None] = [None] * len(results)
    reasons = {}
    for i in range(1, len(results)):
        a, b, edge = results[i - 1], results[i], edges[i]
        if a.matrix is None or b.matrix is None:
            continue
        if edge.matrix is None:
            reason = "sem verificação temporal independente"
        else:
            values = np.linalg.norm(
                project(b.matrix, edge.test_target) - project(a.matrix, edge.test_source), axis=1
            )
            errors[i] = float(np.median(values))
            reason = (
                None
                if errors[i] <= estimator.config.max_continuity_metres
                else (f"inconsistência temporal independente ({errors[i]:.3f} m)")
            )
        if reason:
            for position in (i - 1, i):
                if results[position].frame_index not in manual_indices:
                    reasons[position] = reason
    for i, result in enumerate(results):
        if result.matrix is not None and result.frame_index not in manual_indices:
            evidence = errors[i : min(i + 2, len(errors))]
            if not any(e is not None for e in evidence):
                reasons.setdefault(i, "sem verificação temporal independente")
    return (
        [
            replace(r, matrix=None, reason=reasons[i]) if i in reasons else r
            for i, r in enumerate(results)
        ],
        errors,
    )


def process_ground_flow(video_path, estimator: MotionEstimator, keyframes: list[Keyframe]):
    edges = [empty_edge("primeiro quadro")]
    manual = {k.frame_index: k.matrix for k in keyframes}
    previous = None
    approximate = keyframes[0].matrix
    with open_frames(video_path) as stream:
        for index, current in stream:
            if previous is not None:
                edge = track_edge(estimator, previous, current, approximate)
                edges.append(edge)
                if edge.matrix is not None:
                    approximate = approximate @ np.linalg.inv(edge.matrix)
                    approximate /= approximate[2, 2]
            if index in manual:
                approximate = manual[index]
            previous = current
            if index % 100 == 0:
                print(f"gramado: quadro {index}", flush=True)
    results = compose_results(estimator, keyframes, edges)
    results, continuity = check_continuity(estimator, results, edges, set(manual))
    diagnostics = [
        {
            "frame_index": i + 1,
            "tracks": edge.tracks,
            "inliers": edge.inliers,
            "test_tracks": len(edge.test_source),
            "test_median_px": edge.test_median_px,
            "model": edge.model,
            "reason": edge.reason,
        }
        for i, edge in enumerate(edges)
    ]
    return results, continuity, diagnostics
