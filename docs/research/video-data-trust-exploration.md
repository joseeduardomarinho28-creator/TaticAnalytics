# Exploration Report: can we trust football data extracted from video?

Date: 2026-12-16. Goal: same as the pitch-replay (TA-150) and SoccerMap (TA-167) explorations — find ideas and risks that apply to TaticAnalytics.

## Sources and what was actually read

| Source | Read | Notes |
| --- | --- | --- |
| Rodrigo Martínez, ["Will computer vision work on your football match? Probably not (yet)"](https://thesportoverthinkers.substack.com/p/will-computer-vision-work-on-your), Substack, 2026-11-27 | Full article text; images and videos not inspected | Blog post, not peer reviewed. No code published. |
| ["Automatic event detection in association football using broadcast-derived tracking data"](https://link.springer.com/article/10.1007/s12283-026-00549-4), Sports Engineering, 2026 | **Not read.** Publisher redirected to login and the university repository refused automated access | Only search-result summaries. No claim below relies on it. |
| Vidal-Codina, Evans, El Fakir, Billingham, ["Automatic event detection in football using tracking data"](https://arxiv.org/abs/2202.00804) ([PDF](https://arxiv.org/pdf/2202.00804)), 2022 | About 57% of the HTML text plus a model-extracted summary of the rest | The method the 2026 study builds on. Verify numbers against the PDF before citing. |
| The Medium article that started this search | **Not read** (HTTP 403) | Nothing here comes from it. |

## Practical test (Substack)

Setup: mainly a Tromsø IL home match from the Alfheim dataset (static stadium panoramic camera and a three-camera left/centre/right merge, players wearing position sensors), plus a separate 10-second Bundesliga TV broadcast clip, using small off-the-shelf models run locally.

| Finding | Context | Reported number |
| --- | --- | --- |
| Players with a detection "close to" the sensor position (distance threshold not stated) | Alfheim panoramic camera | 87% |
| Same measure for random guessing | Alfheim panoramic camera | 79% |
| Track identity kept, before and after fixes | Alfheim three-camera fusion (four rounds of fixes) | 56% → 66% |
| Team labels, before and after fixes | Alfheim three-camera fusion (four rounds of fixes) | 93% → 97% |
| Players within 2 m, action in the centre of the view | Alfheim three-camera view | about 75% |
| Same, minute 40, players on the far-touchline camera seam | Alfheim three-camera view (where two cameras meet) | 43% |
| Ball found | Separate 10-second Bundesliga TV broadcast clip | 91% |

Other observations: manual pitch calibration was the largest single improvement; a 30 fps video read as 25 fps looked like clock drift; identities swap when players cross; models failed on a youth-club automatic camera.

## Tracking-based event detection (Vidal-Codina et al.)

* Possession zone: radius 0.5 m or 1 m around each player, depending on the data provider, at 25 Hz.
* A gain counts only if the ball changes direction or speed, which discards a ball merely passing by.
* Optional Savitzky-Golay smoothing of ball positions (7 frames).
* Reported (Figure 7a of arXiv:2202.00804): passes about 90% precision and 94% recall; shots 78% precision and 53% recall; blocked shots labelled as passes; ball height not used.
* Needs ball tracking and an in-play signal (explicit or inferred). Broadcast data was not tested in the 2022 benchmark; the authors suggest a larger radius as future work.

## Comparison with TaticAnalytics

| Topic | Today | Gap |
| --- | --- | --- |
| Video frame rate | Read from video metadata (`cv_pipeline/src/main.py`) | Metadata can be wrong; reading it does not by itself rule out clock drift. |
| Calibration | Manual keyframes plus automatic propagation | Consistent with the test's main lesson. |
| Possession | Configurable 2.0 m radius and 0.3 s confirmation defaults, plus a fixed 0.2 s missing-ball tolerance when confirmation is enabled (`MatchConstants.java`); nearest player/team proximity over in-play time, with short gaps pausing without credit | Radius is 2–4× the paper's and lacks the paper's thresholded change in ball direction or speed over the control sequence. |
| Identities | Evaluation exists (TA-151) | Already tracked. |
| Measured vs. estimated | Backlog proposals (TA-160, TA-183) | Already tracked. |
| Passes | Backlog proposal (TA-164) | Already tracked. |
| Chance baseline in evaluations | Not found in the research notes searched for evaluated position/team measures (not an exhaustive code review) | Proposed follow-up (TA-186). |
| Spatial detection coverage by pitch region | Not found in the research notes searched (distinct from TA-163 field-of-view clipping) | Proposed follow-up (TA-188). |

## Issues created

* **TA-186** — report a chance baseline, threshold and denominator with evaluation measures.
* **TA-187** — possession sensitivity to control radius and ball trajectory change (decision pending).
* **TA-188** — player coverage by pitch region.

## Limits

No code from either source was run and no dataset was downloaded. The Substack numbers come from one Alfheim match (panoramic and three-camera setups) plus a separate 10-second Bundesliga broadcast clip. Dataset terms (Alfheim) were not checked; check them before any download.
