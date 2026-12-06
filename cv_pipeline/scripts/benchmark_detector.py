"""Measure per-frame time of the detector A (YOLO26n COCO) on evenly spaced clip frames.

Uses the same call parameters as src/detect_frame.py (classes person and sports ball).
Needs torch and ultralytics; the lightweight CI test suite does not import this module's
heavy dependencies because they are loaded inside main().
"""

from __future__ import annotations

import argparse
import json
import platform
import statistics
import sys
import time
from pathlib import Path


def spaced_indices(frame_count: int, samples: int) -> list[int]:
    if frame_count < 1 or samples < 1:
        raise ValueError("frame_count and samples must be positive")
    samples = min(samples, frame_count)
    if samples == 1:
        return [0]
    return sorted({round(i * (frame_count - 1) / (samples - 1)) for i in range(samples)})


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    position = fraction * (len(ordered) - 1)
    low = int(position)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def summarize(times_ms: list[float]) -> dict:
    return {
        "frames": len(times_ms),
        "median_ms": statistics.median(times_ms),
        "p95_ms": percentile(times_ms, 0.95),
        "mean_ms": statistics.fmean(times_ms),
        "min_ms": min(times_ms),
        "max_ms": max(times_ms),
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--video", required=True, type=Path)
    parser.add_argument("--model", required=True, type=Path, help="Path to yolo26n.pt")
    parser.add_argument("--samples", type=int, default=50)
    parser.add_argument("--imgsz", type=int, default=1280)
    parser.add_argument("--conf", type=float, default=0.25)
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--output", type=Path, help="Optional JSON result file")
    args = parser.parse_args(argv)

    import cv2
    import torch
    import ultralytics
    from ultralytics import YOLO

    capture = cv2.VideoCapture(str(args.video))
    if not capture.isOpened():
        print(f"Could not open video: {args.video}", file=sys.stderr)
        return 1
    frame_count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
    indices = spaced_indices(frame_count, args.samples)
    frames = []
    for index in indices:
        capture.set(cv2.CAP_PROP_POS_FRAMES, index)
        ok, frame = capture.read()
        if not ok:
            print(f"Could not read frame {index}", file=sys.stderr)
            return 1
        frames.append(frame)
    capture.release()

    model = YOLO(str(args.model))
    options = {
        "imgsz": args.imgsz,
        "conf": args.conf,
        "classes": [0, 32],
        "device": args.device,
        "verbose": False,
    }
    model(frames[0], **options)  # warm-up, excluded from the statistics

    wall_ms, inference_ms, detections = [], [], []
    for frame in frames:
        start = time.perf_counter()
        result = model(frame, **options)[0]
        wall_ms.append((time.perf_counter() - start) * 1000)
        inference_ms.append(result.speed["inference"])
        detections.append(len(result.boxes))

    report = {
        "frame_indices": indices,
        "clip_frame_count": frame_count,
        "parameters": {**options, "warmup_frames": 1, "batch": 1},
        "wall_per_frame": summarize(wall_ms),
        "inference_only": summarize(inference_ms),
        "detections_per_frame_median": statistics.median(detections),
        "versions": {
            "python": platform.python_version(),
            "torch": torch.__version__,
            "ultralytics": ultralytics.__version__,
            "opencv": cv2.__version__,
        },
        "machine": {"platform": platform.platform(), "processor": platform.processor()},
        "torch_threads": torch.get_num_threads(),
    }
    text = json.dumps(report, indent=2, ensure_ascii=False)
    print(text)
    if args.output:
        args.output.write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
