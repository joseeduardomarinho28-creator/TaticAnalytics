import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.annotation_tool.frames import Frames
from src.annotation_tool.session import Annotation, MaskRect, Session
from src.annotation_tool.tracknet_export import (
    GT_HEIGHT,
    GT_WIDTH,
    MASK_COLOR,
    ClipSpec,
    export_tracknet_v2,
    export_tracknet_v3,
    gaussian_heatmap,
    load_export_session,
    resolve_ball_label,
    split_matches,
    validate_output_dir,
)


def _make_synthetic_clip(root: Path, name: str, frame_count: int = 3, size=(64, 36)):
    """Create a synthetic image folder clip and return its path and Frames metadata."""
    clip_dir = root / name
    clip_dir.mkdir(parents=True, exist_ok=True)
    for idx in range(1, frame_count + 1):
        img = Image.new("RGB", size, (20, 180, 40))
        img.save(clip_dir / f"frame_{idx:04d}.png")
    reader = Frames(clip_dir, capacity=1)
    try:
        source = reader.source
    finally:
        reader.close()
    return clip_dir, source


def _save_session(path: Path, source, ball: dict[int, Annotation], masks=()):
    session = Session(source=source, current_frame=1, ball={}, masks=[])
    for frame, ann in ball.items():
        session.ball[frame] = ann
    for mask in masks:
        session.add_mask(mask)
    session.save(path)
    return path


class TrackNetExportTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.inputs = self.tmp / "inputs"
        self.inputs.mkdir()
        self.out = self.tmp / "export_out"
        # Use a fake repo root separate from self.tmp so tests run cleanly anywhere.
        self.fake_repo = self.tmp / "fake_repo"
        (self.fake_repo / ".git").mkdir(parents=True)

    def _build_three_match_dataset(self):
        clips = []
        for match_name in ("partida1", "partida2", "partida3"):
            clip_dir, source = _make_synthetic_clip(
                self.inputs, f"{match_name}_clip1", frame_count=3
            )
            session_path = self.inputs / f"{match_name}_clip1.marcacao.json"
            ball = {
                1: Annotation(((32, 18),), "visible", "manual"),
                2: Annotation(((16, 9),), "occluded", "manual"),
                3: Annotation((), "absent", "manual"),
            }
            masks = [MaskRect(id=1, start_frame=1, duration=2, x=4, y=4, width=10, height=8)]
            _save_session(session_path, source, ball, masks)
            clips.append(ClipSpec(match_name, "clip1", session_path, clip_dir))
        return clips

    def test_v2_export_splits_by_match_applies_masks_and_writes_black_gt_for_vis0(self):
        clips = self._build_three_match_dataset()
        progress_events = []
        summary = export_tracknet_v2(
            clips,
            self.out,
            val_matches={"partida2"},
            test_matches={"partida3"},
            sigma=4.0,
            progress=lambda d, t: progress_events.append((d, t)),
            repo_root=self.fake_repo,
        )
        self.assertEqual(summary.format, "v2")
        self.assertEqual(summary.total_frames, 9)
        self.assertEqual(summary.splits, {"train": 3, "val": 3, "test": 3})
        self.assertEqual(
            summary.match_splits,
            {"partida1": "train", "partida2": "val", "partida3": "test"},
        )
        self.assertEqual(progress_events[-1], (9, 9))

        # Check labels and heatmaps for train/partida1/clip1
        label1 = (self.out / "train/labels/partida1/clip1/frame_0001.txt").read_text(
            encoding="utf-8"
        )
        label2 = (self.out / "train/labels/partida1/clip1/frame_0002.txt").read_text(
            encoding="utf-8"
        )
        label3 = (self.out / "train/labels/partida1/clip1/frame_0003.txt").read_text(
            encoding="utf-8"
        )
        self.assertEqual(label1, "32 18 1\n")
        # Occluded (vis 0) and absent (vis 0) both write -1 -1 0 and black GT
        self.assertEqual(label2, "-1 -1 0\n")
        self.assertEqual(label3, "-1 -1 0\n")

        gt1 = cv2.imread(
            str(self.out / "train/gts/partida1/clip1/frame_0001.jpg"), cv2.IMREAD_GRAYSCALE
        )
        gt2 = cv2.imread(
            str(self.out / "train/gts/partida1/clip1/frame_0002.jpg"), cv2.IMREAD_GRAYSCALE
        )
        gt3 = cv2.imread(
            str(self.out / "train/gts/partida1/clip1/frame_0003.jpg"), cv2.IMREAD_GRAYSCALE
        )
        self.assertEqual(gt1.shape, (GT_HEIGHT, GT_WIDTH))
        self.assertGreater(int(gt1.max()), 200)
        self.assertEqual(int(gt2.max()), 0)
        self.assertEqual(int(gt3.max()), 0)

        # Check mask applied on frame 1 (masked) vs frame 3 (unmasked)
        img1 = cv2.imread(str(self.out / "train/frames_out/partida1/clip1/frame_0001.jpg"))
        img3 = cv2.imread(str(self.out / "train/frames_out/partida1/clip1/frame_0003.jpg"))
        # Inside mask (x=6, y=6) should be close to (128, 128, 128) (JPEG compression tolerance)
        self.assertTrue(np.allclose(img1[6, 6], MASK_COLOR, atol=8))
        # Outside mask (x=50, y=25) should be close to BGR (40, 180, 20)
        self.assertGreater(int(img1[25, 50, 1]), 150)
        # Frame 3 has no mask, so (6, 6) is still green
        self.assertGreater(int(img3[6, 6, 1]), 150)

    def test_v3_export_creates_videos_csvs_and_corrected_csv_for_test(self):
        clips = self._build_three_match_dataset()
        summary = export_tracknet_v3(
            clips,
            self.out,
            val_matches={"partida2"},
            test_matches={"partida3"},
            repo_root=self.fake_repo,
        )
        self.assertEqual(summary.format, "v3")
        self.assertEqual(summary.total_frames, 9)
        self.assertEqual(summary.out_root, self.out / "data")

        train_csv = self.out / "data/train/match1/csv/1_01_00_ball.csv"
        val_csv = self.out / "data/val/match2/csv/2_01_00_ball.csv"
        test_csv = self.out / "data/test/match3/csv/3_01_00_ball.csv"
        test_corrected = self.out / "data/test/match3/corrected_csv/3_01_00_ball.csv"
        for path in (train_csv, val_csv, test_csv, test_corrected):
            self.assertTrue(path.is_file(), f"Missing {path}")

        with train_csv.open(newline="", encoding="utf-8") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(
            rows,
            [
                {"Frame": "0", "Visibility": "1", "X": "32", "Y": "18"},
                {"Frame": "1", "Visibility": "0", "X": "0", "Y": "0"},
                {"Frame": "2", "Visibility": "0", "X": "0", "Y": "0"},
            ],
        )

        # Verify video is readable and has 3 frames
        cap = cv2.VideoCapture(str(self.out / "data/train/match1/video/1_01_00.mp4"))
        try:
            self.assertTrue(cap.isOpened())
            ok, first = cap.read()
            self.assertTrue(ok)
            self.assertEqual(first.shape[:2], (36, 64))
            # Masked region near (6, 6) should be gray
            self.assertTrue(np.allclose(first[6, 6], MASK_COLOR, atol=25))
        finally:
            cap.release()

    def test_predicted_origin_is_rejected_and_missing_origin_defaults_to_manual(self):
        clip_dir, source = _make_synthetic_clip(self.inputs, "pred_clip", frame_count=2)
        session_path = self.inputs / "pred_clip.marcacao.json"
        raw = {
            "version": 1,
            "source": {
                "kind": source.kind,
                "path": source.path,
                "sha256": source.sha256,
                "width": source.width,
                "height": source.height,
                "frame_count": source.frame_count,
            },
            "current_frame": 1,
            "annotator": "",
            "annotations": {
                "ball": {
                    # Missing origin -> manual
                    "1": {"candidates": [[10, 10]], "visibility": "visible"},
                    # Predicted origin -> must NOT be exported as ground truth or absent
                    "2": {"candidates": [[20, 20]], "visibility": "visible", "origin": "predicted"},
                }
            },
            "masks": [],
        }
        session_path.write_text(json.dumps(raw), encoding="utf-8")

        loaded = load_export_session(session_path)
        self.assertEqual(resolve_ball_label(loaded.ball[1]), (1, (10, 10)))
        with self.assertRaisesRegex(ValueError, "previsão não confirmada"):
            resolve_ball_label(loaded.ball[2])

        with self.assertRaisesRegex(ValueError, "previsão não confirmada"):
            export_tracknet_v2(
                [ClipSpec("m1", "c1", session_path, clip_dir)],
                self.out,
                repo_root=self.fake_repo,
            )

    def test_refuses_destination_inside_repository(self):
        inside = self.fake_repo / "exports" / "tracknet"
        with self.assertRaisesRegex(ValueError, "fora do repositório"):
            validate_output_dir(inside, repo_root=self.fake_repo)
        with self.assertRaisesRegex(ValueError, "fora do repositório"):
            validate_output_dir(self.fake_repo, repo_root=self.fake_repo)

    def test_refuses_overwrite_without_confirmation_and_never_overwrites_inputs(self):
        clips = self._build_three_match_dataset()
        export_tracknet_v2(
            clips,
            self.out,
            val_matches={"partida2"},
            test_matches={"partida3"},
            repo_root=self.fake_repo,
        )
        # Second export without overwrite=True must fail
        with self.assertRaises(FileExistsError):
            export_tracknet_v2(
                clips,
                self.out,
                val_matches={"partida2"},
                test_matches={"partida3"},
                overwrite=False,
                repo_root=self.fake_repo,
            )
        # With overwrite=True it succeeds
        summary = export_tracknet_v2(
            clips,
            self.out,
            val_matches={"partida2"},
            test_matches={"partida3"},
            overwrite=True,
            repo_root=self.fake_repo,
        )
        self.assertEqual(summary.total_frames, 9)

        # Even with overwrite=True, destination cannot coincide with or contain inputs
        with self.assertRaisesRegex(ValueError, "não pode coincidir"):
            export_tracknet_v2(
                clips,
                self.inputs,
                val_matches={"partida2"},
                test_matches={"partida3"},
                overwrite=True,
                repo_root=self.fake_repo,
            )

    def test_rejects_untrusted_session_and_path_traversal(self):
        with self.assertRaises(ValueError):
            ClipSpec("../evil", "clip1", self.inputs / "s.json")
        with self.assertRaises(ValueError):
            ClipSpec("m1", "a/b", self.inputs / "s.json")

        bad_session = self.inputs / "bad.json"
        bad_session.write_text('{"version": 99}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Sessão inválida"):
            load_export_session(bad_session)

    def test_split_matches_validation(self):
        self.assertEqual(
            split_matches(["m1", "m2", "m3"], val_matches={"m2"}, test_matches={"m3"}),
            {"m1": "train", "m2": "val", "m3": "test"},
        )
        with self.assertRaises(ValueError):
            split_matches(["m1", "m2"], val_matches={"m2"}, test_matches={"m2"})
        with self.assertRaises(ValueError):
            split_matches(["m1"], test_matches={"m1"})

    def test_gaussian_heatmap_black_when_invisible(self):
        heat = gaussian_heatmap((10, 10), 0, 64, 36, 4.0)
        self.assertEqual(heat.shape, (GT_HEIGHT, GT_WIDTH))
        self.assertEqual(int(heat.max()), 0)


if __name__ == "__main__":
    unittest.main()
