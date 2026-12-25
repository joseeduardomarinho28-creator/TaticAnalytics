"""Tkinter ball annotation. Design inspired by the author's TracknetAnnotV2."""

import sys
import tkinter as tk
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from functools import partial
from pathlib import Path
from queue import Empty, Queue
from threading import Thread
from tkinter import filedialog, messagebox, simpledialog, ttk

from PIL import Image, ImageTk

from .exporters import export
from .frames import Frames, file_number, list_sources
from .gaussian import MAX_SPOTS, overlay
from .lock import FileLock
from .predictions import apply_predictions, read_predictions
from .session import VISIBILITIES, Annotation, MaskRect, Session
from .tracknet_export import open_export_dialog

WINDOWS = sys.platform == "win32"
SIDE_BUTTON_DIRECTION = {4: -1, 5: 1} if WINDOWS else {8: -1, 9: 1}
SIDE_BUTTON_DEBOUNCE_MS = 120
SELECT_RADIUS = 10  # original image pixels, as in TracknetAnnotV2

LABELS = ("Visível", "Borrada", "Oculta", "Ausente")


class App:
    """Ball marking window. Other modes subclass it and override the parts below `__init__`."""

    title = "Marcação de bola"
    session_suffix = ".marcacao.json"
    session_type = Session
    playlist = ()  # sources of the side list, which exists once a list is opened
    listbox = side = None
    opening = "Abra um vídeo, uma pasta de imagens ou uma sessão."
    hint = (
        "Clique: bola visível · Direito: bola oculta · "
        "Shift + clique esquerdo: outro candidato\n"
        "Delete: remove o selecionado · "
        "Roda para zoom · Ctrl + arrastar, botão do meio ou setas para mover"
    )

    def __init__(self, root):
        self.root = root
        self.frames = self.session = self.session_path = self.lock = None
        self.photo = None
        self.export_events = None
        self.tracknet_dialog = None
        self.save_pool = ThreadPoolExecutor(max_workers=1)
        self.save_job = self.save_callback = None
        self.dirty = False
        self.redraw = None
        self.last_side_click = {}
        self.selected_mask = self.selected_point = None
        self.zoom = 1.0
        self.pan = (0, 0)
        self.view = None
        self.mask_mode = tk.BooleanVar()
        self.mask_mode.trace_add("write", lambda *_: self.change_mode())
        self.show_gaussian = tk.BooleanVar()  # only ball mode has a control for it
        self.show_gaussian.trace_add("write", lambda *_: self.draw())
        self.drag = None
        self.anchor = None

        root.title(f"TaticAnalytics · {self.title}")
        root.geometry("1024x740")
        root.protocol("WM_DELETE_WINDOW", self.close)

        menu = tk.Menu(root)
        files = tk.Menu(menu, tearoff=False)
        for label, action in self.menu_commands():
            files.add_command(label=label, command=action)
        menu.add_cascade(label="Arquivo", menu=files)
        root.config(menu=menu)

        bar = ttk.Frame(root, padding=6)
        bar.pack(fill="x")
        for label, action in (
            ("◀ Anterior [A]", lambda: self.step(-1)),
            ("Próximo [D] ▶", lambda: self.step(1)),
            *self.search_commands(),
        ):
            ttk.Button(bar, text=label, command=action).pack(side="left", padx=2)
        self.jump_entry = ttk.Entry(bar, width=7)
        self.jump_entry.pack(side="left", padx=(12, 2))
        ttk.Button(bar, text="Ir ao quadro", command=self.jump).pack(side="left")

        tools = ttk.Frame(root, padding=(6, 0, 6, 6))
        tools.pack(fill="x")
        self.build_tools(tools)
        for key in ("<Return>", "<KP_Enter>"):
            self.jump_entry.bind(key, lambda _: self.jump())

        self.status = tk.StringVar(value=self.opening)
        ttk.Label(root, textvariable=self.status, padding=6).pack(side="bottom", fill="x")
        self.progress = ttk.Progressbar(root, mode="determinate")
        ttk.Label(
            root,
            text=self.hint,
            padding=6,
        ).pack(side="bottom", fill="x")
        self.canvas = tk.Canvas(root, bg="#171b20", highlightthickness=0, takefocus=True)
        self.canvas.pack(fill="both", expand=True)
        for event, action in (
            ("<Configure>", lambda _: self.draw()),
            ("<Enter>", self.hover),
            ("<MouseWheel>", self.wheel),
            ("<ButtonPress-1>", self.press),
            ("<B1-Motion>", self.motion),
            ("<ButtonRelease-1>", self.release),
            ("<Button-3>", self.mark_occluded),
            ("<ButtonPress-2>", self.pan_start),
            ("<B2-Motion>", self.pan_motion),
            ("<ButtonRelease-2>", lambda _: self.pan_end()),
        ):
            self.canvas.bind(event, action)
        if not WINDOWS:
            self.canvas.bind("<Button-4>", self.wheel)
            self.canvas.bind("<Button-5>", self.wheel)
        for button in SIDE_BUTTON_DIRECTION:
            try:
                self.canvas.bind(f"<Button-{button}>", self.side_click)
            except tk.TclError:
                break
        self.bind("Delete", self.delete_selected)
        root.bind("<Control-KeyPress-Delete>", lambda _: "break")
        for key, action in (
            ("a", lambda: self.step(-1)),
            ("d", lambda: self.step(1)),
            ("r", self.reset_view),
            *self.mode_keys(),
        ):
            self.bind(key, action)
        for key, dx, dy in (("Left", -1, 0), ("Right", 1, 0), ("Up", 0, -1), ("Down", 0, 1)):
            self.bind(key, partial(self.pan_step, dx, dy))

    def menu_commands(self):
        return (
            ("Abrir vídeo…", self.open_video),
            ("Abrir pasta…", self.open_folder),
            ("Abrir lista de vídeos ou pastas…", self.open_list),
            ("Carregar pontos previstos (CSV)…", self.load_predictions),
            ("Identificar marcador...", self.identify_annotator),
            ("Retomar sessão…", self.resume),
            ("Exportar CSV…", lambda: self.start_export("csv")),
            ("Exportar JSON…", lambda: self.start_export("json")),
            ("Exportar TrackNet V2/V3…", self.export_tracknet),
        )

    def search_commands(self):
        return (
            ("Sem marcação [W]", lambda: self.search(False)),
            ("Vários candidatos [Q]", lambda: self.search(True)),
            ("Previsto [P]", self.search_predicted),
        )

    def mode_keys(self):
        return (
            ("w", lambda: self.search(False)),
            ("q", lambda: self.search(True)),
            ("p", self.search_predicted),
            ("m", lambda: self.mask_mode.set(not self.mask_mode.get())),
            ("g", lambda: self.show_gaussian.set(not self.show_gaussian.get())),
        )

    def build_tools(self, tools):
        for number, (label, visibility) in enumerate(zip(LABELS, VISIBILITIES, strict=True), 1):
            action = partial(self.visibility, visibility)
            ttk.Button(tools, text=f"{label} [{number}]", command=action).pack(side="left", padx=2)
            self.bind(str(number), action)
        ttk.Checkbutton(tools, text="Máscara [M]", variable=self.mask_mode).pack(
            side="left", padx=(12, 2)
        )
        ttk.Label(tools, text="Quadros:").pack(side="left")
        self.mask_duration = ttk.Spinbox(tools, from_=1, to=999999, width=5)
        self.mask_duration.set("1")
        self.mask_duration.pack(side="left", padx=2)
        for key in ("<Return>", "<KP_Enter>"):
            self.mask_duration.bind(key, lambda _: self.canvas.focus_set())
        ttk.Button(tools, text="Remover máscara", command=self.remove_mask).pack(
            side="left", padx=2
        )
        ttk.Button(tools, text="Restaurar zoom [R]", command=self.reset_view).pack(
            side="left", padx=2
        )
        self.build_gaussian_controls()

    def build_gaussian_controls(self):
        row = ttk.Frame(self.root, padding=(6, 0, 6, 6))
        row.pack(fill="x")
        ttk.Checkbutton(row, text="Gaussiana [G]", variable=self.show_gaussian).pack(
            side="left", padx=2
        )
        ttk.Label(row, text="Sigma:").pack(side="left", padx=(12, 2))
        self.sigma_scale = ttk.Scale(row, from_=1, to=20, value=4, length=160, takefocus=False)
        self.sigma_scale.pack(side="left")
        self.sigma_label = ttk.Label(row, text="4.0")
        self.sigma_label.pack(side="left", padx=4)
        self.sigma_scale.configure(command=self.change_sigma)

    def change_sigma(self, value):
        self.sigma_label.configure(text=f"{float(value):.1f}")
        if self.show_gaussian.get():
            self.schedule_draw()

    def gaussian_status(self, mark):
        if not self.show_gaussian.get():
            return ""
        many = mark and len(mark.candidates) > MAX_SPOTS
        limit = f" (só os {MAX_SPOTS} primeiros pontos)" if many else ""
        return f"  ·  Gaussiana ligada{limit}"

    def protected(self):
        """With the Gaussian on, a frame that has a point takes no new click."""
        if not (self.show_gaussian.get() and self.mark().candidates):
            return False
        self.draw()
        self.status.set(
            "Clique ignorado: com a gaussiana ligada, um quadro já marcado fica protegido. "
            "Desligue com G para alterar." + self.gaussian_status(self.mark())
        )
        return True

    def prepare(self, session, reader):
        """Load what the mode needs besides the frames; False means the user cancelled."""
        return True

    def source_exists(self, path):
        """Whether the source path stored in a session can be opened."""
        return Path(path).exists()

    def lock_session(self, path):
        if self.lock is not None and self.lock.covers(path):
            return self.lock
        return FileLock(
            path,
            f"A sessão {path.name} já está aberta em outra janela. "
            "Feche a outra janela antes de abrir aqui.",
        )

    def clear_selection(self):
        self.selected_mask = self.selected_point = self.anchor = None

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

    def open_list(self):
        folder = filedialog.askdirectory(
            parent=self.root, title="Abrir pasta com vídeos ou pastas de imagens"
        )
        if not folder:
            return
        try:
            found = list_sources(folder)
        except OSError as error:
            self.error(error)
            return
        if not found:
            self.error("A pasta não tem vídeos nem pastas de imagens.")
            return
        root, names = Path(folder).resolve(), []
        for path in found:
            try:
                names.append(path.relative_to(root).as_posix())
            except ValueError:
                self.error(
                    f"A lista não foi aberta: há um link para fora da pasta, para {path}. "
                    "Tire o link ou escolha outra pasta."
                )
                return
        if self.side is None:
            self.build_list()
        self.playlist = found
        self.listbox.delete(0, "end")
        self.listbox.insert("end", *names)
        if not self.open_listed(0):
            self.show_listed()

    def build_list(self):
        self.side = ttk.Frame(self.root, padding=(6, 0, 0, 0))
        self.side.pack(side="left", fill="y", before=self.canvas)
        self.listbox = tk.Listbox(self.side, width=28, exportselection=False, takefocus=False)
        scroll = ttk.Scrollbar(self.side, orient="vertical", command=self.listbox.yview)
        self.listbox.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.listbox.pack(side="left", fill="y")
        self.listbox.bind("<<ListboxSelect>>", self.pick_listed)

    def listed_index(self):
        """Where the open source is in the list, or None."""
        if self.frames is None or self.frames.path not in self.playlist:
            return None
        return self.playlist.index(self.frames.path)

    def show_listed(self):
        if self.listbox is None:
            return
        self.listbox.selection_clear(0, "end")
        if (index := self.listed_index()) is not None:
            self.listbox.selection_set(index)
            self.listbox.see(index)

    def pick_listed(self, _event):
        chosen = self.listbox.curselection()
        if chosen and chosen[0] != self.listed_index() and not self.open_listed(chosen[0]):
            self.show_listed()

    def open_listed(self, index):
        """True when the source at `index` of the list is now open."""
        path = self.playlist[index]
        self.open_source(path)
        return self.frames is not None and self.frames.path == path

    def open_source(self, path, session_path=None):
        if not self.flush_save():
            return
        reader = None
        locks = [self.lock]
        try:
            if session_path is None:
                source_path = Path(path).resolve()
                session_path = source_path.with_name(source_path.name + self.session_suffix)
            # Locked, read, and written under one name: saving through a link would replace it.
            session_path = Path(session_path).resolve()
            locks.append(self.lock_session(session_path))
            session = self.session_type.load(session_path) if session_path.exists() else None
            if path is None:
                if session is None:
                    raise ValueError("Arquivo de sessão não encontrado.")
                path = session.source.path
                if not self.source_exists(path):
                    if session.source.kind == "video":
                        path = filedialog.askopenfilename(parent=self.root, title="Localizar vídeo")
                    else:
                        path = filedialog.askdirectory(parent=self.root, title="Localizar imagens")
                    if not path:
                        return
            reader = Frames(path)
            if session is None:
                session = self.session_type(reader.source)
            elif not session.source.matches(reader.source):
                raise ValueError("O conteúdo da origem é diferente do registrado na sessão.")
            session.source = reader.source
            if not self.prepare(session, reader):
                reader.close()
                return
            reader.get(session.current_frame)
            try:
                session.save(session_path)
            except OSError as error:
                target = filedialog.asksaveasfilename(
                    parent=self.root,
                    title=f"Escolha onde salvar a sessão ({error.strerror})",
                    initialdir=Path.home(),
                    initialfile=session_path.name,
                    defaultextension=".json",
                    filetypes=[("Sessão JSON", "*.json")],
                    # An existing file is never replaced by other content: see below.
                    confirmoverwrite=False,
                )
                if not target:
                    reader.close()
                    return
                session_path = Path(target).resolve()
                if session_path in (reader.path, *reader.files):
                    raise ValueError("Escolha um arquivo separado da origem.") from error
                locks.append(self.lock_session(session_path))
                if session_path.exists():
                    session = self.own_session(session_path, reader)
                    if not self.prepare(session, reader):
                        reader.close()
                        return
                    reader.get(session.current_frame)
                session.save(session_path)
            self.lock = locks[-1]
        except (OSError, ValueError) as error:
            if reader is not None:
                reader.close()
            self.error(error)
            return
        finally:
            for lock in locks:
                if lock is not None and lock is not self.lock:
                    lock.release()
        if self.frames:
            self.frames.close()
        self.frames, self.session, self.session_path = reader, session, session_path
        self.clear_selection()
        self.reset_view()
        self.show_listed()
        self.canvas.focus_set()
        reader.prefetch(session.current_frame)

    def own_session(self, path, reader):
        """The session already in `path`, which must be one of the open source."""
        try:
            session = self.session_type.load(path)
        except ValueError:
            session = None
        if session is None or not session.source.matches(reader.source):
            raise ValueError(
                f"{path.name} não é uma sessão desta origem e não foi substituído. "
                "Abra de novo e escolha outro nome."
            )
        session.source = reader.source
        return session

    def error(self, error):
        messagebox.showerror(self.title, str(error), parent=self.root)

    def identify_annotator(self):
        if not self.session:
            return
        name = simpledialog.askstring(
            "Marcador",
            "Identificador do marcador",
            initialvalue=self.session.annotator,
            parent=self.root,
        )
        if name is not None:
            self.session.annotator = name.strip()
            self.save()

    def save(self):
        self.dirty = True
        if self.save_callback is None:
            self.save_callback = self.root.after(75, self.poll_save)

    def submit_save(self):
        self.save_job = self.save_pool.submit(self.session.snapshot().save, self.session_path)
        self.dirty = False

    def finish_save(self):
        job, self.save_job = self.save_job, None
        if job is None:
            return True
        try:
            job.result()
        except OSError as error:
            self.dirty = True
            self.error(error)
            return False
        return True

    def poll_save(self):
        self.save_callback = None
        if self.save_job is None or self.save_job.done():
            if not self.finish_save():
                return
            if self.dirty:
                self.submit_save()
        if self.save_job is not None:
            self.save_callback = self.root.after(75, self.poll_save)

    def flush_save(self):
        if self.save_callback is not None:
            self.root.after_cancel(self.save_callback)
            self.save_callback = None
        if not self.finish_save():
            return False
        if self.dirty:
            self.submit_save()
            return self.finish_save()
        return True

    def side_click(self, event):
        previous = self.last_side_click.get(event.num)
        if previous is None or not 0 <= event.time - previous < SIDE_BUTTON_DEBOUNCE_MS:
            self.last_side_click[event.num] = event.time
            self.step(SIDE_BUTTON_DIRECTION[event.num])
        return "break"

    def go(self, frame):
        if not self.session:
            return
        previous = self.session.current_frame
        if frame == previous:
            return
        try:
            self.frames.get(frame)
        except (OSError, ValueError) as error:
            self.draw()  # the frame on screen may be refused too
            self.error(error)
            return
        self.session.current_frame = frame
        self.clear_selection()
        self.save()
        self.draw()
        self.frames.prefetch(frame, 1 if frame > previous else -1)

    def step(self, offset):
        """One frame back or forward; past either end, the neighbouring source of the list."""
        if not self.session:
            return
        frame = self.session.current_frame + offset
        index = self.listed_index()
        if index is not None and not 1 <= frame <= self.session.source.frame_count:
            other = index + offset
            if 0 <= other < len(self.playlist) and self.open_listed(other):
                self.go(1 if offset > 0 else self.session.source.frame_count)
            return
        self.go(max(1, min(self.session.source.frame_count, frame)))

    def hover(self, _event):
        # A field keeps the focus: digits typed next must not mark the frame.
        if not isinstance(self.root.focus_lastfor(), tk.Entry):
            self.canvas.focus_set()

    def jump(self):
        if not self.session:
            return
        try:
            number = int(self.jump_entry.get())
        except ValueError:
            self.error("Informe o número do quadro.")
        else:
            try:
                frame = self.frame_of(number)
            except ValueError as error:
                self.error(error)
            else:
                self.go(frame)
                if self.session.current_frame == frame:
                    self.canvas.focus_set()
                    return
        self.jump_entry.focus_set()

    def frame_of(self, number):
        """The frame of a typed number: of the image file when the names have numbers."""
        numbers = [file_number(file) for file in self.frames.files]
        if not any(value is not None for value in numbers):
            return number
        if number not in numbers:
            known = [value for value in numbers if value is not None]
            raise ValueError(
                f"Nenhum arquivo com o número {number}. Vão de {min(known)} a {max(known)}."
            )
        return numbers.index(number) + 1

    def search_predicted(self):
        if self.session:
            frame = self.session.next_frame(self.session.current_frame, predicted=True)
            if frame is None:
                self.root.bell()
            else:
                self.go(frame)

    def load_predictions(self):
        if not self.session:
            self.error("Abra o vídeo ou a pasta antes de carregar os pontos previstos.")
            return
        if not self.has_image():
            return
        path = filedialog.askopenfilename(
            parent=self.root, title="Carregar pontos previstos", filetypes=[("CSV", "*.csv")]
        )
        if not path:
            return
        try:
            points = read_predictions(path, self.session.source)
        except (OSError, ValueError) as error:
            self.error(error)
            return
        if not self.has_image():
            return
        loaded, kept = apply_predictions(self.session, points)
        self.clear_selection()
        self.save()
        self.draw()
        messagebox.showinfo(
            "Pontos previstos",
            f"{loaded} pontos previstos carregados. {kept} quadros já marcados foram mantidos.",
            parent=self.root,
        )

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

    def pan_step(self, dx, dy):
        """Move the view a fifth of the visible area the way of the arrow."""
        width, height = self.canvas.winfo_width(), self.canvas.winfo_height()
        self.shift(-dx * 0.2 * width, -dy * 0.2 * height)

    def schedule_draw(self):
        if self.redraw is None:
            self.redraw = self.root.after_idle(self.draw)

    def has_image(self):
        """Whether the current frame is on screen; every change to the marks asks this first.

        The source may have changed since the last drawing, for example during the read-ahead.
        Then the screen is cleared and shows why.
        """
        if not self.session:
            return False
        if self.view is not None:
            try:
                self.frames.get(self.session.current_frame)
                return True
            except (OSError, ValueError) as error:
                self.blank(error)
                return False
        # If the image is back, the user must see it before marking.
        self.draw()
        return False

    def blank(self, error):
        """Show the reason in place of the image, with nothing left to click or change."""
        self.view = self.photo = None
        self.clear_selection()
        self.canvas.delete("all")
        reason = f"Sem imagem do quadro {self.session.current_frame}: {error}"
        width, height = self.canvas.winfo_width(), self.canvas.winfo_height()
        self.canvas.create_text(
            width / 2,
            height / 2,
            text=f"{reason}\nNenhuma marcação pode ser feita ou alterada.",
            fill="#ffffff",
            justify="center",
            width=max(1, width - 40),
        )
        self.status.set(f"{reason} Marcação bloqueada.")

    def draw(self):
        if self.redraw is not None:
            self.root.after_cancel(self.redraw)
            self.redraw = None
        self.canvas.delete("all")
        if not self.session:
            return
        frame = self.session.current_frame
        try:
            image = self.frames.get(frame)
        except (OSError, ValueError) as error:
            self.blank(error)
            return
        width, height = image.size
        cw, ch = self.canvas.winfo_width(), self.canvas.winfo_height()
        scale = min(cw / width, ch / height) * self.zoom
        sw, sh = max(1, round(width * scale)), max(1, round(height * scale))
        limit_x, limit_y = max(0, (sw - cw) / 2), max(0, (sh - ch) / 2)
        self.pan = (
            max(-limit_x, min(limit_x, self.pan[0])),
            max(-limit_y, min(limit_y, self.pan[1])),
        )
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
            gaussian = self.show_gaussian.get()
            if gaussian and (mark := self.session.ball.get(frame)) and mark.candidates:
                sigma, size = self.sigma_scale.get(), image.size
                visible = overlay(visible, (x1, y1), self.view, mark.candidates, sigma, size)
            self.photo = ImageTk.PhotoImage(visible, master=self.canvas)
            self.canvas.create_image(x1, y1, anchor="nw", image=self.photo)
        self.draw_marks(frame)
        elapsed = f"{(frame - 1) / self.frames.fps:.3f} s" if self.frames.fps else "—"
        name = f"  ·  Arquivo {self.frames.files[frame - 1].name}" if self.frames.files else ""
        self.status.set(
            f"Quadro {frame}/{self.session.source.frame_count}{name}  ·  Tempo {elapsed}  ·  "
            f"{self.status_text(frame)}  ·  Zoom {self.zoom:.1f}x"
        )

    def draw_marks(self, frame):
        left, top, sx, sy = self.view
        for mask in self.session.masks_at(frame):
            self.canvas.create_rectangle(
                left + mask.x * sx,
                top + mask.y * sy,
                left + (mask.x + mask.width) * sx,
                top + (mask.y + mask.height) * sy,
                fill="#41464c",
                stipple="gray50",
                outline="#ffffff" if mask == self.selected_mask else "#fab95d",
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
                predicted = mark.origin == "predicted"
                color = "#ff5cf0" if predicted else "#6af8af"
                if (x, y) == self.selected_point:
                    color = "#ffa500"
                self.canvas.create_line(cx - 7, cy, cx + 7, cy, fill=color, width=2)
                self.canvas.create_line(cx, cy - 7, cx, cy + 7, fill=color, width=2)
                label = f"{index} previsto" if predicted else index
                self.canvas.create_text(cx + 12, cy - 10, text=label, fill=color, anchor="w")

    def status_text(self, frame):
        mark = self.session.ball.get(frame)
        count = len(mark.candidates) if mark else 0
        label = LABELS[VISIBILITIES.index(mark.visibility)] if mark else "Sem marcação"
        total = self.session.source.frame_count
        text = f"Candidatos {count}  ·  {label}  ·  Marcados {len(self.session.ball)}/{total}"
        if pending := sum(m.origin == "predicted" for m in self.session.ball.values()):
            text += f"  ·  Previstos a conferir {pending}"
        if mark and mark.origin == "predicted":
            text += "  ·  Ponto previsto: 1 confirma, clique move"
        return text + self.gaussian_status(mark)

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
        self.schedule_draw()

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
        elif not self.has_image():
            return
        elif self.mask_mode.get():
            if (point := self.point(event)) is not None:
                x, y = point
                self.selected_mask = next(
                    (
                        mask
                        for mask in reversed(self.session.masks_at(self.session.current_frame))
                        if mask.x <= x < mask.x + mask.width and mask.y <= y < mask.y + mask.height
                    ),
                    None,
                )
                self.anchor = point
                self.draw()
        elif (point := self.point(event)) is not None and not self.protected():
            self.click_point(point, add=bool(event.state & 0x0001))

    def click_point(self, point, *, add):
        mark = self.mark()
        x, y = point
        near = [
            (cx, cy)
            for cx, cy in mark.candidates
            if (cx - x) ** 2 + (cy - y) ** 2 <= SELECT_RADIUS**2
        ]
        # On a predicted frame a plain click is the correction, even right next to the point.
        if near and (add or mark.origin != "predicted"):
            self.selected_point = min(near, key=lambda c: (c[0] - x) ** 2 + (c[1] - y) ** 2)
            self.draw()
            return
        if add and mark.origin == "predicted":
            self.status.set(
                "Confirme (1) ou mova o ponto previsto antes de adicionar outro candidato."
            )
            return
        self.selected_point = point
        if add:
            visibility = "visible" if mark.visibility == "absent" else mark.visibility
            self.set_mark(Annotation((*mark.candidates, point), visibility))
        else:
            self.set_mark(Annotation((point,)))

    def mask_box(self, point):
        x, y = self.anchor
        nx, ny = point
        mask = self.selected_mask
        if mask is None:
            return min(x, nx), min(y, ny), abs(x - nx) + 1, abs(y - ny) + 1
        source = self.session.source
        return (
            max(0, min(source.width - mask.width, mask.x + nx - x)),
            max(0, min(source.height - mask.height, mask.y + ny - y)),
            mask.width,
            mask.height,
        )

    def motion(self, event):
        if self.drag is not None:
            self.pan_motion(event)
        elif self.anchor:
            x, y, width, height = self.mask_box(self.point(event, clamp=True))
            left, top, sx, sy = self.view
            self.canvas.delete("mask-preview")
            self.canvas.create_rectangle(
                left + x * sx,
                top + y * sy,
                left + (x + width) * sx,
                top + (y + height) * sy,
                outline="#fab95d",
                dash=(4, 2),
                tags="mask-preview",
            )

    def release(self, event):
        self.pan_end()
        if not self.anchor or not self.has_image():
            return
        point = self.point(event, clamp=True)
        x, y, width, height = self.mask_box(point)
        moved = point != self.anchor
        self.anchor = None
        self.canvas.delete("mask-preview")
        if not moved:
            return
        session = self.session
        frame = session.current_frame
        if self.selected_mask is not None:
            if (x, y) == (self.selected_mask.x, self.selected_mask.y):
                return
            session.edit_mask(self.selected_mask, frame, (x, y))
            self.selected_mask = session.masks[-1]
        elif width > 1 and height > 1:
            try:
                duration = int(self.mask_duration.get())
                if duration < 1:
                    raise ValueError
            except ValueError:
                self.error("Informe uma quantidade positiva de quadros para a máscara.")
                return
            duration = min(duration, session.source.frame_count - frame + 1)
            self.selected_mask = MaskRect(
                session.next_mask_id(), frame, duration, x, y, width, height
            )
            session.add_mask(self.selected_mask)
        else:
            return
        self.save()
        self.draw()

    def remove_mask(self):
        if not self.has_image():
            return
        if self.selected_mask in self.session.masks_at(self.session.current_frame):
            self.session.edit_mask(self.selected_mask, self.session.current_frame)
            self.selected_mask = self.anchor = None
            self.save()
            self.draw()

    def mark(self):
        return self.session.ball.get(self.session.current_frame, Annotation())

    def set_mark(self, mark):
        if not self.has_image():
            return
        frame = self.session.current_frame
        self.session.set_ball(frame, mark)
        self.save()
        self.draw()

    def visibility(self, visibility):
        if self.session:
            mark = self.mark()
            self.set_mark(Annotation(() if visibility == "absent" else mark.candidates, visibility))

    def change_mode(self):
        self.clear_selection()
        self.draw()

    def mark_occluded(self, event):
        self.canvas.focus_set()
        # Ctrl or an ongoing drag means the user is panning, not marking.
        if event.state & 0x0004 or self.drag is not None or self.mask_mode.get():
            return
        if not self.has_image():
            return
        if (point := self.point(event)) is not None and not self.protected():
            self.selected_point = point
            self.set_mark(Annotation((point,), "occluded"))

    def delete_selected(self):
        if self.mask_mode.get():
            self.remove_mask()
        elif self.has_image() and self.selected_point in (mark := self.mark()).candidates:
            candidates = list(mark.candidates)
            candidates.remove(self.selected_point)
            self.selected_point = None
            kept = replace(mark, candidates=tuple(candidates))
            self.set_mark(kept if candidates else Annotation())

    def export_tracknet(self):
        if self.export_events is not None or not self.flush_save():
            return
        if self.tracknet_dialog is not None and self.tracknet_dialog.winfo_exists():
            self.tracknet_dialog.lift()
            return
        sigma = float(self.sigma_scale.get()) if hasattr(self, "sigma_scale") else 4.0
        self.tracknet_dialog = open_export_dialog(
            self.root, current_session_path=self.session_path, sigma=sigma
        )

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
        snapshot = self.session.snapshot()
        pending = sum(mark.origin == "predicted" for mark in snapshot.ball.values())
        done_message = "Gabarito exportado."
        if pending:
            done_message += f"\n{pending} pontos previstos ficaram de fora: confirme-os antes."
        self.export_done_message = done_message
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
                    messagebox.showinfo("Exportação", self.export_done_message, parent=self.root)
                return

    def close(self):
        if self.export_events is not None:
            self.root.bell()
            return
        if not self.flush_save():
            return
        self.save_pool.shutdown()
        if self.lock is not None:
            self.lock.release()
        if self.frames:
            self.frames.close()
        self.root.destroy()


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
