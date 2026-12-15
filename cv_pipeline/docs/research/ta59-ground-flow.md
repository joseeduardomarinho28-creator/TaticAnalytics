<a name="ta-59-propagação-pelo-gramado-e-aceite-da-gravação-de-30-s"></a>

# TA-59: Pitch propagation and acceptance of the 30-second recording

**Result: pending.** Coverage has passed, but the metric accuracy and sanity of the trajectory still do not allow to approve this clip. This delivery complements the already integrated validator; it does not replace the result of the canonical clip `teste_partida.mp4`.

<a name="método-e-proteção-contra-aprovação-indevida"></a>

## Method and safeguards against false acceptance

- `ground_flow` is opt-in. `orb_keyframe` remains the default. It does not change the Java contract or the export of entities in frames without calibration.
- Track corners on the pitch with Lucas–Kanade forward–backward (error ≤ 0,5 px), pitch, HUD, and player masks and composition in both directions from manual references. It retains only two decoded images.
- Separates approximately 25% from the tracks in each 4×4 cell before adjustment. Requires ≥ 30 fitting inliers, ≥ 10 held-out tracks, ≥ 50% from inliers and area ≥ 5% from the frame. Accepts homography, affine or similarity in this order only if independent median ≤ 1 px and ≥ 75% from held-out tracks have error ≤ 2 px.
- The final continuity is measured in meters on these held-out tracks, never in the same homography used to adjust the movement. It maintains the limit of 0,2 m, median disagreement of 2 m and maximum of 4 m between anchors; it does not cross a lost edge.
- The ORB requirement of 100 inliers for single source is not transferred to the population other than optical tracks. The single source requires the ≥ 30 inliers above, 150 frame limit and independent time confirmation.
- Preserve manual references and gaps. It does not smooth raw speeds and does not fill in rejected frames. The ORB leave-one-keyframe-out diagnosis is omitted and explicitly refused for `ground_flow`; it does not represent this algorithm.

<a name="procedência-e-separação-dos-dados"></a>

## Data provenance and separation

Video: 1920×1080, 900 frames, 30 fps, 30 s. 105×68 m field model; the width of 68 m remains a hypothesis for this recording. Radial estimation was inconclusive: `k1=0` is hypothesis, not evidence of null distortion. External feedback was not used.

The 11 previous references have been preserved. Five additional references (231, 496, 519, 564, 587) have been marked in the original image with 4 × zoom; the intersections of the area of the 587 frame have been refined to 6 ×. They have been chosen in the development set gaps, without using the accepted frames for adjustment.

The six old frames (46, 226, 406, 586, 766, 856) were used in development and do not support blind acceptance. The six new frames (31, 211, 391, 571, 751, 841), with eight points each, were marked and frozen before evaluating the final version. No parameter, reference, pixel or threshold was retouched after observing this result. If there is a new fit, reserve another blind set before repeating the acceptance check.

Videos, original images and clicks are outside Git. This report only reviews metrics and hashes. The external full JSON report includes individual measurements and the reason for each omission.

<a name="cobertura-e-comparação"></a>

## Coverage and comparison

| Method | References | Valid frames / 900 | Coverage |
|---|---:|---:|---:|
| orb_keyframe | 11 | 71 | 7.89% |
| ground_flow | 11 | 635 | 70.56% |
| ground_flow | 16 | 892 | 99.11% |
| orb_keyframe | 16 | 98 | 10.89% |

Compare methods with the same amount of references; the transition from 11 to 16 also includes annotation work. The largest final gap has 2 frames (0,0667 s), below 0,5 s. Eight frames remain uncalibrated: 85 – 86, 178 – 179, 308 – 309 and 881 – 882. The coverage goal ≥ 95% was achieved.

<a name="pontos-independentes-aceite-por-quadro"></a>

## Independent points: per-frame acceptance

| Frame | Average (m) | Median (m) | Maximum (m) | Median ≤ 1 m and maximum ≤ 2 m |
|---:|---:|---:|---:|---|
| 31 | 1.1667 | 1.1667 | 1.7845 | PENDING |
| 211 | 0.5233 | 0.2586 | 2.1947 | PENDING |
| 391 | 0.3478 | 0.3039 | 0.7577 | PASS |
| 571 | 0.2354 | 0.2379 | 0.4448 | PASS |
| 751 | 0.2953 | 0.2478 | 0.8224 | PASS |
| 841 | 0.9929 | 1.0513 | 1.3663 | PENDING |

Three frames pass and three fail. Global statistics do not replace the per-frame targets.

<a name="nove-distâncias-conhecidas"></a>

## Nine known distances

| Frame | Pair | Region | Official (m) | Measured (m) | Error | ≤5% |
|---:|---|---|---:|---:|---:|---|
| 46 | center_circle_top / center_circle_bottom | far | 18.3000 | 18.6477 | 1.900% | PASS |
| 46 | right_penalty_top_inner / right_arc_top | far | 12.8500 | 13.3742 | 4.080% | PASS |
| 46 | center_circle_bottom / halfway_bottom | near | 24.8500 | 25.7460 | 3.606% | PASS |
| 406 | right_penalty_top_inner / right_arc_top | far | 12.8500 | 12.6010 | 1.937% | PASS |
| 406 | right_arc_top / right_arc_bottom | far | 14.6200 | 14.7940 | 1.190% | PASS |
| 406 | right_arc_bottom / right_penalty_bottom_inner | near | 12.8500 | 13.1238 | 2.130% | PASS |
| 856 | right_penalty_top_inner / right_arc_top | far | 12.8500 | 12.6748 | 1.363% | PASS |
| 856 | right_arc_top / right_arc_bottom | far | 14.6200 | 14.7200 | 0.684% | PASS |
| 856 | right_arc_bottom / right_penalty_bottom_inner | near | 12.8500 | 13.5688 | 5.594% | PENDING |

