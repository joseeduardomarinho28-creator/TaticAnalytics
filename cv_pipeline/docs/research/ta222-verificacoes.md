# TA-222: verificações da câmera fixa

**Resumo.** A câmera fixa automática funciona nos clipes para os quais foi feita. **Ela ainda não é segura fora deles.** Em um trecho de outro estádio e em dois clipes com cortes, aceitou quadros errados sem avisar. O método continua desligado por padrão, e nenhum parâmetro foi mudado nestas verificações.

| Verificação | Resultado |
|---|---|
| a. 1920 × 1080 e 1280 × 720 | **Passou** |
| b. Câmera quase parada | **Passou vendo o meio-campo. Vendo só uma área, não inicia** (para com erro) |
| c. Conferência com ORB | **Argentina passou; Noruega reprovou** no item da lacuna |
| d. Cortes | **Reprovou:** aceitou quadros errados em 2 de 3 clipes |
| e. Outros estádios (SoccerNet-GSR) | **Reprovou:** 6 de 7 trechos não iniciaram e 1 foi aceito errado |
| f. Pipeline completo no Colab | Executado em 2 clipes: mais quadros com saída. **Não há verdade para dizer qual método acerta mais** |

**Recomendação:** usar só em clipe sem cortes, da câmera principal alta e distante, e sempre olhar o vídeo de verificação. Antes de ampliar o uso, faltam três mudanças, em outra tarefa: pontos de partida para câmeras baixas e próximas, recusa de câmera errada sobre grama texturizada e detecção de cortes.

## a. Resoluções

Os vídeos originais têm 1920 × 1200, com faixas pretas. Em 1920 × 1080, só as faixas foram retiradas, sem mudar a escala da imagem. **O teste real de redução é o de 1280 × 720.** Os cliques foram reescalados junto.

| Clipe | Tamanho | Quadros aceitos | Maior passo | Pior mediana / pior clique |
|---|---|---:|---:|---:|
| Noruega, 15 quadros clicados | original | 1.767 de 1.767 | 0,06 m | 0,14 / 0,29 m |
| | 1920 × 1080 | 1.767 de 1.767 | 0,08 m | 0,15 / 0,29 m |
| | 1280 × 720 | 1.767 de 1.767 | 0,04 m | 0,15 / 0,29 m |
| Argentina, 8 quadros clicados | original | 1.789 de 1.789 | 0,11 m | 0,22 / 0,55 m |
| | 1920 × 1080 | 1.789 de 1.789 | 0,13 m | 0,22 / 0,55 m |
| | 1280 × 720 | 1.789 de 1.789 | 0,13 m | 0,22 / 0,49 m |

O vídeo menor saiu de um original nítido. Uma transmissão gravada em 720p, com mais compressão, não foi testada.

## b. Câmera quase parada

A falha foi reproduzida, mas **a causa não é o pouco giro: é não ver o meio-campo.** Aqui foi testada só a inicialização (posição, lente e 12 quadros), em comparação com a câmera do clipe inteiro ou com a câmera sintética conhecida.

| Teste | Giro no trecho | Iniciou | Pior mediana / pior ponto |
|---|---|---:|---:|
| Noruega, 11 janelas de 150 quadros (cerca de 5 s) | 0,3° a 8,5° | 11 de 11 | 0,07 / 0,23 m |
| Argentina, 11 janelas de 150 quadros | 1,0° a 13,4° | 11 de 11 | 0,09 / 0,25 m |
| Sintético, vendo o meio-campo | 0°, 2°, 5°, 10° e 20° | 5 de 5 | 0,09 / 0,21 m |
| Sintético, vendo só a área esquerda | 0°, 2°, 5°, 10° e 20° | **0 de 5** | parou com erro |

- As 22 janelas reais mostram o círculo central, inteiro ou em boa parte. **Nenhuma testa a visão só da área**, então essa falha só foi vista em linhas desenhadas.
- Não corrigi: seria preciso mudar a busca inicial, o que pode mudar o resultado dos clipes reais. A falha é segura, porque para com erro.
- Isso corrige o que eu tinha escrito no PR: "câmera quase parada" não era a causa.

## c. Conferência com ORB

As poses são as mesmas do pipeline. Só a medida do movimento muda: ORB na imagem, que não inicia os quadros. O limite é o de sempre, 0,20 m.

