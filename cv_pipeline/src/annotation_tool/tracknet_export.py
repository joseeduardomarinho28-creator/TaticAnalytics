"""TrackNet V2/V3 dataset exporter with match-level splits and image masks."""

import csv
import json
import math
import random
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from queue import Empty, Queue
from threading import Thread

import cv2
import numpy as np

from .frames import Frames
from .session import VISIBILITIES, Annotation, MaskRect, Session, Source, integer

GT_WIDTH, GT_HEIGHT = 640, 360
MASK_COLOR = (128, 128, 128)
VALID_SPLITS = ("train", "val", "test")
VALID_ORIGINS = ("manual", "predicted")
VALID_FORMATS = ("v2", "v3")


def natural_key(value: str):
    return [int(part) if part.isdigit() else part.lower() for part in re.split(r"(\d+)", value)]


@dataclass(frozen=True)
class ClipSpec:
    """One annotated clip belonging to a match."""

    match_name: str
    clip_name: str
    session_path: Path
    source_path: Path | None = None

    def __post_init__(self):
        _validate_segment(self.match_name, "Nome da partida")
        _validate_segment(self.clip_name, "Nome do clip")
        object.__setattr__(self, "session_path", Path(self.session_path))
        if self.source_path is not None:
            object.__setattr__(self, "source_path", Path(self.source_path))


@dataclass(frozen=True)
class ExportSummary:
    format: str
    out_root: Path
    total_frames: int
    splits: dict[str, int]
    match_splits: dict[str, str]


def _validate_segment(name: str, label: str) -> str:
    if (
        not isinstance(name, str)
        or not name
        or name != name.strip()
        or name in (".", "..")
        or any(sep in name for sep in ("/", "\\", ":", "\0"))
    ):
        raise ValueError(f"{label} inválido: {name!r}")
    return name


def find_repo_root(start: Path | None = None) -> Path | None:
    """Locate the enclosing git repository root, if any."""
    origin = Path(start).resolve() if start is not None else Path(__file__).resolve()
    for candidate in (origin, *origin.parents):
        if (candidate / ".git").exists():
            return candidate
    return None


