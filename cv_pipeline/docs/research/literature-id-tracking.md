# Identity loss in multi-object tracking: literature review (TA-143)

Status: research only. Nothing here was implemented, trained or downloaded
(no weights). Date of the review: 2026-12-15.

Scope: how published systems handle identity loss (one person receiving more
than one ID) in team-sport tracking and in other multi-object tracking (MOT)
domains, how identity quality is measured, and which techniques are worth
testing against the cases measured in TA-130.

Evidence rules used in this document:

- Every claim cites a numbered reference at the end. A reference was opened
  (abstract, and for the ones marked **R** the results tables or text too).
  Evidence level per reference is given in the reference list: **R** = abstract
  and results read, **A** = abstract (and introduction) read only,
  **M** = bibliographic metadata verified only.
- Licenses were read from the repository (GitHub API license field and, where
  the field said `NOASSERTION`, the `LICENSE` file itself) on 2026-12-15.
  A license of code says nothing about the license of pretrained weights or of
  the training data; those are listed as "not confirmed" unless stated.
- Numbers from different datasets and detectors are **not comparable** with each
  other or with our clip. They are reported only to show direction and size of
  effects in the cited setting.
- Cost estimates in section 6 are my own engineering estimates, not literature.
- Text downloaded from the web was treated as data only.

## 1. Executive summary

1. **Our failure modes are the ones the sports literature names.** GTA [1]
   splits the errors into *mix-up* (one tracklet containing several people)
   and *cut-off* (one person fragmented because of occlusion or leaving and
   re-entering the view). Our TA-130 diagnosis (19 of 54 new IDs from 2 to 30
   frame gaps, 9 from the pitch edge, 8 from ID swaps) maps onto them.
2. **The dominant published remedy is a post-processing stage over tracklets**:
   split tracklets that contain more than one identity, then merge tracklets
   that look like the same person under spatial and temporal constraints [1][2].
   On SportsMOT and SoccerNet-Tracking this gave large IDF1 and ID-switch gains
   for weak base trackers (for example SORT+GTA: IDF1 +12.68 and 3281 to 1374 ID
   switches on SoccerNet) and smaller gains for a strong base tracker
   (Deep-EIoU: IDF1 +6.26, 2803 to 2188) [1].
3. **That remedy depends on appearance (ReID) features and on a camera that
   moves little or on crops that are large enough to tell people apart.**
   Uniforms hide identity: DanceTrack and SportsMOT were built because appearance
   alone is not enough when people dress alike [3][4]. In TA-130 the
   position-in-meters and uniform-colour variants of the same idea re-linked
   gaps but also merged different people.
4. **The strongest identity cues in the football literature (jersey number,
   team, physical feasibility on calibrated pitch coordinates) are combined,
   not used alone.** The winning 2024 SoccerNet game-state-reconstruction
   (GSR) entry splits tracklets by jersey number and team, merges by jersey
   number with a physical-traversability check, then merges by ReID, then
   interpolates [5]. Jersey number recognition on broadcast video reached 87.4%
   accuracy at tracklet level on soccer in one study [6], but that used
   broadcast crops, not a tactical camera, and the pipeline is the slowest
   module of the GSR baseline [7].
5. **Metrics.** Our TA-130 counts (IDs in the JSON, re-linked gaps, preserved
   annotated pairs, false merges) are fragmentation counts. The literature
   reports identity switches (IDSW, from the CLEAR MOT family [8]), IDF1 [9] and HOTA/AssA [10]. IDSW misses
   some merge errors (it does not count one predicted ID swapping to a different
   ground-truth person, called ID transfer in [10]). We should add TrackEval-style
   metrics before claiming gains from any candidate (section 5).
6. **Recommended order of tests** (section 6): first make the evaluation
   comparable (HOTA, IDF1, IDSW plus false-merge count), then cheap
   no-training association changes (observation-centric or weak-cue trackers),
   then constrained tracklet linking with physical limits, and only after that
   anything that needs ReID training, jersey recognition or end-to-end models.
