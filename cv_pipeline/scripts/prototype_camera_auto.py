"""Research prototype (TA-221): fixed camera without clicks. Not used by the pipeline.

Joins the automatic landmarks of TA-65 to the physical camera of TA-218: one position and
one lens per clip, plus pan, tilt, roll and focal length per frame.

- ``extract`` decodes the video once and stores, per frame, the white-line evidence and
  the motion of the grass. No neural network.
- ``solve`` reads that evidence and the landmarks already detected, and writes a
  calibration in the format of ``camera_motion``. Without ``--landmarks`` it uses only the
  white lines: no neural network at all. A frame that fails a check has no
  matrix: nothing is copied, interpolated or smoothed.
- ``ablate`` repeats the start of isolated frames without anything from midfield.
- ``compare`` repeats only the time check of a finished ``solve`` with two measures of the
  motion: the tracked grass points (Lucas-Kanade) and the ORB matches saved by
  ``prototype_camera_motion_3d.py extract``. The poses do not change.

Coverage and gaps depend on that measure. ``solve`` uses the grass points both to start a
frame and to check it, so its time check is not independent evidence.

No command reads a click. Clicks only enter ``validate_calibration.py evaluate``, later.
The landmark ids below were identified by us from their position in the image. No code or
table of PnLCalib (GPL) was copied.
"""

from __future__ import annotations

import argparse
import gzip
import json
import math
import sys
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, replace
from itertools import pairwise
from pathlib import Path

import cv2
import numpy as np

