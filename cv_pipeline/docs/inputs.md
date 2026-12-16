<a name="insumos-de-desenvolvimento-ta-118"></a>

# Development inputs (TA-118)

Machine-readable source: [`inputs.json`](inputs.json). **video and weights never** enter Git; they stay outside the repository and are checked by SHA-256.

<a name="clipe-canônico-teste_partidamp4"></a>

## Canonical clip: `teste_partida.mp4`

| Field | Value |
|---|---|
| SHA-256 | `60d716347f9c3c6334b74b3400df51de056f19bdf4bdc46f7fc0b339e147b3ab` |
| Size | 96,665,684 bytes (recorded as `96.665.684` in the original input documentation) |
| Resolution / fps | 1920×1080, 30 fps (H.264) |
| Duration/frames | 41.6 s, 1,248 frames |
| Camera | mobile (the region of the field changes along the clip) |
| Remarks | Watermark of screen recorder; not clean transmission |

Canonical values: [`inputs.json`](inputs.json); this text repeats them and a test gives that they remain equal.

Where to place: in any folder outside the repository (e.g. `~/Downloads/teste_partida.mp4`). Enter the path by `--path` or by the `TATIC_CLIP_PATH` variable. Check (SHA-256 in 1 MiB blocks):

```bash
python scripts/verify_clip.py --path /caminho/teste_partida.mp4
```

<a name="pesos-de-desenvolvimento-detector-a-yolo26n-coco"></a>

## Development weights: detector A (YOLO26n COCO)

| Field | Value |
|---|---|
| File | `yolo26n.pt` |
| Official URL | `https://github.com/ultralytics/assets/releases/download/v8.4.0/yolo26n.pt` |
| SHA-256 | `9b09cc8bf347f0fc8a5f7657480587f25db09b34bf33b0652110fb03a8ad4fef` |
| Size | 5,544,453 bytes |

Default folder: `~/.taticanalytics/models` (Windows: `%USERPROFILE%\.taticanalytics\models`); change with `--models-dir` or `TATIC_MODELS_DIR`.

```bash
python scripts/fetch_models.py               # baixa se faltar e confere o hash
python scripts/fetch_models.py --verify-only # só confere, sem rede
```

Download requires HTTPS (including redirects), aborts above 110% of expected size or after 10 min in total, uses temporary file (removed in any failure) and atomic renaming: diverging size or hash fails with clear message and nothing is installed. An already existing invalid file is replaced only by a verified download. File already present with the correct hash is not downloaded again.

