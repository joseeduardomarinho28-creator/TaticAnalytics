# TA-218: calibração 3D da câmera (x, y, altura)

## Resumo

**Dá para obter a câmera completa com o que já temos, e vale a pena seguir.** Os cliques no gramado bastam: não foi preciso clicar em nenhum ponto fora do chão.

- **Câmera.** Os 12 quadros clicados do clipe Noruega–França concordam com uma única câmera parada, a 50 m de altura e a cerca de 75 m da lateral mais próxima. Só mudam a direção e o zoom.
- **Altura.** Ainda não há prova de precisão. Em 48 quadros selecionados, a faixa clara tomada como travessão ficou, na mediana, **8,4 cm acima** dos 2,50 m presumidos para o centro dele. A busca foi guiada pela própria câmera, então o número é só um indício. Falta anotação cega.
- **Saltos da calibração.** A hipótese se confirmou neste clipe. Com o mesmo vídeo, os mesmos cliques e o mesmo limite de 0,20 m, os quadros aceitos passaram de **673 para 1.705 de 1.767**. Em outro teste, sem esse limite, 10 quadros clicados foram retirados do ajuste, um por vez. Nos mesmos 80 cliques, o p90 do erro caiu de 1,18 m para 0,27 m.
- **Lente.** Parte do ganho vem de corrigir a distorção da lente. Hoje o programa a considera inconclusiva e usa zero. Com ela, mantendo a homografia, o teste chegou a 1.334 quadros; nesse caso, a seleção dos pares também mudou (seção 3).
- **Concordância no mesmo clipe.** O teste de câmera fixa da TA-65, feito com outras entradas e sem os cliques, chegou a uma câmera a meio metro da nossa. Isso mostra que os dois concordam, não que estejam certos.

**O que uma câmera só não dá:** a altura de um ponto qualquer em um quadro isolado. É preciso saber algo a mais, por exemplo que o pé está no chão. Para jogador em pé, funciona. Para a bola no ar, a parábola só ajuda em voos longos, e o resultado real ainda não foi testado. Em salto, a posição e a altura do jogador saem erradas.

**Recomendação: seguir, em duas etapas.** Primeiro, usar a câmera fixa como opção de calibração, desligada por padrão, para recuperar os quadros perdidos. Depois, oferecer altura só onde ela é confiável. Antes de virar padrão, faltam cliques independentes e outros clipes, inclusive com cortes. Nada mudou no pipeline nesta tarefa.

---

## 1. Dá para estimar a câmera completa?

### Como funciona

A homografia atual tem 8 números livres por quadro e só conhece o plano do gramado. O modelo físico separa o que é fixo do que muda:

| | Homografia atual | Câmera física |
|---|---|---|
| Fixo no clipe | nada | posição (x, y, altura) e lente |
| Muda por quadro | 8 números | 4: giro lateral, inclinação, rotação e focal |
| Conhece altura | não | sim |

Um plano fornece duas equações para a focal, que é uma só. Por isso os pontos do chão bastam, desde que se assuma o centro óptico no meio da imagem e pixels quadrados. Com a câmera apontada quase de frente para a lateral, uma das duas equações fica fraca. No quadro 1 ela dá uma focal absurda (14.360 px, contra 3.116 px da outra). O ajuste conjunto por mínimos quadrados contorna isso.

### Resultado com os 12 quadros clicados (96 cliques, todos no chão)

| Ajuste | Posição (x; y; altura), em m | Resíduo (px) |
|---|---|---:|
| Um quadro por vez, 10 primeiros | 53,7 a 54,0; 139,3 a 141,1; 48,0 a 49,2 | 1,9 a 2,6 |
| Um quadro por vez, 1606 | 54,5; 146,5; 51,1 | 2,4 |
| Um quadro por vez, 1767 | 49,8; 134,0; 45,4 | 3,7 |
| Posição única, sem lente | 53,8; 141,2; 49,0 | 2,58 |
| **Posição única, com lente** | **54,0; 142,7; 50,0** | **1,80** |

- Dez quadros, ajustados separadamente, deram quase o mesmo lugar. É um sinal forte de que a câmera está mesmo parada.
- A incerteza estatística da posição é de 0,05 a 0,24 m. A real é maior: ligar ou desligar a lente move a posição em cerca de 1,5 m.
- O 1606 e o 1767 têm os piores resíduos. O 1767 é o caso mais fraco: dois dos cliques são no círculo central, um deles colado na borda da imagem, com erros de até 11 px. Vale refazer esses cliques.

