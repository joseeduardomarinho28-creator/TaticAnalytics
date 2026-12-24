import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "src"), str(ROOT / "tests")]

from test_annotation_tool import new_window

import identity_metrics
from src.annotation_tool.frames import Frames
from src.annotation_tool.identities import (
    IdentitySession,
    export_identities,
    ground_truth,
    load_run,
    ta130_pairs,
)
from src.annotation_tool.session import Session

FRAMES = 12
# Two people. The one at the top is ID 1, lost in frame 5, then ID 3. ID 2 follows the one at
# the bottom until frame 8 and jumps to a third person in frame 9.
TOP, BOTTOM, THIRD = (20.0, 10.0), (30.0, 40.0), (70.0, 40.0)


def tracks(frame):
    found = {}
    if frame != 5:
        found[1 if frame < 5 else 3] = TOP
    found[2] = BOTTOM if frame < 9 else THIRD
    return found


def box(position):
    x, y = position
    return [x * 3 - 5, y * 3 - 20, x * 3 + 5, y * 3]


def write_run(folder, video_sha256, *, uncalibrated=()):
    batches = Path(folder, "work", "batches")
    batches.mkdir(parents=True)
    meta = {"video_sha256": video_sha256, "calibration_sha256": "c" * 64}
    Path(folder, "work", "checkpoint_meta.json").write_text(json.dumps(meta), encoding="utf-8")
    frames, boxes = [], {}
    for frame in range(1, FRAMES + 1):
        people = {} if frame in uncalibrated else tracks(frame)
        frames.append(
            {
                "frame_index": frame,
                "calibrated": frame not in uncalibrated,
                "tracks": [
                    {"track_id": 0, "class_name": "ball", "x_metres": 1.0, "y_metres": 1.0},
                    *(
                        {"track_id": i, "class_name": "player", "x_metres": x, "y_metres": y}
                        for i, (x, y) in people.items()
                    ),
                ],
            }
        )
        boxes[str(frame)] = {str(i): [*box(place), 1] for i, place in people.items()}
    Path(batches, "batch_000001_000012.json").write_text(
        json.dumps({"frames": frames}), encoding="utf-8"
    )
    Path(folder, "boxes.json").write_text(json.dumps(boxes), encoding="utf-8")


def write_clip(path):
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 10, (320, 180))
    try:
        for _ in range(FRAMES):
            writer.write(np.full((180, 320, 3), (45, 100, 40), dtype=np.uint8))
    finally:
        writer.release()


def pipeline_tracking():
    """What the pipeline exports for the same run (contract v1, positions only)."""
    return {
        "frames": [
            {
                "frame_id": frame,
                "entities": [
                    {"id": i, "type": "player", "team_id": 1, "x": x, "y": y}
                    for i, (x, y) in tracks(frame).items()
                ],
            }
            for frame in range(1, FRAMES + 1)
        ]
    }


