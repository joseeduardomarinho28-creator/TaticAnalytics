# Pitch Region Coverage Report (TA-188)

`cv_pipeline/scripts/report_pitch_coverage.py` (backed by `cv_pipeline/src/pitch_coverage.py`) reads an already processed clip's checkpoint batches (`work/batches/batch_*.json`), runs `apply_export_rules` on the confirmed tracks, and reports where on the pitch players and the ball are detected, exported, dropped, or missing.

## Why region-level coverage matters

A single clip-wide average hides spatial blind spots. In broadcast footage, players on the far touchline or near the edges of the frame are smaller, more occluded, or frequently outside the camera's field of view. Breaking coverage down by pitch region shows where the pipeline actually produces tracks and where gaps occur.

## Region definitions

The pitch is divided into a configurable rectangular grid (default: **3 thirds along pitch length `x`** x **2 sides along pitch width `y`** on the official `105 x 68 m` pitch from `field_model.py`):

- **Length (`x`, `0..105 m`):**
  - `left_third`: `[0, 35)`
  - `middle_third`: `[35, 70)`
  - `right_third`: `[70, 105]`
- **Width (`y`, `0..68 m`):**
  - In the CV/Java v1 coordinate contract (`field_model.py`), `(0, 0)` is the top-left corner as seen by the main camera, `x` increases to the right, and `y` increases downward.
  - With the default `--near-side bottom`, `y in [0, 34)` is **`far`** (top of the image, far touchline) and `y in [34, 68]` is **`near`** (bottom of the image, near touchline).
  - Use `--near-side top` if a clip's calibration is oriented the opposite way. Near/far always depends on the clip's calibration orientation.
- **Outside pitch:** coordinates outside `[0, pitch_length] x [0, pitch_width]` or non-finite values are reported separately under `outside_pitch` rather than forced into a pitch bin.

The grid can be changed with `--x-bins`, `--y-bins`, `--pitch-length`, and `--pitch-width`.

## Metric definitions and reconciliation

1. **Class reconciliation (`detections` vs `exported + dropped`):**
   - `detections` counts observations using the **original** track class saved in the batch.
   - `exported` and `dropped_by_reason` use the **stabilised** class after `apply_export_rules` majority voting (`export_rules._stable_types`, where each person track takes its majority class across the sequence, tie -> `player`).
   - The report exposes `reclassified_from_player` (original `player` -> stabilised `referee`) and `reclassified_to_player` (original `referee` -> stabilised `player`) per region so the counts reconcile exactly:
     `detections - reclassified_from_player + reclassified_to_player == exported + dropped_total`.
2. **Denominators:**
   - **Regional shares (`detection_share`, `exported_share`):** divide by the **in-pitch** totals (`players_detected_in_pitch`, `players_exported_in_pitch`), excluding `outside_pitch`. Overall totals (in-pitch, outside-pitch, and combined) are reported explicitly under `totals`.
   - **Per-frame averages (`detections_per_calibrated_frame`, `exported_per_calibrated_frame`):** divide by all calibrated frames in the clip (and are `null` / `no data` for `no_data` regions).

## Honesty about "no data" and limits

1. **Uncalibrated frames and regions with no player recorded (`no data` vs zero):**
   - Frames where `calibrated` is `false` have no reliable pitch coordinates. They are reported as `no data` (`null` in JSON), excluded from per-calibrated-frame denominators, listed under `frames.no_data_stretches`, and **break** per-region stretches without exported players.
   - If a clip has zero calibrated frames, every region metric is `null` / `no data`, never `0`.
   - If a region has **zero raw player detections, zero exported players, zero referee-to-player promotions, and zero player discards across the entire clip** (for example `right_third_far` in `teste_partida`), its player metrics have `status: "no_data"`, `null` averages and stretches, and Markdown `no data (no player recorded)`. Ball counts for that region are kept independent. If a referee observation in an otherwise empty region is promoted to `player` and then discarded by export rules, the region is kept as `calibrated_data` so its promotion and discard counts are not lost and every region still reconciles with the clip totals.
2. **Camera visibility is not distinguishable from saved batches:**
   - Checkpoint `batch_*.json` files store per-track `(x_metres, y_metres)` coordinates and a frame-level `calibrated` flag, but do **not** store per-frame camera homographies or visible-pitch polygons.
   - Consequently, on any calibrated frame without an exported player in a region (including regions that had detections on other frames), visibility is unknown: the region may be outside the camera's field of view, empty of players, missed by the detector, or filtered out by export rules.
3. **No ground truth:**
   - There is no ground truth of how many players were truly in each region. The report provides counts, in-pitch shares, per-calibrated-frame averages, export discard counts by reason, and stretches without exported players — **not** accuracy or recall.
4. **Input validation and missing batches:**
   - All resolved batch paths must stay inside the authorized input directory (symlinks escaping the input directory are rejected).
   - Metadata auto-detection (`tracking.json` for `frame_rate`) only reads directly inside the root directory explicitly passed by the user, never parent directories.
   - Duplicate `frame_index` values and corrupt/malformed batch JSON files abort with the file path and reason.
   - Missing frame ranges (for example, a missing `batch_*.json` file) are reported explicitly under `frames.missing_frame_gaps` and `frames.missing_frame_count`.

## How to run

Pass a run directory (which resolves `work/batches` and reads `tracking.json` inside that directory for `frame_rate` when `--fps` is omitted):

```bash
python cv_pipeline/scripts/report_pitch_coverage.py \
  ~/.taticanalytics/outputs/ta130/kaggle-run/agnostic \
  --clip-name teste_partida \
  --json-out /tmp/teste_partida_coverage.json \
  --md-out /tmp/teste_partida_coverage.md
```

Or pass a `batches` directory directly (provide `--fps` if the clip is not 30 fps):

```bash
python cv_pipeline/scripts/report_pitch_coverage.py \
  ~/.taticanalytics/outputs/noruega/analise/base/work/batches \
  --fps 29.075 \
  --clip-name noruega \
  --format json
```

Useful options:
- `--x-bins 3 --y-bins 2`: configure the grid resolution.
- `--near-side bottom|top`: set which `y` edge is closer to the camera.
- `--fps 30.0`: override frame rate used to convert stretch lengths to seconds and evaluate export speed rules.
- `--json-out PATH` / `--md-out PATH`: save machine-readable JSON and human-readable Markdown reports.