def _is_relative_to(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False


def validate_output_dir(
    out_root: str | Path,
    *,
    repo_root: Path | None = None,
    protected_paths: tuple[Path, ...] = (),
) -> Path:
    """Ensure the export destination is outside the repository and safe from inputs."""
    resolved = Path(out_root).resolve()
    effective_repo = find_repo_root() if repo_root is None else Path(repo_root).resolve()
    if effective_repo is not None and _is_relative_to(resolved, effective_repo):
        raise ValueError("O destino da exportação deve ficar fora do repositório.")
    for protected in protected_paths:
        target = Path(protected).resolve()
        if (
            resolved == target
            or _is_relative_to(resolved, target)
            or _is_relative_to(target, resolved)
        ):
            raise ValueError(
                "O destino da exportação não pode coincidir com nem conter "
                "sessões ou vídeos de entrada."
            )
    return resolved


def load_export_session(path: str | Path) -> Session:
    """Load an untrusted annotation session JSON, preserving predicted annotations."""
    session_path = Path(path)
    try:
        data = json.loads(session_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"Sessão inválida ({session_path.name}): {error}") from error
    if not isinstance(data, dict):
        raise ValueError(f"Sessão inválida ({session_path.name}): objeto JSON esperado.")
    try:
        integer(data["version"], 1, 1)
        source_data = data["source"]
        if not isinstance(source_data, dict):
            raise ValueError("Metadados de origem inválidos.")
        session = Session(Source(**source_data))
        session.current_frame = session.frame(data["current_frame"])
        session.annotator = data.get("annotator", "")
        if not isinstance(session.annotator, str):
            raise ValueError("Identificador de marcador inválido.")
        annotations = data["annotations"]
        if not isinstance(annotations, dict) or not isinstance(annotations.get("ball"), dict):
            raise ValueError("Bloco de anotações inválido.")
        for frame_key, mark in annotations["ball"].items():
            if not isinstance(frame_key, str) or not frame_key.isdigit():
                raise ValueError(f"Número de quadro inválido: {frame_key!r}")
            frame = session.frame(int(frame_key))
            if not isinstance(mark, dict):
                raise ValueError(f"Anotação inválida no quadro {frame}.")
            visibility = mark["visibility"]
            origin = mark.get("origin", "manual")
            if visibility not in VISIBILITIES or origin not in VALID_ORIGINS:
                raise ValueError(f"Visibilidade ou origem inválida no quadro {frame}.")
            raw_candidates = mark["candidates"]
            if not isinstance(raw_candidates, list):
                raise ValueError(f"Candidatos inválidos no quadro {frame}.")
            candidates = []
            for point in raw_candidates:
                if not isinstance(point, (list, tuple)) or len(point) != 2:
                    raise ValueError(f"Coordenada inválida no quadro {frame}.")
                x = integer(point[0], 0, session.source.width - 1)
                y = integer(point[1], 0, session.source.height - 1)
                candidates.append((x, y))
            if visibility == "absent" and candidates:
                raise ValueError(f"Quadro sem bola não pode ter candidatos ({frame}).")
            session.ball[frame] = Annotation(tuple(candidates), visibility, origin)
        raw_masks = data["masks"]
        if not isinstance(raw_masks, list):
            raise ValueError("Lista de máscaras inválida.")
        for mask in raw_masks:
            if not isinstance(mask, dict):
                raise ValueError("Máscara inválida.")
            session.add_mask(MaskRect(**mask))
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        raise ValueError(f"Sessão inválida ({session_path.name}): {error}") from error
    return session


def resolve_ball_label(annotation: Annotation | None) -> tuple[int, tuple[int, int] | None]:
    """Convert one frame's annotation to TrackNet (visibility, center).

    Predicted (unconfirmed) annotations are rejected rather than treated as ground truth
    or as absent frames. Occluded and absent frames map to visibility 0 (black label).
    """
    if annotation is None:
        raise ValueError("anotação pendente")
    origin = getattr(annotation, "origin", "manual")
    if origin == "predicted":
        raise ValueError("previsão não confirmada")
    if origin != "manual":
        raise ValueError(f"origem inválida: {origin!r}")
    if len(annotation.candidates) > 1:
        raise ValueError("múltiplos candidatos pendentes")
    if annotation.visibility in ("visible", "blurred"):
        if len(annotation.candidates) != 1:
            raise ValueError("quadro visível sem coordenada única")
        return 1, annotation.candidates[0]
    if annotation.visibility in ("occluded", "absent"):
        return 0, None
    raise ValueError(f"visibilidade inválida: {annotation.visibility!r}")


def apply_masks(image: np.ndarray, masks: list[MaskRect]) -> np.ndarray:
    """Paint active mask rectangles onto a copy of the frame."""
    if not masks:
        return image
    masked = image.copy()
    height, width = masked.shape[:2]
    for mask in masks:
        x1, y1 = max(0, mask.x), max(0, mask.y)
        x2, y2 = min(width, mask.x + mask.width), min(height, mask.y + mask.height)
        if x1 < x2 and y1 < y2:
            masked[y1:y2, x1:x2] = MASK_COLOR
    return masked


def gaussian_heatmap(
    center: tuple[int, int] | None,
    visibility: int,
    width: int,
    height: int,
    sigma: float,
) -> np.ndarray:
    """Generate a 640x360 uint8 Gaussian heatmap (all black when visibility != 1)."""
    if not math.isfinite(sigma) or sigma <= 0:
        raise ValueError("Sigma deve ser um número positivo.")
    if visibility != 1 or center is None:
        return np.zeros((GT_HEIGHT, GT_WIDTH), dtype=np.uint8)
    x, y = center
    x_gt = x * GT_WIDTH / width
    y_gt = y * GT_HEIGHT / height
    yy, xx = np.mgrid[0:GT_HEIGHT, 0:GT_WIDTH]
    heat = np.exp(-((xx - x_gt) ** 2 + (yy - y_gt) ** 2) / (2.0 * sigma * sigma))
    return (heat * 255.0).clip(0, 255).astype(np.uint8)


def split_matches(
    match_names: list[str] | tuple[str, ...] | set[str],
    *,
    val_matches: set[str] | list[str] | tuple[str, ...] | None = None,
    test_matches: set[str] | list[str] | tuple[str, ...] | None = None,
    seed: int = 42,
) -> dict[str, str]:
    """Assign each match to train, val, or test without splitting clips across splits."""
    ordered = sorted(set(match_names), key=natural_key)
    if not ordered:
        raise ValueError("Nenhuma partida informada para exportação.")

    if val_matches is not None or test_matches is not None:
        val_set = set(val_matches or ())
        test_set = set(test_matches or ())
        known = set(ordered)
        unknown = (val_set | test_set) - known
        if unknown:
            raise ValueError(
                f"Partidas inexistentes na separação: {', '.join(sorted(unknown, key=natural_key))}"
            )
        overlap = val_set & test_set
        if overlap:
            raise ValueError(
                f"Partidas não podem estar em val e test ao mesmo tempo: "
                f"{', '.join(sorted(overlap, key=natural_key))}"
            )
        train_set = known - val_set - test_set
        if not train_set:
            raise ValueError("Pelo menos uma partida deve permanecer em train.")
        return {
            name: ("test" if name in test_set else "val" if name in val_set else "train")
            for name in ordered
        }

    # Deterministic automatic match-level split when explicit sets are omitted.
    shuffled = list(ordered)
    random.Random(seed).shuffle(shuffled)
    assignments = {name: "train" for name in ordered}
    if len(shuffled) >= 3:
        assignments[shuffled[0]] = "test"
        assignments[shuffled[1]] = "val"
    elif len(shuffled) == 2:
        assignments[shuffled[0]] = "val"
    return assignments


def _prepare_clips(clips: list[ClipSpec]) -> list[tuple[ClipSpec, Session, Path]]:
    if not clips:
        raise ValueError("Nenhum clip informado para exportação.")
    seen = set()
    prepared = []
    errors = []
    for spec in sorted(clips, key=lambda c: (natural_key(c.match_name), natural_key(c.clip_name))):
        key = (spec.match_name, spec.clip_name)
        if key in seen:
            raise ValueError(f"Clip duplicado: {spec.match_name}/{spec.clip_name}")
        seen.add(key)
        session = load_export_session(spec.session_path)
        source_path = (spec.source_path or Path(session.source.path)).resolve()
        if not source_path.exists():
            raise ValueError(
                f"Origem não encontrada para {spec.match_name}/{spec.clip_name}: {source_path}"
            )
        for frame in range(1, session.source.frame_count + 1):
            try:
                resolve_ball_label(session.ball.get(frame))
            except ValueError as exc:
                errors.append(f"{spec.match_name}/{spec.clip_name} quadro {frame}: {exc}")
                if len(errors) >= 20:
                    break
        if len(errors) >= 20:
            break
        prepared.append((spec, session, source_path))
    if errors:
        raise ValueError("Pendências encontradas antes da exportação:\n" + "\n".join(errors))
    return prepared


def _frame_stem(reader: Frames, frame: int) -> str:
    if reader.files:
        return reader.files[frame - 1].stem
    return f"frame_{frame:06d}"


def _active_masks_by_frame(session: Session) -> dict[int, list[MaskRect]]:
    by_frame: dict[int, list[MaskRect]] = {}
    for mask in session.masks:
        for frame in range(mask.start_frame, mask.start_frame + mask.duration):
            by_frame.setdefault(frame, []).append(mask)
    return by_frame


def export_tracknet_v2(
    clips: list[ClipSpec],
    out_root: str | Path,
    *,
    val_matches=None,
    test_matches=None,
    sigma: float = 4.0,
    seed: int = 42,
    overwrite: bool = False,
    progress=None,
    repo_root: Path | None = None,
) -> ExportSummary:
    """Export annotated clips in TrackNet V2 layout (frames_out, labels, gts) by match split."""
    if not math.isfinite(sigma) or sigma <= 0:
        raise ValueError("Sigma deve ser um número positivo.")
    prepared = _prepare_clips(clips)
    protected = tuple(
        path
        for spec, _session, source_path in prepared
        for path in (spec.session_path.resolve(), source_path)
    )
    resolved_out = validate_output_dir(out_root, repo_root=repo_root, protected_paths=protected)
    match_splits = split_matches(
        [spec.match_name for spec, _, _ in prepared],
        val_matches=val_matches,
        test_matches=test_matches,
        seed=seed,
    )

    # Pre-check existing output files before writing anything.
    if not overwrite:
        for spec, _session, _source_path in prepared:
            split = match_splits[spec.match_name]
            for sub in ("frames_out", "labels", "gts"):
                target_dir = resolved_out / split / sub / spec.match_name / spec.clip_name
                if target_dir.exists() and any(target_dir.iterdir()):
                    raise FileExistsError(
                        f"Destino já contém arquivos em {target_dir}. "
                        "Confirme a sobrescrita para continuar."
                    )

    total_frames = sum(session.source.frame_count for _, session, _ in prepared)
    done = 0
    split_counts = dict.fromkeys(VALID_SPLITS, 0)

    for spec, session, source_path in prepared:
        split = match_splits[spec.match_name]
        reader = Frames(source_path, capacity=1)
        try:
            if not session.source.matches(reader.source):
                raise ValueError(
                    f"O conteúdo da origem de {spec.match_name}/{spec.clip_name} difere da sessão."
                )
            frame_dir = resolved_out / split / "frames_out" / spec.match_name / spec.clip_name
            label_dir = resolved_out / split / "labels" / spec.match_name / spec.clip_name
            gt_dir = resolved_out / split / "gts" / spec.match_name / spec.clip_name
            frame_dir.mkdir(parents=True, exist_ok=True)
            label_dir.mkdir(parents=True, exist_ok=True)
            gt_dir.mkdir(parents=True, exist_ok=True)

            masks_by_frame = _active_masks_by_frame(session)
            for frame in range(1, session.source.frame_count + 1):
                visibility, center = resolve_ball_label(session.ball.get(frame))
                x, y = center if center is not None else (-1, -1)
                stem = _frame_stem(reader, frame)
                frame_path = frame_dir / f"{stem}.jpg"
                label_path = label_dir / f"{stem}.txt"
                gt_path = gt_dir / f"{stem}.jpg"

                if not overwrite and (
                    frame_path.exists() or label_path.exists() or gt_path.exists()
                ):
                    raise FileExistsError(
                        f"Arquivo já existe: {frame_path.name}. "
                        "Confirme a sobrescrita para continuar."
                    )

                rgb = np.asarray(reader.get(frame))
                bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
                masked = apply_masks(bgr, masks_by_frame.get(frame, []))
                if not cv2.imwrite(str(frame_path), masked):
                    raise OSError(f"Falha ao salvar quadro: {frame_path}")

                label_path.write_text(f"{x} {y} {visibility}\n", encoding="utf-8")

                heat = gaussian_heatmap(
                    center, visibility, session.source.width, session.source.height, sigma
                )
                if not cv2.imwrite(str(gt_path), heat):
                    raise OSError(f"Falha ao salvar rótulo gaussiano: {gt_path}")

                done += 1
                split_counts[split] += 1
                if progress is not None:
                    progress(done, total_frames)
        finally:
            reader.close()

    return ExportSummary(
        format="v2",
        out_root=resolved_out,
        total_frames=done,
        splits={k: v for k, v in split_counts.items() if v > 0},
        match_splits=match_splits,
    )


def export_tracknet_v3(
    clips: list[ClipSpec],
    out_root: str | Path,
    *,
    val_matches=None,
    test_matches=None,
    seed: int = 42,
    overwrite: bool = False,
    progress=None,
    repo_root: Path | None = None,
) -> ExportSummary:
    """Export annotated clips in TrackNet V3 layout (data/<split>/matchN/{video,csv})."""
    prepared = _prepare_clips(clips)
    protected = tuple(
        path
        for spec, _session, source_path in prepared
        for path in (spec.session_path.resolve(), source_path)
    )
    resolved_out = validate_output_dir(out_root, repo_root=repo_root, protected_paths=protected)
    match_splits = split_matches(
        [spec.match_name for spec, _, _ in prepared],
        val_matches=val_matches,
        test_matches=test_matches,
        seed=seed,
    )

    data_root = resolved_out / "data"
    if data_root.exists():
        if not overwrite:
            raise FileExistsError(
                f"A pasta de destino já existe: {data_root}. Confirme a sobrescrita para continuar."
            )
        shutil.rmtree(data_root)

    grouped: dict[str, list[tuple[ClipSpec, Session, Path]]] = {}
    for entry in prepared:
        grouped.setdefault(entry[0].match_name, []).append(entry)

    total_frames = sum(session.source.frame_count for _, session, _ in prepared)
    done = 0
    split_counts = dict.fromkeys(VALID_SPLITS, 0)

    for match_number, match_name in enumerate(sorted(grouped, key=natural_key), start=1):
        split = match_splits[match_name]
        match_dir = data_root / split / f"match{match_number}"
        video_dir = match_dir / "video"
        csv_dir = match_dir / "csv"
        video_dir.mkdir(parents=True, exist_ok=True)
        csv_dir.mkdir(parents=True, exist_ok=True)

        for rally_number, (spec, session, source_path) in enumerate(grouped[match_name], start=1):
            rally_id = f"{match_number}_{rally_number:02d}_00"
            video_path = video_dir / f"{rally_id}.mp4"
            csv_path = csv_dir / f"{rally_id}_ball.csv"

            reader = Frames(source_path, capacity=1)
            try:
                if not session.source.matches(reader.source):
                    raise ValueError(
                        f"O conteúdo da origem de {spec.match_name}/{spec.clip_name} "
                        "difere da sessão."
                    )
                fps = (
                    reader.fps
                    if reader.fps and math.isfinite(reader.fps) and reader.fps > 0
                    else 30.0
                )
                writer = cv2.VideoWriter(
                    str(video_path),
                    cv2.VideoWriter_fourcc(*"mp4v"),
                    fps,
                    (session.source.width, session.source.height),
                )
                if not writer.isOpened():
                    raise OSError(f"Não foi possível criar vídeo: {video_path}")

                masks_by_frame = _active_masks_by_frame(session)
                rows = []
                try:
                    for frame in range(1, session.source.frame_count + 1):
                        visibility, center = resolve_ball_label(session.ball.get(frame))
                        x, y = center if visibility == 1 and center is not None else (0, 0)
                        rgb = np.asarray(reader.get(frame))
                        bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
                        writer.write(apply_masks(bgr, masks_by_frame.get(frame, [])))
                        rows.append((frame - 1, visibility, x, y))
                        done += 1
                        split_counts[split] += 1
                        if progress is not None:
                            progress(done, total_frames)
                finally:
                    writer.release()
            finally:
                reader.close()

            with csv_path.open("w", encoding="utf-8", newline="") as handle:
                csv_writer = csv.writer(handle)
                csv_writer.writerow(("Frame", "Visibility", "X", "Y"))
                csv_writer.writerows(rows)

            if split == "test":
                corrected_dir = match_dir / "corrected_csv"
                corrected_dir.mkdir(parents=True, exist_ok=True)
                shutil.copy2(csv_path, corrected_dir / f"{rally_id}_ball.csv")

    return ExportSummary(
        format="v3",
        out_root=data_root,
        total_frames=done,
        splits={k: v for k, v in split_counts.items() if v > 0},
        match_splits=match_splits,
    )


def open_export_dialog(parent, *, current_session_path: Path | None = None, sigma: float = 4.0):
    """Minimal Tk dialog for exporting TrackNet V2/V3 datasets from one or more sessions."""
    import tkinter as tk
    from tkinter import filedialog, messagebox, simpledialog, ttk

    dialog = tk.Toplevel(parent)
    dialog.title("Exportar conjunto TrackNet V2/V3")
    dialog.transient(parent)
    dialog.geometry("620x420")

    entries: list[ClipSpec] = []
    fmt_var = tk.StringVar(value="v2")
    val_var = tk.StringVar(value="")
    test_var = tk.StringVar(value="")

    top = ttk.Frame(dialog, padding=8)
    top.pack(fill="x")
    ttk.Label(top, text="Formato:").pack(side="left")
    ttk.Radiobutton(top, text="TrackNet V2", variable=fmt_var, value="v2").pack(side="left", padx=6)
    ttk.Radiobutton(top, text="TrackNet V3", variable=fmt_var, value="v3").pack(side="left", padx=6)

    listbox = tk.Listbox(dialog, height=10)
    listbox.pack(fill="both", expand=True, padx=8, pady=4)

    def refresh_list():
        listbox.delete(0, tk.END)
        for item in entries:
            listbox.insert(
                tk.END, f"{item.match_name}/{item.clip_name}  ({item.session_path.name})"
            )

    def add_session(path=None):
        chosen = path or filedialog.askopenfilename(
            parent=dialog,
            title="Adicionar sessão de marcação",
            filetypes=[("Sessão JSON", "*.json")],
        )
        if not chosen:
            return
        session_path = Path(chosen)
        default_match = session_path.parent.name or "partida1"
        default_clip = session_path.stem.replace(".marcacao", "") or "clip1"
        match_name = simpledialog.askstring(
            "Partida", "Nome da partida:", initialvalue=default_match, parent=dialog
        )
        if not match_name:
            return
        clip_name = simpledialog.askstring(
            "Clip", "Nome do clip:", initialvalue=default_clip, parent=dialog
        )
        if not clip_name:
            return
        try:
            entries.append(ClipSpec(match_name.strip(), clip_name.strip(), session_path))
        except ValueError as error:
            messagebox.showerror("Entrada inválida", str(error), parent=dialog)
            return
        refresh_list()

    def remove_selected():
        sel = listbox.curselection()
        if sel:
            del entries[sel[0]]
            refresh_list()

    if current_session_path is not None and Path(current_session_path).is_file():
        session_path = Path(current_session_path)
        try:
            entries.append(
                ClipSpec(
                    session_path.parent.name or "partida1",
                    session_path.stem.replace(".marcacao", "") or "clip1",
                    session_path,
                )
            )
            refresh_list()
        except ValueError:
            pass

    btns = ttk.Frame(dialog, padding=(8, 0))
    btns.pack(fill="x")
    ttk.Button(btns, text="Adicionar sessão…", command=add_session).pack(side="left", padx=2)
    ttk.Button(btns, text="Remover selecionada", command=remove_selected).pack(side="left", padx=2)

    splits_frame = ttk.Frame(dialog, padding=8)
    splits_frame.pack(fill="x")
    ttk.Label(splits_frame, text="Partidas val (vírgula):").grid(row=0, column=0, sticky="w")
    ttk.Entry(splits_frame, textvariable=val_var, width=28).grid(
        row=0, column=1, padx=4, sticky="ew"
    )
    ttk.Label(splits_frame, text="Partidas test (vírgula):").grid(
        row=1, column=0, sticky="w", pady=(4, 0)
    )
    ttk.Entry(splits_frame, textvariable=test_var, width=28).grid(
        row=1, column=1, padx=4, pady=(4, 0), sticky="ew"
    )
    splits_frame.columnconfigure(1, weight=1)

    progress = ttk.Progressbar(dialog, mode="determinate")
    progress.pack(fill="x", padx=8, pady=4)

    def run_export():
        if not entries:
            messagebox.showwarning("Exportação", "Adicione pelo menos uma sessão.", parent=dialog)
            return
        out_root = filedialog.askdirectory(
            parent=dialog, title="Escolha a pasta de saída (fora do repositório)"
        )
        if not out_root:
            return
        val_set = [v.strip() for v in val_var.get().split(",") if v.strip()] or None
        test_set = [t.strip() for t in test_var.get().split(",") if t.strip()] or None
        fmt = fmt_var.get()

        def execute(overwrite_flag: bool):
            events: Queue = Queue()

            def worker():
                try:
                    if fmt == "v3":
                        summary = export_tracknet_v3(
                            entries,
                            out_root,
                            val_matches=val_set,
                            test_matches=test_set,
                            overwrite=overwrite_flag,
                            progress=lambda d, t: events.put(("progress", d, t)),
                        )
                    else:
                        summary = export_tracknet_v2(
                            entries,
                            out_root,
                            val_matches=val_set,
                            test_matches=test_set,
                            sigma=sigma,
                            overwrite=overwrite_flag,
                            progress=lambda d, t: events.put(("progress", d, t)),
                        )
                except FileExistsError as error:
                    events.put(("exists", str(error)))
                except Exception as error:
                    events.put(("error", str(error)))
                else:
                    events.put(("done", summary))

            def poll():
                try:
                    while True:
                        msg = events.get_nowait()
                        if msg[0] == "progress":
                            progress.configure(maximum=max(1, msg[2]), value=msg[1])
                        elif msg[0] == "exists":
                            if not overwrite_flag and messagebox.askyesno(
                                "Confirmar sobrescrita",
                                f"{msg[1]}\n\nDeseja sobrescrever os arquivos existentes?",
                                parent=dialog,
                            ):
                                execute(True)
                            return
                        elif msg[0] == "error":
                            messagebox.showerror("Erro na exportação", msg[1], parent=dialog)
                            return
                        else:
                            summary = msg[1]
                            messagebox.showinfo(
                                "Exportação concluída",
                                f"Formato: TrackNet {summary.format.upper()}\n"
                                f"Quadros exportados: {summary.total_frames}\n"
                                f"Destino: {summary.out_root}",
                                parent=dialog,
                            )
                            dialog.destroy()
                            return
                except Empty:
                    dialog.after(40, poll)

            Thread(target=worker, daemon=True).start()
            poll()

        execute(False)

    footer = ttk.Frame(dialog, padding=8)
    footer.pack(fill="x")
    ttk.Button(footer, text="Exportar…", command=run_export).pack(side="right", padx=4)
    ttk.Button(footer, text="Fechar", command=dialog.destroy).pack(side="right")
