# Insumos de desenvolvimento (TA-118)

Fonte legível por máquina: [`inputs.json`](inputs.json). Vídeo e pesos **nunca**
entram no Git; ficam fora do repositório e são conferidos por SHA-256.

## Clipe canônico: `teste_partida.mp4`

| Campo | Valor |
|---|---|
| SHA-256 | `60d716347f9c3c6334b74b3400df51de056f19bdf4bdc46f7fc0b339e147b3ab` |
| Tamanho | 96.665.684 bytes |
| Resolução / fps | 1920×1080, 30 fps (H.264) |
| Duração / quadros | 41,6 s, 1.248 quadros |
| Câmera | móvel (a região do campo muda ao longo do clipe) |
| Observações | marca d'água do gravador de tela; não é transmissão limpa |

Valores canônicos: [`inputs.json`](inputs.json); este texto os repete e um teste
confere que continuam iguais.

Onde colocar: em qualquer pasta fora do repositório (por exemplo
`~/Downloads/teste_partida.mp4`). Informe o caminho por `--path` ou pela variável
`TATIC_CLIP_PATH`. Verificação (SHA-256 em blocos de 1 MiB):

```bash
python scripts/verify_clip.py --path /caminho/teste_partida.mp4
```

## Pesos de desenvolvimento: detector A (YOLO26n COCO)

| Campo | Valor |
|---|---|
| Arquivo | `yolo26n.pt` |
| URL oficial | `https://github.com/ultralytics/assets/releases/download/v8.4.0/yolo26n.pt` |
| SHA-256 | `9b09cc8bf347f0fc8a5f7657480587f25db09b34bf33b0652110fb03a8ad4fef` |
| Tamanho | 5.544.453 bytes |

Pasta padrão: `~/.taticanalytics/models` (Windows: `%USERPROFILE%\.taticanalytics\models`);
altere com `--models-dir` ou `TATIC_MODELS_DIR`.

```bash
python scripts/fetch_models.py               # baixa se faltar e confere o hash
python scripts/fetch_models.py --verify-only # só confere, sem rede
```

O download exige HTTPS (inclusive nos redirecionamentos), aborta acima de 110% do
tamanho esperado ou após 10 min no total, usa arquivo temporário (removido em
qualquer falha) e renomeação atômica: tamanho ou hash divergente falha com
mensagem clara e nada é instalado. Um arquivo inválido já existente só é
substituído por um download verificado. Arquivo já presente com o hash correto não é
baixado de novo.

