import atexit
import csv
import json
import os
import sys
import tempfile
import unittest
from contextlib import contextmanager
from dataclasses import replace
from functools import partial
from pathlib import Path
from threading import Event
from time import monotonic
from unittest.mock import Mock, patch

import cv2
import numpy as np
from PIL import Image, ImageGrab

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.annotation_tool.exporters import export
from src.annotation_tool.frames import Frames
from src.annotation_tool.gaussian import MAX_SPOTS
from src.annotation_tool.session import Annotation, MaskRect, Session, Source

_tk_root = None


@contextmanager
def lost_image(app):
    """The source can no longer be read and its cached frames were discarded."""
    app.frames.cache.clear()
    with patch.object(app.frames, "_read", side_effect=ValueError("O vídeo mudou.")):
        yield


def new_window(test):
    """A window on one shared Tk interpreter: a second Tk() fails intermittently on Windows."""
    global _tk_root
    try:
        import tkinter as tk

        if _tk_root is None:
            _tk_root = tk.Tk()
            _tk_root.withdraw()
            # Shared with test_annotation_identities, so it outlives this module.
            atexit.register(_tk_root.destroy)
        return tk.Toplevel(_tk_root)
    except ImportError as error:
        test.skipTest(f"Tkinter unavailable: {error}")
    except tk.TclError as error:
        test.skipTest(f"Tk display unavailable: {error}")


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.session = Session(Source("video", "clip.mp4", "a" * 64, 20, 10, 5))
        self.session.set_ball(2, Annotation(((1, 2), (3, 4)), "blurred"))
        self.session.set_ball(3, Annotation((), "absent"))
        self.mask = MaskRect(1, 2, 3, 4, 5, 8, 4)
        self.session.add_mask(self.mask)

    def test_roundtrip_and_atomic_replace(self):
        self.session.current_frame = 3
        self.session.annotator = "Mariana"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "session.json")
            self.session.save(path)
            self.assertEqual(Session.load(path), self.session)
            original = path.read_bytes()
            self.session.current_frame = 2
            with (
                patch("src.annotation_tool.session.os.replace", side_effect=OSError),
                self.assertRaises(OSError),
            ):
                self.session.save(path)
            self.assertEqual(path.read_bytes(), original)
            self.assertEqual(list(Path(tmp).iterdir()), [path])
            self.session.save(path)
            self.assertEqual(Session.load(path).current_frame, 2)

    def test_navigation(self):
        self.assertEqual(self.session.next_frame(1), 4)
        self.assertEqual(self.session.next_frame(5), 1)
        self.assertEqual(self.session.next_frame(4, multiple=True), 2)
        self.assertIsNone(self.session.next_frame(2, multiple=True))

    def test_visible_without_candidates_removes_mark(self):
        self.session.set_ball(2, Annotation())
        self.assertNotIn(2, self.session.ball)
        self.assertEqual(self.session.next_frame(1), 2)

    def test_source_fingerprint_must_match(self):
        source = self.session.source
        self.assertTrue(source.matches(replace(source, path="moved.mp4")))
        self.assertFalse(source.matches(replace(source, sha256="b" * 64)))

    def test_move_then_remove_mask_preserves_other_frames(self):
        self.session.edit_mask(self.mask, 3, (0, 0))
        first = replace(self.mask, duration=1)
        self.assertEqual(self.session.masks_at(2), [first])
        (moved,) = self.session.masks_at(3)
        self.assertEqual(self.session.masks_at(4), [moved])
        self.assertEqual((moved.x, moved.y), (0, 0))
        self.session.edit_mask(moved, 3)
        self.assertEqual(self.session.masks_at(2), [first])
        self.assertEqual(self.session.masks_at(3), [])
        self.assertEqual(len(self.session.masks_at(4)), 1)

    def test_prefetch_fills_cache_without_foreground_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            for index in range(1, 3):
                Image.new("RGB", (5, 5)).save(Path(tmp, f"f{index}.png"))
            frames = Frames(tmp)
            try:
                frames.prefetch(1)
                self.assertIsNotNone(frames.pending)
                frames.pending.result(timeout=5)
                self.assertIn(2, frames.cache)
            finally:
                frames.close()

    def test_single_frame_video_is_cached_on_open(self):
        with tempfile.TemporaryDirectory() as tmp:
            clip = Path(tmp, "single.avi")
            writer = cv2.VideoWriter(str(clip), cv2.VideoWriter_fourcc(*"MJPG"), 10, (32, 24))
            self.assertTrue(writer.isOpened())
            try:
                writer.write(np.zeros((24, 32, 3), dtype=np.uint8))
            finally:
                writer.release()
            frames = Frames(clip)
            try:
                self.assertEqual(frames.source.frame_count, 1)
                with patch.object(frames, "_read", side_effect=AssertionError("unexpected seek")):
                    self.assertEqual(frames.get(1).size, (32, 24))
            finally:
                frames.close()

    def test_masks_and_validation(self):
        self.assertEqual(
            [self.session.masks_at(i) for i in range(1, 6)],
            [[], [self.mask], [self.mask], [self.mask], []],
        )
        for frame, annotation in (
            (0, Annotation()),
            (True, Annotation()),
            (1, Annotation(((20, 0),))),
            (1, Annotation(((1, 0),), "absent")),
            (1, Annotation((), "unknown")),
        ):
            with self.subTest(frame=frame, annotation=annotation), self.assertRaises(ValueError):
                self.session.set_ball(frame, annotation)
        for mask in (self.mask, MaskRect(2, 4, 3, 0, 0, 1, 1), MaskRect(2, 1, 1, 19, 0, 2, 1)):
            with self.subTest(mask=mask), self.assertRaises(ValueError):
                self.session.add_mask(mask)

    def test_exports(self):
        with tempfile.TemporaryDirectory() as tmp:
            csv_path, json_path = Path(tmp, "ball.csv"), Path(tmp, "ball.json")
            progress = []
            self.session.annotator = "Mariana"
            export(self.session, csv_path, "csv", lambda *value: progress.append(value))
            export(self.session, json_path, "json")
            with csv_path.open(newline="", encoding="utf-8") as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual([row["frame"] for row in rows], ["2", "2", "3", "4"])
            self.assertEqual([row["x"] for row in rows], ["1", "3", "", ""])
            self.assertEqual(json.loads(rows[3]["masks"])[0]["duration"], 3)
            data = json.loads(json_path.read_text(encoding="utf-8"))
            self.assertEqual(
                [row["visibility"] for row in data["rows"]], ["blurred", "blurred", "absent"]
            )
            self.assertEqual(data["masks"][0]["start_frame"], 2)
            self.assertEqual(data["annotator"], "Mariana")
            self.assertEqual(data["clip_id"], self.session.source.sha256)
            self.assertEqual(rows[0]["annotator"], data["annotator"])
            self.assertEqual(rows[0]["clip_id"], data["clip_id"])
            self.assertTrue(data["created_at"].endswith("+00:00"))
            self.assertEqual(progress[-1], (5, 5))

    def test_image_source_order_lru_and_dimensions(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name, size, red in (
                ("f2.png", (5, 5), 2),
                ("f10.png", (5, 5), 10),
                ("f11.png", (4, 5), 11),
            ):
                Image.new("RGB", size, (red, 0, 0)).save(Path(tmp, name))
            frames = Frames(tmp, capacity=1)
            try:
                self.assertEqual(frames.get(1).getpixel((0, 0))[0], 2)
                self.assertEqual(frames.get(2).getpixel((0, 0))[0], 10)
                self.assertEqual(list(frames.cache), [2])
                with self.assertRaises(ValueError):
                    frames.get(3)
            finally:
                frames.close()


class FrameCacheTest(unittest.TestCase):
    def test_keeps_the_last_40_frames(self):
        with tempfile.TemporaryDirectory() as tmp:
            for number in range(1, 43):
                Image.new("RGB", (8, 8)).save(Path(tmp, f"{number}.png"))
            frames = Frames(tmp)
            self.addCleanup(frames.close)
            for number in range(1, 43):
                frames.get(number)
            self.assertEqual(list(frames.cache), list(range(3, 43)))

    def test_the_cache_is_also_limited_in_bytes(self):
        for size, expected in (((1920, 1080), 40), ((3840, 2160), 10), ((7680, 4320), 2)):
            with tempfile.TemporaryDirectory() as tmp:
                Image.new("RGB", size).save(Path(tmp, "1.png"), compress_level=1)
                frames = Frames(tmp)
                frames.close()
                self.assertEqual(frames.capacity, expected, size)


class FrameSizeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)

    def test_refuses_a_frame_that_alone_passes_the_limit(self):
        Image.new("1", (9200, 9200)).save(self.folder / "1.png")
        with (
            patch.object(Image.Image, "convert") as convert,
            self.assertRaisesRegex(ValueError, "9200 x 9200.*332 MB"),
        ):
            Frames(self.folder)
        convert.assert_not_called()

    def test_refuses_an_image_that_pillow_will_not_open(self):
        Image.new("RGB", (64, 64)).save(self.folder / "1.png")
        with (
            patch.object(Image, "MAX_IMAGE_PIXELS", 100),
            self.assertRaisesRegex(ValueError, "grande demais"),
        ):
            Frames(self.folder)

    def test_refuses_a_larger_later_frame_before_decoding_it(self):
        Image.new("RGB", (8, 8)).save(self.folder / "1.png")
        Image.new("RGB", (64, 64)).save(self.folder / "2.png")
        with patch("src.annotation_tool.frames.CACHE_BYTES", 8 * 8 * 4):
            frames = Frames(self.folder)
            self.addCleanup(frames.close)
            with (
                patch.object(Image.Image, "convert") as convert,
                self.assertRaisesRegex(ValueError, "64 x 64"),
            ):
                frames.get(2)
        convert.assert_not_called()

    def test_refuses_a_large_video_before_reading_a_frame(self):
        clip = self.folder / "clip.avi"
        writer = cv2.VideoWriter(str(clip), cv2.VideoWriter_fourcc(*"MJPG"), 10, (64, 48))
        writer.write(np.zeros((48, 64, 3), np.uint8))
        writer.release()
        with (
            patch("src.annotation_tool.frames.CACHE_BYTES", 64 * 48 * 4 - 1),
            patch.object(Frames, "_read") as read,
            self.assertRaisesRegex(ValueError, "64 x 48"),
        ):
            Frames(clip)
        read.assert_not_called()

    def open_simulated(self, declared, *frames):
        """Frames over a backend that declares one size and decodes the given arrays."""

        class Backend:
            position = 0

            def isOpened(self):
                return True

            def get(self, prop):
                return {
                    cv2.CAP_PROP_FRAME_WIDTH: declared[0],
                    cv2.CAP_PROP_FRAME_HEIGHT: declared[1],
                    cv2.CAP_PROP_FRAME_COUNT: len(frames),
                    cv2.CAP_PROP_POS_FRAMES: self.position,
                }.get(prop, 0)

            def getBackendName(self):
                return "SIMULATED"

            def read(self):
                self.position += 1
                return True, frames[self.position - 1]

            def release(self):
                pass

        clip = self.folder / "clip.avi"
        clip.write_bytes(b"simulated")
        with patch("src.annotation_tool.frames.cv2.VideoCapture", return_value=Backend()):
            return Frames(clip)

    def test_checks_the_decoded_size_whatever_the_backend_declares(self):
        large = np.zeros((48, 64, 3), np.uint8)
        for declared in ((0, 0), (8, 8)):
            with (
                patch("src.annotation_tool.frames.CACHE_BYTES", 64 * 48 * 4 - 1),
                patch("src.annotation_tool.frames.cv2.cvtColor") as convert,
                self.assertRaisesRegex(ValueError, "Quadro grande demais: 64 x 48"),
            ):
                self.open_simulated(declared, large)
            convert.assert_not_called()

    def test_a_later_oversized_frame_is_neither_converted_nor_cached(self):
        small, large = np.zeros((8, 8, 3), np.uint8), np.zeros((48, 64, 3), np.uint8)
        with patch("src.annotation_tool.frames.CACHE_BYTES", 8 * 8 * 4):
            frames = self.open_simulated((8, 8), small, large)
            self.addCleanup(frames.close)
            with (
                patch("src.annotation_tool.frames.cv2.cvtColor") as convert,
                self.assertRaisesRegex(ValueError, "Quadro grande demais: 64 x 48"),
            ):
                frames.get(2)
        convert.assert_not_called()
        self.assertEqual(list(frames.cache), [1])


