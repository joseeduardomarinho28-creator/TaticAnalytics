# TA-219: modelos com transformers no pipeline

Pesquisa feita em 22/12/2026. Nada foi treinado, executado ou instalado, e o pipeline não mudou. Nenhum ganho citado aqui foi medido nos nossos jogos.

O rastreamento com transformers (bola e jogadores) tem uma [busca complementar](ta219-transformers-rastreamento.md), de 29/12/2026.

## Resumo

**Recomendação.** Começar pela **detecção**, trocando um modelo de cada vez e mantendo o resto igual:

1. Montar o gabarito (anotação manual) nos dois jogos. Sem ele não há como dizer qual modelo é melhor.
2. Testar o **RF-DETR** (Apache 2.0 nos tamanhos N, S, M e L) para jogador, goleiro e árbitro, ajustado com os mesmos tipos de dados do detector atual.
3. Testar o RF-DETR para a **bola**, nos mesmos recortes (*tiles*) usados hoje.
4. Depois, **times** com SigLIP e **identidade** com um passo extra de religação usando aparência.
5. **Pose** e rastreadores transformers de ponta a ponta ficam para depois.

**Licença.** Hoje usamos AGPL-3.0 em três lugares: a biblioteca Ultralytics (inferência e rastreador), o detector de jogadores e o de bola. RF-DETR (N a L), RT-DETR e D-FINE originais são Apache 2.0, mas **trocar só o detector não tira a AGPL**: é preciso trocar também o outro peso, o rastreador e a integração com a Ultralytics.

**Cuidado principal.** Os jogadores têm cerca de 44 a 49 px de altura e a bola, cerca de 10 px. Se um modelo reduzir o quadro inteiro para 704 px de largura, a bola cai para cerca de 4 px, com risco de não ser detectada (não testado). A comparação precisa usar recortes ou alta resolução.

**Anotação do piloto de detecção:** 120 quadros com caixas (60 por jogo, cerca de 2.800 caixas) e 600 quadros de bola (300 por jogo). O piloto não basta para trocar o modelo: isso exige uma amostra nova de confirmação, e a identidade precisa de mais (seção 6).

## 1. Onde estamos

