<a name="ta-109-sessão-de-calibração-e-aceite"></a>

# TA-109: Calibration session and acceptance

<a name="material-oficial-desta-sessão"></a>

## Official session materials

The main reference of TA-109 is the project's canonical clip, `teste_partida.mp4` (defined in TA-118 in [`cv_pipeline/docs/inputs.md`](../inputs.md)): 1920×1080, 30 fps (H.264), 41.6 s, 1,248 frames, mobile camera, with watermark of the screen recorder and SHA-256 `60d716347f9c3c6334b74b3400df51de056f19bdf4bdc46f7fc0b339e147b3ab`. The video and the extracted frames remain **outside the Git** (the calibration folder is treated as read-only by `camera_motion.py`).

The 12 keyframes calibrated by hand are in `~/.taticanalytics/calibration/teste_partida` (`1, 114, 228, 341, 454, 568, 681, 795, 908, 1021, 1135, 1248` Index).

The edge of the recorder and the watermark are excluded from the correspondences by a ROI and ignored rectangles. These values are specifically valid for `teste_partida.mp4`: `--roi 100,58,1820,1022`, `--ignore 1510,955,1800,1035` and `--ignore 1795,860,1824,940`. The module separately masks the LED panels of the stadium in keyframes. Check the masks again if you change the video or clipping.

<a name="preparar-o-ambiente-e-os-quadros"></a>

## Prepare the environment and frames

To run the full pipeline, use the environment described in [`cv_pipeline/README.md`](../../README.md). To work only with calibration, without installing the detection models, just a Python 3.12 environment with NumPy and OpenCV pins of `cv_pipeline/requirements.txt`. Example in PowerShell, from `cv_pipeline`:

```powershell
py -3.12 -m venv "$env:USERPROFILE\.taticanalytics-venv-calib"
$python = "$env:USERPROFILE\.taticanalytics-venv-calib\Scripts\python.exe"
& $python -m pip install numpy==2.4.6 opencv-python==4.14.0.94
$clip = "$env:USERPROFILE\Downloads\teste_partida.mp4"
$calib = "$env:USERPROFILE\.taticanalytics\calibration\teste_partida"
$valid = "$env:USERPROFILE\.taticanalytics\calibration\teste_partida_validacao"
$out = "$env:USERPROFILE\.taticanalytics\camera_motion\teste_partida"
```

In macOS/Linux, define the equivalent paths with `$HOME` and exchange `& $python` with `"$python"` and the bars with `/`. Do not transfer virtual environments between operating systems.

The 12 reference keyframes have already been extracted and calibrated in `$calib`. Do not repeat the extraction or use `--force` to resume a session: Accepted markings are saved in `manifest.json`, and `status <pasta>` shows what is still missing. To prepare a separate independent validation folder on `teste_partida.mp4` (choosing indices that **not** coincide with 12 keyframes):

```powershell
& $python src/keyframes.py extract --video "$clip" --output "$valid" --frames 57,284,511,738,965,1191
& $python src/keyframes.py calibrate "$valid" --include-skipped --include-rejected
```

<a name="como-marcar"></a>

## How to mark points

1. Refer to the numbered map shown by the tool and choose 6 – 8 points that are really visible. Prefer corners and intersections spread across the image.
2. When the left penalty area is visible, combine its corners with the halfway-line and center-circle intersections. When the frame changes, choose the visible references from the right penalty area. Do not click hidden points.
3. Do not confuse the beginning of the arc, the corner of the penalty area and the penalty mark. The center of the player's box is not a field reference point.
4. Use tool zoom to click on the center of the lines. Check the names and order of the points; undo clicks when needed.
5. Accept only after checking the overlap lines and orientation of the `(0,0)` origin. If there are no clear references, skip the frame for review.
6. In the independent validation frames, click again by watching the image. Do not copy coordinates or use the estimated projection as a guide. Cover both sides of the field when visible, including zoomed edges and snippets.

<a name="processar-e-revisar"></a>

## Process and review

Official command in `teste_partida.mp4` (add `--validation "$valid"` when independent clicks are ready):

```powershell
& $python src/camera_motion.py --video "$clip" `
  --calibration "$calib" `
  --output "$out" `
  --roi 100,58,1820,1022 --ignore 1510,955,1800,1035 --ignore 1795,860,1824,940
