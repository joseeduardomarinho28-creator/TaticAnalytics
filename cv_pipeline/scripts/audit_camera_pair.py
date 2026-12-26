"""Compare ground projections on the same video. Disagreement is not ground truth."""

import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from camera_motion import load_camera_calibration
from field_model import FIELD_LENGTH, FIELD_WIDTH
from main import VideoInspectionError, inspect_video


def audit(video, reference, candidate):
    metadata = inspect_video(video, verify_frame_count=True)
    if metadata.decoded_frame_count != metadata.reported_frame_count:
        raise ValueError("Decoded and reported frame counts differ")
    cameras = []
    for path in (reference, candidate):
        camera = load_camera_calibration(path, video)
        if len(camera.matrices) != metadata.decoded_frame_count:
            raise ValueError(
                f"{path}: expected {metadata.decoded_frame_count} frames, "
                f"found {len(camera.matrices)}"
            )
        if (camera.lens.width, camera.lens.height) != (metadata.width, metadata.height):
            raise ValueError(f"{path}: resolution differs from the video")
        cameras.append(camera)
    return compare(*cameras)


def checked_projection(matrix, pixels, index):
    # OpenCV can map a point on the horizon to (0, 0), a valid pitch corner.
    homogeneous = np.c_[pixels, np.ones(len(pixels))]
    mapped = homogeneous @ matrix.T
    scale = np.abs(homogeneous) @ np.abs(matrix[2])
    if np.any(np.abs(mapped[:, 2]) <= 1e-9 * scale) or not np.isfinite(mapped).all():
        raise ValueError(f"Invalid projection at frame {index}")
    return mapped[:, :2] / mapped[:, 2:]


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
        ground = checked_projection(h, a, i)
        inside = ((ground >= 0) & (ground <= [FIELD_LENGTH, FIELD_WIDTH])).all(axis=1)
        if inside.any():
            d = np.linalg.norm(ground[inside] - checked_projection(other, b[inside], i), axis=1)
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
    try:
        print(json.dumps(audit(args.video, args.reference, args.candidate), allow_nan=False))
    except (OSError, VideoInspectionError, ValueError) as error:
        parser.error(str(error))
