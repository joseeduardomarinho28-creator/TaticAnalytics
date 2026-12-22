# TA-217: `ground_flow` no clipe Noruega–França

**Resultado:** com os mesmos 12 quadros-chave, o `ground_flow` calibrou **1.643 de 1.767 quadros (93,0%)**, contra 618 (35,0%) do método padrão. O limite `max_continuity_metres` continuou em 0,20 m. **A precisão em metros ainda não foi validada**: faltam os cliques independentes do José Eduardo.

A deriva dos quadros-chave é baixa (pior mediana de 0,26 m), mas ela é só um diagnóstico.

**O método ainda não pode ser aceito como está.** Pelo critério registrado antes da medição, a cobertura ficou abaixo de 95%, há uma lacuna de 3,5 s, e um dos seis quadros de validação (1205) caiu dentro dela. A proposta é acrescentar 5 quadros-chave nesses pontos, menos do que os 6 a 8 previstos na TA-216. Nada disso foi implementado.

O `ground_flow` continua opcional. Nenhum padrão, limite ou métrica mudou, e o pipeline completo não foi rodado.

## Critério de aceite (registrado antes de medir qualquer erro)

Este critério foi escrito e versionado antes de rodar a deriva *leave-one-out* e antes de existir qualquer clique de validação. Ele usa as metas da TA-59 sem mudança.

**Quadros de validação**, escolhidos no meio de seis dos onze intervalos entre quadros-chave, onde a propagação está mais longe dos cliques de calibração:

| Quadro | Tempo (s) | Intervalo | Trecho | Pontos sugeridos (números do mapa) |
|---:|---:|---|---|---|
| 82 | 2,8 | 1–162 | bom | 2, 5, 6, 8, 9, 27, 28, 35, 36 |
| 403 | 13,8 | 322–483 | ruim | 2, 5, 6, 8, 9, 27, 28, 35, 36 |
| 563 | 19,3 | 483–643 | ruim | 2, 5, 6, 8, 9, 27, 28, 35, 36 |
| 884 | 30,4 | 804–964 | bom | 2, 5, 6, 8, 9, 27, 28, 35, 36 |
| 1205 | 41,4 | 1125–1285 | ruim | 5, 6, 8, 9, 13, 21 |
| 1687 | 58,0 | 1606–1767 | ruim | 1, 5, 8, 9, 13, 14, 18, 21, 22 |

**O `ground_flow` só é aceito neste clipe se todos os itens passarem:**

1. **Erro por quadro:** em cada um dos 6 quadros, mediana ≤ 1,0 m e máximo ≤ 2,0 m, contando todos os cliques. A estatística global não compensa um quadro reprovado.
2. **Nenhum quadro sem medida:** quadro de validação sem calibração conta como não aprovado. Não se troca o quadro depois de ver o resultado.
3. **Distâncias conhecidas:** erro ≤ 5% nestes nove pares: 8–9, 27–35 e 36–28 nos quadros 403 e 884; 8–9 e 9–6 no quadro 1205; 13–21 no quadro 1687. Se um ponto de um desses pares não for clicado, o par fica sem medida e não pode ser aprovado.
4. **Cobertura:** ≥ 95% dos quadros calibrados e nenhuma lacuna acima de 0,5 s, com `max_continuity_metres` em 0,20 m. Se só este item falhar, a precisão pode ser aprovada, mas a cobertura fica registrada como pendente, e a decisão de usar é do José Eduardo.

A deriva *leave-one-out* é diagnóstico e não substitui os cliques independentes. Referência para leitura: mediana ≤ 1,0 m e máximo ≤ 2,0 m por quadro-chave.

## Dados e método

- Mesmo vídeo (1.767 quadros, 29,075 fps), mesmos 12 quadros-chave e mesma área útil da linha de base da TA-216. A única opção trocada foi `propagation_method`.
- A saída foi para uma pasta local separada. Os hashes do manifesto, das calibrações manuais e do `camera_calibration.json` original são iguais antes e depois.
- A linha de base é o arquivo da execução original. Ela não foi gerada de novo: uma repetição de controle foi iniciada e interrompida perto do quadro 600, por ser lenta. O código que estima a calibração não mudou desde aquela execução; a única alteração posterior em `camera_motion.py` trata da origem dos dados exportados.
- A lente ficou em `k1 = 0` como hipótese, porque a estimativa automática foi inconclusiva, igual à linha de base.

