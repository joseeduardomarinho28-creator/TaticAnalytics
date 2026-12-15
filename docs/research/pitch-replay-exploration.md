# Exploration Report: `pitch-replay` (TA-150)

This report documents a static and offline-execution exploration of [Sujar-Henry/pitch-replay](https://github.com/Sujar-Henry/pitch-replay) (MIT license) at commit **`ad04c016ee34b46ac389d6dbb6d4b2e926fe9077`** to identify architectural patterns, algorithms, open-data validation paths, and candidate features for TaticAnalytics. All `path:line` citations in this report refer to that commit.

> **Scope & Safety**: The external repository was cloned into an isolated directory outside this repository (`C:\Users\josee\.taticanalytics-explore\pitch-replay`) with its own virtual environment. No code was copied into TaticAnalytics, no open data was downloaded from the network, and no extraction model weights were installed or executed.

---

## 1. Project Map

`pitch-replay` is split into two halves separated by a versioned on-disk contract (`Clip`):

- **Core / Viewer / Stats / Export** (`src/pitch_replay/`):
  - `cli.py` — CLI entry point (`demo`, `import`, `view`, `stats`, `render`, `calibrate`, `extract`).
  - `tracking.py` — Versioned `Clip` contract (`MatchMeta`, `Segment`, `validate_frames`, `validate_view`, `save_clip`, `load_clip`, `frame_range`, `cache_dir`).
  - `stats.py` — Kinematics, possession, pass counts, heatmaps, convex hulls, team shape, defensive lines, space control, smoothed speed, sprints, and `summary()`.
  - `renderer.py` — Single Skia-based CPU rasterizer shared by interactive playback and MP4 export (`RenderOptions`, `Renderer`).
  - `colours.py` — WCAG contrast lifting (≥4.5:1 against pitch stripes) and CIELAB ΔE separation (≥25, best-effort over a finite hue-offset list) for display-only kit colours.
  - `export.py` — Raw RGB24 pipe to FFmpeg (`libx264`, CRF 16) with atomic temp-file replacement and optional side-by-side video composition.
  - `viewer.py` & `playback.py` — Interactive `pygame-ce` window and playback state.
  - `importers.py` — Open tracking data ingestion via `kloppy` (Metrica, SkillCorner) with visibility-flag restoration.
  - `synthetic.py` — Deterministic offline synthetic clip generator (250 frames at 25 fps, 22 players + referee + ball, intentional visibility gaps and scripted transfers).
- **Optional Extraction Pipeline** (`src/pitch_replay/extract/`):
  - `pipeline.py` — Stage-cached orchestration (`run_extract`, `ExtractConfig`, `mapping_segments`).
  - `video.py`, `shots.py` — Video decoding and shot-cut detection.
  - `calibration.py`, `calibrate_ui.py`, `homography.py`, `auto_pitch.py`, `pitch_model.py` — Assisted keyframe calibration, optical-flow propagation, visibility polygon clipping, and optional keypoint model adapter.
  - `detect.py`, `track.py`, `teams.py`, `cleanup.py`, `ball.py`, `annotate.py`, `device.py` — RF-DETR / opt-in Ultralytics detection, ByteTrack, CIELAB kit clustering, fragment stitching/cleanup, DP ball path selection, and source-frame annotation.
- **Documentation & Tests**:
  - `docs/tracking-format.md`, `docs/dependencies.md`, `docs/extract.md`, `docs/extending.md`, `ROADMAP.md`.
  - `tests/` (unit, renderer performance budget, documentation-policy tests, and `tests/extract/`).

---

## 2. What Was Executed

In an isolated virtual environment (`.venv` created with `uv`, Python 3.12.10) inside `C:\Users\josee\.taticanalytics-explore\pitch-replay`, only the base package (`uv pip install -e .`, 25 packages, no `extract` extra) was installed. The following offline commands were run:

1. `pitch-replay demo --offline --no-view -o build/demo`
   - Produced `build/demo/match.json` (`391` bytes: synthetic seed 0, 250 frames, 25.0 fps, 105×68 m, `home_attacks: "right"`, `source_video: null`) and `build/demo/frames.parquet` (`74,166` bytes).
2. `pitch-replay stats build/demo`
   - Printed `Attack directions: metadata` on stderr and structured JSON on stdout (captured in the session log; not saved as a file under `build/`):
     - `possession_share`: `{"home": 0.64, "away": 0.36}`
     - `pass_count`: `{"home": 4, "away": 2}`
     - `teams.home`: `mean_width_m: 48.25`, `mean_length_m: 27.77`, `mean_area_m2: 934.09`, `mean_line_height_m: 22.74`, `mean_space_share: 0.504`, `frames_measured: 250`, `line_frames: 250`, `space_frames: 250`.
     - `teams.away`: `mean_width_m: 45.64`, `mean_length_m: 26.19`, `mean_area_m2: 939.43`, `mean_line_height_m: 21.61`, `mean_space_share: 0.496`, `frames_measured: 250`, `line_frames: 250`, `space_frames: 250`.
     - Per-track metrics for all 23 non-ball tracks (e.g., track 1: `distance_m: 8.73`, `top_speed_mps: 1.05`, `top_speed_smoothed_mps: 1.05`, `sprints: 0`, `observed_frames: 250`).
3. `pitch-replay render build/demo -o build/demo.mp4 --trails --shape --control --lines --labels speed`
   - Enabled trails, team shape, space control, defensive lines, and speed labels (omitting the optional `--heatmap` overlay from `cli.py:66,217`).
   - Completed on CPU (exit code `0`, captured in the session log) via Skia + FFmpeg pipe (`export.py:71-101,169-174`), producing `build/demo.mp4` (`1,046,820` bytes; H.264, 1920×1080, 25 fps, 250 frames).

No network commands (`import`, `demo` without `--offline`) and no `extract`/`calibrate` commands were run.

---

## 3. How It Works

### Architecture & Data Flow

```text
  [Producers]                         [Versioned Contract]              [Consumers]
  -----------                         --------------------              -----------
  synthetic_clip()  --\               match.json (v1)               /-> stats.py (JSON CLI / precomputed)
  importers.py      ---+--> Clip ---> frames.parquet (typed) ------+--> renderer.py (Skia CPU RGB24)
  (kloppy: Metrica,    |              view.parquet (optional)       |     |--> viewer.py (pygame-ce)
   SkillCorner)        |              boxes.parquet (optional)      |     \--> export.py (FFmpeg libx264 MP4)
  extract/pipeline  --/
```

- **Contract (`src/pitch_replay/tracking.py:14-25`, `docs/tracking-format.md:1-35`)**:
  - `match.json`: `format_version` (1), `fps`, `n_frames`, `source`, `home`/`away` (`name`, `#RRGGBB` `colour`), `pitch_length` (105.0), `pitch_width` (68.0), `segments` (`start_frame`, `end_frame`, `usable`, `reason` in `null|"shot"|"mapping"`), optional `source_video`, `video_start_s`, `home_attacks` (`"left"|"right"|null`).
  - `frames.parquet`: strictly typed columns `frame: int32`, `t: float64`, `track_id: int32`, `role: string` (`home|away|referee|ball|unknown`), `x: float32`, `y: float32`, `observed: bool`, `confidence: float32`. Origin is the centre spot (`x ∈ [-52.5, 52.5]`, `y ∈ [-34, 34]`, `+x` right, `+y` bottom/near touchline).
  - `view.parquet` (optional): `frame: int32`, `polygon: list[float32]` (3–8 convex vertices in pitch metres representing camera coverage).
  - `boxes.parquet` (optional): image-space bounding boxes for side-by-side annotation only (`docs/tracking-format.md:87-91`).
- **CLI (`src/pitch_replay/cli.py:34-92`)**: Subcommands `demo`, `import`, `view`, `stats`, `render`, `calibrate`, `extract`. Errors raise `ValueError`/`OSError`/`RuntimeError`/`KloppyError` and exit with code `2` and a single-line message on stderr (`cli.py:233-235`).
- **Dependencies & License Policy (`pyproject.toml:13-25`, `docs/dependencies.md:52-68,82-177`)**:
  - **Rule** (specific to `pitch-replay`): *No imported Python dependency under GPL/AGPL* (`docs/dependencies.md:52, 92`).
  - Base runtime: `numpy`, `pandas`, `pyarrow`, `kloppy` (BSD-3-Clause), `skia-python` (BSD-3-Clause), `imageio-ffmpeg` (BSD-2-Clause wrapper), `pygame-ce` (LGPL-2.1-or-later).
  - FFmpeg: `imageio-ffmpeg` bundles an FFmpeg binary executed as a **separate program** over a raw RGB stdin pipe (`export.py:71-101, 169-174`); redistributors must follow FFmpeg's license or override `IMAGEIO_FFMPEG_EXE` (`docs/dependencies.md:52-65`).
  - Optional `extract` extra: `torch`, `rfdetr` (Apache-2.0, Nano/Small/Medium/Large only), `opencv-python>=4.10,<5`, `scikit-learn`, `scipy`, `supervision>=0.19,<0.31` (MIT; `<0.31` because 0.31 removed ByteTrack).
  - `ultralytics` (AGPL-3.0) is not declared or locked in `pyproject.toml`/`uv.lock`; it is a manual opt-in adapter only (`docs/dependencies.md:174-177`, `docs/extract.md:168-172`).

---

## 4. How It Solves Problems Similar to Ours

| Problem | `pitch-replay` Solution | Evidence (`path:line`) |
| --- | --- | --- |
| **Detected vs estimated/extrapolated positions** | Explicit `observed: bool` column. Unobserved (carried-forward) rows render as faded hollow rings (`renderer.py:329-332`, while `unknown` role draws a hollow square at `renderer.py:315-323`), have no label, and are excluded from speed, distance, possession, heatmap, and hull calculations. Unobserved tracks can still appear in `summary()` with `observed_frames: 0` (`stats.py:152-172`). Note that `observed=True` is **not** strictly "measured": short interpolated ball rows also carry `observed=True` (`docs/tracking-format.md:78-83`). For SkillCorner, `importers.py` restores `is_detected`/`ball_is_detected` from kloppy's raw cached JSONL and rejects datasets missing visibility provenance. | `docs/tracking-format.md:37-41,78-83`, `src/pitch_replay/importers.py:45-56,219-270`, `src/pitch_replay/stats.py:13-16,152-172`, `src/pitch_replay/renderer.py:309-353` |
| **Missing ball & false positives** | `select_ball()` runs per usable segment: marks a candidate `stationary` if it has support within `±0.6 s` and `0.6 m` across at least `max(3, round(0.5 * fps))` distinct frames spanning `≥0.8 s` (not requiring a continuous run). Candidates within `1.0 m` of centre/penalty spots require a moving neighbor (`0 < dt <= 0.4 s`, `dist > 0.35 m`, `dist <= 40 * dt`) **and** `not stationary[i]`—so a stationary candidate inside a spot is eliminated even if nearby motion exists. Stationary candidates elsewhere have their weight reduced to `5%`, and transitions slower than `0.5 m/s` apply another `5%` factor to the destination weight. A DP maximizes cumulative score under `max_speed = 40.0 m/s` (allowing long temporal edges, with no confidence threshold on endpoints). Gaps between consecutive path endpoints with `dt <= 0.4 s` are linearly interpolated with `observed=True, confidence=0.5`; longer gaps have no ball rows. | `src/pitch_replay/extract/ball.py:15-34,52-115`, `docs/tracking-format.md:78-83` |
| **Smoothing & jump rejection** | `clean_tracks()` checks both immediate neighbors in the track's sample list (including across missing frames, using actual frame-index `dt`) and drops a point if **all** available neighbors exceed `max_speed = 12.0 m/s` (1 neighbor at endpoints). Tracks with `<3` remaining rows in a segment are dropped. Contiguous runs (`frame.diff() == 1`) are smoothed with an odd centred rolling mean (`smooth_s = 0.4 s`). Carry-forward lasts up to `2.0 s` only when observed sample count `>= 0.4 s`, marked `observed=False`. | `src/pitch_replay/extract/cleanup.py:49-108` |
| **Possession** | Per usable frame, finds all observed `home`/`away` players within `radius_m = 2.5 m` (inclusive) of the observed ball (first ball row if multiple); the closest player (tie-break by `track_id`) owns the frame. Frames with no ball or no player within 2.5 m have `NA` owner and are excluded from the possession-share denominator. | `src/pitch_replay/stats.py:40-65` |
| **Pass counting** | `_pass_events()` drops `NA` owner frames, then counts a pass whenever `owner_track_id != previous_id` **and** `owner_role == previous_role`. No-owner frames (including long gaps or unusable segments) between two same-team owners are ignored, with no flight-time or distance threshold beyond the 2.5 m possession radius; the README notes this is a rough heuristic. | `src/pitch_replay/stats.py:71-88`, `README.md:102-103,171-173` |
| **Distance, speed & sprints** | `track_kinematics()` computes frame-to-frame distance and speed (including referees) only on consecutive (`diff == 1`) observed usable frames, rejecting (setting `NaN`, not clamping) speeds `>12.0 m/s`. `smoothed_speed()` (home/away only) computes centred displacement over a nominal `0.6 s` window rounded to FPS (`k = max(1, round(window_s * fps / 2))`), requiring every intervening frame to be present, observed, and usable, and rejecting `>12.0 m/s`. `sprints()` detects runs `≥7.0 m/s` with `≥1.0 s` of measured frames, splitting only on measured speeds `<7.0 m/s` (so unknown/`NaN` or missing-row gaps of arbitrary length are merged). | `src/pitch_replay/stats.py:10,19-37,230-307` |
| **Space control** | Nearest-observed-player Voronoi on a rounded nominal `1 m` grid (`_control()`), requiring `≥3` observed players per team; exact ties are `-1`. When `view.parquet` is present, cells are masked to `clip.visible_polygon(frame)`; when `view` is absent, `tracking.py:232-240` uses the full pitch if `source_video is None`, or returns `None` (unavailable) if `source_video` is set. Shares divide by all visible cells, including ties. | `src/pitch_replay/stats.py:439-491`, `src/pitch_replay/tracking.py:232-240` |
| **Defensive lines & team shape** | `team_shape()` computes width (`y` extent), length (`x` extent), and convex hull area for `≥4` observed players after optional keeper exclusion (deepest player inside own penalty area `≤16.5 m` from goal, `|y| ≤ 20.16 m`, `≥3 m` behind next player; applied **only** when attack direction is known). `attack_directions()` uses explicit `home_attacks` or infers direction from the **global median** of `home_mean_x - away_mean_x` (`|median| >= 3 m` on frames with `≥4` observed players per team), checking that every 10 s window with `≥25` valid frames has the same median sign and `|median| >= 3 m` (smaller windows are ignored). `defensive_line()` also requires `5 m` behind the line to be visible at both touchlines (`0.5 m` inside). | `src/pitch_replay/stats.py:207-227,322-437` |
| **CPU-only performance** | No GPU required for viewer, stats, or export. `Renderer.__init__` precomputes heatmaps, cumulative possession/passes, kinematics, smoothed speeds, and `position_series` (`renderer.py:92-117`). `test_frame_time_budget` checks that 20 in-memory renders after warmup average `<40 ms/frame` locally (`<120 ms` in CI), and `test_hud_running_totals_inclusive_and_seekable` verifies stats are not recomputed on seek. (These are upstream unit-test budgets, not independent end-to-end benchmarks including FFmpeg.) | `src/pitch_replay/renderer.py:79-117`, `tests/test_renderer.py:128-153,259-287` |
| **Validation** | `validate_frames()` and `validate_view()` enforce schema, finite coords, int32 bounds, unique `(frame, track_id)`, convex nondegenerate polygons, and `#RRGGBB` colours, raising `TrackingFormatError`. Calibration computes leave-one-out RMS error over all confirmed landmarks (refusing `>3 m` when an estimate exists; 4-point fits have unknown error). | `src/pitch_replay/tracking.py:90-191`, `docs/extract.md:29-36`, `src/pitch_replay/extract/calibration.py:185-201` |

---

## 5. Candidate Features & Mechanics for TaticAnalytics

TaticAnalytics consists of a **Python CV pipeline** (`cv_pipeline/`), a **Java Core + Spring Boot REST API** (`java_core/`), and a **JavaFX Windows desktop app** (`frontend/`). Note that `pitch-replay`'s "no GPL/AGPL Python imports" rule is its own policy; TaticAnalytics already documents Ultralytics/AGPL-3.0 and unconfirmed weights in `cv_pipeline/docs/inputs.md`.

| # | Feature / Mechanic | User Value | Effort | Deps & Licenses | Needs Better Ball / IDs? | Local Equivalent / Notes |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | **Neighbor-checked jump rejection** | High — prevents a bad first sample from corrupting a track | Low | `numpy`/`pandas` | No | `export_rules.py` currently filters by adjacent speed; isolate jump rejection from smoothing |
| 2 | **Display-only WCAG contrast & ΔE team colour adaptation** | Medium — improves pitch dot legibility for dark/similar kits | Low | None (pure Java) | No | `colours.py:46-74` tries a finite hue-offset list and may exit without reaching ΔE ≥ 25 |
| 3 | **Sprint detection (`≥7.0 m/s` for `≥1.0 s`)** | Medium–High — adds physical metric to player & ranking views | Medium | None (pure Java) | Benefits from better IDs | `DistanceSpeedStrategy.java:22-24,69-104` already uses 0.2 s smoothing (distance) and 0.5 s window (top speed); do not silently replace top speed with 0.6 s centred window |
| 4 | **Offline ball-selector benchmark (current vs TA-141 vs DP)** | High — evaluates multi-candidate DP against TA-141 before changing pipeline | Medium–High | `numpy`/`pandas` | Improves ball directly | Reconciles with TA-141 (`cv-ta141-parados`, `f8741e8`, `636b225`, PR #233) and `export_rules.py` (`100 km/h` ≈ `27.8 m/s`, no invented positions) |
| 5 | **Pitch-space fragment stitching (`stitch_tracks`)** | Medium–High — may reduce ID fragmentation (TA-130) | Medium | `numpy`/`pandas` | Improves IDs directly | Evaluate independently of jump/smoothing; requires TA-130 baseline and negative tests for crossing players |
| 6 | **Versioned Tracking JSON v2 (`observed` + `segments`)** | High — distinguishes measured, interpolated, and uncalibrated spans | Medium–High | None (contract v2) | No | Java v1 (`JsonFrameParser`, `docs/reference/tracking-json-v1.md:73-80`) rejects unknown fields at root/frame/entity; requires bidirectional versioned migration |
| 7 | **Team shape (width, length, convex hull area)** | Medium–High — adds frame-level tactical insight | Medium | None (pure Java) | No (frame-level) | Depends on camera coverage, team assignment, and orientation; communicate as visible-set shape |
| 8 | **Open-data position benchmark (`kloppy` + Metrica)** | Medium–High — validates kinematics on real 25 fps positions | Medium | `kloppy` (BSD-3-Clause, dev-only) | No | Tracking data provides reference positions, **not** ground-truth possession/passes; defer until dataset terms are verified |
| 9 | **Camera-footprint polygon & space control** | Medium — experimental tactical overlay | Medium–High | None (Java Core + JavaFX) | No (frame-level) | Defer grid portability until camera coverage/cuts and 7,140-cell/frame budget are validated |
| 10 | **Experimental pass counter from possession transitions** | Low–Medium — heuristic pass estimate | Low–Med | None (pure Java) | **Yes** — strongly depends on ball & stable IDs | Reuse `PossessionChangeEvent` & `PossessionTimelineObserver`; ball drops, ID swaps, and stoppages cause false passes |

### Prioritized Ideas & Issue Proposals (Not Opened)

Ordered so small, independent improvements come first, and items requiring better ball detection, stable identities, or contract versioning are explicitly marked.

1. **P1 (Small / Independent) — `cv_pipeline`: Isolate two-neighbor jump rejection**
   - *Proposal*: Evaluate replacing single-sided speed filtering in `cv_pipeline` with two-neighbor outlier rejection (`cleanup.py:78-84`) as an independent change—without adding producer-side position smoothing (since `DistanceSpeedStrategy.java:22-24,69-104,114-151` already smooths at 0.2 s for distance and splits on gaps/stoppages).
   - *Acceptance*: Unit tests covering bad first/last frames, consecutive jumps, and gap boundaries; no silent change to existing smoothing policy.
2. **P1 (Small / Independent) — `frontend`: Display-only contrast & colour separation on pitch**
   - *Proposal*: Add a small pitch-display colour helper in JavaFX that lifts dark kit colours toward WCAG 4.5:1 against the pitch and separates similar team colours in CIELAB, documenting the fallback when finite hue offsets cannot reach ΔE ≥ 25 (`colours.py:46-74`).
   - *Acceptance*: Unit tests on dark/white/similar kit pairs; original kit metadata preserved.
3. **P1 (Independent, Medium) — `java_core` + `frontend`: Add sprint count without altering existing top-speed semantics**
   - *Proposal*: Add `sprintCount` (`≥7.0 m/s` sustained for `≥1.0 s` of measured frames, with an explicit max-gap bound so distant sprints are not merged) alongside existing `DistanceSpeedStrategy` metrics (`0.5 s` top-speed window, `0.2 s` distance smoothing). Do **not** silently replace the 0.5 s top-speed definition with `pitch-replay`'s 0.6 s centred window.
   - *Acceptance*: Unit tests for gap bounds and threshold splits; API + PT/EN JavaFX UI updated.
4. **P1 (Ball-dependent, High Value) — `cv_pipeline`: Offline ball-selector comparison (current vs TA-141 vs DP)**
   - *Context*: Branch `joseeduardomarinho28-creator/cv-ta141-parados` (commits `f8741e8`, `636b225`, PR #233) already implements an opt-in post-speed spatial recurrence filter (0.5 m radius, 3 m person protection, 1 s distinct intervals, off by default). `pitch-replay`'s `select_ball()` adds multi-candidate DP path selection (`max_speed = 40 m/s`), spot suppression (`1 m` around centre/penalty spots), and `≤0.4 s` linear gap interpolation. However, `pitch-replay` also **discards a stationary ball on a pitch spot even when nearby motion exists** (`ball.py:76`), and `export_rules.py:4-16,363-383` currently enforces omission without inventing positions and a `100 km/h` (~27.8 m/s) adjacent ball speed limit.
   - *Proposal*: Run an offline benchmark comparing the current selector, TA-141, and a multi-candidate DP prototype on the same detections before modifying `ball_detector.py:103-174` or `pipeline.py:685-708`. Decide gap interpolation jointly with contract provenance.
   - *Acceptance*: Benchmark measures both false-positive reduction **and** **retaining a real stationary/set-piece ball** (ball on spot with player, before/during/after kick, empty spot, homography error, shot cut), plus false possession and runtime cost.
5. **P2 (ID-dependent, Independent Eval) — `cv_pipeline`: Evaluate pitch-space fragment stitching against TA-130 baseline**
   - *Proposal*: Prototype `stitch_tracks`-style same-role, non-overlapping fragment stitching (`≤1.5 s`, `≤9 m/s`) as an isolated evaluation against the TA-130 fragmentation baseline, separate from jump rejection and smoothing.
   - *Acceptance*: Quantitative fragmentation reduction plus negative tests verifying crossing teammates are not merged into swapped identities.
6. **P2 (Contract Change, Medium–High) — `cv_pipeline` + `java_core` + `frontend`: Versioned Tracking JSON v2 (`observed` + `segments`)**
   - *Context*: `docs/reference/tracking-json-v1.md:73-80` documents that Java v1 (`JsonFrameParser`) rejects unknown fields at the root, frame, or entity level. Adding fields directly to v1 breaks existing readers.
   - *Proposal*: Design an explicit `schema_version: 2` contract with per-observation provenance (`observed`/`interpolated`) and clip-level `segments` (`usable`, `reason: "shot"|"mapping"`), updating exporter, validator, DTOs, and clients with bidirectional compatibility (v2 reader loads v1 with defaults; v1 exporter remains selectable so v1 readers are not broken).
   - *Acceptance*: Contract spec, round-trip tests for v1 and v2 across `exporter.py`, `validate_output.py`, and `JsonFrameParser`.
7. **P2 (Coverage-dependent) — `java_core` + `frontend`: Team shape metrics (visible set)**
   - *Proposal*: Compute per-frame and clip-mean width, length, and convex hull area in `java_core` (clearly labelled as visible-set shape; keeper exclusion only when attack direction is known) and render as a toggleable JavaFX overlay.
   - *Acceptance*: Pure-Java monotone-chain hull tests; UI communicates visible-only scope.
8. **P2 (Terms-dependent) — `scripts`: Dev-only `kloppy` position benchmark**
   - *Proposal*: After verifying upstream dataset terms, build a dev-only converter (`kloppy` → Tracking JSON v1) to benchmark `java_core` distance/speed on real 25 fps positions (documenting coordinate/axis/FPS/gap conversions). Note: tracking data does **not** supply ground-truth possession or passes.
   - *Acceptance*: Reproducible benchmark script; zero third-party data committed.
9. **P3 (Coverage-dependent) — `cv_pipeline` + `java_core` + `frontend`: Camera-footprint polygon & space control**
   - *Proposal*: Deferred until camera coverage/cuts are validated in `cv_pipeline`. Export visibility polygons and compute cached 1 m Voronoi space control (7,140 cells/frame) in `java_core` + JavaFX.
   - *Acceptance*: Performance budget test and off-camera masking verified.
10. **P3 (Ball & ID-dependent) — `java_core` + `frontend`: Experimental pass counter**
    - *Proposal*: Reuse `PossessionChangeEvent` and `PossessionTimelineObserver` in `java_core` to count same-team ownership transitions with a max-gap limit, gated behind improved ball detection and ID stability (as ball drops, ID swaps, and stoppage restarts generate false passes).
    - *Acceptance*: Unit tests for gap limits and stoppage splits; labelled experimental in UI.

---

## 6. Open Data as Reference for Validation (No Download Performed)

Based on `src/pitch_replay/importers.py:25-270` and `docs/dependencies.md:17,77-80`:

- **Access library**: `kloppy>=3.19.1` (**BSD-3-Clause**), which provides loaders for **Metrica** (25 fps, `metrica.load_open_data`) and **SkillCorner** (10 fps, `skillcorner.load_open_data`).
- **Format**: `kloppy` normalizes coordinates, periods, and team grounds; `pitch-replay` converts them to centre-origin metres (`105×68`), flips SkillCorner's bottom-to-top `y` axis (`importers.py:81-85`), and restores SkillCorner's `is_detected`/`ball_is_detected` flags from the raw cached JSONL (`importers.py:219-270`).
- **Scope & limits**: Open tracking feeds provide reference **positions** for validating kinematics and coordinate/gap handling, **not** ground-truth possession or pass annotations (which require independent event annotations).
- **License / redistribution caution**: `kloppy`'s BSD-3-Clause license covers the library, not the downloaded datasets. `pitch-replay` never commits downloaded open data and requires checking provider terms before redistribution (`docs/dependencies.md:77`). Any TaticAnalytics benchmark must defer dataset usage until upstream terms are verified and keep downloads in a local cache outside the repo.

---

## 7. Best Practices Worth Copying

1. **Strict producer/consumer contract with fail-fast validation**: `tracking.py:90-191` validates types, finiteness, bounds, uniqueness, and polygon convexity on both save and load, raising `TrackingFormatError`.
2. **Explicit dependency license inventory + automated policy tests**: `docs/dependencies.md` inventories direct and transitive wheel licenses, and `tests/test_documentation.py:6-38` asserts that docs and `pyproject.toml` uphold the project's policy.
3. **In-memory render budget & no-recompute tests**: `tests/test_renderer.py:128-153,259-287` guard render latency and verify that seeking never recomputes precomputed stats.
4. **Atomic file publication**: `importers.py:207-215` and `export.py:66-70,189` write to a temporary path in the same parent and rename/replace atomically, avoiding partial outputs on failure.
5. **Opt-in pytest markers**: `pyproject.toml:30-31` deselects `network` and `models` tests by default (`addopts = "-m 'not network and not models'"`).
6. **Honest limitation & heuristic documentation**: `README.md:165-179` and `docs/extract.md:176-179` clearly separate measured data from heuristics.

---

## 8. What Does NOT Fit TaticAnalytics and Why

- **Python desktop viewer (`pygame-ce` + `skia-python`)**: TaticAnalytics already has a Windows desktop app in **JavaFX** backed by **Spring Boot** (`java_core` + `frontend`). Adding a Python GUI would duplicate the UI stack and complicate Windows `jpackage` distribution.
- **Bundling GPL FFmpeg (`imageio-ffmpeg`) in our Windows installer**: TaticAnalytics distributes a standalone Windows app image (`TaticAnalytics.exe`). Bundling a GPL FFmpeg binary introduces redistribution obligations we do not need unless we add video export with explicit license compliance or a user-supplied binary.
- **Replacing Tracking JSON v1 with Parquet immediately**: `java_core` consumes JSON (`tracking_sample.json`). Moving to Parquet would add heavy JVM dependencies (Apache Arrow/Parquet) for modest benefit on short clips; a versioned JSON v2 is simpler.
- **CPU-only RF-DETR extraction**: `docs/extract.md:93-94` notes CPU extraction is slower than real-time; our pipeline already assumes GPU for video processing and separates extraction from the desktop app.

---

## 9. Not Confirmed

The following items were **not executed or verified live** in this exploration:

- **Visual playback of `build/demo.mp4`**: The file was produced (`1,046,820` bytes; H.264, 1920×1080, 25 fps, 250 frames), but its rendered frames were not visually inspected in a media player.
- **Live open-data downloads (`pitch-replay import metrica` / `skillcorner`)**: Not executed per task security rules. Upstream Metrica and SkillCorner dataset license terms were not audited.
- **License of the local `imageio-ffmpeg 0.8.2` Windows wheel's bundled FFmpeg binary and transitive wheels**: Only `docs/dependencies.md` (which audited `0.8.1` on Apple Silicon) was read.
- **Interactive viewer (`pitch-replay view`) and calibration UI (`pitch-replay calibrate`)**: Not executed (`--no-view` only).
- **Optional `extract` pipeline (`torch`, `rfdetr`, `supervision`, `opencv-python`)**: Not installed or executed; all claims about `extract/` are based solely on reading `src/pitch_replay/extract/*.py` and `docs/extract.md` at commit `ad04c016ee34b46ac389d6dbb6d4b2e926fe9077`.
- **Full `pytest` suite**: Not executed in the isolated clone.
