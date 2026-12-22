# TA-217: `ground_flow` no clipe Noruega–França

**Resultado: o `ground_flow` está reprovado neste clipe, na configuração testada.** Com os mesmos 12 quadros-chave, ele calibrou 1.643 de 1.767 quadros (93,0%), contra 618 (35,0%) do método padrão, com `max_continuity_metres` em 0,20 m. Nos cliques independentes do José Eduardo, 4 dos 6 quadros passaram, o 1687 reprovou (máximo de 3,20 m) e o 1205 não tem calibração.

**Hipótese principal para o 1687:** a distorção da lente, tratada como zero (`k1 = 0`), pesa mais na borda direita, longe dos pontos clicados no quadro-chave 1767. Um reajuste local, em quadros isolados, corrobora a hipótese, mas não separa quanto do erro vem da propagação.

**A calibração de câmera fixa da TA-65 passou em todos os itens medidos com os mesmos cliques:** 6 de 6 quadros, máximo de 0,41 m e 100% de cobertura. Ela tem um salto isolado no quadro 1717 e depende de código GPL. Nos 6 quadros novos ela passou de novo (máximo de 0,36 m), já com o 1717 rejeitado. O `ground_flow` reprovou de novo, pelos mesmos dois motivos. A câmera física da TA-218, que não usa código GPL, também passou na precisão (máximo de 0,61 m), mas tem uma lacuna de 1,10 s. A recomendação é usar a câmera fixa neste clipe, se o José Eduardo aceitar a condição da GPL, e manter a câmera física como candidata de desenvolvimento sem GPL.

O `ground_flow` continua opcional. Nenhum padrão, limite ou métrica mudou, e nenhum vídeo foi processado para esta análise.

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

## Resultado da validação independente

Erros de posição nos 51 cliques, em metros, contra o critério registrado antes:

| Quadro | Cliques | Mediana | Máximo | Resultado |
|---:|---:|---:|---:|---|
| 82 | 9 | 0,10 | 0,87 | passa |
| 403 | 9 | 0,08 | 1,13 | passa |
| 563 | 9 | 0,08 | 1,31 | passa |
| 884 | 9 | 0,13 | 1,08 | passa |
| 1205 | 6 | – | – | **não aprovado**: sem calibração |
| 1687 | 9 | 0,28 | **3,20** | **reprovado**: máximo acima de 2,0 m |

| Item do critério | Situação |
|---|---|
| 1. Erro por quadro | **Reprovado** no 1687; o 1205 não pôde ser medido |
| 2. Nenhum quadro sem medida | **Não atendido** (1205) |
| 3. Distâncias conhecidas | **Não atendido**: 7 dos 9 pares passam, com erro de até 2,23%; os 2 pares do 1205 ficaram sem medida |
| 4. Cobertura | **Não atendido**: 93,0% e lacunas de 3,5 s e 0,58 s |

Erro relativo dos pares: no 403, 0,52%, 1,34% e 1,40%; no 884, 0,86%, 1,33% e 2,23% (ordem 8–9, 27–35, 36–28); no 1687, 1,56% (13–21). Fora dos nove pares, duas distâncias do 1687 passam de 5% (7,3% e 6,1%), ambas com o ponto 5.

## Por que o 1687 falha

- **O erro está de um lado só.** Os cinco pontos da área esquerda e o ponto 9 erram até 0,29 m. O canto 1 erra 0,78 m, o ponto 8, 1,16 m, e o ponto 5 (linha do meio no alto, à direita), 3,20 m.
- **Só o quadro-chave 1767 o calibra.** Há um passo perdido em 1615, então o 1606 não chega até ele e não existe conferência entre os dois lados.
- **O ponto 5 fica longe dos cliques do 1767.** Levado para a imagem do 1767, ele cai cerca de 500 px fora da região clicada e já fora da imagem. Ali a calibração é extrapolada.
- **Ruído comum de clique não basta.** Uma simulação com 2 px de ruído nos cliques do 1767 dá erro de até 1,55 m nesse ponto em 95% dos casos. Retirar qualquer clique do 1767, inclusive a tangente 10, mantém o erro em 3,0 m ou mais.
- **A distorção da lente é a hipótese principal, corroborada por um reajuste local.** Ajustei a calibração do próprio quadro só com os outros cliques e medi o ponto deixado de fora, sem propagação nenhuma:

