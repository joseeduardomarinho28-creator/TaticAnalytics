# TA-195 — Observed vs. Estimated Positions in `cv_pipeline`

**Status:** Research complete (no production code or contract changes)  
**Scope:** `cv_pipeline` (Python), `java_core` (Java reader & metrics), `docs/reference/tracking-json-v1.md`  
**Related issues:** TA-183 (UI measured vs. estimated), TA-160 (tracking JSON v2), TA-188 (`pitch_coverage.py`)

## Executive summary

1. **Presence is strictly observed, but exported coordinates are not raw detections:**
   - **Presence (in-frame association):** Every exported player, referee, and ball position in `tracking.json` v1 is tied to a detection associated in that exact frame. Lost/unmatched tracker states, missed ball frames, and uncalibrated frames are **omitted** — never interpolated, carried over, or emitted as unmatched coasting predictions (`0` interpolated/carried-over positions on both clips).
   - **Coordinate provenance (filtered & projected):** In Ultralytics BoT-SORT (`BOTrack`, pinned `ultralytics==8.4.163`), the emitted box for a matched person track is the **Kalman-corrected** box (not the raw YOLO box). Furthermore, on moving-camera clips (`noruega`), **98.22%** of exported player positions are projected through an **estimated/propagated homography** rather than a direct hand-clicked keyframe, while **65.0%** of `noruega` frames (`1,149 / 1,767`) have no reliable calibration and are omitted.
   - **Boundary clamping (approximate proxy):** Detections projected within `margin_metres` (`1.0 m`) outside `[0, 105] x [0, 68]` are snapped to the pitch edge by `pitch_filter.py`. Using the exact-edge coordinate proxy on production `tracking.json`, this affects **0.75%** of player positions on `teste_partida` (`181 / 24,065`) and **0.54%** on `noruega` (`73 / 13,436`; **10.33%** of ball positions, `44 / 426`).
2. **No reprocessing is needed** to know that all v1 exported entities have observed presence, or to re-export from existing `work/batches/` (`~0.9–1.5 s` in the recorded `summary.json` runs vs. `20–29 min` for tracking on Kaggle GPU).
3. **Recommendation: (c) holds only for a strict presence boolean (`observed` yes/no per frame).**
   - For the narrow question *"are there any interpolated, carried-over, or unmatched-prediction positions in `tracking.json` v1?"*, the answer is **no** (`0%`). Shipping a breaking v2 `observed` boolean today would emit `observed: true` on 100% of entities; for TA-183, the light version (general notice + TA-188 coverage report) is enough for presence/coverage transparency.
   - **Important caveats before deciding on TA-183 / TA-160:** Recommendation (c) does **not** cover **coordinate quality** (Kalman tracker filtering, propagated homography on 98.22% of `noruega` player positions, or calibration confidence). Exposing a quality/confidence signal (e.g., `calibration_source` or calibration/detection confidence) is a separate design question from `observed` vs. `estimated` presence and may still be worth considering in TA-160.

---

## 1. Pipeline provenance map (`file:line`)

Every stage in `cv_pipeline/src/` that touches entity positions or frame presence was audited:

