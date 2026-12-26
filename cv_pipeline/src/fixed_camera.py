"""Calibrate a fixed main camera from the white pitch lines alone (TA-222).

Optional method, off by default: ``camera_motion.propagation_method = "fixed_camera"``.
It is the lines-only variant of the TA-221 prototype. One position and one lens (``k1``)
serve the whole clip; pan, tilt, roll and focal length change per frame. It uses NumPy
and OpenCV only: no clicks, neural network, weights, saved detections or GPL code.

1. ``sample_evidence`` reads the lines of 12 frames spread over the clip.
2. ``estimate_camera`` finds position and lens. Its starting points are the two typical
   main-camera places of ``LINE_STARTS``. It raises when the lines agree with neither.
3. ``solve_frames`` fits each frame, starting from the previous pose moved by the grass
   tracks (Lucas-Kanade, LK) or, without one, from a search over directions and zooms.
4. ``reject_temporal_inconsistency`` applies the usual check and limit to those poses.

A frame that fails a check has no matrix: nothing is copied, interpolated or smoothed.
The LK tracks both start a frame and check it, so the time check is not independent
evidence. A wrong camera can still pass every check, for example across cuts or on textured
turf: see ``docs/research/ta222-verificacoes.md``.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, replace
from itertools import groupby, islice, pairwise
from pathlib import Path

import cv2
import numpy as np

from calibration import _valid_matrix
from camera_motion import (
    FrameCalibration,
    Lens,
    LensEstimate,
    MotionEstimator,
    reject_temporal_inconsistency,
    warn_camera_cut,
)
from field_model import (
    CENTER_CIRCLE_RADIUS,
    CENTER_Y,
    FIELD_LENGTH,
    FIELD_POLYLINES,
    FIELD_WIDTH,
)
from validate_calibration import evaluate_matrix_orientation
from video_io import FrameMask, open_frames

# Guesses of where a main camera stands: x, y and height in metres, beyond y = 68.
LINE_STARTS = ((52.5, 120.0, 35.0), (52.5, 150.0, 60.0))
SAMPLE_FRAMES = 12  # frames used for the position and the lens
MIN_POSITION_FRAMES = 4
MIN_SUPPORT = 0.6  # visible samples on a line, when no reliable start supports the pose

VIEW_SCALE = np.array([0.02, 0.02, 0.01, 0.03])  # pan, tilt, roll (rad), log(focal)
ROLL_SIGMA = math.radians(1.0)
FOCAL_RANGE = (600.0, 12000.0)
NO_TRACKS = (np.empty((0, 2), np.float32), np.empty((0, 2), np.float32))


@dataclass(frozen=True)
class Camera:
    """Pinhole camera above the pitch, in undistorted pixels."""

    focal: float
    rotation: np.ndarray  # world (x, y, -height) to camera (right, down, forward)
    position: np.ndarray  # x, y, height in metres
    centre: tuple[float, float]

    @property
    def matrix(self) -> np.ndarray:
        """3x4 projection of homogeneous ``(x, y, height, 1)``."""
        k = np.array([[self.focal, 0, self.centre[0]], [0, self.focal, self.centre[1]], [0, 0, 1]])
        m = k @ self.rotation @ np.diag([1.0, 1.0, -1.0])
        return np.c_[m, -m @ self.position]

    def ground_homography(self) -> np.ndarray:
        """Undistorted pixel to metre on the grass, the convention of ``camera_motion``."""
        inverse = np.linalg.inv(self.matrix[:, [0, 1, 3]])
        return inverse / inverse[2, 2]

    def to_ground(self, pixels: np.ndarray) -> np.ndarray:
        pixels = np.asarray(pixels, dtype=np.float64).reshape(-1, 2)
        ground = np.c_[pixels, np.ones(len(pixels))] @ self.ground_homography().T
        return ground[:, :2] / ground[:, 2:]


def rotation_matrix(pan: float, tilt: float, roll: float) -> np.ndarray:
    """Pan 0 looks along -y (from the near touchline); positive tilt looks down."""
    cp, sp, ct, st = np.cos(pan), np.sin(pan), np.cos(tilt), np.sin(tilt)
    cr, sr = np.cos(roll), np.sin(roll)
    level = np.array([[cp, sp, 0.0], [0.0, 0.0, 1.0], [sp, -cp, 0.0]])
    tilting = np.array([[1.0, 0.0, 0.0], [0.0, ct, -st], [0.0, st, ct]])
    rolling = np.array([[cr, -sr, 0.0], [sr, cr, 0.0], [0.0, 0.0, 1.0]])
    return rolling @ tilting @ level


# Evidence from the video


def white_lines(image: np.ndarray, mask: FrameMask) -> np.ndarray:
    """Contrast of thin bright marks with grass on two opposite sides, else 0 (uint8)."""
    grey = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (15, 15))
    ridge = cv2.morphologyEx(grey, cv2.MORPH_TOPHAT, kernel)
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    grass = cv2.inRange(hsv, (25, 38, 38), (95, 255, 255))
    between = np.zeros_like(grass)
    for dx, dy in ((9, 0), (0, 9), (6, 6), (6, -6)):
        sides = []
        for sign in (1, -1):
            shift = np.float32([[1, 0, sign * dx], [0, 1, sign * dy]])
            sides.append(cv2.warpAffine(grass, shift, grass.shape[::-1], flags=cv2.INTER_NEAREST))
        between |= sides[0] & sides[1]
    ridge[(between == 0) | (ridge < 12)] = 0
    return mask.apply(ridge)


def grass_view(image: np.ndarray, mask: FrameMask) -> tuple[np.ndarray, np.ndarray]:
    """Half-size grey image and grass mask, used to follow the ground between frames."""
    small = cv2.resize(mask.apply(image), None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
    hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
    grass = cv2.inRange(hsv, (25, 38, 38), (95, 255, 255))
    return cv2.cvtColor(small, cv2.COLOR_BGR2GRAY), cv2.erode(grass, np.ones((3, 3), np.uint8))


def grass_tracks(previous, current) -> tuple[np.ndarray, np.ndarray]:
    """Points of the ground in two consecutive frames, in full-size pixels."""
    empty = np.empty((0, 2), np.float32)
    old = cv2.goodFeaturesToTrack(previous[0], 600, 0.01, 8, mask=previous[1])
    if old is None:
        return empty, empty
    new, ok, _ = cv2.calcOpticalFlowPyrLK(previous[0], current[0], old, None)
    back, ok_back, _ = cv2.calcOpticalFlowPyrLK(current[0], previous[0], new, None)
    old, new, back = old[:, 0], new[:, 0], back[:, 0]
    keep = (ok.ravel() > 0) & (ok_back.ravel() > 0) & (np.linalg.norm(old - back, axis=1) < 0.5)
    # Pixel centres: (x + 0.5) * 2 - 0.5 takes half-size coordinates to full size.
    return old[keep] * 2 + 0.5, new[keep] * 2 + 0.5


@dataclass(frozen=True)
class Evidence:
    """What one frame shows. Pixels are those of the video, lens distortion included."""

    index: int
    lines: np.ndarray  # uint8 image of ``white_lines``
    tracks: tuple[np.ndarray, np.ndarray] = NO_TRACKS  # previous frame, this frame


def likely_cut(before: np.ndarray, after: np.ndarray) -> bool:
    """Conservative hard-cut heuristic on small BGR previews, not a shot classifier."""
    delta = cv2.absdiff(before, after).max(axis=2)
    # A global colour change is enough even when there are no features.
    if np.max(np.abs(before.mean(axis=(0, 1)) - after.mean(axis=(0, 1)))) > 45:
        return True
    if np.mean(delta > 18) < 0.12:
        return False
    # For similar grass colours, allow camera pans with coherent image motion.
    a, b = (cv2.cvtColor(im, cv2.COLOR_BGR2GRAY) for im in (before, after))
    points = cv2.goodFeaturesToTrack(a, 160, 0.015, 5)
    if points is None or len(points) < 20:
        return False
    target, status, _ = cv2.calcOpticalFlowPyrLK(a, b, points, None)
    valid = status.ravel() > 0
    if valid.sum() < 8:
        return True
    _, inliers = cv2.estimateAffinePartial2D(points[valid], target[valid], ransacReprojThreshold=2)
    return inliers is None or inliers.sum() < 0.25 * len(points)


def sample_evidence(video: str | Path, mask: FrameMask, frame_count: int):
    """Never let observations after a suspected cut influence the shared lens."""
    wanted = set(np.linspace(1, frame_count, SAMPLE_FRAMES).astype(int).tolist())
    samples = []
    previous = None
    with open_frames(video) as stream:
        for i, image in stream:
            preview = cv2.resize(mask.apply(image), (320, 180), interpolation=cv2.INTER_AREA)
            if previous is not None and likely_cut(previous, preview):
                return samples, i
            previous = preview
            if i in wanted:
                samples.append(Evidence(i, white_lines(image, mask)))
    return samples, None


def prefix_samples(video, mask, count, n):
    wanted = set(np.linspace(1, count, n).astype(int).tolist())
    with open_frames(video) as stream:
        return [
            Evidence(i, white_lines(image, mask))
            for i, image in islice(stream, count)
            if i in wanted
        ]


def read_evidence(video: str | Path, mask: FrameMask) -> Iterator[Evidence]:
    """Lines and grass motion of every frame, keeping only two frames in memory."""
    previous = None
    with open_frames(video) as stream:
        for index, image in stream:
            current = grass_view(image, mask)
            tracks = NO_TRACKS if previous is None else grass_tracks(previous, current)
            yield Evidence(index, white_lines(image, mask), tracks)
            previous = current
            if index % 100 == 0:
                print(f"câmera fixa: quadro {index}", flush=True)


# Pitch model


@dataclass(frozen=True)
class Template:
    """Points along the painted lines. ``line`` is unique per straight line, -1 on curves."""

    points: np.ndarray
    tangents: np.ndarray
    line: np.ndarray


def pitch_template(step: float = 0.5) -> Template:
    points, tangents, lines, number = [], [], [], 0

    def add(a, b, line: int) -> None:
        a, b = np.array(a, float), np.array(b, float)
        length = float(np.linalg.norm(b - a))
        count = max(1, round(length / step))
        points.append(a + (np.arange(count)[:, None] + 0.5) / count * (b - a))
        tangents.append(np.tile((b - a) / length, (count, 1)))
        lines.append(np.full(count, line))

    for polyline in FIELD_POLYLINES:
        curve = len(polyline) > 20
        for a, b in pairwise(polyline):
            add(a, b, -1 if curve else number)
            number += not curve
    # Arcs of the penalty areas: the part of the 9.15 m circle outside the area.
    half = math.acos(5.5 / CENTER_CIRCLE_RADIUS)
    angles = np.linspace(-half, half, 27)
    for mark, direction in ((11.0, 1.0), (FIELD_LENGTH - 11.0, -1.0)):
        x = mark + direction * CENTER_CIRCLE_RADIUS * np.cos(angles)
        arc = np.c_[x, CENTER_Y + CENTER_CIRCLE_RADIUS * np.sin(angles)]
        for a, b in pairwise(arc):
            add(a, b, -1)
    return Template(np.concatenate(points), np.concatenate(tangents), np.concatenate(lines))


TEMPLATE = pitch_template()


# Pose of one frame, with the position and the lens already known


@dataclass(frozen=True)
class Rows:
    """Scalar observations: ``normal . (projection(metres) - pixels) / sigma``."""

    metres: np.ndarray
    pixels: np.ndarray  # undistorted
    normals: np.ndarray
    sigma: np.ndarray


def camera_of(position: np.ndarray, view: np.ndarray, lens: Lens) -> Camera:
    centre = (lens.width / 2, lens.height / 2)
    return Camera(float(np.exp(view[3])), rotation_matrix(*view[:3]), position, centre)


def project_metres(camera: Camera, metres: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Undistorted pixels and depth sign of ground points."""
    image = np.c_[metres, np.ones(len(metres))] @ camera.matrix[:, [0, 1, 3]].T
    depth = image[:, 2:]
    return image[:, :2] / np.where(np.abs(depth) < 1e-6, 1e-6, depth), depth[:, 0]


