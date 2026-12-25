# TA-133: de onde vem o tremor que causa descartes por velocidade

**Etapa 1 (medição) e proposta. Nada no pipeline, no contrato ou no limite de 40 km/h mudou.**

**A maior parcela é o tremor vertical do ponto dos pés**, segundo o modelo usado aqui: 55% a 61% dos descartes nas duas execuções com calibração boa. As caixas medidas apontam para o mesmo lado: quando o descarte começa, a base da caixa se move bem mais que o topo. No `teste_partida` há uma segunda causa, fora da lista da issue: o vídeo parece ter **quadros repetidos**, cerca de um a cada cinco (26%). A calibração só domina na execução com a calibração mais fraca. Quanto dos descartes é corrida real não foi possível medir.

**Proposta:** (A) não processar os quadros repetidos e (B) aplicar uma média centrada de 0,1 s (3 quadros), sem atravessar saltos persistentes, antes da regra de velocidade. **B muda o contrato v1. A também muda, se for feita dentro do pipeline; convertendo o clipe antes, o texto do contrato continua valendo.** Na simulação, os descartes caem de 730 para 122 (`teste_partida`, A + B) e de 125 para 57 (Noruega, só B).

## Resultado dos testes A1 e A1c (24/12/2026)

As seções abaixo são a medição e a proposta originais, feitas por simulação. Depois delas, o caminho A1 (converter o clipe antes) foi testado no `teste_partida`, com o rastreamento rodado de novo no Colab (GPU L4) e a calibração renumerada, não refeita.

- **A1:** clipe inteiro sem os quadros repetidos: 966 quadros a 23,22 fps, mantendo os 41,6 s.
- **A1c:** clipe cortado antes do quadro original 1141, onde o player da gravação de tela foi pausado: 911 quadros a 23,976 fps. É a comparação principal.

No critério da conversão, saíram 282 dos 1.248 quadros, 229 deles até o 1140. A contagem de 243 usada no resto deste relatório vem de um detector que falhava nos trechos parados.

| Até o quadro original 1140 | atual (30 fps) | A1 (23,22 fps) | A1c (23,976 fps) |
|---|---:|---:|---:|
| Quadros | 1.140 | 911 | 911 |
| Descartes por velocidade (jogador) | 730 | 311 | 331 |
| Descartes por mil posições | 30,1 | 16,1 | 17,1 |
| Descartes por velocidade (árbitro / bola) | 3 / 229 | 0 / 179 | 0 / 183 |
| Lacunas nas trilhas de jogador | 566 | 346 | 359 |
| Distância, `java_core` (m) | 1.742,3 | 1.875,7 | 1.852,1 |
| Saltos persistentes barrados (proxy) | 23 de 23 | 20 de 20 | 14 de 15 |
| Passos > 40 km/h (taxa declarada) | 0 | 0 | 0 |
| Passos > 40 km/h se o tempo for 23,976 fps | não se aplica | 29 | 0 |
| IDs de jogador | 57 | 48 | 53 |
| Posse atribuída a jogadores (s) | 6,0 | 6,89 | 5,8 |
| Posse time 1 / time 2 (s) | 2,57 / 4,00 | 2,84 / 4,22 | 2,54 / 3,71 |
| Quadros com bola exportada | 666 | 533 | 530 |
| Validador | passa | passa | passa |

Do atual para o A1c, os descartes de jogador caem de 730 para 331 e as lacunas de 566 para 359. As conferências automáticas de sincronia do A1c (hash do vídeo, calibração, contagem de quadros, taxa, `frame_id`, `timestamp`, modelos e parâmetros) passaram.

Ressalvas:

- **Nenhuma rodada foi comparada com gabarito.** A tabela não diz qual delas está mais correta.
- No A1c, 14 de 15 saltos persistentes foram barrados; um passou.
- A posse do time 2 vai de 4,00 para 3,71 s, e não há gabarito para dizer qual valor está certo.
- O A1c tem 53 IDs de jogador, contra 48 do A1 e 57 do atual.
- **A diferença de posse do A1 no clipe inteiro** (de 6,17 / 4,00 para 2,84 / 6,59 s) se concentra no trecho pausado. Ali a posse é de um único jogador, de camisa verde, que na execução atual herda o time de branco por uma troca de identidade na trilha: o time é decidido uma vez por trilha. O A1 tem o mesmo defeito em outras trilhas, o que não mexeu na posse até o 1140, mas afeta o time atribuído.
- O A1 está cerca de 3% abaixo da taxa do conteúdo, o que afrouxa o limite de velocidade. Reexportar as posições dele a 23,976 fps, sem rodar o rastreador de novo, dá 359 descartes, não 311.
- A execução atual e as novas rodaram em ambientes diferentes (Kaggle e Colab).
- É um clipe só.

