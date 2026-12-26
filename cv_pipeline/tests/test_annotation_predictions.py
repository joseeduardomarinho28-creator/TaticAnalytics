"""Predicted points from a CSV, the source list, and the jump by file number (TA-242)."""

import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path
from time import monotonic
from unittest.mock import Mock, patch

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from test_annotation_tool import new_window

from src.annotation_tool.exporters import export
from src.annotation_tool.frames import Frames
from src.annotation_tool.identities import IdentitySession
from src.annotation_tool.predictions import apply_predictions, read_predictions
from src.annotation_tool.session import Annotation, MaskRect, Session, Source
from src.annotation_tool.tracknet_export import ClipSpec, export_tracknet_v2, export_tracknet_v3


def session(frames=10, width=20, height=10):
    return Session(Source("video", "clip.mp4", "a" * 64, width, height, frames))


class Folder(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()

    def csv(self, text):
        path = self.tmp / "predicted.csv"
        path.write_text(text, encoding="utf-8")
        return path


class ReadTests(Folder):
    def read(self, text):
        return read_predictions(self.csv(text), session().source)

    def test_frames_of_the_tool_csv_start_at_one(self):
        points = self.read("\ufeffframe,x,y,visibility\n1,3,4,visible\n2,,,absent\n10,19.9,9.2,\n")
        self.assertEqual(points, {1: (3, 4), 10: (19, 9)})

    def test_frames_of_the_tracknet_csv_start_at_zero(self):
        points = self.read("Frame,Visibility,X,Y\n0,1,3,4\n1,0,0,0\n9,1,5,6\n")
        self.assertEqual(points, {1: (3, 4), 10: (5, 6)})

    def test_refuses_with_the_line_of_the_problem(self):
        for text, message in (
            ("", "Cabeçalho"),
            ("a,b,c\n1,2,3\n", "Cabeçalho"),
            ("frame,x,y,x\n1,2,3,4\n", "Cabeçalho"),
            ("frame,x,y\n1,2\n", "Linha 2"),
            ("frame,x,y\n1,2,3,4\n", "Linha 2"),
            ("frame,x,y\n0,2,3\n", "Linha 2.*quadro"),
            ("frame,x,y\n11,2,3\n", "Linha 2.*quadro"),
            ("frame,x,y\n1.5,2,3\n", "Linha 2.*quadro"),
            ("frame,x,y\n1,2,3\n1,4,5\n", "Linha 3.*repetido"),
            ("frame,x,y\n1,20,3\n", "Linha 2.*fora"),
            ("frame,x,y\n1,-1,3\n", "Linha 2.*fora"),
            ("frame,x,y\n1,nan,3\n", "Linha 2.*fora"),
            ("frame,x,y\n1,abc,3\n", "Linha 2"),
            ('frame,x,y\n1,"2"3,4\n', "Linha 2.*CSV"),
            ('frame,x,y\n1,2,"3\n', "Linha 2.*CSV"),
            ("frame,x,y\n1,2,\n", "Linha 2"),
            ("Frame,Visibility,X,Y\n0,9,1,1\n", "Linha 2.*Visibility"),
            ("frame,x,y\n1," + "9" * 200_000 + ",3\n", "Linha 2.*CSV"),
            ("frame,x,y\n", "nenhum ponto"),
        ):
            with self.subTest(text=text[:40]), self.assertRaisesRegex(ValueError, message):
                self.read(text)

    def test_refuses_a_file_that_is_not_utf8(self):
        path = self.tmp / "predicted.csv"
        path.write_bytes(b"frame,x,y\n\xff\xfe,1,1\n")
        with self.assertRaisesRegex(ValueError, "UTF-8"):
            read_predictions(path, session().source)

    def test_limits_the_size_and_the_rows(self):
        text = "frame,x,y\n1,1,1\n2,1,1\n3,1,1\n"
        for name, value, message in (("MAX_BYTES", 10, "limite"), ("MAX_ROWS", 2, "linhas")):
            with (
                patch(f"src.annotation_tool.predictions.{name}", value),
                self.assertRaisesRegex(ValueError, message),
            ):
                self.read(text)


class OriginTests(Folder):
    def test_predictions_never_replace_a_manual_mark(self):
        marks = session()
        marks.set_ball(1, Annotation(((1, 1),)))
        marks.set_ball(2, Annotation((), "absent"))
        marks.set_ball(3, Annotation(((1, 1),), origin="predicted"))
        loaded, kept = apply_predictions(marks, {1: (5, 5), 2: (5, 5), 3: (6, 6), 4: (7, 7)})
        self.assertEqual((loaded, kept), (2, 2))
        self.assertEqual(marks.ball[1], Annotation(((1, 1),)))
        self.assertEqual(marks.ball[2], Annotation((), "absent"))
        self.assertEqual(marks.ball[3], Annotation(((6, 6),), origin="predicted"))
        self.assertEqual(marks.ball[4], Annotation(((7, 7),), origin="predicted"))

    def test_session_keeps_the_origin_and_a_point_without_it_is_manual(self):
        marks = session()
        marks.set_ball(1, Annotation(((1, 1),), origin="predicted"))
        marks.set_ball(2, Annotation(((2, 2),)))
        path = self.tmp / "session.json"
        marks.save(path)
        self.assertEqual(Session.load(path), marks)
        data = json.loads(path.read_text(encoding="utf-8"))
        del data["annotations"]["ball"]["2"]["origin"]
        path.write_text(json.dumps(data), encoding="utf-8")
        self.assertEqual(Session.load(path).ball[2].origin, "manual")

    def test_search_finds_the_next_predicted_frame(self):
        marks = session()
        marks.set_ball(4, Annotation(((1, 1),), origin="predicted"))
        marks.set_ball(5, Annotation(((1, 1),)))
        self.assertEqual(marks.next_frame(5, predicted=True), 4)
        self.assertIsNone(marks.next_frame(4, predicted=True))

    def test_predictions_stay_out_of_the_ground_truth(self):
        """The export is what the TA-155 evaluation reads: no prediction may be in it."""
        marks = session()
        marks.set_ball(1, Annotation(((1, 1),), origin="predicted"))
        marks.set_ball(2, Annotation(((2, 2),)))
        marks.set_ball(3, Annotation(((3, 3),), origin="predicted"))
        marks.add_mask(MaskRect(1, 3, 1, 0, 0, 2, 2))
        export(marks, self.tmp / "ball.csv", "csv")
        export(marks, self.tmp / "ball.json", "json")
        with (self.tmp / "ball.csv").open(newline="", encoding="utf-8") as stream:
            reader = csv.DictReader(stream)
            rows = [(row["frame"], row["x"], row["visibility"]) for row in reader]
        self.assertNotIn("origin", reader.fieldnames)
        # The masked frame keeps its mask row, with no point, as an unmarked frame does.
        self.assertEqual(rows, [("2", "2", "visible"), ("3", "", "")])
        data = json.loads((self.tmp / "ball.json").read_text(encoding="utf-8"))
        self.assertEqual([row["frame"] for row in data["rows"]], [2])
        self.assertNotIn("origin", data["rows"][0])


class TrackNetTests(Folder):
    """The TrackNet export over sessions written by this tool with loaded predictions."""

    def test_a_predicted_point_stops_the_export_until_it_is_confirmed(self):
        images = self.tmp / "clip"
        images.mkdir()
        for number in (1, 2):
            Image.new("RGB", (64, 36)).save(images / f"{number}.png")
        reader = Frames(images)
        reader.close()
        marks = Session(reader.source)
        marks.set_ball(1, Annotation(((10, 10),)))
        apply_predictions(marks, read_predictions(self.csv("frame,x,y\n2,20,20\n"), reader.source))
        path, out = self.tmp / "clip.marcacao.json", self.tmp / "dataset"
        marks.save(path)
        clips = [ClipSpec("partida", "clip", path, images)]
        for exporter in (export_tracknet_v2, export_tracknet_v3):
            with self.assertRaisesRegex(ValueError, "quadro 2: previsão não confirmada"):
                exporter(clips, out, repo_root=self.tmp / "repo")
            self.assertFalse(out.exists())
        marks.set_ball(2, Annotation(((20, 20),)))  # confirmed
        marks.save(path)
        summary = export_tracknet_v2(clips, out, repo_root=self.tmp / "repo")
        self.assertEqual(summary.total_frames, 2)


class SaveFallbackTests(Folder):
    """The session cannot be written beside the source and another file is chosen.

    No display is needed, so these also run on CI.
    """

    def setUp(self):
        super().setUp()
        self.images = self.folder("frames", 0)
        self.sibling = self.tmp / "frames.marcacao.json"
        self.target = self.tmp / "chosen.json"

    def folder(self, name, shade):
        folder = self.tmp / name
        folder.mkdir()
        Image.new("RGB", (32, 18), (shade, 0, 0)).save(folder / "1.png")
        return folder

    def window(self, mode=None):
        try:
            from src.annotation_tool.app import App
        except ImportError as error:
            self.skipTest(f"Tkinter unavailable: {error}")
        app = (mode or App).__new__(mode or App)
        app.lock = app.frames = app.session = app.session_path = None
        for name in ("flush_save", "clear_selection", "reset_view", "canvas", "error", "root"):
            setattr(app, name, Mock())
        self.addCleanup(lambda: app.frames and app.frames.close())
        self.addCleanup(lambda: app.lock and app.lock.release())
        return app

    def open_read_only(self, app, images, mode=Session, sibling=None):
        """Open `images` while its default session file cannot be written."""
        real_save = mode.save
        sibling = sibling or images.with_name(images.name + ".marcacao.json")

        def save(session, path):
            if path == sibling:
                raise PermissionError(13, "read-only")
            real_save(session, path)

        with (
            patch.object(mode, "save", save),
            patch(
                "src.annotation_tool.app.filedialog.asksaveasfilename",
                return_value=str(self.target),
            ),
        ):
            app.open_source(images)

    def mark_and_close(self, images, target):
        app = self.window()
        app.open_source(images, target)
        app.session.set_ball(1, Annotation(((5, 6),)))
        app.session.save(app.session_path)
        app.frames.close()
        app.lock.release()
        app.frames = app.lock = None

    def assert_refused(self, app, mode=Session, sibling=None):
        before = self.target.read_bytes()
        self.open_read_only(app, self.images, mode, sibling)
        self.assertIn("não foi substituído", str(app.error.call_args.args[0]))
        self.assertEqual(self.target.read_bytes(), before)

    def test_never_replaces_the_session_of_another_video(self):
        self.mark_and_close(self.folder("other", 200), self.target)
        app = self.window()
        self.assert_refused(app)
        self.assertIsNone(app.session)

    def test_never_replaces_the_session_that_was_open(self):
        app = self.window()
        app.open_source(self.folder("other", 200), self.target)
        app.session.set_ball(1, Annotation(((5, 6),)))
        app.session.save(self.target)
        self.assert_refused(app)
        self.assertEqual(app.session_path, self.target)

    def test_never_replaces_a_file_that_is_not_a_session(self):
        for content in ('{"notes": "mine"}', "[1]", "not json"):
            self.target.write_text(content, encoding="utf-8")
            self.assert_refused(self.window())

    def test_never_replaces_the_identity_session_or_the_calibration(self):
        """Ball mode: files of the other mode and of a run, for this very source."""
        app = self.window()
        app.open_source(self.images, self.tmp / "ball.json")
        identity = IdentitySession(app.session.source, run_sha256="b" * 64)
        app.frames.close()
        app.lock.release()
        identity.save(self.target)
        self.assert_refused(self.window())
        self.target.write_text('{"video_sha256": "' + "a" * 64 + '"}', encoding="utf-8")
        self.assert_refused(self.window())

    def test_identity_mode_only_takes_its_own_session(self):
        from src.annotation_tool.identity_app import IdentityApp

        def window():
            app = self.window(IdentityApp)
            app.prepare = Mock(return_value=True)
            return app

        sibling = self.tmp / "frames.identidades.json"
        self.mark_and_close(self.images, self.target)  # a ball session of this source
        self.assert_refused(window(), IdentitySession, sibling)
        self.target.write_text('{"video_sha256": "' + "a" * 64 + '"}', encoding="utf-8")
        self.assert_refused(window(), IdentitySession, sibling)
        source = Frames(self.images)
        source.close()
        IdentitySession(source.source, annotator="kept", run_sha256="b" * 64).save(self.target)
        app = window()
        self.open_read_only(app, self.images, IdentitySession, sibling)
        app.error.assert_not_called()
        self.assertEqual(app.session.annotator, "kept")
        self.assertEqual(IdentitySession.load(self.target).annotator, "kept")

    def test_resumes_the_session_of_the_same_video_instead_of_replacing_it(self):
        self.mark_and_close(self.images, self.target)
        self.sibling.unlink(missing_ok=True)
        app = self.window()
        self.open_read_only(app, self.images)
        app.error.assert_not_called()
        self.assertEqual(app.session.ball[1], Annotation(((5, 6),)))
        self.assertEqual(Session.load(self.target).ball[1], Annotation(((5, 6),)))


class WindowTests(Folder):
    """One window over a folder with two image clips; `b` is below a match folder."""

    def setUp(self):
        super().setUp()
        root = new_window(self)
        from src.annotation_tool.app import App

        self.first = self.clip("a", ("frame_000100.png", "frame_000101.png", "frame_000105.png"))
        self.second = self.clip("match/b", ("1.png", "2.png"))
        self.app = App(root)
        self.addCleanup(self.app.close)
        root.update()

    def clip(self, name, files):
        folder = self.tmp / "clips" / name
        folder.mkdir(parents=True)
        for file in files:
            Image.new("RGB", (320, 180)).save(folder / file)
        return folder

    def open_list(self):
        with patch(
            "src.annotation_tool.app.filedialog.askdirectory",
            return_value=str(self.tmp / "clips"),
        ):
            self.app.open_list()
        self.app.root.update()

    def position(self):
        return self.app.frames.path, self.app.session.current_frame

    def load(self, text):
        with (
            patch(
                "src.annotation_tool.app.filedialog.askopenfilename",
                return_value=str(self.csv(text)),
            ),
            patch("src.annotation_tool.app.messagebox.showinfo") as info,
            patch.object(self.app, "error") as error,
        ):
            self.app.load_predictions()
        return info, error

    def click(self, x, y, state=0):
        left, top, sx, sy = self.app.view
        at = {"x": int(left + (x + 0.5) * sx), "y": int(top + (y + 0.5) * sy), "state": state}
        for event in ("<ButtonPress-1>", "<ButtonRelease-1>"):
            self.app.canvas.event_generate(event, **at)

    def test_list_holds_the_clips_and_a_and_d_cross_from_one_to_the_next(self):
        self.open_list()
        self.assertEqual(self.app.playlist, [self.first, self.second])
        self.assertEqual(self.position(), (self.first, 1))
        self.app.step(-1)
        self.assertEqual(self.position(), (self.first, 1))
        self.app.step(1)
        self.app.step(1)
        self.app.step(1)
        self.assertEqual(self.position(), (self.second, 1))
        self.assertEqual(self.app.listbox.curselection(), (1,))
        self.app.step(-1)
        self.assertEqual(self.position(), (self.first, 3))
        self.assertEqual(self.app.listbox.curselection(), (0,))
        self.app.step(1)
        self.app.step(1)
        self.app.step(1)
        self.assertEqual(self.position(), (self.second, 2))

    def test_a_click_on_the_list_opens_the_clip(self):
        self.open_list()
        self.app.listbox.selection_clear(0, "end")
        self.app.listbox.selection_set(1)
        self.app.listbox.event_generate("<<ListboxSelect>>")
        self.app.root.update()
        self.assertEqual(self.position(), (self.second, 1))

    def test_without_a_list_d_stops_at_the_last_frame(self):
        self.app.open_source(self.first)
        for _ in range(5):
            self.app.step(1)
        self.assertEqual(self.position(), (self.first, 3))

    def test_jump_uses_the_number_of_the_file(self):
        self.app.open_source(self.first)
        self.app.jump_entry.insert(0, "105")
        self.app.jump()
        self.assertEqual(self.app.session.current_frame, 3)
        self.assertIn("frame_000105.png", self.app.status.get())
        self.app.jump_entry.delete(0, "end")
        self.app.jump_entry.insert(0, "2")
        with patch.object(self.app, "error") as error:
            self.app.jump()
        self.assertIn("100 a 105", str(error.call_args.args[0]))
        self.assertEqual(self.app.session.current_frame, 3)

    def test_a_predicted_point_becomes_manual_when_confirmed_or_moved(self):
        self.app.open_source(self.first)
        self.app.root.update()
        info, error = self.load("frame,x,y\n1,50,60\n2,70,80\n3,90,100\n")
        error.assert_not_called()
        self.assertIn("3 ", info.call_args.args[1])
        self.assertEqual(self.app.mark(), Annotation(((50, 60),), origin="predicted"))
        self.assertIn("previsto", self.app.status.get())
        self.app.visibility("visible")
        self.assertEqual(self.app.mark(), Annotation(((50, 60),)))
        self.app.step(1)
        self.click(72, 82)  # within the selection radius: still moves a predicted point
        self.assertEqual(self.app.mark(), Annotation(((72, 82),)))
        self.app.search_predicted()
        self.assertEqual(self.app.session.current_frame, 3)
        self.assertTrue(self.app.flush_save())
        saved = Session.load(self.app.session_path)
        self.assertEqual(
            [saved.ball[frame].origin for frame in (1, 2, 3)], ["manual", "manual", "predicted"]
        )

    def test_shift_click_does_not_confirm_a_predicted_point(self):
        self.app.open_source(self.first)
        self.app.root.update()
        self.load("frame,x,y\n1,50,60\n")
        self.click(150, 90, state=0x0001)
        self.assertEqual(self.app.mark(), Annotation(((50, 60),), origin="predicted"))
        self.assertIn("Confirme", self.app.status.get())

    def test_export_says_how_many_predictions_were_left_out(self):
        self.app.open_source(self.first)
        self.load("frame,x,y\n1,50,60\n2,70,80\n")
        target = self.tmp / "export.json"
        with (
            patch("src.annotation_tool.app.filedialog.asksaveasfilename", return_value=str(target)),
            patch("src.annotation_tool.app.messagebox.showinfo") as info,
        ):
            self.app.start_export("json")
            deadline = monotonic() + 5
            while self.app.export_events is not None and monotonic() < deadline:
                self.app.root.update()
        self.assertIn("2 pontos previstos ficaram de fora", info.call_args.args[1])

    def test_a_link_out_of_the_folder_is_explained(self):
        outside = Path(self.tmp.anchor) / "elsewhere" / "clip.mp4"
        with (
            patch("src.annotation_tool.app.list_sources", return_value=[outside]),
            patch.object(self.app, "error") as error,
        ):
            self.open_list()
        self.assertIn("link", str(error.call_args.args[0]))
        self.assertEqual(self.app.playlist, ())
        self.assertIsNone(self.app.session)

    def test_a_refused_csv_changes_nothing(self):
        self.app.open_source(self.first)
        _, error = self.load("frame,x,y\n1,50,60\n9,1,1\n")
        self.assertIn("Linha 3", str(error.call_args.args[0]))
        self.assertEqual(self.app.session.ball, {})


if __name__ == "__main__":
    unittest.main()