def _normals(camera: Camera, metres: np.ndarray, tangents: np.ndarray) -> np.ndarray:
    ahead = project_metres(camera, metres + 0.1 * tangents)[0] - project_metres(camera, metres)[0]
    ahead /= np.maximum(np.linalg.norm(ahead, axis=1, keepdims=True), 1e-9)
    return np.c_[-ahead[:, 1], ahead[:, 0]]


def visible_samples(camera: Camera, lens: Lens):
    """Template indices inside the image and their pixels in the video."""
    ideal, depth = project_metres(camera, TEMPLATE.points)
    size = np.array([lens.width, lens.height])
    near = np.flatnonzero((depth > 0) & (np.abs(ideal - size / 2) < 0.75 * size).all(axis=1))
    pixels = lens.distort(ideal[near])
    inside = ((pixels > 12) & (pixels < size - 12)).all(axis=1)
    return near[inside], pixels[inside]


def find_lines(evidence: Evidence, camera: Camera, lens: Lens, window: int):
    """Nearest white line across each visible sample: (visible, found indices, pixels)."""
    index, pixels = visible_samples(camera, lens)
    if not len(index):
        return index, index, np.empty((0, 2))
    ahead = lens.distort(
        project_metres(camera, TEMPLATE.points[index] + 0.1 * TEMPLATE.tangents[index])[0]
    )
    tangent = ahead - pixels
    tangent /= np.maximum(np.linalg.norm(tangent, axis=1, keepdims=True), 1e-9)
    normal = np.c_[-tangent[:, 1], tangent[:, 0]]
    offsets = np.arange(-window - 1, window + 2, dtype=float)
    where = (pixels[:, None] + offsets[None, :, None] * normal[:, None]).astype(np.float32)
    values = cv2.remap(
        evidence.lines, where[..., 0], where[..., 1], cv2.INTER_LINEAR, borderValue=0
    ).astype(np.float32)
    centre = values[:, 1:-1]
    peak = (centre > 18) & (centre >= values[:, :-2]) & (centre > values[:, 2:])
    distance = np.where(peak, np.abs(offsets[1:-1]), np.inf)
    best = distance.argmin(axis=1)
    rows = np.flatnonzero(np.isfinite(distance[np.arange(len(best)), best]))
    at = best[rows] + 1
    left, middle, right = (values[rows, at + d] for d in (-1, 0, 1))
    curvature = np.minimum(left - 2 * middle + right, -1e-6)
    shift = offsets[at] + np.clip(0.5 * (left - right) / curvature, -0.5, 0.5)
    return index, index[rows], pixels[rows] + shift[:, None] * normal[rows]


