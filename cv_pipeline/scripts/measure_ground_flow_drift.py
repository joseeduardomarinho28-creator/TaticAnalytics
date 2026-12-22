"""Leave-one-keyframe-out drift of ``ground_flow`` propagation, in metres (TA-217).

``camera_motion`` does not report ``leave_one_out`` for ``ground_flow``. For each keyframe
that has a neighbour on both sides, this script tracks the pitch again from the previous to
the next keyframe and compares the propagated calibration with the clicks of the removed one.
The removed keyframe is no anchor and does not enter the lens estimate, but it still
influences the result: as in the pipeline, its calibration re-centres the mask that
``track_edge`` uses to select grass pixels, and so which points estimate the steps after it.
The diagnostic is therefore conditioned on the original mask, not a fully blind
leave-one-out. Only ``from_previous`` is free of that influence.

Removing a keyframe doubles the distance to propagate, usually beyond
``max_single_source_frames``. The limit is lifted here, in memory, only to be able to measure:
``within_limit`` tells whether the pipeline itself would have accepted that distance. This is
a diagnostic of keyframes and propagation, not a replacement for independent clicks.

The video and the calibration folder are only read.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path
from typing import Any

import cv2
import numpy as np

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from camera_motion import (  # noqa: E402
    Keyframe,
    Lens,
    MotionEstimator,
    _fit_clicks,
    _parse_rect,
    load_keyframes,
    project,
)
from config import CameraMotionConfig  # noqa: E402
from ground_flow import compose_results, empty_edge, track_edge  # noqa: E402
from keyframes import resolve_manifest_path, sha256_file  # noqa: E402
from video_io import FrameMask, open_frames  # noqa: E402

THREADS = 2


def click_errors(matrix: np.ndarray, lens: Lens, keyframe: Keyframe) -> dict[str, float | int]:
    """Distance from every click of ``keyframe`` (outliers included) to its known position."""
    projected = project(matrix, lens.undistort(keyframe.clicked_pixels))
    errors = np.linalg.norm(projected - keyframe.clicked_metres, axis=1)
    return {
        "median_metres": round(float(np.median(errors)), 3),
        "max_metres": round(float(errors.max()), 3),
        "points": len(errors),
    }


def leave_one_out(
    video: str | Path,
    image_size: tuple[int, int],
    mask: FrameMask,
    config: CameraMotionConfig,
    keyframes: Sequence[Keyframe],
    removed: int,
) -> dict[str, Any]:
    """Drift at interior position ``removed``, anchored only on its two neighbours.

    Conditioned on the original mask: the removed calibration still selects the grass
    points tracked after its frame, which affects ``from_next`` and ``blended``.
    """
    estimator = MotionEstimator(image_size, mask, config)
    remaining = [k for i, k in enumerate(keyframes) if i != removed]
    if config.lens_k1 is None:
        k1 = estimator.estimate_lens([k.features for k in remaining]).k1
        estimator.lens = Lens(*image_size, k1)
    before, after = (
        replace(
            k,
            matrix=_fit_clicks(estimator.lens, k.clicked_pixels, k.clicked_metres, k.inliers),
        )
        for k in (keyframes[removed - 1], keyframes[removed + 1])
    )
    truth = keyframes[removed]
    first, last = before.frame_index, after.frame_index
    mask_matrix = truth.matrix  # residual influence of the removed keyframe (see docstring)

    edges = [empty_edge("primeiro quadro")]
    approximate, previous = before.matrix, None
    with open_frames(video) as stream:
        for index, current in stream:
            if index < first:
                continue
            if index > last:
                break
            if previous is not None:
                edge = track_edge(estimator, previous, current, approximate)
                edges.append(edge)
                if edge.matrix is not None:
                    approximate = approximate @ np.linalg.inv(edge.matrix)
                    approximate /= approximate[2, 2]
            if index == truth.frame_index:
                approximate = mask_matrix  # same reset as the pipeline; affects the next steps
            previous = current
    if len(edges) != last - first + 1:
        raise ValueError(f"O vídeo termina antes do quadro {last}")

    limit = config.max_single_source_frames
    estimator.config = replace(config, max_single_source_frames=last - first)
    local = [replace(before, frame_index=1), replace(after, frame_index=last - first + 1)]
    result = compose_results(estimator, local, edges)[truth.frame_index - first]
    sides = {}
    for side in result.sides:
        name, distance = (
            ("from_previous", truth.frame_index - first)
            if side.keyframe_index == 1
            else ("from_next", last - truth.frame_index)
        )
        sides[name] = click_errors(side.matrix, estimator.lens, truth) | {
            "distance_frames": distance,
            "within_limit": distance <= limit,
        }
    return {
        "frame_index": truth.frame_index,
        "previous_keyframe": first,
        "next_keyframe": last,
        "lens_k1": estimator.lens.k1,
        "lost_edges": sum(edge.matrix is None for edge in edges[1:]),
        **{name: sides.get(name) for name in ("from_previous", "from_next")},
        "blended": None
        if result.matrix is None or len(result.sides) < 2
        else click_errors(result.matrix, estimator.lens, truth),
        "disagreement_metres": result.disagreement_metres,
        "reason": result.reason,
    }


def _worker(arguments: tuple) -> dict[str, Any]:
    cv2.setNumThreads(THREADS)
    return leave_one_out(*arguments)


def render_markdown(rows: Sequence[Mapping[str, Any]]) -> str:
    def cell(item: Mapping[str, Any] | None) -> str:
        return "-" if item is None else f"{item['median_metres']:.2f} / {item['max_metres']:.2f}"

    lines = [
        "| Quadro-chave | Do anterior (m) | Do seguinte (m) | Mistura (m) | Passos perdidos |",
        "|---:|---:|---:|---:|---:|",
    ]
    lines += [
        f"| {r['frame_index']} | {cell(r['from_previous'])} | {cell(r['from_next'])} | "
        f"{cell(r['blended'])} | {r['lost_edges']} |"
        for r in rows
    ]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--video", type=Path, required=True)
    parser.add_argument("--calibration", type=Path, required=True)
    parser.add_argument("--roi", type=_parse_rect)
    parser.add_argument("--ignore", type=_parse_rect, action="append", default=[])
    parser.add_argument(
        "--keyframes", type=int, nargs="+", help="Measure only these keyframes (default: all)."
    )
    parser.add_argument(
        "--workers", type=int, default=1, help="Processes; each one needs a few hundred MB."
    )
    parser.add_argument("--json", type=Path, help="Write the aggregates here.")
    args = parser.parse_args(argv)
    if args.workers < 1:
        parser.error("--workers must be at least 1")
    cv2.setNumThreads(THREADS)
    mask = FrameMask.from_rects(args.roi, args.ignore)
    config = CameraMotionConfig(propagation_method="ground_flow")
    try:
        if args.json is not None:
            base = resolve_manifest_path(args.calibration).resolve().parent
            if args.json.resolve().is_relative_to(base):
                raise ValueError("A saída não pode ficar dentro da pasta de calibração")
            if args.json.resolve() == args.video.resolve():
                raise ValueError("A saída aponta para o vídeo")
        manifest, estimator, keyframes = load_keyframes(args.calibration, mask, config)
        if sha256_file(args.video) != manifest["video"]["sha256"]:
            raise ValueError("O vídeo não é o mesmo usado para extrair os quadros-chave")
        interior = {k.frame_index: i for i, k in enumerate(keyframes)}
        for end in (keyframes[0], keyframes[-1]):
            interior.pop(end.frame_index, None)
        chosen = sorted(set(args.keyframes or interior))
        if unknown := [index for index in chosen if index not in interior]:
            raise ValueError(f"Sem quadro-chave com vizinhos dos dois lados em: {unknown}")
        jobs = [
            (args.video, estimator.image_size, mask, config, keyframes, interior[index])
            for index in chosen
        ]
        if args.workers == 1:
            rows = [_worker(job) for job in jobs]
        else:
            with ProcessPoolExecutor(max_workers=args.workers) as pool:
                rows = list(pool.map(_worker, jobs))
    except (OSError, ValueError, RuntimeError) as error:
        print(f"ERRO: {error}", file=sys.stderr)
        return 1
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.stdout.write(render_markdown(rows))
    if args.json is not None:
        args.json.write_text(
            json.dumps({"method": "ground_flow", "leave_one_out": rows}, indent=2) + "\n",
            encoding="utf-8",
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
