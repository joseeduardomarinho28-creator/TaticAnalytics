# TA-220: aumentar a resolução antes da detecção

Pesquisa feita em 22/12/2026, só com leitura de texto. Nenhum peso foi baixado, nenhum modelo foi executado, nenhum vídeo foi processado e o pipeline não mudou. **Nada aqui foi medido nos nossos jogos.**

## Resumo

**Pergunta.** Criar pixels com super-resolução (SR), em especial com *transformers*, ajuda a achar a bola e os jogadores?

**Resposta curta.** Não há evidência suficiente para colocar SR no pipeline. A literatura é mista, quase toda de imagens aéreas ou de satélite, e o único estudo de futebol que encontrei testou SR sobretudo em imagens reduzidas de propósito, com uma rede convolucional leve (não um transformer), e tem um resultado que não se explica bem.

**Recomendação.**

1. **Não** ampliar o quadro inteiro. O detector de pessoas já **reduz** o quadro de 1920 para 1280 de largura; ampliar antes e reduzir depois tende a não acrescentar detalhe útil (não testado).
2. Se quisermos testar, testar **só na bola**, ampliando cada recorte de 640 px para 1280 px.
3. Começar pelo que não inventa pixels: pedir `imgsz=1280` sobre o mesmo recorte (ampliação bilinear, só mudança de configuração) e ampliação bicúbica.
4. Só depois testar SR: um transformer (SwinIR x2) e, para comparar, o Real-ESRGAN x2. A SR precisa ganhar **da melhor ampliação simples**, não apenas do pipeline atual.
5. Fazer no Kaggle, nunca no notebook.

**Custo.** Não há estimativa calibrada para os pesos que proponho testar numa T4. A única referência que tenho é uma extrapolação do SwinIR **clássico x4** numa **RTX 2080 Ti**: da ordem de 3 s por recorte e 27 s por quadro (8 recortes), cerca de um dia de GPU para a bola nos dois jogos. O peso de mundo real x2 na T4 pode ficar bem longe disso; o piloto precisa medir (seção 4).

**Expectativa honesta.** Na amostra da TA-56 o detector atual acertou a bola em 26 de 27 quadros em que ela estava visível. Se isso se repetir no gabarito, sobra pouco para melhorar, e SR não resolve bola escondida nem escolha errada entre candidatos.

## 1. Onde o redimensionamento acontece hoje

| Caminho | O que entra no detector | Escala em relação ao original |
| --- | --- | --- |
| Jogadores ([`pipeline.py`](../../src/pipeline.py), `imgsz=1280`) | quadro inteiro, reduzido pela Ultralytics | 1280/1920 = 0,67 (**encolhe**) |
| Bola ([`ball_detector.py`](../../src/ball_detector.py), configuração padrão) | 8 recortes de 640 px (64 px de sobreposição mínima), com `ball_imgsz=640` | 1,0 (pixels originais) |

