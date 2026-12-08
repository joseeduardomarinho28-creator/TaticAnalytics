"""Interactive field calibration tool.

Select six to eight named field references, click them on a frame, inspect the
per-point error and visual overlay, then save the calibration as JSON.
"""

from __future__ import annotations

import argparse
import contextlib
import ctypes
import sys
import threading
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from calibration import (
    DEFAULT_RANSAC_THRESHOLD_METRES,
    CalibrationPoint,
    calculate_homography,
    draw_field_overlay,
    save_calibration,
)
from field_model import FIELD_POINTS

WINDOW = "TaticAnalytics calibration"
_DPI_AWARENESS_INITIALIZED = False


def enable_dpi_awareness() -> bool:
    """Enable Windows DPI awareness so screen sizes and windows use native pixels."""
    global _DPI_AWARENESS_INITIALIZED
    if sys.platform != "win32":
        return False
    if _DPI_AWARENESS_INITIALIZED:
        return True
    windll = getattr(ctypes, "windll", None)
    if windll is None:
        return False
    try:
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 == -4
        windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        _DPI_AWARENESS_INITIALIZED = True
        return True
    except Exception:
        pass
    try:
        # PROCESS_PER_MONITOR_DPI_AWARE == 2
        windll.shcore.SetProcessDpiAwareness(2)
        _DPI_AWARENESS_INITIALIZED = True
        return True
    except Exception:
        pass
    try:
        windll.user32.SetProcessDPIAware()
        _DPI_AWARENESS_INITIALIZED = True
        return True
    except Exception:
        return False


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


