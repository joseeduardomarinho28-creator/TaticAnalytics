# Identity evaluation (TA-151)

How we measure whether the tracker keeps one ID per person, with metrics that can be
compared between runs. Code: `src/identity_metrics.py` (metrics, bootstrap) and
`src/annotator_agreement.py` (agreement between two annotators). Tests:
`tests/test_identity_metrics.py`, `tests/test_annotator_agreement.py`.
Background: `docs/research/literature-id-tracking.md` (TA-143, sections 2.3 and 5).

The tracker is not changed by this work. Until a real identity ground truth exists, the
modules have no evaluation value on our clips; they have only been run end to end on
existing outputs as a smoke test (see "Status").

## 1. What is measured

Everything is computed per **segment**, pooled per **stratum** (and, for reference only, over
the whole file). A segment is a TrackEval "sequence": counts are summed, association scores
are weighted by true positives. Ground-truth IDs are local to a segment; tracker output outside
the annotated segments is ignored (neither a false positive nor a miss).

| Name in the report | Meaning | Source |
| --- | --- | --- |
| `HOTA`, `DetA`, `AssA` (also `DetRe`, `DetPr`, `AssRe`, `AssPr`, `LocA`) | Mean over 19 similarity thresholds, 0.05 to 0.95. `HOTA = sqrt(DetA * AssA)` at each threshold. Per-threshold values are in `by_alpha` | [HOTA] |
| `IDF1`, `IDP`, `IDR`, `IDTP/IDFN/IDFP` | One global one-to-one matching between ground-truth IDs and predicted IDs, at a single similarity threshold | [IDF1] |
| `IDSW` | A matched person whose matched predicted ID differs from the one of the previous match (any time ago). The preference for keeping the previous pairing also holds across frames in which one side is empty, as in TrackEval | [CLEAR], TrackEval `clear.py` |
| `Frag` | Local definition, see below | this work |
| `MOTA`, `TP`, `FN`, `FP` | CLEAR MOT counts at the identity threshold | [CLEAR] |
| `MOTP` | **Mean similarity of the matched pairs** (dimensionless, 1 is perfect), as in TrackEval. It is not the average distance of the original CLEAR MOT definition | TrackEval |
| `id_transfers` | Events where a predicted ID is matched to a different person than the one it was last matched to. **Not in TrackEval.** It sees what IDSW misses: an ID that moves to someone who had no earlier match | this work |
| `false_merge_ids` | Predicted IDs matched to two or more ground-truth people, each for at least `min_frames` frames (inclusive). Listed in `false_merges` | this work |
| `extra_ids` | Sum over people of (predicted IDs that followed them for at least `min_frames` frames, minus one): the fragmentation count of TA-130 made exact | this work |

Report `id_transfers` and `false_merge_ids` next to IDSW and next to any "re-linked gap"
count, so that a remedy that joins more tracks is not rewarded for joining the wrong ones.

### `Frag`: local rule, deliberately different from TrackEval

`Frag` counts a person who was matched, then was **annotated but not matched** in at least one
frame (whatever the cause, including frames with no prediction at all), and is matched again.
Absence from the annotation (occlusion state, person off the pitch, annotation gap) is not an
interruption. TrackEval 1.3.0 skips frames in which either side is empty and treats a gap in
the ground truth as an interruption, so it differs when there are such frames. We chose the
local rule because the question of TA-130 is "did the tracker lose someone who was there", and
TrackEval's version cannot see a long loss with no prediction at all, and blames the tracker
for a hole in the annotation. Three cases (tests in `GapSemanticsTest`):

| Case | This module | TrackEval 1.3.0 |
| --- | --- | --- |
| Person present for 40 frames, predictions only in the first and last frame (38 frames with no prediction) | `Frag` 1 | 0 |
| Person absent from the annotation for 10 frames while others stay annotated (the same predicted ID continues) | 0 | 1 (0 if whole frames are empty) |
| Person `a`, then `b`, then `a` again in the annotation, one predicted ID throughout | 0 (and 2 `id_transfers`) | 1 |

