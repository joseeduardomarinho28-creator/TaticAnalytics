import copy
import json
import subprocess
import sys
import unittest
from functools import partial
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "src"), str(ROOT / "tests")]

import test_annotation_identities as base
from test_annotation_tool import lost_image, new_window

import identity_metrics
from src.annotation_tool import identities, independent
from src.annotation_tool.identities import IdentitySession, ground_truth
from src.annotation_tool.independent import (
    IndependentSession,
    Mark,
    export_independent,
    independent_truth,
)
from src.annotation_tool.session import Session

FRAMES, STEP = base.FRAMES, 5  # samples of the whole clip: 1, 6, 11
TOP, BOTTOM = (60, 30), (90, 120)  # pixels; three pixels are one metre


class IndependentCase(base.IdentityCase):
    def setUp(self):
        super().setUp()
        camera = self.run_folder / "work" / "camera_motion" / "camera_calibration.json"
        # Away from the run: this option must work with no tracking at all.
        self.calibration = camera.rename(self.tmp / "camera.json")

    def new_session(self, step=STEP):
        session = IndependentSession(self.source)
        session.attach(self.calibration)
        session.set_step(step)
        return session

    def marked(self):
        session = self.new_session()
        segment = session.add_segment(1, FRAMES, "random")
        for frame in (1, 6, 11):
            session.place(frame, "P01", "visible", TOP)
        session.place(1, "P02", "visible", BOTTOM)
        session.place(6, "P02", "occluded", BOTTOM)
        session.absent_in_pending(segment, "P02")
        session.confirm(segment)
        return session

    def change_calibration(self, change):
        data = json.loads(self.calibration.read_text(encoding="utf-8"))
        change(data)
        self.calibration.write_text(json.dumps(data), encoding="utf-8")


