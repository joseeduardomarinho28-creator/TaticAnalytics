<a name="ta-54--comparação-e-escolha-do-detector"></a>

# TA-54 — Detector comparison and selection

Chosen C: Football detector for people and dedicated detector for ball. The user accepted longer for two additional ball confirmations compared to B. C continues with omissions and errors of people; it is not validated for possession or tracking.

<a name="protocolo-e-evidências"></a>

## Protocol and evidence

Ten uniform indexes of the clip from Argentina × Algeria, 719 frames, 30 fps. CPU, 1280 inference, 0.25 confidence, IoU 0.7. Same pixels by alternative, without spatial filter. Three measurements after heating; C includes the two models.

- [Manifesto](manifest.json): hashes of inputs/pesos, classes, versions and parameters.
- [Measured results](results.json) and [summary](summary.json).
- [Original human evaluations](human-reviews.json) and [consolidated review table](review.csv).
- [Pilot Manifesto](pilot-manifest.json) and [Pilot results](pilot-results.json).

Human evaluation of the 0 frame came from the pilot; consolidated times came from complete execution. Video hashes, weights and pixels allow checking the match. Paths are relative identifiers: media and weights are not included. New executions generate their own manifests.

<a name="resultado-consolidado"></a>

## Consolidated results

| Alternative | Confirmed correct ball detection | Median 30 measurements |
| --- | ---: | ---: |
| A | 0/10 | 139.8 ms |
| B | 1/10 | 1824.9 ms |
| C | 3/10 | 3566.5 ms |

This is not recall: there was no independent note of the ball visibility in all frames. The measured environment was Python 3.14.6, Ultralytics 8.4.163, PyTorch 2.14.0, arm64. The times are not universal.

<a name="conferência-por-quadro-e-alternativa"></a>

## Frame-by-frame review and alternative

Defaults are those reported by the user; uncounted fields are as unmeasured. Notes preserve qualitative assessments and uncertain numbers. People outside the analysis scope (e.g. assistant referees) are not automatically false class positives. Do not subtract 22 omissions to deduce corrects when there are grouped boxes.

