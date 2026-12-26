"""Video and image-folder readers with bounded background read-ahead."""

import hashlib
import logging
import math
import re
import zlib
from collections import OrderedDict
from concurrent.futures import CancelledError, ThreadPoolExecutor
from pathlib import Path
from threading import Event, Lock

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


def image_checksum(image):
    """CRC-32 of every byte: it tells frames apart at half the cost of SHA-256."""
    return zlib.crc32(image)


class SequentialVideo:
    """Frame N of a video is the N-th one read from the start, which is how the pipeline counts.

    `CAP_PROP_POS_FRAMES` estimates the position from the average rate, so in a variable-rate video
    it lands on another frame and still reports the requested one. Here one decoder only reads
    forward, never seeks, and records the timestamp and a checksum of every image. A second decoder
    goes back to frames already read: the timestamp is only a hint of where a seek landed, and an
    image is returned only if its checksum is the recorded one. Otherwise the second decoder reads
    from the start.
    """

    # Forward, decoding up to this many frames costs no more than a seek.
    NEAR = 32
    # Frames to aim before the target, one per attempt.
    MARGINS = (8, 32, 128)

    def __init__(self, path):
        self.path = Path(path)
        self.stamp = self.read_stamp()
        self.fingerprint = None
        self.changed = False
        self.cancelled = Event()
        self.forward = cv2.VideoCapture(str(path))
        self.ended = False
        # By 0-based index, for every frame read by `forward`.
        self.times = []
        self.checksums = []
        # The last checksum, while it is computed.
        self.pending = None
        self.index = {}
        self.hasher = ThreadPoolExecutor(max_workers=1)
        # The second decoder and the index of the next frame it decodes.
        self.back = None
        self.position = 0
        # Without it seeks are not tried: other backends may derive the time from the position they
        # estimate, and repeated times are poor hints.
        self.seekable = self.forward.isOpened() and self.forward.getBackendName() == "FFMPEG"

    def isOpened(self):
        return self.forward.isOpened()

    def get(self, prop):
        return self.forward.get(prop)

    def cancel(self):
        """Interrupt a read in progress in another thread."""
        self.cancelled.set()

    def release(self):
        self.hasher.shutdown(wait=True)
        self.forward.release()
        if self.back is not None:
            self.back.release()

    def read_stamp(self):
        stat = self.path.stat()
        # On Windows st_ctime is the creation time, so there a rewrite with the same size and a
        # restored modification time goes unnoticed until the file is opened again.
        return stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns

    def identify(self):
        """The SHA-256 of the file, which must stay the same from now on."""
        self.fingerprint = digest(self.path)
        if self.read_stamp() != self.stamp:
            self.refuse()
        return self.fingerprint

    def refuse(self):
        # What was recorded may already mix both contents, so the refusal is final.
        self.changed = True
        raise ValueError("O arquivo do vídeo mudou depois de aberto. Abra o vídeo de novo.")

    def check_unchanged(self, *, force=False):
        stamp = self.read_stamp()
        if self.changed or (
            (force or stamp != self.stamp) and digest(self.path) != self.fingerprint
        ):
            self.refuse()
        self.stamp = stamp

    def check_cancelled(self):
        if self.cancelled.is_set():
            raise CancelledError

    def read(self, frame):
        """The image of `frame`, from 1, or None if the video ends before it."""
        target = frame - 1
        image = self.advance(target) if target >= len(self.times) else self.revisit(target)
        # After decoding, so that a change during the read is also refused.
        self.check_unchanged()
        return image

    def advance(self, target):
        """Read on to a frame not read yet. Like the pipeline, stop at the first failure."""
        image = None
        while len(self.times) <= target:
            self.check_cancelled()
            ok, image = (False, None) if self.ended else self.forward.read()
            if not ok:
                self.ended = True
                return None
            time = self.forward.get(cv2.CAP_PROP_POS_MSEC)
            if self.times and time <= self.times[-1]:
                self.seekable = False
            self.index.setdefault(time, len(self.times))
            self.times.append(time)
            # Computed while the next frame is decoded, one at a time to hold a single image.
            self.settle()
            self.pending = self.hasher.submit(image_checksum, image)
        return image

    def settle(self):
        """Record the checksum in progress, if any."""
        if self.pending is not None:
            self.checksums.append(self.pending.result())
            self.pending = None

    def reopen(self):
        if self.back is not None:
            self.back.release()
        self.back = cv2.VideoCapture(str(self.path))
        self.position = 0
        self.check_unchanged(force=True)

    def decode(self, target):
        """Decode on to `target`; None if the image is not the one recorded for it."""
        while self.position <= target:
            self.check_cancelled()
            if not self.back.grab():
                return None
            self.position += 1
        ok, image = self.back.retrieve()
        return image if ok and image_checksum(image) == self.checksums[target] else None

    def seek(self, target):
        for margin in self.MARGINS:
            aim = max(0, target - margin)
            if self.back.set(cv2.CAP_PROP_POS_FRAMES, aim) and self.back.grab():
                landed = self.index.get(self.back.get(cv2.CAP_PROP_POS_MSEC))
                if landed is not None and landed <= target:
                    self.position = landed + 1
                    image = self.decode(target)
                    if image is not None:
                        return image
            if aim == 0:
                break
        return None

    def revisit(self, target):
        """Read again a frame that `forward` has passed."""
        self.settle()
        if self.back is None:
            self.reopen()
        image = None
        if 0 <= target - self.position <= self.NEAR:
            image = self.decode(target)
        if image is None and self.seekable:
            image = self.seek(target)
        if image is None:
            self.reopen()
            image = self.decode(target)
        if image is None:
            self.position = len(self.times)
            raise ValueError(f"O quadro {target + 1} foi decodificado diferente da primeira vez.")
        return image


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
                self.capture = SequentialVideo(self.path)
                if not self.capture.isOpened():
                    raise ValueError("Não foi possível abrir o vídeo.")
                check_size(
                    int(self.capture.get(cv2.CAP_PROP_FRAME_WIDTH)),
                    int(self.capture.get(cv2.CAP_PROP_FRAME_HEIGHT)),
                )
                count = int(self.capture.get(cv2.CAP_PROP_FRAME_COUNT))
                fps = self.capture.get(cv2.CAP_PROP_FPS)
                self.fps = fps if math.isfinite(fps) and fps > 0 else None
                fingerprint = self.capture.identify()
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
        image = self.capture.read(frame)
        if image is None:
            raise ValueError(
                f"Não foi possível ler o quadro {frame}: "
                f"a leitura em sequência termina em {len(self.capture.times)} quadros."
            )
        # The size the backend declares may be missing or wrong.
        check_size(image.shape[1], image.shape[0])
        return Image.fromarray(cv2.cvtColor(image, cv2.COLOR_BGR2RGB))

    def get(self, frame):
        integer(frame, 1, self.source.frame_count)
        with self.lock:
            if frame not in self.cache:
                try:
                    image = self._read(frame)
                except ValueError:
                    # A video that changed is refused as a whole, not only where it is read again.
                    if self.capture is not None and self.capture.changed:
                        self.cache.clear()
                    raise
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
        if future.cancelled() or isinstance(error := future.exception(), CancelledError):
            return
        if error is not None:
            logging.getLogger(__name__).warning("Frame read-ahead failed: %s", error)

    def close(self):
        if self.capture is not None:
            self.capture.cancel()
        self.pool.shutdown(wait=True, cancel_futures=True)
        if self.capture is not None:
            self.capture.release()
