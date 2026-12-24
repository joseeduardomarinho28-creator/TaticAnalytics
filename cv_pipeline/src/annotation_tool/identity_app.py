"""Identity marking window: which tracker IDs are the same person."""

import argparse
import tkinter as tk
from functools import partial
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

from .app import App
from .identities import (
    NOT_A_PERSON,
    STRATA,
    IdentitySession,
    complete_segments,
    export_identities,
    find_boxes,
    load_run,
)

STRATUM_LABELS = dict(zip(("Sorteado", "Difícil", "Sem estrato"), STRATA, strict=True))
SELECTED, ACTIVE, MARKED, PENDING, OUTSIDE = "#ffa500", "#5cc8ff", "#6af8af", "#ffe45c", "#9aa3ad"


class IdentityApp(App):
    title = "Marcação de identidades"
    session_suffix = ".identidades.json"
    session_type = IdentitySession
    opening = "Abra o vídeo e depois a pasta do rastreamento, ou retome uma sessão."
    hint = (
        "Clique: seleciona a caixa · Shift + clique: mesma pessoa que a ativa · "
        "Delete: remove a marcação do selecionado\n"
        "Amarelo: falta marcar · Verde: marcado · Azul: pessoa ativa · "
        "Roda para zoom · Ctrl + arrastar, botão do meio ou setas para mover"
    )

    def __init__(self, root, tracking=None, boxes=None):
        self.requested = tracking, boxes
        self.selected = self.active = self.segment_start = None
        super().__init__(root)

    def menu_commands(self):
        return (
            ("Abrir vídeo…", self.open_video),
            ("Identificar marcador...", self.identify_annotator),
            ("Semente do sorteio…", self.set_seed),
            ("Retomar sessão…", self.resume),
            ("Exportar gabarito…", self.export),
        )

    def search_commands(self):
        return (("Próximo sem marcação [W]", self.next_pending),)

    def mode_keys(self):
        return (
            ("w", self.next_pending),
            ("i", self.start_segment),
            ("f", self.end_segment),
            ("n", self.mark_new),
            ("e", self.mark_active),
            ("x", self.mark_not_person),
            ("s", self.split),
            ("j", self.join),
        )

    def build_tools(self, tools):
        def button(parent, label, action):
            ttk.Button(parent, text=label, command=action).pack(side="left", padx=2)

        segments, people = ttk.Frame(tools), ttk.Frame(tools)
        segments.pack(fill="x")
        people.pack(fill="x", pady=(4, 0))
        button(segments, "Início do trecho [I]", self.start_segment)
        button(segments, "Fim do trecho [F]", self.end_segment)
        self.stratum = ttk.Combobox(
            segments, values=list(STRATUM_LABELS), state="readonly", width=12
        )
        self.stratum.set("Sem estrato")
        self.stratum.pack(side="left", padx=2)
        # The keys must work again once an option is chosen.
        self.stratum.bind("<<ComboboxSelected>>", lambda _: self.canvas.focus_set())
        button(segments, "Excluir trecho", self.remove_segment)
        button(segments, "Restaurar zoom [R]", self.reset_view)
        for label, action in (
            ("Pessoa nova [N]", self.mark_new),
            ("Mesma pessoa [E]", self.mark_active),
            ("Não é pessoa [X]", self.mark_not_person),
            ("Separar daqui [S]", self.split),
            ("Juntar de novo [J]", self.join),
        ):
            button(people, label, action)

    def prepare(self, session, reader):
        (folder, boxes), self.requested = self.requested, (None, None)
        if folder is None and Path(session.run_path or "?").is_dir():
            folder, boxes = session.run_path, session.boxes_path
        if folder is None:
            folder = filedialog.askdirectory(
                parent=self.root, title="Pasta do rastreamento (contém work/batches)"
            )
            if not folder:
                return False
        if boxes is None or not Path(boxes).exists():
            boxes = find_boxes(folder) or filedialog.askopenfilename(
                parent=self.root,
                title="Arquivo de caixas deste rastreamento",
                filetypes=[("Caixas JSON", "*.json")],
            )
            if not boxes:
                return False
        session.attach(load_run(folder, boxes, session.source.frame_count))
        self.active = self.segment_start = None
        return True

    def clear_selection(self):
        super().clear_selection()
        self.selected = None

    def change(self, action, *args):
        """Apply one change to the marks, then save and redraw. False if it was refused."""
        if not self.session:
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
        if self.session:
            self.segment_start = self.session.current_frame
            self.draw()

    def end_segment(self):
        if not self.session:
            return
        if self.segment_start is None:
            self.error("Marque antes o início do trecho.")
            return
        stratum = STRATUM_LABELS[self.stratum.get()]
        end = self.session.current_frame
        if self.change(self.session.add_segment, self.segment_start, end, stratum):
            self.segment_start = None
            self.draw()

    def remove_segment(self):
        segment = self.session and self.session.segment_at(self.session.current_frame)
        if not segment:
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

    # People

    def press(self, event):
        self.canvas.focus_set()
        if event.state & 0x0004:
            self.pan_start(event)
        elif (point := self.point(event)) is not None:
            same_person = bool(event.state & 0x0001)
            self.select(self.track_near(point), activate=not same_person)
            if same_person and self.selected is not None:
                self.mark_active()

    def track_near(self, point):
        x, y = point[0] + 0.5, point[1] + 0.5
        hits = []
        for track, seen in self.session.run.frames.get(self.session.current_frame, {}).items():
            x1, y1, x2, y2 = seen.box
            if x1 <= x <= x2 and y1 <= y <= y2:
                hits.append((((x1 + x2) / 2 - x) ** 2 + ((y1 + y2) / 2 - y) ** 2, track))
        return min(hits)[1] if hits else None

    def person(self, track):
        frame = self.session.current_frame
        segment = self.session.segment_at(frame)
        return self.session.person_at(segment, frame, track) if segment else None

    def select(self, track, *, activate=True):
        """Select a box. The person of a marked box becomes the active one."""
        self.selected = track
        if activate and track is not None and self.person(track) not in (None, NOT_A_PERSON):
            self.active = self.person(track)
        self.draw()

    def mark(self, person):
        if not self.session:
            return
        if self.selected is None:
            self.root.bell()
            return
        frame = self.session.current_frame
        if self.change(self.session.assign, frame, self.selected, person) and person not in (
            None,
            NOT_A_PERSON,
        ):
            self.active = person
            self.draw()

    def mark_new(self):
        if self.session:
            self.mark(self.session.new_person())

    def mark_active(self):
        if self.active is None:
            self.root.bell()
        else:
            self.mark(self.active)

    def mark_not_person(self):
        self.mark(NOT_A_PERSON)

    def delete_selected(self):
        self.mark(None)

    def split(self):
        if self.session and self.selected is not None:
            self.change(self.session.split, self.session.current_frame, self.selected)

    def join(self):
        if self.session and self.selected is not None:
            self.change(self.session.join, self.session.current_frame, self.selected)

    def next_pending(self):
        if not self.session:
            return
        target = self.session.next_pending(self.session.current_frame, self.selected)
        if target is None:
            self.root.bell()
            return
        frame, track = target
        self.go(frame)
        if self.session.current_frame == frame:
            self.select(track)

    # Display

    def draw_marks(self, frame):
        left, top, sx, sy = self.view
        inside = self.session.segment_at(frame) is not None
        for track, seen in self.session.run.frames.get(frame, {}).items():
            person = self.person(track)
            if track == self.selected:
                color = SELECTED
            elif not inside or person == NOT_A_PERSON:
                color = OUTSIDE
            elif person is None:
                color = PENDING
            else:
                color = ACTIVE if person == self.active else MARKED
            x1, y1, x2, y2 = seen.box
            self.canvas.create_rectangle(
                left + x1 * sx,
                top + y1 * sy,
                left + x2 * sx,
                top + y2 * sy,
                outline=color,
                width=3 if track == self.selected else 2,
            )
            text = f"{track}" if not inside else f"{track} · {person or '?'}"
            x, y = left + (x1 + x2) / 2 * sx, top + y1 * sy - 3
            for offset, fill in ((1, "#000000"), (0, color)):
                self.canvas.create_text(x + offset, y + offset, anchor="s", text=text, fill=fill)

    def status_text(self, frame):
        session = self.session
        segment = session.segment_at(frame)
        if segment is None:
            where = "Fora dos trechos"
        else:
            left = len(session.pending(segment))
            where = f"Trecho {segment.start} a {segment.end}: faltam {left}"
        parts = [where, f"Completos {len(complete_segments(session))}/{len(session.segments)}"]
        if self.segment_start is not None:
            parts.append(f"Início em {self.segment_start}")
        parts.append(f"Pessoa ativa {self.active or '—'}")
        return "  ·  ".join(parts)

    # The base window's ball actions do not exist here.

    def mark_occluded(self, _event):
        pass

    def motion(self, event):
        self.pan_motion(event)

    def release(self, _event):
        self.pan_end()

    def export(self):
        if not self.session:
            return
        ready, total = len(complete_segments(self.session)), len(self.session.segments)
        if not ready:
            self.error("Nenhum trecho está completo. Use W para achar o que falta.")
            return
        if ready < total and not messagebox.askyesno(
            self.title,
            f"Só {ready} de {total} trechos estão completos. Exportar apenas esses?",
            parent=self.root,
        ):
            return
        path = filedialog.asksaveasfilename(
            parent=self.root,
            title="Exportar gabarito de identidades",
            defaultextension=".json",
            filetypes=[("Gabarito JSON", "*.json")],
        )
        if not path:
            return
        target = Path(path).resolve()
        pairs = target.with_name(f"{target.stem}.pares.json")
        run = self.session.run
        sources = [Path(run.path), Path(run.boxes_path)]
        if (
            target.suffix.lower() != ".json"
            or {target, pairs} & {self.session_path.resolve(), self.frames.path}
            or any(target.is_relative_to(source) for source in sources)
        ):
            self.error("Escolha um arquivo .json fora da pasta do rastreamento.")
            return
        if pairs.exists() and not messagebox.askyesno(
            self.title, f"Substituir {pairs.name}?", default="no", parent=self.root
        ):
            return
        try:
            export_identities(self.session, self.frames.fps, target, pairs)
        except (OSError, ValueError) as error:
            self.error(error)
            return
        messagebox.showinfo(self.title, f"Gravados {target.name} e {pairs.name}.", parent=self.root)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--video", type=Path, help="video that was tracked")
    parser.add_argument("--tracking", type=Path, help="run folder with work/batches")
    parser.add_argument("--boxes", type=Path, help="boxes file or folder of the same run")
    args = parser.parse_args()
    root = tk.Tk()
    app = IdentityApp(root, args.tracking, args.boxes)
    if args.video:
        root.after_idle(partial(app.open_source, args.video))
    root.mainloop()


if __name__ == "__main__":
    main()