A redução e a ampliação da Ultralytics usam interpolação bilinear por padrão ([código da versão 8.4.163](https://github.com/ultralytics/ultralytics/blob/v8.4.163/ultralytics/data/augment.py), a que está fixada no projeto).

Consequências:

- Um jogador de 44 px (mediana no `teste_partida`, Argentina–Argélia) chega ao detector com cerca de 29 px; um de 49 px (noruega), com cerca de 33 px. Essas alturas vêm da [TA-219](ta219-transformers.md), calculadas sobre caixas salvas.
- Para os jogadores, o primeiro teste sem inventar nada é simplesmente `--imgsz 1920`, que entrega os pixels originais. Ampliar com SR só faria sentido **depois** disso, com recortes.
- A bola já entra em resolução original. O achado da TA-219 (a bola cairia para cerca de 4 px num quadro reduzido a 704 px de largura) é uma **hipótese sobre outro modelo**; não descreve o caminho atual da bola e continua não testada.
- O `teste_partida` é uma gravação de tela de um vídeo da internet ([README](../../README.md)). Se a fonte tiver menos detalhe que o arquivo, nenhum redimensionamento recupera o que se perdeu. Não sei a resolução original de nenhum dos dois jogos.

**Onde a SR entraria, se entrar:**

```text
quadro original -> recorte 640 -> ampliar x2 -> detector com imgsz=1280
                -> caixas divididas por 2 -> soma a posição do recorte
                -> mesmos filtros e remoção de duplicatas de hoje
```

A ampliação fica **dentro** do caminho da bola. Calibração, máscaras, métricas em metros e vídeo de saída continuam nas coordenadas originais.

## 2. O que a literatura diz

"Texto" quer dizer que li o trecho citado; "resumo" quer dizer que li só o resumo (*abstract*).

### 2.1 A favor, com condições

| Trabalho | O que relata | Leitura |
| --- | --- | --- |
| [Seweryn e outros, 2024: SR em futebol (SoccerNet)](https://arxiv.org/abs/2402.00163) | Faster R-CNN com SR [RLFN](https://arxiv.org/abs/2205.07514) (rede convolucional com atenção). Em 320×240 ampliado x4, mAP@0,50:0,95 sobe de 24,3 para 27,3; em 1280×720, de 29,5 para até 30,6 (RLFN x4 treinado em UHDSR8K) | texto (ver ressalvas abaixo) |
| [Task-Driven SR, 2018](https://arxiv.org/abs/1803.11316) | SR treinada **junto com o detector** melhora a detecção em imagens de baixa resolução | resumo |
| [Dai e outros, 2015](https://arxiv.org/abs/1509.07009) | SR ajuda outras tarefas de visão quando a entrada é de baixa resolução (não testa detecção) | resumo |
| [Shermeyer e Van Etten, 2018: satélite](https://arxiv.org/abs/1812.04098) | O maior ganho foi ampliar imagens de 30 cm para 15 cm (13% a 36% em mAP); em resoluções piores, o ganho é pequeno. Os detectores foram treinados com as imagens ampliadas | resumo |
| [Rabbi e outros, 2020: EESRGAN](https://arxiv.org/abs/2003.09085) | SR com GAN treinada junto com o detector supera os detectores isolados em objetos pequenos de satélite | resumo |

**Ressalvas sobre o estudo de futebol**, o mais próximo do nosso caso:

- As entradas são quadros 1080p **reduzidos de propósito**. O ganho grande aparece na imagem mais degradada, que não é a nossa situação.
- Na mesma tabela, o mAP@0,50 **cai muito** com SR (de 56,3 para cerca de 42 em 1280×720) enquanto o mAP@0,50:0,95 sobe um pouco. O artigo cita a queda mas não a explica.
- Subir a resolução **real** de 320×240 para 1920×1080 levou o mAP de 24,3 para 29,5, mais do que a melhor SR a partir de 320×240 (27,3).
- O artigo não diz como o Faster R-CNN redimensiona a entrada. O padrão do [torchvision](https://github.com/pytorch/vision/blob/main/torchvision/models/detection/faster_rcnn.py) é limitar o quadro a 800×1333; **se** foi usado, as saídas grandes da SR foram reduzidas de novo. É inferência minha.
- Os ganhos são de bola e pessoas somadas; não há número só da bola.

### 2.2 Quando não ajuda ou inventa detalhe

- [Luncanu e Spînu, 2026](https://arxiv.org/abs/2611.32394) (resumo): melhor qualidade de reconstrução **nem sempre** dá melhor detecção (YOLOv8 no COCO, ampliação x4). Só uma variante da SR treinada para detecção melhorou o F1 de objetos pequenos sobre a bicúbica.
- [Blau e Michaeli, 2018](https://arxiv.org/abs/1711.06077) (resumo): provam que, em restauração, há um compromisso entre parecer natural e ser fiel ao original. GANs, como a do Real-ESRGAN, são uma forma de priorizar o "parecer natural". Os modelos de difusão (StableSR, ResShift, SUPIR) também geram textura nova (o artigo não os trata; é avaliação minha).
- [VHA, 2026](https://arxiv.org/abs/2610.25770) (resumo): a SR generativa pode acrescentar conteúdo sem base na imagem, e as métricas usuais não medem isso.
- [EESRGAN](https://arxiv.org/abs/2003.09085) (resumo): a ESRGAN perde informação de bordas, o que piora a detecção de objetos pequenos.

Para o TaticAnalytics, os riscos concretos são: chuteira, meia ou marca do gramado virando "bola"; número de camisa **inventado** com aparência nítida; e cores alteradas, que afetariam a separação de times. SR não deve ser usada para **ler** número ou identificar jogador sem verificação contra o original.

### 2.3 Vídeo e rastreamento

A SR de vídeo ([BasicVSR++](https://arxiv.org/abs/2104.13371), [VRT](https://arxiv.org/abs/2201.12288), [RVRT](https://arxiv.org/abs/2206.02146)) usa quadros vizinhos e, em princípio, pode recuperar detalhe real em vez de só estimar. Não encontrei estudo mostrando ganho dela em rastreamento de jogadores ou bola; a busca foi curta. Esses modelos são avaliados sobretudo nos conjuntos REDS e Vimeo-90K, com degradação artificial. Câmera em movimento e bola rápida são casos difíceis para alinhar quadros.

### 2.4 Alternativas sem inventar pixels

| Alternativa | Evidência | Situação no TaticAnalytics |
| --- | --- | --- |
| Entrada em alta resolução | Na tabela I do [estudo de futebol](https://arxiv.org/abs/2402.00163), mais resolução real melhora o mAP até 720p (texto) | fácil para jogadores (`--imgsz`), custa tempo |
| Recortes (*tiling*) / [SAHI](https://github.com/obss/sahi) (MIT, mantido) | [Artigo](https://arxiv.org/abs/2202.06934): ganhos de AP em imagens de drone, maiores com ajuste fino em recortes (resumo aqui; tabelas lidas na [TA-144](literature-ball-detection.md)) | **já usado** na bola (TA-56) |
| Recorte menor com o mesmo `imgsz` | é uma ampliação bilinear; dobra o tamanho aparente | recortes de 320 px exigem muito mais passagens |
| Bicúbica ou bilinear | referência obrigatória nos estudos acima | custo quase nulo |
| SR no nível das características (dentro da rede) | [Perceptual GAN](https://arxiv.org/abs/1706.05274), [SuperYOLO](https://arxiv.org/abs/2209.13351) ([código](https://github.com/icey-zhang/SuperYOLO), sem licença declarada) (resumos) | exige treinar um detector novo; fora do escopo |
| Melhorias para objetos minúsculos | [NWD](https://arxiv.org/abs/2110.13389) (métrica de treino), [QueryDet](https://arxiv.org/abs/2103.09136) (características em alta resolução) (resumos) | exige treino |
| Vários quadros para a bola | TrackNet, WASB, TOTNet (ver [TA-219](ta219-transformers.md) e [TA-144](literature-ball-detection.md)) | usa informação real do tempo; candidato melhor que SR para bola borrada ou escondida (opinião minha) |

## 3. Modelos e repositórios

"Mantido" é a data do último envio de código (*push*) segundo a API do GitHub em 22/12/2026. Isso não garante manutenção ativa. As licenças das tabelas abaixo (Apache 2.0, BSD-3-Clause etc.) são as **do código**. Elas não liberam automaticamente os pesos nem os dados de treino.

Para os três pesos do experimento (seção 6), a situação nas releases consultadas é esta:

| Braço | Arquivo do peso | Release consultada | Licença do código | Licença do peso |
| --- | --- | --- | --- | --- |
| D | `002_lightweightSR_DIV2K_s64w8_SwinIR-S_x2.pth` | [SwinIR v0.0](https://github.com/JingyunLiang/SwinIR/releases/tag/v0.0) | Apache 2.0 | **não localizada** |
| E | `003_realSR_BSRGAN_DFO_s64w8_SwinIR-M_x2_PSNR.pth` | [SwinIR v0.0](https://github.com/JingyunLiang/SwinIR/releases/tag/v0.0) | Apache 2.0 | **não localizada** |
| F | `RealESRGAN_x2plus.pth` | [Real-ESRGAN v0.2.1](https://github.com/xinntao/Real-ESRGAN/releases/tag/v0.2.1) | BSD-3-Clause | **não localizada** |

"Não localizada" quer dizer que a descrição e a lista de arquivos da release não trazem licença para o peso; não quer dizer que o uso esteja liberado ou proibido. Para os demais modelos, não conferi a licença de cada peso.

### 3.1 Transformers para uma imagem

| Modelo | Código e licença | Dados de treino dos pesos | Último envio |
| --- | --- | --- | --- |
| SwinIR ([artigo](https://arxiv.org/abs/2108.10257)) | [repo](https://github.com/JingyunLiang/SwinIR), Apache 2.0 | leve: DIV2K; clássico: DIV2K ou DF2K; mundo real M: DIV2K + Flickr2K + OST; L: inclui também WED, FFHQ, Manga109 e SCUT-CTW1500 | 05/2024 |
| Swin2SR | [repo](https://github.com/mv-lab/swin2sr), Apache 2.0 | não conferidos | 08/2024 |
| HAT ([artigo](https://arxiv.org/abs/2205.04437)) | [repo](https://github.com/XPixelGroup/HAT), Apache 2.0 | DF2K, com versões pré-treinadas no ImageNet; versão de mundo real com DF2K + OST ([configuração](https://github.com/XPixelGroup/HAT/blob/main/options/train/train_Real_HAT_GAN_SRx4_finetune_from_mse_model.yml)) | 06/2024 |
| DAT | [repo](https://github.com/zhengchen1999/DAT), Apache 2.0 | não conferidos | 11/2024 |
| DRCT ([artigo](https://arxiv.org/abs/2404.00722)) | [repo](https://github.com/ming053l/DRCT), MIT | DF2K (+ ImageNet); mundo real DF2K + OST | 12/2024 |
| ATD ([artigo](https://arxiv.org/abs/2401.08209)) | [repo](https://github.com/LabShuHangGU/Adaptive-Token-Dictionary), Apache 2.0 | não conferidos | 03/2026 |
| PFT ([artigo](https://arxiv.org/abs/2503.20337)) | [repo](https://github.com/LabShuHangGU/PFT-SR), Apache 2.0 | DF2K (versão leve: DIV2K) | 06/2026 |
| HiT-SR | [repo](https://github.com/XiangZ-0/HiT-SR), Apache 2.0 | não conferidos | 03/2025 |
| SRFormer | [repo](https://github.com/HVision-NKU/SRFormer), **CC BY-NC 4.0** (não comercial) | não conferidos | 07/2025 |
| SAFMN (leve, bloco tipo ViT, [artigo](https://arxiv.org/abs/2302.13800)) | [repo](https://github.com/sunny2109/SAFMN), licença própria **não identificada** | DF2K; versões reais com LSDIR | 12/2025 |

### 3.2 Para comparação: não transformers e vídeo

| Modelo | Código e licença | Dados de treino | Último envio |
| --- | --- | --- | --- |
| Real-ESRGAN (GAN convolucional, [artigo](https://arxiv.org/abs/2107.10833)) | [repo](https://github.com/xinntao/Real-ESRGAN), BSD-3-Clause; tem peso x2 | DF2K + OST, degradação sintética | 08/2024 |
| BSRGAN (GAN convolucional) | [repo](https://github.com/cszn/BSRGAN), Apache 2.0 | não conferidos | 04/2024 |
| RLFN (leve) | [repo](https://github.com/bytedance/RLFN), Apache 2.0, **arquivado** | não conferidos (desafio NTIRE 2022) | 07/2022 |
| MambaIR (sucessor por *state-space*, não é transformer, [artigo](https://arxiv.org/abs/2402.15648)) | [repo](https://github.com/csguoh/MambaIR), Apache 2.0 | DIV2K + Flickr2K | 06/2026 |
| StableSR, ResShift (difusão) | [StableSR](https://github.com/IceClear/StableSR), [ResShift](https://github.com/zsyOAOA/ResShift): **S-Lab, não comercial** | não conferidos | 07/2024 e 07/2026 |
| SUPIR (difusão) | [repo](https://github.com/Fanghua-Yu/SUPIR): [licença própria](https://github.com/Fanghua-Yu/SUPIR/blob/master/LICENSE), com restrição comercial | 20 milhões de imagens (resumo do [artigo](https://arxiv.org/abs/2401.13627)) | 05/2025 |
| BasicVSR++ (vídeo, convolucional) | [repo](https://github.com/ckkelvinchan/BasicVSR_PlusPlus), Apache 2.0 | REDS, Vimeo-90K | 12/2023 |
| VRT e RVRT (vídeo, transformers) | [VRT](https://github.com/JingyunLiang/VRT), [RVRT](https://github.com/JingyunLiang/RVRT): **CC BY-NC 4.0** | REDS, Vimeo-90K | 09/2026 e 10/2022 |

**Termos dos dados.** O [DIV2K](https://data.vision.ee.ethz.ch/cvl/DIV2K/) é liberado **somente para pesquisa acadêmica**, e as imagens pertencem aos donos originais. O [FFHQ](https://github.com/NVlabs/ffhq-dataset) informa que as imagens permitem uso **não comercial**. Não conferi os termos de Flickr2K, OST, ImageNet, LSDIR, REDS e Vimeo-90K. O que isso implica para os pesos não está claro, e isto não é parecer jurídico. Para um trabalho acadêmico o risco é baixo; para um produto, precisa ser resolvido.

## 4. Custo de GPU

**Publicado pelos autores** (cada um em sua máquina e tamanho; não são comparáveis entre si):

| Modelo | Número | Fonte |
| --- | --- | --- |
| SwinIR x4 | 0,539 s para entrada 256×256 numa RTX 2080 Ti | [README](https://github.com/JingyunLiang/SwinIR) |
| HAT x4 | 725 ms para saída 512×512 (entrada 128×128) numa RTX 4090 | [artigo do PFT](https://arxiv.org/abs/2503.20337), material suplementar |
| ATD, IPG, PFT x4 | 867, 1060 e 852 ms nas mesmas condições | idem |
| RLFN (versão do desafio) | 27,11 ms; o README não diz a GPU nem o tamanho | [README](https://github.com/bytedance/RLFN) |

**Extrapolações minhas, não medidas.** Partem dos números x4 acima, obtidos em outras placas (SwinIR clássico na RTX 2080 Ti; HAT na RTX 4090), e supõem tempo proporcional ao número de pixels de entrada. **Não são estimativas calibradas** para pesos x2 nem para a T4: em especial, não há número calibrado para o SwinIR-M de mundo real x2 (braço E) na T4. Podem errar por várias vezes e servem só para planejar o piloto.

| Modelo | Por recorte 640×640 | Por quadro (8 recortes) | Os 3.015 quadros dos dois jogos |
| --- | --- | --- | --- |
| SwinIR clássico x4, escalado da RTX 2080 Ti | ~3 s | ~27 s | ~23 h |
| HAT x4, escalado da RTX 4090 | ~18 s | ~145 s | ~120 h |
| SwinIR leve, Real-ESRGAN | **não estimo sem medir** | medir no piloto | medir no piloto |

Para comparar: o pipeline completo leva cerca de 1,3 s por quadro na T4 ([custos](custo-de-processamento.md)). O HAT está descartado para o vídeo inteiro. No notebook (sem GPU NVIDIA), nenhum desses testes deve ser rodado.

## 5. Recomendação

| Ordem | O que fazer | Motivo |
| --- | --- | --- |
| 1 | Gabarito da bola (já previsto na TA-219) | sem ele não há comparação |
| 2 | Medir **quantas bolas visíveis o pipeline perde** | define se há o que ganhar |
| 3 | Testar ampliação simples no recorte da bola (bilinear e bicúbica) | barato, não inventa detalhe novo |
| 4 | SR x2 no recorte: SwinIR e Real-ESRGAN | só se o passo 3 ou os erros mostrarem que o problema é tamanho |
| 5 | Jogadores: `imgsz=1920` ou recortes, sem SR | hoje o quadro é reduzido |
| Não fazer | SR no quadro inteiro, HAT ou difusão no vídeo todo, SR para ler número de camisa | custo alto, ganho incerto ou detalhe inventado |

Se o passo 2 mostrar que as perdas são por oclusão, bola fora do quadro ou escolha errada de candidato, **parar antes do passo 4**. O esforço rende mais em métodos de vários quadros (TA-144).

Uma SR treinada com quadros de futebol, ou junto com o detector, é o caso com mais apoio na literatura, mas é um projeto de treino próprio e não se justifica antes desses testes.

## 6. Experimento pequeno

**Onde:** Kaggle (GPU T4), executado pelo José Eduardo ou com autorização dele, num ambiente temporário fora do repositório. Nenhum quadro ou peso vai para o Git.

**Quadros:** os mesmos do piloto de bola da TA-219: em cada jogo, Noruega–França (1920×1200) e Argentina–Argélia (`teste_partida`, 1920×1080), 5 janelas de 60 quadros seguidos, sorteadas, com centro e visibilidade da bola. São 600 quadros e 4.800 recortes por braço.

**Braços** (mesmo detector `v2`, mesmos recortes de 640 px e mesmos filtros):

| Braço | Ampliação do recorte | `ball_imgsz` | Fase |
| --- | --- | --- | --- |
| A (base) | nenhuma | 640 | 1 |
| B | bilinear (a da Ultralytics) | 1280 | 1 |
| C | bicúbica x2 | 1280 | 1 |
| D | SwinIR x2, peso leve (treinado para redução bicúbica) | 1280 | 2 |
| E | SwinIR-M x2 de mundo real, versão PSNR (sem GAN) | 1280 | 2 |
| F | Real-ESRGAN x2plus (GAN, não transformer) | 1280 | 2 |

Nota sobre o braço B: é a mesma coisa que configurar `ball_imgsz=1280`. O detector foi provavelmente ajustado em recortes de 640 px (o [`roboflow/sports`](https://github.com/roboflow/sports/blob/main/examples/soccer/main.py) o usa assim); uma bola duas vezes maior pode **piorar** o resultado. Isso faz parte do teste.

**Antes do tempo de GPU:** cronometrar 10 recortes em cada braço da fase 2, registrar o pico de memória e projetar o tempo para os 4.800 recortes.

**Se precisar reduzir a amostra** (algum braço com projeção acima de 6 h):

- A redução vale para **todos** os braços, de A a F: a comparação usa sempre exatamente as mesmas janelas. Resultados de A, B e C nas 5 janelas podem ser publicados à parte, mas não entram na comparação com a SR.
- Metade de 5 é arredondada **para cima**: 3 janelas em cada jogo (6 no total, 360 quadros, 2.880 recortes por braço).
- As 3 janelas de cada jogo são sorteadas antes de ver qualquer resultado, com a semente registrada.
- Com menos de 5 janelas por jogo a amostra é **insuficiente** e o desfecho é **exploratório**: nenhum braço é aprovado nem reprovado; o resultado só serve para decidir se vale rodar as 5 janelas.
- Se um braço não couber no tempo nem com 3 janelas, registrar que ele não foi avaliado.

**Métricas**, por jogo, separadamente:

| Métrica | Como |
| --- | --- |
| Precisão, recall e F1 da bola | centro a até 15 px no quadro original (critério da TA-56) |
| Recall de candidatos | a bola certa está em **algum** candidato, não só no escolhido |
| Falsas bolas por quadro | inclusive nos quadros sem bola visível |
| Recall por tamanho e visibilidade | bola pequena, borrada, parcialmente coberta |
| Erro de posição | mediana e p90 em pixels nos acertos |
| Detecções novas em relação a A | contar as certas e as erradas; conferir no quadro **original** se há algo ali (detalhe inventado) |
| Custo | segundos por quadro e pico de memória da GPU |

As notas de confiança mudam quando a imagem muda. Salvar todos os candidatos brutos com limiar baixo (0,05). Cada ponto da curva precisão × recall é obtido aplicando o limiar aos candidatos brutos **antes** da remoção de duplicatas e da seleção da bola, como o pipeline faz, e depois repetindo essas duas etapas. O limiar principal fica em 0,4 (o atual) para todos; não escolher limiar olhando os quadros de teste.

**Regra de decisão (fixar antes de ver os resultados):**

- A incerteza segue a TA-219: em cada jogo, separadamente, cada janela de 60 quadros é um bloco. Sortear os blocos com reposição (tantos quantos foram avaliados), usar **o mesmo sorteio em todos os braços**, somar VP, FP e FN e calcular o F1 e as diferenças. Repetir 1.000 vezes, com a semente registrada.
- Só com as 5 janelas por jogo: um braço de SR passa somente se, **nos dois jogos**, o F1 ficar pelo menos 2 pontos acima do melhor entre A, B e C, com o intervalo da diferença acima de zero, sem perder recall nem aumentar falsas bolas por quadro, e com tempo total até 2 vezes o atual. Pela extrapolação da seção 4, parece difícil a SR cumprir o limite de tempo sobre todos os recortes, mas isso precisa ser medido.
- Passar no piloto **não** muda o pipeline: exige amostra nova de confirmação, como na TA-219. Se só o custo impedir, a opção a estudar é aplicar SR apenas em regiões candidatas, o que é outro experimento.
- B e C são aprovados contra A pelo mesmo critério, também só com as 5 janelas por jogo: **nos dois jogos**, F1 pelo menos 2 pontos acima de A, com o intervalo da diferença (B − A ou C − A) acima de zero, sem perder recall nem aumentar falsas bolas por quadro em relação a A, e com tempo total até 2 vezes o de A.
- Se B ou C forem aprovados e nenhum braço de SR for, a ampliação simples é a candidata a adoção (também depois da confirmação). Se os dois forem aprovados, fica o de maior ganho de F1 no jogo em que ganhar menos; em caso de empate, B, que só muda configuração.

## 7. O que não foi verificado

- Nenhum modelo foi baixado ou executado. Os tempos extrapolados na seção 4 não têm medição nem calibração para a T4.
- Não sei quanto da perda de bola nos nossos jogos se deve ao tamanho. O tamanho da bola em pixels não foi medido estatisticamente.
- Li só o resumo dos artigos marcados com "resumo" na seção 2 e dos artigos citados nas seções 2.3, 2.4 e 3 apenas como referência do modelo. Do estudo de futebol li o texto; do artigo do PFT, só o trecho de tempo de inferência.
- Os dados de treino marcados como "não conferidos" e os termos de vários conjuntos ficaram sem checagem. Licenças vêm dos arquivos e da API do GitHub, não de parecer jurídico.
- Não testei se os repositórios instalam com as nossas versões.
- A busca não foi uma revisão sistemática. Não encontrar um trabalho (SR com transformer na bola de futebol, por exemplo) não prova que não existe.
