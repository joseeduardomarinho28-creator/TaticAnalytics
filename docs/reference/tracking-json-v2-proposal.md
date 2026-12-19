# Tracking JSON v2 Contract Proposal (TA-160)

**Status:** Superseded by the frozen [Tracking JSON v2 contract](tracking-json-v2.md) (approved 2026-12-19, TA-198). Kept for history only; the contract prevails.  
**Authoritative v1 reference:** [Tracking JSON v1 contract](tracking-json-v1.md)  
**Evidence base:** [TA-195 — Observed vs. Estimated Positions](../../cv_pipeline/docs/research/ta195-observed-vs-estimated.md)  
**Related issues:** TA-160 (v2 contract), TA-181 (local inbox v1), TA-182 (rings over video), TA-183 (UI quality & coverage), TA-188 (`pitch_coverage.py`), TA-192 (time-weighted smoothing), TA-195 (observed vs. estimated audit)

---

## 1. Decision Summary & Evidence

On **2026-12-19**, the project owner decided that Tracking JSON v2 **must include a coordinate-quality signal** rather than shipping a standalone `observed` boolean.

Evidence from [TA-195](../../cv_pipeline/docs/research/ta195-observed-vs-estimated.md):
- **Presence is 100% observed today (`0%` interpolated / carried over):** Every exported player, referee, and ball in `tracking.json` v1 is tied to a detection associated in that exact frame. Lost tracker states and missed ball detections produce no entities. The pipeline keeps frames without calibration in v1 with empty entities (pipeline.py:453–457, exporter.py:157–199 and the v1 contract). Only v2 distinguishes these frames from calibrated frames with no entities. A plain `observed` boolean would be `true` on 100% of entities today.
- **Coordinate quality varies substantially:**
  - Person boxes from Ultralytics BoT-SORT (`BOTrack`) are **Kalman-corrected**, not raw YOLO boxes.
  - On `noruega`, TA-195 classified 13,197 of 13,436 player positions (98.22%) as propagated. Its proxy cannot distinguish blends. Of 1,767 frames, 1,149 lack a matrix and 1,151 have empty entities. Of the 618 frames with a matrix, 12 are keyframes, 518 are blended, and 88 are single-source.
  - Boundary clamping in `pitch_filter.py` snaps near-touchline detections within `margin_metres` to `[0, 105] x [0, 68]` (proxy: **0.75%** of players on `teste_partida`, **0.54%** of players and **10.33%** of ball on `noruega`).
- **Breaking constraint in v1:** `JsonFrameParser` (`java_core`) configures `DeserializationFeature.FAIL_ON_UNKNOWN_PROPERTIES = true` and **rejects the entire file (`IOException`)** on any unknown field at root, frame, or entity level. Adding any field requires an explicit v2 contract.

Therefore, v2 introduces:
1. Explicit `schema_version: 2` at the root.
2. **Per-frame calibration provenance** (`calibration`) carrying `source` and `disagreement_metres` (avoiding repeating frame-level camera data on every entity).
3. **Per-entity coordinate-quality fields** (`confidence`, `clamped`) while keeping `observed` **reserved** (omitted in v2.0, reserved for future gap-filling and tracker coasting).
4. **Optional clip-level `segments`** (deferred from mandatory v2.0 producer output; schema slot defined as optional so v2 readers accept it without a v3 bump).
5. **No 3x3 homographies embedded in `tracking.json`** — TA-182 (rings over video) is served by a separate `calibration.json` sidecar referenced via the canonical reference defined in §5.

The estimated tracking payload grows by **about 45%** on both measured clips with the current `indent=2` serialization (§3.2). Compact serialization and shorter field names could reduce the overhead. Omitting default-valued fields could also help if a revised contract defines their absence semantics. This proposal keeps the v2 quality keys mandatory.

---

## 2. Proposed Schema (`schema_version: 2`)

Encoding: **UTF-8 without BOM** (unchanged from v1).

### 2.1 Root & `match_info`

