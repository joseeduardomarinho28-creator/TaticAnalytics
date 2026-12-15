"""Tkinter ball annotation. Design inspired by the author's TracknetAnnotV2."""

import tkinter as tk
from dataclasses import replace
from functools import partial
from pathlib import Path
from queue import Empty, Queue
from threading import Thread
from tkinter import filedialog, messagebox, simpledialog, ttk

from PIL import Image, ImageTk

from .exporters import export
from .frames import Frames
from .session import VISIBILITIES, Annotation, MaskRect, Session

LABELS = ("Visível", "Borrada", "Oculta", "Ausente")


class App:
    def __init__(self, root):
        self.root = root
        self.frames = self.session = self.session_path = None
        self.photo = None
        self.export_events = None
        self.zoom = 1.0
        self.pan = (0, 0)
        self.view = None
        self.mask_mode = tk.BooleanVar()
        self.drag = None
        self.anchor = None
        self.preview = None

        root.title("TaticAnalytics · Marcação de bola")
        root.geometry("1024x740")
        root.protocol("WM_DELETE_WINDOW", self.close)

        menu = tk.Menu(root)
        files = tk.Menu(menu, tearoff=False)
        for label, action in (
            ("Abrir vídeo…", self.open_video),
            ("Abrir pasta…", self.open_folder),
            ("Retomar sessão…", self.resume),
            ("Exportar CSV…", lambda: self.start_export("csv")),
            ("Exportar JSON…", lambda: self.start_export("json")),
        ):
            files.add_command(label=label, command=action)
        menu.add_cascade(label="Arquivo", menu=files)
        root.config(menu=menu)

        bar = ttk.Frame(root, padding=6)
        bar.pack(fill="x")
        for label, action in (
            ("◀ Anterior [A]", lambda: self.step(-1)),
            ("Próximo [D] ▶", lambda: self.step(1)),
            ("Sem marcação [W]", lambda: self.search(False)),
            ("Vários candidatos [Q]", lambda: self.search(True)),
        ):
            ttk.Button(bar, text=label, command=action).pack(side="left", padx=2)
        self.jump_entry = ttk.Entry(bar, width=7)
        self.jump_entry.pack(side="left", padx=(12, 2))
        self.jump_entry.bind("<Return>", lambda _: self.jump())
        ttk.Button(bar, text="Ir ao quadro", command=self.jump).pack(side="left")

        tools = ttk.Frame(root, padding=(6, 0, 6, 6))
        tools.pack(fill="x")
        for number, (label, visibility) in enumerate(zip(LABELS, VISIBILITIES, strict=True), 1):
            action = partial(self.visibility, visibility)
            ttk.Button(tools, text=f"{label} [{number}]", command=action).pack(side="left", padx=2)
            self.bind(str(number), action)
        ttk.Checkbutton(tools, text="Máscara [M]", variable=self.mask_mode).pack(
            side="left", padx=(12, 2)
        )
        ttk.Button(tools, text="Remover máscara", command=self.remove_mask).pack(
            side="left", padx=2
        )
        ttk.Button(tools, text="Restaurar zoom [R]", command=self.reset_view).pack(
            side="left", padx=2
        )

        self.status = tk.StringVar(value="Abra um vídeo, uma pasta de imagens ou uma sessão.")
        ttk.Label(root, textvariable=self.status, padding=6).pack(side="bottom", fill="x")
        self.progress = ttk.Progressbar(root, mode="determinate")
        ttk.Label(
            root,
            text="Clique para marcar · Direito para remover · Roda para zoom · "
            "Ctrl + arrastar, botão do meio ou setas para mover",
            padding=6,
        ).pack(side="bottom", fill="x")
        self.canvas = tk.Canvas(root, bg="#171b20", highlightthickness=0, takefocus=True)
        self.canvas.pack(fill="both", expand=True)
        for event, action in (
            ("<Configure>", lambda _: self.draw()),
            ("<MouseWheel>", self.wheel),
            ("<Button-4>", self.wheel),
            ("<Button-5>", self.wheel),
            ("<ButtonPress-1>", self.press),
            ("<B1-Motion>", self.motion),
            ("<ButtonRelease-1>", self.release),
            ("<Button-3>", self.remove_candidate),
            ("<ButtonPress-2>", self.pan_start),
            ("<B2-Motion>", self.pan_motion),
            ("<ButtonRelease-2>", lambda _: self.pan_end()),
        ):
            self.canvas.bind(event, action)
        # Mouse side-button navigation is exposed only on Tk builds that accept it.
        for button, direction in ((8, -1), (9, 1)):
            try:
                self.canvas.bind(f"<Button-{button}>", lambda _, step=direction: self.step(step))
            except tk.TclError:
                break
        for key, action in (
            ("a", lambda: self.step(-1)),
            ("d", lambda: self.step(1)),
            ("w", lambda: self.search(False)),
            ("q", lambda: self.search(True)),
            ("m", lambda: self.mask_mode.set(not self.mask_mode.get())),
            ("r", self.reset_view),
        ):
            self.bind(key, action)
        for key, dx, dy in (("Left", -1, 0), ("Right", 1, 0), ("Up", 0, -1), ("Down", 0, 1)):
            self.bind(key, lambda x=dx, y=dy: self.shift(x * 30, y * 30))

    def bind(self, key, action):
        def handler(event):
            if not isinstance(event.widget, (tk.Entry, ttk.Entry)):
                action()
                return "break"
            return None

        self.root.bind(f"<KeyPress-{key}>", handler)
        if len(key) == 1 and key.isalpha():
            self.root.bind(f"<KeyPress-{key.upper()}>", handler)

    def open_video(self):
        path = filedialog.askopenfilename(parent=self.root, title="Abrir vídeo")
        if path:
            self.open_source(path)

    def open_folder(self):
        path = filedialog.askdirectory(parent=self.root, title="Abrir pasta de imagens")
        if path:
            self.open_source(path)

    def resume(self):
        path = filedialog.askopenfilename(
            parent=self.root, title="Retomar sessão", filetypes=[("Sessão JSON", "*.json")]
        )
        if path:
            self.open_source(None, path)

    def open_source(self, path, session_path=None):
        reader = None
        try:
            if session_path is None:
                source_path = Path(path).resolve()
                session_path = source_path.with_name(source_path.name + ".marcacao.json")
            session_path = Path(session_path)
            session = Session.load(session_path) if session_path.exists() else None
            if path is None:
                if session is None:
                    raise ValueError("Arquivo de sessão não encontrado.")
                path = session.source.path
                if not Path(path).exists():
                    if session.source.kind == "video":
                        path = filedialog.askopenfilename(parent=self.root, title="Localizar vídeo")
                    else:
                        path = filedialog.askdirectory(parent=self.root, title="Localizar imagens")
                    if not path:
                        return
            reader = Frames(path)
            if session is None:
                session = Session(reader.source)
            elif not session.source.matches(reader.source):
                raise ValueError("O conteúdo da origem é diferente do registrado na sessão.")
            session.source = reader.source
            reader.get(session.current_frame)
            session.save(session_path)
        except (OSError, ValueError) as error:
            if reader is not None:
                reader.close()
            self.error(error)
            return
        if self.frames:
            self.frames.close()
        self.frames, self.session, self.session_path = reader, session, session_path
        self.reset_view()
        self.canvas.focus_set()
        reader.prefetch(session.current_frame)

    def error(self, error):
        messagebox.showerror("Marcação de bola", str(error), parent=self.root)

    def save(self):
        try:
            self.session.save(self.session_path)
        except (OSError, ValueError) as error:
            self.error(error)
            return False
        return True

    def go(self, frame):
        if not self.session:
            return
        previous = self.session.current_frame
        try:
            self.frames.get(frame)
        except (OSError, ValueError) as error:
            self.error(error)
            return
        self.session.current_frame = frame
        if not self.save():
            self.session.current_frame = previous
            return
        self.draw()
        self.frames.prefetch(frame, 1 if frame >= previous else -1)

    def step(self, offset):
        if self.session:
            self.go(
                max(1, min(self.session.source.frame_count, self.session.current_frame + offset))
            )

    def jump(self):
        if self.session:
            try:
                self.go(int(self.jump_entry.get()))
            except ValueError as error:
                self.error(error)
            self.canvas.focus_set()

    def search(self, multiple):
        if self.session:
            frame = self.session.next_frame(self.session.current_frame, multiple=multiple)
            if frame is None:
                self.root.bell()
            else:
                self.go(frame)

    def reset_view(self):
        self.zoom = 1.0
        self.pan = (0, 0)
        self.draw()

    def shift(self, dx, dy):
        if self.session:
            self.pan = (self.pan[0] + dx, self.pan[1] + dy)
            self.draw()

    def draw(self):
        self.canvas.delete("all")
        if not self.session:
            return
        frame = self.session.current_frame
        image = self.frames.get(frame)
        width, height = image.size
        cw, ch = self.canvas.winfo_width(), self.canvas.winfo_height()
        scale = min(cw / width, ch / height) * self.zoom
        sw, sh = max(1, round(width * scale)), max(1, round(height * scale))
        left = (cw - sw) / 2 + self.pan[0]
        top = (ch - sh) / 2 + self.pan[1]
        sx, sy = sw / width, sh / height
        self.view = (left, top, sx, sy)
        # Resample only the visible area, even at 8x.
        box = (max(0, left), max(0, top), min(cw, left + sw), min(ch, top + sh))
        x1, y1, x2, y2 = box
        if x2 - x1 >= 1 and y2 - y1 >= 1:
            crop = (
                (x1 - left) / sx,
                (y1 - top) / sy,
                min(width, (x2 - left) / sx),
                min(height, (y2 - top) / sy),
            )
            visible = image.resize(
                (int(x2 - x1), int(y2 - y1)), Image.Resampling.BILINEAR, box=crop
            )
            self.photo = ImageTk.PhotoImage(visible, master=self.canvas)
            self.canvas.create_image(x1, y1, anchor="nw", image=self.photo)
        for mask in self.session.masks_at(frame):
            self.canvas.create_rectangle(
                left + mask.x * sx,
                top + mask.y * sy,
                left + (mask.x + mask.width) * sx,
                top + (mask.y + mask.height) * sy,
                fill="#41464c",
                stipple="gray50",
                outline="#fab95d",
                width=2,
            )
            self.canvas.create_text(
                left + mask.x * sx + 4,
                top + mask.y * sy + 4,
                anchor="nw",
                text=f"#{mask.id}",
                fill="#fab95d",
            )
        mark = self.session.ball.get(frame)
        if mark:
            for index, (x, y) in enumerate(mark.candidates, 1):
                cx, cy = left + (x + 0.5) * sx, top + (y + 0.5) * sy
                self.canvas.create_line(cx - 7, cy, cx + 7, cy, fill="#6af8af", width=2)
                self.canvas.create_line(cx, cy - 7, cx, cy + 7, fill="#6af8af", width=2)
                self.canvas.create_text(cx + 12, cy - 10, text=index, fill="#6af8af")
        elapsed = f"{(frame - 1) / self.frames.fps:.3f} s" if self.frames.fps else "—"
        count = len(mark.candidates) if mark else 0
        label = LABELS[VISIBILITIES.index(mark.visibility)] if mark else "Sem marcação"
        total = self.session.source.frame_count
        self.status.set(
            f"Quadro {frame}/{total}  ·  Tempo {elapsed}  ·  Candidatos {count}  ·  "
            f"{label}  ·  Marcados {len(self.session.ball)}/{total}  ·  Zoom {self.zoom:.1f}x"
        )

    def wheel(self, event):
        if not self.view:
            return
        factor = 1.25 if event.num == 4 or event.delta > 0 else 0.8
        zoom = min(8.0, max(1.0, self.zoom * factor))
        factor = zoom / self.zoom
        cx, cy = self.canvas.winfo_width() / 2, self.canvas.winfo_height() / 2
        self.pan = (
            event.x - cx + (cx + self.pan[0] - event.x) * factor,
            event.y - cy + (cy + self.pan[1] - event.y) * factor,
        )
        self.zoom = zoom
        self.draw()

    def point(self, event, clamp=False):
        if not self.view:
            return None
        left, top, sx, sy = self.view
        x, y = (event.x - left) / sx, (event.y - top) / sy
        width, height = self.session.source.width, self.session.source.height
        if clamp:
            return int(max(0, min(x, width - 1))), int(max(0, min(y, height - 1)))
        if 0 <= x < width and 0 <= y < height:
            return int(x), int(y)
        return None

    def pan_start(self, event):
        self.drag = (event.x, event.y)

    def pan_motion(self, event):
        if self.drag is not None:
            x, y = self.drag
            self.drag = (event.x, event.y)
            self.shift(event.x - x, event.y - y)

    def pan_end(self):
        self.drag = None

    def press(self, event):
        self.canvas.focus_set()
        if event.state & 0x0004:
            self.pan_start(event)
        elif self.mask_mode.get():
            if self.point(event) is not None:
                self.anchor = (event.x, event.y, self.point(event))
        elif (point := self.point(event)) is not None:
            mark = self.mark()
            visibility = "visible" if mark.visibility == "absent" else mark.visibility
            self.set_mark(
                replace(mark, candidates=(*mark.candidates, point), visibility=visibility)
            )

    def motion(self, event):
        if self.drag is not None:
            self.pan_motion(event)
        elif self.anchor:
            self.canvas.delete(self.preview or "mask-preview")
            self.preview = self.canvas.create_rectangle(
                *self.anchor[:2], event.x, event.y, outline="#fab95d", dash=(4, 2)
            )

    def release(self, event):
        self.pan_end()
        if not self.anchor:
            return
        _, _, (x, y) = self.anchor
        self.anchor = None
        self.canvas.delete(self.preview or "mask-preview")
        nx, ny = self.point(event, clamp=True)
        if x == nx or y == ny:
            return
        session = self.session
        remaining = session.source.frame_count - session.current_frame + 1
        duration = simpledialog.askinteger(
            "Duração da máscara",
            f"Quantidade de quadros (1 a {remaining})",
            initialvalue=1,
            minvalue=1,
            maxvalue=remaining,
            parent=self.root,
        )
        if duration is not None:
            mask_id = max((mask.id for mask in session.masks), default=0) + 1
            session.add_mask(
                MaskRect(
                    mask_id,
                    session.current_frame,
                    duration,
                    min(x, nx),
                    min(y, ny),
                    abs(x - nx) + 1,
                    abs(y - ny) + 1,
                )
            )
            if not self.save():
                session.masks.pop()
            self.draw()

    def remove_mask(self):
        active = self.session.masks_at(self.session.current_frame) if self.session else []
        if active:
            ids = ", ".join(str(mask.id) for mask in active)
            mask_id = simpledialog.askinteger(
                "Remover máscara",
                f"Identificador da máscara ativa ({ids})",
                initialvalue=active[-1].id,
                parent=self.root,
            )
            if mask_id is None:
                return
            if mask_id not in {mask.id for mask in active}:
                self.error("A máscara indicada não está ativa neste quadro.")
                return
            previous = self.session.masks.copy()
            self.session.masks[:] = [mask for mask in previous if mask.id != mask_id]
            if not self.save():
                self.session.masks[:] = previous
            self.draw()

    def mark(self):
        return self.session.ball.get(self.session.current_frame, Annotation())

    def set_mark(self, mark):
        frame = self.session.current_frame
        previous = self.session.ball.get(frame)
        self.session.set_ball(frame, mark)
        if not self.save():
            if previous is None:
                self.session.ball.pop(frame, None)
            else:
                self.session.ball[frame] = previous
        self.draw()

    def visibility(self, visibility):
        if self.session:
            mark = self.mark()
            self.set_mark(Annotation(() if visibility == "absent" else mark.candidates, visibility))

    def remove_candidate(self, event):
        point = self.point(event)
        if point is None:
            return
        mark = self.mark()
        candidates = list(mark.candidates)
        if candidates:
            x, y = point
            index = min(
                range(len(candidates)),
                key=lambda i: (candidates[i][0] - x) ** 2 + (candidates[i][1] - y) ** 2,
            )
            candidates.pop(index)
            self.set_mark(replace(mark, candidates=tuple(candidates)))

    def start_export(self, kind):
        if not self.session or self.export_events is not None:
            return
        path = filedialog.asksaveasfilename(
            parent=self.root,
            title="Exportar gabarito",
            defaultextension=f".{kind}",
            filetypes=[(kind.upper(), f"*.{kind}")],
        )
        if not path:
            return
        target = Path(path).resolve()
        if (
            target in (self.session_path.resolve(), self.frames.path)
            or target.suffix.lower() != f".{kind}"
        ):
            self.error("Escolha um arquivo de exportação com a extensão correta.")
            return
        snapshot = replace(
            self.session, ball=self.session.ball.copy(), masks=self.session.masks.copy()
        )
        events = self.export_events = Queue()
        self.progress.configure(maximum=snapshot.source.frame_count, value=0)
        self.progress.pack(side="bottom", fill="x", padx=6, pady=3)

        def run():
            try:
                export(snapshot, target, kind, lambda done, _: events.put(("progress", done)))
            except Exception as error:
                events.put(("error", str(error)))
            else:
                events.put(("done", None))

        Thread(target=run, daemon=True).start()
        self.root.after(40, self.poll_export)

    def poll_export(self):
        while True:
            try:
                kind, value = self.export_events.get_nowait()
            except Empty:
                self.root.after(40, self.poll_export)
                return
            if kind == "progress":
                self.progress.configure(value=value)
            else:
                self.progress.pack_forget()
                self.export_events = None
                if kind == "error":
                    self.error(value)
                else:
                    messagebox.showinfo("Exportação", "Gabarito exportado.", parent=self.root)
                return

    def close(self):
        if self.export_events is not None:
            self.root.bell()
            return
        if self.frames:
            self.frames.close()
        self.root.destroy()


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
