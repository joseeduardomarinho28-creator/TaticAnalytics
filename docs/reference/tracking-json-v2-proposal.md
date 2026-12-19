# Tracking JSON v2 Contract Proposal (TA-160)

**Status:** Design proposal — awaiting project owner approval (no production code changes)  
**Authoritative v1 reference:** [Tracking JSON v1 contract](tracking-json-v1.md)  
**Evidence base:** [TA-195 — Observed vs. Estimated Positions](../../cv_pipeline/docs/research/ta195-observed-vs-estimated.md)  
**Related issues:** TA-160 (v2 contract), TA-181 (local inbox v1), TA-182 (rings over video), TA-183 (UI quality & coverage), TA-188 (`pitch_coverage.py`), TA-192 (time-weighted smoothing), TA-195 (observed vs. estimated audit)

---

## 1. Decision Summary & Evidence

On **2026-12-19**, the project owner decided that Tracking JSON v2 **must include a coordinate-quality signal** rather than shipping a standalone `observed` boolean.

Evidence from [TA-195](../../cv_pipeline/docs/research/ta195-observed-vs-estimated.md):
- **Presence is 100% observed today (`0%` interpolated / carried over):** Every exported player, referee, and ball in `tracking.json` v1 is tied to a detection associated in that exact frame. Lost tracker states, missed ball frames, and uncalibrated frames are omitted. A plain `observed` boolean would be `true` on 100% of entities today.
- **Coordinate quality varies substantially:**
  - Person boxes from Ultralytics BoT-SORT (`BOTrack`) are **Kalman-corrected**, not raw YOLO boxes.
  - On moving-camera clips (`noruega`), **98.22%** of exported player positions (`13,197 / 13,436`) are projected through a **propagated/blended homography** rather than a hand-clicked keyframe, and **65.0%** of frames (`1,149 / 1,767`) are uncalibrated and omitted.
  - Boundary clamping in `pitch_filter.py` snaps near-touchline detections within `margin_metres` to `[0, 105] x [0, 68]` (proxy: **0.75%** of players on `teste_partida`, **0.54%** of players and **10.33%** of ball on `noruega`).
- **Breaking constraint in v1:** `JsonFrameParser` (`java_core`) configures `DeserializationFeature.FAIL_ON_UNKNOWN_PROPERTIES = true` and **rejects the entire file (`IOException`)** on any unknown field at root, frame, or entity level. Adding any field requires an explicit v2 contract.

Therefore, v2 introduces:
1. Explicit `schema_version: 2` at the root.
2. **Per-frame calibration provenance** (`calibration`) carrying `source` and `disagreement_metres` (avoiding repeating frame-level camera data on every entity).
3. **Per-entity coordinate-quality fields** (`confidence`, `clamped`) while keeping `observed` **reserved** (omitted or optional `true` in v2.0, reserved for future gap-filling / tracker coasting).
4. **Optional clip-level `segments`** (deferred from mandatory v2.0 producer output; schema slot defined as optional so v2 readers accept it without a v3 bump).
5. **No 3x3 homographies embedded in `tracking.json`** — TA-182 (rings over video) is served by a separate `calibration.json` sidecar referenced via `match.json` / `match_info`.

---

## 2. Proposed Schema (`schema_version: 2`)

Encoding: **UTF-8 without BOM** (unchanged from v1).

### 2.1 Root & `match_info`

| Field | JSON type | Required | Range / Enum | Meaning | Producer | Consumer behaviour |
| --- | --- | --- | --- | --- | --- | --- |
| `schema_version` | Integer | Yes (v2) | `2` | Contract major version. Missing implies v1 (`1`). | `exporter.py` | v2 reader: `null`/absent → `1`; `2` → v2 mode; any other value → reject (`InvalidTrackingDataException`). |
| `match_info` | Object | Yes | Same as v1 + optional `calibration_file` | Source video metadata. | `exporter.py` | Same as v1; `calibration_file` (optional relative filename string, no path separators) ignored by analytics metrics, used by video overlay consumers (TA-182). |
| `segments` | Array of objects | No (optional) | Empty or non-overlapping `frame_id` intervals | Usable / unusable clip stretches (see §4). | Deferred (optional in v2.0) | If absent or empty, consumers treat all frames as one usable clip (v1 behaviour). If present, validate ranges and enum; unknown reason → `unknown`. |
| `frames` | Array of objects | Yes | `>= 1` item, decoding order | Per-frame observations (unchanged structure + optional `calibration`). | `exporter.py` | Same as v1. |

