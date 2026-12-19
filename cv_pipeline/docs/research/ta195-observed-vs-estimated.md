# TA-195 — Observed vs. Estimated Positions in `cv_pipeline`

**Status:** Research complete (no production code or contract changes)  
**Scope:** `cv_pipeline` (Python), `java_core` (Java reader & metrics), `docs/reference/tracking-json-v1.md`  
**Related issues:** TA-183 (UI measured vs. estimated), TA-160 (tracking JSON v2), TA-188 (`pitch_coverage.py`)

## Executive summary

1. **The current pipeline is strictly observation-only.** Every single exported player, referee, and ball position in `tracking.json` v1 comes from an actual detector observation in that exact frame (`100.0%` observed; `0.0%` interpolated, carried over, or Kalman-predicted). Missing detections and uncalibrated frames are omitted, never fabricated.
2. **Two subtle non-raw effects exist, both minor or structural:**
   - **Boundary clamping** (`pitch_filter.py` / `exporter.py`): detections projected within `margin_metres` (`1.0 m`) outside `[0, 105] x [0, 68]` are snapped to the pitch edge. On the two local clips this affects only **0.73%** of exported player positions on `teste_partida` (**0.71%** of distance) and **0.53%** on `noruega` (**0.12%** of distance; **9.57%** of ball positions).
   - **Propagated homography** (`camera_motion.py`): on moving-camera clips (`noruega`), **98.22%** of exported player positions are projected through a propagated/blended homography rather than a direct hand-clicked keyframe. This is a property of moving-camera calibration, not gap-filling.
3. **Zero reprocessing is needed** to know that all v1 exported positions are observed (or to flag boundary-clamped positions / propagated-homography frames from existing `work/` artifacts; re-export takes **~0.9–1.5 s** on CPU vs. **20–29 min** on Kaggle T4 GPU for full tracking).
4. **Recommendation: (c) Not worth the cost right now — the light version (general notice + TA-188 coverage report) is enough for TA-183.** Adding a per-position `observed` boolean to JSON v2 today would emit `observed: true` on 100% of entities while breaking `JsonFrameParser` (which rejects unknown fields) and requiring changes across exporter, validator, Java DTOs, API, and UI for zero information gain. Reserve `observed` in TA-160 for when/if the pipeline actually adds interpolation or tracker coasting.

---

## 1. Pipeline provenance map (`file:line`)

Every stage in `cv_pipeline/src/` that touches entity positions or frame presence was audited:

| Stage / Module | File & lines | What it does | Exported position status |
| --- | --- | --- | --- |
| Person detection + BoT-SORT tracking | `pipeline.py:307-330`, `track_video.py:481-595, 622-732` | Runs Ultralytics `person_det.track(..., persist=True, tracker="botsort.yaml")` with `_PreTrackerPitchHook` filtering off-pitch boxes before association. `extract_tracks` only iterates `results[0].boxes` (tracks matched to a detection in the current frame; Ultralytics does not emit unmatched `lost_stracks`). | **Observed** (unmatched/lost tracks are **omitted**) |
| Track lifecycle (TA-60) | `track_lifecycle.py:11-61` | Segments raw tracker IDs after `> max_lost_frames` absence and prevents ID resurrection. Docstring explicitly enforces: *"contains current valid detector observations, never predicted positions."* | **Observed** (absent frames **omitted**) |
| Dedicated ball detection (TA-56) | `ball_detector.py:1-5, 103-189`, `pipeline.py:332-344` | Single-frame tiled YOLO inference + `select_ball`. No tracker, memory, or interpolation. | **Observed** (missed frames **omitted**) |
| Possession timeline helper (TA-128) | `possession_timeline.py:1-92` | Post-export wrapper invoking `java_core` on `tracking.json` for video annotation. Does not generate or alter positions. (Inside `java_core`, `PossessionStrategy` holds possession *state* up to `0.2 s` across missing-ball gaps without inventing ball positions.) | N/A (consumer only) |
| Pitch calibration & camera motion (TA-58, TA-59, TA-109) | `calibration.py:77-100`, `camera_motion.py:1-14, 114-173`, `ground_flow.py:1-6`, `validate_calibration.py:1-12` | Direct hand-clicked homography on keyframes; scenery-matched & time-blended homography on non-keyframes (`camera_motion.py`); experimental optical-flow propagation (`ground_flow.py`). Uncalibrated frames have `matrix = None` and never reuse a previous matrix. | **Observed pixel projected via direct or propagated homography**; uncalibrated frames **omitted** (`pipeline.py:347, 455-457`) |
| Pitch filter (TA-108) | `pitch_filter.py:15-19, 64-73`, `pipeline.py:348-358` | Projects pixel foot-point (people) or box centre (ball) to metres. Accepts points within `[-m, 105+m] x [-m, 68+m]` (`m = 1.0 m`) and **clamps** them to `[0, 105] x [0, 68]`; discards beyond `m`. | **Observed**, except edge points are **boundary-clamped** |
| Team & class stabilisation (TA-57, TA-122) | `pipeline.py:428-448`, `export_rules.py:148-161, 265-294` | Locks one `team_id` per `track_id` (jersey clustering) and majority `entity_type` (`player` vs `referee`). Never alters `(x, y)` or fills gaps. Tracks without a valid team are omitted (`MISSING_TEAM`). | **Observed** (undetermined teams **omitted**) |
| Export rules (TA-122, TA-125, TA-129, TA-141, TA-158) | `export_rules.py:3-4, 101-234` | Strictly omission-only filters: `outside_field`, `missing_team`, `short_trail`, `speed_jump`, `stationary_ball`, `unconfirmed_start`, `player_limit`. Docstring: *"never moved, interpolated or invented."* | **Observed** (violations **omitted**) |
| JSON v1 exporter (TA-61) | `exporter.py:169-205, 279-313, 389-418` | Clamps coordinates within `clamp_tolerance_metres` (no-op when `pitch_filter.py` already clamped) and rounds `(x, y)` to 2 decimal places. | **Observed** (clamped/rounded) |