class SessionTests(IndependentCase):
    def test_position_is_what_the_pipeline_would_export(self):
        session = self.new_session()
        self.assertEqual(session.metres(1, TOP), (20.17, 10.17))
        self.assertEqual(session.metres(1, (318, 30)), (105.0, 10.17))  # moved to the line
        x, y = session.pixel(1, (20.17, 10.17))
        self.assertAlmostEqual(x, 60.5, delta=0.05)
        self.assertAlmostEqual(y, 30.5, delta=0.05)
        self.change_calibration(
            lambda d: [
                f.update(matrix_undistorted_pixel_to_metre=[[1, 0, 0], [0, 1, 0], [0, 0, 1]])
                for f in d["frames"]
            ]
        )
        session = self.new_session()
        session.add_segment(1, FRAMES)
        with self.assertRaisesRegex(ValueError, "fora do campo"):
            session.place(1, "P01", "visible", (200, 30))

    def test_only_samples_are_marked_and_the_step_is_fixed(self):
        session = self.new_session()
        session.add_segment(2, FRAMES)
        self.assertEqual(list(session.samples(session.segments[0])), [2, 7, 12])
        for frame in (1, 3):
            with self.assertRaisesRegex(ValueError, "não é uma amostra"):
                session.place(frame, "P01", "visible", TOP)
        with self.assertRaisesRegex(ValueError, "fixo"):
            session.set_step(2)

    def test_nothing_is_confirmed_while_an_answer_is_missing(self):
        session = self.new_session()
        segment = session.add_segment(1, FRAMES)
        session.place(1, "P01", "visible", TOP)
        self.assertEqual(session.pending(segment), [(6, "P01"), (11, "P01")])
        with self.assertRaisesRegex(ValueError, "Faltam 2"):
            session.confirm(segment)
        with self.assertRaisesRegex(ValueError, "Nenhum trecho"):
            independent_truth(session, 10.0)
        session.absent_in_pending(segment, "P01")
        session.confirm(segment)
        for change in (
            lambda: session.place(1, "P02", "absent"),
            lambda: session.erase(1, "P01"),
            lambda: session.erase_person(segment, "P01"),
        ):
            session.confirmed = frozenset({segment.id})
            change()
            self.assertEqual(session.confirmed, frozenset())

    def test_uncalibrated_windows_are_refused_or_recorded(self):
        def lose(data):
            data["frames"][2]["matrix_undistorted_pixel_to_metre"] = None

        self.change_calibration(lose)
        session = self.new_session()
        with self.assertRaisesRegex(ValueError, "quadro 3 não tem calibração"):
            session.add_segment(1, FRAMES)  # frame 3 is not a sample, and still counts
        with self.assertRaisesRegex(ValueError, "janela do protocolo"):
            session.exclude_window(1, FRAMES, "random")
        with patch.object(identities, "PROTOCOL_WINDOW", 4):
            session.exclude_window(1, 4, "hard")
            with self.assertRaisesRegex(ValueError, "não pode ser encurtada"):
                session.add_segment(4, 8)
            segment = session.add_segment(5, 8)
            session.confirm(segment)
            path = self.tmp / "s.json"
            session.save(path)
            resumed = IndependentSession.load(path)
            resumed.attach(self.calibration)
            self.assertEqual(resumed, session)
            data = json.loads(path.read_text(encoding="utf-8"))
            data["excluded_windows"][0]["first_bad_frame"] = 2
            path.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "motivo"):
                IndependentSession.load(path).attach(self.calibration)
        (window,) = independent_truth(session, 10.0)["evaluation"]["excluded_windows"]
        self.assertEqual((window["reason"], window["first_bad_frame"]), ("calibration", 3))

    def test_save_and_resume(self):
        session, path = self.marked(), self.tmp / "s.json"
        session.snapshot().save(path)
        resumed = IndependentSession.load(path)
        resumed.attach(self.calibration)
        self.assertEqual(resumed, session)
        self.assertEqual(json.loads(path.read_text("utf-8"))["mode"], "independent")

    def test_a_snapshot_does_not_follow_later_marks(self):
        session = self.marked()
        snapshot = session.snapshot()
        session.place(1, "P03", "absent")
        self.assertNotIn((1, "P03"), snapshot.marks)

    def test_calibration_must_be_the_recorded_one(self):
        session = self.marked()
        self.change_calibration(lambda d: d.update(note=1))
        with self.assertRaisesRegex(ValueError, "diferente da registrada"):
            session.attach(self.calibration)
        for change, reason in (
            (lambda d: d["lens"].update(width=640), "outro tamanho"),
            (lambda d: d.update(video_sha256="d" * 64), "outro vídeo"),
            (lambda d: d.update(frames={}), "Calibração inválida"),
        ):
            self.change_calibration(change)
            with self.subTest(reason), self.assertRaisesRegex(ValueError, reason):
                IndependentSession(self.source).attach(self.calibration)

    def test_rejects_tampered_sessions(self):
        path = self.tmp / "s.json"
        self.marked().save(path)
        original = path.read_text(encoding="utf-8")
        for name, change in {
            "frame that is not a sample": lambda d: d["marks"][0].update(frame=2),
            "point outside the image": lambda d: d["marks"][0].update(point=[999, 1]),
            "point as text": lambda d: d["marks"][0].update(point=["1", 1]),
            "absent with a point": lambda d: d["marks"][0].update(state="absent"),
            "visible without a point": lambda d: d["marks"][0].update(point=None),
            "state": lambda d: d["marks"][0].update(state="guessed"),
            "person": lambda d: d["marks"][0].update(person="<b>"),
            "person list": lambda d: d["marks"][0].update(person=[]),
            "repeated": lambda d: d["marks"].append(d["marks"][0]),
            "confirmed with a missing answer": lambda d: d["marks"].pop(),
            "confirmed segment that does not exist": lambda d: d.update(confirmed=[7]),
            "step": lambda d: d.update(sample_step=0),
            "other step": lambda d: d.update(sample_step=3),
            "calibration": lambda d: d["calibration"].update(sha256="x"),
        }.items():
            with self.subTest(name):
                data = json.loads(original)
                change(data)
                path.write_text(json.dumps(data), encoding="utf-8")
                with self.assertRaises(ValueError):
                    IndependentSession.load(path).attach(self.calibration)
        path.write_text(original, encoding="utf-8")
        with (
            patch.object(independent, "MAX_MARKS", 2),
            self.assertRaisesRegex(ValueError, "máximo"),
        ):
            IndependentSession.load(path).attach(self.calibration)


