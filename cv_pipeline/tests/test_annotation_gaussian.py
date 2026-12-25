import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.annotation_tool.gaussian import MAX_SPOTS, overlay

GREY = (100, 100, 100)


class OverlayTests(unittest.TestCase):
    """The label is 640 x 360 and sigma is in label pixels, as in TracknetAnnotV2."""

    def render(self, points, sigma=4.0, view=(0, 0, 1, 1), origin=(0, 0)):
        image = Image.new("RGB", (100, 80), GREY)
        return overlay(image, origin, view, points, sigma, (640, 360))

    def red(self, image, x, y):
        return image.getpixel((x, y))[0]

    def test_half_blend_of_the_jet_colour_over_the_whole_image(self):
        result = self.render(((50, 40),))
        self.assertEqual(result.size, (100, 80))
        peak = result.getpixel((50, 40))
        self.assertGreater(peak[0], peak[2])  # red at the point
        far = result.getpixel((0, 0))
        self.assertEqual(far[:2], (50, 50))  # half grey
        self.assertEqual(far[2], 114)  # half grey, half JET zero (128 blue)

    def test_sigma_widens_the_spot(self):
        narrow, wide = self.render(((50, 40),), 2.0), self.render(((50, 40),), 10.0)
        self.assertGreater(self.red(wide, 60, 40), self.red(narrow, 60, 40))

    def test_every_point_gets_a_spot(self):
        result = self.render(((20, 20), (80, 60)))
        self.assertEqual(self.red(result, 20, 20), self.red(result, 80, 60))
        self.assertGreater(self.red(result, 80, 60), self.red(result, 50, 40))

    def test_the_cost_is_capped_whatever_the_number_of_points(self):
        points = tuple((i % 100, i % 80) for i in range(0, 5000, 7))
        with patch("src.annotation_tool.gaussian.np.outer", wraps=np.outer) as outer:
            result = self.render(points)
        self.assertEqual(outer.call_count, MAX_SPOTS)
        self.assertEqual(result.tobytes(), self.render(points[:MAX_SPOTS]).tobytes())

    def test_follows_zoom_and_pan(self):
        # Screen = left + (image + 0.5) * scale, minus where the visible crop starts.
        result = self.render(((100, 90),), view=(-700, -680, 8, 8), origin=(30, 20))
        x, y = -700 + 100.5 * 8 - 30, -680 + 90.5 * 8 - 20
        # The peak of the label is JET dark red, blended with the grey.
        red, green, blue = result.getpixel((int(x), int(y)))
        self.assertEqual((green, blue), (50, 50))
        self.assertGreater(red, 110)

    def test_sigma_scales_with_the_source_size(self):
        image = Image.new("RGB", (100, 80), GREY)
        small = overlay(image, (0, 0), (0, 0, 1, 1), ((50, 40),), 4.0, (640, 360))
        large = overlay(image, (0, 0), (0, 0, 1, 1), ((50, 40),), 4.0, (1920, 1080))
        self.assertGreater(self.red(large, 60, 40), self.red(small, 60, 40))


if __name__ == "__main__":
    unittest.main()