### 2.2 Frame Object (`frames[]`)

| Field | JSON type | Required | Range / Enum | Meaning | Producer | Consumer behaviour |
| --- | --- | --- | --- | --- | --- | --- |
| `frame_id` | Integer | Yes | `1..2147483647`, contiguous | 1-based decoded frame index. | `exporter.py` | Same as v1. |
| `timestamp` | Number | Yes | Finite, strictly increasing, `>= 0` | Seconds from frame 1 (`round(frame_id / frame_rate, 3)`). | `exporter.py` | Same as v1. |
| `calibration` | Object or `null` | Yes (v2) | Object when calibrated; `null` when uncalibrated | Per-frame homography provenance from `camera_motion.py`. | `exporter.py` | `null` on uncalibrated frames (`entities` must be `[]`). Default when reading v1: `source = "unknown"`, `disagreement_metres = null`. |
| `calibration.source` | String | Yes (if `calibration != null`) | `"keyframe" \| "propagated_blended" \| "propagated_single" \| "precomputed" \| "unknown"` | How this frame's homography was obtained. | `exporter.py` from `camera_calibration.json` | Unknown enum string → degrade to `"unknown"` with capped `WARN` (do not crash). |
| `calibration.disagreement_metres` | Number or `null` | No (optional, `null` when N/A) | Finite `>= 0.0` (rounded to 2 decimals) or `null` | Spatial disagreement in metres between previous/next keyframe estimates (`camera_motion.py:FrameCalibration.disagreement_metres`). `null` for direct keyframes, single-source, or precomputed. | `exporter.py` | Must be finite and `>= 0.0` if non-null; negative/NaN/Inf → reject frame calibration (treat as `"unknown"`, `null`) or reject file in validator. |
| `entities` | Array of objects | Yes | Up to 22 players, `<= 1` ball, referees unbounded | Tracked entities in this frame (`[]` if uncalibrated or empty). | `exporter.py` | Same as v1. |

**`calibration.source` enum definitions:**
- `"keyframe"`: Direct hand-clicked homography on this exact frame (`sources` has self-keyframe with `matches == 0`).
- `"propagated_blended"`: Scenery-matched homography linearly blended between previous and next keyframes (`len(sources) == 2`, `next_keyframe_weight` present).
- `"propagated_single"`: Scenery-matched homography from a single neighbouring keyframe (`len(sources) == 1`, `fade_single_source` regime).
- `"precomputed"`: External/fixed calibration matrix provided without `camera_calibration.json` provenance (e.g. `teste_partida`).
- `"unknown"`: Provenance unavailable (default for v1 files or unrecognized future enum values).

### 2.3 Entity Object (`frames[].entities[]`)

| Field | JSON type | Required | Range / Enum | Meaning | Producer | Consumer behaviour |
| --- | --- | --- | --- | --- | --- | --- |
| `id`, `type`, `team_id`, `x`, `y` | Same as v1 | Yes | Same as v1 | Identity, class, team, pitch metres. | `exporter.py` | Identical to v1. |
| `confidence` | Number or `null` | Yes (v2) | Finite in `[0.0, 1.0]` (rounded to 3 decimals) or `null` | Detector confidence score for the matched detection in this frame (`track.confidence`). | `exporter.py` | Default for v1: `null`. Out of `[0.0, 1.0]` or non-finite → validator error; Java reader clamps/nulls with `WARN` or rejects. |
| `clamped` | Boolean | Yes (v2) | `true \| false` | `true` if `pitch_filter.py` or `exporter.py` snapped `(raw_x, raw_y)` from within `margin_metres` onto `[0, 105] x [0, 68]`. | `exporter.py` | Default for v1: `false` (unknown/unreported). |
| `observed` | Boolean *(RESERVED)* | No (omitted in v2.0) | `true \| false` | **Reserved** for future gap-filling / tracker coasting. When omitted, consumers assume `true`. | Not emitted in v2.0 (or always `true` if enabled later) | Default when absent: `true`. |

---

