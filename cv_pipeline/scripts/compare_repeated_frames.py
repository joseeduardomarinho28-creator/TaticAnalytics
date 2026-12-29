"""Compare a run with --skip-repeated-frames against the same run without it (TA-246).

``compare`` reads two run folders. ``unpack`` takes the zip of the Colab notebook apart. Without
a ground truth this shows what changes for the user, not which run is right.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
import tempfile
import zipfile
import zlib
from pathlib import Path
from statistics import mean

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from config import FULL_PIPELINE_CONFIG
from keyframes import sha256_file
from possession_timeline import build_core_classpath, possession_timeline
from repeated_frames import check_original_rate, frame_map_path, load_frame_map
from validate_output import validate_file

WITHOUT, WITH = "sem-opcao", "com-opcao"
RUN_FILES = ("tracking.json", "summary.json", "execucao.log")
TOP_FILES = ("versoes.txt",)
OPTIONAL = "comparacao.json"  # Missing when the comparison failed on Colab.
FRAME_MAP_NAME = re.compile(rf"{WITH}/tracking\.json\.[0-9a-f]{{16}}\.frame_map\.json")
MAX_FILE_BYTES = 128 * 1024 * 1024  # Tracking, frame map and log.
MAX_SMALL_BYTES = 16 * 1024 * 1024  # Summary, comparison and versions.
SMALL_FILES = ("summary.json", "comparacao.json", "versoes.txt")


def read_bounded(stream, name: str) -> bytes:
    """Content of an untrusted file, read only up to the limit of its kind."""
    limit = MAX_SMALL_BYTES if name.endswith(SMALL_FILES) else MAX_FILE_BYTES
    content = stream.read(limit + 1)
    if len(content) > limit:
        raise ValueError(f"{name} is larger than {limit} bytes")
    return content


def _unique_keys(pairs: list[tuple[str, object]]) -> dict:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate JSON key")
    return result


def _finite(text: str) -> float:
    value = float(text)  # Also catches numbers too large for a float, such as 1e999.
    if not math.isfinite(value):
        raise ValueError(f"{text} is not a finite number")
    return value


def parse_object(content: bytes, name: str) -> dict:
    """Strict JSON: an object, with finite numbers and no repeated key."""
    try:
        value = json.loads(
            content.decode("utf-8"),
            parse_constant=_finite,
            parse_float=_finite,
            object_pairs_hook=_unique_keys,
        )
    except (ValueError, RecursionError) as error:
        raise ValueError(f"{name} is not valid JSON: {error}") from error
    return _object(value, name)


def _object(value: object, name: str) -> dict:
    if not isinstance(value, dict):
        raise ValueError(f"{name} must be a JSON object")
    return value


def _count(value: object, name: str) -> int:
    if type(value) is not int or value < 0:
        raise ValueError(f"{name} must be a non-negative integer")
    return value


def _seconds(value: object, name: str) -> float:
    if type(value) not in (int, float) or not 0 <= value < math.inf:
        raise ValueError(f"{name} must be a non-negative number")
    return value


def read_run(folder: Path, video: Path, *, skipped: bool) -> dict:
    """Tracking, summary and the original number of each frame of one run."""
    tracking_path = folder / "tracking.json"
    with tracking_path.open("rb") as stream:
        content = read_bounded(stream, str(tracking_path))
    report = validate_file(
        tracking_path, max_ball_speed_kmh=FULL_PIPELINE_CONFIG.export.max_ball_speed_kmh
    )
    if not report.is_valid:
        raise ValueError(f"{tracking_path} does not follow the tracking contract")
    tracking = parse_object(content, str(tracking_path))
    summary_path = folder / "summary.json"
    with summary_path.open("rb") as stream:
        summary = parse_object(read_bounded(stream, str(summary_path)), str(summary_path))
    if ("repeated_frames" in summary) is not skipped:
        how = "with" if skipped else "without"
        raise ValueError(f"The run in {folder} was not made {how} --skip-repeated-frames")
    export = _object(summary["export"], "export")
    if export["sha256"] != hashlib.sha256(content).hexdigest():
        raise ValueError(f"The summary of {folder} belongs to another tracking file")
    frames = tracking["frames"]
    if _count(summary["total_frames"], "total_frames") != len(frames):
        raise ValueError(f"The summary and the tracking of {folder} have different frames")
    numbers = whole_clip(summary)  # Checks the types before anything is used.
    original = [frame["frame_id"] for frame in frames]
    frame_map = load_frame_map(tracking_path, video)
    if not skipped and frame_map is not None:
        raise ValueError(f"The run in {folder} has a frame map: it skipped frames")
    if frame_map is None:
        if numbers["repeated_skipped"]:
            raise ValueError(f"The frame map of {folder} is missing")
        check_original_rate(tracking["match_info"]["frame_rate"], video)
    elif numbers["repeated_skipped"] != frame_map.frame_count - len(frame_map.kept):
        raise ValueError(f"The summary of {folder} and its map differ in the skipped frames")
    if frame_map is not None:
        if len(frame_map.kept) != len(frames):
            raise ValueError(f"The frame map and the tracking of {folder} have different frames")
        original = list(frame_map.kept)
    return {"folder": folder, "tracking": tracking, "numbers": numbers, "original": original}


def measure(run: dict, shared: set[int], until: int, timeline: dict | None) -> dict:
    """Numbers of one run up to the original frame ``until``.

    ``shared_*`` use only the images that both runs processed. The rest uses all frames of the run.
    """
    pairs = [
        (old, frame)
        for old, frame in zip(run["original"], run["tracking"]["frames"], strict=True)
        if old <= until
    ]
    previous: dict[int, tuple[int, float, float]] = {}
    gaps, distance = 0, 0.0
    for _, frame in pairs:
        number = frame["frame_id"]
        for entity in frame["entities"]:
            if entity["type"] != "player":
                continue
            seen = previous.get(entity["id"])
            if seen is not None and seen[0] == number - 1:
                distance += math.dist(seen[1:], (entity["x"], entity["y"]))
            elif seen is not None:
                gaps += 1
            previous[entity["id"]] = number, entity["x"], entity["y"]
    players = [
        sum(e["type"] == "player" for e in f["entities"]) for old, f in pairs if old in shared
    ]
    ball = [any(e["type"] == "ball" for e in f["entities"]) for old, f in pairs if old in shared]
    row = {
        "frames": len(pairs),
        "frame_rate": round(run["tracking"]["match_info"]["frame_rate"], 3),
        "shared_frames": len(players),
        "shared_players_mean": round(mean(players), 2) if players else None,
        "shared_ball_frames": sum(ball),
        "player_ids": len(previous),
        "player_track_gaps": gaps,
        "player_step_distance_m": round(distance, 1),
    }
    if timeline is not None:
        last = timeline[pairs[-1][1]["frame_id"]]
        row["possession_team_1_s"] = round(last.team_1_seconds, 2)
        row["possession_team_2_s"] = round(last.team_2_seconds, 2)
    return row


def whole_clip(summary: dict) -> dict:
    """Numbers that the pipeline gives for the whole clip only, with their types checked."""
    rules = _object(summary["export_rules"], "export_rules")
    jumps = _object(_object(rules["omitted"], "omitted").get("speed_jump", {}), "speed_jump")
    teams = _object(summary["team_classification"], "team_classification")
    timings = _object(summary["timings"], "timings")
    row = {
        f"speed_jump_{kind}": _count(jumps.get(kind, 0), f"speed_jump.{kind}")
        for kind in ("player", "referee", "ball")
    }
    row["team_omitted_tracks"] = _count(teams["omitted_tracks"], "omitted_tracks")
    row["resumed_frames"] = _count(summary["resumed_frames"], "resumed_frames")
    row["repeated_skipped"] = row["detection_seconds"] = None
    if "repeated_frames" in summary:
        repeated = _object(summary["repeated_frames"], "repeated_frames")
        row["repeated_skipped"] = _count(repeated["skipped"], "skipped")
        row["detection_seconds"] = _seconds(repeated["detection_seconds"], "detection_seconds")
    row["elapsed_seconds"] = _seconds(timings["elapsed_seconds"], "elapsed_seconds")
    return row


def compare(
    without: Path, with_option: Path, video: Path, until: int | None, classpath: str | None
) -> dict:
    runs = {
        WITHOUT: read_run(without, video, skipped=False),
        WITH: read_run(with_option, video, skipped=True),
    }
    shared = set(runs[WITHOUT]["original"]) & set(runs[WITH]["original"])
    if not shared:
        raise ValueError("The runs have no frame in common")
    last = max(runs[WITHOUT]["original"])
    if max(runs[WITH]["original"]) != last:
        raise ValueError("The runs cover different stretches of the video")
    limits = {"whole_clip": last}
    if until is not None:
        if not min(shared) <= until <= last:
            raise ValueError(f"--until must be a frame of the clip, up to {last}")
        limits[f"until_{until}"] = until
    timelines = {
        name: None
        if classpath is None
        else possession_timeline(run["folder"] / "tracking.json", classpath)
        for name, run in runs.items()
    }
    result = {
        part: {name: measure(run, shared, limit, timelines[name]) for name, run in runs.items()}
        for part, limit in limits.items()
    }
    result["whole_clip_only"] = {name: run["numbers"] for name, run in runs.items()}
    return result


def format_table(result: dict) -> str:
    lines = []
    for part, rows in result.items():
        lines.append(f"\n{part:<26}{WITHOUT:>14}{WITH:>14}")
        for key in rows[WITHOUT]:
            lines.append(f"{key:<26}{rows[WITHOUT][key]!s:>14}{rows[WITH][key]!s:>14}")
    if any(row["resumed_frames"] for row in result["whole_clip_only"].values()):
        lines.append("\nWARNING: a run was resumed, which restarts the tracker and changes IDs.")
    return "\n".join(lines)


def unpack(archive: Path, folder: Path) -> None:
    """Extract the notebook zip into a new folder, only if it has exactly the expected files."""
    if folder.exists() or folder.is_symlink():
        raise ValueError(f"{folder} already exists")
    with zipfile.ZipFile(archive) as source:
        found = [item.filename for item in source.infolist()]
        maps = [name for name in found if FRAME_MAP_NAME.fullmatch(name)]
        expected = [f"{run}/{name}" for run in (WITHOUT, WITH) for name in RUN_FILES]
        expected += [*TOP_FILES, *maps[:1], *([OPTIONAL] if OPTIONAL in found else [])]
        if sorted(found) != sorted(expected):
            raise ValueError(f"{archive} must have only {sorted(expected)}, found {sorted(found)}")
        folder.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=folder.parent) as temporary:
            staged = Path(temporary) / "new"
            for name in expected:
                with source.open(name) as stream:
                    # The size in the zip index can be false: limit what is really read.
                    content = read_bounded(stream, name)
                target = staged / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(content)
                if name.endswith(".json"):
                    parse_object(content, name)
            if maps:
                tracking = staged / WITH / "tracking.json"
                if frame_map_path(tracking, sha256_file(tracking)) != staged / maps[0]:
                    raise ValueError("The frame map belongs to another tracking file")
            staged.rename(folder)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("compare", help="numbers of the two runs")
    command.add_argument("--video", type=Path, required=True, help="the original clip")
    command.add_argument("--without", type=Path, required=True, help="run folder without the flag")
    command.add_argument("--with", dest="with_option", type=Path, required=True)
    command.add_argument("--until", type=int, help="also compare up to this original frame")
    command.add_argument("--no-possession", action="store_true", help="skip Java and Maven")
    command.add_argument("--json", type=Path)
    command = commands.add_parser("unpack", help="extract the notebook zip")
    command.add_argument("--archive", type=Path, required=True)
    command.add_argument("--output-dir", type=Path, required=True, help="must not exist")
    args = parser.parse_args(argv)
    try:
        if args.command == "unpack":
            unpack(args.archive, args.output_dir)
            print(args.output_dir)
            return 0
        classpath = None if args.no_possession else build_core_classpath()
        result = compare(args.without, args.with_option, args.video, args.until, classpath)
    except (
        KeyError,
        TypeError,
        ValueError,
        OSError,
        RuntimeError,
        EOFError,
        NotImplementedError,
        zipfile.BadZipFile,
        zlib.error,
    ) as error:
        print(f"ERRO: {error}", file=sys.stderr)
        return 2
    if args.json is not None:
        args.json.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(format_table(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