```sh
python src/camera_motion.py --video <clipe.mp4> --calibration <pasta-dos-quadros-chave> \
  --config configs/camera.ground_flow.json --roi 0,60,1920,1140 --no-video \
  --output <copia>/work/camera_motion
python scripts/measure_calibration_continuity.py <copia>
```

## Cobertura

| Intervalo (quadros) | Tempo (s) | Padrão (`orb_keyframe`) | `ground_flow` |
|---|---|---:|---:|
| 1–162 | 0,0–5,6 | 137/160 | 160/160 |
| 162–322 | 5,6–11,1 | 61/159 | 142/159 |
| 322–483 | 11,1–16,6 | 38/160 | 160/160 |
| 483–643 | 16,6–22,1 | 9/159 | 159/159 |
| 643–804 | 22,1–27,7 | 36/160 | 158/160 |
| 804–964 | 27,7–33,2 | 159/159 | 159/159 |
| 964–1125 | 33,2–38,7 | 67/160 | 160/160 |
| 1125–1285 | 38,7–44,2 | 35/159 | **56/159** |
| 1285–1446 | 44,2–49,7 | 49/160 | 160/160 |
| 1446–1606 | 49,7–55,2 | 13/159 | 159/159 |
| 1606–1767 | 55,2–60,8 | 2/160 | 158/160 |
| **Clipe, com os 12 quadros-chave** | | **618/1.767** | **1.643/1.767** |

Motivos dos quadros sem calibração:

| Motivo | Padrão | `ground_flow` |
|---|---:|---:|
| Inconsistência temporal (> 0,20 m) | 1.022 | 0 |
| Quadros-chave discordam (centro ou bordas) | 88 | 0 |
| Sem verificação temporal | 27 | 2 |
| Poucas correspondências ou fonte única fraca | 12 | 0 |
| Fluxo do gramado perdido | – | 122 |
| **Total** | **1.149** | **124** |

- As lacunas são 176–192 (17 quadros, 0,58 s), 712–713, **1148–1250 (103 quadros, 3,5 s)** e 1615–1616. Nelas, faltam pontos confiáveis no gramado para medir o movimento entre dois quadros. Foram 38 passos perdidos no clipe, 26 deles entre 1148 e 1251.
- O passo mediano entre quadros vizinhos caiu de 0,15 m para 0,01 m, e o maior foi de 0,04 m. Isso mostra uma trajetória lisa, **não** uma posição correta: um erro que cresce devagar não aparece nessa medida.
- O `ground_flow` perdeu 36 quadros que o método padrão calibrava (15 em 176–192 e 21 em 1164–1248).
- Nos 570 quadros que os dois métodos calibram, fora os quadros-chave, eles diferem em 0,05 m na mediana e 0,25 m no pior quadro (mediana dentro de cada quadro). Os dois usam os mesmos cliques, então isso também não é validação independente.

**Pontos frágeis:** 648 quadros usam só um dos dois quadros-chave vizinhos, porque há um passo perdido no intervalo. Neles não existe a conferência entre os dois lados. Além disso, a mediana de pontos aceitos no lado mais fraco é 33, perto do mínimo de 30.

## Deriva *leave-one-out* dos quadros-chave

O `camera_motion` não calcula essa medida para o `ground_flow`. O script novo `scripts/measure_ground_flow_drift.py` retira um quadro-chave, propaga a partir dos dois vizinhos e compara o resultado com os cliques retirados. Nenhum clique novo foi necessário.

**O diagnóstico é condicionado à máscara original.** O quadro retirado não serve de âncora nem entra na estimativa da lente, mas ainda influencia o resultado: a calibração dele reposiciona a máscara que o `track_edge` usa para escolher os pontos do gramado nos passos seguintes, como no pipeline. Isso afeta as colunas "Do seguinte" e "Mistura"; a coluna "Do anterior" não depende dele. Portanto, não é um *leave-one-out* totalmente cego.