The final pair next to the right area (lower penalty arc → lower corner of the penalty area) exceeds 5%. It was not discarded from the table.

<a name="trajetória-orientação-e-revisão-visual"></a>

## Trajectory, orientation, and visual review

The path of the yellow goalkeeper is continuous in 31 frames (46 – 76), all calibrated. The existing raw pixels were maintained: 30 steps, maximum **41,52 km/h** in step 75 → 76; maximum in window 0,5 s **2,97 km/h**. The window does not erase or approve the gross peak. The independent continuity of the grass in the 76 framework is **0,0561 m**.

The foot revision to 8 × shows blur and change of the selected contact. Raw pixels remain in the external annotations file. It was not possible to safely separate foot selection error and local geometric error. The peak is **inconclusive**, without stating that the goalkeeper ran the 41,52 km/h. A curta/lenta track does not need to reach 20 km/h to be valid.

Algebraic orientation passed in 892/892 calibrated frames. The inspection of overlaps in 31, 571 and 841 confirmed lados/eixos without mirroring and was linked to SHA of the JSON final. This does not approve metric alignment: the deviations measured in the 31 and 841 tables remain registered. `verification.mp4`, three overlaps and `speed-spike-zoom.png` were generated for review. Video generation does not equal to a continuous human review of all 900 frames.

<a name="reproduzir"></a>

## Reproduction

Dependencies and test command follow README. Examples from `cv_pipeline`; configure external directories without copying video or clicks to the repository.

```sh
TA59_DATA="$HOME/.taticanalytics/ta59"
TA59_INPUT="$HOME/.taticanalytics/ta109"
python src/camera_motion.py \
  --video "$TA59_INPUT/trecho_mvp.mp4" \
  --calibration "$TA59_DATA/delivery-reference16" \
  --validation "$TA59_INPUT/validation" \
  --config configs/camera.ground_flow.json \
  --roi 0,0,1920,1050 --ignore 1520,970,1920,1050 --ignore 943,650,980,695 \
  --output "$TA59_DATA/reproduced"
python src/validate_calibration.py evaluate \
  --calibration "$TA59_DATA/delivery-reference16" \
  --camera-calibration "$TA59_DATA/reproduced/camera_calibration.json" \
  --validation "$TA59_DATA/delivery-holdout/validation_points.json" \
  --video "$TA59_INPUT/trecho_mvp.mp4" \
  --annotations "$TA59_DATA/delivery-final/annotations-reviewed.json" \
  --json-output "$TA59_DATA/reproduced/report.json" \
  --markdown-output "$TA59_DATA/reproduced/report.md" \
  --require-session-pass
```

The second command saves the diagnosis and returns 2 while there is pending criterion. Visual revisions are linked to the camera hash; a new execution with different bytes requires further revision, never automatic hash replacement for approval. The full JSON lists criteria individually.

<a name="pendências-para-fechar-o-aceite-desta-gravação"></a>

## Remaining steps for acceptance of this recording

1. Fix the three frames out of the targets: **31** (median 1,1667 m > 1 m), **211** (maximum 2,1947 m > 2 m) and **841** (median 1,0513 m > 1 m). Investigate conditioning of references and lens hypothesis without using blind points as adjustment; repeat with new blind set.
2. Repeat the nine measurements; maintain the 5% limit in all pairs.
3. Solve the uncertainty of foot contact at peak 75 → 76 with additional visual evidence, keeping the raw step in the report.
4. Review the final video and approve the accuracy of this clip only when all goals pass.

**Integration decision:** the responsible authorized the merge of PR # 188 with these improvements recorded as pending. Code integration does not approve the metrics of this clip or alter the limits of the validator.

<a name="verificação-e-hashes"></a>

## Verification and hashes

356 local tests, a skip; Ruff lint and approved format. CI from GitHub is registered in PR. The canonical case remains in the standard path ORB; no new approval is claimed from it in this essay.

| Input/artefato | SHA-256 |
|---|---|
| video | `b103b2f0712495ca35138ea925a20e0b9e4dd74a84d693b38279e899782dbe03` |
| manual_reference_manifest | `f03990c0c1385dd53b061312b319bc99b12bbe81bf0e54f8e3c49419349b4eec` |
| blind_holdout | `efa2ffe409bf1900665243543afdf7afbc37ee4858f105a61fbfe5e8c8120146` |
| session_annotations | `3e9ff85e455ab18120d3c5a93b8d3406fccd4d534b95d7c74847aabdcb680aa4` |
| camera | `f8c0f037a94f9071edfa504e2032d1f0da93f59232911559ac3ae411c67e3045` |
| full_report | `bf4060534e4fd01d796fc6d4d27b916b08858fb8b3a04ee2f885ebcc64a7978f` |
