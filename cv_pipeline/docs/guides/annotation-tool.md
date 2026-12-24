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

Future modes can reuse frame reading, display transforms, source fingerprints, and atomic
persistence. Each new mode will need its own annotation model, session validation and version
compatibility, controls, and output schema.