**Decisão:** os vídeos de entrada serão baixados ou gravações de tela, então a remoção de quadros repetidos virou a tarefa TA-246. A decisão sobre B (média de 0,1 s) continua aberta.

## O que foi medido

| Execução salva | Quadros | Calibração | Descartes de jogador | Por mil posições |
|---|---:|---|---:|---:|
| `teste_partida` (Argentina × Argélia, TA-130 `agnostic`) | 1.248 | cliques propagados | 730 | 29 |
| Noruega, câmera fixa (Colab) | 1.767 | câmera fixa (TA-65) | 125 | 3 |
| Noruega, 12 cliques | 618 calibrados | cliques propagados | 97 | 7 |

As duas execuções da Noruega usam o mesmo vídeo; não são amostras independentes.

O script [`measure_position_jitter.py`](../../scripts/measure_position_jitter.py) aplica a regra real (`apply_export_rules`) às posições salvas, retirando uma origem de erro por vez. "Tremor" é o que uma curva suave de 0,5 s não acompanha. A parcela de cada origem é a média de todas as ordens de retirada (Shapley), porque um descarte costuma ter mais de uma causa.

Conferências:

- Os descartes de jogador reproduzem o `summary.json` das três execuções.
- As caixas da Noruega, reprojetadas, devolvem as posições salvas com erro zero.
- A distância calculada fica a menos de 1 m da do `java_core` real publicada na TA-195 (1.745,67 e 1.746,19 m; 914,85 e 914,61 m).

## Descartes por origem, segundo o modelo

Cada linha é o que o modelo atribui ao retirar um componente calculado, não uma medida direta. Entre parênteses, o intervalo de 95% ao reamostrar jogadores (IDs).

| Componente retirado | `teste_partida` | Noruega, câmera fixa | Noruega, 12 cliques |
|---|---:|---:|---:|
| Resíduo vertical do ponto dos pés | **55%** (49–61) | **61%** (48–71) | 33% (17–51) |
| Quadros repetidos (cadência inferida) | 26% (23–29) | não simulado¹ | não simulado¹ |
| Tremor da calibração | 3% (1–6) | 17% (10–31) | **46%** (33–62) |
| Resíduo horizontal do ponto dos pés | 0% (−2–1) | 1% (−1–3) | 2% (−3–7) |
| Resto, sem causa atribuída | 16% (10–22) | 21% (4–33) | 20% (3–41) |

¹ Na Noruega, a simulação rodou sem correção de cadência. O detector de quadros repetidos aponta um candidato, não confirmado (quadro 894).

O intervalo não cobre a escolha do método. Variando a janela (0,3 a 0,7 s) e o tamanho mínimo do salto (0,6 a 1,5 m), o resíduo vertical fica entre 39% e 60%, 35% e 72%, e 22% e 38%, na ordem das colunas. No `teste_partida` ele continua sendo o maior em todos os casos. Na Noruega com câmera fixa, com salto mínimo de 0,6 m, o resto passa à frente (47% contra 35%).

### Resíduo vertical (modelado)

- É o que sobra da posição em metros depois de descontar o tremor estimado da calibração e uma curva suave de 0,5 s, convertido para a direção vertical da imagem.
- Ele inclui tudo o que é rápido nessa direção: erro da caixa, pé que sobe na passada, atraso do rastreador, erro de calibração não descontado e **movimento real rápido**. Por isso a parcela não é uma medida do erro da caixa.
- Um pixel na vertical vale cerca de 9 cm no campo; na horizontal, 4 cm. A 30 fps, 40 km/h são 37 cm por quadro, ou cerca de 4 px na vertical.

### Movimento das caixas (medido)

Aqui os números vêm direto das bordas salvas, no quadro em que cada descarte começa. São caixas **cruas do detector** no `teste_partida`, ligadas às trajetórias por proximidade, e caixas **do rastreador** na Noruega. As colunas não são comparáveis entre si.

| No início do descarte | `teste_partida` | Noruega, câmera fixa | Noruega, 12 cliques |
|---|---:|---:|---:|
| Inícios analisados | 428 | 82 | 76 |
| Movimento da base (mediana) | 5,9 px | 4,5 px | 2,2 px |
| Movimento do topo (mediana) | 1,4 px | 0,7 px | 0,7 px |
| Base anda mais que o dobro do topo | 83% | 76% | 59% |
| Outra caixa sobreposta (no geral) | 13% (5%) | 51% (9%) | 16% (10%) |