```

The `verification.mp4` and `camera_calibration.json` files in the output folder show linhas/origem, references, reasons for rejection, metrics and ranges without calibration. Inspect especially the reference exchanges and the camera stopped.

If lens estimation is inconclusive, the reported `k1=0` is a working hypothesis. It does not establish the absence of distortion. `lens_estimation` records the reason and the comparison of errors when there was enough data for the search. `spatial_cross_validation` adjusts each homography with three spatial matching partitions and measures the error on the fourth, keeping these sets separate, from at least one qualified pair (four complete spatial partitions, allowing also to estimate with two keyframes). To accept a lens, it requires gain of at least 5% and 0.05 pixel2 over zero and improvement in at least 75% the partitions — or 4/4 partitions (100%) when there is only one qualified pair, in which case all partitions come from the same pair of images and the module issues warning in the `stderr` for being less robust (in `teste_partida.mp4`, isolated pairs with movement vary between `-0.04` and `-0.05` versus `-0.03` with 12 keyframes, while low-movement pairs become inconclusive in `k1=0`; prefer at least 3 keyframes with camera motion or `lens_k1`). The gains and counts are in the diagnosis. These matches are image characteristics; they do not replace the points of the field marked independently in meters. Continue with the independent clicks; do not declare acceptance only because the processing has ended. Explicit values in `camera_motion.lens_k1` they remain available for a lens known as another measurement.

The output cannot point to the input video, to files from calibration or validation folders or to the `--config` file, even by symbolic link, hard link or other equivalent path. A collision is refused before loading the keyframes or opening the gravador/relat ororio. When `--validation` is informed, the manifest, video hash, the disjunction with respect to the keyframes and the integrity of the validation files are checked before processing the video. Choose a separate result folder as in the above examples.

Time-checking compares continuity between consecutive frames without loosening `max_continuity_metres` (0.20 m by default) and **never** cancels a hand-calibrated keyframe. The check rescues neighboring frames only around isolated peaks when consistent clean intervals on either side or manually calibrated keyframes agree within the continuity bound. For ambiguous transitions, actual steps, or repeated jumps, it discards both unconfirmed endpoints and short unconfirmed intervals.

If there are gaps, first review the clicks of the next references. To redo a reference, use `calibrate ... --frames <indice>`; the tool backups before the change. To reinforce a snippet, choose a new frame that **does not** belongs to the validation and add it without deleting the references:

```powershell
& $python src/keyframes.py extract --video "$clip" --output "$calib" --frames <novo-indice> --append
& $python src/keyframes.py calibrate "$calib"
```

Reprocess after new clicks. If validation measurements are used to adjust the solution, add other independent frames to the final review. Do not promote a validation frame for reference.

<a name="situação-e-critérios-de-conclusão"></a>

## Status and acceptance criteria

In the official clip `teste_partida.mp4`, with 12 keyframes calibrated and the `--roi` / `--ignore` masks documented above:

- Automatically estimated lens: `k1 = -0.03` (`status=estimated`, 15 pairs, 52/60 enhanced partitions, 0.834 pixel2 / 21.8% gain).
- Coverage: **1,240 / 1,248** calibrated frames and **8** discarded by temporal verification (`[26, 27, 124, 125, 139, 140, 1079, 1106]`; no keyframe discarded). No transition above 0.20 m survives after rejection.
- Leave-one-out drift: clicked points median **0.185 m**, average **0.197 m**,max **0.544 m** (91 points); median visible points **0.104 m**, average **0.138 m**,max **0.817 m** (228 points). The full numbers (including alternates) are in [`cv_pipeline/README.md`](../../README.md#calibration-with-a-moving-camera-ta-109).
- Independent validation clicks (`--validation`) on `teste_partida.mp4` are still pending; the drift above does not replace the independent validation.

Synthetic regressions maintained in automated testing:

- The synthetic regression of low motion uses eight calibration clicks and 16 independent points on the opposite side of the field, with automatic estimation enabled. Against the `2bf28d6` commit, it reproduced `k1=-0.12`, median 4.241 m and maximum 8.797 m. With the detection of inconclusive adjustment, the same test uses `k1=0` and measures 0.005 m and 0.011 m, respectively. These results prove regression, not accuracy in the actual recording.
- The `0/8/16` additional regression uses lossless synthetic video (FFV1), eight calibration clicks and 16 independent points. MJPG compression changes ORB characteristics and can hide this defect. At commit `703c3bc`, the test accepts `k1=-0.09` and measures median 3.183 m and maximum 6.887 m. With separate spatial evaluation, the candidate improves only 4.65% and only 4 of 12 partitions: the adjustment is inconclusive and uses zero as hypothesis. The median passes to 0.064 m and maximum to 0.208 m. The validation coordinates of this regression are different from those used in the PR review; these values are not a new measurement of real video.

Criteria for declaring acceptance:

- Target in independent clicks (`--validation`): median ≤ 1 m and maximum ≤ 2 m. Also record average, number of points, non-valuable frames and space coverage.
- Review gaps and jumps in `verification.mp4` before completing. Do not increase `max_continuity_metres` only to raise coverage; document any fit.
- Synthetic and drift tests leave-one-out do not replace validation with independent clicks on the official clip. Integration with export is in TA-63.

Do not version videos, frames or clicks. The manifest, hashes, the preparation command and the configuration identify the material used.

<a name="procedimento-opcional-gravação-alternativa-argentinaargélia-de-bruno"></a>

## Optional procedure: alternative recording (Argentina–Algeria, provided by Bruno)

The script below records the optional procedure used in the additional screen recording provided by Bruno (`Gravação de Tela 2026-11-24 às 23.06.05.mov`, Argentina–Algeria match). He **not** replaces the official clip `teste_partida.mp4`; ROI, ignored rectangles and frame indexes of this section are only valid for the normalized copy of this file.

The original file has 2880×1800, 1,133 frames, 32.836667 s duration and variable rate (approximately 34.49 fps). It remains intact. The preparation selects 30 seconds from 2.8 s of the recording, removes the upper and lower bars with `crop=2880:1620:0:90`, preserves the 16:9 ratio and generates 1920×1080, 30 fps, 900 frames. The start corresponds approximately to 2:58 on the source video time shown by the player, not the old 2:30 – 3:00:

```sh
ffmpeg -ss 2.8 -i "<gravacao.mov>" \
  -vf "crop=2880:1620:0:90,scale=1920:1080:flags=lanczos,fps=30" \
  -frames:v 900 -an -c:v libx264 -crf 18 -pix_fmt yuv420p \
  -movflags +faststart "<pasta-fora-do-git>/trecho_mvp.mp4"