| Stage / Module | File & lines | What it does | Exported position status |
| --- | --- | --- | --- |
| Person detection + BoT-SORT tracking | `pipeline.py:307-330`, `track_video.py:481-595, 622-732` | Runs Ultralytics `person_det.track(..., persist=True, tracker="botsort.yaml")` with `_PreTrackerPitchHook` filtering off-pitch boxes before association. In Ultralytics `BOTrack` (8.4.163), only tracks matched to a detection in the current frame are returned; `lost_stracks` are omitted. However, the returned box is **Kalman-corrected** (tracker-filtered), not the raw detector box. | **Presence observed** (matched in-frame; lost tracks **omitted**); **coordinate Kalman-corrected** |
| Track lifecycle (TA-60) | `track_lifecycle.py:11-61` | Segments raw tracker IDs after `> max_lost_frames` absence and prevents ID resurrection. Receives only matched observations from `extract_tracks`. | **Presence observed** (absent frames **omitted**) |
| Dedicated ball detection (TA-56) | `ball_detector.py:1-5, 103-189`, `pipeline.py:332-344` | Single-frame tiled YOLO inference + `select_ball`. No tracker, Kalman filter, memory, or interpolation. | **Observed** (missed frames **omitted**) |
| Possession timeline helper (TA-128) | `possession_timeline.py:1-92` | Post-export wrapper invoking `java_core` on `tracking.json` for video annotation. Does not generate or alter positions. (Inside `java_core`, `PossessionStrategy` holds possession *state* up to `0.2 s` across missing-ball gaps without inventing ball positions.) | N/A (consumer only) |
| Pitch calibration & camera motion (TA-58, TA-59, TA-109) | `calibration.py:77-100`, `camera_motion.py:1-14, 114-173`, `ground_flow.py:1-6`, `validate_calibration.py:1-12` | Direct hand-clicked homography on keyframes; scenery-matched & time-blended homography on non-keyframes (`camera_motion.py`); experimental optical-flow propagation (`ground_flow.py`). Uncalibrated frames have `matrix = None` and never reuse a previous matrix. | **Projected via direct or propagated (estimated) homography**; uncalibrated frames **omitted** (`pipeline.py:347, 455-457`) |
| Pitch filter (TA-108) | `pitch_filter.py:15-19, 64-73`, `pipeline.py:348-358` | Projects pixel foot-point (people) or box centre (ball) to metres. Accepts points within `[-m, 105+m] x [-m, 68+m]` (`m = 1.0 m`) and **clamps** them to `[0, 105] x [0, 68]`; discards beyond `m`. | **Presence observed**; edge coordinates **boundary-clamped** |
| Team & class stabilisation (TA-57, TA-122) | `pipeline.py:428-448`, `export_rules.py:148-161, 265-294` | Locks one `team_id` per `track_id` (jersey clustering) and majority `entity_type` (`player` vs `referee`). Never alters `(x, y)` or fills gaps. Tracks without a valid team are omitted (`MISSING_TEAM`). | **Presence observed** (undetermined teams **omitted**) |
| Export rules (TA-122, TA-125, TA-129, TA-141, TA-158) | `export_rules.py:3-4, 101-234` | Strictly omission-only filters: `outside_field`, `missing_team`, `short_trail`, `speed_jump`, `stationary_ball`, `unconfirmed_start`, `player_limit`. Docstring: *"never moved, interpolated or invented."* | **Presence observed** (violations **omitted**) |
| JSON v1 exporter (TA-61) | `exporter.py:169-205, 279-313, 389-418` | Clamps coordinates within `clamp_tolerance_metres` (no-op when `pitch_filter.py` already clamped) and rounds `(x, y)` to 2 decimal places. | **Presence observed** (clamped/rounded) |

---

## 2. What the saved intermediate data carries (and what is lost)