| Field | JSON type | Required | Range / Enum | Meaning | Producer | Consumer behaviour |
| --- | --- | --- | --- | --- | --- | --- |
| `schema_version` | Integer | Yes (v2) | `2` | Contract major version. | Exporter | Dispatch exclusively by §6.1. |
| `match_info` | Object | Yes | Same as v1 + optional `calibration_file` | Source video metadata. | `exporter.py` | Same as v1; `calibration_file` (optional relative filename string, no path separators) ignored by analytics metrics, used by video overlay consumers (TA-182). |
| `segments` | Array of objects | No | Non-overlapping inclusive intervals | Clip annotations (§4). | Deferred | Missing or empty leaves coverage unspecified. |
| `frames` | Array of objects | Yes | `>= 1` item, decoding order | Per-frame observations (v1 structure plus required `calibration`). | `exporter.py` | Same as v1. |

### 2.2 Frame Object (`frames[]`)

| Field | JSON type | Required | Range / Enum | Meaning | Producer | Consumer behaviour |
| --- | --- | --- | --- | --- | --- | --- |
| `frame_id` | Integer | Yes | `1..2147483647`, contiguous | 1-based decoded frame index. | `exporter.py` | Same as v1. |
| `timestamp` | Number | Yes | Finite, strictly increasing, `>= 0` | Export-clock seconds (`round(frame_id / frame_rate, 3)`). | `exporter.py` | Same as v1. |
| `calibration` | Object or `null` | Yes (v2) | Object when calibrated; `null` when uncalibrated | Per-frame homography provenance from `camera_motion.py`. | `exporter.py` | `null` on uncalibrated frames (`entities` must be `[]`). See §6.2 for v1 defaults. |
| `calibration.source` | String | Yes (when calibration is an object) | `keyframe`, `propagated_blended`, `propagated_single`, `precomputed`, `unknown` | Matrix provenance. | Exporter | Enum handling in §8. |
| `calibration.disagreement_metres` | Number or null | Yes (when calibration is an object) | Finite in `[0, 1000]`, rounded to two decimals, or null | Divergence between projections of common image samples through the two candidate homographies, in metres. | Exporter | Null if unavailable or inapplicable. Only blended provenance can carry a number. |
| `entities` | Array of objects | Yes | Up to 256 total entities including referees, with up to 22 players and one ball | Tracked entities in this frame (`[]` if uncalibrated or empty). | `exporter.py` | Enforce the v2 frame cap (§8). |

**Calibration mapping** (camera_motion.py:165–172, 499–532, 555–599, 1051–1064)

`FrameCalibration` carries `sides`, `next_weight` and `disagreement_metres`. The report serializes the first two as `sources` and `next_keyframe_weight`. Apply the following rules to verified provenance, after testing whether the matrix is absent (emit `calibration: null`).

- `keyframe` identifies a direct hand-clicked matrix for the same frame (self-keyframe entry with zero matches).
- `propagated_blended` identifies a valid scenery-matched matrix with a recorded blend weight. A weight on an unsuccessful calibration does not qualify.
- `propagated_single` identifies an accepted scenery-matched matrix using one viable neighbouring keyframe, with or without a fade correction from nearby blends. The report can list two attempts because `sources` also includes failed sides.
- `precomputed` identifies an explicitly recorded external matrix ingestion origin where no more specific verified method is available. It carries no quality ranking. A verified report method takes precedence.
- `unknown` identifies a known matrix with unresolved provenance, including experimental ground-flow output until that path records sufficient method provenance. An absent cache or discarded report metadata is insufficient to infer `precomputed`.

### 2.3 Entity Object (`frames[].entities[]`)

