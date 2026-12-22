# TA-216: quadros sem jogadores no clipe Noruega–França

**Conclusão:** 1.149 dos 1.151 quadros sem jogador exportado (99,8%) são quadros **sem calibração de câmera**. Neles o rastreador continua vendo, em média, 22,5 jogadores. A calibração existe para esses quadros, mas é descartada pela verificação temporal do `camera_motion` (`max_continuity_metres` = 0,20 m), que responde sozinha por 1.022 quadros. O exportador não zera nenhum quadro: as regras da TA-122 tiram 193 de cerca de 13.700 observações de jogador (1,4%). Não há corte de câmera nem trecho fora do campo nas janelas ruins.

Nada no pipeline mudou nesta tarefa. Nenhuma regra foi ligada e nenhuma métrica foi alterada.

## Dados e método

- Execução analisada: a do clipe de 60 s (1.767 quadros, 29,075 fps, 1920×1200) que gerou o `tracking.json` citado na issue. Foram usados a pasta `work/batches` (18 lotes), o `work/camera_motion/camera_calibration.json` e o `summary.json`. Os arquivos foram só lidos; nada foi gravado na pasta da execução.
- O novo script `cv_pipeline/scripts/measure_frame_stages.py` conta os jogadores por quadro em cada etapa. Ele recebe a pasta da execução e não abre o vídeo:

  ```sh
  python scripts/measure_frame_stages.py <pasta-da-execucao> --replay-export --json <saida.json>
  ```

- Com `--replay-export`, o script roda de novo a classificação de times e as regras do exportador (`apply_export_rules`), com os mesmos parâmetros de `run_pipeline`. A reexecução bateu com o `tracking.json` em **1.767 de 1.767 quadros** (0 divergências), e os totais por regra são os do `summary.json`.
- Etapas contadas, só para jogadores (classes `player` e `goalkeeper`):
  1. **Vistos:** identidades que o rastreador devolveu no quadro (`lifecycle.observed`). Em quadros sem calibração entram todas as detecções utilizáveis. Em quadros calibrados, o filtro de campo anterior ao rastreador já rodou.
  2. **Calibrado:** se o quadro tem homografia.
  3. **Em metros:** trilhas com posição em metros aceita pelo filtro de campo, com margem de 1 m.
  4. **Confirmados:** dessas trilhas, as já confirmadas pelo rastreador.
  5. **Regras do exportador:** time ausente, trilha curta, salto de velocidade (TA-122), limite de jogadores por quadro e bola parada (desligada). O salto por dois vizinhos (TA-158) fica desligado por padrão e não rodou.
  6. **Exportados:** jogadores no `tracking.json`.

## Contagem por etapa (médias por quadro, janelas de 5 s)

| Janela (s) | Quadros | Calibrados | Vistos | Em metros | Confirmados | Exportados | Quadros sem jogador | Omitidos pelo exportador |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| 0–5 | 145 | 127 | 22,1 | 19,4 | 19,0 | 18,9 | 20 | limite 21, trilha curta 8, salto 9 |
| 5–10 | 145 | 55 | 21,6 | 8,2 | 8,2 | 8,3 | 90 | – |
| 10–15 | 146 | 44 | 24,5 | 6,6 | 6,6 | 6,6 | 102 | salto 4 |
| **15–20** | 145 | **22** | 21,1 | 3,1 | 3,1 | 3,3 | **123** | – |
| **20–25** | 145 | **3** | 22,1 | 0,5 | 0,5 | 0,5 | **142** | trilha curta 2 |
| 25–30 | 146 | 104 | 22,6 | 16,1 | 16,1 | 15,6 | 42 | limite 2, trilha curta 3, salto 8 |
| **30–35** | 145 | **136** | 22,5 | 21,1 | 21,0 | 20,4 | **9** | limite 32, trilha curta 11, salto 29 |
| 35–40 | 146 | 24 | 23,0 | 3,7 | 3,7 | 3,5 | 122 | limite 5, salto 20 |
| 40–45 | 145 | 59 | 21,9 | 9,0 | 9,0 | 8,9 | 86 | limite 6, salto 6 |
| 45–50 | 145 | 30 | 22,3 | 4,6 | 4,6 | 4,4 | 115 | limite 3, salto 15 |
| **50–55** | 146 | **4** | 22,2 | 0,6 | 0,6 | 0,6 | **142** | salto 4 |
| 55–60 | 145 | 9 | 22,9 | 1,4 | 1,4 | 1,4 | 136 | salto 2 |
| 60–60,8 | 23 | 1 | 22,9 | 1,0 | 1,0 | 0,9 | 22 | trilha curta 3 |
| **Clipe** | 1.767 | 618 | 22,4 | 7,8 | 7,7 | 7,6 | 1.151 | limite 69, trilha curta 27, salto 97 |