| Artifact | Location / producer | Fields carried per entity/frame | What is lost here | Cost to keep |
| --- | --- | --- | --- | --- |
| Checkpoint batches (`batch_*.json`, schema v3) | `pipeline_checkpoint.py:28, 315-322`, `pipeline.py:368-388` | Per frame: `frame_index`, `calibrated`, `lifecycle` (`observed`, `expired`, `reopened`), `tracks[]`. Per track: `track_id`, `class_name`, `confidence`, `confirmed`, `x_metres`, `y_metres`, `color_feature`. | `ProjectedPosition.raw_x_metres`, `raw_y_metres`, `clamped`, and `anchor_px` (`pitch_filter.py:64-73`) are discarded before writing `batch_*.json`. That is why `summary.json` reports `export.clamped_coordinates: 0` even when `pitch_filter.py` clamped edge detections. | Negligible (4 extra scalar/pair fields per track in `pipeline.py:368-378`). |
| Camera calibration (`camera_calibration.json`) | `camera_motion.py:55`, `pipeline_checkpoint.py:130-149` | Per frame: `matrix_undistorted_pixel_to_metre`, `sources` (keyframe index, `matches`, `inliers`), `next_keyframe_weight`, `disagreement_metres`, `reason`. Present in `noruega/work/camera_motion/`, absent in `teste_partida/work/` (precomputed calibration input). | Nothing lost when cached in `work/camera_motion/`. | Already saved when running from keyframes. |
| Exported `tracking.json` (v1) | `exporter.py:225-232, 304-310` | Per frame: `frame_id`, `timestamp`, `entities[]`. Per entity: `id`, `type`, `team_id`, `x`, `y`. | `confidence`, `lifecycle`, `clamped`, `calibration` provenance, and original `tracker_id` (renumbered densely by `export_rules.py`). | Requires contract v2 (TA-160). |

---

## 3. Measurements on the two local clips

Entity counts, pitch-region breakdowns, and proxy shares were measured directly on the **production `tracking.json`** files with [`cv_pipeline/scripts/measure_observed_vs_estimated.py`](../../scripts/measure_observed_vs_estimated.py) (reusing `PitchGrid` from `cv_pipeline/src/pitch_coverage.py`). Authoritative metric totals (Section 3.5) were computed by running the **compiled `java_core`** on both production `tracking.json` files.

### Commands run

**1. Production `tracking.json` provenance & proxy script:**
```powershell
python cv_pipeline\scripts\measure_observed_vs_estimated.py --tracking-json "$env:USERPROFILE\.taticanalytics\outputs\ta130\kaggle-run\agnostic\tracking.json"
python cv_pipeline\scripts\measure_observed_vs_estimated.py --tracking-json "$env:USERPROFILE\.taticanalytics\outputs\noruega\analise\base\tracking.json" --camera-calibration "$env:USERPROFILE\.taticanalytics\outputs\noruega\analise\base\work\camera_motion\camera_calibration.json"
```

**2. Compiled `java_core` on both production `tracking.json` files (from repository root):**
```powershell
mvn -q -B -f java_core/pom.xml compile dependency:build-classpath "-Dmdep.outputFile=target/cp.txt"
$cp = "java_core\target\classes;" + (Get-Content -Raw java_core\target\cp.txt).Trim()
java -cp $cp cv_pipeline/java/JavaCoreMetrics.java "$env:USERPROFILE\.taticanalytics\outputs\ta130\kaggle-run\agnostic\tracking.json" "$env:USERPROFILE\.taticanalytics\outputs\noruega\analise\base\tracking.json"
```
(Uses the committed harness [`cv_pipeline/java/JavaCoreMetrics.java`](../../java/JavaCoreMetrics.java), which loads each file via `JsonFrameParser.parseUpload`, iterates all `Player` IDs, and sums `AnalyticsService.calculatePlayerStats` and `AnalyticsService.generatePlayerHeatmap`.)

### Proxy definitions (explicitly labelled as proxies, never ground truth)

- **Boundary-clamped proxy (approximate):** exported `x in {0.0, 105.0}` or `y in {0.0, 68.0}` (within `1e-9` m). This is an approximate reconstruction of `ProjectedPosition.clamped == True` because `tracking.json` rounds coordinates to 2 decimal places (`exporter.py:416-418`) — a raw unclamped coordinate in `[67.995, 68.0)` also rounds to `68.0`, slightly overcounting true clamping (e.g., `181` on rounded `tracking.json` vs. `176` on unrounded `batch_*.json` for `teste_partida`, and `73` vs. `71` for `noruega`).
- **Post-gap re-acquisition proxy:** exported player observation whose previous exported frame for the same ID was `> 1` frame earlier.
- **Propagated-homography provenance (exact on `noruega`):** frames in `camera_calibration.json` with a non-null matrix whose `sources` are not a direct self-keyframe (`keyframe == frame_index` and `matches == 0`).

