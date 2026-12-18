"""Tests for the annotated video (TA-128), on synthetic data and without models."""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

import annotate_video as av
import possession_timeline as pt
from camera_motion import REPORT_SCHEMA_VERSION, CameraCalibration, Lens
from keyframes import sha256_file

# 10 pixels per metre, no lens distortion.
MATRIX = np.diag([0.1, 0.1, 1.0])


def calibration(frames: int, missing: tuple[int, ...] = ()) -> CameraCalibration:
    return CameraCalibration(
        Lens(1280, 720),
        {i: None if i in missing else MATRIX for i in range(1, frames + 1)},
    )


def ball(x: float, y: float) -> dict:
    return {"id": 0, "type": "ball", "team_id": None, "x": x, "y": y}


def player(identity: int, team: int, x: float, y: float) -> dict:
    return {"id": identity, "type": "player", "team_id": team, "x": x, "y": y}


def blank() -> np.ndarray:
    return np.zeros((720, 1280, 3), dtype=np.uint8)


def has_colour(image: np.ndarray, colour, below: int = 150) -> bool:
    """Look under the scoreboard, which always shows both team colours."""
    return bool((image[below:] == colour).all(axis=2).any())


class ProjectionTest(unittest.TestCase):
    def test_metres_become_pixels_of_the_frame(self):
        self.assertEqual(av.to_pixels(calibration(1), 1, [(20, 30)]), [(200, 300)])

    def test_uncalibrated_frame_and_out_of_image_points_have_no_pixel(self):
        self.assertEqual(av.to_pixels(calibration(1, missing=(1,)), 1, [(20, 30)]), [None])
        self.assertEqual(av.to_pixels(calibration(1), 1, [(500, 30)]), [None])


class TrailTest(unittest.TestCase):
    def test_gaps_are_not_bridged_and_colour_follows_the_holder(self):
        frames = {
            1: [ball(20, 30)],
            2: [ball(21, 30)],
            3: [],
            4: [ball(23, 30)],
            5: [ball(24, 30)],
        }
        possession = {i: pt.Possession(0, 0, 1 if i < 4 else 2) for i in frames}
        segments = av.trail_segments(frames, possession, calibration(5), 5, 10)
        self.assertEqual(
            [(start, end, team) for start, end, team, _ in segments],
            [((200, 300), (210, 300), 1), ((230, 300), (240, 300), 2)],
        )


class AnnotateFrameTest(unittest.TestCase):
    def draw(self, entities, possession, missing=()):
        return av.annotate_frame(
            blank(), 1, {1: entities}, {1: possession}, calibration(1, missing), 10
        )

    def test_player_and_ball_use_the_team_colour(self):
        image = self.draw([player(7, 2, 60, 40), ball(40, 40)], pt.Possession(0, 1.0, 2))
        self.assertTrue(has_colour(image, av.TEAM_COLOURS[2]))
        self.assertFalse(has_colour(image, av.TEAM_COLOURS[1]))

    def test_uncalibrated_frame_draws_only_the_panel(self):
        image = self.draw(
            [player(7, 2, 60, 40), ball(40, 40)], pt.Possession(0, 1.0, 2), missing=(1,)
        )
        self.assertEqual(int(image[220:].max()), 0)

    def test_frame_without_ball_draws_no_ball(self):
        image = self.draw([], pt.Possession(0, 0, None))
        self.assertEqual(int(image[220:].max()), 0)

    def test_frame_without_ball_shows_no_holder(self):
        held = self.draw([], pt.Possession(1.0, 0, 1))
        nobody = self.draw([], pt.Possession(1.0, 0, None))
        np.testing.assert_array_equal(held, nobody)


class PercentageTest(unittest.TestCase):
    def test_no_attributed_time_shows_no_number(self):
        self.assertEqual(av.percentages(pt.Possession(0, 0, None)), ("--", "--"))

    def test_shares_add_up_to_a_hundred(self):
        self.assertEqual(av.percentages(pt.Possession(2.232, 8.068, 2)), ("21,7%", "78,3%"))


class CalibrationChoiceTest(unittest.TestCase):
    def test_rejects_a_calibration_from_another_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp)
            (run / "work").mkdir()
            file = run / "camera_calibration.json"
            file.write_text("{}", encoding="utf-8")
            meta = run / "work" / "checkpoint_meta.json"
            meta.write_text(json.dumps({"calibration_sha256": sha256_file(file)}))
            self.assertEqual(av.find_calibration(run, file), file)
            meta.write_text(json.dumps({"calibration_sha256": "0" * 64}))
            with self.assertRaisesRegex(ValueError, "not the calibration"):
                av.find_calibration(run, file)