---

## 2. What the saved intermediate data carries (and what is lost)

| Artifact | Location / producer | Fields carried per entity/frame | What is lost here | Cost to keep |
| --- | --- | --- | --- | --- |
| Checkpoint batches (`batch_*.json`, schema v3) | `pipeline_checkpoint.py:28, 315-322`, `pipeline.py:368-388` | Per frame: `frame_index`, `calibrated`, `lifecycle` (`observed`, `expired`, `reopened`), `tracks[]`. Per track: `track_id`, `class_name`, `confidence`, `confirmed`, `x_metres`, `y_metres`, `color_feature`. | `ProjectedPosition.raw_x_metres`, `raw_y_metres`, `clamped`, and `anchor_px` (`pitch_filter.py:64-73`) are discarded before writing `batch_*.json`. That is why `summary.json` reports `export.clamped_coordinates: 0` even when `pitch_filter.py` clamped edge detections. | Negligible (4 extra fields in `pipeline.py:368-378`, ~5% batch file size). |
| Camera calibration (`camera_calibration.json`) | `camera_motion.py:55`, `pipeline_checkpoint.py:130-149` | Per frame: `matrix_undistorted_pixel_to_metre`, `sources` (keyframe index, `matches`, `inliers`), `next_keyframe_weight`, `disagreement_metres`, `reason`. Present in `noruega/work/camera_motion/`, absent in `teste_partida/work/` (precomputed calibration input). | Nothing lost when cached in `work/camera_motion/`. | Already saved when running from keyframes. |
| Exported `tracking.json` (v1) | `exporter.py:225-232, 304-310` | Per frame: `frame_id`, `timestamp`, `entities[]`. Per entity: `id`, `type`, `team_id`, `x`, `y`. | `confidence`, `lifecycle`, `clamped`, `calibration` provenance, and original `tracker_id` (renumbered densely by `export_rules.py`). | Requires contract v2 (TA-160). |

---

## 3. Measurements on the two local clips

Measured with [`cv_pipeline/scripts/measure_observed_vs_estimated.py`](../../scripts/measure_observed_vs_estimated.py) (reusing `PitchGrid` and `load_batch_frames` from `cv_pipeline/src/pitch_coverage.py` and re-implementing `java_core/README.md` metrics: 0.2 s smoothed distance, 0.5 s max sustained speed, 7.0 m/s / 1.0 s sprints, heatmap dwell time).

### Commands run

```powershell
python cv_pipeline\scripts\measure_observed_vs_estimated.py --batches "$env:USERPROFILE\.taticanalytics\outputs\ta130\kaggle-run\agnostic\work\batches" --fps 30
python cv_pipeline\scripts\measure_observed_vs_estimated.py --batches "$env:USERPROFILE\.taticanalytics\outputs\noruega\analise\base\work\batches" --fps 29.075284198424967 --camera-calibration "$env:USERPROFILE\.taticanalytics\outputs\noruega\analise\base\work\camera_motion\camera_calibration.json"
```

### Proxy definitions (explicitly labelled as proxies, not ground truth)

- **Boundary-clamped proxy:** exported `x_metres in {0.0, 105.0}` or `y_metres in {0.0, 68.0}` (within `1e-9` m). Near-exact proxy for `ProjectedPosition.clamped == True` because continuous float64 projections hit exact boundary values with probability ~0.
- **Low-confidence proxy:** exported player detection with `confidence < 0.50` in `batch_*.json`.
- **Post-gap re-acquisition proxy:** exported player observation whose previous exported frame for the same ID was `> 1` frame earlier.
- **Propagated-homography provenance (exact on `noruega`):** frames in `camera_calibration.json` with a non-null matrix whose `sources` are not a direct self-keyframe (`keyframe == frame_index` and `matches == 0`).

