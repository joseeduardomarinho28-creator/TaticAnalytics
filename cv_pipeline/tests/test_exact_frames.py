"""Frame N is the N-th of the sequential read, even when the backend seeks to another one."""

import random
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from src.annotation_tool.frames import Frames
from video_io import read_frames_at

COUNT = 400


class VariableRateBackend:
    """Like FFmpeg on a variable-rate video: a seek lands some frames off and hides it."""

    def __init__(self, *, count=COUNT, declared=COUNT, times=None, name="FFMPEG", offset=None):
        self.count, self.declared, self.name = count, declared, name
        if times is None:
            # Steps of 33 ms with a 50 ms one now and then, as in the screen recordings.
            times = np.cumsum([0, *(50 if i % 17 == 0 else 33 for i in range(1, count))])
        self.times = [float(time) for time in times]
        self.offset = offset or (lambda index: (index * 7) % 11 - 4)
        self.next = 0
        self.claimed = 0
        self.grabs = self.seeks = 0

    def isOpened(self):
        return True

    def getBackendName(self):
        return self.name

    def get(self, prop):
        return {
            cv2.CAP_PROP_FRAME_WIDTH: 8,
            cv2.CAP_PROP_FRAME_HEIGHT: 8,
            cv2.CAP_PROP_FPS: 29.075,
            cv2.CAP_PROP_FRAME_COUNT: self.declared,
            cv2.CAP_PROP_POS_FRAMES: self.claimed,
            cv2.CAP_PROP_POS_MSEC: self.times[self.next - 1] if self.next else 0.0,
        }[prop]

    def set(self, prop, value):
        assert prop == cv2.CAP_PROP_POS_FRAMES
        self.seeks += 1
        self.claimed = int(value)
        self.next = min(max(0, self.claimed + self.offset(self.claimed)), self.count - 1)
        return True

    def grab(self):
        if self.next >= self.count:
            return False
        self.next += 1
        self.claimed += 1
        self.grabs += 1
        return True

    def retrieve(self):
        # The pixel value identifies the frame: 1-based number in two channels.
        image = np.zeros((8, 8, 3), np.uint8)
        image[:] = (0, self.next // 256, self.next % 256)
        return True, image

    def read(self):
        return self.retrieve() if self.grab() else (False, None)

    def release(self):
        pass


def shown(image):
    red, green, _ = image.getpixel((0, 0))
    return green * 256 + red


class ExactFrameTest(unittest.TestCase):
    def open(self, *, capacity=1, **options):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        clip = Path(tmp.name, "clip.mp4")
        clip.write_bytes(b"simulated")
        self.backends = []

        def capture(_path):
            self.backends.append(VariableRateBackend(**options))
            return self.backends[-1]

        patcher = patch("src.annotation_tool.frames.cv2.VideoCapture", side_effect=capture)
        patcher.start()
        self.addCleanup(patcher.stop)
        frames = Frames(clip, capacity=capacity)
        self.addCleanup(frames.close)
        return frames

    def assert_exact(self, frames, numbers):
        numbers = list(numbers)
        self.assertEqual([shown(frames.get(number)) for number in numbers], numbers)

    def test_forward_backward_and_jumps(self):
        orders = {
            "forward": range(1, COUNT + 1),
            "backward": range(COUNT, 0, -1),
            "resume": [137, 138, 136],
            "jumps": [300, 5, 399, 200, 201, 199, 1, 400, 2],
            "random": random.Random(245).choices(range(1, COUNT + 1), k=300),
        }
        for name, order in orders.items():
            with self.subTest(name):
                self.assert_exact(self.open(), order)

    def test_read_ahead_in_both_directions(self):
        frames = self.open(capacity=40)
        for number, direction in ((250, 1), (100, -1), (300, 1), (299, -1)):
            frames.get(number)
            frames.prefetch(number, direction)
            frames.pending.result(timeout=5)
            self.assertEqual(shown(frames.cache[number + direction]), number + direction)

    def test_seek_that_always_lands_late_or_far(self):
        for offset in (60, 1000, -60, -1000):
            with self.subTest(offset=offset):
                frames = self.open(offset=lambda _, by=offset: by)
                self.assert_exact(frames, [390, 200, 199, 380, 3])

    def test_without_usable_timestamps_reads_from_the_start(self):
        for options in (
            {"times": [0] * COUNT},
            {"times": [index // 2 for index in range(COUNT)]},
            # Another backend may derive the time from the position it only claims to be at.
            {"name": "MSMF"},
        ):
            with self.subTest(options.get("name", options)):
                frames = self.open(**options)
                self.assert_exact(frames, [390, 200, 199, 380, 3])
                self.assertEqual(sum(backend.seeks for backend in self.backends), 0)

    def test_stepping_back_does_not_decode_from_the_start(self):
        frames = self.open()
        frames.get(COUNT)
        before = sum(backend.grabs for backend in self.backends)
        frames.get(COUNT - 50)
        self.assertLess(sum(backend.grabs for backend in self.backends) - before, 40)

    def test_container_that_declares_too_many_frames(self):
        frames = self.open(count=390)
        with self.assertRaisesRegex(ValueError, "quadro 395.*390 quadros"):
            frames.get(395)
        self.assert_exact(frames, [390, 389, 5])


class ReadFramesAtTest(unittest.TestCase):
    def test_reads_the_requested_indices_in_sequence(self):
        found = [
            (index, int(image[0, 0, 1]) * 256 + int(image[0, 0, 2]) - 1)
            for index, image in read_frames_at(VariableRateBackend(), [0, 7, 8, 300, 399])
        ]
        self.assertEqual(found, [(index, index) for index in (0, 7, 8, 300, 399)])

    def test_fails_on_a_missing_frame(self):
        with self.assertRaisesRegex(ValueError, "frame 395"):
            list(read_frames_at(VariableRateBackend(count=390), [3, 395]))

    def test_refuses_indices_out_of_order(self):
        for indices in ([5, 3], [5, 5], [-1]):
            with self.subTest(indices), self.assertRaises(ValueError):
                list(read_frames_at(VariableRateBackend(), indices))


if __name__ == "__main__":
    unittest.main()