class ModeTests(IndependentCase):
    def conditioned(self):
        session = IdentitySession(self.source)
        boxes = self.run_folder / "boxes.json"
        session.attach(identities.load_run(self.run_folder, boxes, FRAMES, self.calibration))
        session.add_segment(1, 4, "random")
        session.assign(1, 1, "P01")
        session.assign(1, 2, "P02")
        return session

    def test_one_option_never_opens_as_the_other(self):
        path = self.tmp / "s.json"
        self.marked().save(path)
        with self.assertRaisesRegex(ValueError, "marcação independente.*não pode ser convertida"):
            IdentitySession.load(path)
        self.conditioned().save(path)
        with self.assertRaisesRegex(ValueError, "condicionada.*não pode ser convertida"):
            IndependentSession.load(path)
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(data["mode"], "conditioned")
        path.write_text(json.dumps({**data, "mode": "independent"}), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "não corresponde"):
            IdentitySession.load(path)

    def test_sessions_from_before_the_modes_open_as_conditioned(self):
        path, session = self.tmp / "s.json", self.conditioned()
        session.save(path)
        data = json.loads(path.read_text(encoding="utf-8"))
        del data["mode"], data["excluded_windows"]
        path.write_text(json.dumps(data), encoding="utf-8")
        self.assertEqual(IdentitySession.load(path), session)
        self.assertEqual(ground_truth(session, 10.0)["evaluation"]["mode"], "conditioned")

    def test_unfinished_segments_are_declared(self):
        session = self.conditioned()
        session.add_segment(6, 8, "hard")
        document = ground_truth(session, 10.0)
        self.assertEqual(
            document["evaluation"]["excluded_windows"],
            [
                {
                    "start_frame": 6,
                    "end_frame": 8,
                    "stratum": "hard",
                    "reason": "unfinished",
                    "first_bad_frame": None,
                }
            ],
        )
        identity_metrics.parse_ground_truth(document)

    def test_a_frame_without_people_is_not_a_calibration_failure(self):
        path = self.run_folder / "work" / "batches" / "batch_000001_000012.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["frames"][4]["tracks"] = []
        data["frames"][5]["calibrated"] = False
        path.write_text(json.dumps(data), encoding="utf-8")
        session = self.conditioned()
        self.assertEqual(session.first_bad(1, FRAMES), (5, "people"))
        self.assertEqual(session.first_bad(6, FRAMES), (6, "calibration"))