## 3. Design Evaluation: Coordinate-Quality Signal (Item 1)

### 3.1 Placement: Per-Frame vs. Per-Entity vs. Derived

| Signal | Where it lives | Exported or Derived? | Rationale |
| --- | --- | --- | --- |
| `calibration.source` | **Per frame** | **Exported** | All entities in a frame share the exact same homography. Putting it per entity would repeat the same string ~20× per frame for zero extra information. |
| `calibration.disagreement_metres` | **Per frame** | **Exported** | Already computed and persisted by `camera_motion.py` (`FrameCalibration.disagreement_metres`). Directly measures homography uncertainty in metres (interpretable by analysts). |
| `next_keyframe_weight`, `inliers`, `matches` | — | **Not exported** | Internal solver diagnostics of `camera_motion.py`. Unstable across future calibration algorithms (e.g., optical flow or line-based calibration) and unnecessary for analytics/UI. |
| `confidence` | **Per entity** | **Exported** | Varies per detection; already saved in `batch_*.json` checkpoints. |
| `clamped` | **Per entity** | **Exported** | Exact boolean from `ProjectedPosition.clamped`; eliminates the rounding-proxy error documented in TA-195 (`181` vs `176` on `teste_partida`). |
| `raw_x`, `raw_y` | — | **Not exported** | Only useful for debugging pitch-filter margins; keeping them in `batch_*.json` is sufficient. |
| Coarse `quality` bucket (`high` / `medium` / `low`) | — | **Derived by consumer** | Thresholds (e.g., what `disagreement_metres` or `confidence` counts as `low`) are policy choices that will evolve with UI/TA-183. Deriving it in `java_core` / UI avoids baking mutable thresholds into archived JSON files. |

**Recommended consumer-derived `quality` rule (for TA-183 / `java_core`):**
- `low`: `clamped == true` OR `confidence < 0.40` OR `disagreement_metres > 1.0` OR `calibration.source == "propagated_single"`.
- `medium`: `calibration.source == "propagated_blended"` (with `disagreement_metres <= 1.0`) OR `confidence in [0.40, 0.70)`.
- `high`: `calibration.source in {"keyframe", "precomputed"}` AND `clamped == false` AND (`confidence == null` OR `confidence >= 0.70`).
- `unknown`: v1 files where `calibration.source == "unknown"` and `confidence == null`.

### 3.2 File Size Impact Estimate (Measured on Local Clips)

Baseline v1 sizes measured on local production outputs (not committed):
- `teste_partida`: **3,736,503 bytes** (3.56 MiB) — 1,248 frames, ~24,839 entities (24,065 players + 774 ball).
- `noruega`: **2,081,239 bytes** (1.98 MiB) — 1,767 frames (618 calibrated, 1,149 uncalibrated), ~13,862 entities (13,436 players + 426 ball).

Estimated overhead per compact JSON element:
- Per frame (`"calibration":{"source":"propagated_blended","disagreement_metres":0.42},` or `"calibration":null,`): ~74 bytes (calibrated) / ~20 bytes (uncalibrated).
- Per entity (`,"confidence":0.842,"clamped":false`): **~35 bytes**.

| Clip | v1 size | Added frame bytes | Added entity bytes | Projected v2 size | Overhead |
| --- | ---: | ---: | ---: | ---: | ---: |
| `teste_partida` (1,248 frames, ~24.8k entities) | 3.74 MB | ~65 KB | ~869 KB | **~4.67 MB** | **+25.0%** |
| `noruega` (1,767 frames, ~13.9k entities) | 2.08 MB | ~69 KB | ~485 KB | **~2.64 MB** | **+26.6%** |

*Comparison:* If `calibration` were duplicated per entity instead of per frame, overhead would jump to **+70–80%**. Keeping calibration per frame keeps the v2 increase to **~25–27%** (~1 MB on a 40–60 s clip), well below the 640 MiB `TRACKING_MAX` limit in `desktop-pilot/src-tauri/src/inbox.rs`.

---

## 4. Clip-Level `segments` (Item 2)

The original TA-160 issue proposed a `segments` array marking `usable: true/false` stretches with a `reason` (`shot` for camera cut/replay, `mapping` for calibration failure).

**Recommendation: Define `segments` as an optional root field in the v2 schema now, but DEFER producer emission to a follow-up task.**

