"""Annotated video from a pipeline result (TA-128).

Reads the contract-v1 ``tracking.json``, the per-frame camera calibration of the
same run and the original clip. No model is loaded. Positions in metres are
projected back onto each frame; possession comes from the Java Core.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Mapping, Sequence
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import cv2
import numpy as np

from camera_motion import CameraCalibration, load_camera_calibration, visible_pixels
from keyframes import sha256_file
from possession_timeline import Possession, possession_timeline
from repeated_frames import check_original_rate, load_frame_map
from video_io import FrameMask, open_frames


def _bgr(hex_colour: str) -> tuple[int, int, int]:
    return tuple(int(hex_colour[i : i + 2], 16) for i in (5, 3, 1))


TEAM_COLOURS = {1: _bgr("#4C8DFF"), 2: _bgr("#F2A93B")}
NEUTRAL = (235, 235, 235)
REFEREE = (150, 150, 150)
PANEL = (24, 20, 18)
PLAYER_RADIUS_METRES = 0.8
BALL_RADIUS_PIXELS = 11
TRAIL_SECONDS = 1.5
FONT = cv2.FONT_HERSHEY_SIMPLEX
_CIRCLE = np.linspace(0.0, 2.0 * np.pi, 33)
_NO_MASK = FrameMask()
VIDEO_SUFFIXES = (".mp4", ".m4v", ".mov", ".avi", ".mkv")


def _read_object(path: Path, label: str) -> dict:
    """Read a JSON file whose root must be an object."""
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as error:
        raise ValueError(f"The {label} is not valid JSON: {path} ({error})") from error
    if not isinstance(document, dict):
        raise ValueError(f"The {label} must be a JSON object: {path}")
    return document


def load_tracking(path: str | Path) -> tuple[float, dict[int, list[dict]]]:
    """Return ``(frame_rate, {frame_id: entities})`` of a contract-v1 document."""
    document = _read_object(Path(path), "tracking result")
    try:
        frame_rate = float(document["match_info"]["frame_rate"])
        frames = {frame["frame_id"]: frame["entities"] for frame in document["frames"]}
    except (KeyError, TypeError) as error:
        raise ValueError(
            f"The tracking result is not a contract-v1 document: {path} (problem at {error})"
        ) from error
    if not (math.isfinite(frame_rate) and frame_rate > 0):
        raise ValueError(f"The tracking result has an invalid frame_rate: {path}")
    if not frames:
        raise ValueError(f"The tracking result has no frames: {path}")
    return frame_rate, frames


def find_calibration(run_dir: Path, explicit: Path | None) -> Path:
    """Pick the camera calibration and refuse one that did not produce this run."""
    path = explicit or run_dir / "work" / "camera_motion" / "camera_calibration.json"
    if not path.is_file():
        raise ValueError(
            f"Camera calibration not found: {path}. Pass --calibration with the "
            "camera_calibration.json used by the pipeline run."
        )
    payload = _read_object(path, "camera calibration")
    meta_path = run_dir / "work" / "checkpoint_meta.json"
    if meta_path.is_file():
        expected = _read_object(meta_path, "checkpoint metadata").get("calibration_sha256")
        if expected and expected not in (
            sha256_file(path),
            payload.get("calibration_manifest_sha256"),
        ):
            raise ValueError(f"{path} is not the calibration used by the run in {run_dir}")
    return path


def load_calibration(path: Path, video_path: Path) -> CameraCalibration:
    """``load_camera_calibration`` with a readable message for a malformed file."""
    try:
        return load_camera_calibration(path, video_path=video_path)
    except KeyError as error:
        raise ValueError(f"The camera calibration has no field {error}: {path}") from error
    except (TypeError, AttributeError) as error:
        raise ValueError(f"The camera calibration is malformed: {path} ({error})") from error


def check_outputs(output: Path, stills: Sequence[int], inputs: Sequence[Path]) -> None:
    """Refuse an unusable output, or one that is an input under any name.

    ``samefile`` also catches hard links, symbolic links and other spellings.
    """
    if output.is_dir() or output.suffix.lower() not in VIDEO_SUFFIXES:
        raise ValueError(f"--output must be a video file ({', '.join(VIDEO_SUFFIXES)}): {output}")
    for target in (output, *(_still_path(output, index) for index in stills)):
        for source in inputs:
            if target.resolve() == source.resolve() or (
                target.exists() and source.exists() and os.path.samefile(target, source)
            ):
                raise ValueError(f"{target} would overwrite the input {source}")


def _still_path(output: Path, index: int) -> Path:
    return output.parent / f"{output.stem}_quadro_{index:06d}.jpg"


def frame_range(frames: Mapping[int, object], first: int, last: int | None) -> range:
    """Frames ``first..last`` clipped to the result; all of them must exist."""
    end = max(frames)
    last = end if last is None else min(last, end)
    if not 1 <= first <= last:
        raise ValueError(f"Nothing to render: it starts at frame {first}, the result ends at {end}")
    missing = next((i for i in range(first, last + 1) if i not in frames), None)
    if missing is not None:
        raise ValueError(f"The tracking result has no frame {missing}")
    return range(first, last + 1)


def to_pixels(calibration: CameraCalibration, frame_index: int, metres) -> list:
    """Pixel of each pitch point on this frame; None when it cannot be seen."""
    matrix = calibration.matrices.get(frame_index)
    if matrix is None or not len(metres):
        return [None] * len(metres)
    visible, pixels = visible_pixels(
        matrix, np.asarray(metres, dtype=np.float64), calibration.lens, _NO_MASK
    )
    return [
        (round(float(x)), round(float(y))) if seen else None
        for seen, (x, y) in zip(visible, pixels, strict=True)
    ]


def _ball(entities: Sequence[Mapping]) -> tuple[float, float] | None:
    return next(((e["x"], e["y"]) for e in entities if e["type"] == "ball"), None)


def trail_segments(
    frames: Mapping[int, Sequence[Mapping]],
    possession: Mapping[int, Possession],
    calibration: CameraCalibration,
    frame_index: int,
    length: int,
) -> list[tuple[tuple[int, int], tuple[int, int], int | None, float]]:
    """``(start, end, holder_team, recency)`` of the recent ball path on this frame.

    Past positions are projected with the current camera. A frame without a ball
    breaks the path: nothing is interpolated.
    """
    first = max(1, frame_index - length)
    indices = range(first, frame_index + 1)
    positions = {i: ball for i in indices if (ball := _ball(frames.get(i, ()))) is not None}
    pixels = dict(
        zip(positions, to_pixels(calibration, frame_index, list(positions.values())), strict=True)
    )
    segments = []
    for i in indices[1:]:
        start, end = pixels.get(i - 1), pixels.get(i)
        if start is None or end is None:
            continue
        holder = possession[i].holder_team if i in possession else None
        segments.append((start, end, holder, (i - first) / max(1, frame_index - first)))
    return segments


def percentages(possession: Possession) -> tuple[str, str]:
    """Shares of the attributed time, rounded as the desktop panel does."""
    first = Decimal(repr(possession.team_1_seconds))
    total = first + Decimal(repr(possession.team_2_seconds))
    if total <= 0:
        return "--", "--"
    share = (first * 100 / total).quantize(Decimal("0.1"), ROUND_HALF_UP)
    return tuple(f"{value}%".replace(".", ",") for value in (share, Decimal("100.0") - share))


def _text(image, text, origin, scale, colour, thickness=1) -> None:
    cv2.putText(image, text, origin, FONT, scale, colour, thickness, cv2.LINE_AA)


def _label(image, text: str, centre: tuple[int, int], colour, scale: float) -> None:
    (width, height), _ = cv2.getTextSize(text, FONT, scale, 1)
    left, top = centre[0] - width // 2 - 4, centre[1]
    corner = (left + width + 8, top + height + 8)
    cv2.rectangle(image, (left, top), corner, PANEL, -1)
    cv2.rectangle(image, (left, top), corner, colour, 1)
    _text(image, text, (left + 4, top + height + 4), scale, NEUTRAL)


def _draw_people(image, entities, calibration, frame_index, scale) -> None:
    people = [e for e in entities if e["type"] in ("player", "referee")]
    feet = to_pixels(calibration, frame_index, [(e["x"], e["y"]) for e in people])
    for entity, foot in zip(people, feet, strict=True):
        if foot is None:
            continue
        player = entity["type"] == "player"
        colour = TEAM_COLOURS.get(entity.get("team_id"), NEUTRAL) if player else REFEREE
        ring = np.c_[np.cos(_CIRCLE), np.sin(_CIRCLE)] * PLAYER_RADIUS_METRES
        outline = to_pixels(calibration, frame_index, np.add(ring, (entity["x"], entity["y"])))
        if all(point is not None for point in outline):
            cv2.polylines(image, [np.array(outline)], True, colour, 2 if player else 1, cv2.LINE_AA)
        if player:
            _label(image, str(entity["id"]), (foot[0], foot[1] + 8), colour, 0.55 * scale)


def _draw_scoreboard(
    image, possession: Possession, holder: int | None, notes: list[str], scale: float
) -> None:
    def px(value: float) -> int:
        return round(value * scale)

    width, height = px(620), px(150 + 28 * len(notes))
    left, top = (image.shape[1] - width) // 2, px(24)
    region = image[top : top + height, left : left + width]
    region[:] = cv2.addWeighted(region, 0.2, np.full_like(region, PANEL), 0.8, 0)
    _text(image, "POSSE DE BOLA", (left + px(220), top + px(28)), 0.65 * scale, NEUTRAL)
    shares = percentages(possession)
    seconds = (possession.team_1_seconds, possession.team_2_seconds)
    for team, offset in ((1, 20), (2, 340)):
        x = left + px(offset)
        colour = TEAM_COLOURS[team]
        cv2.rectangle(image, (x, top + px(46)), (x + px(18), top + px(64)), colour, -1)
        _text(image, f"TIME {team}", (x + px(28), top + px(64)), 0.75 * scale, NEUTRAL, 2)
        _text(image, shares[team - 1], (x, top + px(108)), 1.2 * scale, colour, 2)
        _text(
            image,
            f"{seconds[team - 1]:.1f} s".replace(".", ","),
            (x + px(170), top + px(108)),
            0.7 * scale,
            NEUTRAL,
        )
    _text(
        image,
        f"com a bola: {f'TIME {holder}' if holder else '--'}",
        (left + px(20), top + px(138)),
        0.65 * scale,
        TEAM_COLOURS.get(holder, NEUTRAL),
    )
    for line, note in enumerate(notes, start=1):
        _text(image, note, (left + px(20), top + px(138 + 28 * line)), 0.65 * scale, NEUTRAL)


def annotate_frame(
    image: np.ndarray,
    frame_index: int,
    frames: Mapping[int, Sequence[Mapping]],
    possession: Mapping[int, Possession],
    calibration: CameraCalibration,
    trail_length: int,
) -> np.ndarray:
    """Draw one frame in place and return it."""
    scale = image.shape[1] / 1920
    entities = frames[frame_index]
    ball = _ball(entities)
    # The core keeps the holder through short detection gaps; do not show one without a ball.
    holder = None if ball is None else possession[frame_index].holder_team
    notes = []
    if calibration.matrices.get(frame_index) is None:
        notes.append("sem mapa do campo neste quadro")
    else:
        for start, end, team, recency in trail_segments(
            frames, possession, calibration, frame_index, trail_length
        ):
            colour = TEAM_COLOURS.get(team, NEUTRAL)
            cv2.line(image, start, end, colour, max(1, round(6 * recency * scale)), cv2.LINE_AA)
        _draw_people(image, entities, calibration, frame_index, scale)
        if ball is None:
            notes.append("sem bola neste quadro")
        elif (pixel := to_pixels(calibration, frame_index, [ball])[0]) is not None:
            radius = max(3, round(BALL_RADIUS_PIXELS * scale))
            cv2.circle(image, pixel, radius + 2, PANEL, 2, cv2.LINE_AA)
            cv2.circle(image, pixel, radius, TEAM_COLOURS.get(holder, NEUTRAL), 2, cv2.LINE_AA)
    _draw_scoreboard(image, possession[frame_index], holder, notes, scale)
    return image


def _verify_video_decodes(path: Path, expected_frames: int) -> bool:
    """Return True only when ``path`` decodes cleanly with ``expected_frames`` frames."""
    if not path.is_file() or path.stat().st_size == 0:
        return False
    capture = cv2.VideoCapture(str(path))
    if not capture.isOpened():
        capture.release()
        return False
    decoded = 0
    try:
        while True:
            ok, frame = capture.read()
            if not ok or frame is None:
                break
            decoded += 1
    finally:
        capture.release()
    return decoded == expected_frames


def publish_video(staged: Path, output: Path, *, expected_frames: int | None = None) -> None:
    """Publish the H.264 MP4 if available, or keep the completed OpenCV export."""
    if output.suffix.lower() not in {".mp4", ".m4v"}:
        if expected_frames is not None and not _verify_video_decodes(staged, expected_frames):
            raise RuntimeError(
                f"Encoded video failed decode/frame-count verification "
                f"(expected {expected_frames} frames): {output}"
            )
        staged.replace(output)
        return

    ffmpeg = shutil.which("ffmpeg")
    encoded = staged.parent / "h264.mp4"
    reason = "FFmpeg was not found on PATH"
    if ffmpeg is not None:
        try:
            result = subprocess.run(
                [
                    ffmpeg,
                    "-nostdin",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-y",
                    "-i",
                    str(staged),
                    "-map",
                    "0:v:0",
                    "-an",
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    "-movflags",
                    "+faststart",
                    "-f",
                    "mp4",
                    str(encoded),
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                text=True,
                errors="replace",
                check=False,
            )
            if result.returncode == 0 and encoded.is_file() and encoded.stat().st_size:
                if expected_frames is None or _verify_video_decodes(encoded, expected_frames):
                    encoded.replace(output)
                    return
                reason = (
                    f"FFmpeg H.264 output failed decode/frame-count verification "
                    f"(expected {expected_frames} frames)"
                )
            else:
                diagnostics = result.stderr.strip().splitlines()
                reason = (
                    diagnostics[0]
                    if diagnostics
                    else f"FFmpeg exited with status {result.returncode}"
                )
        except OSError as error:
            reason = str(error)

    if expected_frames is not None and not _verify_video_decodes(staged, expected_frames):
        raise RuntimeError(
            f"Encoded video failed decode/frame-count verification "
            f"(expected {expected_frames} frames): {output}"
        )

    print(
        f"Warning: {reason}. Saved MPEG-4 Part 2 (mp4v), which WebView2 may not play. "
        "Use an FFmpeg build with libx264 for H.264 playback.",
        file=sys.stderr,
    )
    staged.replace(output)


def render(
    video_path: Path,
    frames: Mapping[int, Sequence[Mapping]],
    possession: Mapping[int, Possession],
    calibration: CameraCalibration,
    output: Path,
    *,
    frame_rate: float,
    first: int = 1,
    last: int | None = None,
    stills: Sequence[int] = (),
) -> int:
    """Write frames ``first..last`` to ``output`` and return how many were written."""
    selected = frame_range(frames, first, last)
    first, last = selected[0], selected[-1]
    check_outputs(output, stills, [video_path])
    missing = next((i for i in selected if i not in possession), None)
    if missing is not None:
        raise ValueError(f"The possession timeline has no frame {missing}")
    output.parent.mkdir(parents=True, exist_ok=True)
    trail_length = round(TRAIL_SECONDS * frame_rate)
    with tempfile.TemporaryDirectory(prefix=".annotated-", dir=output.parent) as directory:
        staged = Path(directory) / f"opencv{output.suffix}"
        writer = None
        written = 0
        try:
            with open_frames(video_path) as video:
                for index, image in video:
                    if index < first:
                        continue
                    if index > last:
                        break
                    height, width = image.shape[:2]
                    if (width, height) != (calibration.lens.width, calibration.lens.height):
                        raise ValueError("The video resolution differs from the calibration")
                    if writer is None:
                        writer = cv2.VideoWriter(
                            str(staged),
                            cv2.VideoWriter_fourcc(*"mp4v"),
                            frame_rate,
                            (width, height),
                        )
                        if not writer.isOpened():
                            raise RuntimeError(f"OpenCV could not create {output}")
                    annotate_frame(image, index, frames, possession, calibration, trail_length)
                    writer.write(image)
                    if index in stills:
                        still = _still_path(output, index)
                        if not cv2.imwrite(str(still), image):
                            raise RuntimeError(f"OpenCV could not write {still}")
                    written += 1
        finally:
            if writer is not None:
                writer.release()
        if written != last - first + 1:
            raise RuntimeError(f"The video ended early: {written} of {last - first + 1} frames")
        publish_video(staged, output, expected_frames=written)
        return written


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Annotated video from a pipeline result (TA-128)")
    parser.add_argument("--video", type=Path, required=True, help="the clip the pipeline processed")
    parser.add_argument(
        "--run-dir", type=Path, required=True, help="folder with tracking.json (and work/)"
    )
    parser.add_argument("--output", type=Path, required=True, help="annotated .mp4 to write")
    parser.add_argument(
        "--calibration",
        type=Path,
        help="camera_calibration.json of the run (default: <run-dir>/work/camera_motion/)",
    )
    parser.add_argument("--start", type=float, default=0.0, help="first second to render")
    parser.add_argument("--duration", type=float, help="seconds to render (default: to the end)")
    parser.add_argument(
        "--stills", type=int, nargs="*", default=[], help="frame ids also saved as .jpg"
    )
    parser.add_argument(
        "--java-classpath", help="compiled java_core classpath (default: build it with Maven)"
    )
    return parser


def annotate_video(
    video_path: str | Path,
    tracking_path: str | Path,
    calibration_path: str | Path,
    output: str | Path,
    *,
    start: float = 0.0,
    duration: float | None = None,
    stills: Sequence[int] = (),
    java_classpath: str | None = None,
    protected_inputs: Sequence[Path] = (),
) -> tuple[int, dict[int, Possession]]:
    """Render an annotated video from tracking JSON, calibration, and source clip."""
    if start < 0 or (duration is not None and duration <= 0):
        raise ValueError("--start must be >= 0 and --duration > 0")
    video = Path(video_path)
    tracking = Path(tracking_path)
    calibration_file = Path(calibration_path)
    output_path = Path(output)
    frame_rate, frames = load_tracking(tracking)
    frame_map = load_frame_map(tracking, video)
    if frame_map is not None:  # The run skipped repeated frames; the video still has them.
        frame_rate, frames = frame_map.fps, frame_map.to_original(frames)
    # Everything that can be refused is refused before Maven and Java run.
    check_outputs(output_path, stills, [video, tracking, calibration_file, *protected_inputs])
    first = round(start * frame_rate) + 1
    last = None if duration is None else first + max(1, round(duration * frame_rate)) - 1
    frame_range(frames, first, last)
    calibration = load_calibration(calibration_file, video)
    if frame_map is None:
        check_original_rate(frame_rate, video)
    print("Calculating possession with the Java Core...", flush=True)
    possession = possession_timeline(tracking, java_classpath)
    if frame_map is not None:
        possession = frame_map.to_original(possession)
    written = render(
        video,
        frames,
        possession,
        calibration,
        output_path,
        frame_rate=frame_rate,
        first=first,
        last=last,
        stills=stills,
    )
    return written, possession


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        tracking = args.run_dir / "tracking.json"
        calibration_path = find_calibration(args.run_dir, args.calibration)
        meta = args.run_dir / "work" / "checkpoint_meta.json"
        written, possession = annotate_video(
            args.video,
            tracking,
            calibration_path,
            args.output,
            start=args.start,
            duration=args.duration,
            stills=args.stills,
            java_classpath=args.java_classpath,
            protected_inputs=(meta,),
        )
    except (OSError, ValueError, RuntimeError) as error:
        print(f"Error: {error}")
        return 1
    final = possession[max(possession)]
    print(
        f"{written} frames written to {args.output}. Possession of the whole result: "
        f"team 1 {final.team_1_seconds:.3f} s, team 2 {final.team_2_seconds:.3f} s"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