| Field | JSON type | Required | Range / Enum | Meaning | Producer | Consumer behaviour |
| --- | --- | --- | --- | --- | --- | --- |
| `id`, `type`, `team_id`, `x`, `y` | Same as v1 | Yes | Same as v1 | Identity, class, team, pitch metres. | `exporter.py` | Identical to v1. |
| `confidence` | Number or null | Yes (v2) | Finite in `[0, 1]`, rounded to three decimals, or null | Associated detection score. | Exporter | Null when unavailable. |
| `clamped` | Boolean or null | Yes (v2) | `true`, `false`, or null | OR of the two effective boundary adjustments (§3.1). | Exporter | Null when historic checkpoint evidence is insufficient. False certifies neither adjustment changed the coordinates. |
| `observed` | Reserved | Forbidden in v2.0 | Omit | All exported entities are associated with an in-frame detection. | Omitted | A future version must define gap-filling and coasting, including short ball gaps and their effects on metrics, before admitting false. |

---

## 3. Design Evaluation: Coordinate-Quality Signal (Item 1)

### 3.1 Placement: Per-Frame vs. Per-Entity vs. Derived

| Signal | Location | Interpretation |
| --- | --- | --- |
| `calibration.source`, `disagreement_metres` | Per frame | Entities share one homography. Disagreement measures divergence between projections. Absolute spatial error remains unmeasured. |
| `confidence` | Per entity | Score of the detection associated with this entity in this frame. People are projected from tracker-corrected boxes. The ball score comes from the dedicated detector. Scores across detectors or configurations lack shared calibration. Neither Kalman uncertainty nor spatial error is measured. Tracker-introduced position uncertainty remains unmeasured. |
| `clamped` | Per entity | True if either the pitch filter changed an accepted position within its margin or the exporter adjusted either axis within its own tolerance. Both clamp to pitch bounds. Coordinate rounding alone never sets the flag (pitch_filter.py:64–73, exporter.py:279–311, 389–398). |
| Solver diagnostics and raw coordinates | Internal | Blend weights, inliers, match counts and pre-adjustment coordinates are outside the tracking contract. |
| `quality` | Derived by consumer | First matching rule below wins. The thresholds are unvalidated UI policy. |

1. **Low** if clamped is true, a known confidence is below 0.40, a known disagreement exceeds 1.0 m, or the source is single-source.
2. **Medium** if the source is blended with known disagreement at most 1.0 m, or known confidence is in `[0.40, 0.70)`.
3. **High** if the source is a keyframe, clamped is false, and known confidence is at least 0.70.
4. **Unknown** otherwise. The available evidence did not establish a bucket. This also occurs in v2, including a blended frame with unavailable disagreement and high confidence.

### 3.2 File Size Impact Estimate

The v1 sizes are measured. Increments use UTF-8, LF, and the exporter's `indent=2` serialization (exporter.py:246), including commas, spaces and newlines. Per-frame bytes are 98 for keyframe, 108 for blended with `0.42`, 107 for single-source, 101 for precomputed, 97 for unknown and 27 for null calibration. Non-blended objects use null disagreement. Budget 59 bytes per entity with confidence `0.842` and clamped `false`, and 23 bytes for the root version. Actual increments vary with numeric spelling and flag values. This estimate excludes optional segments and the optional sidecar reference (44 more bytes for the example basename).

| Clip and assumptions | v1 bytes | Frame bytes added | Entity bytes added | Projected v2 bytes | Increase |
| --- | ---: | ---: | ---: | ---: | ---: |
| `teste_partida`, 1,248 frames modeled with unknown provenance, 26,633 entities including 1,794 referees | 3,736,503 | 121,056 | 1,571,347 | 5,428,929 | 45.29% |
| `noruega`, 1,767 frames with the §1 source mix, 14,222 entities including 360 referees | 2,081,239 | 97,559 | 839,098 | 3,017,919 | 45.01% |

## 4. Clip-Level `segments` (Item 2)

The original TA-160 issue proposed a `segments` array marking `usable: true/false` stretches with a `reason` (`shot` for camera cut/replay, `mapping` for calibration failure).

**Recommendation: Define `segments` as an optional root field in the v2 schema now, but DEFER producer emission to a follow-up task.**

