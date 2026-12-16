"""Independent fixed-rate reference for the TA-162 Metrica clip."""

import argparse
from collections import defaultdict
from itertools import groupby
import json
import math
from pathlib import Path

FPS = 25
ROWS, COLS = 8, 15
TOLERANCE = 1e-9


def references(document):
    if document["match_info"]["frame_rate"] != FPS:
        raise ValueError("This reference is defined at 25 fps")
    observations = defaultdict(list)
    for index, frame in enumerate(document["frames"], 1):
        if (frame["frame_id"], frame["timestamp"]) != (index, index / FPS):
            raise ValueError("Expected consecutive v1 frames at 25 fps")
        for entity in frame["entities"]:
            if entity["type"] == "player":
                observations[str(entity["id"])].append((index, complex(entity["x"], entity["y"])))

    for player, samples in observations.items():
        raw_steps, smooth_steps, speeds = [], [], []
        heatmap = [[0] * COLS for _ in range(ROWS)]
        # Frame ID minus observation index stays constant within a contiguous run.
        for _, run in groupby(enumerate(samples), key=lambda item: item[1][0] - item[0]):
            points = [sample[1] for _, sample in run]
            averaged = []
            for index, point in enumerate(points):
                radius = min(2, index, len(points) - 1 - index)
                window = points[index - radius:index + radius + 1]
                averaged.append(sum(window) / len(window))

            for start, end in zip(points, points[1:]):
                raw_steps.append(abs(end - start))
                row = min(ROWS - 1, int(start.imag * ROWS / 68))
                col = min(COLS - 1, int(start.real * COLS / 105))
                heatmap[row][col] += 1
            smooth_steps.extend(abs(end - start) for start, end in zip(averaged, averaged[1:]))
            speeds.extend(abs(end - start) * FPS / 13 for start, end in zip(points, points[13:]))
        yield player, math.fsum(raw_steps), math.fsum(smooth_steps), max(speeds, default=None), heatmap


def compare(document, core):
    expected = list(references(document))
    if not expected or {player for player, *_ in expected} != core.keys():
        raise SystemExit("Player IDs differ or the clip has no player observations")
    print("id raw_m ref_m java_m ref_m/s java_m/s occupancy_s")
    max_distance_error = max_speed_error = max_cell_error = 0.0
    for player, raw, distance, speed, counts in expected:
        actual = core[player]
        max_distance_error = max(max_distance_error, abs(distance - actual["distance"]))
        if (speed is None) != (actual["speed"] is None):
            raise SystemExit(f"Player {player} has a speed availability mismatch")
        if speed is not None:
            max_speed_error = max(max_speed_error, abs(speed - actual["speed"]))
        grid = actual["heatmap"]
        if len(grid) != ROWS or any(len(row) != COLS for row in grid):
            raise SystemExit(f"Player {player} has a heatmap shape mismatch")
        max_cell_error = max(max_cell_error, *(
            abs(count / FPS - seconds)
            for count_row, grid_row in zip(counts, grid)
            for count, seconds in zip(count_row, grid_row)
        ))
        print(player, round(raw, 6), round(distance, 6), round(actual["distance"], 6),
              None if speed is None else round(speed, 6), actual["speed"],
              sum(map(sum, counts)) / FPS)
    print(f"Maximum absolute errors (m, m/s, s): {max_distance_error:.3g}, "
          f"{max_speed_error:.3g}, {max_cell_error:.3g}")
    if max(max_distance_error, max_speed_error, max_cell_error) > TOLERANCE:
        raise SystemExit("Metric comparison exceeded tolerance")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("clip", type=Path)
    parser.add_argument("core_metrics", type=Path)
    args = parser.parse_args()
    compare(json.loads(args.clip.read_text(encoding="utf-8")),
            json.loads(args.core_metrics.read_text(encoding="utf-8")))