class ExportTests(IndependentCase):
    def test_only_the_clicked_samples_are_written(self):
        document = independent_truth(self.marked(), 10.0)
        self.assertEqual(document["evaluation"]["sample_step"], STEP)
        (segment,) = document["segments"]
        self.assertEqual([f["frame_id"] for f in segment["frames"]], [1, 6, 11])
        states = [[(e["gt_id"], e["state"]) for e in f["entities"]] for f in segment["frames"]]
        self.assertEqual(
            states,
            [
                [("P01", "visible"), ("P02", "visible")],
                [("P01", "visible"), ("P02", "occluded")],
                [("P01", "visible")],
            ],
        )
        self.assertNotIn("tracking_sha256", document["clip"])

    def test_the_evaluator_reads_it_and_declares_the_condition(self):
        gt, tracking, output = (self.tmp / f"{n}.json" for n in ("gt", "tracking", "metrics"))
        export_independent(self.marked(), 10.0, gt)
        tracking.write_text(json.dumps(base.pipeline_tracking()), encoding="utf-8")
        command = [sys.executable, ROOT / "src" / "identity_metrics.py", "--gt", gt]
        command += ["--tracking", tracking, "--output", output]
        done = subprocess.run(command, capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("Condition: INDEPENDENT", done.stdout)
        self.assertIn("1 of every 5 frames", done.stdout)
        result = json.loads(output.read_text(encoding="utf-8"))
        report = result["strata"]["random"]
        self.assertEqual(report["frames"], 3)
        # P01 is ID 1 and then ID 3. ID 2 is where P02 was marked as absent in frame 11: an error.
        counts = {key: report["CLEAR"][key] for key in ("TP", "FN", "FP", "IDSW")}
        self.assertEqual(counts, {"TP": 4, "FN": 0, "FP": 1, "IDSW": 1})

    def test_inputs_and_sessions_are_not_replaced(self):
        session = self.marked()
        for path in (self.calibration, self.clip, self.tmp / "a.avi.independente.json"):
            with self.subTest(path.name), self.assertRaises(ValueError):
                export_independent(session, 10.0, path)

    def test_a_session_with_another_name_is_not_replaced(self):
        session, path = self.marked(), self.tmp / "backup.json"
        ball = Session(self.source)
        for other in (self.marked(), IdentitySession(self.source), ball):
            other.save(path)
            saved = path.read_bytes()
            with self.assertRaisesRegex(ValueError, "é uma sessão"):
                export_independent(session, 10.0, path)
            self.assertEqual(path.read_bytes(), saved)
        with (
            patch.object(identities, "MAX_FILE_BYTES", 10),
            self.assertRaisesRegex(ValueError, "Não dá para conferir"),
        ):
            export_independent(session, 10.0, path)
        self.assertEqual(path.read_bytes(), saved)
        path.write_text("not a session", encoding="utf-8")
        for _ in range(2):  # the second one replaces a previous export
            export_independent(session, 10.0, path)
        identity_metrics.load_ground_truth(path)


class IndependentAppTest(IndependentCase):
    def setUp(self):
        super().setUp()
        self.root = new_window(self)
        from src.annotation_tool.independent_app import IndependentApp

        self.app = IndependentApp(self.root, self.calibration)
        self.addCleanup(self.app.close)
        self.root.update()
        self.app.open_source(self.clip)
        self.root.update()
        errors = patch.object(self.app, "error")
        self.errors = errors.start()
        self.addCleanup(errors.stop)
        self.app.session.set_step(STEP)
        self.key("i")
        self.app.go(FRAMES)
        self.key("f")
        self.app.go(1)

    def click(self, point, button=1):
        left, top, sx, sy = self.app.view
        at = {"x": round(left + (point[0] + 0.5) * sx), "y": round(top + (point[1] + 0.5) * sy)}
        self.app.canvas.event_generate(f"<ButtonPress-{button}>", **at)
        self.app.canvas.event_generate(f"<ButtonRelease-{button}>", **at)

    def key(self, key):
        self.app.canvas.focus_force()
        self.root.update()
        self.app.canvas.event_generate(f"<KeyPress-{key}>")

    def test_nothing_is_marked_without_an_image_on_screen(self):
        app, session = self.app, self.app.session
        self.click(TOP)
        app.go(1)
        left, top, sx, sy = app.view
        at = {"x": round(left + (BOTTOM[0] + 0.5) * sx), "y": round(top + (BOTTOM[1] + 0.5) * sy)}

        def state():
            return session.marks, session.segments, session.confirmed, session.excluded

        def segment():
            app.segment_start = 1
            app.end_segment()

        actions = {
            "click": lambda: app.canvas.event_generate("<ButtonPress-1>", **at),
            "right click": lambda: app.canvas.event_generate("<Button-3>", **at),
            **{name: partial(self.key, name) for name in ("x", "z", "c", "Delete")},
            "erase person": app.erase_person,
            "remove segment": app.remove_segment,
            "new segment": segment,
            "step": lambda: app.change(session.set_step, 2),
        }
        for name, action in actions.items():
            app.active = "P01"
            before = copy.deepcopy(state())
            with (
                self.subTest(name),
                lost_image(app),
                patch.object(type(session), "pending", return_value=[]),
                patch("tkinter.messagebox.askyesno", return_value=True) as asked,
            ):
                # First with the old image still on screen, then with the screen already blank.
                for _ in range(2):
                    action()
                    self.assertEqual(state(), before)
                    self.assertIn("O vídeo mudou", app.status.get())
                    self.assertIsNone(app.view)
                asked.assert_not_called()
            app.segment_start = None
            app.draw()

    def test_one_click_per_person_and_sample(self):
        for place in (TOP, BOTTOM):
            for frame in (1, 6, 11):
                self.assertEqual(self.app.session.current_frame, frame)
                self.click(place)
        self.assertEqual(self.app.session.current_frame, 1)
        self.assertIsNone(self.app.active)
        people = self.app.session.people(self.app.session.segments[0])
        self.assertEqual(
            {p: sorted(m) for p, m in people.items()}, {"P01": [1, 6, 11], "P02": [1, 6, 11]}
        )
        name = "src.annotation_tool.independent_app."
        with patch(name + "messagebox.askyesno", return_value=True):
            self.key("c")
        self.assertEqual(len(self.app.session.confirmed), 1)
        self.assertTrue(self.app.flush_save())
        marks = self.app.session.marks
        self.app.open_source(None, self.app.session_path)
        self.assertEqual(self.app.session_path.name, "clip.avi.independente.json")
        self.assertEqual(self.app.session.marks, marks)
        target = self.tmp / "gt.json"
        with (
            patch(name + "filedialog.asksaveasfilename", return_value=str(target)),
            patch(name + "messagebox.showinfo"),
        ):
            self.app.export()
        self.errors.assert_not_called()
        self.assertEqual(len(identity_metrics.load_ground_truth(target).segments), 1)

    def test_occluded_absent_and_corrections(self):
        self.click(TOP)
        self.click(BOTTOM, button=3)
        self.key("x")
        marks = self.app.session.marks
        self.assertEqual([marks[f, "P01"].state for f in (1, 6, 11)], list(independent.STATES))
        self.click(TOP)  # nobody is active: picks the mark instead of making a new person
        self.assertEqual((self.app.active, len(marks)), ("P01", 3))
        self.click(BOTTOM)  # a correction stays in the frame
        self.assertEqual(self.app.session.current_frame, 1)
        self.assertEqual(marks[1, "P01"].state, "visible")
        self.assertGreater(marks[1, "P01"].point[1], 100)
        self.key("Delete")
        self.assertNotIn((1, "P01"), marks)
        self.key("w")
        self.assertEqual(self.app.active, "P01")

    def test_someone_who_leaves_needs_one_key(self):
        self.click(TOP)
        self.key("z")
        self.assertEqual(self.app.session.pending(self.app.session.segments[0]), [])
        self.assertEqual(self.app.session.marks[11, "P01"], Mark("absent"))

    def test_frames_that_are_not_samples_get_no_mark(self):
        self.app.go(3)
        self.click(TOP)
        self.assertEqual(self.app.session.marks, {})
        self.assertIn("NÃO é amostra", self.app.status.get())
        self.key("e")
        self.assertEqual(self.app.session.current_frame, 6)

    def test_the_window_reads_no_tracking(self):
        with patch.object(identities, "load_run", side_effect=AssertionError("tracking read")):
            self.click(TOP)
            self.app.open_source(self.clip)
        self.assertFalse(hasattr(self.app.session, "run"))
        self.errors.assert_not_called()

    def test_a_drawn_window_that_cannot_be_marked_is_recorded(self):
        session = self.app.session
        session.remove_segment(session.segments[0])
        self.app.stratum.set("Sorteado")
        name = "src.annotation_tool.segment_app.messagebox.askyesno"
        with (
            patch.object(identities, "PROTOCOL_WINDOW", FRAMES),
            patch.object(session, "first_bad", return_value=(4, "calibration")),
        ):
            for answer in (False, True):
                self.app.go(1)
                self.key("i")
                self.app.go(FRAMES)
                with patch(name, return_value=answer):
                    self.key("f")
                self.assertEqual(len(session.excluded), int(answer))
        self.assertEqual(session.segments, [])


if __name__ == "__main__":
    unittest.main()