def line_rows(evidence: Evidence, camera: Camera, lens: Lens, window: int, sigma: float = 2.0):
    _, found, pixels = find_lines(evidence, camera, lens, window)
    metres = TEMPLATE.points[found]
    normals = _normals(camera, metres, TEMPLATE.tangents[found])
    return Rows(metres, lens.undistort(pixels), normals, np.full(len(found), sigma))


def raw_line_rows(evidence: Evidence, camera: Camera, lens: Lens, window: int) -> Rows:
    _, found, pixels = find_lines(evidence, camera, lens, window)
    metres = TEMPLATE.points[found]
    normals = _normals(camera, metres, TEMPLATE.tangents[found])
    # Neighbour samples share noise, so the lines of a frame count as one sample in five.
    return Rows(metres[::5], pixels[::5], normals[::5], np.full(len(found[::5]), 2.0))


def _errors(camera: Camera, rows: Rows) -> np.ndarray:
    ideal = project_metres(camera, rows.metres)[0]
    return ((ideal - rows.pixels) * rows.normals).sum(axis=1) / rows.sigma


def _view_jacobian(position, view, lens, rows) -> np.ndarray:
    step, columns = 1e-4, []
    for delta in np.diag(VIEW_SCALE):
        up, down = (
            _errors(camera_of(position, view + s * step * delta, lens), rows) for s in (1, -1)
        )
        columns.append((up - down) / (2 * step))
    return np.column_stack(columns)