- Isso é coerente com mudança na altura da caixa, mais do que com deslocamento da caixa inteira. É uma associação: não diz quantos descartes a altura causou.
- Com as posições das caixas cruas do detector, o `teste_partida` teria 1.364 descartes na simulação, não 730. O rastreador parece reduzir o problema.
- **Não separado:** erro do detector ou pé que sobe na passada. Os dois movem a base, e separá-los exige marcar o contato com o chão à mão.

### Quadros repetidos (cadência inferida)

- **Medido:** no `teste_partida`, 243 de 1.247 quadros são quase idênticos ao anterior, em geral a cada 5.
- **Inferido:** isso sugere conteúdo de cerca de 24 fps gravado a 30. Não há registro da origem do vídeo que confirme, e o limiar de semelhança foi escolha minha.
- Se for isso, passam cerca de 41 ms entre dois quadros diferentes, mas a regra conta 33 ms. O limite de 40 km/h funcionaria como 32 km/h nesses passos.
- A simulação que usa o tempo inferido tira 324 dos 730 descartes (44%). **Ela é permissiva:** supõe quadros igualmente espaçados e usa sempre o maior entre o tempo inferido e o nominal, então só pode afrouxar a regra. Leia 324 e os 26% da tabela como estimativas otimistas.
- Retirar os quadros repetidos, sem essa folga, deixa 385 descartes. Parte da queda vem de haver menos posições: por mil posições, vai de 29 para 19.
- Na Noruega, o mesmo detector, aplicado à parte às diferenças entre quadros já salvas, aponta **um candidato, o quadro 894**. Ele não foi conferido no vídeo. A atribuição da Noruega rodou sem correção de cadência, então o efeito desse quadro não foi medido.
- Também na Noruega, há 113 intervalos de 50 ms, mas o deslocamento medido neles é o de um passo normal, o que sugere irregularidade do carimbo de tempo.

### Calibração

- Na mesma partida, trocar os 12 cliques pela câmera fixa reduz os descartes por mil posições de 7 para 3.
- Reprojetar as mesmas caixas com duas outras calibrações (TA-222 e TA-218) dá 109 e 107 descartes, contra 125. Isso é coerente com os 105 estimados ao retirar só o tremor da calibração.
- A parcela supõe que a câmera se move suavemente. Para checar, comparei o tremor das posições com o tremor estimado da calibração. A inclinação deu 0,65, 0,82 e 0,94: perto de 1 é coerente com erro de calibração, perto de 0 com tremida real da câmera.
- Essa inclinação é só um indício. Ela usa as mesmas matrizes e a mesma janela da estimativa, o rastreador também pode reduzi-la, e não há referência independente. **Não é a fração de erro nem corrige as parcelas**, e não serve de teto ou piso.
- Só o tremor rápido aparece aqui. O desvio lento da calibração não foi medido.

### Saltos persistentes e movimento real

- Um detector próprio encontrou 24, 9 e 2 saltos de pelo menos 1 m em que a trajetória muda de lugar e fica lá. Em 7, 3 e 0 deles há outra pessoa rastreada a até 2 m, o que é compatível com troca de identidade. **Nenhum foi conferido no vídeo.**
- Dos descartes do resto, 81 de 115, 24 de 26 e 4 de 19 ficam até 30 quadros depois de um desses saltos. Os outros 34, 2 e 15 não têm explicação.
- **Quanto é movimento real não foi medido, e estes números não dão limite para ele.** Corrida ou mudança brusca de direção pode estar tanto no resto quanto nos resíduos vertical e horizontal.
- A velocidade suavizada pelo modelo nos descartes tem mediana de 21, 19 e 18 km/h, contra 6 a 8 km/h no geral. É coerente com descartes mais frequentes em quem corre, mas depende da mesma suavização.

## Proposta

Tudo nesta tabela é **simulação sobre execuções prontas**. Sem gabarito, as colunas são indicadores indiretos (proxies), não medidas de acerto:

- **Descartes e lacunas:** quanto a regra omite, não se a posição está certa.
- **Distância (proxy):** soma no estilo do `java_core`, calculada em Python, com a média de 0,2 s que ele já aplica. Há duas diferenças: o Java só soma quadros `IN_PLAY` e escolhe a janela pelos `timestamp` do arquivo; aqui todos os quadros contam, e a janela tem um número fixo de quadros, calculado pelo FPS nominal.
- **Saltos barrados (proxy):** saltos do detector próprio com algum descarte do mesmo jogador até 5 quadros depois. Não são trocas de identidade confirmadas.
- **Passos > 40:** passos consecutivos acima de 40 km/h com as coordenadas da simulação, sem arredondar.

