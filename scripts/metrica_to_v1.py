"""Convert a local Metrica sample CSV pair via kloppy (development only)."""

import argparse
import json
import math
from pathlib import Path

from kloppy import metrica


def convert(dataset, start, count, resolution, source):
    fps = dataset.metadata.frame_rate
    if not fps or not math.isfinite(fps) or fps <= 0:
        raise ValueError("Missing or invalid source frame rate")

    frames = [
        {"frame_id": index, "timestamp": round(index / fps, 3), "entities": []}
        for index in range(1, count + 1)
    ]
    if any(a["timestamp"] >= b["timestamp"] for a, b in zip(frames, frames[1:])):
        raise ValueError("Source frame rate is too high for v1 timestamp precision")

    tracks = {}
    observed = set()
    periods = set()
    omitted = 0
    for frame in dataset:
        offset = frame.frame_id - start
        if not 0 <= offset < count:
            continue
        if offset in observed:
            raise ValueError(f"Repeated source frame {frame.frame_id}")
        observed.add(offset)
        periods.add(frame.period.id)
        entities = frames[offset]["entities"]
        for point, player in [(frame.ball_coordinates, None), *(
            (data.coordinates, player) for player, data in frame.players_data.items()
        )]:
            if point is None or not all(
                math.isfinite(value) and 0 <= value <= 1 for value in (point.x, point.y)
            ):
                omitted += 1
                continue
            team = None
            entity_id = 0
            if player is not None:
                team = 1 if player.team == dataset.metadata.teams[0] else 2
                key = (team, player.player_id)
                entity_id = tracks.setdefault(key, len(tracks) + 1)
            # kloppy CSV coordinates have y increasing upward.
            entities.append({
                "id": entity_id, "type": "ball" if player is None else "player",
                "team_id": team, "x": round(point.x * 105, 2), "y": round((1 - point.y) * 68, 2),
            })
        if sum(entity["type"] == "player" for entity in entities) > 22:
            raise ValueError(f"Source frame {frame.frame_id} exceeds v1 player limit")

    if len(periods) != 1 or 0 not in observed or count - 1 not in observed:
        raise ValueError("Clip endpoints must exist and the clip must stay within one period")

    return {
        "match_info": {
            "video_name": source, "frame_rate": fps,
            "resolution": dict(zip(("width", "height"), resolution)),
        },
        "frames": frames,
    }, tracks, count - len(observed), omitted


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("home", type=Path)
    parser.add_argument("away", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--start", type=int, default=1, help="First source frame")
    parser.add_argument("--count", type=int, default=250)
    parser.add_argument("--source", default="Metrica Sports Sample Game 1")
    parser.add_argument("--resolution", type=int, nargs=2, required=True, metavar=("WIDTH", "HEIGHT"))
    args = parser.parse_args()
    if min(args.start, args.count, *args.resolution) < 1 or not args.source.strip():
        parser.error("Frame, count and dimensions must be positive and source must be nonempty")

    # kloppy 3.19.1 stops one row before its limit.
    with args.home.open("rb") as home, args.away.open("rb") as away:
        dataset = metrica.load_tracking_csv(home, away, limit=args.start + args.count)
    document, tracks, missing, omitted = convert(
        dataset, args.start, args.count, args.resolution, args.source
    )
    with args.output.open("w", encoding="utf-8") as output:
        json.dump(document, output, allow_nan=False, separators=(",", ":"))
        output.write("\n")
    print(f"{args.count} frames, {missing} missing source frames, {omitted} unavailable/invalid points")
    print("Mapping (team, source ID) to v1 ID:", tracks)


if __name__ == "__main__":
    main()
