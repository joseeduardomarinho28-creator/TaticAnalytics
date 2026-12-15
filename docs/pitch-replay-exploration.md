# Exploration Report: `pitch-replay` (TA-150)

This report documents a full static and offline-execution exploration of [Sujar-Henry/pitch-replay](https://github.com/Sujar-Henry/pitch-replay) (MIT license) to identify architectural patterns, algorithms, open-data validation paths, and candidate features for TaticAnalytics.

> **Scope & Safety**: The external repository was cloned into an isolated directory outside this repository (`C:\Users\josee\.taticanalytics-explore\pitch-replay`) with its own virtual environment. No code was copied into TaticAnalytics, no open data was downloaded from the network, and no extraction model weights were installed or executed.

---

## 1. Project Map

`pitch-replay` is split cleanly into two halves separated by a versioned on-disk contract (`Clip`):

- **Core / Viewer / Stats / Export** (`src/pitch_replay/`):
  - `cli.py` — CLI entry point (`demo`, `import`, `view`, `stats`, `render`, `calibrate`, `extract`).
  - `tracking.py` — Versioned `Clip` contract (`MatchMeta`, `Segment`, `validate_frames`, `validate_view`, `save_clip`, `load_clip`, `frame_range`, `cache_dir`).
  - `stats.py` — Kinematics, possession, pass counts, heatmaps, convex hulls, team shape, defensive lines, space control, smoothed speed, sprints, and `summary()`.
  - `renderer.py` — Single Skia-based CPU rasterizer shared by interactive playback and MP4 export (`RenderOptions`, `Renderer`).
  - `colours.py` — WCAG contrast lifting (≥4.5:1 against pitch stripes) and CIELAB ΔE separation (≥25) for display-only kit colours.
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

In an isolated virtual environment (`.venv` via `uv`, Python 3.12.10) inside `C:\Users\josee\.taticanalytics-explore\pitch-replay`, only the base package (`pip install -e .`, 25 packages, no `extract` extra) was installed. The following offline commands were executed:

1. `pitch-replay demo --offline --no-view -o build/demo`
   - Generated `build/demo/match.json` (250 frames, 25.0 fps, 105×68 m, `home_attacks: "right"`, `source_video: null`) and `build/demo/frames.parquet`.
2. `pitch-replay stats build/demo`
   - Printed `Attack directions: metadata` on stderr and structured JSON on stdout:
     - `possession_share`: `{"home": 0.64, "away": 0.36}`
     - `pass_count`: `{"home": 4, "away": 2}`
     - `teams.home`: `mean_width_m: 48.25`, `mean_length_m: 27.77`, `mean_area_m2: 934.09`, `mean_line_height_m: 22.74`, `mean_space_share: 0.504`, `frames_measured: 250`, `line_frames: 250`, `space_frames: 250`.
     - `teams.away`: `mean_width_m: 45.64`, `mean_length_m: 26.19`, `mean_area_m2: 939.43`, `mean_line_height_m: 21.61`, `mean_space_share: 0.496`, `frames_measured: 250`, `line_frames: 250`, `space_frames: 250`.
     - Per-track metrics for all 23 non-ball tracks (e.g., track 1: `distance_m: 8.73`, `top_speed_mps: 1.05`, `top_speed_smoothed_mps: 1.05`, `sprints: 0`, `observed_frames: 250`).
3. `pitch-replay render build/demo -o build/demo.mp4 --trails --shape --control --lines --labels speed`
   - Completed on CPU (exit code `0`) via Skia + FFmpeg pipe (`libx264`, 1920×1080, 25 fps, 250 frames) with all overlays enabled, producing `build/demo.mp4` (`1,046,820` bytes) alongside `build/demo/frames.parquet` (`74,166` bytes) and `build/demo/match.json` (`391` bytes).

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
- **Dependencies & License Policy (`pyproject.toml:13-25`, `docs/dependencies.md:52-65, 82-177`)**:
  - **Rule**: *No imported Python dependency under GPL/AGPL* (`docs/dependencies.md:52, 92`).
  - Base runtime: `numpy`, `pandas`, `pyarrow`, `kloppy` (BSD-3-Clause), `skia-python` (BSD-3-Clause), `imageio-ffmpeg` (BSD-2-Clause wrapper), `pygame-ce` (LGPL v2.1).
  - FFmpeg: `imageio-ffmpeg` bundles a GPL FFmpeg binary executed as a **separate program** over a raw RGB stdin pipe (`export.py:71-101, 169-174`); redistributors must follow FFmpeg's license or override `IMAGEIO_FFMPEG_EXE` (`docs/dependencies.md:52-65`).
  - Optional `extract` extra: `torch`, `rfdetr` (Apache-2.0, Nano/Small/Medium/Large only), `opencv-python>=4.10,<5`, `scikit-learn`, `scipy`, `supervision>=0.19,<0.31` (MIT; `<0.31` because 0.31 removed ByteTrack).
  - `ultralytics` (AGPL-3.0) is **never** declared, locked, or installed; it is a lazy opt-in adapter only (`docs/dependencies.md:174-177`, `docs/extract.md:168-172`).

---

## 4. How It Solves Problems Similar to Ours

| Problem | `pitch-replay` Solution | Evidence (`path:line`) |
| --- | --- | --- |
| **Detected vs estimated/extrapolated positions** | Explicit `observed: bool` column. Unobserved (carried-forward) rows render as faded hollow rings, have no label, and are **excluded from all stats** (speed, distance, possession, heatmap, hull). For SkillCorner, `importers.py` restores `is_detected` / `ball_is_detected` from kloppy's raw cached JSONL and rejects datasets missing visibility provenance. | `docs/tracking-format.md:37-41`, `src/pitch_replay/importers.py:45-56, 219-270`, `src/pitch_replay/stats.py:13-16` |
| **Missing ball & false positives** | `select_ball()` runs per usable segment: suppresses candidates within 1 m of centre/penalty spots unless nearby frames show motion (`dist > 0.35 m`), discounts stationary runs (`≥0.8 s` within `0.6 m`) to 5% weight, then runs dynamic programming maximizing cumulative confidence subject to `max_speed = 40.0 m/s`. Gaps `≤0.4 s` between trusted detections are linearly interpolated (`observed=True, confidence=0.5`); longer gaps have no ball rows. | `src/pitch_replay/extract/ball.py:11-115`, `docs/tracking-format.md:78-83` |
| **Smoothing & jump rejection** | `clean_tracks()` rejects single-frame jumps by checking **both** immediate neighbors against `max_speed = 12.0 m/s` (so a bad first point cannot corrupt the track), drops tracks with `<3` observed rows, and applies an odd centred rolling mean (`smooth_s = 0.4 s`) per contiguous run (`frame.diff() == 1`)—never across gaps or cuts. Carry-forward lasts at most `2.0 s` only for tracks with `≥0.4 s` of observations, marked `observed=False`. | `src/pitch_replay/extract/cleanup.py:49-108` |
| **Possession** | Per usable frame, finds all observed `home`/`away` players within `radius_m = 2.5 m` of the observed ball; the closest player (tie-break by `track_id`) owns the frame. Frames with no ball or no player within 2.5 m have `NA` owner and are excluded from the possession-share denominator. | `src/pitch_replay/stats.py:40-65` |
| **Pass counting** | `_pass_events()` drops `NA` owner frames, then counts a pass whenever `owner_track_id != previous_id` **and** `owner_role == previous_role`. No-owner frames between two same-team owners are ignored. There is no explicit pass-distance or flight-time threshold beyond the 2.5 m possession radius; the README explicitly warns this is a rough heuristic. | `src/pitch_replay/stats.py:71-88`, `README.md:102-103, 171-173` |
| **Distance, speed & sprints** | `track_kinematics()` computes frame-to-frame distance and speed only when consecutive frames (`diff == 1`) are both observed and usable, capping at `max_speed = 12.0 m/s`. `smoothed_speed()` uses centred displacement over `window_s = 0.6 s` requiring **every** intervening frame to be present, observed, and usable. `sprints()` detects runs `≥7.0 m/s` lasting `≥1.0 s` of measured frames, merging unknown (`NaN`) gaps while splitting on any measured speed `<7.0 m/s`. | `src/pitch_replay/stats.py:10, 19-37, 230-307` |
| **Space control** | 1 m grid nearest-observed-player Voronoi (`_control()`), requiring `≥3` observed players per team. Masked to `clip.visible_polygon(frame)` so off-camera pitch is never counted; ties stay unassigned (`-1`). | `src/pitch_replay/stats.py:439-491` |
| **Defensive lines & team shape** | `team_shape()` computes width (`y` extent), length (`x` extent), and convex hull area for `≥4` observed players after excluding the goalkeeper (deepest player inside own penalty area `≤16.5 m` from goal, `|y| ≤ 20.16 m`, and `≥3 m` behind the next player). `defensive_line()` requires known or inferred `attack_directions` (10 s windows with `≥25` valid frames agreeing in sign and `≥3 m` median separation) **plus** a conservative camera-coverage check: `5 m` behind the line must be visible at both touchlines (`0.5 m` inside). | `src/pitch_replay/stats.py:207-227, 322-437` |
| **CPU-only performance** | No GPU required for viewer, stats, or export. `Renderer.__init__` precomputes heatmaps, cumulative possession/passes, kinematics, smoothed speeds, and `position_series` once (`renderer.py:92-117`). `test_frame_time_budget` enforces `<40 ms/frame` (25 fps real-time) on CPU (`3×` allowance in CI). | `src/pitch_replay/renderer.py:79-117`, `tests/test_renderer.py:128-153, 259-287` |
| **Validation** | `validate_frames()` and `validate_view()` enforce schema, finite coords, int32 bounds, unique `(frame, track_id)`, convex nondegenerate polygons, and `#RRGGBB` colours, raising `TrackingFormatError`. Calibration uses leave-one-out RMS error over all confirmed landmarks (refusing `>3 m`). | `src/pitch_replay/tracking.py:90-191`, `docs/extract.md:29-36` |

---

## 5. Candidate Features & Mechanics for TaticAnalytics

TaticAnalytics consists of a **Python CV pipeline** (`cv_pipeline/`), a **Java Core + Spring Boot REST API** (`java_core/`), and a **JavaFX Windows desktop app** (`frontend/`). Below are 10 candidate features/mechanics adapted to our stack:

| # | Feature / Mechanic | User Value | Effort | Deps & Licenses | Needs Better Ball / IDs? | Target Layer |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | **Explicit `observed` flag + unusable `segments` in Tracking JSON** | High — prevents carried/uncalibrated frames from inflating distance & possession | Medium | None (schema v2) | No (improves current data immediately) | `cv_pipeline` + `java_core` |
| 2 | **DP ball path selection + spot suppression + short-gap bridging (≤0.4 s)** | High — directly addresses our ball false positives & missing-ball gaps | Medium | `numpy`/`pandas` (already in `cv_pipeline`) | Improves ball directly | `cv_pipeline` |
| 3 | **Neighbor-checked jump rejection + contiguous-run smoothing** | High — fixes bad first-point corruption & prevents smoothing across gaps | Low | `numpy`/`pandas` | No | `cv_pipeline` |
| 4 | **Pitch-space fragment stitching (`stitch_tracks`)** | High — reduces ID fragmentation (TA-130) within same role & speed bound | Low–Med | `numpy`/`pandas` | Improves IDs directly | `cv_pipeline` |
| 5 | **Sprint detection (`≥7.0 m/s` for `≥1.0 s`) + smoothed top speed** | Medium–High — adds actionable physical metric to player & ranking views | Low | None (pure Java) | Benefits from better IDs | `java_core` + `frontend` |
| 6 | **Team shape (width, length, convex hull area) with keeper exclusion** | High — adds tactical team-level insight beyond possession | Medium | None (pure Java monotone chain) | No (frame-level, ID-independent) | `java_core` + `frontend` |
| 7 | **Nearest-player space control (1 m grid, camera-clipped)** | High — compelling visual & tactical metric for pitch view | Medium | None (JavaFX Canvas + Java Core) | No (frame-level, ID-independent) | `cv_pipeline` (`view`) + `java_core` + `frontend` |
| 8 | **Rough pass counter (same-team ownership transitions)** | Medium — requested event-like metric on possession screen | Low | None (pure Java) | **Yes** — strongly depends on ball & stable IDs | `java_core` + `frontend` |
| 9 | **Display-only WCAG contrast & ΔE team colour adaptation** | Medium — guarantees readable pitch dots for dark/similar kits | Low | None (pure Java) | No | `frontend` |
| 10 | **Open-data validation harness (Metrica / SkillCorner via `kloppy`)** | High — ground-truth benchmark for Java Core metrics & possession | Low–Med | `kloppy` (BSD-3-Clause, dev-only) | No | `cv_pipeline` / `scripts` + `java_core` tests |

### Prioritized Ideas & Issue Proposals (Not Opened)

1. **P0 — `cv_pipeline`: Add DP ball path selection, spot suppression, and ≤0.4 s gap bridging**
   - *Proposal*: Implement a `select_ball`-style post-processor in `cv_pipeline` that discounts stationary detections (`≥0.8 s` within `0.6 m`), suppresses penalty/centre-spot paint without motion, solves a speed-constrained (`≤40 m/s`) max-confidence path per calibrated segment, and linearly interpolates gaps `≤0.4 s`.
   - *Acceptance*: Unit tests on synthetic ball detections with false positives on penalty spots and 0.3 s / 1.0 s gaps; measurable reduction in false-positive ball frames on reference clips.
2. **P0 — `cv_pipeline`: Neighbor-checked jump rejection and pitch-space fragment stitching**
   - *Proposal*: Replace naive jump filtering with two-neighbor validation (`cleanup.py:78-84`) and add same-role, non-overlapping fragment stitching (`≤1.5 s`, `≤9 m/s`) before export.
   - *Acceptance*: Unit tests proving a bad first frame does not discard a valid track and that short occlusions reconnect without crossing uncalibrated gaps.
3. **P1 — `scripts`/`java_core`: Open-data metric validation harness using `kloppy` (Metrica)**
   - *Proposal*: Create a dev-only Python converter (`kloppy` → TaticAnalytics JSON v1) to run `java_core` distance, speed, and possession algorithms against Metrica open tracking clips and compare against reference calculations.
   - *Acceptance*: Documented validation script (never committing third-party data) and comparison report for possession and kinematics.
4. **P1 — `java_core` + `frontend`: Add sprint count and 0.6 s centred smoothed speed**
   - *Proposal*: Add `smoothedSpeed` (0.6 s centred window requiring contiguous observed frames) and `sprintCount` (`≥7.0 m/s` for `≥1.0 s`, merging unknown gaps) to `java_core` player stats and expose them in the JavaFX player/ranking views.
   - *Acceptance*: Unit tests for gap handling and sprint merging; UI displays sprint count in PT/EN.
5. **P1 — `cv_pipeline` + `java_core`: Add `observed` flag and unusable `segments` to Tracking JSON contract**
   - *Proposal*: Extend Tracking JSON (or v2) with per-observation `observed` boolean and clip-level `segments` (`usable`, `reason: "shot"|"mapping"`) so `java_core` never counts uncalibrated or carried frames in distance/possession.
   - *Acceptance*: Backward-compatible loader in `java_core` (defaults `observed=true` for v1) and tests confirming unusable segments contribute zero distance/possession.
6. **P2 — `java_core` + `frontend`: Team shape metrics (width, length, convex hull area)**
   - *Proposal*: Compute per-frame and clip-mean team width, length, and convex hull area in `java_core` (with keeper exclusion when attack direction is known) and render the hull overlay on the JavaFX pitch.
   - *Acceptance*: Pure-Java monotone-chain hull with unit tests; toggleable overlay in JavaFX.
7. **P2 — `cv_pipeline` + `java_core` + `frontend`: Camera-footprint polygon and nearest-player space control**
   - *Proposal*: Export per-frame camera visibility polygons from `cv_pipeline` homographies and compute clipped 1 m Voronoi space control in `java_core`, rendered as translucent tints in JavaFX.
   - *Acceptance*: Off-camera regions excluded from space share; fallback tints when team colours are too close.
8. **P3 — `java_core` + `frontend`: Experimental pass count from possession transitions**
   - *Proposal*: Count same-team ownership changes (ignoring no-owner frames) once ball detection and ID stability improve; label clearly as experimental heuristic in UI.
   - *Acceptance*: Unit tests matching `stats.py:71-88` semantics; gated behind improved ball/ID milestones.

---

## 6. Open Data as Reference for Validation (No Download Performed)

Based on `src/pitch_replay/importers.py:25-270` and `docs/dependencies.md:17, 77-80`:

- **Access library**: `kloppy>=3.19.1` (**BSD-3-Clause**), which provides unified loaders for **Metrica** (25 fps, `metrica.load_open_data`) and **SkillCorner** (10 fps, `skillcorner.load_open_data`).
- **Format**: `kloppy` normalizes coordinates, periods, and team grounds; `pitch-replay` converts them to centre-origin metres (`105×68`), flips SkillCorner's bottom-to-top `y` axis (`importers.py:81-85`), and restores SkillCorner's `is_detected` / `ball_is_detected` flags from the raw cached JSONL (`importers.py:219-270`).
- **Feasibility for TaticAnalytics**: **High**. A small dev-only Python script using `kloppy` can convert a 30–60 s Metrica window into our Tracking JSON v1 contract to validate `java_core` kinematics, heatmaps, and possession against real 25 fps multi-player tracking without waiting for `cv_pipeline` improvements.
- **License / redistribution caution**: `pitch-replay` never commits downloaded open data and explicitly notes that provider terms must be checked before redistributing downloaded clips (`docs/dependencies.md:77`). We should follow the same rule (download at runtime to local cache only, never commit).

---

## 7. Best Practices Worth Copying

1. **Strict producer/consumer contract with fail-fast validation**: `tracking.py:90-191` validates types, finiteness, bounds, uniqueness, and polygon convexity on both save and load, raising a single domain exception (`TrackingFormatError`).
2. **Explicit dependency license inventory + automated policy tests**: `docs/dependencies.md` inventories every direct and transitive dependency's actual wheel license, and `tests/test_documentation.py:6-38` asserts that docs and `pyproject.toml` uphold the license/dependency policy.
3. **CPU performance budget in tests**: `tests/test_renderer.py:128-153` enforces a `<40 ms/frame` render budget on CPU (with `3×` CI slack) and `test_hud_running_totals_inclusive_and_seekable` (`tests/test_renderer.py:259-287`) monkeypatches `stats` to prove rendering never recomputes metrics per frame.
4. **Atomic file publication**: Both `importers.py:207-215` and `export.py:66-70, 189` write to a temporary file/directory in the same parent and rename/replace atomically, leaving no partial artifacts on failure.
5. **Opt-in pytest markers**: `pyproject.toml:30-31` deselects `network` and `models` tests by default (`addopts = "-m 'not network and not models'"`), keeping local and CI test runs fast and deterministic.
6. **Honest limitation & heuristic documentation**: `README.md:165-179` and `docs/extract.md:176-179` clearly separate measured data from heuristics (e.g., pass counts, conservative defensive-line visibility).

---

## 8. What Does NOT Fit TaticAnalytics and Why

- **Python desktop viewer (`pygame-ce` + `skia-python`)**: TaticAnalytics already has a native Windows desktop app in **JavaFX** backed by **Spring Boot** (`java_core` + `frontend`). Rewriting or embedding a Python GUI would duplicate the UI stack and complicate Windows `jpackage` distribution.
- **Bundling GPL FFmpeg (`imageio-ffmpeg`) in our Windows installer**: TaticAnalytics distributes a standalone Windows app image (`TaticAnalytics.exe`). Bundling a GPL FFmpeg executable introduces redistribution obligations we do not need unless we explicitly add video export with proper license compliance or a user-supplied binary.
- **Replacing Tracking JSON v1 with Parquet immediately**: Our Java Core / Spring Boot API consumes JSON (`tracking_sample.json`). Moving to Parquet would add heavy JVM dependencies (Apache Arrow/Parquet) for modest benefit on 1–5 minute clips; enriching JSON with `observed` and `segments` is far simpler.
- **CPU-only RF-DETR extraction**: `docs/extract.md:93-94` notes CPU extraction is slower than real-time; our pipeline already assumes GPU for video processing and separates video extraction from the desktop app.

---

## 9. Not Confirmed

The following items were **not executed or verified live** in this exploration:

- **Visual playback of `build/demo.mp4`**: The file was generated cleanly (`1,046,820` bytes, exit code 0), but its rendered video frames were not visually inspected in a media player.
- **Live open-data downloads (`pitch-replay import metrica` / `skillcorner`)**: Not executed per task security rules (no network data download). Exact upstream Metrica and SkillCorner dataset license terms were not fetched.
- **Interactive viewer (`pitch-replay view`) and calibration UI (`pitch-replay calibrate`)**: Not executed (`--no-view` only).
- **Optional `extract` pipeline (`torch`, `rfdetr`, `supervision`, `opencv-python`)**: Not installed or executed; all claims about `extract/` are based solely on reading `src/pitch_replay/extract/*.py` and `docs/extract.md`.
- **Full `pytest` suite**: Not executed in the isolated clone.