7. **License caution.** Several of the best-performing sports components are
   GPL or non-commercial (StrongSORT code, `sn-gamestate`, jersey-number
   pipeline, PRTreID, TeamTrack's toolkit) and one (Deep-EIoU) has no license
   file at all. MIT or Apache options exist for the generic trackers and for
   GTA-Link (section 3).

## 2. Findings by area

### 2.1 Sports

**Benchmarks and datasets**

| Dataset | Year | What it is | Camera | License (as found) |
| --- | --- | --- | --- | --- |
| SoccerNet-Tracking [11] | 2022 | 200 sequences of 30 s from 12 matches plus a 45 min half; boxes, tracklet IDs, teams and jersey numbers | Broadcast main camera | Not confirmed (repo `SoccerNet/sn-tracking` shows no license; data access terms not read) |
| SportsMOT [4] | 2023 | 240 sequences, over 150K frames, 1.6M boxes; basketball, volleyball, football | Broadcast | CC BY-NC 4.0 (repo `MCG-NJU/SportsMOT` README); code of MixSort: MIT |
| SoccerNet-GSR [7] | 2024 | 200 sequences of 30 s; pitch line points for calibration, 2.36M athlete positions on the pitch with role, team, jersey number | Broadcast | Dataset terms not confirmed; baseline code `SoccerNet/sn-gamestate`: GPL-3.0 |
| TeamTrack [12] | 2024 | Full-pitch video of soccer, basketball, handball | Fixed, full pitch | Dataset license not confirmed; toolkit repo `SportsLabKit`: GPL-3.0 |
| SoccerTrack v2 [13] | 2025 | 10 matches, 932 min of fixed-camera 4K panoramic video, per-frame metric pitch coordinates, jersey numbers and persistent identities | Fixed, full pitch | Data CC BY 4.0 and code MIT, as stated in the paper [13] |
| DanceTrack [3] | 2021 | Group dancing, similar appearance, diverse motion | Mixed | Annotations CC BY 4.0, code MIT (repo README) |

Observations from the results sections:

- On SoccerNet-Tracking the baselines (ByteTrack, FairMOT, DeepSORT) lose most
  in clustered situations: corners, goals and penalties were the hardest event
  classes, and the authors link the corner result to many ID switches as players
  cross repeatedly [11]. in the leaderboard (Table 3 of [11]) HOTA without
  ground-truth detections was 36.7 (DeepSORT), 43.9 (FairMOT), 47.2 (ByteTrack)
  and 57.9 (fine-tuned FairMOT), against 69.6 (DeepSORT) and 71.5 (ByteTrack)
  with ground-truth detections. In the per-event analysis (Table 4 of [11]) the
  ByteTrack HOTA on corners was 63.9 with ground-truth detections and 41.6
  without. Detector quality therefore dominates raw numbers. (The overall
  ByteTrack rows of Tables 3 and 4 differ, 71.5 and 47.2 against 74.1 and 53.5;
  the paper does not explain the difference in the text I read.)
- On TeamTrack **fixed full-pitch soccer** footage, BoT-SORT and ByteTrack gave
  HOTA 58.4 and 59.3 (side view) and 51.9 and 53.7 (top view), IDF1 73.8 and
  74.2 (side view) [12]. This is a fixed-camera setting. It is **not** the setting of our clip
  (moving camera, see section 4), so it shows only that generic trackers are
  far from solved on football even when the camera does not move.
- SoccerTrack v2 reports that GS-HOTA degrades as the sequence length grows [13].
  Identity loss is therefore expected to worsen on full matches compared with
  30 s clips.

**Association and motion for sports**

- **Deep-EIoU** (2023) drops the Kalman filter, uses iterative expanded-IoU
  matching plus deep features, and reports HOTA 77.2 on SportsMOT and 85.4 on
  SoccerNet-Tracking test sets, 14.6 FPS on one RTX 4080 [2].
- **C-BIoU** (2022) enlarges the matching space with buffers and uses cascaded
  matching for irregular motion and similar appearance; it improved HOTA by 2.6
  to 7.2 over OC-SORT and others with oracle detections on DanceTrack,
  SoccerNet and GMOT-40 and was part of a 2nd place SoccerNet MOT challenge
  entry [15]. The authors note that for a non-stationary camera, image
  registration can compensate camera motion but is time-consuming and not
  guaranteed accurate [15].
- **MixSort** (SportsMOT paper) adds a MixFormer-like appearance association
  model to ByteTrack or OC-SORT: +1.6 HOTA for ByteTrack and +0.4 HOTA for
  OC-SORT on the SportsMOT test set [4].

**Tracklet splitting and merging (direct answer to ID fragmentation)**

- **GTA, Global Tracklet Association** (2024) [1]: a plug-and-play stage with a
  *Splitter* (ReID features of the tracklet clustered with DBSCAN so that
  mixed identities are cut) and a *Connector* (hierarchical clustering over a
  cosine distance of ReID features, forced to distance 1 when two tracklets
  overlap in time, and gated by a spatial limit between the exit point of one
  tracklet and the entry point of the next, assuming a fixed camera). Results
  (test sets, Tables 1 and 2 of [1]):

  | Dataset | Base tracker | HOTA | IDF1 | IDs |
  | --- | --- | --- | --- | --- |
  | SportsMOT | SORT | 56.28 to 66.52 | 58.83 to 77.37 | 5180 to 3547 |
  | SportsMOT | ByteTrack | 63.46 to 69.74 | 70.76 to 83.16 | 3147 to 2107 |
  | SportsMOT | Deep-EIoU | 77.21 to 81.04 | 79.81 to 86.51 | 2909 to 2737 |
  | SoccerNet (2023 test) | SORT | 65.89 to 72.73 | 68.56 to 81.24 | 3281 to 1374 |
  | SoccerNet (2023 test) | ByteTrack | 67.30 to 71.97 | 73.22 to 82.67 | 4558 to 3149 |
  | SoccerNet (2023 test) | Deep-EIoU | 79.41 to 83.11 | 78.40 to 84.66 | 2803 to 2188 |

  (SORT/SportsMOT IDs before: 3547 + 1633 = 5180, derived from the table's
  reported delta.) The Connector alone gave most of the gain for SORT; the
  Splitter added the rest [1]. A follow-up (GTATrack, 2026) combined Deep-EIoU
  with GTA on static fisheye soccer footage and won the SoccerTrack Challenge
  2025 with HOTA 0.60 [16].
- **Post-processing of the 2024 SoccerNet GSR winner** [5]: split tracklets by
  recognized jersey number and team; merge tracklets that share a jersey number
  (the end of one tracklet and the start of the next must be physically
  traversable by a player in the time gap, and team IDs must match); then merge
  remaining tracklets by ReID similarity; then interpolate. The authors state
  this stage "significantly reduces fragmentation caused by temporary
  occlusions or misdetections" and credit post-processing for the better
  association score [5]. They won the 2024 challenge with GS-HOTA 63.81 against
  43.15 for the second team and 22.26 for the organizers' baseline [5][7].
- **AFLink** (inside StrongSORT, 2022): an appearance-free link model that uses
  only spatio-temporal information to decide whether two tracklets belong to the
  same identity, proposed as a cheap alternative to appearance-based global
  association [17]. Evaluated on MOT17, MOT20, DanceTrack and KITTI (pedestrian
  and driving data, not sports) [17].

**Appearance, team and role features**

- **PRTreID** (2023): one network trained jointly for ReID, team affiliation and
  role classification, integrated into a tracker with a part-based
  post-processing module for long-term tracking, reported to outperform other
  methods on SoccerNet-Tracking [18] (abstract read; the tracking table was not
  analyzed in detail).
- **Jersey number recognition** [6]: 91.4% image-level accuracy on a new hockey
  dataset and 87.4% tracklet-level accuracy on soccer, with aggregation of
  per-frame predictions into a tracklet label. The authors state that numbers
  are clearly visible only in a minority of frames [6]. In the GSR baseline,
  jersey recognition was the weakest module and pitch localization came next
  [7].
- **Calibration and position**: SoccerNet-GSR formalizes tracking on pitch
  coordinates and its baseline uses TVCalib for camera calibration [7][19].
  The ablation shows that enabling calibration/localization causes a severe
  performance drop in the baseline, i.e. calibration errors propagate into
  everything built on pitch coordinates [7].

### 2.2 Other areas

| Area | Source | What it shows relevant to identity loss | Evidence |
| --- | --- | --- | --- |
| Pedestrians | ByteTrack [20] | Associating low-score detections (typically occluded people) instead of discarding them reduces fragmented trajectories; gave +1 to +10 IDF1 over 9 trackers; 80.3 MOTA, 77.3 IDF1, 63.1 HOTA on MOT17 test | A |
| Pedestrians | BoT-SORT [21] | Camera-motion compensation plus a better Kalman state; with ReID reaches 80.5 MOTA, 80.2 IDF1, 65.0 HOTA on MOT17 | A |
| Pedestrians | OC-SORT [22] | Corrects Kalman error accumulation during occlusion using observations ("virtual trajectory"); robust to occlusion and non-linear motion | A, R (ablation) |
| Pedestrians, crowds | Hybrid-SORT [23] | Weak cues (velocity direction, confidence, height) compensate when position and appearance are ambiguous during clustering; training-free plug-in; reported 65.7 HOTA on DanceTrack with a ReID model | A, R (partial) |
| Pedestrians | StrongSORT + AFLink + GSI [17] | Appearance-free global tracklet linking and Gaussian-smoothed interpolation for missing association and missing detection | A |
| Pedestrians | Deep OC-SORT [14] | Adds adaptive appearance matching and camera-motion compensation to OC-SORT; 63.9 HOTA on MOT20 and 64.9 on MOT17 test and 61.3 on DanceTrack as stated in the abstract | A |
| Pedestrians, crowds | BoostTrack++ [36] | Boosts confidence of low-confidence detections using tracklet similarity (shape, Mahalanobis distance, soft BIoU); usable in any MOT algorithm; new best HOTA and IDF1 on MOT20 per the abstract | A |
| Pedestrians, learned association | MOTIP [24] | Association as in-context ID prediction, end-to-end trainable, uses only object-level features | A |
| Traffic, autonomous driving (3D) | AB3DMOT [25] | 3D Kalman filter + Hungarian matching on LiDAR detections; 207.4 FPS on KITTI; proposes 3D MOT evaluation tool and new metrics | A |
| Traffic, autonomous driving (3D) | SimpleTrack [26] | Decomposes trackers into detection pre-processing, association, motion model and life-cycle management and attributes failures to each; baseline for Waymo and nuScenes | A |
| Multi-camera | MTMC measures paper [9] | Defines IDF1 for multi-target multi-camera tracking; 8 cameras, over 2700 identities | A, R (formulas) |
| Multi-camera | CityFlow [27] | City-scale vehicle MTMC; provides camera geometry and calibration to support spatio-temporal association; ReID subset | A |
| Multi-camera | WILDTRACK [28] | Seven calibrated static cameras, walking people; occlusion handled by joint multi-view detection | A |
| Drones | VisDrone [29] | Drone-captured benchmark with a multi-object-tracking track; large camera motion | A |
| Animals | AnimalTrack [30] | 58 sequences, 10 animal classes, 14 trackers evaluated; most trackers degrade because animals differ from pedestrians | A |
| Animals | idtracker.ai [31] | Identifies each animal with a network trained on the video itself, so identities recover after touching, crossing or occlusion; reported identification accuracy often above 99.9% for up to 100 unmarked individuals (zebrafish, flies) | A, R (accuracy lines) |
| Cells | Cell Tracking Challenge [32] | Reference benchmark and leaderboards for segmentation and tracking; includes studies on generalizability and reusability of top methods | A |
| Cells | TrackMate 7 [33] | Tracking software (Fiji plugin) integrating state-of-the-art segmentation into tracking pipelines | A |
| Cells | Ultrack [34] | Tracks from many candidate segmentations and uses temporal consistency to choose the best, so ambiguous segmentation does not break identities | A |

Transferable ideas, with the caveat that each source domain differs from ours:

- *Do not discard low-confidence boxes of occluded people* [20] (already close to
  what the pipeline does through ByteTrack/BoT-SORT).
- *Fix occlusion drift of the motion model using observations* [22]; *add
  height/confidence/direction as weak cues in crowds* [23].
- *Camera-motion compensation* [21]; the pipeline already uses
  `gmc_method: sparseOptFlow` (README).
- *Keep several hypotheses and pick by temporal consistency* [34] is the same
  logic as the `agnostic_nms` fix: one person had boxes of several classes and
  each spawned an ID.
- *Use geometry and calibration for association across views* [27][28] and for
  physical feasibility [5].
- *Identify by learned per-clip appearance after crossings* [31] works for
  unmarked animals with high-resolution crops; players in identical kits are a
  harder case [3][4].
- *Analyse failures by tracker component, including track birth and death*
  [26], which matches how TA-130 classified new IDs.

### 2.3 Identity metrics

| Metric | Definition (as given in the cited source) | Sensitivity to identity loss |
| --- | --- | --- |
| ID switch (IDSW), inside MOTA | A true positive whose predicted ID differs from the predicted ID of the previous true positive of the same ground-truth ID; includes a track lost and re-started with a new ID. It does not count a predicted ID that moves to a different ground-truth person (ID transfer) [10] | Counts events, not time. One fragmentation costs one IDSW whether the new ID lives 10 frames or 10 minutes. Blind to some false merges |
| IDF1 | Ratio of correctly identified detections over the average of ground-truth and computed detections, from a global identity matching [9] | Penalizes every frame under a wrong or fragmented ID; fragmentation in a long track costs more than in a short one |
| HOTA, with DetA and AssA | Geometric mean of detection accuracy and association accuracy averaged over localization thresholds; AssA is the average alignment between matched trajectories over all detections [10] | Balances detection and association. MOTA and IDF1 are shown to over-emphasize detection and association respectively [10] |
| GS-HOTA | HOTA with a similarity that combines pitch-coordinate distance (5 m tolerance) and an all-attributes-match term for role, team and jersey number [7] | Rewards correct identity attributes on a pitch minimap; very sensitive to calibration errors [7] |

How this compares with TA-130 (README section "Fragmentação de identidades
(TA-130)"):

| TA-130 measure | Closest standard metric | Gap |
| --- | --- | --- |
| IDs of people in the JSON (76 to 70) and in the tracker (142 to 92) | None directly. Fragmentation count; relates to IDF1/AssA only through ground truth | Needs ground-truth identities to know which IDs are legitimate. A lower count can also come from false merges |
| New IDs classified by cause (gap of 2 to 30 frames, pitch edge, swap) | IDSW by cause | Our classification is richer than IDSW but not standard |
| Lost-track gaps re-linked (for example 18 of 27 for `match09`) | Part of IDSW/IDF1 recovery | Counts recoveries, ignores whether they were correct beyond a separate swap count |
| Annotated pairs preserved (for example 46 of 54) | Association recall, close to a pairwise AssA | Pair-level only, one clip of 41.6 s, one annotator |
| "Junções falsas" and "trocas de pessoa" | ID transfer, which IDSW does not count [10]; penalized inside AssA and IDF1 | Must be reported separately if IDSW is used |

Conclusion for evaluation: report IDF1, AssA/HOTA and IDSW with TrackEval [35]
in addition to our counts, and always report false merges next to re-linked
gaps. This requires full ground-truth identities for the clip; the current
annotation covers pairs, not the full MOT-format ground truth (I did not find
such a file in the repository).

## 3. Technique table

Columns: what it addresses; what it requires (data, training, GPU); license of
code and of weights; and applicability to **our reference clip**. That clip
(`teste_partida.mp4`) was recorded with a **moving camera** (gradual pan and
zoom: the ORB/RANSAC homography moved the image center by 94 to 354 px and the
scale by 1.05 to 1.12 over 25 s, `cv_pipeline/docs/research/camera-motion-ta109.md` and
`cv_pipeline/README.md`), and positions in meters need per-frame calibration
propagated from 12 hand-calibrated keyframes (TA-109). The last column is my
reading of each paper's setting, not a claim made by the authors unless noted;
"image-space" means a rule written in pixels, which a panning camera distorts,
unless camera-motion compensation or pitch coordinates are used.

| # | Technique (ref) | Resolves | Needs | Training and GPU | License: code / weights | Applicable to our moving-camera clip? |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | OC-SORT [22] | Occlusion drift of the motion model | Detections only | None; CPU | MIT (`noahcao/OC_SORT`) / no weights of its own | Motion model in image space: needs camera-motion compensation (already used in the pipeline); evaluated on MOT17 and DanceTrack [22], not on a panning sports camera |
| 2 | Hybrid-SORT [23] | Crossing and clustering ambiguity (weak cues) | Detections; optional ReID | None for the heuristic version; GPU only if ReID is used | MIT (`ymzis69/HybridSORT`) / not confirmed | Same caveat as OC-SORT; evaluated on MOT17, MOT20, DanceTrack [23] |
| 3 | Deep-EIoU [2] | Irregular motion of athletes, no Kalman | Detections, ReID features | Detector and ReID model; 14.6 FPS on an RTX 4080 | **No license file** (`hsiangwei0903/Deep-EIoU`): no reuse rights granted by default / not confirmed | Evaluated on broadcast footage (SportsMOT, SoccerNet), which is the closer setting to ours [2] |
| 4 | C-BIoU [15] | Irregular motion and non-overlapping boxes between frames | Detections | None | Not confirmed (repo URL not found in the paper text) / n/a | Authors discuss non-stationary cameras [15]; already tried in TA-130 |
| 5 | GTA-Link [1] | Cut-off errors (re-entry, long gaps) and mix-up errors | Tracker output, ReID model | Inference of a ReID model (GPU helpful); thresholds to tune | MIT (`sjc042/gta-link`) / depends on the chosen ReID model, not confirmed | The paper states that its spatial gate relies on a camera whose position remains fixed, yet evaluates on broadcast datasets [1]; on our clip the gate would have to be applied in pitch coordinates (per-frame calibration) or after motion compensation. Variants were tried in TA-130 (see section 4) |
| 6 | Jersey-number split/merge with feasibility check [5][6] | Swaps and long gaps when a number is readable | Jersey number recognizer, calibration, team labels | Recognizer inference per tracklet (GPU); training or fine-tuning if domain differs | Pipeline of [6]: CC BY-NC 3.0; GSR winner's code: not located / weights not confirmed | Needs readable crops; unproven on a tactical camera (Not confirmed) |
| 7 | AFLink-style appearance-free linker [17] | Gaps without appearance | Tracklets only | Small model, trained on tracklet data | StrongSORT repo is **GPL-3.0**; idea can be re-implemented from the paper / n/a | Spatio-temporal only, so independent of uniforms; trained on pedestrian and driving data [17] |
| 8 | Physical feasibility gating on calibrated coordinates [5][19] | False merges; implausible links | Calibration, positions in meters | None; CPU | Own code; TVCalib repo not verified | Yes, if applied in meters: that is exactly what removes the camera motion, but it inherits calibration error between keyframes (TA-109). Already partially tried in TA-130 (association in meters) |
| 9 | PRTreID joint ReID, team, role [18] | Appearance features specialized for soccer | Identity-labelled soccer crops | Training required | `VlSomers/prtreid`: Hippocratic License 3.0 (not an OSI open-source license) / not confirmed | Not tested by the authors on our kind of footage |
| 10 | MOTIP learned association [24] | Association learned from data | Tracking data from the target domain | Training; GPU | Apache-2.0 (`MCG-NJU/MOTIP`) / not confirmed | Evaluated by its authors on the SportsMOT test set after training only on its train split (HOTA 72.6, AssA 63.2, IDF1 77.1, against 68.1 / 54.8 / 68.0 for OC-SORT in the same table) [24]; SportsMOT contains football [4], but the MOTIP paper reports no per-sport result and does not mention football or soccer, so football performance is Not confirmed |
| 11 | TrackLab / `sn-gamestate` pipeline [7] | Full GSR pipeline | Several pretrained modules | GPU (11 min per 30 s sequence on an A100 for the baseline) | TrackLab: MIT; `sn-gamestate`: **GPL-3.0** / not confirmed | Broadcast footage (moving camera) |
| 12 | ByteTrack [20] and BoT-SORT [21] (current) | Low-score association; camera-motion compensation | Detections | None | ByteTrack MIT; BoT-SORT MIT (original repos). Our pipeline runs them through Ultralytics, **AGPL-3.0** (see `docs/inputs.md`) | In use |
| 13 | Deep OC-SORT [14] | Occlusion drift plus camera motion and noisy appearance | Detections, ReID model | No training of its own; ReID inference (GPU helpful) | MIT (`GerardMaggiolino/Deep-OC-SORT`) / ReID weights not confirmed | Includes camera-motion compensation, so conceptually closer to our moving camera than plain OC-SORT; not evaluated on sports in the abstract |
| 14 | BoostTrack++ [36] | Missed low-confidence detections that start new IDs | Detections | None | MIT (`vukasin-stanojevic/BoostTrack`) / n/a | Evaluated on MOT17 and MOT20 only (abstract); camera motion not discussed |

Other licenses seen while checking repositories: BoxMOT (`mikel-brostrom/boxmot`)
is AGPL-3.0; Tracktor (`phil-bergmann/tracking_wo_bnw`) GPL-3.0; AB3DMOT
non-commercial research only; FairMOT MIT; MOTR MIT; SimpleTrack MIT;
`deep-person-reid` (OSNet code) MIT; TrackEval MIT; TrackMate GPL-3.0;
Ultrack BSD-3-Clause; GTR (`xingyizhou/GTR`) has no license file.

## 4. Map to our measured cases (TA-130)

Case sizes come from the README: 54 new IDs after the start reached the JSON;
19 from 2 to 30 frame gaps, 9 from the pitch edge, 8 from ID swaps with overlap
or no relevant gap; boxes of different classes on one person caused 48 of 121
internal new IDs and 3 of 54 in the JSON (fixed by `agnostic_nms`).

Note: the README row "GTA com divisão, junção ou ambas" does not say which
method "GTA" refers to. It may be the Global Tracklet Association [1] or a
local variant. I could not confirm this from the repository (no code or report
mentions it besides that row). Treat the GTA row below as unconfirmed.

| Case | Techniques that attack it (basis) | Techniques that do not | Already tried in TA-130 |
| --- | --- | --- | --- |
| **Crossing / swap with overlap (8 of 54)** | OC-SORT observation-centric update [22]; Hybrid-SORT weak cues [23]; GTA Splitter to cut mixed tracklets [1]; jersey/team split when readable [5]; feasibility checks [5] | Pure re-linking or merging stages cannot fix an ID that already switched unless they also split (the Connector merges, the Splitter splits [1]); appearance-only ReID when uniforms match [3][4] | Uniform correction fixed frames 493 and 1000 but left swaps at 145 and 693; C-BIoU with camera produced new person swaps |
| **Short occlusion, 2 to 30 frame gaps (19 of 54)** | ByteTrack low-score association [20] (in use); OC-SORT occlusion fix [22]; longer buffers; GTA Connector [1]; AFLink [17]; interpolation (GSI) [17]; physical feasibility [5] | Better global motion compensation alone does not recover a track that was deleted | `conf015` re-linked none of 27; `match09` re-linked 18 with swaps; meters association re-linked 19 of 27 during tracking with swaps |
| **Exit and entry at the pitch edge (9 of 54)** | GTA Connector with spatial gating of exit and entry points [1]; jersey number [5][6]; ReID for re-entry [1] | Short-memory motion models (OC-SORT, BIoU) cannot bridge long absences; generic trackers have no notion of "left the pitch" | Meters association after the base left at least three false merges |
| **Several boxes on one person (class conflict)** | Hypothesis selection by consistency [34], here `agnostic_nms` | Association-stage improvements | Adopted: IDs in JSON 76 to 70, tracker IDs 142 to 92 |

The recurring pattern in both the literature and TA-130: **merging is easy to
make aggressive and then produces false merges between teammates** [1][5]
(the published systems add team, jersey-number and feasibility constraints for
that reason). Any new candidate must be judged by false merges as much as by
re-linked gaps.

Camera premise: the reference clip has a moving camera (gradual pan and zoom;
README section on development inputs and `cv_pipeline/docs/research/camera-motion-ta109.md`) and
calibration by 12 hand-calibrated keyframes propagated frame by frame (TA-109),
so any rule defined in image space (spatial gates, exit and entry points,
fixed-camera assumptions) must be moved to pitch coordinates or preceded by
motion compensation. Fixed-camera results [12][13] apply to such rules only
after that change.

Evidence gap: published sports results above come from broadcast footage [1][2][4][11]
or from fixed full-pitch footage with many pixels per player [12][13]. Our
input is a moving broadcast-style camera with keyframe calibration; whether ReID or
jersey cues work at the resolution of our crops has not been shown by any of
the sources I read (see section 7).

## 5. Evaluation protocol to adopt before testing candidates

1. Build a full MOT-format ground truth for the clip (all people, persistent
   identities). Current annotation covers 54 pairs only.
2. Compute HOTA, AssA, IDF1 and IDSW with TrackEval [35] and keep our counts
   (IDs in JSON, re-linked gaps, preserved pairs, false merges).
3. Report false merges (ID transfers) separately because IDSW does not count
   them [10].
4. Use more than one clip; the TA-130 evaluation used one 41.6 s clip and one
   annotator. SoccerTrack v2 reports that identity quality degrades with
   sequence length [13].
5. Optionally validate on a public set after confirming dataset terms. A
   broadcast set with a moving camera (SportsMOT [4] or SoccerNet-Tracking
   [11]) matches our camera better than the fixed-camera sets [12][13].

## 6. Prioritized candidates for later testing

Estimates are mine (engineering time on this codebase, no literature basis).
"Closes" refers to the TA-130 cases in section 4. None of this is approved;
each accepted item should become its own issue.

| Priority | Candidate | Closes | Cost estimate | Risk and license | Evidence level |
| --- | --- | --- | --- | --- | --- |
| 1 | Evaluation harness: MOT-format ground truth, TrackEval, false-merge count, more clips | All (enables decisions) | 2 to 4 days, mostly annotation; CPU only | MIT tool [35]; annotation time is the cost | R [35] (code license only) |
| 2 | Observation-centric re-update (OC-SORT [22]; Deep OC-SORT [14] adds camera-motion compensation and ReID) as tracker option | Crossing, short occlusion | 1 to 2 days to integrate and compare on CPU | MIT; integrating outside Ultralytics' tracker interface needs care | R [22] |
| 3 | Weak cues from Hybrid-SORT [23] (height, confidence, direction) or detection boosting from BoostTrack++ [36] | Crossing | 1 to 2 days; training-free | MIT | R partial [23]; A [36] |
| 4 | Constrained tracklet linking with hard physical limits in meters (maximum speed, no temporal overlap, same team), after the base tracker | Short occlusion, edge re-entry | 2 to 3 days; CPU | Own code. TA-130 meters association produced false merges, so the constraints must be tighter than that variant. Needs team labels | R [5] |
| 5 | GTA-Link [1] re-run with its spatial gate expressed in pitch coordinates (or after motion compensation) and a ReID model, including the Splitter | Edge re-entry, mix-ups | 2 to 4 days; GPU for ReID features helps (Kaggle or Colab) | MIT code; ReID weights license to be checked. Past GTA variants in TA-130 raised IDs or merged people | R [1] |
| 6 | Appearance-free linker trained on our own tracklets (AFLink idea [17]) | Gaps without usable appearance | 4 to 7 days including data; small GPU job | Re-implement from paper, do not copy GPL code; training data scarce | A [17] |
| 7 | Deep-EIoU-style matching [2] | Irregular motion | 2 to 3 days | No license file: re-implement from paper only; C-BIoU already tested | R [2] |
| 8 | Jersey-number recognition [6] | Swaps, long gaps | 5 to 10 days plus a feasibility study of crop resolution | CC BY-NC pipeline (non-commercial); likely infeasible at tactical-camera resolution (Not confirmed) | A [6]; R [5] |
| 9 | Learned association (MOTIP [24]) or soccer ReID (PRTreID [18]) | Appearance, association | 10+ days, training, GPU | Needs labelled data we do not have; PRTreID license is not OSI. Defer | A [24][18] |

## 7. Not confirmed

These items were searched or encountered but could not be verified, or were
verified only in part. They must not be treated as facts.

- **License of datasets**: SoccerNet-Tracking and SoccerNet-GSR data terms were
  not read; TeamTrack dataset license was not found in the paper text (only the
  toolkit repository license, GPL-3.0, was read); SoccerNet access conditions
  (for example agreements) not verified.
- **License of pretrained weights**: not confirmed for any technique in
  section 3 (ReID models, Deep-EIoU, MOTIP, GTA ReID model, PRTreID,
  jersey-number recognizer). Only code licenses were read.
- **Deep-EIoU**: GitHub reports no license; I did not search for a license
  statement elsewhere.
- **C-BIoU**: the paper text I read has no repository URL, and I did not locate
  an official repository. License unknown.
- **Winning GSR pipeline code** [5]: I did not locate or inspect its repository
  or license.
- **CLEAR MOT metrics** [8]: only bibliographic metadata (DOI via Crossref) was
  verified; the original paper was not opened. All MOTA, IDSW and ID-transfer
  statements in this document are taken from the HOTA paper [10], which
  describes them, not from [8].
- **Results sections not read, abstracts only**: ByteTrack [20], BoT-SORT [21],
  StrongSORT [17] (partly), MOTIP [24], AB3DMOT [25], SimpleTrack [26],
  CityFlow [27], WILDTRACK [28], VisDrone [29], AnimalTrack [30], Cell Tracking
  Challenge [32], TrackMate 7 [33], Ultrack [34]. Their numbers are quoted from
  abstracts only, and I make no claim about their identity-loss performance
  beyond the abstract.
- **idtracker.ai**: only the 2018 arXiv version was read; I did not verify a
  journal DOI.
- **Whether `GTA` in the TA-130 README is the method of [1]** (section 4).
- **ReID or jersey cues on tactical-camera crops**: no source I read tests
  this. Feasibility at our resolution is unknown.
- **Which ReID model the GTA paper used** [1]: not extracted; therefore the
  license of its weights is unknown.
- **Long-term identity across a whole match**: SoccerTrack v2 reports
  degradation with length [13]; I did not read the numbers per length.
- **MOTIP on football** [24]: the paper evaluates on the SportsMOT test set
  (which contains football [4]) and reports no per-sport numbers and never
  mentions football or soccer, so football-only performance is unknown.
- **SoccerNet-Tracking tables** [11]: the overall ByteTrack numbers in Table 3
  (HOTA 71.5 with and 47.2 without ground-truth detections) differ from the
  last row of Table 4 (74.1 and 53.5). The cause was not found in the text I
  read. The Table 3 column order was inferred from the PDF text and the
  paper's own description of the ranking.
- **Deep OC-SORT [14] and BoostTrack++ [36]**: abstracts (and for [14] part
  of the ablation) only; no sports results were read.
- **Author names** in the reference list come from the arXiv metadata; accents
  were dropped in WILDTRACK [28].
- **Camera calibration quality between keyframes** for our clip: taken from
  `cv_pipeline/docs/research/camera-motion-ta109.md`; I did not re-run it.
- **Other relevant work not reviewed**: multi-camera tracking surveys, camera
  calibration alternatives beyond TVCalib, the SoccerNet 2022 and 2023 challenge
  reports (listed in search results, not opened), and "Player Re-Identification
  Using Body Part Appearences" (arXiv 2310.14469, listed, not opened).

## 8. References

Evidence level: R = abstract and results read; A = abstract (and introduction)
read; M = metadata verified only. All arXiv entries were opened on 2026-12-15
(PDF text); repositories were queried through the GitHub API the same day.

1. J. Sun, H.-W. Huang, C.-Y. Yang, Z. Jiang, J.-N. Hwang. *GTA: Global
   Tracklet Association for Multi-Object Tracking in Sports.* 2024.
   arXiv:2411.08216. Code: https://github.com/sjc042/gta-link (MIT). **R**
2. H.-W. Huang, C.-Y. Yang, J. Sun, P.-K. Kim, K.-J. Kim, K. Lee, C.-I. Huang,
   J.-N. Hwang. *Iterative Scale-Up ExpansionIoU and Deep Features Association
   for Multi-Object Tracking in Sports (Deep-EIoU).* 2023. arXiv:2306.13074.
   Code: https://github.com/hsiangwei0903/Deep-EIoU (no license file). **R**
3. P. Sun, J. Cao, Y. Jiang, Z. Yuan, S. Bai, K. Kitani, P. Luo. *DanceTrack: Multi-Object Tracking in Uniform Appearance and
   Diverse Motion.* 2021. arXiv:2111.14690. Repo: https://github.com/DanceTrack
   (code MIT, annotations CC BY 4.0). **A**
4. Y. Cui, C. Zeng, X. Zhao, Y. Yang, G. Wu, L. Wang. *SportsMOT: A Large
   Multi-Object Tracking Dataset in Multiple Sports Scenes.* 2023.
   arXiv:2304.05170. Dataset: https://github.com/MCG-NJU/SportsMOT
   (CC BY-NC 4.0); code https://github.com/MCG-NJU/MixSort (MIT). **R**
5. V. Golovkin, N. Nemtsev, V. Shandyba, O. Udin, N. Kasatkin, P. Kononov,
   A. Afanasiev, S. Ulasen, A. Boiarov. *From Broadcast to Minimap: Achieving
   State-of-the-Art SoccerNet Game State Reconstruction.* 2025.
   arXiv:2504.06357. **R**
6. M. Koshkina, J. H. Elder. *A General Framework for Jersey Number Recognition in
   Sports Video.* 2024. arXiv:2405.13896. Code:
   https://github.com/mkoshkina/jersey-number-pipeline (CC BY-NC 3.0). **A**
7. V. Somers, V. Joos, A. Cioppa, S. Giancola, et al. *SoccerNet Game State
   Reconstruction: End-to-End Athlete Tracking and Identification on a
   Minimap.* 2024. arXiv:2404.11335. Code: https://github.com/SoccerNet/sn-gamestate
   (GPL-3.0); TrackLab: https://github.com/TrackingLaboratory/tracklab (MIT). **R**
8. K. Bernardin, R. Stiefelhagen. *Evaluating Multiple Object Tracking
   Performance: The CLEAR MOT Metrics.* EURASIP Journal on Image and Video
   Processing, 2008. DOI 10.1155/2008/246309. **M**
9. E. Ristani, F. Solera, R. S. Zou, R. Cucchiara, C. Tomasi. *Performance Measures
   and a Data Set for Multi-Target, Multi-Camera Tracking.* 2016.
   arXiv:1609.01775. **A** (IDF1 formulas read; authors: see the arXiv page)
10. J. Luiten, A. Osep, P. Dendorfer, P. Torr, A. Geiger, L. Leal-Taixe,
    B. Leibe. *HOTA: A Higher Order Metric for Evaluating Multi-Object
    Tracking.* IJCV, 2020/2021. arXiv:2009.07736. **R** (metric definitions,
    Figure 1)
11. A. Cioppa, S. Giancola, A. Deliege, L. Kang, X. Zhou, Z. Cheng, B. Ghanem,
    M. Van Droogenbroeck. *SoccerNet-Tracking: Multiple Object Tracking Dataset
    and Benchmark in Soccer Videos.* 2022. arXiv:2204.06918. **R**
12. A. Scott, I. Uchida, N. Ding, R. Umemoto, R. Bunker, R. Kobayashi, T. Koyama, M. Onishi, Y. Kameda, K. Fujii. *TeamTrack: A Dataset for Multi-Sport Multi-Object Tracking in Full-pitch
    Videos.* 2024. arXiv:2404.13868. Toolkit: https://github.com/AtomScott/SportsLabKit
    (GPL-3.0). **R** (Table 5)
13. A. Scott, I. Uchida, K. Kuroda, Y. Kim, K. Fujii. *SoccerTrack v2: A
    Full-Pitch Panoramic Video Dataset for Game State Reconstruction and Ball
    Action Spotting.* 2025 (v2 2026). arXiv:2508.01802. Code
    https://github.com/AtomScott/SoccerTrack-v2 (MIT, per paper), data CC BY 4.0
    (per paper). **A**
14. G. Maggiolino, A. Ahmad, J. Cao, K. Kitani. *Deep OC-SORT: Multi-Pedestrian
    Tracking by Adaptive Re-Identification.* 2023. arXiv:2302.11813. Code:
    https://github.com/GerardMaggiolino/Deep-OC-SORT (MIT). **A** (plus ablation
    table, partly read)
15. F. Yang, S. Odashima, S. Masui, S. Jiang. *Hard to Track Objects with Irregular Motions and Similar Appearances? Make
    It Easier by Buffering the Matching Space (C-BIoU).* 2022. arXiv:2211.14317.
    **R** (Tables III, IV discussion)
16. R.-L. Jian, M.-C. Luo, C.-W. Huang, C.-M. Lee, Y.-F. Lin, C.-C. Hsu. *GTATrack: Winner Solution to SoccerTrack 2025 with Deep-EIoU and Global
    Tracklet Association.* 2026. arXiv:2602.00484. Code:
    https://github.com/ron941/GTATrack-STC2025 (no license file). **A**
17. Y. Du, Z. Zhao, Y. Song, Y. Zhao, F. Su, T. Gong, H. Meng. *StrongSORT: Make DeepSORT Great Again.* 2022.
    arXiv:2202.13514. Code: https://github.com/dyhBUPT/StrongSORT (GPL-3.0). **A**
18. A. M. Mansourian, V. Somers, C. De Vleeschouwer, S. Kasaei. *Multi-task
    Learning for Joint Re-identification, Team Affiliation, and Role
    Classification for Sports Visual Tracking.* MMSports '23, 2023.
    arXiv:2401.09942. Code: https://github.com/VlSomers/prtreid (Hippocratic
    License 3.0). **A**
