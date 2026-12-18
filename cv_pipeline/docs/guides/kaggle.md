<a name="execução-completa-no-kaggle-com-gpu-ta-63"></a>

# Full GPU run on Kaggle (TA-63)

Process **1,248** `teste_partida.mp4` frames twice. Execution A uses TA-54 football detectors. Execution B uses `yolo26n.pt` for comparison. Each execution generates its own JSON of tracking v1 and abstract.

<a name="1-preparar-os-quatro-datasets-privados"></a>

## 1. Prepare the four private datasets

| Dataset on **Add Input → Datasets → Your Datasets** | Content |
| --- | --- |
| `ycurli3/tatic-video` | `teste_partida.mp4` |
| `ycurli3/tatic-modelos` | `football-player-detection-v9.pt`, `football-ball-detection-v2.pt` and `yolo26n.pt` |
| `ycurli3/tatic-calibracao` | TA-121 folder with `manifest.json`, `frames/` and `calibrations/`, or `camera_calibration.json` already propagated |
| `ycurli3/tatic-codigo` | `tatic-codigo.zip` generated from local commit |

Generate ZIP at the root of the repository in PowerShell. The command includes `HEAD` only the pipeline files required for execution. Preserve the paths within the calibration folder and keep video, weights and calibration out of Git.

If you have the local calibration already propagated to the 1,248 frames, send the `camera_calibration.json` file to `ycurli3/tatic-calibracao`. The 1 cell gives priority to that file and the two executions reuse it.

```powershell
$zip = Join-Path $env:TEMP "tatic-codigo.zip"
git archive --format=zip "--output=$zip" HEAD cv_pipeline/src cv_pipeline/scripts cv_pipeline/configs/pipeline.default.json cv_pipeline/requirements.txt
if ($LASTEXITCODE -ne 0) { throw "Falha ao gerar o ZIP do pipeline" }
$zip
```

Send this file to `ycurli3/tatic-codigo` and keep the four datasets as **Private**. Consult the weights license notes before distributing the inputs. [Input Manifesto](../inputs.md)

<a name="2-configurar-o-notebook"></a>

## 2. Configure the notebook

