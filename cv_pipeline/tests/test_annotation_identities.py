import copy
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from functools import partial
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "src"), str(ROOT / "tests")]

from test_annotation_tool import lost_image, new_window

import identity_metrics
from src.annotation_tool import identities
from src.annotation_tool.frames import Frames
from src.annotation_tool.identities import (
    IdentitySession,
    export_identities,
    ground_truth,
    is_local,
    load_run,
    ta130_pairs,
)
from src.annotation_tool.lock import FileLock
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
    # The foot of box() is at three pixels per metre.
    matrix = [[1 / 3, 0, 0], [0, 1 / 3, 0], [0, 0, 1]]
    calibration = {
        "schema_version": 1,
        "video_sha256": video_sha256,
        "lens": {"width": 320, "height": 180},
        "frames": [
            {
                "frame_index": frame,
                "matrix_undistorted_pixel_to_metre": None if frame in uncalibrated else matrix,
            }
            for frame in range(1, FRAMES + 1)
        ],
    }
    camera = Path(folder, "work", "camera_motion", "camera_calibration.json")
    camera.parent.mkdir()
    camera.write_text(json.dumps(calibration), encoding="utf-8")
    digest = hashlib.sha256(camera.read_bytes()).hexdigest()
    meta = {"video_sha256": video_sha256, "calibration_sha256": digest}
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