| Clipe | Aceitos com ORB | Maior lacuna | Passos acima do limite | Maior passo | Meta (95% e 0,5 s) |
|---|---:|---:|---:|---:|---|
| Noruega | 1.701 de 1.767 (96,3%) | 35 quadros, 1,20 s | 30 | 0,48 m | cobertura sim, **lacuna não** |
| Argentina | 1.789 de 1.789 (100%) | nenhuma | 0 | 0,09 m | **atendida** |

- **Argentina:** a dúvida sobre o LK diminui, porque uma medida que não participou das poses concorda com elas em todos os quadros.
- **Noruega:** as duas maiores lacunas são 591–625 e 1749–1759. O quadro 611, dentro da primeira, e o 1748, ao lado da segunda, têm cliques com erro de até 0,22 m. Isso sugere erro do ORB nesses trechos, mas não prova.
- Os números da Noruega diferem um pouco dos da TA-221 (95,8% e 1,03 s), que usou outra extração de pontos ORB.

### Quadros para clicar

São os 10 mais difíceis por uma regra fixada antes de ver os resultados: maior passo ORB, a pelo menos 60 quadros um do outro e 15 de um quadro já clicado, com quatro pontos ou mais. Na Argentina, os passos são todos pequenos (até 0,06 m nos escolhidos).

```powershell
cd "<pasta do seu checkout do TaticAnalytics>\cv_pipeline"  # ajuste antes de colar
$python = "$env:USERPROFILE\.taticanalytics-venv-calib\Scripts\python.exe"
$base = "$env:USERPROFILE\.taticanalytics"
$nor = "$base\outputs\ta65\videos\noruega-franca-60s.mp4"
$arg = "$base\outputs\ta65\videos\argentina-argelia-60s.mp4"

# Noruega: 5 quadros
& $python src/validate_calibration.py collect --video $nor `
  --calibration "$base\calibration\noruega-franca-60s" --output "$base\validation\noruega-franca-60s-v4" `
  --frames 183,433,592,704,1397 `
  --frame-points "183:2,5,6,8,9,26,27,28,31,35,36" `
  --frame-points "433:2,5,6,8,9,26,27,28,31,35,36" `
  --frame-points "592:2,5,6,8,9,26,27,28,31,35,36" `
  --frame-points "704:2,5,6,8,9,26,27,28,31,35,36" `
  --frame-points "1397:1,5,6,8,9,12,13,14,17,21,22"

# Argentina: 5 quadros
& $python src/validate_calibration.py collect --video $arg `
  --calibration "$base\calibration\argentina-argelia-60s" --output "$base\validation\argentina-argelia-60s-v2" `
  --frames 122,533,843,1069,1783 `
  --frame-points "122:2,5,6,8,9,27,28,31,35,36" `
  --frame-points "533:1,5,6,8,9,12,13,14,16,17,18,19,21,22" `
  --frame-points "843:1,5,6,8,9,12,13,14,16,17,18,19,21,22" `
  --frame-points "1069:1,5,6,8,9,12,13,14,17,21,22" `
  --frame-points "1783:2,5,6,8,9,26,27,28,30,31,32,33,35,36"

# Depois dos cliques
& $python src/validate_calibration.py evaluate --camera-calibration "$base\ta222\noruega\camera_calibration.json" `
  --validation "$base\validation\noruega-franca-60s-v4" --video $nor --json-output "$base\ta222\noruega-v4.json"
& $python src/validate_calibration.py evaluate --camera-calibration "$base\ta222\argentina\camera_calibration.json" `
  --validation "$base\validation\argentina-argelia-60s-v2" --video $arg --json-output "$base\ta222\argentina-v2.json"
```

Os pontos foram previstos pela câmera. Se um jogador cobrir o ponto, use `C` e retire o número; não chute.

## d. Cortes

Trechos da Noruega e da Argentina foram emendados sem transição. "Errado" é o quadro com mediana acima de 1,0 m ou máximo acima de 2,0 m em relação à câmera do clipe inteiro.

| Clipe emendado | Resultado |
|---|---|
| 300 quadros da Noruega + 300 da Argentina | 600 aceitos, **300 errados** (os da Noruega, até 3,40 m) |
| 450 da Noruega + 150 da Argentina | parou com erro, sem gerar calibração |
| quatro trechos alternados de 120 | 480 aceitos, **240 errados** (os da Noruega, até 3,51 m) |

O método supõe uma única posição no clipe. As duas câmeras são parecidas, então ele ficou com a da Argentina e ajustou a Noruega a ela. **Corte o vídeo antes e calibre cada trecho à parte.** Cortes para close, replay ou outro lado do campo não foram testados.

## e. Outros estádios: SoccerNet-GSR

