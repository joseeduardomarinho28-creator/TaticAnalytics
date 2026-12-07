"""Interactive field calibration tool.

Select six to eight named field references, click them on a frame, inspect the
per-point error and visual overlay, then save the calibration as JSON.
"""

from __future__ import annotations

import argparse
import contextlib
import ctypes
import sys
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from calibration import CalibrationPoint, calculate_homography, draw_field_overlay, save_calibration
from field_model import FIELD_POINTS

WINDOW = "TaticAnalytics calibration"


@dataclass(frozen=True, slots=True)
class DisplayTransform:
    """Scale mapping between original frame pixels and resized window pixels."""

    original_width: int
    original_height: int
    display_width: int
    display_height: int
    scale: float

    def to_original(self, x: float, y: float) -> tuple[float, float]:
        if (
            self.display_width == self.original_width
            and self.display_height == self.original_height
        ):
            ox, oy = float(x), float(y)
        else:
            ox = float(x) * (self.original_width / self.display_width)
            oy = float(y) * (self.original_height / self.display_height)
        return (
            min(max(ox, 0.0), float(self.original_width - 1)),
            min(max(oy, 0.0), float(self.original_height - 1)),
        )

    def to_display(self, x: float, y: float) -> tuple[float, float]:
        if (
            self.display_width == self.original_width
            and self.display_height == self.original_height
        ):
            return float(x), float(y)
        return (
            float(x) * (self.display_width / self.original_width),
            float(y) * (self.display_height / self.original_height),
        )


def compute_display_transform(
    width: int, height: int, max_size: tuple[int, int]
) -> DisplayTransform:
    max_w, max_h = max_size
    if width <= 0 or height <= 0 or max_w <= 0 or max_h <= 0:
        raise ValueError("Image and display dimensions must be positive")
    scale = min(1.0, max_w / width, max_h / height)
    if scale >= 1.0:
        return DisplayTransform(width, height, width, height, 1.0)
    disp_w = max(1, min(max_w, int(width * scale)))
    disp_h = max(1, min(max_h, int(height * scale)))
    return DisplayTransform(width, height, disp_w, disp_h, scale)


def get_max_display_size(
    margin_w: float = 0.90,
    margin_h: float = 0.85,
    fallback: tuple[int, int] = (1280, 720),
) -> tuple[int, int]:
    if sys.platform == "win32":
        try:
            user32 = ctypes.windll.user32
            screen_w = int(user32.GetSystemMetrics(0))
            screen_h = int(user32.GetSystemMetrics(1))
            if screen_w > 0 and screen_h > 0:
                return max(320, int(screen_w * margin_w)), max(240, int(screen_h * margin_h))
        except Exception:
            pass
    return fallback


def resize_for_display(
    image: np.ndarray, max_size: tuple[int, int] | None = None
) -> tuple[np.ndarray, DisplayTransform]:
    height, width = image.shape[:2]
    transform = compute_display_transform(width, height, max_size or get_max_display_size())
    if transform.scale >= 1.0:
        return image, transform
    resized = cv2.resize(
        image,
        (transform.display_width, transform.display_height),
        interpolation=cv2.INTER_AREA,
    )
    return resized, transform


def ascii_text(text: str) -> str:
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")


def add_banner(
    image: np.ndarray,
    lines: Sequence[str],
    *,
    bg_color: tuple[int, int, int] = (20, 20, 20),
    text_color: tuple[int, int, int] = (0, 255, 255),
) -> tuple[np.ndarray, int]:
    """Return a new image with a header strip above the frame so no pixels are covered."""
    if not lines:
        return image.copy(), 0
    bar_height = 12 + 24 * len(lines)
    bar = np.full((bar_height, image.shape[1], 3), bg_color, dtype=image.dtype)
    for idx, line in enumerate(lines):
        cv2.putText(
            bar,
            ascii_text(line),
            (12, 22 + 24 * idx),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            text_color,
            2 if idx == 0 else 1,
            cv2.LINE_AA,
        )
    return np.vstack((bar, image)), bar_height


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", help="Frame image used for calibration")
    parser.add_argument("--output", required=True, help="Calibration JSON path")
    parser.add_argument("--overlay-output", help="Optional path for the visual verification image")
    parser.add_argument("--frame-index", type=int, default=1)
    parser.add_argument("--points", help="Comma-separated field point names; prompts when omitted")
    parser.add_argument("--ransac-threshold", type=float, default=1.0)
    parser.add_argument(
        "--allow-four",
        action="store_true",
        help="Allow 4-5 points; 6-8 is recommended",
    )
    return parser.parse_args()


def choose_points(raw: str | None, allow_four: bool) -> list[str]:
    if raw:
        names = [name.strip() for name in raw.split(",") if name.strip()]
    else:
        print("Available points (quality A is preferred):")
        for name, point in FIELD_POINTS.items():
            print(f"  {name:42} ({point.x:6.2f}, {point.y:5.2f}) quality {point.quality}")
        raw_names = input("Enter 6-8 point names, comma-separated: ")
        names = [name.strip() for name in raw_names.split(",")]

    unknown = [name for name in names if name not in FIELD_POINTS]
    if unknown:
        raise ValueError(f"Unknown field point(s): {', '.join(unknown)}")
    if len(names) != len(set(names)):
        raise ValueError("Each field point may be selected only once")
    minimum = 4 if allow_four else 6
    if not minimum <= len(names) <= 8:
        raise ValueError(f"Select between {minimum} and 8 points")
    return names


