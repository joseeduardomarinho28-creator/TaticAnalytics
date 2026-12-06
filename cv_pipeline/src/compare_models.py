"""TA-54: fixed-frame, human-reviewed detector comparison (pilot by default)."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import platform
import statistics
import time
from pathlib import Path

import cv2

TYPES = {
    "person": None,
    "player": "player",
    "goalkeeper": "player",
    "referee": "referee",
    "ball": "ball",
    "sports ball": "ball",
}


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sample_indices(count):
    if count < 10:
        raise ValueError("Video needs at least ten frames")
    return [round(i * (count - 1) / 9) for i in range(10)]


def serialize(result, source):
    items = []
    for box in result.boxes:
        class_id = int(box.cls.item())
        name = result.names[class_id]
        if name not in TYPES:
            continue
        x1, y1, x2, y2 = map(float, box.xyxy[0].tolist())
        items.append(
            dict(
                class_id=class_id,
                class_name=name,
                type=TYPES[name],
                source=source,
                confidence=float(box.conf.item()),
                xyxy_px=[x1, y1, x2, y2],
                foot_point_px=None if TYPES[name] == "ball" else [(x1 + x2) / 2, y2],
            )
        )
    return items


def combine(people, balls):
    return [d for d in people if d["type"] != "ball"] + [d for d in balls if d["type"] == "ball"]


def annotate(frame, items, title):
    image = frame.copy()
    colors = {
        "player": (0, 220, 0),
        "referee": (255, 180, 0),
        "ball": (0, 100, 255),
        None: (0, 255, 255),
    }
    for number, item in enumerate(items, 1):
        x1, y1, x2, y2 = map(round, item["xyxy_px"])
        color = colors[item["type"]]
        cv2.rectangle(image, (x1, y1), (x2, y2), color, 2)
        cv2.putText(
            image,
            f"#{number} {item['class_name']} {item['confidence']:.2f}",
            (x1, max(16, y1 - 5)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.45,
            color,
            1,
            cv2.LINE_AA,
        )
    cv2.rectangle(image, (0, 0), (image.shape[1], 30), (0, 0, 0), -1)
    cv2.putText(
        image, title, (10, 21), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 1, cv2.LINE_AA
    )
    return image


def save_image(path, image):
    if not cv2.imwrite(str(path), image):
        raise OSError(f"Cannot write {path}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--video", type=Path, required=True)
    parser.add_argument("--coco", type=Path, required=True)
    parser.add_argument("--football", type=Path, required=True)
    parser.add_argument("--ball", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--all-frames", action="store_true", help="Only after human pilot review")
    args = parser.parse_args()
    for path in (args.video, args.coco, args.football, args.ball):
        if not path.is_file():
            parser.error(f"Missing file: {path}")
    if args.output.exists():
        parser.error("Use a new output directory to preserve previous evidence")
    capture = cv2.VideoCapture(str(args.video))
    if not capture.isOpened():
        parser.error("Cannot open video")
    count, fps = int(capture.get(cv2.CAP_PROP_FRAME_COUNT)), capture.get(cv2.CAP_PROP_FPS)
    if not fps > 0:
        parser.error("Invalid FPS")
    indices = sample_indices(count)
    frames = []
    try:
        for index in indices if args.all_frames else indices[:1]:
            capture.set(cv2.CAP_PROP_POS_FRAMES, index)
            ok, frame = capture.read()
            if not ok:
                raise ValueError(f"Cannot decode frame {index}")
            frames.append((index, frame))
    finally:
        capture.release()
    import torch
    import ultralytics
    from ultralytics import YOLO

    models = {
        key: YOLO(str(path))
        for key, path in [("coco", args.coco), ("football", args.football), ("ball", args.ball)]
    }
    expected = {
        "coco": {"person", "sports ball"},
        "football": {"player", "goalkeeper", "referee", "ball"},
        "ball": {"ball"},
    }
    for key, model in models.items():
        if not expected[key] <= set(model.names.values()):
            raise ValueError(f"Unexpected classes for {key}: {model.names}")
    params = dict(
        imgsz=1280,
        conf=0.25,
        iou=0.7,
        device="cpu",
        half=False,
        batch=1,
        max_det=3000,
        agnostic_nms=False,
        verbose=False,
    )

    def infer(key, frame):
        classes = [i for i, n in models[key].names.items() if n in expected[key]]
        result = models[key].predict(frame, classes=classes, **params)[0]
        # Ultralytics result tensors are already on CPU; serialization is outside timing.
        return result

    def run(alternative, frame):
        if alternative == "A":
            return [infer("coco", frame)]
        if alternative == "B":
            return [infer("football", frame)]
        return [infer("football", frame), infer("ball", frame)]

    for alternative in "ABC":
        run(alternative, frames[0][1])
    timings = {a: {i: [] for i, _ in frames} for a in "ABC"}
    outputs = {}
    for repetition in range(3):
        # Rotate order to reduce systematic order bias.
        order = "ABC"[repetition:] + "ABC"[:repetition]
        for index, frame in frames:
            for alternative in order:
                start = time.perf_counter()
                results = run(alternative, frame)
                elapsed = (time.perf_counter() - start) * 1000
                timings[alternative][index].append(elapsed)
                items = serialize(results[0], "coco" if alternative == "A" else "football")
                if alternative == "C":
                    items = combine(items, serialize(results[1], "dedicated_ball"))
                if repetition == 0:
                    outputs[alternative, index] = items
    args.output.mkdir(parents=True)
    metadata = dict(
        video=str(args.video.resolve()),
        video_sha256=sha256(args.video),
        fps=fps,
        frame_count=count,
        selected_indices=indices,
        executed_indices=[i for i, _ in frames],
        parameters=params,
        python=platform.python_version(),
        torch=torch.__version__,
        ultralytics=ultralytics.__version__,
        machine=platform.machine(),
        weights={
            k: dict(path=str(p.resolve()), sha256=sha256(p), classes=models[k].names)
            for k, p in [("coco", args.coco), ("football", args.football), ("ball", args.ball)]
        },
        review_status="awaiting_human_review",
        timing=(
            "wall ms; preprocess + predict + postprocess; excludes loading, IO and serialization"
        ),
        crop_policy=(
            "same lower-left quarter, fixed before review; original images remain available"
        ),
    )
    records = []
    for index, frame in frames:
        folder = args.output / f"frame-{index:06d}"
        folder.mkdir()
        save_image(folder / "original.png", frame)
        h, w = frame.shape[:2]
        crop = (0, h // 2, w // 2, h)
        save_image(folder / "original-detail.png", frame[crop[1] : crop[3], crop[0] : crop[2]])
        for alternative in "ABC":
            items = outputs[alternative, index]
            marked = annotate(
                frame,
                items,
                (
                    f"{alternative} | frame {index} | {index / fps:.3f}s | "
                    "CPU imgsz=1280 conf=.25 IoU=.7"
                ),
            )
            save_image(folder / f"{alternative}.png", marked)
            save_image(
                folder / f"{alternative}-detail.png", marked[crop[1] : crop[3], crop[0] : crop[2]]
            )
            times = timings[alternative][index]
            record = dict(
                frame_index=index,
                seconds=index / fps,
                alternative=alternative,
                frame_sha256=hashlib.sha256(frame.tobytes()).hexdigest(),
                frame_size_px=[w, h],
                crop_xyxy_px=crop,
                timings_ms=times,
                median_ms=statistics.median(times),
                min_ms=min(times),
                max_ms=max(times),
                detections=[dict(d, detection_id=n) for n, d in enumerate(items, 1)],
            )
            records.append(record)
            (folder / f"{alternative}.json").write_text(json.dumps(record, indent=2) + "\n")
    (args.output / "manifest.json").write_text(json.dumps(metadata, indent=2) + "\n")
    (args.output / "results.json").write_text(json.dumps(records, indent=2) + "\n")
    with (args.output / "review.csv").open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            [
                "frame_index",
                "alternative",
                "correct_players",
                "correct_goalkeepers",
                "correct_referees",
                "omissions",
                "wrong_classes",
                "duplicates",
                "off_field",
                "ball_status",
                "false_ball_candidates",
                "notes",
            ]
        )
        for record in records:
            writer.writerow([record["frame_index"], record["alternative"]] + [""] * 10)
    print(
        json.dumps(
            dict(
                output=str(args.output.resolve()),
                timings=[
                    {
                        k: r[k]
                        for k in ("frame_index", "alternative", "median_ms", "min_ms", "max_ms")
                    }
                    for r in records
                ],
            ),
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
