# Calibration sidecar v1

The optional `calibration.json` describes projection for the **original** video associated with an [inbox run](inbox-format-v1.md). The publisher trims `camera_calibration.json` and writes the sidecar before the descriptor. See the [synthetic example](examples/calibration-sidecar-v1.json).

| Field | Meaning |
| --- | --- |
| `schema_version` | Integer `1`, independently of the inbox and tracking versions. |
| `video_sha256` | Lowercase, 64-digit hex SHA-256 of the complete original video. |
| `video` | Decoded image `width` and `height`, nominal `fps`, and source `frame_count` reported by the calibration pipeline. |
| `lens` | Calibrated `width` and `height`, equal to the video dimensions, and radial coefficient `k1`. |
| `frames` | Ascending unique records with 1-based decoded `frame_index` equal to tracking `frame_id`, and `matrix_undistorted_pixel_to_metre`, a row-major 3 × 3 homography or `null`. |

## Projection

The matrix maps homogeneous **undistorted calibrated-image pixels** to pitch metres. The calibrated image has origin at the top left, with x rightwards and y downwards. To project a pitch point, invert the matrix, multiply by the column vector `[x_metres, y_metres, 1]`, and divide the first two components by the third. Normalize the applied inverse to unit maximum absolute coefficient first. Reject a non-finite denominator or one with absolute value at most `1e-9`.

Convert the resulting undistorted pixel point `p` to an original video pixel using the radial inverse in `Lens.distort`. Set `c = (width / 2, height / 2)`, `s = width / 2`, `u = (p - c) / s` and `q = u`. Repeat `q = u / (1 + k1 * min(dot(q,q), 2.5))` exactly 20 times. The original pixel is `c + s * q`. For visibility, compare the projective depth sign to that of the pitch point corresponding to the lower image centre `(width / 2, height * 0.6)`. Skip samples behind the camera or excessively far outside the lens model.

Select by decoded frame index. Both an omitted index and a null matrix disable the overlay for that frame. Never reuse a neighbouring matrix. The sidecar carries no mapping for annotated video, crop, scale, letterboxing, display rotation, or a PTS offset. Nominal FPS and tracking timestamps cannot establish a source PTS mapping. The playback consumer must verify the full video digest, decoded dimensions, orientation, frame alignment, and the display transform. Disable the overlay wherever those checks cannot establish correspondence.

## Desktop admission and storage

The desktop accepts only the literal basename `calibration.json` under the canonical run directory. This excludes alternate streams, device names, separators and other filename aliases. The file must be regular and local with no symlinks, junctions or other reparse points. The byte limit is 64 MiB. The parser caps nesting at five containers and raw JSON string content at 4,096 bytes. The closed schema admits at most 1,000,000 frame records, rejects duplicate and extra keys and requires all fields. The only string value is the digest. Dimensions are integers in `[1, 16384]`, FPS is finite in `(0, 1000]`, frame count is in `[1, 1000000]`, and `k1` is finite in `[-0.25, 0.25]`. Each matrix has finite coefficients. The reader scales it to unit maximum absolute coefficient and requires a finite inverse and a 2-norm condition number at most `1e8`.

The desktop validates against the tracking frame sequence and nominal FPS at import and again at read. It compares the full digest when it can open the run's original video or the library's linked original. Import keeps the validated copy in `<library>/<match-id>/calibration-<tracking-sha256>/calibration.json`. The revision directory binds the copy to the imported tracking digest. Older library readers continue to read their existing match metadata and tracking files. The authenticated, read-only Tauri command `library_calibration` accepts one library match ID. It returns `{status: "available", calibration: ...}` for a valid sidecar or `{status: "disabled", reason: "..."}` otherwise. Availability of the sidecar leaves playback alignment checks to its consumer. A missing, invalid or unsupported sidecar leaves the match usable.