Um *transformer* é uma rede que usa **atenção**: cada parte da imagem pode consultar as outras, não só as vizinhas. Na detecção, a família **DETR** prevê as caixas diretamente, sem a etapa de remover caixas repetidas (NMS) ([RT-DETR](https://arxiv.org/abs/2304.08069)).

| Etapa | Hoje | Licença hoje |
| --- | --- | --- |
| Jogadores | `football-player-detection-v9.pt` (rede da Ultralytics, `imgsz=1280`) | AGPL-3.0, segundo os metadados do arquivo |
| Bola | `football-ball-detection-v2.pt` (YOLOv8x), recortes de 640 px | AGPL-3.0 ([insumos](../inputs.md)) |
| Rastreamento | BoT-SORT da Ultralytics, sem aparência | código original MIT; a versão que usamos é AGPL-3.0 |
| Times | cor do uniforme (HSV) e 2 grupos | código nosso |
| Calibração | cliques em quadros-chave e propagação | código nosso |
| Pose | não existe | não se aplica |

Os metadados do peso de jogadores foram lidos sem carregar o modelo (SHA-256 `75b09c377fbf9d0791d23f6cfb689f5aed6eaa43a6818bd1fb884cf7507fffaf`). O arquivo `inputs.md` ainda não registra esse peso `v9`.

Medições que já temos, para referência:

| Medida | Valor | Origem |
| --- | --- | --- |
| Bola correta em 10 quadros, outro clipe: COCO, futebol, futebol + bola dedicada | 0, 1 e 3 | [TA-54](ta54/REPORT.md) |
| Acerto da bola dedicada quando visível, amostra de 32 quadros | 26 de 27 | [README, TA-56](../../README.md) |
| Quadros com bola exportada (100 km/h) | 72,8% (`teste_partida`) e 72,9% (noruega) | [TA-129](../../README.md) |
| Posições de bola falsas em amostra de 150 das mantidas no limiar de **40 km/h** (não do de 100 km/h) | 8,0% (`teste_partida`) e 20,7% (noruega) | [TA-129](../../README.md) |
| Quadros sem calibração numa execução da noruega | 1.149 de 1.767 | [TA-216](ta216-frames-sem-jogadores.md) |
| Tempo por quadro | pipeline completo na T4: cerca de 1,3 s; na CPU, só os detectores de pessoas e bola: cerca de 8 s | [custos](custo-de-processamento.md) |

Os dois jogos são `teste_partida` (1.248 quadros, 1920×1080, 30 fps) e noruega (1.767 quadros, 1920×1200, 29,075 fps). Os números da noruega mudam conforme a calibração da execução, então não se deve misturar execuções.

### Tamanho dos alvos

Calculado nesta pesquisa a partir de caixas já salvas por execuções antigas, sem rodar modelos. A altura é `y2 − y1` em pixels; p10 e p90 são os valores nos índices `n//10` e `9n//10` (contados a partir de zero) da lista ordenada. As execuções são a da TA-130 no Kaggle (`ta130/kaggle-run/deteccoes/deteccoes.json`, só a classe `player`) e a da noruega (`noruega/analise/base/boxes`, todas as pessoas rastreadas, sem separar jogadores, goleiros e árbitros), ambas fora do repositório, em `~/.taticanalytics/outputs`:

| Alvo | Altura na imagem original (p10 / mediana / p90) |
| --- | --- |
| Jogador, `teste_partida` (25.280 caixas do detector) | 35 / 44 / 52 px |
| Pessoas rastreadas (todas as funções), noruega (14.081 caixas, só quadros calibrados) | 40 / 49 / 57 px |

A bola tem cerca de 9 a 11 px nos exemplos do README (não é uma estatística). Se um quadro de 1920 px for reduzido para 704 px de largura, o jogador fica com cerca de 16 px e a bola com cerca de 4 px. Isso é um risco de perda, não uma perda comprovada: nada foi testado.

## 2. Candidatos por etapa

Os tempos e notas abaixo são **publicados pelos autores**, em conjuntos de dados genéricos (COCO) ou de outros esportes. Não valem para os nossos jogos.

### 2.1 Detecção de jogadores

| Candidato | Fonte | Licença do código / dos pesos | Dados dos pesos prontos | Publicado |
| --- | --- | --- | --- | --- |
| RF-DETR N, S, M, L | [artigo](https://arxiv.org/abs/2511.09554), [repositório](https://github.com/roboflow/rf-detr) | Apache 2.0 / Apache 2.0 | COCO; o artigo relata backbone DINOv2 e pré-treino em Objects365 | AP no COCO de 48,4 a 56,5; 2,3 a 6,8 ms na T4 com TensorRT |
| RF-DETR Atto a Pico, XL e 2XL | extensão [`rfdetr_plus`](https://github.com/roboflow/rf-detr_plus) | código e pesos da extensão sob [PML 1.0](https://github.com/roboflow/rf-detr_plus/blob/main/LICENSE) (o Apache 2.0 vale para o pacote base `rfdetr`); exige conta e plano na Roboflow; uso comercial autohospedado [exige o add-on Enterprise](https://github.com/roboflow/rf-detr#license) | mesmo | **fora da comparação** |
| RT-DETR / RT-DETRv2 | [artigo](https://arxiv.org/abs/2304.08069), [v2](https://arxiv.org/abs/2407.17140), [repositório](https://github.com/lyuwenyu/RT-DETR) | Apache 2.0 / no [Hugging Face](https://huggingface.co/PekingU/rtdetr_v2_r18vd), Apache 2.0 | COCO; há versões com Objects365 | RT-DETR R18 (v1): AP 46,5; RT-DETRv2-S: AP 48,1; ambos 217 FPS na T4 |
| D-FINE | [artigo](https://arxiv.org/abs/2410.13842), [repositório](https://github.com/Peterande/D-FINE) | Apache 2.0 / Apache 2.0, com ressalva | COCO; há versões com Objects365 | S: AP 50,7 com Objects365, 3,5 ms |
| DEIMv2 | [artigo](https://arxiv.org/abs/2509.20787), [repositório](https://github.com/Intellindust-AI-Lab/DEIMv2) | **[uso não comercial](https://github.com/Intellindust-AI-Lab/DEIMv2/blob/main/LICENSE.md)**; backbone com [licença DINOv3](https://github.com/facebookresearch/dinov3/blob/main/LICENSE.md) | COCO | S: AP 50,9 |
| LW-DETR | [artigo](https://arxiv.org/abs/2406.03459), [repositório](https://github.com/Atten4Vis/LW-DETR) | Apache 2.0 / não conferida | COCO, Objects365 | é a base do RF-DETR |
| RT-DETR dentro da Ultralytics | [documentação](https://docs.ultralytics.com/models/rtdetr/) | **AGPL-3.0** | COCO | menor esforço, mas mantém a AGPL |

Sobre Objects365: o [README do D-FINE](https://github.com/Peterande/D-FINE) avisa que pesos treinados nesse conjunto podem estar sujeitos aos termos dele e não devem ser considerados liberados para uso comercial. Trate o mesmo como dúvida aberta para qualquer outro peso pré-treinado nele.

**Pesos de futebol já prontos.** Há um [RF-DETR ajustado no SoccerNet-Tracking](https://huggingface.co/julianzu9612/RFDETR-Soccernet), marcado como Apache 2.0, com mAP@50 de 85,7 e precisão/recall de bola de 78,5% / 71,2% segundo o próprio cartão. Não recomendo usar como evidência: o cartão é de um autor individual, tem trechos inconsistentes (por exemplo, o endereço de citação está por preencher) e o acesso aos vídeos do SoccerNet exige aceitar um termo de uso, o que o rótulo Apache não esclarece.

**Dados para ajuste.** O repositório [roboflow/sports](https://github.com/roboflow/sports) aponta os conjuntos de [jogadores](https://universe.roboflow.com/roboflow-jvuqo/football-players-detection-3zvbc) e de [bola](https://universe.roboflow.com/roboflow-jvuqo/football-ball-detection-rejhg). Os metadados dos nossos pesos citam conjuntos com esses nomes. Para a bola v2, o [`inputs.md`](../inputs.md) (linha 59) já registra que a página pública do conjunto v2 na Roboflow mostra CC BY 4.0, com a ressalva de que a linhagem exata do peso não está confirmada. Nesta pesquisa não conferi as páginas. **O ajuste só deve começar depois de confirmar a versão, as classes e a licença de cada conjunto.**

**Integração.** Médio. O detector está preso à Ultralytics em `track_video.py` e `pipeline.py` (`model.track` e o gancho que filtra o campo antes do rastreador). Para trocar, é preciso um adaptador que devolva caixas e classes e um rastreador que receba caixas de fora, como o [`trackers`](https://github.com/roboflow/trackers) (Apache 2.0) ou o [BoT-SORT original](https://github.com/NirAharon/BoT-SORT) (MIT). Trocar o rastreador muda os IDs, então isso deve ser comparado à parte.

### 2.2 Bola

| Candidato | Fonte e licença | Observação |
| --- | --- | --- |
| RF-DETR ajustado, nos mesmos recortes | como acima | É o teste mais direto: muda só o modelo. |
| TOTNet, TrackNetV4 (vários quadros) | [TOTNet](https://arxiv.org/abs/2508.09650) ([código](https://github.com/AugustRushG/TOTNet), MIT), [TrackNetV4](https://arxiv.org/abs/2409.14543) ([código](https://github.com/TrackNetV4/TrackNetV4), MIT) | Usam vários quadros, mas **não são transformers de detecção**: o TOTNet usa convoluções 3D e o TrackNetV4 acrescenta mapas de movimento à família TrackNet. Avaliados em esportes de raquete. Licença dos pesos não conferida. |

Não encontrei rastreador de bola com transformer e pesos de futebol. A busca foi curta (arXiv e Hugging Face), então isso não prova que não existe. A [TA-144](literature-ball-detection.md) continua valendo: parte do erro da bola está na **escolha** entre candidatos ao longo do tempo, que um detector novo não resolve sozinho.

Publicações em COCO não medem objetos de 10 px como os nossos. O RF-DETR também parte de um backbone de visão transformer com a imagem dividida em blocos, e não se sabe como isso se comporta com a nossa bola.

### 2.3 Rastreamento e identidade

A [TA-143](literature-id-tracking.md) já cobre rastreadores clássicos e a religação de trajetórias. Aqui entram só as opções com transformers.

| Candidato | Fonte | Licença do código / dos pesos | Dados | Esforço e custo |
| --- | --- | --- | --- | --- |
| Religação GTA com aparência de um ReID transformer | [GTA-Link](https://github.com/sjc042/gta-link) (MIT) | MIT / depende do ReID | depende do ReID | Médio. Entra depois do rastreador atual. Custo extra de GPU para os recortes. |
| TransReID | [artigo](https://arxiv.org/abs/2102.04378), [código](https://github.com/damo-cv/TransReID) | MIT / termos dos pesos não conferidos | pedestres e veículos (Market-1501, MSMT17 etc.) | Médio. Uniformes iguais e recortes de 20×45 px são muito diferentes desses dados. |
| SOLIDER (representação de pessoas) | [artigo](https://arxiv.org/abs/2303.17602), [código](https://github.com/tinyvision/SOLIDER) | Apache 2.0 / não conferida | imagens de pessoas sem rótulo | Médio. |
| KPR (ReID guiado por pontos do corpo) | [artigo](https://arxiv.org/abs/2407.18112), [código](https://github.com/VlSomers/keypoint_promptable_reidentification) | [Hippocratic 3.0](https://github.com/VlSomers/keypoint_promptable_reidentification/blob/main/LICENSE), que não é licença de código aberto aprovada pela OSI / não conferida | pessoas com oclusão | Alto, precisa de pose. |
| MOTIP (rastreador de ponta a ponta) | [artigo](https://arxiv.org/abs/2403.16848), [código](https://github.com/MCG-NJU/MOTIP) | Apache 2.0 / há [pesos do SportsMOT](https://github.com/MCG-NJU/MOTIP/blob/main/docs/MODEL_ZOO.md) | COCO e SportsMOT, que é [CC BY-NC 4.0](https://github.com/MCG-NJU/SportsMOT) | Alto. Publicado: HOTA 72,6 no SportsMOT; 22,8 FPS com FP16 numa RTX A5000 (medida geral do artigo). |
| MeMOTR | [artigo](https://arxiv.org/abs/2307.15700), [código](https://github.com/MCG-NJU/MeMOTR) | MIT / há pesos em Drive, termos não conferidos | COCO, DanceTrack, SportsMOT | Alto. Os autores recomendam GPU de 32 GB para treinar. |
| MOTRv2 | [artigo](https://arxiv.org/abs/2211.09791), [código](https://github.com/megvii-research/MOTRv2) | licença não classificada pelo GitHub / não conferida | DanceTrack, COCO | Alto. Não recomendado. |

Os rastreadores de ponta a ponta trocam detector, rastreador e filtro de campo de uma vez, e os pesos vêm de transmissões anotadas com outro critério (o SportsMOT marca só atletas em quadra, sem árbitro). Servem como experimento separado, não como troca.

**Times.** O `roboflow/sports` separa times com [SigLIP](https://arxiv.org/abs/2303.15343) (pesos [Apache 2.0](https://huggingface.co/google/siglip-base-patch16-224)), UMAP e K-means ([código](https://github.com/roboflow/sports/blob/main/sports/common/team.py), MIT). Testar é barato, porque basta rodar sobre os recortes já detectados. Pede `transformers` e `umap-learn`, que não temos.

**Número da camisa.** O [PARSeq](https://arxiv.org/abs/2207.06966) (transformer de leitura de texto, Apache 2.0) é o componente usual. Com jogadores de 45 px, o número provavelmente é ilegível; não testei.

### 2.4 Calibração do campo

Só citação: a calibração 3D é a **TA-218**, e a recuperação da calibração da noruega é a TA-217. A literatura já levantada inclui o [TVCalib](https://arxiv.org/abs/2207.11709) (li só o resumo, na TA-143). Nenhum candidato foi avaliado aqui.

### 2.5 Pose

| Candidato | Fonte | Licença | Dados | Observação |
| --- | --- | --- | --- | --- |
| ViTPose / ViTPose++ | [artigo](https://arxiv.org/abs/2204.12484), [v++](https://arxiv.org/abs/2212.04246), [código](https://github.com/ViTAE-Transformer/ViTPose) | Apache 2.0 no código e nos [pesos do Hugging Face](https://huggingface.co/usyd-community/vitpose-plus-small) | COCO e, em algumas versões, AIC e MPII | Precisa de caixas antes. A entrada típica é 256×192: nossos recortes seriam ampliados cerca de 5 vezes. |
| RF-DETR Keypoint (prévia) | [repositório](https://github.com/roboflow/rf-detr) | Apache 2.0 | COCO | Publicado: AP 71,8 e 9,7 ms na T4. |

A pose não alimenta nenhuma métrica atual. Só valeria a pena se a TA-218 ou uma métrica nova precisasse dos pés ou da altura, e antes disso convém um teste de legibilidade em poucos recortes.

## 3. Licenças: o que é preciso para sair da AGPL

| Item | Licença | Para retirar a AGPL |
| --- | --- | --- |
| `ultralytics` 8.4.163 ([licença](https://github.com/ultralytics/ultralytics/blob/main/LICENSE)) | AGPL-3.0 | substituir inferência, BoT-SORT e o gancho do filtro de campo |
| Peso de jogadores `v9` | AGPL-3.0 (metadados) | novo peso treinado sem código da Ultralytics |
| Peso de bola `v2` | AGPL-3.0 (metadados) | idem |
| `yolo26n.pt` (desenvolvimento) | AGPL-3.0 | usar outro modelo leve |

A licença do código não libera automaticamente os pesos nem os dados de treino. Isto não é parecer jurídico. No uso acadêmico local, o registro atual em [insumos](../inputs.md) continua válido.

## 4. Custo de GPU

**Máquina local:** Ryzen 7 7735HS, 13,7 GB de RAM, sem GPU NVIDIA. Serve para testar poucos quadros. Não serve para treinar, e rodar os dois jogos inteiros levaria horas (só os detectores de pessoas e bola já levam cerca de 8 s por quadro na CPU).

**Kaggle:** GPU T4 de 16 GB. A cota costuma ser de cerca de 30 horas por semana, mas só achei isso em fontes não oficiais; vale o número mostrado na conta.

Estimativas minhas, **não medidas**. A de inferência supõe cerca de 9 passagens por quadro (8 recortes e o quadro inteiro, umas 27 mil ao todo) e até 0,25 s por passagem:

| Atividade | GPU no Kaggle |
| --- | --- |
| Inferência de um detector nos dois jogos (3.015 quadros), com recortes | até 2 h por configuração |
| Ajuste fino de um detector (jogadores ou bola) | começar com limite de 4 a 12 h |
| SigLIP nos recortes | menos de 1 h |
| Religação com ReID | 1 a 2 h |

As latências publicadas usam TensorRT, FP16 e lote 1. Sem isso, o tempo real será maior.

**Dependências.** Esta issue não precisou de nenhuma. Um protótipo precisará de um ambiente temporário **fora do repositório** com `rfdetr` (exige Python 3.11 ou mais novo, PyTorch 2.5 ou mais novo, `supervision` e `pydantic`, segundo o [pyproject](https://github.com/roboflow/rf-detr/blob/develop/pyproject.toml)). A compatibilidade com nossas versões fixadas não foi testada.

## 5. Recomendação priorizada

| Prioridade | O que fazer | Por quê | Risco | Esforço (avaliação minha) |
| --- | --- | --- | --- | --- |
| 1 | Gabarito e script de avaliação | Sem isso nenhuma troca é defensável | trabalho manual | médio, mais a anotação |
| 2 | RF-DETR de jogadores (S ou M; L se couber) | Apache 2.0, ferramenta de ajuste pronta | jogadores pequenos; conjunto de treino pequeno ou diferente | médio |
| 3 | RF-DETR de bola nos mesmos recortes | a bola é o maior erro medido | bola de 10 px | baixo, depois do item 2 |
| 4 | Times com SigLIP | barato e isolado | ganho pode ser nulo onde a cor já basta | baixo |
| 5 | Religação com ReID transformer | ataca a fragmentação de IDs | junções falsas entre colegas | alto |
| 6 | Rastreador sem Ultralytics | necessário só para sair da AGPL | muda os IDs | médio |
| Depois | MOTIP, pose, número da camisa | custo alto ou ganho incerto | | |

Se o RF-DETR falhar em objetos pequenos, o segundo detector a testar é o D-FINE ou o RT-DETRv2, ambos com código Apache 2.0.

## 6. Plano de comparação

### 6.1 Braços

Cada passo muda **uma** coisa. A base é o pipeline atual, no mesmo commit e com a mesma configuração.

| Braço | Jogadores | Bola | Rastreador e times |
| --- | --- | --- | --- |
| A (base) | `v9` | `v2`, recortes | atual |
| B | RF-DETR COCO, sem ajuste (só a classe pessoa) | `v2` | atual |
| C | RF-DETR ajustado | `v2` | atual |
| D | `v9` | RF-DETR ajustado, mesmos recortes | atual |
| E | melhor de A ou C | melhor de A ou D | SigLIP ou religação, um por vez |

O RF-DETR COCO tem várias classes; no braço B só a classe `person` é selecionada, e ela não distingue jogador, goleiro e árbitro. Por isso há duas comparações: **localização**, em A, B e C, juntando jogador, goleiro e árbitro numa só classe (pessoa); e **classificação**, só em A e C.

Os detectores são comparados na saída crua, **antes do filtro de campo**, que depende da homografia. Como o gabarito só marca quem está em campo, desenhe à mão o contorno do campo em cada quadro anotado e descarte, em todos os braços, as detecções com o pé fora dele. Se o filtro por homografia for usado em alguma medida, exclua os quadros sem calibração em todos os braços e informe quantos foram excluídos.

Em C, testar duas entradas: quadro inteiro em alta resolução e recortes. O braço B é barato e mostra se a integração funciona antes do treino. O ajuste só começa depois de confirmar a versão, as classes e a licença dos conjuntos (para a bola v2, o [`inputs.md`](../inputs.md), linha 59, documenta CC BY 4.0 com ressalva de linhagem). Ele usa só os conjuntos públicos; **nenhum quadro dos nossos dois jogos entra no treino**. Antes de treinar, confira se os conjuntos públicos não contêm imagens dessas partidas.

Como o adaptador do braço C pode não usar o mesmo rastreador da base, rode também a base com o novo rastreador, para não confundir efeito do detector com efeito do rastreador.

### 6.2 Mesmas métricas, nos dois jogos, separadamente

**Sem gabarito (já saem do pipeline):** quadros com bola, jogadores por quadro, quadros vazios, IDs únicos e trilhas curtas, omissões por regra de exportação, erros e avisos do `validate_output.py`, posse e distâncias do Java Core, segundos por quadro e pico de memória da GPU. Elas mostram mudança, não acerto.

**Com gabarito:**

| Métrica | Como |
| --- | --- |
| Localização de pessoas (A, B e C): precisão, recall e F1, classes juntas | casamento de caixas com IoU 0,5 (script novo) |
| Classe (A e C): acerto entre jogador, goleiro e árbitro nas caixas casadas | mesmo casamento |
| Bola: precisão, recall e F1 | centro a até 15 px, o mesmo critério da TA-56; contar separadamente se havia algum candidato certo |
| HOTA, IDF1, IDSW, transferências e junções falsas | [`identity_metrics.py`](../guides/identity-evaluation.md) |
| Time correto | fração dos jogadores de linha com o time certo, no melhor dos dois mapeamentos de rótulo, comparada com o acaso ([`chance_baseline.py`](../../src/chance_baseline.py)) |

As métricas de detecção e identidade devem ser feitas **na imagem** (caixas), para a calibração da noruega não contaminar o resultado. Hoje o `tracking.json` guarda metros, não caixas, e os lotes salvos também não guardam caixas por padrão. O script de avaliação precisa salvar as caixas de cada braço. As métricas em metros devem usar o mesmo arquivo de calibração em todos os braços.

### 6.3 Anotação manual necessária

Há ferramenta nossa só para a **bola** ([guia](../guides/annotation-tool.md)). Caixas e identidades dependem da TA-166 (em andamento) ou de uma ferramenta externa. Não medi o tempo de anotação; cronometre a primeira janela antes de fechar o cronograma.

| Fase | O que anotar | Por jogo | Total | Libera |
| --- | --- | --- | --- | --- |
| 1 (piloto) | Quadros sorteados em 10 janelas iguais do clipe (6 por janela), com caixa, classe e time de todas as pessoas em campo e o contorno do campo | 60 quadros | 120 quadros, cerca de 2.800 caixas | braços B e C |
| 1 (piloto) | Bola: 5 janelas de 60 quadros seguidos (centro e visibilidade) | 300 quadros | 600 quadros | braço D |
| 2 | Piloto de identidade: 1 janela aleatória e 1 difícil, de 120 quadros, caixa a cada 10 quadros com interpolação | 2 janelas | 4 janelas, cerca de 1.100 caixas em quadros-chave | ensaio das métricas, sem conclusão |
| 3 | Identidade pelo protocolo da TA-151 | `teste_partida`: 3 aleatórias e 2 difíceis; noruega: 4 aleatórias e 2 difíceis | 11 janelas, 1.320 quadros, cerca de 29.000 posições | braço E e decisão sobre IDs |

Na fase 3, as quantidades são as do [protocolo](../guides/identity-evaluation.md), e um segundo anotador repete 4 janelas. O time de cada pessoa entra na mesma marcação.

**Horas de anotação (hipóteses, não medidas).** Supondo 5 s por caixa ou por quadro de bola e 20 s por contorno de campo: fase 1, cerca de 5 a 6 h; fase 2, cerca de 1,5 h; fase 3, com caixa a cada 10 quadros, cerca de 4 h, mais 1,5 h do segundo anotador. A amostra de confirmação da fase 1 (seção 6.4) repete aproximadamente o custo bruto do piloto: mais 5 a 6 h por rodada. Somando piloto, confirmação, fase 2 e fase 3, já com o segundo anotador, são cerca de 17 a 19 h brutas. Revisão e interpolação não estão nessas contas: cronometre no piloto a marcação, a revisão e a interpolação (esta na fase 2), some o tempo do segundo anotador e recalcule antes de planejar o resto.

### 6.4 Regra de decisão (proposta, a fixar antes de ver os resultados)

**A fase 1 é um piloto e não troca nenhum modelo.** Ela serve para descartar candidatos ruins, testar o processo e medir o tempo de anotação. Quadros do mesmo jogo são parecidos entre si, e dois jogos não representam outros estádios.

- **Métricas principais:** F1 de localização de pessoas e F1 da bola; acerto da classe (A e C) como secundária. Para times, a fração de jogadores de linha com o time certo. Para identidade, IDF1, com as junções falsas como trava; HOTA, AssA, IDSW e transferências são secundárias.
- **Incerteza:** a unidade é a janela, não o quadro. Nas pessoas, cada um dos 10 trechos iguais do clipe é uma janela; na bola, cada sequência de 60 quadros. Em cada jogo, separadamente, sortear as janelas com reposição (tantas quantas existem), usar o mesmo sorteio para candidato e base e repetir 1.000 vezes, com a semente registrada.
  - **F1 em cada reamostragem:** somar VP, FP e FN das janelas sorteadas (uma janela repetida conta de novo) e calcular `2·VP / (2·VP + FP + FN)`. Não fazer média dos F1 das janelas.
  - **IDF1 em cada reamostragem:** casar identidades dentro de cada janela, somar IDTP, IDFP e IDFN das janelas sorteadas e calcular `2·IDTP / (2·IDTP + IDFP + IDFN)`. É como o `bootstrap_difference` do [`identity_metrics.py`](../../src/identity_metrics.py) já agrega; na detecção, o script novo precisa fazer o mesmo.
  - **Intervalo:** percentis 2,5 e 97,5 das 1.000 diferenças candidato menos base (interpolação linear, o padrão do NumPy). "Acima de zero" quer dizer que o percentil 2,5 é maior que zero; "abaixo de zero", que o 97,5 é menor que zero. Publicar também o valor por janela. Com poucas janelas o intervalo é descritivo, não um intervalo de confiança de 95%.
- **Depois do piloto:** descartar o candidato se o intervalo ficar todo abaixo de zero em algum jogo. Para os demais, anotar **uma única vez** uma amostra de confirmação nova, sem repetir quadros do piloto, do mesmo tamanho dele: por jogo, 60 quadros de pessoas (6 quadros novos em cada um dos 10 trechos) e 5 janelas novas de bola.
- **Troca de detector:** decidida **somente com a amostra de confirmação**. O piloto serviu para escolher os candidatos, então não entra na decisão (juntá-lo favoreceria o candidato escolhido). Trocar só se, nos dois jogos, o intervalo da diferença de F1 (de pessoas ou da bola, conforme o detector) ficar acima de zero, a diferença na amostra for de pelo menos 2 pontos (mínimo que vale o trabalho da troca, não uma precisão garantida pela amostra), o recall não cair, não surgirem erros novos no `validate_output.py` e o tempo por quadro não passar do dobro. Fora disso, o resultado é inconclusivo e o modelo atual fica.
- **Times e identidade:** também decididas fora do piloto. Times usam só os quadros da amostra de confirmação (se ela ainda não existir, é preciso anotá-la); identidade usa só as janelas da fase 3, sem as do piloto da fase 2, com o estrato aleatório como número principal. Nos dois casos o intervalo da diferença precisa ficar acima de zero nos dois jogos; na identidade, as junções falsas não podem aumentar.
- Os limiares de confiança são escolhidos em dados de desenvolvimento (validação dos conjuntos públicos), nunca nos quadros de teste.

## 7. O que não foi verificado

- Nenhum modelo foi baixado ou executado. Os custos de GPU e de esforço são estimativas, e as horas de anotação são hipóteses.
- Os números de COCO, SportsMOT e latência são dos autores. A tabela comparativa do README do RF-DETR é feita pela própria Roboflow.
- Li só o resumo, ou trechos, de: RT-DETR, RT-DETRv2, D-FINE, DEIMv2, LW-DETR, ViTPose, ViTPose++, TransReID, SOLIDER, KPR, MeMOTR, MOTRv2, PARSeq, SigLIP, TOTNet e TrackNetV4. Do RF-DETR e do MOTIP, li trechos do texto (tabelas, treino e velocidade), não o artigo inteiro. (O do RF-DETR e o do TOTNet foram depois lidos inteiros na [busca complementar](ta219-transformers-rastreamento.md#4-fichas-dos-artigos-lidos-inteiros).)
- Licenças vêm dos arquivos `LICENSE`, da API do GitHub, dos cartões do Hugging Face e dos metadados dos nossos pesos, consultados em 22/12/2026. Não conferi os termos de COCO, Objects365, Market-1501, MSMT17, SoccerNet nem dos conjuntos da Roboflow (o `inputs.md` registra CC BY 4.0 para o conjunto de bola v2, com ressalva de linhagem).
- Não sei se o RF-DETR distorce o quadro 16:9 para uma entrada quadrada nem como se comporta com recortes da nossa bola.
- O tamanho da bola em pixels não foi medido estatisticamente.
- A busca por modelos de futebol foi curta e não é uma revisão sistemática.