```

The controls still visible at the beginning, the pointer and the progress bar are excluded from the matches with `--roi 0,0,1920,1050`, `--ignore 1520,970,1920,1050` and `--ignore 943,650,980,695` (valid only for this standard copy). The clipping does not remove the LED panels from the stadium; the module masks them in the references.

On the Mac of this optional session, the environment is in `~/.taticanalytics/ta109/venv` and the artifacts in `~/.taticanalytics/ta109`, with the shortcuts `01-calibrar.command`, `02-validar.command` and `03-processar.command` opening the steps in Terminal (click steps can be interrupted and resumed). In PowerShell, set `$pasta = "$env:USERPROFILE\.taticanalytics\ta109"` and download the standard copy to `$pasta\trecho_mvp.mp4` (in macOS/Linux, use `python="$HOME/.taticanalytics/ta109/venv/bin/python"` and `pasta="$HOME/.taticanalytics/ta109"`):

```powershell
& $python src/keyframes.py extract --video "$pasta/trecho_mvp.mp4" --output "$pasta/calibration" --frames 1,91,181,271,361,451,541,631,721,811,900
& $python src/keyframes.py extract --video "$pasta/trecho_mvp.mp4" --output "$pasta/validation" --frames 46,226,406,586,766,856
& $python src/keyframes.py calibrate "$pasta/calibration" --include-skipped --include-rejected
& $python src/keyframes.py calibrate "$pasta/validation" --include-skipped --include-rejected
& $python src/camera_motion.py --video "$pasta/trecho_mvp.mp4" --calibration "$pasta/calibration" --validation "$pasta/validation" --output "$pasta/result" --roi 0,0,1920,1050 --ignore 1520,970,1920,1050 --ignore 943,650,980,695
```

Observations recorded in this optional preparation (macOS):

- 900 decoded frames, 30 fps, 1920×1080, 30 s.
- No scene changes detected by FFmpeg with 0.35 threshold; this does not replace watching the entire clip and confirming the absence of cuts or replays.
- 11 references and 6 independent frames extracted; clicks, real accuracy and video overlap still pending in this alternative recording.