def _robust_cost(errors: np.ndarray, view: np.ndarray) -> float:
    return float(np.log1p(errors**2).sum() + (view[2] / ROLL_SIGMA) ** 2)


def fit_view(rows: Rows, position, view, lens: Lens, iterations: int = 8) -> np.ndarray:
    """Levenberg-Marquardt over pan, tilt, roll and log focal, with a Cauchy loss."""
    prior = np.array([0, 0, VIEW_SCALE[2] / ROLL_SIGMA, 0])
    damping, errors = 1e-3, _errors(camera_of(position, view, lens), rows)
    cost = _robust_cost(errors, view)
    for _ in range(iterations):
        jacobian = _view_jacobian(position, view, lens, rows)
        weights = 1 / (1 + errors**2)
        normal = jacobian.T @ (jacobian * weights[:, None]) + np.diag(prior**2)
        gradient = jacobian.T @ (errors * weights) + prior * view[2] / ROLL_SIGMA
        gain = 0.0
        while damping < 1e8:
            move = np.linalg.solve(normal + damping * np.diag(np.diag(normal) + 1e-9), -gradient)
            candidate = view + np.clip(move, -10, 10) * VIEW_SCALE
            if math.log(FOCAL_RANGE[0]) < candidate[3] < math.log(FOCAL_RANGE[1]):
                trial = _errors(camera_of(position, candidate, lens), rows)
                value = _robust_cost(trial, candidate)
                if value < cost:
                    gain = cost - value
                    view, errors, cost, damping = candidate, trial, value, damping / 5
                    break
            damping *= 5
        if gain < 1e-4 * max(cost, 1.0):
            break
    return view


@dataclass(frozen=True)
class Quality:
    """How well a pose explains the white lines of its frame."""

    supported: int  # samples with a line within 3 px
    visible: int
    straight_lines: int  # straight lines with at least 10 supported samples
    directions: int  # 2 when lines along and across the pitch (or a curve) are supported
    explained: float  # share of the lines found that are within 3 px
    ground_sigma: float  # worst predicted standard error on the visible pitch, in metres

    @property
    def accepted(self) -> bool:
        return (
            self.supported >= 60
            and self.supported >= 0.25 * self.visible
            and self.explained >= 0.5
            and self.straight_lines >= 2
            and self.directions == 2
            and self.ground_sigma <= 0.5
        )

    @property
    def score(self) -> float:
        return self.supported * self.supported / max(self.visible, 1)


def measure_quality(evidence: Evidence, position, view, lens: Lens) -> Quality:
    camera = camera_of(position, view, lens)
    visible, found, pixels = find_lines(evidence, camera, lens, 6)
    if len(found) < 10:
        return Quality(len(found), len(visible), 0, 0, 0.0, math.inf)
    metres = TEMPLATE.points[found]
    normals = _normals(camera, metres, TEMPLATE.tangents[found])
    rows = Rows(metres, lens.undistort(pixels), normals, np.full(len(found), 2.0))
    good = np.abs(_errors(camera, rows)) * 2 < 3
    line, tangents = TEMPLATE.line[found][good], TEMPLATE.tangents[found][good]
    counts = np.bincount(line[line >= 0], minlength=1)
    strong = np.flatnonzero(counts >= 10)
    along = {bool(abs(tangents[line == k][0, 0]) > 0.5) for k in strong}
    curves = int((line < 0).sum()) >= 10
    directions = min(2, len(along) + curves)
    return Quality(
        int(good.sum()),
        len(visible),
        len(strong),
        directions,
        float(good.mean()),
        _ground_sigma(position, view, lens, rows, good),
    )


