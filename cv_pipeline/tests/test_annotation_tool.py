import csv
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from time import monotonic
from unittest.mock import patch

import cv2
import numpy as np
from PIL import Image, ImageGrab

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.annotation_tool.exporters import export
from src.annotation_tool.frames import Frames
from src.annotation_tool.session import Annotation, MaskRect, Session, Source


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.session = Session(Source("video", "clip.mp4", "a" * 64, 20, 10, 5))
        self.session.set_ball(2, Annotation(((1, 2), (3, 4)), "blurred"))
        self.session.set_ball(3, Annotation((), "absent"))
        self.mask = MaskRect(1, 2, 3, 4, 5, 8, 4)
        self.session.add_mask(self.mask)

    def test_roundtrip_and_atomic_replace(self):
        self.session.current_frame = 3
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


class AppSmokeTest(unittest.TestCase):
    def test_video_mark_mask_export_and_resume(self):
        import tkinter as tk

        from src.annotation_tool.app import App

        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"Tk display unavailable: {error}")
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
            app.open_source(clip)
            app.go(3)
            root.update()
            left, top, sx, sy = app.view
            for x, y in ((120, 90), (137, 101)):
                app.canvas.event_generate(
                    "<ButtonPress-1>", x=int(left + (x + 0.5) * sx), y=int(top + (y + 0.5) * sy)
                )
            app.visibility("blurred")
            self.assertEqual(len(app.mark().candidates), 2)
            app.canvas.event_generate("<MouseWheel>", x=450, y=270, delta=120)
            self.assertGreater(app.zoom, 1)
            app.mask_mode.set(True)
            with patch("src.annotation_tool.app.simpledialog.askinteger", return_value=2):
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
