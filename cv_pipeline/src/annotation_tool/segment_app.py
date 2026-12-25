"""What the two identity windows share: segments, excluded windows, and stored paths."""

from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

from .app import App
from .identities import (
    BAD_FRAME,
    PROTOCOL_CELL,
    PROTOCOL_WINDOW,
    STRATA,
    is_local,
)

STRATUM_LABELS = dict(zip(("Sorteado", "Difícil", "Sem estrato"), STRATA, strict=True))


def button(parent, label, action):
    ttk.Button(parent, text=label, command=action).pack(side="left", padx=2)


class SegmentApp(App):
    def __init__(self, root):
        self.segment_start = None
        super().__init__(root)

    def segment_tools(self, tools):
        row = ttk.Frame(tools)
        row.pack(fill="x")
        button(row, "Início do trecho [I]", self.start_segment)
        button(row, "Fim do trecho [F]", self.end_segment)
        self.stratum = ttk.Combobox(row, values=list(STRATUM_LABELS), state="readonly", width=12)
        self.stratum.set("Sem estrato")
        self.stratum.pack(side="left", padx=2)
        # The keys must work again once an option is chosen.
        self.stratum.bind("<<ComboboxSelected>>", lambda _: self.canvas.focus_set())
        button(row, "Excluir trecho", self.remove_segment)
        button(row, "Restaurar zoom [R]", self.reset_view)

    @staticmethod
    def stored(path):
        """A path read from a session, if it can be followed without asking for it."""
        return path if is_local(path) and Path(path).exists() else None

    def source_exists(self, path):
        return self.stored(path) is not None

    def ask_file(self, title):
        return filedialog.askopenfilename(
            parent=self.root, title=title, filetypes=[("JSON", "*.json")]
        )

    def change(self, action, *args):
        """Apply one change to the marks, then save and redraw. False if it was refused."""
        if not self.has_image():
            return False
        try:
            action(*args)
        except ValueError as error:
            self.error(error)
            return False
        self.save()
        self.draw()
        return True

    # Segments

    def start_segment(self):
        if self.has_image():
            self.segment_start = self.session.current_frame
            self.draw()

    def end_segment(self):
        if not self.has_image():
            return
        if self.segment_start is None:
            self.error("Marque antes o início do trecho.")
            return
        stratum = STRATUM_LABELS[self.stratum.get()]
        start, end = self.segment_start, self.session.current_frame
        protocol = self.session.follows_protocol(start, end)
        if stratum != "unspecified" and protocol and (bad := self.session.first_bad(start, end)):
            if messagebox.askyesno(
                self.title,
                f"A janela de {start} a {end} não pode ser marcada: o quadro {bad[0]} "
                f"{BAD_FRAME[bad[1]]}. Registrar como excluída? Ela vai aparecer no gabarito e "
                "em todo resultado.",
                default="no",
                parent=self.root,
            ) and self.change(self.session.exclude_window, start, end, stratum):
                self.segment_start = None
                self.draw()
            return
        if (
            stratum != "unspecified"
            and not protocol
            and not messagebox.askyesno(
                self.title,
                f"O trecho de {start} a {end} não é uma janela do protocolo "
                f"({PROTOCOL_WINDOW} quadros, começando em {PROTOCOL_CELL}k + 1). "
                f"Criar assim mesmo no estrato {self.stratum.get()}?",
                default="no",
                parent=self.root,
            )
        ):
            return
        if self.change(self.session.add_segment, start, end, stratum):
            self.segment_start = None
            self.draw()

    def remove_segment(self):
        if not self.has_image():
            return
        frame = self.session.current_frame
        segment, window = self.session.segment_at(frame), self.session.excluded_at(frame)
        if window:
            if messagebox.askyesno(
                self.title,
                f"Apagar o registro da janela excluída de {window.start} a {window.end}? "
                "Faça isso só se ela foi registrada por engano.",
                default="no",
                parent=self.root,
            ):
                self.change(self.session.remove_exclusion, window)
        elif not segment:
            self.root.bell()
        elif messagebox.askyesno(
            self.title,
            f"Excluir o trecho de {segment.start} a {segment.end} e todas as marcações dele?",
            default="no",
            parent=self.root,
        ):
            self.clear_selection()
            self.change(self.session.remove_segment, segment)

    def set_seed(self):
        if not self.session:
            return
        seed = simpledialog.askinteger(
            "Semente do sorteio",
            "Semente usada para sortear os trechos",
            initialvalue=self.session.stratum_seed,
            minvalue=0,
            maxvalue=2**63 - 1,
            parent=self.root,
        )
        if seed is not None:
            self.session.stratum_seed = seed
            self.save()

    # The base window's ball actions do not exist here.

    def mark_occluded(self, _event):
        pass

    def motion(self, event):
        self.pan_motion(event)

    def release(self, _event):
        self.pan_end()
