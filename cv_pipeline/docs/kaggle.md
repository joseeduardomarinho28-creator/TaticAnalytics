# Execução completa no Kaggle com GPU P100 (TA-63)

Processe os **1.248 quadros** de `teste_partida.mp4` duas vezes. A execução A
usa os detectores de futebol da TA-54. A execução B usa `yolo26n.pt` para
comparação. Cada execução gera seu próprio JSON de tracking v1 e resumo.

## 1. Preparar os quatro datasets privados

| Dataset em **Add Input → Datasets → Your Datasets** | Conteúdo |
| --- | --- |
| `ycurli3/tatic-video` | `teste_partida.mp4` |
| `ycurli3/tatic-modelos` | `football-player-detection-v9.pt`, `football-ball-detection-v2.pt` e `yolo26n.pt` |
| `ycurli3/tatic-calibracao` | Pasta TA-121 com `manifest.json`, `frames/` e `calibrations/`, ou o `camera_calibration.json` já propagado |
| `ycurli3/tatic-codigo` | `tatic-codigo.zip` gerado do commit local |

Gere o ZIP na raiz do repositório em PowerShell. O comando inclui do `HEAD`
somente os arquivos do pipeline necessários à execução. Preserve os caminhos
dentro da pasta de calibração e mantenha vídeo, pesos e calibração fora do Git.

```powershell
$zip = Join-Path $env:TEMP "tatic-codigo.zip"
git archive --format=zip "--output=$zip" HEAD cv_pipeline/src cv_pipeline/scripts cv_pipeline/configs/pipeline.default.json cv_pipeline/requirements.txt
if ($LASTEXITCODE -ne 0) { throw "Falha ao gerar o ZIP do pipeline" }
$zip
```

Envie esse arquivo para `ycurli3/tatic-codigo` e mantenha os quatro datasets
como **Private**. Consulte as notas de licença dos pesos antes de distribuir
os insumos. [Manifesto de entradas](inputs.md)

## 2. Configurar o notebook

