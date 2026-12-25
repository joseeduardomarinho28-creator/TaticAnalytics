# Ball annotation tool

From the repository root, run the following with the pipeline dependencies installed for
Python 3.12.

```powershell
cd cv_pipeline
py -3.12 -m src.annotation_tool.app
```

On systems without the Windows Python launcher, use `python3.12 -m src.annotation_tool.app`.

## Marking frames

Use **Arquivo** to open a video or a folder of images. The folder reader uses supported images
directly inside the folder, in natural filename order. All frames must have the same dimensions.
The tool saves a sibling file named `<source name>.marcacao.json` when a source is opened.
Open the same source again or choose **Retomar sessão…** to resume. If the default session
location is read-only, choose a writable location when prompted. An existing file is accepted only
if it is a session of the same source, and then it is resumed; any other file is refused and left as
it is. Open that session file through **Retomar sessão** the next time. If a source has moved and its original
path no longer exists, resuming prompts for the new location and checks the fingerprint.

- Press **A/D** or use the mouse side buttons to step backward or forward. Type a number to
  jump: for an image folder whose file names have numbers, it is the number of the file (the last
  one in the name, so 1730 opens `frame_001730.png`); otherwise it is the frame position, from 1.
- Press **W** for the next unmarked frame or **Q** for the next frame with multiple candidates.
  Both searches wrap and skip the current frame.
- Left-click to mark the ball as visible. A frame holds one point: clicking elsewhere replaces
  it, including every candidate of a frame marked earlier.
- Right-click to place the point and mark the ball as occluded, replacing any point.
- Click on an existing point (within 10 original-image pixels) to select it, shown in orange.
  This changes nothing on the frame. **Delete** removes the selected point; removing the last one
  leaves the frame unmarked. The point you just placed is already selected.
- Use Shift + left-click to add another candidate. It keeps the frame's visibility, except that
  an absent frame becomes visible. Near an existing point it only selects that point.
- Clicks use the original frame coordinates at every zoom level.
- Only one point or mask is selected at a time. Changing frame or mask mode clears the selection.
  **Ctrl + Delete** does nothing, and right-click is ignored while Ctrl is held or during a pan.
- Moving the mouse over the image gives it the keyboard focus, except while the frame number or
  **Quadros** field has it: then the keys keep going into the field. To leave a field, press
  **Enter**, press **Tab**, or click on the image (which also marks, as any click does). After
  **Enter**, **A/D** and the other keys work at once. A jump that fails keeps the field focused.
- Press **1/2/3/4** for visible, blurred, occluded, or absent. Visibility applies to the
  whole frame. Absent clears its candidates. A visible frame with zero candidates is unmarked.
- Scroll to zoom from 1x through 8x around the cursor. Use the arrow keys, middle-button drag,
  or Ctrl + left drag to pan. Each arrow press moves the view a fifth of the visible area in the
  direction of the arrow. Press **R** to reset the view.
- Press **M** to toggle mask drawing. Set the duration in **Quadros** and drag a rectangle.
  The duration is limited to the remaining frames. Click an existing mask to select it.
  Drag it to move it from the current frame through the end of its interval. **Delete** (in mask
  mode) or **Remover máscara** removes the selected mask on the current frame only. Right-click
  does nothing in mask mode.
- Set the optional identifier in **Arquivo > Identificar marcador** to distinguish annotations
  from different people.
- Use **Exportar CSV…** or **Exportar JSON…** to save ball ground truth. Export runs in the
  background on a snapshot of the current annotations.
- Use **Exportar TrackNet V2/V3…** to export one or more sessions as a TrackNet V2 (`frames_out`,
  `labels`, `gts`) or TrackNet V3 (`data/<split>/matchN/{video,csv}`) dataset split by match into
  `train`, `val`, and `test`, with active masks painted on the exported frames. The destination must
  be a new folder that does not exist yet, outside the repository; the tree is staged in a sibling
  temporary folder and published in a single rename without deleting existing data or following
  symbolic links.
  Duplicate sessions or media are refused to prevent leakage across splits, and unconfirmed
  predicted annotations (`origin: "predicted"`) are rejected rather than exported as ground truth or
  absent frames. In TrackNet V3, `val` also includes per-frame PNGs and an RGB `median.npz`
  (requiring uniform dimensions within each `val` match).

