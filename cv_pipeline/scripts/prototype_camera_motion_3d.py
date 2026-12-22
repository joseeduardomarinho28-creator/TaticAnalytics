"""Research prototype (TA-218): does a physical camera reduce the calibration jumps?

Compares, on the same video, the same features and the same matches:

- ``homography``: the current ``orb_keyframe`` method, 8 free numbers per frame;
- ``physical``: one fixed camera position and 4 numbers per frame (pan, tilt, roll, focal).

``extract`` decodes the video once and stores the matches in a work folder. ``analyse``
reads that folder and measures, for both models: continuity between neighbouring frames
with the unchanged ``camera_motion`` check, and error on hand-clicked keyframes that were
left out of the fit. ``heights`` uses the resulting cameras to measure the crossbar, whose
height is known, and the player boxes. Nothing here is used by the pipeline and the
inputs are read-only.
"""

from __future__ import annotations

import argparse
import json
import pickle
import sys
from collections.abc import Sequence
from dataclasses import replace
from itertools import pairwise
from pathlib import Path

import cv2
import numpy as np

SCRIPTS_DIR = Path(__file__).resolve().parent
for folder in (SCRIPTS_DIR, SCRIPTS_DIR.parent / "src"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

from prototype_camera_3d import (  # noqa: E402
    Camera,
    View,
    camera_from_homography,
    fit_lens,
    fit_shared_position,
    least_squares,
    load_views,
    rotation_angles,
    rotation_matrix,
    undistort_views,
)

from camera_motion import (  # noqa: E402
    FrameCalibration,
    Lens,
    MotionEstimator,
    SideEstimate,
    load_keyframes,
    project,
    reject_temporal_inconsistency,
)
from config import CameraMotionConfig  # noqa: E402
from field_model import FIELD_LENGTH, FIELD_WIDTH  # noqa: E402
from video_io import FrameMask, PixelRect, open_frames  # noqa: E402

Pairs = tuple[np.ndarray, np.ndarray]


class RecordingEstimator(MotionEstimator):
    """The pipeline estimator, unchanged, remembering the matches it used."""

    last: Pairs = (np.empty((0, 2)), np.empty((0, 2)))

    def _matches(self, source, target) -> Pairs:
        self.last = super()._matches(source, target)
        return self.last


def fit_rotation_zoom(
    sources: Sequence[tuple[Camera, np.ndarray, np.ndarray, float]],
    huber_px: float = 1.0,
) -> Camera | None:
    """Camera at a known position from matches with frames whose camera is known.

    ``sources`` holds ``(known camera, its pixels, target pixels, weight)``. Because the
    position does not change, every match is valid whatever its depth: the stands count
    as much as the grass.
    """
    rays, targets, weights = [], [], []
    for camera, known, target, weight in sources:
        if len(known) == 0 or weight <= 0:
            continue
        local = np.c_[(known - camera.centre) / camera.focal, np.ones(len(known))]
        rays.append(local @ camera.rotation)
        targets.append(target)
        weights.append(np.full(len(known), weight / len(known)))
    if not rays:
        return None
    ray, target, weight = np.concatenate(rays), np.concatenate(targets), np.concatenate(weights)
    weight = weight / weight.sum()
    nearest = max((s for s in sources if len(s[1])), key=lambda s: s[3])[0]
    centre = np.asarray(nearest.centre)

    def errors(x: np.ndarray) -> np.ndarray:
        image = ray @ rotation_matrix(*x[:3]).T
        return image[:, :2] / image[:, 2:] * np.exp(x[3]) + centre - target

    x = np.r_[rotation_angles(nearest.rotation), np.log(nearest.focal)]
    scale = np.array([0.05, 0.05, 0.05, 0.1])
    for threshold in (30.0, 5.0, huber_px, huber_px, huber_px):
        distance = np.linalg.norm(errors(x), axis=1)
        robust = np.sqrt(weight * np.minimum(1, threshold / np.maximum(distance, 1e-9)))[:, None]
        x, _ = least_squares(lambda v, r=robust: (errors(v) * r).ravel(), x, scale, 4)
    return Camera(float(np.exp(x[3])), rotation_matrix(*x[:3]), nearest.position, nearest.centre)


def ransac_inliers(pairs: Pairs, threshold: float) -> Pairs:
    if len(pairs[0]) < 30:
        return pairs[0][:0], pairs[1][:0]
    _, mask = cv2.findHomography(*pairs, cv2.RANSAC, threshold, maxIters=5000, confidence=0.999)
    if mask is None or mask.sum() < 30:
        return pairs[0][:0], pairs[1][:0]
    keep = mask.ravel() > 0
    return pairs[0][keep], pairs[1][keep]


def _setup(calibration: Path, roi: tuple[int, int, int, int]):
    mask = FrameMask(roi=PixelRect(*roi))
    # k1 = 0 is what the finished run used: its lens estimation was inconclusive.
    config = CameraMotionConfig(lens_k1=0.0)
    _, base, keyframes = load_keyframes(calibration, mask, config)
    return RecordingEstimator(base.image_size, mask, config), keyframes


def extract(
    video: Path,
    calibration: Path,
    roi: tuple[int, int, int, int],
    work: Path,
    threads: int = 4,
    chunk: int = 60,
) -> None:
    """Match every frame against its two keyframes and the previous frame.

    One process only. Results are saved every ``chunk`` frames, so an interrupted run
    continues from the last complete file.
    """
    cv2.setNumThreads(threads)
    work.mkdir(parents=True, exist_ok=True)
    done = len(list(work.glob("matches_*.pkl"))) * chunk
    estimator, keyframes = _setup(calibration, roi)
    rows, previous = [], None

    def save(last: int) -> None:
        partial = work / "partial.tmp"
        partial.write_bytes(pickle.dumps(rows))
        partial.replace(work / f"matches_{last:06d}.pkl")
        rows.clear()
        print(f"frame {last}", flush=True)

    index = 0
    with open_frames(video) as stream:
        for index, frame in stream:
            if index < done:
                continue
            features = estimator.detect(frame)
            if index > done:
                rows.append(_match_frame(estimator, keyframes, index, features, previous))
            previous = features
            if index > done and index % chunk == 0:
                save(index)
    if rows:
        save(index)


def _match_frame(estimator, keyframes, index, features, previous) -> dict:
    before = [k for k in keyframes if k.frame_index < index][-1:]
    after = [k for k in keyframes if k.frame_index > index][:1]
    pairs, sides = {}, []
    for keyframe in before + after:
        sides.append(estimator.propagate(keyframe, features))
        known, seen = ransac_inliers(estimator.last, 3.0)
        pairs[keyframe.frame_index] = (known.astype(np.float32), seen.astype(np.float32))
    motion = None if previous is None else estimator.motion(previous, features)[0]
    return {"index": index, "pairs": pairs, "sides": sides, "motion": motion}


# Analysis: from the saved matches only, no video.


def load_matches(work: Path) -> list[dict]:
    """Rows written by ``extract``. Only open files you created: they are pickles."""
    rows = []
    for path in sorted(work.glob("matches_*.pkl")):
        rows.extend(pickle.loads(path.read_bytes()))
    if [row["index"] for row in rows] != list(range(1, len(rows) + 1)):
        raise ValueError("Matches are not consecutive frames starting at 1")
    return rows


def _thin(pairs: Pairs, lens: Lens, limit: int = 500) -> Pairs:
    known, seen = (np.asarray(p, dtype=np.float64) for p in pairs)
    if len(known) > limit:
        keep = np.linspace(0, len(known) - 1, limit).astype(int)
        known, seen = known[keep], seen[keep]
    return lens.undistort(known), lens.undistort(seen)


def _weights(index: int, sides: Sequence[int]) -> list[float]:
    """Same time weighting as the pipeline: the nearest keyframe counts more."""
    if len(sides) == 1:
        return [1.0]
    first, second = sides
    later = (index - first) / (second - first)
    return [1 - later, later]


def physical_frame(
    index: int, pairs: dict[int, Pairs], cameras: dict[int, Camera], lens: Lens
) -> tuple[Camera | None, list[SideEstimate], list[Camera]]:
    """Joint fit of the frame, plus one fit per keyframe to measure their disagreement."""
    usable = {k: _thin(p, lens) for k, p in pairs.items() if len(p[0]) >= 30 and k in cameras}
    if not usable:
        return None, [], []
    weights = _weights(index, sorted(usable))
    sources = [(cameras[k], *usable[k], w) for k, w in zip(sorted(usable), weights, strict=True)]
    joint = fit_rotation_zoom(sources)
    alone = [fit_rotation_zoom([(*s[:3], 1.0)]) for s in sources]
    sides = [
        SideEstimate(k, c.ground_homography(), len(usable[k][0]), len(usable[k][0]))
        for k, c in zip(sorted(usable), alone, strict=True)
    ]
    return joint, sides, alone


def lens_motion(motion: np.ndarray | None, lens: Lens, grid: np.ndarray) -> np.ndarray | None:
    """Rewrite a small inter-frame motion measured on raw pixels for undistorted pixels."""
    if motion is None or lens.k1 == 0:
        return motion
    matrix, _ = cv2.findHomography(lens.undistort(grid), lens.undistort(project(motion, grid)), 0)
    return matrix


def _summary(estimator, results, motions) -> tuple[dict, list[FrameCalibration]]:
    checked, errors = reject_temporal_inconsistency(estimator, results, motions)
    steps = np.array([e for e in errors if e is not None])
    limit = estimator.config.max_continuity_metres
    disagreements = [r.disagreement_metres for r in results if r.disagreement_metres is not None]
    summary = {
        "frames": len(results),
        "estimated": sum(r.matrix is not None for r in results),
        "accepted": sum(r.matrix is not None for r in checked),
        "step_median_m": round(float(np.median(steps)), 3),
        "step_p90_m": round(float(np.percentile(steps, 90)), 3),
        "steps_above_limit": int((steps > limit).sum()),
        "disagreement_median_m": (
            round(float(np.median(disagreements)), 3) if disagreements else None
        ),
    }
    return summary, checked


def _homography_frames(estimator, rows, keyframes, lens) -> list[FrameCalibration]:
    """The pipeline estimate from stored matches; refitted only when there is a lens."""
    matrices = {k.frame_index: k.matrix for k in keyframes}
    if lens.k1:
        matrices = {
            k.frame_index: cv2.findHomography(
                lens.undistort(k.clicked_pixels), k.clicked_metres, 0
            )[0]
            for k in keyframes
        }
    replay = _ReplayEstimator(estimator, rows, lens, matrices)
    frames = [replace(k, matrix=matrices[k.frame_index]) for k in keyframes]
    return estimator.fade_single_source(
        [replay.estimate(row["index"], None, frames) for row in rows]
    )


class _ReplayEstimator(MotionEstimator):
    """Pipeline ``estimate`` reading the stored propagation instead of the images."""

    def __init__(self, base: MotionEstimator, rows, lens: Lens, matrices) -> None:
        self.__dict__.update(base.__dict__)
        self.lens = lens
        self._rows = {row["index"]: row for row in rows}
        self._matrices = matrices
        self._current = 0

    def estimate(self, frame_index, target, keyframes):
        self._current = frame_index
        return super().estimate(frame_index, target, keyframes)

    def propagate(self, keyframe, target) -> SideEstimate:
        row = self._rows[self._current]
        side = next(s for s in row["sides"] if s.keyframe_index == keyframe.frame_index)
        if side.matrix is None or self.lens.k1 == 0:
            return side
        known, seen = _thin(row["pairs"][keyframe.frame_index], self.lens, 10**9)
        if len(known) < 30:
            return replace(side, matrix=None)
        motion, _ = cv2.findHomography(seen, known, 0)
        matrix = self._matrices[keyframe.frame_index] @ motion
        return replace(side, matrix=matrix / matrix[2, 2])


def _physical_frames(estimator, rows, cameras, lens):
    """Physical model under the same acceptance rules as the homography."""
    config, results, fitted = estimator.config, [], {}
    for row in rows:
        index = row["index"]
        if index in cameras:
            matrix = cameras[index].ground_homography()
            fitted[index] = cameras[index]
            side = SideEstimate(index, matrix, 0, 0)
            results.append(FrameCalibration(index, matrix, (side,), None, None))
            continue
        camera, sides, _ = physical_frame(index, row["pairs"], cameras, lens)
        if camera is None:
            results.append(FrameCalibration(index, None, (), None, None, "sem correspondências"))
            continue
        reason = disagreement = weight = None
        if len(sides) == 2:
            weight = _weights(index, [s.keyframe_index for s in sides])[1]
            _, disagreement, worst = estimator.blend(sides[0].matrix, sides[1].matrix, weight)
            if disagreement is None or disagreement > config.max_disagreement_metres:
                reason = "quadros-chave discordam"
            elif worst > config.max_corner_disagreement_metres:
                reason = "quadros-chave discordam nas bordas"
        elif abs(index - sides[0].keyframe_index) > config.max_single_source_frames:
            reason = "fonte única distante"
        elif sides[0].inliers < config.min_single_source_inliers:
            reason = "fonte única fraca"
        fitted[index] = camera
        matrix = None if reason else camera.ground_homography()
        results.append(FrameCalibration(index, matrix, tuple(sides), weight, disagreement, reason))
    return results, fitted


def leave_one_out(estimator, rows, keyframes, views: Sequence[View], size, k1: float | None):
    """Error on the clicks of each keyframe when nothing from its clicks is used.

    No distance or inlier limit is applied to either model, so both answer for the same
    keyframes. The first and last keyframes only have one neighbour (extrapolation).
    """
    centre, output = (size[0] / 2, size[1] / 2), []
    by_index = {row["index"]: row for row in rows}
    for keyframe, view in zip(keyframes, views, strict=True):
        index = keyframe.frame_index
        if index not in by_index:
            continue
        others = [v for v in views if v.frame_index != index]
        if k1 is None:
            lens, bundle = fit_lens(others, size)
        else:
            lens = Lens(*size, k1)
            bundle = fit_shared_position(undistort_views(others, lens), centre)
        pairs = by_index[index]["pairs"]
        camera, _, _ = physical_frame(index, pairs, bundle.cameras, lens)
        clicks, metres = lens.undistort(view.pixels), view.metres[:, :2]
        row = {"frame_index": index, "extrapolated": len(pairs) < 2, "physical": None}
        if camera is not None:
            row["physical"] = np.linalg.norm(camera.to_ground(clicks) - metres, axis=1)
        sides = []
        for k in sorted(pairs):
            known, seen = _thin(pairs[k], lens, 10**9)
            if len(known) < 30:
                continue
            other = next(v for v in views if v.frame_index == k)
            ground, _ = cv2.findHomography(lens.undistort(other.pixels), other.metres[:, :2], 0)
            sides.append((k, ground @ cv2.findHomography(seen, known, 0)[0]))
        guesses = [project(m, clicks) for _, m in sides]
        row["homography"] = None
        if guesses:
            weights = _weights(index, [k for k, _ in sides])
            guess = sum(w * g for w, g in zip(weights, guesses, strict=True))
            row["homography"] = np.linalg.norm(guess - metres, axis=1)
        output.append(row)
    return output


def _loo_summary(rows: list[dict]) -> dict:
    def stats(name: str, inner: bool) -> dict:
        chosen = [
            r[name] for r in rows if r[name] is not None and not (inner and r["extrapolated"])
        ]
        errors = np.concatenate(chosen)
        return {
            "keyframes": len(chosen),
            "median_m": round(float(np.median(errors)), 3),
            "p90_m": round(float(np.percentile(errors, 90)), 3),
            "max_m": round(float(errors.max()), 3),
        }

    return {
        "interpolated": {n: stats(n, True) for n in ("homography", "physical")},
        "all": {n: stats(n, False) for n in ("homography", "physical")},
        "frames": [
            {
                "frame_index": r["frame_index"],
                "extrapolated": r["extrapolated"],
                **{
                    n: None if r[n] is None else round(float(np.median(r[n])), 3)
                    for n in ("homography", "physical")
                },
            }
            for r in rows
        ],
    }


def analyse(calibration: Path, roi, work: Path) -> tuple[dict, dict[int, Camera], Lens]:
    cv2.setNumThreads(2)
    rows = load_matches(work)
    estimator, keyframes = _setup(calibration, roi)
    views, size = load_views(calibration)
    centre = (size[0] / 2, size[1] / 2)
    raw_motions = [row["motion"] for row in rows]
    raw_grid = estimator._grid.astype(np.float64)
    fitted_lens, lens_bundle = fit_lens(views, size)
    report, cameras = {"models": {}, "leave_one_out": {}, "intervals": {}}, {}
    for label, lens, bundle in (
        ("k1_zero", Lens(*size, 0.0), fit_shared_position(views, centre)),
        ("k1_fitted", fitted_lens, lens_bundle),
    ):
        estimator.lens = lens
        motions = [lens_motion(m, lens, raw_grid) for m in raw_motions]
        homography = _homography_frames(estimator, rows, keyframes, lens)
        physical, cameras = _physical_frames(estimator, rows, bundle.cameras, lens)
        for name, results in (("homography", homography), ("physical", physical)):
            summary, checked = _summary(estimator, results, motions)
            report["models"][f"{name}_{label}"] = summary | {"k1": lens.k1}
            edges = [k.frame_index for k in keyframes]
            report["intervals"][f"{name}_{label}"] = [
                [a, b, sum(r.matrix is not None for r in checked if a < r.frame_index < b)]
                for a, b in pairwise(edges)
            ]
        k1 = 0.0 if label == "k1_zero" else None
        report["leave_one_out"][label] = _loo_summary(
            leave_one_out(estimator, rows, keyframes, views, size, k1)
        )
    return report, cameras, fitted_lens


# Heights: needs the cameras written by ``analyse --json``.

GOAL_X, BAR_HEIGHT = 0.06, 2.50  # centre of a 12 cm bar whose lower edge is at 2.44 m
BAR_Y = np.linspace(31.0, 37.0, 13)  # between the posts


def cameras_from_report(report: dict) -> tuple[dict[int, Camera], Lens]:
    size = tuple(report["size"])
    centre, position = (size[0] / 2, size[1] / 2), np.array(report["position_x_y_height"])
    cameras = {
        int(i): Camera(v[0], rotation_matrix(*np.radians(v[1:])), position, centre)
        for i, v in report["frames"].items()
    }
    return cameras, Lens(*size, report["k1"])


def bright_line_height(
    image: np.ndarray, camera: Camera, lens: Lens, x: float, y: float, low: float, high: float
) -> float | None:
    """Height where the vertical above ``(x, y)`` crosses a white bar, or ``None``.

    Automatic and sub-pixel: it takes the brightest band of the vertical profile. It is
    not a click, so it can also lock on a net, a shirt or an advertising board.
    """
    heights = np.arange(low, high, 0.01)
    points = np.c_[np.full(len(heights), x), np.full(len(heights), y), heights]
    pixels = lens.distort(camera.project(points)).astype(np.float32)
    rows, columns = image.shape[:2]
    if (pixels < 1).any() or (pixels > (columns - 2, rows - 2)).any():
        return None
    colours = cv2.remap(image, pixels[:, 0:1], pixels[:, 1:2], cv2.INTER_LINEAR)
    profile = colours.reshape(-1, 3).min(axis=1).astype(np.float32)
    contrast = profile - np.median(profile)
    peak = int(contrast.argmax())
    if contrast[peak] < 40 or peak in (0, len(heights) - 1):
        return None
    left = right = peak
    while left > 0 and contrast[left - 1] > contrast[peak] / 2:
        left -= 1
    while right < len(heights) - 1 and contrast[right + 1] > contrast[peak] / 2:
        right += 1
    if left == 0 or right == len(heights) - 1:
        return None
    band = slice(left, right + 1)
    return float(np.average(heights[band], weights=contrast[band]))


def _spread(values: Sequence[float]) -> dict:
    data = np.asarray(values, dtype=np.float64)
    if not len(data):
        return {"n": 0}
    p10, p50, p90 = np.percentile(data, (10, 50, 90))
    return {"n": len(data)} | {
        k: round(float(v), 3) for k, v in (("p10", p10), ("median", p50), ("p90", p90))
    }


def measure_goal(
    video: Path, models: Sequence[tuple[dict[int, Camera], Lens]], step: int, start: int = 1
) -> list[dict]:
    """Crossbar (known 2.44 m) and goal line (known 0 m) of the left goal, per model."""
    found = [[] for _ in models]
    with open_frames(video) as stream:
        for index, image in stream:
            if index < start or index % step:
                continue
            for (cameras, lens), output in zip(models, found, strict=True):
                if index not in cameras:
                    continue
                bar, line = (
                    [
                        bright_line_height(image, cameras[index], lens, GOAL_X, y, *limits)
                        for y in BAR_Y
                    ]
                    for limits in ((BAR_HEIGHT - 0.7, BAR_HEIGHT + 0.7), (-0.7, 0.7))
                )
                bar, line = ([v for v in values if v is not None] for values in (bar, line))
                if len(bar) >= 7 and len(line) >= 7:
                    output.append((index, float(np.median(bar)), float(np.median(line))))
    return [
        {
            "frames": [f[0] for f in rows][:: max(1, len(rows) - 1)],
            "bar_error_m": _spread([bar - BAR_HEIGHT for _, bar, _ in rows]),
            "goal_line_error_m": _spread([line for *_, line in rows]),
            "bar_minus_line_error_m": _spread([bar - line - BAR_HEIGHT for _, bar, line in rows]),
        }
        for rows in found
    ]


def measure_players(boxes_dir: Path, cameras: dict[int, Camera], lens: Lens, step: int) -> dict:
    """Height of detection boxes, from the middle of the base to the middle of the top."""
    tracks: dict[str, list[float]] = {}
    for path in sorted(boxes_dir.glob("batch_*.json")):
        for frame, boxes in json.loads(path.read_text(encoding="utf-8")).items():
            index = int(frame)
            if index % step or index not in cameras:
                continue
            for track, (x1, y1, x2, y2, *_) in boxes.items():
                middle = (x1 + x2) / 2
                foot, top = lens.undistort(np.array([[middle, y2], [middle, y1]]))
                tracks.setdefault(track, []).append(cameras[index].height_above(foot, top))
    long = [v for v in tracks.values() if len(v) >= 10]
    return {
        "all_boxes_m": _spread([h for v in tracks.values() for h in v]),
        "per_track_median_m": _spread([float(np.median(v)) for v in long]),
        "within_track_std_m": _spread([float(np.std(v)) for v in long]),
    }


def compare_external(path: Path, estimator, rows, cameras, lens) -> tuple[dict, dict, Lens]:
    """Another calibration of the same clip: same continuity check and distance to ours."""
    data = json.loads(path.read_text(encoding="utf-8"))
    other = Lens(estimator.lens.width, estimator.lens.height, float(data["lens"]["k1"]))
    matrices = {
        f["frame_index"]: None
        if f["matrix_undistorted_pixel_to_metre"] is None
        else np.array(f["matrix_undistorted_pixel_to_metre"], dtype=np.float64)
        for f in data["frames"]
    }
    grid = estimator._grid.astype(np.float64)
    distances, found = [], {}
    for index, matrix in matrices.items():
        if matrix is None or index not in cameras:
            continue
        found[index] = camera_from_homography(matrix, cameras[index].centre)[0]
        ours = cameras[index].to_ground(lens.undistort(grid))
        theirs = project(matrix, other.undistort(grid))
        inside = ((ours >= 0) & (ours <= (FIELD_LENGTH, FIELD_WIDTH))).all(axis=1)
        distances.append(float(np.median(np.linalg.norm(ours - theirs, axis=1)[inside])))
    estimator.lens = other
    results = [
        FrameCalibration(row["index"], matrices.get(row["index"]), (), 0.5, None) for row in rows
    ]
    motions = [lens_motion(row["motion"], other, grid) for row in rows]
    summary, _ = _summary(estimator, results, motions)
    positions = np.array([c.position for c in found.values()])
    report = {
        "k1": other.k1,
        "position_x_y_height": np.median(positions, axis=0).round(2).tolist(),
        "continuity": summary,
        "distance_to_physical_m": _spread(distances),
    }
    return report, found, other


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("extract", "analyse", "heights"):
        command = commands.add_parser(name)
        command.add_argument("--calibration", type=Path, required=True)
        command.add_argument("--work", type=Path, required=True, help="temporary folder")
        command.add_argument("--roi", default="0,60,1920,1140", help="left,top,right,bottom")
        if name != "analyse":
            command.add_argument("--video", type=Path, required=True)
        if name == "extract":
            command.add_argument("--threads", type=int, default=4)
        else:
            command.add_argument("--json", type=Path, required=True, help="report file")
        if name == "heights":
            command.add_argument("--boxes", type=Path, help="folder with batch_*.json boxes")
            command.add_argument("--step", type=int, default=10)
            command.add_argument("--start", type=int, default=1, help="first frame for the goal")
            command.add_argument("--external", type=Path, help="another camera_calibration.json")
    args = parser.parse_args(argv)
    if args.work.resolve().is_relative_to(args.calibration.resolve()):
        parser.error("--work must be outside the calibration folder")
    roi = tuple(int(v) for v in args.roi.split(","))
    if len(roi) != 4:
        parser.error("--roi needs four integers")
    if args.command == "extract":
        extract(args.video, args.calibration, roi, args.work, args.threads)
        return 0
    if args.json.resolve().is_relative_to(args.calibration.resolve()):
        parser.error("--json must be outside the calibration folder")
    if args.command == "heights":
        report = json.loads(args.json.read_text(encoding="utf-8"))
        cameras, lens = cameras_from_report(report["cameras"])
        models, output = [(cameras, lens)], {}
        if args.external:
            estimator, _ = _setup(args.calibration, roi)
            rows = load_matches(args.work)
            output["external"], others, other_lens = compare_external(
                args.external, estimator, rows, cameras, lens
            )
            models.append((others, other_lens))
        goals = measure_goal(args.video, models, args.step, args.start)
        output["goal"] = goals[0]
        if args.external:
            output["external"]["goal"] = goals[1]
        if args.boxes:
            output["players"] = measure_players(args.boxes, cameras, lens, args.step)
        print(json.dumps(output, indent=1))
        return 0
    report, cameras, lens = analyse(args.calibration, roi, args.work)
    report["cameras"] = {
        "size": [lens.width, lens.height],
        "k1": lens.k1,
        "position_x_y_height": next(iter(cameras.values())).position.tolist(),
        "frames": {
            i: [c.focal, *np.degrees(rotation_angles(c.rotation))] for i, c in cameras.items()
        },
    }
    args.json.write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "cameras"}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