SCRIPTS_DIR = Path(__file__).resolve().parent
for folder in (SCRIPTS_DIR, SCRIPTS_DIR.parent / "src"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

from prototype_camera_3d import Camera, rotation_angles, rotation_matrix  # noqa: E402

from camera_motion import (  # noqa: E402
    FrameCalibration,
    Lens,
    MotionEstimator,
    reject_temporal_inconsistency,
)
from config import CameraMotionConfig  # noqa: E402
from field_model import (  # noqa: E402
    CENTER_CIRCLE_RADIUS,
    CENTER_X,
    CENTER_Y,
    FIELD_LENGTH,
    FIELD_POLYLINES,
)
from keyframes import sha256_file  # noqa: E402
from video_io import FrameMask, PixelRect, open_frames  # noqa: E402

# Detector id -> pitch metres, only for ids recognisable by where they fall in the image.
LANDMARKS = {
    2: (52.5, 0.0),
    29: (52.5, 68.0),
    32: (52.5, 24.85),
    35: (52.5, 43.15),
    50: (43.35, 34.0),
    51: (52.5, 34.0),
    52: (61.65, 34.0),
}
# Ids that fall on the centre circle. Their angle is not known, so only the circle is used.
CIRCLE_IDS = (38, 39, 42, 43, 48, 49, 53, 54)
MIN_CONFIDENCE = 0.35

VIEW_SCALE = np.array([0.02, 0.02, 0.01, 0.03])  # pan, tilt, roll (rad), log(focal)
ROLL_SIGMA = math.radians(1.0)
FOCAL_RANGE = (600.0, 12000.0)
MIDFIELD_METRES = 12.0  # half-width removed by ``ablate``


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


def extract(video: Path, work: Path, mask: FrameMask, threads: int = 2) -> None:
    """One pass over the video, one process. Writes one compressed file per 100 frames."""
    cv2.setNumThreads(threads)
    work.mkdir(parents=True, exist_ok=True)
    for old in work.glob("evidence_*.npz"):
        old.unlink()
    arrays, previous, size, index = {}, None, None, 0

    def save() -> None:
        np.savez(work / f"evidence_{index:06d}.npz", **arrays)
        arrays.clear()

    with open_frames(video) as stream:
        for index, image in stream:
            size = (image.shape[1], image.shape[0])
            png = cv2.imencode(".png", white_lines(image, mask), [cv2.IMWRITE_PNG_COMPRESSION, 1])
            arrays[f"lines_{index}"] = png[1]
            current = grass_view(image, mask)
            if previous is not None:
                old, new = grass_tracks(previous, current)
                arrays[f"old_{index}"], arrays[f"new_{index}"] = old, new
            previous = current
            if index % 100 == 0:
                save()
                print(f"frame {index}", flush=True)
    if arrays:
        save()
    summary = {"frames": index, "size": size, "video_sha256": sha256_file(video)}
    (work / "clip.json").write_text(json.dumps(summary), encoding="utf-8")


@dataclass(frozen=True)
class Evidence:
    """What one frame shows. Pixels are those of the video, lens distortion included."""

    index: int
    lines: np.ndarray  # uint8 image of ``white_lines``
    tracks: tuple[np.ndarray, np.ndarray]  # previous frame, this frame
    landmarks: tuple[np.ndarray, np.ndarray]  # pixels, metres
    circle: np.ndarray  # pixels on the centre circle
    hidden: np.ndarray | None = None  # part of the image that must not be used


def _finite(value: object, low: float, high: float) -> bool:
    ok = isinstance(value, int | float) and not isinstance(value, bool)
    return ok and math.isfinite(value) and low <= value <= high


def parse_landmarks(points: object, size: tuple[int, int]):
    """Known landmarks and circle points of one detection record (untrusted input)."""
    if not isinstance(points, dict):
        raise ValueError("Landmarks must be an object of id: [x, y, confidence]")
    pixels, metres, circle = [], [], []
    for key, value in points.items():
        if not (isinstance(value, list) and len(value) == 3 and str(key).isdigit()):
            raise ValueError("Invalid landmark")
        x, y, confidence = value
        if not (_finite(x, 0, size[0]) and _finite(y, 0, size[1]) and _finite(confidence, 0, 1)):
            raise ValueError("Landmark outside the image or without a valid confidence")
        if confidence < MIN_CONFIDENCE:
            continue
        if int(key) in LANDMARKS:
            pixels.append((x, y))
            metres.append(LANDMARKS[int(key)])
        elif int(key) in CIRCLE_IDS:
            circle.append((x, y))
    pair = np.array(pixels, float).reshape(-1, 2), np.array(metres, float).reshape(-1, 2)
    return pair, np.array(circle, float).reshape(-1, 2)


def load_landmarks(path: Path, frames: int, size: tuple[int, int]) -> dict:
    """JSON Lines (optionally gzip) with one record per frame, starting at frame 1."""
    opener = gzip.open if path.suffix == ".gz" else open
    found = {}
    with opener(path, "rt", encoding="utf-8") as stream:
        for line in stream:
            record = json.loads(line)
            index = record.get("frame_index") if isinstance(record, dict) else None
            if type(index) is not int or index != len(found) + 1 or index > frames:
                raise ValueError("Landmark records must be the consecutive frames of the clip")
            found[index] = parse_landmarks(record.get("pnl_points"), size)
    if len(found) != frames:
        raise ValueError(f"Landmarks for {len(found)} frames, clip has {frames}")
    return found


def load_clip(work: Path) -> dict:
    clip = json.loads((work / "clip.json").read_text(encoding="utf-8"))
    clip["size"] = tuple(clip["size"])
    return clip


def read_evidence(work: Path, landmarks: dict, wanted: set[int] | None = None):
    """Frames in order. ``np.load`` runs without pickles."""
    none = np.empty((0, 2), np.float32)
    for path in sorted(work.glob("evidence_*.npz")):
        last = int(path.stem.split("_")[1])
        if wanted is not None and not any(last - 100 < i <= last for i in wanted):
            continue
        with np.load(path, allow_pickle=False) as data:
            names = sorted(int(n.split("_")[1]) for n in data.files if n.startswith("lines_"))
            for index in names:
                if wanted is not None and index not in wanted:
                    continue
                lines = cv2.imdecode(data[f"lines_{index}"], cv2.IMREAD_GRAYSCALE)
                tracks = (none, none)
                if f"old_{index}" in data.files:
                    tracks = (data[f"old_{index}"], data[f"new_{index}"])
                yield Evidence(index, lines, tracks, *landmarks[index])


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

    @staticmethod
    def join(parts: Sequence[Rows]) -> Rows:
        fields = ("metres", "pixels", "normals", "sigma")
        return Rows(*(np.concatenate([getattr(p, f) for p in parts]) for f in fields))


def camera_of(position: np.ndarray, view: np.ndarray, lens: Lens) -> Camera:
    centre = (lens.width / 2, lens.height / 2)
    return Camera(float(np.exp(view[3])), rotation_matrix(*view[:3]), position, centre)


def view_of(camera: Camera) -> np.ndarray:
    return np.r_[rotation_angles(camera.rotation), np.log(camera.focal)]


def project_metres(camera: Camera, metres: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Undistorted pixels and depth sign of ground points."""
    image = np.c_[metres, np.ones(len(metres))] @ camera.matrix[:, [0, 1, 3]].T
    depth = image[:, 2:]
    return image[:, :2] / np.where(np.abs(depth) < 1e-6, 1e-6, depth), depth[:, 0]


def _normals(camera: Camera, metres: np.ndarray, tangents: np.ndarray) -> np.ndarray:
    ahead = project_metres(camera, metres + 0.1 * tangents)[0] - project_metres(camera, metres)[0]
    ahead /= np.maximum(np.linalg.norm(ahead, axis=1, keepdims=True), 1e-9)
    return np.c_[-ahead[:, 1], ahead[:, 0]]


def landmark_rows(evidence: Evidence, camera: Camera, lens: Lens, sigma: float = 4.0) -> Rows:
    pixels, metres = evidence.landmarks
    both = np.repeat(lens.undistort(pixels), 2, axis=0)
    axes = np.tile(np.eye(2), (len(pixels), 1))
    parts = [Rows(np.repeat(metres, 2, axis=0), both, axes, np.full(len(both), sigma))]
    if len(evidence.circle):
        seen = lens.undistort(evidence.circle)
        offset = camera.to_ground(seen) - (CENTER_X, CENTER_Y)
        offset /= np.maximum(np.linalg.norm(offset, axis=1, keepdims=True), 1e-9)
        on_circle = (CENTER_X, CENTER_Y) + CENTER_CIRCLE_RADIUS * offset
        normals = _normals(camera, on_circle, np.c_[-offset[:, 1], offset[:, 0]])
        parts.append(Rows(on_circle, seen, normals, np.full(len(seen), sigma)))
    return Rows.join(parts)


def visible_samples(camera: Camera, lens: Lens, hidden: np.ndarray | None = None):
    """Template indices inside the image and their pixels in the video."""
    ideal, depth = project_metres(camera, TEMPLATE.points)
    size = np.array([lens.width, lens.height])
    near = np.flatnonzero((depth > 0) & (np.abs(ideal - size / 2) < 0.75 * size).all(axis=1))
    pixels = lens.distort(ideal[near])
    inside = ((pixels > 12) & (pixels < size - 12)).all(axis=1)
    if hidden is not None:
        columns, rows = np.where(inside[:, None], pixels, 0).astype(int).T
        inside &= ~hidden[rows, columns]
    return near[inside], pixels[inside]


def find_lines(evidence: Evidence, camera: Camera, lens: Lens, window: int):
    """Nearest white line across each visible sample: (visible, found indices, pixels)."""
    index, pixels = visible_samples(camera, lens, evidence.hidden)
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
    inside = (depth > 0) & ((metres >= 0) & (metres <= (FIELD_LENGTH, 68.0))).all(axis=1)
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
    """Pull a rough pose onto the white lines. The landmarks stay in with a small weight."""
    for window in windows:
        camera = camera_of(position, view, lens)
        rows = Rows.join(
            [line_rows(evidence, camera, lens, window), landmark_rows(evidence, camera, lens, 8.0)]
        )
        if len(rows.sigma) < 30:
            break
        view = fit_view(rows, position, view, lens)
    return view, measure_quality(evidence, position, view, lens)


# Ways to start a frame


def view_from_landmarks(evidence: Evidence, position, lens: Lens) -> np.ndarray | None:
    """Pose from the detected points alone. Needs points that are not on one line."""
    pixels, metres = evidence.landmarks
    if len(pixels) < 2 or 2 * len(pixels) + len(evidence.circle) < 8:
        return None
    if len(evidence.circle) < 2 and np.ptp(metres[:, 0]) == 0:
        return None
    seen = lens.undistort(pixels)
    aim = metres.mean(axis=0) - position[:2]
    spread = np.linalg.norm(metres - metres.mean(axis=0), axis=1).max()
    if spread == 0:
        return None
    distance = math.hypot(*aim, position[2])
    size = np.linalg.norm(seen - seen.mean(axis=0), axis=1).max()
    start = np.array(
        [math.atan2(aim[0], -aim[1]), math.atan2(position[2], math.hypot(*aim)), 0.0, 0.0]
    )
    best, best_cost = None, math.inf
    for factor in (0.8, 1.6):
        focal = float(np.clip(size / spread * distance * factor, 700, 11000))
        view = np.r_[start[:3], math.log(focal)]
        offset = (seen.mean(axis=0) - (lens.width / 2, lens.height / 2)) / focal
        view[0] -= offset[0] / max(math.cos(view[1]), 0.2)
        view[1] -= offset[1]
        for _ in range(4):  # the nearest circle point changes with the pose
            rows = landmark_rows(evidence, camera_of(position, view, lens), lens)
            view = fit_view(rows, position, view, lens)
        rows = landmark_rows(evidence, camera_of(position, view, lens), lens)
        cost = _robust_cost(_errors(camera_of(position, view, lens), rows), view)
        if cost < best_cost:
            best, best_cost = view, cost
    return best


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
    usable = np.ones(near.shape, bool)
    if evidence.hidden is not None:
        usable = ~evidence.hidden[::shrink, ::shrink][: near.shape[0], : near.shape[1]]
    background = float(near[usable].mean())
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
        inside &= usable[row, column]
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
    """Best accepted pose of ``search_view``, or ``None`` when two different ones compete.

    The 60% minimum support is a limit of this prototype. It was added in ``a76bb60``, after
    the first evaluation with clicks.
    """
    found = []
    for start in search_view(evidence, position, lens):
        view, quality = refine(evidence, position, start, lens, (40, 20, 10, 6))
        # Stricter than usual: no other clue supports this pose.
        if quality.accepted and quality.supported >= 0.6 * quality.visible:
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


def fit_position(
    build, views: dict[int, np.ndarray], position, lens: Lens, iterations: int = 25
) -> tuple[np.ndarray, Lens, dict[int, np.ndarray], float]:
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
    return shared[:3], replace(lens, k1=float(shared[3])), views, cost


def raw_landmark_rows(evidence: Evidence, camera: Camera, lens: Lens, sigma: float) -> Rows:
    rows = landmark_rows(evidence, camera, lens, sigma)
    pixels = np.repeat(evidence.landmarks[0], 2, axis=0)
    return replace(rows, pixels=np.concatenate([pixels, evidence.circle]))


def raw_line_rows(evidence: Evidence, camera: Camera, lens: Lens, window: int) -> Rows:
    _, found, pixels = find_lines(evidence, camera, lens, window)
    metres = TEMPLATE.points[found]
    normals = _normals(camera, metres, TEMPLATE.tangents[found])
    # Neighbour samples share noise, so the lines of a frame count as one sample in five.
    return Rows(metres[::5], pixels[::5], normals[::5], np.full(len(found[::5]), 2.0))


LINE_STARTS = ((52.5, 120.0, 35.0), (52.5, 150.0, 60.0))
STARTS = ((52.5, 95.0, 20.0), (52.5, 125.0, 35.0), (52.5, 160.0, 55.0))


def estimate_position(frames: Sequence[Evidence], size: tuple[int, int]) -> dict:
    """Position and lens from frames spread over the clip. Assumes a camera beyond y = 68."""
    by_index = {e.index: e for e in frames}
    attempts = []
    for start in STARTS:
        position, lens, views = np.array(start), Lens(*size, 0.0), {}
        for e in frames:
            view = view_from_landmarks(e, position, lens)
            if view is not None and len(e.landmarks[0]) >= 4 and len(e.circle) >= 3:
                views[e.index] = view
        if len(views) < 10:
            raise ValueError(
                f"Only {len(views)} frames have enough landmarks to estimate the position. "
                "Reuse a known one with --camera."
            )

        def build(k, camera, lens_):
            return raw_landmark_rows(by_index[k], camera, lens_, 4.0)

        attempts.append((*fit_position(build, views, position, lens, 40), len(views)))
    position, lens, views, _, used = min(attempts, key=lambda a: a[3])
    history = [{"stage": "landmarks", "position": position.tolist(), "k1": lens.k1}]
    spread = [float(np.linalg.norm(a[0] - position)) for a in attempts]
    # The landmarks are biased by some pixels: the white lines give the final position.
    for window in (20, 10, 6, 6):
        kept = {}
        for e in frames:
            view = views.get(e.index)
            if view is None:
                view = view_from_landmarks(e, position, lens)
            if view is None:
                continue
            view, quality = refine(e, position, view, lens)
            if quality.accepted:
                kept[e.index] = view
        if len(kept) < 10:
            raise ValueError("Fewer than 10 frames agree with the white lines")

        def build(k, camera, lens_, window=window):
            return raw_line_rows(by_index[k], camera, lens_, window)

        position, lens, views, _ = fit_position(build, kept, position, lens, 10)
        history.append(
            {
                "stage": f"lines {window} px",
                "position": position.tolist(),
                "k1": lens.k1,
                "frames": len(kept),
            }
        )
    return {
        "position": position.tolist(),
        "k1": lens.k1,
        "frames_with_landmarks": used,
        "frames_with_lines": sorted(views),
        "distance_between_starts_m": spread,
        "history": history,
    }


def estimate_position_from_lines(frames: Sequence[Evidence], size: tuple[int, int]) -> dict:
    """Same as ``estimate_position`` without any detected landmark, only white lines.

    Each start is a guess of where a main camera stands. Directions are searched from it,
    then position, lens and directions move together. Starts that end in different places
    are reported by ``distance_between_starts_m``.
    """
    by_index = {e.index: e for e in frames}
    attempts = []
    for start in LINE_STARTS:
        position, lens, views, history = np.array(start), Lens(*size, 0.0), {}, []
        for e in frames:
            candidates = [
                refine(e, position, view, lens, (40, 20, 10))
                for view in search_view(e, position, lens, 12)
            ]
            if candidates:
                views[e.index] = max(candidates, key=lambda c: c[1].score)[0]
        for window in (40, 20, 20, 10, 6, 6):
            if len(views) < 4:
                break

            def build(k, camera, lens_, window=window):
                return raw_line_rows(by_index[k], camera, lens_, window)

            position, lens, views, _ = fit_position(build, views, position, lens, 10)
            history.append(
                {"stage": f"lines {window} px", "position": position.tolist(), "k1": lens.k1}
            )
            if window <= 20:  # a wrong direction must not pull the others
                views = {
                    k: v
                    for k, v in views.items()
                    if (q := measure_quality(by_index[k], position, v, lens)).accepted
                    and q.supported >= 0.6 * q.visible
                }
        score = sum(measure_quality(by_index[k], position, v, lens).score for k, v in views.items())
        if len(views) >= 4:
            attempts.append((score, position, lens, sorted(views), history))
    if not attempts:
        raise ValueError("The white lines do not agree with any camera position")
    _, position, lens, used, history = max(attempts, key=lambda a: a[0])
    return {
        "position": position.tolist(),
        "k1": lens.k1,
        "frames_with_landmarks": 0,
        "frames_with_lines": used,
        "distance_between_starts_m": [float(np.linalg.norm(a[1] - position)) for a in attempts],
        "history": history,
    }


# The whole clip


def solve_frames(
    stream: Iterator[Evidence], position, lens: Lens, search: bool = True
) -> tuple[dict, dict, dict, dict]:
    """Pose, quality, origin and motion per frame. The white lines are checked frame by frame.

    ``e.tracks`` (Lucas-Kanade on the grass) is used twice: ``follow`` starts the pose from
    it, and the motion returned here is what ``check_time`` compares the poses with. An error
    of the tracks can therefore affect both. Only the fit to the lines stands between them.
    """
    views, qualities, origins, motions = {}, {}, {}, {}
    for e in stream:
        motions[e.index] = ground_motion(e.tracks, lens)
        starts = {"landmarks": view_from_landmarks(e, position, lens)}
        if e.index - 1 in views:
            starts["motion"] = follow(views[e.index - 1], e.tracks, position, lens)
        found = []
        for origin, start in starts.items():
            if start is not None:
                view, quality = refine(e, position, start, lens)
                if quality.accepted:
                    found.append((quality.score, origin, view, quality))
        # Following the motion alone could keep a wrong pose alive: ask for more support.
        # This use of the search came with the lines-only variant (``b57962d``).
        weak = starts["landmarks"] is None and not any(
            q.supported >= 0.6 * q.visible for *_, q in found
        )
        if (weak or not found) and search and (relocated := relocate(e, position, lens)):
            found.append((relocated[1].score, "search", *relocated))
        if found:
            _, origins[e.index], views[e.index], qualities[e.index] = max(
                found, key=lambda item: item[0]
            )
    return views, qualities, origins, motions


def make_estimator(size: tuple[int, int], mask: FrameMask, lens: Lens) -> MotionEstimator:
    """The pipeline estimator with its default limits; only the lens is ours."""
    estimator = MotionEstimator(size, mask, CameraMotionConfig(lens_k1=lens.k1))
    estimator.lens = lens
    return estimator


def check_time(estimator, views, position, lens, motions: dict, frames: int):
    """The ``camera_motion`` check and limit. Without a measured neighbour a frame is refused.

    The rule is the one of the pipeline, but ``solve`` gives it another measure of the motion:
    the same grass tracks that started the frames, not ORB. See ``compare``.
    """
    results = []
    for i in range(1, frames + 1):
        matrix = None
        if i in views:
            matrix = camera_of(position, views[i], lens).ground_homography()
        reason = None if i in views else "linhas do campo insuficientes"
        results.append(FrameCalibration(i, matrix, (), None, None, reason))
    ordered = [motions.get(i) for i in range(1, frames + 1)]
    return reject_temporal_inconsistency(estimator, results, ordered)


def gaps(results: Sequence[FrameCalibration]) -> list[list[int]]:
    found: list[list[int]] = []
    for r in results:
        if r.matrix is None:
            if found and found[-1][1] == r.frame_index - 1:
                found[-1][1] = r.frame_index
            else:
                found.append([r.frame_index, r.frame_index])
    return found


def summarise(results, errors, fps: float) -> dict:
    steps = np.array([e for e in errors if e is not None])
    missing = gaps(results)
    longest = max((b - a + 1 for a, b in missing), default=0)
    accepted = sum(r.matrix is not None for r in results)
    return {
        "frames": len(results),
        "accepted": accepted,
        "coverage": round(accepted / len(results), 4),
        "longest_gap_frames": longest,
        "longest_gap_seconds": round(longest / fps, 3),
        "gaps": missing,
        "measured_steps": len(steps),
        "step_median_m": round(float(np.median(steps)), 4) if len(steps) else None,
        "step_max_m": round(float(steps.max()), 3) if len(steps) else None,
        "steps_above_limit": int((steps > CameraMotionConfig().max_continuity_metres).sum()),
    }


def parse_camera(data: object, size: tuple[int, int]) -> tuple[np.ndarray, Lens]:
    """Position and lens saved by a previous ``solve`` (untrusted input)."""
    position = data.get("position") if isinstance(data, dict) else None
    if not (isinstance(position, list) and len(position) == 3):
        raise ValueError("The camera needs a position with three numbers")
    if not all(_finite(v, -500, 500) for v in position) or position[2] <= 0:
        raise ValueError("Invalid camera position")
    if not _finite(data.get("k1"), -0.15, 0.15):
        raise ValueError("Invalid lens")
    if "size" in data and list(data["size"]) != list(size):
        raise ValueError("The camera belongs to another image size")
    return np.array(position, float), Lens(*size, float(data["k1"]))


def write_calibration(path: Path, clip: dict, position, lens: Lens, frames: list[dict]) -> None:
    payload = {
        "schema_version": 1,
        "video_sha256": clip["video_sha256"],
        "participant": "prototype_camera_auto",
        "lens": {"width": lens.width, "height": lens.height, "k1": lens.k1},
        "camera_position_metre": np.asarray(position).tolist(),
        "frames": frames,
    }
    path.write_text(json.dumps(payload), encoding="utf-8")


def solve(args, clip: dict, landmarks: dict, mask: FrameMask) -> dict:
    size, frames = clip["size"], clip["frames"]
    if args.camera:
        camera = json.loads(args.camera.read_text(encoding="utf-8"))
    else:
        count, estimate = args.sample, estimate_position
        if not args.landmarks:
            count, estimate = 12, estimate_position_from_lines
        wanted = set(np.linspace(1, frames, count).astype(int).tolist())
        camera = estimate(list(read_evidence(args.work, landmarks, wanted)), size)
        camera["size"] = list(size)
    position, lens = parse_camera(camera, size)
    views, qualities, origins, motions = solve_frames(
        read_evidence(args.work, landmarks), position, lens
    )
    estimator = make_estimator(size, mask, lens)
    results, errors = check_time(estimator, views, position, lens, motions, frames)
    args.output.mkdir(parents=True, exist_ok=True)
    records = []
    for r, step in zip(results, errors, strict=True):
        i = r.frame_index
        record = {
            "frame_index": i,
            "matrix_undistorted_pixel_to_metre": None if r.matrix is None else r.matrix.tolist(),
            "reason": r.reason,
            "step_metres": step,
        }
        if i in views:
            quality = qualities[i]
            record |= {
                "origin": origins[i],
                "view": views[i].tolist(),
                "supported": quality.supported,
                "visible": quality.visible,
                "ground_sigma": quality.ground_sigma,
            }
        records.append(record)
    write_calibration(args.output / "camera_calibration.json", clip, position, lens, records)
    (args.output / "camera.json").write_text(json.dumps(camera), encoding="utf-8")
    counts = {name: list(origins.values()).count(name) for name in sorted(set(origins.values()))}
    return {
        "position": position.tolist(),
        "k1": lens.k1,
        "found_before_time_check": len(views),
        "origins": counts,
        "time_check": summarise(results, errors, args.fps),
        "refused": {str(r.frame_index): r.reason for r in results if r.matrix is None},
    }


def without_midfield(evidence: Evidence, camera: Camera, lens: Lens) -> Evidence:
    """The same frame with nothing painted within ``MIDFIELD_METRES`` of the halfway line."""
    height, width = evidence.lines.shape
    columns, rows = np.meshgrid(np.arange(0, width, 8), np.arange(0, height, 8))
    metres = camera.to_ground(lens.undistort(np.c_[columns.ravel(), rows.ravel()]))
    hidden = np.abs(metres[:, 0] - CENTER_X) <= MIDFIELD_METRES
    small = hidden.reshape(columns.shape).astype(np.uint8)
    full = cv2.resize(small, (width, height), interpolation=cv2.INTER_NEAREST) > 0
    none = np.empty((0, 2))
    lines = np.where(full, 0, evidence.lines).astype(np.uint8)
    return Evidence(evidence.index, lines, evidence.tracks, (none, none), none, full)


def ground_difference(first: Camera, second: Camera, lens: Lens) -> np.ndarray:
    """Distance in metres between two poses over the pitch seen by the first one."""
    x, y = np.meshgrid(np.linspace(20, lens.width - 20, 12), np.linspace(20, lens.height - 20, 9))
    pixels = lens.undistort(np.c_[x.ravel(), y.ravel()])
    metres = first.to_ground(pixels)
    inside = (project_metres(first, metres)[1] > 0) & (
        (metres >= 0) & (metres <= (FIELD_LENGTH, 68.0))
    ).all(axis=1)
    return np.linalg.norm(second.to_ground(pixels) - metres, axis=1)[inside]


def ablate(args, clip: dict, landmarks: dict) -> dict:
    """Start isolated frames with the known position and nothing from midfield."""
    path = args.output / "camera_calibration.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    camera = {"position": data["camera_position_metre"], "k1": data["lens"]["k1"]}
    position, lens = parse_camera(camera, clip["size"])
    known = {f["frame_index"]: np.array(f["view"]) for f in data["frames"] if "view" in f}
    wanted = {i for i in args.frames if i in known}
    records = {i: None for i in range(1, clip["frames"] + 1)}
    report = []
    for e in read_evidence(args.work, landmarks, wanted):
        full = camera_of(position, known[e.index], lens)
        found = relocate(without_midfield(e, full, lens), position, lens)
        row = {"frame_index": e.index, "found": found is not None}
        if found:
            ours = camera_of(position, found[0], lens)
            records[e.index] = ours.ground_homography().tolist()
            difference = ground_difference(full, ours, lens)
            row |= {
                "median_m": round(float(np.median(difference)), 3),
                "max_m": round(float(difference.max()), 3),
                "supported": found[1].supported,
            }
        report.append(row)
        print(json.dumps(row), flush=True)
    frames = [
        {"frame_index": i, "matrix_undistorted_pixel_to_metre": m} for i, m in records.items()
    ]
    write_calibration(args.output / "without_midfield.json", clip, position, lens, frames)
    return {"requested": sorted(args.frames), "frames": report}


def compare(args, clip: dict, landmarks: dict, mask: FrameMask) -> dict:
    """Time check of the same poses with the grass tracks and with the ORB matches."""
    from prototype_camera_motion_3d import lens_motion, load_matches

    data = json.loads((args.output / "camera_calibration.json").read_text(encoding="utf-8"))
    if data["video_sha256"] != clip["video_sha256"]:
        raise ValueError("The calibration belongs to another video")
    camera = {"position": data["camera_position_metre"], "k1": data["lens"]["k1"]}
    position, lens = parse_camera(camera, clip["size"])
    views = {f["frame_index"]: np.array(f["view"]) for f in data["frames"] if "view" in f}
    rows = load_matches(args.matches)
    if len(rows) != clip["frames"]:
        raise ValueError("The ORB matches do not cover the same frames")
    estimator = make_estimator(clip["size"], mask, lens)
    grid = estimator._grid.astype(float)
    measures = {
        "grass_tracks": {
            e.index: ground_motion(e.tracks, lens) for e in read_evidence(args.work, landmarks)
        },
        "orb": {row["index"]: lens_motion(row["motion"], lens, grid) for row in rows},
    }
    report = {"limit_m": estimator.config.max_continuity_metres}
    for name, motions in measures.items():
        results, errors = check_time(estimator, views, position, lens, motions, clip["frames"])
        report[name] = summarise(results, errors, args.fps)
    return report


def _rect(text: str) -> PixelRect:
    values = [int(v) for v in text.split(",")]
    if len(values) != 4:
        raise argparse.ArgumentTypeError("expected left,top,right,bottom")
    return PixelRect(*values)


def _frames(text: str) -> list[int]:
    return sorted({int(v) for v in text.split(",")})


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("extract", "solve", "ablate", "compare"):
        command = commands.add_parser(name)
        command.add_argument("--work", type=Path, required=True, help="evidence folder")
        if name != "ablate":
            command.add_argument("--roi", type=_rect, required=True, help="left,top,right,bottom")
            command.add_argument("--ignore", type=_rect, action="append", default=[])
        if name == "extract":
            command.add_argument("--video", type=Path, required=True)
            command.add_argument("--threads", type=int, default=2)
            continue
        command.add_argument("--landmarks", type=Path, help="JSON Lines file")
        command.add_argument("--output", type=Path, required=True, help="result folder")
        if name == "solve":
            command.add_argument("--camera", type=Path, help="reuse the position of this file")
            command.add_argument("--sample", type=int, default=40, help="frames for the position")
        if name == "compare":
            command.add_argument(
                "--matches", type=Path, required=True, help="ORB folder; pickles, only your own"
            )
        if name != "ablate":
            command.add_argument("--fps", type=float, required=True)
        else:
            command.add_argument("--frames", type=_frames, required=True)
    args = parser.parse_args(argv)
    if args.command == "extract":
        mask = FrameMask(roi=args.roi, ignored=tuple(args.ignore))
        extract(args.video, args.work, mask, args.threads)
        return 0
    cv2.setNumThreads(2)
    clip = load_clip(args.work)
    if args.landmarks:
        landmarks = load_landmarks(args.landmarks, clip["frames"], clip["size"])
    else:
        none = np.empty((0, 2))
        landmarks = {i: ((none, none), none) for i in range(1, clip["frames"] + 1)}
    if args.command == "ablate":
        report = ablate(args, clip, landmarks)
    else:
        run = solve if args.command == "solve" else compare
        report = run(args, clip, landmarks, FrameMask(roi=args.roi, ignored=tuple(args.ignore)))
    target = args.output / f"{args.command}_report.json"
    target.write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
