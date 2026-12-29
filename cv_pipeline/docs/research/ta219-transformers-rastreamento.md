# TA-219 (continuação): transformers para rastrear bola e jogadores

Pesquisa feita em 29/12/2026. Complementa a [TA-219](ta219-transformers.md) (detectores, times, identidade, pose), a [TA-144](literature-ball-detection.md) (bola) e a [TA-143](literature-id-tracking.md) (identidade), sem repetir o que já está nelas. **Nada foi instalado, baixado como peso, treinado ou executado.** Nenhum número abaixo foi medido nos nossos jogos.

Marcação usada: **[R]** = li só o resumo (*abstract*) do artigo; **[T]** = li trechos ou tabelas do texto; **[Repo]** = conferi no repositório, no README, na licença ou na API do Hugging Face. Nenhum artigo foi lido inteiro. Os tempos e notas são dos autores, no hardware deles.

## Resumo

- **Não encontrei nenhum transformer pronto, com pesos e para futebol, que rastreie a bola ou escolha entre os candidatos do detector.** A busca foi por arXiv, GitHub, Hugging Face e busca na web; não é revisão sistemática, então isso não prova que não existe.
- **Primeiro passo:** escolher a bola com os quadros anteriores, sem treino, sobre os candidatos que o [`measure_ball_detector.py`](../../scripts/measure_ball_detector.py) já salva (um JSONL por vídeo).
- **Segundo passo:** testar outro detector. Para a bola com vários quadros, a referência mais barata é o **WASB** (convolucional, com pesos de futebol). Entre os transformers, o teste continua sendo o **RF-DETR** da TA-219.
- **Jogadores:** os candidatos úteis são os que recebem as caixas de um detector de fora (**CAMELTrack**, **TDLP**). Eles ficam para quando a identidade voltar à fila.

## 1. O que o nosso caso pede

- Vídeo de transmissão em 1920×1080 (um dos jogos em 1920×1200), bola com cerca de 10 px, câmera que gira e dá zoom, bolas reservas, oclusão.
- Entrada disponível: o vídeo e **todos os candidatos de bola por quadro** (caixa e confiança). Hoje o `select_ball` ([`ball_detector.py`](../../src/ball_detector.py)) fica só com o de maior confiança depois do filtro de campo, sem olhar o passado.
- Execução no Colab. Máquina local sem GPU NVIDIA.

