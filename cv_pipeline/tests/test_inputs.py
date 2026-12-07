from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))

import _inputs
import benchmark_detector
import fetch_models
import verify_clip
from _inputs import check_file, load_manifest, sha256_file

PAYLOAD = b"fake weights" * 1000
PAYLOAD_SHA = hashlib.sha256(PAYLOAD).hexdigest()


PAYLOAD_SIZE = len(PAYLOAD)


def spec(sha=PAYLOAD_SHA, size=PAYLOAD_SIZE):
    return {
        "filename": "w.pt",
        "url": "https://example.invalid/w.pt",
        "sha256": sha,
        "size_bytes": size,
    }


def writer(data):
    calls = []

    def download(url, destination, max_bytes):
        calls.append((url, max_bytes))
        destination.write_bytes(data)

    download.calls = calls
    return download


class ManifestTest(unittest.TestCase):
    def test_manifest_has_canonical_entries(self):
        manifest = load_manifest()
        self.assertEqual(len(manifest["clips"]["teste_partida"]["sha256"]), 64)
        self.assertEqual(len(manifest["weights"]["yolo26n"]["sha256"]), 64)
        self.assertGreater(manifest["weights"]["yolo26n"]["size_bytes"], 0)

    def test_markdown_repeats_the_manifest_values(self):
        text = (Path(__file__).parents[1] / "docs" / "inputs.md").read_text(encoding="utf-8")
        manifest = load_manifest()
        clip = manifest["clips"]["teste_partida"]
        weight = manifest["weights"]["yolo26n"]
        for value in (clip["sha256"], weight["sha256"], weight["url"]):
            self.assertIn(value, text)
        self.assertIn(f"{clip['size_bytes']:,}".replace(",", "."), text)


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

    def test_unreadable_file_is_a_problem_not_a_traceback(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "f"
            path.write_bytes(PAYLOAD)
            with mock.patch.object(_inputs, "sha256_file", side_effect=PermissionError("locked")):
                self.assertIn("cannot read", check_file(path, PAYLOAD_SHA, len(PAYLOAD)))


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
            with self.assertRaisesRegex(ValueError, "mismatch"):
                fetch_models.fetch_model(
                    spec(), Path(directory), verify_only=True, downloader=downloader
                )
            self.assertEqual(downloader.calls, [])

    def test_download_gets_a_byte_limit_from_the_expected_size(self):
        with tempfile.TemporaryDirectory() as directory:
            downloader = writer(PAYLOAD)
            fetch_models.fetch_model(spec(), Path(directory), downloader=downloader)
            limit = downloader.calls[0][1]
            self.assertGreater(limit, len(PAYLOAD))
            self.assertLessEqual(limit, len(PAYLOAD) * 1.25)

    def test_oversized_or_wrong_size_download_is_rejected_and_cleaned(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "size"):
                fetch_models.fetch_model(
                    spec(), Path(directory), downloader=writer(PAYLOAD + b"extra")
                )
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_temporary_file_is_removed_when_interrupted(self):
        def interrupted(url, destination, max_bytes):
            destination.write_bytes(b"partial")
            raise KeyboardInterrupt

        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(KeyboardInterrupt):
                fetch_models.fetch_model(spec(), Path(directory), downloader=interrupted)
            self.assertEqual(list(Path(directory).iterdir()), [])


class FakeResponse:
    def __init__(self, chunks, length=None):
        self._chunks = list(chunks)
        self.headers = {} if length is None else {"Content-Length": str(length)}

    def read(self, _size=-1):
        return self._chunks.pop(0) if self._chunks else b""

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeOpener:
    def __init__(self, response):
        self.response = response
        self.timeouts = []

    def open(self, request, timeout=None):
        self.timeouts.append(timeout)
        return self.response


class UrllibDownloadTest(unittest.TestCase):
    def download(self, response, url="https://example.invalid/w.pt", max_bytes=100, **kwargs):
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / "x.part"
            opener = FakeOpener(response)
            fetch_models.urllib_download(url, destination, max_bytes, opener=opener, **kwargs)
            return destination.read_bytes(), opener

    def test_streams_a_normal_download(self):
        data, opener = self.download(FakeResponse([b"abc", b"def"], length=6))
        self.assertEqual(data, b"abcdef")
        self.assertTrue(all(timeout for timeout in opener.timeouts))

    def test_refuses_non_https_url(self):
        with self.assertRaisesRegex(ValueError, "HTTPS"):
            self.download(FakeResponse([b"x"]), url="http://example.invalid/w.pt")

    def test_stops_when_the_body_exceeds_the_limit(self):
        with self.assertRaisesRegex(ValueError, "limit"):
            self.download(FakeResponse([b"x" * 60, b"x" * 60, b"x" * 60]))

    def test_rejects_declared_length_above_the_limit_before_reading(self):
        response = FakeResponse([b"x"], length=10_000)
        with self.assertRaisesRegex(ValueError, "limit"):
            self.download(response)
        self.assertEqual(response._chunks, [b"x"])

    def test_stops_when_total_time_is_exceeded(self):
        ticks = iter([0.0, 1.0, 2.0, 3.0, 4.0, 5.0])
        with self.assertRaisesRegex(ValueError, "time"):
            self.download(
                FakeResponse([b"a", b"b", b"c", b"d"]),
                total_timeout=2.5,
                clock=lambda: next(ticks),
            )

    def test_redirects_must_stay_on_https(self):
        handler = fetch_models.HttpsOnlyRedirectHandler()
        request = urllib.request.Request("https://example.invalid/w.pt")
        headers = {}
        for bad in ("http://example.invalid/w.pt", "ftp://example.invalid/w.pt"):
            with self.assertRaises(urllib.error.URLError):
                handler.redirect_request(request, None, 302, "Found", headers, bad)
        redirected = handler.redirect_request(
            request, None, 302, "Found", headers, "https://cdn.invalid/w.pt"
        )
        self.assertEqual(redirected.full_url, "https://cdn.invalid/w.pt")


class VerifyClipTest(unittest.TestCase):
    def test_cli_reports_missing_and_mismatched_clip(self):
        with tempfile.TemporaryDirectory() as directory:
            clip = Path(directory) / "teste_partida.mp4"
            self.assertEqual(verify_clip.main(["--path", str(clip)]), 1)
            clip.write_bytes(b"not the clip")
            self.assertEqual(verify_clip.main(["--path", str(clip)]), 1)

    def test_unreadable_clip_returns_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            clip = Path(directory) / "teste_partida.mp4"
            clip.write_bytes(b"x")
            with mock.patch.object(_inputs, "sha256_file", side_effect=PermissionError("locked")):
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

    def test_extrapolation_uses_median_mean_and_p95(self):
        summary = {"median_ms": 100.0, "mean_ms": 200.0, "p95_ms": 400.0}
        result = benchmark_detector.extrapolate(summary, 1000)
        self.assertEqual(result["median"]["total_seconds"], 100.0)
        self.assertEqual(result["mean"]["total_seconds"], 200.0)
        self.assertEqual(result["p95"]["total_seconds"], 400.0)
        self.assertEqual(result["mean"]["frames_per_second"], 5.0)

    def test_report_keeps_per_frame_samples_and_input_hashes(self):
        report = benchmark_detector.build_report(
            indices=[0, 5],
            wall_ms=[10.0, 30.0],
            inference_ms=[8.0, 20.0],
            detections=[3, 5],
            frame_count=10,
            inputs={"clip_sha256": "a", "model_sha256": "b"},
        )
        self.assertEqual(
            report["samples"],
            [
                {"frame": 0, "wall_ms": 10.0, "inference_ms": 8.0, "detections": 3},
                {"frame": 5, "wall_ms": 30.0, "inference_ms": 20.0, "detections": 5},
            ],
        )
        self.assertEqual(report["inputs"]["model_sha256"], "b")
        self.assertEqual(report["wall_per_frame"]["mean_ms"], 20.0)
        self.assertEqual(report["extrapolation_full_clip"]["mean"]["total_seconds"], 0.2)
        json.dumps(report)


class BenchmarkVerificationTest(unittest.TestCase):
    def test_truncated_weights_stop_the_benchmark_before_any_heavy_import(self):
        with tempfile.TemporaryDirectory() as directory:
            model = Path(directory) / "wrong.pt"
            model.write_bytes(b"truncated")
            clip = Path(directory) / "teste_partida.mp4"
            clip.write_bytes(b"not the clip")
            with mock.patch.dict(sys.modules, {"cv2": None, "torch": None}):
                code = benchmark_detector.main(["--video", str(clip), "--model", str(model)])
            self.assertEqual(code, 1)

    def test_verify_inputs_reports_each_bad_input(self):
        with tempfile.TemporaryDirectory() as directory:
            missing = Path(directory) / "none"
            problems = benchmark_detector.verify_inputs(missing, missing)
            self.assertEqual(len(problems), 2)


if __name__ == "__main__":
    unittest.main()