### A lente

O valor encontrado foi `k1 = -0,026`. Para conferir, cada quadro foi retirado, a câmera e a lente foram estimadas com os outros 11, e só a direção e o zoom do quadro retirado foram ajustados. O resíduo caiu **nos 12 quadros** (mediana de 2,5 para 1,7 px), e o `k1` ficou sempre entre -0,025 e -0,027.

O `camera_motion` havia testado a lente comparando imagens e declarou o resultado inconclusivo. Os cliques, junto com a posição única, dão uma evidência que aquele teste não tinha.

### Indício de altura: o travessão

O travessão não foi clicado. O programa projeta a posição prevista do gol, procura a faixa clara mais forte ao longo da vertical e converte o lugar encontrado em altura. A referência presumida é 2,50 m: o centro de um travessão de 12 cm, com a borda de baixo a 2,44 m. A espessura de 12 cm é uma suposição.

| Câmera por cliques, 48 quadros selecionados, do 1530 ao 1765 | Desvio com sinal, mediana |
|---|---:|
| Travessão, em relação aos 2,50 m presumidos | +8,4 cm (p10 a p90: 5,9 a 9,7) |
| Linha do gol, em relação ao chão | +6,4 cm |
| Travessão menos linha do gol, em relação aos 2,50 m | +2,4 cm |

**Isto não prova a precisão da altura:**

- A busca é guiada pela própria câmera avaliada: só olha até 0,7 m acima e abaixo de onde ela prevê o travessão. Um erro maior que isso não apareceria.
- Só entram quadros em que o programa achou pelo menos 7 dos 13 pontos, tanto no travessão quanto na linha. É uma amostra selecionada.
- A faixa clara pode ser rede, camisa ou placa. Ninguém marcou o travessão à mão para conferir.
- A causa do desvio não foi identificada. Pode estar na câmera, na busca ou na medida presumida do gol.
- A amostra cobre só o gol da esquerda, perto da borda da imagem, em um trecho de 8 s.

A mesma busca rodou com a câmera da TA-65, mas a seleção de quadros é feita separadamente para cada câmera. Por isso as alturas das duas não são comparadas aqui. Para comparar, é preciso anotar o travessão às cegas, sem ver a projeção de nenhuma câmera, e usar os mesmos quadros e pontos para as duas.

**Pontos fora do chão são necessários?** Para estimar a câmera deste clipe, não: os cliques no gramado bastaram. Para medir a precisão da altura, sim: falta a anotação cega do travessão. Ela só é necessária antes de oferecer altura no app.

## 2. O que dá para medir de altura com uma câmera só

Um pixel corresponde a uma reta no espaço, não a um ponto. Para achar a altura é preciso mais uma informação.

| Situação | O que se usa a mais | Dá? | Erro |
|---|---|---|---|
| Jogador em pé | pé no chão | Sim | ver abaixo |
| Objeto sobre ponto conhecido (gol, bandeira) | posição no chão | Sim | sem prova; indício no travessão: +8,4 cm |
| Bola, um quadro | tamanho da bola | Quase não | metros |
| Bola, voo longo | gravidade | Em parte | simulado, ver abaixo |
| Bola, voo entre dois toques no chão | tempo de voo | Sim, só o pico | simulado, ver abaixo |
| Jogador saltando | nada no próprio quadro | Não | posição e altura erradas |

**Jogador em pé.** Usando as caixas do detector em 2.864 observações, a altura mediana foi de 1,94 m, e a variação para o mesmo jogador ao longo do tempo foi de cerca de 10 cm. Não temos a altura real de cada um. O valor parece alto em cerca de 10 cm, o que é compatível com caixas um pouco maiores que o corpo, já que cada pixel vale perto de 3,5 cm. Serve para conferir a calibração, **não** para informar a estatura de um atleta.

**Jogador saltando.** O programa atual supõe o pé no chão. No teste sintético, um pé a 0,5 m do chão aparece cerca de 1 m mais longe da câmera. O modelo 3D explica o erro, mas não o corrige sozinho.

