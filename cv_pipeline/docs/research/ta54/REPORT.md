# TA-54 — comparação e escolha do detector

Escolhida C: detector de futebol para pessoas e detector dedicado para bola. O usuário aceitou maior tempo por duas confirmações adicionais de bola em relação a B. C continua com omissões e erros de pessoas; não está validado para posse ou tracking.

## Protocolo e evidências

Dez índices uniformes do clipe de Argentina × Argélia, 719 quadros, 30 fps. CPU, inferência 1280, confiança 0,25, IoU 0,7. Mesmos pixels por alternativa, sem filtro espacial. Três medições após aquecimento; C inclui os dois modelos.

- [Manifesto](manifest.json): hashes dos inputs/pesos, classes, versões e parâmetros.
- [Resultados medidos](results.json) e [resumo](summary.json).
- [Avaliações humanas originais](human-reviews.json) e [tabela consolidada](review.csv).
- [Manifesto do piloto](pilot-manifest.json) e [resultados do piloto](pilot-results.json).

A avaliação humana do quadro 0 veio do piloto; os tempos consolidados vieram da execução completa. Os hashes de vídeo, pesos e pixels permitem conferir a correspondência. Os caminhos são identificadores relativos: mídia e pesos não estão incluídos. As novas execuções geram manifestos próprios.

## Resultado consolidado

| Alternativa | Bola correta confirmada | Mediana das 30 medições |
| --- | ---: | ---: |
| A | 0/10 | 139.8 ms |
| B | 1/10 | 1824.9 ms |
| C | 3/10 | 3566.5 ms |

Isso não é recall: não houve anotação independente de visibilidade da bola em todos os quadros. O ambiente medido foi Python 3.14.6, Ultralytics 8.4.163, PyTorch 2.14.0, arm64. Os tempos não são universais.

## Conferência por quadro e alternativa

Omissões são as relatadas pelo usuário; campos sem contagem ficam como não medidos. As notas preservam avaliações qualitativas e números incertos. Pessoas irrelevantes (por exemplo, bandeirinhas) não são automaticamente falsos positivos de classe. Não subtrair omissões de 22 para deduzir acertos quando existem caixas agrupadas.