class RenderTest(unittest.TestCase):
    def render_clip(self, directory: str) -> Path:
        frames = {i: [ball(40, 40)] for i in range(1, 6)}
        possession = {i: pt.Possession(0, 0, None) for i in frames}
        video = mock.MagicMock()
        video.__enter__.return_value = iter((i, blank()) for i in frames)
        output = Path(directory) / "out.mp4"
        with mock.patch.object(av, "open_frames", return_value=video):
            written = av.render(
                Path(directory) / "in.mp4",
                frames,
                possession,
                calibration(5),
                output,
                frame_rate=30,
                first=2,
                last=4,
                stills=[3],
            )
        self.assertEqual(written, 3)
        self.assertGreater(output.stat().st_size, 0)
        self.assertEqual(
            {file.name for file in Path(directory).iterdir()},
            {"out.mp4", "out_quadro_000003.jpg"},
        )
        return output

    def assert_video(self, output: Path, codecs: set[bytes]) -> None:
        capture = cv2.VideoCapture(str(output))
        try:
            self.assertTrue(capture.isOpened())
            fourcc = int(capture.get(cv2.CAP_PROP_FOURCC)).to_bytes(4, "little").lower()
            self.assertIn(fourcc, codecs)
            self.assertAlmostEqual(capture.get(cv2.CAP_PROP_FPS), 30)
            self.assertEqual(capture.get(cv2.CAP_PROP_FRAME_COUNT), 3)
            ok, frame = capture.read()
            self.assertTrue(ok)
            self.assertEqual(frame.shape[:2], (720, 1280))
        finally:
            capture.release()

    def test_missing_ffmpeg_keeps_requested_frames_and_stills(self):
        warning = io.StringIO()
        with (
            tempfile.TemporaryDirectory() as directory,
            mock.patch.object(av.shutil, "which", return_value=None),
            redirect_stderr(warning),
        ):
            self.assert_video(self.render_clip(directory), {b"mp4v", b"fmp4"})
        self.assertIn("FFmpeg was not found", warning.getvalue())
        self.assertIn("WebView2", warning.getvalue())

    def test_failed_encoder_does_not_publish_partial_h264(self):
        def reject_encoder(args, **_kwargs):
            Path(args[-1]).write_bytes(b"partial output")
            return subprocess.CompletedProcess(args, 1, stderr="Unknown encoder 'libx264'")

        warning = io.StringIO()
        with (
            tempfile.TemporaryDirectory() as directory,
            mock.patch.object(av.shutil, "which", return_value="ffmpeg"),
            mock.patch.object(av.subprocess, "run", side_effect=reject_encoder),
            redirect_stderr(warning),
        ):
            self.assert_video(self.render_clip(directory), {b"mp4v", b"fmp4"})
        self.assertIn("Unknown encoder 'libx264'", warning.getvalue())

    def test_h264_export_preserves_frames_and_geometry(self):
        ffmpeg = shutil.which("ffmpeg")
        if ffmpeg is None:
            self.skipTest("Optional FFmpeg binary unavailable")
        encoders = subprocess.run(
            [ffmpeg, "-hide_banner", "-encoders"],
            capture_output=True,
            text=True,
            check=True,
        )
        if " libx264 " not in encoders.stdout:
            self.skipTest("Optional libx264 encoder unavailable")
        with tempfile.TemporaryDirectory() as directory:
            output = self.render_clip(directory)
            self.assert_video(output, {b"h264", b"avc1"})
            payload = output.read_bytes()
            self.assertLess(payload.index(b"moov"), payload.index(b"mdat"))