class LinkedSessionTest(unittest.TestCase):
    """Without a display, so the file link is also tested where Windows refuses to create it."""

    def window(self):
        try:
            from src.annotation_tool.app import App
        except ImportError as error:
            self.skipTest(f"Tkinter unavailable: {error}")
        app = App.__new__(App)
        app.lock = app.frames = app.session = app.session_path = None
        for name in ("flush_save", "clear_selection", "reset_view", "canvas", "error"):
            setattr(app, name, Mock())
        self.addCleanup(lambda: app.frames and app.frames.close())
        self.addCleanup(lambda: app.lock and app.lock.release())
        return app

    def test_a_link_and_its_target_are_the_same_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp).resolve()
            images = tmp / "frames"
            images.mkdir()
            Image.new("RGB", (32, 18)).save(images / "1.png")
            target, link = tmp / "session.json", tmp / "link.json"
            Session(Source("images", str(images), "a" * 64, 32, 18, 1)).save(target)
            try:
                link.symlink_to(target)
            except OSError:
                self.skipTest("links need a privilege on this system")
            target.unlink()
            first, second = self.window(), self.window()
            first.open_source(images, link)
            first.error.assert_not_called()
            self.assertEqual(first.session_path, target)
            self.assertTrue(link.is_symlink())
            self.assertTrue(target.is_file())
            for path in (link, target):
                second.open_source(images, path)
                self.assertIn("outra janela", str(second.error.call_args.args[0]))
            self.assertIsNone(second.session)