Erros nos 8 cliques de cada quadro-chave, em metros (mediana / máximo):

| Quadro-chave | Do anterior | Do seguinte | Mistura dos dois |
|---:|---:|---:|---:|
| 162 | 0,16 / 0,285 | perdido | – |
| **322** | perdido | 0,11 / 0,19 | – |
| **483** | 0,08 / 0,22 | 0,10 / 0,29 | 0,10 / 0,20 |
| **643** | 0,10 / 0,28 | perdido | – |
| 804 | perdido | 0,09 / 0,34 | – |
| 964 | 0,13 / 0,30 | 0,16 / 0,34 | 0,09 / 0,32 |
| 1125 | 0,14 / 0,30 | perdido | – |
| **1285** | perdido | 0,24 / 0,37 | – |
| **1446** | 0,26 / 0,34 | 0,20 / 0,33 | 0,17 / 0,29 |
| 1606 | 0,20 / 0,61 | perdido | – |

Em negrito, os quadros que a TA-216 não conseguiu medir.

- As 13 medidas laterais e as 3 misturas ficam bem dentro da referência: a pior mediana é 0,26 m e o pior máximo é 0,61 m. "Perdido" indica um passo perdido no caminho, e não um erro alto.
- Os cliques dos quadros-chave são coerentes entre si. A TA-216 suspeitava de clique impreciso em 483, 643, 1446 ou 1606; esta medida não dá apoio a essa hipótese.
- Para medir, a propagação precisou percorrer 160 ou 161 quadros. O pipeline só aceita até 150, então o limite foi suspenso **apenas dentro do script**. No uso real, a distância até um quadro-chave é menor.
- **Isso não valida a precisão.** Os cliques comparados são da mesma sessão e usam quase os mesmos pontos do campo. Um erro comum a todos eles, ou longe dos pontos clicados, não apareceria.
- O script foi corrigido depois da primeira medição. A máscara que escolhe o gramado ficava desatualizada após passos perdidos, e o 1285 saía sem medida. Agora ela é reposicionada em cada quadro-chave, como no pipeline. Os seis quadros em que isso podia mudar o resultado foram medidos de novo; 162, 643, 1125 e 1606 vêm da primeira medição.

```sh
python scripts/measure_ground_flow_drift.py --video <clipe.mp4> \
  --calibration <pasta-dos-quadros-chave> --roi 0,60,1920,1140 [--keyframes 1285]
```

## Situação de cada item do critério

| Item | Situação |
|---|---|
| 1. Erro por quadro | **Pendente** dos cliques |
| 2. Nenhum quadro sem medida | **Não atendido**: o quadro 1205 está sem calibração |
| 3. Distâncias conhecidas | **Pendente**; os dois pares do quadro 1205 não podem ser medidos agora |
| 4. Cobertura | **Não atendido**: 93,0% e lacunas de 3,5 s e 0,58 s |

O quadro 1205 não foi trocado por outro mais fácil. Os cliques nele continuam úteis: servem para validar esse trecho se ele receber novos quadros-chave.

## Passo a passo dos cliques (José Eduardo)

São 6 quadros e 51 cliques. A ferramenta não mostra nenhuma linha da calibração, para não influenciar os cliques. Os quadros-chave não são alterados.

**1. Abra o PowerShell e cole:**

```powershell
$repo = "<pasta do seu checkout do TaticAnalytics>"  # ajuste antes de colar
cd "$repo\cv_pipeline"
$python = "$env:USERPROFILE\.taticanalytics-venv-calib\Scripts\python.exe"
$clip = "$env:USERPROFILE\Downloads\noruega-franca-60s.mp4"
$chaves = "$env:USERPROFILE\.taticanalytics\calibration\noruega-franca-60s"
$valid = "$env:USERPROFILE\.taticanalytics\validation\noruega-franca-60s"
& $python src/validate_calibration.py collect --video $clip --calibration $chaves --output $valid `
  --frames 82,403,563,884,1205,1687 `
  --frame-points "82:2,5,6,8,9,27,28,35,36" `
  --frame-points "403:2,5,6,8,9,27,28,35,36" `
  --frame-points "563:2,5,6,8,9,27,28,35,36" `
  --frame-points "884:2,5,6,8,9,27,28,35,36" `
  --frame-points "1205:5,6,8,9,13,21" `
  --frame-points "1687:1,5,8,9,13,14,18,21,22"
