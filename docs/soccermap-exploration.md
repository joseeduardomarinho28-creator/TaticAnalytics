# Exploration Report: `SoccerMap` (TA-167)

This report documents a static exploration of [ivan-chongmx/SoccerMap](https://github.com/ivan-chongmx/SoccerMap) at commit **`934f918571781c05204f34b6a5d7faae4e5aaf54`** to identify architectural patterns, analytics algorithms, validation practices, and candidate features for TaticAnalytics. All `path:line` citations in this report refer to that commit.

> **License Warning (Mandatory)**: `ivan-chongmx/SoccerMap` **declares no software license** (no `LICENSE` file in the repository root; the GitHub API returns a null license). Under default copyright, **no code or assets from this repository may be copied or reused**. Any idea adopted by TaticAnalytics must be designed and implemented from scratch. Only short, attributed references to concepts and documented metrics are included here.
>
> **Scope & Safety**: The external repository was cloned into an isolated directory outside this repository (`C:\Users\josee\.taticanalytics-explore\SoccerMap`). All third-party files (including `CLAUDE.md`) were treated strictly as data. No dataset was downloaded, no Hugging Face login was performed, Python 3.14 was not installed, no dependencies were installed into any environment, and no code from the repository was executed.

---

## 1. Project Map

`SoccerMap` is an offline 10-stage Python analytics pipeline over labelled tracking and event data from **SoccerTrack v2**, paired with a standalone plain-JavaScript web player for synchronized goal-clip playback (`README.md:5-11,49-66`). There is no computer vision or object detection (`README.md:25`).

- **Configuration & Calibration**:
  - `config.yaml` — Central configuration for paths, dataset revision (`atomscott/soccertrack-v2@v1.2`), train/validation/test/demo match splits, pitch dimensions (`105 × 68 m`), smoothing/threshold/model/web/chart parameters (`config.yaml:1-122`).
  - `calibration/128057_2nd.yaml` — Manually marked pitch-line landmarks and player-feet ground-contact points on the `4096 × 1080` panorama for the demo match's second half (`calibration/128057_2nd.yaml:1-100`).
- **Pipeline Modules (`src/`)**:
  - `src/download.py` — Stage 1: gated Hugging Face `snapshot_download` for GSR, BAS, ball, and (for the demo match) panoramic video (`src/download.py:1-115`).
  - `src/ingest.py` — Stage 2: streams 2.7 GB GSR JSON files with `ijson`, reads ball `.npz` and BAS event JSON, resolves stable team IDs (`A`/`B`) across halves, writes `positions_raw.parquet`, `ball.parquet`, `events.parquet` (`src/ingest.py:1-212`).
  - `src/smooth.py` — Stage 3: Savitzky-Golay position smoothing and velocity derivation per contiguous player run (`positions.parquet`) (`src/smooth.py:1-117`).
  - `src/frame_stats.py`, `src/possession.py`, `src/shape.py`, `src/pitch_control.py` — Stage 4: 25 fps per-frame possession, team shape, and Voronoi pitch control (`frame_stats.parquet`) (`src/frame_stats.py:1-57`).
  - `src/features.py` — Stage 5: per-action feature table (`outputs/features.parquet`) across all 10 matches with causal features and 10-second shot target (`src/features.py:1-151`).
  - `src/train_shot_model.py` — Stage 6: trains and evaluates two LightGBM binary classifiers (`full` and `ball`) on match-level splits (`outputs/model/`) (`src/train_shot_model.py:1-157`).
  - `src/threat.py` — Stage 7: computes per-action expected threat (`threat.parquet`) and appends 3-minute rolling `momentum_a`/`momentum_b` to `frame_stats.parquet` (`src/threat.py:1-90`).
  - `src/player_stats.py`, `src/match_stats.py` — Stage 8: cumulative per-player running totals (`player_stats.parquet`), press heuristic, pass completion/receiver estimation, and running team totals (`src/player_stats.py:1-123`, `src/match_stats.py:1-66`).
  - `src/charts.py` — Stage 9: static Matplotlib average formation and pass network (`pass_network.png`) (`src/charts.py:1-137`).
  - `src/export_web.py`, `src/calibration.py`, `src/camera.py` — Stage 10: virtual 16:9 camera crop of the panorama, FFmpeg H.264 clip encoding (`goal_N.mp4`), and per-frame JS data bundles (`goal_N.js`, `goals.js`) (`src/export_web.py:1-241`).
- **Web Player (`web/`)**:
  - `web/index.html`, `web/style.css`, `web/player.js`, `web/fonts/` (Barlow Condensed, SIL OFL) — Plain HTML/CSS/JS player with movable/resizable panels, interactive 2D pitch map, player cards, and frame-locked video overlays (`web/player.js:1-435`, `README.md:11,126`).
- **Validation & Tests (`tests/`, `scripts/`, `.github/`)**:
  - `tests/test_analytics.py` — Synthetic unit tests (no dataset required), run on Python 3.14 in `.github/workflows/tests.yml:17-22`.
  - `scripts/check_*.py` — Independent recount/audit scripts (e.g., `check_threat.py`, `check_shot_model.py`, `check_smooth.py`) that require the downloaded dataset (`README.md:66`).

---

## 2. What Was Read and Executed

- **Read**: `README.md`, `requirements.txt`, `config.yaml`, `calibration/128057_2nd.yaml`, `.github/workflows/tests.yml`, `src/download.py`, `src/ingest.py`, `src/smooth.py`, `src/possession.py`, `src/pitch_control.py`, `src/shape.py`, `src/frame_stats.py`, `src/features.py`, `src/train_shot_model.py`, `src/threat.py`, `src/player_stats.py`, `src/match_stats.py`, `src/charts.py`, `src/export_web.py`, `src/calibration.py`, `src/camera.py`, `web/player.js`, `tests/test_analytics.py`, `scripts/check_threat.py`, and `scripts/check_shot_model.py`.
- **Executed**: **None.** Per task constraints (avoid installing Python 3.14 or heavy dependencies such as `lightgbm`, `scipy`, `scikit-learn`, `matplotlib`, `pandas`—all transitively imported by `tests/test_analytics.py` via `src.threat` and `src.smooth`), no virtual environment was created and `pytest` was not run.

---

## 3. How It Works

### Architecture & 10-Stage Data Flow

```text
  [1. download]  SoccerTrack v2 (HF gated: GSR JSON, BAS JSON, ball .npz, panorama MP4)
        |
        v
  [2. ingest]    --> positions_raw.parquet, ball.parquet, events.parquet
        |
        +-------------------------------------------+
        v                                           v
  [3. smooth]    --> positions.parquet         [5. features] (uses positions_raw!)
        |              (x, y, vx, vy, speed)        |  --> outputs/features.parquet
        v                                           v
  [4. frame_stats] -> frame_stats.parquet      [6. train_shot_model]
        |             (possession, shape,           |  --> outputs/model/shot_{full,ball}.txt
        |              pitch control @ 25 fps)      v
        +------------------------------------> [7. threat]
        |                                           |  --> threat.parquet
        |                                           |  --> adds momentum_a/b to frame_stats.parquet
        v                                           v
  [8. player_stats] -> player_stats.parquet   [9. charts] -> pass_network.png
        |
        +--- (+ calibration/*.yaml + panorama MP4 + camera.py)
        v
  [10. export_web] --> web/data/goal_N.mp4, goal_N.js, goals.js
        |
        v
  [web/player.js]  Frame-locked HTML5 video + Canvas overlays (plain JS, works via file://)
```

### Key Technical Details

- **Parquet Tables (`src/ingest.py:188-201`, `src/smooth.py:86-102`, `src/frame_stats.py:33-44`, `src/player_stats.py:94-110`)**:
  - `positions_raw.parquet`: `match_id`, `half`, `frame`, `t_sec`, `player_id`, `team` (`A`/`B`), `team_side` (`left`/`right`), `role` (`player`/`goalkeeper`), `x_m`, `y_m` (on a `1.05 × 0.68 m` grid).
  - `positions.parquet`: adds Savitzky-Golay smoothed `x_m`, `y_m`, `vx`, `vy`, `speed` (`float32`).
  - `ball.parquet`: `match_id`, `half`, `frame`, `x_m`, `y_m`, `status` (`int8`: `-1` missing, `0` dead, `1` A, `2` B, `3` contested; `config.yaml:60-65`).
  - `events.parquet`: `match_id`, `half`, `frame`, `label`, `team`, `team_side`, `player_id`.
  - `frame_stats.parquet`: 25 fps `possession`, `width_{a,b}`, `length_{a,b}`, `compactness_{a,b}`, `line_height_{a,b}`, `control_{a,b}`, plus `momentum_{a,b}` added by Stage 7 (`src/threat.py:75-79`).
  - `player_stats.parquet`: cumulative running totals per `(half, frame, player_id)` for `distance`, `top_speed`, `passes`, `passes_judged`, `passes_completed_est`, `shots`, `tackles`, `blocks`, `presses`, `xt_added`.
- **Panorama Calibration (`src/calibration.py:24-88`, `calibration/128057_2nd.yaml:1-100`)**: Fits a cylindrical or spherical panorama camera model (`scipy.optimize.least_squares` with `soft_l1` loss) to painted pitch-line intersections, then fits a ridge-regularized 2D quadratic residual correction (`RIDGE = 0.5`) on manually marked player feet, clamped to the marked pixel bounding box so the quadratic cannot diverge outside it (`src/calibration.py:44-53,79-82`).
- **Plain-JS Web Sync (`src/export_web.py:3-6,185-217`, `web/player.js:368-434`)**:
  - Stage 10 exports `goal_N.js` (calling `setData(n, data)`) and `goals.js` (`const MENU = ...`) as JS scripts instead of JSON so `web/index.html` opens directly from disk (`file://`) without CORS issues (`src/export_web.py:3-6`).
  - The player locks overlays to the exact displayed video frame using `video.requestVideoFrameCallback((_, meta) => show(meta.mediaTime))` (`web/player.js:428-429`), converting `meta.mediaTime` to frame index `clamp(Math.round(seconds * D.fps), 0, D.n - 1)` (`web/player.js:376-378`).
  - High-frequency visuals (player rings on video, 2D pitch map with Voronoi control + hulls + lines + ball trail, control chart) redraw every frame; text readouts, clock, momentum curve, and player card throttle to every `TEXT_EVERY = 5` frames during playback (and immediately when paused) so numbers remain readable (`web/player.js:369-382`).
  - Players are clickable both on the 2D pitch map (within 3 m) and directly on the video footage (distance in body widths to a vertical segment from feet to 1.8 m above, scaled by local `ux` pixels/metre) (`web/player.js:258-267`).

---

## 4. How It Solves Problems Similar to Ours

| Problem | `SoccerMap` Solution | Evidence (`path:line`) |
| --- | --- | --- |
| **Possession & owner** | Event-driven, not proximity-driven: a team holds possession from its event until the other team's next event (`pd.merge_asof`). Clock stops on `OUT`/`GOAL` and whenever `ball.status == 0` (dead). Same-frame ties between teams are broken by the player nearest the ball; stoppages win over live events. | `src/possession.py:17-58`, `config.yaml:76-77` |
| **Space control** | Nearest-player Voronoi on a `1.0 m` grid (`105 × 68` cells), including goalkeepers, clipped to the pitch; speed and direction are ignored. Exact ties score `0.5`. Returns `NaN` if either team has no players in the frame. Web player recomputes a `0.5 m` (`210 × 136`) grid live on Canvas. | `src/pitch_control.py:18-70`, `web/player.js:117-130` |
| **Team shape** | Outfielders only, clipped to the pitch: `width` (`y` span), `length` (`x` span), `compactness` (2D `scipy.spatial.ConvexHull.volume`), and `line_height` (mean depth from own goal line of the 4 deepest outfielders—explicitly documented as a back-four heuristic). | `src/shape.py:16-54`, `config.yaml:79-80` |
| **Momentum** | Sum of **positive** xT gains (`xt.clip(lower=0)`) over a trailing 180 s (`window_s: 180`) window per team, resetting each half. Losses are excluded because non-shot possessions would otherwise cancel out to 0. | `src/threat.py:11-13,51-56`, `config.yaml:93-94` |
| **Smoothing & velocities** | Savitzky-Golay quadratic filter (`window=25` frames = 1.0 s, `polyorder=2`) per contiguous player run (splits on player change, half change, or frame gap `diff != 1`). Velocity (`vx, vy`) comes from the analytical first derivative (`deriv=1`), avoiding finite-difference spikes on the `1.05 × 0.68 m` grid. Speeds `>12.0 m/s` keep the position row but set `vx, vy, speed` to `NaN`. | `src/smooth.py:28-88`, `config.yaml:68-74` |
| **Passes & completion rule** | Dataset has no pass-outcome labels. `classify()` marks a pass (`PASS`, `HIGH PASS`, `CROSS`) as `completed` only if the next event in the same half is by the same team and is not `OUT`. Crucially, it records `known = following.frame`, so a pass is counted in `passes_judged` and `passes_completed_est` **only once that next event occurs**. | `src/match_stats.py:16-66`, `src/player_stats.py:82-86` |
| **Pressures (heuristic)** | Carrier = player of the last non-`OUT` event while play is live and ball is within `2.0 m` (`press_ball_m`) of them. An opposing outfielder presses when within `3.0 m` (`press_radius_m`) of the carrier and closing speed `>1.0 m/s` (`press_closing_mps`). Presses by the same player `<1.0 s` apart (`press_join_s`) merge into one. | `src/player_stats.py:27-55`, `config.yaml:88-91` |
| **Avoiding future information (Causal Rule)** | Enforced systematically across the pipeline: (1) Stage 5 features use `positions_raw` instead of `positions` because centred Savitzky-Golay looks 0.5 s ahead (`src/features.py:8`); (2) `time_since_win` uses only past events (`src/features.py:38-49`); (3) xT and momentum credit an action at `counted_frame` = the **next** event's frame when its outcome is known (`src/threat.py:46,54`); (4) pass completion and shots-on-target credit at `known` = next event's frame (`src/match_stats.py:44,58-64`); (5) `momentum_curve` lags by 1 second so linear interpolation toward the next point never peeks ahead (`src/export_web.py:41-47`). | `src/features.py:7-10`, `src/threat.py:13,46`, `src/match_stats.py:8-9,44`, `src/export_web.py:38-47`, `tests/test_analytics.py:93-108` |
| **Validation** | Three layers: (1) synthetic unit tests in `tests/test_analytics.py` (no dataset needed, CI on push); (2) independent recount scripts in `scripts/check_*.py` sharing no logic with `src/` (e.g., `check_threat.py` deletes all future events at 300 random frames to verify causality; `check_shot_model.py` recounts AUC/log-loss/Brier without `sklearn`); (3) match-level train/val/test splits (`assert (by_split == 1).all()`) and 5-minute block bootstrap 95% CIs. | `tests/test_analytics.py:1-108`, `scripts/check_threat.py:20-80`, `scripts/check_shot_model.py:19-60` |

---

## 5. The Shot / xT Model: Code Verification & Implications for TaticAnalytics

### What the Code Actually Does
- **Data & Split (`config.yaml:21-25`, `src/features.py:92-145`)**: 10 matches split strictly by match (6 train, 2 validation: `117093, 132877`, 2 test: `128057, 132831`). `SHOT`, `GOAL`, and `OUT` rows are excluded as inputs; shots logged in the shooter's own half (`ball_x < 0`) are ignored as labelling errors (`src/features.py:106-110`).
- **Features (`src/features.py:33-35`)**:
  - `BALL_FEATURES` (6): `ball_x`, `ball_y`, `goal_distance`, `goal_angle`, `action` (categorical), `time_since_win`.
  - `TRACKING_FEATURES` (5): `defenders_in_way` (inside the ball–posts triangle), `nearest_defender`, `def_compactness`, `def_line_height`, `attackers_ahead`.
- **Training & Selection (`src/train_shot_model.py:44-69,111-132`)**: Grid search over `num_leaves ∈ {4, 7, 15}` and `min_data_in_leaf ∈ {20, 50, 100, 200}` with `learning_rate=0.03`, early stopping (`100` trees) on validation `binary_logloss`, and **no class weights** (`src/train_shot_model.py:8,47`). Among models within `tie_log_loss = 0.0005` of the best, the simplest (fewest leaves, most rows per leaf) is chosen (`src/train_shot_model.py:66-68`). A sensitivity check also retrains without the 5–0 match `118576` (`src/train_shot_model.py:124-130`).
- **Test Evaluation & Uncertainty (`src/train_shot_model.py:135-140`, `scripts/check_shot_model.py:51-60`)**: Test matches are scored by a separate `--test` invocation. `scripts/check_shot_model.py:51-60` computes the log-loss difference (`full - ball`) using a 5,000-draw bootstrap over **5-minute blocks** (`BLOCK_S = 300`) to account for autocorrelation between neighbouring actions.
- **README Reported Results (`README.md:29-40`)**: On 4,143 test actions (2 unseen matches), `full` achieves AUC `0.885`, log loss `0.149`, Brier `0.0417`; `ball` alone achieves AUC `0.881`, log loss `0.150`, Brier `0.0415`. The log-loss difference is `-0.0010` (95% CI `-0.0050` to `+0.0028`), meaning **player positions added no measurable gain over ball features**. Probabilities are slightly under-predicted on test (e.g., 3.5% predicted vs 5.6% actual on one test match). *(Note: `outputs/model/metrics.json` is not committed, so these numbers are cited from `README.md:31-39` and were not independently reproduced.)*

### What This Means for TaticAnalytics
1. **Ball position dominates xT**: Even with human-labelled player positions on full-pitch panoramic video, adding 5 tracking features did not measurably beat ball-only features. With TaticAnalytics's noisier CV-estimated player positions and partial broadcast camera views, a tracking-heavy xT model is unlikely to outperform a simple ball-location xT grid or ball-only model.
2. **Our bottleneck is ball coverage and event detection, not ML complexity**: SoccerMap's xT requires discrete ball-action events (`PASS`, `DRIVE`, `SHOT`, `OUT`) and continuous ball coordinates. TaticAnalytics currently has no event-spotting model and still faces ball-detection gaps/false positives (TA-141, TA-155, TA-156).
3. **Calibration matters more than AUC**: SoccerMap's decision to omit class weights because xT subtracts probabilities (`after - before`) is a key design lesson if TaticAnalytics ever builds a probabilistic threat model.

---

## 6. Candidate Features for TaticAnalytics

Comparison against existing TaticAnalytics issues: `TA-134` / `TA-141` / `TA-144` / `TA-149` / `TA-155` / `TA-156` (ball detection/filtering), `TA-145` (pass detection literature), `TA-150` (`pitch-replay` exploration), `TA-153` (track stitching), `TA-158` (two-neighbor jump rejection), `TA-159` (sprint count), `TA-160` (Tracking JSON v2), `TA-161` (team shape), `TA-162` (open-data validation), `TA-163` (FOV-clipped space control), `TA-164` (experimental pass counter), `TA-165` (team colour contrast).

| # | Candidate Feature / Mechanic | User Value | Effort | Deps & Licenses | Needs Better Ball / IDs? | Status vs Existing Issues |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | **Causal ("past-only") metric rule for live playback** | High — prevents future spoilers in live pass/possession/momentum panels | Low | None (pure Java) | No | **New** (not in TA-150 or TA-158..165) |
| 2 | **Frame-locked video-to-panel sync** | High — keeps 2D pitch, stats, and video aligned during play/seek | Medium | JavaFX Media / VLCJ (TBD) | No | **New** (desktop app currently shows 2D pitch; no frame-locked video sync) |
| 3 | **Interactive player card (running totals + heatmap + pass map)** | High — lets coaches click a player for live cumulative stats & maps | Medium | None (Java Core + JavaFX) | Benefits from stable IDs (passes need ball) | **New** (extends existing player stats/heatmap into a unified live card) |
| 4 | **Independent recount & causality audit scripts** | Medium–High — catches subtle bugs and look-ahead leaks in `java_core` | Low–Med | None (JUnit / Python) | No | **New** (complements TA-162 open-data validation) |
| 5 | **Pressing intensity / press-event heuristic** | Medium–High — adds defensive tactical metric (distance + closing speed) | Medium | None (pure Java) | **Yes** — needs ball carrier & reliable velocities | **New** (not in TA-150 or TA-158..165) |
| 6 | **Average formation & pass network chart** | High — classic tactical summary per half/clip | Medium | None (JavaFX Canvas / SVG) | **Yes** — strongly depends on pass detection (TA-145, TA-164) & stable IDs | **New** visualization (depends on **TA-145 / TA-164**) |
| 7 | **Rolling momentum curve (xT or territory-based)** | Medium — visualises match swings over a trailing window | Low–Med | None (Java Core + JavaFX) | **Yes** — needs xT or proxy (e.g., ball progression/field tilt) | **New** (proxy possible before full xT) |
| 8 | **Ball-only Expected Threat (xT) grid / model** | Medium — quantifies action value without heavy tracking features | Medium–High | None (static grid) or LightGBM (MIT) | **Yes** — requires reliable ball + action segmentation | **New** (defer until ball & pass detection mature) |
| 9 | **Savitzky-Golay smoothing & analytical velocity** | Low–Med — smoother velocity on quantized tracks | Low | Apache Commons Math (Apache-2.0) or pure Java | No | **Overlaps TA-158 / TA-159** (`DistanceSpeedStrategy` already smooths at 0.2 s; evaluate only if grid-quantization artifacts appear) |
| 10 | **Camera-FOV coverage clipping for space control** | Medium — avoids false Voronoi claims off-camera | Medium–High | None | No (frame-level) | **Duplicates TA-163** (already tracked from TA-150; SoccerMap uses full-pitch panoramas so it does not clip) |

### Prioritized Ideas & Issue Proposals (Not Opened)

1. **P1 (Small / Independent) — `java_core`: Enforce causal ("past-only") accounting for live playback metrics**
   - *Proposal*: Audit and enforce that any metric displayed at frame `t` (possession transitions, experimental pass outcomes in TA-164, future momentum) credits outcomes only at the frame they become known (`known_frame`), never using future frames. Add a causality test that truncates input frames at random timestamps `t` and asserts identical outputs up to `t`.
   - *Acceptance*: Unit tests verifying prefix-invariance for running totals and pass/possession observers.
2. **P1 (Medium / Independent) — `frontend` + `java_core`: Interactive clickable player card (live running totals + heatmap)**
   - *Proposal*: Allow clicking a player dot on the JavaFX 2D pitch to open a live player card showing cumulative distance, top speed, sprints (TA-159), and a running heatmap up to the current playback frame (with a pass-map tab gated behind TA-164).
   - *Acceptance*: Clicking any player opens/updates the card in sync with playback and seeking; PT/EN labels included.
3. **P1 (Small / Independent) — `java_core`: Independent recount tests for core metrics**
   - *Proposal*: Add brute-force, zero-shared-code reference recounts in JUnit for possession share, distance/speed, and team shape (TA-161) on synthetic fixtures, mirroring `SoccerMap`'s `scripts/check_*.py` pattern.
   - *Acceptance*: Independent recount tests pass in CI with tight numerical tolerances.
4. **P2 (Medium / UX) — `frontend`: Frame-locked video-to-panel playback sync**
   - *Proposal*: Explore adding optional synchronized match-video playback alongside the 2D pitch in JavaFX, driving all panels from the video's active frame timestamp (analogous to `requestVideoFrameCallback` + `meta.mediaTime`) with throttled text updates (~5 Hz) to keep digits readable.
   - *Acceptance*: Design spike confirming Windows JavaFX video decoding/sync drift `<1 frame` without bundling GPL binaries.
5. **P2 (Ball & ID-dependent) — `java_core` + `frontend`: Pressing events heuristic**
   - *Proposal*: Implement a configurable press detector (opposing outfielder within `3.0 m` of the ball carrier with closing speed `>1.0 m/s`, merging presses `<1.0 s` apart) once ball carrier identification is reliable. Label as an experimental estimate in the UI.
   - *Acceptance*: Unit tests on synthetic closing/non-closing runs and merge gaps; documented thresholds.
6. **P2 (Ball & ID-dependent) — `frontend` + `java_core`: Average formation & pass network view**
   - *Proposal*: Render per-half average player positions (while own team has possession, distinguishing full-half vs partial-half tracks) connected by pass-pair edges above a minimum threshold, building on TA-145 and TA-164.
   - *Acceptance*: Static/interactive JavaFX view with clear experimental disclaimer when using heuristic passes.
7. **P3 (Ball-dependent) — `java_core` + `frontend`: Territory/xT rolling momentum chart**
   - *Proposal*: Add a trailing-window (e.g., 3-minute) momentum chart. Start with a lightweight ball-only xT lookup grid (or field-tilt/ball-progression proxy) rather than a tracking-feature ML model, since SoccerMap's ablation showed no measurable gain from player positions.
   - *Acceptance*: Causal rolling-window calculation (gains only, or clearly defined net territory) verified by prefix-invariance test.

---

## 7. Open Data as Reference for Validation (No Download Performed)

Based on `README.md:7,70,104-109,124`, `config.yaml:11-25,52-66`, and `src/ingest.py:40-98`:

- **Dataset**: **SoccerTrack v2** (`atomscott/soccertrack-v2`, pinned at `v1.2`), published by Scott et al. (*arXiv:2508.01802*), licensed under **CC BY 4.0** (`README.md:124`).
- **Access & Size**: **Gated on Hugging Face**—requires accepting terms and authenticating via `hf auth login` (`README.md:70`, `src/download.py:3,83-86`). Full download for 10 matches + demo video requires **~65 GB** of disk space (`README.md:70`); individual GSR JSON files are ~2.7 GB each (`src/ingest.py:3`) and panoramic videos are ~3.3 GB per half (`config.yaml:16`).
- **Format**:
  - `gsr`: per-half JSON with `bbox_pitch` (`x_bottom_middle`, `y_bottom_middle` in metres, quantized to a `1.05 × 0.68 m` grid; `config.yaml:55-56`), `player_id`, `team` (`left`/`right`), `role` (`player`/`goalkeeper`).
  - `ball`: per-half `.npz` (`frame`, `x`, `y`, `status` codes `-1..3`, interpolated between labelled events; `README.md:105`).
  - `bas`: per-match JSON of 12-class ball action spotting events (`PASS`, `DRIVE`, `SHOT`, `GOAL`, `OUT`, etc.).
- **Feasibility & Limits for TaticAnalytics**:
  - **Positions**: Usable in principle for validating position-based kinematics/shape/space-control (under CC BY 4.0 attribution), but the `1.05 × 0.68 m` grid quantization, 65 GB footprint, gated login, and known sway artifacts in match `132831` (`README.md:106-107`) make **Metrica/SkillCorner via `kloppy` (TA-162)** a much lighter first validation target.
  - **No ground-truth possession/passes**: Tracking positions alone do not provide ground-truth possession or pass completion. Even with SoccerTrack v2's BAS event labels, pass accuracy, pass receivers, shots on target, and presses are **not** labelled and had to be estimated heuristically (`README.md:113`), and two matches (`132831`, `132877`) lack possession/dead-ball status codes (`README.md:108`).

---

## 8. What Does NOT Fit TaticAnalytics and Why

- **No-CV assumption (labelled positions & events)**: `SoccerMap` consumes pre-labelled GSR positions and BAS events (`README.md:25`). TaticAnalytics extracts tracking from raw broadcast/tactical video via `cv_pipeline/`, where identities fragment and ball detection has gaps.
- **No declared license**: Without a license, zero code or web assets from `SoccerMap` can be reused; every adopted idea must be written from scratch.
- **Python 3.14 + 65 GB gated dataset**: TaticAnalytics's Python pipeline targets standard supported Python versions and lightweight local workflows; requiring Python 3.14 (`README.md:70`, `requirements.txt:1`) and 65 GB of gated Hugging Face data is unsuitable for our dev/CI setup.
- **Static panorama calibration & virtual camera cropping (`src/calibration.py`, `src/camera.py`)**: Assumes a fixed, stitched `4096 × 1080` full-pitch panorama with manual per-half landmark/feet YAML files (`calibration/128057_2nd.yaml`). TaticAnalytics handles moving/panning broadcast cameras (`docs/camera-motion-ta109.md`).
- **Browser-based plain-JS player (`web/player.js`)**: TaticAnalytics's desktop client is a packaged Windows **JavaFX** application (`frontend/`). The *sync and UX patterns* (frame-locked playback, clickable player cards, throttled text updates) are worth adapting to JavaFX, not the HTML/JS stack itself.

---

## 9. Not Confirmed

The following items were **not executed or verified live** in this exploration:

- **Unit test suite (`python -m pytest`)**: Not executed; no virtual environment or packages from `requirements.txt` were installed.
- **Pipeline stages 1–10 and `scripts/check_*.py`**: Not executed (require the gated ~65 GB SoccerTrack v2 dataset and Python 3.14).
- **Shot-model numbers (`AUC 0.885`, log loss `0.149`, 95% CI `-0.0050` to `+0.0028`)**: Cited from `README.md:31-39`; `outputs/model/metrics.json` is not in the repository and was not reproduced.
- **Live web player (`web/index.html`) and `docs/demo.mp4`**: Not opened in a browser or media player; all claims about `web/player.js` are from static reading at commit `934f918571781c05204f34b6a5d7faae4e5aaf54`.
- **SoccerTrack v2 Hugging Face gated terms**: Not accessed or accepted; CC BY 4.0 attribution is cited from `README.md:124`.