| Execução | Variante | Descartes | Lacunas | Distância (proxy, m) | Saltos barrados (proxy) | Passos > 40 |
|---|---|---:|---:|---:|---:|---:|
| `teste_partida` | hoje | 730 | 566 | 1.746 | 24 de 24 | 5 |
| | A: sem quadros repetidos | 385 | 385 | 1.847 | 22 de 24 | 6 |
| | B: média de 0,1 s com corte | 231 | 240 | 1.936 | 24 de 24 | 1 |
| | **A + B** | **122** | **196** | **1.971** | **23 de 24** | **1** |
| | A + média de 0,2 s com corte | 91 | 179 | 1.965 | 23 de 24 | 0 |
| | A + média de 0,2 s sem corte | 45 | 160 | 1.984 | 7 de 24 | 1 |
| Noruega, câmera fixa | hoje | 125 | 133 | 2.807 | 9 de 9 | 3 |
| | **B: média de 0,1 s com corte** | **57** | **86** | **2.807** | **9 de 9** | **0** |
| | média de 0,2 s com corte | 26 | 63 | 2.785 | 9 de 9 | 0 |
| | média de 0,2 s sem corte | 9 | 56 | 2.789 | 2 de 9 | 1 |
| Noruega, 12 cliques | hoje | 97 | 880 | 915 | 2 de 2 | 4 |
| | **B: média de 0,1 s com corte** | **19** | **811** | **919** | **2 de 2** | **1** |

**A + B não sai limpo:** um salto deixa de ser barrado (23 de 24), e resta um passo acima de 40 km/h. Esse passo é de 40,01 km/h sem arredondar e, com as duas casas do JSON, o maior passo cai para 39,90. O validador real não foi rodado sobre o arquivo simulado.

### A. Não processar os quadros repetidos

**Muda o contrato se for feito dentro do pipeline.** O [contrato v1](../../../docs/reference/tracking-json-v1.md) manda processar todos os quadros do clipe, sem amostragem. O [sidecar de calibração](../../../docs/reference/calibration-sidecar-v1.md) exige o mesmo número de quadros alinhados e o mesmo FPS nominal, e o desktop só aceita o arquivo se o FPS bater com o do vídeo (diferença de até 0,001). Um `tracking.json` a 24,16 fps não casa com o vídeo de 30.

Há dois caminhos:

- **A1. Converter o clipe antes:** gerar um vídeo novo sem os repetidos e tratá-lo como o original. O texto do contrato continua valendo para esse clipe, mas ele tem outro hash e outra numeração, e a calibração precisa ser refeita ou renumerada. Depois disso, os metadados do sidecar (hash do vídeo, FPS e contagem de quadros) precisam ser gerados de novo a partir do clipe convertido.
- **A2. Pular os quadros dentro do pipeline:** exige mudar o contrato, o sidecar, o publicador e o desktop.

Sugiro testar A1 primeiro. Nos dois, seriam cerca de 19% menos quadros para processar.

### B. Média centrada de 0,1 s, cortada nos saltos persistentes

**Muda o contrato:** a posição exportada deixa de ser o ponto dos pés observado no quadro. Na simulação, o deslocamento típico é de 1 a 2 cm, 4 a 9 cm no percentil 95 e até 1,3 m em casos isolados. Quadro sem detecção continua sem posição.

Preferi 0,1 s a 0,2 s porque move menos as posições e quase não altera a distância (proxy) da Noruega. O custo são 31 descartes a mais em cada clipe principal.

### O que conferir antes de adotar

| | A: sem quadros repetidos | B: média de 0,1 s com corte |
|---|---|---|
| **Número dos quadros** | `frame_id` de 1 a n sem buracos no clipe novo; calibração com a mesma numeração; nenhum quadro bom removido, sobretudo com câmera parada | `frame_id` e lista de quadros iguais aos de hoje; nenhuma posição criada em quadro sem detecção |
| **Tempo** | `timestamp = frame_id / frame_rate` com a taxa nova; duração total preservada; janelas de 0,2 s e 0,5 s com outra quantidade de quadros | `timestamp` sem mudança; janela de 3 quadros conferida em outras taxas; a média usa um quadro futuro, então só vale em processamento posterior |
| **Sincronia com o vídeo** | sobreposição conferida no início, no meio e no fim do clipe; FPS e contagem de quadros iguais entre vídeo, `tracking.json` e sidecar; `video_sha256` do sidecar igual ao hash do clipe convertido (o `tracking.json` não tem campo de hash do vídeo; o hash dele é outro, o do próprio arquivo) | marcador comparado com o jogador em corrida, giro e parada, porque a posição sai do ponto observado |
| **Posse** | comparar antes e depois: a confirmação (0,3 s) e a tolerância sem bola (0,2 s) contam tempo, mas a continuidade depende de `frame_id`; o limite de velocidade da bola também usa a taxa nova | comparar antes e depois: o jogador é suavizado e a bola não, o que pode mudar quem está mais perto dela |
| **Validador** | rodar no arquivo final com a taxa declarada; conferir o passo restante próximo de 40 km/h | rodar no arquivo final, com coordenadas arredondadas; conferir os passos nas bordas dos cortes |

