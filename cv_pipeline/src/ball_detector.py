"""Find the ball in one frame with a dedicated detector (TA-56).

Each call looks only at the frame it receives: there is no tracker, memory or
interpolation, so a frame without an accepted box simply has no ball.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from typing import Any

import numpy as np

from config import DetectionConfig
from models import BALL_CLASSES, Detection

SOURCE = "ball_model"
_INTERIOR_EDGE_PX = 2.0


def tile_origins(length: int, size: int, overlap: int = 0) -> list[int]:
    """Fewest evenly spread tile origins covering ``length`` with at least ``overlap`` px."""
    if overlap < 0:
        raise ValueError(f"overlap must be non-negative, got {overlap}")
    if size <= 0 or length <= size:
        return [0]
    if overlap >= size:
        raise ValueError(f"overlap ({overlap}) must be smaller than tile size ({size})")
    stride = size - overlap
    count = 1 + math.ceil((length - size) / stride)
    return [round(index * (length - size) / (count - 1)) for index in range(count)]


def ball_class_ids(model: Any) -> list[int]:
    names = getattr(model, "names", None) or {}
    items = names.items() if hasattr(names, "items") else enumerate(names)
    ids = sorted(int(key) for key, name in items if name in BALL_CLASSES)
    if not ids:
        raise ValueError(f"Ball model has no ball class (expected one of: {sorted(BALL_CLASSES)})")
    return ids


def _box_iou(
    first: tuple[float, float, float, float], second: tuple[float, float, float, float]
) -> float:
    ix1 = max(first[0], second[0])
    iy1 = max(first[1], second[1])
    ix2 = min(first[2], second[2])
    iy2 = min(first[3], second[3])
    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    if inter <= 0.0:
        return 0.0
    area_first = (first[2] - first[0]) * (first[3] - first[1])
    area_second = (second[2] - second[0]) * (second[3] - second[1])
    union = area_first + area_second - inter
    return inter / union if union > 0.0 else 0.0


def _touches_interior_edge(
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    *,
    left: int,
    top: int,
    crop_w: int,
    crop_h: int,
    width: int,
    height: int,
) -> bool:
    return (
        (left > 0 and x1 <= _INTERIOR_EDGE_PX)
        or (left + crop_w < width and x2 >= crop_w - _INTERIOR_EDGE_PX)
        or (top > 0 and y1 <= _INTERIOR_EDGE_PX)
        or (top + crop_h < height and y2 >= crop_h - _INTERIOR_EDGE_PX)
    )


def _deduplicate_candidates(
    entries: list[tuple[Detection, bool]], iou_threshold: float
) -> list[Detection]:
    """Remove duplicate detections of the same ball across overlapping tiles.

    Boxes away from interior tile seams are evaluated before seam-clipped boxes so an
    overlapping tile's complete box supersedes a truncated edge box even if the truncated
    box scored slightly higher.
    """
    ordered = sorted(entries, key=lambda item: (not item[1], item[0].confidence), reverse=True)
    kept: list[tuple[Detection, bool]] = []
    for det, clipped in ordered:
        if any(
            (iou := _box_iou(det.xyxy_px, prev.xyxy_px)) > 0.0
            and (iou >= iou_threshold or clipped or prev_clipped)
            for prev, prev_clipped in kept
        ):
            continue
        kept.append((det, clipped))
    return sorted((det for det, _ in kept), key=lambda det: det.confidence, reverse=True)


def detect_ball_candidates(
    model: Any, frame: np.ndarray, config: DetectionConfig, *, device: str = "cpu"
) -> list[Detection]:
    """Return all deduplicated plausible ball boxes of ``frame``, highest confidence first.

    ``ball_tile_size`` and ``ball_tile_overlap`` split the frame into overlapping tiles so
    a ball crossing a tile seam still appears complete in a neighbouring tile (0 uses the
    whole frame). Boxes whose longer side exceeds ``ball_max_box_ratio`` of the frame width
    are rejected: the model often takes a fallen player for a ball.
    """
    height, width = frame.shape[:2]
    size = config.ball_tile_size
    overlap = config.ball_tile_overlap if size else 0
    max_side = config.ball_max_box_ratio * width
    class_ids = ball_class_ids(model)
    raw: list[tuple[Detection, bool]] = []
    for top in tile_origins(height, size, overlap):
        for left in tile_origins(width, size, overlap):
            crop = frame[top : top + size, left : left + size] if size else frame
            crop_h, crop_w = crop.shape[:2]
            result = model.predict(
                crop,
                imgsz=config.ball_imgsz,
                conf=config.dedicated_ball_confidence,
                classes=class_ids,
                device=device,
                verbose=False,
            )[0]
            boxes = result.boxes
            for box, score in zip(boxes.xyxy.tolist(), boxes.conf.tolist(), strict=True):
                x1, y1, x2, y2 = box
                side = max(x2 - x1, y2 - y1)
                if not (min(x2 - x1, y2 - y1) > 0 and side <= max_side):
                    continue
                if score < config.dedicated_ball_confidence:
                    continue
                clipped = (
                    _touches_interior_edge(
                        x1,
                        y1,
                        x2,
                        y2,
                        left=left,
                        top=top,
                        crop_w=crop_w,
                        crop_h=crop_h,
                        width=width,
                        height=height,
                    )
                    if size
                    else False
                )
                shifted = (x1 + left, y1 + top, x2 + left, y2 + top)
                raw.append((Detection(shifted, "ball", float(score), SOURCE), clipped))
    return _deduplicate_candidates(raw, config.nms_iou)


def select_ball(
    candidates: Sequence[Detection],
    *,
    candidate_filter: Callable[[Detection], bool] | None = None,
) -> Detection | None:
    """Choose the most confident ball candidate that passes ``candidate_filter``."""
    eligible = (
        candidates
        if candidate_filter is None
        else (candidate for candidate in candidates if candidate_filter(candidate))
    )
    return max(eligible, key=lambda det: det.confidence, default=None)


def detect_ball(
    model: Any,
    frame: np.ndarray,
    config: DetectionConfig,
    *,
    device: str = "cpu",
    candidate_filter: Callable[[Detection], bool] | None = None,
) -> Detection | None:
    """Return the most confident accepted ball box of ``frame``, or ``None``.

    ``candidate_filter`` (e.g. frame mask or external pitch filter) runs on every candidate
    above threshold before the winner is chosen so an invalid high-scoring box never hides
    a valid lower-scoring one.
    """
    candidates = detect_ball_candidates(model, frame, config, device=device)
    return select_ball(candidates, candidate_filter=candidate_filter)