| Quadro / índice | Modelo | Omissões informadas | Bola | Falsos candidatos de bola | Observações |
| --- | --- | --- | --- | --- | --- |
| 1 / 0 | A | 3 jogadores: 1 Argentina, 2 Argélia | omitida | não medido | Não jogadores: IDs 25,28,32,22,20,19,18,29,17,30,26,31,13; mais uma caixa ao lado da 31 sem ID confirmado. Não jogadores não implica automaticamente pessoa inexistente ou fora do campo. |
| 1 / 0 | B | não medido | omitida | não medido | Árbitro de campo também classificado player; ressalva sobre ID 21 referee; 1 entidade: IDs 22 referee e 23 player na mesma caixa (verificação técnica); Usuário relata todos os jogadores reconhecidos e goleiro corretamente identificado. Sem contagens exatas de acertos por classe. |
| 1 / 0 | C | não medido | omitida | não medido | Árbitro de campo também classificado player; ressalva sobre ID 21 referee; 1 entidade: IDs 22 referee e 23 player na mesma caixa (verificação técnica); Usuário relata todos os jogadores reconhecidos e goleiro corretamente identificado. Sem contagens exatas de acertos por classe. |
| 2 / 80 | A | 9 dos 22 jogadores (avaliação do usuário) | omitida | não medido | IDs 11,16,14: pessoas não relevantes; ID 15 agrupa dois jogadores em uma caixa. Não inferir acertos por subtração. |
| 2 / 80 | B | não medido | correta | não medido | Todos os jogadores e a bola identificados segundo usuário; faltou identificação distinta do juiz. |
| 2 / 80 | C | não medido | correta | não medido | Todos os jogadores e a bola identificados segundo usuário; faltou identificação distinta do juiz. |
| 3 / 160 | A | 3 jogadores | omitida | não medido | Pessoas fora do campo; lista de IDs ambígua na transcrição, preservada em human-review.json. Caixa adicional talvez 14; não 4. |
| 3 / 160 | B | não medido | omitida | não medido | B: IDs 23 e 15 apontados como bandeirinhas, pouco relevantes para análise. Bola atrás do jogador nº 11, omitida. C: mesma avaliação de B; sem contagem de omissões de jogadores informada. |
| 3 / 160 | C | não medido | omitida | não medido | B: IDs 23 e 15 apontados como bandeirinhas, pouco relevantes para análise. Bola atrás do jogador nº 11, omitida. C: mesma avaliação de B; sem contagem de omissões de jogadores informada. |
| 4 / 239 | A | 1 jogador da Argélia | omitida | não medido | {"outside_field_ids": [29, 30, 28, 23, 20, 19, 26, 11, 27, 17, 32], "omitted_players": "1 jogador da Argélia", "role_distinction": "Goleiro e árbitro com mesma marcação dos jogadores", "ball_status": "omitida"} |
| 4 / 239 | B | não medido | omitida | não medido | {"overall": "Identificação correta segundo usuário, com ressalvas abaixo", "goalkeeper": "Usuário em dúvida sobre caixa azul semelhante à dos árbitros; erro não confirmado", "assistant_referees": "Identificados, irrelevantes para análise", "ball_status": "omitida", "ball_visibility": "Usuário acha que está atrás de jogador; localização incerta"} |
| 4 / 239 | C | não medido | omitida | não medido | {"overall": "Identificação correta segundo usuário, com ressalvas abaixo", "goalkeeper": "Usuário em dúvida sobre caixa azul semelhante à dos árbitros; erro não confirmado", "assistant_referees": "Identificados, irrelevantes para análise", "ball_status": "omitida", "ball_visibility": "Usuário acha que está atrás de jogador; localização incerta"} C: mesma avaliação de B. |
| 5 / 319 | A | 1 jogador da Argélia | omitida | não medido | {"non_player_ids": [27, 31, 28, 21, 18, 26, 29, 24, 16, 8, 7], "omitted_players": "1 jogador da Argélia", "role_distinction": "Sem diferenciação de goleiro e juiz", "ball_status": "omitida"} |
| 5 / 319 | B | não medido | omitida | não medido | {"referee": "Sem diferenciação do juiz: caixa verde", "goalkeeper": "Correto segundo usuário", "assistant_referees": "Apenas 1 dos 2 identificado; ambos irrelevantes para análise", "ball_status": "omitida"} |
| 5 / 319 | C | não medido | omitida | não medido | {"referee": "Sem diferenciação do juiz: caixa verde", "goalkeeper": "Correto segundo usuário", "assistant_referees": "Apenas 1 dos 2 identificado; ambos irrelevantes para análise", "ball_status": "omitida"} C: mesma avaliação de B. |
| 6 / 399 | A | 1 jogador da Argentina | omitida | não medido | {"non_player_ids": [22, 19, 21, 25, 17, 11, 26, 23], "omitted_players": "1 jogador da Argentina", "referee": "Usuário relata falta do juiz; não esclarece se omissão ou ausência de distinção", "goalkeeper": "Sem marcação especializada", "ball_status": "omitida"} |
| 6 / 399 | B | não medido | omitida | não medido | {"overall": "Correto segundo usuário, com separação do goleiro e árbitro", "assistant_referee_ids": [17], "assistant_referees_relevance": "Irrelevantes para análise", "ball_status": "omitida"} |
| 6 / 399 | C | não medido | correta | não medido | {"assessment": "Mesma avaliação de B, mas detectou a bola", "ball_status": "correta", "candidate_ids": [25, 26], "correct_candidate_id": null, "false_candidate_count": null, "uncertainty": "Usuário confirmou detecção da bola, mas não especificou qual dos dois candidatos nem avaliou o outro"} |
| 7 / 479 | A | 1 | omitida | não medido | {"irrelevant_detection_ids": [24, 21, 17, 14], "omitted_players": 1, "referee": "Sem diferenciação", "goalkeeper": "Sem diferenciação", "ball_status": "omitida"} |
| 7 / 479 | B | 1 jogador da Argentina perto da detecção 16 | omitida | não medido | {"goalkeeper": "Diferenciado corretamente", "merged_players": {"detection_id": 10, "players_in_box": 2}, "referee": {"detection_id": 18, "assessment": "Sem diferenciação"}, "omitted_players": "1 jogador da Argentina perto da detecção 16", "assistant_referee_ids": [23, 22], "assistant_referees_relevance": "Irrelevantes para análise", "ball_status": "omitida"} |
| 7 / 479 | C | 1 jogador da Argentina perto da detecção 16 | omitida | não medido | {"assessment": "Mesmos apontamentos de B", "ball_status": "omitida"} |
| 8 / 558 | A | 1 Argentina | omitida | não medido | {"irrelevant_ids": [27, 24, 21, 25, 19, 9], "omitted_players": "1 Argentina", "role_distinction": "Sem distinção goleiro/árbitro", "ball_status": "omitida"} |
| 8 / 558 | B | não medido | omitida | não medido | {"player_coverage": "Todos marcados", "goalkeeper": "Correto", "referee": "Correto", "assistant_referees": "Nenhum dos dois detectado; irrelevantes para análise", "ball_status": "omitida"} |
| 8 / 558 | C | não medido | omitida | não medido | {"assessment": "Mesma avaliação de B", "ball_status": "omitida"} |
| 9 / 638 | A | 2: 1 Argentina e 1 Argélia | omitida | não medido | {"irrelevant_ids_confirmed": [24, 28, 11, 23, 22, 3, 7], "overlapping_ids_uncertain": [26, 27], "overlap_note": "Usuário relata caixas sobrepostas na parte superior; números incertos", "omitted_players": "2: 1 Argentina e 1 Argélia", "merged_entities": {"detection_id": 5, "entities": ["jogador Argentina", "árbitro"]}, "goalkeeper": "Sem distinção", "ball_status": "omitida"} |
| 9 / 638 | B | 1 Argélia perto das detecções 8,19,2 | omitida | não medido | {"irrelevant_assistant_referee_id": 21, "wrong_class": {"detection_id": 22, "predicted": "referee", "actual": "segurança"}, "goalkeeper": "Correto", "referee": "Correto", "omitted_players": "1 Argélia perto das detecções 8,19,2", "ball_status": "omitida"} |
| 9 / 638 | C | 1 Argélia, conforme correção explícita ao final da avaliação | correta | não medido | {"assessment": "Mesma avaliação de B, com detecção correta de bola", "omitted_players": "1 Argélia, conforme correção explícita ao final da avaliação", "wrong_class": {"detection_id": 22, "predicted": "referee", "actual": "segurança"}, "irrelevant_assistant_referee_id": 21, "ball_status": "correta"} |
| 10 / 718 | A | 2 Argélia | omitida | 1 | {"irrelevant_ids_confirmed": [16, 25, 24, 19, 18, 2], "irrelevant_id_uncertain": 21, "omitted_players": "2 Argélia", "goalkeeper": "Sem distinção", "false_ball": {"detection_id": 28, "actual": "segurança fora do campo"}, "ball_status": "omitida", "false_ball_candidates": 1} |
| 10 / 718 | B | não medido | omitida | não medido | {"player_coverage": "Todos marcados", "referee": "Correto", "goalkeeper": "Correto", "assistant_referees": "Nenhum identificado; desejável segundo usuário", "ball_status": "omitida"} |
| 10 / 718 | C | não medido | omitida | não medido | {"assessment": "Mesma avaliação de B", "ball_status": "omitida"} |

