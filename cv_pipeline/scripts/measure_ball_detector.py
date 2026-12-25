"""Measure the ball detector of the pipeline against hand-marked ball pixels (TA-155).

Inputs and outputs stay outside the repository.

* ``detect`` reads the video in sequence, calls the pipeline's ball detector on each frame
  and saves every candidate, one JSON line per frame. It resumes an interrupted file.
* ``score`` compares the marks with those candidates and, optionally, with the ball of an
  exported ``tracking.json``, projected back to pixels. It loads no model and no video.

Stages of ``score``:

* ``ceiling``: the candidate closest to the mark (what a perfect choice would get);
* ``raw``: the most confident candidate, before any filter;
* ``filtered``: the choice of the pipeline, after the useful area and the pitch filter;
* ``exported``: the ball of ``tracking.json``, after the export rules.
"""

from __future__ import annotations

import argparse
import json
import math
import platform
import statistics
import sys
import time
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict
from itertools import pairwise
from pathlib import Path
from typing import Any

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from _inputs import sha256_file

from ball_detector import detect_ball_candidates, select_ball
from camera_motion import CameraCalibration, load_camera_calibration
from config import load_config
from field_model import FIELD_LENGTH, FIELD_WIDTH
from models import Detection
from pitch_filter import PitchFilter, anchor_point
from track_video import _is_usable_anchor, load_ultralytics_detector
from video_io import FrameMask, PixelRect, inspect_video, open_frames

DEFAULT_CONFIG = Path(__file__).resolve().parents[1] / "configs" / "pipeline.default.json"
TOLERANCES_PX = (5.0, 10.0, 20.0)
FAR_PX = 50.0
ERROR_BINS_PX = (0, 2, 5, 10, 20, 50, 100, math.inf)
VISIBILITIES = ("visible", "blurred", "occluded", "absent")

Point = tuple[float, float]


def parse_roi(text: str) -> PixelRect:
    try:
        return PixelRect(*(int(value) for value in text.split(",")))
    except (TypeError, ValueError) as error:
        raise argparse.ArgumentTypeError(f"expected left,top,right,bottom: {error}") from error


def frame_mask(header: Mapping[str, Any]) -> FrameMask:
    roi = header["roi"]
    return FrameMask.from_rects(None if roi is None else PixelRect(*roi))


# --- detect ---------------------------------------------------------------------------


def read_detections(path: Path) -> tuple[dict, dict[int, list[Detection]], int]:
    """Return the header, the candidates per frame and the size of the valid part.

    An interrupted run can leave half a line at the end; it is not part of the valid size.
    """
    header: dict | None = None
    frames: dict[int, list[Detection]] = {}
    valid = 0
    with path.open("rb") as stream:
        for line in stream:
            if not line.endswith(b"\n"):
                break
            row = json.loads(line)
            if header is None:
                header = row
            else:
                if row["frame"] != len(frames) + 1:
                    raise ValueError(f"Frames out of sequence in {path}: {row['frame']}")
                frames[row["frame"]] = [
                    Detection(tuple(box), "ball", score, "ball_model")
                    for *box, score in row["candidates"]
                ]
            valid += len(line)
    if header is None:
        raise ValueError(f"No header in {path}")
    return header, frames, valid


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
        saved, frames, valid = read_detections(output)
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
        "version": 1,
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


def load_marks(path: Path) -> tuple[dict, dict[int, tuple[Point | None, str]]]:
    """Read an annotation-tool export: 1-based frame -> (ball centre, visibility)."""
    payload = json.loads(path.read_text(encoding="utf-8"))
    marks: dict[int, tuple[Point | None, str]] = {}
    for row in payload["rows"]:
        frame, visibility = row["frame"], row["visibility"]
        if visibility is None:  # Frame without a mark.
            continue
        if visibility not in VISIBILITIES:
            raise ValueError(f"Unknown visibility in frame {frame}: {visibility!r}")
        if frame in marks:
            raise ValueError(f"Frame {frame} is marked twice")
        if visibility == "absent":
            marks[frame] = None, visibility
        elif row["x"] is None or row["y"] is None:
            continue  # Marked as blurred or occluded, but without a point.
        else:
            marks[frame] = (float(row["x"]), float(row["y"])), visibility
    if not marks:
        raise ValueError(f"No marks in {path}")
    return payload["source"], marks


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


def exported_points(path: Path, calibration: CameraCalibration) -> tuple[dict[int, Point], int]:
    """Ball of each exported frame in pixels, and how many sit on the pitch boundary.

    The export pulls a ball just outside the pitch to its boundary, so those pixels are wrong
    by up to the pitch margin.
    """
    points: dict[int, Point] = {}
    on_boundary = 0
    for frame in json.loads(path.read_text(encoding="utf-8"))["frames"]:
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
    marks: Mapping[int, tuple[Point | None, str]],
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


def stage_report(
    marks: Mapping[int, tuple[Point | None, str]], points: Mapping[int, Point], *, top: int = 8
) -> dict:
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
    marks: Mapping[int, tuple[Point | None, str]],
    *,
    header: Mapping[str, Any] | None = None,
    candidates: Mapping[int, Sequence[Detection]] | None = None,
    pitch: PitchFilter | None = None,
    exported: Mapping[int, Point] | None = None,
) -> dict:
    """Report each available stage on the frames that have a mark and were processed."""
    if candidates is not None:
        marks = {f: mark for f, mark in marks.items() if f in candidates}
        if not marks:
            raise ValueError("No marked frame has detections")
    report: dict[str, Any] = {"marked_frames": len(marks), "stages": {}}
    stages = report["stages"]
    if candidates is not None:
        closest = {}
        for f, (point, _) in marks.items():
            if candidates[f] and point is not None:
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
    source, marks = load_marks(args.marks)
    header = candidates = pitch = exported = None
    on_boundary = None
    if args.detections is not None:
        header, candidates, _ = read_detections(args.detections)
        if header["video_sha256"] != source["sha256"]:
            raise ValueError("The marks and the detections are from different videos")
    if args.calibration is not None:
        content = args.calibration.read_bytes()
        if json.loads(content).get("video_sha256") != source["sha256"]:
            raise ValueError("The marks and the calibration are from different videos")
        calibration = load_camera_calibration(args.calibration, content=content)
        pitch = PitchFilter(calibration, pitch_config=load_config(args.config).pitch)
        pitch.validate_resolution(source["width"], source["height"])
        if args.tracking_json is not None:
            exported, on_boundary = exported_points(args.tracking_json, calibration)
    report = score(marks, header=header, candidates=candidates, pitch=pitch, exported=exported)
    if on_boundary is not None:
        report["exported_on_pitch_boundary"] = on_boundary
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

    compare = commands.add_parser("score", help="compare the marks with the detections")
    compare.add_argument("--marks", type=Path, required=True, help="annotation-tool JSON export")
    compare.add_argument("--detections", type=Path, help="file written by detect")
    compare.add_argument("--calibration", type=Path, help="camera_calibration.json of a run")
    compare.add_argument("--tracking-json", type=Path, help="tracking.json of the same run")
    compare.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    compare.add_argument("--output", type=Path, help="JSON report")
    compare.set_defaults(run=run_score)

    args = parser.parse_args(argv)
    try:
        return args.run(args)
    except (OSError, ValueError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
