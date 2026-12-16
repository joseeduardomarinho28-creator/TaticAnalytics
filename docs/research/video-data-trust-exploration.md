# Exploration Report: can we trust football data extracted from video?

Date: 2026-12-16. Goal: same as the pitch-replay (TA-150) and SoccerMap (TA-167) explorations — find ideas and risks that apply to TaticAnalytics.

## Sources and what was actually read

| Source | Read | Notes |
| --- | --- | --- |
| Rodrigo Martínez, ["Will computer vision work on your football match? Probably not (yet)"](https://thesportoverthinkers.substack.com/p/will-computer-vision-work-on-your), Substack, 2026-11-27 | Full article text; images and videos not inspected | Blog post, not peer reviewed. No code published. |
| ["Automatic event detection in association football using broadcast-derived tracking data"](https://doi.org/10.1007/s12283-026-00549-4), Sports Engineering, 2026 | **Not read.** Publisher redirected to login and the university repository refused automated access | Only search-result summaries. No claim below relies on it. |
| Vidal-Codina, Evans, El Fakir, Billingham, ["Automatic event detection in football using tracking data"](https://arxiv.org/abs/2202.00804), 2022 | About 57% of the HTML text plus a model-extracted summary of the rest | The method the 2026 study builds on. Verify numbers against the PDF before citing. |
| The Medium article that started this search | **Not read** (HTTP 403) | Nothing here comes from it. |

## Practical test (Substack)

Setup: Tromsø IL home match from the Alfheim dataset (static stadium cameras, players wearing position sensors), small off-the-shelf models run locally.

| Finding | Reported number |
| --- | --- |
| Players with a detection "close to" the sensor position (panorama camera; distance threshold not stated) | 87% |
| Same measure for random guessing | 79% |
| Track identity kept, before and after fixes | 56% → 66% |
| Players within 2 m, action in the middle of the view | about 75% |
| Same, minute 40, players on the far touchline | 43% |
| Team labels, before and after fixes | 93% → 97% |
| Ball found, on a separate TV broadcast clip | 91% |

Other observations: manual pitch calibration was the largest single improvement; a 30 fps video read as 25 fps looked like clock drift; identities swap when players cross; models failed on a youth-club automatic camera.

## Tracking-based event detection (Vidal-Codina et al.)

* Possession zone: radius 0.5 m or 1 m around each player, depending on the data provider, at 25 Hz.
* A gain counts only if the ball changes direction or speed, which discards a ball merely passing by.
* Optional Savitzky-Golay smoothing of ball positions (7 frames).
* Reported: passes above 90% precision and recall; shots much weaker (about 78 precision, 53 recall); blocked shots labelled as passes; ball height not used.
* Needs ball tracking and an in-play signal. Broadcast data was not tested; the authors suggest a larger radius as future work.

## Comparison with TaticAnalytics

| Topic | Today | Gap |
| --- | --- | --- |
| Video frame rate | Read from video metadata (`cv_pipeline/src/main.py`) | No action. |
| Calibration | Manual points | Consistent with the test's main lesson. |
| Possession | 2.0 m radius, 0.3 s confirmation, 0.2 s missing-ball tolerance (`MatchConstants.java`) | Radius is 2–4× the paper's and no trajectory-change condition. |
| Identities | Evaluation exists (TA-151) | Already tracked. |
| Measured vs. estimated | TA-160, TA-183 | Already tracked. |
| Passes | TA-164 | Already tracked. |
| Chance baseline in evaluations | Not found in the research notes searched (not an exhaustive code review) | New. |
| Coverage by pitch region | Not found in the research notes searched | New. |

## Issues created

* **TA-186** — report a chance baseline, threshold and denominator with evaluation measures.
* **TA-187** — possession sensitivity to control radius and ball trajectory change (decision pending).
* **TA-188** — player coverage by pitch region.

## Limits

No code from either source was run and no dataset was downloaded. The Substack numbers come from one match and one camera setup. Dataset terms (Alfheim) were not checked; check them before any download.