Changed from earlier versions: a left click used to add a candidate, and a right click used to
remove the nearest one. A left click now also resets the visibility to visible, so press
**2** (blurred) after placing the point. Sessions saved earlier load unchanged. The arrow keys
used to move the image instead of the view.

Up to 40 of the last frames read stay in memory, so stepping back over them needs no decoding. At
1920 x 1080 the 40 frames take about 332 MB, which is also the limit: larger frames keep
fewer, 10 at 3840 x 2160. A video or image whose single frame passes the limit (above about
83 million pixels, such as 9200 x 9200) is refused when it is opened or reached.

Autosave coalesces rapid changes and atomically writes snapshots on a background worker.
Opening another source or closing the window flushes the latest changes.

The status bar reports elapsed time as `(frame - 1) / FPS` for video and shows a dash for image
folders. Video time uses the FPS reported by OpenCV, so it is approximate for variable-rate video.

Frame N of a video is always the N-th frame decoded from the start, the numbering of the pipeline.
OpenCV seeks by an estimated position, which in variable-rate video lands on another frame, so the
tool compares every frame it goes back to with a checksum recorded on the first read. The first jump
over a stretch not read yet reads all of it (about 5 s per 1000 frames at 1920 x 1200), and the
window waits; later jumps take about 0.1 s. Reading ends at the first frame that cannot be decoded,
as in the pipeline: opening a later one shows an error with the number of frames read. If the video
file changes while open, the tool refuses to read on; open the video again.
While the current frame cannot be read, the window shows the reason in place of the image and no
click, key or button changes the marks. What was marked before stays saved.

Versions before TA-245 could show another frame after a jump, a step back or a resumed session in
variable-rate video. Review the points marked with them: they stay at the recorded frame number.

## Lists of videos and folders

**Arquivo > Abrir lista de vídeos ou pastas…** takes a folder and shows on the left its videos and
image folders, including those one level down (`match/clip`), up to 1,000. Click one to open it.
**D** on the last frame opens the next item at its first frame, and **A** on the first frame opens
the previous one at its last frame; the mouse side buttons do the same. Each item keeps its own
session file, created when it is opened. A source that is not in the list stops at its ends.

## Predicted points

Open the video or image folder, then choose **Arquivo > Carregar pontos previstos (CSV)…** to
check a model's points. The header selects one of two formats:

- `frame,x,y`, with the first frame as 1. Other columns are ignored, so an export of this tool is
  accepted (only positions are read). A row with empty `x` and `y` has no point.
- `Frame,Visibility,X,Y` (TrackNet), with the first frame as **0**. Visibility 0 has no point and
  1 to 3 have one.

Frame numbers are positions in the source, not file numbers. Coordinates are original pixels and
decimals are cut off. The whole file is refused, with the line, if it has a repeated frame, a frame
or point outside the source, or a bad value. Limits: UTF-8, 16 MB, and 500,000 rows.

A predicted point is drawn in magenta and labelled **previsto**. It only goes to frames without a
mark: manual marks, including absent ones, are never replaced, while unconfirmed predictions are
replaced by the newly loaded ones. **P** finds the next predicted frame. It becomes manual when you:

- press **1** to confirm it where it is (**2** and **3** also confirm, with that visibility);
- click where the ball is, even right next to the point, or right-click there if it is occluded;
- press **4** (there is no ball) or delete it.

Shift + click on another spot adds no candidate to a predicted frame: confirm or move the point
first. The Gaussian preview protects predicted frames from clicks too. Until confirmed, the point
has `origin: "predicted"` in the session. A point without `origin` is manual.

Predicted points are not ground truth, so **Exportar CSV…** and **Exportar JSON…** leave them out:
such a frame is exported as unmarked, and the message at the end says how many were left out.

## Gaussian preview

Press **G**, or tick **Gaussiana [G]**, to see the Gaussian label around the frame's points. It
follows zoom and pan, and covers visible, blurred, and occluded points. **Sigma** (1 to 20,
default 4) is in pixels of the 640 x 360 label, as in TracknetAnnotV2. The preview blends the
whole frame half and half with the JET colour map. It is display only: it is not saved in the
session or exported, and it starts off each time the tool opens. Only the first 8 points of a
frame get a spot, which bounds the cost of computing the preview. The crosses are still drawn for
every point, so a session with very many points still slows the window.

