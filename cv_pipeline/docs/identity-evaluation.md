# Identity evaluation (TA-151)

How we measure whether the tracker keeps one ID per person, with metrics that can be
compared between runs. Code: `src/identity_metrics.py`. Tests: `tests/test_identity_metrics.py`.
Background: `docs/literature-id-tracking.md` (TA-143, sections 2.3 and 5).

The tracker is not changed by this work. Until a real identity ground truth exists, the
module has no evaluation value on our clips; it has only been run end to end on existing
outputs as a smoke test (see "Status").

## 1. What is measured

Everything is computed per **segment** and pooled for the **clip** (TrackEval's sequence
combination: counts are summed, association scores are weighted by true positives).
Segments are scored independently: ground-truth IDs are local to a segment, and tracker
output outside the annotated segments is ignored.

| Name in the report | Meaning | Source |
| --- | --- | --- |
| `HOTA`, `DetA`, `AssA` (also `DetRe`, `DetPr`, `AssRe`, `AssPr`, `LocA`) | Mean over 19 similarity thresholds, 0.05 to 0.95. `HOTA = sqrt(DetA * AssA)` at each threshold. Per-threshold values are in `by_alpha` | Luiten et al., arXiv 2009.07736; TrackEval `hota.py` |
| `IDF1`, `IDP`, `IDR`, `IDTP/IDFN/IDFP` | One global one-to-one matching between ground-truth IDs and predicted IDs, at a single similarity threshold | Ristani et al., ECCV 2016 workshops; TrackEval `identity.py` |
| `IDSW` | A matched ground-truth person whose matched predicted ID differs from the one it had at its previous match (any time ago) | CLEAR MOT; TrackEval `clear.py` |
| `Frag` | Times a person who was tracked before is matched again after a frame in which they were annotated but not matched. A gap in the *annotation* is not counted | CLEAR MOT idea; stricter than TrackEval, which also counts annotation gaps |
| `MOTA`, `MOTP`, `TP`, `FN`, `FP` | CLEAR MOT counts at the identity threshold | CLEAR MOT |
| `id_transfers` | Events where a predicted ID is matched to a different person than the one it was last matched to. **Not in TrackEval.** It sees the case IDSW misses: an ID that moves to someone who had no earlier match | this work |
| `false_merge_ids` | Predicted IDs matched to two or more ground-truth people, each for at least `min_frames` frames. The report lists them in `false_merges` | this work |
| `extra_ids` | Sum over people of (predicted IDs that followed them for at least `min_frames` frames, minus one): the fragmentation count of TA-130 made exact | this work |

Report `id_transfers` and `false_merge_ids` next to IDSW and next to any "re-linked gap"
count, so that a remedy that joins more tracks is not rewarded for joining the wrong ones.

### Similarity and thresholds

Ground truth and tracking are positions on the pitch in metres (`x` 0 to 105, `y` 0 to 68, as
in `tracking.json` v1). The similarity of a pair is `max(0, 1 - d / max_distance_m)`, the
distance analogue of IoU. Defaults:

- `max_distance_m = 5.0` (the tolerance of GS-HOTA in the SoccerNet game-state challenge).
  HOTA averages over 19 thresholds, so it covers 0.25 m to 4.75 m.