**Justification:**
1. Today, `cv_pipeline` does **not** have a shot-change / replay detector. In v2, uncalibrated stretches are represented by consecutive frames with `"calibration": null` and `"entities": []`.
2. Reserving the optional `segments` field in v2.0 (`[{"start_frame": 1, "end_frame": 400, "usable": true, "reason": null}, ...]`) means when shot-change detection is added later, the producer can start emitting `segments` without breaking v2 readers or bumping to v3.
3. Consumers that want to display uncalibrated stretches today can derive them directly from `frames[].calibration == null` (or from `pitch_coverage.py`, TA-188).

**Defined `segments[]` shape (when present):**
- `start_frame` (Integer, `>= 1`), `end_frame` (Integer, `>= start_frame`), `usable` (Boolean), `reason` (`null` when `usable == true`; `"shot" | "mapping" | "occluded" | "unknown"` when `usable == false`).
- All four keys are required. Bounds are inclusive, sorted by `start_frame`, non-overlapping, and within `[1, total_frames]`. Uncovered frames have no segment classification. A usable segment cannot contain a frame with null calibration. An unusable segment with reason `mapping` contains only null-calibration frames. Other unusable reasons may cover either calibration state. Null calibration always means unavailable mapping, including outside segments. Segments are informative and do not gate default metrics.

---

## 5. Soft Question for TA-182: Pitch Metres → Video Pixels (Item 3)

To draw tactical rings over the video in TA-182, the desktop app needs to map pitch metres `(x, y)` back to video pixels `(u, v)` per frame (including lens distortion `k1` from `camera_motion.py:Lens.distort`).

### Options Evaluated

| Option | Size and implementation trade-off |
| --- | --- |
| (a) Per-frame matrices in tracking | Adds the serialized lens and per-frame matrix records to every tracking payload. Estimate by serializing the selected matrices, precision, layout and null entries. |
| (b) Keyframes plus app-side propagation | Small matrix payload. A port to OpenCV outside Python is possible and requires the decoded source frames, feature matching, RANSAC, solver settings, lens and temporal fading. Keyframe matrices alone are insufficient. |
| (c) Entity pixel points | Adds two numbers per entity and supplies an anchor. A pixel anchor alone cannot determine the projected shape of a ring defined in metres. |
| (d) Separate sidecar | Moves matrix serialization out of analytics payloads. `match_info.calibration_file`, when present, still adds bytes. The 963,065-byte local source report has 1,767 entries, 1,149 without a matrix. It includes diagnostics, so measure the proposed trimmed serialization independently per clip. |

**Recommendation: (d).** In an inbox run, `match.json.calibration_file` is the canonical reference. A tracking-level `match_info.calibration_file` is a fallback if the descriptor has no reference. If both are present they must agree, otherwise disable the overlay. Neither reference is required. Publish the sidecar under the fixed basename `calibration.json`. Apply the reader-side filename rule in §8 to every lookup.

Sidecar v1 uses independent integer `schema_version: 1`, `video_sha256` of the original calibrated video, and video metadata with decoded dimensions, frame count, orientation and timestamp time base. Carry `lens: {width, height, k1}` and `frames` entries with 1-based decoded `frame_index` aligned to tracking `frame_id` and `matrix_undistorted_pixel_to_metre` (3×3 or null). The current source report already records the source digest and metadata (camera_motion.py:1308–1315). Null matrices and omitted indexes both disable the overlay for that frame. Never reuse neighbouring geometry. Null tracking calibration disables the overlay too.

Select by decoded frame index. For a time-based player, map presentation timestamps to decoded frame indices using the source video's timeline, time base and first displayed PTS as the playback origin. The tracking exporter starts at `1 / fps` before rounding. Its timestamps are not source PTS. Verify the source hash, dimensions, orientation and frame alignment before enabling the overlay. Sidecar v1 supports only the original calibrated video. An annotated derivative requires a future contract for source binding, frame mapping, and any encoded crop, rotation or scale. On the original video, apply the player's display transform for crop, rotation, scale and letterbox offsets. Disable the overlay if the video binding, frame alignment or display transform is missing or inconsistent.