class AppSmokeTest(unittest.TestCase):
    def test_video_mark_mask_export_and_resume(self):
        root = new_window(self)
        import tkinter as tk

        from src.annotation_tool.app import WINDOWS, App

        app = App(root)
        self.addCleanup(app.close)
        with tempfile.TemporaryDirectory() as tmp:
            clip = Path(tmp, "synthetic.avi")
            writer = cv2.VideoWriter(str(clip), cv2.VideoWriter_fourcc(*"MJPG"), 10, (320, 180))
            self.assertTrue(writer.isOpened())
            try:
                for i in range(5):
                    frame = np.full((180, 320, 3), (45, 100, 40), dtype=np.uint8)
                    cv2.rectangle(frame, (20, 20), (300, 160), (210, 230, 210), 1)
                    cv2.line(frame, (160, 20), (160, 160), (210, 230, 210), 1)
                    cv2.circle(frame, (160, 90), 30, (210, 230, 210), 1)
                    cv2.circle(frame, (80 + i * 20, 90), 6, (255, 255, 255), -1)
                    writer.write(frame)
            finally:
                writer.release()
            root.update()
            alternate = Path(tmp, "alternate-session.json")
            real_save = Session.save

            def save_elsewhere(session, path):
                if path != alternate:
                    raise PermissionError(13, "read-only source directory")
                real_save(session, path)

            with (
                patch.object(Session, "save", save_elsewhere),
                patch(
                    "src.annotation_tool.app.filedialog.asksaveasfilename", return_value=alternate
                ),
            ):
                app.open_source(clip)
            self.assertEqual(app.session_path, alternate)
            self.assertTrue(alternate.is_file())
            if WINDOWS:
                app.canvas.event_generate("<Button-5>", time=1000, x=400, y=250)
                app.canvas.event_generate("<Button-5>", time=1030, x=400, y=250)
                self.assertEqual(app.session.current_frame, 2)
                app.canvas.event_generate("<Button-4>", time=1150, x=400, y=250)
                self.assertEqual(app.session.current_frame, 1)
                self.assertEqual(app.zoom, 1)
            started, unblock = Event(), Event()
            written = []
            save = Session.save

            def slow_save(session, path):
                written.append(session.current_frame)
                started.set()
                if not unblock.wait(5):
                    raise OSError("foreground navigation did not finish")
                save(session, path)

            self.assertTrue(app.flush_save())
            with patch.object(Session, "save", slow_save):
                app.go(2)
                root.after_cancel(app.save_callback)
                app.poll_save()
                try:
                    self.assertTrue(started.wait(5))
                    app.go(4)
                    app.go(5)
                    app.go(3)
                    self.assertEqual(written, [2])
                    self.assertFalse(app.save_job.done())
                finally:
                    unblock.set()
                self.assertTrue(app.flush_save())
            self.assertEqual(written, [2, 3])
            root.update()
            left, top, sx, sy = app.view
            for x, y, state in ((120, 90, 0), (137, 101, 0x0001)):
                app.canvas.event_generate(
                    "<ButtonPress-1>",
                    x=int(left + (x + 0.5) * sx),
                    y=int(top + (y + 0.5) * sy),
                    state=state,
                )
            app.visibility("blurred")
            self.assertEqual(len(app.mark().candidates), 2)
            app.canvas.event_generate("<MouseWheel>", x=450, y=270, delta=120)
            self.assertGreater(app.zoom, 1)
            app.shift(100000, -100000)
            self.assertLess(abs(app.pan[0]), app.canvas.winfo_width())
            app.reset_view()
            app.canvas.event_generate("<MouseWheel>", x=450, y=270, delta=120)
            root.update_idletasks()
            app.mask_mode.set(True)
            app.mask_duration.set("2")
            app.canvas.event_generate("<ButtonPress-1>", x=200, y=210)
            app.canvas.event_generate("<B1-Motion>", x=290, y=250)
            app.canvas.event_generate("<ButtonRelease-1>", x=290, y=250)
            self.assertEqual(len(app.session.masks_at(4)), 1)
            screenshots = os.environ.get("TA166_SCREENSHOTS")
            if screenshots:
                root.attributes("-topmost", True)
                root.update()
                ImageGrab.grab(window=root.winfo_id()).save(Path(screenshots, "fase1-marcacao.png"))
            session_path = app.session_path
            app.open_source(None, session_path)
            self.assertEqual(app.session.current_frame, 3)
            self.assertEqual(app.mark().visibility, "blurred")
            if screenshots:
                app.step(1)
                root.update()
                ImageGrab.grab(window=root.winfo_id()).save(
                    Path(screenshots, "fase1-mascara-quadro-seguinte.png")
                )
            target = Path(tmp, "export.json")
            with (
                patch("src.annotation_tool.app.filedialog.asksaveasfilename", return_value=target),
                patch("src.annotation_tool.app.messagebox.showinfo"),
            ):
                app.start_export("json")
                deadline = monotonic() + 5
                while app.export_events is not None and monotonic() < deadline:
                    # Let Tk run the queued polling callback without spinning.
                    tick = tk.BooleanVar(root)
                    root.after(25, tick.set, True)
                    root.wait_variable(tick)
            self.assertIsNone(app.export_events)
            self.assertEqual(len(json.loads(target.read_text(encoding="utf-8"))["rows"]), 2)
            app.frames.close()
            app.frames = None


