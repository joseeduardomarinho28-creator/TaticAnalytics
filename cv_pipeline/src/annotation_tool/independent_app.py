"""Independent marking window: who is on the pitch and where, without any tracker output."""

import argparse
import tkinter as tk
from functools import partial
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

from .identities import check_destinations
from .independent import MAX_STEP, IndependentSession, export_independent
from .segment_app import SegmentApp, button

ACTIVE, MARKED, OCCLUDED, REFERENCE = "#5cc8ff", "#6af8af", "#ffa500", "#9aa3ad"
PICK_RADIUS = 10  # screen pixels, so zooming separates people who stand together


class IndependentApp(SegmentApp):
    title = "Marcação independente"
    session_suffix = ".independente.json"
    session_type = IndependentSession
    opening = "Abra o vídeo e a calibração da câmera, ou retome uma sessão."
    hint = (
        "Clique no pé: marca a pessoa ativa e vai à próxima amostra (sem pessoa ativa, cria uma "
        "nova) · Direito: escondida, posição estimada\n"
        "X: ausente nesta amostra · Z: ausente em todas as que faltam · Delete: remove a marca · "
        "Q/E: amostras · Cinza: sua marca na amostra anterior"
    )

    def __init__(self, root, calibration=None):
        self.requested = calibration
        self.active = None
        super().__init__(root)

    def menu_commands(self):
        return (
            ("Abrir vídeo…", self.open_video),
            ("Identificar marcador...", self.identify_annotator),
            ("Intervalo entre amostras…", self.ask_step),
            ("Semente do sorteio…", self.set_seed),
            ("Retomar sessão…", self.resume),
            ("Exportar gabarito…", self.export),
        )

    def search_commands(self):
        return (
            ("◀ Amostra [Q]", partial(self.step_sample, -1)),
            ("Amostra [E] ▶", partial(self.step_sample, 1)),
            ("Próxima sem resposta [W]", self.next_pending),
        )

    def mode_keys(self):
        return (
            ("q", partial(self.step_sample, -1)),
            ("e", partial(self.step_sample, 1)),
            ("w", self.next_pending),
            ("i", self.start_segment),
            ("f", self.end_segment),
            ("n", self.release_person),
            ("x", self.mark_absent),
            ("z", self.mark_absent_rest),
            ("c", self.confirm),
        )

    def build_tools(self, tools):
        self.segment_tools(tools)
        people = ttk.Frame(tools)
        people.pack(fill="x", pady=(4, 0))
        for label, action in (
            ("Outra pessoa [N]", self.release_person),
            ("Ausente aqui [X]", self.mark_absent),
            ("Ausente nas que faltam [Z]", self.mark_absent_rest),
            ("Excluir pessoa", self.erase_person),
            ("Conferir trecho [C]", self.confirm),
        ):
            button(people, label, action)

    def prepare(self, session, reader):
        path, self.requested = self.requested or self.stored(session.calibration_path), None
        path = path or self.ask_file("Calibração da câmera deste vídeo (camera_calibration.json)")
        if not path:
            return False
        session.attach(path)
        self.active = self.segment_start = None
        return True

    def ask_step(self):
        if not self.session:
            return
        step = simpledialog.askinteger(
            "Intervalo entre amostras",
            "Marcar um quadro a cada quantos? (fixo depois do primeiro trecho)",
            initialvalue=self.session.sample_step,
            minvalue=1,
            maxvalue=MAX_STEP,
            parent=self.root,
        )
        if step is not None:
            self.change(self.session.set_step, step)

    # Samples

    def segment(self):
        return self.session and self.session.segment_at(self.session.current_frame)

    def go_sample(self, frame):
        previous = self.session.current_frame
        self.go(frame)
        if self.session.current_frame == frame != previous:
            # The next click needs the next sample, not the next frame.
            step = self.session.sample_step
            self.frames.prefetch(frame, step if frame > previous else -step)

    def step_sample(self, direction):
        if not self.session:
            return
        frame = self.session.current_frame
        samples = [f for item in self.session.segments for f in self.session.samples(item)]
        if direction > 0:
            target = min((f for f in samples if f > frame), default=None)
        else:
            target = max((f for f in samples if f < frame), default=None)
        if target is None:
            self.root.bell()
        else:
            self.go_sample(target)

    def next_pending(self):
        if not self.session:
            return
        here = self.session.current_frame, self.active or ""
        targets = [item for part in self.session.segments for item in self.session.pending(part)]
        target = min((t for t in targets if t > here), default=min(targets, default=None))
        if target is None:
            self.root.bell()
            return
        self.go_sample(target[0])
        self.active = target[1]
        self.draw()

    # People

    def current_person(self):
        """The active person, if they belong to the segment on screen."""
        segment = self.segment()
        return self.active if segment and self.active in self.session.people(segment) else None

    def press(self, event):
        self.canvas.focus_set()
        if event.state & 0x0004:
            self.pan_start(event)
        elif self.has_image() and (point := self.point(event)) is not None:
            self.mark(point, "visible")

    def mark_occluded(self, event):
        self.canvas.focus_set()
        if event.state & 0x0004 or self.drag is not None:
            return
        if self.has_image() and (point := self.point(event)) is not None:
            self.mark(point, "occluded")

    def person_near(self, point):
        hits = []
        for person, marked in self.session.people(self.segment()).items():
            mark = marked.get(self.session.current_frame)
            if mark and mark.point:
                away = (mark.point[0] - point[0]) ** 2 + (mark.point[1] - point[1]) ** 2
                hits.append((away, person))
        away, person = min(hits, default=(None, None))
        return person if person and away <= (PICK_RADIUS / self.view[2]) ** 2 else None

    def mark(self, point, state):
        frame = self.session.current_frame
        if self.session.sampled_segment(frame) is None:
            self.root.bell()  # the status says that this frame is not a sample
            return
        person = self.current_person()
        if person is None and (near := self.person_near(point)):
            self.active = near
            self.draw()
            return
        self.answer(person or self.session.new_person(), state, point)

    def answer(self, person, state, point=None):
        """Save one answer and go to the next sample that this person still needs."""
        frame, segment = self.session.current_frame, self.segment()
        correction = (frame, person) in self.session.marks
        if not self.change(self.session.place, frame, person, state, point):
            return
        self.active = person
        if correction:
            self.draw()
        else:
            self.advance(segment, person)

    def advance(self, segment, person):
        frame = self.session.current_frame
        pending = self.session.pending_samples(segment, person)
        if pending:
            self.go_sample(next((f for f in pending if f > frame), pending[0]))
        else:
            self.active = None
            self.go_sample(segment.start)
        self.draw()

    def with_person(self):
        """Segment and active person, or None, with a bell if there is an image."""
        if self.session and not self.has_image():
            return None
        person = self.session and self.current_person()
        if not person:
            self.root.bell()
            return None
        return self.segment(), person

    def release_person(self):
        self.active = None
        self.draw()

    def mark_absent(self):
        if found := self.with_person():
            if self.session.sampled_segment(self.session.current_frame) is None:
                self.root.bell()
            else:
                self.answer(found[1], "absent")

    def mark_absent_rest(self):
        if (found := self.with_person()) and self.change(self.session.absent_in_pending, *found):
            self.advance(*found)

    def delete_selected(self):
        if found := self.with_person():
            frame = self.session.current_frame
            if (frame, found[1]) in self.session.marks:
                self.change(self.session.erase, frame, found[1])
            else:
                self.root.bell()

    def erase_person(self):
        if (found := self.with_person()) and messagebox.askyesno(
            self.title,
            f"Apagar todas as marcas de {found[1]} neste trecho?",
            default="no",
            parent=self.root,
        ):
            self.active = None
            self.change(self.session.erase_person, *found)

    def confirm(self):
        if self.session and not self.has_image():
            return
        segment = self.segment()
        if not segment:
            self.root.bell()
            return
        if pending := self.session.pending(segment):
            self.error(f"Faltam {len(pending)} respostas neste trecho. Use W para achar.")
            return
        people, samples = len(self.session.people(segment)), len(self.session.samples(segment))
        if messagebox.askyesno(
            self.title,
            f"O trecho tem {people} pessoas em {samples} amostras. Você conferiu todas as amostras "
            "e ninguém em campo ficou sem marca?",
            default="no",
            parent=self.root,
        ):
            self.change(self.session.confirm, segment)

    # Display

    def draw_marks(self, frame):
        segment = self.session.segment_at(frame)
        if segment is None:
            return
        left, top, sx, sy = self.view
        active = self.current_person()
        for person, marked in self.session.people(segment).items():
            mark = marked.get(frame)
            if mark and mark.point:
                x, y = left + (mark.point[0] + 0.5) * sx, top + (mark.point[1] + 0.5) * sy
                color = OCCLUDED if mark.state == "occluded" else MARKED
                color = ACTIVE if person == active else color
                self.canvas.create_line(x - 7, y, x + 7, y, fill=color, width=2)
                self.canvas.create_line(x, y - 7, x, y + 7, fill=color, width=2)
                text = person + (" (escondida)" if mark.state == "occluded" else "")
                self.canvas.create_text(x, y + 9, anchor="n", text=text, fill=color)
            elif person == active and mark is None:
                self.draw_reference(frame, person, marked)

    def draw_reference(self, frame, person, marked):
        """Where the annotator marked this person before. It is never saved as a position."""
        before = [f for f, mark in marked.items() if f < frame and mark.point]
        if not before:
            return
        metres = self.session.metres(max(before), marked[max(before)].point)
        pixel = self.session.pixel(frame, metres)
        if pixel is None:
            return
        left, top, sx, sy = self.view
        x, y = left + pixel[0] * sx, top + pixel[1] * sy
        self.canvas.create_oval(x - 9, y - 9, x + 9, y + 9, outline=REFERENCE, dash=(3, 3))
        self.canvas.create_text(
            x, y + 11, anchor="n", text=f"{person} no quadro {max(before)}", fill=REFERENCE
        )

    def status_text(self, frame):
        session, segment = self.session, self.session.segment_at(frame)
        if session.excluded_at(frame):
            where = "Janela excluída"
        elif segment is None:
            where = "Fora dos trechos"
        else:
            samples = session.samples(segment)
            place = (
                f"amostra {samples.index(frame) + 1}/{len(samples)}"
                if frame in samples
                else "NÃO é amostra"
            )
            state = (
                "conferido"
                if segment.id in session.confirmed
                else f"faltam {len(session.pending(segment))}, sem conferir"
            )
            where = f"Trecho {segment.start} a {segment.end}: {place}, {state}"
        parts = [where, f"1 a cada {session.sample_step} quadros"]
        parts.append(f"Conferidos {len(session.confirmed)}/{len(session.segments)}")
        if self.segment_start is not None:
            parts.append(f"Início em {self.segment_start}")
        parts.append(f"Pessoa ativa {self.current_person() or 'nova'}")
        return "  ·  ".join(parts)

    def export(self):
        if not self.session:
            return
        ready, total = len(self.session.confirmed), len(self.session.segments)
        if not ready:
            self.error("Nenhum trecho foi conferido. Termine as marcas e use C.")
            return
        if ready < total and not messagebox.askyesno(
            self.title,
            f"Só {ready} de {total} trechos foram conferidos. Exportar apenas esses? Os outros "
            "ficam declarados no gabarito como não terminados.",
            parent=self.root,
        ):
            return
        path = filedialog.asksaveasfilename(
            parent=self.root,
            title="Exportar gabarito independente",
            defaultextension=".json",
            filetypes=[("Gabarito JSON", "*.json")],
        )
        if not path:
            return
        protected = self.session_path, self.frames.path
        try:
            check_destinations(self.session, (path,), protected)
            export_independent(self.session, self.frames.fps, path, protected)
        except (OSError, ValueError) as error:
            self.error(error)
            return
        messagebox.showinfo(self.title, f"Gravado {Path(path).name}.", parent=self.root)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--video", type=Path, help="video to mark")
    parser.add_argument("--calibration", type=Path, help="camera_calibration.json of the video")
    args = parser.parse_args()
    root = tk.Tk()
    app = IndependentApp(root, args.calibration)
    if args.video:
        root.after_idle(partial(app.open_source, args.video))
    root.mainloop()


if __name__ == "__main__":
    main()