| Ponto deixado de fora | Erro com `k1 = 0` | Erro com `k1 = -0,032` |
|---|---:|---:|
| Canto 2, nos quadros 82, 403, 563 e 884 | 0,97 a 1,29 m | 0,10 a 0,13 m |
| Ponto 5, no 1687 (sem 5, 8 e 1) | 2,43 m | 0,92 m |

O valor −0,032 vem da TA-65 e não foi escolhido com estes cliques. A hipótese também é coerente com o canto 2 ser o pior ponto dos quatro quadros aprovados. Há uma ressalva: os cliques dos 12 quadros-chave, sozinhos, preferem um valor menor (−0,012 a −0,016) e quase não distinguem os dois, porque nenhum deles está num canto do campo. O teste também não passa pela propagação: ele não decompõe os 3,20 m entre lente, extrapolação, clique e propagação, nem mostra o que o `ground_flow` faria com o novo `k1`.

## Comparação com a câmera fixa da TA-65

O arquivo de 11/12 ainda existe. Ele foi avaliado com o mesmo comando `evaluate` e os mesmos cliques; nenhuma calibração foi gerada.

| Quadro | `ground_flow`: mediana / máximo | Câmera fixa: mediana / máximo |
|---:|---:|---:|
| 82 | 0,10 / 0,87 | 0,16 / 0,33 |
| 403 | 0,08 / 1,13 | 0,15 / 0,41 |
| 563 | 0,08 / 1,31 | 0,19 / 0,32 |
| 884 | 0,13 / 1,08 | 0,13 / 0,38 |
| 1205 | sem calibração | 0,15 / 0,22 |
| 1687 | 0,28 / 3,20 | 0,21 / 0,32 |
| **Cobertura** | 93,0% | **100%** |
| **Nove pares** | 7 medidos, até 2,23% | 9 medidos, até 1,94% |

- **Diferença de método:** ela supõe uma câmera parada, que só gira e aproxima. Uma posição de câmera e um `k1` (−0,032) valem para o clipe inteiro.
- **Os cliques não entraram no ajuste.** O arquivo é de 11/12 e os cliques são de 22/12. As **imagens** dos 6 quadros entraram: o método procura as linhas brancas em cada quadro. O 1205 também estava na amostra de 200 quadros do primeiro ajuste global, que estima a posição e o `k1`; não verifiquei se ele ficou entre os 155 quadros finais. Os outros cinco não estavam na amostra.
- **Um defeito encontrado:** nos dados salvos, o passo entre quadros vizinhos fica acima de 0,20 m em 1717 e 1718 (1,33 m e 1,48 m), o que indica erro no quadro 1717. Outros três passos não têm medida. Esse arquivo não passou pela verificação temporal do pipeline, então o 1717 precisa ser rejeitado antes do uso, sem preenchimento.
- **Dependência GPL:** o experimento usa o detector e as tabelas de pontos e linhas do PnLCalib (GPL-2.0 ou posterior). O código não pode entrar no repositório sem reescrever essa parte e resolver a licença. O arquivo foi usado só localmente, como calibração externa; se isso basta para um uso além do teste é decisão do José Eduardo.
- **O pipeline já rodou com esse arquivo** em 11/12: 1.767 quadros calibrados e 2 quadros vazios.

O critério foi escrito para o `ground_flow`. Aqui ele serve como comparação, não como aceite formal da câmera fixa.

## Segunda validação: seis quadros novos

O José Eduardo clicou os 6 quadros novos em 22/12. Os arquivos salvos foram avaliados com o mesmo `evaluate`; a própria avaliação não gerou calibração, e nada foi ajustado depois de ver os erros. O arquivo da câmera física foi gerado à parte, na TA-218. Na câmera fixa, a matriz do 1717 foi retirada em uma cópia local, sem preenchimento, como já estava decidido antes dos cliques. O 1717 não é quadro de validação, então isso não muda nenhum erro abaixo.