Crie um notebook privado, adicione os quatro datasets e selecione **GPU P100**
em **Settings → Accelerator**. Planeje a execução dentro da cota de **30 h por
semana** e confira o saldo no painel. Ative **Internet** para instalar os
pacotes. Ao terminar de montar as células, escolha **Save Version → Save & Run
All** para rodar tudo em uma sessão nova. [Documentação de Notebooks do Kaggle](https://www.kaggle.com/docs/notebooks), [cota e uso de GPU](https://www.kaggle.com/page/GPU-tips-and-tricks)

## 3. Células do notebook

### Célula 1 — Localizar o código e as entradas

A célula busca pelo nome dos arquivos em `/kaggle/input`, inclusive em
subdiretórios criados pelo Kaggle. O código funciona com o ZIP montado ou com
seu conteúdo já extraído.

```python
import json
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

INPUT = Path("/kaggle/input")
WORK = Path("/kaggle/working")

def find_one(name, root=INPUT):
    matches = sorted(path for path in root.rglob(name) if path.is_file())
    if len(matches) != 1:
        raise RuntimeError(f"Esperava um arquivo {name} em {root}. Encontrei {matches}")
    return matches[0]

video = find_one("teste_partida.mp4")
player_v9 = find_one("football-player-detection-v9.pt")
ball_v2 = find_one("football-ball-detection-v2.pt")
yolo26n = find_one("yolo26n.pt")

if any(INPUT.rglob("tatic-codigo.zip")):
    code_root = WORK / "tatic-codigo"
    with ZipFile(find_one("tatic-codigo.zip")) as archive:
        archive.extractall(code_root)
else:
    code_root = INPUT
pipeline_dir = find_one("run_pipeline.py", code_root).parents[1]

if any(INPUT.rglob("camera_calibration.json")):
    calibration = find_one("camera_calibration.json")
else:
    manifests = [
        path for path in INPUT.rglob("manifest.json")
        if path.is_file() and "keyframes" in json.loads(path.read_text(encoding="utf-8"))
    ]
    if len(manifests) != 1:
        raise RuntimeError(f"Esperava um manifesto TA-121. Encontrei {manifests}")
    calibration = manifests[0]

print(f"Código {pipeline_dir}\nVídeo {video}\nCalibração {calibration}")
```

### Célula 2 — Instalar dependências e conferir a GPU

Use o PyTorch e o torchvision CUDA que já vêm na imagem do Kaggle. Instale
os pacotes abaixo com `--no-deps` para preservar essa instalação.

```python
pins = {}
for line in (pipeline_dir / "requirements.txt").read_text(encoding="utf-8").splitlines():
    if "==" in line and not line.startswith("#"):
        package, version = line.split("==", 1)
        pins[package.lower()] = version

packages = ["lap", "ultralytics", "ultralytics-thop", "PyYAML", "psutil"]
specs = [f"{package}=={pins[package.lower()]}" for package in packages]
specs.append(f"opencv-python-headless=={pins['opencv-python']}")
subprocess.run([sys.executable, "-m", "pip", "install", "--no-deps", *specs], check=True)

import cv2
import torch
import ultralytics

assert torch.cuda.is_available(), "Selecione GPU P100 em Settings → Accelerator"
gpu = torch.cuda.get_device_name(0)
assert "P100" in gpu, f"GPU esperada: P100. Encontrada: {gpu}"
print("GPU", gpu, "| PyTorch", torch.__version__, "| OpenCV", cv2.__version__)
print("Teste CUDA", torch.ones(1, device="cuda").add(1).item())
assert ultralytics.__version__ == pins["ultralytics"]
```

Se o pin de OpenCV for incompatível com o NumPy da imagem do Kaggle, retire
o OpenCV da lista de instalação em uma sessão nova, use o que já vem na
imagem e registre a versão no resumo da execução.

### Célula 3 — Rodar as duas configurações no clipe inteiro

A e B usam a mesma calibração, máscara e configuração de tracking. O
parâmetro `--no-ball-model` faz B usar só as detecções do `yolo26n.pt`, inclusive
para a bola. A pode receber os caminhos dos pesos do dataset explicitamente,
embora os nomes dos modelos já sejam os padrões do pipeline.

```python
runs = {
    "A": ["--model", str(player_v9), "--ball-model", str(ball_v2)],
    "B": ["--model", str(yolo26n), "--no-ball-model"],
}
for name, model_args in runs.items():
    output_dir = WORK / f"ta63-{name}"
    output_dir.mkdir(exist_ok=True)
    subprocess.run(
        [
            sys.executable, "scripts/run_pipeline.py",
            "--video", str(video),
            "--calibration", str(calibration),
            "--config", "configs/pipeline.default.json",
            *model_args,
            "--device", "cuda:0",
            "--roi", "100,58,1820,1022",
            "--ignore-rect", "1510,955,1800,1035",
            "--ignore-rect", "1795,860,1824,940",
            "--work-dir", str(output_dir / "work"),
            "--batch-size", "100", "--resume",
            "--output", str(output_dir / "tracking.json"),
            "--summary-json", str(output_dir / "summary.json"),
            "--progress-every", "50",
        ],
        cwd=pipeline_dir,
        check=True,
    )
```

Quando o agrupamento de cores não consegue ajustar dois times no clipe, a
execução termina com `Could not fit two team color clusters`. Com o
agrupamento ajustado, trilhas de jogador sem recorte de camisa válido ficam
fora do tracking. O resumo registra essas trilhas em
`team_classification.fallback_tracks` e suas observações em
`export_rules.omitted.missing_team.player` quando houver omissões.

Em uma sessão com os checkpoints disponíveis, execute a célula novamente
para retomar dos lotes gravados em `ta63-A/work` e `ta63-B/work`.
`progress.json` indica o estágio e o andamento de cada execução.
**Save & Run All** inicia uma sessão limpa.

### Célula 4 — Validar e comparar os resultados

```python
for name in runs:
    output_dir = WORK / f"ta63-{name}"
    subprocess.run(
        [sys.executable, "src/validate_output.py", str(output_dir / "tracking.json")],
        cwd=pipeline_dir,
        check=True,
    )
    summary = json.loads((output_dir / "summary.json").read_text(encoding="utf-8"))
    assert summary["validation"]["valid"] and summary["total_frames"] == 1248
    print(name, json.dumps(summary, indent=2))
```

Compare `ball_detection_rate`, IDs de jogadores e árbitros, trilhas omitidas
por falta de time e tempos de execução. Uma execução pode ter zero bolas
exportadas. O validador deve indicar **VALID** e zero erros nas duas saídas.

## 4. Conferir no Java Core

Baixe o `tracking.json` e o `summary.json` de cada pasta na aba **Output** do
notebook. Guarde-os fora do Git, por exemplo em
`~/.taticanalytics/outputs/ta63/ta63-A/` e `~/.taticanalytics/outputs/ta63/ta63-B/`.

Suba o Java Core a partir de `java_core/` com JDK 17.

```powershell
mvn spring-boot:run "-Dspring-boot.run.arguments=--server.address=127.0.0.1 --server.port=18081"
```

Em outro terminal PowerShell, envie o tracking de cada execução e confira os
endpoints com o `matchId` retornado. Troque `ta63-A` por `ta63-B` na segunda
verificação.

```powershell
$json = "$env:USERPROFILE\.taticanalytics\outputs\ta63\ta63-A\tracking.json"
$upload = curl.exe --fail-with-body -sS -F "file=@$json" http://127.0.0.1:18081/api/v1/analytics/matches | ConvertFrom-Json
$matchId = $upload.matchId

curl.exe -sS "http://127.0.0.1:18081/api/v1/analytics/players?matchId=$matchId"
curl.exe -sS "http://127.0.0.1:18081/api/v1/analytics/player/1/stats?matchId=$matchId"
curl.exe -sS "http://127.0.0.1:18081/api/v1/analytics/possession/players?matchId=$matchId"
curl.exe -sS "http://127.0.0.1:18081/api/v1/analytics/possession/teams?matchId=$matchId"
curl.exe -sS "http://127.0.0.1:18081/api/v1/analytics/player/1/heatmap?matchId=$matchId"
```

Confira se as distâncias percorridas são plausíveis para os 41,6 s do clipe,
se a posse total dos times cabe nesse intervalo e se o heatmap contém células
preenchidas.