### 3.1 Overall clip summary (production `tracking.json`)

| Metric | `teste_partida` (30.0 fps) | `noruega` (29.075 fps) |
| --- | ---: | ---: |
| Total frames | 1,248 (41.6 s) | 1,767 (60.8 s) |
| Calibrated / uncalibrated frames (from `summary.json`; `unknown` in script without `camera_calibration.json`) | 1,248 / 0 (0.0% uncal) | 618 / 1,149 (65.0% uncal) |
| Exported player positions (associated in-frame, Kalman-corrected) | **24,065 (100.0%)** | **13,436 (100.0%)** |
| Exported player positions (interpolated / carried over) | **0 (0.0%)** | **0 (0.0%)** |
| Exported ball positions (associated in-frame) | **774 (100.0%)** | **426 (100.0%)** |
| Exported ball positions (interpolated / carried over) | **0 (0.0%)** | **0 (0.0%)** |
| Player boundary-clamped (**proxy**) | 181 (0.75%) | 73 (0.54%) |
| Ball boundary-clamped (**proxy**) | 0 (0.00%) | 44 (10.33%) |
| Player post-gap re-acquisition (**proxy**) | 566 (2.35%) | 879 (6.54%) |
| Player projected via propagated homography | N/A (`camera_calibration.json` missing) | 13,197 (98.22%; 12 direct keyframes / 606 blended) |

### 3.2 By pitch region (`PitchGrid` 3x2 from `pitch_coverage.py`, production `tracking.json`)

| Region | `teste_partida` players (clamped **proxy**) | `noruega` players (clamped **proxy** / propagated) | `noruega` ball (clamped **proxy**) |
| --- | ---: | ---: | ---: |
| `left_third_far` | 4,649 (0) | 158 (0 / 138) | 16 (10) |
| `middle_third_far` | 1,841 (0) | 4,181 (0 / 4,110) | 86 (6) |
| `right_third_far` | 0 (0) | 2,278 (0 / 2,241) | 145 (28) |
| `left_third_near` | 10,397 (124) | 206 (0 / 188) | 1 (0) |
| `middle_third_near` | 7,081 (57) | 4,751 (73 / 4,680) | 38 (0) |
| `right_third_near` | 97 (0) | 1,862 (0 / 1,840) | 140 (0) |

All player clamping (**proxy**) occurs on the **near touchline** (`y = 68.0 m`); all ball clamping (**proxy**) on `noruega` occurs on the **far touchline** (`y = 0.0 m`).

### 3.3 By 10-second time stretch (production `tracking.json`)

| Stretch | `teste_partida` players (clamped **proxy**) | `noruega` players (clamped **proxy** / propagated) |
| --- | ---: | ---: |
| `0–10 s` | 5,817 (69) | 3,952 (0 / 3,930) |
| `10–20 s` | 5,835 (112) | 1,435 (0 / 1,392) |
| `20–30 s` | 5,735 (0) | 2,370 (65 / 2,326) |
| `30–40 s` | 5,718 (0) | 3,466 (8 / 3,422) |
| `40–50 s` | 960 (0) | 1,912 (0 / 1,869) |
| `50–60 s` | — | 280 (0 / 258) |
| `60–70 s` | — | 21 (0 / 0) |

### 3.4 Per-player concentration of boundary clamping (**proxy**)

- `teste_partida` (57 exported player IDs): only 5 IDs have any clamped (**proxy**) positions; top 3 are ID #1 (`69 / 581 = 11.88%`), ID #33 (`45 / 213 = 21.13%`), ID #26 (`43 / 282 = 15.25%`).
- `noruega` (32 exported player IDs): only 1 ID has clamped (**proxy**) positions — ID #4 (`73 / 604 = 12.09%`).