def destroy_window_safely(window_name: str) -> None:
    with contextlib.suppress(cv2.error):
        cv2.destroyWindow(window_name)


def collect_clicks(
    image,
    names: list[str],
    *,
    max_display_size: tuple[int, int] | None = None,
    labels: dict[str, str] | None = None,
    header: str | None = None,
    allow_actions: bool = False,
):
    banner_lines = 3 if header else 2
    banner_height = 12 + 24 * banner_lines
    max_w, max_h = max_display_size or get_max_display_size()
    display_image, transform = resize_for_display(image, (max_w, max(200, max_h - banner_height)))
    clicks: list[tuple[float, float]] = []

    def mouse(event, x, y, _flags, _data):
        image_y = y - banner_height
        if (
            event == cv2.EVENT_LBUTTONDOWN
            and len(clicks) < len(names)
            and 0 <= x < transform.display_width
            and 0 <= image_y < transform.display_height
        ):
            clicks.append(transform.to_original(x, image_y))

    cv2.namedWindow(WINDOW, cv2.WINDOW_NORMAL)
    cv2.resizeWindow(WINDOW, transform.display_width, transform.display_height + banner_height)
    cv2.setMouseCallback(WINDOW, mouse)
    try:
        while True:
            frame_canvas = display_image.copy()
            for index, (ox, oy) in enumerate(clicks):
                dx, dy = transform.to_display(ox, oy)
                px, py = round(dx), round(dy)
                cv2.circle(frame_canvas, (px, py), 5, (0, 255, 0), -1)
                cv2.drawMarker(frame_canvas, (px, py), (0, 0, 0), cv2.MARKER_CROSS, 12, 1)
                tag = f"{index + 1}. {names[index]}"
                cv2.putText(
                    frame_canvas,
                    ascii_text(tag),
                    (px + 8, max(20, py - 8)),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.5,
                    (0, 255, 0),
                    1,
                    cv2.LINE_AA,
                )
            if len(clicks) < len(names):
                current = names[len(clicks)]
                desc = labels[current] if labels and current in labels else current
                prompt = f"Clique ({len(clicks) + 1}/{len(names)}): {desc}"
            else:
                prompt = "Todos os pontos marcados - ENTER confirma"
            controls = (
                "U: desfazer | R: limpar cliques | C: trocar pontos | P: pular | ESC: sair"
                if allow_actions
                else "ENTER: salvar | U: desfazer | R: limpar | ESC: cancelar"
            )
            banner = [line for line in (header, prompt, controls) if line]
            canvas, _ = add_banner(frame_canvas, banner)
            cv2.imshow(WINDOW, canvas)
            key = cv2.waitKey(20) & 0xFF
            if cv2.getWindowProperty(WINDOW, cv2.WND_PROP_VISIBLE) < 1 or key == 27:
                if allow_actions:
                    return "quit", []
                raise KeyboardInterrupt("Calibration cancelled")
            if key in (ord("u"), ord("U")) and clicks:
                clicks.pop()
            elif key in (ord("r"), ord("R")):
                clicks.clear()
            elif allow_actions and key in (ord("c"), ord("C")):
                return "change_points", []
            elif allow_actions and key in (ord("p"), ord("P")):
                return "skip", []
            elif key in (10, 13) and len(clicks) == len(names):
                return ("confirm", clicks) if allow_actions else clicks
    finally:
        destroy_window_safely(WINDOW)


def main() -> int:
    args = parse_args()
    names = choose_points(args.points, args.allow_four)
    image = cv2.imread(args.image)
    if image is None:
        raise FileNotFoundError(f"Could not open image: {args.image}")

    clicks = collect_clicks(image, names)
    points = [
        CalibrationPoint.from_field_point(FIELD_POINTS[name], click)
        for name, click in zip(names, clicks, strict=True)
    ]
    result = calculate_homography(points, args.ransac_threshold)

    print("Calibration error by point:")
    for point, error, inlier in zip(
        result.points,
        result.errors_metres,
        result.inliers,
        strict=True,
    ):
        print(f"  {point.name:42} {error:7.3f} m  {'inlier' if inlier else 'OUTLIER'}")
    print(f"RMSE: {result.rmse_metres:.3f} m | maximum: {result.max_error_metres:.3f} m")

    save_calibration(
        args.output,
        result,
        frame_source=str(Path(args.image)),
        frame_index=args.frame_index,
        image_size=(image.shape[1], image.shape[0]),
    )
    overlay = draw_field_overlay(image, result.matrix)
    overlay_path = args.overlay_output or str(Path(args.output).with_suffix(".overlay.jpg"))
    if not cv2.imwrite(overlay_path, overlay):
        raise OSError(f"Could not save overlay image: {overlay_path}")
    print(f"Calibration saved to {args.output}")
    print(f"Visual verification saved to {overlay_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
