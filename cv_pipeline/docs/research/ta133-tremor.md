# TA-133: de onde vem o tremor que causa descartes por velocidade

**Etapa 1 (medição) e proposta. Nada no pipeline, no contrato ou no limite de 40 km/h mudou.**

**A maior causa é a base da caixa do jogador**, que sobe e desce alguns pixels sem que o topo se mova: 55% a 61% dos descartes nas duas execuções com calibração boa. No `teste_partida`, a segunda causa não estava na lista da issue: o vídeo **repete um quadro a cada cinco** (26%). A calibração só domina quando é ruim. A corrida real, sozinha, explica no máximo cerca de 5% nas execuções com calibração boa, mas gasta metade da folga até os 40 km/h.

**Proposta:** (A) ignorar os quadros repetidos na entrada e (B) aplicar uma média centrada de 0,1 s (3 quadros), sem atravessar saltos persistentes, antes da regra de velocidade. Os descartes cairiam de 730 para cerca de 122 (`teste_partida`) e de 125 para 57 (Noruega). A distância subiria 12,9% no primeiro e não mudaria no segundo.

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

## Descartes por origem

Entre parênteses, o intervalo de 95% ao reamostrar jogadores (IDs).

| Origem | `teste_partida` | Noruega, câmera fixa | Noruega, 12 cliques |
|---|---:|---:|---:|
| Base da caixa (profundidade) | **55%** (49–61) | **61%** (48–71) | 33% (17–51) |
| Quadros repetidos | 26% (23–29) | não há | não há |
| Calibração | 3% (1–6) | 17% (10–31) | **46%** (33–62) |
| Lados da caixa | 0% (−2–1) | 1% (−1–3) | 2% (−3–7) |
| Resto: saltos que persistem e movimento rápido | 16% (10–22) | 21% (4–33) | 20% (3–41) |

O intervalo não cobre a escolha do método. Variando a janela (0,3 a 0,7 s) e o tamanho mínimo do salto (0,6 a 1,5 m), a base da caixa fica entre 39% e 60%, 35% e 72%, e 22% e 38%, na ordem das colunas. No `teste_partida` ela continua sendo a maior em todos os casos. Na Noruega com câmera fixa, com salto mínimo de 0,6 m, o resto passa à frente (47% contra 35%).

### Caixa e ponto dos pés

- Um pixel na vertical vale cerca de 9 cm no campo; na horizontal, 4 cm. A 30 fps, 40 km/h são 37 cm por quadro: 4 px bastam.
- No quadro em que o descarte começa, a base se move 5,9 px (`teste_partida`) e 4,5 px (Noruega, câmera fixa), na mediana. O topo se move 1,4 e 0,7 px. A base anda mais que o dobro do topo em 83% e 76% dos casos: é a altura da caixa que muda, não o jogador inteiro.
- Há outra caixa sobreposta em 13% e 51% dos inícios, contra 5% e 9% no geral. Na Noruega, a oclusão é parte relevante.
- **O rastreador ajuda.** Com as caixas cruas do detector, o `teste_partida` teria 1.364 descartes, não 730.
- **Não separado:** erro do detector ou pé que sobe na passada. Os dois movem a base da caixa, e separá-los exige marcar o contato com o chão à mão.

### Quadros repetidos

- No `teste_partida`, 243 de 1.247 quadros são quase idênticos ao anterior, em geral a cada 5: conteúdo de cerca de 24 fps gravado a 30.
- Entre dois quadros diferentes passam 41 ms, mas a regra conta 33 ms. O limite efetivo cai de 40 para cerca de 32 km/h.
- Corrigir só isso tira 324 dos 730 descartes (44%). A parcela de 26% é menor porque divide com a base da caixa os descartes que têm as duas causas.
- A Noruega não tem quadros repetidos. Tem 113 intervalos de 50 ms, mas o deslocamento neles é o de um passo normal: é irregularidade do carimbo de tempo.

### Calibração

- Na mesma partida, trocar os 12 cliques pela câmera fixa reduz os descartes por mil posições de 7 para 3.
- Reprojetar as mesmas caixas com duas outras calibrações (TA-222 e TA-218) dá 109 e 107 descartes, contra 125. Isso é coerente com os 105 estimados ao retirar só o tremor da calibração.
- A parcela supõe que a câmera se move suavemente. O teste dessa hipótese (1 = erro de calibração, 0 = tremida real da câmera) deu 0,65, 0,82 e 0,94. No `teste_partida`, os 3% devem ser lidos como teto.
- Só o tremor rápido aparece aqui. Desvio lento da calibração não causa descarte e não foi medido.

