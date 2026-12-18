# TA-171 · Tauri desktop pilot

## First slice

The pilot opens a player analysis from the sample match included in Core. The distance ranking also supports sorting by top speed and links to each player's profile. The selected language (Português or English) is stored locally. The heatmap displays the Spring grid, and the adjacent table lists the most occupied zones with an option to show all zones.

Run `npm test` and `npm run build` from `desktop-pilot`. See the [pilot guide](../../desktop-pilot/README.md) and [verification evidence](../../desktop-pilot/evidence/ta171.md).

## Second slice

Match analysis shows team and player possession and links to the ranking and player profiles. Shares use the unrounded attributed possession times from Spring. Both panels display durations to one decimal place.

## Third slice

Tauri uploads tracking JSON to Spring with an inclusive 640 MiB limit, progress, cancellation, and validation feedback. Match analysis, ranking, and profiles use the returned match ID. A failed upload preserves the active match.

## Fourth slice

Match analysis displays ball-in-play time and the total possession attributed to both teams. Applying a radius, including by pressing Enter, requests both possession panels for the active match. A blank field uses the Spring default of 2 m. The field accepts decimal commas and points and requires a value strictly between 0 and 50 m.

The player profile displays time on the ball at the default radius. Users can return to the sample match from an imported match's analysis, ranking, or profile.

## Fifth slice

The player profile includes a compact team and player possession summary at the default radius for the active match. Player shares are calculated from attributed player possession. The distance position uses JavaFX competition ranking, with shared positions for equal distances and only positive measurements from players with at least two appearances. A partial result is labeled and can be retried.

Opening a profile focuses the player search. Users can filter by ID or localized player label, choose a result with the native selector, or press Enter when one result remains. Filtering preserves the active profile until a result is chosen.

[Wide profile in Portuguese](../../desktop-pilot/evidence/ta171-profile-parity-1440.png) · [420 px profile in English](../../desktop-pilot/evidence/ta171-profile-parity-420.png) · [Windows Tauri profile](../../desktop-pilot/evidence/ta171-profile-parity-tauri.png)

## Remaining work

- The Tauri match library, dates added and editable metadata are implemented in TA-179. Folder selection remains follow-up work.
- TA-180 adds local video links and segment-aligned playback. TA-181 adds publishing and reviewed import from the local pipeline inbox. TA-189 adds original-video suggestions based on the sampled fingerprint and preselects validated videos inside the run folder. [TA-189 Windows verification](../../desktop-pilot/evidence/ta189.md)
- Processing (TA-137) and player rings (TA-182) remain separate work.
- Validate packaging and installation on clean Windows machines (TA-172). Animation is tracked in TA-185.