**Justification:**
1. Today, `cv_pipeline` does **not** have a shot-change / replay detector. Uncalibrated stretches are already represented by consecutive frames with `"calibration": null` and `"entities": []`.
2. Reserving the optional `segments` field in v2.0 (`[{"start_frame": 1, "end_frame": 400, "usable": true, "reason": null}, ...]`) means when shot-change detection is added later, the producer can start emitting `segments` without breaking v2 readers or bumping to v3.
3. Consumers that want to display uncalibrated stretches today can derive them directly from `frames[].calibration == null` (or from `pitch_coverage.py`, TA-188).

**Defined `segments[]` shape (when present):**
- `start_frame` (Integer, `>= 1`), `end_frame` (Integer, `>= start_frame`), `usable` (Boolean), `reason` (`null` when `usable == true`; `"shot" | "mapping" | "occluded" | "unknown"` when `usable == false`).
- Segments must be sorted by `start_frame`, non-overlapping, and within `[1, total_frames]`.

---

## 5. Soft Question for TA-182: Pitch Metres → Video Pixels (Item 3)

To draw tactical rings over the video in TA-182, the desktop app needs to map pitch metres `(x, y)` back to video pixels `(u, v)` per frame (including lens distortion `k1` from `camera_motion.py:Lens.distort`).

### Options Evaluated

| Option | Size impact (1.2k–1.8k frames) | Coupling & Versioning | Lens distortion (`k1`) | Privacy / Portability |
| --- | --- | --- | --- | --- |
| **(a) Per-frame 3×3 homography in `tracking.json`** | ~450–650 KB extra per clip (+25–30% on `noruega`; `camera_calibration.json` is already 963 KB for 1,767 frames). | Tightly couples analytics JSON to video rendering. Every Java analytics upload parses ~16,000 extra floats it never uses. | Requires also embedding `lens: {width, height, k1}` in `match_info`. | Mixes video-specific camera geometry into pitch-only analytics data. |
| **(b) Keyframe homographies + app-side propagation** | Small (~10–20 KB). | **Not reproducible outside Python:** `camera_motion.py` propagation relies on OpenCV feature matching against the actual video frames, RANSAC, and temporal fading. Cannot be recomputed from homographies alone. | Needs `k1` + video decoding. | N/A (infeasible without running CV in the app). |
| **(c) Per-entity `px`, `py` foot points in `tracking.json`** | ~28 bytes × 25k entities ≈ **+700 KB** (+19%). | Only gives entity centers, **cannot draw pitch-space rings/ellipses** (a 1.5 m circle on the pitch projects to a perspective-warped ellipse in pixels, which requires the homography!). | Handled for the point only, not for rings/lines. | Leaks pixel coordinates into pitch analytics. |
| **(d) Separate sidecar file (`calibration.json`) referenced by `match.json` / `match_info`** | **0 bytes** added to `tracking.json`. Sidecar is ~0.5–1.0 MB per clip (only loaded when video overlay is opened). | **Clean separation:** `java_core` never parses matrices; Tauri/frontend loads `calibration.json` only when rendering video overlays. Independent versioning. | Naturally carries `lens: {width, height, k1}` + per-frame `matrix_undistorted_pixel_to_metre` (already the exact format of `camera_calibration.json`!). | Analytics `tracking.json` stays pure pitch coordinates and can be shared without video-specific camera data. |

**Recommendation: Option (d) — Separate sidecar file (`calibration.json`), kept out of `tracking.json` v2.**
- `camera_motion.py` already produces `camera_calibration.json` with `lens.k1` and per-frame 3×3 matrices.
- `inbox_publish.py` can copy a trimmed `calibration.json` (only `lens` + per-frame `matrix_undistorted_pixel_to_metre`) into `<inbox>/<run_id>/calibration.json` and reference it in `match.json` (which already ignores unknown fields per `inbox-format-v1.md:26`).
- For TA-182, the frontend computes `inv(M)` (metre → undistorted pixel) and applies the 20-iteration radial `Lens.distort` formula (15 lines of TypeScript) to draw perspective-accurate rings and pitch lines.

---

## 6. Bidirectional Compatibility & System Impact (Item 4)