```

**2. Em cada quadro:**

1. Abrem o quadro e o mapa numerado. No terminal, aperte `Enter` para aceitar os pontos sugeridos.
2. Clique nos pontos na ordem indicada no topo da janela, no centro do cruzamento das linhas. Use a roda do mouse para dar zoom. `U` desfaz o último clique e `R` recomeça o quadro.
3. Se um ponto estiver coberto, aperte `C` e retire o número dele. Não chute. Se o ponto for de um par do item 3 do critério, esse par não poderá ser aprovado.
4. Confira os pontos marcados e aperte `Enter` para salvar.

Pode parar com `Esc` e rodar o mesmo comando depois: os quadros salvos são mantidos.

**3. Calcule os erros, na mesma janela:**

```powershell
$saida = "$env:USERPROFILE\.taticanalytics\ta217"
& $python src/validate_calibration.py evaluate `
  --camera-calibration "$saida\runs\ground_flow\work\camera_motion\camera_calibration.json" `
  --validation $valid --video $clip `
  --json-output "$saida\validacao.json" --markdown-output "$saida\validacao.md"
$r = Get-Content "$saida\validacao.json" -Raw -Encoding UTF8 | ConvertFrom-Json
$r.camera_motion_independent.points.by_frame | ConvertTo-Json
$r.camera_motion_independent.distances.measurements | Format-Table frame_index, label, official_metres, measured_metres, rel_error_pct
$r.camera_motion_independent.uncalibrated_validation_frames
```

O comando `points.by_frame` mostra a mediana e o máximo de cada quadro. A tabela `distances.measurements` mostra as distâncias; para o item 3, valem só os nove pares do critério, com `rel_error_pct` até 5. O último comando deve listar o 1205, que está sem calibração. **Não refaça cliques depois de ver os erros**; se um clique parecer errado, registre o motivo antes.

## Proposta: plano B reduzido (não implementado)

A TA-216 previa de 6 a 8 quadros-chave novos espalhados pelos trechos ruins. Com o `ground_flow`, só as lacunas precisam deles. A simulação abaixo usa os passos perdidos já medidos e supõe que nenhum quadro novo seja rejeitado depois, então é um teto:

| Quadros-chave novos | Cobertura máxima | Maior lacuna |
|---|---:|---:|
| nenhum (hoje) | 93,0% (medida) | 3,5 s |
| 1167, 1190, 1225 | 96,7% | 0,76 s |
| 183, 1167, 1190, 1225, 1240 | 97,3% | 0,41 s |

Ordem sugerida:

1. José Eduardo clica os 6 quadros de validação.
2. Se os 5 quadros mensuráveis passarem, acrescentar os 5 quadros-chave em uma **cópia** da pasta de calibração, com `keyframes.py extract --append`, e rodar o `ground_flow` de novo.
3. Avaliar os 6 quadros com a calibração nova e aplicar o critério acima por inteiro.
4. Só então rodar o pipeline completo no Kaggle.

Se algum dos 5 quadros mensuráveis falhar, a causa precisa ser investigada antes de ampliar a cobertura, e será preciso outro conjunto de validação. Os quadros 724, 1366 e 1526 podem ser reservados para isso.

## Não verificado

- Erro em metros com cliques independentes.
- Efeito nas métricas do jogo, na bola, nos IDs e nos anéis do app, porque o pipeline não foi rodado de novo.
- Cobertura real com os quadros-chave propostos.
- Só este clipe foi medido. Vídeos, quadros, cliques e JSONs ficaram na máquina local.
