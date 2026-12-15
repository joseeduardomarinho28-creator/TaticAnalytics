# Execução completa no Kaggle com GPU (TA-63)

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

Se tiver a calibração local já propagada para os 1.248 quadros, envie o arquivo
`camera_calibration.json` para `ycurli3/tatic-calibracao`. A célula 1 dá
prioridade a esse arquivo e as duas execuções o reutilizam.

```powershell
$zip = Join-Path $env:TEMP "tatic-codigo.zip"
git archive --format=zip "--output=$zip" HEAD cv_pipeline/src cv_pipeline/scripts cv_pipeline/configs/pipeline.default.json cv_pipeline/requirements.txt
if ($LASTEXITCODE -ne 0) { throw "Falha ao gerar o ZIP do pipeline" }
$zip
```

Envie esse arquivo para `ycurli3/tatic-codigo` e mantenha os quatro datasets
como **Private**. Consulte as notas de licença dos pesos antes de distribuir
os insumos. [Manifesto de entradas](../inputs.md)

## 2. Configurar o notebook

Crie um notebook privado, adicione os quatro datasets e selecione uma GPU em
**Settings → Accelerator**. Confira o saldo da cota no painel e ative
**Internet** para instalar os pacotes. A célula 2 verifica se o PyTorch da
sessão oferece suporte à arquitetura escolhida. [Documentação de Notebooks do Kaggle](https://www.kaggle.com/docs/notebooks), [cota e uso de GPU](https://www.kaggle.com/page/GPU-tips-and-tricks)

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
    manifests = []
    for path in sorted(INPUT.rglob("manifest.json")):
        if not path.is_file():
            continue
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            continue
        if isinstance(payload, dict) and "keyframes" in payload:
            manifests.append(path)
    if len(manifests) != 1:
        raise RuntimeError(f"Esperava um manifesto TA-121. Encontrei {manifests}")
    calibration = manifests[0]

print(f"Código {pipeline_dir}\nVídeo {video}\nCalibração {calibration}")
```

### Célula 2 — Instalar dependências e verificar a GPU e o vídeo

Use o PyTorch, o torchvision CUDA e o OpenCV que já vêm na imagem do Kaggle.
Instale os pacotes abaixo com `--no-deps` para preservar essa instalação.
Uma P100 requer `sm_60`. A imagem da sessão pode trazer um build compilado
sem essa arquitetura.

```python
pins = {}
for line in (pipeline_dir / "requirements.txt").read_text(encoding="utf-8").splitlines():
    if "==" in line and not line.startswith("#"):
        package, version = line.split("==", 1)
        pins[package.lower()] = version

packages = ["lap", "ultralytics", "ultralytics-thop", "PyYAML", "psutil"]
specs = [f"{package}=={pins[package.lower()]}" for package in packages]
subprocess.run([sys.executable, "-m", "pip", "install", "--no-deps", *specs], check=True)

import cv2
import torch

has_cuda = torch.cuda.is_available()
gpu = torch.cuda.get_device_name(0) if has_cuda else "indisponível"
capability = torch.cuda.get_device_capability(0) if has_cuda else None
architectures = torch.cuda.get_arch_list()
architecture = f"sm_{capability[0]}{capability[1]}" if capability else None
print("PyTorch", torch.__version__, "| CUDA", torch.version.cuda)
print("GPU", gpu, "| Capability", capability, "| Arquiteturas do build", architectures)
if architecture not in architectures:
    raise RuntimeError(
        f"GPU {gpu} ({architecture}) sem suporte neste build do PyTorch. "
        "Em Settings → Accelerator, troque para GPU T4 x2 e execute a célula "
        "novamente com o PyTorch da imagem. O pipeline usa apenas cuda:0."
    )

print("OpenCV", cv2.__version__)
assert cv2.__version__.startswith("4."), "O pipeline requer OpenCV 4.x"
capture = cv2.VideoCapture(str(video))
try:
    assert capture.isOpened(), f"OpenCV não conseguiu abrir {video}"
finally:
    capture.release()

inspection = subprocess.run(
    [sys.executable, "src/main.py", "--video", str(video), "--verify-frame-count"],
    cwd=pipeline_dir,
    stdout=subprocess.PIPE,
    text=True,
    check=True,
)
print(inspection.stdout, end="")
decoded_frames = next(
    int(line.removeprefix("Decoded frames: "))
    for line in inspection.stdout.splitlines()
    if line.startswith("Decoded frames: ")
)

runs = {
    "A": ["--model", str(player_v9), "--ball-model", str(ball_v2)],
    "B": ["--model", str(yolo26n), "--no-ball-model"],
}


def run_tracking(output_dir, calibration_path, model_args, extra_args):
    output_dir.mkdir(exist_ok=True)
    command = [
        sys.executable,
        "-u",
        "scripts/run_pipeline.py",
        "--video",
        str(video),
        "--calibration",
        str(calibration_path),
        "--config",
        "configs/pipeline.default.json",
        *model_args,
        "--device",
        "cuda:0",
        "--roi",
        "100,58,1820,1022",
        "--ignore-rect",
        "1510,955,1800,1035",
        "--ignore-rect",
        "1795,860,1824,940",
        "--output",
        str(output_dir / "tracking.json"),
        "--summary-json",
        str(output_dir / "summary.json"),
        *extra_args,
    ]
    with subprocess.Popen(
        command,
        cwd=pipeline_dir,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    ) as process:
        for line in process.stdout:
            print(line, end="", flush=True)
        status = process.wait()
    if status:
        raise subprocess.CalledProcessError(status, command)
```

### Sessão interativa — Medir 60 quadros

Execute as células 1 e 2 e rode o trecho abaixo em uma célula temporária. Use
o JSON já propagado para medir os 60 quadros sem propagar a calibração. Com um
manifesto TA-121, a propagação percorre o vídeo inteiro e o tempo de tracking
é medido à parte.

```python
smoke_dir = WORK / "ta63-smoke-A"
run_tracking(smoke_dir, calibration, runs["A"], ["--max-frames", "60", "--progress-every", "10"])
smoke = json.loads((smoke_dir / "summary.json").read_text(encoding="utf-8"))
frames = smoke["total_frames"]
assert frames == 60 and smoke["validation"]["valid"]
print(f"Tracking: {smoke['timings']['tracking_seconds'] / frames:.3f} s/quadro")
print(f"Pipeline completo: {smoke['timings']['elapsed_seconds'] / frames:.3f} s/quadro")
```

Depois que o teste passar, retire a célula temporária, adicione as células 3 e
4 e escolha **Save Version → Save & Run All** para rodar em uma sessão nova.

### Célula 3 — Rodar as duas configurações no clipe inteiro

A e B usam a mesma calibração, máscara e configuração de tracking. Se
a entrada for o manifesto, B recebe
`ta63-A/work/camera_motion/camera_calibration.json` produzido por A em
`--calibration`. O parâmetro `--no-ball-model` faz B usar só as detecções do
`yolo26n.pt`, inclusive para a bola. A saída inclui o progresso que o pipeline
envia para stderr.

```python
calibration_for_b = (
    calibration
    if calibration.name == "camera_calibration.json"
    else WORK / "ta63-A" / "work" / "camera_motion" / "camera_calibration.json"
)
failed_runs = []
for name, model_args in runs.items():
    output_dir = WORK / f"ta63-{name}"
    try:
        if (
            name == "B"
            and calibration_for_b != calibration
            and ("A" in failed_runs or not calibration_for_b.is_file())
        ):
            raise FileNotFoundError(f"Calibração de A indisponível: {calibration_for_b}")
        run_tracking(
            output_dir,
            calibration if name == "A" else calibration_for_b,
            model_args,
            [
                "--work-dir",
                str(output_dir / "work"),
                "--batch-size",
                "100",
                "--resume",
                "--progress-every",
                "50",
            ],
        )
    except subprocess.CalledProcessError as error:
        print(f"Execução {name} terminou com código {error.returncode}", file=sys.stderr)
        failed_runs.append(name)
    except OSError as error:
        print(f"Execução {name}: {error}", file=sys.stderr)
        failed_runs.append(name)

if failed_runs:
    raise RuntimeError(f"Execuções com falha: {', '.join(failed_runs)}")
```

Quando o agrupamento de cores não consegue ajustar dois times no clipe, a
execução termina com `Could not fit two team color clusters`. Com o
agrupamento ajustado, trilhas de jogador sem recorte de camisa válido ficam
fora do tracking. O resumo registra essas trilhas em
`team_classification.omitted_tracks` e suas observações em
`export_rules.omitted.missing_team.player` quando houver omissões.

Em uma sessão com os checkpoints disponíveis, execute a célula novamente
para retomar dos lotes gravados em `ta63-A/work` e `ta63-B/work`.
O estado do BoT-SORT é reiniciado na retomada. Os IDs das trilhas podem
diferir na fronteira em relação a uma execução ininterrupta.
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
    total_frames = summary["total_frames"]
    assert summary["validation"]["valid"] and summary["validation"]["errors"] == 0
    assert total_frames == decoded_frames, f"{name}: {total_frames} de {decoded_frames} quadros"
    print(name, json.dumps(summary, indent=2))
```

Compare `ball_detection_rate` (fração dos quadros com bola exportada),
IDs de jogadores e árbitros, trilhas omitidas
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
