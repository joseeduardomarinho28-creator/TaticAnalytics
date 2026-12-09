# Execução completa no Kaggle (GPU T4) — TA-63

Guia curto para rodar o pipeline ponta a ponta nos **1.248 quadros** de `teste_partida.mp4`
usando GPU T4 gratuita no Kaggle, produzindo `tracking.json` no contrato v1 pronto para o
Java Core.

> **Segurança e dados:** nunca envie chaves de API, vídeos ou pesos (`.pt`) para o Git.
> Mantenha o dataset do Kaggle como **Private**. Os pesos `football-ball-detection-v2.pt`,
> `yolo26n.pt` e a biblioteca `ultralytics` usam licença **AGPL-3.0** (uso acadêmico/interno;
> detalhes em [`inputs.md`](inputs.md)).

---

## 1. Criar o dataset privado no Kaggle

Reúna os insumos locais (fora do Git) em uma pasta temporária ou arquivo `.zip` com a
estrutura abaixo:

```text
taticanalytics-ta63/
├── teste_partida.mp4
├── calibration/
│   └── teste_partida/           # pasta TA-121 (manifest.json, frames/, calibrations/)
└── models/
    ├── football-player-detection-v9.pt
    └── football-ball-detection-v2.pt
```

*(Opcional: se você já gerou `camera_calibration.json` pela TA-109, inclua-o na pasta para
pular a etapa ORB/RANSAC de ~1 min e passe o caminho do arquivo em `--calibration`.)*