def _ground_sigma(position, view, lens: Lens, rows: Rows, good: np.ndarray) -> float:
    """Propagate the line noise to the grass. Neighbour samples share noise: 1 in 10 counts."""
    if good.sum() < 10:
        return math.inf
    jacobian = _view_jacobian(position, view, lens, rows)[good]
    prior = np.diag([0, 0, (VIEW_SCALE[2] / ROLL_SIGMA) ** 2, 0])
    information = jacobian.T @ jacobian / 10 + prior
    if np.linalg.cond(information) > 1e12:
        return math.inf
    covariance = np.linalg.inv(information)
    x, y = np.meshgrid(np.linspace(0.05, 0.95, 6), np.linspace(0.05, 0.95, 5))
    grid = np.c_[x.ravel() * lens.width, y.ravel() * lens.height]
    camera = camera_of(position, view, lens)
    metres = camera.to_ground(grid)
    depth = project_metres(camera, metres)[1]
    inside = (depth > 0) & ((metres >= 0) & (metres <= (FIELD_LENGTH, FIELD_WIDTH))).all(axis=1)
    if not inside.any():
        return math.inf
    columns = []
    for delta in np.diag(VIEW_SCALE) * 1e-3:
        moved = camera_of(position, view + delta, lens).to_ground(grid[inside])
        columns.append((moved - metres[inside]) / 1e-3)
    slope = np.stack(columns, axis=2)  # points, axis, parameter
    variance = np.einsum("nap,pq,naq->n", slope, covariance, slope)
    return float(np.sqrt(variance.max()))


def refine(evidence: Evidence, position, view, lens: Lens, windows=(20, 10, 6)):
    """Pull a rough pose onto the white lines."""
    for window in windows:
        camera = camera_of(position, view, lens)
        rows = line_rows(evidence, camera, lens, window)
        if len(rows.sigma) < 30:
            break
        view = fit_view(rows, position, view, lens)
    return view, measure_quality(evidence, position, view, lens)


# Ways to start a frame


def ground_motion(tracks, lens: Lens) -> np.ndarray | None:
    """Homography from the previous frame to this one, in undistorted pixels."""
    if len(tracks[0]) < 30:
        return None
    old, new = (lens.undistort(t) for t in tracks)
    matrix, inliers = cv2.findHomography(old, new, cv2.RANSAC, 2.0, maxIters=2000)
    if matrix is None or inliers is None or inliers.sum() < 30:
        return None
    return matrix


def follow(previous: np.ndarray, tracks, position, lens: Lens) -> np.ndarray | None:
    """Pose of this frame from the pose of the previous one and the motion of the grass."""
    if len(tracks[0]) < 30:
        return None
    old, new = (lens.undistort(t) for t in tracks)
    metres = camera_of(position, previous, lens).to_ground(old)
    axes = np.tile(np.eye(2), (len(old), 1))
    rows = Rows(np.repeat(metres, 2, 0), np.repeat(new, 2, 0), axes, np.full(2 * len(old), 1.0))
    return fit_view(rows, position, previous, lens)


