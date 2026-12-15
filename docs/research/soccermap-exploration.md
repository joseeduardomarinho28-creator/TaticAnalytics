# Exploration Report: `SoccerMap` (TA-167)

This report documents a static exploration of [ivan-chongmx/SoccerMap](https://github.com/ivan-chongmx/SoccerMap) at commit **`934f918571781c05204f34b6a5d7faae4e5aaf54`** to identify architectural patterns, analytics methods, validation practices, and candidate features for TaticAnalytics. All `path:line` citations in this report refer to that commit.

> **License & Scope Note**: `ivan-chongmx/SoccerMap` declares **no software license** for its own code (no `LICENSE` file in the repository root; the GitHub API returns `license: null`). Do **not** copy code from this repository into TaticAnalytics; any adopted idea must be reimplemented from scratch. Third-party assets and data referenced by the project carry their own licenses (the bundled Barlow Condensed font is under the SIL Open Font License, and SoccerTrack v2 data is under CC BY 4.0 with gated access on Hugging Face; `README.md:124-126`).
>
> The external repository was cloned into an isolated directory outside this repository (`C:\Users\josee\.taticanalytics-explore\SoccerMap`). All third-party files (including `CLAUDE.md`) were treated strictly as data. No dataset was downloaded, no Hugging Face login was performed, Python 3.14 was not installed, no dependencies were installed, and no code or tests from the clone were executed.

---

## 1. Project Map

`SoccerMap` is an offline 10-stage Python analytics pipeline over labeled tracking and event data from **SoccerTrack v2**, paired with a standalone plain-JavaScript web player for synchronized goal-clip playback (`README.md:5-11,49-66`). There is no computer vision for tracking inference (`README.md:25`); OpenCV is used only to read and crop panoramic video during web export (`src/camera.py:8-10,77-85`, `src/export_web.py:19,50-64`).

Key terms used in this report:
- **GSR** (Game State Reconstruction): per-half JSON files containing frame-level labeled player pitch coordinates (`src/ingest.py:40-64`).
- **BAS** (Ball Action Spotting): per-match JSON files containing 12-class ball action events (`src/ingest.py:80-97`).
- **xT** (Expected Threat): here defined as the change in predicted probability of a shot within 10 seconds before vs. after a ball action (`src/threat.py:1-10,31-48`).
- **Team possession vs. ball carrier**: `SoccerMap` computes possession at the **team** level (`A`, `B`, or missing/dead; `src/possession.py:50-58`), whereas the **ball carrier** (a specific player ID) is inferred separately for the press heuristic from the last event's actor (`src/player_stats.py:37-45`).

Repository layout (file tree observed; only files listed in Section 2 were read):
- **Configuration & Calibration**:
  - `config.yaml:1-122` — Central configuration for paths, dataset revision (`atomscott/soccertrack-v2@v1.2`), train/validation/test/demo match splits, pitch dimensions (`105 × 68 m`), smoothing, thresholds, model, web, and chart parameters.
  - `calibration/128057_2nd.yaml:1-127` — Manually marked pitch-line landmarks and player-feet ground-contact points on the `4096 × 1080` panorama for the demo match's second half only (`README.md:120`).
- **Pipeline Modules (`src/`)**:
  - `src/download.py:26-111` — Stage 1: gated Hugging Face `snapshot_download` for GSR, BAS, ball, and (for the demo match) panoramic video.
  - `src/ingest.py:40-202` — Stage 2: streams ~2.7 GB GSR JSON files with `ijson`, reads ball `.npz` and BAS event JSON, resolves stable team IDs (`A`/`B`) across halves, writes `positions_raw.parquet`, `ball.parquet`, `events.parquet`.
  - `src/smooth.py:28-105` — Stage 3: centered Savitzky-Golay position smoothing and analytical velocity derivation per contiguous player run (`positions.parquet`).
  - `src/frame_stats.py:23-47`, `src/possession.py:17-58`, `src/shape.py:16-54`, `src/pitch_control.py:18-70` — Stage 4: 25 fps per-frame team possession, team shape, and Voronoi pitch control (`frame_stats.parquet`).
  - `src/features.py:31-148` — Stage 5: per-action feature table (`outputs/features.parquet`) across all 10 matches.
  - `src/train_shot_model.py:44-154` — Stage 6: trains and evaluates two LightGBM binary classifiers (`full` and `ball`) on match-level splits (`outputs/model/`).
  - `src/threat.py:31-80` — Stage 7: computes per-action xT (`threat.parquet`) and appends 3-minute rolling `momentum_a`/`momentum_b` to `frame_stats.parquet`.
  - `src/player_stats.py:27-113`, `src/match_stats.py:16-66` — Stage 8: cumulative per-player running totals (`player_stats.parquet`), press heuristic, pass completion/receiver estimation, and running team totals (team totals are computed during web export, not written as a separate Parquet in Stage 8).
  - `src/charts.py:33-128` — Stage 9: static Matplotlib average formation and pass network (`pass_network.png`).
  - `src/export_web.py:38-238`, `src/calibration.py:24-88`, `src/camera.py:18-85` — Stage 10: virtual 16:9 camera crop of the panorama, FFmpeg H.264 clip encoding (`goal_N.mp4`), and per-frame JS data bundles (`goal_N.js`, `goals.js`).
- **Web Player (`web/`)**:
  - `web/player.js:1-435` (plus `web/index.html`, `web/style.css`, and `web/fonts/` present in the tree) — Plain JS player with movable/resizable panels, interactive 2D pitch map, player cards, and video overlays (`README.md:11,100`).
- **Validation & CI (`tests/`, `scripts/`, `.github/`)**:
  - `tests/test_analytics.py:19-108` — 10 synthetic unit tests (no dataset required), run on Python 3.14 on `push` to `main` and on `pull_request` (`.github/workflows/tests.yml:3-7,16-22`).
  - `scripts/check_threat.py:20-91`, `scripts/check_shot_model.py:19-69` (plus other `scripts/check_*.py` present in the tree) — Verification scripts that require generated pipeline outputs from the dataset (`README.md:66`).

---

## 2. What Was Read and Executed

- **Read**: `README.md`, `requirements.txt`, `config.yaml`, `calibration/128057_2nd.yaml`, `.github/workflows/tests.yml`, `src/download.py`, `src/ingest.py`, `src/smooth.py`, `src/possession.py`, `src/pitch_control.py`, `src/shape.py`, `src/frame_stats.py`, `src/features.py`, `src/train_shot_model.py`, `src/threat.py`, `src/player_stats.py`, `src/match_stats.py`, `src/charts.py`, `src/export_web.py`, `src/calibration.py`, `src/camera.py`, `web/player.js`, `tests/test_analytics.py`, `scripts/check_threat.py`, and `scripts/check_shot_model.py`.
- **Not read** (tree-level presence or README/JS references only): `web/index.html`, `web/style.css`, `web/fonts/BarlowCondensed-OFL.txt`, `scripts/check_smooth.py`, and the remaining `scripts/check_*.py` files.
- **Executed**: **None.** Per task constraints (avoid installing Python 3.14 or heavy dependencies such as `lightgbm`, `scipy`, `scikit-learn`, `matplotlib`, and `pandas`, which are transitively imported by `tests/test_analytics.py` via `src.smooth` and `src.threat`), no virtual environment was created and `pytest` was not run.

---

## 3. How It Works

### Architecture & 10-Stage Data Flow

```text
  [1. download]  SoccerTrack v2 (HF gated: GSR JSON, BAS JSON, ball .npz, panorama MP4)
        |
        v
  [2. ingest]    --> positions_raw.parquet, ball.parquet, events.parquet
        |
        +-----------------------------------------------------+
        v                                                     v
  [3. smooth]    --> positions.parquet                   [5. features] (reads positions_raw,
        |              (smoothed x/y, vx, vy, speed)          |         ball, events)
        v                                                     v
  [4. frame_stats] -> frame_stats.parquet                [6. train_shot_model]
        |             (team possession, shape,                |  --> outputs/model/shot_{full,ball}.txt
        |              pitch control @ 25 fps)                v
        |                                                [7. threat] (reads features, events,
        |                                                     |       frame_stats, shot_full.txt)
        |                                                     |  --> threat.parquet
        |                                                     |  --> updates frame_stats.parquet
        |                                                     |      with momentum_a/b
        +------------------------+----------------------------+
        |                        |
        v                        v
  [8. player_stats]        [9. charts]
   reads: positions,        reads: positions, ball,
   ball, events, threat,    events, frame_stats (possession)
   frame_stats (poss.)      --> pass_network.png
   --> player_stats.parquet
        |
        +--- (+ positions, ball, events, frame_stats, panorama MP4, calibration/*.yaml)
        v
  [10. export_web] --> web/data/goal_N.mp4, goal_N.js, goals.js  -->  [web/player.js]
```

### Key Technical Details

- **Parquet Tables (`src/ingest.py:188-201`, `src/smooth.py:86-102`, `src/frame_stats.py:33-44`, `src/player_stats.py:94-110`)**:
  - `positions_raw.parquet`: `match_id`, `half`, `frame`, `t_sec`, `player_id`, `team` (`A`/`B`), `team_side` (`left`/`right`), `role` (`player`/`goalkeeper`), `x_m`, `y_m` (quantized to a `1.05 × 0.68 m` grid; `config.yaml:55-56`). Team identity (`A`/`B`) is not provided directly across halves: `ingest.py:101-176` links sides to `A`/`B` using `PASS`/`DRIVE` agreement with provider ball status 5 frames later (or shared `player_id` fallback when status codes are absent).
  - `positions.parquet`: replaces `x_m`, `y_m` with Savitzky-Golay smoothed values and adds `vx`, `vy`, `speed` (`float32`).
  - `ball.parquet`: `match_id`, `half`, `frame`, `x_m`, `y_m`, `status` (`int8`; codes `-1..3` are inferred from events, not documented by the provider; `config.yaml:59-65`).
  - `events.parquet`: `match_id`, `half`, `frame`, `label`, `team`, `team_side`, `player_id`.
  - `frame_stats.parquet`: built on `ball.parquet`'s `(half, frame)` grid with left joins (`src/frame_stats.py:33-41`), storing `possession`, `width_{a,b}`, `length_{a,b}`, `compactness_{a,b}`, `line_height_{a,b}`, `control_{a,b}`, plus `momentum_{a,b}` appended by Stage 7 (`src/threat.py:75-79`).
  - `player_stats.parquet`: `match_id`, `half`, `frame`, `player_id`, plus cumulative `distance`, `top_speed`, `passes`, `passes_judged`, `passes_completed_est`, `shots`, `tackles`, `blocks`, `presses`, `xt_added`.
- **Panorama Calibration (`src/calibration.py:21,24-88`, `calibration/128057_2nd.yaml:1-127`)**: Fits a cylindrical or spherical panorama camera model (`scipy.optimize.least_squares` with `soft_l1` loss) to painted pitch-line intersections, then fits a ridge-regularized 2D quadratic residual correction (`RIDGE = 0.5`) on manually marked player feet, clamping the correction terms to the marked pixel bounding box (`src/calibration.py:44-53,79-82`). Only the second half of match `128057` has a calibration YAML in the repository (`README.md:120`), and `export_web.py:143` requires a calibration file per match/half, so exporting all goals requires creating calibration files for each goal's half.
- **Plain-JS Web Sync (`src/export_web.py:3-6,120-125,185-217`, `web/player.js:258-267,368-434`)**:
  - Stage 10 writes `goal_N.js` (calling `setData(n, data)`) and `goals.js` (`const MENU = ...`) as scripts instead of JSON so `web/index.html` can be opened directly from disk (`file://`) without CORS errors (`src/export_web.py:3-6`).
  - The player uses `video.requestVideoFrameCallback((_, meta) => show(meta.mediaTime))` (`web/player.js:428-429`) to map `meta.mediaTime` to `clamp(Math.round(seconds * D.fps), 0, D.n - 1)` (`web/player.js:376-378`), which is intended to keep overlays aligned with the displayed video frame (actual alignment, performance, and cross-browser compatibility were not tested; `README.md:100` mentions Chrome only).
  - Visuals (player rings, 2D pitch map with Voronoi control + hulls + lines + ball trail, control chart) redraw every frame; text readouts, clock, momentum curve, and player card throttle to every `TEXT_EVERY = 5` frames during playback (and immediately when paused) (`web/player.js:369-382`).
  - Players are clickable on the 2D pitch map (within `3 m`) and on the video footage (distance to a vertical segment from feet to `1.8 m` above, normalized by local `ux` pixels/meter, threshold `< 1`; `web/player.js:258-267`).

---

## 4. How It Solves Problems Similar to Ours

| Problem | `SoccerMap` Solution | Evidence (`path:line`) |
| --- | --- | --- |
| **Team possession** | Event-driven, team-level (`A`, `B`, or missing): a team holds possession from its event until the other team's next event (`pd.merge_asof`). `OUT` and `GOAL` persist as dead until a new event; `ball.status == 0` also nulls that frame. Same-frame ties between teams are broken by the nearest available player; stoppages take priority over live events. `README.md:112` reports 90.4% agreement with provider codes on one match (no independent ground truth; two matches lack status codes). | `src/possession.py:17-58`, `config.yaml:76-77`, `README.md:108,112` |
| **Space control** | Nearest-player Voronoi on a `1.0 m` grid (`105 × 68 = 7,140` cells), including goalkeepers, with coordinates clipped to the pitch; speed and direction are ignored. Exact ties score `0.5`; returns `NaN` if either team has no players in the frame. The web player recomputes a separate `0.5 m` (`210 × 136`) grid live on Canvas. | `src/pitch_control.py:18-70`, `config.yaml:82-83`, `web/player.js:117-130` |
| **Team shape** | Outfielders only, clipped to the pitch: `width` (`y` span), `length` (`x` span), `compactness` (2D `ConvexHull.volume` in m², `NaN` if degenerate), and `line_height` (mean depth from own goal line of **up to** 4 deepest outfielders—a back-four heuristic). | `src/shape.py:16-54`, `config.yaml:79-80` |
| **Momentum** | Sum of positive xT gains (`xt.clip(lower=0)`) over a trailing 180 s window per team, resetting each half. The author's stated rationale for omitting losses is to avoid non-shot possessions canceling out. | `src/threat.py:11-15,51-56`, `config.yaml:93-94` |
| **Smoothing & velocities** | Centered Savitzky-Golay quadratic filter (`window=25` frames = 1.0 s, `polyorder=2`) per contiguous player run (splits on player/half change or frame gap `diff != 1`; shrinks window to largest odd length on short runs, or keeps raw positions with `NaN` velocity if too short). Velocity (`vx, vy`) comes from the analytical first derivative (`deriv=1`). Speeds `>12.0 m/s` keep the position row but set `vx, vy, speed` to `NaN`. Not validated against ground truth (`README.md:106`). | `src/smooth.py:28-88,91-102`, `config.yaml:68-74` |
| **Passes & completion** | Dataset lacks pass outcomes. `classify()` marks `PASS`/`HIGH PASS`/`CROSS` as `completed` if the next event in the same half is by the same team and is not `OUT` (no gap limit or distinct-actor check in `classify()`; the last pass in a half stays unjudged). Credited at `known` = next event's frame. Receiver ID is estimated in `src/charts.py:35-38` (excluding same ID); pass map endpoints use the ball position at `known` (`src/player_stats.py:58-67`). | `src/match_stats.py:16-66`, `src/player_stats.py:58-67,82-86`, `src/charts.py:35-38` |
| **Pressures (heuristic)** | Carrier = player of the last event; if the last event is `OUT`, `carrier` is **cleared** (not rolled back to an earlier event). Active while team possession is non-null and ball-to-carrier distance `< 2.0 m`. An opposing outfielder presses when distance to carrier `< 3.0 m` and closing speed `> 1.0 m/s` (both strict). A new press episode starts only when `gap > 1.0 s` (exact `1.0 s` still merges). Depends on smoothed velocities of both players. | `src/player_stats.py:27-55`, `config.yaml:88-91` |
| **Causal vs. non-causal mechanics** | **Causal (past-only recognition/features)**: Stage 5 tracking features read `positions_raw` (`src/features.py:7-10,129-132`); `time_since_win` uses only prior events (`src/features.py:38-49`); pass completion and xT/momentum are credited at the next event's frame (`known` / `counted_frame`); `momentum_curve` lags by 1 s so interpolation does not peek ahead (`src/export_web.py:38-47`). **NOT causal**: (1) `src/smooth.py:49-59` is centered (looks up to 12 frames ahead in the interior, plus edge effects) and feeds possession tie-breaks, shape, pitch control, distance, top speed, presses, and web export (`src/frame_stats.py:27-38`, `src/player_stats.py:42-55,74-97`, `src/export_web.py:138-139`); (2) shots on target check `ball.status` up to 1 s after the shot (`src/match_stats.py:27-44,58-64`), which can look past `known` if the next event occurs sooner (`GOAL` is credited on its own frame); (3) the input ball track itself is reconstructed/interpolated between event anchors (`README.md:105`); (4) the virtual camera path interpolates and Gaussian-smooths crops offline (`src/camera.py:43-73`). | `src/features.py:7-10,38-49`, `src/smooth.py:49-59`, `src/match_stats.py:27-44,58-64`, `src/export_web.py:38-47`, `src/camera.py:43-73` |
| **Validation** | (1) 10 synthetic unit tests in `tests/test_analytics.py:30-108` (no dataset needed, run in CI on `push` to `main` and `pull_request` under Python 3.14); (2) verification scripts in `scripts/` that **partially** recount results: `scripts/check_threat.py:17,20-33,65-79` has its own `recount_xt` loop, but its 300-frame momentum check calls production `add_threat` and reuses precomputed `before` probabilities (testing momentum on that slice, not upstream feature/ball leakage); `scripts/check_shot_model.py:16-17,21-48` recounts AUC/log-loss/Brier without `sklearn` directly, while reusing production models, constants, and `features.parquet`; (3) match-level train/val/test splits (`scripts/check_shot_model.py:34-35`) and 5-minute block bootstrap 95% CIs (`scripts/check_shot_model.py:19,51-60`). | `tests/test_analytics.py:30-108`, `.github/workflows/tests.yml:3-7,16-22`, `scripts/check_threat.py:17-79`, `scripts/check_shot_model.py:16-60` |

---

## 5. The Shot / xT Model: Code Verification & Implications for TaticAnalytics

### How the Model and xT Are Computed
- **Data, Target & Split (`config.yaml:21-25`, `src/features.py:52-59,92-145`)**: 10 matches split by match (6 train, 2 validation: `117093, 132877`, 2 test: `128057, 132831`). `SHOT`, `GOAL`, and `OUT` rows are excluded as inputs. The binary target `shot_10s` is whether the acting team logs a `SHOT` or `GOAL` (excluding shots with `ball_x < 0`) within 10 seconds in the same half—including sequences where the opponent acts in between (`src/features.py:52-59,106-110`). Thus the model predicts **shot likelihood**, not goal probability.
- **Features (`src/features.py:33-35`)**:
  - `BALL_FEATURES` (6): `ball_x`, `ball_y`, `goal_distance`, `goal_angle`, `action` (categorical), `time_since_win` (using the event-reconstructed ball track).
  - `TRACKING_FEATURES` (5): `defenders_in_way` (inside the ball–posts triangle), `nearest_defender`, `def_compactness`, `def_line_height`, `attackers_ahead` (outfielders only).
- **Training & Selection (`src/train_shot_model.py:44-69,111-140`, `config.yaml:96-106`)**: Grid search over `num_leaves ∈ {4, 7, 15}` and `min_data_in_leaf ∈ {20, 50, 100, 200}`, `learning_rate=0.03`, up to 2,000 trees with **100 rounds of patience** on validation `binary_logloss`, and **no class weights** (`src/train_shot_model.py:8,47`). Among models within `tie_log_loss = 0.0005` (inclusive) of the best, the simplest (fewest leaves, largest `min_rows`) is chosen (`src/train_shot_model.py:66-68`). A sensitivity check retrains without match `118576` (5–0, 31% of training shots; `config.yaml:106`). Test evaluation is invoked via `--test` (`src/train_shot_model.py:135-140`).
- **Expected Threat Calculation (`src/threat.py:31-70`)**: Uses `shot_full.txt` (`src/threat.py:64`) to predict `before` for each scored action, then computes `xt = after - before`:
  - If the next event in the same half is by the same team, has a `before` score (not `OUT`), and occurs `< 15 s` later (`possession_gap_s`), `after = following["before"]`.
  - If the next event in the same half is `SHOT` or `GOAL` by the same team, `after = 1.0` (applied even if `>= 15 s` later and without reapplying the own-half shot filter; `src/threat.py:44`).
  - In all other cases (turnover, `OUT`, gap `>= 15 s`, or half end), `after = 0.0`.
  - `counted_frame` is the next event's frame, or the last frame of the half (`half_end`) if no next event exists (`src/threat.py:46`).
- **Documented Test Results (`README.md:29-41`, `scripts/check_shot_model.py:51-60`)**: Trained on **11,874** actions (6 matches) and tested on **4,143** actions (2 unseen matches; `132831` has ~65 s of tracking sway affecting 26 events, `README.md:107`):
  - `full`: AUC `0.885`, log loss `0.149`, Brier `0.0417`.
  - `ball`: AUC `0.881`, log loss `0.150`, Brier `0.0415`.
  - `Always guess the training average` (baseline): AUC `0.500`, log loss `0.200`, Brier `0.0479`.
  - Log-loss difference (`full - ball`): `-0.0010`, with a 5,000-draw **5-minute block bootstrap** 95% range of `-0.0050` to `+0.0028` (spanning both gain and loss). Predicted probabilities ran slightly low on test (e.g., 3.5% predicted vs. 5.6% actual on one match). *(These numbers are cited from `README.md:29-41`; `outputs/model/metrics.json` is not committed and was not reproduced.)*

### Implications for TaticAnalytics
- The ablation shows **no measurable log-loss gain from these 5 outfielder tracking features over the 6-feature `ball` model in this 2-match test set**—not a general proof that player positions never help or that a bare position grid outperforms tracking models. Note also that `ball` includes `action` type and `time_since_win` on an event-reconstructed ball track.
- For TaticAnalytics, the practical takeaway is that **an event-driven xT model requires reliable ball continuity, attack direction, and discrete ball-action labels**, which we do not yet have (ball coverage and filtering are active work in `TA-141`, `TA-155`, `TA-156`, and pass detection is in `TA-145`/`TA-164`). Omitting class weights when subtracting probabilities (`after - before`) is a useful design consideration if we ever train a probabilistic threat model.

---

## 6. Candidate Features for TaticAnalytics

Comparison against existing TaticAnalytics code and Linear issues: `PossessionStrategy.java`, `DistanceSpeedStrategy.java`, `HeatmapStrategy.java`, `PlayerAnalysisController.java`, `PlayerHeatmapView.java`, `JsonFrameParser.java` (`docs/reference/tracking-json-v1.md:73-80`), `TA-134` (temporal possession/stoppages with manual ground truth), `TA-141` (Done: stationary ball false-positive filter), `TA-145` (pass detection literature), `TA-150` (`pitch-replay` exploration), `TA-153` (track stitching), `TA-158` (two-neighbor jump rejection, no new producer smoothing), `TA-159` (sprint count preserving 0.5 s top speed), `TA-160` (Tracking JSON v2), `TA-161` (team shape), `TA-162` (open-data metric validation), `TA-163` (FOV-clipped space control), `TA-164` (experimental pass counter), and `TA-165` (team color contrast).

| # | Candidate Feature / Mechanic | Preliminary Value | Preliminary Effort | Deps & Licenses | Key Dependencies & Risks | Status vs. Existing Code / Issues |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | **Frame-locked video-to-panel playback sync** | High | Medium | JavaFX Media / VLCJ (TBD; check license) | Source video timestamp/frame mapping, tracking gaps/cuts, Windows codec & bundle license | **New** (distinct from `TA-150` replay export; desktop app currently shows 2D pitch without synced source video) |
| 2 | **Pressing-event heuristic** | Medium | Medium | None (pure Java) | Team assignment, ball carrier ID, noisy CV positions/velocities (1 m/s closing speed), ID stability for episode merging, camera FOV clipping opponents, own labeled eval | **New** (experimental; not in `TA-150` or `TA-158..165`) |
| 3 | **Expected Threat (xT) & rolling momentum** | Medium | Medium–High | None (static grid) or LightGBM (MIT) | Ball coverage/continuity, attack direction, discrete action/pass events, clip length (3-min window exceeds short test clips in `TA-134`); selective zone/camera losses bias proxies | **New** (hypothesis; not proposed in existing issues) |
| 4 | **Prefix-invariance causality audit tests** | Medium | Low | None (JUnit) | Distinguish confirmation latency, retrospective display, and intentionally centered distance smoothing | **Partial / Overlaps `PossessionStrategy.java` & `TA-134`** (`PossessionStrategy` already confirms temporally and credits pending time; narrow test extension only) |
| 5 | **Clickable player card (pitch click + cumulative-to-frame view)** | Medium–High | Medium | None (Java Core + JavaFX) | Stable IDs; sprints depend on `TA-159`; pass map depends on `TA-164` (not automatic from transition counts) | **Partial / Overlaps `HeatmapStrategy.java` / `PlayerAnalysisController.java` / `PlayerHeatmapView.java`** (increment is pitch-click selection + live cumulative view) |
| 6 | **Synthetic independent-recount JUnit tests** | Medium | Low | None (JUnit) | Synthetic oracles check formula correctness, not real-world possession accuracy | **Overlaps `TA-162` & `TA-161`** (`TA-162` already plans independent distance/speed recalculation on open data) |
| 7 | **Average formation (in-possession) & pass network** | Medium–High | Medium | None (JavaFX Canvas) | Formation needs team possession + IDs (biased by FOV, visibility time, ID swaps); pass network needs `TA-145`/`TA-164` + receiver heuristic | **Overlaps `TA-161`, `TA-145`, `TA-164`** (`TA-161` covers team shape; `TA-145`/`TA-164` cover passes/networks; receiver heuristic & in-possession formation are increments) |
| 8 | **Savitzky-Golay smoothing & analytical velocity** | Low | Low | Apache Commons Math (Apache-2.0) or pure Java | Solves grid quantization, not homography jitter, jumps, or fragmentation | **Overlaps `DistanceSpeedStrategy.java`, `TA-158`, `TA-159`** (do not add a second producer smoother or change 0.5 s top speed) |
| 9 | **Camera-FOV coverage clipping for space control** | Medium | Medium–High | None (Java Core + JavaFX) | Per-frame FOV polygon + **`TA-160` (Tracking JSON v2)**, because `JsonFrameParser.java` (`docs/reference/tracking-json-v1.md:73-80`) rejects unknown fields | **Duplicates `TA-163`** (`SoccerMap` uses full-pitch panoramas and does not clip to FOV) |

### Prioritized Ideas & Issue Proposals (Not Opened)

1. **P1 (New, Spike) — `frontend` + `cv_pipeline`: Spike frame-locked source-video sync with 2D pitch and panels**
   - *Proposal*: Run a scoped design spike to synchronize source match video with the JavaFX 2D pitch and stat panels during play and seek, driving overlays from the active video frame timestamp (analogous to `requestVideoFrameCallback` + `meta.mediaTime`) with throttled text updates (~5 Hz). Base frame/timestamp alignment on `cv_pipeline/src/video_io.py`, `exporter.py`, `export_rules.py`, and `docs/reference/tracking-json-v1.md`, accounting for tracking gaps and shot cuts.
   - *Acceptance*: Spike report evaluating Windows JavaFX video decoding, target drift (`< 1 frame`), CPU budget, and distribution license compatibility (no bundled GPL binaries).
2. **P2 (Incremental UX) — `frontend` + `java_core`: Pitch-click player selection and cumulative-to-frame player card**
   - *Proposal*: Extend existing `PlayerAnalysisController` and `PlayerHeatmapView` so clicking a player on the 2D pitch opens a live card showing running totals and heatmap up to the current playback frame. Keep sprints gated on `TA-159` and any pass-map tab gated on `TA-164`.
   - *Acceptance*: Clicking a player updates the card on play/seek; PT/EN labels included; no regression to existing player analysis views.
3. **P2 (Narrow Audit) — `java_core`: Prefix-invariance causality tests for live playback observers**
   - *Proposal*: Complement existing `PossessionConfirmationTest` and `PossessionRunningTotalsTest` with prefix-truncation tests verifying that live-displayed running totals (and future `TA-164` pass outcomes) do not change when future frames are appended, while explicitly documenting where centered smoothing (`DistanceSpeedStrategy`) is intentionally non-causal.
   - *Acceptance*: JUnit prefix-invariance tests pass in CI.
4. **P3 (New, Experimental) — `java_core` + `frontend`: Pressing-event heuristic prototype**
   - *Proposal*: Prototype a configurable press detector (opposing outfielder `< 3.0 m` from ball carrier, closing speed `> 1.0 m/s`, merging gaps `<= 1.0 s`) only after team assignment, ball carrier identification, velocity noise, and ID stability are sufficient, evaluated against a small manually labeled sample.
   - *Acceptance*: Unit tests on synthetic closing/non-closing runs and merge boundaries; labeled experimental in UI with FOV/noise caveats.
5. **P3 (New, Hypothesis) — `java_core` + `frontend`: Explore xT / rolling momentum once ball & event inputs mature**
   - *Proposal*: Defer until ball continuity, attack direction, and action/pass segmentation (`TA-145`, `TA-155`, `TA-156`, `TA-164`) are reliable, and evaluate window length against actual clip durations (a 3-minute window exceeds short test clips). Treat any tracking vs. ball-only comparison as an empirical question on our own footage.
   - *Acceptance*: Feasibility note defining required inputs, window sizing, and bias checks for camera/zone coverage gaps.

---

## 7. Open Data as Reference for Validation (No Download Performed)

Based on `README.md:7,70,104-113,124`, `config.yaml:11-25,52-66`, and `src/ingest.py:3,40-98`:

- **Dataset**: **SoccerTrack v2** (`atomscott/soccertrack-v2`, pinned at `v1.2`), published by Scott et al. (*arXiv:2508.01802*), licensed under **CC BY 4.0** (`README.md:124`).
- **Access & Size**: **Gated on Hugging Face**—requires accepting terms and logging in via `hf auth login` (`README.md:70`, `src/download.py:3,83-86`; full authenticated terms were not inspected). `SoccerMap`'s 10-match workflow + demo video estimates **~65 GB** of disk space (`README.md:70`), with ~2.7 GB per GSR JSON (`src/ingest.py:3`) and ~3.3 GB per half of panoramic video (`config.yaml:16`).
- **Format**:
  - `gsr`: per-half JSON with `bbox_pitch` (`x_bottom_middle`, `y_bottom_middle` in meters, quantized to `1.05 × 0.68 m`; `config.yaml:55-56`), `player_id`, `team` (`left`/`right`), `role` (`player`/`goalkeeper`).
  - `ball`: per-half `.npz` (`frame`, `x`, `y`, `status`), an auxiliary track reconstructed/interpolated between labeled events (`README.md:105`).
  - `bas`: per-match JSON of 12-class ball action events (`PASS`, `DRIVE`, `SHOT`, `GOAL`, `OUT`, etc.).
- **Feasibility & Limits for TaticAnalytics**:
  - **Positions**: Usable in principle under CC BY 4.0 attribution for position-based kinematics/shape/space-control checks, but the `1.05 × 0.68 m` grid quantization, ~65 GB footprint, gated HF access, and known sway artifacts in match `132831` (`README.md:106-107`) make **Metrica/SkillCorner (`TA-162`)** a lighter first target.
  - **No ground-truth possession or pass outcomes**: Tracking positions alone do not provide ground-truth possession or passes. Even with SoccerTrack v2's BAS events, pass accuracy, pass receivers, shots on target, and presses are **not** labeled and had to be estimated heuristically (`README.md:113`), and two matches (`132831`, `132877`) have no possession/dead-ball codes (`README.md:108`).

---

## 8. What Does NOT Fit TaticAnalytics and Why

- **No-CV assumption (labeled positions & events)**: `SoccerMap` consumes pre-labeled GSR positions and BAS events (`README.md:25`). TaticAnalytics extracts tracking from raw broadcast/tactical video via `cv_pipeline/`, with identity fragmentation and ball-detection gaps.
- **No declared license**: Code from `SoccerMap` cannot be copied; adopted ideas must be reimplemented from scratch.
- **Python 3.14 + FFmpeg + ~65 GB gated dataset**: `README.md:70` and `requirements.txt:1` require Python 3.14, FFmpeg, and ~65 GB of gated Hugging Face data, which is unsuitable for our dev/CI workflow.
- **Static panorama calibration & virtual camera cropping (`src/calibration.py`, `src/camera.py`)**: Assumes a fixed, stitched `4096 × 1080` full-pitch panorama with manual per-half landmark/feet YAML files (`calibration/128057_2nd.yaml:1-127`). TaticAnalytics handles moving/panning broadcast cameras (`cv_pipeline/docs/research/camera-motion-ta109.md`).
- **Browser-based plain-JS player (`web/player.js`)**: TaticAnalytics's desktop client is a packaged Windows **JavaFX** app (`frontend/`). Only the sync and UX patterns (frame-locked playback, clickable player cards, throttled text updates) are relevant to adapt.

---

## 9. Not Confirmed

The following items were **not executed or verified live** in this exploration:

- **Unit test suite (`python -m pytest`)**: Not executed; no virtual environment or packages from `requirements.txt` were installed.
- **Pipeline stages 1–10 and `scripts/check_*.py`**: Not executed (Stage 1 downloads the gated dataset; downstream stages and check scripts require those generated inputs).
- **Shot-model numbers (`11,874` train / `4,143` test actions, AUC `0.885`, log loss `0.149`, 95% CI `-0.0050` to `+0.0028`, calibration `3.5%` vs. `5.6%`)**: Cited from `README.md:29-41`; `outputs/model/metrics.json` and trained boosters are not in the repository and were not reproduced.
- **Live web player (`web/index.html`) and `docs/demo.mp4`**: Not opened in a browser or media player; frame-sync accuracy, performance, and browser compatibility were not verified.
- **Unread repository files**: `web/index.html`, `web/style.css`, `web/fonts/BarlowCondensed-OFL.txt`, `scripts/check_smooth.py`, and other `scripts/check_*.py` beyond `check_threat.py` and `check_shot_model.py` were not read.
- **SoccerTrack v2 Hugging Face gated terms and real disk/Python minimums**: Not accessed or measured; CC BY 4.0, ~65 GB, and Python 3.14 are cited from `README.md:70,124` and `requirements.txt:1`.