**Bola, pelo tamanho.** A bola tem cerca de 22 cm e, no meio do campo, aparece com perto de 6 px. Um erro de 1 px no diâmetro muda a distância em cerca de 17%, ou perto de 20 m. Na literatura, o método por tamanho erra 4,2 m em média no melhor caso ([SoccerNet-v3D](https://arxiv.org/html/2504.10106), tabela 2).

**Bola, pela parábola (só simulação).** Foram 60 voos sintéticos por linha, vistos pela câmera deste clipe a 29 quadros/s. A coluna "toques" usa só o tempo entre o chute e a queda no chão (`g·T²/8`), com 1 quadro de erro no tempo.

| Voo (s) | Pico (m) | Parábola, 1 px de ruído | Parábola, 2 px | Parábola, 1 px e ar | Toques, 1 px e ar |
|---:|---:|---:|---:|---:|---:|
| 0,5 | 0,3 | 4,6 m | 9,4 m | 5,2 m | 0,03 m |
| 1,0 | 1,2 | 0,9 m | 1,8 m | 2,2 m | 0,13 m |
| 1,5 | 2,8 | 0,5 m | 1,0 m | 2,5 m | 0,23 m |
| 2,0 | 4,9 | 0,2 m | 0,4 m | 2,8 m | 0,55 m |

As colunas da parábola mostram a mediana do maior erro de altura no voo; a de toques mostra o erro do pico. Três conclusões:

- Em voos curtos, a parábola sozinha não serve.
- Ignorar a resistência do ar estraga até os voos longos. Um método real precisa modelá-la.
- Saber onde e quando a bola saiu e tocou o chão ajuda muito mais do que ver a curva. Mas só vale para bola que sai do chão e volta ao chão, sem toque no meio e sem efeito.

**Não testado:** nenhuma altura real de bola foi medida. Não há referência no clipe, e hoje a bola só aparece em 24% dos quadros.

## 3. O modelo físico reduz os saltos?

**Sim, neste clipe.** O vídeo foi lido uma vez e os modelos partem da mesma fonte: os mesmos pares de pontos ORB entre cada quadro e os quadros-chave. Mas eles **não usam as mesmas correspondências finais**, porque cada um filtra e ajusta de um jeito:

| | Homografia, sem lente | Homografia, com lente | Câmera física |
|---|---|---|---|
| Seleção dos pares | RANSAC do programa (2 px) | RANSAC separado (3 px) | RANSAC separado (3 px), até 500 pares por quadro-chave |
| Ajuste | o do programa | homografia refeita sem distorção | direção e zoom, com os quadros-chave juntos |
| Filtros de qualidade | os do programa | os do programa | versão equivalente, escrita no protótipo |
| Transição suave quando resta uma fonte (*fade*) | sim | sim | não |

A verificação temporal de 0,20 m é a mesma para todos: a do `camera_motion`, sem mudança. O ganho abaixo é, portanto, do conjunto (modelo, seleção e ajuste), e não só do modelo de câmera.

| Modelo | Quadros aceitos (de 1.767) | Passos acima de 0,20 m | Passo mediano / p90 (m) |
|---|---:|---:|---:|
| Homografia, sem lente (método atual) | 673 (38%) | 660 | 0,149 / 0,604 |
| Homografia, com lente | 1.334 (75%) | 156 | 0,040 / 0,192 |
| Câmera física, sem lente | 1.591 (90%) | 24 | 0,015 / 0,067 |
| **Câmera física, com lente** | **1.705 (96%)** | **22** | **0,013 / 0,052** |

Os **673** quadros vêm da repetição feita nesta tarefa: as correspondências ORB salvas passaram pelo método atual, com `k1 = 0`. Os **618** são da execução histórica da TA-216. São execuções diferentes, e a causa da diferença não foi investigada.

**Mais liso não quer dizer mais certo.** Por isso a precisão foi medida em **outro teste, separado da contagem acima e sem o corte de 0,20 m**. Cada quadro clicado foi retirado por completo, a câmera e a lente foram refeitas sem ele, e a posição dos cliques foi prevista a partir dos quadros-chave vizinhos, a cerca de 160 quadros de distância.

- **Mesma base para todos:** 10 quadros com vizinho dos dois lados, 8 cliques em cada, 80 cliques no total. Todos os modelos responderam aos 80. O primeiro e o último quadro clicado ficaram de fora, por terem um vizinho só.
- Aqui não há limite de distância nem *fade*. Todos partem do RANSAC de 3 px e exigem no mínimo 30 pares por fonte (quadro-chave vizinho). O teto de 500 pares por fonte vale só para a câmera física.
- Por isso, a queda do p90 de 1,182 para 0,272 m não descreve os quadros aceitos na tabela anterior.

| Erro nos cliques retirados | Mediana (m) | p90 (m) | Máximo (m) |
|---|---:|---:|---:|
| Homografia, sem lente (método atual) | 0,167 | 1,182 | 3,82 |
| Homografia, com lente | 0,139 | 0,551 | 4,89 |
| Câmera física, sem lente | 0,171 | 0,457 | 1,57 |
| **Câmera física, com lente** | **0,134** | **0,272** | **0,93** |

- No caso típico, os modelos ficam próximos. O ganho está nos casos ruins.
- Nos quadros fáceis, a homografia pode ser um pouco melhor (0,08 m contra 0,12 m no 162).
- O trecho 1606–1767, que tinha 2 quadros aceitos de 160, passou a 145.

**Por que funciona.** Em uma câmera que só gira e dá zoom, a relação entre dois quadros vale para tudo na imagem, inclusive a arquibancada. Com 4 números por quadro em vez de 8, sobra menos liberdade para o erro crescer longe dos pontos de apoio.

**Os 22 passos que sobraram.** Em 20 deles, a calibração da TA-65 também é rejeitada no mesmo quadro, embora seja outro método. Nesses pontos a medida de movimento entre quadros pula alguns pixels, enquanto as duas câmeras andam suavemente. O provável é que o erro esteja nessa medida, não na câmera. Essa conferência foi avulsa e não está nos scripts.

### Concordância com a TA-65 no mesmo clipe

Em 11/12, a TA-65 já havia testado uma câmera fixa neste clipe, com revisão independente. Os resultados salvos foram reaproveitados, sem repetir aquele cálculo e sem copiar código.

Os dois métodos usam entradas e pontos de apoio diferentes, e os erros de clique não foram medidos do mesmo jeito. A tabela mostra concordância em um clipe, não qual é mais preciso.

| | TA-65 (variante "linhas") | Esta tarefa |
|---|---|---|
| Entrada | pontos detectados por rede neural e linhas brancas | 12 quadros clicados e correspondências ORB |
| Precisa de cliques | não | sim |
| Posição (m) | 53,9; 142,2; 50,1 | 54,0; 142,7; 50,0 |
| `k1` | -0,032 | -0,026 |
| Quadros com calibração | 1.767 | 1.767 |
| Aceitos na nossa verificação | 1.707 | 1.705 |
| Erro nos cliques (mediana) | 0,153 m (cliques não usados no ajuste) | 0,134 m (quadro retirado) |
| Depende de código GPL | sim, hoje | não |

- Os dois métodos diferem em **0,11 m**. O número é a mediana das medianas: em cada quadro, a mediana da distância entre os dois nos pontos de uma grade da imagem que caem dentro do campo; depois, a mediana dos 1.767 quadros. Quem define quais pontos estão dentro do campo é a câmera da TA-218, e a mesma máscara vale para as duas. Não é erro contra a posição real, e pontos isolados podem diferir mais.
- Os 0,153 m e os 0,134 m não são a mesma medida, então não servem para dizer qual é melhor.
- Os dois se completam: a TA-65 dispensa cliques, e este caminho não depende de rede neural nem de GPL.
- As ressalvas da TA-65 continuam: a inicialização dela falha sem pontos do meio-campo, cortes não foram testados e a dependência GPL precisa ser resolvida.
- A TA-65 já rodou o pipeline completo com a câmera fixa dela neste clipe: 21,8 jogadores por quadro, contra 7,6, e bola em 63% dos quadros, contra 24%. Esse ganho é **indicativo**: vem de outra calibração e de um clipe só. O pipeline não foi executado com a câmera desta tarefa.

## 4. Literatura

As licenças foram lidas nos repositórios em 22/12/2026. Nenhum destes códigos foi executado nesta tarefa. "Resumo" indica que só o resumo do artigo foi lido; "trechos", que partes do texto foram lidas.

### Calibração da câmera

| Método | Ideia | Transformer? | Código | Pesos | Leitura |
|---|---|---|---|---|---|
| [PnLCalib](https://arxiv.org/abs/2404.08401) | Pontos e linhas do campo, com traves e travessão, e ajuste 3D | Não (HRNet) | [GPL-2.0 ou posterior](https://github.com/mguti97/PnLCalib) | CC BY 4.0 | trechos |
| [BroadTrack](https://arxiv.org/abs/2412.01721) | Rastreia a câmera com modelo de tripé, lente e fluxo óptico | Não identificado | [só pesquisa não comercial](https://github.com/evs-broadcast/BroadTrack) | não verificado | trechos |
| [TVCalib](https://arxiv.org/abs/2207.11709) | Otimiza a câmera a partir das linhas segmentadas | Não verificado | [MIT](https://github.com/MM4SPA/tvcalib) | disponíveis, licença não verificada | resumo |
| [PTZ-Calib](https://arxiv.org/abs/2502.09075) | Ajuste conjunto de câmera que gira e dá zoom | Usa SuperGlue para casar pontos | [GPL-3.0](https://github.com/gjgjh/PTZ-Calib) | não verificado | trechos |
| [soccersegcal](https://github.com/Spiideo/soccersegcal) | Segmenta o campo e otimiza a câmera | Não verificado | MIT | disponíveis, licença não verificada | README |
| [Sportlight](https://github.com/NikolasEnt/soccernet-calibration-sportlight) | 1º lugar no desafio SoccerNet 2023 | Não (HRNet) | **sem licença declarada** | não verificado | README |
| [From Broadcast to Minimap](https://arxiv.org/abs/2504.06357) | Prevê posição, ângulos e campo de visão | **Sim** (SegFormer) | não encontrado | não encontrados | trechos |
| [TacticalCalib](https://pure.ulster.ac.uk/ws/files/241155731/wacv_final.pdf) | Prevê a pose da câmera direto da imagem | **Sim**, em parte | não encontrado | não encontrados | trechos |

- **A literatura aponta na mesma direção que o nosso teste.** O BroadTrack usa um tripé fixo e relata que o maior ganho veio de incluir a distorção da lente (tabela 3 do artigo).
- O modelo de tripé do BroadTrack é mais completo que o nosso: aceita que o centro óptico se desloque um pouco com o giro e o zoom.
- **Transformers:** há bons resultados, mas não achamos um para calibração com código e pesos utilizáveis. O [código original do SegFormer](https://github.com/NVlabs/SegFormer) é só para uso não comercial. Para câmera fixa com cliques, uma rede não é necessária.

### Altura e 3D

| Trabalho | O que faz | Licença | Leitura |
|---|---|---|---|
| [Field Converter](https://arxiv.org/abs/2609.10498) | Pose 3D dos jogadores no campo. O erro da posição cai de 49 cm (só geometria) para 10 cm com rede temporal e 11 cm com transformer | [código Apache-2.0](https://github.com/KhanSimon/field_converter), [pesos MIT](https://huggingface.co/KhanSimon/field_converter) | trechos |
| [SoccerNet-v3D](https://arxiv.org/abs/2504.10106) | Bola em 3D pelo tamanho; erro médio de 4,2 m no melhor caso | [código GPL-2.0](https://github.com/mguti97/SoccerNet-v3D) | trechos |
| [Where Is The Ball](https://arxiv.org/abs/2506.05763) | Trajetória 3D da bola a partir do rastro 2D, com LSTM treinada em simulação | não verificada | resumo |
| [Reconstrução física da bola no futebol](https://openaccess.thecvf.com/content/CVPR2026W/CVsports/supplemental/Grad_Physics-Based_3D_Ball_CVPRW_2026_supplemental.pdf) | Compara modelos físicos do voo com uma câmera | não verificada | só a descrição da busca; o site recusou o acesso |
| [WorldPose](https://eth-ait.github.io/WorldPoseDataset) | Poses 3D e câmeras da Copa de 2022 | acesso por formulário, para pesquisa | resumo e descrição da busca |

O Field Converter é o mais útil para uma etapa futura: tem código e pesos abertos, mas exige câmera calibrada e pose dos jogadores. Os autores apontam o jogador no ar como a principal falha da estimativa pelo chão, o mesmo limite da seção 2.

## 5. Recomendação e próximos passos

**Seguir com a câmera fixa. Esperar com a altura da bola.**

| Ordem | Passo | Quem | Tamanho |
|---:|---|---|---|
| 1 | Clicar os quadros 724, 1212, 1366, 1526, 1680 e 1738 da noruega, só no chão, e reservá-los para validação | pessoa anotadora | pequeno |
| 2 | Avaliar a lente estimada pelos cliques (`lens_k1` já existe na configuração) | agente | pequeno |
| 3 | Criar o método de câmera fixa, opcional e desligado por padrão, com bloqueio quando os cliques não concordarem com uma posição única | agente | médio |
| 4 | Testar em `teste_partida` e em um clipe com corte ou outra câmera | agente | médio |
| 5 | Comparar os quatro métodos nos cliques reservados e escolher um | agente | pequeno |
| 6 | Só depois: anotar o travessão às cegas e avaliar altura no app, começando pelo pico da bola entre dois toques no chão | a decidir | grande |

**Validação independente no chão.** Os seis quadros do passo 1 são os mesmos para os quatro métodos: homografia ORB atual, `ground_flow` (TA-217), câmera fixa da TA-65 e câmera fixa por cliques (esta tarefa). Nenhum deles é quadro-chave hoje, e os cliques novos não podem entrar no ajuste de nenhum método. O que é independente são os cliques: as imagens desses quadros já passaram pelos métodos. Esses cliques validam a posição no chão, não a altura.

O passo 2 é o de melhor custo-benefício: não exige código novo e quase dobrou os quadros aceitos no teste. Esse teste refez as contas com as correspondências salvas e com outra seleção de pares; falta rodar o `camera_motion` de verdade com o valor novo.

**Custo de processamento:** a extração levou perto de 20 minutos na CPU, com um processo. A análise dos quatro modelos levou alguns minutos, e a medição de alturas, 13 segundos. Não precisa de GPU.

**Critério sugerido para virar padrão:** mediana de até 1 m e máximo de até 2 m em cliques independentes, que são as metas da TA-109, em pelo menos três clipes.

## Limitações

- **Um clipe só**, de 60 s, sem cortes e com a câmera principal. Uma câmera que se desloca (trilho, drone, celular na mão) quebra a hipótese.
- Os cliques retirados no teste são dos mesmos quadros-chave de sempre. Não são uma validação nova nem cega.
- O campo foi suposto com 105 × 68 m, e o centro óptico, no meio da imagem. Um erro nessas medidas pode ser absorvido pela lente ou pela posição.
- O modelo ignora o pequeno deslocamento do centro óptico com o giro e o zoom.
- O travessão foi localizado automaticamente, com busca guiada pela câmera e sem anotação cega. A sobreposição foi conferida a olho em dois quadros (1606 e 1767), ainda na versão sem lente.
- As métricas de jogo (distância, velocidade, posse) não foram recalculadas.

## Como reproduzir

Os scripts são isolados: o pipeline não os usa, e os dados originais são só lidos. Bastam NumPy e OpenCV, nas versões do projeto. Em PowerShell, a partir de `cv_pipeline`:

```powershell
$python = "$env:USERPROFILE\.taticanalytics-venv-calib\Scripts\python.exe"
$calib = "$env:USERPROFILE\.taticanalytics\calibration\noruega-franca-60s"
$saidas = "$env:USERPROFILE\.taticanalytics\outputs"
$video = "<pasta-do-video>\noruega-franca-60s.mp4"
$temp = "$env:TEMP\ta218"
New-Item -ItemType Directory -Force $temp | Out-Null

# Câmera pelos cliques e simulação da bola (menos de 1 min)
& $python scripts/prototype_camera_3d.py $calib --fps 29.075 --json "$temp\cliques.json"
# Correspondências do vídeo (cerca de 20 min; continua de onde parou)
& $python scripts/prototype_camera_motion_3d.py extract --calibration $calib --video $video --work "$temp\work"
# Comparação dos modelos
& $python scripts/prototype_camera_motion_3d.py analyse --calibration $calib --work "$temp\work" --json "$temp\movimento.json"
# Travessão, jogadores e comparação com a TA-65
& $python scripts/prototype_camera_motion_3d.py heights --calibration $calib --work "$temp\work" --json "$temp\movimento.json" --video $video --step 5 --start 1290 `
  --boxes "$saidas\noruega\analise\base\boxes" `
  --external "$saidas\ta65\teste2\calibracoes\noruega-franca-60s\linhas.json"
# Testes com dados sintéticos
& $python -m unittest tests/test_prototype_camera_3d.py
```

Nenhum vídeo, quadro, clique, JSON de partida ou peso foi versionado.