## Limitações e continuidade

- No quadro 6, C tem dois candidatos: o usuário confirmou a bola, sem identificar qual candidato ou julgar o outro. Não afirmar ausência de falsos positivos.
- A lista de IDs do quadro 3/A, partes do quadro 9/A e do quadro 10/A permanecem incertas. A dúvida sobre o goleiro em 4/B não é erro confirmado.
- Segurança classificado como árbitro, caixas agrupadas e omissões de jogadores permanecem pendentes.
- Goleiro e jogador viram `player`; árbitro vira `referee`; bola vira `ball`. COCO `person` permanece sem papel confirmado no relatório e não é exportado ao Java.
- A otimização V1/V2/V3 pertence a entrega posterior. O limiar escolhido nesta TA-54 continua 0,25; V2 não foi adotada.
- Manter vídeos, imagens e pesos fora do Git; não incorporar arquivos de `sources/`.

## Reprodução

Usar o comando de comparação do [README](../../../README.md#comparação-supervisionada-ta-54) com `--all-frames` e uma pasta nova. Conferir os SHA-256 dos pesos antes de comparar resultados; os nomes dos arquivos não garantem que os pesos são os mesmos. Nenhuma chave de API foi usada.

Os pesos especializados foram obtidos dos IDs públicos descritos no README e registrados no manifesto. As dependências permanecem as do projeto; os resultados publicados não foram recalculados após a correção de hashing e formatação.
