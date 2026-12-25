"""TrackNet V2/V3 dataset exporter with match-level splits and image masks."""

import csv
import json
import math
import os
import random
import re
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from queue import Empty, Queue
from threading import Thread

import cv2
import numpy as np

from .frames import Frames
from .identities import is_local
from .session import VISIBILITIES, Annotation, MaskRect, Session, Source, integer

GT_WIDTH, GT_HEIGHT = 640, 360
MASK_COLOR = (128, 128, 128)
VALID_SPLITS = ("train", "val", "test")
VALID_ORIGINS = ("manual", "predicted")
VALID_FORMATS = ("v2", "v3")
MEDIAN_SAMPLE_LIMIT = 50
MEDIAN_BUFFER_BYTES = 128 * 1024 * 1024  # 128 MB cap for V3 val median sampling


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


class _ActiveMasks:
    """Stream active masks in O(len(masks)) memory instead of O(sum(durations))."""

    def __init__(self, masks: list[MaskRect]):
        self._pending = sorted(masks, key=lambda mask: mask.start_frame)
        self._index = 0
        self._active: list[MaskRect] = []

    def for_frame(self, frame: int) -> list[MaskRect]:
        while self._index < len(self._pending) and self._pending[self._index].start_frame <= frame:
            self._active.append(self._pending[self._index])
            self._index += 1
        self._active = [mask for mask in self._active if frame < mask.start_frame + mask.duration]
        return self._active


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


def _canonical_name(name: str) -> str:
    return name.casefold()


def _has_symlink_component(path: Path) -> bool:
    """Return True if path or any existing parent component is a symlink or junction."""
    current = Path(path)
    for candidate in (current, *current.parents):
        if candidate.is_symlink():
            return True
        is_junction = getattr(os.path, "isjunction", None)
        if is_junction is not None and is_junction(candidate):
            return True
    return False


def _is_network_path(path: Path) -> bool:
    text = str(path)
    return text.startswith("\\\\") or text.startswith("//")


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
    """Ensure the export destination does not exist yet and is outside the repository."""
    raw = Path(out_root)
    if _has_symlink_component(raw):
        raise ValueError("O destino da exportação não pode usar links simbólicos.")
    resolved = raw.resolve()
    effective_repo = find_repo_root() if repo_root is None else Path(repo_root).resolve()
    if effective_repo is not None and _is_relative_to(resolved, effective_repo):
        raise ValueError("O destino da exportação deve ficar fora do repositório.")
    if raw.exists():
        raise FileExistsError(
            f"O destino já existe: {raw}. Escolha uma pasta nova que ainda não exista."
        )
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


def _reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Chave JSON duplicada: {key!r}")
        result[key] = value
    return result


def _validate_session_source_path(raw_path: str) -> Path:
    if not is_local(raw_path):
        raise ValueError(f"Caminho de origem não confiável na sessão: {raw_path!r}")
    return Path(raw_path)


def _reject_symlink_children(source_path: Path) -> None:
    if source_path.is_dir():
        for child in source_path.iterdir():
            if _has_symlink_component(child):
                raise ValueError(f"Pasta de imagens contém link simbólico: {child.name}")


