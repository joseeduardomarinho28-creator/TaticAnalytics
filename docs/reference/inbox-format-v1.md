# Local Inbox Format v1 (TA-181)

The CV pipeline publishes finished runs into a local inbox directory so the desktop application can review and import them without manual file hunting. The [Tracking JSON v1 contract](tracking-json-v1.md) is **unchanged**.

## Directory layout

- **Default inbox path:** `<user home>/.taticanalytics/inbox`
- **Overrides:** `TATIC_INBOX_DIR` environment variable or `--inbox-dir <path>` on the CLI.
- **One subfolder per run:** `<inbox>/<run_id>/`. A publish never overwrites an existing run folder.

Each completed run folder contains:

| File | Purpose |
| --- | --- |
| `tracking.json` | Verbatim copy of the contract-v1 tracking JSON produced by the pipeline. |
| `calibration.json` | Optional [original-video calibration sidecar](calibration-sidecar-v1.md), written before `match.json`. |
| `annotated.mp4` | Optional annotated match video rendered inside the run folder **before** `match.json` when `--annotate` is passed (H.264 when FFmpeg with `libx264` is available, `mp4v` fallback with warning otherwise). |
| `match.json` | Small versioned UTF-8 (without BOM) descriptor written **last and atomically**. |

## Completion signal, hash verification, and atomic publishing

`match.json` is written **last** via a temporary file in the same directory (`flush` + `fsync` + atomic `os.replace`). Any in-run annotated video (`annotated.mp4`) is rendered via a temporary staging directory and moved into place **before** `match.json` is written.

When the run has a matching `camera_calibration.json`, the publisher writes the trimmed sidecar atomically before the descriptor. The standalone publisher accepts `--camera-calibration` and otherwise looks beside the tracking file and in its sibling `work/camera_motion/` directory. The pipeline publisher uses the camera report selected for that run. Runs without a camera report omit the sidecar and its reference. A camera report that is missing (when passed explicitly) or cannot be read as a valid camera calibration (an old report without `lens` or `k1` is accepted) blocks publication unless `--fixed-camera-reviewed` is given, because its calibration method is unknown; with that flag, and for a valid report that fails verification against the tracking and original video, the publisher emits a warning and publishes the match without calibration. A `fixed_camera` report found in either place blocks too. A discovered report that would block is ignored only when the run record that `run_pipeline.py` writes beside the tracking file (`<tracking.json>.fixed_camera_run.json`: calibration method and SHA-256 of the tracking file) is valid, matches the published bytes and names another method; an explicit report is never ignored. A `fixed_camera` run also leaves `<tracking.json>.<digest prefix>.fixed_camera`, which blocks that content even if another run on the same output path replaces the record.

Runs calibrated with the experimental `fixed_camera` method are the exception: `run_pipeline.py` generates the files but does not publish them, and `publish_run.py` stops with an error, unless `--fixed-camera-reviewed` confirms that a person watched the result. See the [guide](../../cv_pipeline/docs/guides/camera-fixa.md) (in Portuguese).

- Consumers must treat a run folder as **complete** only when `match.json` exists, parses as valid JSON, its referenced `tracking_file` is present inside the run folder, **and** the actual SHA-256 of `tracking_file` matches the declared `tracking_sha256`. Staged or downloaded runs whose `tracking.json` is truncated or modified must not be recognised as complete.
- A run folder without `match.json` is **incomplete** (still publishing, still annotating, or interrupted mid-way) and must be ignored.
- **Annotation failure behaviour:** if `--annotate` fails with a recoverable error (e.g. missing calibration, missing Java/Maven, or video encode error), any partial annotated file is removed, a clear warning is printed to `stderr`, and the run is still published with `"annotated_video_path": null`. A complete run never references a half-written video.
- **Skipped repeated frames (TA-246):** a run made with `--skip-repeated-frames` numbers only the kept frames, so its `frame_id` values are not the frames of the source video. The publisher copies `tracking.json.<digest prefix>.frame_map.json` beside the tracking file, prints a warning and never adds `calibration_file`, which keeps the player rings off. An invalid map stops the publication before anything is written. When the source video is not available to check the map, the run is published without the map and without `calibration_file`, with a warning. Without its map, such a run still gets no `calibration_file`: the publisher adds it only when `frame_rate` is the rate read from the source video itself, so a video that cannot be opened gets none either. The [frame map](../../cv_pipeline/docs/guides/quadros-repetidos.md) is untrusted input for whoever reads it.
- **Forward compatibility:** consumers must ignore unknown fields in `match.json` so backward-compatible additions to format v1 do not break existing readers.
- Consumers never delete or modify pipeline files in the inbox.
- **Power-loss durability note:** `flush` + `fsync` on the temporary file followed by `os.replace` guarantees atomicity against process crashes, while full power-loss durability of the new directory entry itself depends on the operating system and filesystem metadata journaling.

## `match.json` schema (format version 1)