def link_folder(link, target):
    """A folder link: a junction on Windows, where a symbolic link needs a privilege."""
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)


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
        changed = {**json.loads(meta.read_text(encoding="utf-8")), "other": 1}
        meta.write_text(json.dumps(changed), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "diferente do registrado"):
            session.attach(self.load())

    def edit(self, name, change):
        path = self.run_folder / name
        data = json.loads(path.read_text(encoding="utf-8"))
        change(data)
        path.write_text(json.dumps(data), encoding="utf-8")

    def assert_invalid(self, reason):
        with self.assertRaisesRegex(ValueError, f"Rastreamento inválido: .*{reason}"):
            self.load()

    def test_a_changed_run_is_refused_before_it_is_parsed(self):
        expected = self.load().sha256
        (self.run_folder / "boxes.json").write_text("{", encoding="utf-8")
        with (
            patch.object(identities, "_parse", side_effect=AssertionError("parsed")),
            self.assertRaisesRegex(ValueError, "diferente do registrado"),
        ):
            load_run(self.run_folder, self.run_folder / "boxes.json", FRAMES, expected=expected)

    def test_limits(self):
        for name, value, reason in (
            ("MAX_FILE_BYTES", 100, "passa de"),
            ("MAX_TOTAL_BYTES", 3000, "os arquivos passam de"),
            ("MAX_FILES", 0, "mais de 0 arquivos"),
            ("MAX_ELEMENTS", 20, "elementos demais"),
            ("MAX_BOXES", 5, "mais de 5 caixas"),
            ("MAX_TRACKS", 1, "lista de IDs"),
        ):
            with self.subTest(name), patch.object(identities, name, value):
                self.assert_invalid(reason)

    def test_rejects_malformed_runs(self):
        batch = "work/batches/batch_000001_000012.json"
        for name, change, reason in (
            (batch, lambda d: d["frames"][0].update(calibrated=1), "calibrated"),
            (batch, lambda d: d["frames"][0].update(tracks={}), "lista de IDs"),
            (batch, lambda d: d.update(frames={}), "lista de quadros"),
            ("boxes.json", lambda d: d.update({"01": d["1"]}), "número inválido"),
            ("boxes.json", lambda d: d.update({"13": d["1"]}), "fora do intervalo"),
        ):
            original = (self.run_folder / name).read_bytes()
            with self.subTest(reason):
                self.edit(name, change)
                self.assert_invalid(reason)
            (self.run_folder / name).write_bytes(original)

    def test_rejects_repeated_keys(self):
        path = self.run_folder / "boxes.json"
        path.write_text('{"1": {}, ' + path.read_text(encoding="utf-8")[1:], encoding="utf-8")
        self.assert_invalid("chave repetida")

    def test_only_regular_files_inside_the_folder_are_read(self):
        batch = self.run_folder / "work" / "batches" / "batch_000001_000012.json"
        content = batch.read_bytes()
        batch.unlink()
        batch.mkdir()
        self.assert_invalid("não é um arquivo comum")
        batch.rmdir()
        outside = self.tmp / "outside.json"
        outside.write_bytes(content)
        try:
            batch.symlink_to(outside)
        except OSError:
            self.skipTest("links need a privilege on this system")
        self.assert_invalid("é um link")

    def test_linked_folders_are_not_followed(self):
        work = self.run_folder / "work"
        for name in ("batches", "camera_motion"):
            with self.subTest(name):
                outside = (work / name).rename(self.tmp / name)
                link_folder(work / name, outside)
                with self.assertRaisesRegex(ValueError, "é um link|Falta a calibração"):
                    self.load()
                os.unlink(work / name)
                outside.rename(work / name)
        outside = self.tmp / "boxes"
        outside.mkdir()
        (self.run_folder / "boxes.json").rename(outside / "a.json")
        link_folder(self.run_folder / "boxes", outside)
        self.assertIsNone(identities.find_boxes(self.run_folder))
        # Choosing the same folder explicitly is allowed.
        load_run(self.run_folder, outside, FRAMES)

    def test_calibration_must_be_of_the_same_video(self):
        meta = json.loads((self.run_folder / "work" / "checkpoint_meta.json").read_text("utf-8"))
        meta["video_sha256"] = "d" * 64
        path = self.run_folder / "work" / "checkpoint_meta.json"
        path.write_text(json.dumps(meta), encoding="utf-8")
        self.assert_invalid("é de outro vídeo")

    def test_one_batch_is_in_memory_at_a_time(self):
        folder = self.run_folder / "work" / "batches"
        whole = json.loads((folder / "batch_000001_000012.json").read_text(encoding="utf-8"))
        for start in range(0, FRAMES, 4):
            part = {"frames": whole["frames"][start : start + 4]}
            (folder / f"batch_{start}.json").write_text(json.dumps(part), encoding="utf-8")
        (folder / "batch_000001_000012.json").unlink()
        steps, parse, people = [], identities._parse, identities._load_people

        def spy_parse(content, name):
            steps.append(name)
            return parse(content, name)

        def spy_people(*args):
            steps.append("frame")
            return people(*args)

        with (
            patch.object(identities, "_parse", spy_parse),
            patch.object(identities, "_load_people", spy_people),
        ):
            self.load()
        expected = [step for i in (0, 4, 8) for step in (f"batch_{i}.json", *["frame"] * 4)]
        self.assertEqual(steps[-15:], expected)

    def test_boxes_must_be_of_the_people_at_the_saved_positions(self):
        def exchange(boxes):
            boxes["3"]["1"], boxes["3"]["2"] = boxes["3"]["2"], boxes["3"]["1"]

        def move(boxes):
            boxes["7"]["3"] = [value + 9 for value in boxes["7"]["3"][:4]]

        original = (self.run_folder / "boxes.json").read_bytes()
        for change, reason in ((exchange, "ID 1 no quadro 3"), (move, "ID 3 no quadro 7")):
            self.edit("boxes.json", change)
            self.assert_invalid(f"{reason} não corresponde")
            (self.run_folder / "boxes.json").write_bytes(original)

    def test_two_close_people_with_exchanged_boxes_are_found(self):
        class Camera:
            @staticmethod
            def entities_to_metre(_frame, boxes):
                return [box[:2] for box in boxes]

        def frame(first, second):
            seen = identities.Observation
            return {
                1: {
                    1: seen("player", 10.0, 10.0, (*first, 99, 99)),
                    2: seen("player", 10.6, 10.0, (*second, 99, 99)),
                }
            }

        identities._check_alignment(frame((10.1, 10), (10.5, 10)), Camera)
        with self.assertRaisesRegex(ValueError, "não corresponde"):
            identities._check_alignment(frame((10.5, 10), (10.1, 10)), Camera)

    def test_needs_the_calibration_of_the_run(self):
        camera = self.run_folder / "work" / "camera_motion" / "camera_calibration.json"
        outside = camera.rename(self.tmp / "calibration.json")
        with self.assertRaisesRegex(ValueError, "Falta a calibração"):
            self.load()
        boxes = self.run_folder / "boxes.json"
        run = load_run(self.run_folder, boxes, FRAMES, outside)
        self.assertEqual(run.calibration_path, str(outside.resolve()))
        outside.write_bytes(outside.read_bytes() + b" ")
        with self.assertRaisesRegex(ValueError, "não é a calibração usada"):
            load_run(self.run_folder, boxes, FRAMES, outside)

    def test_network_and_relative_paths_are_not_followed(self):
        here = self.tmp.resolve()
        self.assertTrue(is_local(str(here / "run")))
        link_folder(here / "link", here / "run")
        self.assertFalse(is_local(str(here / "link")))
        self.assertFalse(is_local(str(here / "link" / "boxes.json")))
        for path in ("", "run", "//server/share", "\\\\server\\share", "\\\\?\\C:\\x", "C:\0"):
            with self.subTest(path):
                self.assertFalse(is_local(path))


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

    @unittest.skipUnless(sys.platform == "win32", "drive letters exist only on Windows")
    def test_a_mapped_network_drive_is_not_followed(self):
        with patch.object(identities.ctypes, "windll") as windll:
            for kind, expected in ((3, True), (4, False), (1, False)):
                windll.kernel32.GetDriveTypeW.return_value = kind
                self.assertIs(is_local(str(self.tmp.resolve())), expected)

    def test_the_segment_limit_is_the_same_when_creating_and_resuming(self):
        session = self.new_session()
        with patch.object(identities, "MAX_SEGMENTS", 2):
            session.add_segment(1, 1)
            session.add_segment(2, 2)
            with self.assertRaisesRegex(ValueError, "já tem 2 trechos"):
                session.add_segment(3, 3)
            path = self.tmp / "session.json"
            session.save(path)
            resumed = IdentitySession.load(path)
            resumed.attach(self.load())
        self.assertEqual(resumed.segments, session.segments)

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

    def test_join_does_not_discard_a_mark_silently(self):
        session = self.marked()
        before = session.marks
        with self.assertRaisesRegex(ValueError, "apagaria a marcação P03"):
            session.join(9, 2)
        self.assertEqual(session.marks, before)
        session.join(9, 2, discard=True)
        self.assertEqual(session.person_at(session.segments[0], 9, 2), "P02")

    def test_protocol_windows(self):
        for start, end, expected in ((1, 120, True), (301, 420, True), (1, 119, False)):
            self.assertIs(IdentitySession.follows_protocol(start, end), expected)
        self.assertFalse(IdentitySession.follows_protocol(2, 121))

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
        path.write_text(original.replace("{", '{"kind": "x",', 1), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "chave repetida"):
            IdentitySession.load(path)
        path.write_text(original, encoding="utf-8")
        for name in ("MAX_FILE_BYTES", "MAX_ELEMENTS", "MAX_SEGMENTS"):
            with (
                self.subTest(name),
                patch.object(identities, name, 0),
                self.assertRaisesRegex(ValueError, "Sessão inválida"),
            ):
                IdentitySession.load(path)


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

    def test_gaps_list_only_misses_between_two_observations(self):
        session = self.new_session()
        session.add_segment(5, 8)  # ID 3 appears in frame 6: the miss in frame 5 is not known
        session.assign(5, 2, "P01")
        session.assign(6, 3, "P02")
        (segment,) = ground_truth(session, 10.0)["segments"]
        self.assertEqual(segment["untracked_gaps"], [])

    def test_a_stretch_that_is_not_a_person_makes_no_outro_pair(self):
        session = self.marked()
        session.assign(9, 2, None)
        session.assign(9, 2, "x")
        session.split(11, 2)
        session.assign(11, 2, "P03")
        document = ta130_pairs(session)
        people = [piece["pessoa"] for piece in document["pedacos"] if piece["id"] == 2]
        self.assertEqual(people, ["P02", "x", "P03"])
        self.assertEqual([pair["ids_depois"] for pair in document["perguntas"]], [[3]])
        session.assign(11, 2, None)
        session.assign(11, 2, "P02")
        pair = ta130_pairs(session)["perguntas"][-1]
        self.assertEqual((pair["antes"], pair["depois"], pair["respostas"]), (8, 11, {"0": "A"}))

    def test_destinations_never_replace_an_input_or_a_session(self):
        session = self.marked()
        outside = self.tmp / "boxes-outside.json"
        outside.write_bytes((self.run_folder / "boxes.json").read_bytes())
        session.attach(load_run(self.run_folder, outside, FRAMES))
        free = self.tmp / "free.json"
        protected = self.tmp / "session.json"
        protected.write_text("{}", encoding="utf-8")
        linked = self.tmp / "linked.json"
        os.link(outside, linked)
        for path in (
            outside,
            linked,
            protected,
            self.run_folder / "gt.json",
            self.tmp / "other.avi.marcacao.json",
            self.tmp / "other.avi.identidades.json",
            self.tmp / "gt.txt",
        ):
            for pair in ((path, free), (free, path)):
                with self.subTest(path.name), self.assertRaises(ValueError):
                    identities.check_destinations(session, pair, [protected])
        identities.check_destinations(session, (free, self.tmp / "b.json"), [protected])
        with self.assertRaises(ValueError):
            export_identities(session, 10.0, free, outside)
        self.assertFalse(free.exists())

    def test_a_failed_write_keeps_both_previous_files(self):
        gt, pairs = self.tmp / "gt.json", self.tmp / "gt.pares.json"
        real = os.replace
        for failing in (gt, pairs):
            for previous in (True, False):
                with self.subTest(failing=failing.name, previous=previous):
                    for path in (gt, pairs):
                        path.unlink(missing_ok=True)
                        if previous:
                            path.write_text(f"old {path.name}", encoding="utf-8")

                    def replace(source, target, failing=failing):
                        if Path(source).name.startswith("novo-") and Path(target) == failing:
                            raise PermissionError(13, "in use")
                        real(source, target)

                    with (
                        patch.object(identities.os, "replace", replace),
                        self.assertRaises(PermissionError),
                    ):
                        export_identities(self.marked(), 10.0, gt, pairs)
                    for path in (gt, pairs):
                        self.assertEqual(path.exists(), previous)
                        if previous:
                            self.assertEqual(path.read_text(encoding="utf-8"), f"old {path.name}")
                    self.assertEqual(list(self.tmp.glob(".gabarito-*")), [])
        export_identities(self.marked(), 10.0, gt, pairs)
        self.assertIn("pedacos", json.loads(pairs.read_text(encoding="utf-8")))

    def test_two_exports_to_the_same_files_do_not_mix(self):
        gt, pairs = self.tmp / "gt.json", self.tmp / "gt.pares.json"
        write, refused = identities._replace_together, []

        def during(files):
            # The other window starts while this one is writing.
            for other in ((gt, pairs), (pairs, self.tmp / "gt.pares.pares.json")):
                with self.assertRaisesRegex(ValueError, "Outra janela está exportando") as error:
                    export_identities(self.marked(), 20.0, *other)
                refused.append(error.exception)
            write(files)

        with patch.object(identities, "_replace_together", during):
            export_identities(self.marked(), 10.0, gt, pairs)
        self.assertEqual(len(refused), 2)
        self.assertEqual(json.loads(gt.read_text("utf-8"))["clip"]["frame_rate"], 10.0)
        export_identities(self.marked(), 20.0, gt, pairs)  # free again
        FileLock(gt, "busy").release()

    def test_files_are_kept_when_they_cannot_be_put_back(self):
        gt, pairs = self.tmp / "gt.json", self.tmp / "gt.pares.json"
        for path in (gt, pairs):
            path.write_text("old", encoding="utf-8")
        real = os.replace

        def replace(source, target):
            if Path(target) == pairs:
                raise PermissionError(13, "in use")
            real(source, target)

        with (
            patch.object(identities.os, "replace", replace),
            self.assertRaisesRegex(OSError, "ficaram em"),
        ):
            export_identities(self.marked(), 10.0, gt, pairs)
        self.assertEqual(gt.read_text(encoding="utf-8"), "old")
        self.assertFalse(pairs.exists())
        (kept,) = self.tmp.glob(".gabarito-*/anterior-gt.pares.json")
        self.assertEqual(kept.read_text(encoding="utf-8"), "old")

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

    def test_nothing_is_marked_without_an_image_on_screen(self):
        app = self.app
        self.whole_clip()
        self.click(TOP)
        self.key("n")
        self.click(BOTTOM)
        self.key("n")
        self.app.go(6)
        track = app.track_near((sum(box(TOP)[::2]) / 2, sum(box(TOP)[1::2]) / 2))
        left, top, sx, sy = app.view
        x1, y1, x2, y2 = box(TOP)
        at = {"x": int(left + (x1 + x2) / 2 * sx), "y": int(top + (y1 + y2) / 2 * sy)}

        def state():
            return app.session.marks, app.session.segments, app.session.excluded

        actions = {
            "shift + click": lambda: app.canvas.event_generate(
                "<ButtonPress-1>", state=0x0001, **at
            ),
            **{name: partial(self.key, name) for name in ("n", "e", "x", "s", "j", "Delete")},
            "remove segment": app.remove_segment,
        }
        for name, action in actions.items():
            app.selected, app.active = track, "P02"
            before = copy.deepcopy(state())
            with (
                self.subTest(name),
                lost_image(app),
                patch("tkinter.messagebox.askyesno", return_value=True) as asked,
            ):
                # First with the old image still on screen, then with the screen already blank.
                for _ in range(2):
                    action()
                    self.assertEqual(state(), before)
                    self.assertIn("O vídeo mudou", app.status.get())
                    self.assertIsNone(app.view)
                asked.assert_not_called()
            app.draw()

    def test_the_gaussian_preview_is_left_to_ball_mode(self):
        self.assertFalse(hasattr(self.app, "sigma_scale"))
        self.app.canvas.focus_force()
        self.app.root.update()
        self.app.canvas.event_generate("<KeyPress-g>")
        self.assertFalse(self.app.show_gaussian.get())
        self.assertNotIn("Gaussiana", self.app.status.get())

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

    def test_joining_asks_before_discarding_a_mark(self):
        self.whole_clip()
        self.click(BOTTOM)
        self.key("n")
        self.app.go(9)
        self.click(THIRD)
        self.key("s")
        name = "src.annotation_tool.identity_app.messagebox.askyesno"
        with patch(name) as asked:
            self.key("j")
        asked.assert_not_called()
        self.key("s")
        self.key("n")
        marks = self.app.session.marks
        with patch(name, return_value=False):
            self.key("j")
        self.assertEqual(self.app.session.marks, marks)
        with patch(name, return_value=True):
            self.key("j")
        self.assertEqual(self.app.person(2), "P01")
        self.errors.assert_not_called()

    def test_a_segment_outside_the_protocol_asks_first(self):
        self.app.stratum.set("Sorteado")
        name = "src.annotation_tool.identity_app.messagebox.askyesno"
        with patch(name, return_value=False):
            self.whole_clip()
        self.assertEqual(self.app.session.segments, [])
        with patch(name, return_value=True):
            self.whole_clip()
        self.assertEqual(self.app.session.segments[0].stratum, "random")

    def test_redrawing_does_not_count_the_pieces_again(self):
        self.whole_clip()
        with patch.object(IdentitySession, "pending", return_value=[]) as pending:
            self.app.draw()
            self.app.step(1)
            pending.assert_not_called()
            self.click(TOP)
            self.key("n")
            pending.assert_called()

    def test_a_second_window_cannot_open_the_same_session(self):
        self.whole_clip()
        self.assertTrue(self.app.flush_save())
        saved = self.app.session_path.read_bytes()
        second = type(self.app)(new_window(self), self.run_folder)
        self.addCleanup(second.close)
        with patch.object(second, "error") as error:
            second.open_source(self.clip)
            second.open_source(None, self.app.session_path)
        self.assertEqual(error.call_count, 2)
        self.assertIn("outra janela", str(error.call_args.args[0]))
        self.assertIsNone(second.session)
        self.assertEqual(self.app.session_path.read_bytes(), saved)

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