19. J. Theiner, R. Ewerth. *TVCalib: Camera Calibration for Sports Field Registration in Soccer.*
    2022. arXiv:2207.11709. **A** (repository and license not verified)
20. Y. Zhang, P. Sun, Y. Jiang, D. Yu, F. Weng, Z. Yuan, P. Luo, W. Liu, X. Wang. *ByteTrack: Multi-Object Tracking by Associating Every
    Detection Box.* 2021. arXiv:2110.06864. Code:
    https://github.com/FoundationVision/ByteTrack (MIT). **A**
21. N. Aharon, R. Orfaig, B.-Z. Bobrovsky. *BoT-SORT: Robust Associations
    Multi-Pedestrian Tracking.* 2022. arXiv:2206.14651. Code:
    https://github.com/NirAharon/BoT-SORT (MIT). **A**
22. J. Cao, J. Pang, X. Weng, R. Khirodkar, K. Kitani. *Observation-Centric SORT: Rethinking SORT for Robust
    Multi-Object Tracking.* 2022. arXiv:2203.14360. Code:
    https://github.com/noahcao/OC_SORT (MIT). **R** (ablation tables)
23. M. Yang, G. Han, B. Yan, W. Zhang, J. Qi, H. Lu, D. Wang. *Hybrid-SORT: Weak Cues Matter for Online Multi-Object
    Tracking.* 2023. arXiv:2308.00783. Code: https://github.com/ymzis69/HybridSORT
    (MIT). **A** (plus result passages)
