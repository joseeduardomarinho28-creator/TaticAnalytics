# TA-196 Team color source

Stage 1 accepts colors from the user during import and metadata editing. Manual entry works without video or classification. Automatic estimates could save time, but similar or patterned kits, shadows, and uncertain home/away assignment can make them misleading. Stage 2 combines both sources by asking the user to confirm or correct suggestions from the video.

## Compatibility

Stage 1 reads optional home_team_color and away_team_color in an inbox descriptor. The publisher and the v1 format specification remain unchanged. Old inbox readers inspect known fields and ignore extra keys. New readers accept descriptors without either field.

The Java library keeps metadata.json compatible with old versions of the strict Jackson reader. Optional colors live in team-colors.json alongside it, which old versions ignore. The sidecar snapshots match the home and away names, competition, and team assignment in metadata.json. During an edit, the sidecar holds the previous and next snapshots so either version of the main metadata can be read around the atomic commit. A changed assignment from an older app with no matching snapshot opens with neutral colors. Matches without a sidecar open normally. Older apps display neutral colors even when the sidecar exists.

## Stage 2 design

After team classification, have team_classifier.py estimate one sRGB color per tracking team from the jersey crops that produced each track's color_feature. Verify what the feature encodes before using it directly as color. Use the same crop and grass masks, sample across time and pitch regions, and give tracks equal weight to avoid favoring the longest track. Exclude officials, goalkeepers, short or unreliable tracks, and bad crops. Convert the sampled colors to Lab and choose a medoid within the dominant group. Check lightness across bright and shaded subsets and lower confidence when hue changes substantially between them. Detect bimodality from striped or halved kits and avoid averaging dissimilar modes into an unrecognizable color.

Publish an optional suggested_team_colors object in inbox_publish.py, keyed by tracking team ID 1 or 2, with a canonical hex color and confidence per team. This is an additive v1 field because old readers ignore unknown keys and its absence preserves existing behavior. Document the schema in inbox-format-v1.md before implementation. Keep suggestions separate from the home/away fields and from saved metadata. Rust validates the object and normalizes color values before exposing them. The import review maps suggestions using homeTeamId when known and labels them as estimates. The user confirms, edits, or clears them before saving. TA-165 applies contrast and separation at display time.

Confidence is a heuristic based on independent tracks, color dispersion within each cluster, separation between clusters, and stability across pitch regions and time. Start calibration with five usable tracks per cluster as a candidate high-confidence threshold. Lower confidence for overlapping clusters or competing modes. Omit suggestions with insufficient evidence. Color casts, occlusion, uniforms with multiple dominant colors, and swapped assignments all need confirmation in the review flow.

Test with synthetic crops and original or licensed fixtures covering shadows, white balance shifts, referee contamination, striped kits, and nearly identical kits. Verify the representative colors and confidence changes under these conditions. Test old and new descriptors, malformed suggestions, team 2 mapped as home, unknown mapping, corrections, and clearing a suggestion before import. Check persisted colors and adjusted display colors separately.
