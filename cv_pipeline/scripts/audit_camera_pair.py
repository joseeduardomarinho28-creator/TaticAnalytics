"""Compare ground projections on the same video. Disagreement is not ground truth."""

import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from camera_motion import load_camera_calibration, project
from field_model import FIELD_LENGTH, FIELD_WIDTH


def compare(reference, candidate):
    lens = reference.lens
    if (lens.width, lens.height) != (
        candidate.lens.width,
        candidate.lens.height,
    ) or reference.matrices.keys() != candidate.matrices.keys():
        raise ValueError("Different frames or image sizes")
    x, y = np.meshgrid(
        np.linspace(0.05, 0.95, 19) * lens.width, np.linspace(0.05, 0.95, 11) * lens.height
    )
    pixels = np.c_[x.ravel(), y.ravel()]
    a, b = (c.lens.undistort(pixels) for c in (reference, candidate))
    rows = []
    for i, h in reference.matrices.items():
        other = candidate.matrices[i]
        if h is None or other is None:
            continue
        ground = project(h, a)
        inside = ((ground >= 0) & (ground <= [FIELD_LENGTH, FIELD_WIDTH])).all(axis=1)
        if inside.any():
            d = np.linalg.norm(ground[inside] - project(other, b[inside]), axis=1)
            if not np.all(np.isfinite(d)):
                raise ValueError(f"Invalid projection at frame {i}")
            rows.append(
                {
                    "frame": i,
                    "median_m": float(np.median(d)),
                    "p95_m": float(np.percentile(d, 95)),
                    "max_m": float(d.max()),
                }
            )
    return {
        "frames": len(reference.matrices),
        "coverage_frames": [
            sum(m is not None for m in c.matrices.values()) for c in (reference, candidate)
        ],
        "compared": len(rows),
        "disagreement": rows,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("video", "reference", "candidate"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    print(
        json.dumps(
            compare(
                *(load_camera_calibration(p, args.video) for p in (args.reference, args.candidate))
            ),
            allow_nan=False,
        )
    )