Invert the matrix, project homogeneous pitch points, and divide by the denominator to obtain undistorted calibrated-image pixels. Reject non-finite or near-zero denominators after projective normalization. As in the existing overlay, use the depth sign at the pitch projection of the lower image centre `(width / 2, height × 0.6)` to establish the visible side. Skip points behind the camera and excessively far outside the lens model. Apply `Lens.distort` around the image centre using half-width normalization, 20 iterations and a radius-squared cap of 2.5 (camera_motion.py:63–89, 185–220). The result is in distorted pixels of the calibrated image. Sample the ring in pitch space, break paths at invalid samples, and clip visible segments to image and viewport bounds before converting to drawing coordinates.

## 6. Bidirectional Compatibility & System Impact (Item 4)

### 6.1 Version Negotiation Rule

| Root `schema_version` token | Dispatch in the new Java reader and Python validator |
| --- | --- |
| Key absent | v1 only |
| JSON integer `2` | v2 only |
| Any other token, including integer `1`, null, strings, decimals, exponent-form numbers and booleans | Reject with a version diagnostic |

In v2, `calibration` on every frame and `confidence` and `clamped` on every entity are mandatory keys. Null is allowed as defined in §2. Missing keys are errors. The same presence rule applies to both children of a calibration object. Apply legacy quality defaults only when reading v1.

### 6.2 Compatibility Matrix

| Reader \ File | v1 file (no `schema_version`) | v2 file (`schema_version: 2`) |
| --- | --- | --- |
| **v1 reader** (current `java_core` `JsonFrameParser`, current `validate_output.py`) | **Valid** (existing behaviour). | **Rejected** (first unknown property encountered, with Java reporting `unexpected field` and Python `unexpected fields`; no guaranteed version diagnostic). **Mitigation:** proposed exporter flag `--contract-version 1` (default `1` during transition, `2` once all consumers ship v2). |
| **v2 reader** (upgraded `java_core` `JsonFrameParser`, upgraded `validate_output.py`) | **Valid.** Defaults applied: `calibration = {source: "unknown", disagreement_metres: null}`, `confidence = null`, `clamped = null`, `segments = []`; presence is implicit. | **Valid.** Full v2 validation and quality fields populated. |

### 6.3 Component-by-Component Impact
- **Python exporter (`cv_pipeline/src/exporter.py`):** Add `--contract-version {1, 2}` (default `1` until Java/UI v2 lands, then flip default to `2`). When `1`, strip v2 fields and validate against v1 rules so legacy consumers remain supported.
- **Python validator (`cv_pipeline/src/validate_output.py`):** Auto-detect version from root `schema_version` (missing = `1`). Enforce strict key sets per version (v1 remains 100% strict; v2 enforces v2 keys, ranges, and enums).
- **Java Core (`JsonFrameParser` + DTOs):** Inspect `schema_version` at root. Keep `FAIL_ON_UNKNOWN_PROPERTIES = true` for both v1 and v2 DTOs (no silent swallowing of typos). If `schema_version` is missing, deserialize with v1 rules and apply defaults; if `2`, deserialize v2 fields and validate ranges.
- **Tauri Rust inbox (`desktop-pilot/src-tauri/src/inbox.rs`):** Treats `tracking.json` as an opaque file (SHA-256 hash + multipart upload to `java_core`). **No breaking change** in `inbox.rs`; `TRACKING_MAX` (640 MiB) already has ample headroom.
- **Inbox format (`inbox_publish.py`, `docs/reference/inbox-format-v1.md`):** **No version bump needed for `match.json` (`format_version: 1`)** because `inbox-format-v1.md:26` explicitly mandates forward compatibility (consumers ignore unknown fields). Optional additions like `tracking_schema_version: 2` and `calibration_file: "calibration.json"` can be added backward-compatibly.
- **JavaFX app (`frontend/`) & Tauri React app (`desktop-pilot/`):** Both consume the Java REST API. JavaFX also reads the raw file in `TrackingFileValidator` before upload. Its current syntax/envelope scan accepts additional root keys. Exercise upload through this entry point. Existing endpoints remain backward-compatible; new quality fields are additive in API responses.

