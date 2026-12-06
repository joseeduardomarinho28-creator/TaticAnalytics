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

Pasta padrão: `~/.taticanalytics/models` (Windows: `%USERPROFILE%\.taticanalytics\models`);
altere com `--models-dir` ou `TATIC_MODELS_DIR`.

```bash
python scripts/fetch_models.py               # baixa se faltar e confere o hash
python scripts/fetch_models.py --verify-only # só confere, sem rede
```

O download usa arquivo temporário e renomeação atômica: hash divergente falha com
mensagem clara e nada é instalado. Arquivo já presente com o hash correto não é
baixado de novo.

O detector C (futebol, Roboflow) é para validações mais lentas; seus pesos são
obtidos manualmente (links no [README](../README.md#comparação-supervisionada-ta-54)).

## Licenças dos pesos

Verificadas em 06/12/2026 nas fontes oficiais.

| Peso | Licença | Fonte / ressalva |
|---|---|---|
| `yolo26n.pt` (Ultralytics) | AGPL-3.0 (há licença corporativa à parte) | Repositórios `ultralytics/ultralytics` e `ultralytics/assets` trazem `LICENSE` AGPL-3.0. O release não declara licença própria para o arquivo de pesos; vale a do projeto. Uso comercial fechado exige a licença corporativa. |
| `football-player-detection.pt`, `football-ball-detection.pt` (Roboflow Sports) | **Não confirmada** | O código de `roboflow/sports` é MIT, mas os pesos estão em Google Drive (`setup.sh`) sem licença declarada; derivam de modelos Ultralytics (possível AGPL-3.0) e de datasets do Roboflow Universe. Tratar como uso interno de pesquisa até confirmar. |
| `yolo-football-ball-detection.pt` (martinjolif, Hugging Face) | AGPL-3.0 | Model card; base YOLO11 (Ultralytics). Resultados publicados não medem nosso vídeo. |

Consequência prática: a AGPL-3.0 aplica-se se o serviço for oferecido a terceiros
em rede; decidir licenciamento antes de qualquer distribuição. Isto não é parecer jurídico.

## Medição do detector A em CPU (06/12/2026)

`python scripts/benchmark_detector.py --video teste_partida.mp4 --model yolo26n.pt --samples 50`

* Máquina: AMD Ryzen 7 7735HS (8 núcleos/16 threads; PyTorch usou 8 threads), 13,7 GB de RAM, Windows 11, sem GPU.
* Versões: Python 3.12.10, torch 2.14.0+cpu, torchvision 0.29.0+cpu, ultralytics 8.4.163, opencv-python 4.14.0.94, numpy 2.4.6 (pins do `requirements.txt`).
* Parâmetros: 50 quadros espaçados (índices 0 a 1247), `imgsz=1280`, `conf=0.25`, `classes=[0, 32]`, `device=cpu`, lote 1, 1 quadro de aquecimento descartado.
* Tempo total por chamada do modelo (pré-processamento + inferência + NMS): **mediana 267 ms, p95 774 ms**, média 346 ms, mín. 159 ms, máx. 1275 ms.
* Só inferência: mediana 244 ms, p95 752 ms.
* Mediana de 20 detecções (pessoa ou bola) por quadro.

Limitações: uma única execução, com outros processos ativos na máquina durante a
medição (a cauda p95 reflete essa variação); não inclui decodificação de vídeo.
Ordem de grandeza: ~4 quadros/s, ou seja, ~5 min para o clipe inteiro quadro a quadro.
Repetir com a máquina ociosa antes de usar os números como orçamento de desempenho.