def load_export_session(path: str | Path) -> Session:
    """Load an untrusted annotation session JSON, preserving predicted annotations."""
    session_path = Path(path)
    if _has_symlink_component(session_path):
        raise ValueError(f"Sessão não pode ser aberta através de link simbólico: {session_path}")
    try:
        data = json.loads(
            session_path.read_text(encoding="utf-8"),
            object_pairs_hook=_reject_duplicate_keys,
        )
    except (OSError, json.JSONDecodeError, ValueError) as error:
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
            if frame_key != str(frame):
                raise ValueError(f"Chave de quadro não canônica: {frame_key!r}")
            if frame in session.ball:
                raise ValueError(f"Quadro duplicado na sessão: {frame}")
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
    canonical_seen: dict[str, str] = {}
    for name in ordered:
        key = _canonical_name(name)
        if key in canonical_seen:
            raise ValueError(f"Colisão de nomes de partida: {canonical_seen[key]!r} e {name!r}")
        canonical_seen[key] = name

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
    seen_matches: dict[str, str] = {}
    seen_clips: set[tuple[str, str]] = set()
    seen_sessions: set[Path] = set()
    seen_sources: set[Path] = set()
    seen_digests: set[str] = set()
    prepared = []
    errors = []
    for spec in sorted(clips, key=lambda c: (natural_key(c.match_name), natural_key(c.clip_name))):
        match_key = _canonical_name(spec.match_name)
        if match_key in seen_matches and seen_matches[match_key] != spec.match_name:
            raise ValueError(
                f"Colisão de nomes de partida: {seen_matches[match_key]!r} e {spec.match_name!r}"
            )
        seen_matches[match_key] = spec.match_name
        clip_key = (match_key, _canonical_name(spec.clip_name))
        if clip_key in seen_clips:
            raise ValueError(f"Clip duplicado ou colidente: {spec.match_name}/{spec.clip_name}")
        seen_clips.add(clip_key)

        resolved_session = spec.session_path.resolve()
        if resolved_session in seen_sessions:
            raise ValueError(f"Sessão duplicada na exportação: {spec.session_path.name}")
        seen_sessions.add(resolved_session)

        session = load_export_session(spec.session_path)
        if session.source.sha256 in seen_digests:
            raise ValueError(
                f"Mídia duplicada na exportação ({spec.match_name}/{spec.clip_name}): "
                "a mesma origem não pode aparecer mais de uma vez."
            )
        seen_digests.add(session.source.sha256)

        if spec.source_path is not None:
            if _has_symlink_component(spec.source_path):
                raise ValueError(
                    f"Origem de {spec.match_name}/{spec.clip_name} usa link simbólico."
                )
            source_path = spec.source_path.resolve()
        else:
            source_path = _validate_session_source_path(session.source.path).resolve()
        if source_path in seen_sources:
            raise ValueError(
                f"Origem duplicada na exportação ({spec.match_name}/{spec.clip_name}): "
                f"{source_path.name}"
            )
        seen_sources.add(source_path)
        if not source_path.exists():
            raise ValueError(
                f"Origem não encontrada para {spec.match_name}/{spec.clip_name}: {source_path}"
            )
        _reject_symlink_children(source_path)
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


def _create_staging_dir(out_root: Path) -> Path:
    parent = out_root.parent
    parent.mkdir(parents=True, exist_ok=True)
    if _has_symlink_component(parent):
        raise ValueError("A pasta pai do destino não pode usar links simbólicos.")
    return Path(tempfile.mkdtemp(prefix=".tracknet_export_", dir=parent))


def _publish_staging(staging_dir: Path, out_root: Path) -> None:
    """Publish staged export in one atomic rename into a new out_root that does not exist."""
    if _has_symlink_component(out_root):
        raise ValueError("O destino da exportação não pode usar links simbólicos.")
    if out_root.exists():
        raise FileExistsError(
            f"O destino já existe: {out_root}. Escolha uma pasta nova que ainda não exista."
        )
    staging_dir.rename(out_root)


def _write_exclusive_text(path: Path, text: str) -> None:
    with path.open("x", encoding="utf-8", newline="") as handle:
        handle.write(text)