### 6.1 Version Negotiation Rule
- `schema_version` **absent** → treat as **v1** (`1`).
- `schema_version: 1` → **invalid in v1** (v1 forbids unknown root keys), valid only if explicitly accepted by a v2 reader as v1.
- `schema_version: 2` → **v2**.
- Any other integer/type → **reject** with a clear message (`"Unsupported tracking schema_version: <val>. Supported versions: 1 (implicit), 2."`).

### 6.2 Compatibility Matrix

| Reader \ File | v1 file (no `schema_version`) | v2 file (`schema_version: 2`) |
| --- | --- | --- |
| **v1 reader** (current `java_core` `JsonFrameParser`, current `validate_output.py`) | **Valid** (existing behaviour, bit-identical). | **Rejected** (`UnrecognizedPropertyException` on `schema_version` in Java; `unexpected key` in `validate_output.py`). **Mitigation:** `exporter.py` supports `--contract-version 1` (default `1` during transition, `2` once all consumers ship v2). |
| **v2 reader** (upgraded `java_core` `JsonFrameParser`, upgraded `validate_output.py`) | **Valid.** Defaults applied: `calibration = {source: "unknown", disagreement_metres: null}`, `confidence = null`, `clamped = false`, `observed = true`, `segments = []`. | **Valid.** Full v2 validation and quality fields populated. |

### 6.3 Component-by-Component Impact
- **Python exporter (`cv_pipeline/src/exporter.py`):** Add `--contract-version {1, 2}` (default `1` until Java/UI v2 lands, then flip default to `2`). When `1`, strip v2 fields and validate against v1 rules so legacy consumers remain supported.
- **Python validator (`cv_pipeline/src/validate_output.py`):** Auto-detect version from root `schema_version` (missing = `1`). Enforce strict key sets per version (v1 remains 100% strict; v2 enforces v2 keys, ranges, and enums).
- **Java Core (`JsonFrameParser` + DTOs):** Inspect `schema_version` at root. Keep `FAIL_ON_UNKNOWN_PROPERTIES = true` for both v1 and v2 DTOs (no silent swallowing of typos). If `schema_version` is missing, deserialize with v1 rules and apply defaults; if `2`, deserialize v2 fields and validate ranges.
- **Tauri Rust inbox (`desktop-pilot/src-tauri/src/inbox.rs`):** Treats `tracking.json` as an opaque file (SHA-256 hash + multipart upload to `java_core`). **No breaking change** in `inbox.rs`; `TRACKING_MAX` (640 MiB) already has ample headroom.
- **Inbox format (`inbox_publish.py`, `docs/reference/inbox-format-v1.md`):** **No version bump needed for `match.json` (`format_version: 1`)** because `inbox-format-v1.md:26` explicitly mandates forward compatibility (consumers ignore unknown fields). Optional additions like `tracking_schema_version: 2` and `calibration_file: "calibration.json"` can be added backward-compatibly.
- **JavaFX app (`frontend/`) & Tauri React app (`desktop-pilot/`):** Both consume the Java REST API, not raw `tracking.json`. Existing endpoints remain backward-compatible; new quality fields are additive in API responses.

---

## 7. Impact on Metrics & UI (Item 5)

### 7.1 Default Metric Behaviour (Bit-Identical Guarantee)
- **Rule:** For v1 files (and by default for v2 files), **distance, max speed, sprints, acceleration/deceleration, possession, and heatmaps MUST remain bit-identical** to current `java_core` results. No silent filtering or exclusion by quality threshold by default.
- **Why:** Changing default metric totals would invalidate historical comparisons and surprise analysts.

### 7.2 Quality Attribution (Opt-In / Additive Metadata)
Instead of silently dropping low-quality positions, `java_core` can expose additive quality summaries alongside existing metrics (feeding **TA-183**):
- **Per-player stats (`PlayerStats` / `/api/v1/analytics/player/{id}/stats`):** Add an optional `quality_summary` block:
  - `total_observations`, `low_quality_observations`, `clamped_observations`, `propagated_observations`
  - `low_quality_distance_share` (0.0–1.0): fraction of distance accumulated from steps touching a `low`-quality position.