O detector C (futebol, Roboflow) é para validações mais lentas; seus pesos são
obtidos manualmente (links no [README](../README.md#comparação-supervisionada-ta-54)).

## Licenças dos pesos

Verificadas em 06/12/2026 e atualizadas em 09/12/2026 nas fontes oficiais e nos metadados
dos checkpoints (inspecionados sem desserializar).

| Peso | Licença | Fonte / integridade / ressalva |
|---|---|---|
| `yolo26n.pt` (Ultralytics) | AGPL-3.0 (há licença Enterprise à parte) | O próprio checkpoint registra `license: AGPL-3.0` (inspecionado sem desserializar), e os repositórios `ultralytics/ultralytics` e `ultralytics/assets` trazem `LICENSE` AGPL-3.0. A Ultralytics oferece licença Enterprise para uso proprietário (https://www.ultralytics.com/license). |
| `football-ball-detection-v2.pt` (Roboflow Sports, detector dedicado de bola da TA-56) | **AGPL-3.0** | **Fonte:** Google Drive ID `1isw4wx-MK9h9LMr36VvIWlJD6ppUvw7V`, referenciado em `roboflow/sports` (`examples/soccer/setup.sh`, onde o nome de destino é `football-ball-detection.pt` e o nome real do arquivo é `football-ball-detection-v2.pt`). **Tamanho:** 136.786.099 bytes. **SHA-256:** `678fbad05134f19c5094cb8d273812ec9c6691228180d46832551ecf99ed2912`. **Metadados (inspecionados com `pickletools`, sem desserializar):** `license: AGPL-3.0 (https://ultralytics.com/license)`, data `2024-07-25`, Ultralytics `8.2.64`, base `yolov8x.pt`, `football-ball-detection-2/data.yaml` (a página pública do dataset v2 no Roboflow Universe exibe CC BY 4.0). A licença MIT de `roboflow/sports` cobre apenas o código do repositório, não os pesos; confirmar linhagem exata com o publicador antes de qualquer uso fora do escopo acadêmico. |
| `football-player-detection.pt` (Roboflow Sports) | **Não confirmada** | O código de `roboflow/sports` é MIT, mas os pesos estão em Google Drive (`setup.sh`) sem licença confirmada para o binário; derivam de modelos Ultralytics (provável AGPL-3.0) e de datasets do Roboflow Universe. Não tratar como liberados para distribuição até confirmar com o autor. |
| `yolo-football-ball-detection.pt` (martinjolif, Hugging Face) | AGPL-3.0 | Model card; base YOLO11 (Ultralytics). Resultados publicados não medem nosso vídeo. |

Consequência prática (vale para `football-ball-detection-v2.pt`, `yolo26n.pt` e a biblioteca
`ultralytics`):

- **Uso acadêmico e interno (local):** adequado no escopo atual da disciplina/pesquisa, sem
  redistribuição externa; os pesos permanecem fora do Git.
- **Distribuição do pipeline ou operação como serviço em rede:** exige cumprir a AGPL-3.0
  (inclusive a cláusula 13, que obriga a disponibilizar o código-fonte correspondente a quem
  interage remotamente com o serviço, além de preservar avisos e termos da licença:
  https://opensource.org/license/agpl-3.0) ou obter licença comercial alternativa junto à
  Ultralytics (https://www.ultralytics.com/license) e confirmação do publicador dos pesos.
  Como o repositório adota licença MIT para o código próprio, decidir o licenciamento (e a
  compatibilidade com a AGPL-3.0) antes de qualquer distribuição ou publicação como serviço.

Isto não é parecer jurídico.

## Medição do detector A em CPU (06/12/2026, repetida)

```bash
python scripts/benchmark_detector.py --video "$CLIP" --model "$MODELS/yolo26n.pt" \
  --samples 50 --output docs/research/benchmark-yolo26n-cpu.json
```

O benchmark confere o SHA-256 do clipe e do peso antes de carregar o modelo e grava
os hashes no JSON. O resultado completo, com as 50 amostras por quadro, está em
[`benchmark-yolo26n-cpu.json`](research/benchmark-yolo26n-cpu.json) (9 KB: pequeno, sem vídeo
nem peso, permite recalcular mediana, média e p95).

* Máquina: AMD Ryzen 7 7735HS (8 núcleos/16 threads; PyTorch usou 8 threads), 13,7 GB de RAM, Windows 11. Inferência em CPU (`device=cpu`); a Radeon integrada não foi usada.
* Versões: Python 3.12.10, torch 2.14.0+cpu, torchvision 0.29.0+cpu, ultralytics 8.4.163, opencv 4.14.0, numpy 2.4.6.
* Parâmetros: 50 quadros espaçados (índices 0 a 1247), `imgsz=1280`, `conf=0.25`, `classes=[0, 32]`, lote 1. Um aquecimento não cronometrado reaproveita o primeiro quadro, que depois é a primeira amostra.
* Tempo por chamada do modelo (pré-processamento + inferência + pós-processamento; o checkpoint é end-to-end, sem supressão por IoU separada): **mediana 241 ms, média 266 ms, p95 482 ms**, mín. 146 ms, máx. 596 ms.
* Só inferência: mediana 220 ms, média 243 ms, p95 458 ms.
* Mediana de 20 detecções (pessoa ou bola) por quadro.

| Extrapolação para 1.248 quadros (sem decodificação) | Por quadro | Total | Quadros/s |
|---|---|---|---|
| Pela mediana | 241 ms | 5 min 00 s | 4,2 |
| **Pela média (o tempo total depende dela)** | 266 ms | **5 min 32 s** | 3,8 |
| Pelo p95 (pior caso plausível) | 482 ms | 10 min 02 s | 2,1 |

Use a média, não a mediana, para estimar o tempo total: a mediana subestima quando
há cauda longa. Planeje entre ~5,5 min (média) e ~10 min (p95).

Condições e limitações: uma única execução, **sem a máquina ociosa** (carga de CPU
de ~65–68% medida antes e depois, com OneDrive, Radeon Software, Epic Games, Edge
e Orca ativos; processos do usuário não foram encerrados), então os números podem
estar acima do ideal e variam entre execuções. Não inclui decodificação de vídeo.
A medição anterior (mediana 267 ms, média 346 ms, p95 774 ms, ~7 min 12 s pela
média) também foi feita com outros processos ativos e foi substituída. Repetir com
a máquina realmente ociosa antes de usar como orçamento de desempenho.
