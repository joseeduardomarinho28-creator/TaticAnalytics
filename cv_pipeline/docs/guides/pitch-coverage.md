# Pitch Region Coverage Report (TA-188)

`cv_pipeline/scripts/report_pitch_coverage.py` (backed by `cv_pipeline/src/pitch_coverage.py`) reads an already processed clip's checkpoint batches (`work/batches/batch_*.json`), runs `apply_export_rules` on the confirmed tracks, and reports where on the pitch players and the ball are detected, exported, dropped, or missing.

## Why region-level coverage matters

A single clip-wide average hides spatial blind spots. In broadcast footage, players on the far touchline or near the edges of the frame are smaller, more occluded, or frequently outside the camera's field of view. Breaking coverage down by pitch region shows where the pipeline actually produces tracks and where gaps occur.

## Region definitions

The pitch is divided into a configurable rectangular grid (default: **3 thirds along pitch length `x`** × **2 sides along pitch width `y`** on the official `105 × 68 m` pitch from `field_model.py`):

- **Length (`x`, `0..105 m`):**
  - `left_third`: `[0, 35)`
  - `middle_third`: `[35, 70)`
  - `right_third`: `[70, 105]`
- **Width (`y`, `0..68 m`):**
  - In the CV/Java v1 coordinate contract (`field_model.py`), `(0, 0)` is the top-left corner as seen by the main camera, `x` increases to the right, and `y` increases downward.
  - With the default `--near-side bottom`, `y ∈ [0, 34)` is **`far`** (top of the image, far touchline) and `y ∈ [34, 68]` is **`near`** (bottom of the image, near touchline).
  - Use `--near-side top` if a clip's calibration is oriented the opposite way. Near/far always depends on the clip's calibration orientation.
- **Outside pitch:** coordinates outside `[0, pitch_length] × [0, pitch_width]` or non-finite values are reported separately under `outside_pitch` rather than forced into a pitch bin.

The grid can be changed with `--x-bins`, `--y-bins`, `--pitch-length`, and `--pitch-width`.

## Honesty about "no data" and limits

1. **Uncalibrated frames (`no data` vs zero):**
   - Frames where `calibrated` is `false` have no reliable pitch coordinates. They are reported as `no data` (`null` in JSON) and excluded from per-calibrated-frame denominators.
   - If a clip has zero calibrated frames, every region metric is `null` / `no data`, never `0`.
   - Uncalibrated frames are reported separately under `frames.no_data_stretches` and **break** per-region uncovered stretches rather than being merged into "0 exported players" runs.
2. **Camera visibility is not distinguishable from saved batches:**
   - Checkpoint `batch_*.json` files store per-track `(x_metres, y_metres)` coordinates and a frame-level `calibrated` flag, but do **not** store per-frame camera homographies or visible-pitch polygons.
   - Consequently, on a calibrated frame where a region has `0` detections, this tool **cannot distinguish** between (a) the region being outside the camera's field of view, (b) no players being in that region, and (c) the detector missing players there.
3. **No ground truth:**
   - There is no ground truth of how many players were truly in each region. The report provides raw counts, shares of total detections/exports, per-calibrated-frame averages, export discard counts by reason, and uncovered stretches — **not** accuracy or recall.

## How to run

```bash
python cv_pipeline/scripts/report_pitch_coverage.py \
  ~/.taticanalytics/outputs/ta130/kaggle-run/agnostic/work/batches \
  --clip-name teste_partida \
  --json-out /tmp/teste_partida_coverage.json \
  --md-out /tmp/teste_partida_coverage.md
```

You can also pass a run directory that contains `work/batches` (the script resolves `work/batches` automatically and reads `match_info.frame_rate` from `tracking.json` when `--fps` is omitted):

```bash
python cv_pipeline/scripts/report_pitch_coverage.py \
  ~/.taticanalytics/outputs/noruega/analise/base \
  --clip-name noruega \
  --format json
```

Useful options:
- `--x-bins 3 --y-bins 2`: configure the grid resolution.
- `--near-side bottom|top`: set which `y` edge is closer to the camera.
- `--fps 30.0`: override frame rate used to convert stretch lengths to seconds and evaluate export speed rules.
- `--json-out PATH` / `--md-out PATH`: save machine-readable JSON and human-readable Markdown reports.
