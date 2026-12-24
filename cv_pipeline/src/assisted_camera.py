"""Local JavaFX bridge. All generated files stay in the caller's session directory."""

import json
import sys
from pathlib import Path

import cv2
import numpy as np

from calibration import (
    CalibrationPoint,
    calculate_homography,
    field_geometry_issues,
    pixel_geometry_issues,
)
from camera_motion import draw_overlay, load_camera_calibration, process_video
from config import CameraMotionConfig
from field_model import FIELD_POINTS
from keyframes import sha256_file
from validate_calibration import evaluate_matrix_orientation


def solve(clicks, lens):
    names = [p["name"] for p in clicks]
    if len(set(names)) != len(names) or not set(names) <= FIELD_POINTS.keys():
        raise ValueError("Marcos repetidos ou desconhecidos")
    pixels = [(p["x"], p["y"]) for p in clicks]
    size = lens.width, lens.height
    if not all(0 <= x < size[0] and 0 <= y < size[1] for x, y in pixels):
        raise ValueError("Clique fora da imagem")
    issues = field_geometry_issues([FIELD_POINTS[n].metre for n in names])
    issues += pixel_geometry_issues(pixels, size)
    if issues:
        raise ValueError(" / ".join(issues))
    points = [
        CalibrationPoint.from_field_point(FIELD_POINTS[n], p)
        for n, p in zip(names, lens.undistort(np.asarray(pixels)), strict=True)
    ]
    fit = calculate_homography(points)
    issues = evaluate_matrix_orientation(fit.matrix, size, lens=lens)
    if issues:
        raise ValueError(" / ".join(issues))
    if not all(fit.inliers) or np.median(fit.errors_metres) > 1 or max(fit.errors_metres) > 2:
        raise ValueError("Revise os cliques. Há pontos inconsistentes com a projeção.")
    return fit.matrix


def run(folder):
    req = json.loads((folder / "request.json").read_text(encoding="utf-8"))
    video = Path(req["video"])
    report = (
        Path(req["report"]) if req.get("report") else folder / "auto" / "camera_calibration.json"
    )
    if not req.get("report") and not report.exists():
        from fixed_camera import FALLBACK

        try:
            process_video(
                video,
                None,
                report.parent,
                config=CameraMotionConfig(propagation_method="fixed_camera"),
                write_video=False,
            )
        except ValueError as error:
            if FALLBACK not in str(error):
                raise
            # No reliable camera. Only explicitly corrected frames may export metres.
            capture = cv2.VideoCapture(str(video))
            try:
                count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
                width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH))
                height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
            finally:
                capture.release()
            empty = {
                "schema_version": 1,
                "video_sha256": sha256_file(video),
                "config": {"propagation_method": "fixed_camera"},
                "lens": {"width": width, "height": height, "k1": 0.0},
                "frames": [
                    {"frame_index": k, "matrix_undistorted_pixel_to_metre": None}
                    for k in range(1, count + 1)
                ],
            }
            report.parent.mkdir(parents=True, exist_ok=True)
            report.write_text(json.dumps(empty), encoding="utf-8")
    data = report.read_bytes()
    payload = json.loads(data)
    cal = load_camera_calibration(report, video, content=data)
    capture = cv2.VideoCapture(str(video))
    try:
        count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
        if count <= 0 or count != len(cal.matrices):
            raise ValueError("Número de quadros incompatível")
        i = req["frame"] or next((k for k, h in cal.matrices.items() if h is None), 1)
        if i not in cal.matrices:
            raise ValueError("Quadro fora do vídeo")
        if i > 1 and not capture.set(cv2.CAP_PROP_POS_FRAMES, i - 1):
            raise ValueError("Não foi possível selecionar o quadro")
        fps = capture.get(cv2.CAP_PROP_FPS)
        ok, image = capture.read()
        if not ok or image.shape[:2] != (cal.lens.height, cal.lens.width):
            raise ValueError("Resolução incompatível")
    finally:
        capture.release()
    if req["points"]:
        matrix = solve(req["points"], cal.lens)
        image = draw_overlay(image, matrix, cal.lens)
        # Write an external v1 calibration. Do not copy stale solver statistics.
        result = {k: payload[k] for k in ("schema_version", "video_sha256", "lens")}
        result["video"] = {
            "fps": fps,
            "frame_count": count,
            "width": cal.lens.width,
            "height": cal.lens.height,
        }
        if cal.fixed_camera:
            result["config"] = {"propagation_method": "fixed_camera"}
        result["frames"] = [
            {
                "frame_index": k,
                "matrix_undistorted_pixel_to_metre": None if h is None else h.tolist(),
            }
            for k, h in cal.matrices.items()
        ]
        result["frames"][i - 1]["matrix_undistorted_pixel_to_metre"] = matrix.tolist()
        result["assisted"] = {**payload.get("assisted", {}), str(i): req["points"]}
        (folder / "candidate.json").write_text(
            json.dumps(result, allow_nan=False), encoding="utf-8"
        )
    if not cv2.imwrite(str(folder / "view.png"), image):
        raise OSError("Falha ao salvar prévia")
    info = {
        "frame": i,
        "count": count,
        "missing": cal.matrices[i] is None,
        "landmarks": {n: p.metre for n, p in FIELD_POINTS.items()},
    }
    (folder / "response.json").write_text(json.dumps(info), encoding="utf-8")


if __name__ == "__main__":
    try:
        run(Path(sys.argv[1]))
    except (OSError, ValueError, KeyError, cv2.error) as error:
        sys.exit(str(error))
