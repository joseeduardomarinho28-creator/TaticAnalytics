from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from main import VideoInspectionError
from video_io import FrameCountMismatchError, FrameMask, PixelRect, iter_frames


class IterFramesTest(unittest.TestCase):
    WIDTH = 160
    HEIGHT = 120
    FRAME_COUNT = 6

    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.video_path = Path(self.temporary_directory.name) / "synthetic.avi"
        writer = cv2.VideoWriter(
            str(self.video_path),
            cv2.VideoWriter_fourcc(*"MJPG"),
            10.0,
            (self.WIDTH, self.HEIGHT),
        )
        if not writer.isOpened():
            self.skipTest("OpenCV build does not provide the MJPG test codec")
        for index in range(self.FRAME_COUNT):
            writer.write(np.full((self.HEIGHT, self.WIDTH, 3), 30 * index + 20, dtype=np.uint8))
        writer.release()

    def test_yields_one_based_indices_and_bgr_frames(self):
        frames = list(iter_frames(self.video_path))
        self.assertEqual(list(range(1, self.FRAME_COUNT + 1)), [index for index, _ in frames])
        self.assertEqual((self.HEIGHT, self.WIDTH, 3), frames[0][1].shape)

    def test_fails_when_decoded_count_differs_from_metadata(self):
        metadata = mock.Mock(path=self.video_path, reported_frame_count=9)
        with (
            mock.patch("video_io.inspect_video", return_value=metadata),
            self.assertRaisesRegex(FrameCountMismatchError, "Decoded 6 frames .* reports 9"),
        ):
            list(iter_frames(self.video_path))

    def test_missing_video_raises_inspection_error(self):
        with self.assertRaises(VideoInspectionError):
            list(iter_frames(Path(self.temporary_directory.name) / "absent.mp4"))


class FrameMaskTest(unittest.TestCase):
    def test_rejects_degenerate_rectangle(self):
        with self.assertRaisesRegex(ValueError, "Invalid rectangle"):
            PixelRect(10, 10, 10, 20)

    def test_rejects_rectangle_outside_frame(self):
        mask = FrameMask(roi=PixelRect(0, 0, 200, 100))
        with self.assertRaisesRegex(ValueError, "exceeds the 160x120 frame"):
            mask.validate(160, 120)

    def test_usable_points_respect_roi_and_ignored_rectangles(self):
        mask = FrameMask.from_rects(PixelRect(10, 10, 100, 100), [PixelRect(50, 50, 60, 60)])
        self.assertTrue(mask.is_usable(20, 20))
        self.assertFalse(mask.is_usable(5, 20))
        self.assertFalse(mask.is_usable(55, 55))
        self.assertTrue(FrameMask().is_usable(0, 0))

    def test_apply_zeroes_excluded_pixels_without_touching_the_input(self):
        frame = np.full((20, 20, 3), 200, dtype=np.uint8)
        mask = FrameMask(roi=PixelRect(5, 5, 20, 20), ignored=(PixelRect(10, 10, 12, 12),))
        masked = mask.apply(frame)
        self.assertEqual(0, int(masked[0, 0, 0]))
        self.assertEqual(0, int(masked[10, 10, 0]))
        self.assertEqual(200, int(masked[15, 15, 0]))
        self.assertEqual(200, int(frame[0, 0, 0]))


if __name__ == "__main__":
    unittest.main()