def search_view(evidence: Evidence, position, lens: Lens, keep: int = 24) -> list[np.ndarray]:
    """Try directions and zooms over the whole pitch, with only the white lines.

    Possible because the position is known: three numbers are left. Returns rough poses,
    best first, to be refined and compared.
    """
    shrink = 8
    height, width = evidence.lines.shape
    marks = (evidence.lines > 18).astype(np.uint8) * 255
    small = cv2.resize(marks, (width // shrink, height // shrink), interpolation=cv2.INTER_AREA)
    if (small > 0).sum() < 20:
        return []
    away = cv2.distanceTransform(np.where(small > 25, 0, 255).astype(np.uint8), cv2.DIST_L2, 3)
    near = np.exp(-0.5 * (away / 2.5) ** 2).astype(np.float32)
    background = float(near.ravel().mean())
    across = pitch_template(1.5).points - position[:2]

    def score(pan: np.ndarray, tilt: np.ndarray, focal: np.ndarray) -> np.ndarray:
        """Lines under the projected pitch, above what chance would give."""
        c, s, ct, st, f = (
            v[:, None] for v in (np.cos(pan), np.sin(pan), np.cos(tilt), np.sin(tilt), focal)
        )
        ahead = s * across[:, 0] - c * across[:, 1]
        depth = np.maximum(ahead * ct + position[2] * st, 1.0)
        u = (f * (c * across[:, 0] + s * across[:, 1]) / depth + width / 2) / shrink
        v = (f * (position[2] * ct - ahead * st) / depth + height / 2) / shrink
        inside = (depth > 1) & (u >= 1) & (u < near.shape[1] - 1)
        inside &= (v >= 1) & (v < near.shape[0] - 1)
        row, column = (np.where(inside, w, 0).astype(int) for w in (v, u))
        count = inside.sum(axis=1)
        total = np.where(inside, near[row, column] - background, 0).sum(axis=1)
        return np.where(count >= 25, total / np.sqrt(np.maximum(count, 1)), -np.inf)

    rough = []
    tilts = np.radians(np.arange(8, 44, 1.0))
    for focal in np.exp(np.arange(math.log(1300), math.log(8000), 0.08)):
        pans = np.arange(-1.0, 1.0, max(math.atan(width / 2 / focal) / 14, 0.012))
        for tilt in tilts:
            values = score(pans, np.full(len(pans), tilt), np.full(len(pans), focal))
            rough.extend((values[k], pans[k], tilt, focal) for k in np.argsort(-values)[:3])
    rough = [r for r in rough if np.isfinite(r[0])]
    rough.sort(key=lambda r: -r[0])

    chosen: list[np.ndarray] = []

    def is_new(view: np.ndarray, others: list[np.ndarray], size) -> bool:
        return all((np.abs(view - o) / size).max() >= 1 for o in others)

    for _, pan, tilt, focal in rough:
        view = np.array([pan, tilt, 0.0, math.log(focal)])
        if is_new(view, chosen, [0.03, 0.02, 1, 0.1]):
            chosen.append(view)
        if len(chosen) == keep:
            break
    # The grid is coarse (a step is up to 50 px), so each candidate climbs before refining.
    around = np.linspace(-1, 1, 5)
    moves = np.stack(np.meshgrid(around, around, around), -1).reshape(-1, 3)
    climbed: list[np.ndarray] = []
    for view in chosen:
        for reach in (1.0, 0.5, 0.25):
            tried = view[[0, 1, 3]] + moves * np.array([0.02, 0.0175, 0.06]) * reach
            best = tried[score(tried[:, 0], tried[:, 1], np.exp(tried[:, 2])).argmax()]
            view = np.array([best[0], best[1], 0.0, best[2]])
        if is_new(view, climbed, [0.004, 0.004, 1, 0.02]):
            climbed.append(view)
    return climbed


def relocate(evidence: Evidence, position, lens: Lens) -> tuple[np.ndarray, Quality] | None:
    """Best accepted pose of ``search_view``, or ``None`` when two different ones compete."""
    found = []
    for start in search_view(evidence, position, lens):
        view, quality = refine(evidence, position, start, lens, (40, 20, 10, 6))
        # Stricter than usual: no other clue supports this pose.
        if quality.accepted and quality.supported >= MIN_SUPPORT * quality.visible:
            found.append((view, quality))
    if not found:
        return None
    found.sort(key=lambda item: -item[1].score)
    best = found[0]
    for view, quality in found[1:]:
        different = np.abs((view - best[0]) / [0.01, 0.01, 0.02, 0.03]).max() > 1
        if different and quality.score > 0.8 * best[1].score:
            return None
    return best


# Position and lens, estimated once per clip


FALLBACK = (
    "Use a calibração por quadros-chave (orb_keyframe ou ground_flow, com --calibration) "
    "ou um camera_calibration.json pronto."
)


def fit_position(
    build, views: dict[int, np.ndarray], position, lens: Lens, iterations: int = 25
) -> tuple[np.ndarray, Lens, dict[int, np.ndarray]]:
    """Shared position and ``k1`` with one free view per frame (Schur complement).

    ``build(index, camera, lens)`` returns the rows of a frame in **video** pixels: they
    are undistorted here because ``k1`` is one of the unknowns.
    """
    shared_scale = np.array([1.0, 1.0, 1.0, 0.01])
    keys = sorted(views)

    def evaluate(shared, views, rows):
        lens_ = replace(lens, k1=float(shared[3]))
        errors = {}
        for k in keys:
            fixed = replace(rows[k], pixels=lens_.undistort(rows[k].pixels))
            errors[k] = _errors(camera_of(shared[:3], views[k], lens_), fixed)
        cost = sum(_robust_cost(errors[k], views[k]) for k in keys)
        return errors, cost

    shared = np.r_[position, lens.k1]
    damping, cost = 1e-3, math.inf
    for _ in range(iterations):
        current = replace(lens, k1=float(shared[3]))
        rows = {k: build(k, camera_of(shared[:3], views[k], current), current) for k in keys}
        errors, cost = evaluate(shared, views, rows)
        step = 1e-4
        slopes = []
        for delta in np.diag(shared_scale) * step:
            up, down = (evaluate(shared + s * delta, views, rows)[0] for s in (1, -1))
            slopes.append({k: (up[k] - down[k]) / (2 * step) for k in keys})
        blocks, a, b = {}, np.zeros((4, 4)), np.zeros(4)
        for k in keys:
            fixed = replace(rows[k], pixels=current.undistort(rows[k].pixels))
            own = _view_jacobian(shared[:3], views[k], current, fixed)
            common = np.column_stack([s[k] for s in slopes])
            weight = 1 / (1 + errors[k] ** 2)
            hvv = own.T @ (own * weight[:, None])
            hvv[2, 2] += (VIEW_SCALE[2] / ROLL_SIGMA) ** 2
            gv = own.T @ (errors[k] * weight)
            gv[2] += views[k][2] * VIEW_SCALE[2] / ROLL_SIGMA**2
            hsv = common.T @ (own * weight[:, None])
            a += common.T @ (common * weight[:, None])
            b += common.T @ (errors[k] * weight)
            blocks[k] = (hvv, gv, hsv)
        gain = 0.0
        while damping < 1e8:
            left, right, inverse = a + damping * np.diag(np.diag(a) + 1e-9), b.copy(), {}
            for k, (hvv, gv, hsv) in blocks.items():
                inverse[k] = np.linalg.inv(hvv + damping * np.diag(np.diag(hvv) + 1e-9))
                left -= hsv @ inverse[k] @ hsv.T
                right -= hsv @ inverse[k] @ gv
            move = np.linalg.solve(left, -right)
            trial = shared + np.clip(move, -20, 20) * shared_scale
            moved = {
                k: views[k] - inverse[k] @ (gv + hsv.T @ move) * VIEW_SCALE
                for k, (_, gv, hsv) in blocks.items()
            }
            valid = (
                trial[2] > 3
                and abs(trial[3]) < 0.15
                and all(
                    math.log(FOCAL_RANGE[0]) < v[3] < math.log(FOCAL_RANGE[1])
                    for v in moved.values()
                )
            )
            if valid:
                value = evaluate(trial, moved, rows)[1]
                if value < cost:
                    gain, shared, views, cost = cost - value, trial, moved, value
                    damping /= 5
                    break
            damping *= 5
        if gain < 1e-6 * cost:
            break
        damping = max(damping, 1e-9)
    return shared[:3], replace(lens, k1=float(shared[3])), views


@dataclass(frozen=True)
class CameraEstimate:
    """What the whole clip shares, and the frames that support it."""

    position: np.ndarray
    lens: Lens
    frames: list[int]
    distance_between_starts: list[float]


class InsufficientLines(ValueError):
    """No common camera could be fitted to the sampled views."""


def estimate_camera(frames: Sequence[Evidence], size: tuple[int, int]) -> CameraEstimate:
    """Position and lens from the white lines of a few frames.

    Directions are searched from each guess of ``LINE_STARTS``, then position, lens and
    directions move together. The start that explains more lines wins.
    """
    by_index = {e.index: e for e in frames}
    attempts = []
    for guess in LINE_STARTS:
        position, lens, views = np.array(guess), Lens(*size, 0.0), {}
        for e in frames:
            candidates = [
                refine(e, position, view, lens, (40, 20, 10))
                for view in search_view(e, position, lens, 12)
            ]
            if candidates:
                views[e.index] = max(candidates, key=lambda c: c[1].score)[0]
        for window in (40, 20, 20, 10, 6, 6):
            if len(views) < MIN_POSITION_FRAMES:
                break

            def build(k, camera, lens_, window=window):
                return raw_line_rows(by_index[k], camera, lens_, window)

            position, lens, views = fit_position(build, views, position, lens, 10)
            if window <= 20:  # a wrong direction must not pull the others
                views = {
                    k: v
                    for k, v in views.items()
                    if (q := measure_quality(by_index[k], position, v, lens)).accepted
                    and q.supported >= MIN_SUPPORT * q.visible
                }
        if len(views) >= MIN_POSITION_FRAMES:
            score = sum(
                measure_quality(by_index[k], position, v, lens).score for k, v in views.items()
            )
            attempts.append((score, position, lens, sorted(views)))
    if not attempts:
        raise InsufficientLines(
            "Câmera fixa: as linhas brancas não concordam com nenhuma posição de câmera. "
            + FALLBACK
        )
    _, position, lens, used = max(attempts, key=lambda a: a[0])
    apart = [float(np.linalg.norm(a[1] - position)) for a in attempts]
    return CameraEstimate(position, lens, used, apart)


# The whole clip


@dataclass(frozen=True)
class Pose:
    view: np.ndarray  # pan, tilt, roll, log(focal)
    quality: Quality
    origin: str  # "motion" or "search"


def locate(e: Evidence, previous: Pose | None, position: np.ndarray, lens: Lens) -> Pose | None:
    """Best accepted pose of one frame, or ``None``."""
    found = []
    if previous is not None:
        start = follow(previous.view, e.tracks, position, lens)
        if start is not None:
            view, quality = refine(e, position, start, lens)
            if quality.accepted:
                found.append(Pose(view, quality, "motion"))
    # Following the motion alone could keep a wrong pose alive: ask for more support.
    if not any(p.quality.supported >= MIN_SUPPORT * p.quality.visible for p in found):
        relocated = relocate(e, position, lens)
        if relocated is not None:
            found.append(Pose(*relocated, "search"))
    return max(found, key=lambda pose: pose.quality.score) if found else None


def solve_frames(
    stream: Iterable[Evidence], position: np.ndarray, lens: Lens
) -> tuple[dict[int, Pose], dict[int, np.ndarray | None]]:
    """Accepted poses and grass motion per frame, before the time check."""
    poses: dict[int, Pose] = {}
    motions: dict[int, np.ndarray | None] = {}
    for e in stream:
        motions[e.index] = ground_motion(e.tracks, lens)
        try:
            pose = locate(e, poses.get(e.index - 1), position, lens)
        except np.linalg.LinAlgError:
            pose = None  # a degenerate fit costs this frame, not the clip
        if pose is not None:
            poses[e.index] = pose
    return poses, motions


def calibrate_frames(
    poses: dict[int, Pose], position: np.ndarray, lens: Lens, frame_count: int
) -> list[FrameCalibration]:
    """One entry per frame, with a matrix only where a valid pose was accepted."""
    results = []
    for index in range(1, frame_count + 1):
        matrix, reason = None, "linhas do campo insuficientes"
        if index in poses:
            try:
                camera = camera_of(position, poses[index].view, lens)
                candidate = _valid_matrix(camera.ground_homography())
                issues = evaluate_matrix_orientation(
                    candidate, (lens.width, lens.height), lens=lens
                )
                if issues:
                    reason = "; ".join(issues)
                else:
                    matrix, reason = candidate, None
            except ValueError:  # includes LinAlgError
                reason = "câmera sem solução válida no gramado"
        results.append(FrameCalibration(index, matrix, (), None, None, reason))
    return results


def stability_segments(results, errors):
    """Aggregate motion residuals within uninterrupted calibrated runs only."""
    segments = []
    pairs = zip(results, errors, strict=True)
    for valid, group in groupby(pairs, key=lambda pair: pair[0].matrix is not None):
        rows = list(group)
        # The first incoming step belongs to the preceding gap.
        values = [v for _, v in rows[1:] if v is not None and np.isfinite(v)] if valid else []
        segments.append(
            {
                "start": rows[0][0].frame_index,
                "end": rows[-1][0].frame_index,
                "calibrated": valid,
                "measured_steps": len(values),
                "steps_over_20cm": sum(int(v > 0.2) for v in values),
                "p95_m": float(np.percentile(values, 95)) if values else None,
                "max_m": float(max(values)) if values else None,
            }
        )
    return segments


def process_fixed_camera(
    video: str | Path, estimator: MotionEstimator, frame_count: int
) -> tuple[list[FrameCalibration], list[float | None], dict]:
    """Calibrate the clip and set the lens of ``estimator``. Raises when it cannot start."""
    mask, size = estimator.frame_mask, estimator.image_size
    samples, cut = sample_evidence(video, mask, frame_count)
    warn_camera_cut(cut, frame_count)
    count = frame_count if cut is None else cut - 1
    if cut is not None:
        samples = prefix_samples(video, mask, count, SAMPLE_FRAMES)
    retried = False
    try:
        start = estimate_camera(samples, size)
    except InsufficientLines:
        if count <= SAMPLE_FRAMES:
            raise
        # Keep the original evenly spaced views and add their midpoints. The
        # retry costs a decode, but never relaxes the quality gates or crosses a cut.
        samples.clear()
        samples = prefix_samples(video, mask, count, 2 * SAMPLE_FRAMES - 1)
        start = estimate_camera(samples, size)
        retried = True
    position, lens = start.position, start.lens
    estimator.lens = lens
    estimator.lens_estimation = LensEstimate(lens.k1, "estimated", score_method="fixed_camera")
    poses, motions = solve_frames(islice(read_evidence(video, mask), count), position, lens)
    results = calibrate_frames(poses, position, lens, count)
    ordered = [motions.get(index) for index in range(1, count + 1)]
    results, errors = reject_temporal_inconsistency(estimator, results, ordered)
    if all(result.matrix is None for result in results):
        raise ValueError(f"Câmera fixa: nenhum quadro passou nas verificações. {FALLBACK}")
    if cut is not None:
        for i in range(cut, frame_count + 1):
            results.append(FrameCalibration(i, None, (), None, None, "possível corte de câmera"))
            errors.append(None)
    diagnostics = {
        "stability_segments": stability_segments(results, errors),
        "retried_initialization": retried,
        "suspected_cut_frame": cut,
        "position_metre": position.tolist(),
        "position_frames": start.frames,
        "distance_between_starts_metre": start.distance_between_starts,
        "motion_measure": "grass_lk",
        "origins": dict(sorted(Counter(pose.origin for pose in poses.values()).items())),
        "frames": [
            {
                "frame_index": index,
                "origin": pose.origin,
                "view": pose.view.tolist(),
                "supported": pose.quality.supported,
                "visible": pose.quality.visible,
                "ground_sigma_metre": pose.quality.ground_sigma,
            }
            for index, pose in sorted(poses.items())
        ],
    }
    return results, errors, diagnostics