24. R. Gao, J. Qi, L. Wang. *Multiple Object Tracking as ID Prediction (MOTIP).* 2024.
    arXiv:2403.16848. Code: https://github.com/MCG-NJU/MOTIP (Apache-2.0). **A**
25. X. Weng, J. Wang, D. Held, K. Kitani. *AB3DMOT: A Baseline for 3D Multi-Object Tracking and New
    Evaluation Metrics.* 2020. arXiv:2008.08063. Code:
    https://github.com/xinshuoweng/AB3DMOT (academic non-profit
    non-commercial license). **A**
26. Z. Pang, Z. Li, N. Wang. *SimpleTrack: Understanding and Rethinking 3D Multi-object Tracking.* 2021.
    arXiv:2111.09621. Code: https://github.com/tusen-ai/SimpleTrack (MIT). **A**
27. Z. Tang, M. Naphade, M.-Y. Liu, X. Yang, S. Birchfield, S. Wang, R. Kumar, D. Anastasiu, J.-N. Hwang. *CityFlow: A City-Scale Benchmark for Multi-Target Multi-Camera Vehicle
    Tracking and Re-Identification.* 2019. arXiv:1903.09254. **A**
28. T. Chavdarova, P. Baque, S. Bouquet, A. Maksai, C. Jose, L. Lettry, P. Fua, L. Van Gool, F. Fleuret. *The WILDTRACK Multi-Camera Person Dataset.* 2017. arXiv:1707.09299. **A**
29. P. Zhu, L. Wen, D. Du, X. Bian, H. Ling, Q. Hu, H. Fan. *Detection and Tracking Meet Drones Challenge (VisDrone).* 2020.
    arXiv:2001.06303. **A**
