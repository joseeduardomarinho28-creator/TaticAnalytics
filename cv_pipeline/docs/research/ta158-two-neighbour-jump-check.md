# TA-158: Two-neighbour jump check measurement

Isolated evaluation of replacing the last-exported-position speed check (TA-122) with an immediate two-neighbour check (`apply_export_rules(..., two_neighbour_jump_check=True)`). The flag defaults to `False` and is **not** enabled by default pending decision.

## Method

- **Inputs:** existing local checkpoint batches (no model, no GPU, `clamp_tolerance_metres=1.0`, `min_player_trail_frames=ExportConfig().min_player_trail_frames`, 30 fps):
  - `teste_partida` (Argentina vs Algeria, 1,248 frames)
  - `noruega` (Norway vs France, 1,767 frames)
- **Rule under test:** a person observation is omitted as `speed_jump` only when it exceeds `40 km/h` against **both** immediate neighbours (or its single neighbour at the first/last observation of a track). No producer-side smoothing was added.
- **Metrics:** recovered vs newly dropped player positions, classification into plausible (adjacent frame steps `<= 40 km/h`) vs step-jumps (at least one adjacent frame step `> 40 km/h`), trajectory gaps, raw and 0.2 s moving-average distance and max speed.

## Results (before vs after)

### `teste_partida` (1,248 frames)

| Metric | Before (TA-122) | After (two-neighbour) | Delta |
|---|---:|---:|---:|
| `speed_jump` (player) | 730 | 118 | -612 |
| `unconfirmed_start` (player) | 1 | 0 | -1 |
| Exported player observations | 24,065 | 24,678 | +613 (+617 recovered, -4 dropped) |
| Recovered: plausible / step > 40 km/h | — | 268 / 349 | 43.4% / 56.6% |
| Trajectory gaps | 566 | 237 | -329 (-58.1%) |
| Distance (raw, m) | 2,111.25 | 2,390.60 | +279.35 (+13.2%) |
| Distance (0.2 s MA, m) | 1,745.67 | 1,973.58 | +227.91 (+13.1%) |
| Max speed (raw, km/h) | 40.48 | 132.04 | +91.56 |
| Max speed (0.2 s MA, km/h) | 38.80 | 52.01 | +13.21 |
| Consecutive steps > 40 km/h | 5 | 350 | +345 |

### `noruega` (1,767 frames)

| Metric | Before (TA-122) | After (two-neighbour) | Delta |
|---|---:|---:|---:|
| `speed_jump` (player) | 118 | 23 | -95 |
| `unconfirmed_start` (player) | 0 | 0 | 0 |
| Exported player observations | 13,416 | 13,501 | +85 (+97 recovered, -12 dropped) |
| Recovered: plausible / step > 40 km/h | — | 25 / 72 | 25.8% / 74.2% |
| Trajectory gaps | 898 | 823 | -75 (-8.4%) |
| Distance (raw, m) | 1,201.05 | 1,248.81 | +47.76 (+4.0%) |
| Distance (0.2 s MA, m) | 889.84 | 922.58 | +32.74 (+3.7%) |
| Max speed (raw, km/h) | 40.60 | 81.90 | +41.30 |
| Max speed (0.2 s MA, km/h) | 39.53 | 61.12 | +21.59 |
| Consecutive steps > 40 km/h | 2 | 74 | +72 |

## Visual sample

![TA-158 visual sample](ta158-two-neighbour-sample.png)

## Takeaways

- The pure two-neighbour check recovers genuine running positions (268 in `teste_partida`, 25 in `noruega`) and cuts gaps substantially (-58.1% / -8.4%).
- However, the majority of recovered points (56.6% in `teste_partida`, 74.2% in `noruega`) sit on consecutive-frame step discontinuities (`> 40 km/h`) where two shifted segments agree internally with their own neighbours. Those inflate max speed to 82–132 km/h raw (52–61 km/h after 0.2 s smoothing) and would trigger `physical.speed` errors in `validate_output.py`.
- Decision pending: keep `two_neighbour_jump_check=False` as default until José Eduardo reviews these numbers.