class AppClickTest(unittest.TestCase):
    def setUp(self):
        root = new_window(self)
        from src.annotation_tool.app import App

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name, "frames")
        self.folder.mkdir()
        for name in ("f1.png", "f2.png"):
            Image.new("RGB", (320, 180)).save(self.folder / name)
        self.app = App(root)
        self.addCleanup(self.app.close)
        root.update()
        self.app.open_source(self.folder)
        root.update()

    def click(self, x, y, state=0, button=1):
        left, top, sx, sy = self.app.view
        at = {"x": int(left + (x + 0.5) * sx), "y": int(top + (y + 0.5) * sy), "state": state}
        for event in ("ButtonPress", "ButtonRelease"):
            self.app.canvas.event_generate(f"<{event}-{button}>", **at)

    def key(self, key):
        self.app.canvas.focus_force()
        self.app.root.update()
        self.app.canvas.event_generate(f"<KeyPress-{key}>")

    def drag(self, start, end, view):
        for event, (x, y) in (
            ("<ButtonPress-1>", start),
            ("<B1-Motion>", end),
            ("<ButtonRelease-1>", end),
        ):
            at = {"x": int(view[0] + x * view[2]), "y": int(view[1] + y * view[3])}
            self.app.canvas.event_generate(event, **at)

    def test_nothing_is_marked_without_an_image_on_screen(self):
        app = self.app
        points = Path(self.folder.parent, "points.csv")
        points.write_text("frame,x,y\n2,5,5\n", encoding="utf-8")
        view = app.view

        def click(button=1, state=0):
            at = {"x": int(view[0] + 200 * view[2]), "y": int(view[1] + 90 * view[3])}
            for event in ("ButtonPress", "ButtonRelease"):
                app.canvas.event_generate(f"<{event}-{button}>", state=state, **at)

        def in_mask_mode(action):
            app.mask_mode.set(True)
            app.selected_mask = app.session.masks[0]
            action()

        actions = {
            "click": click,
            "shift + click": lambda: click(state=0x0001),
            "right click": lambda: click(button=3),
            **{f"key {number}": partial(self.key, number) for number in (1, 2, 3, 4)},
            "Delete": lambda: self.key("Delete"),
            "new mask": lambda: in_mask_mode(lambda: self.drag((150, 100), (250, 150), view)),
            "move mask": lambda: in_mask_mode(lambda: self.drag((40, 40), (80, 60), view)),
            "delete mask": lambda: in_mask_mode(lambda: self.key("Delete")),
            "remove mask": lambda: in_mask_mode(app.remove_mask),
            "predictions": app.load_predictions,
        }
        app.session.add_mask(MaskRect(1, 1, 2, 20, 20, 60, 40))
        self.click(40, 120)
        dialog = "src.annotation_tool.app."
        for name, action in actions.items():
            before = dict(app.session.ball), list(app.session.masks)
            app.selected_point = (40, 120)
            with (
                self.subTest(name),
                lost_image(app),
                patch(dialog + "filedialog.askopenfilename", return_value=str(points)),
                patch(dialog + "messagebox.showinfo"),
                patch(dialog + "messagebox.showerror"),
            ):
                # First with the old image still on screen, then with the screen already blank.
                for _ in range(2):
                    action()
                    self.assertEqual((dict(app.session.ball), list(app.session.masks)), before)
                    self.assertIn("O vídeo mudou", app.status.get())
                    self.assertIsNone(app.view)
            app.mask_mode.set(False)
            app.draw()
        self.click(100, 90)
        self.assertEqual(app.mark(), Annotation(((100, 90),)))

    def test_a_mask_drag_is_dropped_when_the_image_is_lost_halfway(self):
        self.app.mask_mode.set(True)
        left, top, sx, sy = self.app.view
        at = {"x": int(left + 20 * sx), "y": int(top + 20 * sy)}
        self.app.canvas.event_generate("<ButtonPress-1>", **at)
        with lost_image(self.app):
            self.app.canvas.event_generate("<ButtonRelease-1>", x=at["x"] + 60, y=at["y"] + 60)
        self.assertEqual(self.app.session.masks, [])
        self.assertIn("O vídeo mudou", self.app.status.get())

    def test_read_ahead_that_finds_another_video_blocks_the_marks(self):
        clip = self.folder.parent / "clip.avi"
        writer = cv2.VideoWriter(str(clip), cv2.VideoWriter_fourcc(*"MJPG"), 10, (320, 180))
        for shade in range(6):
            writer.write(np.full((180, 320, 3), shade * 20, np.uint8))
        writer.release()
        app = self.app
        app.open_source(clip)
        self.click(40, 50)
        marks, view = dict(app.session.ball), app.view
        app.frames.pending.result(timeout=5)
        with clip.open("ab") as stream:
            stream.write(b"another content")
        with self.assertLogs("src.annotation_tool.frames", "WARNING"):
            app.frames.prefetch(2)
            app.frames.pool.submit(int).result(timeout=5)
        app.draw()
        self.assertEqual(app.canvas.find_withtag("image"), ())
        for _ in range(2):
            at = {"x": int(view[0] + 200 * view[2]), "y": int(view[1] + 90 * view[3])}
            app.canvas.event_generate("<ButtonPress-1>", **at)
            self.assertEqual(app.session.ball, marks)
        self.assertIn("mudou depois de aberto", app.status.get())
        text = [app.canvas.itemcget(item, "text") for item in app.canvas.find_all()]
        self.assertIn("mudou depois de aberto", " ".join(text))
        self.assertTrue(app.flush_save())
        self.assertEqual(Session.load(app.session_path).ball, marks)

    def press_delete(self, state=0):
        self.app.canvas.focus_force()
        self.app.root.update()
        self.app.canvas.event_generate("<KeyPress-Delete>", state=state)

    def select_new_mask(self):
        self.app.session.add_mask(MaskRect(1, 1, 2, 20, 20, 60, 40))
        self.app.mask_mode.set(True)
        self.click(40, 40)
        self.assertIsNotNone(self.app.selected_mask)

    def test_left_click_replaces_the_point_and_marks_it_visible(self):
        self.click(40, 50)
        self.app.visibility("occluded")
        self.click(100, 90)
        self.assertEqual(self.app.mark(), Annotation(((100, 90),)))

    def test_right_click_replaces_the_point_and_marks_it_occluded(self):
        self.click(40, 50)
        self.click(100, 90, state=0x0001)
        self.click(200, 120, button=3)
        self.assertEqual(self.app.mark(), Annotation(((200, 120),), "occluded"))

    def test_shift_click_adds_a_candidate_and_keeps_visibility(self):
        self.click(40, 50, button=3)
        self.click(100, 90, state=0x0001)
        self.assertEqual(self.app.mark(), Annotation(((40, 50), (100, 90)), "occluded"))

    def test_click_on_a_point_selects_it_without_changing_the_frame(self):
        self.click(40, 50, button=3)
        before = self.app.mark()
        for state in (0, 0x0001):
            self.click(44, 53, state=state)
            self.assertEqual(self.app.mark(), before)
            self.assertEqual(self.app.selected_point, (40, 50))

    def test_delete_removes_only_the_selected_point(self):
        self.click(40, 50)
        self.click(100, 90, state=0x0001)
        self.click(40, 50)
        self.press_delete()
        self.assertEqual(self.app.mark(), Annotation(((100, 90),)))
        self.press_delete()
        self.assertEqual(self.app.mark(), Annotation(((100, 90),)))

    def test_deleting_the_last_point_unmarks_the_frame(self):
        self.click(40, 50, button=3)
        self.press_delete()
        self.assertEqual(self.app.session.ball, {})

    def test_ctrl_and_mask_mode_add_no_point(self):
        self.click(40, 50, state=0x0004)
        self.click(40, 50, state=0x0005)
        self.app.mask_mode.set(True)
        self.click(40, 50, state=0x0001)
        self.click(40, 50, button=3)
        self.assertEqual(self.app.session.ball, {})

    def test_delete_in_mask_mode_leaves_the_point(self):
        self.click(40, 50)
        self.app.mask_mode.set(True)
        self.press_delete()
        self.assertEqual(self.app.mark(), Annotation(((40, 50),)))

    def test_delete_in_mask_mode_removes_the_selected_mask_on_this_frame(self):
        self.select_new_mask()
        self.press_delete()
        self.assertEqual(self.app.session.masks_at(1), [])
        self.assertEqual(len(self.app.session.masks_at(2)), 1)

    def test_ctrl_delete_removes_nothing(self):
        self.click(40, 50)
        self.press_delete(state=0x0004)
        self.press_delete(state=0x0005)
        self.assertEqual(self.app.mark(), Annotation(((40, 50),)))
        self.select_new_mask()
        self.press_delete(state=0x0004)
        self.assertEqual(len(self.app.session.masks_at(1)), 1)

    def test_changing_mode_clears_the_selection(self):
        self.click(40, 50)
        self.app.mask_mode.set(True)
        self.app.mask_mode.set(False)
        self.press_delete()
        self.assertEqual(self.app.mark(), Annotation(((40, 50),)))
        self.select_new_mask()
        self.assertIsNone(self.app.selected_point)
        self.app.mask_mode.set(False)
        self.assertIsNone(self.app.selected_mask)

    def test_changing_frame_clears_the_mask_selection(self):
        self.select_new_mask()
        self.app.step(1)
        self.press_delete()
        self.assertEqual(len(self.app.session.masks_at(2)), 1)

    def test_right_click_is_ignored_during_a_pan(self):
        self.click(40, 50)
        for state in (0x0004, 0x0005):
            self.click(100, 90, state=state, button=3)
        self.app.canvas.event_generate("<ButtonPress-2>", x=10, y=10)
        self.click(100, 90, button=3)
        self.app.canvas.event_generate("<ButtonRelease-2>", x=10, y=10)
        self.assertEqual(self.app.mark(), Annotation(((40, 50),)))

    def type_key(self, key):
        """Send a key to whichever widget holds the focus, as the keyboard would."""
        self.app.root.focus_lastfor().event_generate(f"<KeyPress-{key}>")
        self.app.root.update()

    def focus(self, widget):
        widget.focus_force()
        self.app.root.update()

    def test_mouse_entering_the_canvas_never_takes_the_focus_from_a_field(self):
        self.click(40, 50)
        for widget, before in ((self.app.jump_entry, ""), (self.app.mask_duration, "1")):
            self.focus(widget)
            widget.icursor("end")
            self.app.canvas.event_generate("<Enter>")
            self.type_key("4")
            self.assertEqual(widget.get(), before + "4")
            self.assertEqual(self.app.mark(), Annotation(((40, 50),)))

    def test_mouse_entering_the_canvas_takes_the_focus_from_other_widgets(self):
        self.focus(self.app.root)
        self.app.canvas.event_generate("<Enter>")
        self.app.root.update()
        self.assertIs(self.app.root.focus_lastfor(), self.app.canvas)

    def test_enter_in_the_jump_field_jumps_and_frees_the_keys(self):
        self.focus(self.app.jump_entry)
        self.app.jump_entry.insert(0, "2")
        self.type_key("Return")
        self.assertEqual(self.app.session.current_frame, 2)
        self.type_key("a")
        self.assertEqual(self.app.session.current_frame, 1)

    def test_two_windows_do_not_share_a_session(self):
        from src.annotation_tool.app import App

        second = App(new_window(self))
        self.addCleanup(second.close)
        with patch.object(second, "error") as error:
            second.open_source(self.folder)
            self.assertIn("outra janela", str(error.call_args.args[0]))
            self.assertIsNone(second.session)
            # The first window moves to another session and frees this one.
            other = self.folder.with_name("other")
            other.mkdir()
            Image.new("RGB", (320, 180)).save(other / "1.png")
            self.app.open_source(other)
            second.open_source(self.folder)
            error.assert_called_once()
        self.assertIsNotNone(second.session)

    def test_a_failed_jump_keeps_the_focus_in_the_field(self):
        for text in ("abc", "99"):
            self.app.jump_entry.delete(0, "end")
            self.app.jump_entry.insert(0, text)
            self.focus(self.app.jump_entry)
            with patch.object(self.app, "error"):
                self.type_key("Return")
            self.assertIs(self.app.root.focus_lastfor(), self.app.jump_entry)

    def test_enter_in_the_duration_field_frees_the_keys_without_jumping(self):
        self.app.jump_entry.insert(0, "2")
        self.focus(self.app.mask_duration)
        self.type_key("Return")
        self.assertEqual(self.app.session.current_frame, 1)
        self.assertIs(self.app.root.focus_lastfor(), self.app.canvas)
        self.type_key("d")
        self.assertEqual(self.app.session.current_frame, 2)

    def test_jump_to_a_non_number_explains_in_portuguese(self):
        self.app.jump_entry.insert(0, "abc")
        with patch.object(self.app, "error") as error:
            self.app.jump()
        error.assert_called_once_with("Informe o número do quadro.")

    def red_at_point(self, x, y):
        left, top, sx, sy = self.app.view
        at = (int(left + (x + 0.5) * sx - max(0, left)), int(top + (y + 0.5) * sy - max(0, top)))
        return self.app.canvas.tk.call(str(self.app.photo), "get", *at)[0]

    def test_g_toggles_the_gaussian_around_the_point_without_changing_the_frame(self):
        self.click(40, 50)
        before = self.app.mark()
        self.focus(self.app.canvas)
        self.assertEqual(self.red_at_point(40, 50), 0)
        self.type_key("g")
        self.assertGreater(self.red_at_point(40, 50), 50)
        self.assertIn("Gaussiana ligada", self.app.status.get())
        self.app.wheel(type("Wheel", (), {"x": 100, "y": 100, "num": 4, "delta": 120})())
        self.app.draw()
        self.app.shift(5, 5)
        self.assertGreater(self.red_at_point(40, 50), 50)
        self.type_key("G")
        self.assertEqual(self.red_at_point(40, 50), 0)
        self.assertNotIn("Gaussiana", self.app.status.get())
        self.assertEqual(self.app.mark(), before)

    def test_the_gaussian_is_also_shown_on_an_occluded_point(self):
        self.click(40, 50, button=3)
        self.app.show_gaussian.set(True)
        self.assertGreater(self.red_at_point(40, 50), 50)

    def test_g_typed_in_a_field_stays_in_the_field(self):
        for widget in (self.app.jump_entry, self.app.mask_duration):
            self.focus(widget)
            widget.delete(0, "end")
            self.type_key("g")
            self.assertEqual(widget.get(), "g")
            self.assertFalse(self.app.show_gaussian.get())

    def test_the_gaussian_protects_a_frame_that_has_a_point_from_clicks(self):
        self.click(40, 50)
        self.app.show_gaussian.set(True)
        before = self.app.mark()
        for state, button in ((0, 1), (0x0001, 1), (0, 3)):
            self.app.draw()
            self.click(100, 90, state=state, button=button)
            self.assertEqual(self.app.mark(), before)
            self.assertIn("Clique ignorado", self.app.status.get())
        self.app.show_gaussian.set(False)
        self.click(100, 90)
        self.assertEqual(self.app.mark(), Annotation(((100, 90),)))

    def test_the_gaussian_lets_a_frame_without_a_point_be_marked_once(self):
        self.app.show_gaussian.set(True)
        self.click(40, 50)
        self.click(100, 90)
        self.assertEqual(self.app.mark(), Annotation(((40, 50),)))
        self.app.step(1)
        self.click(100, 90, button=3)
        self.assertEqual(self.app.mark(), Annotation(((100, 90),), "occluded"))

    def test_the_gaussian_does_not_block_delete_visibility_or_masks(self):
        self.app.show_gaussian.set(True)
        self.click(40, 50)
        self.app.visibility("blurred")
        self.assertEqual(self.app.mark().visibility, "blurred")
        self.press_delete()
        self.assertEqual(self.app.session.ball, {})
        self.click(40, 50)
        self.select_new_mask()

    def test_the_status_says_when_the_gaussian_leaves_points_out(self):
        points = tuple((10 * i, 50) for i in range(MAX_SPOTS + 1))
        self.app.set_mark(Annotation(points[:-1]))
        self.app.show_gaussian.set(True)
        self.assertNotIn("primeiros", self.app.status.get())
        self.app.set_mark(Annotation(points))
        self.assertIn(f"{MAX_SPOTS} primeiros pontos", self.app.status.get())
        self.click(100, 150)
        self.assertIn("Clique ignorado", self.app.status.get())
        self.assertIn(f"{MAX_SPOTS} primeiros pontos", self.app.status.get())

    def test_sigma_control_redraws_the_preview(self):
        self.click(40, 50)
        self.app.show_gaussian.set(True)
        self.app.sigma_scale.set(1)
        self.app.draw()
        narrow = self.red_at_point(44, 50)
        self.app.sigma_scale.set(20)
        self.app.root.update()
        self.assertGreater(self.red_at_point(44, 50), narrow)
        self.assertEqual(self.app.sigma_label.cget("text"), "20.0")

    def test_arrows_pan_by_a_fifth_of_the_visible_area(self):
        self.app.zoom = 8.0
        self.app.draw()
        # The view goes the way of the arrow, so the image goes the other way.
        for key, dx, dy in (("Right", -1, 0), ("Left", 1, 0), ("Down", 0, -1), ("Up", 0, 1)):
            # Tk drops a generated key while the application has no keyboard focus, which
            # Windows can take away at any moment: ask for it again and resend.
            for _ in range(5):
                self.app.pan = (0, 0)
                self.focus(self.app.canvas)
                self.type_key(key)
                if self.app.pan != (0, 0):
                    break
            width, height = self.app.canvas.winfo_width(), self.app.canvas.winfo_height()
            self.assertAlmostEqual(self.app.pan[0], dx * 0.2 * width, msg=key)
            self.assertAlmostEqual(self.app.pan[1], dy * 0.2 * height, msg=key)

    def test_old_multi_candidate_frame_loads_and_is_replaced(self):
        self.app.set_mark(Annotation(((10, 20), (30, 40)), "blurred"))
        self.assertTrue(self.app.flush_save())
        self.app.open_source(None, self.app.session_path)
        self.assertEqual(self.app.mark().candidates, ((10, 20), (30, 40)))
        self.click(100, 90)
        self.assertEqual(self.app.mark(), Annotation(((100, 90),)))