While the preview is on, a frame that already has a point ignores left, right, and Shift clicks,
and the status bar says so. Frames without a point can be marked once. **Delete**, **1/2/3/4**,
and masks work as usual. Press **G** again to change a point.

TracknetAnnotV2 also previews its visibility 0 (occluded) points, but writes a black label for
them when it exports. TrackNet V2 export in this tool follows the same rule (writing a black
640 x 360 heatmap for occluded and absent frames), while CSV/JSON ground-truth export writes
coordinates and `visibility` without heatmaps.

## File formats

All files use UTF-8. Frame numbers start at 1. Pixel coordinates are integers from the top-left
of the original decoded frame. The mask rectangle covers the half-open pixel area
`[x, x + width) × [y, y + height)` and applies to frames
`[start_frame, start_frame + duration)`. The duration includes its starting frame.

### Session JSON, version 1

- `version` is `1`.
- `source` contains `kind` (`video` or `images`), absolute `path`, lowercase `sha256`,
  `width`, `height`, and `frame_count`. A video fingerprint hashes the file bytes.
  An image folder fingerprint hashes the ordered concatenation of each UTF-8 filename,
  a NUL byte, and the raw 32-byte SHA-256 digest of the corresponding image bytes.
- `current_frame` is the last opened frame. Optional `annotator` stores the marker identifier.
  Older sessions default to an empty string.
- `annotations.ball` maps frame numbers (JSON object keys) to records with
  `candidates` (an array of `[x, y]` pairs, in marking order), `visibility` (`visible`,
  `blurred`, `occluded`, or `absent`), and `origin` (`manual` or `predicted`; a record without it
  is manual). Versions without predicted points refuse a session that has them.
- `masks` contains rectangles with `id`, `start_frame`, `duration`, `x`, `y`, `width`, and
  `height`. An ID is unique within the saved list.

### Ground truth JSON and CSV

JSON contains `version`, `source`, `rows`, and a top-level `masks` list in the session mask
format. The header also includes the optional marker identifier `annotator` (null if unset),
`clip_id` (the source SHA-256, stable across paths), and `created_at` (UTC export timestamp).
Each row has `frame`, `x`, `y`, and `visibility`. Each candidate gets its own row, ordered
by frame and then by marking order. An annotated frame with zero candidates gets
one row with null coordinates. Unmarked frames and unconfirmed predicted points have no rows.

CSV has columns `frame,x,y,visibility,masks,annotator,clip_id,created_at`. It repeats the
export metadata on each row, uses empty cells for nulls, and stores a JSON array
in the `masks` cell containing the masks active on that frame. This array repeats for each
candidate on the frame. A mask-only frame gets one row with empty `x`, `y`, and
`visibility` cells. Unmarked frames with no active masks are omitted.

## Identity mode (TA-226)