Nenhum desses itens foi verificado nesta etapa.

**Não recomendo:**

- Média simples, sem corte: tem menos descartes, mas deixa de barrar a maioria dos saltos persistentes (sobram 7 de 24 e 2 de 9 com 0,2 s) e pode exportar trocas de identidade como corrida.
- Suavizar só na decisão e exportar a posição original: passos acima de 40 km/h ficariam no arquivo, e o validador o recusaria.
- Subir o limite: deixa o ruído entrar (TA-82).

## Riscos

- **Sem gabarito de posição.** Menos descartes não prova posição mais certa. A distância (proxy) do `teste_partida` sobe 12,9% com A + B, e não sei quanto disso é corrida real.
- O corte depende de um detector de saltos novo, com limiar de 1 m escolhido por mim e poucos casos (24, 9 e 2). Ele precisa de revisão no vídeo antes de ser adotado.
- A foi simulada retirando quadros de uma execução pronta. O rastreador, rodando sem eles, pode dar outro resultado.
- Detectar quadro repetido em câmera parada pode errar: um falso positivo apaga um quadro bom.
- A média corta curvas curtas, e o `java_core` já suaviza a distância. Pés no ar (goleiro da TA-64) continuam com erro: a média não corrige isso.
- São dois vídeos de transmissão. A velocidade máxima de 0,5 s do `teste_partida`, também calculada em Python, subiria de 22 para 31 km/h.

## Decisão para o José Eduardo

1. **Quadros repetidos (A):** decidido. A1 foi testado e a remoção virou a TA-246 (ver [o resultado](#resultado-dos-testes-a1-e-a1c-24122026)).
2. **Média de 0,1 s com corte (B):** aceitar que o contrato passe a entregar posição suavizada? Recomendo decidir só **depois** de conferir no vídeo os 33 saltos persistentes dos dois clipes principais.

## O que falta

- **Clipe Argentina × Argélia de 60 s:** há calibração (`ta222/argentina`), mas nenhum rastreamento salvo. Para incluí-lo, é preciso rodar o pipeline no Kaggle ou Colab com essa calibração, gravando `work/batches` e as caixas, como na execução da Noruega.
- **Caixas do rastreador no `teste_partida`:** não foram salvas. O ponto dos pés foi recuperado da posição em metros, e as bordas vêm das caixas cruas do detector.
- Marcação manual do contato com o chão, para separar detector de passada e validar a geometria com pontos independentes (pendências da TA-64).

## Reprodução

Os JSON completos ficam fora do repositório, em `~/.taticanalytics/ta133/`. Cada execução leva cerca de um minuto, sem modelo nem GPU.

```bash
cd cv_pipeline; D=~/.taticanalytics
python scripts/measure_position_jitter.py $D/outputs/ta130/kaggle-run/agnostic/work/batches \
  $D/camera_motion/teste_partida/camera_calibration.json --fps 30 --video teste_partida.mp4 \
  --detections $D/outputs/ta130/kaggle-run/deteccoes/deteccoes.json
N=$D/outputs/noruega/colab
python scripts/measure_position_jitter.py $N/analise/base/work/batches \
  $N/calibracao/camera_calibration.json --fps 29.075284198424967 --boxes $N/analise/base/boxes \
  --other-calibration $D/ta222/noruega/camera_calibration.json \
  --other-calibration $D/ta218/camera_calibration.json
N=$D/outputs/noruega/analise/base
python scripts/measure_position_jitter.py $N/work/batches \
  $N/work/camera_motion/camera_calibration.json --fps 29.075284198424967 --boxes $N/boxes
```

A sensibilidade foi medida mudando `HALF_WINDOW_SECONDS` e `JUMP_METRES` no script. A comparação dos intervalos de 50 ms foi uma conferência avulsa, fora do script.