@dataclass(frozen=True, slots=True)
class Viewport:
    """Zoomable and pannable view mapping between display canvas and original frame pixels."""

    original_width: int
    original_height: int
    display_width: int
    display_height: int
    zoom: float = 1.0
    center_x: float = 0.0
    center_y: float = 0.0
    min_zoom: float = 1.0
    max_zoom: float = 8.0

    @classmethod
    def from_transform(cls, transform: DisplayTransform) -> Viewport:
        return cls(
            original_width=transform.original_width,
            original_height=transform.original_height,
            display_width=transform.display_width,
            display_height=transform.display_height,
            zoom=1.0,
            center_x=transform.original_width / 2.0,
            center_y=transform.original_height / 2.0,
        )

    def _clamped_center(self, zoom: float, cx: float, cy: float) -> tuple[float, float]:
        view_w = self.original_width / zoom
        view_h = self.original_height / zoom
        half_w = view_w / 2.0
        half_h = view_h / 2.0
        clamped_x = min(max(cx, half_w), self.original_width - half_w)
        clamped_y = min(max(cy, half_h), self.original_height - half_h)
        return clamped_x, clamped_y

    def view_rect(self) -> tuple[float, float, float, float]:
        view_w = self.original_width / self.zoom
        view_h = self.original_height / self.zoom
        cx, cy = self._clamped_center(self.zoom, self.center_x, self.center_y)
        return cx - view_w / 2.0, cy - view_h / 2.0, view_w, view_h

    def to_original(self, dx: float, dy: float) -> tuple[float, float]:
        x0, y0, view_w, view_h = self.view_rect()
        ox = x0 + (float(dx) / self.display_width) * view_w
        oy = y0 + (float(dy) / self.display_height) * view_h
        return (
            min(max(ox, 0.0), float(self.original_width - 1)),
            min(max(oy, 0.0), float(self.original_height - 1)),
        )

    def to_display(self, ox: float, oy: float) -> tuple[float, float]:
        x0, y0, view_w, view_h = self.view_rect()
        dx = (float(ox) - x0) * (self.display_width / view_w)
        dy = (float(oy) - y0) * (self.display_height / view_h)
        return dx, dy

    def zoom_at(self, factor: float, dx: float, dy: float) -> Viewport:
        new_zoom = min(max(self.zoom * factor, self.min_zoom), self.max_zoom)
        if abs(new_zoom - self.zoom) < 1e-9:
            return self
        ox, oy = self.to_original(dx, dy)
        new_view_w = self.original_width / new_zoom
        new_view_h = self.original_height / new_zoom
        frac_x = min(max(float(dx) / self.display_width, 0.0), 1.0)
        frac_y = min(max(float(dy) / self.display_height, 0.0), 1.0)
        new_x0 = ox - frac_x * new_view_w
        new_y0 = oy - frac_y * new_view_h
        cx, cy = self._clamped_center(
            new_zoom, new_x0 + new_view_w / 2.0, new_y0 + new_view_h / 2.0
        )
        return Viewport(
            self.original_width,
            self.original_height,
            self.display_width,
            self.display_height,
            zoom=new_zoom,
            center_x=cx,
            center_y=cy,
            min_zoom=self.min_zoom,
            max_zoom=self.max_zoom,
        )

    def pan_by_display(self, delta_dx: float, delta_dy: float) -> Viewport:
        if self.zoom <= 1.0 + 1e-9:
            return self
        _x0, _y0, view_w, view_h = self.view_rect()
        shift_x = float(delta_dx) * (view_w / self.display_width)
        shift_y = float(delta_dy) * (view_h / self.display_height)
        cx, cy = self._clamped_center(self.zoom, self.center_x - shift_x, self.center_y - shift_y)
        return Viewport(
            self.original_width,
            self.original_height,
            self.display_width,
            self.display_height,
            zoom=self.zoom,
            center_x=cx,
            center_y=cy,
            min_zoom=self.min_zoom,
            max_zoom=self.max_zoom,
        )

    def reset(self) -> Viewport:
        return Viewport(
            self.original_width,
            self.original_height,
            self.display_width,
            self.display_height,
            zoom=1.0,
            center_x=self.original_width / 2.0,
            center_y=self.original_height / 2.0,
            min_zoom=self.min_zoom,
            max_zoom=self.max_zoom,
        )

    def render(self, image: np.ndarray) -> np.ndarray:
        x0, y0, view_w, view_h = self.view_rect()
        if self.zoom <= 1.0 + 1e-9:
            if (
                self.display_width == self.original_width
                and self.display_height == self.original_height
            ):
                return image.copy()
            return cv2.resize(
                image,
                (self.display_width, self.display_height),
                interpolation=cv2.INTER_AREA,
            )
        sx = self.display_width / view_w
        sy = self.display_height / view_h
        affine = np.array([[sx, 0.0, -x0 * sx], [0.0, sy, -y0 * sy]], dtype=np.float64)
        interp = cv2.INTER_AREA if sx < 1.0 else cv2.INTER_LINEAR
        return cv2.warpAffine(
            image,
            affine,
            (self.display_width, self.display_height),
            flags=interp,
            borderMode=cv2.BORDER_REPLICATE,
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


def get_screen_size(fallback: tuple[int, int] = (1440, 900)) -> tuple[int, int]:
    if sys.platform == "win32":
        enable_dpi_awareness()
        try:
            user32 = ctypes.windll.user32
            screen_w = int(user32.GetSystemMetrics(0))
            screen_h = int(user32.GetSystemMetrics(1))
            if screen_w > 0 and screen_h > 0:
                return screen_w, screen_h
        except Exception:
            pass
    return fallback


def get_max_display_size(
    margin_w: float = 0.90,
    margin_h: float = 0.85,
    fallback: tuple[int, int] = (1280, 720),
) -> tuple[int, int]:
    if sys.platform == "win32":
        enable_dpi_awareness()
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


def _mouse_wheel_delta(flags: int) -> int:
    if hasattr(cv2, "getMouseWheelDelta"):
        try:
            return int(cv2.getMouseWheelDelta(flags))
        except Exception:
            pass
    delta = (flags >> 16) & 0xFFFF
    return delta - 0x10000 if delta >= 0x8000 else delta


def destroy_window_safely(window_name: str) -> None:
    with contextlib.suppress(cv2.error):
        cv2.destroyWindow(window_name)


def show_zoomable_window_and_wait(
    window_name: str,
    image: np.ndarray,
    banner: Sequence[str],
    key_map: dict[int, str],
    *,
    max_display_size: tuple[int, int] | None = None,
    bg_color: tuple[int, int, int] = (20, 20, 20),
    text_color: tuple[int, int, int] = (0, 255, 255),
    close_action: str = "quit",
    allow_zoom: bool = True,
) -> str:
    """Show a window with optional mouse-wheel/keyboard zoom and right-drag pan."""
    enable_dpi_awareness()
    bar_height = 12 + 24 * len(banner) if banner else 0
    max_w, max_h = max_display_size or get_max_display_size()
    height, width = image.shape[:2]
    transform = compute_display_transform(width, height, (max_w, max(200, max_h - bar_height)))
    state: dict[str, object] = {
        "viewport": Viewport.from_transform(transform),
        "banner_height": bar_height,
        "drag_start": None,
        "cursor": None,
        "dirty": True,
    }

    def mouse(event: int, x: int, y: int, flags: int, _data: object) -> None:
        if not allow_zoom:
            return
        cur_bar = int(state["banner_height"])
        image_y = y - cur_bar
        vp = state["viewport"]
        assert isinstance(vp, Viewport)
        inside = 0 <= x < vp.display_width and 0 <= image_y < vp.display_height
        if event == cv2.EVENT_MOUSEMOVE:
            state["cursor"] = (x, image_y) if inside else None
            drag = state["drag_start"]
            if drag is not None:
                prev_x, prev_y = drag
                state["viewport"] = vp.pan_by_display(x - prev_x, image_y - prev_y)
                state["drag_start"] = (x, image_y)
                state["dirty"] = True
        elif event in (cv2.EVENT_RBUTTONDOWN, cv2.EVENT_MBUTTONDOWN) and inside:
            state["drag_start"] = (x, image_y)
        elif event in (cv2.EVENT_RBUTTONUP, cv2.EVENT_MBUTTONUP):
            state["drag_start"] = None
        elif event == cv2.EVENT_MOUSEWHEEL and inside:
            delta = _mouse_wheel_delta(flags)
            factor = 1.35 if delta > 0 else (1.0 / 1.35)
            state["viewport"] = vp.zoom_at(factor, x, image_y)
            state["dirty"] = True

    cv2.namedWindow(window_name, cv2.WINDOW_NORMAL)
    cv2.resizeWindow(window_name, transform.display_width, transform.display_height + bar_height)
    if allow_zoom:
        cv2.setMouseCallback(window_name, mouse)

    cached_canvas: np.ndarray | None = None
    try:
        while True:
            if state["dirty"] or cached_canvas is None:
                vp = state["viewport"]
                assert isinstance(vp, Viewport)
                view = vp.render(image)
                lines = list(banner)
                if allow_zoom and lines and vp.zoom > 1.01:
                    lines[0] = f"{lines[0]} [Zoom {vp.zoom:.1f}x - 0: reset]"
                cached_canvas, state["banner_height"] = add_banner(
                    view, lines, bg_color=bg_color, text_color=text_color
                )
                state["dirty"] = False
            cv2.imshow(window_name, cached_canvas)
            key = cv2.waitKey(30) & 0xFF
            if cv2.getWindowProperty(window_name, cv2.WND_PROP_VISIBLE) < 1:
                return close_action
            if allow_zoom and key in (ord("+"), ord("=")):
                vp = state["viewport"]
                assert isinstance(vp, Viewport)
                cx, cy = state["cursor"] or (vp.display_width / 2.0, vp.display_height / 2.0)
                state["viewport"] = vp.zoom_at(1.35, cx, cy)
                state["dirty"] = True
                continue
            if allow_zoom and key in (ord("-"), ord("_")):
                vp = state["viewport"]
                assert isinstance(vp, Viewport)
                cx, cy = state["cursor"] or (vp.display_width / 2.0, vp.display_height / 2.0)
                state["viewport"] = vp.zoom_at(1.0 / 1.35, cx, cy)
                state["dirty"] = True
                continue
            if allow_zoom and key == ord("0"):
                vp = state["viewport"]
                assert isinstance(vp, Viewport)
                state["viewport"] = vp.reset()
                state["dirty"] = True
                continue
            if key in key_map:
                return key_map[key]
    finally:
        destroy_window_safely(window_name)


class LiveSelectionViewer:
    """Keep the current frame (zoomable) and field map open while the user chooses points."""

    FRAME_WINDOW = "TaticAnalytics - Quadro"
    MAP_WINDOW = "TaticAnalytics - Mapa do campo"

    def __init__(
        self,
        image: np.ndarray,
        header: str,
        field_map: np.ndarray,
        *,
        max_display_size: tuple[int, int] | None = None,
    ) -> None:
        self._image = image
        self._header = header
        self._field_map = field_map
        self._max_display_size = max_display_size
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._reopen_frame = threading.Event()
        self._reopen_map = threading.Event()
        self._error: BaseException | None = None
        self._thread: threading.Thread | None = None

    def reopen_frame(self) -> None:
        self._reopen_frame.set()

    def reopen_map(self) -> None:
        self._reopen_map.set()

    def __enter__(self) -> LiveSelectionViewer:
        enable_dpi_awareness()
        self._thread = threading.Thread(
            target=self._run, name="tatic-live-selection-viewer", daemon=True
        )
        self._thread.start()
        self._ready.wait(timeout=5.0)
        if self._error is not None:
            self._stop.set()
            self._thread.join(timeout=5.0)
            raise self._error
        return self

    def __exit__(self, *_exc: object) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5.0)
            self._thread = None

    def _run(self) -> None:
        screen_w, screen_h = get_screen_size()
        if self._max_display_size is not None:
            max_total_w, max_total_h = self._max_display_size
        else:
            max_total_w = int(screen_w * 0.96)
            max_total_h = int(screen_h * 0.64)

        frame_banner = [
            self._header,
            "Veja o quadro enquanto digita | Roda/+/-: zoom | Dir-arrasta: mover | 0: 100%",
        ]
        map_banner = ["Mapa dos 39 pontos (105m x 68m) - deixe aberto enquanto digita no terminal"]
        frame_bar_h = 12 + 24 * len(frame_banner)
        map_bar_h = 12 + 24 * len(map_banner)

        frame_max_w = max(360, int(max_total_w * 0.58))
        map_max_w = max(320, max_total_w - frame_max_w - 24)
        frame_h_avail = max(200, max_total_h - frame_bar_h)
        map_h_avail = max(200, max_total_h - map_bar_h)

        img_h, img_w = self._image.shape[:2]
        frame_tf = compute_display_transform(img_w, img_h, (frame_max_w, frame_h_avail))
        map_disp, map_tf = resize_for_display(self._field_map, (map_max_w, map_h_avail))
        map_canvas, _ = add_banner(map_disp, map_banner)

        state: dict[str, object] = {
            "viewport": Viewport.from_transform(frame_tf),
            "banner_height": frame_bar_h,
            "drag_start": None,
            "dirty": True,
        }

        def frame_mouse(event: int, x: int, y: int, flags: int, _data: object) -> None:
            image_y = y - int(state["banner_height"])
            vp = state["viewport"]
            assert isinstance(vp, Viewport)
            inside = 0 <= x < vp.display_width and 0 <= image_y < vp.display_height
            if event == cv2.EVENT_MOUSEMOVE and state["drag_start"] is not None:
                prev_x, prev_y = state["drag_start"]
                state["viewport"] = vp.pan_by_display(x - prev_x, image_y - prev_y)
                state["drag_start"] = (x, image_y)
                state["dirty"] = True
            elif event in (cv2.EVENT_RBUTTONDOWN, cv2.EVENT_MBUTTONDOWN) and inside:
                state["drag_start"] = (x, image_y)
            elif event in (cv2.EVENT_RBUTTONUP, cv2.EVENT_MBUTTONUP):
                state["drag_start"] = None
            elif event == cv2.EVENT_MOUSEWHEEL and inside:
                delta = _mouse_wheel_delta(flags)
                factor = 1.35 if delta > 0 else (1.0 / 1.35)
                state["viewport"] = vp.zoom_at(factor, x, image_y)
                state["dirty"] = True

        def open_frame_window() -> None:
            cv2.namedWindow(self.FRAME_WINDOW, cv2.WINDOW_NORMAL)
            cv2.resizeWindow(
                self.FRAME_WINDOW, frame_tf.display_width, frame_tf.display_height + frame_bar_h
            )
            with contextlib.suppress(cv2.error):
                cv2.moveWindow(self.FRAME_WINDOW, 12, 12)
            cv2.setMouseCallback(self.FRAME_WINDOW, frame_mouse)
            state["dirty"] = True

        def open_map_window() -> None:
            cv2.namedWindow(self.MAP_WINDOW, cv2.WINDOW_NORMAL)
            cv2.resizeWindow(
                self.MAP_WINDOW, map_tf.display_width, map_tf.display_height + map_bar_h
            )
            with contextlib.suppress(cv2.error):
                cv2.moveWindow(self.MAP_WINDOW, frame_tf.display_width + 28, 12)
            cv2.imshow(self.MAP_WINDOW, map_canvas)

        frame_open = False
        map_open = False
        cached_frame: np.ndarray | None = None
        try:
            open_frame_window()
            frame_open = True
            open_map_window()
            map_open = True
            vp = state["viewport"]
            assert isinstance(vp, Viewport)
            cached_frame, state["banner_height"] = add_banner(vp.render(self._image), frame_banner)
            cv2.imshow(self.FRAME_WINDOW, cached_frame)
            state["dirty"] = False
            cv2.waitKey(1)
        except BaseException as exc:
            self._error = exc
            self._ready.set()
            return

        self._ready.set()
        try:
            while not self._stop.is_set():
                if self._reopen_frame.is_set():
                    self._reopen_frame.clear()
                    open_frame_window()
                    frame_open = True
                if self._reopen_map.is_set():
                    self._reopen_map.clear()
                    open_map_window()
                    map_open = True

                if frame_open:
                    try:
                        visible = cv2.getWindowProperty(self.FRAME_WINDOW, cv2.WND_PROP_VISIBLE)
                    except cv2.error:
                        visible = 0
                    if visible < 1:
                        frame_open = False
                    elif state["dirty"] or cached_frame is None:
                        vp = state["viewport"]
                        assert isinstance(vp, Viewport)
                        lines = list(frame_banner)
                        if vp.zoom > 1.01:
                            lines[0] = f"{self._header} [Zoom {vp.zoom:.1f}x]"
                        cached_frame, state["banner_height"] = add_banner(
                            vp.render(self._image), lines
                        )
                        cv2.imshow(self.FRAME_WINDOW, cached_frame)
                        state["dirty"] = False

                if map_open:
                    try:
                        if cv2.getWindowProperty(self.MAP_WINDOW, cv2.WND_PROP_VISIBLE) < 1:
                            map_open = False
                    except cv2.error:
                        map_open = False

                key = cv2.waitKey(25) & 0xFF
                if frame_open and key in (ord("+"), ord("=")):
                    vp = state["viewport"]
                    assert isinstance(vp, Viewport)
                    state["viewport"] = vp.zoom_at(
                        1.35, vp.display_width / 2.0, vp.display_height / 2.0
                    )
                    state["dirty"] = True
                elif frame_open and key in (ord("-"), ord("_")):
                    vp = state["viewport"]
                    assert isinstance(vp, Viewport)
                    state["viewport"] = vp.zoom_at(
                        1.0 / 1.35, vp.display_width / 2.0, vp.display_height / 2.0
                    )
                    state["dirty"] = True
                elif frame_open and key == ord("0"):
                    vp = state["viewport"]
                    assert isinstance(vp, Viewport)
                    state["viewport"] = vp.reset()
                    state["dirty"] = True
        finally:
            destroy_window_safely(self.FRAME_WINDOW)
            destroy_window_safely(self.MAP_WINDOW)
            with contextlib.suppress(cv2.error):
                cv2.waitKey(1)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", help="Frame image used for calibration")
    parser.add_argument("--output", required=True, help="Calibration JSON path")
    parser.add_argument("--overlay-output", help="Optional path for the visual verification image")
    parser.add_argument("--frame-index", type=int, default=1)
    parser.add_argument("--points", help="Comma-separated field point names; prompts when omitted")
    parser.add_argument("--ransac-threshold", type=float, default=DEFAULT_RANSAC_THRESHOLD_METRES)
    parser.add_argument(
        "--allow-four",
        action="store_true",
        help="Allow 4-5 points; NOT recommended (4 points always yield RMSE=0)",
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


def collect_clicks(
    image,
    names: list[str],
    *,
    max_display_size: tuple[int, int] | None = None,
    labels: dict[str, str] | None = None,
    header: str | None = None,
    allow_actions: bool = False,
):
    enable_dpi_awareness()
    banner_lines = 3 if header else 2
    initial_banner_height = 12 + 24 * banner_lines
    max_w, max_h = max_display_size or get_max_display_size()
    height, width = image.shape[:2]
    transform = compute_display_transform(
        width, height, (max_w, max(200, max_h - initial_banner_height))
    )
    clicks: list[tuple[float, float]] = []
    state: dict[str, object] = {
        "viewport": Viewport.from_transform(transform),
        "banner_height": initial_banner_height,
        "drag_start": None,
        "cursor": None,
        "pending_confirm": None,
        "view_dirty": True,
    }

    def mouse(event, x, y, flags, _data):
        image_y = y - int(state["banner_height"])
        vp = state["viewport"]
        assert isinstance(vp, Viewport)
        inside = 0 <= x < vp.display_width and 0 <= image_y < vp.display_height
        if event == cv2.EVENT_MOUSEMOVE:
            state["cursor"] = (x, image_y) if inside else None
            drag = state["drag_start"]
            if drag is not None:
                prev_x, prev_y = drag
                state["viewport"] = vp.pan_by_display(x - prev_x, image_y - prev_y)
                state["drag_start"] = (x, image_y)
                state["view_dirty"] = True
        elif event in (cv2.EVENT_RBUTTONDOWN, cv2.EVENT_MBUTTONDOWN) and inside:
            state["drag_start"] = (x, image_y)
        elif event in (cv2.EVENT_RBUTTONUP, cv2.EVENT_MBUTTONUP):
            state["drag_start"] = None
        elif event == cv2.EVENT_MOUSEWHEEL and inside:
            delta = _mouse_wheel_delta(flags)
            factor = 1.35 if delta > 0 else (1.0 / 1.35)
            state["viewport"] = vp.zoom_at(factor, x, image_y)
            state["view_dirty"] = True
        elif (
            event == cv2.EVENT_LBUTTONDOWN
            and state["pending_confirm"] is None
            and len(clicks) < len(names)
            and inside
        ):
            clicks.append(vp.to_original(x, image_y))

    cv2.namedWindow(WINDOW, cv2.WINDOW_NORMAL)
    cv2.resizeWindow(
        WINDOW, transform.display_width, transform.display_height + initial_banner_height
    )
    cv2.setMouseCallback(WINDOW, mouse)
    cached_view: np.ndarray | None = None
    try:
        while True:
            vp = state["viewport"]
            assert isinstance(vp, Viewport)
            if state["view_dirty"] or cached_view is None:
                cached_view = vp.render(image)
                state["view_dirty"] = False
            frame_canvas = cached_view.copy()

            cursor = state["cursor"]
            if cursor is not None and state["pending_confirm"] is None:
                cx, cy = int(cursor[0]), int(cursor[1])
                cv2.line(frame_canvas, (cx, 0), (cx, vp.display_height - 1), (180, 220, 180), 1)
                cv2.line(frame_canvas, (0, cy), (vp.display_width - 1, cy), (180, 220, 180), 1)

            for index, (ox, oy) in enumerate(clicks):
                dx, dy = vp.to_display(ox, oy)
                px, py = round(dx), round(dy)
                if not (0 <= px < vp.display_width and 0 <= py < vp.display_height):
                    continue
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

            zoom_tag = f" [Zoom {vp.zoom:.1f}x]" if vp.zoom > 1.01 else ""
            header_line = f"{header}{zoom_tag}" if header else None
            pending = state["pending_confirm"]
            bg_color = (20, 20, 20)
            text_color = (0, 255, 255)
            if pending == "skip":
                prompt = "CONFIRMAR: pular este quadro? (retomavel com --include-skipped)"
                controls = "P ou ENTER: confirmar pular | Qualquer outra tecla: continuar clicando"
                bg_color = (25, 65, 130)
                text_color = (255, 255, 255)
            elif pending == "quit":
                prompt = f"CONFIRMAR: descartar {len(clicks)} clique(s) deste quadro e sair?"
                controls = "ESC ou ENTER: sair salvando quadros anteriores | Outra tecla: continuar"
                bg_color = (25, 25, 120)
                text_color = (255, 255, 255)
            else:
                if len(clicks) < len(names):
                    current = names[len(clicks)]
                    desc = labels[current] if labels and current in labels else current
                    suffix = " (se nao ve o ponto, aperte C)" if allow_actions else ""
                    prompt = f"Clique ({len(clicks) + 1}/{len(names)}): {desc}{suffix}"
                else:
                    prompt = "Todos os pontos marcados - ENTER confirma"
                controls = (
                    "Roda/+/-: zoom | Dir-arrasta: mover | 0: 100% | U: desfazer | "
                    "R: limpar | C: trocar pontos | P: pular | ESC: sair"
                    if allow_actions
                    else "ENTER: salvar | Roda/+/-: zoom | Dir-arrasta: mover | "
                    "0: 100% | U: desfazer | R: limpar | ESC: cancelar"
                )
            banner = [line for line in (header_line, prompt, controls) if line]
            canvas, state["banner_height"] = add_banner(
                frame_canvas, banner, bg_color=bg_color, text_color=text_color
            )
            cv2.imshow(WINDOW, canvas)
            key = cv2.waitKey(20) & 0xFF
            if cv2.getWindowProperty(WINDOW, cv2.WND_PROP_VISIBLE) < 1:
                if allow_actions:
                    return "quit", []
                raise KeyboardInterrupt("Calibration cancelled")

            if pending == "skip":
                if key in (ord("p"), ord("P"), 10, 13):
                    return "skip", []
                if key not in (0, 255):
                    state["pending_confirm"] = None
                continue
            if pending == "quit":
                if key in (27, 10, 13):
                    return "quit", []
                if key not in (0, 255):
                    state["pending_confirm"] = None
                continue

            if key == 27:
                if allow_actions:
                    if clicks:
                        state["pending_confirm"] = "quit"
                        continue
                    return "quit", []
                raise KeyboardInterrupt("Calibration cancelled")
            if key in (ord("+"), ord("=")):
                cx, cy = state["cursor"] or (vp.display_width / 2.0, vp.display_height / 2.0)
                state["viewport"] = vp.zoom_at(1.35, cx, cy)
                state["view_dirty"] = True
            elif key in (ord("-"), ord("_")):
                cx, cy = state["cursor"] or (vp.display_width / 2.0, vp.display_height / 2.0)
                state["viewport"] = vp.zoom_at(1.0 / 1.35, cx, cy)
                state["view_dirty"] = True
            elif key == ord("0"):
                state["viewport"] = vp.reset()
                state["view_dirty"] = True
            elif key in (ord("u"), ord("U")) and clicks:
                clicks.pop()
            elif key in (ord("r"), ord("R")):
                clicks.clear()
            elif allow_actions and key in (ord("c"), ord("C")):
                return "change_points", []
            elif allow_actions and key in (ord("p"), ord("P")):
                state["pending_confirm"] = "skip"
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