class CommandRefusalTest(unittest.TestCase):
    """Bad inputs end with a clear message, before Maven or Java run."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.video = self.root / "clip.mp4"
        self.video.write_bytes(b"video")
        self.tracking = self.root / "tracking.json"
        self.write_tracking([{"frame_id": 1, "entities": []}])
        self.calibration = self.root / "calibration.mp4"
        self.calibration.write_text("{}", encoding="utf-8")

    def write_tracking(self, frames):
        document = {"match_info": {"frame_rate": 30}, "frames": frames}
        self.tracking.write_text(json.dumps(document), encoding="utf-8")

    def refusal(self, output, *extra) -> str:
        inputs = (self.video, self.tracking, self.calibration)
        before = [path.read_bytes() for path in inputs]
        argv = ["--video", str(self.video), "--run-dir", str(self.root)]
        argv += ["--calibration", str(self.calibration), "--output", str(output), *extra]
        with (
            mock.patch.object(av, "possession_timeline") as java,
            mock.patch("builtins.print") as printed,
        ):
            self.assertEqual(av.main(argv), 1)
        java.assert_not_called()
        self.assertEqual([path.read_bytes() for path in inputs], before)
        return printed.call_args.args[0]

    def test_output_that_is_an_input_under_any_name(self):
        for source in (self.video, self.tracking, self.calibration):
            alias = self.root / f"alias_of_{source.stem}.mp4"
            os.link(source, alias)
            self.assertIn("would overwrite the input", self.refusal(alias))
        self.assertIn("would overwrite the input", self.refusal(self.calibration))

    def test_still_that_is_an_input(self):
        os.link(self.video, self.root / "out_quadro_000001.jpg")
        message = self.refusal(self.root / "out.mp4", "--stills", "1")
        self.assertIn("would overwrite the input", message)

    def test_output_that_is_not_a_video_file(self):
        folder = self.root / "folder.mp4"
        folder.mkdir()
        for output in (self.root / "no_extension", folder):
            self.assertIn("must be a video file", self.refusal(output))

    def test_start_after_the_end(self):
        message = self.refusal(self.root / "out.mp4", "--start", "9")
        self.assertIn("Nothing to render", message)

    def test_tracking_without_frames(self):
        self.write_tracking([])
        self.assertIn("has no frames", self.refusal(self.root / "out.mp4"))

    def test_malformed_calibration(self):
        for text, expected in (
            ("[]", "must be a JSON object"),
            ("{", "is not valid JSON"),
            (json.dumps({"schema_version": REPORT_SCHEMA_VERSION}), "no field 'video_sha256'"),
        ):
            self.calibration.write_text(text, encoding="utf-8")
            self.assertIn(expected, self.refusal(self.root / "out.mp4"))


class JavaCorePossessionTest(unittest.TestCase):
    """Runs the real Java Core.

    Without Java and Maven it is skipped on a developer machine and fails in CI.
    A core that does not build always fails.
    """

    @classmethod
    def setUpClass(cls):
        if not (shutil.which("java") and shutil.which("mvn")):
            message = "Java Core possession NOT tested: Java 17 and Maven are not in PATH"
            if os.environ.get("CI"):
                raise AssertionError(message)
            raise unittest.SkipTest(message)
        cls.classpath = pt.build_core_classpath()

    def test_confirmation_time_comes_from_the_core(self):
        # Player of team 1 on the ball for 1 s at 10 fps, then an opponent for 0.2 s,
        # shorter than the 0.3 s the core needs to confirm a change. The core credits
        # the interval that ends on the first opponent frame to team 1 and then stops.
        frames = []
        for i in range(1, 14):
            x = 10 if i <= 10 else 30
            frames.append(
                {
                    "frame_id": i,
                    "timestamp": i / 10,
                    "entities": [ball(x, 10), player(1, 1, 10, 10), player(2, 2, 30, 10)],
                }
            )
        document = {
            "match_info": {
                "video_name": "x.mp4",
                "frame_rate": 10,
                "resolution": {"width": 1280, "height": 720},
            },
            "frames": frames,
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "tracking.json"
            path.write_text(json.dumps(document), encoding="utf-8")
            timeline = pt.possession_timeline(path, self.classpath)

        self.assertIsNone(timeline[3].holder_team)
        self.assertEqual(timeline[3].team_1_seconds, 0.0)
        self.assertEqual(timeline[4].holder_team, 1)
        self.assertAlmostEqual(timeline[4].team_1_seconds, 0.3)
        self.assertEqual(timeline[13].holder_team, 1)
        self.assertAlmostEqual(timeline[13].team_1_seconds, 1.0)
        self.assertEqual(timeline[13].team_2_seconds, 0.0)


class PublishVideoVerificationTest(unittest.TestCase):
    def test_corrupt_mp4v_raises_instead_of_publishing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            staged = root / "opencv.mp4"
            staged.write_bytes(b"not-a-valid-video-stream")
            output = root / "annotated.mp4"
            with (
                mock.patch.object(av.shutil, "which", return_value=None),
                self.assertRaises(RuntimeError),
            ):
                av.publish_video(staged, output, expected_frames=3)
            self.assertFalse(output.exists())

    def test_corrupt_h264_falls_back_to_valid_mp4v(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            staged = root / "opencv.mp4"
            output = root / "annotated.mp4"
            writer = cv2.VideoWriter(str(staged), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (64, 48))
            try:
                for _ in range(3):
                    writer.write(np.zeros((48, 64, 3), dtype=np.uint8))
            finally:
                writer.release()

            def _fake_ffmpeg(cmd, **_kwargs):
                Path(cmd[-1]).write_bytes(b"corrupt-h264-bytes")
                return mock.Mock(returncode=0, stderr="")

            stderr = io.StringIO()
            with (
                mock.patch.object(av.shutil, "which", return_value="ffmpeg"),
                mock.patch.object(av.subprocess, "run", side_effect=_fake_ffmpeg),
                redirect_stderr(stderr),
            ):
                av.publish_video(staged, output, expected_frames=3)
            self.assertTrue(output.is_file())
            self.assertIn("failed decode/frame-count verification", stderr.getvalue())

    def test_valid_but_short_stream_raises_instead_of_publishing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            staged = root / "opencv.mp4"
            output = root / "annotated.mp4"
            writer = cv2.VideoWriter(str(staged), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (64, 48))
            try:
                for _ in range(2):
                    writer.write(np.zeros((48, 64, 3), dtype=np.uint8))
            finally:
                writer.release()

            with (
                mock.patch.object(av.shutil, "which", return_value=None),
                self.assertRaises(RuntimeError),
            ):
                av.publish_video(staged, output, expected_frames=3)
            self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
