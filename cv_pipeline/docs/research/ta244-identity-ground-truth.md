# Two kinds of identity ground truth (TA-244)

Design of the two options of the annotation tool. Both stay available, and the person marking
chooses. Usage: [annotation tool](../guides/annotation-tool.md). Format and metrics:
[identity evaluation](../guides/identity-evaluation.md).

| | Independent | Conditioned |
| --- | --- | --- |
| Question it answers | Does the tracker find everyone, and keep their identity? | Among the people the marked tracker saw, is identity kept? |
| The window opens | video and camera calibration | video, calibration, and a tracking run with boxes |
| Session | `<video>.independente.json`, `kind` `tatic-independent-session` | `<video>.identidades.json`, `kind` `tatic-identity-session` |
| Frames | one in every N, declared | all |

## Session and mode

Each option has its own window, file suffix, and `kind`, and records `mode`. Neither window opens the
session of the other. An identity session without `mode` comes from before this change and is
conditioned. There is no conversion command.

## Independent marking

- **Position.** One click on the point where the person touches the ground. The session keeps the
  pixel. The export converts it with the same functions as the pipeline: lens, per-frame homography,
  and the pitch border rule of the exporter (up to 2 m outside is moved to the line; farther is
  refused when clicking).
- **Identity.** One person at a time across the samples of the segment. Each click goes to the next
  sample, and after the last one a click on someone else starts a new person. So a person seen in
  every sample costs one click per sample and no key. The mark that the annotator made for that
  person in the previous sample is drawn as a reference. It is never saved as a position.
- **Presence.** In each sample every person is visible, occluded (estimated position, not scored), or
  absent. Nothing is assumed: a sample without an answer is pending. The segment is exported only
  after the annotator confirms that nobody is missing.
- **Sampling.** `sample_step` belongs to the session and is fixed once there is a segment. The samples
  are `start, start + N, ...`. Only they are exported, and only they are scored. Nothing is
  interpolated. The default is 10 frames. `min_frames` stays in video frames and is converted to
  samples; counting five samples instead would hide almost every merge in a 120-frame window.
- **Matching.** Nothing new: distance in metres, one to one, as for any ground truth. The marked
  labels do not need to correspond to tracker IDs.

## Conditioned evaluation

The exported file carries the exclusions, and the evaluator applies them without options to change
them. The report has the SHA-256 of the file, so two results can be checked to share the same rule.

- **Windows.** A protocol window with a frame without calibration or people is recorded as excluded,
  with the first bad frame and the reason. Unfinished segments are listed too.
- **People.** None is removed. Someone never observed is unknown and cannot be listed.
- **Predictions.** Those left over after a one-to-one matching within 2.5 m are ignored, and their
  number is shown first in the summary. A leftover may be a false detection or a person the marked
  tracker missed, and the file cannot tell. False and duplicate detections therefore stop counting as
  errors. Alternatives rejected: ignoring only predictions more than 5 m from everyone (people missed
  in a crowd would be false positives of the candidate) and keeping all of them as false positives
  (it favours the marked tracker).

## Declaring the condition

The evaluator writes the mode and its limits in the report, in every stratum and segment, and in the
printed summary. A file without a mode is reported as undeclared. A file exported by the first
version of the identity mode has a tracking but no mode: it is refused and must be exported again.
