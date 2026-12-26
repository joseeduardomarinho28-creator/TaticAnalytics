"""On-screen preview of the Gaussian ball label, as in the author's TracknetAnnotV2.

Display only. The label is 640 x 360 and sigma is in label pixels; the preview blends its
JET colour map half and half with the frame.
"""

import cv2
import numpy as np
from PIL import Image

LABEL_WIDTH, LABEL_HEIGHT = 640, 360
# A session can hold any number of points and this runs on the interface thread.
MAX_SPOTS = 8


def overlay(image, origin, view, points, sigma, size):
    """`image` is the visible RGB crop, drawn on the canvas at `origin`.

    `view` is (left, top, scale x, scale y) from source to canvas pixels, `points` are source
    pixels and `size` is the source (width, height). Only the visible pixels are computed, and
    only the first MAX_SPOTS points get a spot.
    """
    left, top, sx, sy = view
    width, height = size
    columns = (origin[0] + np.arange(image.width) + 0.5 - left) / sx
    rows = (origin[1] + np.arange(image.height) + 0.5 - top) / sy
    heat = np.zeros((image.height, image.width))
    for x, y in points[:MAX_SPOTS]:
        dx = (columns - x - 0.5) * LABEL_WIDTH / width
        dy = (rows - y - 0.5) * LABEL_HEIGHT / height
        spot = np.outer(np.exp(-(dy**2) / (2 * sigma**2)), np.exp(-(dx**2) / (2 * sigma**2)))
        np.maximum(heat, spot, out=heat)
    colour = cv2.applyColorMap((heat * 255).astype(np.uint8), cv2.COLORMAP_JET)
    colour = cv2.cvtColor(colour, cv2.COLOR_BGR2RGB)
    return Image.fromarray(cv2.addWeighted(np.asarray(image.convert("RGB")), 0.5, colour, 0.5, 0))
