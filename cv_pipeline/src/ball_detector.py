"""Find the ball in one frame with a dedicated detector (TA-56).

Each call looks only at the frame it receives: there is no tracker, memory or
interpolation, so a frame without an accepted box simply has no ball.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from config import DetectionConfig
from models import BALL_CLASSES, Detection

SOURCE = "ball_model"


def tile_origins(length: int, size: int) -> list[int]:
    """Fewest tile origins, evenly spread, that cover ``length`` pixels."""
    if size <= 0 or length <= size:
        return [0]
    count = math.ceil(length / size)
    return [round(index * (length - size) / (count - 1)) for index in range(count)]


def ball_class_ids(model: Any) -> list[int]:
    names = getattr(model, "names", None) or {}
    items = names.items() if hasattr(names, "items") else enumerate(names)
    ids = sorted(int(key) for key, name in items if name in BALL_CLASSES)
    if not ids:
        raise ValueError(f"Ball model has no ball class (expected one of: {sorted(BALL_CLASSES)})")
    return ids


def detect_ball(
    model: Any, frame: np.ndarray, config: DetectionConfig, *, device: str = "cpu"
) -> Detection | None:
    """Return the most confident plausible ball box of ``frame``, or ``None``.

    ``ball_tile_size`` splits the frame so the ball keeps its pixels at inference
    (0 uses the whole frame). Boxes whose longer side exceeds ``ball_max_box_ratio``
    of the frame width are rejected: the model often takes a fallen player for a ball.
    """
    height, width = frame.shape[:2]
    size = config.ball_tile_size
    max_side = config.ball_max_box_ratio * width
    class_ids = ball_class_ids(model)
    best: Detection | None = None
    for top in tile_origins(height, size):
        for left in tile_origins(width, size):
            crop = frame[top : top + size, left : left + size] if size else frame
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
                if best is None or score > best.confidence:
                    shifted = (x1 + left, y1 + top, x2 + left, y2 + top)
                    best = Detection(shifted, "ball", float(score), SOURCE)
    return best
