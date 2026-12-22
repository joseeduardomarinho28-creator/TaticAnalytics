"""Independent checks of the optional ``fixed_camera`` calibration (TA-222).

Nothing here changes the method or its limits. Inputs and outputs stay outside the
repository. Results and commands: ``docs/research/ta222-verificacoes.md``.

* ``orb``: repeat the time check of a finished calibration with the ORB motion of the
  whole image, and list the frames that deserve manual clicks;
* ``windows``: start the method from short stretches of a clip, where the camera hardly turns;
* ``still``: the same start on drawn lines, with a known camera;
* ``splice``: join stretches of two calibrated clips into one video with cuts;
* ``cuts``: compare the calibration of that video with those of the two clips;
* ``gsr``: compare a calibration with the hand-marked lines of a SoccerNet-GSR sequence.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import fixed_camera as fixed  # noqa: E402
from camera_motion import (  # noqa: E402
    FrameCalibration,
    Lens,
    MotionEstimator,
    load_camera_calibration,
    project,
    reject_temporal_inconsistency,
    visible_pixels,
)
from config import CameraMotionConfig  # noqa: E402
from field_model import FIELD_LENGTH, FIELD_POINTS, FIELD_WIDTH  # noqa: E402
from keyframes import sha256_file  # noqa: E402
from validate_calibration import _frame_mask_from_payload  # noqa: E402
from video_io import FrameMask, open_frames  # noqa: E402

LIMIT = CameraMotionConfig().max_continuity_metres
PITCH = (FIELD_LENGTH, FIELD_WIDTH)
WRONG_MEDIAN, WRONG_MAX = 1.0, 2.0  # metres, the click criterion of TA-217 and TA-221


def ground_error(truth: np.ndarray, truth_lens: Lens, found: np.ndarray, lens: Lens):
    """Median and largest distance in metres between two calibrations of one frame."""
    x, y = np.meshgrid(np.linspace(0, lens.width - 1, 17), np.linspace(0, lens.height - 1, 13))
    pixels = np.c_[x.ravel(), y.ravel()]
    a = project(truth, truth_lens.undistort(pixels))
    b = project(found, lens.undistort(pixels))
    depth = np.c_[pixels, np.ones(len(pixels))] @ truth[2]
    centre = np.array([lens.width / 2, lens.height * 0.7, 1.0]) @ truth[2]
    seen = ((a >= 0) & (a <= PITCH)).all(axis=1) & (depth * centre > 0)
    distance = np.linalg.norm(a - b, axis=1)[seen]
    return float(np.median(distance)), float(distance.max())


def is_wrong(error: tuple[float, float]) -> bool:
    return not (error[0] <= WRONG_MEDIAN and error[1] <= WRONG_MAX)


def ranges(indices) -> list[list[int]]:
    found: list[list[int]] = []
    for i in indices:
        if found and found[-1][1] == i - 1:
            found[-1][1] = i
        else:
            found.append([i, i])
    return found


def orb(args) -> dict:
    """ORB time check, plus the frames to click: chosen by rule, without reading any click."""
    report = json.loads(args.calibration.read_text(encoding="utf-8"))
    camera = load_camera_calibration(args.calibration, args.video)
    mask = _frame_mask_from_payload(report)
    size = (camera.lens.width, camera.lens.height)
    estimator = MotionEstimator(size, mask, CameraMotionConfig(lens_k1=camera.lens.k1))
    estimator.lens = camera.lens
    motions, previous = [], None
    with open_frames(args.video) as stream:
        for index, image in stream:
            features = estimator.detect(image)
            motions.append(None if previous is None else estimator.motion(previous, features)[0])
            previous = features
            if index % 200 == 0:
                print(f"orb: {index}", file=sys.stderr, flush=True)
    poses = [
        FrameCalibration(i, m, (), None, None, None if m is not None else "sem câmera")
        for i, m in camera.matrices.items()
    ]
    results, errors = reject_temporal_inconsistency(estimator, poses, motions)
    refused = [r.frame_index for r in results if r.matrix is None]
    gaps = ranges(refused)
    longest = max((b - a + 1 for a, b in gaps), default=0)
    steps = [e for e in errors if e is not None]
    # Hardest first: no ORB motion at all, then the largest step. One pick per 2 s of video,
    # away from frames that already have clicks, with at least four points to click.
    order = sorted(
        (r.frame_index for r in poses if r.matrix is not None and r.frame_index > 1),
        key=lambda i: (errors[i - 1] is not None, -(errors[i - 1] or 0.0), i),
    )
    picks: list[dict] = []
    names = list(FIELD_POINTS)
    metres = np.array([point.metre for point in FIELD_POINTS.values()])
    for i in order:
        if len(picks) == args.picks:
            break
        if any(abs(i - p["frame"]) < 60 for p in picks) or any(abs(i - c) < 15 for c in args.skip):
            continue
        seen, pixels = visible_pixels(camera.matrices[i], metres, camera.lens, mask)
        inside = ((pixels > 15) & (pixels < np.array(size) - 15)).all(axis=1)
        # The centre mark and the points of quality B and C are hard to click exactly.
        points = [
            k + 1
            for k, name in enumerate(names)
            if seen[k] and inside[k] and FIELD_POINTS[name].quality == "A"
        ]
        if len(points) >= 4:
            step = errors[i - 1]
            picks.append({"frame": i, "orb_step_m": step, "points": points})
    return {
        "video_sha256": report["video_sha256"],
        "calibration_sha256": sha256_file(args.calibration),
        "frames": len(results),
        "accepted_with_orb": len(results) - len(refused),
        "coverage": round(1 - len(refused) / len(results), 4),
        "longest_gap_frames": longest,
        "longest_gap_seconds": round(longest / report["video"]["fps"], 2),
        "gaps": gaps,
        "unmeasured_steps": sum(e is None for e in errors[1:]),
        "steps_above_limit": sum(e > LIMIT for e in steps),
        "largest_step_m": round(max(steps), 3) if steps else None,
        "picks": sorted(picks, key=lambda p: p["frame"]),
    }


def _start(frames, size, truths) -> dict:
    """Try to start from ``frames``. ``truths`` maps index to (matrix, lens)."""
    try:
        camera = fixed.estimate_camera(frames, size)
    except (ValueError, np.linalg.LinAlgError):
        return {"started": False}
    errors = []
    for e in frames:
        try:
            found = fixed.relocate(e, camera.position, camera.lens)
        except np.linalg.LinAlgError:
            found = None
        if found is not None:
            matrix = fixed.camera_of(camera.position, found[0], camera.lens).ground_homography()
            errors.append(ground_error(*truths[e.index], matrix, camera.lens))
    return {
        "started": True,
        "position": [round(float(v), 2) for v in camera.position],
        "k1": round(camera.lens.k1, 4),
        "accepted": len(errors),
        "wrong": sum(is_wrong(e) for e in errors),
        "worst_median_m": round(max((e[0] for e in errors), default=math.nan), 3),
        "worst_m": round(max((e[1] for e in errors), default=math.nan), 3),
    }


def windows(args) -> list[dict]:
    """Reference: the calibration of the whole clip, which sees many more directions."""
    report = json.loads(args.calibration.read_text(encoding="utf-8"))
    camera = load_camera_calibration(args.calibration, args.video)
    mask = _frame_mask_from_payload(report)
    views = {f["frame_index"]: f["view"] for f in report["fixed_camera"]["frames"]}
    length = args.length
    starts = range(1, len(camera.matrices) - length + 2, length)
    samples = {
        s: np.linspace(s, s + length - 1, fixed.SAMPLE_FRAMES).astype(int).tolist() for s in starts
    }
    wanted = {i for indices in samples.values() for i in indices}
    with open_frames(args.video) as stream:
        lines = {i: fixed.white_lines(image, mask) for i, image in stream if i in wanted}
    rows = []
    for first, indices in samples.items():
        view = np.array([views[i] for i in range(first, first + length) if i in views])
        row = {
            "first_frame": first,
            "pan_range_deg": round(math.degrees(np.ptp(view[:, 0])), 2),
            "zoom_range": round(float(np.exp(np.ptp(view[:, 3]))), 3),
        }
        frames = [fixed.Evidence(i, lines[i]) for i in indices]
        truths = {i: (camera.matrices[i], camera.lens) for i in indices}
        rows.append(row | _start(frames, (camera.lens.width, camera.lens.height), truths))
        print(rows[-1], file=sys.stderr, flush=True)
    return rows


def still(args) -> list[dict]:
    """Perfect lines of the camera of the unit tests, turning ``pan`` degrees in all."""
    sys.path.insert(0, str(ROOT / "tests"))
    import test_fixed_camera as drawn

    rows = []
    for name, base in (("midfield", drawn.MIDFIELD), ("left_area", drawn.LEFT_AREA)):
        for pan in args.pan:
            frames, truths = [], {}
            for i, turn in enumerate(np.linspace(-pan / 2, pan / 2, fixed.SAMPLE_FRAMES), 1):
                view = drawn.turned(base, turn)
                camera = fixed.camera_of(drawn.POSITION, view, drawn.LENS)
                frames.append(fixed.Evidence(i, drawn.draw_lines(view)))
                truths[i] = (camera.ground_homography(), drawn.LENS)
            rows.append({"view": name, "pan_range_deg": pan} | _start(frames, drawn.SIZE, truths))
            print(rows[-1], file=sys.stderr, flush=True)
    return rows


def splice(args) -> dict:
    """Write ``--part clip:first:last`` stretches one after the other, without transitions."""
    parts = []
    for text in args.part:
        clip, first, last = text.split(":")
        parts.append((int(clip), int(first), int(last)))
    needed: dict[int, dict[int, bytes]] = {}
    for clip in {p[0] for p in parts}:
        wanted = {i for c, a, b in parts if c == clip for i in range(a, b + 1)}
        with open_frames(args.video[clip]) as stream:
            needed[clip] = {
                i: cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 97])[1].tobytes()
                for i, image in stream
                if i in wanted
            }
    writer, order = None, []
    for clip, first, last in parts:
        for i in range(first, last + 1):
            image = cv2.imdecode(np.frombuffer(needed[clip][i], np.uint8), cv2.IMREAD_COLOR)
            if writer is None:
                size = image.shape[1::-1]
                writer = cv2.VideoWriter(
                    str(args.output), cv2.VideoWriter_fourcc(*"MJPG"), 29.0, size
                )
                writer.set(cv2.VIDEOWRITER_PROP_QUALITY, 97)
            writer.write(image)
            order.append([clip, i])
    writer.release()
    return {"order": order}


def cuts(args) -> dict:
    order = json.loads(args.order.read_text(encoding="utf-8"))["order"]
    truth = [load_camera_calibration(path) for path in args.reference]
    camera = load_camera_calibration(args.calibration)
    segments: list[dict] = []
    for i, (clip, source) in enumerate(order, 1):
        if not segments or segments[-1]["clip"] != clip or segments[-1]["source"] != source - 1:
            segments.append({"clip": clip, "first": i, "accepted": 0, "wrong": [], "errors": []})
        part = segments[-1]
        part["source"], part["last"] = source, i
        if camera.matrices[i] is None:
            continue
        reference = truth[clip]
        error = ground_error(
            reference.matrices[source], reference.lens, camera.matrices[i], camera.lens
        )
        part["accepted"] += 1
        part["errors"].append(error)
        if is_wrong(error):
            part["wrong"].append(i)
    return {
        "segments": [
            {
                "clip": p["clip"],
                "frames": [p["first"], p["last"]],
                "accepted": p["accepted"],
                "wrong": len(p["wrong"]),
                "wrong_ranges": ranges(p["wrong"]),
                "worst_median_m": round(max((e[0] for e in p["errors"]), default=math.nan), 3),
                "worst_m": round(max((e[1] for e in p["errors"]), default=math.nan), 3),
            }
            for p in segments
        ]
    }


def _gsr_lines() -> dict[str, np.ndarray]:
    """Ground lines with the names of the data set, sampled in our metres."""

    def segment(a, b):
        return np.linspace(a, b, 400)

    def arc(x, low, high):
        t = np.radians(np.linspace(low, high, 400))
        return np.c_[x + 9.15 * np.cos(t), 34 + 9.15 * np.sin(t)]

    opening = math.degrees(math.acos(5.5 / 9.15))
    lines = {
        "Side line top": segment((0, 0), (105, 0)),
        "Side line bottom": segment((0, 68), (105, 68)),
        "Side line left": segment((0, 0), (0, 68)),
        "Side line right": segment((105, 0), (105, 68)),
        "Middle line": segment((52.5, 0), (52.5, 68)),
        "Circle central": arc(52.5, 0, 360),
        "Circle left": arc(11, -opening, opening),
        "Circle right": arc(94, 180 - opening, 180 + opening),
    }
    for box, depth, top in (("Big", 16.5, 13.84), ("Small", 5.5, 24.84)):
        for side, goal, inner in (("left", 0, depth), ("right", 105, 105 - depth)):
            name = f"{box} rect. {side}"
            lines[f"{name} top"] = segment((goal, top), (inner, top))
            lines[f"{name} bottom"] = segment((goal, 68 - top), (inner, 68 - top))
            lines[f"{name} main"] = segment((inner, top), (inner, 68 - top))
    return lines


def gsr(args) -> dict:
    """Pixels to the marked lines, and metres between the two positions of each person."""
    data = json.loads(args.labels.read_text(encoding="utf-8"))
    camera = load_camera_calibration(args.calibration)
    lens, model = camera.lens, _gsr_lines()
    index = {image["image_id"]: int(image["file_name"][:6]) for image in data["images"]}
    pixels: dict[int, list[float]] = {}
    metres: dict[int, list[float]] = {}
    marked: set[int] = set()
    for item in data["annotations"]:
        i = index[item["image_id"]]
        if item["supercategory"] == "pitch":
            marked.add(i)
        matrix = camera.matrices.get(i)
        if matrix is None:
            continue
        if item["supercategory"] == "pitch":
            for name, points in item["lines"].items():
                if name not in model or not points:
                    continue
                seen, drawn = visible_pixels(matrix, model[name], lens, FrameMask())
                clicked = np.array([[p["x"] * lens.width, p["y"] * lens.height] for p in points])
                inside = ((clicked > 2) & (clicked < (lens.width - 2, lens.height - 2))).all(axis=1)
                if not seen.any() or not inside.any():
                    pixels.setdefault(i, []).extend([math.inf] * int(inside.sum()))
                    continue
                gap = clicked[inside][:, None] - drawn[seen][None]
                pixels.setdefault(i, []).extend(np.linalg.norm(gap, axis=2).min(axis=1))
        elif item["supercategory"] == "object" and item.get("bbox_pitch"):
            if item["category_id"] not in (1, 2, 3):
                continue
            box, spot = item["bbox_image"], item["bbox_pitch"]
            foot = np.array([[box["x"] + box["w"] / 2, box["y"] + box["h"]]], dtype=float)
            ours = project(matrix, lens.undistort(foot))[0]
            theirs = np.array([spot["x_bottom_middle"] + 52.5, spot["y_bottom_middle"] + 34])
            metres.setdefault(i, []).append(float(np.linalg.norm(ours - theirs)))
    accepted = [i for i, m in camera.matrices.items() if m is not None]
    refused = [i for i, m in camera.matrices.items() if m is None]
    line = np.array([v for values in pixels.values() for v in values])
    people = np.array([v for values in metres.values() for v in values])
    return {
        "frames": len(camera.matrices),
        "accepted": len(accepted),
        "longest_gap_frames": max((b - a + 1 for a, b in ranges(refused)), default=0),
        "frames_with_marked_lines": len(marked),
        "line_points": len(line),
        "line_median_px": round(float(np.median(line)), 2) if len(line) else None,
        "line_p95_px": round(float(np.percentile(line, 95)), 2) if len(line) else None,
        "worst_frame_line_median_px": round(max(map(np.median, pixels.values())), 2)
        if pixels
        else None,
        "frames_above_5_px": sum(np.median(v) > 5 for v in pixels.values()),
        "people_median_m": round(float(np.median(people)), 2) if len(people) else None,
        "people_p95_m": round(float(np.percentile(people, 95)), 2) if len(people) else None,
        "frames_above_2_m": ranges(sorted(i for i, v in metres.items() if np.median(v) > 2)),
    }


def finite(value):
    """JSON has no NaN or Infinity: a number that could not be measured becomes null."""
    if isinstance(value, dict):
        return {key: finite(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [finite(item) for item in value]
    if isinstance(value, (float, np.floating)) and not math.isfinite(value):
        return None
    return value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--json", type=Path, help="save the result here")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("orb", "windows", "still", "splice", "cuts", "gsr"):
        command = commands.add_parser(name)
        if name in ("orb", "windows"):
            command.add_argument("--video", type=Path, required=True)
        if name in ("orb", "windows", "cuts", "gsr"):
            command.add_argument("--calibration", type=Path, required=True)
        if name == "orb":
            command.add_argument("--picks", type=int, default=5)
            command.add_argument("--skip", type=int, nargs="*", default=[], help="clicked frames")
        elif name == "windows":
            command.add_argument("--length", type=int, default=150, help="frames")
        elif name == "still":
            command.add_argument("--pan", type=float, nargs="+", default=[0, 2, 5, 10, 20, 40])
        elif name == "splice":
            command.add_argument("--video", type=Path, action="append", required=True)
            command.add_argument("--part", action="append", required=True, help="clip:first:last")
            command.add_argument("--output", type=Path, required=True)
        elif name == "cuts":
            command.add_argument("--reference", type=Path, action="append", required=True)
            command.add_argument("--order", type=Path, required=True, help="result of splice")
        elif name == "gsr":
            command.add_argument("--labels", type=Path, required=True)
    args = parser.parse_args(argv)
    cv2.setNumThreads(2)
    result = globals()[args.command](args)
    text = json.dumps(finite(result), ensure_ascii=False, indent=1, default=float, allow_nan=False)
    if args.json is not None:
        args.json.write_text(text + "\n", encoding="utf-8")
    print(text if args.command != "splice" else f"{len(result['order'])} quadros")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