Leitura:

- A coluna **Vistos** fica entre 21 e 25 em todas as janelas, boas e ruins. O detector e o rastreador veem os jogadores o tempo todo.
- A queda acontece entre **Vistos** e **Em metros**, e acompanha a coluna **Calibrados**. Num quadro calibrado ficam, em média, 22,2 jogadores em metros (13.698 observações em 618 quadros). Num quadro sem calibração, o pipeline grava zero trilhas (`pipeline._run_tracking_batches` só serializa trilhas quando `calibrated` é verdadeiro).
- Entre **Em metros** e **Exportados** a diferença é pequena em todas as janelas. Às vezes os exportados superam os confirmados, porque o voto de tipo transforma alguns árbitros em jogadores.

## Causas separadas

Cada quadro sem jogador foi atribuído à primeira etapa em que a contagem chega a zero.

| Causa | Quadros sem jogador | Parcela |
|---|---:|---:|
| (b) Calibração ausente ou rejeitada | 1.149 | 99,8% |
| Trilhas ainda não confirmadas (início do clipe) | 2 | 0,2% |
| (a) Descarte no exportador | 0 | 0% |
| (c) Rastreador não vê jogadores | 0 | 0% |
| (d) Corte de câmera ou trecho sem campo | 0 medido, no máximo 10 | ≤ 0,9% |

- **(a) Exportador.** Ele omite 193 observações de jogador no clipe inteiro: 97 por salto de velocidade, 69 pelo limite de jogadores e 27 por trilha curta. Nenhum quadro fica vazio por causa disso. As omissões se concentram nos trechos bons, como 30–35 s, que é onde há jogadores para omitir.
- **(c) Detector e rastreador.** Nos 1.149 quadros sem calibração o rastreador vê, em média, 22,5 jogadores. Em nenhum desses quadros a contagem de vistos é zero.
- **(d) Cortes ou trechos sem campo.** Nos quadros sem calibração, os dois quadros-chave casam com a imagem com uma mediana de 603 *inliers* ORB no lado mais fraco, mais do que nos quadros aceitos (mediana de 498,5). Só 10 quadros têm o motivo "poucas correspondências confiáveis", todos entre 35 e 45 s, e mesmo neles o rastreador vê jogadores. Quadros extraídos do vídeo, olhados só localmente e não versionados, mostram o mesmo plano aberto da câmera principal aos 2 s e aos 32 s (bons) e aos 17, 19, 22, 24, 52 e 54 s (ruins): campo inteiro na largura, os 22 jogadores visíveis, sem replay nem corte. Nos trechos ruins a câmera acompanha a jogada em panorâmica. Ao fundo, os painéis de LED trocam de anúncio entre os quadros.
- **(b) Calibração.** Motivos dos 1.149 quadros sem homografia, segundo o `camera_calibration.json`:

| Motivo | Quadros |
|---|---:|
| Inconsistência temporal (passo entre quadros vizinhos acima de 0,20 m) | 1.022 |
| Quadros-chave discordam (mediana > 2 m, ou borda > 4 m) | 88 |
| Fonte única sem verificação temporal | 27 |
| Poucas correspondências confiáveis | 10 |
| Fonte única fraca (< 100 *inliers*) | 2 |

**Causa dominante:** a rejeição temporal da calibração por quadro, com 1.022 de 1.151 quadros vazios (89%).

## Por que a verificação temporal rejeita tanto

O `camera_motion` (método `orb_keyframe`) estima cada quadro propagando os dois quadros-chave calibrados à mão que o cercam e misturando os dois resultados. São 12 quadros-chave, um a cada cerca de 160 quadros (5,5 s): 1, 162, 322, 483, 643, 804, 964, 1125, 1285, 1446, 1606 e 1767. A verificação temporal mede quanto o gramado estático "anda" entre dois quadros vizinhos depois de compensado o movimento da câmera. Acima de 0,20 m, os extremos do passo e os trechos curtos não confirmados são anulados. Nenhuma matriz é interpolada.

