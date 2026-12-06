from __future__ import annotations

import sys
import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from main import VideoInspectionError
from video_io import FrameCountMismatchError, FrameMask, PixelRect, iter_frames, open_frames


class IterFramesTest(unittest.TestCase):
    WIDTH = 160
    HEIGHT = 120
    FRAME_COUNT = 6

    @staticmethod
    def color(index):
        return (20 + 25 * index, 70, 220 - 12 * index)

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
            frame = np.empty((self.HEIGHT, self.WIDTH, 3), dtype=np.uint8)
            frame[:] = self.color(index)
            writer.write(frame)
        writer.release()

    def test_yields_one_based_indices_and_bgr_frames(self):
        frames = list(iter_frames(self.video_path))
        self.assertEqual(list(range(1, self.FRAME_COUNT + 1)), [index for index, _ in frames])
        for index, frame in frames:
            self.assertEqual((self.HEIGHT, self.WIDTH, 3), frame.shape)
            self.assertEqual(frame.dtype, np.uint8)
            np.testing.assert_allclose(frame[60, 80], self.color(index - 1), atol=4)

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


class FrameCaptureTest(unittest.TestCase):
    def test_scope_releases_capture_even_when_iterator_is_retained(self):
        for consumer_failed in (False, True):
            with (
                self.subTest(consumer_failed=consumer_failed),
                mock.patch("video_io.inspect_video") as inspect,
                mock.patch("video_io.cv2.VideoCapture") as open_capture,
            ):
                inspect.return_value.reported_frame_count = 5
                capture = open_capture.return_value
                capture.read.return_value = (True, np.zeros((1, 1, 3), dtype=np.uint8))

                retained = []
                outcome = (
                    self.assertRaisesRegex(RuntimeError, "consumer failed")
                    if consumer_failed
                    else nullcontext()
                )
                with outcome, open_frames("fixture.avi") as frames:
                    retained.append(frames)
                    for _ in frames:
                        if consumer_failed:
                            raise RuntimeError("consumer failed")
                        break
                    capture.release.assert_not_called()

                capture.release.assert_called_once_with()
                self.assertEqual(list(retained[0]), [])


class FrameMaskTest(unittest.TestCase):
    def test_rejects_coordinates_that_are_not_integers(self):
        for right in (2.5, 3.0, True, np.bool_(True)):
            with self.subTest(right=right), self.assertRaisesRegex(ValueError, "integers"):
                PixelRect(0, 0, right, 3)
        self.assertEqual(PixelRect(0, 0, np.int64(3), 3).right, 3)

    def test_snapshots_ignored_rectangles(self):
        ignored = [PixelRect(0, 0, 1, 1)]
        mask = FrameMask(ignored=ignored)
        ignored.clear()
        self.assertEqual(len(mask.ignored), 1)
        self.assertFalse(mask.is_usable(0, 0))

    def test_rejects_negative_and_nonfinite_points_without_roi(self):
        for point in ((-1, 0), (0, -1), (float("nan"), 0), (0, float("inf"))):
            with self.subTest(point=point):
                self.assertFalse(FrameMask().is_usable(*point))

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