### 3.5 Impact on Java Core metrics (compiled `java_core` totals + Python proxy shares)

Authoritative clip totals below come from running the **compiled `java_core`** (`AnalyticsService`) on both production `tracking.json` files. The clamped and propagated percentage shares come from the Python approximation in `measure_observed_vs_estimated.py` (which sums smoothed step distances differently from `java_core`'s `DistanceSpeedStrategy` — e.g., `1,564.10 m` vs. Java's `1,746.19 m` on `teste_partida`, and `769.18 m` vs. Java's `914.61 m` on `noruega` — and is used only for relative share attribution, never as a substitute for Java totals).

| Metric | `teste_partida` (**real `java_core`**) | `teste_partida` interpolated / carried over | `teste_partida` touching clamped (**proxy, Python approx %**) | `noruega` (**real `java_core`**) | `noruega` interpolated / carried over | `noruega` touching clamped (**proxy, Python approx %**) | `noruega` touching propagated homography (**Python approx %**) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Total distance (m) | **1,746.19** | **0.00 (0.0%)** | 0.74% | **914.61** | **0.00 (0.0%)** | 0.12% | 100.0% |
| Heatmap dwell time (s) | **781.407** | **0.000 (0.0%)** | 0.76% | **430.745** | **0.000 (0.0%)** | 0.58% | 98.62% |
| Players with max speed | **55** | **0** | 1 / 55 (1.8%) | **30** | **0** | 0 / 30 (0.0%) | 30 / 30 (100.0%) |
| Sprints (`>= 7 m/s`, `>= 1 s`) | **0** | **0** | 0 | **0** | **0** | 0 | 0 |

---

## 4. Is reprocessing needed? Cost breakdown

**No reprocessing is needed** to establish that all v1 exported entities have observed in-frame presence, or to re-export from existing `work/batches/` checkpoints.

Separating measured vs. estimated vs. unmeasured costs:

1. **Measured in remote Kaggle GPU `summary.json` runs (GPU SKU not recorded in `summary.json`; prior project benchmark [`custo-de-processamento.md:16`](custo-de-processamento.md#L16) reports ~28 min on a Kaggle T4 for the 41.6 s clip):**
   - `teste_partida` (1,248 frames, precomputed calibration): `calibration_seconds = 0.331 s`, `tracking_seconds = 1,744.118 s` (~29.1 min), `export_seconds = 1.533 s`.
   - `noruega` (1,767 frames, keyframe calibration): `calibration_seconds = 3,308.488 s` (~55.1 min), `tracking_seconds = 1,213.661 s` (~20.2 min), `export_seconds = 0.876 s`.
   - Note: `export_seconds` (`0.88–1.53 s`) was measured on the Kaggle runtime in `summary.json`, not benchmarked on a local workstation CPU.
2. **Detector-only CPU estimate (~8 s/frame, [`custo-de-processamento.md:15`](custo-de-processamento.md#L15)):**
   - Measured on Ryzen 7 7735HS for person and ball detectors only, excluding camera calibration, BoT-SORT tracking overhead, and export.
3. **Unmeasured:**
   - Full end-to-end local CPU runtime (calibration + detection + tracking + export) and local CPU re-export runtime were not measured in this investigation.

---

## 5. Proposed integration points and compatibility impact

If TA-160 (tracking JSON v2) introduces a presence flag (`observed`) or a coordinate-quality signal (`calibration_source`, confidence), it would enter at:

1. **Python pipeline & exporter:**
   - `cv_pipeline/src/exporter.py`: extend `EntityObservation` and `_normalize_entity()` to emit the new field(s).
   - `cv_pipeline/src/validate_output.py`: accept the new field(s) in v2 schema validation while keeping v1 strictness.
2. **Java reader & domain model (`java_core`):**
   - **Compatibility impact (breaking for v1):** `docs/reference/tracking-json-v1.md:78` states that `JsonFrameParser` **rejects the entire file (`IOException`) on any unknown field** at root, frame, or entity level. Adding any field to `tracking.json` **cannot** be done in v1; it requires a v2 contract (TA-160) with explicit version handling or dual v1/v2 reader support.
   - `java_core/src/main/java/com/taticanalytics/io/dto/EntityDTO.java` and `JsonFrameParser.java`: deserialize the new field(s) (defaulting appropriately for v1 files).
   - `java_core/src/main/java/com/taticanalytics/model/Entity.java` (and `Player`, `Ball`, `Referee`): carry the field(s).
3. **API & UI:**
   - `AnalyticsController.java` / `PlayerStats.java`: optionally expose breakdown on `/api/v1/analytics/player/{id}/stats` and `/heatmap`.
   - Frontend (TA-183): display measured vs. estimated indicators only when non-observed positions exist, or display calibration/coverage quality indicators separately.

---

## 6. Recommendation

**Recommendation: (c) holds for a strict presence boolean (`observed` yes/no per frame) — for TA-183 today, the light version (general notice + TA-188 coverage report) is enough.**

**Justification from the numbers:**
- **0.0%** of exported player and ball positions in both production `tracking.json` files are interpolated, carried over, or unmatched tracker predictions.
- **0.0%** of real `java_core` distance (`1,746.19 m` / `914.61 m`), heatmap dwell time (`781.407 s` / `430.745 s`), max-speed players (`55` / `30`), and sprints (`0` / `0`) comes from interpolated or carried-over positions.
- Boundary clamping (**proxy**) affects `0.75%` / `0.54%` of player positions (`teste_partida` / `noruega`), `0.74%` / `0.12%` of distance (Python approx), and `0.76%` / `0.58%` of heatmap dwell time (Python approx).
- Adding a breaking JSON v2 `observed` boolean right now would emit `observed: true` on **100% of entities** across exporter, validator, `JsonFrameParser`, DTOs, API, and UI for zero differentiation on presence.

**Caveats the user must weigh before deciding on TA-183 / TA-160:**
1. **Coordinate quality is NOT covered by a presence boolean:** Every exported player coordinate is **Kalman-corrected** by BoT-SORT (`BOTrack`), and on moving-camera clips (`noruega`) **98.22%** of player positions are projected through a **propagated/blended homography** (with **65.0%** of frames uncalibrated and omitted).
2. **Quality/confidence signals are a separate question:** Exposing a per-frame `calibration_source` (keyframe vs. propagated) or calibration/detection confidence in TA-160 may still be valuable for transparency, even though `observed` (presence) is redundant until the pipeline adds gap-filling or tracker coasting.
3. **Coverage gaps are the main current limitation:** Showing missing stretches and per-region coverage (TA-188 `pitch_coverage.py`) plus a general notice directly addresses what is actually missing in the current data.
4. **Missing homography provenance on `teste_partida`:** `work/camera_motion/camera_calibration.json` was not saved for `teste_partida`, so the direct-keyframe vs. propagated-homography split is known only for `noruega`.

---

## 7. What could not be determined / remains unverified

- **Homography provenance of `teste_partida`:** `work/camera_motion/camera_calibration.json` was not saved in `teste_partida/work/` (precomputed calibration input), so direct-keyframe vs. propagated-homography shares were measured only on `noruega`.
- **Remote Kaggle jobs' exact binary/package versions and effective hardware:** `summary.json` records timings and model paths, not exact installed package versions or GPU SKU/utilization on the remote Kaggle workers.
- **Runtime model inference:** No detector or tracker inference was executed (per task rules); BoT-SORT `BOTrack` behavior was verified against pinned upstream Ultralytics `8.4.163` source.
- **Sprints sensitivity:** Neither clip contained any sustained `>= 7.0 m/s` for `>= 1.0 s` sprint efforts under default `java_core` thresholds (`0` sprints on both clips).