A cobertura de cada intervalo entre quadros-chave acompanha o quanto as duas propagações discordam entre si. As tabelas e os números desta seção saem do script versionado `cv_pipeline/scripts/measure_calibration_continuity.py`, que lê só o `camera_calibration.json` da execução:

```sh
python scripts/measure_calibration_continuity.py <pasta-da-execucao> --json <saida.json>
```

Os *inliers* do lado mais fraco citados na causa (d) também vêm dele. Em todas essas medianas, os quadros-chave calibrados à mão ficam de fora.

| Intervalo (quadros) | Tempo (s) | Calibrados | Discordância mediana entre os 2 quadros-chave (m) | Passo mediano entre vizinhos (m) | Passo p90 (m) |
|---|---|---:|---:|---:|---:|
| 1–162 | 0,0–5,6 | 137/160 | 0,08 | 0,05 | 0,17 |
| 162–322 | 5,6–11,1 | 61/159 | 0,21 | 0,13 | 0,32 |
| 322–483 | 11,1–16,6 | 38/160 | 0,51 | 0,15 | 0,76 |
| 483–643 | 16,6–22,1 | 9/159 | 0,62 | 0,37 | 1,05 |
| 643–804 | 22,1–27,7 | 36/160 | 0,39 | 0,20 | 0,55 |
| 804–964 | 27,7–33,2 | 159/159 | 0,04 | 0,03 | 0,06 |
| 964–1125 | 33,2–38,7 | 67/160 | 0,20 | 0,13 | 0,35 |
| 1125–1285 | 38,7–44,2 | 35/159 | 1,06 | 0,12 | 1,16 |
| 1285–1446 | 44,2–49,7 | 49/160 | 0,41 | 0,22 | 0,68 |
| 1446–1606 | 49,7–55,2 | 13/159 | 0,56 | 0,25 | 0,76 |
| 1606–1767 | 55,2–60,8 | 2/160 | 0,61 | 0,31 | 0,64 |

- Nos quadros aceitos, a discordância mediana é de 0,09 m e o passo mediano de 0,04 m. Nos quadros rejeitados por inconsistência temporal, a discordância mediana é de 0,43 m e o passo mediano de 0,27 m.
- Os passos estão perto do limite, não muito acima dele. No clipe inteiro, 651 de 1.591 passos medidos passam de 0,20 m, 436 passam de 0,30 m e 223 passam de 0,50 m.
- No intervalo 1125–1285 os *inliers* caem (mediana de 74 no lado mais fraco). É ali que estão os quadros com quadros-chave discordando e com poucas correspondências.
- A medição de deriva *leave-one-out* do próprio relatório (campo `drift.leave_one_out` do `camera_calibration.json`, gravado pelo `camera_motion`, lido direto e não recalculado pelos scripts) só pôde ser feita em 4 dos 12 quadros-chave (162, 804, 964 e 1606), com mediana de 0,16 m e máximo de 1,79 m no 1606. Não há medição independente dos quadros-chave 322 a 643 e 1285 a 1446, que cercam os piores trechos. Também não há cliques independentes de validação (`--validation`) para este clipe.

Hipóteses, não verificadas: propagar ao longo de até 160 quadros com a câmera em panorâmica, gramado com pouca textura estável e painéis de LED animados piora a homografia propagada; e o clique de algum quadro-chave (483, 643, 1446 ou 1606) pode estar impreciso, o que faria as duas propagações discordarem nos dois intervalos vizinhos.

### Afrouxar o limite não resolve

O mesmo script simula o critério com os erros de continuidade gravados. A simulação reproduz 616 dos 618 quadros calibrados com o limite atual (o resgate por ponte, que ficou de fora da simulação, recupera os outros 2). Com outros limites, valores aproximados:

| `max_continuity_metres` | Quadros calibrados | 15–20 s | 20–25 s | 50–55 s |
|---:|---:|---:|---:|---:|
| 0,20 (atual) | ~616 (35%) | 22 | 3 | 4 |
| 0,30 | ~780 (44%) | 27 | 19 | 11 |
| 0,50 | ~1.032 (58%) | 37 | 39 | 54 |
| 0,75 | ~1.339 (76%) | 84 | 87 | 76 |
| 1,00 | ~1.492 (84%) | 127 | 90 | 123 |

As janelas ruins só se recuperam com o limite em 0,75 m ou mais. A 29 fps, um passo de 0,75 m entre quadros equivale a cerca de 22 m/s de velocidade aparente para um jogador parado. Isso contaminaria distância, velocidade e *sprints*, e a própria regra de salto da TA-122 passaria a cortar jogadores. A TA-109 já recomenda não subir `max_continuity_metres` só para ganhar cobertura.

