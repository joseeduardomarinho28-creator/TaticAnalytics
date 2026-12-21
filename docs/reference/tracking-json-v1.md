# Tracking JSON v1 contract

> **Notice:** the [Tracking JSON v2 contract](tracking-json-v2.md) is frozen (TA-198). The Python validator supports both versions (TA-200). The exporter still produces v1, and the Java reader still reads v1.

The Python pipeline and Java analytics exchange tracking data using this contract. [Bundled sample](../../tracking_sample.json) · [Java ingestion and producer export rules](../README.md#input-data)


The v1 agreement (TA-50) was proposed on September 24, 2026 and finalized in the September 26, 2026 review. The file must be written as **UTF-8 without a BOM** and has no explicit version field: v1 is implied by the fixed structure below. The root contains exactly `match_info` and `frames`, and each object contains only the fields in the table. Adding or changing fields (such as `confidence` or a version field) requires a new agreement between the CV and Java teams and a new contract version.

## Format agreement (TA-50)

| Field | JSON type | Required | Unit | Rule |
| --- | --- | --- | --- | --- |
| `match_info` | Object | Yes | — | Metadata about the source video, kept for auditing. The Java calculations use the frame timestamps. |
| `match_info.video_name` | String | Yes | — | Video name. Must be non-empty text. |
| `match_info.frame_rate` | Number | Yes | Frames per second (fps) | Finite and greater than zero. |
| `match_info.resolution` | Object | Yes | — | Resolution of the source video. |
| `match_info.resolution.width`, `match_info.resolution.height` | Integer | Yes, both | Pixels | Positive width and height. |
| `frames` | Array of objects | Yes | — | At least one item, in decoding order. |
| `frames[].frame_id` | Integer | Yes | — | Starts at `1` and increases by one, with no gaps. |
| `frames[].timestamp` | Number | Yes | Seconds | Finite and strictly increasing, counted from the start of the exported file or clip (relative to frame `1`, even for clips cut from a longer video). Use `frame_id / frame_rate` rounded to three decimal places. |
| `frames[].entities` | Array of objects | Yes | — | Up to 22 players and at most one ball per frame. Referees are optional and the agreement defines no maximum. Use `[]` when the frame is empty. |
| `entities[].id` | Integer | Yes | — | Unique within a frame across all types, and bound to a single `type` across the entire file. Ball `0`, players `>= 1` (producer emits dense IDs in `1..999_999`, TA-125), and referees `>= 1000` in legacy v1 files (producer emits dense IDs from `1_000_000` upward, TA-125). For interoperability with Java (`Integer`), it must fit in a signed 32-bit integer (up to `2147483647`). |
| `entities[].type` | String | Yes | — | `ball`, `player`, or `referee`, in lowercase. Goalkeepers use `player`. |
| `entities[].team_id` | Integer or `null` | Yes, including when `null` | — | For players, the integer `1` or `2` — never `0` or `null`. Ball and referee use `null`. If the classifier uses classes `0`/`1`, the conversion to `1`/`2` must happen before the JSON is emitted (in the Python exporter, by explicitly enabling the zero-based option). |
| `entities[].x`, `entities[].y` | Number | Yes, both | Meters | Finite and rounded to two decimal places. `x` ranges from `0` to `105` and `y` from `0` to `68`, inclusive. |

**Coordinates and reference:** the pipeline converts pixels to meters on a 105 × 68 m pitch. The origin `(0, 0)` is the top-left corner of the pitch as seen from the main camera, placed on the sideline. `x` increases to the right along the length and `y` increases downward toward the sideline closest to the camera. The goal line `x = 0` is a geometric reference, independent of the team. For players, the feet point is used, at the bottom center of the detection box. The video resolution is only metadata. [Pitch calibration](../../cv_pipeline/README.md#pitch-calibration-ta-58)

**Frames, missing entities, and continuity:** process every frame of the clip, without sampling. If an entity is missing (because of occlusion, a detection failure, or leaving the frame), omit it from the frame and keep only the available observations, without repeating positions, estimating, or interpolating. In frames with no detections or no reliable calibration, keep `frame_id` and `timestamp` and write `"entities": []`. Distance and heatmap accumulate only across pairs of consecutive `IN_PLAY` frames in which the same player appears. Distance is approximate: positions are first smoothed with a centered 0.2 s moving average within each such run. Heatmaps use positive elapsed time. Player top speed uses the straight-line displacement over the shortest window of consecutive `IN_PLAY` observations of the same player that reaches 0.5 s from each starting frame, with a 1 ms rounding tolerance. Intervals adjacent to a missing-ball frame contribute no possession time. A short gap can preserve possession state under the configured tolerance. [Continuity rule](../README.md#frame-continuity-rule)

**ID stability:** under the invariant agreed in TA-50, the same `id` in consecutive frames represents the same physical object. For temporary occlusions, omit the entity in the missing frames; keep the `id` only if the tracker preserves the track when the entity reappears. Re-identification is outside v1: when the tracker loses the object (because of prolonged occlusion or leaving the frame), the object receives a new `id` on return and the metrics of the two tracks stay separate.

**Moving camera:** the origin and axes stay fixed on the pitch. Pans and zooms require assisted calibration at keyframes and an update of the transform between them. Players outside the frame are absent from the JSON, and the statistics cover the intervals in which each player was observed, with partial match coverage. [Calibration propagation (TA-109)](../../cv_pipeline/docs/research/camera-motion-ta109.md)

## Open gaps in the v1 agreement (TA-50)

The points below **have no settled rule in TA-50**. This documentation only records the current state without prescribing a contract change; any definition or behavior change requires its own alignment between the teams:

- **Speed limits (40 km/h for players and referees, 100 km/h for the ball):** the TA-50 agreement sets no speed ceiling. However, the current Python validator rejects movement between consecutive frames above 40 km/h for players and referees and above 100 km/h for the ball (TA-129; the ball limit is configurable with `export.max_ball_speed_kmh` in the pipeline and `--max-ball-speed-kmh` in the validator CLI), and the Python exporter blocks writing the entire file when this happens. A very hard shot (for example, the ball travelling `1.0 m` in one frame at 30 fps = `108 km/h`) prevents a direct export by default. Omitting or altering positions to pass the validator has no support in the v1 agreement.
- **ID collision between player and referee:** the TA-50 agreement requires uniqueness per frame and defines `>= 1` (no ceiling) for players and `>= 1000` for referees. Under TA-122 / TA-125, `export_rules.py` densely renumbers players to `1..999_999` and referees to `0, 1, ...`, `exporter.py` offsets referees to `1_000_000 + tracker_id`, and `validate_output.py` enforces that no `id` is used for two different types anywhere in the file (while remaining backwards-compatible with legacy v1 referee IDs `>= 1000`). Direct calls to `exporter.py` without `export_rules.py` still abort if a raw player ID collides with a remapped referee ID.
- **Player with undetermined team:** the agreement requires `team_id` `1` or `2` for every `player`, but does not define what the producer must do when the classifier cannot decide the team of a detected player. Today, sending `null` or omitting the field makes the exporter and the validator fail and makes the Java reader reject the entire file.
- **Recycling a retired ID after a gap:** the agreement defines the identity invariant across consecutive frames, but does not specify global uniqueness validation for an ID that has ended and reappears after a gap of frames. Today, neither the Python validator nor the Java reader blocks reusing an ID after a one-frame gap (even for another team or position), but the Java metrics aggregate each player by `id` across the whole file — summing tracks of distinct objects if the ID is recycled.
- **Reference point for ball and referee:** the agreement defines the feet point (bottom center of the box) only for players; TA-50 has no formal definition for the ball and the referee.

## Valid example

The first frame contains the ball, two players, and a referee. The second preserves its timestamp even though it has no detections.

```json
{
  "match_info": {
    "video_name": "trecho_mvp.mp4",
    "frame_rate": 30,
    "resolution": { "width": 1920, "height": 1080 }
  },
  "frames": [
    {
      "frame_id": 1,
      "timestamp": 0.033,
      "entities": [
        { "id": 0, "type": "ball", "team_id": null, "x": 38.2, "y": 30.5 },
        { "id": 7, "type": "player", "team_id": 1, "x": 30.2, "y": 12.8 },
        { "id": 12, "type": "player", "team_id": 2, "x": 41.7, "y": 25.3 },
        { "id": 1003, "type": "referee", "team_id": null, "x": 48.0, "y": 40.1 }
      ]
    },
    { "frame_id": 2, "timestamp": 0.067, "entities": [] }
  ]
}
```

## Observed behavior: export, validation, and loading

The behavior implemented today in the components differs from the agreement above in some points (either because of extra producer restrictions or because of Java consumer tolerances that are **not** production rules):

- **Python exporter ([`exporter.py`](../../cv_pipeline/src/exporter.py)):** receives observations already converted to meters, one item per decoded frame, and writes UTF-8 without a BOM. By default, it clamps coordinates up to `2.0 m` outside the pitch to the edge and discards entities beyond that margin (`> 2.0 m`). It remaps the ball to `0` and referees to `1_000_000 + tracker_id` (`EXPORT_REFEREE_ID_BASE`, TA-125), keeping players' `tracker_id` (which `export_rules.py` densely renumbers into `1..999_999`, while renumbering referees from `0` so they export from `1_000_000`): if a direct call without `export_rules.py` causes a player (e.g. `1000003`) to collide with a remapped referee (e.g. tracker `3` -> `1000003`) in the same frame or across frames, it raises `ExportContractError` and aborts the file. Converting `team_id` `0`/`1` to `1`/`2` **is not automatic**: it requires `team_ids_zero_based=True` in the API or `--team-ids-zero-based` in the CLI; by default, `0`, `null`, or a value outside `{1, 2}` on a player aborts the export. Before writing, it runs the internal validator over the whole document and refuses to write (`ExportContractError`) on any error — including a speed above `40 km/h` for a player or referee, or above `export.max_ball_speed_kmh` (default `100 km/h`) for the ball. [Export instructions](../../cv_pipeline/README.md#json-export-and-validation-ta-61-and-ta-62)
- **Python validator ([`validate_output.py`](../../cv_pipeline/src/validate_output.py)):** reads the file as **UTF-8 without a BOM** (UTF-8 with a BOM fails with the syntax error `Unexpected UTF-8 BOM`). It requires exact keys at every level, a continuous `frame_id` sequence from `1`, at most 22 players and 1 ball per frame (multiple referees are accepted), and a `timestamp` within `0.002 s` of `round(frame_id / frame_rate, 3)` — rejecting absolute timestamps from a clip (e.g. `150.033` at frame `1`). For v1 backwards compatibility, it keeps accepting referee IDs from `1000` upward (`REFEREE_ID_BASE = 1000`), and across the **entire file** it rejects any `id` used with more than one `type` (`entity.type_changed`, including a player/referee collision separated by a frame gap). For the same `id` and `type` in two consecutive frames, it rejects speeds above `40 km/h` for a player or referee and above `100 km/h` for the ball (`physical.speed`), computed with `frame_rate`. A file exported with another ball limit must be validated with the same `--max-ball-speed-kmh`. It does not check the 32-bit limit on `id` or the reuse of an `id` of the same type after a gap between frames. For a player's `team_id`, it accepts `1.0` and `2.0`, although the agreement and the exporter require integers. Empty frames, repeated positions in consecutive frames, and coordinates with more than two decimal places produce warnings (keeping exit code `0`).
- **Java reader and engine (`JsonFrameParser` and strategies):**
  - **Rejects the entire file (`IOException`):** unknown fields at the root, frame, or entity; malformed JSON; integers that exceed 32 bits (`Integer`, such as `id` or `frame_id` above `2147483647`); a missing or `null` value in `frames`, in a frame item, in `frame_id`, in `timestamp` (or a non-finite value), in an entity item, in `type`, `id`, `x`, `y`, or in a `player`'s `team_id`.
  - **Discards only the entity (keeping the frame, with `WARN`):** coordinates beyond the `2.0 m` margin outside the pitch (or non-finite; up to `2.0 m` are clamped to the edge), a player with a present integer `team_id` outside `{1, 2}` (e.g. `0` or `3`), an extra ball in the same frame (the first wins), or a duplicate `id` in the same frame (the first entity wins).
  - **Consumer tolerances (do not rely on them in production):** accepts UTF-8 with a BOM, a missing `match_info` or one with a free-form structure, `frames: []`, a missing or `null` `entities`, case variations in `type`, unknown types (ignored with `WARN`), a non-null `team_id` on a ball or referee (disregarded), multiple referees, timestamps with an absolute offset (e.g. `150.033`), and default Jackson coercions — such as numeric strings (`id: "7"`) and decimal truncation to integer (`team_id: 1.7` becomes `1`), plus `"NaN"`/`"Infinity"` in coordinates (discarded per entity). It does not apply `frame_id` sequence checks, ID ranges, the 22-player limit, or any speed limit.
  - **Aggregation in the metrics:** distance, speed, heatmap, and per-player possession filter by the `Player` `id` across the whole file (accumulating only between consecutive `IN_PLAY` frames, with positive elapsed time where applicable); if the same `id` is reused after a gap for another player, distance, heatmap, and possession add up across the two tracks, and maximum speed takes the higher of the two values. [Validation on load](../README.md#validation-on-load-ta-76)

## How to validate the example

Save the JSON block above as `tracking_example.json` in **UTF-8 without a BOM** at the repository root and run the validator. The example is valid and produces one warning because of the empty frame. To validate the sample included in the repository, use `tracking_sample.json` instead. Exit code `0` means the file passed (even with warnings) and `1` means errors.

On Windows PowerShell (including PowerShell 5.1, where `Set-Content -Encoding utf8` writes a BOM and makes the validator fail with `Unexpected UTF-8 BOM`), extract the block as UTF-8 without a BOM and validate from the repository root:

```powershell
$md = Get-Content -Raw -Encoding UTF8 .\docs\reference\tracking-json-v1.md
$json = [regex]::Match($md, '(?s)```json\r?\n(.*?)```').Groups[1].Value
[System.IO.File]::WriteAllText((Join-Path (Get-Location).ProviderPath 'tracking_example.json'), $json, (New-Object System.Text.UTF8Encoding $false))
python cv_pipeline/src/validate_output.py tracking_example.json
```

On macOS/Linux (or after saving `tracking_example.json` manually as UTF-8 without a BOM):

```bash
python cv_pipeline/src/validate_output.py tracking_example.json
```
