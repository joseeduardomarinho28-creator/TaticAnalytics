"""Research prototype (TA-218): full 3D camera from pitch clicks. Not used by the pipeline.

The current calibration is a homography, which only maps the grass plane. This script
fits a physical camera instead: one fixed position shared by the whole clip plus pan,
tilt, roll and focal length per frame. With it a pixel can be related to a height.

World axes: x and y are the pitch metres of ``field_model`` and ``h`` is the height
above the grass. ``(x, y, h)`` is left-handed, so the maths uses ``(x, y, -h)``.
The principal point is assumed to be the image centre and pixels to be square. Lens
distortion is the one-term model of ``camera_motion.Lens``.

Every input is read-only; the only file written is the one given to ``--json``.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path

import cv2
import numpy as np

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from calibration import load_calibration  # noqa: E402
from camera_motion import Lens  # noqa: E402

GRAVITY = 9.81
VIEW_PARAMETERS = 4  # pan, tilt, roll, log(focal)


@dataclass(frozen=True)
class View:
    """Clicked landmarks of one frame."""

    frame_index: int
    pixels: np.ndarray  # (n, 2)
    metres: np.ndarray  # (n, 3): x, y, height


@dataclass(frozen=True)
class Camera:
    focal: float
    rotation: np.ndarray  # world (x, y, -h) to camera (right, down, forward)
    position: np.ndarray  # x, y, height in metres
    centre: tuple[float, float]

    @property
    def matrix(self) -> np.ndarray:
        """3x4 projection of homogeneous ``(x, y, h, 1)``."""
        k = np.array([[self.focal, 0, self.centre[0]], [0, self.focal, self.centre[1]], [0, 0, 1]])
        m = k @ self.rotation @ np.diag([1.0, 1.0, -1.0])
        return np.c_[m, -m @ self.position]

    def project(self, points: np.ndarray) -> np.ndarray:
        points = np.asarray(points, dtype=np.float64).reshape(-1, 3)
        image = np.c_[points, np.ones(len(points))] @ self.matrix.T
        return image[:, :2] / image[:, 2:]

    def ground_homography(self) -> np.ndarray:
        """Pixel to metre on the grass, the same convention as the pipeline."""
        inverse = np.linalg.inv(self.matrix[:, [0, 1, 3]])
        return inverse / inverse[2, 2]

    def to_ground(self, pixels: np.ndarray) -> np.ndarray:
        pixels = np.asarray(pixels, dtype=np.float64).reshape(-1, 2)
        ground = np.c_[pixels, np.ones(len(pixels))] @ self.ground_homography().T
        return ground[:, :2] / ground[:, 2:]

    def height_above(self, foot: Sequence[float], top: Sequence[float]) -> float:
        """Height of ``top`` when it is exactly above the ground contact ``foot``."""
        x, y = self.to_ground(foot)[0]
        p = self.matrix
        base, up = p @ np.array([x, y, 0.0, 1.0]), p[:, 2]
        # top x (base + h * up) = 0, solved by least squares over both image axes.
        a = np.array([up[0] - top[0] * up[2], up[1] - top[1] * up[2]])
        b = np.array([top[0] * base[2] - base[0], top[1] * base[2] - base[1]])
        return float(a @ b / (a @ a))


def rotation_matrix(pan: float, tilt: float, roll: float) -> np.ndarray:
    """Pan 0 looks along -y (from the near touchline); positive tilt looks down."""
    cp, sp, ct, st = np.cos(pan), np.sin(pan), np.cos(tilt), np.sin(tilt)
    cr, sr = np.cos(roll), np.sin(roll)
    level = np.array([[cp, sp, 0.0], [0.0, 0.0, 1.0], [sp, -cp, 0.0]])
    tilting = np.array([[1.0, 0.0, 0.0], [0.0, ct, -st], [0.0, st, ct]])
    rolling = np.array([[cr, -sr, 0.0], [sr, cr, 0.0], [0.0, 0.0, 1.0]])
    return rolling @ tilting @ level


def rotation_angles(rotation: np.ndarray) -> np.ndarray:
    """Inverse of ``rotation_matrix`` for a camera that is not looking straight down."""
    tilt = np.arcsin(np.clip(rotation[2, 2], -1, 1))
    pan = np.arctan2(rotation[2, 0], -rotation[2, 1])
    roll = np.arctan2(-rotation[0, 2], rotation[1, 2])
    return np.array([pan, tilt, roll])


def camera_from_homography(
    pixel_to_metre: np.ndarray, centre: tuple[float, float]
) -> tuple[Camera, tuple[float, float]]:
    """Closed-form camera of a ground homography, with its two focal estimates.

    A plane gives two equations for one unknown focal length. When both estimates
    agree the homography is compatible with a real camera of this simple model.
    """
    shift = np.array([[1, 0, -centre[0]], [0, 1, -centre[1]], [0, 0, 1.0]])
    h = shift @ np.linalg.inv(pixel_to_metre)
    a, b = h[:, 0], h[:, 1]
    with np.errstate(divide="ignore", invalid="ignore"):
        first = -(a[0] * b[0] + a[1] * b[1]) / (a[2] * b[2])
        second = -(a[0] ** 2 + a[1] ** 2 - b[0] ** 2 - b[1] ** 2) / (a[2] ** 2 - b[2] ** 2)
    squares = np.array([first, second])
    # Weighted by the denominators: the ill-conditioned equation counts less.
    weights = np.array([a[2] * b[2], a[2] ** 2 - b[2] ** 2])
    valid = np.isfinite(squares) & (squares > 0)
    if not valid.any():
        raise ValueError("Homography has no real focal length with this principal point")
    square = float((squares * weights**2)[valid].sum() / (weights**2)[valid].sum())
    focal = float(np.sqrt(square))
    m = np.diag([1 / focal, 1 / focal, 1]) @ h
    m /= np.sqrt(np.linalg.norm(m[:, 0]) * np.linalg.norm(m[:, 1]))
    candidates = []
    for sign in (1, -1):
        r1, r2, t = (sign * m).T
        u, _, vt = np.linalg.svd(np.c_[r1, r2, np.cross(r1, r2)])
        rotation = u @ np.diag([1, 1, np.linalg.det(u @ vt)]) @ vt
        position = -rotation.T @ t
        candidates.append(Camera(focal, rotation, position * [1, 1, -1], centre))
    camera = max(candidates, key=lambda c: c.position[2])  # above the grass
    estimates = np.sqrt(np.where(squares > 0, squares, np.nan))
    return camera, (float(estimates[0]), float(estimates[1]))


def least_squares(
    residual: Callable[[np.ndarray], np.ndarray],
    start: np.ndarray,
    scale: np.ndarray,
    iterations: int = 100,
    owners: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """Small Levenberg-Marquardt. Return the solution and ``inv(J'J)`` in real units.

    ``owners`` speeds up several frames: after the leading shared parameters come blocks
    of ``VIEW_PARAMETERS``, and ``owners[i]`` is the block that residual ``i`` depends on.
    Blocks are then differentiated together.
    """
    n, step = len(start), 1e-6
    x = np.zeros(n)
    blocks = 0 if owners is None else int(owners.max()) + 1
    shared = n - blocks * VIEW_PARAMETERS

    def f(value: np.ndarray) -> np.ndarray:
        return residual(start + value * scale)

    def slope(value: np.ndarray, direction: np.ndarray) -> np.ndarray:
        return (f(value + direction * step) - f(value - direction * step)) / (2 * step)

    def jacobian(value: np.ndarray) -> np.ndarray:
        columns = [slope(value, row) for row in np.eye(n)[:shared]]
        j = np.zeros((len(columns[0]) if columns else len(owners), n))
        if columns:
            j[:, :shared] = np.column_stack(columns)
        for k in range(VIEW_PARAMETERS if blocks else 0):
            direction = np.zeros(n)
            direction[shared + k :: VIEW_PARAMETERS] = 1
            j[np.arange(len(j)), shared + owners * VIEW_PARAMETERS + k] = slope(value, direction)
        return j

    current, damping, gain = f(x), 1e-3, 0.0
    for _ in range(iterations):
        j = jacobian(x)
        normal, gradient = j.T @ j, j.T @ current
        improved = False
        while damping < 1e12:
            delta = np.linalg.solve(normal + damping * np.diag(np.diag(normal) + 1e-12), -gradient)
            candidate = f(x + delta)
            if np.isfinite(candidate).all() and candidate @ candidate < current @ current:
                gain = 1 - (candidate @ candidate) / (current @ current)
                x, current, damping, improved = x + delta, candidate, damping / 5, True
                break
            damping *= 4
        if not improved or gain < 1e-10:
            break
    j = jacobian(x)
    return start + x * scale, np.linalg.pinv(j.T @ j) * np.outer(scale, scale)


@dataclass(frozen=True)
class Bundle:
    """Cameras that share one position."""

    cameras: dict[int, Camera]
    residuals: dict[int, np.ndarray]  # frame: (n, 2) pixels
    sigma_px: float
    position_std: np.ndarray


def _camera(position: np.ndarray, view: np.ndarray, centre: tuple[float, float]) -> Camera:
    return Camera(float(np.exp(view[3])), rotation_matrix(*view[:3]), position, centre)


def initial_camera(view: View, centre: tuple[float, float]) -> Camera:
    ground = view.metres[:, 2] == 0
    matrix, _ = cv2.findHomography(view.pixels[ground], view.metres[ground, :2], 0)
    if matrix is None:
        raise ValueError(f"Frame {view.frame_index} has no ground homography")
    return camera_from_homography(matrix, centre)[0]


def fit_shared_position(views: Sequence[View], centre: tuple[float, float]) -> Bundle:
    """Fit pan, tilt, roll and focal of each view with one position for all of them."""
    starts = [initial_camera(v, centre) for v in views]
    position = np.median([c.position for c in starts], axis=0)
    blocks = [np.r_[rotation_angles(c.rotation), np.log(c.focal)] for c in starts]
    start = np.r_[position, np.concatenate(blocks)]
    scale = np.r_[[10.0] * 3, [0.05, 0.05, 0.05, 0.1] * len(views)]

    def unpack(x: np.ndarray) -> list[Camera]:
        return [_camera(x[:3], v, centre) for v in x[3:].reshape(-1, VIEW_PARAMETERS)]

    def residual(x: np.ndarray) -> np.ndarray:
        pairs = zip(unpack(x), views, strict=True)
        return np.concatenate([(c.project(v.metres) - v.pixels).ravel() for c, v in pairs])

    owners = np.repeat(np.arange(len(views)), [2 * len(v.pixels) for v in views])
    solution, covariance = least_squares(residual, start, scale, owners=owners)
    cameras = {v.frame_index: c for v, c in zip(views, unpack(solution), strict=True)}
    errors = {v.frame_index: cameras[v.frame_index].project(v.metres) - v.pixels for v in views}
    final = residual(solution)
    sigma = float(np.sqrt(final @ final / max(1, len(final) - len(solution))))
    return Bundle(cameras, errors, sigma, sigma * np.sqrt(np.diag(covariance)[:3]))


def fit_view(view: View, position: np.ndarray, start: Camera) -> Camera:
    """Fit only pan, tilt, roll and focal, with the position already known."""
    x0 = np.r_[rotation_angles(start.rotation), np.log(start.focal)]

    def residual(x: np.ndarray) -> np.ndarray:
        return (_camera(position, x, start.centre).project(view.metres) - view.pixels).ravel()

    solution, _ = least_squares(residual, x0, np.array([0.05, 0.05, 0.05, 0.1]))
    return _camera(position, solution, start.centre)


def fit_ball_flight(
    cameras: Sequence[Camera], times: np.ndarray, pixels: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """Position and velocity ``(x, y, h, vx, vy, vh)`` of a drag-free flight.

    One frame only gives a ray. Several frames plus gravity, whose size in metres is
    known, fixes the depth. Returns the state and the pixel residuals ``(n, 2)``.
    """
    rows, values = [], []
    for camera, t, (u, v) in zip(cameras, times, pixels, strict=True):
        p = camera.matrix
        for coordinate, row in ((u, p[0]), (v, p[1])):
            line = row - coordinate * p[2]
            weight = 1 / np.linalg.norm(p[2, :3])
            rows.append(np.r_[line[:3], line[:3] * t] * weight)
            values.append((line[2] * GRAVITY * t**2 / 2 - line[3]) * weight)
    start, *_ = np.linalg.lstsq(np.array(rows), np.array(values), rcond=None)

    projections = np.stack([c.matrix for c in cameras])

    def residual(state: np.ndarray) -> np.ndarray:
        points = state[:3] + np.outer(times, state[3:])
        points[:, 2] -= GRAVITY * times**2 / 2
        image = np.einsum("nij,nj->ni", projections, np.c_[points, np.ones(len(points))])
        return (image[:, :2] / image[:, 2:] - pixels).ravel()

    state, _ = least_squares(residual, start, np.array([1.0] * 3 + [5.0] * 3))
    return state, residual(state).reshape(-1, 2)


def undistort_views(views: Sequence[View], lens: Lens) -> list[View]:
    return [replace(v, pixels=lens.undistort(v.pixels)) for v in views]


def fit_lens(
    views: Sequence[View], size: tuple[int, int], limit: float = 0.1
) -> tuple[Lens, Bundle]:
    """Radial term with the smallest shared-position residual, by golden-section search."""
    centre = (size[0] / 2, size[1] / 2)

    def bundle(k1: float) -> Bundle:
        return fit_shared_position(undistort_views(views, Lens(*size, k1)), centre)

    ratio = (np.sqrt(5) - 1) / 2
    low, high = -limit, limit
    a, b = high - ratio * (high - low), low + ratio * (high - low)
    fa, fb = bundle(a).sigma_px, bundle(b).sigma_px
    while high - low > 1e-3:
        if fa < fb:
            high, b, fb = b, a, fa
            a = high - ratio * (high - low)
            fa = bundle(a).sigma_px
        else:
            low, a, fa = a, b, fb
            b = low + ratio * (high - low)
            fb = bundle(b).sigma_px
    k1 = round((low + high) / 2, 4)
    return Lens(*size, k1), bundle(k1)


def load_views(calibration_dir: Path) -> tuple[list[View], tuple[int, int]]:
    """Clicks of the accepted keyframes of a calibration folder, and the image size."""
    manifest = json.loads((calibration_dir / "manifest.json").read_text(encoding="utf-8"))
    views = []
    for entry in manifest["keyframes"]:
        if entry["status"] != "feito":
            continue
        result = load_calibration(calibration_dir / entry["calibration"])
        metres = np.array([[*p.metre, 0.0] for p in result.points])
        views.append(View(entry["frame_index"], np.array([p.pixel for p in result.points]), metres))
    if not views:
        raise ValueError("No accepted keyframe in the manifest")
    return views, (manifest["video"]["width"], manifest["video"]["height"])


def _rms(errors: np.ndarray) -> float:
    return float(np.sqrt((errors**2).sum(axis=1).mean()))


def _bundle_summary(bundle: Bundle, k1: float) -> dict:
    position = next(iter(bundle.cameras.values())).position
    return {
        "k1": k1,
        "position_x_y_height": position.round(2).tolist(),
        "position_std": bundle.position_std.round(2).tolist(),
        "sigma_px": round(bundle.sigma_px, 2),
        "frames": {
            index: {
                "focal_px": round(c.focal, 1),
                "pan_tilt_roll_deg": np.degrees(rotation_angles(c.rotation)).round(2).tolist(),
                "rms_px": round(_rms(bundle.residuals[index]), 2),
            }
            for index, c in bundle.cameras.items()
        },
    }


def analyse_clicks(views: Sequence[View], size: tuple[int, int]) -> dict:
    """What the ground clicks alone say about the camera."""
    centre = (size[0] / 2, size[1] / 2)
    single = {}
    for view in views:
        bundle = fit_shared_position([view], centre)
        camera = bundle.cameras[view.frame_index]
        single[view.frame_index] = {
            "position_x_y_height": camera.position.round(2).tolist(),
            "position_std": bundle.position_std.round(2).tolist(),
            "focal_px": round(camera.focal, 1),
            "rms_px": round(_rms(bundle.residuals[view.frame_index]), 2),
        }
    plain = fit_shared_position(views, centre)
    lens, curved = fit_lens(views, size)
    held_out = []
    for i, view in enumerate(views):
        others = [v for j, v in enumerate(views) if j != i]
        row = {"frame_index": view.frame_index}
        for name, k1 in (("k1_zero", 0.0), ("k1_fitted", None)):
            other_lens, bundle = (
                (Lens(*size, 0.0), fit_shared_position(others, centre))
                if k1 == 0.0
                else fit_lens(others, size)
            )
            position = next(iter(bundle.cameras.values())).position
            target = undistort_views([view], other_lens)[0]
            camera = fit_view(target, position, initial_camera(target, centre))
            ground = camera.to_ground(target.pixels) - target.metres[:, :2]
            row[name] = {
                "k1": other_lens.k1,
                "position": position.round(2).tolist(),
                "rms_px": round(_rms(camera.project(target.metres) - target.pixels), 2),
                "median_metres": round(float(np.median(np.linalg.norm(ground, axis=1))), 3),
            }
        held_out.append(row)
    return {
        "single_frame": single,
        "shared_position": _bundle_summary(plain, 0.0),
        "shared_position_and_lens": _bundle_summary(curved, lens.k1),
        "held_out_keyframe": held_out,
    }


def _flight(state: np.ndarray, times: np.ndarray, drag: float) -> np.ndarray:
    """Integrate a flight; ``drag`` is k in ``a = -k |v| v`` (1/m)."""
    if drag == 0:
        points = state[:3] + np.outer(times, state[3:])
        points[:, 2] -= GRAVITY * times**2 / 2
        return points
    step, now, points = 5e-3, 0.0, []
    position, velocity = state[:3].copy(), state[3:].copy()
    for t in times:
        while now < t - 1e-9:
            dt = min(step, t - now)
            acceleration = -drag * np.linalg.norm(velocity) * velocity - [0, 0, GRAVITY]
            position += velocity * dt + acceleration * dt**2 / 2
            velocity += acceleration * dt
            now += dt
        points.append(position.copy())
    return np.array(points)


def ball_from_contacts(
    first_pixel: np.ndarray, last_pixel: np.ndarray, seconds: float, camera: Camera
) -> tuple[np.ndarray, np.ndarray, float]:
    """Kick and landing on the grass, plus the peak height from the time in the air.

    The peak ``g T^2 / 8`` needs no 3D camera at all, only both ground contacts in time.
    """
    start, end = camera.to_ground(np.array([first_pixel, last_pixel]))
    return start, end, GRAVITY * seconds**2 / 8


def simulate_ball(
    camera: Camera, fps: float, noise_px: float, drag: float, trials: int = 60, seed: int = 0
) -> list[dict]:
    """Synthetic error of the ball height, with this camera and no real ball data."""
    rng = np.random.default_rng(seed)
    rows = []
    for seconds in (0.3, 0.5, 1.0, 1.5, 2.0):
        times = np.arange(0, seconds + 1e-9, 1 / fps)
        height_errors, ground_errors, contact_errors = [], [], []
        for _ in range(trials):
            angle = rng.uniform(0, 2 * np.pi)
            speed = rng.uniform(8, 18)
            up = GRAVITY * seconds / 2  # lands after `seconds`
            start = np.array([rng.uniform(35, 70), rng.uniform(15, 50), 0.11])
            state = np.r_[start, speed * np.cos(angle), speed * np.sin(angle), up]
            truth = _flight(state, times, drag)
            pixels = camera.project(truth) + rng.normal(0, noise_px, (len(times), 2))
            fitted, _ = fit_ball_flight([camera] * len(times), times, pixels)
            estimate = _flight(fitted, times, 0.0)
            # Contacts seen one frame late at the end: the timing error of a real video.
            _, _, peak = ball_from_contacts(pixels[0], pixels[-1], times[-1] + 1 / fps, camera)
            contact_errors.append(abs(peak - (truth[:, 2].max() - start[2])))
            height_errors.append(np.abs(estimate[:, 2] - truth[:, 2]).max())
            ground_errors.append(np.linalg.norm(estimate[:, :2] - truth[:, :2], axis=1).max())
        rows.append(
            {
                "flight_seconds": seconds,
                "peak_height_m": round(GRAVITY * seconds**2 / 8, 2),
                "height_error_median_m": round(float(np.median(height_errors)), 2),
                "height_error_p90_m": round(float(np.percentile(height_errors, 90)), 2),
                "peak_error_from_contacts_median_m": round(float(np.median(contact_errors)), 2),
                "ground_error_median_m": round(float(np.median(ground_errors)), 2),
            }
        )
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("calibration", type=Path, help="keyframe folder with manifest.json")
    parser.add_argument("--fps", type=float, default=30.0, help="used by the ball simulation")
    parser.add_argument("--json", type=Path, help="output file, outside the calibration folder")
    args = parser.parse_args(argv)
    if args.json and args.json.resolve().is_relative_to(args.calibration.resolve()):
        parser.error("--json must be outside the calibration folder")
    views, size = load_views(args.calibration)
    report = analyse_clicks(views, size)
    centre = (size[0] / 2, size[1] / 2)
    camera = fit_shared_position(views, centre).cameras[views[0].frame_index]
    report["ball_simulation"] = {
        f"noise_{noise}px_drag_{drag}": simulate_ball(camera, args.fps, noise, drag)
        for noise, drag in ((1.0, 0.0), (2.0, 0.0), (1.0, 0.01))
    }
    text = json.dumps(report, indent=1, ensure_ascii=False)
    if args.json:
        args.json.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
