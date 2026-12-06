from __future__ import annotations

import hashlib
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))

import benchmark_detector
import fetch_models
import verify_clip
from _inputs import check_file, load_manifest, sha256_file

PAYLOAD = b"fake weights" * 1000
PAYLOAD_SHA = hashlib.sha256(PAYLOAD).hexdigest()


def spec(sha=PAYLOAD_SHA):
    return {"filename": "w.pt", "url": "http://example.invalid/w.pt", "sha256": sha}


def writer(data):
    calls = []

    def download(url, destination):
        calls.append(url)
        destination.write_bytes(data)

    download.calls = calls
    return download


class ManifestTest(unittest.TestCase):
    def test_manifest_has_canonical_entries(self):
        manifest = load_manifest()
        self.assertEqual(len(manifest["clips"]["teste_partida"]["sha256"]), 64)
        self.assertEqual(len(manifest["weights"]["yolo26n"]["sha256"]), 64)


class HashTest(unittest.TestCase):
    def test_sha256_in_blocks_matches_hashlib(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "f"
            path.write_bytes(PAYLOAD)
            self.assertEqual(sha256_file(path, chunk_bytes=7), PAYLOAD_SHA)
            self.assertIsNone(check_file(path, PAYLOAD_SHA, len(PAYLOAD)))
            self.assertIn("size mismatch", check_file(path, PAYLOAD_SHA, 1))
            self.assertIn("SHA-256 mismatch", check_file(path, "0" * 64))
            self.assertIn("not found", check_file(path.with_name("x"), PAYLOAD_SHA))


class ModelsDirTest(unittest.TestCase):
    def test_argument_beats_environment_beats_default(self):
        env = {fetch_models.ENV_VAR: "/from/env"}
        self.assertEqual(fetch_models.resolve_models_dir("/arg", env), Path("/arg"))
        self.assertEqual(fetch_models.resolve_models_dir(None, env), Path("/from/env"))
        self.assertEqual(
            fetch_models.resolve_models_dir(None, {}), Path.home() / ".taticanalytics" / "models"
        )


class FetchModelTest(unittest.TestCase):
    def test_downloads_then_skips_when_present(self):
        with tempfile.TemporaryDirectory() as directory:
            first = writer(PAYLOAD)
            path, status = fetch_models.fetch_model(spec(), Path(directory), downloader=first)
            self.assertEqual((status, path.read_bytes()), ("downloaded", PAYLOAD))
            second = writer(PAYLOAD)
            _, status = fetch_models.fetch_model(spec(), Path(directory), downloader=second)
            self.assertEqual((status, second.calls), ("present", []))
            self.assertEqual([p.name for p in Path(directory).iterdir()], ["w.pt"])

    def test_hash_mismatch_fails_and_leaves_nothing(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                fetch_models.fetch_model(
                    spec("0" * 64), Path(directory), downloader=writer(PAYLOAD)
                )
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_bad_existing_file_is_kept_when_new_download_is_also_bad(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "w.pt"
            target.write_bytes(b"old")
            with self.assertRaises(ValueError):
                fetch_models.fetch_model(spec(), Path(directory), downloader=writer(b"bad"))
            self.assertEqual(target.read_bytes(), b"old")
            self.assertEqual([p.name for p in Path(directory).iterdir()], ["w.pt"])

    def test_corrupt_existing_file_is_replaced_by_good_download(self):
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / "w.pt").write_bytes(b"corrupt")
            path, status = fetch_models.fetch_model(
                spec(), Path(directory), downloader=writer(PAYLOAD)
            )
            self.assertEqual((status, path.read_bytes()), ("downloaded", PAYLOAD))

    def test_verify_only_never_downloads(self):
        with tempfile.TemporaryDirectory() as directory:
            downloader = writer(PAYLOAD)
            with self.assertRaisesRegex(ValueError, "not found"):
                fetch_models.fetch_model(
                    spec(), Path(directory), verify_only=True, downloader=downloader
                )
            (Path(directory) / "w.pt").write_bytes(b"corrupt")
            with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                fetch_models.fetch_model(
                    spec(), Path(directory), verify_only=True, downloader=downloader
                )
            self.assertEqual(downloader.calls, [])


class VerifyClipTest(unittest.TestCase):
    def test_cli_reports_missing_and_mismatched_clip(self):
        with tempfile.TemporaryDirectory() as directory:
            clip = Path(directory) / "teste_partida.mp4"
            self.assertEqual(verify_clip.main(["--path", str(clip)]), 1)
            clip.write_bytes(b"not the clip")
            self.assertEqual(verify_clip.main(["--path", str(clip)]), 1)


class BenchmarkHelpersTest(unittest.TestCase):
    def test_spaced_indices_cover_start_and_end(self):
        indices = benchmark_detector.spaced_indices(1248, 50)
        self.assertEqual((len(indices), indices[0], indices[-1]), (50, 0, 1247))
        self.assertEqual(benchmark_detector.spaced_indices(3, 10), [0, 1, 2])

    def test_percentile_and_summary(self):
        self.assertAlmostEqual(benchmark_detector.percentile([1, 2, 3, 4, 5], 0.5), 3)
        self.assertAlmostEqual(benchmark_detector.percentile([0, 10], 0.95), 9.5)
        self.assertEqual(benchmark_detector.summarize([1.0, 3.0])["median_ms"], 2.0)


if __name__ == "__main__":
    unittest.main()