30. L. Zhang, J. Gao, Z. Xiao, H. Fan. *AnimalTrack: A Benchmark for Multi-Animal Tracking in the Wild.* 2022.
    arXiv:2205.00158. **A**
31. F. Romero-Ferrero, M. G. Bergomi, R. Hinz, F. J. H. Heras, G. G. de
    Polavieja. *idtracker.ai: Tracking all individuals in large collectives of
    unmarked animals.* 2018. arXiv:1803.04351. **A**
32. M. Maska et al. *The Cell Tracking Challenge: 10 years of objective
    benchmarking.* Nature Methods, 2023. DOI 10.1038/s41592-023-01879-y
    (PubMed 37202537). **A** (abstract only)
33. D. Ershov et al. *TrackMate 7: integrating state-of-the-art segmentation
    algorithms into tracking pipelines.* Nature Methods, 2022. DOI
    10.1038/s41592-022-01507-1. Code: https://github.com/trackmate-sc/TrackMate
    (GPL-3.0). **A**
34. J. Bragantini et al. *Ultrack: pushing the limits of cell tracking across
    biological scales.* Nature Methods, 2025. DOI 10.1038/s41592-025-02778-0
    (preprint DOI 10.1101/2024.09.02.610652). Code:
    https://github.com/royerlab/ultrack (BSD-3-Clause). **A**
35. TrackEval (HOTA reference implementation; repository owner J. Luiten), https://github.com/JonathonLuiten/TrackEval
    (MIT), referenced as the evaluation code in [10] and used in [15]. Repo
    license read; code not inspected.
36. V. Stanojevic, B. Todorovic. *BoostTrack++: using tracklet information to
    detect more objects in multiple object tracking.* 2024. arXiv:2408.13003.
    Code: https://github.com/vukasin-stanojevic/BoostTrack (MIT). **A**