---

## 7. Impact on Metrics & UI (Item 5)

### 7.1 Default Metric Behaviour (Bit-Identical Guarantee)
- **Rule:** For v1 files (and by default for v2 files), **distance, max speed, sprints, acceleration/deceleration, possession, and heatmaps MUST remain bit-identical** to current `java_core` results. No silent filtering or exclusion by quality threshold by default.
- **Verification:** This is an acceptance requirement pending the tests in §10. Changing default metric totals would invalidate historical comparisons and surprise analysts.

### 7.2 Quality Attribution (Opt-In / Additive Metadata)
Instead of silently dropping low-quality positions, `java_core` can expose additive quality summaries alongside existing metrics (feeding **TA-183**):
- **Per-player stats (`PlayerStats` / `/api/v1/analytics/player/{id}/stats`):** Add an optional `quality_summary` block:
  - `total_observations`, `low_quality_observations`, `clamped_observations`, `propagated_observations`
  - `low_quality_distance_share` (0.0–1.0): fraction of distance accumulated from steps touching a `low`-quality position.
- **Per-match summary:** Expose calibration-source breakdown (`keyframe` / `propagated_blended` / `propagated_single` / `precomputed` / `unknown` / `uncalibrated` frame counts), complementing **TA-188** (`pitch_coverage.py`) regional coverage. Counts reconcile to total frames. Keep unresolved v1 calibration in unknown.
- **Time-weighted smoothing (TA-192):** Quality signals (`disagreement_metres`, `confidence`) could inform an opt-in weighting policy after validation, while keeping the default unweighted for v1.
- **UI (TA-183):** Display a **position quality & coverage indicator** (e.g., % calibrated frames, % propagated homography, % clamped) rather than an "estimated ring", since 0% of positions are interpolated.

---

## 8. Security & Robustness (Item 7)

For v2 tracking and sidecar v1, reject duplicate keys, unknown fields, wrong scalar types and scalar coercions. Reject non-finite numbers and out-of-range values, including confidence outside `[0, 1]` or disagreement outside `[0, 1000]`, in both Python and Java. Reject malformed segments and required-field omissions. Preserve the historical v1 field semantics. The only v2 field-validation exception is an unknown string enum for `calibration.source` or an unusable segment's `reason`. The validator rejects it. Java maps it to `unknown` and emits at most ten sanitized WARN entries per parse, each capped at 256 characters. Cap and sanitize diagnostics generally, with no raw payload dumps.

Apply a 640 MiB tracking byte ceiling or the lower applicable multipart limit, and a 64 MiB sidecar ceiling. Proposed structural limits are depth 16, string length 4,096 characters, 1,000,000 frames, and 256 entities per v2 frame, alongside the v1 player and ball limits. Segments cannot outnumber frames. Enforce byte and structure limits during reading, before building unbounded arrays or strings.

There is no sidecar reader today. The current inbox reads a fixed `tracking.json` under a restricted canonical local run directory and rejects reparse points. The new reader must confine the canonical sidecar path to that same run directory and open a regular local file without following symlinks or reparse points. Guard against path replacement during validation and open. When reading a reference, permit a single ASCII basename matching `[A-Za-z0-9_-]{1,64}\.json`, excluding Windows reserved device names. Forbid ADS, separators, alternate paths, trailing dots and spaces. Check the opened file and enforce the byte ceiling with bounded reads.

Validate sidecar version, unique ascending frame indexes aligned with tracking and within the declared frame count, positive integer dimensions at most 16,384, lens/video dimension agreement, finite `k1` in `[-0.25, 0.25]`, and finite 3×3 matrices. Normalize each matrix by its largest absolute coefficient before inversion. Require a finite inverse and a 2-norm condition number at most `10^8`. For projective division, reject denominators with absolute value at most `10^-9` after scaling the applied matrix to unit maximum absolute coefficient. These proposed admission limits require testing with representative calibrations. A malformed field, unsupported sidecar or mismatch disables the overlay and surfaces a bounded diagnostic while leaving analytics and playback available.