**Cliques salvos contra o pedido:** 52 pedidos e 52 salvos, mas não são os mesmos pontos em quatro quadros.

| Quadro | Pedidos | Salvos | Diferença |
|---:|---:|---:|---|
| 724 | 9 | 9 | nenhuma |
| 1212 | 7 | 7 | sem o 27, com o 7 |
| 1366 | 10 | 9 | sem o 12 |
| 1526 | 9 | 9 | sem o 12, com o 7 |
| 1680 | 9 | 9 | nenhuma |
| 1738 | 8 | 9 | com o 7 a mais |

O ponto 7 é o centro do campo. O motivo das trocas não foi registrado. Nenhum dos nove pares usa os pontos 7, 12 ou 27 desses quadros, então todos os pares continuam mensuráveis. Todos os cliques salvos entraram na conta.

Erros em metros, mediana / máximo:

| Quadro | Homografia original (`orb_keyframe`) | `ground_flow` | Câmera fixa, sem o 1717 | Câmera física (TA-218) |
|---:|---:|---:|---:|---:|
| 724 | sem calibração | 0,23 / 0,85 | 0,16 / 0,33 | 0,11 / 0,23 |
| 1212 | sem calibração | sem calibração | 0,14 / 0,20 | 0,14 / 0,61 |
| 1366 | sem calibração | 0,10 / 0,90 | 0,15 / 0,32 | 0,09 / 0,22 |
| 1526 | sem calibração | 0,11 / 0,33 | 0,14 / 0,33 | 0,09 / 0,22 |
| 1680 | sem calibração | 0,25 / **3,24** | 0,20 / 0,36 | 0,14 / 0,31 |
| 1738 | sem calibração | 0,19 / 1,14 | 0,23 / 0,34 | 0,21 / 0,37 |

| Item do critério | Homografia original | `ground_flow` | Câmera fixa, sem o 1717 | Câmera física (TA-218) |
|---|---|---|---|---|
| 1. Erro por quadro | sem medida | **reprovado** no 1680 | passa nos 6 | passa nos 6 |
| 2. Nenhum quadro sem medida | **não atendido**: faltam os 6 | **não atendido**: falta o 1212 | atendido | atendido |
| 3. Nove pares, erro ≤ 5% | **não atendido**: 0 medidos | **não atendido**: 7 medidos, até 2,16% | atendido: 9 medidos, até 1,87% | atendido: 9 medidos, até 1,85% |
| 4. Cobertura ≥ 95% e lacunas ≤ 0,5 s | **não atendido**: 35,0% e 5,43 s | **não atendido**: 93,0% e 3,54 s | atendido: 1.766 de 1.767 (99,9%) e 0,03 s | **não atendido**: 1.705 de 1.767 (96,5%), mas lacuna de 1,10 s |
| **Resultado** | **não aprovada** | **reprovado** | **passa nos quatro itens** | **precisão aprovada, cobertura pendente** |

- **Homografia original:** os seis quadros caem em trechos que ela não calibra. Este teste mostra falta de cobertura e não diz nada sobre a precisão dela onde calibra.
- **`ground_flow`:** o 1680 repete o padrão do 1687, com o maior erro no ponto 5 (3,24 m) e os outros oito até 1,13 m. Isso confirma a falha no trecho final com cliques novos, mas não testa a hipótese da lente. Fora dos nove pares, duas distâncias do 1680 passam de 5% (7,6% e 6,3%), ambas com o ponto 5.
- **Câmera fixa:** nenhum ponto passa de 0,36 m, e nenhuma das 56 distâncias conhecidas passa de 5%. As ressalvas da seção anterior continuam: três passos entre quadros sem medida, dependência GPL e imagens já usadas no ajuste por quadro.
- **Câmera física da TA-218:** foi gerada pelo trabalho da TA-218 a partir dos 12 quadros-chave, com `k1 = -0,0259`. Refiz a avaliação e o resultado é igual ao que a TA-218 salvou. Só a lacuna falha: 32 quadros seguidos (596–627), rejeitados pela verificação temporal de 0,20 m. A segunda maior tem 14 quadros (1749–1762, 0,48 s). O pior ponto é o 5 do 1212 (0,61 m), e nenhuma das 56 distâncias passa de 5%. Pelo critério, quando só a cobertura falha, a precisão pode ser aprovada e a decisão de usar é do José Eduardo.
- **Ordem dos arquivos:** a calibração da câmera física foi salva às 13h35, dois minutos depois dos cliques (13h33). O relatório da TA-218 proíbe usar esses cliques no ajuste e o arquivo declara só os 12 quadros-chave, mas não refiz a geração para confirmar.