class IdentityCase(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.tmp = Path(temporary.name)
        self.clip = self.tmp / "clip.avi"
        write_clip(self.clip)
        reader = Frames(self.clip)
        self.source = reader.source
        reader.close()
        self.run_folder = self.tmp / "run"
        write_run(self.run_folder, self.source.sha256)

    def load(self):
        return load_run(self.run_folder, self.run_folder / "boxes.json", FRAMES)

    def new_session(self):
        session = IdentitySession(self.source)
        session.attach(self.load())
        return session

    def marked(self):
        session = self.new_session()
        session.add_segment(1, FRAMES, "random")
        session.assign(1, 1, "P01")
        session.assign(6, 3, "P01")
        session.split(9, 2)
        session.assign(1, 2, "P02")
        session.assign(9, 2, "P03")
        return session


class RunTests(IdentityCase):
    def test_reads_people_with_boxes_and_metres(self):
        run = self.load()
        self.assertEqual(run.tracks(1, FRAMES)[1], [1, 2, 3, 4])
        self.assertNotIn(0, run.frames[1])
        seen = run.frames[1][1]
        self.assertEqual(((seen.x, seen.y), list(seen.box)), (TOP, box(TOP)))

    def test_boxes_may_be_split_in_a_folder(self):
        whole = json.loads((self.run_folder / "boxes.json").read_text(encoding="utf-8"))
        folder = self.run_folder / "boxes"
        folder.mkdir()
        for name, frames in (("a", range(1, 6)), ("b", range(6, FRAMES + 1))):
            part = {str(frame): whole[str(frame)] for frame in frames}
            (folder / f"{name}.json").write_text(json.dumps(part), encoding="utf-8")
        run = load_run(self.run_folder, folder, FRAMES)
        self.assertEqual(run.frames, self.load().frames)

    def test_rejects_invalid_boxes(self):
        path = self.run_folder / "boxes.json"
        original = json.loads(path.read_text(encoding="utf-8"))
        for value in (None, [1, 2, 3], [5, 5, 5, 9], [1, 2, float("nan"), 9], ["1", 2, 3, 4]):
            with self.subTest(value=value):
                changed = {**original, "1": {**original["1"], "1": value}}
                path.write_text(json.dumps(changed), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "Rastreamento inválido"):
                    self.load()
        for content in ("[]", "{", "[" * 100_000):
            with self.subTest(content=content[:3]):
                path.write_text(content, encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "Rastreamento inválido"):
                    self.load()

    def test_rejects_boxes_of_another_run(self):
        path = self.run_folder / "boxes.json"
        boxes = json.loads(path.read_text(encoding="utf-8"))
        del boxes["7"]["3"]
        path.write_text(json.dumps(boxes), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "ID 3 no quadro 7 não tem caixa"):
            self.load()

    def test_rejects_another_video_and_a_changed_run(self):
        session = self.marked()
        write_run(self.tmp / "other", "d" * 64)
        other = load_run(self.tmp / "other", self.tmp / "other" / "boxes.json", FRAMES)
        with self.assertRaisesRegex(ValueError, "outro vídeo"):
            session.attach(other)
        meta = self.run_folder / "work" / "checkpoint_meta.json"
        changed = {"video_sha256": self.source.sha256, "calibration_sha256": "e" * 64}
        meta.write_text(json.dumps(changed), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "diferente do registrado"):
            session.attach(self.load())


class MarkTests(IdentityCase):
    def test_segments_do_not_overlap_or_cover_frames_without_calibration(self):
        write_run(self.tmp / "gap", self.source.sha256, uncalibrated=(6,))
        session = IdentitySession(self.source)
        session.attach(load_run(self.tmp / "gap", self.tmp / "gap" / "boxes.json", FRAMES))
        with self.assertRaisesRegex(ValueError, "quadro 6"):
            session.add_segment(1, 8)
        session.add_segment(1, 5)
        with self.assertRaisesRegex(ValueError, "cruza"):
            session.add_segment(5, 5)
        with self.assertRaises(ValueError):
            session.add_segment(9, 8)
        self.assertEqual([(s.start, s.end) for s in session.segments], [(1, 5)])

    def test_marking_needs_a_segment_and_never_overwrites(self):
        session = self.new_session()
        with self.assertRaisesRegex(ValueError, "fora dos trechos"):
            session.assign(1, 1, "P01")
        session.add_segment(1, FRAMES)
        session.assign(1, 1, "P01")
        with self.assertRaisesRegex(ValueError, "já está marcado"):
            session.assign(1, 1, "P02")
        session.assign(1, 1, None)
        session.assign(1, 1, "P02")
        self.assertEqual(session.person_at(session.segments[0], 4, 1), "P02")

    def test_one_person_cannot_be_in_two_places(self):
        session = self.new_session()
        session.add_segment(1, FRAMES)
        session.assign(1, 1, "P01")
        with self.assertRaisesRegex(ValueError, "P01 já está no ID 1 no quadro 1"):
            session.assign(1, 2, "P01")
        self.assertIsNone(session.person_at(session.segments[0], 1, 2))

    def test_split_and_join(self):
        session = self.new_session()
        segment = session.add_segment(1, FRAMES)
        session.assign(1, 2, "P01")
        with self.assertRaises(ValueError):
            session.split(1, 2)
        session.split(9, 2)
        self.assertEqual(session.person_at(segment, 8, 2), "P01")
        self.assertIsNone(session.person_at(segment, 9, 2))
        with self.assertRaises(ValueError):
            session.join(8, 2)
        session.join(9, 2)
        self.assertEqual(session.person_at(segment, 9, 2), "P01")

    def test_next_pending_starts_with_the_current_frame_and_wraps(self):
        session = self.new_session()
        session.add_segment(1, FRAMES)
        self.assertEqual(session.next_pending(2), (2, 1))
        self.assertEqual(session.next_pending(2, 1), (2, 2))
        self.assertEqual(session.next_pending(2, 2), (6, 3))
        self.assertEqual(session.next_pending(12, 3), (1, 1))
        self.assertIsNone(self.marked().next_pending(1))

    def test_removing_a_segment_removes_only_its_marks(self):
        session = self.new_session()
        first = session.add_segment(1, 4)
        second = session.add_segment(6, 8)
        session.assign(1, 2, "P01")
        session.assign(6, 2, "P02")
        session.remove_segment(first)
        self.assertEqual(session.segments, [second])
        self.assertEqual(list(session.marks), [(second.id, 2)])

    def test_save_and_resume(self):
        session = self.marked()
        session.current_frame, session.stratum_seed = 9, 7
        path = self.tmp / "s.identidades.json"
        session.snapshot().save(path)
        resumed = IdentitySession.load(path)
        resumed.attach(self.load())
        self.assertEqual(resumed, session)
        self.assertEqual(ta130_pairs(resumed), ta130_pairs(session))

    def test_modes_reject_the_session_of_each_other(self):
        path = self.tmp / "session.json"
        self.marked().save(path)
        with self.assertRaisesRegex(ValueError, "Sessão inválida"):
            Session.load(path)
        Session(self.source).save(path)
        with self.assertRaisesRegex(ValueError, "Sessão inválida"):
            IdentitySession.load(path)

    def test_rejects_tampered_sessions(self):
        path = self.tmp / "session.json"
        self.marked().save(path)
        original = path.read_text(encoding="utf-8")
        changes = {
            "person": lambda d: d["marks"][0]["pieces"][0].update(person="<b>"),
            "same person twice": lambda d: d["marks"][2]["pieces"][0].update(person="P01"),
            "unknown segment": lambda d: d["marks"][0].update(segment=9),
            "unknown track": lambda d: d["marks"][0].update(track_id=99),
            "cut start": lambda d: d["marks"][0]["pieces"][0].update(start=2),
            "no pieces": lambda d: d["marks"][0].update(pieces=[]),
            "segment end": lambda d: d["segments"][0].update(end=99),
            "stratum": lambda d: d["segments"][0].update(stratum=[]),
        }
        for name, change in changes.items():
            with self.subTest(name):
                data = json.loads(original)
                change(data)
                path.write_text(json.dumps(data), encoding="utf-8")
                with self.assertRaises(ValueError):
                    IdentitySession.load(path).attach(self.load())


class ExportTests(IdentityCase):
    def test_evaluator_reads_the_exported_file_and_finds_the_marked_errors(self):
        gt, pairs = self.tmp / "gt.json", self.tmp / "gt.pares.json"
        export_identities(self.marked(), 10.0, gt, pairs)
        tracking, output = self.tmp / "tracking.json", self.tmp / "metrics.json"
        tracking.write_text(json.dumps(pipeline_tracking()), encoding="utf-8")
        command = [sys.executable, ROOT / "src" / "identity_metrics.py"]
        command += ["--gt", gt, "--tracking", tracking, "--output", output, "--min-frames", "2"]
        done = subprocess.run(command, capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        report = json.loads(output.read_text(encoding="utf-8"))["strata"]["random"]
        flat = json.dumps(report)
        for expected in ('"IDSW": 1', '"id_transfers": 1', '"false_merge_ids": 1', '"FN": 0'):
            self.assertIn(expected, flat)
        self.assertIn('"FP": 0', flat)

    def test_perfect_tracker_scores_one(self):
        truth = identity_metrics.parse_ground_truth(ground_truth(self.marked(), 10.0))
        perfect = identity_metrics.tracking_from_ground_truth(truth)
        report = identity_metrics.evaluate(truth, perfect)["strata"]["random"]
        self.assertIn('"IDF1": 1.0', json.dumps(report))

    def test_lost_frames_are_listed_and_not_filled(self):
        (segment,) = ground_truth(self.marked(), 10.0)["segments"]
        self.assertEqual(
            segment["untracked_gaps"], [{"gt_id": "P01", "start_frame": 5, "end_frame": 5}]
        )
        self.assertEqual([e["gt_id"] for e in segment["frames"][4]["entities"]], ["P02"])

    def test_not_a_person_is_left_out(self):
        session = self.marked()
        session.assign(9, 2, None)
        session.assign(9, 2, "x")
        (segment,) = ground_truth(session, 10.0)["segments"]
        self.assertEqual([e["gt_id"] for e in segment["frames"][9]["entities"]], ["P01"])

    def test_only_complete_segments_are_exported(self):
        session = self.new_session()
        session.add_segment(1, 4)
        session.add_segment(6, 8)
        with self.assertRaisesRegex(ValueError, "Nenhum trecho"):
            ground_truth(session, 10.0)
        session.assign(1, 1, "P01")
        session.assign(1, 2, "P02")
        self.assertEqual(len(ground_truth(session, 10.0)["segments"]), 1)
        self.assertEqual(len(ta130_pairs(session)["pedacos"]), 2)

    def test_ta130_pairs(self):
        self.assertEqual(
            ta130_pairs(self.marked()),
            {
                "pedacos": [
                    {"id": 1, "f0": 1, "f1": 4, "pessoa": "P01"},
                    {"id": 2, "f0": 1, "f1": 8, "pessoa": "P02"},
                    {"id": 3, "f0": 6, "f1": 12, "pessoa": "P01"},
                    {"id": 2, "f0": 9, "f1": 12, "pessoa": "P03"},
                ],
                "perguntas": [
                    {
                        "n": 1,
                        "choques": [],
                        "antes": 4,
                        "depois": 6,
                        "ids_antes": [1],
                        "ids_depois": [3],
                        "respostas": {"0": "A"},
                    },
                    {
                        "n": 2,
                        "choques": [],
                        "antes": 8,
                        "depois": 9,
                        "ids_antes": [2],
                        "ids_depois": [2],
                        "respostas": {"0": "outro"},
                    },
                ],
            },
        )


class IdentityAppTest(IdentityCase):
    def setUp(self):
        super().setUp()
        self.root = new_window(self)
        from src.annotation_tool.identity_app import IdentityApp

        self.app = IdentityApp(self.root, self.run_folder)
        self.addCleanup(self.app.close)
        self.root.update()
        self.app.open_source(self.clip)
        self.root.update()
        errors = patch.object(self.app, "error")
        self.errors = errors.start()
        self.addCleanup(errors.stop)

    def click(self, position, state=0):
        left, top, sx, sy = self.app.view
        x1, y1, x2, y2 = box(position)
        at = {"x": int(left + (x1 + x2) / 2 * sx), "y": int(top + (y1 + y2) / 2 * sy)}
        self.app.canvas.event_generate("<ButtonPress-1>", state=state, **at)
        self.app.canvas.event_generate("<ButtonRelease-1>", state=state, **at)

    def key(self, key, state=0):
        self.app.canvas.focus_force()
        self.root.update()
        self.app.canvas.event_generate(f"<KeyPress-{key}>", state=state)

    def whole_clip(self):
        self.key("i")
        self.app.go(FRAMES)
        self.key("f")
        self.app.go(1)

    def test_mark_save_resume_and_export(self):
        self.whole_clip()
        self.click(TOP)
        self.key("n")
        self.app.go(6)
        self.assertIsNone(self.app.selected)
        self.click(TOP, state=0x0001)
        self.click(BOTTOM)
        self.key("n")
        self.app.go(9)
        self.click(THIRD)
        self.key("s")
        self.key("n")
        self.errors.assert_not_called()
        self.assertTrue(self.app.flush_save())
        self.app.open_source(None, self.app.session_path)
        self.assertEqual(self.app.session_path.name, "clip.avi.identidades.json")
        self.assertEqual(self.app.session.marks, self.marked().marks)
        target = self.tmp / "gt.json"
        name = "src.annotation_tool.identity_app."
        with (
            patch(name + "filedialog.asksaveasfilename", return_value=str(target)),
            patch(name + "messagebox.showinfo"),
        ):
            self.app.export()
        self.assertEqual(len(identity_metrics.load_ground_truth(target).segments), 1)
        self.assertTrue((self.tmp / "gt.pares.json").is_file())
        self.assertFalse(self.clip.with_name("clip.avi.marcacao.json").exists())

    def test_selecting_changes_nothing_and_changing_frame_clears_it(self):
        self.whole_clip()
        self.click(TOP)
        self.assertEqual((self.app.selected, self.app.session.marks), (1, {}))
        self.app.step(1)
        self.assertIsNone(self.app.selected)
        self.key("n")
        self.key("Delete")
        self.assertEqual(self.app.session.marks, {})

    def test_delete_removes_only_the_selected_mark_and_ctrl_delete_nothing(self):
        self.whole_clip()
        for place in (TOP, BOTTOM):
            self.click(place)
            self.key("n")
        self.key("Delete", state=0x0004)
        people = self.app.session.people_at(self.app.session.segments[0], 1)
        self.assertEqual(people, {1: "P01", 2: "P02"})
        self.key("Delete")
        people = self.app.session.people_at(self.app.session.segments[0], 1)
        self.assertEqual(people, {1: "P01"})

    def test_shift_click_does_not_replace_a_mark(self):
        self.whole_clip()
        for place in (TOP, BOTTOM):
            self.click(place)
            self.key("n")
        self.click(TOP, state=0x0001)
        self.errors.assert_called_once()
        self.assertEqual(self.app.active, "P02")

    def test_keys_stay_in_the_text_field(self):
        self.whole_clip()
        self.click(TOP)
        self.app.jump_entry.focus_force()
        self.root.update()
        self.app.jump_entry.event_generate("<KeyPress-n>")
        self.assertEqual(self.app.session.marks, {})

    def test_removing_a_segment_asks_first(self):
        self.whole_clip()
        name = "src.annotation_tool.identity_app.messagebox.askyesno"
        with patch(name, return_value=False):
            self.app.remove_segment()
        self.assertEqual(len(self.app.session.segments), 1)
        with patch(name, return_value=True):
            self.app.remove_segment()
        self.assertEqual(self.app.session.segments, [])


if __name__ == "__main__":
    unittest.main()
