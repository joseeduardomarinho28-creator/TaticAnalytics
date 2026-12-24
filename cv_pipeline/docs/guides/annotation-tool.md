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
location is read-only, choose a writable location when prompted. Open that session file
through **Retomar sessão** the next time. If a source has moved and its original
path no longer exists, resuming prompts for the new location and checks the fingerprint.

- Press **A/D** or use the mouse side buttons to step backward or forward. Enter a 1-based
  frame number to jump.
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
  or Ctrl + left drag to pan. Press **R** to reset the view.
- Press **M** to toggle mask drawing. Set the duration in **Quadros** and drag a rectangle.
  The duration is limited to the remaining frames. Click an existing mask to select it.
  Drag it to move it from the current frame through the end of its interval. **Delete** (in mask
  mode) or **Remover máscara** removes the selected mask on the current frame only. Right-click
  does nothing in mask mode.
- Set the optional identifier in **Arquivo > Identificar marcador** to distinguish annotations
  from different people.
- Use **Exportar CSV…** or **Exportar JSON…** to save ball ground truth. Export runs in the
  background on a snapshot of the current annotations.

Changed from earlier versions: a left click used to add a candidate, and a right click used to
remove the nearest one. A left click now also resets the visibility to visible, so press
**2** (blurred) after placing the point. Sessions saved earlier load unchanged.

Autosave coalesces rapid changes and atomically writes snapshots on a background worker.
Opening another source or closing the window flushes the latest changes.

The status bar reports elapsed time as `(frame - 1) / FPS` for video and shows a dash for image
folders. Video time uses the FPS reported by OpenCV, so it is approximate for variable-rate video.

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
  `blurred`, `occluded`, or `absent`), and `origin` (`manual`).
- `masks` contains rectangles with `id`, `start_frame`, `duration`, `x`, `y`, `width`, and
  `height`. An ID is unique within the saved list.

### Ground truth JSON and CSV

JSON contains `version`, `source`, `rows`, and a top-level `masks` list in the session mask
format. The header also includes the optional marker identifier `annotator` (null if unset),
`clip_id` (the source SHA-256, stable across paths), and `created_at` (UTC export timestamp).
Each row has `frame`, `x`, `y`, and `visibility`. Each candidate gets its own row, ordered
by frame and then by marking order. An annotated frame with zero candidates gets
one row with null coordinates. Unmarked frames have no rows.

CSV has columns `frame,x,y,visibility,masks,annotator,clip_id,created_at`. It repeats the
export metadata on each row, uses empty cells for nulls, and stores a JSON array
in the `masks` cell containing the masks active on that frame. This array repeats for each
candidate on the frame. A mask-only frame gets one row with empty `x`, `y`, and
`visibility` cells. Unmarked frames with no active masks are omitted.

## Identity mode (TA-226)

A separate window to mark which tracker IDs are the same person, over a run that already exists.
It writes the ground truth of [identity evaluation](identity-evaluation.md). Ball marking and its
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
  --boxes "$out\ta130\gta\ligacao\boxes.json"
```

Without arguments, the window asks for the video and the run folder. To continue later, repeat the
command or use **Retomar sessão…**. A run needs:

- `work/checkpoint_meta.json` and `work/batches/batch_*.json`, written by the pipeline: tracker IDs
  and positions in metres.
- The boxes in pixels, as `{"<frame>": {"<tracker ID>": [x1, y1, x2, y2]}}`, in one file or in a
  folder of files. `boxes/` and `boxes.json` inside the run folder are found automatically.

**The pipeline does not write the boxes.** The files above came from separate analyses, so a new
run cannot be opened until its boxes are saved too. Runs checked on 2026-12-24:

| Run under `~/.taticanalytics/outputs` | Boxes | Frames with positions |
| --- | --- | --- |
| `noruega/colab/analise/base` | `boxes/` in the run | 1,767 of 1,767 |
| `ta130/kaggle-run/agnostic` | `ta130/gta/ligacao/boxes.json` | 1,248 of 1,248 |
| `noruega/analise/base`, `noruega/analise/match09` | `boxes/` in the run | 618 of 1,767 in `base`; avoid both |

The video and the run must have the same SHA-256, and every person position must have a box of the
same frame and ID. The IDs on screen are those of `work/batches`. `tracking.json` numbers people
differently; the evaluator matches by position, so this does not matter.

### Marking

1. Go to the first frame of the segment and press **I**. Go to the last one, choose the stratum
   (**Sorteado** is `random`, **Difícil** is `hard`), and press **F**. The protocol in the
   evaluation guide uses frames `150k + 1` to `150k + 120`. Segments cannot overlap or include a
   frame without calibration or people.
2. Press **W** to select the next unmarked box, in yellow, and **N** to say it is a new person
   (`P01`, `P02`...). That person becomes the active one, in blue.
3. When a person comes back under another ID, click a box of that person to make them active, go to
   the new ID, and **Shift + click** it (or select it and press **E**).
4. When an ID moves to someone else, go to the first frame in which it is on the other person,
   select it, and press **S**. The mark before that frame stays; the rest becomes unmarked. **J**
   undoes the split.
5. Press **X** for a box that is not a person on the pitch, or that repeats someone already boxed.
6. Watch the whole segment with **A/D**: a wrong ID change is only found by looking.

A click only selects. A marked ID is never overwritten: press **Delete** first, which removes the
mark of the selected ID. Changing frame clears the selection but keeps the active person. The same
person cannot be on two IDs in one frame. Navigation, zoom, text fields, and
**Ctrl + Delete** work as in ball mode. **Excluir trecho** asks before removing the marks.

Use **Arquivo > Semente do sorteio…** to record the seed used to draw the `random` segments.

### Exporting

**Exportar gabarito…** writes the finished segments (no yellow left) to two files:

- `<name>.json`, read by the evaluator with no conversion:

  ```powershell
  py -3.12 src/identity_metrics.py --gt gabarito.json `
    --tracking "$out\noruega\colab\analise\base\tracking.json" --output metricas.json
  ```

- `<name>.pares.json`, in the format of the TA-130 marking page. `pedacos` has one item for each
  piece of ID (`id`, `f0`, `f1`, `pessoa`, with `"x"` for not a person). `perguntas` has one pair
  for each ID change or return after a loss: `ids_antes` in frame `antes`, `ids_depois` in frame
  `depois`, and in `respostas` the letter of the matching item of `ids_antes`. The answer is `outro`
  when an ID moves to a person not seen before in the segment. `choques` is empty.

### Limits of this ground truth

- **It holds only people the tracker observed.** Frames in which a person was lost are left out
  and listed in `untracked_gaps`; no position is made up. People never detected do not appear at
  all. So detection numbers (`DetA`, `FN`, and through them HOTA and IDF1) favour the marked
  tracker, and a better tracker that finds the lost person gets a false positive there. `IDSW`,
  `id_transfers`, `false_merge_ids`, and `extra_ids` are less affected.
- Compare only trackings made with the same calibration (`calibration_sha256`).
- The second annotator of the agreement study must not see tracker output, so this mode does not
  serve for that step.

### Session JSON, version 1

`kind` is `tatic-identity-session`. `tracking` has the paths of the run and of the boxes and one
SHA-256 of their contents; a changed run is refused. `segments` has `id`, `start`, `end`, and
`stratum`. `marks` has, for each `segment` and `track_id`, the `pieces` with their `start` frame
and `person` (`null` when unmarked).