No navegador, em [kaggle.com/datasets](https://www.kaggle.com/datasets):

1. Clique em **New Dataset**.
2. Arraste a pasta ou o `.zip` preparado acima e dê um nome (ex.: `taticanalytics-ta63`).
3. Em **Settings / Visibility**, deixe marcado **Private**.
4. Clique em **Create** e aguarde o processamento terminar.

---

## 2. Criar o notebook com GPU T4 e persistência

1. Acesse **Code → New Notebook**.
2. No painel direito (**Input**), clique em **Add Input → Datasets → Your Datasets** e
   adicione `taticanalytics-ta63` (será montado em `/kaggle/input/taticanalytics-ta63`).
3. Ainda no painel direito (**Notebook Options**):
   - **Accelerator:** `GPU T4 x2` (ou `GPU T4`).
   - **Internet:** `On` (necessário para clonar o repositório e instalar pacotes).
   - **Persistence:** `Files only` (mantém `/kaggle/working/ta63-work` para retomada por
     lote caso a sessão seja interrompida).

---

## 3. Células do notebook

### Célula 1 — Conferir GPU e clonar o repositório

```python
!nvidia-smi

import os
from pathlib import Path

REPO_URL = "https://github.com/joseeduardomarinho28-creator/TaticAnalytics.git"
BRANCH = "main"  # ajuste se testar uma branch específica
REPO_DIR = Path("/kaggle/working/TaticAnalytics")

if not REPO_DIR.exists():
    !git clone --depth 1 --branch {BRANCH} {REPO_URL} {REPO_DIR}
else:
    !git -C {REPO_DIR} pull --ff-only

os.chdir(REPO_DIR / "cv_pipeline")
!pwd
```

### Célula 2 — Instalar dependências fixadas (`requirements.txt`, `ultralytics==8.4.163`)

A célula abaixo lê os pins exatos de `cv_pipeline/requirements.txt` (incluindo
`ultralytics==8.4.163` e `lap==0.5.14`), preservando o PyTorch com CUDA pré-instalado no
ambiente GPU do Kaggle (evita reinstalar `torch` CPU por engano) e conferindo GPU + versões
no final:

```python
from pathlib import Path

req_lines = Path("requirements.txt").read_text(encoding="utf-8").splitlines()
pins = {}
for line in req_lines:
    s = line.strip()
    if s and not s.startswith("#") and "==" in s:
        pkg, ver = s.split("==", 1)
        pins[pkg.lower()] = ver

assert pins["ultralytics"] == "8.4.163", f"Pin inesperado: {pins['ultralytics']}"

# Mantém torch/torchvision CUDA do Kaggle; fixa os pacotes diretos do pipeline
# com os números de versão exatos de requirements.txt.
to_install = [
    f"lap=={pins['lap']}",
    f"ultralytics=={pins['ultralytics']}",
    f"ultralytics-thop=={pins['ultralytics-thop']}",
    f"PyYAML=={pins['pyyaml']}",
    f"psutil=={pins['psutil']}",
]
pkgs = " ".join(to_install)
!pip install -q --no-cache-dir --no-deps {pkgs}
!pip install -q --no-cache-dir "opencv-python-headless=={pins['opencv-python']}"

import cv2, lap, numpy, torch, ultralytics

print("torch:", torch.__version__, "| CUDA disponível:", torch.cuda.is_available())
if torch.cuda.is_available():
    print("GPU:", torch.cuda.get_device_name(0))
print("ultralytics:", ultralytics.__version__)
print("lap:", lap.__version__)
print("opencv:", cv2.__version__, "| numpy:", numpy.__version__)
assert torch.cuda.is_available(), "Ative o acelerador GPU T4 em Notebook Options!"
assert ultralytics.__version__ == "8.4.163"
```

> Se o ambiente do Kaggle tiver incompatibilidade binária com `opencv-python-headless==4.14.0.94`
> (por diferença na versão de Python/NumPy da imagem Kaggle), use a versão de OpenCV já
> instalada no Kaggle e registre o desvio no resumo da execução.

### Célula 3 — Executar o pipeline ponta a ponta (retomável por lote)

Ajuste `DATASET_DIR` se o slug do seu dataset for diferente. O comando escolhe a GPU
automaticamente (`--device auto`), grava checkpoints a cada 100 quadros em
`/kaggle/working/ta63-work` e pode ser reexecutado com segurança se a sessão cair:

```bash
%%bash
set -euo pipefail

DATASET_DIR="/kaggle/input/taticanalytics-ta63"
WORK_DIR="/kaggle/working/ta63-work"
OUT_JSON="/kaggle/working/tracking.json"
SUMMARY_JSON="/kaggle/working/summary.json"

python scripts/run_pipeline.py \
  --video "$DATASET_DIR/teste_partida.mp4" \
  --calibration "$DATASET_DIR/calibration/teste_partida" \
  --model "$DATASET_DIR/models/football-player-detection-v9.pt" \
  --ball-model "$DATASET_DIR/models/football-ball-detection-v2.pt" \
  --config configs/pipeline.default.json \
  --device auto \
  --roi 100,58,1820,1022 \
  --ignore-rect 1510,955,1800,1035 \
  --ignore-rect 1795,860,1824,940 \
  --work-dir "$WORK_DIR" \
  --batch-size 100 \
  --resume \
  --output "$OUT_JSON" \
  --summary-json "$SUMMARY_JSON" \
  --progress-every 50
```

**Retomada após queda/timeout:** como `--resume` e `--work-dir` estão ativos, a calibração
(`camera_calibration.json`) e cada lote concluído (`batches/batch_XXXXXX_YYYYYY.json`) ficam
salvos em `/kaggle/working/ta63-work`. Ao rodar a Célula 3 novamente, os lotes concluídos são
carregados do disco sem repetir inferência na GPU e o processamento continua do próximo lote
(os IDs de pessoa dos lotes retomados recebem deslocamento automático para evitar colisão).
O arquivo `/kaggle/working/ta63-work/progress.json` registra estágio, percentual e ETA.

### Célula 4 — Validação independente do contrato v1 e resumo

```bash
%%bash
set -euo pipefail

python src/validate_output.py /kaggle/working/tracking.json
cat /kaggle/working/summary.json
```

Confirme na saída:

- `Tracking JSON validation: VALID` e `Errors: 0`.
- `total_frames: 1248`.
- `unique_player_ids > 0`, `unique_ball_ids: 1` (se a bola foi detectada em algum quadro),
  `unique_referee_ids >= 0`.

---

## 4. Baixar os arquivos e testar no Java Core (local)

1. Na aba **Output** do notebook no Kaggle, baixe `/kaggle/working/tracking.json` e
   `/kaggle/working/summary.json` para uma pasta **fora do Git** (ex.:
   `~/.taticanalytics/outputs/ta63/`).
2. Suba a API Java Core localmente (JDK 17, a partir de `java_core/`):

```powershell
mvn spring-boot:run "-Dspring-boot.run.arguments=--server.address=127.0.0.1 --server.port=18081"
```

3. Envie o `tracking.json` e consulte os 4 endpoints analíticos (PowerShell):

```powershell
$json = "$env:USERPROFILE\.taticanalytics\outputs\ta63\tracking.json"
$upload = curl.exe --fail-with-body -sS -F "file=@$json" http://127.0.0.1:18081/api/v1/analytics/matches | ConvertFrom-Json
$matchId = $upload.matchId

curl.exe -sS "http://127.0.0.1:18081/api/v1/analytics/players?matchId=$matchId"
curl.exe -sS "http://127.0.0.1:18081/api/v1/analytics/player/1/stats?matchId=$matchId"
curl.exe -sS "http://127.0.0.1:18081/api/v1/analytics/possession/players?matchId=$matchId"
curl.exe -sS "http://127.0.0.1:18081/api/v1/analytics/possession/teams?matchId=$matchId"
curl.exe -sS "http://127.0.0.1:18081/api/v1/analytics/player/1/heatmap?matchId=$matchId"
```

4. Avalie a plausibilidade física com a equipe: distância de jogadores em ~41,6 s na casa de
   dezenas a poucas centenas de metros, soma de posse dos times ≤ 41,6 s e heatmap com células
   preenchidas.
