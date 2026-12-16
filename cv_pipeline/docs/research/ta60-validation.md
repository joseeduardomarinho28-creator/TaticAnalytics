<a name="ta-60--validação-de-ausências-e-oclusões"></a>

# TA-60 — Validation of absences and occlusions

Local execution in 09/12/2026 on `80f2cb4` base of TA-59. **Functional result:** the 900 frames were processed and JSON passed the contract validator. All positions of exported people have observation in the same frame; all frames without calibration were empty. The closures occurred in the 61st absent frame, with 60 frames limit.

This does not approve the video metric accuracy. Acceptance of calibration of this recording remains pending in [TA-59](ta59-ground-flow.md). This execution is also not a validation of accuracy of the ball detector.

<a name="insumos-e-reprodução"></a>

## Inputs and reproduction

The same 30-second recording and the same final calibration of TA-59, `trecho_mvp.mp4`, 1920×1080, 30 FPS were used. It differs from the canonical clip `teste_partida.mp4`, which was not available in this environment.

The local weight `football-player-detection.pt` has the `ball`, `goalkeeper`, `player` and `referee` classes. Its name differs from the current standard `football-player-detection-v9.pt`; equivalence is not assumed between the weights. The ball used the main model (`--no-ball-model`) to concentrate this test on the life cycle of people. The dedicated search of the tiled ball was not repeated in the complete test. The detector was executed with `imgsz=1280`, BoT-SORT and MPS device. The hashes are included in the [structured results](ta60-results.json).

With the environment and external inputs prepared, from `cv_pipeline`:

```sh
TA60_DATA="$HOME/.taticanalytics/ta60"
python src/main.py \
  --video "$HOME/.taticanalytics/ta109/trecho_mvp.mp4" \
  --calibration "$HOME/.taticanalytics/ta59/delivery-final/camera_calibration.json" \
  --model "$HOME/Movies/TaticAnalytics/models/football-player-detection.pt" \
  --no-ball-model --device mps --imgsz 1280 \
  --roi 0,0,1920,1050 \
  --ignore 1520,970,1920,1050 --ignore 943,650,980,695 \
  --output "$TA60_DATA/tracking.json" \
  --summary-json "$TA60_DATA/summary.json" \
  --work-dir "$TA60_DATA/work-people" --progress-every 50
```

Use a new work directory for a new run; `--resume` reuse batches of a compatible run. Video, weights and batches remain outside Git.

<a name="resultados"></a>

## Results

| Measure | Result |
| --- | ---: |
| Frames / FPS / duration | 900 / 30 / 30 s |
| Absence limit | 2 s / 60 frames |
| Calibrated/ uncalibrated frames | 892 / 8 |
| Observed identities: players / referees | 57 / 33 |
| Exported identities: players / referees | 33 / 23 |
| Tracks closed due to absence | 63 |
| Reappearances of closed raw IDs | 0 |
| Track breaks on resume | 0 |
| Observations by track: median / maximum | 16.0 / 900 |
| Tracks observed with less than 15 frames | 44 |
| Validator errors/warnings | 0 / 34 |
| Total time | 376.92 s |

The 34 warnings are divided into `{'quality.empty_frames': 1, 'quality.repeated_position': 33}`. Repeated positions are signs for revision, but do not prove artificial completion: the audit confirmed a current observation corresponding to each person exported.

The total number of identities exceeds the reference of 22 players and an referee. There is relevant fragmentation; the accumulated total does not represent simultaneous people. The final filter maintains the limit of players per frame, but this does not reconstruct broken trajectories. This result requires caution when interpreting distances and possession per physical player. Adjusting detector, association and camera compensation is a later job; TA-60 explains the loss without joining tracks by assumption. The closure should also not be interpreted automatically as physical output of the field: it may result from failure of detection or association.

<a name="revisão-e-verificações"></a>

## Review and verification

- The ID internal 48 appears in the 65 table, is left unobserved in the 66 – 101 tables and returns in the 102: 36 gap, below the limit, maintaining identity. The revision of the 65, 80 and 102 frames checked the projected positions and the absence of completion in the intermediate frame. The local assembly is in `~/.taticanalytics/ta60/short-gap-review.jpg`. This sample is not a continuous manual review of the video nor physical reidentification proof.
- The audit crossed each person of JSON with the observations of the batches in the same frame, using the ID maps of the export rules. He did not find invented position during absence.
- All the recorded closures occurred exactly after 61 frames without observation; trails open at the end were not counted as closures.
- The audit confirmed that all uncalibrated frames have `entities: []`.
- Automated tests cover the reuse of raw ID after closure, restarted confirmation, ID collisions, different FPS, old and new configuration, conflicts, calibration gaps, resumption and rejection of old checkpoints.

Synthetic tests also exercise the return of closed IDs when this case does not occur in the actual clip. The report distinguishes visual observations from exported entities and the discards of speed, short track and excess players.


<a name="verificação-automatizada"></a>

## Automated verification

`python -m unittest discover -s tests -q`: **368 tests, OK, 1 ignored**. `python -m ruff check src tests` and `git diff --check`: passed.


<a name="correção-do-ambiente-leve-do-ci"></a>

### Lightweight CI environment fix

The 2 s standard requires 60 frames to 30 FPS. The previous fallback without Ultralytics could only correctly preserve the standard configuration of 30 frames, causing failures in tests with simulated detectors. YAML resolution now has a shared private function. The tests replace only this search for minimum temporary YAMLs of BoT-SORT and ByteTrack; reading, threading, file protection and passing of the YAML prepared to the detector remain real. Test templates are not used in running with real models.

Production continues to explicitly fail if you cannot resolve and apply a different configuration from tracker patterns. There is no silent return of a YAML of 30 frames for a configuration that requires 60.

Local validation with the same workflow commands:

| Environment | Dependencies | Result |
| --- | --- | --- |
| Python 3.12.14 isolated | NumPy 2.4.6, OpenCV headless 4.14.0.94, Ruff 0.16.9; without Ultralytics/PyTorch | 368 tests, OK, 1 skipped |
| Python 3.14.6 full | Development environment with Ultralytics/PyTorch | 368 tests, OK, 1 skipped |

`ruff check src scripts tests`, `ruff format --check src scripts tests` and `git diff --check` have passed. New checks cover the limits of 50/60/120 frames, old frame configuration, custom threads, template preservation, shared lookup and errors without dependency or invalid path. The clip audit remains the same: this correction does not change either inference or identity policy and did not require new video execution.
