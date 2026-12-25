"""Measure the ball detector of the pipeline against hand-marked ball pixels (TA-155).

Inputs and outputs stay outside the repository.

* ``detect`` reads the video in sequence, calls the pipeline's ball detector on each frame
  and saves every candidate, one JSON line per frame. It resumes an interrupted file.
* ``unpack`` takes the expected detection files, and nothing else, out of a zip.
* ``score`` compares the marks with those candidates and, optionally, with the ball of an
  exported ``tracking.json``, projected back to pixels. It loads no model and no video.

Stages of ``score``:

* ``ceiling``: the candidate closest to the mark (what a perfect choice would get). In a frame
  marked as absent there is nothing to be close to, so any candidate counts as a wrong ball;
* ``raw``: the most confident candidate, before any filter;
* ``filtered``: the choice of the pipeline, after the useful area and the pitch filter;
* ``exported``: the ball of ``tracking.json``, after the export rules.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import platform
import re
import statistics
import sys
import tempfile
import time
import zipfile
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, fields
from itertools import pairwise
from pathlib import Path
from typing import Any

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from _inputs import sha256_file

from ball_detector import detect_ball_candidates, select_ball
from camera_motion import CameraCalibration, load_camera_calibration
from config import DetectionConfig, load_config
from field_model import FIELD_LENGTH, FIELD_WIDTH
from models import Detection
from pitch_filter import PitchFilter, anchor_point
from track_video import _is_usable_anchor, load_ultralytics_detector
from validate_output import validate_payload
from video_io import FrameMask, PixelRect, inspect_video, open_frames

DEFAULT_CONFIG = Path(__file__).resolve().parents[1] / "configs" / "pipeline.default.json"
TOLERANCES_PX = (5.0, 10.0, 20.0)
FAR_PX = 50.0
ERROR_BINS_PX = (0, 2, 5, 10, 20, 50, 100, math.inf)
VISIBILITIES = ("visible", "blurred", "occluded", "absent")

FORMAT_VERSION = 1
MAX_UNPACKED_BYTES = 100 * 1024 * 1024  # A 60 s clip takes about 1 MB.

Point = tuple[float, float]
Marks = Mapping[int, tuple[Point | None, str]]


# --- untrusted input ------------------------------------------------------------------


def parse_json(text: str | bytes, name: object) -> dict:
    """Parse one JSON object, refusing NaN, Infinity and repeated keys."""

    def constant(value: str) -> None:
        raise ValueError(f"{value} is not a valid number")

    def unique(pairs: list[tuple[str, Any]]) -> dict:
        if len({key for key, _ in pairs}) != len(pairs):
            raise ValueError("repeated key")
        return dict(pairs)

    try:
        value = json.loads(text, parse_constant=constant, object_pairs_hook=unique)
    except (ValueError, RecursionError) as error:
        raise ValueError(f"Invalid JSON in {name}: {error}") from error
    if not isinstance(value, dict):
        raise ValueError(f"Expected a JSON object in {name}")
    return value


def need(data: object, name: str, where: object) -> Any:
    if not isinstance(data, dict) or name not in data:
        raise ValueError(f"Missing field {name!r} in {where}")
    return data[name]


def whole(value: object, low: int, high: int | None, name: str) -> int:
    # type(), not isinstance(): True is an int.
    if type(value) is not int or value < low or (high is not None and value > high):
        limit = f"at least {low}" if high is None else f"from {low} to {high}"
        raise ValueError(f"{name} must be an integer, {limit}: {value!r}")
    return value


def number(value: object, name: str) -> float:
    try:
        if type(value) in (int, float) and math.isfinite(value):
            return float(value)
    except OverflowError:
        pass
    raise ValueError(f"{name} must be a finite number: {value!r}")


def check_video(data: object, digest: str, where: object) -> None:
    """Check the hash, size and length of the video in ``data``."""
    value = need(data, digest, where)
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
        raise ValueError(f"{digest} of {where} is not a SHA-256")
    for name in ("width", "height", "frame_count"):
        whole(need(data, name, where), 1, None, f"{name} of {where}")


def check_header(header: dict, where: object) -> None:
    whole(need(header, "version", where), FORMAT_VERSION, FORMAT_VERSION, f"version of {where}")
    check_video(header, "video_sha256", where)
    roi = need(header, "roi", where)
    if roi is not None and (not isinstance(roi, list) or len(roi) != 4):
        raise ValueError(f"roi of {where} must be null or four integers: {roi!r}")
    frame_mask(header).validate(header["width"], header["height"])
    for name in ("ball_model_sha256", "device", "versions"):
        need(header, name, where)
    detection = need(header, "detection", where)
    # Without this, a missing setting would silently become today's default.
    for setting in fields(DetectionConfig):
        need(detection, setting.name, f"detection of {where}")
    try:
        DetectionConfig(**detection)
    except TypeError as error:
        raise ValueError(f"Invalid detection settings in {where}: {error}") from error


def read_candidate(values: object, header: Mapping[str, Any], where: str) -> Detection:
    if not isinstance(values, list) or len(values) != 5:
        raise ValueError(f"A candidate of {where} must have four coordinates and a confidence")
    *box, score = (number(value, f"Candidate value of {where}") for value in values)
    detection = Detection(tuple(box), "ball", score, "ball_model")
    left, top, right, bottom = box
    # One pixel of slack for the rounding of the detector.
    if left < -1 or top < -1 or right > header["width"] + 1 or bottom > header["height"] + 1:
        raise ValueError(f"A candidate of {where} is outside the image: {box}")
    if score < header["detection"]["dedicated_ball_confidence"]:
        raise ValueError(f"A candidate of {where} is below the confidence limit: {score}")
    return detection


def parse_roi(text: str) -> PixelRect:
    try:
        return PixelRect(*(int(value) for value in text.split(",")))
    except (TypeError, ValueError) as error:
        raise argparse.ArgumentTypeError(f"expected left,top,right,bottom: {error}") from error


def frame_mask(header: Mapping[str, Any]) -> FrameMask:
    roi = header["roi"]
    return FrameMask.from_rects(None if roi is None else PixelRect(*roi))


# --- detect ---------------------------------------------------------------------------


def read_detections(
    path: Path, *, resume: bool = False
) -> tuple[dict, dict[int, list[Detection]], int]:
    """Return the header, the candidates per frame and the size of the valid part.

    An interrupted run can leave half a line at the end. Only ``resume`` accepts it, outside the
    valid size, because ``detect`` then writes that frame again.
    """
    header: dict | None = None
    frames: dict[int, list[Detection]] = {}
    valid = 0
    with path.open("rb") as stream:
        for line in stream:
            if not line.endswith(b"\n"):
                if resume:
                    break
                raise ValueError(f"{path} ends with an incomplete line")
            where = f"{path}, line {1 + (header is not None) + len(frames)}"
            row = parse_json(line, where)
            if header is None:
                check_header(row, where)
                header = row
            else:
                index = whole(need(row, "frame", where), 1, header["frame_count"], "frame")
                if index != len(frames) + 1:
                    raise ValueError(f"Frames out of sequence in {path}: {index}")
                candidates = need(row, "candidates", where)
                if not isinstance(candidates, list):
                    raise ValueError(f"The candidates of {where} must be a list")
                frames[index] = [read_candidate(values, header, where) for values in candidates]
            valid += len(line)
    if header is None:
        raise ValueError(f"No header in {path}")
    return header, frames, valid


def read_complete(path: Path) -> tuple[dict, dict[int, list[Detection]]]:
    """Read detections that must cover the whole video."""
    header, frames, _ = read_detections(path)
    if len(frames) != header["frame_count"]:
        raise ValueError(f"{path} has {len(frames)} of {header['frame_count']} frames")
    return header, frames


def unpack(archive: Path, names: Sequence[str], folder: Path) -> list[Path]:
    """Take exactly ``names`` out of ``archive``, after checking the contents of all of them."""
    targets = [folder / name for name in names]
    for target in targets:
        if target.exists():
            raise ValueError(f"{target} already exists")
    with zipfile.ZipFile(archive) as source, tempfile.TemporaryDirectory(dir=folder) as temporary:
        found = [item.filename for item in source.infolist()]
        if sorted(found) != sorted(names):
            raise ValueError(f"{archive} must have only {sorted(names)}, found {sorted(found)}")
        checked = []
        for name in names:
            with source.open(name) as stream:
                # The size in the zip index can be false: limit what is really read.
                content = stream.read(MAX_UNPACKED_BYTES + 1)
            if len(content) > MAX_UNPACKED_BYTES:
                raise ValueError(f"{name} is larger than {MAX_UNPACKED_BYTES} bytes")
            path = Path(temporary) / name
            path.write_bytes(content)
            read_complete(path)
            checked.append(path)
        for path, target in zip(checked, targets, strict=True):
            path.rename(target)
    return targets


def run_unpack(args: argparse.Namespace) -> int:
    names = [f"{clip}.deteccoes.jsonl" for clip in args.clips]
    if any(Path(name).name != name or "\\" in name or ":" in name for name in names):
        raise ValueError("--clips takes names, not paths")
    for path in unpack(args.archive, names, args.output_dir):
        print(path)
    return 0


def detect(
    video: Path,
    output: Path,
    header: dict,
    find: Callable[[np.ndarray], Sequence[Detection]],
    *,
    limit: int | None = None,
    progress_every: int = 100,
) -> list[float]:
    """Append the candidates of each frame to ``output``; return the seconds per new frame."""
    # Compare what a reader would see: JSON turns tuples into lists.
    header = json.loads(json.dumps(header))
    done = 0
    if output.exists():
        saved, frames, valid = read_detections(output, resume=True)
        if saved != header:
            changed = sorted(k for k in saved | header if saved.get(k) != header.get(k))
            raise ValueError(f"{output} is from another run; different fields: {changed}")
        done = len(frames)
        with output.open("r+b") as stream:
            stream.truncate(valid)
    else:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(json.dumps(header).encode() + b"\n")

    mask = frame_mask(header)
    mask.validate(header["width"], header["height"])
    seconds: list[float] = []
    with output.open("ab") as stream, open_frames(video) as frames:
        for index, frame in frames:
            if limit is not None and index > limit:
                break
            if index <= done:
                continue
            start = time.perf_counter()
            candidates = find(mask.apply(frame) if mask.roi is not None else frame)
            seconds.append(time.perf_counter() - start)
            row = {"frame": index, "candidates": [[*d.xyxy_px, d.confidence] for d in candidates]}
            stream.write(json.dumps(row).encode() + b"\n")
            stream.flush()
            if progress_every and index % progress_every == 0:
                mean = statistics.fmean(seconds)
                print(f"frame {index}/{header['frame_count']}, {mean:.2f} s/frame", flush=True)
    return seconds


def run_detect(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    metadata = inspect_video(args.video)
    if not args.ball_model.is_file():
        raise FileNotFoundError(f"Ball model weights not found: {args.ball_model}")

    import torch
    import ultralytics

    model = load_ultralytics_detector(str(args.ball_model))
    header = {
        "version": FORMAT_VERSION,
        "video_sha256": sha256_file(args.video),
        "width": metadata.width,
        "height": metadata.height,
        "frame_count": metadata.reported_frame_count,
        "ball_model_sha256": sha256_file(args.ball_model),
        "roi": args.roi and [args.roi.left, args.roi.top, args.roi.right, args.roi.bottom],
        "detection": asdict(config.detection),
        "device": args.device,
        "versions": {
            "python": platform.python_version(),
            "torch": torch.__version__,
            "ultralytics": ultralytics.__version__,
        },
    }
    seconds = detect(
        args.video,
        args.output,
        header,
        lambda frame: detect_ball_candidates(model, frame, config.detection, device=args.device),
        limit=args.limit,
        progress_every=args.progress_every,
    )
    # The first call also prepares the model.
    if len(seconds) > 1:
        median = statistics.median(seconds[1:])
        total = median * metadata.reported_frame_count / 60
        print(f"{len(seconds)} frames, median {median:.2f} s/frame, whole clip {total:.0f} min")
    return 0


# --- score ----------------------------------------------------------------------------


def load_marks(path: Path) -> tuple[dict, dict[int, tuple[Point | None, str]], int]:
    """Read an annotation-tool export: 1-based frame -> (ball centre, visibility).

    Also return how many frames are marked as blurred or occluded without a point; they cannot
    be scored.
    """
    payload = parse_json(path.read_text(encoding="utf-8"), path)
    whole(need(payload, "version", path), FORMAT_VERSION, FORMAT_VERSION, f"version of {path}")
    source, rows = need(payload, "source", path), need(payload, "rows", path)
    check_video(source, "sha256", f"source of {path}")
    if not isinstance(rows, list):
        raise ValueError(f"The rows of {path} must be a list")
    marks: dict[int, tuple[Point | None, str]] = {}
    seen: set[int] = set()
    without_point = 0
    for row in rows:
        frame = whole(need(row, "frame", path), 1, source["frame_count"], "frame")
        x, y, visibility = (need(row, name, path) for name in ("x", "y", "visibility"))
        if frame in seen:
            raise ValueError(f"Frame {frame} is marked twice")
        seen.add(frame)
        if visibility is not None and visibility not in VISIBILITIES:
            raise ValueError(f"Unknown visibility in frame {frame}: {visibility!r}")
        if x is None and y is None:
            if visibility == "visible":
                raise ValueError(f"Frame {frame} is marked as visible without a point")
            if visibility == "absent":
                marks[frame] = None, visibility
            elif visibility is not None:
                without_point += 1
            continue
        point = number(x, f"x of frame {frame}"), number(y, f"y of frame {frame}")
        if visibility in (None, "absent"):
            raise ValueError(f"Frame {frame} has a point but no ball: {visibility!r}")
        if not (0 <= point[0] < source["width"] and 0 <= point[1] < source["height"]):
            raise ValueError(f"The point of frame {frame} is outside the image: {point}")
        marks[frame] = point, visibility
    if not marks:
        raise ValueError(f"No marks in {path}")
    return source, marks, without_point


def centre(detection: Detection) -> Point:
    return anchor_point(detection.xyxy_px, detection.class_name)


def pipeline_choice(
    frame: int, candidates: Sequence[Detection], header: Mapping[str, Any], pitch: PitchFilter
) -> Detection | None:
    """Same filters and choice as ``pipeline.py`` for the dedicated ball model."""
    if not pitch.is_frame_calibrated(frame):
        return None
    mask, accept = frame_mask(header), pitch.make_ball_candidate_filter()
    return select_ball(
        candidates,
        candidate_filter=lambda det: (
            _is_usable_anchor(det.xyxy_px, det.class_name, header["width"], header["height"], mask)
            and accept(frame, det)
        ),
    )


def load_tracking(
    path: Path, summary_path: Path, camera: Mapping[str, Any], calibration: CameraCalibration
) -> dict:
    """Read a tracking file and check that it is from the run and video of the calibration.

    The tracking file has no hash of its video. The run's summary has the hash of the tracking
    file, and its totals and method must match the calibration.
    """
    content = path.read_bytes()
    payload = parse_json(content, path)
    summary = parse_json(summary_path.read_bytes(), summary_path)
    if need(need(summary, "export", summary_path), "sha256", summary_path) != (
        hashlib.sha256(content).hexdigest()
    ):
        raise ValueError(f"{summary_path} is from another run: the hash of {path} is different")
    speed = need(need(summary, "export_rules", summary_path), "max_ball_speed_kmh", summary_path)
    result = validate_payload(payload, max_ball_speed_kmh=speed)
    if not result.is_valid:
        raise ValueError(f"Invalid tracking file {path}: {result.errors[0].format()}")

    video = need(camera, "video", "the calibration")
    info = payload["match_info"]
    calibrated = sum(matrix is not None for matrix in calibration.matrices.values())
    lens = calibration.lens
    for name, found, expected in (
        ("video name", info["video_name"], need(video, "filename", "the calibration")),
        ("frame rate", info["frame_rate"], need(video, "fps", "the calibration")),
        ("resolution", info["resolution"], {"width": lens.width, "height": lens.height}),
        ("frames", len(payload["frames"]), len(calibration.matrices)),
        ("calibrated frames", need(summary, "calibrated_frames", summary_path), calibrated),
        (
            "fixed camera",
            need(summary, "calibration_kind", summary_path) == "fixed_camera",
            calibration.fixed_camera,
        ),
    ):
        if found != expected:
            raise ValueError(
                f"{path} and the calibration are from different runs: "
                f"{name} is {found!r} and {expected!r}"
            )
    return payload


def exported_points(
    payload: Mapping[str, Any], calibration: CameraCalibration
) -> tuple[dict[int, Point], int]:
    """Ball of each exported frame in pixels, and how many sit on the pitch boundary.

    The export pulls a ball just outside the pitch to its boundary, so those pixels are wrong
    by up to the pitch margin.
    """
    points: dict[int, Point] = {}
    on_boundary = 0
    for frame in payload["frames"]:
        for entity in frame["entities"]:
            if entity["type"] != "ball":
                continue
            index = frame["frame_id"]
            matrix = calibration.matrices.get(index)
            if matrix is None:
                raise ValueError(f"Exported ball in frame {index}, which has no calibration")
            x, y = entity["x"], entity["y"]
            on_boundary += x in (0, FIELD_LENGTH) or y in (0, FIELD_WIDTH)
            u, v, w = np.linalg.inv(matrix) @ (x, y, 1.0)
            pixel = calibration.lens.distort(np.array([[u / w, v / w]]))[0]
            points[index] = float(pixel[0]), float(pixel[1])
    return points, on_boundary


def runs(frames: Sequence[int], bad: Callable[[int], bool]) -> list[tuple[int, int]]:
    """Consecutive frames where ``bad`` holds, as (first, last), longest first."""
    found: list[tuple[int, int]] = []
    for frame in sorted(frames):
        if not bad(frame):
            continue
        if found and found[-1][1] == frame - 1:
            found[-1] = found[-1][0], frame
        else:
            found.append((frame, frame))
    return sorted(found, key=lambda run: (run[0] - run[1], run[0]))


def ratio(part: int, whole: int) -> float | None:
    return part / whole if whole else None


def summarize(
    marks: Marks,
    points: Mapping[int, Point],
    *,
    tolerances: Sequence[float] = TOLERANCES_PX,
    far: float = FAR_PX,
) -> dict:
    """Coverage and precision of one ball per frame. A detection in an absent frame is wrong."""
    with_ball = [f for f, (point, _) in marks.items() if point is not None]
    detected = [f for f in marks if f in points]
    errors = {f: math.dist(marks[f][0], points[f]) for f in with_ball if f in points}
    values = sorted(errors.values())
    hits = {t: sum(e <= t for e in values) for t in tolerances}
    return {
        "frames_with_ball": len(with_ball),
        "detected": len(detected),
        "without_detection": len(with_ball) - len(errors),
        "detected_in_absent_frames": len(detected) - len(errors),
        "recall": {f"{t:g}": ratio(hits[t], len(with_ball)) for t in tolerances},
        "precision": {f"{t:g}": ratio(hits[t], len(detected)) for t in tolerances},
        "far_px": far,
        "far_from_ball": sum(e > far for e in values) + len(detected) - len(errors),
        "error_px": {
            name: float(np.percentile(values, q)) if values else None
            for name, q in (("p50", 50), ("p75", 75), ("p90", 90), ("p95", 95), ("max", 100))
        },
        "error_histogram_px": {
            f"{low}-{high}": sum(low <= e < high for e in values)
            for low, high in pairwise(ERROR_BINS_PX)
        },
    }


def stage_report(marks: Marks, points: Mapping[int, Point], *, top: int = 8) -> dict:
    groups = {"all": marks}
    for name in VISIBILITIES:
        group = {f: mark for f, mark in marks.items() if mark[1] == name}
        if group:
            groups[name] = group
    with_ball = [f for f, (point, _) in marks.items() if point is not None]
    tolerance = max(TOLERANCES_PX)

    def describe(first: int, last: int) -> dict:
        frames = range(first, last + 1)
        return {
            "first": first,
            "last": last,
            "frames": len(frames),
            "without_detection": sum(f not in points for f in frames),
            "visibility": dict(Counter(marks[f][1] for f in frames)),
        }

    lost = runs(
        with_ball, lambda f: f not in points or math.dist(marks[f][0], points[f]) > tolerance
    )
    return {
        **{name: summarize(group, points) for name, group in groups.items()},
        "lost_tolerance_px": tolerance,
        "longest_lost": [describe(*run) for run in lost[:top]],
    }


def score(
    marks: Marks,
    *,
    header: Mapping[str, Any] | None = None,
    candidates: Mapping[int, Sequence[Detection]] | None = None,
    pitch: PitchFilter | None = None,
    exported: Mapping[int, Point] | None = None,
    allow_partial: bool = False,
) -> dict:
    """Report each available stage on the same marked frames.

    Detections of only part of the video are refused, unless ``allow_partial``; every stage then
    uses only the processed frames and the report says so.
    """
    report: dict[str, Any] = {"marked_frames": len(marks)}
    if candidates is not None:
        total, marked = header["frame_count"], len(marks)
        if len(candidates) != total and not allow_partial:
            raise ValueError(
                f"The detections cover {len(candidates)} of {total} frames; "
                "finish them or pass --allow-partial"
            )
        marks = {f: mark for f, mark in marks.items() if f in candidates}
        if not marks:
            raise ValueError("No marked frame has detections")
        report |= {
            "marked_frames": len(marks),
            "partial": len(candidates) != total,
            "processed_frames": len(candidates),
            "marks_not_processed": marked - len(marks),
        }
    report["stages"] = {}
    stages = report["stages"]
    if candidates is not None:
        closest = {}
        for f, (point, _) in marks.items():
            if candidates[f] and point is None:
                closest[f] = centre(candidates[f][0])
            elif candidates[f]:
                closest[f] = min(
                    map(centre, candidates[f]), key=lambda pixel, ball=point: math.dist(pixel, ball)
                )
        stages["ceiling"] = stage_report(marks, closest)
        raw = {f: ball for f in marks if (ball := select_ball(candidates[f])) is not None}
        stages["raw"] = stage_report(marks, {f: centre(ball) for f, ball in raw.items()})
        report["candidates_per_frame"] = dict(
            sorted(Counter(len(candidates[f]) for f in marks).items())
        )
        sides = [
            max(ball.xyxy_px[2] - ball.xyxy_px[0], ball.xyxy_px[3] - ball.xyxy_px[1])
            for f, ball in raw.items()
            if marks[f][0] is not None and math.dist(marks[f][0], centre(ball)) <= 10
        ]
        report["ball_box_side_px"] = (
            {f"p{q}": float(np.percentile(sides, q)) for q in (5, 50, 95)} if sides else None
        )
        if pitch is not None:
            chosen = {f: pipeline_choice(f, candidates[f], header, pitch) for f in marks}
            stages["filtered"] = stage_report(
                marks, {f: centre(ball) for f, ball in chosen.items() if ball is not None}
            )
    if exported is not None:
        stages["exported"] = stage_report(marks, exported)
    if pitch is not None:
        report["calibrated_frames"] = sum(pitch.is_frame_calibrated(f) for f in marks)
    return report


def format_table(report: Mapping[str, Any]) -> str:
    def percent(value: float | None) -> str:
        return "-" if value is None else f"{100 * value:.1f}"

    names = [f"{t:g}" for t in TOLERANCES_PX]
    limits = "/".join(names)
    lines = [
        f"| Stage | Marks | Frames | Recall % @{limits} | Precision % @{limits} "
        f"| No detection | Far (>{FAR_PX:g} px) | Error p50/p95 px |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for stage, groups in report["stages"].items():
        for group in ("all", *VISIBILITIES):
            if group not in groups:
                continue
            row = groups[group]
            error = row["error_px"]
            spread = "-" if error["p50"] is None else f"{error['p50']:.1f}/{error['p95']:.1f}"
            lines.append(
                f"| {stage} | {group} | {row['frames_with_ball']} "
                f"| {' / '.join(percent(row['recall'][t]) for t in names)} "
                f"| {' / '.join(percent(row['precision'][t]) for t in names)} "
                f"| {row['without_detection']} | {row['far_from_ball']} | {spread} |"
            )
    return "\n".join(lines)


def run_score(args: argparse.Namespace) -> int:
    if args.detections is None and args.tracking_json is None:
        raise ValueError("Pass --detections, --tracking-json or both")
    if args.tracking_json is not None and args.calibration is None:
        raise ValueError("--tracking-json needs the --calibration of the same run")
    source, marks, without_point = load_marks(args.marks)
    header = candidates = pitch = exported = None
    on_boundary = None
    if args.detections is not None:
        header, candidates, _ = read_detections(args.detections)
        saved = tuple(header[k] for k in ("video_sha256", "width", "height", "frame_count"))
        if saved != tuple(source[k] for k in ("sha256", "width", "height", "frame_count")):
            raise ValueError("The marks and the detections are from different videos")
    if args.calibration is not None:
        content = args.calibration.read_bytes()
        camera = parse_json(content, args.calibration)
        if camera.get("video_sha256") != source["sha256"]:
            raise ValueError("The marks and the calibration are from different videos")
        calibration = load_camera_calibration(args.calibration, content=content)
        if len(calibration.matrices) != source["frame_count"]:
            raise ValueError("The calibration does not cover the frames of the marked video")
        pitch = PitchFilter(calibration, pitch_config=load_config(args.config).pitch)
        pitch.validate_resolution(source["width"], source["height"])
        if args.tracking_json is not None:
            summary = args.summary_json or args.tracking_json.with_name("summary.json")
            tracking = load_tracking(args.tracking_json, summary, camera, calibration)
            exported, on_boundary = exported_points(tracking, calibration)
    unmarked = source["frame_count"] - len(marks) - without_point
    report = {
        "video_frames": source["frame_count"],
        "frames_without_mark": unmarked,
        "marks_without_point": without_point,
        **score(
            marks,
            header=header,
            candidates=candidates,
            pitch=pitch,
            exported=exported,
            allow_partial=args.allow_partial,
        ),
    }
    if on_boundary is not None:
        report["exported_on_pitch_boundary"] = on_boundary
    print(
        f"{report['marked_frames']} of {report['video_frames']} frames scored; {unmarked} without "
        f"a mark, {without_point} marked without a point, "
        f"{report.get('marks_not_processed', 0)} marked but not processed"
    )
    if report.get("partial"):
        print("PARTIAL: these numbers are not of the whole video")
    print(format_table(report))
    if args.output is not None:
        args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = parser.add_subparsers(dest="command", required=True)

    find = commands.add_parser("detect", help="save every ball candidate of a video")
    find.add_argument("--video", type=Path, required=True)
    find.add_argument("--ball-model", type=Path, required=True)
    find.add_argument("--roi", type=parse_roi, help="useful area: left,top,right,bottom")
    find.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    find.add_argument("--device", default="cpu")
    find.add_argument("--limit", type=int, help="stop after this frame, to measure the time")
    find.add_argument("--progress-every", type=int, default=100)
    find.add_argument("--output", type=Path, required=True, help="JSON lines file")
    find.set_defaults(run=run_detect)

    extract = commands.add_parser("unpack", help="take the detections out of the Colab zip")
    extract.add_argument("--archive", type=Path, required=True)
    extract.add_argument("--clips", nargs="+", required=True, help="video names, no extension")
    extract.add_argument("--output-dir", type=Path, required=True)
    extract.set_defaults(run=run_unpack)

    compare = commands.add_parser("score", help="compare the marks with the detections")
    compare.add_argument("--marks", type=Path, required=True, help="annotation-tool JSON export")
    compare.add_argument("--detections", type=Path, help="file written by detect")
    compare.add_argument("--calibration", type=Path, help="camera_calibration.json of a run")
    compare.add_argument("--tracking-json", type=Path, help="tracking.json of the same run")
    compare.add_argument("--summary-json", type=Path, help="default: summary.json beside it")
    compare.add_argument(
        "--allow-partial", action="store_true", help="score detections of part of the video"
    )
    compare.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    compare.add_argument("--output", type=Path, help="JSON report")
    compare.set_defaults(run=run_score)

    args = parser.parse_args(argv)
    try:
        return args.run(args)
    except (OSError, ValueError, zipfile.BadZipFile) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