def export_tracknet_v2(
    clips: list[ClipSpec],
    out_root: str | Path,
    *,
    val_matches=None,
    test_matches=None,
    sigma: float = 4.0,
    seed: int = 42,
    progress=None,
    repo_root: Path | None = None,
) -> ExportSummary:
    """Export annotated clips in TrackNet V2 layout into a new or empty directory."""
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

    total_frames = sum(session.source.frame_count for _, session, _ in prepared)
    done = 0
    split_counts = dict.fromkeys(VALID_SPLITS, 0)
    staging = _create_staging_dir(resolved_out)

    try:
        for spec, session, source_path in prepared:
            split = match_splits[spec.match_name]
            reader = Frames(source_path, capacity=1)
            try:
                if not session.source.matches(reader.source):
                    raise ValueError(
                        f"O conteúdo da origem de {spec.match_name}/{spec.clip_name} "
                        "difere da sessão."
                    )
                frame_dir = staging / split / "frames_out" / spec.match_name / spec.clip_name
                label_dir = staging / split / "labels" / spec.match_name / spec.clip_name
                gt_dir = staging / split / "gts" / spec.match_name / spec.clip_name
                frame_dir.mkdir(parents=True, exist_ok=True)
                label_dir.mkdir(parents=True, exist_ok=True)
                gt_dir.mkdir(parents=True, exist_ok=True)

                active_masks = _ActiveMasks(session.masks)
                seen_stems: set[str] = set()
                for frame in range(1, session.source.frame_count + 1):
                    visibility, center = resolve_ball_label(session.ball.get(frame))
                    x, y = center if center is not None else (-1, -1)
                    stem = _frame_stem(reader, frame)
                    stem_key = _canonical_name(stem)
                    if stem_key in seen_stems:
                        raise ValueError(
                            f"Colisão de nome de quadro em {spec.match_name}/{spec.clip_name}: "
                            f"{stem!r}"
                        )
                    seen_stems.add(stem_key)

                    frame_path = frame_dir / f"{stem}.jpg"
                    label_path = label_dir / f"{stem}.txt"
                    gt_path = gt_dir / f"{stem}.jpg"

                    rgb = np.asarray(reader.get(frame))
                    bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
                    masked = apply_masks(bgr, active_masks.for_frame(frame))
                    if not cv2.imwrite(str(frame_path), masked):
                        raise OSError(f"Falha ao salvar quadro: {frame_path}")

                    _write_exclusive_text(label_path, f"{x} {y} {visibility}\n")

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

        _publish_staging(staging, resolved_out)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise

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
    progress=None,
    repo_root: Path | None = None,
) -> ExportSummary:
    """Export annotated clips in TrackNet V3 layout into a new or empty directory."""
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

    grouped: dict[str, list[tuple[ClipSpec, Session, Path]]] = {}
    for entry in prepared:
        grouped.setdefault(entry[0].match_name, []).append(entry)

    total_frames = sum(session.source.frame_count for _, session, _ in prepared)
    done = 0
    split_counts = dict.fromkeys(VALID_SPLITS, 0)
    staging = _create_staging_dir(resolved_out)

    try:
        data_root = staging / "data"
        for match_number, match_name in enumerate(sorted(grouped, key=natural_key), start=1):
            split = match_splits[match_name]
            match_dir = data_root / split / f"match{match_number}"
            video_dir = match_dir / "video"
            csv_dir = match_dir / "csv"
            video_dir.mkdir(parents=True, exist_ok=True)
            csv_dir.mkdir(parents=True, exist_ok=True)

            val_median_samples: list[np.ndarray] = []
            match_shape: tuple[int, int] | None = None
            first_session = grouped[match_name][0][1]
            frame_bytes = first_session.source.width * first_session.source.height * 3
            max_samples = max(1, min(MEDIAN_SAMPLE_LIMIT, MEDIAN_BUFFER_BYTES // frame_bytes))
            match_total_frames = sum(s.source.frame_count for _, s, _ in grouped[match_name])
            sample_stride = max(1, match_total_frames // max_samples)
            match_frame_cursor = 0

            for rally_number, (spec, session, source_path) in enumerate(
                grouped[match_name], start=1
            ):
                if split == "val":
                    clip_shape = (session.source.width, session.source.height)
                    if match_shape is None:
                        match_shape = clip_shape
                    elif clip_shape != match_shape:
                        raise ValueError(
                            f"Partida de validação {match_name} tem clips com dimensões diferentes."
                        )
                rally_id = f"{match_number}_{rally_number:02d}_00"
                video_path = video_dir / f"{rally_id}.mp4"
                csv_path = csv_dir / f"{rally_id}_ball.csv"
                frame_dir = match_dir / "frame" / rally_id if split == "val" else None
                if frame_dir is not None:
                    frame_dir.mkdir(parents=True, exist_ok=True)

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

                    active_masks = _ActiveMasks(session.masks)
                    rows = []
                    try:
                        for frame in range(1, session.source.frame_count + 1):
                            visibility, center = resolve_ball_label(session.ball.get(frame))
                            x, y = center if visibility == 1 and center is not None else (0, 0)
                            rgb = np.asarray(reader.get(frame))
                            bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
                            masked = apply_masks(bgr, active_masks.for_frame(frame))
                            writer.write(masked)
                            if frame_dir is not None:
                                frame_png = frame_dir / f"{frame - 1}.png"
                                if not cv2.imwrite(str(frame_png), masked):
                                    raise OSError(f"Falha ao salvar quadro de val: {frame_png}")
                                if (
                                    match_frame_cursor % sample_stride == 0
                                    and len(val_median_samples) < max_samples
                                ):
                                    val_median_samples.append(
                                        cv2.cvtColor(masked, cv2.COLOR_BGR2RGB)
                                    )
                            match_frame_cursor += 1
                            rows.append((frame - 1, visibility, x, y))
                            done += 1
                            split_counts[split] += 1
                            if progress is not None:
                                progress(done, total_frames)
                    finally:
                        writer.release()
                finally:
                    reader.close()

                with csv_path.open("x", encoding="utf-8", newline="") as handle:
                    csv_writer = csv.writer(handle)
                    csv_writer.writerow(("Frame", "Visibility", "X", "Y"))
                    csv_writer.writerows(rows)

                if split == "test":
                    corrected_dir = match_dir / "corrected_csv"
                    corrected_dir.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(csv_path, corrected_dir / f"{rally_id}_ball.csv")

            if split == "val" and val_median_samples:
                median_img = np.median(np.stack(val_median_samples, axis=0), axis=0).astype(
                    np.uint8
                )
                np.savez(match_dir / "median.npz", median=median_img)

        _publish_staging(staging, resolved_out)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise

    return ExportSummary(
        format="v3",
        out_root=resolved_out / "data",
        total_frames=done,
        splits={k: v for k, v in split_counts.items() if v > 0},
        match_splits=match_splits,
    )


def open_export_dialog(parent, *, current_session_path: Path | None = None, sigma: float = 4.0):
    """Minimal Tk dialog for exporting TrackNet V2/V3 datasets into a new or empty folder."""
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
    export_running = False

    top = ttk.Frame(dialog, padding=8)
    top.pack(fill="x")
    ttk.Label(top, text="Formato:").pack(side="left")
    rb_v2 = ttk.Radiobutton(top, text="TrackNet V2", variable=fmt_var, value="v2")
    rb_v2.pack(side="left", padx=6)
    rb_v3 = ttk.Radiobutton(top, text="TrackNet V3", variable=fmt_var, value="v3")
    rb_v3.pack(side="left", padx=6)

    listbox = tk.Listbox(dialog, height=10)
    listbox.pack(fill="both", expand=True, padx=8, pady=4)

    def refresh_list():
        listbox.delete(0, tk.END)
        for item in entries:
            listbox.insert(
                tk.END, f"{item.match_name}/{item.clip_name}  ({item.session_path.name})"
            )

    def add_session(path=None):
        if export_running:
            return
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
        if export_running:
            return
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
    add_btn = ttk.Button(btns, text="Adicionar sessão…", command=add_session)
    add_btn.pack(side="left", padx=2)
    remove_btn = ttk.Button(btns, text="Remover selecionada", command=remove_selected)
    remove_btn.pack(side="left", padx=2)

    splits_frame = ttk.Frame(dialog, padding=8)
    splits_frame.pack(fill="x")
    ttk.Label(splits_frame, text="Partidas val (vírgula):").grid(row=0, column=0, sticky="w")
    val_entry = ttk.Entry(splits_frame, textvariable=val_var, width=28)
    val_entry.grid(row=0, column=1, padx=4, sticky="ew")
    ttk.Label(splits_frame, text="Partidas test (vírgula):").grid(
        row=1, column=0, sticky="w", pady=(4, 0)
    )
    test_entry = ttk.Entry(splits_frame, textvariable=test_var, width=28)
    test_entry.grid(row=1, column=1, padx=4, pady=(4, 0), sticky="ew")
    splits_frame.columnconfigure(1, weight=1)

    progress = ttk.Progressbar(dialog, mode="determinate")
    progress.pack(fill="x", padx=8, pady=4)

    footer = ttk.Frame(dialog, padding=8)
    footer.pack(fill="x")

    def on_close():
        if export_running:
            dialog.bell()
            return
        dialog.destroy()

    dialog.protocol("WM_DELETE_WINDOW", on_close)

    def set_controls_state(state: str):
        for widget in (rb_v2, rb_v3, add_btn, remove_btn, val_entry, test_entry, export_btn):
            widget.configure(state=state)
        close_btn.configure(state=state)

    def run_export():
        nonlocal export_running
        if export_running:
            return
        if not entries:
            messagebox.showwarning("Exportação", "Adicione pelo menos uma sessão.", parent=dialog)
            return
        parent_dir = filedialog.askdirectory(
            parent=dialog,
            title="Escolha a pasta pai para a nova pasta de saída (fora do repositório)",
        )
        if not parent_dir:
            return
        folder_name = simpledialog.askstring(
            "Nova pasta de saída",
            "Nome da nova pasta (não pode existir ainda):",
            initialvalue=f"tracknet_{fmt_var.get()}",
            parent=dialog,
        )
        if not folder_name:
            return
        try:
            clean_name = _validate_segment(folder_name.strip(), "Nome da pasta de saída")
        except ValueError as error:
            messagebox.showerror("Destino inválido", str(error), parent=dialog)
            return
        out_root = Path(parent_dir) / clean_name
        snapshot_entries = tuple(entries)
        val_set = tuple(v.strip() for v in val_var.get().split(",") if v.strip()) or None
        test_set = tuple(t.strip() for t in test_var.get().split(",") if t.strip()) or None
        fmt = fmt_var.get()

        export_running = True
        set_controls_state("disabled")
        events: Queue = Queue()

        def worker():
            try:
                if fmt == "v3":
                    summary = export_tracknet_v3(
                        list(snapshot_entries),
                        out_root,
                        val_matches=val_set,
                        test_matches=test_set,
                        progress=lambda d, t: events.put(("progress", d, t)),
                    )
                else:
                    summary = export_tracknet_v2(
                        list(snapshot_entries),
                        out_root,
                        val_matches=val_set,
                        test_matches=test_set,
                        sigma=sigma,
                        progress=lambda d, t: events.put(("progress", d, t)),
                    )
            except Exception as error:
                events.put(("error", str(error)))
            else:
                events.put(("done", summary))

        def poll():
            nonlocal export_running
            try:
                while True:
                    msg = events.get_nowait()
                    if msg[0] == "progress":
                        progress.configure(maximum=max(1, msg[2]), value=msg[1])
                    elif msg[0] == "error":
                        export_running = False
                        set_controls_state("normal")
                        messagebox.showerror("Erro na exportação", msg[1], parent=dialog)
                        return
                    else:
                        export_running = False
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

    export_btn = ttk.Button(footer, text="Exportar…", command=run_export)
    export_btn.pack(side="right", padx=4)
    close_btn = ttk.Button(footer, text="Fechar", command=on_close)
    close_btn.pack(side="right")
    return dialog