Antes de qualquer modelo, a medição da [TA-155](../../README.md#ball-detector-baseline-ta-155) responde o que um seletor pode ganhar: `ceiling` (há um candidato certo?) contra `filtered` (o pipeline o escolheu?). **Se os dois estiverem próximos, trocar a escolha não adianta e o problema é o detector.**

## 2. Bola e objetos minúsculos

### 2.1 Detectores com transformer e vários quadros

| Candidato | Entrada → saída | Código, pesos e licenças | Treino e termos | Publicado (pelos autores) | Encaixe |
| --- | --- | --- | --- | --- | --- |
| **TrackNetV5** (2025), [artigo](https://arxiv.org/abs/2512.02789) [T], [SDK](https://github.com/thaonan/TrackNetV5-SDK) [Repo] | 3 quadros → mapa de calor por quadro; um cabeçote transformer corrige um resíduo | O SDK se declara oficial, **sem arquivo de licença**, e diz que **pesos e dados são privados** | tênis (conjunto TrackNetV2); termos não conferidos | F1 0,986 contra 0,968 do TrackNetV2, a 4 px; 38 passagens/s (114 quadros/s) numa T4 | Só treinando do zero, sem licença clara de código. Não usar. |
| **Tiny-ball ViT** (ICIC 2024), [artigo](https://link.springer.com/chapter/10.1007/978-981-97-5588-2_31) [R], [repositório](https://github.com/Gi-gigi/TrackFormer) [Repo] | sequência de quadros → posição; backbone ViT com amostragem de contexto global | README diz que o código "será liberado"; há uma pasta `code/` que não inspecionei; **sem licença**, pesos não vistos | LaTBT, dos autores, em parte no Drive; sem termos | não vi números | Não usar sem licença. |

Um terceiro "TrackNetV5", de [peteca](https://github.com/gino6178/TrackNetV5), é outro modelo, sem transformer e sem licença.

### 2.2 Rastreadores de um só objeto (SOT)

Recebem a caixa da bola no primeiro quadro e a seguem. **Nenhum foi validado em bola de futebol de 10 px**, e todos precisam de um detector para começar, para reiniciar depois de cortes e para recuperar a bola perdida.

| Candidato | Ideia | Licença do código / dos pesos | Publicado | Encaixe |
| --- | --- | --- | --- | --- |
| **DAM4SAM** (2024), [artigo](https://arxiv.org/abs/2411.17576) [T], [código](https://github.com/jovanavidenovic/DAM4SAM) [Repo] | SAM 2.1 com memória específica para objetos parecidos com o alvo (*distratores*) | Apache 2.0 / SAM 2.1 Apache 2.0 | 11 quadros/s numa A100 (SAM 2.1: 13,3) | O mais próximo do problema das bolas reservas. Num [comparativo em objetos rápidos](https://arxiv.org/abs/2512.09633) [T] (46 sequências, não é futebol), foi o melhor de quatro, mas todos falham por completo em algumas. |
| **SAMURAI** (2024), [artigo](https://arxiv.org/abs/2411.11922) [R], [código](https://github.com/yangchris11/samurai) [Repo] | SAM 2 com memória escolhida também pelo movimento | Apache 2.0 / pesos do SAM 2 | não anotei | Alternativa ao DAM4SAM. |
| **SAM 3 / 3.1**, [código](https://github.com/facebookresearch/sam3) [Repo] | detecta, segmenta e segue por texto ou exemplo | [SAM License](https://github.com/facebookresearch/sam3/blob/main/LICENSE) própria, com restrições de uso; pesos com [acesso por pedido](https://huggingface.co/facebook/sam3.1) | não anotei | Mais pesado e com termos próprios. Não priorizar. |
| **KeepTrack** (ICCV 2021), [artigo](https://arxiv.org/abs/2103.16556) [T], [código](https://github.com/visionml/pytracking) [Repo] | **rede de associação entre candidatos**: segue também os distratores para não confundi-los com o alvo | **GPL-3.0** / termos dos pesos não conferidos | 18,3 quadros/s numa RTX 2080 Ti | A ideia é a mais parecida com "escolher entre candidatos", mas os candidatos vêm do próprio rastreador; usar os nossos exigiria adaptar e retreinar. |
| **OSTrack** ([artigo](https://arxiv.org/abs/2203.11991) [R], [código](https://github.com/botaoye/OSTrack)), **LoRAT** ([código](https://github.com/LitingLin/LoRAT)) [Repo] | transformers SOT genéricos | MIT e Apache 2.0 / termos dos pesos não conferidos | referência em bases genéricas | Sem tratamento específico para distratores minúsculos. |
| **CoTracker3** (2024), [artigo](https://arxiv.org/abs/2410.11831) [R], [código](https://github.com/facebookresearch/co-tracker) [Repo] | segue **pontos**, inclusive ocultos | **CC BY-NC 4.0** no código e nos pesos | ver artigo | Uso só não comercial; ponto de 10 px com borrão é um risco. |

### 2.3 Modelos que olham a trajetória ou a sequência de candidatos

| Candidato | Entrada → saída | Código, pesos, licença | Publicado | Encaixe |
| --- | --- | --- | --- | --- |
| **Ball radar** (KDD 2023), [artigo](https://arxiv.org/abs/2306.08206) [T], [código](https://github.com/hyunsungkim-ds/ballradar) [Repo] | **trajetórias dos 22 jogadores** → posição da bola e posse (Set Transformer + LSTM) | sem licença; pesos não publicados no repositório | erro médio de cerca de 3,7 a 5,5 m nas variantes hierárquicas, em dados da Metrica e da Fitogether (não são transmissão) | Não localiza a bola no pixel e exige jogadores completos em metros, o que a transmissão não dá. No máximo um *prior* futuro. |
| **Uplifting Table Tennis** (2025), [artigo](https://arxiv.org/abs/2511.20250) [T] | sequência de posições 2D da bola e pontos da mesa → trajetória 3D e efeito, com transformer | não conferi | tênis de mesa | Mostra um transformer sobre detecções salvas, mas resolve outra tarefa (3D). |

Não achei um transformer treinado para **escolher** a bola entre candidatos em transmissão monocular. Construir um nosso é possível (cada candidato de cada quadro vira um *token* com posição, confiança e recorte; a saída é qual deles é a bola, ou nenhum), mas precisa de muitas sequências anotadas **de outros jogos**: os nossos dois ficam só para avaliação (TA-219, seção 6.1).

### 2.4 Referências sem transformer (para a comparação ser justa)

| Referência | Por que entra | Licença e pesos | Publicado |
| --- | --- | --- | --- |
| **Kalman ou Viterbi** sobre os candidatos (nosso) | é o primeiro passo; sem pesos, CPU | código nosso | não há; medir |
| **WASB** ([TA-144](literature-ball-detection.md)) | 3 quadros; **tem pesos de futebol** ([model zoo](https://github.com/nttcom/WASB-SBDT/blob/main/MODEL_ZOO.md)) [Repo] | código MIT; termos dos pesos e dos dados de futebol não confirmados | ver TA-144 |
| **TOTNet** (2025), [artigo](https://arxiv.org/abs/2508.09650) [T], [código](https://github.com/AugustRushG/TOTNet) [Repo] | convoluções 3D, feito para oclusão; **pesos no próprio repositório** (tênis, peteca, tênis de mesa; nenhum de futebol) | MIT; o conjunto TTA é [CC BY-NC 4.0](https://huggingface.co/datasets/AugustRushG123/TTA_Tracking), com acesso por pedido | no TTA, RMSE 37,30 (WASB), 12,31 (TOTNet) e 7,19 (com fluxo óptico); 28 quadros/s sem e 12 com fluxo (GPU não anotada) |
| **TrackNetV3** / **V4** ([V3](https://github.com/qaz812345/TrackNetV3), [V4](https://github.com/TrackNetV4/TrackNetV4)) [Repo] | família de mapa de calor | MIT (V3 inclui os pesos na licença). No V4, os links de pesos do [documento de resultados](https://github.com/TrackNetV4/TrackNetV4/blob/main/docs/RESULT.md) estão vazios | esportes de raquete |

## 3. Vários jogadores com transformers

A TA-219 já cobre MOTIP, MeMOTR, MOTRv2 e a religação com ReID. Aqui entram os demais. **SportsMOT** (basquete, vôlei e futebol) é [CC BY-NC 4.0](https://github.com/MCG-NJU/SportsMOT) e anota só atletas em quadra, sem árbitro; o **SoccerNet-Tracking** exige aceitar um termo para os vídeos.

### 3.1 Associação sobre um detector de fora (encaixe melhor)

| Candidato | Entrada → saída | Licença do código / dos pesos | Treino | Publicado (SportsMOT, HOTA) e velocidade | Encaixe |
| --- | --- | --- | --- | --- | --- |
| **CAMELTrack** (2025), [artigo](https://arxiv.org/abs/2505.01257) [T], [código](https://github.com/TrackingLaboratory/CAMELTrack) [Repo] | caixas + aparência (+ pose) → IDs, online; transformer no lugar das regras | Apache 2.0 / [Apache 2.0 no Hugging Face](https://huggingface.co/trackinglaboratory/CAMELTrack) | SportsMOT e outros | 80,4 (Deep-EIoU: 77,2). 13 quadros/s no MOT17 com detector, pose e ReID; treino do módulo em cerca de 1 h numa GPU | Precisa do vídeo (recortes para o ReID). Roda no TrackLab. |
| **TDLP** (2025), [artigo](https://arxiv.org/abs/2512.22105) [T], [código](https://github.com/Robotmurlock/TDLP) [Repo] | liga cada trilha à próxima detecção; há versão **só com caixas** | MIT / pesos no Drive, **sem licença declarada** | SportsMOT e outros | 81,9 completo; **74,8 só com caixas**, abaixo do Deep-EIoU. Só a associação: 60 quadros/s (caixas) e 11 (completo), com GPU de consumo | A versão de caixas pode rodar sobre detecções salvas. O pipeline hoje não salva as caixas (TA-219, 6.2). |

### 3.2 Ponta a ponta (detector e rastreador juntos)

| Candidato | Licença / pesos | Publicado (SportsMOT, HOTA) | Observação |
| --- | --- | --- | --- |
| **SambaMOTR** (2024), [artigo](https://arxiv.org/abs/2410.01806) [T], [código](https://github.com/mattiasegu/sambamotr) [Repo] | MIT; o README anuncia pesos | 69,8; 16 quadros/s numa RTX 4090 | DETR com memória em modelo de espaço de estados (não é só atenção). |
| **MATR** (2025), [artigo](https://arxiv.org/abs/2509.21715) [R] | não achei repositório | 72,2 | Sem código, não testável. |
| **MOTIP** (na TA-219) | Apache 2.0 | 72,6; 22,8 quadros/s (FP16, RTX A5000) | Trocaria detector, rastreador e filtro de campo de uma vez. |

### 3.3 Referências sem transformer de associação

| Referência | Licença | Publicado | Observação |
| --- | --- | --- | --- |
| BoT-SORT atual | AGPL-3.0 na versão usada | (nossa base) | é contra ela que se compara |
| Deep-EIoU ([código](https://github.com/hsiangwei0903/Deep-EIoU)) | **sem arquivo de licença** | SportsMOT HOTA 77,2 | detector forte + regras + ReID |
| **McByte++** (2026), [artigo](https://arxiv.org/abs/2608.15688) [T], [código](https://github.com/tstanczyk95/McBytePlusPlus) [Repo] | Apache 2.0 (os componentes e pesos têm termos próprios) | SportsMOT HOTA 79,9 online e 81,5 com GTA-Link, sem treino; cerca de 9 quadros/s no SoccerNet com ReID online | usa máscaras propagadas e ReID, que têm modelos transformer por baixo |

**Cuidado com números do SoccerNet-Tracking:** o conjunto de teste de 2022 fornece as detecções corretas (*oracle*). O McByte++ chega a HOTA 87,5 assim (88,6 com GTA-Link). Isso mede só a associação e não se compara com um pipeline com detector próprio.

## 4. Recomendação, na ordem combinada

| Ordem | O que fazer | Por quê | Critério para seguir | Esforço (avaliação minha) |
| --- | --- | --- | --- | --- |
| 1 | **Escolher a bola com os quadros anteriores, sem treino:** programação dinâmica (Viterbi) numa janela curta, com estado "sem bola" e penalidade para objeto parado, sobre os candidatos salvos pela TA-155. Descontar o movimento da câmera. Comparar com o `filtered` atual e com o `ceiling`. | usa o que já existe, roda na CPU, sem licença nova | precisão e recall nas marcas; erros em reinícios de jogo contados à parte | 1 a 2 dias |
| 2 | **Outro detector, um por vez:** RF-DETR nos mesmos recortes (TA-219) e, como referência de vários quadros, WASB com pesos de futebol | ataca o que o passo 1 não alcança (`ceiling` baixo) | mesmas métricas, mesmos quadros; repetir o seletor do passo 1 em cima | baixo a médio; confirmar antes os termos dos pesos do WASB |
| 3 | Só se sobrar erro em quadros sem candidato certo: ensaio curto com **DAM4SAM**, iniciado por uma detecção de alta confiança, para preencher buracos | barato de tentar no Colab, sem treino | medir trilhas presas no objeto errado, não só cobertura | 1 dia |
| 4 | Só se sobrar erro de **escolha** depois do passo 1: um transformer pequeno de candidatos, nosso | não existe pronto | exige sequências anotadas de outros jogos | alto |
| Depois | Jogadores: CAMELTrack ou TDLP contra o BoT-SORT, com o mesmo detector | associação aprendida e modular | HOTA e IDF1 no gabarito da TA-151 | médio a alto |

Não recomendo agora: TrackNetV5 e Tiny-ball ViT (sem pesos ou sem licença), rastreadores de ponta a ponta e o Ball radar.

## 5. O que não foi verificado

- Nada foi executado; não sei se algum modelo cabe na T4 com os nossos recortes, nem como se comporta com bola de 10 px, corte de câmera ou zoom.
- Não abri os arquivos de pesos, e a existência de um link não garante que o download funcione. Pesos no Drive (TDLP, LoRAT, WASB) não foram testados.
- Não conferi os termos de ISSIA, do conjunto TrackNet, do SoccerNet além da exigência de termo, dos pesos de aparência (ReID) e de pose usados por CAMELTrack, TDLP e McByte++.
- Os números de HOTA vêm de protocolos que podem diferir (uso do conjunto de validação no treino, detector, pós-processamento). Não são uma classificação.
- A frase "não encontrei" vale só para as buscas desta data.