- `id_similarity = 0.5`, i.e. a match is a pair closer than 2.5 m. IDF1, IDSW, the transfer
  and merge counts use this single threshold (TrackEval's default is also 0.5).
- `min_frames = 5` for `false_merge_ids` and `extra_ids`: a predicted ID must follow a person
  for 5 frames to count, so one noisy frame in a crowd is not a merge.

Calibration error counts against the tracker here, because positions come from the
calibrated homography. For a pure association test with a tracker whose calibration is
suspect, raise `max_distance_m`; for ground truth made as boxes, use `similarity="iou"`.

Coordinates of the ground truth must come from the **same calibration** as the tracking
being scored (the marking tool of TA-166 should store pitch positions computed with the
clip's calibration, and the calibration file name in `clip`).

### Differences from TrackEval

The module reimplements HOTA, IDF1 and the CLEAR counts with numpy only (no scipy, no
TrackEval). Its own Hungarian assignment replaces `scipy.optimize.linear_sum_assignment`.
`Frag` differs on annotation gaps as described above. There is no distractor handling, no
class filter beyond `--entity-types` (default `player` and `referee`; the ball is excluded)
and no MOTChallenge file reader.

### Validation of the implementation

1. Unit tests with cases computed by hand: perfect tracking (HOTA = 1), one ID split in two
   (IDF1 0.75, AssA 0.75, IDSW 1), two IDs swapped (IDF1 0.5, two transfers), an ID that
   jumps to a person with no earlier match (IDSW 0, one transfer), false positives and
   misses, distance similarity across thresholds, IoU, segments, bootstrap.
2. Against TrackEval, run **outside the repository** (isolated venv with scipy, a copy of
   TrackEval's `hota.py`, `identity.py` and `clear.py` with `np.float` and `np.int` replaced by
   the builtins). On 23 random scenarios (3 to 13 people, ID swaps, fragmentation, misses, false
   positives, position noise) the HOTA arrays, IDTP/IDFN/IDFP, TP/FN/FP, IDSW and Frag matched
   exactly (differences below 1e-13 in floating-point sums). Our assignment matched scipy's
   optimal cost on 300 random matrices. This validates the metric arithmetic, not the loaders.

TrackEval as a development dependency: MIT license, about 0.4 MB of code, last push 2024-07,
depends on scipy, and uses `np.float` and `np.int`,
removed from numpy 1.24, while this project pins numpy 2.4. Using it would need patches or a
second environment. That is more cost than the metric code reimplemented here (the three metrics are about 250
lines), so it is
**not** added to `requirements*.txt`. Re-run the comparison when the metric code changes; the
script used is not in the repository (`~/.taticanalytics/outputs/ta151/compare.py`).

## 2. Ground-truth format

One JSON file per clip. IDs are local to each segment: a person has the same `gt_id` in
every frame of a segment, and the same person may have another `gt_id` in another segment.

```json
{
  "format": "tatic-identity-gt",
  "version": 1,
  "clip": {
    "video_name": "teste_partida.mp4",
    "frame_rate": 30,
    "calibration": "camera_calibration.json",
    "annotator": "annotator-1"
  },
  "segments": [
    {
      "segment_id": "teste_partida-r1",
      "start_frame": 301,
      "end_frame": 600,
      "stratum": "random",
      "frames": [
        {
          "frame_id": 301,
          "entities": [
            {"gt_id": "P01", "x": 37.4, "y": 68.0},
            {"gt_id": "R1", "x": 52.0, "y": 31.2, "box": [812, 410, 850, 520]}
          ]
        }
      ]
    }
  ]
}
```

Rules (checked by `parse_ground_truth`):

- `format` is `tatic-identity-gt` and `version` is `1`. Unknown keys are ignored, so the
  tool may add its own (`stratum`, `annotator`, notes).
- `frame_id` is the same number as in `tracking.json` (1-based, as the pipeline writes it).
- A segment covers `start_frame` to `end_frame`, both included. Every frame of the range is
  scored; a frame missing from `frames` or with an empty `entities` list means **nobody is
  there to be tracked** (every tracker entity in it counts as a false positive). The tool
  should therefore write all frames of the segment, interpolating between its keyframes.
- `gt_id` is a non-empty string or an integer, unique within a frame.
- `x`, `y` are pitch metres. `box` (`[x1, y1, x2, y2]` in pixels) is optional and only used
  with `similarity="iou"`; with `iou`, `x` and `y` may be omitted.
- Annotate every person who is on the pitch and visible, players and referees alike.
  Leave out the ball and people off the pitch (bench, spectators). If a person is not
  visible in a frame (occluded) but the annotator knows where they are, still write them
  and keep the `gt_id`; if the position is unknown, omit them and keep the same `gt_id` when
  they come back. Mark nothing as "ignored": there is no distractor class.

The tracking side is `tracking.json` v1 (`frames[].entities[]` with `id`, `type`, `x`, `y`;
only `player` and `referee` are scored by default) or, from code, any mapping
`frame_id -> list[Point]` (`tracking_from_entities` adapts the exporter's
`EntityObservation`).

## 3. Running

```
python src/identity_metrics.py --gt gt.json --tracking tracking.json \
    --output metrics.json [--max-distance-m 5] [--id-similarity 0.5] \
    [--min-frames 5] [--bootstrap 1000]
```

The output holds `config`, `clip` and one entry per segment, each with `HOTA` (means and
`by_alpha` arrays), `Identity` and `CLEAR`. `--bootstrap N` adds 95% intervals.

## 4. Marking protocol (proposal, to be confirmed before the tool is used)

Goal: enough ground truth to tell two trackers apart, with a known uncertainty, at a cost
one person can pay.

**Clips.** At least 3 clips, from at least 2 different matches or camera setups if the
inputs allow (today only `teste_partida.mp4`, 41.6 s, is the canonical clip; other clips
are to be chosen with the user). The TA-130 evaluation used one clip, so any result from it
alone says little about other matches.

**Segments.** 6 segments of 10 s (300 frames) per clip, no overlap, at least 2 s apart,
so about 60 s and 20 to 25 people per clip. 10 s is long enough for a person to be lost
and recovered (TA-130: 19 of 54 new IDs came from losses of 2 to 30 frames, others from the pitch
edge and from swaps) and short enough to annotate by interpolating between keyframes
(TA-166). Choose them in strata, with a fixed seed recorded in the file:

- 3 `random` segments: start frames drawn uniformly. Headline numbers use only these, so
  they estimate what a clip looks like, not what we picked.
- 2 `hard` segments: windows with many tracker ID births or with players on the pitch
  edge or overlapping (chosen from the existing `tracking.json`). Report them separately;
  they show what a remedy changes where the problem lives, and they must not be pooled with
  the random ones.
- 1 `calm` segment: few interactions. It is a control: a remedy must not make it worse.

If the budget is smaller, keep the strata proportions and reduce the clip length to 5 s
before reducing the number of clips.

**Agreement between two annotators.** Two people label independently at least 2
segments per clip (about a third), including one `hard` segment, each without seeing the
other's file or the tracker output. Then compute, with the same module:

```python
agreement = evaluate(gt_a, tracking_from_ground_truth(gt_b), config)
```

and report, over the doubly labelled segments, annotator-vs-annotator IDF1, HOTA, AssA and
`id_transfers`, with `min_frames = 1`. Read it as the ceiling of the benchmark: no tracker
can be shown to be better than the disagreement between two people. As a rule of thumb for
this proposal, if annotator IDF1 is below 0.95 on a segment, review that segment together
and fix the format or the instructions before using any metric from it. Also report
Cohen's kappa on pairs of detections ("same person" or not) for pairs of frames 1 s apart,
because IDF1 hides which kind of identity decision they disagree on (the kappa is not
implemented in the module; compute it from the two files when the data exists). After the check, the
disagreements are resolved by a third look and the resolved file becomes the ground truth.

**Uncertainty.** Segments, not frames, are the unit of independence (consecutive frames
are strongly correlated). Report with each number the bootstrap interval over segments
(`--bootstrap`, 95%, 1000 resamples, percentile). To compare two trackers, evaluate both on
the **same** segments and bootstrap the difference (same resampled segment indices for both),
and call an improvement real only if the interval of the difference excludes zero. With 6
segments per clip and 3 clips, expect wide intervals on counts such as `id_transfers`; that
is information, not a defect. Also report the numbers per segment, so one unusual segment
is visible. Fixed seeds are recorded. Do not tune thresholds (`max_distance_m`, `min_frames`)
on the same segments used to compare trackers; fix them before looking at results.

**What would change the protocol.** If the real inter-annotator IDF1 is high (above 0.98)
and the intervals still do not separate the candidates, add segments of the `random`
stratum before adding clips; if annotators disagree mostly about who is the referee
or about hidden people, fix the written instructions first.

## 5. Status

- The module, its tests and the TrackEval comparison are finished.
- No real identity ground truth exists yet. The full ground truth is to come from the
  identities mode of the marking tool (TA-166, phase 3), which should write the format above.
- The run on `ta130/kaggle-run` in `~/.taticanalytics/outputs/ta151/relatorio.md` treats one
  tracking as if it were the ground truth. It proves the program runs; its numbers are not
  an evaluation of anything.
