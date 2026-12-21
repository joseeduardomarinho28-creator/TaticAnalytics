import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

import validate_output as validator

ROOT = Path(__file__).parents[2]
EXAMPLES = ROOT / "docs/reference/examples"


def _v2_payload():
    return json.loads((EXAMPLES / "tracking-v2-example.json").read_text(encoding="utf-8"))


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
        cases = [
            (("frames", 0, "calibration"), "source", "future"),
            (("frames", 0, "calibration"), "disagreement_metres", 0.5),
            (("frames", 0), "calibration", None),
            (("frames", 0, "entities", 0), "observed", True),
            (("frames", 0, "entities", 0), "clamped", 1),
            (("frames", 0, "entities", 1), "team_id", 1.0),
            (("frames", 0, "entities", 1), "id", 2**31),
            (("segments", 1), "reason", "future"),
            (("segments", 1), "start_frame", 2),
            (("segments", 1), "start_frame", 4),
            (("segments", 1), "end_frame", 5),
            (("segments", 1), "end_frame", 4),
            (("segments", 0), "end_frame", 3),
            (("segments", 0), "usable", 1),
            (("match_info",), "calibration_file", "../calibration.json"),
            (("match_info",), "calibration_file", "Calibration.json:stream"),
            (("match_info",), "calibration_file", "cOm1.json"),
            (("match_info",), "calibration_file", "calibration.json "),
        ]
        for location, field, value in cases:
            with self.subTest(location=location):
                v2 = _v2_payload()
                obj = v2
                for key in location:
                    obj = obj[key]
                obj[field] = value
                assert not validator.validate_payload(v2).is_valid

    def test_v2_parser_limits(self):
        cases = [
            (b'\xef\xbb\xbf{"schema_version":2}', "json.syntax"),
            (b'{"schema_version":2,"schema_version":2}', "json.duplicate_key"),
            (b'{"match_info":{"a":1,"\\u0061":1},"schema_version":2}', "json.duplicate_key"),
            (b'{"x":' + b"[" * 17 + b"0" + b"]" * 17 + b',"schema_version":2}', "json.limit"),
            (b'{"x":"' + b"a" * 4097 + b'","schema_version":2}', "json.limit"),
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

    def test_size_limit_enforced_before_decoding(self):
        with tempfile.TemporaryDirectory() as directory:
            tmp_path = Path(directory)
            with patch.object(validator, "MAX_FILE_BYTES", 16):
                path = tmp_path / "oversize.json"
                path.write_bytes(b"x" * 17)
                assert validator.validate_file(path).errors[0].code == "json.limit"
