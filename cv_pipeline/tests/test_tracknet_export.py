import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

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
    _ActiveMasks,
    export_tracknet_v2,
    export_tracknet_v3,
    gaussian_heatmap,
    load_export_session,
    resolve_ball_label,
    split_matches,
    validate_output_dir,
)


def _make_synthetic_clip(
    root: Path, name: str, frame_count: int = 3, size=(64, 36), color=(20, 180, 40)
):
    """Create a synthetic image folder clip and return its path and Frames metadata."""
    clip_dir = root / name
    clip_dir.mkdir(parents=True, exist_ok=True)
    for idx in range(1, frame_count + 1):
        img = Image.new("RGB", size, color)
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
        self.fake_repo = self.tmp / "fake_repo"
        (self.fake_repo / ".git").mkdir(parents=True)

    def _build_three_match_dataset(self):
        clips = []
        colors = {"partida1": (20, 180, 40), "partida2": (20, 180, 41), "partida3": (20, 180, 42)}
        for match_name, color in colors.items():
            clip_dir, source = _make_synthetic_clip(
                self.inputs, f"{match_name}_clip1", frame_count=3, color=color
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

        img1 = cv2.imread(str(self.out / "train/frames_out/partida1/clip1/frame_0001.jpg"))
        img3 = cv2.imread(str(self.out / "train/frames_out/partida1/clip1/frame_0003.jpg"))
        self.assertTrue(np.allclose(img1[6, 6], MASK_COLOR, atol=8))
        self.assertGreater(int(img1[25, 50, 1]), 150)
        self.assertGreater(int(img3[6, 6, 1]), 150)

    def test_v3_export_creates_videos_csvs_corrected_csv_and_val_frames_with_median(self):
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

        # Item (5): val receives per-frame PNGs and RGB median.npz
        for frame_idx in range(3):
            val_frame = self.out / f"data/val/match2/frame/2_01_00/{frame_idx}.png"
            self.assertTrue(val_frame.is_file(), f"Missing {val_frame}")
        median_path = self.out / "data/val/match2/median.npz"
        self.assertTrue(median_path.is_file())
        with np.load(median_path) as npz:
            self.assertIn("median", npz)
            self.assertEqual(npz["median"].shape, (36, 64, 3))
            self.assertEqual(npz["median"].dtype, np.uint8)
            # Unmasked pixel (25, 50) must be RGB (20, 180, 41), not BGR (41, 180, 20)
            self.assertEqual(tuple(int(c) for c in npz["median"][25, 50]), (20, 180, 41))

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

        cap = cv2.VideoCapture(str(self.out / "data/train/match1/video/1_01_00.mp4"))
        try:
            self.assertTrue(cap.isOpened())
            ok, first = cap.read()
            self.assertTrue(ok)
            self.assertEqual(first.shape[:2], (36, 64))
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
                    "1": {"candidates": [[10, 10]], "visibility": "visible"},
                    "2": {
                        "candidates": [[20, 20]],
                        "visibility": "visible",
                        "origin": "predicted",
                    },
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

    def test_refuses_destination_inside_repository_and_non_empty_directory(self):
        inside = self.fake_repo / "exports" / "tracknet"
        with self.assertRaisesRegex(ValueError, "fora do repositório"):
            validate_output_dir(inside, repo_root=self.fake_repo)
        with self.assertRaisesRegex(ValueError, "fora do repositório"):
            validate_output_dir(self.fake_repo, repo_root=self.fake_repo)

        # Item (2): non-empty directory is always refused (no stale splits, no deletion)
        clips = self._build_three_match_dataset()
        export_tracknet_v2(
            clips,
            self.out,
            val_matches={"partida2"},
            test_matches={"partida3"},
            repo_root=self.fake_repo,
        )
        with self.assertRaises(FileExistsError):
            export_tracknet_v2(
                clips,
                self.out,
                val_matches={"partida3"},
                test_matches={"partida2"},
                repo_root=self.fake_repo,
            )

        # Existing empty directory is also refused and left untouched
        empty_dir = self.tmp / "empty_out"
        empty_dir.mkdir()
        with self.assertRaisesRegex(FileExistsError, "ainda não exista"):
            export_tracknet_v2(
                clips,
                empty_dir,
                val_matches={"partida2"},
                test_matches={"partida3"},
                repo_root=self.fake_repo,
            )
        self.assertTrue(empty_dir.is_dir())

    def test_v3_failure_leaves_destination_untouched(self):
        # Item (4): if media validation fails, out_root is not created or modified
        clips = self._build_three_match_dataset()
        # Tamper with first image after session was saved so SHA-256 fails
        tampered = self.inputs / "partida1_clip1" / "frame_0001.png"
        Image.new("RGB", (64, 36), (255, 0, 0)).save(tampered)
        with self.assertRaisesRegex(ValueError, "difere da sessão"):
            export_tracknet_v3(
                clips,
                self.out,
                val_matches={"partida2"},
                test_matches={"partida3"},
                repo_root=self.fake_repo,
            )
        self.assertFalse(self.out.exists())
        # No leftover staging directories
        leftovers = [p for p in self.tmp.iterdir() if p.name.startswith(".tracknet_export_")]
        self.assertEqual(leftovers, [])

    def test_refuses_symlink_destination(self):
        # Item (1): symlinks in output path are refused
        real_dir = self.tmp / "real_target"
        real_dir.mkdir()
        link_dir = self.tmp / "link_target"
        try:
            link_dir.symlink_to(real_dir, target_is_directory=True)
        except OSError:
            self.skipTest("symlinks require privilege on this system")
        with self.assertRaisesRegex(ValueError, "links simbólicos"):
            validate_output_dir(link_dir, repo_root=self.fake_repo)

    def test_match_name_and_frame_stem_collisions_are_rejected(self):
        # Item (3): case-insensitive match name collision
        with self.assertRaisesRegex(ValueError, "Colisão de nomes de partida"):
            split_matches(["Match1", "match1"])

        # Item (3): frame stem collision (frame_1.png and frame_1.jpg)
        clip_dir = self.inputs / "stem_collision"
        clip_dir.mkdir()
        Image.new("RGB", (32, 18), (10, 20, 30)).save(clip_dir / "frame_1.png")
        Image.new("RGB", (32, 18), (10, 20, 30)).save(clip_dir / "frame_1.jpg")
        reader = Frames(clip_dir, capacity=1)
        try:
            source = reader.source
        finally:
            reader.close()
        session_path = self.inputs / "stem_collision.marcacao.json"
        _save_session(
            session_path,
            source,
            {
                1: Annotation(((10, 10),), "visible", "manual"),
                2: Annotation(((12, 10),), "visible", "manual"),
            },
        )
        with self.assertRaisesRegex(ValueError, "Colisão de nome de quadro"):
            export_tracknet_v2(
                [ClipSpec("m1", "c1", session_path, clip_dir)],
                self.out,
                repo_root=self.fake_repo,
            )

    def test_untrusted_session_rejects_duplicate_keys_non_canonical_frames_and_untrusted_paths(
        self,
    ):
        # Item (7): duplicate JSON keys
        dup_path = self.inputs / "dup.json"
        dup_path.write_text('{"version": 1, "version": 1}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Chave JSON duplicada"):
            load_export_session(dup_path)

        # Item (7): non-canonical frame key "01"
        _clip_dir, source = _make_synthetic_clip(self.inputs, "canon_clip", frame_count=1)
        non_canon = self.inputs / "non_canon.json"
        non_canon.write_text(
            json.dumps(
                {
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
                        "ball": {"01": {"candidates": [[10, 10]], "visibility": "visible"}}
                    },
                    "masks": [],
                }
            ),
            encoding="utf-8",
        )
        with self.assertRaisesRegex(ValueError, "não canônica"):
            load_export_session(non_canon)

        # Item (7): untrusted relative or UNC source path in session when source_path is omitted
        unc_session = self.inputs / "unc.json"
        unc_session.write_text(
            json.dumps(
                {
                    "version": 1,
                    "source": {
                        "kind": "video",
                        "path": r"\\server\share\video.mp4",
                        "sha256": "a" * 64,
                        "width": 64,
                        "height": 36,
                        "frame_count": 1,
                    },
                    "current_frame": 1,
                    "annotator": "",
                    "annotations": {"ball": {"1": {"candidates": [], "visibility": "absent"}}},
                    "masks": [],
                }
            ),
            encoding="utf-8",
        )
        with self.assertRaisesRegex(ValueError, "não confiável"):
            export_tracknet_v2(
                [ClipSpec("m1", "c1", unc_session)],
                self.out,
                repo_root=self.fake_repo,
            )

    def test_active_masks_streams_in_constant_memory_for_large_durations(self):
        # Item (8): duration=10**8 must not allocate 10**8 entries
        mask = MaskRect(id=1, start_frame=2, duration=10**8, x=0, y=0, width=10, height=10)
        tracker = _ActiveMasks([mask])
        self.assertEqual(tracker.for_frame(1), [])
        self.assertEqual(tracker.for_frame(2), [mask])
        self.assertEqual(tracker.for_frame(10**7), [mask])
        self.assertEqual(tracker.for_frame(10**8 + 2), [])

    def test_duplicate_session_or_media_is_refused(self):
        clip_dir, source = _make_synthetic_clip(self.inputs, "dup_media_clip", frame_count=1)
        session1 = _save_session(
            self.inputs / "s1.marcacao.json",
            source,
            {1: Annotation(((10, 10),), "visible", "manual")},
        )
        # Same session under two match names
        with self.assertRaisesRegex(ValueError, "Sessão duplicada"):
            export_tracknet_v2(
                [
                    ClipSpec("m1", "c1", session1, clip_dir),
                    ClipSpec("m2", "c1", session1, clip_dir),
                ],
                self.out,
                val_matches={"m2"},
                repo_root=self.fake_repo,
            )
        # Two different session files pointing to the same media (same SHA-256)
        session2 = _save_session(
            self.inputs / "s2.marcacao.json",
            source,
            {1: Annotation(((10, 10),), "visible", "manual")},
        )
        with self.assertRaisesRegex(ValueError, "Mídia duplicada"):
            export_tracknet_v2(
                [
                    ClipSpec("m1", "c1", session1, clip_dir),
                    ClipSpec("m2", "c1", session2, clip_dir),
                ],
                self.out,
                val_matches={"m2"},
                repo_root=self.fake_repo,
            )

    def test_v3_val_rejects_mismatched_dimensions_in_same_match(self):
        clip_a, src_a = _make_synthetic_clip(
            self.inputs, "val_a", frame_count=1, size=(64, 36), color=(10, 20, 30)
        )
        clip_b, src_b = _make_synthetic_clip(
            self.inputs, "val_b", frame_count=1, size=(32, 18), color=(10, 20, 31)
        )
        clip_t, src_t = _make_synthetic_clip(
            self.inputs, "train_a", frame_count=1, size=(64, 36), color=(10, 20, 32)
        )
        sa = _save_session(
            self.inputs / "va.json", src_a, {1: Annotation(((10, 10),), "visible", "manual")}
        )
        sb = _save_session(
            self.inputs / "vb.json", src_b, {1: Annotation(((10, 10),), "visible", "manual")}
        )
        st = _save_session(
            self.inputs / "ta.json", src_t, {1: Annotation(((10, 10),), "visible", "manual")}
        )
        with self.assertRaisesRegex(ValueError, "dimensões diferentes"):
            export_tracknet_v3(
                [
                    ClipSpec("m_train", "c1", st, clip_t),
                    ClipSpec("m_val", "c1", sa, clip_a),
                    ClipSpec("m_val", "c2", sb, clip_b),
                ],
                self.out,
                val_matches={"m_val"},
                repo_root=self.fake_repo,
            )

    def test_mapped_network_drive_and_symlink_child_are_refused(self):
        clip_dir, source = _make_synthetic_clip(self.inputs, "net_clip", frame_count=1)
        session_path = _save_session(
            self.inputs / "net.json",
            source,
            {1: Annotation(((10, 10),), "visible", "manual")},
        )
        with (
            patch("src.annotation_tool.tracknet_export.is_local", return_value=False),
            self.assertRaisesRegex(ValueError, "não confiável"),
        ):
            export_tracknet_v2(
                [ClipSpec("m1", "c1", session_path)],
                self.out,
                repo_root=self.fake_repo,
            )
        with (
            patch(
                "src.annotation_tool.tracknet_export._has_symlink_component",
                side_effect=[False, False, True],
            ),
            self.assertRaisesRegex(ValueError, "Pasta de imagens contém link simbólico"),
        ):
            export_tracknet_v2(
                [ClipSpec("m1", "c1", session_path, clip_dir)],
                self.out,
                repo_root=self.fake_repo,
            )

    def test_gaussian_heatmap_black_when_invisible(self):
        heat = gaussian_heatmap((10, 10), 0, 64, 36, 4.0)
        self.assertEqual(heat.shape, (GT_HEIGHT, GT_WIDTH))
        self.assertEqual(int(heat.max()), 0)


if __name__ == "__main__":
    unittest.main()