IDSW, TP/FN/FP, IDF1 and HOTA are identical to TrackEval in all these cases (verified with `casos_frag.py`, outside the repository). Differences in
`Frag` against TrackEval on data with such gaps are expected.

### Similarity and thresholds

Ground truth and tracking are positions on the pitch in metres (`x` 0 to 105, `y` 0 to 68, as
in `tracking.json` v1). The similarity of a pair is `max(0, 1 - d / max_distance_m)`: a **linear**
kernel. It is *not* the kernel of GS-HOTA in the SoccerNet game-state reconstruction task, which
uses a Gaussian with `tau = 5 m` and an attribute-matching term; only the 5 m scale is shared,
so numbers must not be compared with SoccerNet's. Defaults:

- `max_distance_m = 5.0`. HOTA averages over 19 thresholds, so it covers 0.25 m to 4.75 m.
- `id_similarity = 0.5`, i.e. a match is a pair closer than 2.5 m (inclusive). IDF1, IDSW and
  the transfer and merge counts use this single threshold (TrackEval's default is also 0.5).
- With a sampled ground truth, `min_frames` stays in video frames. The number of matched samples
  needed is `1 + ceil((min_frames - 1) / sample_step)`: 5 without sampling, 2 with an interval of
  10. The report has it as `min_matched_samples`.
- `min_frames = 5` for `false_merge_ids` and `extra_ids`: a predicted ID must follow a person
  for 5 frames to count, so one noisy frame in a crowd is not a merge. It does not affect
  HOTA, IDF1, IDSW or `id_transfers`.

Out of scope and rejected: `max_distance_m` below 1 mm and `id_similarity` below 1e-6 (the
distance uses `hypot`, so tiny offsets are fine, but a tolerance that small has no meaning for
calibrated positions).

Calibration error counts against the tracker, because positions come from the calibrated
homography. For ground truth made as boxes use `--similarity iou` (every entity needs a box).
Ground-truth positions must come from the **same calibration** as the tracking being scored.

### Order independence and tie-breaking

The result does not depend on the order of the entities in a frame or on the order of frames in
the input mappings. Entities are sorted by the text of their ID before any assignment, ID indices
follow the sorted IDs, and the local Hungarian solver breaks equal-cost ties deterministically
toward the lowest sorted index (for example, if GT `"a"` and GT `"b"` are equidistant from
prediction `"p"`, `"p"` is assigned to `"a"` because `"a" < "b"`). Note that IDs are compared as
text (`"10"` sorts before `"9"`); this only decides ties, and it is fixed.

### Differences from TrackEval

The module reimplements HOTA, IDF1 and the CLEAR counts with numpy only (no scipy, no
TrackEval); its own Hungarian assignment replaces `scipy.optimize.linear_sum_assignment`.
Differences:

- **Tie-breaking in equal-cost assignments.** When the optimal assignment is unique (the usual
  case with continuous pitch coordinates), our solver and SciPy's return the same matching and
  all common HOTA, Identity and CLEAR fields (other than `Frag` on gaps) coincide. When a frame
  or global cost matrix has equal-cost ties (for example, symmetric or discrete grid positions),
  our solver and SciPy's can select different equal-cost assignments. Because a different valid
  matching in one frame can change continuity in CLEAR or trajectory overlaps in HOTA, ties can
  cause HOTA (and AssA/AssRe/AssPr), CLEAR TP/FN/FP, IDSW, MOTP and Frag to differ from
  TrackEval even on identical similarity matrices and sorted IDs. In an independent stress test of
  100 six-frame scenarios on an integer grid (seed 71), 13 scenarios differed outside `Frag`, and
  swapping only the local solver for `scipy.optimize.linear_sum_assignment` eliminated all 13.
- **`Frag`** (above): local rule does not count ground-truth absences as fragmentations.
- **Occluded state** (below): two-stage distractor suppression (visible first, then unmatched
  predictions against occluded entities).
- **Scope**: no class filter beyond `--entity-types` (default `player` and `referee`, never the
  ball); no MOTChallenge file reader.

### Validation of the implementation

1. Unit tests with hand-computed cases: perfect tracking (HOTA = 1), one ID split in two
   (IDF1 0.75, AssA 0.75, AssRe 0.75, AssPr 1, IDSW 1), two IDs swapped (IDF1 0.5, two
   transfers), an ID that jumps to a person with no earlier match (IDSW 0, one transfer), false
   positives and misses, distance similarity across thresholds, IoU, strata, occlusion, gaps,
   order permutations, bootstrap percentiles, kappa tables.
2. Mutation check, outside the repository (`mutacao.py`): 26 single-line changes to the module
   (inverted tie-break, strict thresholds, broken bootstrap, swapped AssPr/AssRe denominators,
   no continuity preference, exclusive `min_frames`, and others); all are caught by the tests.
3. Comparison with TrackEval, **outside the repository** (isolated venv, numpy 2.5.5, scipy
   1.18.1): TrackEval upstream master (12c8791, 2022-11-29; `hota.py`, `identity.py`, `clear.py`
   with `np.float` and `np.int` replaced by the builtins) fed with our similarity matrices, on
   60 random scenarios (3 to 13 people; ID swaps, fragmentation, misses, false positives,
   noise; 35 of them with annotation gaps and frames without predictions). HOTA arrays,
   IDTP/IDFN/IDFP, TP/FN/FP and IDSW matched exactly (differences below 1e-13 in float sums);
   `Frag` matched on the 25 dense scenarios and differed on the gap scenarios, as described.
   The assignment matched scipy's optimal cost on 300 random matrices. The independent review
   also ran TrackEval 1.3.0 (PyPI) with scipy 1.18.1 and numpy 2.5.4 without patches, with the same
   result. This validates the metric arithmetic, not the loaders.

TrackEval as a development dependency: upstream license MIT, about 0.4 MB of code, and the
review showed version 1.3.0 runs with numpy 2.5.4 and scipy 1.18.1. It still needs scipy, and
the project pins neither, so it is **not** added to `requirements*.txt`; it stays an external
validation tool. Re-run the comparison when the metric code changes (`compare.py`, not in the
repository, in `~/.taticanalytics/outputs/ta151/`).

## 2. Ground-truth format

One JSON file per clip. IDs are local to each segment: a person has the same `gt_id` in every
frame of a segment, and may have another `gt_id` in another segment.

```json
{
  "format": "tatic-identity-gt",
  "version": 1,
  "clip": {
    "video_name": "teste_partida.mp4",
    "video_sha256": "...",
    "frame_rate": 30,
    "frame_count": 1248,
    "calibration_file": "camera_calibration.json",
    "calibration_sha256": "...",
    "position_transform": "per-frame homography of camera_calibration.json",
    "position_anchor": "foot point (bottom centre of the box)",
    "frame_mapping": "frame_id = zero-based video frame index + 1",
    "classes": {"player": ["player", "goalkeeper"], "referee": ["referee"]},
    "annotator": "annotator-1",
    "tool": "tatic-annotator 3.0",
    "stratum_seed": 20261215
  },
  "segments": [
    {
      "segment_id": "teste_partida-r1",
      "start_frame": 301,
      "end_frame": 420,
      "stratum": "random",
      "frames": [
        {
          "frame_id": 301,
          "entities": [
            {"gt_id": "P01", "x": 37.4, "y": 68.0},
            {"gt_id": "R1", "x": 52.0, "y": 31.2, "box": [812, 410, 850, 520]},
            {"gt_id": "P07", "x": 61.0, "y": 12.5, "state": "occluded"}
          ]
        }
      ]
    }
  ]
}
```

The `frames` list above is cut for the page: **a real file lists all 120 frames, 301 to 420**.

Rules (checked by `parse_ground_truth`):

- `format` is `tatic-identity-gt` and `version` is `1`. Unknown keys are kept out of the
  scoring, so the tool may add its own.
- `frame_id` is the same number as in `tracking.json` (1-based, as the pipeline writes it).
  Frame numbers and segment bounds are integers of 1 or more.
- **Coverage is explicit.** Unless a sampling interval is
  [declared](#declared-condition-ta-244), a segment annotates *every* frame from `start_frame` to
  `end_frame` (both included); `frames` must list each of them, and a missing frame is an
  error. A frame outside every segment is **not evaluated**: tracker output there is neither a
  false positive nor a miss. Segments must not overlap (adjacent ones are accepted but are
  better separated by a gap); an overlap is an error naming both segments.
- An annotated frame with an empty `entities` list means **nobody is on the pitch**: every
  tracker entity in it counts as a false positive.
- `gt_id` is a non-empty string or an integer, unique within a frame. Other types (float,
  boolean, null, list, object) are rejected, and so is using both `1` and `"1"` in a file.
- `x`, `y` are pitch metres (finite numbers). `box` (`[x1, y1, x2, y2]` in pixels) is optional
  and only used with `similarity="iou"`; with `iou`, `x` and `y` may be omitted.
- `state` is `"visible"` (default) or `"occluded"`.
  - **Absent** (not on the pitch, or out of view and no estimate possible): leave the entity
    out of the frame. If you cannot estimate the position of someone who is on the pitch, do
    not guess: split the segment so the frames in question are not annotated.
  - **Occluded** (on the pitch, hidden, best-estimate position known): write the entity with
    `state: "occluded"` and the estimated position. It is not scored (not a miss). Visible
    ground truth always has priority: predictions are matched one-to-one against visible entities
    first (at `id_similarity`), and every prediction matched to a visible person is kept. Only
    the remaining unmatched predictions are matched one-to-one against occluded entities at
    `id_similarity`; those matches are ignored instead of counting as false positives, and
    counted in `ignored_tracker_detections`. An occluded entity therefore never steals a
    prediction from a visible person. The same `gt_id` should be kept when the person is visible
    again.
- Annotate every person on the pitch, players and referees alike. Leave out the ball and people
  off the pitch (bench, spectators).

The tracking side is `tracking.json` v1 (`frames[].entities[]` with `id`, `type`, `x`, `y`;
only `player` and `referee` are scored by default). `id` must be an integer or a non-empty
string; a missing or invalid ID, a repeated ID in a frame, non-finite coordinates, a repeated
frame, or `1` together with `"1"` are errors. From code, any mapping `frame_id -> list[Point]`
works (`tracking_from_entities` adapts the exporter's `EntityObservation`);
`evaluate_sequence` requires strictly increasing non-negative integer frame ids.

### Declared condition (TA-244)

`evaluation` says how the file was marked. The evaluator repeats it in the report, in each stratum
and segment, in the bootstrap, and in the printed summary.

```json
"evaluation": {
  "mode": "conditioned",
  "predictions": {
    "rule": "ignore-unmatched-1",
    "max_distance_m": 5.0,
    "id_similarity": 0.5,
    "entity_types": ["player", "referee"]
  },
  "excluded_windows": [
    {"start_frame": 451, "end_frame": 570, "stratum": "random",
     "reason": "calibration", "first_bad_frame": 460}
  ]
}
```

- **`conditioned`**: marked over the output of one tracker. Rule `ignore-unmatched-1`: in each frame,
  predictions are matched one to one with the visible people within 2.5 m, with as many pairs as
  possible and then preferring the pairs of the previous frame. Predictions left over are removed
  before any metric, as TrackEval does in the ignore regions of KITTI. **False and duplicate
  detections do not count as errors.** The CLEAR counts use the same matching, so `FP` is 0 and the
  recall counts pairs as the chance baseline does. This differs from TrackEval, which puts continuity
  before the number of pairs. The summary starts with the number of ignored predictions
  (`excluded_predictions`): compare it between candidates. The values are fixed: a file or an option
  with others is refused.
- **`independent`**: marked without tracker output. It has `sample_step` (1 to 1,000) in place of
  `predictions`. `frames` then lists exactly `start_frame + k * sample_step`, and only those frames
  are scored.
- `excluded_windows`: windows left out, with the reason `calibration`, `people`, or `unfinished`
  (`first_bad_frame` is `null` for the last one).
- Without `evaluation`, the result says `UNDECLARED`. If the file has `clip.tracking_sha256`, it was
  marked over a tracking by the first identity mode, and it is refused: export it again.

In every mode, the chance baseline reports `predictions_drawn`, the predictions drawn in each trial.
In a conditioned file it includes the ignored ones. It never includes those in frames without visible
people, where there is nothing to hit.

The report has `ground_truth_sha256`. Compare two candidates only when it is the same. In
`annotator_agreement.py`, the interval of both files must divide the step of about one second.

### Provenance the exported ground truth should carry (TA-166)

So that a result can be reproduced and a ground truth can be audited. The parser does not
score these; the protocol requires them in `clip` (or in the segment):

| Field | Why |
| --- | --- |
| `video_sha256`, `video_name`, `frame_rate`, `frame_count` | the exact video the frames refer to |
| `calibration_sha256`, `calibration_file`, `position_transform` | positions are only comparable with a tracking made with the same calibration and transformation |
| `position_anchor` | which point of the person is the position (foot point, box centre) |
| `frame_mapping` | how `frame_id` relates to the video frame index (1-based here), and to the original frame if the video was decimated |
| `classes` | how the tool's labels map to `player` and `referee` |
| `state` per entity | visible or occluded (above) |
| interpolation | which frames are keyframes and the interpolation method, so the interpolated frames are identifiable |
| `stratum` and `stratum_seed` per segment/file | how the segment was chosen (below), to keep the strata honest |
| `annotator`, `tool` | who and with what; needed for the agreement study |

## 3. Running

```
python src/identity_metrics.py --gt gt.json --tracking tracking.json \
    --output metrics.json [--max-distance-m 5] [--id-similarity 0.5] \
    [--min-frames 5] [--similarity distance|iou] [--bootstrap 1000 --seed 0]

python src/annotator_agreement.py --a gt_a.json --b gt_b.json --output agreement.json
```

The output holds `config`, `strata` (one report per stratum: the numbers to quote),
`segments` (one report each, with its `stratum`), `clip` (everything pooled; `strata_mixed` is
true when there is more than one stratum, and then it must not be quoted) and, with
`--bootstrap`, `bootstrap` per stratum. The text summary prints one block per stratum.

## 4. Marking protocol (proposal, to be confirmed before the tool is used)

Goal: enough ground truth to tell two trackers apart, with a stated uncertainty, at a cost one
person can pay. It must fit the clips we have: `teste_partida.mp4` has 1,248 frames at 30 fps
(41.6 s) and the Norway clip 1,767 frames (59 s). The earlier proposal (six windows of 10 s with
2 s gaps, 70 s) did not fit the first one.

**Population.** Cut each clip into cells of 150 frames (5 s): cell `k` covers frames
`150k + 1` to `150k + 150`; incomplete cells at the end are dropped (8 cells for 1,248 frames,
11 for 1,767). A **window** is the first 120 frames (4 s) of a cell, so windows never touch and
there is always a gap of at least 30 frames (1 s). Four seconds is long enough for an
occlusion, a crossing or a lost track to start and end (TA-130: 19 of 54 new IDs came from losses
of 2 to 30 frames) and short enough for the annotation tool of TA-166 to interpolate between
keyframes. Windows are the `segments`.

**Strata** (the `stratum` field; never pooled):

- `hard`: the 2 cells per clip with the highest difficulty score, computed **once, from the
  baseline tracker output** (the TA-130 `base` run) before any candidate is evaluated: number of
  tracker ID births in the cell (IDs that did not exist in the previous cell) plus the number of
  frames in which two people stand within 2 m, divided by 30. Ties are broken by the lower cell
  number. Because the baseline fails here by construction, results in this stratum show what a
  remedy changes where the problem lives, but they are optimistic for the baseline's weaknesses
  and not an estimate for the whole clip.
- `random`: from the remaining cells, a simple random sample without replacement of 3 cells
  (`teste_partida`) or 4 cells (Norway), with the seed recorded in `stratum_seed`. **Headline
  numbers use only this stratum.**

That is 5 windows (600 frames, 20 s) for `teste_partida` and 6 (720 frames, 24 s) for Norway:
11 windows, 1,320 frames, about 29,000 person-positions at 22 people per frame, **7 random and
4 hard windows**. This is the minimum: at least 2 clips, at least 2 random and 1 hard window per
clip; a clip under 750 frames (5 cells) is not used. A third clip, ideally from another match
or camera, is strongly preferable; two clips (possibly of one match) cannot support a claim
about other matches.

**Agreement between two annotators.** A second person labels, independently and without seeing
the first file or any tracker output, 1 random and 1 hard window per clip (4 windows, 480
frames), with the same calibration. Procedure (implemented in `src/annotator_agreement.py`, all
parameters recorded in its output):

1. Sampled frames in each window: `start + k * step`, `step = floor(frame_rate + 0.5)`.
2. In each sampled frame the two annotators' visible entities are matched one to one by
   Hungarian assignment on the pitch distance, accepting pairs within `match_distance_m = 2.5`
   (ties by sorted IDs). Unmatched and occluded entities are reported in the coverage figures
   (`matched_fraction`, `occluded_*`), not hidden.
3. Candidate pairs: a person of the earlier sampled frame and a person of the next one, both
   matched, whose positions are within `gate_m = 8` in annotator A's or B's positions (so the
   enormous number of impossible pairs does not inflate agreement).
4. Each annotator labels a pair *same person* or *different*. Output: the 2x2 table, the
   prevalence of "same" per annotator, raw agreement, Cohen's kappa
   `(po - pe) / (1 - pe)`, and `kappa_status`.
5. Kappa is `null` when there are no candidate pairs or when expected agreement is 1 (both
   annotators always pick the same single label, i.e., every pair is `both_same` or every pair
   is `both_diff`); the table is then the result. A single constant annotator is not enough for
   `pe = 1` when the other annotator uses both labels. With the default gate most candidates are
   true positives, so a very high raw agreement can come with an undefined or low kappa: read raw
   agreement, prevalence and kappa together.
6. Uncertainty: percentile bootstrap over windows of the pooled table (descriptive). Both files
   must share the same segments, strata, and clip metadata (such as video, calibration hashes and
   frame rate), and every visible entity must carry finite `x` and `y` pitch coordinates. Pooled
   agreement across mixed strata (`strata_mixed: true`) is conditional on the pilot's stratum
   mix; per-stratum and per-segment summaries are reported alongside it.

Also run `evaluate(gt_a, tracking_from_ground_truth(gt_b))` and report annotator-vs-annotator
IDF1, HOTA, AssA and `id_transfers` as an **operational reference** for how well two people agree
on identities; it is not a mathematical ceiling (spatial noise and omissions also lower it).
`min_frames` only affects merges and extra IDs. If annotator IDF1 is below 0.95 on a window,
review it together and fix the instructions before using any metric from it. Disagreements are
adjudicated by a third look (a person who did not label the window); the adjudicated file is the
ground truth. Marking coverage (`matched_fraction`) must also be reported.

**Uncertainty.** Windows, not frames, are the unit of independence. For each stratum, report the
estimate, the per-window values, and the bootstrap interval from `--bootstrap` (1,000 resamples,
percentile, seed recorded). The interval is **descriptive, not a 95% confidence interval**: with
`n` windows there are only `C(2n-1, n)` distinct resamples (10 for 3 windows, 126 for 5), one
window gives a zero-width interval, windows of one match share conditions, and the hard stratum
is chosen, not sampled. The output warns when `n` is below 5 (`warnings`) and gives
`distinct_resamples`. To compare two trackers use the **same** windows and
`bootstrap_difference(...)` (paired resampling; library only, no command-line option yet), and
call a difference real only if its interval excludes zero **and** the per-window differences have
the same sign in most windows. Intervals across clips are not computed by the tools: run one clip
at a time and quote clips separately (pooling clips is a limitation, below). Do not tune
`max_distance_m`, `id_similarity` or `min_frames` on the windows used to compare trackers. Three
random windows per clip are a pilot with no power calculation.

## 4b. Chance baselines (TA-186)

When players cluster in a small region of the pitch (such as a corner kick or penalty-box
crowd), a naive "percentage of detections within a distance threshold" can score high even for
random positions (see `docs/research/video-data-trust-exploration.md` from the repository root,
[`../../docs/research/video-data-trust-exploration.md`](../../docs/research/video-data-trust-exploration.md)).
Code: `src/chance_baseline.py`, tests: `tests/test_chance_baseline.py`.

Every hit-within-distance or proportion-of-correct report includes a `chance_baseline` (or
`position_match_baseline`) block next to the observed score with:

- `threshold_m`: the distance threshold in metres (`None` for categorical measures);
- `denominator`: the count the proportion divides by;
- `observed`: the observed proportion;
- `chance_baseline`: the seeded chance baseline computed on the same data;
- `standard_error`: Monte Carlo standard error across trials (`std / sqrt(trials)`);
- `margin_over_baseline`: `observed - chance_baseline`;
- `uniform_bbox_baseline` and `uniform_bbox_margin` (spatial reports only): labelled secondary
  reference drawing uniformly inside the segment's axis-aligned GT bounding box;
- `method`, `seed` (segment `i` uses `baseline_seed + i`; pooled `strata`/`clip` report the
  base `baseline_seed`), `trials`, and `status`.

### Methods

- **Position hit within threshold (`identity_metrics.py`, `annotator_agreement.py`)**:
  `empirical_gt_pool` (primary). For each segment and each trial (default `trials=50`,
  `seed=0`, configurable via `--baseline-trials` / `--baseline-seed`), synthetic positions for
  frame `i` are drawn with replacement from the **leave-one-frame-out** pool of visible
  ground-truth positions from all *other* frames `j != i` in that segment, using the same
  per-frame post-filter prediction count (after `_ignore_occluded` in `identity_metrics.py`),
  and matched one-to-one within `threshold_m` via per-frame max-cardinality Hungarian
  assignment. Excluding frame `i` avoids same-frame zero-distance leakage; when fewer than two
  frames contain ground-truth positions (a single-frame segment), `chance_baseline` is `None`
  with `status: "undefined: single-frame pool"` while `uniform_bbox_baseline` is still reported.
  Note that players who stand still across adjacent frames still raise the leave-one-frame-out
  null, because other frames contain nearly identical coordinates. Note also that `CLEAR.TP`
  comes from CLEAR matching (which prefers keeping the previous frame's ID pairing), whereas the
  chance baseline uses per-frame max-cardinality Hungarian matching. In `identity_metrics.py`
  this accompanies detection recall (`CLEAR.TP / gt_detections` at `id_match_distance_m`); in
  `annotator_agreement.py` it accompanies `coverage.matched_fraction`
  (`2 * matched / (entities_a + entities_b)` at `match_distance_m`). Because draws come from the
  players' own empirical spatial distribution, multi-cluster layouts (such as two tight groups
  at opposite ends of the pitch) still produce a high `chance_baseline`, whereas
  `uniform_bbox_baseline` can underestimate chance when clusters are separated by empty space.
- **Team separation (`chance_baseline.evaluate_team_separation`)**:
  `random_permutation_of_predicted_labels_best_mapping`. Because unsupervised team IDs (`1` and
  `2`) are arbitrary up to a global swap, both observed accuracy and the chance baseline take
  the best of the two label mappings over `N` evaluated players (`threshold_m` is `None`),
  drawing random permutations of the observed predicted-label vector so the marginal class
  counts are preserved. Team-separation reports carry this baseline only through the library
  function `chance_baseline.evaluate_team_separation` (it is not wired into `team_classifier.py`
  CLI because `team_classifier.py` is unsupervised and takes no ground-truth team labels).

### Measures without a spatial chance baseline

- **`identity_metrics.py` with `--similarity iou`**: box-only mode has no pitch-coordinate
  spatial envelope, so `chance_baseline` is `None` with `status` explaining why.
- **`annotator_agreement.py` Cohen's `kappa`**: kappa already incorporates `expected_agreement`
  as its chance baseline; `position_match_baseline` covers the spatial `matched_fraction`
  coverage figure alongside it.
- **`team_classifier.py` `TeamCentroids.centroid_distance`**: unsupervised colour-feature
  cluster separation is a clustering diagnostic without ground-truth team labels or a
  correctness denominator (a chance baseline for it would require a label-shuffle null in
  colour-feature space); use `evaluate_team_separation` when ground-truth team labels exist.
- **`validate_calibration.py`**: reports continuous metre errors (median, mean, max) against
  fixed official pitch landmarks rather than a hit-within-distance proportion.
- **`validate_output.py`**: validates the `tracking.json` schema/contract rather than a
  statistical accuracy proportion.

## 5. Limitations

- One clip per run: no pooling or cluster bootstrap across clips.
- Annotator agreement uses positions, so it needs both annotations on the same calibration.
- The kappa unit is a pair of persons one second apart; it does not measure agreement on
  who is the referee or on occluded people beyond the coverage figures.
- Frag differs from TrackEval on data with gaps (by design).
- Memory of the ID assignment grows with the square of the number of distinct IDs in a window;
  windows of 120 frames are far from a problem, but a whole match scored as one segment with
  tens of thousands of IDs would be.

## 6. Status

- The modules, tests and the TrackEval comparison are finished.
- No real identity ground truth exists yet. The annotation tool writes the format above in two ways:
  the [identity mode](annotation-tool.md#identity-mode-ta-226), conditioned on one tracker, and the
  [independent mode](annotation-tool.md#independent-mode-ta-244), without tracker output.
- The run on `ta130/kaggle-run` in `~/.taticanalytics/outputs/ta151/relatorio.md` treats one
  tracking as if it were the ground truth. It proves the program runs; its numbers are not an
  evaluation of anything.

## References

- [HOTA] Luiten, Osep, Dendorfer, Torr, Geiger, Leal-Taixe, Leibe. HOTA: A Higher Order Metric for
  Evaluating Multi-Object Tracking. IJCV 129, 548-578, 2021. arXiv 2009.07736.
- [IDF1] Ristani, Solera, Zou, Cucchiara, Tomasi. Performance Measures and a Data Set for
  Multi-Target, Multi-Camera Tracking. ECCV 2016 workshops. arXiv 1609.01775.
- [CLEAR] Bernardin, Stiefelhagen. Evaluating Multiple Object Tracking Performance: The CLEAR MOT
  Metrics. EURASIP Journal on Image and Video Processing, 2008.
- Dendorfer et al. MOTChallenge: A Benchmark for Single-Camera Multiple Target Tracking.
  IJCV 129, 845-881, 2021 (fragmentation, MT/ML).
- TrackEval: https://github.com/JonathonLuiten/TrackEval (MIT license).
- Somers et al. SoccerNet Game State Reconstruction. CVPR Workshops 2024 (GS-HOTA).