### 3.1 Overall clip summary

| Metric | `teste_partida` (30.0 fps) | `noruega` (29.075 fps) |
| --- | ---: | ---: |
| Total frames | 1,248 (41.6 s) | 1,767 (60.8 s) |
| Calibrated / uncalibrated frames | 1,248 / 0 (0.0% uncal) | 618 / 1,149 (65.0% uncal) |
| Exported player positions (observed in-frame) | **24,065 (100.0%)** | **13,436 (100.0%)** |
| Exported player positions (interpolated / predicted) | **0 (0.0%)** | **0 (0.0%)** |
| Exported ball positions (observed in-frame) | **908 (100.0%)** | **460 (100.0%)** |
| Exported ball positions (interpolated / predicted) | **0 (0.0%)** | **0 (0.0%)** |
| Player boundary-clamped (proxy) | 176 (0.73%) | 71 (0.53%) |
| Ball boundary-clamped (proxy) | 0 (0.00%) | 44 (9.57%) |
| Player low-confidence `< 0.50` (proxy) | 739 (3.07%) | 47 (0.35%) |
| Player post-gap re-acquisition (proxy) | 566 (2.35%) | 880 (6.55%) |
| Player projected via propagated homography | N/A (no `camera_calibration.json`) | 13,197 (98.22%; 12 direct keyframes / 606 blended) |

### 3.2 By pitch region (`PitchGrid` 3x2 from `pitch_coverage.py`)

| Region | `teste_partida` players (clamped / low-conf) | `noruega` players (clamped / propagated) | `noruega` ball (clamped) |
| --- | ---: | ---: | ---: |
| `left_third_far` | 4,650 (0 / 296) | 158 (0 / 138) | 16 (10) |
| `middle_third_far` | 1,841 (0 / 66) | 4,181 (0 / 4,110) | 99 (6) |
| `right_third_far` | 0 (0 / 0) | 2,278 (0 / 2,241) | 146 (28) |
| `left_third_near` | 10,400 (120 / 220) | 206 (0 / 188) | 1 (0) |
| `middle_third_near` | 7,077 (56 / 152) | 4,751 (71 / 4,680) | 44 (0) |
| `right_third_near` | 97 (0 / 5) | 1,862 (0 / 1,840) | 154 (0) |

All player clamping occurs on the **near touchline** (`y = 68.0 m`); all ball clamping on `noruega` occurs on the **far touchline** (`y = 0.0 m`).

### 3.3 By 10-second time stretch

| Stretch | `teste_partida` players (clamped / low-conf) | `noruega` players (clamped / propagated) |
| --- | ---: | ---: |
| `0–10 s` | 5,817 (69 / 148) | 3,952 (0 / 3,930) |
| `10–20 s` | 5,835 (107 / 214) | 1,435 (0 / 1,392) |
| `20–30 s` | 5,735 (0 / 147) | 2,370 (63 / 2,326) |
| `30–40 s` | 5,718 (0 / 194) | 3,466 (8 / 3,422) |
| `40–50 s` | 960 (0 / 36) | 1,912 (0 / 1,869) |
| `50–60 s` | — | 280 (0 / 258) |
| `60–70 s` | — | 21 (0 / 0) |

### 3.4 Per-player concentration of boundary clamping

- `teste_partida` (57 exported player IDs): only 5 IDs have any clamped positions; top 3 are ID #1 (69 / 581 = 11.88%), ID #33 (44 / 213 = 20.66%), ID #26 (40 / 282 = 14.18%).
- `noruega` (32 exported player IDs): only 1 ID has clamped positions — ID #4 (71 / 604 = 11.75%).

### 3.5 Impact on Java Core metrics (re-implemented from `java_core/README.md`)

| Metric | `teste_partida` total | `teste_partida` from interpolated/predicted | `teste_partida` touching clamped | `noruega` total | `noruega` from interpolated/predicted | `noruega` touching clamped | `noruega` touching propagated homography |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Total distance (m) | 1,563.66 | **0.00 (0.0%)** | 11.09 (0.71%) | 768.81 | **0.00 (0.0%)** | 0.89 (0.12%) | 768.81 (100.0%) |
| Heatmap dwell time (s) | 781.41 | **0.00 (0.0%)** | 5.80 (0.74%) | 430.71 | **0.00 (0.0%)** | 2.44 (0.57%) | 424.77 (98.62%) |
| Players with max speed | 55 | **0** | 1 (1.8%) | 29 | **0** | 0 (0.0%) | 29 (100.0%) |
| Sprints (`>= 7 m/s`, `>= 1 s`) | 0 | **0** | 0 | 0 | **0** | 0 | 0 |

