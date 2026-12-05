import hashlib
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))
from compare_models import combine, sample_indices, serialize, sha256


class Scalar:
    def __init__(self, value):
        self.value = value

    def item(self):
        return self.value


class ComparisonTest(unittest.TestCase):
    def test_sha256_known_digests_without_file_digest(self):
        cases = [
            (b"", "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"),
            (b"abc", "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"),
        ]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "sample.bin"
            with mock.patch.object(
                hashlib,
                "file_digest",
                side_effect=AssertionError("Python 3.11 API must not be used"),
                create=True,
            ):
                for payload, expected in cases:
                    with self.subTest(size=len(payload)):
                        path.write_bytes(payload)
                        self.assertEqual(expected, sha256(path))

    def test_sha256_multiple_blocks_and_missing_file(self):
        payload = bytes(range(256)) * 8193
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "large.bin"
            path.write_bytes(payload)
            self.assertEqual(hashlib.sha256(payload).hexdigest(), sha256(path))
            with self.assertRaises(FileNotFoundError):
                sha256(Path(folder) / "missing.bin")

    def test_fixed_sample_includes_endpoints(self):
        self.assertEqual([0, 80, 160, 239, 319, 399, 479, 558, 638, 718], sample_indices(719))
        with self.assertRaises(ValueError):
            sample_indices(9)

    def test_mapping_retains_classes_and_pixel_coordinates(self):
        names = {0: "ball", 1: "goalkeeper", 2: "player", 3: "referee", 4: "person"}
        boxes = [
            SimpleNamespace(cls=Scalar(i), conf=Scalar(0.8), xyxy=np.array([[10, 20, 30, 40]]))
            for i in names
        ]
        items = serialize(SimpleNamespace(names=names, boxes=boxes), "test")
        self.assertEqual(["ball", "player", "player", "referee", None], [i["type"] for i in items])
        self.assertEqual("goalkeeper", items[1]["class_name"])
        self.assertEqual([20, 40], items[1]["foot_point_px"])
        self.assertIsNone(items[0]["foot_point_px"])
        self.assertEqual([10, 20, 30, 40], items[0]["xyxy_px"])
        self.assertEqual([], serialize(SimpleNamespace(boxes=[], names=names), "test"))

    def test_combination_replaces_ball_without_merging_people(self):
        player = {"type": "player", "source": "football"}
        old = {"type": "ball", "source": "football"}
        new = {"type": "ball", "source": "dedicated_ball"}
        self.assertEqual([player, new], combine([player, old], [new]))
        self.assertEqual([player], combine([player, old], []))


if __name__ == "__main__":
    unittest.main()
