"""Generate the SYNTHETIC match used for the TA-182 screenshots and publish it to an inbox.

Nothing here comes from a real match: the pitch is drawn, the players are moving markers and the
camera is invented. The video is drawn with the pipeline's reference projection
(``camera_motion.project`` and ``Lens.distort``), so the rings drawn by the app are checked against
an implementation they do not share.

    python desktop-pilot/evidence/ta182-synthetic.py <new empty directory> [shifted|vfr|rotated]

The optional variant alters the video before it is hashed, to show that the app refuses to draw rings
when frames cannot be matched by presentation time: a first frame at 0.04 s, a variable frame rate
or a 180 degree display rotation.

Needs the cv_pipeline requirements and ffmpeg with libx264 on PATH. Writes the video, tracking and
camera report under the directory and publishes one run to ``<directory>/inbox``.
"""

import hashlib
import json
import math
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "cv_pipeline" / "src"))

from camera_motion import Lens, project  # noqa: E402
from field_model import FIELD_POLYLINES  # noqa: E402
from inbox_publish import publish_run  # noqa: E402

WIDTH, HEIGHT, FPS, FRAMES = 1280, 720, 25, 250
UNCALIBRATED = range(200, 226)  # frames without a matrix, where no ring may appear
LENS = Lens(WIDTH, HEIGHT, -0.08)
# team, x, y, radius of the loop in metres, phase
PLAYERS = [
    (1, 36, 20, 4, 0.0), (1, 40, 46, 3, 1.1), (1, 47, 33, 5, 2.3), (1, 52, 56, 3, 3.0),
    (1, 58, 14, 4, 4.2), (1, 66, 40, 3, 5.1), (2, 44, 12, 3, 0.7), (2, 55, 28, 4, 1.9),
    (2, 61, 50, 3, 2.8), (2, 69, 22, 5, 3.7), (2, 73, 47, 3, 4.6), (2, 49, 43, 4, 5.6),
]


def camera(pan: float) -> np.ndarray:
    """Undistorted pixel -> metre homography of a camera behind the near touchline."""
    centre = np.array([52.5, -30.0, 24.0])
    forward = np.array([52.5 + pan, 31.0, 0.0]) - centre
    forward /= np.linalg.norm(forward)
    right = np.cross(forward, [0.0, 0.0, 1.0])
    right /= np.linalg.norm(right)
    rotation = np.stack([right, np.cross(forward, right), forward])
    intrinsic = np.array([[1350.0, 0, WIDTH / 2], [0, 1350.0, HEIGHT / 2], [0, 0, 1]])
    ground = np.c_[rotation[:, 0], rotation[:, 1], -rotation @ centre]
    matrix = np.linalg.inv(intrinsic @ ground)
    return matrix / np.abs(matrix).max()


def pixels(matrix: np.ndarray, metres) -> np.ndarray:
    return LENS.distort(project(np.linalg.inv(matrix), np.asarray(metres, dtype=float)))


def draw(matrix: np.ndarray, positions, index: int) -> np.ndarray:
    image = np.full((HEIGHT, WIDTH, 3), (40, 44, 42), np.uint8)
    for stripe in range(-1, 16):
        x0, x1 = stripe * 7.0, (stripe + 1) * 7.0
        edge = [(x, -4) for x in np.linspace(x0, x1, 8)] + [(x, 72) for x in np.linspace(x1, x0, 8)]
        shade = (54, 112, 76) if stripe % 2 else (50, 102, 70)
        cv2.fillPoly(image, [np.rint(pixels(matrix, edge)).astype(np.int32)], shade, cv2.LINE_AA)
    for polyline in FIELD_POLYLINES:
        dense = np.concatenate([np.linspace(a, b, 60) for a, b in zip(polyline, polyline[1:])])
        line = np.rint(pixels(matrix, dense)).astype(np.int32)
        cv2.polylines(image, [line], False, (230, 236, 232), 2, cv2.LINE_AA)
    for (team, x, y), foot in zip(positions, pixels(matrix, [p[1:] for p in positions]), strict=True):
        u, v = (int(round(float(value))) for value in foot)
        shirt = (245, 245, 245) if team == 1 else (40, 200, 250)
        cv2.ellipse(image, (u, v), (6, 3), 0, 0, 360, (20, 30, 24), -1, cv2.LINE_AA)
        cv2.line(image, (u, v - 3), (u, v - 20), shirt, 7, cv2.LINE_AA)
        cv2.circle(image, (u, v - 26), 5, (150, 180, 215), -1, cv2.LINE_AA)
    cv2.putText(image, f"SYNTHETIC  frame {index}", (24, 40), 0, 0.8, (255, 255, 255), 2, cv2.LINE_AA)
    return image