Create a private notebook, add the four datasets, and select a GPU in **Settings → Accelerator**. Check the balance of the quota in the panel and activate **Internet** to install the packages. The 2 cell checks that the PyTorch session supports the chosen architecture. [Kaggle Notebook Documentation](https://www.kaggle.com/docs/notebooks), [quota and use of GPU](https://www.kaggle.com/page/GPU-tips-and-tricks)

<a name="3-células-do-notebook"></a>

## 3. Notebook cells

<a name="célula-1--localizar-o-código-e-as-entradas"></a>

### Cell 1 — Locate the code and inputs

The cell searches for the name of the files in `/kaggle/input`, including in subdirectories created by Kaggle. The code works with the ZIP mounted or with its already extracted content.

```python
import json
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

INPUT = Path("/kaggle/input")
WORK = Path("/kaggle/working")


def find_one(name, root=INPUT):
    matches = sorted(path for path in root.rglob(name) if path.is_file())
    if len(matches) != 1:
        raise RuntimeError(f"Esperava um arquivo {name} em {root}. Encontrei {matches}")
    return matches[0]


video = find_one("teste_partida.mp4")
player_v9 = find_one("football-player-detection-v9.pt")
ball_v2 = find_one("football-ball-detection-v2.pt")
yolo26n = find_one("yolo26n.pt")

if any(INPUT.rglob("tatic-codigo.zip")):
    code_root = WORK / "tatic-codigo"
    with ZipFile(find_one("tatic-codigo.zip")) as archive:
        archive.extractall(code_root)
else:
    code_root = INPUT
pipeline_dir = find_one("run_pipeline.py", code_root).parents[1]

if any(INPUT.rglob("camera_calibration.json")):
    calibration = find_one("camera_calibration.json")
else:
    manifests = []
    for path in sorted(INPUT.rglob("manifest.json")):
        if not path.is_file():
            continue
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            continue
        if isinstance(payload, dict) and "keyframes" in payload:
            manifests.append(path)
    if len(manifests) != 1:
        raise RuntimeError(f"Esperava um manifesto TA-121. Encontrei {manifests}")
    calibration = manifests[0]

print(f"Código {pipeline_dir}\nVídeo {video}\nCalibração {calibration}")
```

<a name="célula-2--instalar-dependências-e-verificar-a-gpu-e-o-vídeo"></a>

### Cell 2 — Install dependencies and verify the GPU and video

Use PyTorch, the CUDA Torchvision and OpenCV that already come in Kaggle image. Install the packages below with `--no-deps` to preserve this installation. A P100 requires `sm_60`. The session image can bring a built without this architecture.

```python
pins = {}
for line in (pipeline_dir / "requirements.txt").read_text(encoding="utf-8").splitlines():
    if "==" in line and not line.startswith("#"):
        package, version = line.split("==", 1)
        pins[package.lower()] = version

packages = ["lap", "ultralytics", "ultralytics-thop", "PyYAML", "psutil"]
specs = [f"{package}=={pins[package.lower()]}" for package in packages]
subprocess.run([sys.executable, "-m", "pip", "install", "--no-deps", *specs], check=True)

import cv2
import torch

has_cuda = torch.cuda.is_available()
gpu = torch.cuda.get_device_name(0) if has_cuda else "indisponível"
capability = torch.cuda.get_device_capability(0) if has_cuda else None
architectures = torch.cuda.get_arch_list()
architecture = f"sm_{capability[0]}{capability[1]}" if capability else None
print("PyTorch", torch.__version__, "| CUDA", torch.version.cuda)
print("GPU", gpu, "| Capability", capability, "| Arquiteturas do build", architectures)
if architecture not in architectures:
    raise RuntimeError(
        f"GPU {gpu} ({architecture}) sem suporte neste build do PyTorch. "
        "Em Settings → Accelerator, troque para GPU T4 x2 e execute a célula "
        "novamente com o PyTorch da imagem. O pipeline usa apenas cuda:0."
    )

print("OpenCV", cv2.__version__)
assert cv2.__version__.startswith("4."), "O pipeline requer OpenCV 4.x"
capture = cv2.VideoCapture(str(video))
try:
    assert capture.isOpened(), f"OpenCV não conseguiu abrir {video}"
finally:
    capture.release()

inspection = subprocess.run(
    [sys.executable, "src/main.py", "--video", str(video), "--verify-frame-count"],
    cwd=pipeline_dir,
    stdout=subprocess.PIPE,
    text=True,
    check=True,
)
print(inspection.stdout, end="")
decoded_frames = next(
    int(line.removeprefix("Decoded frames: "))
    for line in inspection.stdout.splitlines()
    if line.startswith("Decoded frames: ")
)

runs = {
    "A": ["--model", str(player_v9), "--ball-model", str(ball_v2)],
    "B": ["--model", str(yolo26n), "--no-ball-model"],
}


def run_tracking(output_dir, calibration_path, model_args, extra_args):
    output_dir.mkdir(exist_ok=True)
    command = [
        sys.executable,
        "-u",
        "scripts/run_pipeline.py",
        "--video",
        str(video),
        "--calibration",
        str(calibration_path),
        "--config",
        "configs/pipeline.default.json",
        *model_args,
        "--device",
        "cuda:0",
        "--roi",
        "100,58,1820,1022",
        "--ignore-rect",
        "1510,955,1800,1035",
        "--ignore-rect",
        "1795,860,1824,940",
        "--output",
        str(output_dir / "tracking.json"),
        "--summary-json",
        str(output_dir / "summary.json"),
        *extra_args,
    ]
    with subprocess.Popen(
        command,
        cwd=pipeline_dir,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    ) as process:
        for line in process.stdout:
            print(line, end="", flush=True)
        status = process.wait()
    if status:
        raise subprocess.CalledProcessError(status, command)
```

<a name="sessão-interativa--medir-60-quadros"></a>

### Interactive session — Measure 60 frames

Run the 1 and 2 cells and rotate the passage below into a temporary cell. Use the JSON already propagated to measure the 60 frames without spreading the calibration. With a TA-121 manifest, the propagation runs through the entire video and tracking time is measured separately.

```python
smoke_dir = WORK / "ta63-smoke-A"
run_tracking(smoke_dir, calibration, runs["A"], ["--max-frames", "60", "--progress-every", "10"])
smoke = json.loads((smoke_dir / "summary.json").read_text(encoding="utf-8"))
frames = smoke["total_frames"]
assert frames == 60 and smoke["validation"]["valid"]
print(f"Tracking: {smoke['timings']['tracking_seconds'] / frames:.3f} s/quadro")
print(f"Pipeline completo: {smoke['timings']['elapsed_seconds'] / frames:.3f} s/quadro")
```

After the test passes, remove the temporary cell, add the 3 and 4 cells and choose **Save Version → Save & Run All** to run in a new session.

<a name="célula-3--rodar-as-duas-configurações-no-clipe-inteiro"></a>

### Cell 3 — Run both configurations on the full clip

A and B use the same calibration, mask and tracking configuration. If the input is the manifest, B receives `ta63-A/work/camera_motion/camera_calibration.json` produced by A in `--calibration`. The `--no-ball-model` parameter makes B use only the `yolo26n.pt` detections, including for the ball. The output includes the progress that the pipeline sends to stderr.

```python
calibration_for_b = (
    calibration
    if calibration.name == "camera_calibration.json"
    else WORK / "ta63-A" / "work" / "camera_motion" / "camera_calibration.json"
)
failed_runs = []
for name, model_args in runs.items():
    output_dir = WORK / f"ta63-{name}"
    try:
        if (
            name == "B"
            and calibration_for_b != calibration
            and ("A" in failed_runs or not calibration_for_b.is_file())
        ):
            raise FileNotFoundError(f"Calibração de A indisponível: {calibration_for_b}")
        run_tracking(
            output_dir,
            calibration if name == "A" else calibration_for_b,
            model_args,
            [
                "--work-dir",
                str(output_dir / "work"),
                "--batch-size",
                "100",
                "--resume",
                "--progress-every",
                "50",
            ],
        )
    except subprocess.CalledProcessError as error:
        print(f"Execução {name} terminou com código {error.returncode}", file=sys.stderr)
        failed_runs.append(name)
    except OSError as error:
        print(f"Execução {name}: {error}", file=sys.stderr)
        failed_runs.append(name)

if failed_runs:
    raise RuntimeError(f"Execuções com falha: {', '.join(failed_runs)}")
```

When the color grouping cannot adjust two teams in the clip, the execution ends with `Could not fit two team color clusters`. With the grouping adjusted, valid uncut shirt tracks stay off track. The summary records these tracks in `team_classification.omitted_tracks` and their observations in `export_rules.omitted.missing_team.player` when there are omissions.

In a session with available checkspoints, run the cell again to resume the batches recorded in `ta63-A/work` and `ta63-B/work`. The state of BoT-SORT is restarted on the resume. Track IDs may differ at the border in relation to uninterrupted execution. `progress.json` indicates the stage and progress of each execution. **Save & Run All** starts a clean session.

<a name="célula-4--validar-e-comparar-os-resultados"></a>

### Cell 4 — Validate and compare the results

```python
for name in runs:
    output_dir = WORK / f"ta63-{name}"
    subprocess.run(
        [sys.executable, "src/validate_output.py", str(output_dir / "tracking.json")],
        cwd=pipeline_dir,
        check=True,
    )
    summary = json.loads((output_dir / "summary.json").read_text(encoding="utf-8"))
    total_frames = summary["total_frames"]
    assert summary["validation"]["valid"] and summary["validation"]["errors"] == 0
    assert total_frames == decoded_frames, f"{name}: {total_frames} de {decoded_frames} quadros"
    print(name, json.dumps(summary, indent=2))
```

Compare `ball_detection_rate` (faction of tables with exported ball), Player IDs and referees, trails omitted for lack of time and runtimes. An execution may have zero balls exported. The validator must indicate **VALID** and zero errors in both outputs.

<a name="4-conferir-no-java-core"></a>

## 4. Verify in Java Core

Download the `tracking.json` and `summary.json` of each folder in the **Output** tab of the notebook. Keep both files outside Git, for example in `~/.taticanalytics/outputs/ta63/ta63-A/` and `~/.taticanalytics/outputs/ta63/ta63-B/`.

Up Java Core from `java_core/` with JDK 17.

```powershell
mvn spring-boot:run "-Dspring-boot.run.arguments=--server.address=127.0.0.1 --server.port=18081"
```

In another PowerShell terminal, send the tracking of each execution and check the endpoints with the `matchId` returned. Change `ta63-A` by `ta63-B` on the second check.

```powershell
$json = "$env:USERPROFILE\.taticanalytics\outputs\ta63\ta63-A\tracking.json"
$upload = curl.exe --fail-with-body -sS -F "file=@$json" http://127.0.0.1:18081/api/v1/analytics/matches | ConvertFrom-Json
$matchId = $upload.matchId

curl.exe -sS "http://127.0.0.1:18081/api/v1/analytics/players?matchId=$matchId"
curl.exe -sS "http://127.0.0.1:18081/api/v1/analytics/player/1/stats?matchId=$matchId"
curl.exe -sS "http://127.0.0.1:18081/api/v1/analytics/possession/players?matchId=$matchId"
curl.exe -sS "http://127.0.0.1:18081/api/v1/analytics/possession/teams?matchId=$matchId"
curl.exe -sS "http://127.0.0.1:18081/api/v1/analytics/player/1/heatmap?matchId=$matchId"
```

Check if the distances traveled are plausible for the 41.6 s of the clip, whether the total team possession fits in this interval and whether the heatmap contains filled cells.

## 5. Annotate and publish a Kaggle run for the local inbox (TA-181 / TA-189)

To produce a self-contained Kaggle output folder (`tracking.json`, `annotated.mp4`, and `match.json`) in a single command so it can be downloaded and dropped directly into your local `~/.taticanalytics/inbox/` directory, pass `--annotate` and `--inbox-dir` directly to `scripts/run_pipeline.py` in Cell 3 (`--annotate` implies `--publish-inbox`):

```python
inbox_dir = WORK / "inbox"
run_tracking(
    output_dir,
    calibration if name == "A" else calibration_for_b,
    model_args,
    [
        "--work-dir",
        str(output_dir / "work"),
        "--batch-size",
        "100",
        "--resume",
        "--progress-every",
        "50",
        "--annotate",
        "--inbox-dir",
        str(inbox_dir),
        "--run-id",
        f"kaggle-ta63-{name}",
    ],
)
```

`run_pipeline.py` renders `annotated.mp4` inside `/kaggle/working/inbox/<run_id>/` (using H.264 when FFmpeg with `libx264` is available, or falling back to `mp4v` with a warning otherwise) **before** writing `match.json`, and records `"annotated_video_path": "annotated.mp4"` as a run-relative POSIX path.

- **Annotated output is optional:** if you only need `tracking.json` and `match.json`, omit `--annotate` and pass `--publish-inbox --inbox-dir /kaggle/working/inbox` instead.
- **Java/Maven prerequisites for `--annotate`:** rendering the possession scoreboard invokes `java_core` via JDK 17 and Maven (or a pre-built `--java-classpath`). If Java/Maven is unavailable in the Kaggle image, annotation fails gracefully with a warning on `stderr` and the run is still published with `"annotated_video_path": null`.
- **Explicit `--run-id` recovery:** publishing never overwrites an existing `<run_id>` folder. If you re-run Cell 3 in the same session after a partial or previous run, either pass a new `--run-id`, omit `--run-id` to auto-generate a unique timestamped ID, or remove the previous `/kaggle/working/inbox/<run_id>` folder before re-running.

`match.json` preserves the producer's `/kaggle/input/...` path as a string reference alongside `file_name`, `file_size_bytes`, and `fingerprint_sha256`; on your local machine, the desktop app treats unavailable or foreign paths as unlinked and offers relinking (never failing the import and never opening the foreign path blindly).

Download the generated `<run_id>` folder (containing `tracking.json`, `annotated.mp4`, and `match.json`) from Kaggle **Output** and copy it into `~/.taticanalytics/inbox/` (on Windows: `%USERPROFILE%\.taticanalytics\inbox\`). Consumers verify `tracking.json` against `tracking_sha256` before recognising the downloaded run as complete. See [Local inbox format v1](../../../docs/reference/inbox-format-v1.md) for the descriptor schema.
