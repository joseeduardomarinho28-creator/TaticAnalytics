import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

import validate_output as validator

ROOT = Path(__file__).parents[2]
EXAMPLES = ROOT / "docs/reference/examples"


def _v2_payload():
    return json.loads((EXAMPLES / "tracking-v2-example.json").read_text(encoding="utf-8"))


def _run_validator(path):
    return subprocess.run(
        [sys.executable, validator.__file__, str(path)],
        capture_output=True,
        text=True,
        check=False,
        timeout=10,
    )


class ValidateOutputV2Test(unittest.TestCase):
    def test_v1_cli_matches_legacy_fixture_output(self):
        cases = [
            (
                "docs/reference/examples/tracking-v1-example.json",
                "47b5b0f2d1ed3c4643a85dfd89d0e95570a743a4340a181a0fb296a5ac3be9e5",
            ),
            (
                "tracking_sample.json",
                "b29f4727b75633cebfcb02575f0a69f2c7c0f1afcdf46ae9c9f16cc44014439b",
            ),
            (
                "java_core/src/main/resources/tracking_sample.json",
                "b29f4727b75633cebfcb02575f0a69f2c7c0f1afcdf46ae9c9f16cc44014439b",
            ),
            (
                "java_core/src/test/resources/tracking_upload.json",
                "673a788b7b5b6c7702200e4a8dbd3b7a13233bde5c4250f1c3b497d84080866d",
            ),
        ]
        for fixture, digest in cases:
            with self.subTest(fixture=fixture):
                # Snapshots from the validator at the branch point (110e68c).
                result = subprocess.run(
                    [sys.executable, validator.__file__, str(ROOT / fixture)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                assert result.returncode == 0
                assert result.stderr == ""
                assert hashlib.sha256(result.stdout.encode()).hexdigest() == digest

    def test_v2_example(self):
        assert validator.validate_file(EXAMPLES / "tracking-v2-example.json").is_valid

    def test_version_requires_integer_two(self):
        cases = ["0", "1", "3", '"2"', "null", "true", "2.0", "2e0"]
        for token in cases:
            with self.subTest(token=token), tempfile.TemporaryDirectory() as directory:
                tmp_path = Path(directory)
                path = tmp_path / "version.json"
                path.write_text(f'{{"schema_version": {token}}}', encoding="utf-8")
                assert validator.validate_file(path).errors[0].code == "schema.version"

    def test_v1_rejects_v2_fields(self):
        v2 = _v2_payload()
        del v2["schema_version"]
        report = validator.validate_payload(v2)
        assert not report.is_valid
        assert "unexpected fields: segments" in report.format()
        assert "unexpected fields: calibration" in report.format()
        assert "unexpected fields: clamped, confidence" in report.format()

    def test_v2_requires_nullable_keys(self):
        cases = [
            (("frames", 0), "calibration"),
            (("frames", 0, "calibration"), "source"),
            (("frames", 0, "calibration"), "disagreement_metres"),
            (("frames", 0, "entities", 0), "confidence"),
            (("frames", 0, "entities", 0), "clamped"),
        ]
        for location, field in cases:
            with self.subTest(location=location):
                v2 = _v2_payload()
                obj = v2
                for key in location:
                    obj = obj[key]
                del obj[field]
                assert f"missing fields: {field}" in validator.validate_payload(v2).format()

    def test_v2_confidence_is_nullable_finite_number_in_range(self):
        cases = [-0.01, 1.01, float("nan"), float("inf"), True, "0.2"]
        for value in cases:
            with self.subTest(value=value):
                v2 = _v2_payload()
                with tempfile.TemporaryDirectory() as directory:
                    tmp_path = Path(directory)
                    v2["frames"][0]["entities"][0]["confidence"] = value
                    path = tmp_path / "confidence.json"
                    path.write_text(json.dumps(v2), encoding="utf-8")
                    assert any(
                        issue.path.endswith(".confidence")
                        for issue in validator.validate_file(path).errors
                    )

    def test_v2_disagreement_bounds(self):
        cases = [-1, 1000.01, float("inf"), "0.2"]
        for value in cases:
            with self.subTest(value=value):
                v2 = _v2_payload()
                v2["frames"][1]["calibration"]["disagreement_metres"] = value
                assert not validator.validate_payload(v2).is_valid

    def test_invalid_v2_fields(self):
        calibration = ("frames", 0, "calibration")
        entity = ("frames", 0, "entities", 0)
        frame = ("frames", 0)
        usable = ("segments", 0)
        unusable = ("segments", 1)
        cases = [
            (calibration, "source", "future", "calibration.source"),
            (calibration, "disagreement_metres", 0.5, "calibration.disagreement"),
            (frame, "calibration", None, "frame.uncalibrated"),
            (frame, "frame_id", 2**31, "frame.id_range"),
            (frame, "timestamp", -0.001, "frame.timestamp_type"),
            (entity, "observed", True, "structure.extra_fields"),
            (entity, "clamped", 1, "entity.clamped"),
            (("frames", 0, "entities", 1), "team_id", 1.0, "entity.player_team"),
            (("frames", 0, "entities", 1), "id", 2**31, "entity.id"),
            (unusable, "reason", "future", "segment.reason"),
            (unusable, "start_frame", 2, "segment.bounds"),
            (unusable, "start_frame", 4, "segment.bounds"),
            (unusable, "end_frame", 5, "segment.bounds"),
            (unusable, "end_frame", 4, "segment.calibration"),
            (usable, "end_frame", 3, "segment.calibration"),
            (usable, "reason", "shot", "segment.reason"),
            (usable, "usable", 1, "segment.reason"),
        ]
        cases.extend(
            (("match_info",), "calibration_file", value, "match_info.calibration_file")
            for value in (17, "../calibration.json", "a.json:stream", "cOm1.json", "a.json ")
        )
        for location, field, value, code in cases:
            with self.subTest(location=location, field=field, value=value):
                v2 = _v2_payload()
                obj = v2
                for key in location:
                    obj = obj[key]
                obj[field] = value
                report = validator.validate_payload(v2)
                assert code in {issue.code for issue in report.errors}, report.format()

    def test_entity_count_in_payload(self):
        v2 = _v2_payload()
        frame = v2["frames"][0]
        frame["entities"] = [frame["entities"][0]] * 257
        report = validator.validate_payload(v2)
        assert [(issue.code, issue.path) for issue in report.errors] == [
            ("json.limit", "$.frames[0].entities")
        ]

    def test_v2_diagnostics_cap_and_sanitization(self):
        v2 = _v2_payload()
        v2["private\nfield"] = None
        v2.pop("segments")
        v2["frames"] = [
            {
                "frame_id": i,
                "timestamp": round(i / 30, 3),
                "calibration": None,
                "entities": [],
                "private\nfield": None,
            }
            for i in range(1, 71)
        ]
        report = validator.validate_payload(v2)
        assert len(report.errors) == 50
        assert all(issue.message == "unexpected fields" for issue in report.errors)
        assert "... 22 additional messages omitted" in report.format()

    def test_v2_warning_cap(self):
        v2 = _v2_payload()
        v2.pop("segments")
        frame = v2["frames"][0]
        entity = dict(frame["entities"][0], x=52.543)
        v2["frames"] = [
            dict(frame, frame_id=i, timestamp=round(i / 30, 3), entities=[entity])
            for i in range(1, 71)
        ]
        report = validator.validate_payload(v2)
        assert report.is_valid
        assert len(report.warnings) == 50
        assert "... 21 additional messages omitted" in report.format()

    def test_escaped_version_key_still_dispatches_v2(self):
        raw = (EXAMPLES / "tracking-v2-example.json").read_bytes()
        raw = raw.replace(b'"schema_version"', rb'"schema_\u0076ersion"', 1)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "escaped-version.json"
            path.write_bytes(raw)
            with patch.object(validator, "MAX_FILE_BYTES", 16):
                assert validator.validate_file(path).errors[0].code == "json.limit"
            assert validator.validate_file(path).is_valid

    def test_observed_file_diagnostic(self):
        v2 = _v2_payload()
        v2["frames"][0]["entities"][0]["observed"] = True
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "observed.json"
            path.write_text(json.dumps(v2), encoding="utf-8")
            assert validator.validate_file(path).errors[0].code == "structure.extra_fields"

    def test_segments_count_enforced_before_decoding(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "segments.json"
            path.write_text(
                '{"segments":[{},{}],"frames":[{}],"schema_version":2}', encoding="utf-8"
            )
            with patch.object(validator, "_unique_object", side_effect=AssertionError("decoded")):
                report = validator.validate_file(path)
            assert report.errors[0].code == "segments.structure"

    def test_v2_parser_limits(self):
        cases = [
            (b'\xef\xbb\xbf{"schema_version":2}', "json.syntax"),
            (b'{"schema_version":2,"schema_version":2}', "json.duplicate_key"),
            (b'{"match_info":{"a":1,"\\u0061":1},"schema_version":2}', "json.duplicate_key"),
            (b'{"x":' + b"[" * 17 + b"0" + b"]" * 17 + b',"schema_version":2}', "json.limit"),
            (b'{"x":"' + b"a" * 4097 + b'","schema_version":2}', "json.limit"),
            (b'{"x":' + b"1" * 4097 + b',"schema_version":2}', "json.limit"),
            (
                b'{"frames":[' + b'{"entities":[' + b"0," * 256 + b'0]}],"schema_version":2}',
                "json.limit",
            ),
        ]
        for data, code in cases:
            with self.subTest(data=data), tempfile.TemporaryDirectory() as directory:
                tmp_path = Path(directory)
                path = tmp_path / "hostile.json"
                path.write_bytes(data)
                assert validator.validate_file(path).errors[0].code == code

    def test_frame_count_enforced_before_decoding(self):
        with tempfile.TemporaryDirectory() as directory:
            tmp_path = Path(directory)
            with patch.object(validator, "MAX_FRAMES", 2):
                path = tmp_path / "frames.json"
                path.write_text('{"frames":[0,0,0],"schema_version":2}', encoding="utf-8")
                assert validator.validate_file(path).errors[0].code == "json.limit"

    def test_size_limit_applies_only_to_v2(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "oversize.json"
            with patch.object(validator, "MAX_FILE_BYTES", 16):
                path.write_text('{"frames":[],"schema_version":2}', encoding="utf-8")
                assert validator.validate_file(path).errors[0].code == "json.limit"
                raw = (EXAMPLES / "tracking-v1-example.json").read_bytes()
                escaped = json.loads(raw)
                escaped["match_info"]["video_name"] = r"clips\example.mp4"
                for data in (raw, json.dumps(escaped).encode("utf-8")):
                    with self.subTest(has_escape=b"\\" in data):
                        path.write_bytes(data)
                        assert validator.validate_file(path).is_valid

    def test_v1_duplicate_keys_keep_last_value(self):
        raw = (EXAMPLES / "tracking-v1-example.json").read_bytes()
        raw = raw.replace(b'"frames":', b'"frames":null,"frames":', 1)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "duplicate.json"
            path.write_bytes(raw)
            assert validator.validate_file(path).is_valid

    def test_invalid_v1_cli_matches_legacy_output(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "invalid.json"
            path.write_bytes(b'{\r  "frames": [}\r}')
            result = _run_validator(path)
            assert result.returncode == 1
            assert result.stderr == ""
            assert result.stdout == (
                "Tracking JSON validation: INVALID\n"
                "Errors: 1\n"
                "Warnings: 0\n"
                "Error categories: json.syntax=1\n"
                f"ERROR [json.syntax] {path}: Invalid JSON at line 2, column 14: Expecting value\n"
            )
            path.write_text("{}", encoding="utf-8")
            result = _run_validator(path)
            assert result.returncode == 1
            assert result.stderr == ""
            assert result.stdout == (
                "Tracking JSON validation: INVALID\n"
                "Errors: 3\n"
                "Warnings: 0\n"
                "Error categories: structure.frames=1, structure.match_info=1, "
                "structure.missing_fields=1\n"
                "ERROR [structure.missing_fields] $: missing fields: frames, match_info\n"
                "ERROR [structure.match_info] $.match_info: must be an object\n"
                "ERROR [structure.frames] $.frames: must be a list\n"
            )

    @unittest.skipUnless(sys.platform == "win32", "requires Windows named pipes")
    def test_v1_accepts_windows_named_pipe(self):
        pipe = f"ta200-{uuid.uuid4().hex}"
        fixture = EXAMPLES / "tracking-v1-example.json"
        producer = """
$server = [System.IO.Pipes.NamedPipeServerStream]::new(
    $env:TA200_TEST_PIPE, [System.IO.Pipes.PipeDirection]::Out)
try {
    $server.WaitForConnection()
    $bytes = [System.IO.File]::ReadAllBytes($env:TA200_TEST_FIXTURE)
    $server.Write($bytes, 0, $bytes.Length)
} finally {
    $server.Dispose()
}
"""
        env = dict(os.environ, TA200_TEST_PIPE=pipe, TA200_TEST_FIXTURE=str(fixture))
        with subprocess.Popen(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", producer],
            env=env,
        ) as server:
            try:
                # The server process may still be starting when the first open runs.
                for _ in range(10):
                    result = _run_validator(rf"\\.\pipe\{pipe}")
                    if "file.read" not in result.stdout:
                        break
                assert server.wait(timeout=10) == 0
            finally:
                if server.poll() is None:
                    server.kill()
        expected = _run_validator(fixture)
        assert (result.returncode, result.stdout, result.stderr) == (
            expected.returncode,
            expected.stdout,
            expected.stderr,
        )

    @unittest.skipUnless(hasattr(os, "mkfifo"), "requires POSIX FIFOs")
    def test_v1_accepts_posix_fifo(self):
        fixture = EXAMPLES / "tracking-v1-example.json"
        producer = (
            "from pathlib import Path; import sys; "
            "Path(sys.argv[1]).write_bytes(Path(sys.argv[2]).read_bytes())"
        )
        with tempfile.TemporaryDirectory() as directory:
            fifo = Path(directory) / "tracking.fifo"
            os.mkfifo(fifo)
            with subprocess.Popen(
                [sys.executable, "-c", producer, str(fifo), str(fixture)]
            ) as writer:
                try:
                    result = _run_validator(fifo)
                    assert writer.wait(timeout=10) == 0
                finally:
                    if writer.poll() is None:
                        writer.kill()
        expected = _run_validator(fixture)
        assert (result.returncode, result.stdout, result.stderr) == (
            expected.returncode,
            expected.stdout,
            expected.stderr,
        )
