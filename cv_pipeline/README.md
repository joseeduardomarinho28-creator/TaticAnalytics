# TaticAnalytics — CV Pipeline

[Project README](../README.md) · [Documentation index](../docs/README.md) · [Tracking JSON v1 contract](../docs/reference/tracking-json-v1.md) · [Research and reports](../docs/README.md#research-and-reports)

[Local installation](#clean-installation) · [End-to-end pipeline](#end-to-end-pipeline-ta-63) · [Full execution in Kaggle (GPU)](docs/guides/kaggle.md) · [Tests](#tests)

[Ball annotation tool](docs/guides/annotation-tool.md) · [Identity evaluation](docs/guides/identity-evaluation.md)

Pipeline Python responsible for transforming soccer video into tracking data consumed by the Java core. The single command (`src/main.py` with `--output` or `scripts/run_pipeline.py`) chains video inspection, frame calibration (`camera_motion`), detection/tracking BoT-SORT with dedicated ball detector (`ball_detector`), field filter (`pitch_filter`), time rating (`team_classifier`), export rules (`export_rules`), export on contract v1 (`exporter`) and independent validation (`validate_output`).

<a name="insumos-de-desenvolvimento-clipe-e-pesos-ta-118"></a>

## Development inputs: clip and weights (TA-118)

The canonical clip is `teste_partida.mp4` (41.6 s, 1,248 frames, 1080p, 30 fps, mobile camera, watermark of the recorder) and the development detector is A, YOLO26n COCO. Video and weights are **out of Git**; names, hashes, licenses and measurements are in [docs/inputs.md](docs/inputs.md) and [docs/inputs.json](docs/inputs.json).

```bash
# Bash/Zsh. Cada etapa só roda se a anterior passar (&&): falha de hash encerra a receita.
CLIP="$HOME/Downloads/teste_partida.mp4"   # ajuste; ou defina TATIC_CLIP_PATH
MODELS="$HOME/.taticanalytics/models"      # ou TATIC_MODELS_DIR
python scripts/verify_clip.py --path "$CLIP" \
  && python scripts/fetch_models.py --models-dir "$MODELS" \
  && python src/detect_frame.py --video "$CLIP" --seconds 0 \
       --model "$MODELS/yolo26n.pt" --output output/dev-frame0 \
  && python scripts/benchmark_detector.py --video "$CLIP" \
       --model "$MODELS/yolo26n.pt" --samples 50   # opcional: tempo por quadro em CPU
```

In PowerShell, `~` is not expanded by native programs: use full paths (`$env:USERPROFILE`) and stop at the first output code different from zero (`if ($LASTEXITCODE -ne 0) { throw }` after each `python`). Quotes are required if the path has spaces. `fetch_models.py --verify-only` only checks, without network. The benchmark also checks the hash of the clip and weight before loading the template and refuses files other than those of the manifest.

A divergent hash or size interrupts the download and does not install the file; download requires HTTPS on all redirects and has byte and time limit. The C detector (football) is for slower validations, with manually obtained weights (links in the TA-54 section).

<a name="primeira-detecção-em-um-quadro-ta-53"></a>

## First detection in a frame (TA-53)

With active `.venv`, run from `cv_pipeline`:

```bash
python src/detect_frame.py --video "/caminho/para/clipe.mp4" \
  --seconds 0 --model yolo26n.pt --imgsz 1280 --conf 0.25 \
  --device cpu --output output/ta53-1280
```

The pre-trained model is downloaded in the first run if it is not yet local. It is also possible to pass a path to existing weights in `--model`. The script prints the class, confidence and corners of the box of each detection and saves `original.jpg`, `annotated.jpg` and `detections.json`. The JSON records the execution parameters and frame dimensions to facilitate playback. Outputs and weights remain outside Git. A new execution in the same folder replaces your outputs; use different folders to compare parameters.

`xyxy_px` means `[left, top, right, bottom]`, in pixels of the input frame, not of the tensor resized by the model and not in meters. For people, `foot_point_px` uses `[(left + right) / 2, bottom]`: the approximate position of the feet. We do not use the center of the box to calibrate the position of the player. Other classes receive `foot_point_px: null`.

<a name="experimento-de-retomada--24112026"></a>

### Resumption experiment — 24/11/2026

New screen recording, distinct from the clip validated in TA-51. The original has 2880×1800 and duration of approximately 32.84 seconds. The prepared snippet removes the first 8 seconds with controls and cuts the `2880:1620:0:90` region, standardized for 1920×1080 and 30 fps. The local file `TA-53-clipe-24s-1080p.mp4` effectively has 719 frames and 23.967 seconds; it does not replace the previous validation of 30 seconds of TA-51.

Result reproduced in the first frame of this clip, with Ultralytics 8.4.163, YOLO26n, CPU, `imgsz=1280` and `conf=0.25`:

* **How many people?** 32 `person` class detections. They include people on the sides and outside the field; they do not equal 32 players or a real count checked manually. Visual inspection also shows undetectable players.
* **Was the ball detected?** No; no detection of `sports ball` in this frame.
* **What is the confidence?** For people: minimum 0.253, median 0.398 and maximum 0.637. There is no ball confidence to report. The score does not prove a correct detection.
* **Corners or Center?** The `xyxy` values are the corners of the box; the foot position is derived separately, according to the rule above.

The previous exploratory test detected 27 people in an intermediate image; it is not the same input of this playable execution. The marked image was checked: there are field omissions and detections outside of it. This demonstrates the first inference, without proving sufficient quality for tracking or ball possession. Compare models is in TA-54; filtering outside the field, in TA-108.

API reference: [Ultralytics Predict](https://docs.ultralytics.com/modes/predict/).

<a name="melhoria-após-revisão-do-bruno--pessoas-no-campo-e-bola"></a>

### Improvement after Bruno’s Review — People in the Field and Ball

The first execution above is an insufficient **baseline** for match analysis. The script now filters the COCO `person` and `sports ball` classes, eliminates superimposed boxes by class (IoU > 0.4) and accepts a convex region of the field. People are filtered by the foot point; balls, by the center of the box. Detections outside the region are in the JSON with the reason for rejection. There is no artificial cut in the 23 higher confidences: a count above 23 generates warning for review. Less of 23 does not support coverage, as players may be outside the camera or be omitted by the detector. The `person` class does not yet distinguish players from referees.

`configs/ta53-frame0-field.json` contains the approximate region manually marked for the first frame of the **new clip prepared**. The file includes SHA-256, instant and hash size of the decoded pixels. The script rejects its application in another frame. It is not calibration in meters or automatic segmentation; with the camera moving, the region needs to follow the frame (TA-109/TA-108).

A dedicated ball detector was tested: [martinjolif/yolo-football-ball-detection](https://huggingface.co/martinjolif/yolo-football-ball-detection), YOLO11n adjusted for football, AGPL-3.0 license according to the model card. The evaluation results published by the author do not measure this video of ours. Download weights, outside the repository:

```bash
curl --fail --location \
  https://huggingface.co/martinjolif/yolo-football-ball-detection/resolve/main/yolo-football-ball-detection.pt \
  --output /caminho/para/modelos/yolo-football-ball-detection.pt
```

SHA-256 of the tested weights: `fb37942448e7de08745e8aab148d0794f680a738ddd55e5f17abe9ab2d6313fb`.

Improved execution from `cv_pipeline` (adjust local paths):

```bash
python src/detect_frame.py --video "/caminho/TA-53-clipe-24s-1080p.mp4" \
  --seconds 0 --model /caminho/para/modelos/yolo26s.pt --imgsz 1920 \
  --conf 0.25 --field-region configs/ta53-frame0-field.json \
  --ball-model /caminho/para/modelos/yolo-football-ball-detection.pt \
  --ball-imgsz 1280 --ball-conf 0.25 --device cpu --output output/ta53-improved
```

In the first frame: **20 people and one ball within the region**, with confidence of the 0.255 ball. The result was inspected visually; a crop from 0 to 0.6 s shows the small object next to the player's feet moving, supporting the identification of the ball. The reduction of people comes from the spatial filtering and removal of a duplicate box on the goalkeeper, without limiting the count.

**Limitation still open:** in 10 moments sampled (0; 0.2; 0.4; 0.6; 1; 2; 4; 8; 12; 20 s), the uncut ball detector generated candidates in just 3 instants: 0, 12 and 20 s. This is not recall measured or manual validation of the 10 frames. Continuous detection is not yet ready to measure ball ownership.

The optional `--ball-tile-size 400` mode runs through clippings with 20% of overlap and converts the coordinates back to the original frame without any new dependency. With the dedicated detector, you found the real ball with confidence 0.711 in the initial frame, but also four false candidates inside the field (including feet). Therefore, it is not the recommended standard, and multiple balls generate warning without automatically choosing one of them. The investigation follows in TA-54 and TA-56. The Ball Class IDs are solved by name in the model: the dedicated detector uses `ball=0`, while COCO uses `sports ball=32`.

<a name="requisitos"></a>

## Requirements

- Python **3.12 recommended**. The code accepts 3.10 – 3.14, but everyone should use 3.12 whenever possible to reduce differences between machines.
- Approximately 5 GB free during installation. PyTorch and its components are large.
- Git and a PowerShell, Bash or Zsh terminal.

Videos, template weights and generated files are deliberately ignored by Git. Do not try to version them.

<a name="vídeo-de-referência-do-mvp"></a>

## MVP reference video

The material originally defined in TA-51 is the stretch from **2:30 to 3:00** of [2026 World Cup: Argentina 3-0 Algeria — Full Match Tactical Cam](https://www.youtube.com/watch?v=t_nEnsBQ988). To respect the source conditions, capture it by screen recording for private and academic use in 1080p, without watermark or stopwatch. Do not use third-party websites or applications to download the video and keep the clip out of Git.

The 29 September 2026 clip uses approximately **2:59 to 3:29** from the source video. The start was advanced because the recording still displayed player controls and the immediately previous window accumulated a larger camera spin. This choice keeps the center circle or one of the large areas visible throughout the stretch.

Cut and normalize the recording to exact 30 seconds, adjusting the initial moment and cutting of the edges to your recording. `-frames:v 900` ensures the exact amount even when the original capture uses variable frame rate:

```bash
ffmpeg -ss <inicio> -i gravacao.mov \
  -vf "crop=<largura>:<altura>:<x>:<y>,scale=1920:1080:flags=lanczos,fps=30" \
  -frames:v 900 -an -c:v libx264 -crf 18 -pix_fmt yuv420p \
  -movflags +faststart trecho_mvp.mp4
```

Then perform the full inspection documented below and compare with expected: approximately 30 fps, 1920×1080 and 900 frames. Real differences should be recorded in TA-51, never artificially corrected in the code.

<a name="resultado-da-validação-da-ta-51"></a>

### TA-51 validation result

The validated file remains outside the Git. It contains 900 frames H.264, 1920×1080, 30 fps constant and 30.000 s of duration. Full decoding confirmed the 900 frames, and automatic scene change detection found no cuts or replays.

The estimated homography with ORB/RANSAC between the first frame and frames every 5 seconds measured the movement below. The `inliers` remained between 30% and 51% of the matches, so all five estimates are usable.

| Time | Center displacement | Scale |
| ---: | ---: | ---: |
| 5 s | (-94, -14) px | 1.046 |
| 10 s | (-217, -9) px | 1.108 |
| 15 s | (-235, +3) px | 1.122 |
| 20 s | (-256, -13) px | 1.068 |
| 25 s | (-354, +12) px | 1.100 |

The movement is gradual but relevant: do not reuse a single homography in the 900 frames. Calibrate a frame for the TA-58 and use the propagation/recalibration of the TA-109 before interpreting metric positions along the entire clip.

<a name="instalação-limpa"></a>

## Clean installation

Open the terminal in the `cv_pipeline` folder and confirm the Python version:

```bash
python --version
```

<a name="macos-e-linux"></a>

### macOS and Linux

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python scripts/check_environment.py
```

If the `python3.12` command does not exist, install Python 3.12 before continuing.

### Windows PowerShell

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python scripts/check_environment.py
```

If PowerShell blocks activation, run once in the current session:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
```

Whenever you open a new terminal, reactivate `.venv` before running the pipeline. The diagnosis must end with `Environment is ready.` and inform if PyTorch will use CPU, CUDA or Apple Metal.

### GPU NVIDIA

`requirements.txt` installs the default PyTorch distribution. If you need to use CUDA, install the variant specified for your system by the official PyTorch selector and then run the diagnosis again. Do not change the versions of the other packages individually without updating and testing this file for the entire team.

`requirements.in` records the five direct dependencies chosen by the project. `requirements.txt` is the complete and tested freezing, including transitive dependencies. To update any package, first change the `.in` file, recreate a clean `.venv`, rerun the freezing with `python -m pip freeze > requirements.txt` and run all tests. Do not update the partially frozen file.

Whoever is modifying the code must also install the quality tools:

```bash
python -m pip install -r requirements-dev.txt
ruff check src scripts tests
ruff format --check src scripts tests
```

<a name="inspecionar-um-vídeo"></a>

## Inspect a video

Place the video in any local folder and pass your path explicitly:

```bash
python src/main.py --video "/caminho/para/trecho_mvp.mp4"
```

No Windows:

```powershell
python src/main.py --video "C:\Videos\trecho_mvp.mp4"
```

Expected output:

```text
TaticAnalytics — video inspection
Video: /caminho/absoluto/trecho_mvp.mp4
FPS: 30.000
Resolution: 1920x1080
Reported frames: 900
Duration: 30.000 s
```

Some video containers report an incorrect frame count. To decode the entire file and compare the actual count, use:

```bash
python src/main.py --video "/caminho/para/trecho_mvp.mp4" --verify-frame-count
```

This check is slower, but should be done when receiving a new video. If counts diverge, the command prints a warning and the following steps should use the decoded countdown.

<a name="leitura-quadro-a-quadro-e-máscara-de-interface-ta-115"></a>

### Frame-to-frame reading and interface mask (TA-115)

`src/video_io.py` offers `iter_frames(caminho)`, which delivers `(índice, quadro_bgr)` with index from 1, equal to the `frame_id` of the contract. At the end of the reading, if the decoded count differs from that of the metadata, lifts `FrameCountMismatchError`, so that a truncated video does not move the timestamps. `FrameMask` describes the useful region (`roi`) and the ignored rectangles (watermark, match clock, and overlays), all in `[left, top, right, bottom)` pixels; use `is_usable(x, y)` in detection and `apply(quadro)` in camera tracking.

To stop reading before the last frame, use `with open_frames(caminho) as quadros:`. The capture is released when leaving the block, including in case of exception or if there is still a reference to the iterator. With `iter_frames` directly, call `quadros.close()` in a `finally` or use `contextlib.closing`. The count is checked only when the iterator is exhausted. Without ROI, also check if the point is below the width and height of the frame before calling `is_usable`.

<a name="classes-de-dados-e-configuração-ta-116"></a>

### Data classes and configuration (TA-116)

`src/models.py` defines the immutable classes exchanged between stages. `Detection` stores the `xyxy_px` bounding box in pixels, class, confidence, and source. `Track` stores the tracker ID, detection, and state. `FrameResult` stores the 1-based frame index, calibration, entities in meters, and discarded entities. `Track.to_observation(matriz, team_id, entity_type)` converts a track to the exporter’s `EntityObservation`. With COCO, `person` maps to `player` and can be refined to `referee`. With TA-54 alternative C, `player` and `goalkeeper` map to `player`, `referee` maps to `referee`, and `ball` maps to `ball`. The detection retains its original class. Players and referees use the foot point, and balls use the box center. Pass `pitch_config=config.pitch` when creating `FrameResult` to apply the configured RMSE and inlier limits. Missing or failed calibration produces `no_calibration` and exports an empty frame. The exporter preserves the frame index when the observation supplies it.

`src/config.py` validates configuration (`PipelineConfig`, `load_config`). `configs/pipeline.default.json` reproduces pipeline patterns end to end. A custom configuration file only needs to bring the keys that change. Duplicate or unknown keys, wrong types and non-finite values or out of the range generate `ConfigError`.

`detect_frame.py --config caminho.json` applies the weights, confidences and threshold of overlap. The standard of trust of the ball is `0.15`. The explicit arguments `--model`, `--ball-model`, `--conf` and `--ball-conf` take precedence. `exporter.py --config caminho.json` applies `pitch.margin_metres`, with precedence for `--clamp-tolerance-metres`. The standard of `pitch.margin_metres` is `1.0 m`. Without `--config`, CLI uses `2.0 m` by default as well as API. To apply a configuration margin via API, pass `clamp_tolerance_metres` to the exporter.

`track_video.py --config caminho.json` applies `tracking.max_lost_seconds` (default 2 seconds, converted with `ceil(segundos × FPS)` to `track_buffer` in YAML; the old option `tracking.max_lost_frames` continues to be accepted), `tracking.min_confirmed_frames` (consecutive confirmation and drawing on video), `detection.person_confidence` (`track_high_thresh` / `new_track_thresh` and admission of new tracks), `detection.ball_confidence` (minimum step and ball admission, limited by the single tracker `new_track_thresh`), `detection.agnostic_nms` and `weights.person`. `export.min_player_trail_frames` is used by the [ export rules](#export-rules-ta-122-ta-125).

`detection.agnostic_nms` (default `true`, TA-130) is valid for tracking on the complete pipeline, on `track_video.py` and on `team_classifier.py`: overlapping boxes are deleted even when the classes differ (e.g. player and referee over the same person), and is the most reliable one. The overlap threshold is the Ultralytics standard, not `detection.nms_iou`. Use `false` to return to class suppression.

The single frame detector uses COCO for development, with `yolo26n.pt` by default and an optional ball weight. Alternative C uses two external weights (football and ball) on the `src/compare_models.py` baseline, by `--football` and `--ball`. Use absolute paths or relative to the execution directory. References to weights are passed to the detector charger, including names recognized by Ultralytics. The JSON directory does not change path resolution.

<a name="tracking-de-vídeo-com-ids-estáveis-ta-55"></a>

## Video tracking with stable IDs (TA-55)

`src/track_video.py` tracks a full video using `open_frames` and `FrameMask` (`src/video_io.py`), `Detection`, `Track`, and `TrackState` (`src/models.py`), and `PipelineConfig` (`src/config.py`). The injected detector lets tests run without `torch`, weights, or network access. Classes are selected by name, supporting both COCO (`person`, `sports ball`) and football models (`ball`, `goalkeeper`, `player`, `referee`) without relying on fixed COCO indices. `goalkeeper`, `player`, and `referee` use `person_confidence` and the foot point. `ball` and `sports ball` use `ball_confidence` and the box center. If the model exposes no supported person class, the run fails before processing and lists its classes. The module resets the tracker state between calls with the same detector. Before loading the detector or opening files, it checks `--output` and `--summary-json` for invalid destinations and collisions with each other or any input (`--video`, `--config`, weights, and tracker YAML). On success, it atomically replaces the destination video and summary JSON with their temporary files. It applies `--ignore-rect` before inference, confirms tracks after `min_confirmed_frames` consecutive frames, and draws only confirmed tracks. `total_observations` and the per-frame track counts include tentative observations that were not drawn.

**Limitations outside the scope of TA-55:**
- **Duplicate boxes of different classes:** in football weights, if the detector emits two overlapping boxes for the same individual with distinct classes (e.g. `player` and `goalkeeper` or `referee`), the module does not deduplicate between classes.
- **Dedicated Ball Detector (`weights.ball`):** in TA-55 `track_video.py` used only the main model; the dedicated model entered the TA-56 (section below).
- Detection filtering outside the field entered the TA-108 (pre-tracker in `track_video.py` and `team_classifier.py`, and pre-selection in the ball candidates; section below). The renumbering of IDs (later done in the rules of the TA-122) and the export of the JSON of the contract v1 are outside this stage. The ball is never interpolated (TA-56).

The `lap==0.5.14` dependency required by the Ultralytics association module is declared in `requirements.in`, frozen in `requirements.txt` and verified by `scripts/check_environment.py`. With the active inference environment, from `cv_pipeline`:

```bash
python src/track_video.py \
  --video "$HOME/Downloads/teste_partida.mp4" \
  --model "$HOME/.taticanalytics/models/yolo26n.pt" \
  --tracker botsort.yaml \
  --output output/ta55-botsort-corrigido.mp4 \
  --summary-json output/ta55-botsort-corrigido-summary.json
```

Use `--tracker bytetrack.yaml` for ByteTrack and `--ignore-rect L,T,R,B` (repeatable) to mask static screen overlaps.

<a name="comparação-real-bytetrack-vs-bot-sort"></a>

### Clip comparison: ByteTrack vs. BoT-SORT

Executed in 07/12/2026 in the canonical clip `teste_partida.mp4` (1,248 frames, 1920×1080, 30 fps, mobile camera) with detector A (`yolo26n.pt`, CPU, `imgsz=1280`, `person_confidence=0.25`, `ball_confidence=0.15`, `max_lost_frames=30`, `min_confirmed_frames=3`). The column of the BoT-SORT reflects the complete re-execution after corrections; the isolated times of CPU were measured without load dispute (the re-execution with CPU shared took 1,473.3 s):

| Metric | ByteTrack (`bytetrack.yaml`) | BoT-SORT (`botsort.yaml`) |
| --- | ---: | ---: |
| Processed frames / `boxes.id None` | 1,248 / 0 | 1,248 / 0 |
| Total unique IDs (`person` / `sports ball`) | 413 (388 / 25) | 357 (331 / 26) |
| Confirmed IDs `>= 3` q. ( `person` / `sports ball`) | 335 (326 / 9) | 282 (272 / 10) |
| Short trails `< 15` frames ( `person` / `sports ball`) | 189 (168 / 21) | 136 (115 / 21) |
| Median/maximum track length (tables) | 19.0 / 834 | 24.0 / 873 |
| Tracks per frame (median/max.) and observations | 21.0 / 29 (24,638) | 21.0 / 29 (25,277) |
| `person` `>= 1000` IDs / largest ID of `person` | 218 / 2,508 | 170 (146 conf.) / 2,217 |
| Class Exchange IDs (`person` ↔ `sports ball`) | not measured in the first round | 3 |
| Quebras/trocas confirmed in 6 windows (136 q., 10.9%) | 14 | 8 |
| Time in CPU isolated (mean per frame) | 242.7 s (194.5 ms/q.) | 293.7 s (235.4 ms/q.) |

**ID switch review:** No annotated ground truth was available, so the review did not extrapolate to the full clip. Across 6 visually inspected windows covering crosses and camera pans (136 frames, 10.9% of the clip: `44–62`, `122–142`, `168–186`, `255–285`, `588–612`, and `907–927`), we confirmed **8** breaks or switches with BoT-SORT and **14** with ByteTrack. In `168–186`, ByteTrack broke tracks into `#247→#330→#363` and `#11→…→#365`, while BoT-SORT retained `#224` and `#11`. In `255–285`, many players lack detections or tracks, which the switch count does not capture.

<a name="por-que-os-ids-de-jogadores-ficam-tão-altos"></a>

### Why player IDs get so high

**What was measured:** There were about 21 tracks per frame (median 21.0, maximum 29). In 41.6 s, BoT-SORT produced **331 unique `person` IDs** (272 confirmed, 115 shorter than 15 frames, median 27 frames per person). The highest ID was **2217**. Of the person IDs, **170 were at least 1000**, including 146 confirmed IDs. With 14 ball IDs also at least 1000, the total was 184. ByteTrack produced 388 person IDs, **218 at least 1000** (237 including 19 ball IDs), with a maximum of 2508. The `ultralytics==8.4.163` source shows that each unmatched detection with `conf >= new_track_thresh` (0.25) increments the global `BaseTrack._count`, including tentative tracks discarded in the next frame. About 84% of roughly 2,217 internal IDs never appear in the output. The original v1 contract reserved IDs of 1000 and above for referees, so raw tracker IDs collided with that range. **TA-122** introduced dense renumbering, and **TA-125** extended it (`src/export_rules.py` and `src/exporter.py`). The exporter assigns player IDs from `1..999_999` and referee IDs starting at `1_000_000`.

**Likely causes to isolate with detector C and pitch filtering:** (1) Camera motion and heavy *motion blur*, measured in frames `240–360`, where coverage falls to about 7–10 tracks per frame. (2) Misses and instability from detector A (`yolo26n.pt` COCO), especially for players in green shirts or far from the camera. (3) People outside the pitch, including spectators, bench personnel, and stewards, entered tracking until TA-108. (4) The shared thresholds (`new_track_thresh=0.25` and `track_buffer=30`) create bursts of noisy tracks and terminate IDs during occlusions longer than 1 s.

<a name="por-que-a-bola-não-é-rastreada-de-forma-utilizável"></a>

### Why ball tracking was unusable

**Ball tracking was unusable in this delivery.** TA-54 confirmed **0/10** frames with a correct ball detection using detector A (`yolo26n.pt` COCO). BoT-SORT produced only 26 `sports ball` IDs (10 confirmed, 21 shorter than 15 frames, median 1.5 frames) and 346 observations in 1,248 frames (**at most 27.7%**, including false positives). The review sampled 104 frames, 1 every 12 frames, and found 151 raw ball boxes: 59 below 0.15, 61 in `[0.15, 0.25)`, and only 31 at 0.25 or above across 30 frames. The long tracks reviewed were false positives. `B#54` (143 of BoT-SORT’s 346 observations) and `B#912` (21 frames) track a yellow object on the advertising boards. `B#1124` (213 of ByteTrack’s 499 observations) tracks a steward’s vest. The shared Ultralytics tracker uses a single `new_track_thresh` (0.25, aligned with `person_confidence`), so ball boxes in `[0.15, 0.25)` cannot start tracks without also admitting noisy person detections. Association does not separate classes, and 3 IDs mixed `person` and `sports ball` in the clip. Useful ball tracking requires the dedicated detector and logic in **TA-56**.

<a name="tracker-escolhido-provisório"></a>

### Tracker chosen (provisional)

**Provisional choice: BoT-SORT (`botsort.yaml`, default).** Global motion compensation (`gmc_method: sparseOptFlow`, keeping `with_reid: False`) reduced person IDs by 14.7% (`331` vs. `388`), short tracks by 28.0% (`136` vs. `189`), and breaks across 6 crossing or panning windows (`8` vs. `14`), at an additional 40.9 ms/frame on CPU. ByteTrack’s `499` ball observations include `213` false-positive frames on a vest (`B#1124`). This comparison used detector A without annotated ground truth. Rerun the comparison with the detector selected in TA-54.

<a name="fragmentação-de-identidades-ta-130"></a>

### Identity fragmentation (TA-130)

In the initial diagnosis, of the 54 IDs that emerged after the beginning and arrived at the JSON, 19 came from losses from 2 to 30 frames, 9 from the edge of the pitch and 8 from ID exchanges with or without relevant gap. Boxes of different classes on the same person responded by 48 of the 121 new internal IDs and 3 of the 54 in the JSON.

When comparing settings, `agnostic_nms=True` was the only change adopted. People's IDs dropped from 76 to 70 in JSON and from 142 to 92 in the tracker. The adopted base still assigned the wrong team in the 1000 framework.

| Alternative kept out of pipeline | Result in clip and motive |
| --- | --- |
| `conf015` | 70 IDs in JSON and none of the 27 short reconnected losses. |
| `match09` | 49 IDs in JSON and 18 reconnected losses, with person exchanges and 681 positions with different team from the base. |
| `img1920` | 61 IDs in JSON, with the main referee exported as player. |
| GTA with division, junction or both, including uniform | The division raised the internal IDs from 92 to 136. The merge variants merged different people. |
| Uniform correction | 69 IDs in JSON. Fixed the shocks of 493 and 1000 frames, but left exchanges in 145 and 693 tables. The color threshold was adjusted in the clip itself. |
| `match09` + uniform correction | It preserved 46 of 54 noted pairs, such as `match09`, and created a junction between two green players. |
| C-BIoU, with and without camera and uniform | The camera variant preserved 45 of 54 pairs, before 41 of the base, but there were new person exchanges. With uniform, there were junctions between colleagues. |
| Association in meters during or after tracking, with and without uniform | During the screening, he reconnected 19 of 27 losses, with person exchanges. After the base, there were at least three false junctions. Uniform correction left errors in both cases. |

The evaluation covers a single clip of 41.6 s. The feedback was noted by one person.

<a name="métricas-de-identidade-comparáveis-ta-151"></a>

#### Comparable identity metrics (TA-151)

`src/identity_metrics.py` uses an identity fixture and `tracking.json` to calculate HOTA (DetA and AssA at 19 thresholds), IDF1 (IDP and IDR), IDSW, fragmentation, ID transfers (`id_transfers`), and false merges (`false_merge_ids`), matching by distance in meters. It uses NumPy alone and was checked against TrackEval. Clips and strata are evaluated separately (`--bootstrap` gives descriptive intervals per stratum). `src/annotator_agreement.py` measures agreement between two annotators. See `docs/guides/identity-evaluation.md` for the fixture format, annotation protocol, and uncertainty. Annotated ground truth is still pending. The module leaves the tracker unchanged.

```
python src/identity_metrics.py --gt gabarito.json --tracking tracking.json --output metricas.json --bootstrap 1000
```

<a name="detecção-da-bola-e-sua-intermitência-ta-56"></a>

## Ball detection and intermittency (TA-56)

**Decision:** the ball comes from a dedicated model (`football-ball-detection-v2.pt`, the same as TA-54's alternative C), **run on 640 px tiles with a minimum overlap** (`detection.ball_tile_overlap = 64`; in 1920×1080 generates 4×2 = 8 tiles with `[0, 427, 853, 1280]` × `[0, 440]` origins, ≥ 200 px overlap on both axes) and deduplication between tiles (preferring whole boxes on boxes cut off at the inside edge of the tile). Uses own threshold (`detection.dedicated_ball_confidence = 0.4`) and discards too wide boxes (`detection.ball_max_box_ratio = 0.009` width, 17.3 px in 1920).

`detect_ball_candidates` exposes all deduplicated candidates above the threshold. `select_ball` picks the ball and assigns fixed ID `0` after validation by `FrameMask` and any external filter (`ball_candidate_filter(frame_index, candidate) -> bool` in `track_video`, or `candidate_filter` in `detect_ball`/`select_ball`). TA-108 uses this hook to remove off-pitch candidates before selection so a higher-confidence false positive or spare ball cannot displace the ball in play. Ball detections bypass the tracker. Frames without an accepted ball omit the entity without interpolating or repeating a position. Without `weights.ball`/`--ball-model`, the main model supplies the ball with the same ID `0`, validation before selection (including `ball_candidate_filter`), one box per frame, and immediate confirmation.

```bash
python src/track_video.py --video teste_partida.mp4 \
  --model /caminho/modelos/football-player-detection-v9.pt \
  --ball-model /caminho/modelos/football-ball-detection-v2.pt
```

Configuration (section `detection`, new values): `dedicated_ball_confidence` (0.4), `ball_imgsz` (640), `ball_tile_size` (640; 0 uses the entire frame), `ball_tile_overlap` (64) and `ball_max_box_ratio` (0.009). `ball_confidence` (0.15) continues to be valid only for the ball of the main model. The summary brings `ball_detection_rate` and `ball_frames`.

**Integration with the JSON final (`entities`):** `track_video.py` generates the annotated video and the aggregate summary (`TrackingSummary`), where the ball appears with `track_id = 0`; the dedicated ball track link to the JSON final contract (`entities` in `exporter.py` in conjunction with TA-108 calibration and field filter) is integrated into [End-to-end pipeline (TA-63)](#end-to-end-pipeline-ta-63).

Weights (outside Git, already used in TA-54): `football-ball-detection-v2.pt`, Google Drive ID `1isw4wx-MK9h9LMr36VvIWlJD6ppUvw7V` (`roboflow/sports/examples/soccer/setup.sh`), 136,786,099 bytes, SHA-256 `678fbad05134f19c5094cb8d273812ec9c6691228180d46832551ecf99ed2912`, **AGPL-3.0 license** in the checkpoint metadata (academic use/internal ok; pipeline distribution or network service requires compliance with AGPL-3.0 — details and reservations in [`docs/inputs.md`](docs/inputs.md)).

<a name="medições-cpu-teste_partidamp4-1248-quadros-19201080"></a>

### Measurements (CPU, `teste_partida.mp4`, 1,248 frames, 1920×1080)

**Emission rate (detection) and correctness are distinct metrics and reported separately.** Rate = tables with ball emitted in the tracking / evaluated frames (does not distinguish real ball from false positive).

<a name="1-taxa-de-detecção-no-clipe-inteiro-comparação-na-mesma-base-de-quadros"></a>

#### 1. Detection rate over the clip using the same frame sample

As CPU inference with 8 tiles takes ~ 10 – 11 s/frame (or ~ 19.8 s/frame per process running 2 processes in parallel, ~ 9.9 s/frame effective), we measured both detectors on the **same uniform sample of 1 frame in every 4 across the full clip** (`1, 5, 9, ..., 1245` frames, `n = 312` out of `1,248` frames = 25.0% of the clip). The baseline was also executed on the full clip (`298/1248 = 23.9%`, confirming the previous rate).

| Stage | Settings | Same uniform sample (`n = 312`, spanning the full clip) | 95% CI (Wilson) | Full clip (`n = 1,248`) |
|---|---|---|---|---|
| Before | TA-55 standard: `yolo26n.pt`, imgsz 1280, conf 0.15, BoT-SORT | 78/312 = **25.0%** | 20.5%–30.1% | 298/1248 = **23.9%** |
| After | dedicated model, 640 tiles, 64 overlap px, 0.4 conf, box ≤ 17.3 px | 259/312 = **83.0%** | **78.5%–86.8%** | estimated: 79.4% – 86.6% (95% CI with finite population correction) |

On the same basis of 312 frames, the emission gain is **+58.0 p.p.** (+181 frames). By clip snippet in uniform sample:

- Frames 1–812: before `56/203` (27.6%) → after `177/203` (**87.2%**)
- Frames 813–1248: before `22/109` (20.2%) → after `82/109` (**75.2%**)
- Quartiles (78 frames each): Q1 `91.0%`, Q2 `85.9%`, Q3 `75.6%`, Q4 `79.5%` (before `50.0%`, `20.5%`, `3.8%`, `25.6%`)

In `94/312` frames (30.1%) the detector returned more than one distinct candidate (maximum 5), with minimal distance between centers of 11.6 px throughout the set — no tile duplicates. In the uniform sample (step 4), the ball was absent in 17.0% (53/312), with greater sequence missing from 5 samples (~ 0.6 – 0.7 s). No position is invented: the Java side already treats the absence as "no one with possession".

<a name="2-acerto-em-amostras-conferidas-à-mão-separado-da-taxa-de-emissão"></a>

#### 2. Accuracy on manually reviewed samples

**Independent sample stratified in the entire clip (32 frames, 765676 seed, 1 per temporal stratum in `1–1248`).** Visual labels of the independent review (15 px tolerance to the center of the ball of the match), reassessed with the current version (`ball_tile_overlap = 64`):

| Settings | Emission in the sample (`/32`) | Hit with visible ball (`/27`) | False negatives visible | Observed false positives |
|---|---|---|---|---|
| Before (`yolo26n`, 1280, conf 0.15, BoT-SORT) | 8/32 (25.0%) | — | — | — |
| Dedicated without overlap (`ball_tile_overlap = 0`) | 24/32 (75.0%) | 24/27 (88.9%) | 3 (frames 77, 997, 1052) | 0/24 (0.0%) |
| **Dedicated with overlap (`ball_tile_overlap = 64`)** | **26/32 (81.2%)** | **26/27 (96.3%)** | **1 (frame 997)** | **0/26 (0.0%)** |

The two tables lost in vertical amendment `X=640` (**77** and **1052**) have been correctly detected (`0.849` `[632.5; 791.1; 643.4; 801.7]` and `0.748` `[639.1; 461.6; 647.7; 470.1]`, both with 1 single candidate). Five frames followed visually inconclusive (93, 483, 726, 848, 941). Counting the three frames of the final paused scene (1173, 1197, 1219) only once: emission `24/30` (80.0%) and hit visible `24/25` (96.0%), with false positive `0/24`.

**Visual inspection of 24 detections drawn from the uniform 312-frame sample (seed 56).** Enlarged crops showed 21 real balls, including 5 images from the final paused scene, 1 candidate outside the touchline next to an advertising board (frame 745, confidence `0.79`, addressed by the TA-108 pitch filter), and 2 false positives on the pitch (frame 681, a player down, confidence `0.50`, and frame 917, the penalty mark, confidence `0.75`). About 8%–13% of detections did not represent the ball in play, consistent with the observed range before tile overlap (4–6/40 = 10%–15%).

**Previous parameter selection study (50 spaced frames: 1, 26,..., 1226, without overlap).** originally used to choose 640 tiles, 0.4 threshold and size filter (42 frames with visible ball and 8 uncertain; evaluation of a single evaluator about detector candidates, correct = the 15 px of the ball; adjusted to this sample):

| Settings (conf) | correct /42 | incorrect boxes | s/frame (median) |
|---|---|---|---|
| `yolo26n` 1280 (0.15) | 8 | 18 | 0.3 |
| football detector, ball class, 1280 (0.15) | 19 | 1 | 4.7 |
| dedicated ball detector, full frame 1280 (0.15) | 32 | 4 | 4.3 |
| dedicated ball detector, full frame 1920 (0.15) | 36 | 6 | 9.1 |
| dedicated ball detector, tiles 640 (0.15) | 39 | 2 | 13.5 |
| **dedicated ball detector, tiles 640, box ≤ 17 px (0.4)** | **39** | **1** | 13.5 |

**Acceptable rate:** the emission target (≥ 60%) was reached throughout the clip on the same basis compared to the baseline (`83.0%`, IC 95% `78.5%–86.8%`, against `25.0%` of the baseline in the same sample of 312 frames and `23.9%` in the complete census). There are still ~ 8% – 13% emissions in kicks, penalty mark or balls out of the field; possession metrics should not be announced without the TA-108 field filter and the tip-to-end integration of TA-63.

<a name="limitações"></a>

### Limitations

- Cost: ~ 10 – 11 s/frame in CPU in single process with 8 overlapping tiles (against ~ 0.2 – 0.3 s of `yolo26n`); the entire clip takes hours without GPU. The extra cost is only of the ball model; the player’s is separated.
- The dedicated ball detector connection to the TA-108 field filter is already connected to CLI and API of `track_video.py` via `--calibration` (`ball_candidate_filter` hook, running before choice); the integration of the trail dedicated to the JSON final contract (`entities` in `exporter.py`) is in [End-to-end pipeline (TA-63)](#end-to-end-pipeline-ta-63).
- Without `--calibration` (TA-108) or external `ball_candidate_filter`, `track_video` chooses the highest score that passes on `FrameMask`, and can select a reserve ball outside the lines; with `--calibration`, the field filter acts before choosing over all candidates and omits the ball in uncalibrated frames. White kicks, penalty marks and fallen players with box ≤ 17 px continue to generate false positives within the field.
- Ball after player or too blurry is not detected; it is exactly the omitted case.
- Maximum box size depends on the distance of the camera; for another setting setting `ball_max_box_ratio`.
- Rate was not measured with the v9 player model together in the entire clip; `track_video` runs the two models in sequence per frame.

<a name="calibração-do-campo-ta-58"></a>

## Pitch calibration (TA-58)

Calibration converts image pixels to the 105 × 68 coordinate system meters consumed by the Java core. Origin is the upper left corner of the field seen by the main camera; x grows to the right and y down.

Choose from six to eight references visible and well distributed across the field (quality A whenever possible) and run:

```bash
python src/calibrate_click.py frame.jpg \
  --output output/calibration-keyframe-001.json \
  --frame-index 1
```

Without `--points`, the tool lists all available references. Enter the chosen names and click on each position in the order requested. Press `U` to undo, `Esc` to cancel or `Enter` after capturing all points.

The generated JSON records the source frame, clicks on pixels, official positions in meters, transformation matrix, RANSAC inliers, and point error. An overlap image is also created next to the JSON. Always inspect: lateral lines, halfway line, areas, center circle, and the red marker `(0,0)` must match the field photographed. This conference detects a mirror calibration that distance-based testing does not detect.

Redo any point whose error is much larger than the others. The standard limit of RANSAC is 1.25 meter (`DEFAULT_RANSAC_THRESHOLD_METRES`). Four points are the minimum mathematical, but the normal flow requires six to eight; `--allow-four` is reserved for frames without additional reliable references.

In the detections, transform the bottom center of the box (the player's feet), never the center of the box:

```python
from calibration import bbox_foot_to_metre, load_calibration

calibration = load_calibration("output/calibration-keyframe-001.json")
x_m, y_m = bbox_foot_to_metre(calibration.matrix, x1, y1, x2, y2)
```

<a name="extração-de-keyframes-e-calibração-em-lote-ta-121"></a>

<a name="extração-de-quadros-chave-e-calibração-em-lote-ta-121"></a>

### Keyframe extraction and batch calibration (TA-121)

To calibrate a clip with moving camera without installing PyTorch, use a minimum virtual environment **outside the** repository, only with NumPy and the full `opencv-python` (with window support — **not** use `opencv-python-headless`, which does not open interactive windows).

<a name="1-criar-o-ambiente-mínimo-no-windows-powershell"></a>

#### 1. Create minimal environment in Windows PowerShell

```powershell
$venv = "$env:USERPROFILE\.taticanalytics-venv-calib"
py -3.12 -m venv $venv
& "$venv\Scripts\python.exe" -m pip install --upgrade pip
& "$venv\Scripts\python.exe" -m pip install numpy==2.4.6 opencv-python==4.14.0.94
```

<a name="2-extrair-os-keyframes-fora-do-git"></a>

<a name="2-extrair-os-quadros-chave-fora-do-git"></a>

#### 2. Extract keyframes (outside Git)

Open PowerShell in the `cv_pipeline` folder of the main repository (after the merge and update of `main`) and extract the frames from the clip. By default, the command chooses about **12 spaced frames** from start to finish and saves everything in `C:\Users\<usuario>\.taticanalytics\calibration\<nome-do-clipe>\` (`frames/`, `mapa_pontos_campo.png` and `manifest.json`), always out of Git:

```powershell
cd C:\Users\josee\Documents\MyProjects\TaticAnalytics\cv_pipeline
$python = "$env:USERPROFILE\.taticanalytics-venv-calib\Scripts\python.exe"
$clip = "$env:USERPROFILE\Downloads\teste_partida.mp4"
& $python src/keyframes.py extract --video $clip
```

Useful selection options (use only once at a time):

- `--count 12`: number of tables spaced (default).
- `--interval 100`: extract 1 table for each 100 table (from table 1).
- `--frames 1,120,450,1248`: 1 -based indices chosen manually.
- `--output "C:\caminho\personalizado"`: changes the default output folder.
- `--force`: recreates an existing **manifest after explicit confirmation (`sim`) and auto backup** of the manifest and previous calibrations in `backups/` (by default the command refuses to overwrite).

<a name="3-calibrar-os-quadros-pendentes-por-cliques"></a>

#### 3. Calibrate pending frames by clicks

From the `cv_pipeline` folder of the main repository (never depend on a temporary worktree), start or resume the session by pointing to the clip folder or to `manifest.json`:

```powershell
cd C:\Users\josee\Documents\MyProjects\TaticAnalytics\cv_pipeline
$python = "$env:USERPROFILE\.taticanalytics-venv-calib\Scripts\python.exe"
$pasta = "$env:USERPROFILE\.taticanalytics\calibration\teste_partida"
& $python src/keyframes.py calibrate $pasta
```

How the session works in each frame:

1. **Choose points with the current frame and map open. ** Two DPI-aware windows open side by side: the **current frame**, with zoom via the mouse wheel or `+`/`-`, right-button dragging, and `0` to reset to 100%, and the **numbered map of 39 points**. They stay open while you enter **6 to 8 numbers** or canonical names in the terminal, separated by commas or spaces. Recommended points are **`1, 5, 8, 9, 13, 14, 21, 22`**. If `1` and `14` are outside the picture, as in frame 228, use **`5, 6, 8, 9, 13, 21, 22`**.
   - `Enter` (blank) **re-use the selection of the previous frame** — check in the open frame if all these points still appear before pressing `Enter` (for example, in the final frames where the `6` is under the recorder icon, do not reuse a selection with `6`).
   - `l` shows the ASCII drawing and the full numbered list in Portuguese; `m` reopens the map; `v` reopens the frame; `p` skips the frame; `s` saves everything.
   - Points too aligned or concentrated in the field are already refused before even clicking.
2. **Click on the frame with** zoom: click on the order indicated at the top of the window (coordinates are converted to the original pixels at 1080p even with zoom or resize).
   - **Zoom and frame**: mouse wheel or `+` / `-` zoom in on the cursor position; right (or middle) drag to move the enlarged area; `0` returns to 100%.
   - **Shortcuts**: `U` undoes the last click; `R` clears the clicks of the current frame; `C` returns to exchange the chosen points (if you do not see the point in the frame, press `C`); `P` asks for confirmation to skip the frame; `Esc` asks for confirmation if there are already clicks on the current frame and leaves without losing already saved frames; `Enter` calculates the homography when all points are marked.
3. **Conference of overlap, orientation and error**: the terminal prints the error of each point in meters (RMSE, maximum and inliers) and the revision window (also zoomed) displays the yellow lines projected on the field, the red marker `(0,0)` and the labels (`#número nome`) of each click (discrepant points appear highlighted in reddish orange).
   - The tool **automatically rejects calibration** if RMSE exceeds `1.0 m`, there are fewer than 4 inliers, **any point is an outlier**, **the orientation is mirrored or inverted**, or **points are nearly collinear or clustered** on the pitch or in the image. Outliers include points marked `OUTLIER` by RANSAC (default `--ransac-threshold 1.25`, adjusted to 1.25 m because error in meters is greater far from the camera), points with an individual error above `1.25 m` (`--max-point-error`), or, with 7–8 points, leave-one-out errors above `3.0 m` (`--max-loo-error`). The orientation check covers top-to-bottom, left-to-right, or 180° inconsistencies with the top-left `(0,0)` origin. The tool reports the point number, name, and measured error. Press `R` to redo the clicks, `P` to skip the frame, `J` to mark it as rejected, or `Esc` to exit.
   - If approved in the automatic criteria, visually check the yellow lines, click labels and the `(0,0)` marker and press `Enter` to confirm and save (`feito`), `R` to redo or `J` to reject.

The manifest and calibration JSONs are saved atomicly after each frame (`Ctrl+C` or `Esc` preserve all saved work). By using `--frames` in frames already marked as `feito`, the tool asks for confirmation (`sim`), creates auto backup in `backups/` before overwriting or rejecting and preserving the previous calibration if you press `P`. To check the progress or review specific frames:

```powershell
cd C:\Users\josee\Documents\MyProjects\TaticAnalytics\cv_pipeline
$python = "$env:USERPROFILE\.taticanalytics-venv-calib\Scripts\python.exe"
$pasta = "$env:USERPROFILE\.taticanalytics\calibration\teste_partida"
& $python src/keyframes.py status $pasta
& $python src/keyframes.py calibrate $pasta --include-skipped --include-rejected
& $python src/keyframes.py calibrate $pasta --frames 1,114
```

<a name="4-dicas-para-escolher-bons-pontos"></a>

#### 4. Tips for choosing good points

- **Prefire 8 points spread across different lines**: the recommended set for the main clip is **`1, 5, 8, 9, 13, 14, 21, 22`** (3 distinct lines, greater redundancy against wrong clicks and *leave-one-out* active). When `1` and `14` leave the frame (e.g.: frame 228), use **`5, 6, 8, 9, 13, 21, 22`**. Avoid 6 points sets with 4 on the same line and only 2 off it (e.g. `5, 6, 13, 14, 21, 22`), because a wrong click on 2 isolated points can distort the field without generating high residue.
- **Prefer quality-A points** (yellow in `mapa_pontos_campo.png`): pitch corners, corners of the penalty area and goal area, intersections of the halfway line with the touchlines (`5`, `6`) and center circle (`8`, `9`), and intersections of the penalty arc with the penalty area (`21`, `22`, `35`, `36`). Avoid quality-C points (`10`, `11`) when alternatives are available.
- **Avoid `--allow-four`**: with only 4 points the RMSE is mathematically always `0` and does not detect wrong clicks. Always use **6 to 8 points** (or skip the frame with `P`).
- **Distribute the points in X and Y**: combine points close to the upper and lower sides, spread from left to right of the image. Never choose points almost straight (e.g., all over the line of halfway line) or grouped only in the small area.
- **Use zoom to click on the exact intersection center on the** pitch: for beams (`24`, `25`, `38`, `39`), click on the base of the post on the goal line, not on the dash.
- **Jump bad frames**: If the frame is too blurry by fast motion or without 6 sharp references, press `P` to mark as `pulado` (retomable later with `--include-skipped`).
- **Always validate the** look: check the alignment of the yellow lines, the `#número nome` labels on each clicked point and the position of the `(0,0)` marker before pressing `Enter`.

<a name="calibração-com-a-câmera-em-movimento-ta-109"></a>

## Calibration with a moving camera (TA-109)

`src/camera_motion.py` leads the calibration of the keyframes (TA-121) to all frames. For each frame, home the fixed scenario (ORB + RANSAC) with the previous and next keyframes, composes `M_ref · inv(H_rc)` and mixes the two estimates linearly in time. The lens distortion (a radial term `k1`) is estimated by the correspondences between keyframes, without using clicks, and can be fixed to `camera_motion.lens_k1`. Players (blobs on the pitch), LED panels of the keyframes and the recorder interface stay out of match.

```powershell
python src/camera_motion.py --video <clipe.mp4> `
  --calibration "$env:USERPROFILE\.taticanalytics\calibration\teste_partida" `
  --roi 100,58,1820,1022 --ignore 1510,955,1800,1035 --ignore 1795,860,1824,940
```

`--roi` and `--ignore` above are valid for the recording `teste_partida.mp4`. The output goes to `~/.taticanalytics/camera_motion/<clipe>/` (outside Git): `verification.mp4` (field lines and marker `(0,0)`) and `camera_calibration.json` (matrix, matches and reason for frame, summary and drift). The matrices are valid for **pixels without distortion**: read with `load_camera_calibration(json, video)`, which refuses another video (SHA-256) when it is informed, and uses `entities_to_metre()`, which returns empty list in the frames without calibration. Frame indexes begin with 1; an index outside the clip generates error.

A frame runs out of calibration when:

- no keyframe has sufficient correspondence;
- the two disagree, in the points of the field visible in the table, in more than 2 m in the median or 4 m in the worst point (in general a corner), or do not overlap in the field;
- only one keyframe fits and it is over 150 frames or has less 100 inliers.

When one side fails in the middle of a mixed snippet, the correction of the mixing of neighboring frames is gradually undone, in 25 frames, without jumping. The limits are in `camera_motion` in the configuration. A single font does not have a second opinion: a keyframe clicked wrong, but with good matches, passes within these limits.

<a name="medição-da-sessão-ta-109-em-teste_partidamp4"></a>

### Measurement of the TA-109 session in `teste_partida.mp4`

Used command (canonic TA-118 clip, with 12 keyframes calibrated in `~/.taticanalytics/calibration/teste_partida` and the recorder masks; add `--no-video` if you want to generate only the JSON report):

```powershell
python src/camera_motion.py --video "$env:USERPROFILE\Downloads\teste_partida.mp4" `
  --calibration "$env:USERPROFILE\.taticanalytics\calibration\teste_partida" `
  --roi 100,58,1820,1022 --ignore 1510,955,1800,1035 --ignore 1795,860,1824,940
```

The complete and accepted session procedure is in [TA-109: session and accept](docs/research/camera-motion-ta109.md). In this execution, the automatic lens estimated `k1 = −0.03` (`spatial_cross_validation`: 15 pairs, 52/60 enhanced partitions, 0.834 pixel2 / 21.8% gain).

Derives in hand-calibrated frames and removed from the set (meta: median ≤ 1 m, maximum ≤ 2 m), clicked points and all visible reference points. The removed frame does not enter the `k1` estimate or uses the calibration itself in the detection:

| Discarded frames | Clicks: median / mean / max. | Visible: median / mean / max. |
|---|---|---|
| One at a time | 0.185 / 0.197 / 0.544 m (91 pts) | 0.104 / 0.138 / 0.817 m (228 pts) |
| Alternate (pair positions) | 0.185 / 0.192 / 0.539 m (46 pts) | 0.106 / 0.137 / 1.047 m (116 pts) |
| Alternate (unique positions) | 0.219 / 0.218 / 0.703 m (45 pts) | 0.145 / 0.170 / 0.885 m (114 pts) |

Of 1,248 frames, **1,240** were calibrated and temporal verification discarded **8** (`[26, 27, 124, 125, 139, 140, 1079, 1106]`), including no keyframes. Before rejection, apparent pitch displacement between consecutive frames had a median of `0.026 m`, p99 of `0.139 m`, and maximum of `0.288 m` (frames 1106–1107). After rejection, every remaining transition is within `max_continuity_metres` (0.20 m). Validation with independent clicks (`--validation`) was still pending in this session. TA-59 records a later evaluation with independent human clicks and identifies the calibration file it used.

<a name="limitações-1"></a>

### Limitations

- All clicks are from the middle line to the left. The right side is extrapolation, without reproducible drift measurement; inspect it in `verification.mp4`.
- The first and the last keyframe are measured by extrapolation from one side.
- The lower side is the line with the highest clearance (about 0.4 m).
- The timing of the estimator noise with the camera stopped (such as the peak in the 1106 frame, with 0.288 m jump to 1107) would create false speeds for stopped players. The time check discards only the bad snippet when two clean sections corroborated in the bridge within `max_continuity_metres` (0.20 m by default), as in the isolated peaks of the 1079 and 1106 frames, and discards conservatively (both the non-manual tips and unconfirmed short islands) in real steps, symmetric draws or bursts of repeated jumps (such as 26 – 27, 124 – 125 and 139 – 140), without filling the gap and without ever canceling a calibrated keyframe by hand. The smoothing of trajectories remains in TA-64.
- Automatic lens with only two keyframes (a single qualified pair) is less robust than with three or more keyframes: all four space partitions come from the same pair of images. Although it requires improvement in 4/4 partitions and issues warning on `stderr`, individual `teste_partida.mp4` pairs vary between `k1 = −0.04` and `−0.05` (`[341, 454]`, `[568, 681]`, `[795, 908]`) against `−0.03` with 12 keyframes, while pairs with little movement or low overlap are inconclusive (`k1 = 0`). Prefer at least three keyframes with camera motion or cool `camera_motion.lens_k1`.
- Partial obstruction can pass: in a forced test with the 450 black top lines (Table 625), the frame was accepted with median deviation of 0.42 m and maximum 1.86 m in relation to the intact frame.
- The end-to-end command (`src/pipeline.py`, TA-63) consumes this module to generate `tracking.json`; the isolated `exporter.py` continues to receive coordinates already converted into meters.

<a name="verificações-e-validação-independente"></a>

### Checks and independent validation

Automatic lens estimation compares the error redesigned in original pixels in separate matches from those used to adjust each homography. A 4×4 grid defines four deterministic spatial partitions; in each round, three partitions adjust the homography and the remainder evaluates the candidate. The split is made before the search and is equal for all `k1` values.

Requires at least one full pair (four spatial partitions, allowing to estimate also with two keyframes), with a median displacement of 1% Diagonal at least 30 adjustment matches and 10 evaluation on each partition. A pair without the four valid partitions is discarded. Aggregated error is weighted by the amount of evaluated points. The best candidate needs to improve this average quadratic error limited in at least **0.05 pixel2 and 5%** in relation to `k1=0`, with improvement in at least **75% partitions** (or **100% — 4/4 partitions — when there is only one qualified pair**, in which case the module also issues less robust warning in the `stderr`). A minimum at the end of search (`−0.12` or `+0.12`) is inconclusive. They are also minimal inconclusive with practically tied candidates: `max(0.01 pixel², 1% of the lowest error)` covering a range of `k1` greater than 0.04.

When these criteria are not met, the module uses **`k1=0` as a** hypothesis, issues a warning and records motive, candidate, errors, absolute/relative gains and amount of partitions that have improved in `lens_estimation`, separated from the `lens` object used to reload the matrices. This does not prove that there is no distortion: the acceptance continues depending on independent clicks. An explicit `camera_motion.lens_k1` is respected, without automatic estimation. `score_method=spatial_cross_validation` identifies the new metrics; explicit values do not receive this method. This evaluation of correspondence does not use validation clicks and does not measure accuracy in meters.

Before any writing, the actual destinations `verification.mp4` and `camera_calibration.json` are compared with the input video, with the files from the calibration and validation folders, with `--config` and each other. Collisions by equivalent path, symbolic link or hard link are rejected. `--no-video` checks only the report, as the conference video will not be written. The function that opens the recorder also protects the files in direct calls.

Correspondences need to be unique in the destination and have at least 25% of inliers, with geometric coverage in the two frames. After mixing and fading, continuity is measured by compensating the motion of the camera. The rescue of neighbors occurs only in isolated peaks flanked by corroborated clean patches (or anchored in manual keyframes) that agree on the bridge within `max_continuity_metres`; in real steps, symmetric ties or bursts of repeated jumps, both non-manual tips and unconfirmed short islands are without matrix. Keyframes calibrated by hand are never cancelled. The tests use the original estimates, without spreading rejections by video. A single propagated source needs at least a measurable time comparison. The correction of the mixture does not cross gaps without calibration. Incorrect calibration plates with 10 frames or more, or at the beginning or end of the clip, can still maintain frames with incorrect matrices after temporal verification.

The `--validation <pasta-TA-121>` parameter validates the manifest, the video hash, the absence of overlap with the keyframes and the integrity of the files at the beginning (before video processing) and measures the clicks of separate frames against the final matrices. These frames do not enter the lens estimate or references. A validation framework cannot also be a reference; the two manifests need to belong to the same video. All clicks are evaluated, including those rejected by adjusting the validation image itself. Pending clicks or invalid frames prevent `meets_error_targets=true`.

`camera_calibration.json` maintains the previous interface and adds configuration, masks, metadata, independent validation and invalid intervals for revision. Continuity errors include rejected transitions and zero values; `null` means no measurement. `drift.*.visible` metrics are comparisons against a matrix adjusted to the clicks of the removed frame, without constituting new independent markings. Compliance with numerical targets still needs to be complemented by visual video inspection.

<a name="filtragem-de-detecções-fora-do-campo-ta-108"></a>

## Off-field detection filter (TA-108)

`src/pitch_filter.py` discards detections outside the field lines using frame calibration generated by TA-109 (`camera_motion.load_camera_calibration`, whose matrices are valid for **pixels without distortion** after `lens.undistort`) and the configurable margin `pitch.margin_metres` (`src/config.py` and `configs/pipeline.default.json`).

**Filter rules:**

- **Anchor, image boundaries and projection:** people (`person`, `player`, `goalkeeper`, `referee`) use the footpoint `((x1 + x2) / 2, y2)`; balls (`ball`, `sports ball`) use the center of the box `((x1 + x2) / 2, (y1 + y2) / 2)`. Any anchor outside the limits of the calibrated image `[0, lens.width] × [0, lens.height]` is rejected even in direct calls to API and under `ball_policy="keep_in_frame"`. Each valid anchor passes by `calibration.lens.undistort` before the homography of the frame. Points over or above the horizon line (projective depth with signal opposite that of the grass plan) are discarded as out of the field to prevent the spectators in the stands projecting back into `[0, 105] × [0, 68]`.
- **Pipeline order before tracking and ball selection:** In `track_video.py` and `team_classifier.py`, the Ultralytics hook at the start of `on_predict_postprocess_end` removes off-pitch detections and clears uncalibrated frames before BoT-SORT/ByteTrack association and before fitting or classifying team colors. When the hook does not fire, `extract_tracks` applies the fallback. The summary changes from `stage = "post_tracker"` to `stage = "pre_tracker"` on the first hook invocation, even if the frame has no detections. The hook relies on Ultralytics `8.4.163`, pinned in `requirements.txt`. When updating the version, recheck zero-detection behavior and ReID. The dedicated TA-56 ball detector uses `ball_candidate_filter(frame_index, candidate)` in this order: detect, apply the pitch filter to all candidates, choose the highest remaining score, and register it with fixed ID `0`.
- **Margin, limitation (*clamp*) and compatibility with export:** the filter accepts `-m ≤ x ≤ 105 + m` and `-m ≤ y ≤ 68 + m`, with the default **`pitch.margin_metres = 1.0`** (more strict and adjustable via configuration or `--pitch-margin`). Coordinates within the margin but outside of `[0, 105] × [0, 68]` are limited (*clamp*) to the limits of the field before export (`clamp_to_pitch` / `tracks_to_frame_observation`). The filter only decides if the detection belongs to the field; it does not rank player vs referee. Not to break existing export callers (who accept assistant referees up to `2.0 m`, as in `MatchConstants.COORDINATE_MARGIN` from Java), `exporter.py` and `export_rules.py` Keep `DEFAULT_CLAMP_TOLERANCE_METRES = 2.0` when invoked without overwriting tolerance.
- **Uncalibrated frames:** when `calibration.matrices[frame_index]` is `None`, all entities in the frame — people **and ball** — are omitted and counted in `omitted_uncalibrated` and `uncalibrated_frames`. No neighboring frame matrix is reused, and frames without calibration do not consume the `TeamClassifier` adjustment window.
- **Ball in the air (`ball_policy`):** a high ball close to the distant side or to the ground lines projects by the ground plane *away from the camera* (may fall outside `[-m, 105 + m] × [-m, 68 + m]`). The standard policy is `ground_margin` (applies the same margin `m` to the ball), because (1) removes false positives from the ball in tax vests and LED plates out of the field and (2) avoids incorrect positions in the projection by the ground. For high ball tracking in pixel space, the module offers `ball_policy="keep_in_frame"` (`--ball-policy keep_in_frame` in CLI), which preserves **ball detections within the image** in calibrated frames without generating limited metric position, maintaining total default in frames without calibration and export.

<a name="uso-integrado-ao-tracking-e-à-classificação-de-times"></a>

### Integration with tracking and team classification

```powershell
python src/track_video.py `
  --video "$env:USERPROFILE\Downloads\teste_partida.mp4" `
  --model "$env:USERPROFILE\.taticanalytics\models\yolo26n.pt" `
  --ball-model "$env:USERPROFILE\.taticanalytics\models\football-ball-detection-v2.pt" `
  --config configs/pipeline.default.json `
  --calibration "$env:USERPROFILE\.taticanalytics\camera_motion\teste_partida\camera_calibration.json" `
  --output output/tracked-filtered.mp4 `
  --summary-json output/tracked-filtered-summary.json
```

The same pretracker filter is also available in `src/team_classifier.py` with `--calibration`, `--pitch-margin` and `--ball-policy`:

```powershell
python src/team_classifier.py `
  --video "$env:USERPROFILE\Downloads\teste_partida.mp4" `
  --model "$env:USERPROFILE\.taticanalytics\models\yolo26n.pt" `
  --config configs/pipeline.default.json `
  --calibration "$env:USERPROFILE\.taticanalytics\camera_motion\teste_partida\camera_calibration.json" `
  --output output/teams-filtered.mp4 `
  --summary-json output/teams-filtered-summary.json
```

Use `--pitch-margin <metros>` to overwrite `pitch.margin_metres` (e.g. `--pitch-margin 2.0` to prioritize flag coverage) and `--ball-policy keep_in_frame` to keep ball candidates inside the image outside the margin in calibrated frames. The final summary (text and JSON in `pitch_filter`) records stage (`pre_tracker` or `post_tracker`), total detections, maintained, limited (*clamped*), discarded out of the field (by class), omitted for lack of calibration, frames without calibration and margin used.

<a name="medição-de-margens-e-escolha-do-padrão-em-teste_partidamp4"></a>

### Margin measurement and pattern choice in `teste_partida.mp4`

Measured in 09/12/2026 in 1,248 `teste_partida.mp4` frames with the calibration of TA-109 (`k1 = -0.03`, 1,240 calibrated frames and 8 without calibration: `[26, 27, 124, 125, 139, 140, 1079, 1106]`) on all `25,277` gross observations of BoT-SORT with `yolo26n.pt` (`183` omitted in 8 frames without calibration). All `20` unique person tracks that appeared in the `(0, 2.0] m` range were visually inspected to separate online players, assistant and false positive referees outside the field (fiscal, technical team, bank):

| Margin | Retained | Discarded outside | Off-pitch person false positives (`0 < d ≤ m`) | Off-pitch ball false positives (`0 < d ≤ m`) | Players removed | Assistant referees removed | Assistant referees observed |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `0.0 m` | 19,554 | 5,540 | 0 | 0 | 149 | 547 | 0 |
| `0.5 m` | 19,700 | 5,394 | 0 | 0 | 17 | 533 | 14 |
| **`1.0 m`** | **20,049** | **5,045** | **0** | **0** | **0** | **201** | **346** |
| `1.5 m` | 20,194 | 4,900 | 11 | 0 | 0 | 67 | 480 |
| `2.0 m` | 20,349 | 4,745 | 106 | 13 | 0 | 20 | 527 |

- **Selected default: `pitch.margin_metres = 1.0`** (in `src/config.py` and `configs/pipeline.default.json`; `exporter.py` retains its standalone 2.0 m default). At 2.0 m, the filter admitted 106 observations of technical staff or security outside the near touchline (`#776`, `#1409`, `#1526`) and 13 false ball detections on yellow vests (`B#951`, `B#1026`). In the uniform sample of 312 frames using the dedicated `football-ball-detection-v2.pt` detector, 2 static false positives near the LED board (frame 721 at `y = -1.95 m` and frame 1113 at `y = -1.99 m`) passed at 2.0 m and were excluded at 1.0 m. At 0.5 m, the filter excluded 17 legitimate observations along the touchline (`#1`), where calibration error along the near side reaches about 0.4 m. At 1.0 m, the filter retained all legitimate players and eliminated off-pitch false positives, so an additional pitch-color (HSV) filter was unnecessary at this stage.
- **Pre-tracker effect on `track_video.py` (`yolo26n.pt`, 1,248 frames, `margin = 1.0 m`):** The unfiltered baseline had 357 unique IDs, 282 confirmed IDs, a median of 21.0 tracks per frame, a maximum of 29, and 25,277 observations. The previous post-tracker filter had 300 unique IDs, 228 confirmed IDs, and 20,046 observations. The **pre-tracker** filter (`stage = "pre_tracker"`) evaluated 43,005 raw detections (`conf ≥ 0.10`) before BoT-SORT. It kept 26,357 (1,098 clipped to the pitch), discarded 16,356 outside the pitch (15,606 `person` and 750 `sports ball`), and omitted 292 in the 8 frames without calibration. The run produced **289 unique IDs** (288 `person` and one `sports ball` with fixed ID `0`), including 230 confirmed IDs, 0 `mixed_class`, and 0 `boxes.id None`. The median was **17.0** tracks per frame and the maximum **23**, with 19,865 observations in 396.75 s on CPU (317.9 ms/frame).
- **Effect on `team_classifier.py` (`yolo26n.pt`, first 300 frames, `margin = 1.0 m`):** Without `--calibration`, 2-means fitting used 467 samples over 30 frames (`sep = 0.351`) and produced 89 confirmed player tracks (`T1 = 38`, `T2 = 51`). With `--calibration` (`stage = "pre_tracker"`), filtering removed 3,894 boxes outside the pitch (3,534 `person` and 360 `sports ball`) and 220 boxes across 6 uncalibrated frames before tracking and color fitting. Fitting then used 361 in-pitch samples over 30 calibrated frames (`sep = 0.297`), removing 106 external samples (22.7%), and produced 78 confirmed tracks (`T1 = 29`, `T2 = 49`).
- **Dedicated ball TA-56 + TA-108 filter (`football-ball-detection-v2.pt`, uniform sample 1 for each 4 frames: `1, 5, ..., 1245`, `n = 312`):**

  | Settings | Frames with ball detections (`/312`) | Candidates retained (`/385`) | Discarded outside | Omitted without calib. | Recovered via pre-selection hook |
  | --- | ---: | ---: | ---: | ---: | ---: |
  | No filter (base line TA-56) | 259 (`83.0%`) | 385 | 0 | 0 | 0 |
  | `ground_margin`, `0.0 m` | 257 (`82.4%`) | 366 (0 clamped) | 18 | 1 | 5 |
  | `ground_margin`, `0.5 m` | 257 (`82.4%`) | 367 (1 clamped) | 17 | 1 | 4 |
  | **`ground_margin`, `1.0 m` (standard)**|**257 (`82.4%`)**|**367 (1 clamped)**|**17**|**1**|**4** |
  | `ground_margin`, `1.5 m` | 257 (`82.4%`) | 367 (1 clamped) | 17 | 1 | 4 |
  | `ground_margin`, `2.0 m` | 257 (`82.4%`) | 369 (3 clamped) | 15 | 1 | 4 |
  | `keep_in_frame`, `1.0 m` | 258 (`82.7%`) | 384 (1 clamped) | 0 | 1 | 0 |

   With `ground_margin` at 1.0 m, the highest-scoring candidate was outside the pitch in **4 frames** (745, 977, 981, and 1109), including the false positive noted in TA-56 (frame 745, `y = -2.01 m`, `conf = 0.790`). The `ball_candidate_filter` hook rejected these candidates before selection, recovering the ball in play (`conf = 0.785`, `0.632`, `0.646`, and `0.605`). In frame 1121, the only candidate was outside the pitch (`y = -2.08 m`) and was rejected. At 0.0 m, the filter rejected the legitimate goal-line candidate in frame 861 (`x = -0.02 m`, `conf = 0.583`). At 2.0 m it admitted 2 static false positives by the LED board (721 at `y = -1.95 m` and 1113 at `y = -1.99 m`). Of **8 frames without calibration** (`[26, 27, 124, 125, 139, 140, 1079, 1106]`), 6/8 produced raw candidates (7 boxes), but 0/8 emitted a ball after filtering (7/7 omitted as `uncalibrated_frame`).

<a name="limitações-2"></a>

### Limitations

- **High Ball:** under standard policy `ground_margin`, high kicked balls near the far side or the bottom lines can project beyond `1.0 m` and be discarded in those frames; this did not occur in the uniform sample of `312` `teste_partida.mp4` frames, but may occur in high releases near the edges (use `--ball-policy keep_in_frame` when you need to keep the candidate in pixel).
- **Assistant referees beyond 1.0 m:** The default 1.0 m margin discards 201 observations of assistant referees beyond 1.0 m (181 in the interval (1.0, 2.0] m and 20 beyond 2.0 m). Set `--pitch-margin` (or `pitch.margin_metres`) to 1.5–2.0 m if assistant-referee coverage is more important than avoiding the false positives measured above.
- **Calibration quality dependence:** filtering inherits the accuracy of each TA-109 frame (error of about `0.4 m` on the lower and right side extrapolated in `teste_partida.mp4`).

<a name="validação-da-calibração-por-distâncias-conhecidas-ta-59"></a>

## Validation of calibration for known distances (TA-59)

<a name="gravação-argentinaargélia-de-30-s-entrega-complementar-09122026"></a>

### Recording Argentina–Algeria of 30 s: complementary delivery (09/12/2026)

Optional propagation `ground_flow` uses optical flow on the pitch, manual references in both directions, and temporal verification at separate points of adjustment. Activate with `--config configs/camera.ground_flow.json`; `orb_keyframe` remains the standard, including for `teste_partida.mp4`.

The test of this recording reached **892/900 valid frames (99.11%)**, with 16 manual references. Accepted remains **pending**: 3 of the 6 independent frames failed in the targets per frame, 1 of the 9 distances exceeded 5% (5.594%) and there is a gross peak of 41.52 km/h inconclusive. The eight omissions remain explicit. This does not change the previously documented result below for the canonical clip.

The tables of distance, derived by frame, origin, limits and commands are in [docs/research/ta59-ground-flow.md](docs/research/ta59-ground-flow.md). Consolidated numbers are in [docs/research/ta59-ground-flow-results.json](docs/research/ta59-ground-flow-results.json). `validate_calibration.py evaluate --annotations ... --require-session-pass` saves the reports and returns **2** when the session criteria fail; a good global median does not approve bad frames or pairs. Without this option, the previous behavior of `evaluate` is preserved.


`src/validate_calibration.py` validates the calibration pixel → metre comparing official distances from the field (`105 × 68 m`, derived from `src/field_model.py`: radius of the central circle `9.15 m` and diameter `18.30 m`, large area `16.5 × 40.32 m`, small area `5.5 × 18.32 m`, penalty mark to `11.0 m` of the center of the goal, goal width `7.32 m`, middle line `68.0 m`, lateral and background line) **exclusively in points that did not enter the adjustment of the evaluated framework**. The script offers two subcommands:

- `collect`: interactive collector with zoom and side-by-side map (reusing `calibrate_click.py`), without displaying any calibration projection and accepting any amount of visible landmarks (`>= 2`) per frame, with atomic rescue outside of Git. Requires `--calibration` to delete points used in setting and saved in validation folder.
- `evaluate`: evaluates frame calibrations (`--calibration`), clip propagation (`--camera-calibration`), *validation leave-one-keyframe-out* (`--held-out-keyframes`), mirror orientation (Jacobian + optional overlay export with `--overlay-dir`) and player speed sanity (`--tracks`). Tangent points and their distances have separate metrics and stay out of the verdict.

```powershell
# 1. Coletar cliques independentes do usuário (fora do Git)
python src/validate_calibration.py collect `
  --video "$env:USERPROFILE\Downloads\teste_partida.mp4" `
  --calibration "$env:USERPROFILE\.taticanalytics\calibration\teste_partida" `
  --output "$env:USERPROFILE\.taticanalytics\validation\teste_partida" `
  --frames 57,284,568,738,1191

# 2. Avaliar distâncias conhecidas, deriva, espelhamento e velocidades
python src/validate_calibration.py evaluate `
  --calibration "$env:USERPROFILE\.taticanalytics\calibration\teste_partida" `
  --camera-calibration "$env:USERPROFILE\.taticanalytics\camera_motion\teste_partida\camera_calibration.json" `
  --validation "$env:USERPROFILE\.taticanalytics\validation\teste_partida" `
  --video "$env:USERPROFILE\Downloads\teste_partida.mp4" `
  --tracks "$env:USERPROFILE\.taticanalytics\outputs\ta108\raw_tracks_yolo26n.json" `
  --held-out-keyframes `
  --overlay-dir "$env:USERPROFILE\.taticanalytics\outputs\ta59\overlays" `
  --json-output "$env:USERPROFILE\.taticanalytics\outputs\ta59\report.json" `
  --markdown-output "$env:USERPROFILE\.taticanalytics\outputs\ta59\report.md"
```

<a name="resultados-em-teste_partidamp4-meta-de-mediana--10-m-e-máximo--20-m"></a>

### Results in `teste_partida.mp4` (median target ≤ 1.0 m and maximum ≤ 2.0 m)

`evaluate` has read 12 keyframes of `~/.taticanalytics/calibration/teste_partida` and the local version of `~/.taticanalytics/camera_motion/teste_partida/camera_calibration.json` (Schema 1, SHA-256 `fcd30f6f3e0a6ab08e924e840aff2d84f08d96a5fa22d6483dee95a1a6f556dc`). This output has `k1 = −0.04`, matrices for **1,248/1,248 frames** and no gaps.

1. **Cross-validation with 12 keyframes.** In *leave-one-keyframe-out*, each frame is removed from the `k1` setting and estimation. The 96 distances reuse the 91 clicks, which cover only nine point types in the left half and in the middle line. The test is conservative because it removes a reference available in normal execution. The `1` and `1248` tables are extrapolated from single-sided references in time. The*leave-one-out* and the internal*leave-pair-out* respectively remove one or two clicks before resetting the gross homography of each frame.
2. **Validation with 69 independent human clicks** in frames `57, 284, 568, 738, 1191`, recorded in `~/.taticanalytics/validation/teste_partida/validation_points.json`. The 14 clicks in keyframe `568` and the earlier visual checks of cropped images were exploratory.

| Evaluation | Distances (N / median / mean / max) | Positions (N / median / mean / max) |
| --- | ---: | ---: |
| Leave-one-keyframe-out | 96 / 0.219 / 0.224 / 0.688 m | 91 / 0.186 / 0.216 / 0.676 m |
| Internal cross-validation (TA-58, gross homography) | 86 / 0.448 / 0.505 / 1.881 m | 91 / 0.387 / 0.398 / 1.107 m |
| Frame `568`, raw homography | 10 / 0.290 / 0.357 / 1.087 m | 11 / 0.661 / 0.587 / 0.832 m |
| Table `568`, with lens correction | 10 / 0.129 / 0.119 / 0.240 m | 11 / 0.109 / 0.142 / 0.442 m |
| `57, 284, 738, 1191` frames with lens correction | 63 / 0.202 / 0.268 / 1.424 m | 52 / 0.163 / 0.200 / 1.004 m |

All aggregates in the table reached the target. Using all clicks in the four intermediate frames, including tangencies, the **68 distances** had a median of **0.190 m**, a mean of **0.258 m**, and a maximum of **1.424 m**. The **55 positions** had a median of **0.171 m**, a mean of **0.206 m**, and a maximum of **1.004 m**. In lens-corrected frame `568`, the **15 distances** had a median of **0.055 m**, a mean of **0.091 m**, and a maximum of **0.240 m**.

The tangencies are out of the verdict because the apparent extreme of a curve in pixels can shift relative to the reference point in the field under perspective. With lens correction, the greatest position error of the six human tangency clicks was **1.10 m** (three in the `568` table, three in the intermediates). The distances with at least one tangency had maximum **0.095 m** in the `568` and **0.262 m** in the intermediates (five measures in each cut).

<a name="erro-por-tipo-de-distância-nos-quadros-intermediários"></a>

#### Error by type of distance in intermediate frames

The tables use the four intermediate frames and exclude the tangencies. The `N` is small per line, some distances share points and the numbers describe only the clippings observed.

| Type of distance | N | Median | Medium | Maximum | Relative error (med. / max.) | Target met |
| --- | ---: | ---: | ---: | ---: | ---: | :---: |
| Central circle | 12 | 0.355 m | 0.411 m | 1.100 m | 3.88% / 12.03% | Yes |
| Goal | 2 | 0.167 m | 0.167 m | 0.263 m | 2.28% / 3.59% | Yes |
| Penalty area and penalty arc | 8 | 0.073 m | 0.130 m | 0.258 m | 0.47% / 2.01% | Yes |
| Goal area | 9 | 0.061 m | 0.094 m | 0.211 m | 0.34% / 3.85% | Yes |
| Penalty mark | 2 | 0.043 m | 0.043 m | 0.070 m | 0.39% / 0.63% | Yes |
| Halfway line and segments | 17 | 0.324 m | 0.433 m | 1.424 m | 1.11% / 4.19% | Yes |
| Touchlines, goal lines, and cross-pitch references | 13 | 0.180 m | 0.177 m | 0.330 m | 0.55% / 1.62% | Yes |

<a name="erro-por-região-do-campo-e-trecho-do-clipe-nos-quadros-intermediários"></a>

#### Error by field region and clip snippet in intermediate frames

| Region or time window | Distances (N / median / mean / max) | Positions (N / median / mean / max) | Target met |
| --- | ---: | ---: | :---: |
| Away from camera (`y < 34 m`) | 32 / 0.219 / 0.278 / 1.024 m | 28 / 0.160 / 0.158 / 0.437 m | Yes |
| Central band (`y = 34 m`) | 2 / 0.043 / 0.043 / 0.070 m | 7 / 0.375 / 0.383 / 1.004 m | Yes |
| Close to camera (`y > 34 m`) | 12 / 0.414 / 0.520 / 1.424 m | 17 / 0.162 / 0.193 / 0.506 m | Yes |
| Crosses the central band ( `y = 34 m`) | 17 / 0.065 / 0.100 / 0.400 m | — | Yes |
| Left side ( `x < 52.5 m`) | 32 / 0.074 / 0.126 / 0.325 m | 31 / 0.153 / 0.161 / 0.343 m | Yes |
| Middle line (`x = 52.5 m`) | 29 / 0.335 / 0.424 / 1.424 m | 19 / 0.171 / 0.252 / 1.004 m | Yes |
| Right side ( `x > 52.5 m`, frame `284`) | 2 / 0.294 / 0.294 / 0.330 m | 2 / 0.314 / 0.314 / 0.437 m | Yes |
| Start (`57, 284`) | 26 / 0.239 / 0.353 / 1.424 m | 21 / 0.164 / 0.219 / 1.004 m | Yes |
| Middle (`738`) | 20 / 0.212 / 0.232 / 0.704 m | 16 / 0.167 / 0.174 / 0.590 m | Yes |
| End (`1191`) | 17 / 0.130 / 0.181 / 0.538 m | 15 / 0.153 / 0.200 / 0.468 m | Yes |

On the right, the sample covers only the upper internal corner of the large area and the upper intersection of the penalty arc in the `284` frame. The remainder of this half remains outside the empirical coverage. Among the four intermediate frames, the biggest errors were in the `57` frame, the lower lateral than the central mark (**1.424 m**) and the lower radius of the central circle (**1.100 m**, or **12.03%**).

<a name="verificação-de-espelhamento-e-sanidade-de-velocidade"></a>

#### Orientation and speed sanity checks

- The orientation by the Jacobian (`dx/du > 0`, `dy/dv > 0`, `det(J) > 0` and consistent projective depth) passed in **12/12** keyframes and **1,248/1,248** frames from `camera_motion`. The overlays for frames `57, 568, 1191` showed the origin `(0,0)` in the upper left corner of the field and the yellow lines in the expected orientation.
- Across **129** person tracks of at least 30 frames, speed over a **0.5 s** window had a median of **6.5 km/h**, p95 of **17.5 km/h**, p99 of **22.6 km/h**, and a maximum of **36.5 km/h**. Of **19,649** frame-to-frame steps, **384 (1.95%)** exceeded **40 km/h**. Five of these peaks coincided with camera continuity errors of at least **0.15 m**. Across **1,247** consecutive calibrated pairs, the apparent speed of the pitch had a median of **2.63 km/h**, p99 of **14.09 km/h**, and a maximum of **35.26 km/h**.

<a name="testes"></a>

## Tests

The tests create videos and temporary synthetic data; no project video is required:

```bash
python -m unittest discover -s tests -v
```

<a name="reproduzir-o-ci-no-windows-powershell"></a>

### Play CI on Windows PowerShell

The `python test (cv_pipeline)` job runs in PRs for `main` with the Python version defined in `.python-version`. From `cv_pipeline`, create a temporary environment with NumPy, OpenCV without graphical interface and Ruff. These dependencies are enough to run synthetic tests and Ruff checks without installing PyTorch or Ultralytics and without lowering weights.

```powershell
$version = (Get-Content .python-version).Trim()
$venv = Join-Path ([System.IO.Path]::GetTempPath()) ('cv-pipeline-ci-' + [guid]::NewGuid())
py "-$version" -m venv $venv
$python = Join-Path $venv 'Scripts\python.exe'
& $python -m pip install numpy==2.4.6 opencv-python-headless==4.14.0.94 ruff==0.16.9
& $python -m unittest discover -s tests -v
& $python -m ruff check src scripts tests
& $python -m ruff format --check src scripts tests
```

Before opening a PR, always run:

```bash
python scripts/check_environment.py
python -m unittest discover -s tests -v
ruff check src scripts tests
ruff format --check src scripts tests
python src/main.py --video "/caminho/para/trecho_mvp.mp4" --verify-frame-count
git status --short
```

The last command should not list `.venv`, videos, weights (`.pt`) or `output/` files. Only `output/.gitkeep` remains in the repository to preserve the empty folder.

<a name="exportação-e-validação-do-json-ta-61-e-ta-62"></a>

## JSON export and validation (TA-61 and TA-62)

`src/exporter.py` is the contract boundary between the Python pipeline and the Java core. It accepts one observation list for every decoded video frame and generates the frame ids and timestamps itself. Call `add_frame` even when there are no detections; pass `calibration_reliable=False` when that frame cannot be converted safely to metres.

Save this two-frame example as `export_example.py` in `cv_pipeline/` and run `python export_example.py` from that directory.

```python
from src.exporter import EntityObservation, TrackingJsonExporter

exporter = TrackingJsonExporter(
    video_name="example.mp4",
    frame_rate=30,
    resolution=(1920, 1080),
    expected_total_frames=2,
)

exporter.add_frame(
    [
        EntityObservation(0, "ball", None, 38.2, 30.5),
        EntityObservation(7, "player", 1, 30.2, 12.8),
        EntityObservation(3, "referee", None, 48.0, 40.1),
    ]
)
exporter.add_frame([])
summary = exporter.write("output/tracking.json")
print(summary.format())
```

The second frame has no detections. The validator accepts this file and warns that one of the two frames is empty.

Input positions must already be calibrated in field metres. The exporter:

- creates consecutive frame ids from 1 and timestamps rounded to 3 decimals;
- optionally verifies the final count against `expected_total_frames`, catching accidental frame sampling before writing;
- emits `entities: []` for empty or unreliably calibrated frames;
- converts every ball id to `0` and referee tracker ids to `1_000_000 + tracker_id` (`EXPORT_REFEREE_ID_BASE`, TA-125);
- optionally converts zero-based team classes with `team_ids_zero_based=True`;
- rounds positions to 2 decimals, clamps deviations within the tolerance to the 105 × 68 metre field, and discards entities farther outside it;
- rejects duplicate ids, multiple balls, invalid teams, unknown types and unexpected input fields;
- validates the complete payload before replacing the output atomically.

The CLI with `--config` uses `pitch.margin_metres` (1.0 m by default). The API and the CLI without `--config` default to 2.0 m. With these defaults, a referee more than 1.0 m and at most 2.0 m beyond a field boundary is discarded only by the CLI with `--config`.

For a command-line integration, prepare an intermediate observation JSON with exactly `video_name`, `frame_rate`, `resolution` and `frames`. Each frame accepts `entities` and optional `calibration_reliable`; each observation has `tracker_id`, `type`, `team_id`, `x` and `y`:

```bash
python src/exporter.py \
  --input observations.json \
  --output output/tracking.json \
  --team-ids-zero-based
```

The output filename is always supplied by the caller. The final summary reports total and empty frames, clamped coordinates, discarded entities, unique ids and file size.

### Validate before Java consumes the file

Run the independent contract validator on every generated file:

```bash
python src/validate_output.py output/tracking.json
```

The validator selects v1 when the root has no `schema_version` and v2 when it contains the JSON integer `2`. V2 files are capped at 640 MiB. When the input is a pipe or FIFO, the validator reads the full stream before checking the v2 size and structural limits. V2 adds strict checks for calibration, entity quality, optional segments and safe sidecar names, and rejects duplicate JSON keys. See the [v2 tracking contract](../docs/reference/tracking-json-v2.md) for the structural limits.

It checks the exact schema, time sequence, ids (keeping v1 backwards compatibility with referee ids `>= 1000` while rejecting any id used with more than one entity type anywhere in the file), teams, field bounds, coordinate precision, maximum player and ball counts, physically implausible movement (above 40 km/h for players and referees, 100 km/h for the ball; for a file exported with another `export.max_ball_speed_kmh`, pass the same value in `--max-ball-speed-kmh`), repeated positions and empty-frame percentage. Errors produce exit code `1`; warnings are reported but keep exit code `0`, making the command suitable for automation.

### Measured file size

A representative synthetic MVP export with 900 frames and 24 entities per frame (22 players, one ball and one referee) produced **2,997,666 bytes**, about **2.86 MiB**, using the readable indented JSON format. The exact size of a real clip will vary with missed detections and numerical values, but remains in the expected few-megabyte range. Full matches may require a future contract change; do not change the v1 root fields without coordinating with the Java side.

<a name="regras-de-exportação-ta-122-ta-125"></a>

## Export rules (TA-122, TA-125)

`src/export_rules.py` runs after calibration and before `exporter`. Nothing is interpolated or invented; the v1 contract remains retrocompatible in the validator (which goes on to ensure that the same `id` never changes `type` in the entire file).

```python
frames, report = apply_export_rules(frame_results, frame_rate=30, player_confidence={(1, 7): 0.91})
```

In the order in which they are applied:

- Each person id has a single type in the sequence: the majority between `player` and `referee` (match: `player`). The referee converted into player receives the most frequent team of the track.
- Position outside the field (beyond tolerance) is omitted.
- Player trail with less than `export.min_player_trail_frames` positions (default 15) is omitted and does not spend id. Pass `config.export.min_player_trail_frames` on `min_player_trail_frames` to use the file value.
- Ball: the limit (`export.max_ball_speed_kmh`, standard 100 km/h, TA-129) compares only with the ball detected in the immediately previous table, exported or not. Pass the same value in `max_ball_speed_kmh` to `exporter` and to the validator.
- Players and referees: the 40 km/h limit compares with the last exported position, considering the time elapsed. If the first observation is the error, the reference starts at the first confirmed by one of the following two.
- With more than 22 players crossing the above limits, the less reliable exits; so discarded positions have neither seen reference nor confirm start, and count as `player_limit`. Untrusted referee is 0 worth.
- Players are renumbered densely from `1` to `999_999` (TA-125); id remains after gaps and is not recycled. If more than `999_999` are required, the **failed** with `PlayerIdRangeError` without omitting anyone in silence.
- Referees are renumbered densely from `0` in `FrameResult` (also without recycling) and exported by `exporter` from `1_000_000` (`EXPORT_REFEREE_ID_BASE`).
- `report` counts omissions by reason and type (`retyped` counts type exchanges) and records `player_ids` (`1..999_999`) and `referee_ids` (`1_000_000+`); each table lists omissions in `discarded`.

Limitations: ball flights above the limit (100 km/h by default) do not appear; a false positive ball detection also costs the next frame; fragmented tracks below the threshold disappear; and, although the track extended by TA-125 (`1..999_999` for players, `1_000_000+` for referees) perform an entire 90 minutes without `PlayerIdRangeError`, broken tracks remain separate (without joining tracks in this step). Use the `exporter` the same tolerance passed on `clamp_tolerance_metres`. The step is integrated into the end-to-end command in `src/pipeline.py` (TA-63). Justification of the threshold and other limitations in [`docs/README.md`](../docs/README.md#producer-export-rules-ta-122-ta-125).

<a name="filtro-opcional-de-bola-parada-ta-141"></a>

#### Optional stationary-ball filter (TA-141)

The filter is **experimental and switched off by default**. The `export.stationary_ball_min_seconds` option accepts `0` (off) or an integer from `2`, as an isolated observation already occupies a range. With the experimental value `6`, a ball almost immobile for about 6 s at any point in the clip can already fill the threshold. The filter considers ball observations valid in the field throughout the clip, including those barred by speed, and counts at how many distinct intervals of a second there is a position less than 0.5 m of the candidate. The intervals start in the first frame and can be filled by consecutive or separate observations. The radius tolerates small variations of the projection.

The omission also requires at least one person detected in the field and none until 3 m of the ball in the same frame. During a charge, the ball can disappear while the collector waits for more than 3 m, even when it is in the frame. The penalty mark was one of the five points of the sample and your observations can complete the count for a ball placed there. The two clips did not contain actual charging with a stop ball. The five fixed objects observed delimit the evidence of false zero discards. The next evaluation should combine the stopped game status (TA-134) with a clip containing real charge.

The rule acts after the speed check, keeps its references and records `stationary_ball` in the omission report. JSON tracking v1 accepts these tables without ball with the same validation contract.

<a name="linha-de-base-da-bola-ta-155"></a>

## Ball detector baseline (TA-155)

`scripts/measure_ball_detector.py` compares the ball detector with hand-marked ball pixels (JSON export of the annotation tool). `detect` saves every candidate of the pipeline's detector, reading the video in sequence, and resumes if interrupted; on a CPU it takes about 11 s per frame, so use the [Colab notebook](notebooks/ta155_detector_bola_colab.ipynb) (in Portuguese). `score` needs neither the model nor the video:

```powershell
& $python scripts/measure_ball_detector.py score --marks <marks.json> `
  --detections <clip.jsonl> --calibration <run>/work/camera_motion/camera_calibration.json `
  --tracking-json <run>/tracking.json --output <report.json>
```

It reports four stages: the closest candidate (`ceiling`), the most confident one (`raw`), the pipeline's choice after the useful area and pitch filter (`filtered`), and the ball in `tracking.json` (`exported`). `--detections` alone gives the first two; `--calibration` with `--tracking-json` gives only the last.

- **Hit:** the centre of the ball is at most 5, 10 or 20 px from the mark, in pixels of the original video. The tolerance does not change with the size of the ball.
- **Recall:** hits over the frames marked with a point, including the frames without a detection.
- **Precision:** hits over the frames where the stage gave a ball. A ball in a frame marked as `absent` is wrong, also in `ceiling`.
- **Left out of both:** frames without a mark and frames marked as blurred or occluded without a point. The report counts them.
- **By visibility:** the same ratios with only the frames of that class. The point of an occluded ball is an estimate.

Detections of only part of the video are refused; `--allow-partial` scores the processed frames and marks the report as partial. Malformed files are refused, and so are files of different videos. `tracking.json` needs the `summary.json` of its run, beside it or in `--summary-json`: its hash links the two, and the totals and method must match the calibration. Two runs with the same totals and method cannot be told apart, so always take the calibration from the folder of that run. Keep videos, marks and results outside the repository. Results of the two marked clips, and where the correct ball is lost: [measurements](docs/research/ta155-detector-bola.md) (in Portuguese).

### Ball selector comparison (TA-156)

`scripts/compare_ball_selectors.py` is an experiment and **does not change the pipeline**. It compares the current choice, the stationary-ball rule (TA-141) and a trajectory found by dynamic programming, causal or over the whole clip, on the saved candidates. `clips` measures them against the marks, also with parameters tuned on the other clip; `stress` uses synthetic set pieces. Results and limits: [report](docs/research/ta156-seletor-bola.md) (in Portuguese).

<a name="camera-fixa-automatica-ta-222"></a>

## Automatic fixed camera, without clicks (TA-222)

Optional and **off by default**. With `--config configs/camera.fixed_camera.json` and no `--calibration`, `camera_motion.py` and the end-to-end pipeline estimate one camera position and one `k1` per clip from the white lines only. Frames that fail a check stay without a matrix, but **the checks can accept a wrong camera** in other stadiums or across cuts, so always look at the verification video; the run is only published with `--fixed-camera-reviewed` ([measurements](docs/research/ta222-verificacoes.md), in Portuguese). How to turn it on, where the starting points come from, what happens on failure and the limits: [docs/guides/camera-fixa.md](docs/guides/camera-fixa.md) (in Portuguese).

<a name="pipeline-ponta-a-ponta-ta-63"></a>

## End-to-end pipeline (TA-63)

A single command connects all stages of video + calibration to the `tracking.json` validated in the v1 contract:

- `python src/main.py --video ... --calibration ... --output ...` (maintains video inspection when `--output` is omitted)
- `python scripts/run_pipeline.py --video ... --calibration ... --output ...` (Same CLI, focused on batch running and Kaggle notebooks)

`--calibration` accepts both **folder TA-121 from keyframes** (`manifest.json`, shooting `camera_motion.py` automatically and reusing the result in cache with `--resume`) and a **`camera_calibration.json` already propagated** (TA-109). The default device is `--device auto` (CUDA/MPS use when available and CPU otherwise). With `--work-dir <pasta> --batch-size 100 --resume`, progress is saved in `progress.json` and each batch completed is recorded atomically in `batches/`, allowing to resume after interruption without repeating inference in previous batches.

Restart BoT-SORT. The border trail IDs may differ from uninterrupted execution. Use a new workbook if the parameters change or you want to start from scratch with the old preserved batches. To check the amount of decodeable frames, run `python src/main.py --video ... --verify-frame-count` in inspection mode.

The complete pipeline uses by default `football-player-detection-v9.pt` for people and `football-ball-detection-v2.pt` for ball (TA-54, alternative C). Keep the weights out of Git. Pass the local paths in `--model` and `--ball-model`, or configure `weights.person` and `weights.ball` in JSON. Use `--model /caminho/yolo26n.pt --no-ball-model` to infer only with YOLO26n. Single commands, such as `track_video.py`, use by default `yolo26n.pt` without dedicated ball detector.

If the classifier does not adjust two color groups in the clip, the execution ends with `Could not fit two team color clusters` before exporting. With the groups adjusted, the pipeline omits uncut player tracks of valid shirt. The JSON summary counts the tracks in `team_classification.omitted_tracks` and its observations omitted in `export_rules.omitted.missing_team.player` when there are omissions. Referees (`id >= 1_000_000`) and ball (`id = 0`, omitted without detection) receive `team_id = null`. Uncalibrated frames come out with `entities: []`.

**Repeated frames (TA-246), off by default:** `--skip-repeated-frames` detects frames repeated by rate conversion in downloads and screen recordings and processes the clip without them. Clips without one uniform cadence are refused. `frame_id` then counts the kept frames at the content rate, a frame map beside the output links them to the original video, and the match has no player rings in the app. Check a clip first with `python src/repeated_frames.py --video ...`. [Guide](docs/guides/quadros-repetidos.md) and [measurements](docs/research/ta246-quadros-repetidos.md) (in Portuguese).

<a name="execução-rápida-local-trecho-curto-em-cpu"></a>

### Quick local run (short clip on CPU)

For local verification, use `yolo26n.pt` in CPU with `--max-frames 60`. Turn **1,248 frames** of the two Kaggle configurations with a GPU compatible with PyTorch session. [`docs/guides/kaggle.md`](docs/guides/kaggle.md)

```powershell
# A partir de cv_pipeline/ (saídas fora do Git)
python scripts/run_pipeline.py `
  --video "$env:USERPROFILE\Downloads\teste_partida.mp4" `
  --calibration "$env:USERPROFILE\.taticanalytics\camera_motion\teste_partida\camera_calibration.json" `
  --model "$env:USERPROFILE\.taticanalytics\models\yolo26n.pt" --no-ball-model `
  --config configs/pipeline.default.json `
  --device cpu --conf 0.1 `
  --roi 100,58,1820,1022 `
  --ignore-rect 1510,955,1800,1035 --ignore-rect 1795,860,1824,940 `
  --max-frames 60 --batch-size 30 `
  --work-dir "$env:USERPROFILE\.taticanalytics\outputs\ta63\work-yolo60" `
  --output "$env:USERPROFILE\.taticanalytics\outputs\ta63\tracking_yolo26n_60f.json" `
  --summary-json "$env:USERPROFILE\.taticanalytics\outputs\ta63\summary_yolo26n_60f.json"
```

<a name="validação-local-em-trechos-curtos-de-teste_partidamp4-09122026"></a>

### Local validation in short stretches of `teste_partida.mp4` (09/12/2026)

Locally executed in CPU with low priority (`BelowNormal`, 4 threads), reused `camera_calibration.json` (12 keyframes, `k1 = -0.04`), followed by `src/validate_output.py` and sent via `POST /api/v1/analytics/matches` to Java Core (JDK 17, `java_core-1.0-SNAPSHOT.jar` in `127.0.0.1`, in addition to `VerifyCoreJar.java` + `CoreConsumer.java`):

| Excerpt and models | Time CPU | `validate_output` | JSON entities | Java Core (`CoordinateSanitizer` / endpoints) |
| --- | ---: | --- | --- | --- |
| 60 frames (2.0 s), `yolo26n.pt` (no dedicated ball) | 20.0 s | **VALID** (0 errors, 5 warnings) | 18 players (T1/T2 set, 0 fallback), 0 referees, 0 balls; 2 empty initial frames | 754 readings, 0 clamped, 0 discarded; `P1`: `2.94 m`, max. `21.18 km/h`, heatmap `1.9 s` (1 cell); possession `{}` (no ball) |
| 20 frames (0.67 s), `football-player-detection-v9.pt` + `football-ball-detection-v2.pt` | 385.6 s (~ 19.3 s/frame); `--resume` cache: `0.61 s` | **VALID** (0 errors, 3 warnings) | 22 players (T1/T2 set, 0 fallback), 1 referee (`1_000_000`), 1 ball (`0`, 20/20 = 100%); 0 empty frames | 406 readings, 0 clamped, 0 discarded; `P1`: `0.28 m`, max. `4.36 km/h`, heatmap `0.567 s`; player possession `#19`: `0.567 s`, team `1`: `0.567 s` (`<= 0.634 s`) |

For full validation on Kaggle, run both tracking configurations of **1,248 frames (41.6 s)** with TA-54 detectors and `yolo26n.pt`. Compare the summaries of the two executions and check the physical metrics of the complete clip in the Java Core endpoints (distances in 41.6 s, possession distribution and heatmap cells). Also check the ball detection rate while the camera moves and the behavior of `camera_motion` in uncalibrated frames when the pipeline starts from the 12 keyframes. folder.

<a name="vídeo-anotado-a-partir-do-resultado-ta-128"></a>

## Video annotated from result (TA-128)

A command generates the video with marker on the foot of each player (team color and id), gray referees, track of the ball in the team color with the possession and possession score that advances frame by frame. No model is loaded. Requires Java 17 and Maven on `PATH`, in addition to the pipeline dependencies. The Maven and Java runs have no time limit by default; `TATIC_MAVEN_TIMEOUT` and `TATIC_JAVA_TIMEOUT` set one in seconds, and the whole process tree is killed when it is reached.

```bash
# A partir de cv_pipeline/
python src/annotate_video.py \
  --video "$CLIP" \
  --run-dir "$RUN" \
  --calibration "$CALIB/camera_calibration.json" \
  --output "$SAIDA/anotado.mp4" \
  --start 10 --duration 8 --stills 313 415   # opcionais: trecho e quadros em .jpg
```

- `--run-dir` is the execution folder with `tracking.json` and `work/`.
- `--calibration` is the `camera_calibration.json` used for execution. It can be omitted when the pipeline has left the keyframes (it remains in `work/camera_motion/`). Video hash and checkpoint hash are checked.
- **Possession:** `java/PossessionTimeline.java` uses Java Core’s parser, radius, minimum confirmation time, and missing-ball tolerance. The scoreboard for a frame uses Core’s result through that frame. The final result matches `/possession/teams`. The calculation makes one pass over the file and rounds percentages as the desktop panel does.
- "with the ball" shows `--` in a non-ball frame, even if the core still retains possession during tolerance. The team change only appears after confirmation: for a moment the ball can be next to a player with the color of the other team.
- `--output` needs to be a video file (`.mp4`, `.m4v`, `.mov`, `.avi` or `.mkv`) and cannot be either input or link.
- For `.mp4` and `.m4v` output, a locally installed FFmpeg on `PATH` with the `libx264` encoder converts the annotated frames to H.264 in an MP4 container with 4:2:0 chroma and fast-start metadata for WebView2. Check encoder availability with `ffmpeg -hide_banner -encoders`. If FFmpeg is missing or encoding fails, the command warns on stderr and publishes the completed OpenCV `mp4v` export, which WebView2 may reject. Other output containers continue through OpenCV.
- FFmpeg is optional and is invoked as a separate executable from the local installation. No FFmpeg binary or library is distributed by this repository. FFmpeg builds with `libx264` are GPL-enabled. For redistribution terms and H.264 patent considerations, see [FFmpeg License and Legal Considerations](https://ffmpeg.org/legal.html).
- Frame without ball does not gain ball marker and the track does not connect gaps. Frame without calibration shows only scoreboard and warning.

Limits: the `tracking.json` v1 holds positions in meters, not boxes, so the marker is a circle on the pitch projected back in the image. Positions that export set into the field appear on the edge. The trail assumes the ball on the floor and can move on aerial balls when the camera moves. The video leaves without audio.

<a name="solução-de-problemas"></a>

## Troubleshooting

- **`Video not found`**: Check the path and keep quotes when there are spaces.
- **`OpenCV could not open the video`**: the file may be incomplete or use a missing codec. Try playing it in another program and get the clip again if necessary.
- **Import missing**: activate the correct `.venv` and repeat `python -m pip install -r requirements.txt`.
- **Environment points to another Python**: remove only the local folder `.venv`, recreate it using these instructions and run the diagnosis.
- **PyTorch installation fails**: check system, architecture and Python on the official PyTorch selector. Do not use a different version silently; register the incompatibility before changing the dependency file.

<a name="comparação-supervisionada-ta-54"></a>

## Supervised comparison (TA-54)

**Status: ten frames checked; alternative C chosen by the user in 01/12/2026 as the basis for optimization.** The `src/compare_models.py` command compares A: YOLO26n COCO; B: Football detector Roboflow; C: same football detector with its ball replaced by dedicated detector Roboflow. No changes in the Java contract or TA-53.

Get the specialized weights by the links of [official setup](https://github.com/roboflow/sports/blob/master/examples/soccer/setup.sh): `football-player-detection.pt` (Drive ID `17PXFNlx-jI7VjVo_vQnB1sONjRyvoB-q`) and `football-ball-detection.pt` (Drive ID `1isw4wx-MK9h9LMr36VvIWlJD6ppUvw7V`). Use the weights locally; this path does not require API key or download the dataset. Do not run the entire setup, which also download videos other than the experiment. YOLO26n: `https://github.com/ultralytics/assets/releases/download/v8.4.0/yolo26n.pt`. The tested weights are outside of Git; hashes, versions and execution parameters are in [ portable manifest](docs/research/ta54/manifest.json).

With active venv, from `cv_pipeline`:

```bash
python src/compare_models.py \
  --video /caminho/TA-53-clipe-24s-1080p.mp4 \
  --coco /caminho/modelos/yolo26n.pt \
  --football /caminho/modelos/football-player-detection.pt \
  --ball /caminho/modelos/football-ball-detection.pt \
  --output output/ta54-pilot
```

The pattern only performs the first frame. After human review, add `--all-frames` with another output folder; existing folders are not overwritten. Ten indexes: `round(i * (N - 1) / 9)`, including start and end. Each frame is decoded once and the same pixels are used by the three alternatives. CPU, `imgsz=1280`, 0.25 confidence, IoU NMS 0.7, unit batch, standard precision, no spatial mask or inference clippings. `max_det=3000` avoids the standard 300 ceiling without artificially restricting the count to 23 people.

Each alternative receives heating and three measurements in rotating order. Time includes preprocessing, inference and post-processing; excludes reading, serialization and recording. C includes both models. The pilot does not measure the consolidated performance of the video.

Outputs: Full images with numbered boxes (local IDs, non-tracking ), JSON by default, manifest with hashes/versions/parameters, `results.json` and `review.csv`. `*-detail.png` cutouts show the same lower left region, where the pilot ball is; do not follow the ball in the other frames. Original and integral results are always available. Images and weights stay out of Git.

The manual review records correct detections, omissions, incorrect classes, duplicates, detections outside the field and false ball candidates. For the ball: correct, false candidate, missed, or not visible/uncertain. Do not fill these evaluations with automatic counts. Consolidate the table in PR after the ten frames and decide jointly the balance between quality and speed; then justify the choice here. Do not complete the issue only with the pilot.

Mapping: `player` and `goalkeeper` → `player`; `referee` → `referee`; `ball` / `sports ball` → `ball`. Original classes remain in the report. COCO `person` receives `type: null` only in the experimental report: it does not confirm player/arbitre and is not exported to the Java contract. If COCO wins, registering as a later step will resolve the role before exporting.


<a name="decisão-após-conferência-dos-dez-quadros--01122026"></a>

### Decision after reviewing ten frames — 01/12/2026

Selected **C: football detector + dedicated ball detector**, accepting higher processing cost to improve ball coverage. The choice defines the technical basis; does not prove enough quality for ball possession or tracking. The user prioritized improving C because there are still important omissions.

| Alternative | Frames with correct ball confirmed by the user | Median time per frame, CPU |
| --- | ---: | ---: |
| A — YOLO26n COCO | 0/10 | 139.8 ms |
| B — Football model | 1/10 | 1824.9 ms |
| C — Football model + dedicated ball detector | 3/10 | 3566.5 ms |

Time: median of 30 measurements by alternative in complete execution after heating. They are data from this clip and this machine; they do not represent universal performance. The first-frame review was done in the separate pilot with the same weights and parameters. Ball numbers are not recall: there was no independent note of visibility in all frames.

| Frame | Contents | A: correct ball detection | B: correct ball detection | C: correct ball detection |
| --- | ---: | --- | --- | --- |
| 1 | 0 | No | No | No |
| 2 | 80 | No | Yes | Yes |
| 3 | 160 | No | No | No |
| 4 | 239 | No | No | No |
| 5 | 319 | No | No | No |
| 6 | 399 | No | No | Yes* |
| 7 | 479 | No | No | No |
| 8 | 558 | No | No | No |
| 9 | 638 | No | No | Yes |
| 10 | 718 | No ** | No | No |

* C generated two candidates in the 6 frame. The user confirmed the ball, but did not specify which candidate was correct or evaluated the other. ** In A, frame 10, the ball candidate was a security outside the field.

B and C have the same output as people. The conference found player omissions, boxes grouping entities and confusions between player, referee and security. In the pilot, IDs 22 (arbiter) and 23 (player) occupy the same box. In the 7 framework, two players were grouped and there was omission of an Argentinean. In the 9 framework, a security guard was classified as a referee and an Algerian was omitted. Bandits are irrelevant to the intended analysis; their correct detection should not be confused with false positive class. The field restriction needs to be validated by frame, without reusing the static region of the TA-53.

Next round: preserve this base line and vary one factor at a time in the ball detector (resolution, confidence threshold, overlapping clippings), recording hits, false candidates and cost. Do not simply choose the most trusted ball. Visual conference continues with the user. For speed, evaluate acceleration compatible with the machine in separate comparison. People errors and paper distinctions also remain open; the choice of C does not solve them automatically.

The textual evidence is in the [ Comparison report](docs/research/ta54/REPORT.md), with human evaluations, results, manifesto and portable hashes. Images, videos and weights remain outside the Git. The review of the first frame originates from the separate pilot, indicated in the report. Publication of the PR still pending.

Optimization experiments are a later delivery and do not change the C configuration chosen in this comparison. Its revision remains incomplete.

<a name="classificação-de-times-por-cor-de-uniforme-ta-57"></a>

## Team classification by kit color (TA-57)

`src/team_classifier.py` assigns `team_id` (`1` or `2`) to every player screened from the color of the shirt, keeping `team_id = null` for referee (`referee`) and ball (`ball` / `sports ball`). The default parameters are in the `team` section of `src/config.py` (`TeamConfig`) and `configs/pipeline.default.json`.

**How it works:**
- **Cut off the shirt (`extract_jersey_crop`):** cut the trunk band between `20%` and `50%` from the height of the box, discarding `20%` on each side edge to reduce pixels of grass, shorts and kick.
- **Representative color in HSV circular (`extract_color_feature`):** converts the BGR cut to HSV and projects each pixel into `[s·cos(2πH/180), s·sin(2πH/180), value_weight·v]`, using the median per component. The sine and cosine avoid a discontinuity at the red hue boundary (`0°/360°`). Saturation weighting reduces hue noise in black and white kits. `value_weight=0.6` preserves light–dark contrast while reducing sensitivity to shadows.
- **Robust 2-means clustering in NumPy (`fit_two_means`):** implements deterministic 2-means (farthest-pair initialization plus k-means restarts with a fixed seed) directly in NumPy, without adding `scikit-learn` to the project dependencies nor to the CI. It is an iterative rejection of tiny groups of *outliers* of color with fraction below `min_cluster_fraction=0.2` (e.g. goalkeeper or living color vest detected as `person` in `yolo26n.pt`), preventing a single *outlier* from stealing one of the two groups and joining the two teams in the same `team_id`.
- **Separation validation, fixed mapping, and stability by `tracker_id` (`TeamClassifier`):** The classifier collects only `CONFIRMED` tracks during the initial window (`fit_frames=30`, `min_samples_to_fit=10`). It freezes the centroids only when each cluster meets the minimum fraction (`min_cluster_fraction=0.2`) and the centroids meet the minimum separation in circular HSV (`min_centroid_distance=0.15`). If the initial window contains only one team, such as during a replay or close-up, the classifier records `fit_warning` and uses a sliding window until both teams appear. If the clip ends without valid separation, fitting fails with a warning (`fitted=false`, `fit_warning`, and a message on `stderr`). In online mode (`classify_track`/`classify_frame`), unlocked player tracks return `None` before fitting or when they lack a valid or provisional crop, and appear in `pending_tracks`. Only `resolve_track_teams()` assigns fallback team `1`, and it marks those tracks in `fallback_tracks`.

<a name="gerar-vídeo-anotado-com-cores-por-time"></a>

### Generate annotated video with colors per team

With the active inference environment, from `cv_pipeline`:

```bash
python src/team_classifier.py \
  --video "$HOME/Downloads/teste_partida.mp4" \
  --model "$HOME/.taticanalytics/models/yolo26n.pt" \
  --config configs/pipeline.default.json \
  --tracker botsort.yaml \
  --output output/ta57-teams-yolo26n.mp4 \
  --summary-json output/ta57-teams-yolo26n-summary.json
```

Use `--max-frames N` for quick inspections with slower models in CPU (e.g. `football-player-detection-v9.pt`). Annotated videos and abstracts stay in `output/` (out of Git).

<a name="conferência-visual-em-teste_partidamp4"></a>

### Visual review of `teste_partida.mp4`

Executed in 08/12/2026 with `botsort.yaml`, `imgsz=1280` and `configs/pipeline.default.json`:
- **Full clip (1,248 frames) with `yolo26n.pt`:** The model fit on 30 frames with confirmed tracks (467 samples, `trimmed_samples=0`, `centroid_distance=0.351`, `fit_warning=null`, `fallbacks=0`). It generated `output/ta57-teams-yolo26n.mp4` (116 confirmed `T1` tracks, 156 `T2` tracks, 10 ball tracks, and 293.2 s on CPU). In frames 16, 301, 601, 901, and 1,181, all outfield players with isolated boxes on the pitch had consistent assignments (`T1` Argentina, white/light blue, and `T2` Algeria, green). Team assignments did not swap during the clip. In frame 601, box `#1284` (`T2`) combines two players into one detection, a detection/tracking artifact. Goalkeepers (`#3`, `#543`, `#879`), referees (`#13`, `#32`, `#1016`, `#1542`, `#2041`), and people or vests on the touchline receive `T1`/`T2` with `yolo26n.pt`, as detailed in the limitations below.
- **Sample 60 frames with `football-player-detection-v9.pt`:** previously checked (model adjusted to 30 tables, 647 samples, `10 T1`, `13 T2`, `2 referee`, `1 ball`), with correct separation of the 20 line players in the 16 and 46 tables and flagship labeled as `referee` (`REF #21`) leaving with `team_id = null`.

<a name="integração-com-a-exportação-ligada-na-ta-63"></a>

### Integration with export (connected to TA-63)

The connection of the time classifier with the production export orchestrator is integrated into `src/pipeline.py` ([End-to-end pipeline (TA-63)](#end-to-end-pipeline-ta-63)) using the batch path below. Compatibility with the v1 contract is also covered by unit test (`test_excludes_goalkeeper_referee_and_ball_from_fit_and_enforces_contract`).

By integrating `TeamClassifier` into the generation of `tracking.json`:
- **Batch Path (recommended):** call `collect_fit_frame` and `observe_track` in the tracking step, then `finalize_fit()` and `locked = resolve_track_teams()`. For each observation (before applying export rules), pass `team_id = locked.get(tid, 1)` when `is_team_entity(class_name, entity_type)` is true, and `team_id = None` for `referee` and `ball`.
- **Online Path:** call `collect_fit_frame` followed by `classify_frame` per frame. While the model does not adjust or the track is still provisional/uncut valid, `classify_frame` returns `None` to that player (and includes `tracker_id` in `pending_tracks`) instead of issuing provisional `1` that would switch to `2` later; the caller must queue those frames up to `is_fitted` (and at the end of the video call `finalize_fit()` + `resolve_track_teams()`, which guarantees `1` or `2` in the final result and records any *fallback* in `fallback_tracks`).
- **Do not use `summary.tracks[].team_id` for frame-by-frame export:** this summary uses the majority class of the track and returns `None` on mostly `referee` tracks that had isolated frames classified as `player`, which would violate the exporter's contract.

<a name="limitações-conhecidas"></a>

### Known limitations

- **Goalkeepers and color outliers:** Goalkeepers and people in vests can have colors unlike outfield players. The classifier excludes explicit `goalkeeper` detections from fitting. With `yolo26n.pt` (`person`), iterative trimming targets groups below `min_cluster_fraction=0.2` with up to 40% cumulative trimming. This safeguard depends on the **fraction of samples** in the window. Outliers of the same color with fraction `>= 0.2` (e.g. matching vests or a sparse scene with `4 + 4 + 2` people) can survive trimming, merge both teams into one `team_id`, and produce no `fit_warning`. A single team accompanied by `>= 20%` matching vests can produce a team-versus-vests split without waiting for a second team. If a goalkeeper is exported as `player`, the nearest centroid assigns `1` or `2` because the contract requires one of those IDs for every `player`. In `teste_partida.mp4`, the Argentine goalkeeper in yellow (`#543`, frame 301) received `T2`.
- **Initial window with one team or similar kits:** 2-means in circular HSV requires minimum contrast (`min_centroid_distance=0.15`) and a minimum fraction per cluster (`min_cluster_fraction=0.2`). If the initial window shows only one team or a minority team with fewer than 20% of the samples, the classifier waits to avoid freezing a false split. If this persists throughout the clip, it emits `fit_warning` and falls back to `team_id = 1` for all tracks (`fitted=false`). A threshold of `0.15` rejects low-contrast pairs such as **white vs. light gray** and **black vs. dark gray** (distance about `0.118`), triggering the fallback warning. The same team split between **sun and shade** can exceed the threshold (e.g. white `0.188`, green `0.259`) and be incorrectly split without a warning. Heavily striped or multicolored kits can also confuse color-only clustering. TA-57 mentions visual embeddings such as SigLIP as a possible future improvement.
- **Canonical order between clips:** the sorting of centroids along the axis of greater separation makes `team_id = 1` vs `2` deterministic within the same clip (regardless of the order of samples), but does not identify the home or away team. Two distinct clips of the same match (e.g., under a change of illumination that alters the dominant axis) can reverse who receives `1` and who receives `2`.
- **Fallback (`team_id = 1`):** when the model cannot adjust or a player track never produces valid clipping, the player receives `team_id = 1` to maintain compliance with the v1 contract, but is explicitly marked in `TeamClassifier.fallback_tracks` and `TrackTeamStats.team_fallback = true`.
- **Shadow and illumination:** space HSV reduces the lighting effect compared to RGB, but strong stage shadows, reflexes and *motion blur* in fast camera spins alter luminosity (`V`) and compress saturation (`S`), which can affect short trails observed only in the shadow.
- **Referees and people outside the pitch:** `referee` and `ball` always receive `team_id = null`. The COCO detector (`yolo26n.pt`) labels people as `person`, so referees, assistant referees, coaching staff, and spectators can receive `1` or `2` without TA-108 pitch filtering and role-specific classification. Even with `football-player-detection-v9.pt`, the detector labeled the referee in the center circle (`#14`) as `player`, and the classifier assigned `T2`.

<a name="resultados-ponta-a-ponta-e-padrão-de-modelos-ta-63"></a>

## End-to-end and standard model results (TA-63)

The end-to-end pipeline was executed in the Kaggle (GPU T4 x2) on the official clip `teste_partida.mp4` (1,248 frames, 30 fps, 41.6 s) in two configurations, both approved in the `validate_output.py` and Java Core with the rules of the season (speed limit of **40 km/h** also for the ball, possession with radius of 2.0 m, confirmation of 0.3 s and absence tolerance of 0.2 s):

> The numbers below were measured before the rule of absence and occlusion of TA-60 (#189) and were not measured again with the current code.

| Configuration | Models | Ball coverage | Total possession (Java Core) | Validation |
| --- | --- | --- | --- | --- |
| **A (confirmed standard)** | `football-player-detection-v9.pt` + `football-ball-detection-v2.pt` | **62.02%** (774 / 1,248 frames) | **10.300 s** (Team 1: 2.232 s; Team 2: 8.068 s) | Passed (`validate_output.py` + Java Core) |
| **B (baseline)** | `yolo26n.pt` | 3.37% | 0.000 s | Passed (`validate_output.py` + Java Core) |

- **Confirmed Standard:** configuration **A (`football v9` + `bola v2`)** is the standard of the CV pipeline.
- **Ball speed limit:** has gone from 40 to 100 km/h in TA-129 (below).

<a name="limite-de-velocidade-da-bola-100-kmh-ta-129"></a>

### Ball speed limit: 100 km/h (TA-129)

Only the ball has changed; players and referees continue in 40 km/h. The value stays in `export.max_ball_speed_kmh`. The rule runs in export, over all frames, including batch reads with `--resume`: resume does not mix limits, and the applied value appears in `export_rules.max_ball_speed_kmh` of the summary. Java Core has no speed limit and loads the ball above 40 km/h like any other.

Reapplication to batches of two clips (the 40 km/h the JSON reproduces the original):

|  | `teste_partida` (1,248 frames) | Norway x France (1,767 frames) |
| --- | --- | --- |
| Tables with ball, 40 → 100 km/h | 774 (62.0%) → 908 (72.8%) | 1,115 (63.1%) → 1,288 (72.9%) |
| Assigned possession (Java Core) | 10.17 s → 11.53 s | 13.07 s → 13.76 s |
| 1 team parcel | 60.7% → 58.9% | 61.8% → 63.5% |
| Team swaps | 4 → 4 | 3 → 3 |
| False in positions maintained at 40 (sample) | 12/150 = 8.0% | 31/150 = 20.7% |
| False between 40 and 70 km/h | 2/105 | 0/144 |
| False between 70 and 100 km/h | 1/29 | 0/29 |
| False between 100 and 130 km/h (continue off) | 3/14 | 0/9 |

“False positive” is a position that is not the ball. At 70 km/h, the gain in true ball detections would be less than 90% of the gain at 130 km/h. At 100 km/h, the gain is 10.4 and 9.8 percentage points of frames, respectively.

Audit limits:

- only two clips, about 100 s in total;
- a single evaluator, by visual inspection, without second conference, and the ball has few pixels;
- in the game 1 (`teste_partida`) the result is not a blind evaluation: the first past missed boots, and the review of these cases was made already knowing the group of each.

The higher limit does not remove the false ones that already passed to 40 km/h: in the clip Norway x France, 218 exported positions are stopped objects (reserve ball and marks on the pitch), both the 40 and the 100 km/h.

<a name="ausência-e-oclusão--ta-60"></a>

## Absence and occlusion — TA-60

Insulated tracking (`track_video.py`) and the complete pipeline (`main.py --output`) use the same identity control. A person detected in the current frame can keep his track; a person missing does not generate a position in the JSON. There is no repeat or interpolation filling. Equal coordinates in two frames with real detections are allowed: the player may be stopped.

The recommended configuration is:

```json
{"tracking": {"max_lost_seconds": 2.0, "min_confirmed_frames": 3}}
```

The limit is `N = ceil(max_lost_seconds × FPS)`: 50, 60 and 120 frames to 25, 30 and 60 FPS. Up to N missing frames maintain the identity; in the first missing frame that exceeds N, the trail is closed in the first absence. The old format `{"tracking": {"max_lost_frames": 30}}` keeps exactly the limit in frames. Configure both fields, provide `null`, negative values, non-finite or invalid types generates error. Without a limit field, the default is 2 s.

If the tracker returns the ID from a closed track again, the pipeline allocates another identity, restarts the confirmation and separates the team evidence. The rule applies to players and referees. The ball retains the ID 0 and only appears when observed. There is no reidentification: the same physical player can appear on several tracks, each with partial statistics.

Missing calibration alone does not close a visual identity. Person detections still feed the tracker, but uncalibrated frames contain no entities in the metric JSON. Without calibration, the pipeline cannot reject people outside the pitch geometrically, so the observation summary can include those tracks. Later filtering by speed, track length, or player limit does not feed back into identity tracking.

The `lifecycle` report in `--summary-json` separates observed and exported identities (the latter are available in the full pipeline), tracks closed due to absence, reappearances of closed IDs, and track breaks on resume. Each track reports its first and last frame, observation count, observed time, and the duration between first and last observations. More than 22 player identities or one referee identity produces a warning and still permits export. The count accumulates over time as people leave the frame. The evaluation should distinguish this from excessive tracker fragmentation.

Checkpoints are 3 version and store compact events per frame. Previous versions require a new `--work-dir`, as well as folders created before `detection.agnostic_nms` exists or with another value of this option. In the partial resume, the tracker restarts and the new IDs are above all previous identities. `restart_frames` and `restart_open_tracks` identify this break; it does not count as closure by absence. Resuming an already complete run replicates batch diagnosis.

Specific tests: `python -m unittest discover -s tests -p test_track_lifecycle.py -v`. The report of actual execution, its inputs and limitations is in [ Validation of TA-60](docs/research/ta60-validation.md).