| Frame / Index | Model | Informed omissions | Ball | False ball candidates | Remarks |
| --- | --- | --- | --- | --- | --- |
| 1 / 0 | A | 3 players: 1 Argentina, 2 Algeria | omitted | not measured | Non-players: 25, 28, 32, 22, 20, 19, 18, 29, 17, 30, 26, 31, 13 IDs; plus one box next to 31 without confirmed ID. No players automatically do not imply non-existent or non-existent person from the field. |
| 1 / 0 | B | not measured | omitted | not measured | Field referee also rated player; save on ID 21 referee; 1 entity: IDs 22 referee and 23 player in the same box (technical check); User reports all recognized players and goalkeeper correctly identified. No exact scores of correct answers per class. |
| 1 / 0 | C | not measured | omitted | not measured | Field referee also rated player; save on ID 21 referee; 1 entity: IDs 22 referee and 23 player in the same box (technical check); User reports all recognized players and goalkeeper correctly identified. No exact scores of correct answers per class. |
| 2 / 80 | A | 9 of the 22 players (user evaluation) | omitted | not measured | 11, 16, 14 IDs: non-relevant people; ID 15 groups two players into one box. Do not infer subtraction hits. |
| 2 / 80 | B | not measured | correct | not measured | All players and the ball identified according to user; lacked distinct identification from the referee. |
| 2 / 80 | C | not measured | correct | not measured | All players and the ball identified according to user; lacked distinct identification from the referee. |
| 3 / 160 | A | 3 players | omitted | not measured | People outside the field; list of ambiguous IDs in transcription, preserved in human-review.json. Additional box maybe 14; not 4. |
| 3 / 160 | B | not measured | omitted | not measured | B: IDs 23 and 15 pointed out as assistant referees, little relevant for analysis. Ball behind player in 11, omitted. C: same assessment of B; no count of informed player omissions. |
| 3 / 160 | C | not measured | omitted | not measured | B: IDs 23 and 15 pointed out as assistant referees, little relevant for analysis. Ball behind player in 11, omitted. C: same assessment of B; no count of informed player omissions. |
| 4 / 239 | A | 1 Algerian player | omitted | not measured | {"outside_field_ids": [29, 30, 28, 23, 20, 19, 26, 11, 27, 17, 32], "omitted_players": "1 Algerian player", "role_distinction": "Goalkeeper and referee marked the same way as players", "ball_status": "omitted"} |
| 4 / 239 | B | not measured | omitted | not measured | {"overall": "Correct identification according to the reviewer, with the caveats below", "goalkeeper": "The reviewer was unsure about the blue box resembling the referees’ boxes. The error was unconfirmed.", "assistant_referees": "Identified but irrelevant to the analysis", "ball_status": "omitted", "ball_visibility": "The reviewer thinks the ball is behind a player. Its location is uncertain."} |
| 4 / 239 | C | not measured | omitted | not measured | {"overall": "Correct identification according to the reviewer, with the caveats below", "goalkeeper": "The reviewer was unsure about the blue box resembling the referees’ boxes. The error was unconfirmed.", "assistant_referees": "Identified but irrelevant to the analysis", "ball_status": "omitted", "ball_visibility": "The reviewer thinks the ball is behind a player. Its location is uncertain."} Same assessment as B. |
| 5 / 319 | A | 1 Algerian player | omitted | not measured | {"non_player_ids": [27, 31, 28, 21, 18, 26, 29, 24, 16, 8, 7], "omitted_players": "1 Algerian player", "role_distinction": "The goalkeeper and referee were not distinguished", "ball_status": "omitted"} |
| 5 / 319 | B | not measured | omitted | not measured | {"referee": "The referee was not distinguished and had a green box", "goalkeeper": "Correct according to the reviewer", "assistant_referees": "Only 1 of 2 identified. Neither is relevant to the analysis.", "ball_status": "omitted"} |
| 5 / 319 | C | not measured | omitted | not measured | {"referee": "The referee was not distinguished and had a green box", "goalkeeper": "Correct according to the reviewer", "assistant_referees": "Only 1 of 2 identified. Neither is relevant to the analysis.", "ball_status": "omitted"} Same assessment as B. |
| 6 / 399 | A | 1 Argentina Player | omitted | not measured | {"non_player_ids": [22, 19, 21, 25, 17, 11, 26, 23], "omitted_players": "1 Argentine player", "referee": "The reviewer reports a missing referee but does not specify whether the referee was missed or marked without class distinction.", "goalkeeper": "No class-specific marking", "ball_status": "omitted"} |
| 6 / 399 | B | not measured | omitted | not measured | {"overall": "Correct according to the reviewer, with the goalkeeper and referee distinguished", "assistant_referee_ids": [17], "assistant_referees_relevance": "Irrelevant to the analysis", "ball_status": "omitted"} |
| 6 / 399 | C | not measured | correct | not measured | {"assessment": "Same assessment as B, with the ball detected", "ball_status": "correct", "candidate_ids": [25, 26], "correct_candidate_id": null, "false_candidate_count": null, "uncertainty": "The reviewer confirmed ball detection without specifying which candidate was correct or evaluating the other candidate."} |
| 7 / 479 | A | 1 | omitted | not measured | {"irrelevant_detection_ids": [24, 21, 17, 14], "omitted_players": 1, "referee": "No class distinction", "goalkeeper": "No class distinction", "ball_status": "omitted"} |
| 7 / 479 | B | 1 player from Argentina near detection 16 | omitted | not measured | {"goalkeeper": "Correctly distinguished", "merged_players": {"detection_id": 10, "players_in_box": 2}, "referee": {"detection_id": 18, "assessment": "No class distinction"}, "omitted_players": "1 Argentine player near detection 16", "assistant_referee_ids": [23, 22], "assistant_referees_relevance": "Irrelevant to the analysis", "ball_status": "omitted"} |
| 7 / 479 | C | 1 player from Argentina near detection 16 | omitted | not measured | {"assessment": "Same observations as B", "ball_status": "omitted"} |
| 8 / 558 | A | 1 Argentina | omitted | not measured | {"irrelevant_ids": [27, 24, 21, 25, 19, 9], "omitted_players": "1 Argentina", "role_distinction": "No goalkeeper/referee distinction", "ball_status": "omitted"} |
| 8 / 558 | B | not measured | omitted | not measured | {"player_coverage": "All marked", "goalkeeper": "Correct", "referee": "Correct", "assistant_referees": "Neither was detected. Both are irrelevant to the analysis.", "ball_status": "omitted"} |
| 8 / 558 | C | not measured | omitted | not measured | {"assessment": "Same assessment as B", "ball_status": "omitted"} |
| 9 / 638 | A | 2: 1 Argentina and 1 Algeria | omitted | not measured | {"irrelevant_ids_confirmed": [24, 28, 11, 23, 22, 3, 7], "overlapping_ids_uncertain": [26, 27], "overlap_note": "The reviewer reports overlapping boxes at the top. Their IDs are uncertain.", "omitted_players": "2: 1 Argentine player and 1 Algerian player", "merged_entities": {"detection_id": 5, "entities": ["Argentine player", "referee"]}, "goalkeeper": "No class distinction", "ball_status": "omitted"} |
| 9 / 638 | B | 1 Algeria near 8, 19, 2 detections | omitted | not measured | {"irrelevant_assistant_referee_id": 21, "wrong_class": {"detection_id": 22, "predicted": "referee", "actual": "security staff"}, "goalkeeper": "Correct", "referee": "Correct", "omitted_players": "1 Algerian player near detections 8, 19, and 2", "ball_status": "omitted"} |
| 9 / 638 | C | 1 Algeria, as explicitly corrected at the end of the evaluation | correct | not measured | {"assessment": "Same assessment as B, with a correct ball detection", "omitted_players": "1 Algerian player, as explicitly corrected at the end of the review", "wrong_class": {"detection_id": 22, "predicted": "referee", "actual": "security staff"}, "irrelevant_assistant_referee_id": 21, "ball_status": "correct"} |
| 10 / 718 | A | 2 Algeria | omitted | 1 | {"irrelevant_ids_confirmed": [16, 25, 24, 19, 18, 2], "irrelevant_id_uncertain": 21, "omitted_players": "2 Algerian players", "goalkeeper": "No class distinction", "false_ball": {"detection_id": 28, "actual": "security staff outside the pitch"}, "ball_status": "omitted", "false_ball_candidates": 1} |
| 10 / 718 | B | not measured | omitted | not measured | {"player_coverage": "All marked", "referee": "Correct", "goalkeeper": "Correct", "assistant_referees": "None identified, as desired according to the reviewer", "ball_status": "omitted"} |
| 10 / 718 | C | not measured | omitted | not measured | {"assessment": "Same assessment as B", "ball_status": "omitted"} |

<a name="limitações-e-continuidade"></a>

## Limitations and next steps

- In review frame 6, C has two candidates: the user confirmed the ball, without identifying which candidate or judging the other. Do not affirm the absence of false positives.
- The list of IDs in the 3/A table, parts of the 9/A table and the 10/A table remain uncertain. Doubt about the goalkeeper in 4/B is not confirmed error.
- Security staff classified as a referee, grouped boxes and player omissions remain pending.
- Goalkeeper and player have seen `player`; referee turns `referee`; ball turns `ball`. COCO `person` remains paperless confirmed in the report and is not exported to Java.
- The V1/V2/V3 optimization belongs to later delivery. The threshold chosen in this TA-54 continues 0.25; V2 was not adopted.
- Keep videos, images and weights out of Git; do not embed `sources/` files.

<a name="reprodução"></a>

## Reproduction

Use the [README](../../../README.md#supervised-comparison-ta-54) comparison command with `--all-frames` and a new folder. Check the SHA-256 of the weights before comparing results; the filenames do not guarantee that the weights are the same. No API key was used.

Specialized weights were obtained from public IDs described in the README and recorded in the manifesto. The dependencies remain those of the project; the published results were not recalculated after hashing correction and formatting.