## Passo a passo dos cliques (concluído em 22/12)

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

## Recomendação

1. **Para este clipe, usar a câmera fixa**, com o quadro 1717 rejeitado e sem preenchimento. É a única das quatro que passou em todos os itens, e não exige quadros-chave. Falta o José Eduardo decidir se aceita a condição da GPL: o arquivo pode ser usado localmente como calibração externa, mas o código não entra no repositório.
2. **Manter a câmera física da TA-218 como candidata de desenvolvimento sem GPL.** Neste clipe ela tem precisão parecida, mas a lacuna de 596–627 reprova o aceite completo. Falta resolver essa lacuna sem afrouxar o limite de 0,20 m nem preencher quadros. A generalização para o produto não foi verificada: só este clipe foi medido. Usá-la neste clipe, mesmo com a lacuna, é decisão do José Eduardo.
3. **Não adotar o `ground_flow` nem a homografia original neste clipe.** O `ground_flow` continua opcional e nenhum padrão muda.
4. **Deixar o plano B do `ground_flow` como último recurso.** Se for usado, começar pela lente, sem cliques novos: rodar de novo com `camera_motion.lens_k1` em −0,032. Ainda não se sabe se a lacuna de 1148–1250 continua com o novo `k1`, porque ela só foi medida com `k1 = 0`. Meça a cobertura dessa rodada primeiro; os quadros-chave abaixo foram escolhidos com as lacunas de `k1 = 0` e só devem ser clicados onde a lacuna permanecer ou, no caso do 1650, se o trecho final continuar sem conferência entre dois quadros-chave.

**Os 12 quadros de validação já foram vistos.** Qualquer método ajustado depois destes resultados precisa de quadros novos; estes servem só como teste de regressão. A independência dos 6 novos é dos **cliques**: eles estão fora dos quadros-chave atuais e propostos e do ajuste global da câmera fixa. As imagens deles não são inéditas: já alimentaram o ajuste por quadro da câmera fixa e o fluxo do `ground_flow`.

O critério continua o mesmo: mediana ≤ 1,0 m e máximo ≤ 2,0 m em cada quadro, nenhum quadro sem medida, nove pares com erro ≤ 5%, cobertura ≥ 95% e lacunas ≤ 0,5 s.

### Validação nova (cliques concluídos em 22/12)

| Quadro | Motivo | Pontos |
|---:|---|---|
| 724 | trecho com um só quadro-chave | 2, 5, 6, 8, 9, 27, 28, 35, 36 |
| 1212 | dentro da lacuna | 5, 6, 8, 9, 13, 21, 27 |
| 1366 | meio de 1285–1446 | 1, 5, 6, 8, 9, 12, 13, 14, 21, 22 |
| 1526 | meio de 1446–1606 | 1, 5, 8, 9, 12, 13, 14, 21, 22 |
| 1680 | trecho que falhou | 1, 5, 8, 9, 13, 14, 18, 21, 22 |
| 1738 | fim do clipe | 1, 8, 9, 13, 14, 18, 21, 22 |

Nove pares: 8–9, 27–35 e 36–28 no 724; 8–9 e 9–6 no 1212; 8–9 e 13–21 no 1366; 13–21 no 1526 e no 1738.

