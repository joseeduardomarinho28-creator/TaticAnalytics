# TA-158: Two-neighbour jump check measurement

Isolated evaluation of replacing the last-exported-position speed check (TA-122) with an immediate two-neighbour check (`apply_export_rules(..., two_neighbour_jump_check=True)`). The flag defaults to `False` and is **not** enabled by default pending decision.

## Method

- **Reproducible script:** [`cv_pipeline/scripts/measure_two_neighbour.py`](../../scripts/measure_two_neighbour.py). Run:
  ```bash
  python cv_pipeline/scripts/measure_two_neighbour.py ~/.taticanalytics/outputs/ta130/kaggle-run/agnostic/work/batches
  python cv_pipeline/scripts/measure_two_neighbour.py ~/.taticanalytics/outputs/noruega/analise/base/work/batches
  ```
- **Inputs:** existing local checkpoint batches (no model, no GPU, confirmed tracks only, synthetic `team_id=1`, `require_player_teams=False`, `clamp_tolerance_metres=1.0`, `min_player_trail_frames=ExportConfig().min_player_trail_frames`, 30 fps, unrounded `x_metres`/`y_metres` as returned by `apply_export_rules`):
  - `teste_partida` (Argentina vs Algeria, 1,248 frames, `~/.taticanalytics/outputs/ta130/kaggle-run/agnostic/work/batches`)
  - `noruega` (Norway vs France, 1,767 frames, `~/.taticanalytics/outputs/noruega/analise/base/work/batches`)
- **Rule under test:** a person observation is omitted as `speed_jump` only when it exceeds `40 km/h` against **both** immediate neighbours (or its single neighbour at the first/last observation of a track), iterated monotonically with the per-frame player cap (`MAX_PLAYERS_PER_FRAME`) until fixed point. No producer-side smoothing was added.
- **Exact metric definitions:**
  - **Kinematically plausible vs step > 40 km/h:** a recovered point is counted as *kinematically plausible* when every adjacent exported frame (`f - 1`, `f + 1`) of the same player implies `<= 40 km/h`; otherwise it is counted as `step > 40 km/h`. There is no ground truth, so plausible points are not claimed to be real running.
  - **Trajectory gaps:** total count of frame-index discontinuities `f_{i+1} != f_i + 1` across all exported player tracks (summed per track after `min_player_trail_frames` and `player_limit`).
  - **Raw distance and raw max speed:** computed strictly between consecutive exported frames (`f_{i+1} == f_i + 1`) within each contiguous segment, with `speed_kmh = hypot(dx, dy) * 30.0 * 3.6`.
  - **0.2 s MA distance and max speed:** centered 7-frame moving average with symmetric edge-shrinking (`half = min(3, i, n - 1 - i)`) applied per contiguous segment, then summed/maxed over consecutive frames.
  - **Sensitivity notes:** (a) the script passes detector confidence only for `player` detections, so referees reclassified as players at frames 26 and 1318 rank at `0.0` and yield to player 23 (passing the original non-ball confidence instead gives `897 -> 823` gaps on `noruega`); (b) cutting each end independently with that original non-ball confidence gives `696.37 -> 738.73 m` for the 0.2 s MA on `noruega`.

## Results (before vs after)

### `teste_partida` (1,248 frames)

| Metric | Before (TA-122) | After (two-neighbour) | Delta |
|---|---:|---:|---:|
| `speed_jump` (player) | 730 | 118 | -612 |
| `unconfirmed_start` (player) | 1 | 0 | -1 |
| Exported player observations | 24,065 | 24,678 | +613 (+617 recovered, -4 dropped) |
| Recovered: kinematically plausible / step > 40 km/h | — | 268 / 349 | 43.4% / 56.6% |
| Trajectory gaps | 566 | 237 | -329 (-58.1%) |
| Distance (raw, m) | 2,111.25 | 2,390.60 | +279.35 (+13.2%) |
| Distance (0.2 s MA, m) | 1,745.67 | 1,973.58 | +227.91 (+13.1%) |
| Max speed (raw, consecutive frames, km/h) | 40.48 | 132.04 | +91.56 |
| Max speed (0.2 s MA, km/h) | 38.80 | 52.01 | +13.21 |
| Consecutive steps > 40 km/h | 5 | 350 | +345 |

### `noruega` (1,767 frames)

| Metric | Before (TA-122) | After (two-neighbour) | Delta |
|---|---:|---:|---:|
| `speed_jump` (player) | 118 | 23 | -95 |
| `unconfirmed_start` (player) | 0 | 0 | 0 |
| Exported player observations | 13,416 | 13,502 | +86 (+97 recovered, -11 dropped) |
| Recovered: kinematically plausible / step > 40 km/h | — | 25 / 72 | 25.8% / 74.2% |
| Trajectory gaps | 898 | 824 | -74 (-8.2%) |
| Distance (raw, m) | 1,201.05 | 1,248.81 | +47.76 (+4.0%) |
| Distance (0.2 s MA, m) | 889.84 | 922.58 | +32.74 (+3.7%) |
| Max speed (raw, consecutive frames, km/h) | 40.60 | 81.90 | +41.30 |
| Max speed (0.2 s MA, km/h) | 39.53 | 61.12 | +21.59 |
| Consecutive steps > 40 km/h | 2 | 74 | +72 |

## Visual sample

![TA-158 visual sample](ta158-two-neighbour-sample.png)

## Takeaways

- The pure two-neighbour check recovers kinematically plausible points (268 in `teste_partida`, 25 in `noruega`) and cuts gaps (-58.1% / -8.2%).
- However, the majority of recovered points (56.6% in `teste_partida`, 74.2% in `noruega`) sit on consecutive-frame step discontinuities (`> 40 km/h`) where two shifted segments agree internally with their own neighbours. Those inflate raw consecutive-frame max speed to 82–132 km/h (52–61 km/h after 0.2 s smoothing) and would trigger `physical.speed` errors in `validate_output.py`.
- Decision pending: keep `two_neighbour_jump_check=False` as default until José Eduardo reviews these numbers.