VARIANTS = {
    "shifted": (["-i"], ["-c", "copy", "-output_ts_offset", "0.04"]),
    "vfr": (["-i"], ["-vf", "setpts=(N+gte(N\\,100)*floor((N-100)/2))/25/TB", "-fps_mode", "vfr",
                     "-c:v", "libx264", "-pix_fmt", "yuv420p"]),
    "rotated": (["-display_rotation", "180", "-i"], ["-c", "copy"]),
}


def main(target: Path, variant: str | None = None) -> None:
    target.mkdir(parents=True, exist_ok=True)
    video = target / "synthetic-original.mp4"
    encoder = subprocess.Popen(
        ["ffmpeg", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24",
         "-s", f"{WIDTH}x{HEIGHT}", "-r", str(FPS), "-i", "-", "-c:v", "libx264",
         "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(video)],
        stdin=subprocess.PIPE,
    )
    tracking, calibration = [], []
    for index in range(1, FRAMES + 1):
        seconds = (index - 1) / FPS
        matrix = camera(6 * math.sin(seconds / 2.5))  # a slow pan, so a stale frame would show
        positions = [
            (team, x + radius * math.cos(seconds * 0.9 + phase),
             y + radius * math.sin(seconds * 0.9 + phase))
            for team, x, y, radius, phase in PLAYERS
        ]
        encoder.stdin.write(draw(matrix, positions, index).tobytes())
        tracking.append({
            "frame_id": index,
            "timestamp": round(index / FPS, 3),
            "entities": [
                {"type": "player", "id": number, "team_id": team, "x": round(x, 2), "y": round(y, 2)}
                for number, (team, x, y) in enumerate(positions, start=1)
            ],
        })
        calibration.append({
            "frame_index": index,
            "matrix_undistorted_pixel_to_metre": None if index in UNCALIBRATED else matrix.tolist(),
        })
    encoder.stdin.close()
    if encoder.wait():
        raise SystemExit("ffmpeg failed")
    if variant:
        before, after = VARIANTS[variant]
        altered = target / f"synthetic-{variant}.mp4"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", *before, str(video), *after, str(altered)],
                       check=True)
        video = altered

    (target / "tracking.json").write_text(json.dumps({
        "match_info": {"video_name": video.name, "frame_rate": FPS,
                       "resolution": {"width": WIDTH, "height": HEIGHT}},
        "frames": tracking,
    }), encoding="utf-8")
    (target / "camera_calibration.json").write_text(json.dumps({
        "video_sha256": hashlib.sha256(video.read_bytes()).hexdigest(),
        "video": {"width": WIDTH, "height": HEIGHT, "fps": FPS, "frame_count": FRAMES},
        "lens": {"width": WIDTH, "height": HEIGHT, "k1": LENS.k1},
        "frames": calibration,
    }), encoding="utf-8")
    result = publish_run(
        tracking_path=target / "tracking.json", source_video=video, inbox_dir=target / "inbox",
        home_team=f"Sintético {variant}" if variant else "Sintético Claro", away_team="Sintético Ouro", competition="TA-182 (dados sintéticos)",
        home_team_id=1,
    )
    print(result)


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), *sys.argv[2:3])
