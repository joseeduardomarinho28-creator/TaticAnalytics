# Tracking JSON v2 contract

**Status:** Frozen contract (approved on 2026-12-19, TA-160 / TA-198). **Not implemented yet:** no producer emits v2 and no reader accepts it. See [Implementation status](#12-implementation-status).
**Previous version:** [Tracking JSON v1 contract](tracking-json-v1.md)
**Design history:** [v2 proposal](tracking-json-v2-proposal.md) (superseded)
**Evidence base:** [TA-195 — Observed vs. estimated positions](../../cv_pipeline/docs/research/ta195-observed-vs-estimated.md)
**Examples:** [v2](examples/tracking-v2-example.json) · [v1](examples/tracking-v1-example.json)

The key words MUST, MUST NOT, SHOULD and MAY are used as in RFC 2119. Everything that this document does not change stays as defined in the v1 contract, including UTF-8 **without** a BOM, coordinates in metres on a 105 × 68 m pitch, frame continuity and ID rules.

---

## 1. Purpose

v2 adds a **coordinate-quality signal** to the tracking file. Presence is already 100% observed in v1 (no position is interpolated or carried over), so a plain `observed` flag would be `true` on every entity. What varies is how good the coordinate is: which homography produced it, how much two candidate homographies disagreed, the detector score, and whether the position was clamped to the pitch boundary. v2 carries those facts. It does **not** embed 3×3 homographies (see [§9](#9-calibration-sidecar)).

## 2. Version dispatch

| Root `schema_version` token | Dispatch in the Java reader and the Python validator |
| --- | --- |
| Key absent | v1 only. |
| JSON integer `2` | v2 only. |
| Any other token, including integer `1`, `null`, strings, decimals, exponent-form numbers and booleans | MUST be rejected with a version diagnostic. |

A v2 file MUST contain `schema_version`. A file without it is v1 and MUST NOT contain any v2-only field.

## 3. Schema

### 3.1 Root and `match_info`

| Field | JSON type | Required | Range / enum | Producer | Consumer behaviour |
| --- | --- | --- | --- | --- | --- |
| `schema_version` | Integer | Yes | `2` | Exporter | Dispatch by [§2](#2-version-dispatch). |
| `match_info` | Object | Yes | v1 fields plus optional `calibration_file` | Exporter | As v1. |
| `match_info.calibration_file` | String | No | Single ASCII basename matching `[A-Za-z0-9_-]{1,64}\.json`; no path separators | Exporter | Ignored by analytics metrics. Used only by video-overlay consumers ([§9](#9-calibration-sidecar)). |
| `segments` | Array of objects | No | See [§3.5](#35-segments) | Not emitted in v2.0 | Missing or empty leaves coverage unspecified. |
| `frames` | Array of objects | Yes | At least 1 item, in decoding order | Exporter | As v1. |

The root MUST contain no other key.

### 3.2 Frame (`frames[]`)

| Field | JSON type | Required | Range / enum | Producer | Consumer behaviour |
| --- | --- | --- | --- | --- | --- |
| `frame_id` | Integer | Yes | `1..2147483647`, contiguous | Exporter | As v1. |
| `timestamp` | Number | Yes | Finite, `>= 0`, strictly increasing; `round(frame_id / frame_rate, 3)` | Exporter | As v1. |
| `calibration` | Object or `null` | Yes (key MUST be present) | Object when the frame has a calibration matrix; `null` otherwise | Exporter | `null` means the mapping is unavailable. `entities` MUST then be `[]`. |
| `calibration.source` | String | Yes, when `calibration` is an object | Enumeration in [§4](#4-enumerations) | Exporter | See [§4](#4-enumerations) for unknown values. |
| `calibration.disagreement_metres` | Number or `null` | Yes, when `calibration` is an object | Finite, `[0, 1000]`, rounded to two decimal places, or `null` | Exporter | `null` when unavailable or not applicable. Only `propagated_blended` MAY carry a number. |
| `entities` | Array of objects | Yes | At most 256 entities, of which at most 22 players and 1 ball; referees count toward the 256 | Exporter | Enforce the cap ([§8](#8-security-and-robustness)). |

`calibration.disagreement_metres` is the divergence, in metres, between the projections of common image samples through the two candidate homographies of a blend. It is **not** a measured spatial error.

A frame with a non-null `calibration` and `entities: []` (calibrated, nothing detected) is distinct from a frame with `calibration: null` (no mapping). The pipeline retains uncalibrated frames with empty entities (pipeline.py:455-457). v1 cannot tell them apart.

### 3.3 Entity (`frames[].entities[]`)

| Field | JSON type | Required | Range / enum | Producer | Consumer behaviour |
| --- | --- | --- | --- | --- | --- |
| `id`, `type`, `team_id`, `x`, `y` | As v1 | Yes | As v1 | Exporter | Identical to v1. |
| `confidence` | Number or `null` | Yes (key MUST be present) | Finite, `[0, 1]`, rounded to three decimal places, or `null` | Exporter | Score of the detection associated with this entity in this frame. `null` when unavailable. |
| `clamped` | Boolean or `null` | Yes (key MUST be present) | `true`, `false` or `null` | Exporter | `true`: the pitch filter or the exporter moved the position to the pitch boundary. `false`: neither changed it. `null`: evidence is insufficient (historic checkpoints). Rounding alone never sets the flag. |
| `observed` | — | **Forbidden in v2.0** | Omit | — | See [§7](#7-meaning-of-observed). |

`confidence` is the detector score. People are projected from tracker-corrected (Kalman) boxes and the ball score comes from a dedicated detector; scores from different detectors or configurations are not calibrated against each other. `confidence` does not measure tracker uncertainty or spatial error.

The exporter rounds disagreement and confidence as specified above. Readers evaluate the numeric value regardless of decimal spelling, so `0.42`, `0.420` and `4.2e-1` are equivalent.

On backfill, preserve the associated detector score, including the ball score, and emit `null` if unavailable. Persist the effective pitch-filter adjustment in future checkpoints and combine it with the effective exporter adjustment. Old batches lost the original coordinates and the first flag. An effective exporter adjustment can still prove `true`. Without it, the old batch alone proves neither boolean. Emit `null` for unrecoverable clamping or reprocess to recover the boolean. A boundary coordinate alone provides insufficient evidence.

### 3.4 Mandatory keys and nullable rules

In v2, `calibration` on every frame, `confidence` and `clamped` on every entity, and both children of a `calibration` object are mandatory **keys**. A missing key is an error. `null` is allowed where specified, including the inherited v1 rule for required `team_id`. Ball and referee entities MUST use `null`. Players MUST use integer `1` or `2`. When a v2 reader loads a v1 file, it applies the quality and segment defaults without changing any entity's `team_id`. Only ball and referee entities have a null `team_id` in a conforming v1 or v2 file. Legacy defaults ([§10](#10-compatibility)) apply only when reading v1.

### 3.5 Segments

`segments[]` is optional and **not emitted by producers in v2.0** (no shot-change or replay detector exists). The slot is defined now so a later producer can emit it without a v3 bump. Uncalibrated stretches are already visible as `calibration: null`.

The linked v2 example fixture includes `segments` solely to test reader acceptance.

Each item has four required keys:

| Field | JSON type | Range |
| --- | --- | --- |
| `start_frame` | Integer | `>= 1` |
| `end_frame` | Integer | `>= start_frame`, `<=` total frames |
| `usable` | Boolean | — |
| `reason` | String or `null` | `null` when `usable` is `true`; one of `shot`, `mapping`, `occluded`, `unknown` when `usable` is `false` |

Rules:

- Bounds are inclusive. Items MUST be sorted by `start_frame` and MUST NOT overlap. There MUST NOT be more segments than frames.
- Frames not covered by any segment have no classification.
- A usable segment MUST NOT contain a frame with `calibration: null`.
- An unusable segment with reason `mapping` MUST contain only `calibration: null` frames. Other unusable reasons MAY cover either calibration state.
- Null calibration always means the mapping is unavailable, including outside segments (it takes precedence).
- Segments are informational. Consumers MUST NOT use them to change default metrics.

## 4. Enumerations

`calibration.source`:

| Value | Meaning |
| --- | --- |
| `keyframe` | Directly hand-clicked matrix for this frame (self-keyframe entry with zero matches). |
| `propagated_blended` | Valid scenery-matched matrix with a recorded `next_keyframe_weight` between two keyframe sides. A weight on an unsuccessful calibration does not qualify. The only value that MAY carry a numeric `disagreement_metres`. |
| `propagated_single` | Accepted scenery-matched matrix using one viable neighbouring keyframe, with or without a fade correction. The report can list two attempts because `sources` also includes failed sides. |
| `precomputed` | Explicitly recorded external matrix ingestion origin with no more specific verified method. Implies no quality ranking. |
| `unknown` | A matrix exists but its provenance is unresolved (including experimental ground-flow output and v1 defaults). A missing cache or discarded report is not enough to infer `precomputed`. |

Apply this mapping to verified provenance after checking whether the matrix is absent (`calibration: null`). The calibration report serializes `FrameCalibration.sides` and `next_weight` as `sources` and `next_keyframe_weight` (camera_motion.py:1056-1061). Retain verified frame-aligned provenance across ingestion, caching and re-export, capturing it before a report is discarded. On re-export, use `unknown` for an existing matrix whose provenance remains unverified.

A verified report method takes precedence over `precomputed`. Producers MUST NOT emit values outside this list. Readers: the Python validator MUST reject an unknown `source`. The Java reader maps it to `unknown` and logs at most ten sanitized WARN entries per parse (each capped at 256 characters). The same rule applies to an unusable segment's `reason`. This is the **only** field-validation exception in v2.

## 5. Ranges, limits and rejection rules

These hardening requirements apply to v2 tracking. Preserve historical v1 reader behavior.

- Readers MUST reject duplicate keys, unknown fields, wrong scalar types, scalar coercions (for example `"7"` or `1.7` for an integer), non-finite numbers and out-of-range values, in both Python and Java. The only exception is the enumeration rule in [§4](#4-enumerations).
- Readers MUST reject malformed `segments` and omitted required keys, and MUST reject a UTF-8 BOM in v2 files.
- Maximum tracking file size: 640 MiB (or the lower applicable multipart limit).
- The structural limits proposed in proposal §8 become normative for v2 tracking: JSON depth 16, string length 4,096 characters, 1,000,000 frames and 256 entities per frame, including the v1 player and ball caps. Segments cannot outnumber frames. TA-197 owns sidecar-specific limits.
- Readers MUST enforce byte and structure limits while reading, before building unbounded arrays or strings.
- Diagnostics MUST be capped and sanitized; they MUST NOT dump raw payloads.

## 6. Derived quality bucket (consumer policy, non-normative)

The file stores **no** `quality` field. A consumer MAY derive a bucket for display. The rules and thresholds below are **unvalidated UI policy**, configurable in the consumer, and MUST NOT be written into `tracking.json`. First matching rule wins:

1. **Low** if `clamped` is `true`, a known `confidence` is below 0.40, a known `disagreement_metres` exceeds 1.0, or the source is `propagated_single`.
2. **Medium** if the source is `propagated_blended` with known disagreement at most 1.0, or a known `confidence` is in `[0.40, 0.70)`.
3. **High** if the source is `keyframe`, `clamped` is `false`, and a known `confidence` is at least 0.70.
4. **Unknown** otherwise (the evidence did not establish a bucket; for example a blended frame with unavailable disagreement and high confidence, or any v1-defaulted entity).

Quality fields feed additive summaries and indicators only. Default metrics (distance, speed, sprints, acceleration/deceleration, possession, heatmaps) MUST remain bit-identical to v1 results and MUST NOT silently filter by quality.

## 7. Meaning of `observed`

`observed` is **reserved** and MUST NOT appear in v2.0. Every exported entity is already associated with a detection in that exact frame: lost tracks, missed ball detections and uncalibrated frames produce no entities, never interpolated ones. A future version MUST define gap filling and coasting (including short ball gaps and their effect on metrics) before admitting `observed: false`.

## 8. Security and robustness

- Rejection and limit rules: [§5](#5-ranges-limits-and-rejection-rules).
- The inbox already confines tracking files to the run directory, rejects symlinks and reparse points, and uses bounded reads. Sidecar readers MUST confine sidecar access to the same run directory, MUST NOT follow symlinks or reparse points, and MUST apply bounded reads.
- A reference to a sidecar MUST be a single ASCII basename matching `[A-Za-z0-9_-]{1,64}\.json`, excluding Windows reserved device names; separators, alternate data streams, alternate paths, trailing dots and trailing spaces MUST be rejected.
- A malformed, unsupported or mismatched sidecar disables the video overlay and surfaces a bounded diagnostic. It MUST NOT affect analytics or playback.

## 9. Calibration sidecar

TA-182 (tactical rings over video) needs pitch-to-pixel matrices. v2 does **not** embed them in `tracking.json`; they live in a separate `calibration.json` published in the inbox run folder.

- Reference: in an inbox run, `match.json.calibration_file` is canonical; `match_info.calibration_file` is a fallback when the descriptor has none. If both exist they MUST agree, otherwise the overlay is disabled. Neither is required. The published basename is `calibration.json`.
- Frame alignment: sidecar `frame_index` equals tracking `frame_id` (1-based, decoded). A `null` matrix, an omitted index, or `calibration: null` in the tracking frame disables the overlay for that frame. Neighbouring geometry MUST NOT be reused.

TA-197 owns the sidecar specification and publishing. The delegated requirements come from the [v2 proposal](tracking-json-v2-proposal.md):

- Proposal §5 covers version and layout, original-video binding (SHA-256, dimensions, frame count, orientation and timestamp time base), lens and per-frame matrices, PTS-to-decoded-frame mapping, the player's crop, rotation, scale and letterbox transform, and safe inverse projection, lens distortion and ring clipping.
- Proposal §8 covers safe local opening and replacement checks, the 64 MiB bounded read ceiling, validation of version, indexes, dimensions, lens and matrix data, matrix normalization and inversion, and safe overlay failure. TA-197 verifies the proposed numerical admission limits for dimensions, `k1`, matrix conditioning and projection denominators with representative calibrations.

For the inbox layout see [Local inbox format v1](inbox-format-v1.md).

## 10. Compatibility

| Reader \ File | v1 file (no `schema_version`) | v2 file (`schema_version: 2`) |
| --- | --- | --- |
| **v1 reader** (current `JsonFrameParser`, current `validate_output.py`) | Valid (existing behaviour). | **Rejected.** Java throws an `IOException` with `unexpected field`. Python accumulates `unexpected fields` errors in its validation report. No version diagnostic is guaranteed. |
| **v2 reader** | Valid. Defaults: `calibration = {source: "unknown", disagreement_metres: null}`, `confidence = null`, `clamped = null`, `segments = []`. | Valid. Full v2 validation. |

Consequences:

- Producers MUST NOT hand a v2 file to a v1 consumer. The exporter keeps v1 as default until the rollout gate passes ([§12](#12-implementation-status)); `--contract-version {1, 2}` is planned for the exporter and does not exist yet. With `1` it strips v2 fields and validates against v1 rules.
- v2 readers keep `FAIL_ON_UNKNOWN_PROPERTIES = true` for both versions. The Java reader MUST NOT silently swallow typos.
- Readers MUST preserve the source schema version when applying v1 defaults. Count those frames under unknown calibration and exclude defaulted calibration from calibrated coverage and overlay eligibility. Empty v1 frames receive the same default regardless of whether calibration was available. Historical default metrics MUST remain bit-identical.
- `match.json` (`format_version: 1`) needs no bump: [inbox format v1](inbox-format-v1.md) requires consumers to ignore unknown fields.

## 11. Size note

With the exporter's current `indent=2` serialization, a v2 file is **about 45% larger** than the equivalent v1 file (measured estimate: 45.29% on `teste_partida`, 45.01% on `noruega`; bytes per frame 27 to 108, 59 per entity, 23 for the root version, excluding the optional `calibration_file` reference and segments). Compact serialization or shorter keys could reduce it but are outside this contract. The inbox limit (`TRACKING_MAX`, 640 MiB) has ample headroom.

## 12. Implementation status

**Planned, not implemented.** No producer emits v2 and no reader accepts it; current v1 behaviour is unchanged.

| Step | Issue | Scope |
| --- | --- | --- |
| Sidecar | TA-197 | `calibration.json` format and publishing. |
| Contract freeze | TA-198 | This document. |
| Java reader | TA-199 | Read v1 and v2, keep metrics bit-identical. |
| Python validator | TA-200 | Auto-detect version; strict v1 and v2. |
| Exporter | TA-201 | `--contract-version`, checkpoint provenance and `clamped`. Default stays v1. |
| API and UI | TA-202 | Additive quality summaries and indicators. |
| Default flip | TA-203 | Exporter default becomes v2 only after the rollout gate (all consumers read v2, rollback to v1 verified). |

### Rollout gate

Decision 11.1 in the proposal explicitly cites the §9.3 rollout gate. The full §9.3 gate therefore supersedes the narrower rollout wording in proposal §§6.2 and 6.3.

Keep v1 as the initial exporter default. Before flipping to v2, verify the direct exporter and pipeline CLI, checkpoint re-exports, validation and inbox publication, Rust multipart transport, Java annotation and metrics, JavaFX preflight and upload, Tauri flows and deployed reader versions. Exercise explicit rollback to v1 through each producer path and confirm that deployed legacy readers accept the resulting payloads.

The [proposal test plan](tracking-json-v2-proposal.md#10-test-plan) gates rollout:

1. Validate both fixtures with upgraded readers. Cover v1 rejection of v2 additions, required v2 keys, incoherent segments, forbidden `observed`, calibrated empty and uncalibrated frames, and all allowed nulls.
2. Compare same-observation exports byte for byte after stripping v2 additions, including `match_info.calibration_file`, with the same serializer settings. For arbitrary v1 input, verify semantic equivalence and numeric value preservation.
3. Compare old and new readers on v1, then equivalent v1 and v2 inputs on the new reader. Require bit-identical metrics, covering gaps and non-null distance, speed, sprints, acceleration/deceleration, possession and heatmaps.
4. Exercise invalid version and numeric tokens, duplicate keys, coercion, BOM rejection in v2 and the existing Python validator, structural limits, wrong enum types and the bounded unknown-enum exception.
5. Exercise JavaFX preflight and upload, annotation and metrics, inbox publication and multipart upload, the rollout and rollback paths, and hostile sidecar inputs including traversal, device names, streams, links, size limits, video mismatch, malformed or ill-conditioned matrices and unsafe projection. Verify safe overlay failure.

## 13. Decisions

Approved by the project owner on **2026-12-19**, all as recommended in the proposal:

1. **`--contract-version`:** the exporter stays on v1 until the rollout gate in [§12](#12-implementation-status) passes.
2. **Quality thresholds:** configurable in the consumer, not written to the file.
3. **Overlay calibration:** separate `calibration.json` sidecar (option d), not matrices in `tracking.json`.
4. **`segments`:** optional in v2.0, producer emission deferred.
5. **Old batches:** unrecoverable boundary clamping becomes `null`; unverified calibration provenance becomes `unknown`.
6. **Strict rejection:** only an absent `schema_version` (v1) or the integer `2`; invalid numeric values rejected; a single Java exception for unknown enumeration strings.
7. **Segments:** inclusive bounds, uncovered frames unclassified, null calibration takes precedence, informational for metrics.
8. **Quality-signal limits:** confidence is the detector score, disagreement is not a measured error, tracker uncertainty is not measured; high/medium/low is unvalidated policy.

Accepted cost: v2 files are about 45% larger, and the v1 Java reader rejects v2 files.