A separate window to mark which tracker IDs are the same person, over a run that already exists.
It writes the ground truth of [identity evaluation](identity-evaluation.md), **conditioned** on what that
run observed. To mark without tracker output, use the [independent mode](#independent-mode-ta-244). Ball marking and its
session files are not touched: this mode saves to `<video name>.identidades.json`.

### Opening a run

```powershell
cd cv_pipeline
$out = "$env:USERPROFILE\.taticanalytics\outputs"

# Norway x France, 1,767 frames (start with this one)
py -3.12 -m src.annotation_tool.identity_app `
  --video "$env:USERPROFILE\Downloads\noruega-franca-60s.mp4" `
  --tracking "$out\noruega\colab\analise\base"

# teste_partida, 1,248 frames
py -3.12 -m src.annotation_tool.identity_app `
  --video "$env:USERPROFILE\Downloads\teste_partida.mp4" `
  --tracking "$out\ta130\kaggle-run\agnostic" `
  --boxes "$out\ta130\gta\ligacao\boxes.json" `
  --calibration "$env:USERPROFILE\.taticanalytics\camera_motion\teste_partida\camera_calibration.json"
```

Without arguments, the window asks for the video and the run folder. To continue later, repeat the
command or use **Retomar sessão…**. A run needs:

- `work/checkpoint_meta.json` and `work/batches/batch_*.json`, written by the pipeline: tracker IDs
  and positions in metres.
- The boxes in pixels, as `{"<frame>": {"<tracker ID>": [x1, y1, x2, y2]}}`, in one file or in a
  folder of files. `boxes/` and `boxes.json` inside the run folder are found automatically.
- The `camera_calibration.json` used by the run, identified by its SHA-256. It is found
  automatically in `work/camera_motion/`; otherwise pass `--calibration` or choose it in the window.

**The pipeline does not write the boxes.** The files above came from separate analyses, so a new
run cannot be opened until its boxes are saved too. Runs checked on 2026-12-24:

| Run under `~/.taticanalytics/outputs` | Boxes | Frames with positions |
| --- | --- | --- |
| `noruega/colab/analise/base` | `boxes/` in the run | 1,767 of 1,767 |
| `ta130/kaggle-run/agnostic` | `ta130/gta/ligacao/boxes.json` | 1,248 of 1,248 |
| `noruega/analise/base`, `noruega/analise/match09` | `boxes/` in the run | 618 of 1,767 in `base`; avoid both |

The video and the run must have the same SHA-256, and every person position must have a box of the
same frame and ID. An equal number is not enough, because boxes of another run may use it for
someone else. So every box is checked against the position: its foot, through the calibration, must
land within 1.5 m, and no two people of a frame may fit better with their boxes exchanged. A run
that fails is refused. This is a test of geometric consistency, not a proof of identity: boxes of
another run that fit the positions as well would pass. The calibration must also name the same video
as the run. On 2026-12-24 all 67,277 boxes of the two usable runs passed, with a largest
error of 1.09 m.

The files are treated as untrusted. Limits: 32 MB and 2 million JSON elements per file, 256 MB and
2,000 files per run, 500,000 boxes, 200 IDs per frame, and 1,000 segments per session. Repeated JSON
keys, a `calibrated` that is not `true` or `false`, and symbolic links or junctions inside the run
folder are refused. Boxes or a calibration behind a link are not found automatically: choose the
original file.

When a session is resumed, the contents must match its fingerprint before they are parsed. The paths
stored in it are followed only on a drive of this computer and without links on the way. For a
network path, a mapped network drive, or a link, the window asks you to choose the video or folder.
On Linux and macOS a mounted network folder looks like any other and is not detected.

The IDs on screen are those of `work/batches`. `tracking.json` numbers people
differently; the evaluator matches by position, so this does not matter.

### Marking

1. Go to the first frame of the segment and press **I**. Go to the last one, choose the stratum
   (**Sorteado** is `random`, **Difícil** is `hard`), and press **F**. The protocol in the
   evaluation guide uses frames `150k + 1` to `150k + 120`; the window asks before creating any
   other `random` or `hard` segment. Segments cannot overlap or include a frame without calibration
   or people: see [windows that cannot be marked](#windows-that-cannot-be-marked).
2. Press **W** to select the next unmarked box, in yellow, and **N** to say it is a new person
   (`P01`, `P02`...). That person becomes the active one, in blue.
3. When a person comes back under another ID, click a box of that person to make them active, go to
   the new ID, and **Shift + click** it (or select it and press **E**).
4. When an ID moves to someone else, go to the first frame in which it is on the other person,
   select it, and press **S**. The mark before that frame stays; the rest becomes unmarked. **J**
   undoes the split: the mark before it extends to the rest. If the rest has another mark, **J**
   asks before discarding it.
5. Press **X** for a box that is not a person on the pitch, or that repeats someone already boxed.
6. Watch the whole segment with **A/D**: a wrong ID change is only found by looking.

A click only selects. A marked ID is never overwritten: press **Delete** first, which removes the
mark of the selected ID. Changing frame clears the selection but keeps the active person. The same
person cannot be on two IDs in one frame. Navigation, zoom, text fields, and
**Ctrl + Delete** work as in ball mode. **Excluir trecho** asks before removing the marks.

In both modes, a session can be open in only one window of this computer; the second one is
refused, also when it opens the session through a symbolic link. This does not cover windows of a
version without this check, or another computer.

Use **Arquivo > Semente do sorteio…** to record the seed used to draw the `random` segments.

### Windows that cannot be marked

A protocol window may have a frame that this mode cannot mark: no calibration, or no people in the
run. The rule for such a window:

- Do not shorten it, move it, split it, or draw another in its place. Any of these would favour
  easy stretches.
- Record it as excluded: when **F** finds such a frame in a protocol window with a stratum, the window
  offers to do it. The record has the frames, stratum, first bad frame, and reason, and goes to the
  exported file and to every result.
- Check all chosen windows before marking the first one, and before seeing any metric.
- Report the exclusions with the results, as "N of M windows". Results then speak only for windows
  that could be marked. Fewer than 2 `random` or 1 `hard` window in a clip is below the minimum of
  the protocol, and the clip is not used.

A calibration failure does not depend on the tracker being compared. **A frame without people does**:
excluding it hides a failure of the marked tracker, so list those windows separately.

### Exporting

**Exportar gabarito…** writes the finished segments (no yellow left) to two files. Neither can
replace a session (of any mode or name), the video, or a file of the run. If one of them cannot be
written, the previous two stay. If another window is writing to the same files, the export is refused: try again.

- `<name>.json`, read by the evaluator with no conversion:

  ```powershell
  py -3.12 src/identity_metrics.py --gt gabarito.json `
    --tracking "$out\noruega\colab\analise\base\tracking.json" --output metricas.json
  ```

- `<name>.pares.json`, in the format of the TA-130 marking page. `pedacos` has one item for each
  piece of ID (`id`, `f0`, `f1`, `pessoa`, with `"x"` for not a person). `perguntas` has one pair
  for each ID change or return after a loss: `ids_antes` in frame `antes`, `ids_depois` in frame
  `depois`, and in `respostas` the letter of the matching item of `ids_antes`. The answer is `outro`
  when an ID moves to a person not seen before in the segment. `choques` is empty. When an ID goes
  from a person to `"x"` and then to someone new, there is no pair: the box before is not a person.
  If the same person comes back after the `"x"`, there is a normal pair across it. This suits the
  TA-130 evaluator, which skips `"x"` pieces and `outro` answers.

### Limits of this ground truth

- **It holds only people the marked tracker observed.** No position is made up. `untracked_gaps`
  lists only the frames a person is missing **between two observations** in the segment. Misses
  before the first observation, after the last one, or of someone never observed are not listed
  anywhere, so an empty list does not mean that nobody was missed.
- **Detection numbers are biased.** Real misses of the marked tracker are absent and do not count
  as `FN`, so its `DetA`, HOTA, and IDF1 may be inflated. Another tracker that correctly finds a
  person missing here may get a false positive for it.
- **Identity numbers may be biased in either direction.** `IDSW`, `id_transfers`,
  `false_merge_ids`, and `extra_ids` are counted only over the people and frames present here. What
  happens in the missing ones, often the hardest, is not seen for any tracker.
- **Filling the gaps with interpolated `occluded` positions does not fix this.** Occluded people
  are not scored: the misses still do not count, and a prediction near an interpolated position is
  ignored, right or wrong. Misses that are not listed would stay as they are.

- Compare only trackings made with the same calibration (`calibration_sha256`).
- The second annotator of the agreement study must not see tracker output: use the
  [independent mode](#independent-mode-ta-244) for that step.

### How results are conditioned

This ground truth cannot say whether an unmatched prediction is a false detection or a person the
marked tracker missed. The exported file fixes what the evaluator does, before any candidate runs:

- **Unmatched predictions are ignored.** In each frame, predictions are matched one to one with the
  people of the ground truth, up to 2.5 m. The rest are left out for every tracker.
- **False and duplicate detections stop counting as errors in this mode.** `FP` is always 0. A tracker
  that invents people is not penalised, so compare the number of **ignored predictions** between
  candidates. The summary shows it first, and the report has it as `excluded_predictions`.
- HOTA, DetA, IDF1, and MOTA are not general quality. HOTA needs a pair within 2.5 m even at its
  loosest thresholds.
- Windows that cannot be marked and segments left unfinished are listed in the file and in the
  results.

The evaluator refuses another `--max-distance-m`, `--id-similarity`, `--similarity`, or
`--entity-types` with this file. The report has the SHA-256 of the ground truth: compare candidates
only when it is the same. The tool cannot check when a candidate was run, so export once, before
running any of them.

### Session JSON, version 1

`kind` is `tatic-identity-session`. `tracking` has the paths of the run, the boxes, and the
calibration, and one SHA-256 of the contents of the run and boxes; a changed run is refused.
`segments` has `id`, `start`, `end`, and `stratum`. `marks` has, for each `segment` and `track_id`,
the `pieces` with their `start` frame and `person` (`null` when unmarked).

`mode` is `conditioned`. A session without it comes from before the independent option and opens as
conditioned. `excluded_windows` has the windows that cannot be marked.

Sessions written by the first version of PR #406 (commit `f81ebb4`, never merged) have no
calibration path and are refused. Mark them again.

## Independent mode (TA-244)

Mark by hand who is on the pitch and where, **without seeing any tracker output**: no boxes, IDs,
positions, or suggestions. Use it to compare detection and identity in full. It costs far more
marking than the identity mode. [Design](../research/ta244-identity-ground-truth.md).

| | Independent mode | Identity mode |
| --- | --- | --- |
| Holds | everyone the annotator saw | only people the marked tracker observed |
| Frames | one in every N | all |
| Missed people and false detections | count | do not count |
| Good for | comparing trackers in full; the second annotator | identity among observed people, at a low cost |

The session records which option it is. One never opens as the other, and there is no conversion.

### Opening

```powershell
cd cv_pipeline
py -3.12 -m src.annotation_tool.independent_app `
  --video "$env:USERPROFILE\Downloads\teste_partida.mp4" `
  --calibration "$env:USERPROFILE\.taticanalytics\camera_motion\teste_partida\camera_calibration.json"
```

Only the video and its `camera_calibration.json` are read. The calibration must name the same video
and image size, and must be the one used by the trackings to be compared. The session is saved to
`<video name>.independente.json`. The tool cannot know what the annotator saw elsewhere: do not look
at an annotated video or at the identity mode of the same clip before marking.

### Marking

1. Choose **Arquivo > Intervalo entre amostras…**. The default is 10 frames. It is fixed after the
   first segment. For a 120-frame window with 22 people, that is about 264 clicks; 15 frames gives
   176, and 5 gives 528. For the agreement study, use an interval that divides the frame rate
   (at 30 fps: 1, 2, 3, 5, 6, 10, 15, or 30).
2. Create the segment with **I** and **F**, as in the identity mode.
3. Click where a person touches the ground. The window goes to the next sample: click the same person
   again. After the last sample it returns to the first one, and a click on someone else starts a new
   person. A dashed grey circle shows **your own** previous mark of that person, moved with the
   camera. It is a reference and is never saved.
4. When the person is not a plain click:

   | Action | Meaning |
   | --- | --- |
   | Right click | On the pitch but hidden: estimated position, not scored |
   | **X** | Absent in this sample (off the pitch or out of view) |
   | **Z** | Absent in every sample still without an answer |
   | **Delete** | Remove the mark in this sample |
   | **N** | Stop with this person; the next click is a new one |
   | Click on a mark with nobody active | Continue with that person; a new click corrects the mark |

5. For someone who enters later, go to the sample where they appear and click. The window first
   asks for the later samples and then for the earlier ones; press **Z** there.
6. Use **A/D** to look at the frames between samples when two people cross, **Q/E** to change sample,
   and **W** to find a missing answer.
7. Press **C** to declare that everyone is marked in every sample. Only checked segments are exported,
   and any change removes the check.

If someone on the pitch is hidden and their position cannot be estimated, do not guess: leave the
segment unchecked. The export then lists it as unfinished.

A click more than 2 m outside the pitch is refused; up to 2 m it is moved to the line, as the pipeline
does by default. The [rule for windows that cannot be marked](#windows-that-cannot-be-marked) also
applies: every frame needs calibration, not only the samples, so the interval does not decide which
windows are used.

### Exporting and limits

**Exportar gabarito…** writes one file, read by `identity_metrics.py` with no conversion. There is no
pairs file, because there are no tracker IDs.

- Only the samples are written and scored. Nothing is interpolated.
- An ID change that is undone between two samples is not seen, and `Frag` counts losses only at the
  samples. Compare results only when they have the same interval.
- Positions carry the error of the click and of the calibration, about the same for every tracker.
- Compare only trackings made with the same calibration (`calibration_sha256`).

### Session JSON, version 1

`kind` is `tatic-independent-session` and `mode` is `independent`. `calibration` has the path and
SHA-256. `sample_step` is the interval. `marks` has `frame`, `person`, `state` (`visible`, `occluded`,
or `absent`), and `point`, the pixel of the feet (`null` when absent). `confirmed` lists the checked
segments. The limit is 100,000 marks.