- **Per-match summary:** Expose calibration-source breakdown (`keyframe` / `propagated_blended` / `propagated_single` / `uncalibrated` frame counts), complementing **TA-188** (`pitch_coverage.py`) regional coverage.
- **Time-weighted smoothing (TA-192):** Quality signals (`disagreement_metres`, `confidence`) are clean inputs if TA-192 later weights smoothing kernels by position confidence, while keeping the default unweighted for v1.
- **UI (TA-183):** Display a **position quality & coverage indicator** (e.g., % calibrated frames, % propagated homography, % clamped) rather than an "estimated ring", since 0% of positions are interpolated.

---

## 8. Security & Robustness (Item 7)

All new v2 fields are **untrusted input** to `java_core`, Rust, and the UI:
- **Finite numbers only:** Reject `NaN`, `Infinity`, `-Infinity` on `confidence` and `disagreement_metres` (and `x`, `y`, `timestamp`).
- **Strict bounds:**
  - `schema_version`: integer, exact match in `{2}` (or absent for v1).
  - `confidence`: `[0.0, 1.0]` or `null`.
  - `disagreement_metres`: `>= 0.0` and `<= 1000.0` (sanity ceiling) or `null`.
  - `calibration_file`: relative filename only (no `/`, `\`, `..`, or drive letters), matching `inbox.rs` path-safety rules.
- **Unknown enum values:**
  - `validate_output.py`: **error** on unknown `calibration.source` or `segments[].reason`.
  - `java_core` reader: log capped `WARN` (sanitized via `LogSanitizer`, max 10 per parse) and map to `"unknown"` so future minor additions do not brick the app.
- **Malformed `segments`:** Reject negative/zero `start_frame`, `end_frame < start_frame`, overlapping intervals, or `segments.size() > frames.size()`.
- **Size limits:** Enforce existing `TRACKING_MAX` (640 MiB in Rust) and Spring multipart limits; reject deeply nested or oversized `match_info` / `segments` arrays.

---

## 9. Affected Files, Reprocessing & Incremental Implementation Plan (Item 6)

### 9.1 Reprocessing & Backfill Analysis
From TA-195:
- **No video reprocessing (detection/tracking) is needed** for presence (`observed` is 100% `true` on all existing runs).
- **What can be re-exported from existing `work/batches/` (`~0.9–1.5 s`):**
  - `confidence`: **Already present** in `batch_*.json` (`pipeline.py:368-388`) → can be exported immediately without re-running tracking.
  - `calibration.source` & `calibration.disagreement_metres`: **Available** whenever `work/camera_motion/camera_calibration.json` exists (e.g., `noruega`). For clips with precomputed calibration and no `camera_calibration.json` (e.g., `teste_partida`), exporter emits `calibration: {source: "precomputed", disagreement_metres: null}`.
  - `clamped`: **Lost** in existing `batch_*.json` (only `x_metres`, `y_metres` were saved; `ProjectedPosition.clamped` was discarded). For new runs, saving `clamped` in `batch_*.json` (schema v4) is trivial. For existing `batch_*.json` without `clamped`, re-export either sets `clamped: false` or uses the unrounded exact-edge check (documented as approximate).

### 9.2 Affected Files & Incremental Plan (Main Stays Releasable at Every Step)

| Step | Scope | Size | Files & Tests Affected |
| --- | --- | :---: | --- |
| **1. Docs & Contract Freeze** | Approve this proposal, promote to `docs/reference/tracking-json-v2.md`. | **S** | `docs/reference/tracking-json-v2.md`, `docs/README.md`, `docs/reference/examples/` |
| **2. Java Core v2 Reader (Backward-Compatible)** | Read both v1 (implicit) and v2 files; keep all metrics bit-identical; expose quality fields on domain model. | **M** | `java_core/.../io/dto/{TrackingFileDTO,FrameDataDTO,EntityDTO}.java` + new `CalibrationDTO.java`, `SegmentDTO.java`; `JsonFrameParser.java`; `model/{FrameData,Entity}.java`; unit + hostile-input tests in `java_core/src/test/.../io/JsonFrameParserTest.java` |
| **3. Python Validator v1+v2** | Auto-detect `schema_version`; validate both v1 (strict) and v2 (strict). | **S** | `cv_pipeline/src/validate_output.py`, `cv_pipeline/tests/test_validate_output.py` |
| **4. Python Pipeline Checkpoints & Exporter** | Persist `clamped` in `batch_*.json`; add `--contract-version {1,2}` to `exporter.py` (default `1` initially); wire `camera_calibration.json` provenance in `pipeline.py`. | **M** | `cv_pipeline/src/pipeline.py`, `pipeline_checkpoint.py`, `exporter.py`, `export_rules.py`, `pipeline_cli.py`, `config.py`; tests in `cv_pipeline/tests/test_exporter.py`, `test_pipeline.py` |
| **5. Inbox Sidecar (`calibration.json`)** | Optionally publish trimmed `calibration.json` and `tracking_schema_version` in `match.json` (format v1 forward-compatible). | **S** | `cv_pipeline/src/inbox_publish.py`, `docs/reference/inbox-format-v1.md`, `cv_pipeline/tests/test_inbox_publish.py` |
| **6. API Quality Summary & UI (TA-183)** | Add additive `quality_summary` to `PlayerStats` / REST API; display quality & coverage badges in Tauri/JavaFX UI. | **M** | `java_core/.../model/PlayerStats.java`, `service/strategy/DistanceSpeedStrategy.java`, `controller/AnalyticsController.java`; `desktop-pilot/src/...`; `frontend/src/...` |
| **7. Flip Default Exporter to v2** | Change `exporter.py` default from `--contract-version 1` to `2` after all consumers support v2. | **S** | `cv_pipeline/src/exporter.py`, `cv_pipeline/README.md` |

---

## 10. Test Plan

1. **Schema validation (v1 & v2):**
   - `validate_output.py` accepts v1 examples (no `schema_version`) and rejects v2 fields in a v1 file.
   - `validate_output.py` accepts v2 examples (`schema_version: 2`) and rejects missing `calibration` / `confidence` / `clamped` in a v2 file.
2. **Round-trip equivalence (v1 → v2 → v1):**
   - Exporting the same frame sequence with `--contract-version 2` and stripping v2-only fields (`schema_version`, `segments`, `frames[].calibration`, `entities[].confidence`, `entities[].clamped`, `entities[].observed`) must produce a **byte-for-byte identical** v1 payload to `--contract-version 1`.
   - Running `java_core` `AnalyticsService` (distance, max speed, sprints, acceleration, possession, heatmap) on a v1 file and its equivalent v2 file must produce **bit-identical** metric outputs.
3. **Hostile / malformed inputs:**
   - `schema_version: 0`, `schema_version: 3`, `schema_version: "2"`, `schema_version: null` → rejected with clear error.
   - `confidence: -0.1`, `1.5`, `NaN`, `Infinity`, `"high"` → rejected by validator; safely handled/rejected by Java.
   - `disagreement_metres: -1.0`, `NaN`, `1e9` → rejected.
   - Unknown `calibration.source` (e.g. `"magic_ai"`) → error in validator, capped `WARN` + `"unknown"` in Java.
   - Overlapping or inverted `segments` (`start_frame > end_frame`) → rejected.
   - Path traversal in `match_info.calibration_file` (e.g. `"../secret.json"`) → rejected.
   - UTF-8 BOM on v2 file → rejected by `validate_output.py`.

---

## 11. Open Decisions for the Project Owner

1. **Default `--contract-version` rollout:** Should `exporter.py` default to `1` until `java_core` v2 is merged (recommended), or switch to `2` immediately in the same PR?
   - *Recommended default:* Keep default `1` in Step 4, flip to `2` in Step 7 so `main` is always releasable.
2. **Coarse `quality` thresholds:** Are the proposed consumer-derived thresholds (`clamped == true`, `confidence < 0.40`, `disagreement_metres > 1.0 m`, or `propagated_single` → `low`) acceptable for TA-183?
   - *Recommended default:* Yes; keep thresholds configurable in `java_core` / UI rather than hardcoded in `tracking.json`.
3. **TA-182 video overlay sidecar:** Confirm Option (d) — separate `calibration.json` sidecar in the inbox run folder instead of embedding 3×3 matrices in `tracking.json`.
   - *Recommended default:* Option (d) (`calibration.json` sidecar).
4. **Optional `segments` in v2.0:** Confirm defining `segments` as optional in v2.0 while deferring shot-change detection to a later issue.
   - *Recommended default:* Optional in v2.0, deferred producer.