---

## 4. Is reprocessing needed? Cost estimate

**No reprocessing is needed.**

- **From existing `work/batches/`:** Re-running only the export stage (`_classify_and_build_frames` + `apply_export_rules` + `export_tracking_json`) takes **~0.9–1.5 s on CPU** (measured in `summary.json`: `1.533 s` on `teste_partida`, `0.876 s` on `noruega`). Every exported position is already known to be observed in-frame (`observed = true`), and boundary-clamped positions can be identified from exact edge coordinates (`0.0`, `105.0`, `68.0`).
- **Full reprocessing cost (if ever required to capture raw unclamped coordinates or add tracker-level features):**
  - **Kaggle T4 GPU:** ~20–29 min per 40–60 s clip for tracking (`teste_partida`: `1,744 s` / 29.1 min; `noruega`: `1,214 s` / 20.2 min, plus `3,308 s` / 55.1 min if camera calibration is recomputed).
  - **Local CPU (~8 s/frame):** ~2.8 hours for `teste_partida` (1,248 frames) and ~3.9 hours for `noruega` (1,767 frames).

---

## 5. Proposed integration points and compatibility impact

If TA-160 (tracking JSON v2) introduces an `observed` flag (or provenance enum) in the future, it would enter at:

1. **Python pipeline & exporter:**
   - `cv_pipeline/src/exporter.py`: extend `EntityObservation` and `_normalize_entity()` to emit the field.
   - `cv_pipeline/src/validate_output.py`: accept the new field in v2 schema validation while keeping v1 strictness.
2. **Java reader & domain model (`java_core`):**
   - **Compatibility impact (breaking for v1):** `docs/reference/tracking-json-v1.md:78` states that `JsonFrameParser` **rejects the entire file (`IOException`) on any unknown field** at root, frame, or entity level. Therefore, adding `observed` to `tracking.json` **cannot** be done in v1; it requires a v2 contract (TA-160) with explicit version negotiation or dual v1/v2 reader support.
   - `java_core/src/main/java/com/taticanalytics/io/dto/EntityDTO.java` and `JsonFrameParser.java`: deserialize the new field (defaulting to `true` for v1 files).
   - `java_core/src/main/java/com/taticanalytics/model/Entity.java` (and `Player`, `Ball`, `Referee`): carry the boolean/enum.
3. **API & UI:**
   - `AnalyticsController.java` / `PlayerStats.java`: optionally expose observed vs. estimated breakdown on `/api/v1/analytics/player/{id}/stats` and `/heatmap`.
   - Frontend (TA-183): display measured vs. estimated indicators only when `estimated > 0`.

---

## 6. Recommendation

**Recommendation: (c) Not worth the cost right now — the light version (general notice + TA-188 coverage report) is enough for TA-183.**

**Justification from the numbers:**
- **0.0%** of exported player and ball positions in both clips are interpolated, carried over, or Kalman-predicted.
- **0.0%** of distance, max speed, sprints, and heatmap dwell time comes from non-observed positions.
- Boundary clamping affects `< 0.75%` of player observations and `< 0.75%` of distance/heatmap time.
- Shipping a breaking JSON v2 field (`observed`) across exporter, validator, `JsonFrameParser`, DTOs, API, and UI right now would emit `observed: true` on **100% of entities** — high engineering cost for zero user-visible differentiation.
- What users *actually* need in TA-183 today is visibility into **missing data** (e.g., `noruega` has **65.0%** uncalibrated frames and partial pitch coverage), which is already solved by the **TA-188 coverage report** (`pitch_coverage.py`) plus a clear general notice that TaticAnalytics reports only observed positions on calibrated frames and never interpolates missing players.
- Keep `observed` in the TA-160 v2 design so it is ready if/when a future ticket introduces gap-filling or tracker prediction.

---

## 7. What could not be determined

- **Exact `camera_calibration.json` breakdown for `teste_partida`:** `work/camera_motion/camera_calibration.json` was not saved in `teste_partida/work/` (the run used a precomputed calibration input), so the keyframe-direct vs. propagated-homography split was measured only on `noruega`.
- **Internal Ultralytics BoT-SORT box smoothing:** Whether Ultralytics BoT-SORT writes the raw YOLO `xyxy` or the Kalman-updated `tlbr` into `results[0].boxes.xyxy` for *matched* detections was not verified at runtime (no model inference was run, per task rules). In either case, every emitted box corresponds to a matched detection in that frame — never an unmatched/predicted coasting track.
- **Sprints impact:** Neither clip contained any sustained `>= 7.0 m/s` for `>= 1.0 s` sprint efforts under the default Java Core thresholds (`total_sprints = 0` on both clips), so sprint sensitivity to clamping/propagation could not be observed empirically.