**Dados.** O conjunto baixa sem login nem aceite de termos. Só foi usado para pesquisa, com a revisão `ce84ee7d…efb9` do [SN-GSR-2025](https://huggingface.co/datasets/SoccerNet/SN-GSR-2025), e nada dele está no repositório. Foram 1,26 GB: seis trechos sorteados do `test` (semente 222) e mais um, porque os seis vinham de só dois jogos. O sorteio veio antes de qualquer resultado.

**Cortes:** nenhum dos sete trechos tem. As maiores mudanças entre quadros vizinhos vêm em sequência, como em câmera girando, e a folha de imagens confirma.

| Trecho | Jogo | Resultado do método, sem mudança |
|---|---:|---|
| SNGS-117, 118, 122, 131 | 7 | não iniciou; parou com erro |
| SNGS-134 | 8 | **113 de 750 aceitos, todos errados** (mediana de 588 px até as linhas marcadas) |
| SNGS-135 | 8 | não iniciou; parou com erro |
| SNGS-192 | 11 | não iniciou; parou com erro |

**Por que não inicia.** Pelas posições anotadas, essas câmeras ficam a cerca de 80 a 95 m em y e 8 a 17 m de altura. Os dois palpites do método são 120 m com 35 m de altura e 150 m com 60 m. A estimativa vem das anotações e é aproximada.

**O aceito errado é o achado mais sério.** No SNGS-134, o método encaixou um campo minúsculo na textura da grama sintética, longe das linhas reais. As verificações de cada quadro e a do tempo não perceberam. O sinal visível foi a cobertura de 15%.

**Diagnóstico, fora do pipeline.** Rodei o mesmo código com um terceiro palpite, `(52,5; 85; 10)`. Ele foi escolhido depois de ver as anotações, então isto **não é validação**; serve para separar a causa.

| Trecho | Aceitos | Mediana até as linhas marcadas | Mediana / p95 nas posições das pessoas |
|---|---:|---:|---:|
| SNGS-117 | 583 de 750 | 2,04 px | 0,24 / 2,07 m |
| SNGS-118 | 750 de 750 | 1,88 px | 0,51 / 2,25 m |
| SNGS-122 | 679 de 750 | 1,70 px | 0,43 / 2,51 m |
| SNGS-131 | 746 de 750 | 1,40 px | 0,33 / 1,83 m |
| SNGS-134 | 113 de 750 | **588 px** | **496 / 7.019 m** |
| SNGS-135 | não iniciou | — | — |
| SNGS-192 | 516 de 750 | **25,8 px** | **2,56 / 15,18 m** |

O palpite resolve o início nos quatro trechos do jogo 7, mas não basta:

- **SNGS-192:** passa a iniciar e aceita quadros errados. Em 424 dos 516, a mediana até as linhas marcadas passa de 5 px.
- **SNGS-134:** continua na mesma câmera errada.
- **SNGS-135:** continua sem iniciar.

São dois problemas: faltam palpites para câmeras baixas e próximas, e falta recusar uma câmera errada. Acrescentar palpites sem resolver o segundo pode trocar um erro claro por um resultado errado. Por isso, nada disso entrou no código.

## f. Pipeline completo

O José Eduardo rodou o [notebook do Colab](../../notebooks/ta222_camera_fixa_colab.ipynb) (arquivos de 25/12/2026): o método atual (`orb_keyframe`, com cliques) e a câmera fixa (`fixed_camera`, sem cliques), nos dois clipes, em `cuda:0`. Nada disso está no repositório.

| Métrica | Noruega: atual | Noruega: fixa | Argentina: atual | Argentina: fixa |
|---|---:|---:|---:|---:|
| Quadros no clipe | 1.767 | 1.767 | 1.789 | 1.789 |
| Quadros sem calibração | 1.149 (65,0%) | 0 | 56 (3,1%) | 0 |
| Jogadores por quadro, média / mediana | 7,6 / 0 | 21,8 / 22 | 18,98 / 20 | 19,69 / 20 |
| Quadros com bola | 460 (26,0%) | 1.286 (72,8%) | 975 (54,5%) | 1.007 (56,3%) |
| Posse do time 1 / time 2 (s) | 1,20 / 4,54 | 8,84 / 5,02 | 5,74 / 1,89 | 5,46 / 2,65 |
| **Só nos quadros calibrados pelos dois** | **618 quadros** | | **1.733 quadros** | |
| Jogadores por quadro, média | 21,74 | 21,82 | 19,60 | 19,68 |
| Quadros com bola | 460 | 455 | 975 | 962 |
| **Tempo na sessão (s)** | | | | |
| Calibração | 3.341 | 299 | 3.717 | 310 |
| Execução inteira | 3.611 | 766 | 4.180 | 782 |

**Como ler:**

- Médias, medianas e percentuais usam **todos os quadros do clipe**; um quadro sem calibração conta como zero jogadores e sem bola. As linhas "pelos dois" usam só os quadros com matriz nas duas execuções.
- "Jogador" e "bola" são entidades do `tracking.json` final, depois das regras de exportação. Não foram conferidas com o vídeo.
- "Calibrado" quer dizer que o quadro passou nas verificações do próprio método, não que a matriz está certa.
- A posse é a do Java Core no último instante do clipe, em cerca de 61 s. O restante não é atribuído a nenhum time. As cores dos times nos `summary.json` coincidem entre as duas execuções, então os rótulos não se trocaram. **Não há posse calculada só nos quadros em comum.**

**O que mudou:**

- **O ganho vem da cobertura.** Nos quadros em comum, as médias de jogadores diferem em 0,08, e a câmera fixa tem um pouco **menos** quadros com bola (5 na Noruega, 13 na Argentina). Totais próximos não significam os mesmos quadros: na Argentina, a bola aparece em só uma das execuções em 183 dos 1.733 quadros em comum (98 só na atual, 85 só na fixa); na Noruega, em 7 de 618.
- **Na Noruega, o método atual perde 65% do clipe.** Dos 1.149 quadros sem matriz, 1.022 são por inconsistência temporal, como já descrito na [TA-216](ta216-frames-sem-jogadores.md).
- **As posições são próximas nos quadros em comum.** Para cada observação de jogador (um jogador em um quadro) da execução atual, medi a distância até o jogador mais próximo da execução com câmera fixa no mesmo quadro: mediana de 0,17 m e p95 de 0,47 m na Noruega (13.436 observações de jogador), 0,13 e 0,25 m na Argentina (33.961 observações). O pareamento é por proximidade, não por identidade, e não diz qual posição está certa.
- **A regra de velocidade descartou mais observações de bola com a câmera fixa:** 123 contra 30 na Noruega e 322 contra 219 na Argentina. Na Noruega há mais quadros calibrados; a causa na Argentina não foi investigada.
- **A calibração foi de 11 a 12 vezes mais rápida** e a execução inteira, de 4,7 a 5,3 vezes. São uma medição por caso, sem registro do modelo da GPU ou da máquina.

**Conferências feitas depois, sem rodar o pipeline:**

- `scripts/compare_calibrations.py`, rodado de novo sobre os arquivos baixados (com o Java Core), reproduziu os dois `comparacao.json` sem nenhuma diferença. Um cálculo à parte, direto dos JSON, confirmou quadros, jogadores e bola.
- Os relatórios de câmera fixa do Colab não são idênticos aos do notebook local (tabela "Conferência com a TA-221" do [guia](../guides/camera-fixa.md)). Em uma grade de pontos da imagem que cai dentro do campo, a diferença mediana é de 4 mm na Noruega e 2 mm na Argentina, e a máxima, de 1,8 cm. Os cliques não foram reavaliados com os relatórios do Colab.

**Não verificado:**

- Qual método dá jogadores, bola ou posse **mais corretos**: não há verdade para esses clipes.
- O vídeo de verificação da calibração não faz parte dos resultados baixados.
- O commit exato do código não está gravado nos JSON. O notebook baixa o PR 374.
- Identidades ao longo do tempo, outros clipes, cortes e outros estádios. Os limites das seções d e e continuam valendo.

## Como reproduzir

Os comandos estão em `scripts/measure_fixed_camera.py`: `orb`, `windows`, `still`, `splice`, `cuts` e `gsr` (`--help` mostra as opções). As saídas ficam em `~/.taticanalytics/ta222/verificacoes`.

```powershell
# Sem as faixas pretas; para 720p, acrescente ",scale=1280:720:flags=area" ao -vf
ffmpeg -i <clipe.mp4> -an -vf "crop=1920:1080:0:60" -fps_mode passthrough -c:v libx264 -crf 10 <saida.mp4>
& $python scripts/measure_fixed_camera.py orb --video <clipe.mp4> --calibration <camera_calibration.json> --skip <quadros já clicados>
& $python scripts/measure_fixed_camera.py --json ordem.json splice --video <noruega.mp4> --video <argentina.mp4> `
  --part 0:1:300 --part 1:1:300 --output emendado.avi
```