The C detector (football, Roboflow) is for slower validations; its weights are obtained manually (links on [README](../README.md#supervised-comparison-ta-54)).

<a name="licenças-dos-pesos"></a>

## Model weight licenses

Checked in 06/12/2026 and updated in 09/12/2026 in official sources and checkpoint metadata (inspected without deserializing).

| Checkpoint | License | Source / Integrity / Safeguard |
|---|---|---|
| `yolo26n.pt` (Ultralytics) | AGPL-3.0 (there is Enterprise license apart) | The checkpoint itself records `license: AGPL-3.0` (inspected without deserializing), and the `ultralytics/ultralytics` and `ultralytics/assets` repositories bring `LICENSE` AGPL-3.0. Ultralytics offers Enterprise license for proprietary use (https://www.ultralytics.com/license). |
| `football-ball-detection-v2.pt` (Roboflow Sports, dedicated TA-56 ball detector) | **AGPL-3.0** | **Source:** Google Drive ID `1isw4wx-MK9h9LMr36VvIWlJD6ppUvw7V`, referenced in `roboflow/sports` (`examples/soccer/setup.sh` where the destination name is `football-ball-detection.pt` and the actual filename is `football-ball-detection-v2.pt`). **Size:** 136,786,099 bytes. **SHA-256:** `678fbad05134f19c5094cb8d273812ec9c6691228180d46832551ecf99ed2912`. **Metadata (inspected with `pickletools`, without deserialising:** `license: AGPL-3.0 (https://ultralytics.com/license)`, data `2024-07-25`, Ultralytics `8.2.64`, base `yolov8x.pt`, `football-ball-detection-2/data.yaml` (the dataset v2 public page in the Roboflow Universe displays CC BY 4.0). The licence MIT of `roboflow/sports` only covers the repository code, not the weights; confirm exact lineage with the publisher before any use outside the academic scope. |
| `football-player-detection.pt` (Roboflow Sports) | **Not confirmed** | The `roboflow/sports` code is MIT, but the weights are on Google Drive (`setup.sh`) without confirmed binary license; they derive from Ultralytics models (probable AGPL-3.0) and datasets from the Roboflow Universe. Do not treat as released for distribution until you confirm with the author. |
| `yolo-football-ball-detection.pt` (martinjolif, Hugging Face) | AGPL-3.0 | Model card; base YOLO11 (Ultralytics). Published results do not measure our video. |

Practical consequence (value for `football-ball-detection-v2.pt`, `yolo26n.pt` and the `ultralytics` library):

- **Academic and internal (local) use:** suitable in the current scope of the disciplina/pesquisa, without external redistribution; weights remain outside the Git.
- **Pipeline distribution or operation as a network service:** requires to comply with AGPL-3.0 (including the 13 clause, which obliges you to provide the source code corresponding to those who interact remotely with the service, in addition to preserving warnings and license terms: https://opensource.org/license/agpl-3.0) or obtaining alternative commercial license with Ultralytics (https://www.ultralytics.com/license) and confirmation of the weight publisher. As the repository adopts MIT license for its own code, decide licensing (and compatibility with AGPL-3.0) before any distribution or publication as a service.

This isn't legal.

<a name="medição-do-detector-a-em-cpu-06122026-repetida"></a>

## A detector measurement in CPU (06/12/2026, repeated)

```bash
python scripts/benchmark_detector.py --video "$CLIP" --model "$MODELS/yolo26n.pt" \
  --samples 50 --output docs/research/benchmark-yolo26n-cpu.json
```

The benchmark checks the SHA-256 of the clip and the weight before loading the model and records the hashes in the JSON. The complete result, with the 50 samples per frame, is in [`benchmark-yolo26n-cpu.json`](research/benchmark-yolo26n-cpu.json) (9 KB: small, without video or weight, allows to recalculate median, mean and p95).

* Machine: AMD Ryzen 7 7735HS (8 cores/ 16 threads; PyTorch used 8 threads), 13.7 GB of RAM, Windows 11. Inference in CPU (`device=cpu`); integrated Radeon was not used.
* Versions: Python 3.12.10, Torch 2.14.0 +cpu, Torchvision 0.29.0 +cpu, ultralytics 8.4.163, opencv 4.14.0, numpy 2.4.6.
* Parameters: 50 spaced frames (0 index to 1247), `imgsz=1280`, `conf=0.25`, `classes=[0, 32]`, lot 1. Untimed heating reuses the first table, which is then the first sample.
* Time per model call (preprocessing + inference + post-processing; checkpoint is end-to-end without separate IoU suppression): **median 241 ms, mean 266 ms, p95 482 ms**, min. 146 ms, max. 596 ms.
* Inference only: median 220 ms, mean 243 ms, p95 458 ms.
* Median 20 detections (person or ball) per frame.

| Extrapolation to 1,248 frames (no decoding) | Per frame | Total | Frames/s |
|---|---|---|---|
| By the median | 241 ms | 5 min 00 s | 4.2 |
| **By the average (the total time depends on it)** | 266 ms | **5 min 32 s** | 3.8 |
| By p95 (slower plausible case) | 482 ms | 10 min 02 s | 2.1 |

Use the average, not the median, to estimate the total time: the median underestimates when there is a long tail. Plan between ~ 5.5 min (average) and ~ 10 min (p95).

Conditions and limitations: a single execution, **without the idle machine** (CPU load of ~ 65 – 68% measured before and after, with OneDrive, Radeon Software, Epic Games, Edge and Orca active; user processes have not been closed), then the numbers may be above ideal and vary between executions. It does not include video decoding. The previous measurement (median 267 ms, mean 346 ms, p95 774 ms, ~ 7 min 12s by average) was also done with other active processes and was replaced. Repeat with the machine really idle before using as a performance budget.