```powershell
$repo = "<pasta do seu checkout do TaticAnalytics>"  # ajuste antes de colar
cd "$repo\cv_pipeline"
$python = "$env:USERPROFILE\.taticanalytics-venv-calib\Scripts\python.exe"
$clip = "$env:USERPROFILE\Downloads\noruega-franca-60s.mp4"
$chaves = "$env:USERPROFILE\.taticanalytics\calibration\noruega-franca-60s"
$valid2 = "$env:USERPROFILE\.taticanalytics\validation\noruega-franca-60s-v2"
& $python src/validate_calibration.py collect --video $clip --calibration $chaves --output $valid2 `
  --frames 724,1212,1366,1526,1680,1738 `
  --frame-points "724:2,5,6,8,9,27,28,35,36" `
  --frame-points "1212:5,6,8,9,13,21,27" `
  --frame-points "1366:1,5,6,8,9,12,13,14,21,22" `
  --frame-points "1526:1,5,8,9,12,13,14,21,22" `
  --frame-points "1680:1,5,8,9,13,14,18,21,22" `
  --frame-points "1738:1,8,9,13,14,18,21,22"
```

### Quadros-chave do plano B (só se a alternativa for escolhida)

São 6 quadros novos e 46 cliques. **É preciso, sim, um quadro-chave perto do fim: o 1650.** Ele fica depois do passo perdido em 1615 e dá um segundo lado de conferência a quase todo o trecho 1616–1767. O 1196 substitui o 1190 da proposta anterior porque mostra mais pontos fora da linha do meio.

| Quadro | Para que serve | Pontos |
|---:|---|---|
| 183 | lacuna 176–192 | 2, 5, 6, 8, 9, 27, 28, 36 |
| 1167 | lacuna 1148–1250 | 5, 6, 8, 9, 27, 35, 36 |
| 1196 | lacuna 1148–1250 | 5, 6, 8, 9, 13, 21, 27 |
| 1225 | lacuna 1148–1250 | 5, 6, 8, 9, 13, 21, 22, 27 |
| 1240 | lacuna 1148–1250 | 5, 6, 8, 9, 13, 21, 22, 27 |
| 1650 | fim do clipe | 1, 5, 8, 9, 13, 14, 19, 21 |

Teto de cobertura simulado: 97,4% (1.721 quadros), com lacuna máxima de 0,41 s. Os pontos visíveis no 1212 e em 183, 1167, 1196, 1225, 1240 e 1650 foram estimados pelas calibrações salvas, sem abrir o vídeo; no quadro, use `C` para trocar o que não aparecer.

Na mesma janela do comando anterior:

```powershell
$planob = "$env:USERPROFILE\.taticanalytics\calibration\noruega-franca-60s-planob"
if (Test-Path $planob) { Write-Host "A pasta do plano B já existe; não copie de novo." } else { Copy-Item $chaves $planob -Recurse }
& $python src/keyframes.py extract --video $clip --output $planob --append --frames 183,1167,1196,1225,1240,1650
& $python src/keyframes.py calibrate $planob
```

O `calibrate` abre só os quadros pendentes. Ele não sugere pontos por quadro: digite os números da tabela. A pasta original não é alterada.

## Não verificado

- Geração da câmera física da TA-218: avaliei o arquivo salvo, sem refazer o ajuste.
- Generalização da câmera física e da câmera fixa para outros clipes e para o produto.
- Precisão da homografia original nos seis quadros novos: ela não calibra nenhum deles.
- Precisão do plano B: não foi rodado.
- Precisão em imagens que os métodos nunca viram: as dos seis quadros novos já alimentaram o ajuste por quadro da câmera fixa e o fluxo do `ground_flow`.
- Três passos entre quadros vizinhos da câmera fixa continuam sem medida.
- Se o 1205, que entrou no primeiro ajuste global da câmera fixa, ficou entre os 155 quadros finais.
- Quanto do erro do 1687 vem da lente e quanto vem da propagação, e se a lacuna de 1148–1250 continua com o novo `k1`.
- Efeito de `lens_k1` no `ground_flow`: só foi medido em quadros isolados, sem rodar a propagação.
- Efeito nas métricas do jogo, na bola, nos IDs e nos anéis do app, porque o pipeline não foi rodado de novo.
- Cobertura real com os quadros-chave propostos.
- Só este clipe foi medido. Vídeos, quadros, cliques e JSONs ficaram na máquina local.
