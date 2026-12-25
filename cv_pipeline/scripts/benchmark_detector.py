"""Measure per-frame time of the detector A (YOLO26n COCO) on evenly spaced clip frames.

Uses the same call parameters as src/detect_frame.py (classes person and sports ball).
Both inputs are verified against docs/inputs.json (SHA-256) before anything heavy is
imported or run, and the hashes are recorded in the JSON result. Needs torch and
ultralytics; the lightweight CI test suite does not import them because they are loaded
inside main().
"""

from __future__ import annotations

import argparse
import json
import platform
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from _inputs import check_file, load_manifest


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


def extrapolate(summary: dict, frame_count: int) -> dict:
    """Whole-clip estimate (per-frame model time only, no decoding) for each statistic.

    The total clip time depends on the mean; the median understates it when the
    distribution has a long tail.
    """
    result = {}
    for name, key in (("median", "median_ms"), ("mean", "mean_ms"), ("p95", "p95_ms")):
        seconds = summary[key] * frame_count / 1000
        result[name] = {
            "per_frame_ms": summary[key],
            "total_seconds": seconds,
            "frames_per_second": 1000 / summary[key],
        }
    return result


def build_report(
    *,
    indices: list[int],
    wall_ms: list[float],
    inference_ms: list[float],
    detections: list[int],
    frame_count: int,
    inputs: dict,
) -> dict:
    wall = summarize(wall_ms)
    return {
        "inputs": inputs,
        "frame_indices": indices,
        "clip_frame_count": frame_count,
        "samples": [
            {"frame": i, "wall_ms": w, "inference_ms": f, "detections": d}
            for i, w, f, d in zip(indices, wall_ms, inference_ms, detections, strict=True)
        ],
        "wall_per_frame": wall,
        "inference_only": summarize(inference_ms),
        "detections_per_frame_median": statistics.median(detections),
        "extrapolation_full_clip": extrapolate(wall, frame_count),
    }


def verify_inputs(video: Path, model: Path, manifest: dict | None = None) -> list[str]:
    manifest = manifest or load_manifest()
    clip = manifest["clips"]["teste_partida"]
    weight = manifest["weights"]["yolo26n"]
    problems = [
        check_file(video, clip["sha256"], clip["size_bytes"]),
        check_file(model, weight["sha256"], weight["size_bytes"]),
    ]
    return [problem for problem in problems if problem]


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

    problems = verify_inputs(args.video, args.model)
    if problems:
        for problem in problems:
            print(f"FAILED: {problem}", file=sys.stderr)
        return 1
    manifest = load_manifest()

    import cv2
    import numpy
    import torch
    import torchvision
    import ultralytics
    from ultralytics import YOLO

    from video_io import read_frames_at

    capture = cv2.VideoCapture(str(args.video))
    if not capture.isOpened():
        print(f"Could not open video: {args.video}", file=sys.stderr)
        return 1
    frame_count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
    indices = spaced_indices(frame_count, args.samples)
    try:
        frames = [frame for _, frame in read_frames_at(capture, indices)]
    except ValueError as error:
        print(error, file=sys.stderr)
        return 1
    finally:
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

    report = build_report(
        indices=indices,
        wall_ms=wall_ms,
        inference_ms=inference_ms,
        detections=detections,
        frame_count=frame_count,
        inputs={
            "clip_sha256": manifest["clips"]["teste_partida"]["sha256"],
            "model_sha256": manifest["weights"]["yolo26n"]["sha256"],
        },
    )
    report["parameters"] = {**options, "warmup_frames": 1, "batch": 1}
    report["versions"] = {
        "python": platform.python_version(),
        "torch": torch.__version__,
        "torchvision": torchvision.__version__,
        "ultralytics": ultralytics.__version__,
        "opencv": cv2.__version__,
        "numpy": numpy.__version__,
    }
    report["machine"] = {"platform": platform.platform(), "processor": platform.processor()}
    report["torch_threads"] = torch.get_num_threads()
    text = json.dumps(report, indent=2, ensure_ascii=False)
    print(text)
    if args.output:
        args.output.write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