## Proposta de correção

Nada abaixo foi implementado. Em ordem de recomendação:

1. **Reforçar os quadros-chave nos trechos ruins (sem mudar código).** Revisar os cliques dos quadros-chave 483, 643, 1446 e 1606 e acrescentar quadros-chave novos no meio dos intervalos 322–804 e 1125–1767, chegando a cerca de 80 quadros (2,7 s) de espaçamento ali. São de 6 a 8 cliques novos, com o fluxo `keyframes.py extract --append` da TA-109. Reservar de 4 a 6 quadros independentes para `--validation` antes de olhar o resultado.
   - Risco: trabalho manual. Se a causa for a propagação longa e não o clique, a melhora pode ser parcial. A calibração é só uma parte: o pipeline precisa rodar de novo inteiro (cerca de 75 min na GPU do Kaggle), porque o filtro de campo antes do rastreador e a bola dedicada dependem da calibração.
2. **Testar `propagation_method = ground_flow` (TA-59) neste clipe, sem torná-lo padrão.** Ele já existe e é opcional. No clipe da TA-59, a cobertura passou de 7,9% para 70,6% com as mesmas 11 referências, e para 99,1% com 16, mantendo o limite de 0,20 m.
   - Risco: lá a precisão métrica ainda está pendente (3 de 6 quadros independentes passaram). A troca exige a mesma validação independente antes de valer para este clipe.
3. **Suavização temporal da homografia (código novo, muda resultados).** Por exemplo: estimar a trajetória da câmera com as duas propagações e o movimento entre quadros, e aceitar o quadro quando a estimativa suavizada for coerente, em vez de anular os dois extremos de cada passo acima do limite.
   - Risco: pode esconder um erro real de calibração atrás de uma trajetória lisa. Precisa de cliques independentes e de regressão sintética, e merece uma issue própria.
4. **No app, independentemente do item escolhido:** diferenciar "sem calibração neste trecho" de "sem jogadores". Hoje os anéis somem sem explicação. O `tracking.json` não diz quais quadros estão vazios por falta de calibração; o `summary.json` e o `camera_calibration.json` dizem. Um indicador por trecho, no espírito das TA-183 e TA-202, evita que o usuário leia o vazio como ausência de jogadores. Desenhar anéis sem metros, direto das caixas do rastreador, também seria possível, mas é um caminho de dados novo e não resolve as métricas.

**Não fazer:** subir `max_continuity_metres` (ver a simulação acima) nem preencher os quadros rejeitados copiando ou interpolando posições.

### Métricas que mudariam com os itens 1 a 3

- `calibrated_frames` e `uncalibrated_frames` (hoje 618 e 1.149) e `export.empty_frames` (hoje 1.151, 65,1%).
- Jogadores por quadro: média de 7,6 hoje. Nos trechos bons a média é de 19 a 21, que é a referência de um quadro calibrado.
- Distância, velocidade, *sprints*, cobertura por região (TA-188), linha do tempo de posse e a parcela observado×estimado (TA-195), porque todas usam posições em metros.
- Bola: a detecção dedicada só roda em quadros calibrados (426 quadros com bola hoje, 24,1%), então essa contagem também mudaria.
- Omissões do exportador: devem crescer em número absoluto, porque haverá mais observações para filtrar. A proporção deve ficar perto do 1,4% atual.
- Identidades: com mais quadros calibrados, `lifecycle` e o número de IDs exportados (32 jogadores hoje) podem mudar.

## Limitações e o que não foi verificado

- Em quadros calibrados, o filtro de campo roda antes do rastreador, então "vistos" e "em metros" não separam bem o filtro de campo do detector nesses quadros. Isso não afeta a conclusão, porque os quadros vazios são, todos menos 2, quadros sem calibração.
- A simulação de limites (`measure_calibration_continuity.py`) é aproximada: não refaz o resgate por ponte nem recalcula as homografias, que exigiriam o vídeo e os quadros-chave. Os valores servem para ordem de grandeza.
- A causa dos passos altos (propagação longa ou clique impreciso) não foi isolada. Isso pede o item 1 ou 2 com validação independente.
- Só o clipe Noruega–França foi medido.
- Nenhum vídeo, quadro, JSON de partida ou caminho pessoal foi versionado. Os quadros extraídos ficaram só na máquina local.