## 9. Affected Files, Reprocessing & Incremental Implementation Plan (Item 6)

### 9.1 Reprocessing & Backfill Analysis
Kaggle summaries report re-export times of approximately 0.9–1.5 s. Those are measurements for the historical runs.

- Checkpoints retain the associated confidence for players, referees and ball. Current reconstruction only fills the score map for people. Carry the ball score through reconstruction too, attaching it to its observation through filters and ID normalization (pipeline.py:332–388, 455–485). Use null where a historical score is unavailable.
- Retain verified, frame-aligned provenance across ingestion, caching and re-export. The current loader retains lens and matrices and drops provenance, including for external reports (pipeline_checkpoint.py:123–164, camera_motion.py:1015–1031). Without a work directory the generated report is temporary. Capture metadata before it is discarded. Use unknown for calibrated frames without verified provenance and null calibration for frames without a matrix.
- Persist the pitch-filter adjustment in future checkpoints and combine it with the exporter adjustment. Old batches lost raw coordinates and the first flag. An effective exporter adjustment can still prove true. Otherwise emit null or reprocess to recover an exact boolean. A boundary coordinate alone is insufficient evidence. Keep unknown v1 clamping distinct from verified v2 false.

### 9.2 Affected Files & Incremental Plan (Main Stays Releasable at Every Step)

| Step | Scope | Size | Files & Tests Affected |
| --- | --- | :---: | --- |
| **1. Docs & Contract Freeze** | Approve this proposal, promote to `docs/reference/tracking-json-v2.md`. | **S** | `docs/reference/tracking-json-v2.md`, `docs/README.md`, `docs/reference/examples/` |
| **2. Java Core v2 Reader (Backward-Compatible)** | Read both v1 (implicit) and v2 files; keep all metrics bit-identical; expose quality fields on domain model. | **M** | `java_core/.../io/dto/{TrackingFileDTO,FrameDataDTO,EntityDTO}.java` + new `CalibrationDTO.java`, `SegmentDTO.java`; `JsonFrameParser.java`; `model/{FrameData,Entity}.java`; unit + hostile-input tests in `java_core/src/test/.../io/JsonFrameParserTest.java` |
| **3. Python Validator v1+v2** | Auto-detect `schema_version`; validate both v1 (strict) and v2 (strict). | **S** | `cv_pipeline/src/validate_output.py`, `cv_pipeline/tests/test_validate_output.py` |
| **4. Python Pipeline Checkpoints & Exporter** | Persist `clamped` in `batch_*.json`; add `--contract-version {1,2}` to `exporter.py` (default `1` initially); wire `camera_calibration.json` provenance in `pipeline.py`. | **M** | `cv_pipeline/src/pipeline.py`, `pipeline_checkpoint.py`, `exporter.py`, `export_rules.py`, `pipeline_cli.py`, `config.py`; tests in `cv_pipeline/tests/test_exporter.py`, `test_pipeline.py` |
| **5. Inbox Sidecar (`calibration.json`)** | If approved, publish and read the versioned sidecar and canonical reference per §§5 and 8. | **S** | `cv_pipeline/src/inbox_publish.py`, `docs/reference/inbox-format-v1.md`, `cv_pipeline/tests/test_inbox_publish.py` |
| **6. API Quality Summary & UI (TA-183)** | Add additive `quality_summary` to `PlayerStats` / REST API; display quality & coverage badges in Tauri/JavaFX UI. | **M** | `java_core/.../model/PlayerStats.java`, `service/strategy/DistanceSpeedStrategy.java`, `controller/AnalyticsController.java`; `desktop-pilot/src/...`; `frontend/src/...` |
| **7. Flip Default Exporter to v2** | Change `exporter.py` default from `--contract-version 1` to `2` only after the gate below passes. | **S** | `cv_pipeline/src/exporter.py`, `cv_pipeline/README.md` |

### 9.3 Default-Flip Gate