### Troca de identidade e movimento real

- Há 24, 9 e 2 saltos de pelo menos 1 m em que a trajetória muda de lugar e fica lá. Em 7, 3 e 0 deles há outra pessoa rastreada a até 2 m, o que é compatível com troca de identidade. **Nenhum foi conferido no vídeo.**
- Dos descartes do resto, 81 de 115, 24 de 26 e 4 de 19 ficam até 30 quadros depois de um desses saltos.
- O que sobra (34, 2 e 15 descartes: 5%, 2% e 15%) é o teto para movimento real rápido.
- A velocidade suavizada nos descartes tem mediana de 21, 19 e 18 km/h, contra 6 a 8 km/h no geral. O filtro retira principalmente quem está correndo: o tremor só precisa completar a diferença.

## Proposta

| Execução | Variante | Descartes | Lacunas | Distância (m) | Saltos persistentes ainda barrados |
|---|---|---:|---:|---:|---:|
| `teste_partida` | hoje | 730 | 566 | 1.746 | 24 de 24 |
| | A: sem quadros repetidos | 385 | 385 | 1.847 | 22 |
| | B: média de 0,1 s com corte | 231 | 240 | 1.936 | 24 |
| | **A + B** | **122** | **196** | **1.971** | **23** |
| | A + média de 0,2 s com corte | 91 | 179 | 1.965 | 23 |
| | A + média de 0,2 s sem corte | 45 | 160 | 1.984 | 7 |
| Noruega, câmera fixa | hoje | 125 | 133 | 2.807 | 9 de 9 |
| | **B: média de 0,1 s com corte** | **57** | **86** | **2.807** | **9** |
| | média de 0,2 s com corte | 26 | 63 | 2.785 | 9 |
| | média de 0,2 s sem corte | 9 | 56 | 2.789 | 2 |
| Noruega, 12 cliques | hoje | 97 | 880 | 915 | 2 de 2 |
| | **B: média de 0,1 s com corte** | **19** | **811** | **919** | **2** |

A distância já inclui a média de 0,2 s que o `java_core` aplica.

**A. Ignorar os quadros repetidos na entrada** e declarar a taxa real (24,15 fps no `teste_partida`). O formato do JSON, o limite e o validador ficam iguais. Também seriam cerca de 19% menos quadros para processar.

**B. Média centrada de 0,1 s, cortada nos saltos persistentes**, antes da regra de velocidade. Isso **muda o que o contrato entrega**: a posição deixa de ser a observada. O deslocamento típico é de 1 a 2 cm, 4 a 9 cm no percentil 95 e até 1,3 m em casos isolados. Continua sem inventar posição em quadro sem detecção.

Preferi 0,1 s a 0,2 s porque move menos as posições e mantém a distância da Noruega. O custo são 31 descartes a mais em cada clipe principal.

**Não recomendo:**

- Média simples, sem corte: tem os melhores números, mas esconde a maioria dos saltos persistentes (sobram 7 de 24 e 2 de 9) e exporta possíveis trocas de identidade como corrida.
- Suavizar só na decisão e exportar a posição original: os passos acima de 40 km/h continuariam no arquivo, e o validador o recusaria.
- Subir o limite: deixa o ruído entrar (TA-82).

## Riscos

- **Sem gabarito de posição.** Menos descartes não prova posição mais certa. A alta de 12,9% vem sobretudo de trechos antes omitidos, e não sei quanto dela é corrida real.
- O corte depende de um detector de saltos novo, com limiar de 1 m escolhido por mim e poucos casos (24, 9 e 2). Ele precisa de revisão no vídeo antes de ser adotado.
- A proposta A foi simulada retirando quadros de uma execução pronta. O rastreador, rodando sem eles, pode dar outro resultado.
- Detectar quadro repetido em câmera parada pode errar: um falso positivo apaga um quadro bom.
- A média corta curvas curtas, e o `java_core` já suaviza a distância. Pés no ar (goleiro da TA-64) continuam com erro: a média não corrige isso.
- São dois vídeos de transmissão. A velocidade máxima de 0,5 s do `teste_partida` subiria de 22 para 31 km/h, porque hoje os trechos mais rápidos são interrompidos.

## Decisão para o José Eduardo

1. Aprovar A (quadros repetidos)? Recomendo sim; não muda o contrato.
2. Aprovar B (média de 0,1 s com corte), aceitando que a posição exportada passe a ser suavizada? Recomendo sim, **depois** de conferir no vídeo os 33 saltos persistentes.

Se aprovar só A, o `teste_partida` já cai para cerca de 385 descartes e nada muda na Noruega.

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
