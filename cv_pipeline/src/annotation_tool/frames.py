"""Video and image-folder readers with bounded background read-ahead."""

import hashlib
import logging
import math
import re
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Lock

import cv2
from PIL import Image

from .session import Source, integer

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".bmp", ".webp", ".tif", ".tiff"}
VIDEO_EXTENSIONS = {".mp4", ".avi", ".mov", ".mkv", ".m4v", ".webm"}
MAX_SOURCES = 1000
# 40 frames of 1920 x 1080; PIL holds an RGB pixel in 4 bytes.
CACHE_BYTES = 40 * 1920 * 1080 * 4


def natural_key(path):
    return [int(part) if part.isdigit() else part for part in re.split(r"(\d+)", path.name.lower())]


def file_number(path):
    """The last number in a file name, such as 1730 for frame_001730.png, or None."""
    numbers = re.findall(r"[0-9]+", path.stem)
    return int(numbers[-1]) if numbers else None


def list_sources(folder):
    """Videos and image folders of `folder`, also one level down (match/clip), in natural order."""
    found = []

    def scan(current, depth):
        for entry in sorted(current.iterdir(), key=lambda item: (natural_key(item), item.name)):
            if len(found) >= MAX_SOURCES:
                return
            if entry.is_dir() and not entry.is_symlink() and not entry.is_junction():
                if any(
                    item.suffix.lower() in IMAGE_EXTENSIONS and item.is_file()
                    for item in entry.iterdir()
                ):
                    found.append(entry.resolve())
                elif depth:
                    scan(entry, depth - 1)
            elif entry.suffix.lower() in VIDEO_EXTENSIONS and entry.is_file():
                found.append(entry.resolve())

    scan(Path(folder), 1)
    return found


def check_size(width, height):
    """Refuse a frame that alone would not fit in the cache."""
    if 4 * width * height > CACHE_BYTES:
        raise ValueError(
            f"Quadro grande demais: {width} x {height} ocupa {4 * width * height / 1e6:.0f} MB "
            f"e o limite é {CACHE_BYTES / 1e6:.0f} MB. Reduza a resolução do vídeo ou das imagens."
        )


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


class Frames:
    def __init__(self, path, *, capacity=40):
        self.path = Path(path).resolve(strict=True)
        self.capacity = integer(capacity, 1, 1024)
        self.cache = OrderedDict()
        self.lock = Lock()
        self.capture = None
        self.files = []
        self.fps = None
        self.pending = None
        try:
            if self.path.is_dir():
                self.files = sorted(
                    (
                        file
                        for file in self.path.iterdir()
                        if file.is_file() and file.suffix.lower() in IMAGE_EXTENSIONS
                    ),
                    key=lambda file: (natural_key(file), file.name),
                )
                if not self.files:
                    raise ValueError("A pasta não contém imagens compatíveis.")
                kind, count = "images", len(self.files)
                manifest = hashlib.sha256()
                for file in self.files:
                    manifest.update(file.name.encode("utf-8") + b"\0")
                    manifest.update(bytes.fromhex(digest(file)))
                fingerprint = manifest.hexdigest()
            else:
                kind = "video"
                self.capture = cv2.VideoCapture(str(self.path))
                if not self.capture.isOpened():
                    raise ValueError("Não foi possível abrir o vídeo.")
                check_size(
                    int(self.capture.get(cv2.CAP_PROP_FRAME_WIDTH)),
                    int(self.capture.get(cv2.CAP_PROP_FRAME_HEIGHT)),
                )
                count = int(self.capture.get(cv2.CAP_PROP_FRAME_COUNT))
                fps = self.capture.get(cv2.CAP_PROP_FPS)
                self.fps = fps if math.isfinite(fps) and fps > 0 else None
                fingerprint = digest(self.path)
            first = self._read(1)
            self.source = Source(kind, str(self.path), fingerprint, *first.size, count)
            self.capacity = min(self.capacity, CACHE_BYTES // (4 * math.prod(first.size)))
            self.cache[1] = first
            self.pool = ThreadPoolExecutor(max_workers=1)
        except BaseException:
            if self.capture is not None:
                self.capture.release()
            raise

    def _read(self, frame):
        if self.capture is None:
            try:
                with Image.open(self.files[frame - 1]) as image:
                    check_size(*image.size)
                    return image.convert("RGB")
            except Image.DecompressionBombError as error:
                raise ValueError(f"Quadro {frame} grande demais para abrir.") from error
        if self.capture.get(cv2.CAP_PROP_POS_FRAMES) != frame - 1 and not self.capture.set(
            cv2.CAP_PROP_POS_FRAMES, frame - 1
        ):
            raise ValueError(f"Não foi possível buscar o quadro {frame}.")
        ok, image = self.capture.read()
        if not ok:
            raise ValueError(f"Não foi possível ler o quadro {frame}.")
        # The size the backend declares may be missing or wrong.
        check_size(image.shape[1], image.shape[0])
        return Image.fromarray(cv2.cvtColor(image, cv2.COLOR_BGR2RGB))

    def get(self, frame):
        integer(frame, 1, self.source.frame_count)
        with self.lock:
            if frame not in self.cache:
                image = self._read(frame)
                if image.size != (self.source.width, self.source.height):
                    raise ValueError(f"O quadro {frame} tem dimensões diferentes do primeiro.")
                self.cache[frame] = image
                if len(self.cache) > self.capacity:
                    self.cache.popitem(last=False)
            self.cache.move_to_end(frame)
            return self.cache[frame]

    def prefetch(self, frame, direction=1):
        following = frame + direction
        if self.pending is not None:
            self.pending.cancel()
        if 1 <= following <= self.source.frame_count and self.capacity > 1:
            self.pending = self.pool.submit(self.get, following)
            self.pending.add_done_callback(self.report_prefetch_error)

    @staticmethod
    def report_prefetch_error(future):
        if not future.cancelled() and (error := future.exception()) is not None:
            logging.getLogger(__name__).warning("Frame read-ahead failed: %s", error)

    def close(self):
        self.pool.shutdown(wait=True, cancel_futures=True)
        if self.capture is not None:
            self.capture.release()