The exporter flag does not exist yet. Keep the initial producer default at v1. Before flipping, verify the direct exporter and pipeline CLI, checkpoint re-exports, validation and inbox publication, Rust multipart transport, Java annotation and metrics flows, JavaFX preflight and upload, Tauri flows and deployed reader versions. Exercise an explicit rollback to v1 through each producer path and confirm its payload is accepted by deployed legacy readers.

---

## 10. Test Plan

1. Validate both fixture versions with upgraded readers. Reject v2 additions in v1, missing required v2 keys, incoherent segments and any `observed` field in v2.0. Exercise calibrated empty and uncalibrated frames and every allowed null.
2. Compare exports from the same observations and serializer after stripping v2-only fields, including `match_info.calibration_file`. Require identical bytes with the same ordering, indentation, newline convention and numeric precision. For arbitrary v1 input require semantic equivalence and numeric value preservation.
3. Compare the old reader with the new reader on the same v1 inputs. Separately compare equivalent v1 and v2 inputs on the new reader. Include gaps and fixtures with non-null distance, speed, sprint, acceleration/deceleration, possession and heatmap outputs. Bit-identical results are required and remain unverified.
4. Cover rejected version tokens from §6.1, duplicate keys, coercion, UTF-8 BOM in v2, structural limits, invalid numeric tokens, wrong enum types and the unknown-enum string exception. Verify the existing Python validator rejects a BOM.
5. Exercise JavaFX file preflight and server upload, then annotation and metric retrieval. Exercise inbox publication, multipart upload, the default-flip and rollback gate, and hostile sidecar cases including traversal, Windows device names, streams, links, size limits, mismatched video, malformed or ill-conditioned matrices and unsafe projection. Verify safe overlay failure.

## 11. Open Decisions for the Project Owner

1. **Default `--contract-version` rollout:** Should `exporter.py` default to `1` until the §9 rollout gate passes?
   - *Recommended default:* Keep default `1` in Step 4, flip to `2` in Step 7 so `main` is always releasable.
2. **Coarse `quality` thresholds:** Are the proposed consumer-derived thresholds (`clamped == true`, `confidence < 0.40`, `disagreement_metres > 1.0 m`, or `propagated_single` → `low`) acceptable for TA-183?
   - *Recommended default:* Yes; keep thresholds configurable in `java_core` / UI rather than hardcoded in `tracking.json`.
3. **TA-182 video overlay sidecar:** Confirm Option (d) — separate `calibration.json` sidecar in the inbox run folder instead of embedding 3×3 matrices in `tracking.json`.
   - *Recommended default:* Option (d) (`calibration.json` sidecar).
4. **Optional `segments` in v2.0:** Confirm defining `segments` as optional in v2.0 while deferring shot-change detection to a later issue.
   - *Recommended default:* Optional in v2.0, deferred producer.
5. **Backfill and provenance:** Approve null for unrecoverable historic clamping and unknown when a valid matrix lacks verified provenance, or require reprocessing before issuing v2 backfills.
   - *Recommended default:* Emit null for unrecoverable clamping and use `unknown` when a valid matrix lacks verified provenance.
6. **Version and invalid values:** Approve exact token dispatch, mandatory nullable keys, strict numeric rejection and Java's bounded unknown-enum exception.
   - *Recommended default:* Adopt the §6.1 dispatch table and mandatory v2 keys. Reject invalid numeric values deterministically and retain the bounded Java exception for unknown enum strings in §8.
7. **Segment gaps:** Approve inclusive intervals, unspecified uncovered regions, explicit null-calibration precedence and informational use in default metrics.
   - *Recommended default:* Use inclusive bounds, leave uncovered frames unclassified, give null calibration precedence, and keep segments informational for metrics.
8. **Quality signal limits:** Approve the documented limits for detector scores, projection disagreement and unmeasured tracker uncertainty. Confirm that the proposed buckets are unvalidated UI policy.
   - *Recommended default:* Adopt the documented limits and keep the buckets as unvalidated UI policy pending empirical validation.