| Field | JSON type | Required | Description |
| --- | --- | --- | --- |
| `format_version` | Integer | Yes | Always `1` for this specification. |
| `run_id` | String | Yes | Unique run identifier matching the run subfolder name. |
| `created_at` | String | Yes | UTC ISO-8601 timestamp (`YYYY-MM-DDTHH:MM:SSZ`). |
| `tracking_file` | String | Yes | Relative filename of the tracking document inside the run folder (`"tracking.json"`). |
| `tracking_sha256` | String | Yes | Lowercase 64-character hex SHA-256 of `tracking.json`. Used to avoid importing identical tracking content twice. |
| `calibration_file` | String | No | When present, exactly `"calibration.json"`. This additive field keeps format version 1. An absent or invalid sidecar disables only the video overlay. |
| `source_video` | Object | Yes | Reference and fast identity fingerprint of the original source video (never copied). |
| `source_video.path` | String | Yes | Original video path as recorded by the producer (relative POSIX path if inside the run folder, or the producer's absolute path — including foreign paths such as `/kaggle/input/...`). Never `null`. |
| `source_video.file_name` | String | Yes | Basename of the source video file. |
| `source_video.file_size_bytes` | Integer or `null` | Yes | Exact byte size of the source video when accessible at publish time; `null` otherwise. |
| `source_video.fingerprint_sha256` | String or `null` | Yes | Fast sampled candidate fingerprint of the source video (`null` when the file is not accessible at publish time). |
| `source_video.fingerprint_algorithm` | String or `null` | Yes | `"head_tail_64k_v1"` when `fingerprint_sha256` is present, `null` otherwise. |
| `annotated_video_path` | String or `null` | Yes | Optional reference to an annotated video (explicit run-relative POSIX path via `--annotated-video-relative` if inside the run folder, otherwise resolved local path; `null` when absent). Videos are never copied. |
| `home_team` | String or `null` | Yes | Optional home team name. |
| `away_team` | String or `null` | Yes | Optional away team name. |
| `competition` | String or `null` | Yes | Optional competition name. |
| `home_team_color`, `away_team_color` | String or `null` | No | Optional home and away colors. Use `#rgb`, `#rrggbb` or `rgb()` with three integers from 0 to 255 separated by commas or spaces. The desktop reader normalizes to lowercase `#rrggbb`. Publishers may omit either field or use `null`, an empty string, or up to 64 ASCII spaces or tabs to mean absent, while any other non-string value or malformed color string makes the desktop reader mark the run invalid with reason `invalidTeamColor`. Display requires a known `home_team_id`. |
| `home_team_id` | Integer (`1` or `2`) or `null` | Yes | Optional tracking `team_id` corresponding to the home team. |

## Source video candidate matching (`head_tail_64k_v1`) and relinking

To suggest when a run is a reprocessing of an already-known source video without hashing multi-gigabyte video files in full:

1. Read `file_size_bytes`.
2. If `file_size_bytes <= 131072` (128 KiB): compute `SHA-256` of the entire file.
3. Otherwise: compute `SHA-256` of the first `65536` bytes concatenated with the last `65536` bytes.

**Candidate match, not proof of identity:** a matching `(file_size_bytes, fingerprint_sha256)` pair — and even more so a `path` or `file_name` fallback — is only a **candidate match**, because bytes in the middle of a large file are not hashed. Consumers must never silently suppress an import or merge/replace runs based on a sampled fingerprint or basename alone; they must require full verification or explicit user confirmation before replacing an existing match. (Duplicate `tracking.json` suppression uses the full `tracking_sha256`.)

**Foreign absolute paths and relinking:** the producer always preserves the original video path as a string in `source_video.path`, even when it comes from another machine or OS (for example, a Linux `/kaggle/input/.../teste_partida.mp4` path opened on Windows). Consumers must treat unavailable or foreign paths as **unlinked** and offer manual relinking (never treat a foreign or missing path as an import error, and never attempt to open a foreign path blindly). Run-relative media paths are declared explicitly via `--annotated-video-relative` and resolved relative to the run folder.

## Example `match.json`

```json
{
  "format_version": 1,
  "run_id": "20261217T153000Z-teste_partida-a1b2c3d4",
  "created_at": "2026-12-17T15:30:00Z",
  "tracking_file": "tracking.json",
  "tracking_sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
  "source_video": {
    "path": "C:\\Users\\josee\\Vídeos Análise\\teste_partida.mp4",
    "file_name": "teste_partida.mp4",
    "file_size_bytes": 148293012,
    "fingerprint_sha256": "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08",
    "fingerprint_algorithm": "head_tail_64k_v1"
  },
  "annotated_video_path": "annotated.mp4",
  "home_team": "São Paulo FC",
  "away_team": "Atlético-MG",
  "competition": "Campeonato Brasileiro",
  "home_team_id": 1
}
```

## Publishing commands

Process, render `annotated.mp4` inside the run folder, and publish in one step (`--annotate` implies `--publish-inbox`):

```bash
python scripts/run_pipeline.py \
  --video "/path/to/match.mp4" \
  --calibration "/path/to/camera_calibration.json" \
  --output "output/match/tracking.json" \
  --annotate
```

Publish without rendering an annotated video:

```bash
python scripts/run_pipeline.py \
  --video "/path/to/match.mp4" \
  --calibration "/path/to/camera_calibration.json" \
  --output "output/match/tracking.json" \
  --publish-inbox
```

Or publish after running `src/annotate_video.py`:

```bash
python scripts/publish_run.py \
  --tracking "output/match/tracking.json" \
  --video "/path/to/match.mp4" \
  --annotated-video "output/match/annotated.mp4" \
  --home-team "Home FC" \
  --away-team "Away FC" \
  --home-team-id 1
```
