# TA-219 (continuação): transformers para rastrear bola e jogadores

Pesquisa feita em 29/12/2026. Complementa a [TA-219](ta219-transformers.md) (detectores, times, identidade, pose), a [TA-144](literature-ball-detection.md) (bola) e a [TA-143](literature-id-tracking.md) (identidade), sem repetir o que já está nelas. **Nada foi instalado, baixado como peso, treinado ou executado.** Nenhum número abaixo foi medido nos nossos jogos.

Marcação usada: **[I]** = artigo lido inteiro (texto e apêndices; **as figuras não foram vistas**); **[T]** = lido em parte; **[R]** = só o resumo (*abstract*); **[Repo]** = conferi no repositório, no README, na licença ou na API do Hugging Face. Nove artigos foram lidos inteiros e têm ficha na [seção 4](#4-fichas-dos-artigos-lidos-inteiros). Os tempos e notas são dos autores, no hardware deles.

## Resumo

- **Não encontrei nenhum transformer pronto, com pesos e para futebol, que rastreie a bola ou escolha entre os candidatos do detector.** A busca foi por arXiv, GitHub, Hugging Face e busca na web; não é revisão sistemática, então isso não prova que não existe.
- **Primeiro passo:** escolher a bola com os quadros anteriores, sem treino, sobre os candidatos que o [`measure_ball_detector.py`](../../scripts/measure_ball_detector.py) já salva (um JSONL por vídeo).
- **Segundo passo:** testar outro detector, começando pelo **RF-DETR** nos mesmos recortes (TA-219). O **WASB** vem depois: ele reduz o quadro inteiro para 288×512, o que deixaria a nossa bola com uns 3 px, então precisaria de recortes ou de retreino, e o repositório não publica o código de treino.
- **Quanto o primeiro passo pode ganhar:** os artigos dão pouca evidência (no WASB o rastreamento online quase não mudou as notas, tabela 4; o Maksai usa várias câmeras), mas a [medição da TA-155](ta155-detector-bola.md), incluída em 29/12/2026 depois desta busca, mostra ganho nos nossos dois clipes numa simulação: cobertura exportada de 39,0% para 51,5% (Argentina) e de 59,4% para 63,3% (Noruega), com ajuste nos mesmos clipes.
- **Jogadores:** os candidatos úteis são os que recebem as caixas de um detector de fora (**CAMELTrack**, **TDLP**). Eles ficam para quando a identidade voltar à fila.

## 1. O que o nosso caso pede

- Vídeo de transmissão em 1920×1080 (um dos jogos em 1920×1200), bola com cerca de 10 px, câmera que gira e dá zoom, bolas reservas, oclusão.
- Entrada disponível: o vídeo e **todos os candidatos de bola por quadro** (caixa e confiança). Hoje o `select_ball` ([`ball_detector.py`](../../src/ball_detector.py)) fica só com o de maior confiança depois do filtro de campo, sem olhar o passado.
- Execução no Colab. Máquina local sem GPU NVIDIA.

A [medição da TA-155](ta155-detector-bola.md) responde o que um seletor pode ganhar. A maior perda é do detector (34% e 44% dos quadros sem a bola certa entre os candidatos, Noruega e Argentina); depois da detecção perdem-se 7% e 17%, porque um rival mais confiante vence ou a regra de velocidade retira a bola certa. São dois clipes de 60 s; esta busca não refez a medição.

## 2. Bola e objetos minúsculos

### 2.1 Detectores com transformer e vários quadros

| Candidato | Entrada → saída | Código, pesos e licenças | Treino e termos | Publicado (pelos autores) | Encaixe |
| --- | --- | --- | --- | --- | --- |
| **TrackNetV5** (2025), [artigo](https://arxiv.org/abs/2512.02789) [I], [SDK](https://github.com/thaonan/TrackNetV5-SDK) [Repo] | 3 quadros (512×288) → mapa de calor por quadro; um cabeçote transformer corrige um resíduo | O SDK se declara oficial; não há arquivo de licença, mas o [README](https://github.com/thaonan/TrackNetV5-SDK#license) o declara **software proprietário, com todos os direitos reservados, só para intercâmbio técnico e estudo acadêmico**. Diz que **pesos e dados são privados** | tênis (TrackNetV2) e um conjunto privado; termos não conferidos | F1 0,986 contra 0,968 do TrackNetV2, a 4 px, **em validação (divisão 7:3, sem teste separado)**; 114 quadros/s numa T4 | Código proprietário e sem pesos. Não usar. |
| **Tiny-ball ViT** (ICIC 2024), [artigo](https://link.springer.com/chapter/10.1007/978-981-97-5588-2_31) [R], [repositório](https://github.com/Gi-gigi/TrackFormer) [Repo] | sequência de quadros → posição; backbone ViT com amostragem de contexto global | README diz que o código "será liberado"; há uma pasta `code/` que não inspecionei; **sem licença**, pesos não vistos | LaTBT, dos autores, em parte no Drive; sem termos | não vi números | Não usar sem licença. |

Um terceiro "TrackNetV5", de [peteca](https://github.com/gino6178/TrackNetV5) [Repo], é outro modelo, sem transformer e sem licença.

### 2.2 Rastreadores de um só objeto (SOT)

Recebem a caixa da bola no primeiro quadro e a seguem. **Nenhum foi validado em bola de futebol de 10 px**, e todos precisam de um detector para começar, para reiniciar depois de cortes e para recuperar a bola perdida.

| Candidato | Ideia | Licença do código / dos pesos | Publicado | Encaixe |
| --- | --- | --- | --- | --- |
| **DAM4SAM** (2024), [artigo](https://arxiv.org/abs/2411.17576) [I], [código](https://github.com/jovanavidenovic/DAM4SAM) [Repo] | SAM 2.1 com memória específica para objetos parecidos com o alvo (*distratores*) | Apache 2.0 / SAM 2.1 Apache 2.0 | 11 quadros/s (SAM 2.1: 13,3), numa A100 | O mais próximo do problema das bolas reservas, mas avaliado em objetos genéricos. Num [comparativo em objetos rápidos](https://arxiv.org/abs/2512.09633) [T] (46 sequências, não é futebol), foi o melhor de quatro, mas todos falham por completo em algumas. |
| **SAMURAI** (2024), [artigo](https://arxiv.org/abs/2411.11922) [R], [código](https://github.com/yangchris11/samurai) [Repo] | SAM 2 com memória escolhida também pelo movimento | Apache 2.0 / pesos do SAM 2 | não anotei | Alternativa ao DAM4SAM. |
| **SAM 3 / 3.1**, [código](https://github.com/facebookresearch/sam3) [Repo] | detecta, segmenta e segue por texto ou exemplo | [SAM License](https://github.com/facebookresearch/sam3/blob/main/LICENSE) própria, com restrições de uso; pesos com [acesso por pedido](https://huggingface.co/facebook/sam3.1) | não anotei | Mais pesado e com termos próprios. Não priorizar. |
| **KeepTrack** (ICCV 2021), [artigo](https://arxiv.org/abs/2103.16556) [I], [código](https://github.com/visionml/pytracking) [Repo] | rastreador convolucional (SuperDiMP) mais uma **rede de associação entre candidatos** com atenção: segue também os distratores | **GPL-3.0** / termos dos pesos não conferidos | 18,3 quadros/s numa RTX 2080 Ti | A ideia é a mais parecida com "escolher entre candidatos", mas os candidatos vêm do próprio rastreador; usar os nossos exigiria adaptar e retreinar. |
| **OSTrack** ([artigo](https://arxiv.org/abs/2203.11991) [R], [código](https://github.com/botaoye/OSTrack) [Repo]), **LoRAT** ([código](https://github.com/LitingLin/LoRAT)) [Repo] | transformers SOT genéricos | MIT e Apache 2.0 / termos dos pesos não conferidos | referência em bases genéricas | Sem tratamento específico para distratores minúsculos. |
| **CoTracker3** (2024), [artigo](https://arxiv.org/abs/2410.11831) [R], [código](https://github.com/facebookresearch/co-tracker) [Repo] | segue **pontos**, inclusive ocultos | **CC BY-NC 4.0** no código e nos pesos | ver artigo | Uso só não comercial; ponto de 10 px com borrão é um risco. |

### 2.3 Modelos que olham a trajetória ou a sequência de candidatos

| Candidato | Entrada → saída | Código, pesos, licença | Publicado | Encaixe |
| --- | --- | --- | --- | --- |
| **Ball radar** (KDD 2023), [artigo](https://arxiv.org/abs/2306.08206) [T], [código](https://github.com/hyunsungkim-ds/ballradar) [Repo] | **trajetórias dos 22 jogadores** → posição da bola e posse (Set Transformer + LSTM) | sem licença; pesos não publicados no repositório | erro médio de cerca de 3,7 a 5,5 m nas variantes hierárquicas, em dados da Metrica e da Fitogether (não são transmissão) | Não localiza a bola no pixel e exige jogadores completos em metros, o que a transmissão não dá. No máximo um *prior* futuro. |
| **Uplifting Table Tennis** (2025), [artigo](https://arxiv.org/abs/2511.20250) [T] | sequência de posições 2D da bola e pontos da mesa → trajetória 3D e efeito, com transformer | não conferi | tênis de mesa | Mostra um transformer sobre detecções salvas, mas resolve outra tarefa (3D). |

Não achei um transformer treinado para **escolher** a bola entre candidatos em transmissão monocular. Construir um nosso é possível (cada candidato de cada quadro vira um *token* com posição, confiança e recorte; a saída é qual deles é a bola, ou nenhum) e precisa de sequências anotadas **de outros jogos**: os nossos dois ficam só para avaliação (TA-219, seção 6.1). Não é preciso anotar cada distrator: o KeepTrack treinou a associação só com o alvo anotado, mais autossupervisão e seleção de exemplos difíceis.

### 2.4 Referências sem transformer (para a comparação ser justa)

| Referência | Por que entra | Licença e pesos | Publicado |
| --- | --- | --- | --- |
| **Kalman ou Viterbi** sobre os candidatos (nosso) | é o primeiro passo; sem pesos, CPU | código nosso | não há; medir |
| **WASB** ([artigo](https://arxiv.org/abs/2311.05237) [I], [TA-144](literature-ball-detection.md)) | 3 quadros; **tem pesos de futebol** ([model zoo](https://github.com/nttcom/WASB-SBDT/blob/main/MODEL_ZOO.md)) [Repo]; convolucional | código MIT; termos dos pesos e dos dados de futebol não confirmados | no futebol: F1 88,3, AP 83,6, 55,7 quadros/s numa V100 (tabela 2) |
| **TOTNet** (2025), [artigo](https://arxiv.org/abs/2508.09650) [I], [código](https://github.com/AugustRushG/TOTNet) [Repo] | convoluções 2D e 3D, feito para oclusão; **pesos no próprio repositório** (tênis, peteca, tênis de mesa; nenhum de futebol) | MIT; o conjunto TTA é [CC BY-NC 4.0](https://huggingface.co/datasets/AugustRushG123/TTA_Tracking), com acesso por pedido | no TTA, oclusão total, RMSE 37,30 (WASB), 12,31 (TOTNet) e 7,19 (variante com fluxo óptico); 28 e 12 quadros/s (tabela 2) |
| **TrackNetV3** / **V4** ([V3](https://github.com/qaz812345/TrackNetV3), [V4](https://github.com/TrackNetV4/TrackNetV4)) [Repo] | família de mapa de calor | MIT (V3 inclui os pesos na licença). No V4, os links de pesos do [documento de resultados](https://github.com/TrackNetV4/TrackNetV4/blob/main/docs/RESULT.md) estão vazios | esportes de raquete |

## 3. Vários jogadores com transformers

A TA-219 já cobre MOTIP, MeMOTR, MOTRv2 e a religação com ReID. Aqui entram os demais. **SportsMOT** (basquete, vôlei e futebol) é [CC BY-NC 4.0](https://github.com/MCG-NJU/SportsMOT) [Repo] e anota só atletas em quadra, sem árbitro; o **SoccerNet-Tracking** exige aceitar um termo para os vídeos.

### 3.1 Associação sobre um detector de fora (encaixe melhor)

| Candidato | Entrada → saída | Licença do código / dos pesos | Treino | Publicado (SportsMOT, HOTA) e velocidade | Encaixe |
| --- | --- | --- | --- | --- | --- |
| **CAMELTrack** (2025), [artigo](https://arxiv.org/abs/2505.01257) [I], [código](https://github.com/TrackingLaboratory/CAMELTrack) [Repo] | caixas + aparência (+ pose) → IDs, online; transformer no lugar das regras | Apache 2.0 / [Apache 2.0 no Hugging Face](https://huggingface.co/trackinglaboratory/CAMELTrack) | SportsMOT e outros | 80,4 no artigo, sem pose; **80,3 com os pesos publicados do SportsMOT, que são a variante com pose** (Deep-EIoU: 77,2). 13 quadros/s no MOT17 com detector, pose e ReID; treino do módulo em cerca de 1 h numa GPU | Precisa do vídeo (recortes para pose e ReID). A configuração padrão traz módulos AGPL e não OSI (seção 4.7). |
| **TDLP** (2025), [artigo](https://arxiv.org/abs/2512.22105) [I], [código](https://github.com/Robotmurlock/TDLP) [Repo] | liga cada trilha à próxima detecção; há versão **só com caixas** | MIT / pesos no Drive, **sem licença declarada** | SportsMOT e outros | 81,9 completo e 74,8 só com caixas, treinados só no *train* (Deep-EIoU: 74,1 só no *train*, 77,2 com *train*+*val*). Associação: 60 quadros/s (caixas) e 11 (completo) | A versão de caixas pode rodar sobre detecções salvas. O pipeline hoje não salva as caixas (TA-219, 6.2). |

### 3.2 Ponta a ponta (detector e rastreador juntos)

| Candidato | Licença / pesos | Publicado (SportsMOT, HOTA) | Observação |
| --- | --- | --- | --- |
| **SambaMOTR** (2024), [artigo](https://arxiv.org/abs/2410.01806) [T], [código](https://github.com/mattiasegu/sambamotr) [Repo] | MIT; [pesos no Hugging Face](https://huggingface.co/mattiasegu/sambamotr) | 69,8 no artigo; o README hoje informa 70,5 (Deformable DETR) e 72,1 (DAB-D-DETR); 16 quadros/s numa RTX 4090 | DETR com memória em modelo de espaço de estados (não é só atenção). |
| **MATR** (2025), [artigo](https://arxiv.org/abs/2509.21715) [R] | não achei repositório | 72,2 | Sem código, não testável. |
| **MOTIP** (na TA-219) | Apache 2.0 | 72,6; 22,8 quadros/s (FP16, RTX A5000) | Trocaria detector, rastreador e filtro de campo de uma vez. |

### 3.3 Referências sem transformer de associação

| Referência | Licença | Publicado | Observação |
| --- | --- | --- | --- |
| BoT-SORT atual | AGPL-3.0 na versão usada | (nossa base) | é contra ela que se compara |
| Deep-EIoU ([código](https://github.com/hsiangwei0903/Deep-EIoU) [Repo]) | **sem arquivo de licença** | SportsMOT HOTA 77,2 | detector forte + regras + ReID |
| **McByte++** (2026), [artigo](https://arxiv.org/abs/2608.15688) [T], [código](https://github.com/tstanczyk95/McBytePlusPlus) [Repo] | Apache 2.0 (os componentes e pesos têm termos próprios) | SportsMOT HOTA 79,9 online e 81,5 com GTA-Link, sem treino; 8,7 quadros/s no SoccerNet com ReID online (só rastreamento, sem detector, numa H100) | usa máscaras propagadas e ReID, que têm modelos transformer por baixo. A versão atual [carrega todos os quadros na memória de uma vez](https://github.com/tstanczyk95/McBytePlusPlus#readme), um risco no Colab com um jogo em 1080p |

**Cuidado com números do SoccerNet-Tracking:** o conjunto de teste de 2022 fornece as detecções corretas (*oracle*). O McByte++ chega a HOTA 87,5 assim (88,6 com GTA-Link). Isso mede só a associação e não se compara com um pipeline com detector próprio.

## 4. Fichas dos artigos lidos inteiros

"Usa os nossos candidatos?" quer dizer: dá para alimentar o método com o JSONL por quadro da TA-155, sem rodar outro detector. As referências bibliográficas não foram lidas; nos nove, o texto lido é o da versão HTML do arXiv. Onde o artigo remete a material suplementar publicado à parte (Maksai e TOTNet), ele **não** foi lido.

### 4.1 WASB ([arXiv 2311.05237](https://arxiv.org/abs/2311.05237)): lido inteiro

- **Entrada:** 3 quadros reduzidos para 288×512 (seção 5.2). Rede convolucional (HRNet pequena), 1,5 milhão de parâmetros.
- **Dados de futebol:** ISSIA reanotado, 6 câmeras **fixas**, 1920×1080 a 25 quadros/s, um jogo; 11.994 quadros de treino e 5.999 de teste; deslocamento médio da bola de 10,4 e 15,7 px (tabela 1).
- **Números (tabela 2, tolerância de 4 px):** futebol, passo 3: F1 88,3, acurácia 97,9, AP 83,6, 55,7 quadros/s; passo 1: 88,2, 97,9, 86,2 e 23,6 quadros/s.
- **Rastreador (seção 3.3 e tabela 4):** prevê a posição por velocidade e aceleração, descarta candidatos distantes e pega o de maior confiança. **No futebol e na peteca não mudou F1 nem AP; no tênis somou 0,1 a 0,2.** Kalman e filtro de partículas não trouxeram ganho.
- **Tamanho do objeto:** para nós, a redução do quadro inteiro para 512 de largura é de 3,75 vezes, ou seja, bola de 10 px → cerca de 2,7 px (conta minha). Usar recortes com o WASB não foi testado.
- **Limitações (seção 5.5):** não trata várias bolas, que é o nosso caso das bolas reservas.
- **Custo:** treino do zero por 30 épocas; inferência medida numa V100.
- **Código de treino:** não publicado; o [`GET_STARTED.md`](https://github.com/nttcom/WASB-SBDT/blob/main/GET_STARTED.md) marca *Training* como "TBA" [Repo]. Retreinar exigiria escrever o treino.
- **Usa os nossos candidatos?** Não, é um detector. A lógica do rastreador dá para reproduzir sobre eles.

### 4.2 Maksai, Wang e Fua ([arXiv 1511.06181](https://arxiv.org/abs/1511.06181)): lido inteiro

- **Entrada:** **várias câmeras calibradas** (posição da bola em 3D), trajetórias dos jogadores e restrições físicas; programa inteiro misto resolvido com Gurobi. Não é transformer.
- **Dados de futebol:** ISSIA com seis câmeras; 1.000 quadros de treino e 1.000 de teste; bola presente em cerca de 75%.
- **Números:** quase todos estão em figuras, que não vi. O texto diz que, no futebol, um método que só olha a bola (KSP) também vai bem, porque há menos oclusão.
- **Tamanho do objeto:** descrito como tão pequeno que o rastreador monocular comparado não o seguiu; sem valor em pixels.
- **Custo e limitações:** depende de calibração multicâmera. Nada valida a escolha em uma só câmera; sustenta apenas a ideia de otimizar ao longo do tempo.
- **Usa os nossos candidatos?** Não como está.

### 4.3 TOTNet ([arXiv 2508.09650](https://arxiv.org/abs/2508.09650)): lido inteiro

- **Entrada:** 5 quadros reduzidos para 288×512; U-Net com convoluções 2D e 3D (**não é transformer**); proposto para análise fora do tempo real.
- **Dados:** tênis de mesa (120 quadros/s), tênis, peteca e TTA (25 quadros/s, 1080p, 9.159 amostras, 1.996 oclusões). **Sem futebol.**
- **Números (tabela 2, TTA, oclusão total):** RMSE 37,30 (WASB), 12,31 (TOTNet) e 7,19 (com fluxo óptico); acurácia 0,63, 0,74 e 0,80. O teste tem 668 quadros visíveis, 72 com oclusão parcial e 67 totais; no tênis há só **5** quadros com oclusão total (tabela 1).
- **O texto não sustenta "melhor em tudo":** na peteca, em quadros sem bola visível, o RMSE do TOTNet (44,55) é pior que o do TrackNetV2 (32,95) e o do monoTrack (27,67); a variante com fluxo é pior que a sem fluxo no tênis e na peteca.
- **Ablação (tabela 3):** o aumento de dados com oclusão sozinho piora (54,26 contra 29,57); só ajuda junto com a perda ponderada por visibilidade.
- **Tamanho do objeto:** o limiar de acerto é de 5 px, "o tamanho médio da bola" (10 px em oclusão total), aparentemente no quadro reduzido; no 1080p isso daria perto de 19 px (inferência minha).
- **Custo:** 8,65 milhões de parâmetros; 28,08 quadros/s (12,19 com fluxo), GPU não informada.
- **Limitações:** linhas de base reimplementadas pelos autores; a mesma redução para 288×512 do WASB.
- **Usa os nossos candidatos?** Não.

### 4.4 KeepTrack ([arXiv 2103.16556](https://arxiv.org/abs/2103.16556)): lido inteiro

- **Entrada:** quadro e caixa inicial. Os candidatos são máximos do mapa de pontuação do próprio rastreador (acima de 0,05, até 15); a rede de associação (atenção própria e cruzada, 2 camadas, Sinkhorn) liga só pares de quadros consecutivos.
- **Dados:** LaSOT, com **só o alvo anotado**, autossupervisão com cópias sintéticas e seleção de exemplos difíceis.
- **Números (tabela 1):** a rede de associação soma 1,3 ponto de AUC no LaSOT (65,8 → 67,1).
- **Tamanho do objeto:** objetos genéricos; nada sobre alvo de 10 px.
- **Custo:** 18,3 quadros/s (29,6 na versão rápida), RTX 2080 Ti; a associação acrescenta 19,3 ms.
- **Limitações:** quando distratores se cruzam, pode trocar de alvo e continuar no errado.
- **Usa os nossos candidatos?** Não diretamente: precisa do mapa de pontuação e das *features*. A receita poderia ser adaptada com recortes e retreino.

### 4.5 DAM4SAM ([arXiv 2411.17576](https://arxiv.org/abs/2411.17576)): lido inteiro, com o suplementar

- **Entrada:** vídeo e máscara ou caixa no primeiro quadro; SAM 2.1 Hiera-L (224 milhões de parâmetros). Memória de aparência recente (3 posições) e memória de distratores (inicial mais 3 âncoras). Sem treino.
- **Dados:** DiDi, 180 sequências e 274.882 quadros de objetos genéricos, além de *benchmarks* gerais. **Sem futebol.**
- **Números (tabelas 1 e 2, DiDi):** qualidade 0,649 (SAM 2.1) → 0,694; robustez 0,887 → 0,944; SAMURAI 0,680; KeepTrack 0,502. Tamanhos T, S, B e L (tabela 7): 0,642, 0,668, 0,664 e 0,694, com 39, 46, 81 e 224 milhões de parâmetros.
- **Tamanho do objeto:** não trata objetos minúsculos. A memória de distratores depende da área da máscara e da caixa; com cerca de 10 px, suspeito que esses critérios fiquem instáveis (inferência minha).
- **Custo:** 11 quadros/s contra 13,3 do SAM 2.1, A100 (suplementar 7.3).
- **Usa os nossos candidatos?** Só para iniciar e reiniciar.

### 4.6 TrackNetV5 ([arXiv 2512.02789](https://arxiv.org/abs/2512.02789)): lido inteiro

- **Entrada:** 3 quadros em 512×288.
- **Dados:** TrackNetV2 (tênis, 1280×720) e Loveall (privado, 1920×1080), divididos 7:3 em treino e **validação**, sem teste separado.
- **Números:** F1 no TrackNetV2: V2 0,9677, V4 0,9581, V5 0,9859 (tabela 1). Na tabela 5, o V2 só com o cabeçote transformer chega a 0,9866, acima do V5 completo.
- **Tamanho do objeto:** não é dado em pixels; o rótulo usa raio 30 (40 no Loveall).
- **Custo:** 14,77 milhões de parâmetros; 38,12 passagens/s, 114 quadros/s numa T4 (tabela 3).
- **Limitações:** *preprint* de empresa; SDK proprietário (só estudo acadêmico, pelo README); pesos e dados privados.
- **Usa os nossos candidatos?** Não.

### 4.7 CAMELTrack ([arXiv 2505.01257](https://arxiv.org/abs/2505.01257)): lido inteiro, com o suplementar

- **Entrada:** detecções, *embeddings* de ReID (BPBReID com Swin SOLIDER, um modelo por base) e pose opcional (RTMPose); memória de 50 quadros. 42,6 milhões de parâmetros só no módulo de associação.
- **Treino:** roda o detector nas sequências e atribui os IDs do gabarito por IoU; **para retreinar é preciso gabarito de caixas com ID**. Cerca de 1 h numa GPU de consumo.
- **Números (tabela 3, teste do SportsMOT, mesmo detector YOLOX):** HOTA 80,4 e IDF1 84,8; Deep-EIoU 77,2 e 79,8; DiffMOT 76,2; ByteTrack 62,1. O ReID do teste foi treinado com *train*+*val*. No artigo, a pose não ajuda no SportsMOT (80,3 com ela). Na validação, regras com Kalman e média móvel dão 75,8 contra 81,9 (tabela 5).
- **Tamanho do objeto:** jogadores; altura em pixels não informada.
- **Custo:** 13 quadros/s no MOT17 (24,4 ms de YOLOX, 16,8 de pose, 16 de ReID e 18 do CAMEL).
- **Pesos publicados** ([Hugging Face](https://huggingface.co/trackinglaboratory/CAMELTrack), marcados Apache 2.0) [Repo]: para o SportsMOT só há a variante com caixas, aparência **e pose** (`camel_bbox_app_kps_sportsmot.ckpt`, HOTA 80,3 no README), além da global, também com pose. Foram treinados no SportsMOT, que é CC BY-NC 4.0: vale a mesma ressalva sobre os termos da base.
- **Configuração padrão** ([`cameltrack.yaml`](https://github.com/TrackingLaboratory/CAMELTrack/blob/main/cameltrack/configs/cameltrack.yaml)) [Repo]: usa `yolo_ultralytics-pose` (**AGPL-3.0**) e `kpr` (**Hippocratic 3.0**, não OSI), e não o RTMPose e o BPBReID do artigo. Sem trocar esses módulos, essas licenças vêm junto.
- **Limitações:** não avalia o SoccerNet neste artigo.
- **Usa os nossos candidatos?** Os de bola, não. Com caixas de jogadores salvas, sim, mas ainda precisa do vídeo para os recortes.

### 4.8 TDLP ([arXiv 2512.22105](https://arxiv.org/abs/2512.22105)): lido inteiro

- **Entrada:** por quadro, caixas e confiança das trilhas e das detecções; opcionalmente pose e ReID (os mesmos do CAMELTrack). Transformers de 4 camadas e 8 cabeças; histórico de 150 quadros no SportsMOT e no SoccerNet. As coordenadas são normalizadas por quadro, entre o mínimo e o máximo.
- **Treino:** pares trilha–detecção rotulados pelos IDs do gabarito (perda binária).
- **Números:** SportsMOT (tabela 2) 81,9 e, só com caixas, 74,8. SoccerNet (tabela 11) 56,3 completo e 52,2 só com caixas, contra 54,2 do CAMELTrack e 50,3 do ByteTrack. No MOT17 (tabela 10) perde para o CAMELTrack e para regras simples.
- **Ressalva:** o resumo diz que supera tudo, mas a versão só com caixas fica abaixo de métodos ajustados com *train*+*val* (Deep-EIoU 77,2, DeepMoveSORT 78,7).
- **Custo (tabela 13, SportsMOT, "GPU de consumo" não nomeada):** só a associação, 60,4 (caixas), 11,4 (completo) e 20,1 (CAMELTrack) quadros/s. De ponta a ponta, com detector e extratores: **7,9, 2,0 e 2,2**.
- **Limitações declaradas:** custo dos transformers e dos extratores.
- **Tamanho do objeto:** jogadores; não informado em pixels.
- **Usa os nossos candidatos?** Os de bola, não. A versão só com caixas roda sobre caixas de jogadores salvas; o artigo não testa câmera de futebol como a nossa fora dessas bases.

### 4.9 RF-DETR ([arXiv 2511.09554](https://arxiv.org/abs/2511.09554)): lido inteiro, com os apêndices

- **Entrada:** um quadro. *Backbone* DINOv2; busca de arquitetura varia a resolução, o bloco e o decodificador. Nos modelos do COCO (tabela 7): N 384, S 512, M 576, L 704. O artigo não diz se o quadro 16:9 é distorcido para um quadrado.
- **Dados:** pré-treino em Objects365; avaliação no COCO (validação) e no RF100-VL (teste).
- **Números (tabela 2, COCO):** AP e AP de objetos pequenos: N 48,0 e 25,2; S 52,9 e 32,0; M 54,7 e 36,1. **O D-FINE é melhor que ele em objetos pequenos no S e no M** (32,6 e 37,6), e o YOLOv8 M fica em 27,5. No RF100-VL (tabela 4), o D-FINE também fica à frente nos pequenos em N e S.
- **Tamanho do objeto:** "pequeno" no COCO é área abaixo de 32×32 px; nada mede 10 px. Sem recortes, num quadro reduzido para 576 de largura a nossa bola teria uns 3 px (conta minha).
- **Custo (tabela 2):** M com 33,7 milhões de parâmetros, 4,4 ms numa T4 com TensorRT em FP16 e pausa entre quadros. A busca de arquitetura do COCO custou cerca de 10 mil horas de GPU (apêndice A); para nós o caminho é ajustar um tamanho já pronto.
- **Limitações declaradas:** só a variação da medição de latência. Artigo da própria Roboflow.
- **Usa os nossos candidatos?** Não, é um detector.

## 5. Recomendação, na ordem combinada

| Ordem | O que fazer | Por quê | Critério para seguir | Esforço (avaliação minha) |
| --- | --- | --- | --- | --- |
| 1 | **Escolher a bola com os quadros anteriores, sem treino:** ignorar pontos fixos e comparar trajetórias (tipo Viterbi, com estado "sem bola"), sobre os candidatos salvos pela TA-155. Comparar com o exportado atual e com o teto. | usa o que já existe, roda na CPU, sem licença nova. Na simulação da [TA-155](ta155-detector-bola.md) rendeu de 4 a 12 pontos de cobertura, com ajuste nos próprios clipes | repetir em **clipes marcados não usados no ajuste**, com bola parada em falta e escanteio | 1 a 2 dias |
| 2 | **Outro detector, um por vez:** primeiro o RF-DETR nos mesmos recortes (TA-219); se falhar na bola pequena, D-FINE. WASB ou TOTNet, de vários quadros, só com recortes ou retreino (o do WASB sem código de treino publicado) | ataca o que o passo 1 não alcança (teto de 66% e 56% na TA-155) | mesmas métricas, mesmos quadros; repetir o seletor do passo 1 em cima | médio; confirmar antes os termos dos pesos |
| 3 | Só se sobrar erro em quadros sem candidato certo: ensaio curto com **DAM4SAM**, iniciado por uma detecção de alta confiança, para preencher buracos | sem treino, mas não validado em alvo de 10 px | medir trilhas presas no objeto errado, não só cobertura | 1 dia |
| 4 | Só se sobrar erro de **escolha** depois do passo 1: um transformer pequeno de candidatos, nosso | não existe pronto | sequências de outros jogos com a bola anotada (distratores não precisam de rótulo) | alto |
| Depois | Jogadores: primeiro **TDLP só com caixas** (barato, dispensa ReID), depois CAMELTrack ou TDLP completo, contra o BoT-SORT, com o mesmo detector | associação aprendida e modular; salvar as caixas é pré-requisito. **Confirmar antes os termos dos pesos:** os do TDLP não têm licença declarada. O McByte++ fica fora da fila por carregar o vídeo inteiro na memória | HOTA e IDF1 no gabarito da TA-151 | médio a alto |

Não recomendo agora: TrackNetV5 e Tiny-ball ViT (sem pesos ou sem licença), rastreadores de ponta a ponta e o Ball radar.

## 6. O que não foi verificado

- Nada foi executado; não sei se algum modelo cabe na T4 com os nossos recortes, nem como se comporta com bola de 10 px, corte de câmera ou zoom.
- As figuras dos artigos não foram vistas, e os demais artigos citados foram lidos em parte ([T]) ou só no resumo ([R]).
- Não abri os arquivos de pesos, e a existência de um link não garante que o download funcione. Pesos no Drive (TDLP, LoRAT, WASB) não foram testados.
- Não conferi os termos de ISSIA, do conjunto TrackNet, do SoccerNet além da exigência de termo, dos pesos de aparência (ReID) e de pose usados por CAMELTrack, TDLP e McByte++.
- Os números de HOTA vêm de protocolos que podem diferir (uso do conjunto de validação no treino, detector, pós-processamento). Não são uma classificação.
- A frase "não encontrei" vale só para as buscas desta data.
