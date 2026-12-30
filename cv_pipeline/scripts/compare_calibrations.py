"""Compare finished pipeline runs that differ only in the calibration method (TA-222).

Each run is a folder with ``tracking.json``, ``summary.json`` and
``work/camera_motion/camera_calibration.json``. Without a ground truth this shows what
changes for the user, not which run is right.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from statistics import mean, median

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from camera_motion import load_camera_calibration
from possession_timeline import build_core_classpath, possession_timeline
from repeated_frames import has_frame_map

CALIBRATION = Path("work") / "camera_motion" / "camera_calibration.json"


def video_digest(folder: Path) -> str:
    """SHA-256 of the clip that was calibrated."""
    report = json.loads((folder / CALIBRATION).read_text(encoding="utf-8"))
    digest = report.get("video_sha256") if isinstance(report, dict) else None
    if not isinstance(digest, str) or not digest:
        raise ValueError(f"The calibration of {folder} does not say which video it is from")
    return digest


def run_names(folders: list[Path]) -> list[str]:
    """Folder names, or whole paths when two folders have the same name."""
    if len({folder.resolve() for folder in folders}) != len(folders):
        raise ValueError("The same run was given twice")
    names = [folder.name for folder in folders]
    return names if len(set(names)) == len(names) else [str(folder) for folder in folders]


def read_run(folder: Path):
    """Parse tracking once, retaining only counts and coordinates for this comparison."""
    if has_frame_map(folder / "tracking.json"):
        raise ValueError(f"The run in {folder} skipped repeated frames: its frames are renumbered")
    frames = json.loads((folder / "tracking.json").read_bytes())["frames"]
    if not frames:
        raise ValueError(f"The tracking of {folder} has no frames")
    players, ball, positions = [], [], []
    for index, frame in enumerate(frames, 1):
        if frame["frame_id"] != index:
            raise ValueError(f"The tracking and the calibration of {folder} have different frames")
        points = {"player": [], "ball": []}
        count = 0
        has_ball = False
        for entity in frame["entities"]:
            kind = entity["type"]
            if kind not in points:
                continue
            if kind == "player":
                count += 1
            else:
                has_ball = True
            if "x" in entity and "y" in entity:
                points[kind].append((entity["x"], entity["y"]))
        players.append(count)
        ball.append(has_ball)
        positions.append(points)
    return players, ball, positions


def coverage(folder: Path) -> list[bool]:
    matrices = load_camera_calibration(folder / CALIBRATION).matrices
    return [matrix is not None for matrix in matrices.values()]


def displacement(reference, candidate, common):
    """Compare against the first run. Track identifiers can change between runs."""
    balls, players = [], []
    for a, b, ok in zip(reference, candidate, common, strict=True):
        if not ok:
            continue
        if len(a["ball"]) == len(b["ball"]) == 1:
            balls.append(math.dist(a["ball"][0], b["ball"][0]))
        # Symmetric nearest-neighbour distance compares formations without assuming
        # that equal IDs are the same person. Each frame gets equal weight.
        if a["player"] and b["player"]:
            players.append(
                mean(
                    min(math.dist(x, y) for y in target["player"])
                    for source, target in ((a, b), (b, a))
                    for x in source["player"]
                )
            )
    return {
        "ball_pairs": len(balls),
        "ball_median_delta_m": round(median(balls), 4) if balls else None,
        "formation_pairs": len(players),
        "formation_median_delta_m": round(median(players), 4) if players else None,
    }


def compare(paths: list[Path], classpath: str | None) -> list[dict]:
    """One row per run. ``common`` numbers use only the frames calibrated in every run."""
    folders = dict(zip(run_names(paths), paths, strict=True))
    if len({video_digest(folder) for folder in paths}) != 1:
        raise ValueError("The runs are from different videos")
    # Only the reference and one candidate need to coexist in memory.
    masks = {name: coverage(folder) for name, folder in folders.items()}
    reference = None
    rows = []
    for name, folder in folders.items():
        players, ball, points = read_run(folder)
        if reference is None:
            reference = points
            # Partial runs may stop before the end of the original calibration.
            if any(len(mask) < len(players) for mask in masks.values()):
                raise ValueError("The tracking and calibration have different frames")
            common = [all(flags) for flags in zip(*masks.values(), strict=False)][: len(players)]
        elif len(players) != len(reference):
            raise ValueError("The runs have different numbers of frames")
        calibrated = masks[name][: len(players)]
        shared = [n for n, ok in zip(players, common, strict=True) if ok]
        row = {
            "run": name,
            "frames": len(players),
            "uncalibrated_frames": calibrated.count(False),
            "players_mean": round(mean(players), 2),
            "players_median": median(players),
            "players_mean_common": round(mean(shared), 2) if shared else None,
            "ball_frames": sum(ball),
            "ball_percent": round(100 * mean(ball), 1),
            "ball_frames_common": sum(b and ok for b, ok in zip(ball, common, strict=True)),
            "common_frames": len(shared),
        }
        row.update(displacement(reference, points, common))
        del points
        if classpath is not None:
            timeline = possession_timeline(folders[name] / "tracking.json", classpath)
            last = timeline[max(timeline)]
            row["possession_team_1_s"] = round(last.team_1_seconds, 2)
            row["possession_team_2_s"] = round(last.team_2_seconds, 2)
        rows.append(row)
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("runs", nargs="+", type=Path, help="folders, one per calibration")
    parser.add_argument("--no-possession", action="store_true", help="skip Java and Maven")
    parser.add_argument("--json", type=Path)
    args = parser.parse_args(argv)
    try:
        classpath = None if args.no_possession else build_core_classpath()
        rows = compare(args.runs, classpath)
    except (OSError, ValueError, RuntimeError) as error:
        print(f"ERRO: {error}", file=sys.stderr)
        return 2
    if args.json is not None:
        args.json.write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")
    for key in rows[0]:
        print(f"{key:<24}" + "".join(f"  {row[key]!s:>16}" for row in rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
