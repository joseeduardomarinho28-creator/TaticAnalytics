# TaticAnalytics

TaticAnalytics is a Windows desktop app for exploring football tracking data. It shows distance covered, top speed over a 0.5-second window, player heatmaps, and estimated ball possession by team and player. Open the bundled sample match or import a tracking JSON file produced by the Python computer vision pipeline.

**Demo video** · [Watch on LinkedIn](https://lnkd.in/p/eaqiwd_B)

## Start here

- [Install and open the Windows app](#getting-started-on-windows).
- [Run the CV pipeline on a match video](cv_pipeline/README.md#pipeline-ponta-a-ponta-ta-63) (Portuguese).
- [Check the tracking JSON v1 contract](docs/reference/tracking-json-v1.md).
- [Browse research and experiment reports](docs/README.md#research-and-reports).

## Screenshots

The app supports English and Brazilian Portuguese. The screenshots show the English interface. The player, ranking, and possession views come from a 60-second Norway–France clip processed by the pipeline, so their numbers are experimental estimates. The upload screen is ready to accept a tracking JSON file.

![Home screen with the sample match and upload options](docs/images/home.png)

| Player analysis | Distance ranking |
| --- | --- |
| ![Player 8's metrics and pitch heatmap](docs/images/player.png) | ![Players ranked by distance covered](docs/images/ranking.png) |
| **Ball possession** | **Match upload** |
| ![Team possession comparison and player breakdown](docs/images/possession.png) | ![Match upload screen with a button to select a tracking JSON file](docs/images/upload.png) |

## Getting started on Windows

Clone the repository and run these commands from its root on Windows x64.

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\setup-windows.ps1
& .\frontend\target\windows-app\TaticAnalytics\TaticAnalytics.exe
```

Setup checks for JDK 17 with `jpackage` and Maven. It offers to install the JDK through WinGet and points to Apache's manual Maven installation instructions if needed. It asks before installing anything or building the app and reuses an existing app image. Reply `s` or `sim` to confirm a prompt. If prompted after installing tools, open a new PowerShell and run setup again. The `-ExecutionPolicy Bypass` flag applies only to the PowerShell process started by the command.

Append `-Check` to inspect readiness without installing, downloading, or building. Append `-Pipeline` to check or prepare the optional Python 3.12 x64 environment. Append `-Models` to request the `yolo26n.pt` download with SHA-256 verification, or combine it with `-Check` to verify a local copy. By default, the weights are stored in `%USERPROFILE%\.taticanalytics\models`. Set `TATIC_MODELS_DIR` to use another directory outside the repository. The downloaded weight is AGPL-3.0, and some other pipeline weights have unconfirmed licenses. [Model sources and licenses](cv_pipeline/docs/inputs.md)

The WinGet installation and the full setup flow, including PATH in a new PowerShell session, creation of `.venv`, the first model download, and launching the executable, have yet to be validated on a clean Windows machine.

The app starts its local analytics server and opens the sample match. Choose **Abrir a amostra** to browse players, or use **Enviar partida** to import a tracking JSON file. You can copy the entire generated `TaticAnalytics` folder to another Windows x64 machine and open `TaticAnalytics.exe` there. The folder includes Java and JavaFX. [Packaging guide and troubleshooting](frontend/EMPACOTAMENTO-WINDOWS.md)

## Pipeline

**The app does not process video.** It imports the tracking JSON that the Python pipeline produces. To analyze your own match, run the pipeline on the video first (it needs Python and, in practice, a GPU), then import the resulting file with **Enviar partida**. The bundled sample match works without that step.

1. **Calibrate the pitch.** Click pitch landmarks on keyframes and propagate the calibration as the camera moves.
2. **Detect and track.** Run the Python pipeline to detect players, referees, and the ball, track detections across frames, and classify players by team.
3. **Export and validate.** Project observations onto a 105 × 68 m pitch and export validated tracking JSON. [CV pipeline setup and commands](cv_pipeline/README.md) · [Tracking JSON v1 contract](docs/reference/tracking-json-v1.md)
4. **Analyze.** Import the JSON in the JavaFX app. The Spring Boot API computes the metrics and supplies the desktop views. The Java core also has a console mode with CSV export. [REST API](docs/README.md#rest-api) · [Console and CSV usage](docs/README.md#running-the-project)

## Known limitations

- The ball was missing from much of the footage tested, leaving gaps in possession estimates.
- Player identities can fragment when players are occluded or leave the camera view. One player can appear under several tracking IDs, splitting their metrics. [Tracking fragmentation findings](cv_pipeline/README.md#fragmentação-de-identidades-ta-130)
- Team classification relies on kit colour, so goalkeepers, who wear a different colour, can be assigned to the wrong team. A referee can also be classified as a player of one of the teams. Their positions then count towards that team's figures.
- Distance is approximate. Positions are smoothed over 0.2 s, but jitter in the estimates can still inflate it, while missed observations leave parts of a player's movement unmeasured.
- Pitch calibration depends on manually clicked landmarks. Camera movement and inaccurate clicks can affect the projected positions. [Camera-motion validation](cv_pipeline/docs/research/camera-motion-ta109.md)
- Only what the camera sees is measured. Players outside the frame are not tracked, so per-player and team totals are partial.
- Stoppages are not detected: the pipeline treats every frame as ball in play.
- Calibration may not carry from the clicked keyframes to the whole video. On one 60-second test clip only about a third of the frames were calibrated, and the rest produced no positions.
- When two players cross, their tracking IDs can swap, which assigns part of one player's movement to the other, possibly on the other team.
- The ball detector also produces false positives.
- Maximum speed is the fastest value sustained over 0.5 s, which smooths out shorter real peaks. Positions implying more than 40 km/h for players and referees, or more than 100 km/h for the ball, are dropped on export, leaving gaps.
- There are no event statistics such as passes or shots, and teams are identified only as 1 and 2.
- Processing needs a GPU in practice. On a T4, a 42-second clip took about 28 minutes. [Processing cost notes](cv_pipeline/docs/research/custo-de-processamento.md)
- Only footage from a tactical camera has been tested. The app supports Portuguese and English, runs on Windows, and has not yet been tried on a clean machine or with a screen reader.
- Validation covers only a few clips. Treat the figures as experimental estimates. They are not official match statistics. [Pipeline validation notes](cv_pipeline/docs/research/ta60-validation.md)

## Documentation and contributing

- [Documentation index](docs/README.md) links to usage guides, module documentation, architecture, contracts, and research.
- [Study guide](docs/study-guide/README.md) walks through the code and the data flow.
- [Java core](java_core/README.md) and [JavaFX frontend](frontend/README.md) cover development setup and tests. For CV changes, follow the [Python test instructions](cv_pipeline/README.md#testes).

Use [GitHub Issues](https://github.com/joseeduardomarinho28-creator/TaticAnalytics/issues) for questions, bug reports, and feature requests. In a pull request, describe what changed and how you verified it. Update the technical documentation when behavior, APIs, file formats, or commands change.

## Credits and license

- **Team and project code** — José Eduardo and Bruno Nunes. [MIT License](LICENSE)
- **Models and tracking** — Ultralytics YOLO, Roboflow Sports football detectors, and BoT-SORT and ByteTrack trackers. The repository records AGPL-3.0 for Ultralytics YOLO26n, the Roboflow Sports dedicated ball checkpoint, and Martin Jolif's YOLO11 ball detector. The Roboflow Sports player checkpoint license is unconfirmed. [Model provenance and license notes](cv_pipeline/docs/inputs.md#licenças-dos-pesos)
- **Data** — The desktop app ships with [sample tracking coordinates](tracking_sample.json). The pipeline documentation credits the Argentina–Algeria tactical-camera reference footage and records CC BY 4.0 for the public Roboflow Universe football-ball-detection v2 dataset. [Reference footage provenance](cv_pipeline/README.md#vídeo-de-referência-do-mvp) · [Input and dataset notes](cv_pipeline/docs/inputs.md)
- **Fonts and icons** — Oswald and Inter Tight from Google Fonts under the SIL Open Font License 1.1. Phosphor icons under MIT. [Oswald license](frontend/src/main/resources/fonts/OFL-Oswald.txt) · [Inter Tight license](frontend/src/main/resources/fonts/OFL-InterTight.txt) · [Phosphor license](frontend/src/main/resources/icons/LICENSE-Phosphor.txt)
- **Artwork** — The stadium background and the hands holding the laptop were generated with Canva's AI image tool. The laptop display in the Home screenshot shows the English player analysis view from the Norway-France clip. [Frontend visual credits](frontend/README.md#base-visual)
- **README template** — Adapted from [Best-README-Template](https://github.com/othneildrew/Best-README-Template/blob/main/BLANK_README.md).
