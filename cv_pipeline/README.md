# TaticAnalytics — CV Pipeline

[Project README](../README.md) · [Documentation index](../docs/README.md) · [Tracking JSON v1 contract](../docs/reference/tracking-json-v1.md) · [Research and reports](../docs/README.md#research-and-reports)

[Instalação local](#instalação-limpa) · [Pipeline ponta a ponta](#pipeline-ponta-a-ponta-ta-63) · [Execução completa no Kaggle (GPU)](docs/guides/kaggle.md) · [Testes](#testes)

[Ball annotation tool](docs/guides/annotation-tool.md) · [Identity evaluation](docs/guides/identity-evaluation.md)

Pipeline Python responsável por transformar vídeo de futebol em dados de
tracking consumidos pelo núcleo Java. O comando único (`src/main.py` com
`--output` ou `scripts/run_pipeline.py`) encadeia inspeção de vídeo,
calibração por quadro (`camera_motion`), detecção/rastreamento BoT-SORT com
detector dedicado de bola (`ball_detector`), filtro de campo (`pitch_filter`),
classificação de times (`team_classifier`), regras de exportação
(`export_rules`), exportação no contrato v1 (`exporter`) e validação
independente (`validate_output`).

## Insumos de desenvolvimento: clipe e pesos (TA-118)

O clipe canônico é `teste_partida.mp4` (41,6 s, 1.248 quadros, 1080p, 30 fps,
câmera móvel, marca d'água do gravador) e o detector de desenvolvimento é o A,
YOLO26n COCO. Vídeo e pesos ficam **fora do Git**; nomes, hashes, licenças e
medições estão em [docs/inputs.md](docs/inputs.md) e [docs/inputs.json](docs/inputs.json).

```bash
# Bash/Zsh. Cada etapa só roda se a anterior passar (&&): falha de hash encerra a receita.
CLIP="$HOME/Downloads/teste_partida.mp4"   # ajuste; ou defina TATIC_CLIP_PATH
MODELS="$HOME/.taticanalytics/models"      # ou TATIC_MODELS_DIR
python scripts/verify_clip.py --path "$CLIP" \
  && python scripts/fetch_models.py --models-dir "$MODELS" \
  && python src/detect_frame.py --video "$CLIP" --seconds 0 \
       --model "$MODELS/yolo26n.pt" --output output/dev-frame0 \
  && python scripts/benchmark_detector.py --video "$CLIP" \
       --model "$MODELS/yolo26n.pt" --samples 50   # opcional: tempo por quadro em CPU
```

No PowerShell, `~` não é expandido por programas nativos: use caminhos completos
(`$env:USERPROFILE`) e pare no primeiro código de saída diferente de zero
(`if ($LASTEXITCODE -ne 0) { throw }` após cada `python`). Aspas são necessárias
se o caminho tiver espaços. `fetch_models.py --verify-only` só confere, sem rede.
O benchmark também verifica o hash do clipe e do peso antes de carregar o modelo
e recusa arquivos que não sejam os do manifesto.

Um hash ou tamanho divergente interrompe o download e não instala o arquivo; o download exige HTTPS em todos os redirecionamentos e tem limite de bytes e de tempo. O detector C
(futebol) fica para validações mais lentas, com pesos obtidos manualmente
(links na seção da TA-54).

## Primeira detecção em um quadro (TA-53)

Com a `.venv` ativa, execute a partir de `cv_pipeline`:

```bash
python src/detect_frame.py --video "/caminho/para/clipe.mp4" \
  --seconds 0 --model yolo26n.pt --imgsz 1280 --conf 0.25 \
  --device cpu --output output/ta53-1280
```

O modelo pré-treinado é baixado na primeira execução se ainda não estiver local.
Também é possível passar um caminho para pesos existentes em `--model`.
O script imprime classe, confiança e cantos da caixa de cada detecção e salva
`original.jpg`, `annotated.jpg` e `detections.json`. O JSON registra os parâmetros
da execução e as dimensões do quadro para facilitar a reprodução. Saídas e pesos
continuam fora do Git. Uma nova execução na mesma pasta substitui suas saídas;
use pastas diferentes para comparar parâmetros.

`xyxy_px` significa `[esquerda, topo, direita, base]`, em pixels do quadro de
entrada, não do tensor redimensionado pelo modelo e não em metros. Para pessoas,
`foot_point_px` usa `[(esquerda + direita) / 2, base]`: a posição aproximada dos
pés. Não usamos o centro da caixa para calibrar a posição do jogador.
Outras classes recebem `foot_point_px: null`.

### Experimento de retomada — 24/11/2026

Nova gravação de tela, distinta do clipe validado na TA-51. O original tem
2880×1800 e duração de aproximadamente 32,84 segundos. O trecho preparado remove
os primeiros 8 segundos com controles e recorta a região `2880:1620:0:90`,
normalizada para 1920×1080 e 30 fps. O arquivo local
`TA-53-clipe-24s-1080p.mp4` tem efetivamente 719 quadros e 23,967 segundos;
não substitui a validação anterior de 30 segundos da TA-51.

Resultado reproduzido no primeiro quadro desse clipe, com Ultralytics 8.4.163,
YOLO26n, CPU, `imgsz=1280` e `conf=0.25`:

* **Quantas pessoas?** 32 detecções da classe `person`. Incluem pessoas nas
  laterais e fora do campo; não equivalem a 32 jogadores nem a uma contagem real
  conferida manualmente. A inspeção visual também mostra jogadores não detectados.
* **A bola foi detectada?** Não; nenhuma detecção de `sports ball` nesse quadro.
* **Qual a confiança?** Para pessoas: mínimo 0,253, mediana 0,398 e máximo 0,637.
  Não há confiança de bola a reportar. A pontuação não comprova uma detecção correta.
* **Cantos ou centro?** Os valores `xyxy` são os cantos da caixa; a posição dos
  pés é derivada separadamente, conforme a regra acima.

O teste exploratório anterior detectou 27 pessoas em uma imagem intermediária;
não é a mesma entrada desta execução reproduzível. A imagem marcada foi conferida:
há omissões no campo e detecções fora dele. Isto demonstra a primeira inferência,
sem comprovar qualidade suficiente para tracking ou posse de bola. Comparar modelos
fica na TA-54; filtragem fora do campo, na TA-108.

Referência da API: [Ultralytics Predict](https://docs.ultralytics.com/modes/predict/).

### Melhoria após revisão do Bruno — pessoas no campo e bola

A primeira execução acima é uma **linha de base insuficiente** para análise de
partidas. O script agora filtra as classes COCO `person` e `sports ball`, elimina
caixas sobrepostas por classe (IoU > 0,4) e aceita uma região convexa do campo.
Pessoas são filtradas pelo ponto dos pés; bolas, pelo centro da caixa.
Detecções fora da região ficam no JSON com o motivo da rejeição.
Não há corte artificial nas 23 maiores confianças: uma contagem acima de 23 gera
aviso para revisão. Menos de 23 não comprova cobertura, pois jogadores podem
estar fora da câmera ou ser omitidos pelo detector. A classe `person` ainda não
distingue jogador de árbitro.

`configs/ta53-frame0-field.json` contém a região aproximada marcada manualmente
para o primeiro quadro do **novo clipe preparado**. O arquivo inclui tamanho,
instante e hash SHA-256 dos pixels decodificados. O script rejeita sua aplicação
em outro quadro. Não é calibração em metros nem segmentação automática; com a
câmera em movimento, a região precisa acompanhar o quadro (TA-109/TA-108).

Foi testado um detector dedicado de bola:
[martinjolif/yolo-football-ball-detection](https://huggingface.co/martinjolif/yolo-football-ball-detection),
YOLO11n ajustado para bola de futebol, licença AGPL-3.0 conforme o model card.
Os resultados de avaliação publicados pelo autor não medem este nosso vídeo.
Download dos pesos, fora do repositório:

```bash
curl --fail --location \
  https://huggingface.co/martinjolif/yolo-football-ball-detection/resolve/main/yolo-football-ball-detection.pt \
  --output /caminho/para/modelos/yolo-football-ball-detection.pt
```

SHA-256 dos pesos testados:
`fb37942448e7de08745e8aab148d0794f680a738ddd55e5f17abe9ab2d6313fb`.

Execução melhorada, a partir de `cv_pipeline` (ajuste os caminhos locais):

```bash
python src/detect_frame.py --video "/caminho/TA-53-clipe-24s-1080p.mp4" \
  --seconds 0 --model /caminho/para/modelos/yolo26s.pt --imgsz 1920 \
  --conf 0.25 --field-region configs/ta53-frame0-field.json \
  --ball-model /caminho/para/modelos/yolo-football-ball-detection.pt \
  --ball-imgsz 1280 --ball-conf 0.25 --device cpu --output output/ta53-improved
```

No primeiro quadro: **20 pessoas dentro da região e uma bola**, com confiança
da bola de 0,255. O resultado foi inspecionado visualmente; um recorte de 0 a
0,6 s mostra o pequeno objeto junto aos pés do jogador se deslocando, sustentando
a identificação da bola. A redução de pessoas vem da filtragem espacial e da
remoção de uma caixa duplicada sobre o goleiro, sem limitar a contagem.

**Limitação ainda aberta:** em 10 instantes amostrados (0; 0,2; 0,4; 0,6; 1;
2; 4; 8; 12; 20 s), o detector de bola sem recortes gerou candidatos em apenas
3 instantes: 0, 12 e 20 s. Isto não é recall medido nem validação manual dos
10 quadros. A detecção contínua ainda não está pronta para medir posse de bola.

O modo opcional `--ball-tile-size 400` percorre recortes com 20% de sobreposição
e converte as coordenadas de volta ao quadro original, sem nova dependência.
Com o detector dedicado, encontrou a bola real com confiança 0,711 no quadro
inicial, mas também quatro falsos candidatos dentro do campo (inclusive pés).
Por isso não é o padrão recomendado, e múltiplas bolas geram aviso, sem escolher
automaticamente uma delas. A investigação segue na TA-54 e TA-56.
Os IDs das classes de bola são resolvidos pelo nome no modelo: o detector dedicado
usa `ball=0`, enquanto COCO usa `sports ball=32`.

## Requisitos

- Python **3.12 recomendado**. O código aceita 3.10–3.14, mas todos devem usar
  3.12 sempre que possível para reduzir diferenças entre máquinas.
- Aproximadamente 5 GB livres durante a instalação. PyTorch e seus componentes
  são grandes.
- Git e um terminal PowerShell, Bash ou Zsh.

Os vídeos, pesos de modelos e arquivos gerados são deliberadamente ignorados
pelo Git. Não tente versioná-los.

## Vídeo de referência do MVP

O material originalmente definido na TA-51 é o trecho de **2:30 a 3:00** de
[2026 World Cup: Argentina 3-0 Algeria — Full Match Tactical Cam](https://www.youtube.com/watch?v=t_nEnsBQ988).
Para respeitar as condições da fonte, obtenha-o por gravação de tela para uso
privado e acadêmico, em 1080p, sem marca d'água ou cronômetro. Não use sites ou
aplicativos de terceiros para baixar o vídeo e não versione o clipe no Git.

O clipe validado em 29 de setembro de 2026 usa aproximadamente **2:59 a 3:29**
do vídeo-fonte. O início foi adiantado porque a gravação ainda exibia os
controles do player e a janela imediatamente anterior acumulava um giro maior
da câmera. Essa escolha mantém o círculo central ou uma das grandes áreas
visível durante todo o trecho.

Recorte e normalize a gravação para 30 segundos exatos, ajustando o instante
inicial e o recorte das bordas à sua gravação. `-frames:v 900` garante a
quantidade exata mesmo quando a captura original usa taxa de quadros variável:

```bash
ffmpeg -ss <inicio> -i gravacao.mov \
  -vf "crop=<largura>:<altura>:<x>:<y>,scale=1920:1080:flags=lanczos,fps=30" \
  -frames:v 900 -an -c:v libx264 -crf 18 -pix_fmt yuv420p \
  -movflags +faststart trecho_mvp.mp4
```

Depois, execute a inspeção completa documentada abaixo e compare com o esperado:
aproximadamente 30 fps, 1920×1080 e 900 frames. Diferenças reais devem ser
registradas na TA-51, nunca corrigidas artificialmente no código.

### Resultado da validação da TA-51

O arquivo validado permanece fora do Git. Ele contém 900 quadros H.264,
1920×1080, 30 fps constantes e 30,000 s de duração. A decodificação integral
confirmou os 900 quadros, e a detecção automática de mudança de cena não
encontrou cortes ou replays.

A homografia estimada com ORB/RANSAC entre o primeiro quadro e quadros a cada
5 segundos mediu o movimento abaixo. Os `inliers` permaneceram entre 30% e 51%
dos matches, portanto todas as cinco estimativas são utilizáveis.

| Tempo | Deslocamento do centro | Escala |
| ---: | ---: | ---: |
| 5 s | (-94, -14) px | 1,046 |
| 10 s | (-217, -9) px | 1,108 |
| 15 s | (-235, +3) px | 1,122 |
| 20 s | (-256, -13) px | 1,068 |
| 25 s | (-354, +12) px | 1,100 |

O movimento é gradual, mas relevante: não reutilize uma única homografia nos
900 quadros. Calibre um quadro para a TA-58 e use a propagação/recalibração da
TA-109 antes de interpretar posições métricas ao longo do clipe inteiro.

## Instalação limpa

Abra o terminal na pasta `cv_pipeline` e confirme a versão do Python:

```bash
python --version
```

### macOS e Linux

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python scripts/check_environment.py
```

Se o comando `python3.12` não existir, instale o Python 3.12 antes de continuar.

### Windows PowerShell

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python scripts/check_environment.py
```

Se o PowerShell bloquear a ativação, execute uma vez na sessão atual:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
```

Sempre que abrir um terminal novo, ative novamente a `.venv` antes de rodar o
pipeline. O diagnóstico deve terminar com `Environment is ready.` e informar se
o PyTorch usará CPU, CUDA ou Apple Metal.

### GPU NVIDIA

O `requirements.txt` instala a distribuição padrão do PyTorch. Caso seja
necessário usar CUDA, instale a variante indicada para o seu sistema pelo
seletor oficial do PyTorch e depois execute novamente o diagnóstico. Não altere
as versões dos outros pacotes individualmente sem atualizar e testar este
arquivo para toda a equipe.

`requirements.in` registra as cinco dependências diretas escolhidas pelo
projeto. `requirements.txt` é o congelamento completo e testado, incluindo
dependências transitivas. Para atualizar qualquer pacote, altere primeiro o
arquivo `.in`, recrie uma `.venv` limpa, gere novamente o congelamento com
`python -m pip freeze > requirements.txt` e execute todos os testes. Não atualize
o arquivo congelado parcialmente.

Quem for modificar o código deve instalar também as ferramentas de qualidade:

```bash
python -m pip install -r requirements-dev.txt
ruff check src scripts tests
ruff format --check src scripts tests
```

## Inspecionar um vídeo

Coloque o vídeo em qualquer pasta local e passe seu caminho explicitamente:

```bash
python src/main.py --video "/caminho/para/trecho_mvp.mp4"
```

No Windows:

```powershell
python src/main.py --video "C:\Videos\trecho_mvp.mp4"
```

Saída esperada:

```text
TaticAnalytics — video inspection
Video: /caminho/absoluto/trecho_mvp.mp4
FPS: 30.000
Resolution: 1920x1080
Reported frames: 900
Duration: 30.000 s
```

Alguns contêineres de vídeo informam uma contagem de frames incorreta. Para
decodificar o arquivo inteiro e comparar a contagem real, use:

```bash
python src/main.py --video "/caminho/para/trecho_mvp.mp4" --verify-frame-count
```

Essa verificação é mais lenta, mas deve ser feita ao receber um vídeo novo. Se
as contagens divergirem, o comando imprime um aviso e as etapas seguintes devem
usar a contagem decodificada.

### Leitura quadro a quadro e máscara de interface (TA-115)

`src/video_io.py` oferece `iter_frames(caminho)`, que entrega
`(índice, quadro_bgr)` com índice a partir de 1, igual ao `frame_id` do
contrato. Ao fim da leitura, se a contagem decodificada diferir da dos
metadados, levanta `FrameCountMismatchError`, para que um vídeo truncado não
desloque os timestamps. `FrameMask` descreve a região útil (`roi`) e os
retângulos ignorados (marca d'água, cronômetro, tarjas), todos em pixels
`[esquerda, topo, direita, base)`; use `is_usable(x, y)` na detecção e
`apply(quadro)` no acompanhamento da câmera.

Para interromper a leitura antes do último quadro, use
`with open_frames(caminho) as quadros:`. A captura é liberada ao sair do bloco,
inclusive em caso de exceção ou se ainda houver uma referência ao iterador.
Com `iter_frames` diretamente, chame `quadros.close()` em um `finally` ou use
`contextlib.closing`. A contagem é conferida somente ao esgotar o iterador.
Sem ROI, confira também se o ponto está abaixo da largura e da altura do quadro
antes de chamar `is_usable`.

### Classes de dados e configuração (TA-116)

`src/models.py` define as classes imutáveis trocadas entre as etapas: `Detection`
(caixa `xyxy_px` em pixels, classe, confiança, origem), `Track` (id do tracker,
detecção, estado) e `FrameResult` (índice a partir de 1, calibração, entidades em
metros e descartes). `Track.to_observation(matriz, team_id, entity_type)` converte
para `EntityObservation` do exportador. Com COCO, `person` vira `player` e pode
ser refinado para `referee`. Na alternativa C da TA-54, `player` e `goalkeeper`
viram `player`, `referee` vira `referee` e `ball` vira `ball`, preservando a
classe original na detecção. Jogadores e árbitros usam o ponto dos pés e bolas
usam o centro da caixa. Passe `pitch_config=config.pitch` ao criar `FrameResult`
para aplicar os limites de RMSE e inliers do arquivo. Calibração ausente ou
reprovada gera status `no_calibration` e exporta o quadro sem entidades.
O exportador confere o índice do quadro quando a observação o informa.

`src/config.py` valida a configuração (`PipelineConfig`, `load_config`).
`configs/pipeline.default.json` reproduz os padrões do pipeline ponta a ponta.
Um arquivo de configuração personalizado só precisa trazer as chaves que altera.
Chaves duplicadas ou desconhecidas, tipos errados e valores não finitos ou fora
da faixa geram `ConfigError`.

`detect_frame.py --config caminho.json` aplica os pesos, as confianças e o limiar
de sobreposição. O padrão de confiança da bola é `0.15`. Os argumentos explícitos
`--model`, `--ball-model`, `--conf` e `--ball-conf` têm precedência.
`exporter.py --config caminho.json` aplica `pitch.margin_metres`, com precedência
para `--clamp-tolerance-metres`. O padrão de `pitch.margin_metres` é `1,0 m`.
Sem `--config`, a CLI usa `2,0 m` por padrão, assim como a API. Para aplicar
uma margem de configuração via API, passe `clamp_tolerance_metres` ao exportador.

`track_video.py --config caminho.json` aplica `tracking.max_lost_seconds`
(padrão de 2 segundos, convertido com `ceil(segundos × FPS)` para `track_buffer`
no YAML; a opção antiga `tracking.max_lost_frames` continua aceita),
`tracking.min_confirmed_frames` (confirmação consecutiva e desenho no vídeo),
`detection.person_confidence` (`track_high_thresh`/`new_track_thresh` e admissão
de novas trilhas), `detection.ball_confidence` (piso mínimo e admissão de bola,
limitado pelo `new_track_thresh` único do tracker), `detection.agnostic_nms` e
`weights.person`.
`export.min_player_trail_frames` é usado pelas
[regras de exportação](#regras-de-exportação-ta-122-ta-125).

`detection.agnostic_nms` (padrão `true`, TA-130) vale para o rastreamento no
pipeline completo, em `track_video.py` e em `team_classifier.py`: caixas
sobrepostas são suprimidas mesmo quando as classes diferem (por exemplo,
jogador e árbitro sobre a mesma pessoa), e fica a de maior confiança. O limiar
de sobreposição é o padrão do Ultralytics, não `detection.nms_iou`. Use `false`
para voltar à supressão por classe.

O detector de quadro único usa COCO para desenvolvimento, com `yolo26n.pt` por
padrão e um peso de bola opcional. A alternativa C usa dois pesos externos
(futebol e bola) no baseline `src/compare_models.py`, por `--football` e `--ball`.
Use caminhos absolutos ou relativos ao diretório de execução. As referências aos
pesos são repassadas ao carregador do detector, inclusive nomes reconhecidos
pelo Ultralytics. O diretório do JSON não altera a resolução dos caminhos.

## Tracking de vídeo com IDs estáveis (TA-55)

`src/track_video.py` executa o rastreamento no vídeo inteiro com `open_frames` e
`FrameMask` (`src/video_io.py`), `Detection`/`Track`/`TrackState` (`src/models.py`)
e `PipelineConfig` (`src/config.py`). O detector é injetado para que os testes
rodem sem `torch`, sem pesos e sem rede. As classes rastreadas são derivadas dos
nomes expostos pelo modelo carregado — sem depender de índices fixos COCO —
aceitando tanto COCO (`person`, `sports ball`) quanto pesos de futebol
(`ball`, `goalkeeper`, `player`, `referee`), onde `goalkeeper`, `player` e
`referee` são tratados como pessoas (limiar `person_confidence` e ponto dos pés)
e `ball`/`sports ball` como bola (`ball_confidence` e centro da caixa). Se o
modelo não expuser nenhuma classe de pessoa suportada (por exemplo, um modelo
exclusivo de bola), a execução falha antes do processamento listando as classes
do modelo. O módulo reinicia o estado interno do tracker entre chamadas com o
mesmo detector, valida todos os caminhos de escrita (`--output` e
`--summary-json`) contra todas as entradas (`--video`, `--config`, pesos e YAML
do tracker), contra destinos inválidos e entre si antes de carregar o detector ou
abrir arquivos, grava o vídeo e o resumo JSON em arquivos temporários com
substituição atômica no sucesso, aplica `--ignore-rect` antes da inferência,
confirma trilhas apenas após `min_confirmed_frames` quadros consecutivos e
desenha somente trilhas confirmadas no vídeo anotado (`total_observations` e as
contagens de trilhas por quadro no resumo incluem também as observações
tentativas não desenhadas).

**Limitações fora do escopo da TA-55:**
- **Caixas duplicadas de classes diferentes:** nos pesos de futebol, se o detector
  emitir duas caixas sobrepostas para o mesmo indivíduo com classes distintas
  (por exemplo, `player` e `goalkeeper` ou `referee`), o módulo não faz
  deduplicação entre classes.
- **Detector de bola dedicado (`weights.ball`):** na TA-55 `track_video.py` usava
  apenas o modelo principal; o modelo dedicado entrou na TA-56 (seção abaixo).
- A filtragem de detecções fora do campo entrou na TA-108 (pré-tracker em
  `track_video.py` e `team_classifier.py`, e pré-seleção nos candidatos de bola;
  seção abaixo). Ficam fora desta etapa a renumeração de IDs (feita depois, nas
  regras da TA-122) e a exportação do JSON do contrato v1. A bola nunca é
  interpolada (TA-56).

A dependência `lap==0.5.14` exigida pelo módulo de associação do Ultralytics está
declarada em `requirements.in`, congelada em `requirements.txt` e verificada por
`scripts/check_environment.py`. Com o ambiente de inferência ativo, a partir de
`cv_pipeline`:

```bash
python src/track_video.py \
  --video "$HOME/Downloads/teste_partida.mp4" \
  --model "$HOME/.taticanalytics/models/yolo26n.pt" \
  --tracker botsort.yaml \
  --output output/ta55-botsort-corrigido.mp4 \
  --summary-json output/ta55-botsort-corrigido-summary.json
```

Use `--tracker bytetrack.yaml` para o ByteTrack e `--ignore-rect L,T,R,B`
(repetível) para mascarar sobreposições estáticas de tela.

### Comparação real: ByteTrack vs BoT-SORT

Executado em 07/12/2026 no clipe canônico `teste_partida.mp4` (1.248 quadros,
1920×1080, 30 fps, câmera móvel) com detector A (`yolo26n.pt`, CPU, `imgsz=1280`,
`person_confidence=0,25`, `ball_confidence=0,15`, `max_lost_frames=30`,
`min_confirmed_frames=3`). A coluna do BoT-SORT reflete a reexecução completa após
as correções; os tempos isolados de CPU foram medidos sem disputa de carga (a
reexecução com CPU compartilhada levou 1.473,3 s):

| Métrica | ByteTrack (`bytetrack.yaml`) | BoT-SORT (`botsort.yaml`) |
| --- | ---: | ---: |
| Quadros processados / `boxes.id None` | 1.248 / 0 | 1.248 / 0 |
| IDs únicos totais (`person` / `sports ball`) | 413 (388 / 25) | 357 (331 / 26) |
| IDs confirmados `>= 3` q. (`person` / `sports ball`) | 335 (326 / 9) | 282 (272 / 10) |
| Trilhas curtas `< 15` quadros (`person` / `sports ball`) | 189 (168 / 21) | 136 (115 / 21) |
| Duração mediana / máxima das trilhas (quadros) | 19,0 / 834 | 24,0 / 873 |
| Trilhas por quadro (mediana / máx.) e observações | 21,0 / 29 (24.638) | 21,0 / 29 (25.277) |
| IDs de `person` `>= 1000` / maior ID de `person` | 218 / 2.508 | 170 (146 conf.) / 2.217 |
| IDs com troca de classe (`person` ↔ `sports ball`) | não medido na 1ª rodada | 3 |
| Quebras/trocas confirmadas em 6 janelas (136 q., 10,9%) | 14 | 8 |
| Tempo em CPU isolada (média por quadro) | 242,7 s (194,5 ms/q.) | 293,7 s (235,4 ms/q.) |

**Inspeção de trocas de ID:** sem verdade-terreno anotada, não extrapolamos um
total para o clipe inteiro. Nas 6 janelas inspecionadas visualmente (136 quadros,
10,9% do clipe: `44–62`, `122–142`, `168–186`, `255–285`, `588–612` e `907–927`,
escolhidas por terem cruzamentos e *pan*), confirmaram-se **8** quebras/trocas no
BoT-SORT contra **14** no ByteTrack (em `168–186`, o ByteTrack quebrou
`#247→#330→#363` e `#11→…→#365`, enquanto o BoT-SORT manteve `#224` e `#11`; em
`255–285`, há muitos jogadores sem detecção/trilha, o que a contagem de trocas
não mede).

### Por que os IDs de jogadores ficam tão altos

**O que foi medido:** há em média ~21 trilhas por quadro (mediana `21,0`, máx.
`29`), mas em 41,6 s o BoT-SORT emitiu **`331` IDs únicos de `person`** (`272`
confirmados, `115` curtos `< 15` q., mediana de `27` quadros por pessoa) e atingiu
o maior ID **`2217`**, com **`170` IDs de `person` `>= 1000`** (`146` entre os
confirmados; somados aos `14` de bola `>= 1000`, são `184` no total). No ByteTrack
foram `388` IDs de `person`, **`218` `>= 1000`** (`+ 19` de bola = `237`) e
máximo `2508`. O mecanismo foi verificado no código do `ultralytics==8.4.163`:
toda detecção não associada com `conf >= new_track_thresh` (`0,25`) incrementa o
contador global `BaseTrack._count`, inclusive trilhas não ativadas descartadas no
quadro seguinte (~84% dos ~2.217 IDs internos nunca aparecem na saída). Como o
contrato v1 original reservava `>= 1000` para árbitros, os IDs brutos do tracker
colidiam com essa faixa — a renumeração densa é feita pela **TA-122** e ampliada
pela **TA-125** (`src/export_rules.py` e `src/exporter.py`, com jogadores em
`1..999_999` e árbitros a partir de `1_000_000`), não pelo tracking.

**Causas prováveis (hipóteses a isolar com detector C e filtro de campo):**
(1) câmera em movimento e *motion blur* intenso (medido em `240–360`, quando a
cobertura cai para ~7–10 trilhas/quadro); (2) omissões e oscilações do detector A
(`yolo26n.pt` COCO), sobretudo em camisas verdes e jogadores distantes;
(3) pessoas fora do campo (torcida, banco, fiscais) entrando no tracking até a
TA-108; (4) limiares únicos (`new_track_thresh=0,25`, `track_buffer=30`) que
criam trilhas em rajadas ruidosas e encerram IDs em oclusões acima de 1 s.

### Por que a bola não é rastreada de forma utilizável

**A bola não é rastreada de forma utilizável nesta entrega.** Com o detector A
(`yolo26n.pt` COCO), a TA-54 já havia confirmado **0/10** quadros com bola
correta. No BoT-SORT foram apenas `26` IDs de `sports ball` (`10` confirmados,
`21` curtos `< 15` q., mediana `1,5` quadro) e `346` observações em `1.248`
quadros (**no máximo 27,7%**, contando falsos positivos). Na amostragem de 104
quadros (1 a cada 12) da revisão, houve `151` caixas brutas de bola (`59 < 0,15`,
`61` em `[0,15, 0,25)` e apenas `31 >= 0,25`, em 30 quadros). As trilhas longas
inspecionadas são falsos positivos: `B#54` (`143` das `346` observações do
BoT-SORT) e `B#912` (`21` q.) são um objeto amarelo nas placas; `B#1124` (`213`
das `499` observações do ByteTrack) é o colete de um fiscal. Além disso, o
tracker compartilhado do Ultralytics usa um único `new_track_thresh` (`0,25`,
alinhado a `person_confidence`), impedindo que caixas de bola em `[0,15, 0,25)`
iniciem trilha sem admitir ruído de pessoas, e não separa classes na associação
(`3` IDs misturaram `person` e `sports ball` no clipe). O rastreamento útil da
bola exige detector dedicado e lógica própria na **TA-56**.

### Tracker escolhido (provisório)

**Escolhido provisoriamente: BoT-SORT (`botsort.yaml`, padrão).** A compensação de
movimento global (`gmc_method: sparseOptFlow`, mantendo `with_reid: False`)
reduziu IDs de pessoa em 14,7% (`331` vs `388`), trilhas curtas em 28,0% (`136`
vs `189`) e quebras nas 6 janelas de cruzamento/*pan* (`8` vs `14`), com +40,9
ms/quadro em CPU isolada. **Ressalvas:** as `499` observações de bola do ByteTrack
incluem o falso positivo de `213` quadros no colete (`B#1124`), e esta comparação
usou o detector A sem verdade-terreno; como a TA-54 escolheu o detector C, a
escolha do tracker deve ser revalidada com o detector C.

### Fragmentação de identidades (TA-130)

No diagnóstico inicial, dos 54 IDs que surgiram após o início e chegaram ao JSON,
19 vieram de perdas de 2 a 30 quadros, 9 da borda do gramado e 8 de trocas de ID
com sobreposição ou sem lacuna relevante. Caixas de classes diferentes sobre a
mesma pessoa responderam por 48 dos 121 novos IDs internos e 3 dos 54 no JSON.

Na comparação de configurações, `agnostic_nms=True` foi a única mudança adotada.
Os IDs de pessoas caíram de 76 para 70 no JSON e de 142 para 92 no rastreador.
A base adotada ainda atribuiu o time errado no quadro 1000.

| Alternativa mantida fora do pipeline | Resultado no clipe e motivo |
| --- | --- |
| `conf015` | 70 IDs no JSON e nenhuma das 27 perdas curtas religada. |
| `match09` | 49 IDs no JSON e 18 perdas religadas, com trocas de pessoa e 681 posições com time diferente da base. |
| `img1920` | 61 IDs no JSON, com o árbitro principal exportado como jogador. |
| GTA com divisão, junção ou ambas, inclusive com uniforme | A divisão elevou os IDs internos de 92 para 136. As variantes com junção fundiram pessoas diferentes. |
| Correção por uniforme | 69 IDs no JSON. Corrigiu os choques dos quadros 493 e 1000, mas deixou trocas nos quadros 145 e 693. O limiar de cor foi ajustado no próprio clipe. |
| `match09` + uniforme | Preservou 46 de 54 pares anotados, como `match09`, e criou uma junção entre dois jogadores de verde. |
| C-BIoU, com e sem câmera e uniforme | A variante com câmera preservou 45 de 54 pares, ante 41 da base, mas houve novas trocas de pessoa. Com uniforme, houve junções entre colegas. |
| Associação em metros durante ou após o rastreamento, com e sem uniforme | Durante o rastreamento, religou 19 de 27 perdas, com trocas de pessoa. Após a base, houve pelo menos três junções falsas. A correção por uniforme deixou erros nos dois casos. |

A avaliação cobre um único clipe de 41,6 s. O gabarito foi anotado por uma pessoa.

#### Métricas de identidade comparáveis (TA-151)

`src/identity_metrics.py` calcula, a partir de um gabarito de identidades e de um
`tracking.json`, HOTA (DetA e AssA em 19 limiares), IDF1 (IDP e IDR), IDSW,
fragmentação, trocas de ID (`id_transfers`) e fusões falsas (`false_merge_ids`), com
casamento por distância em metros. Usa só numpy e foi conferido contra o TrackEval.
Trechos e estratos são avaliados separadamente (`--bootstrap` dá intervalos descritivos por estrato) e `src/annotator_agreement.py` mede a concordância entre dois marcadores. O formato do gabarito, o protocolo de marcação e a incerteza estão em
`docs/guides/identity-evaluation.md`. Ainda não há gabarito real: o módulo não muda o rastreamento.

```
python src/identity_metrics.py --gt gabarito.json --tracking tracking.json --output metricas.json --bootstrap 1000
```

## Detecção da bola e sua intermitência (TA-56)

**Decisão:** a bola vem de um modelo dedicado (`football-ball-detection-v2.pt`, o mesmo
da alternativa C da TA-54) rodado **em ladrilhos de 640 px com sobreposição mínima**
(`detection.ball_tile_overlap = 64`; em 1920×1080 gera 4×2 = 8 ladrilhos com origens
`[0, 427, 853, 1280]` × `[0, 440]`, ≥ 200 px de sobreposição nos dois eixos) e
deduplicação entre ladrilhos (preferindo caixas inteiras sobre caixas cortadas na borda
interna do ladrilho). Usa limiar próprio (`detection.dedicated_ball_confidence = 0.4`) e
descarte de caixas largas demais (`detection.ball_max_box_ratio = 0.009` da largura,
17,3 px em 1920).

`detect_ball_candidates` expõe **todos** os candidatos deduplicados acima do limiar; a
escolha da bola vencedora (`select_ball`, registrada com id fixo `0`) ocorre **após** a
validação pela máscara do quadro (`FrameMask`) e por um gancho externo opcional
(`ball_candidate_filter(frame_index, candidate) -> bool` em `track_video`, ou
`candidate_filter` em `detect_ball`/`select_ball`). Esse gancho permite à **TA-108**
filtrar candidatos fora do campo antes da escolha, evitando que um falso positivo ou bola
reserva com confiança maior descarte a bola em jogo. A bola **não passa pelo tracker** e
quadro sem bola aceita **omite** a entidade, sem interpolar nem repetir posição. Sem
`weights.ball`/`--ball-model` o comportamento antigo continua (bola do modelo principal),
também com id `0`, validação antes da escolha (incluindo `ball_candidate_filter`), uma só
caixa por quadro e confirmação imediata.

```bash
python src/track_video.py --video teste_partida.mp4 \
  --model /caminho/modelos/football-player-detection-v9.pt \
  --ball-model /caminho/modelos/football-ball-detection-v2.pt
```

Configuração (seção `detection`, valores novos): `dedicated_ball_confidence` (0,4),
`ball_imgsz` (640), `ball_tile_size` (640; 0 usa o quadro inteiro),
`ball_tile_overlap` (64) e `ball_max_box_ratio` (0,009). `ball_confidence` (0,15)
continua valendo só para a bola do modelo principal. O resumo traz `ball_detection_rate`
e `ball_frames`.

**Integração com o JSON final (`entities`):** `track_video.py` gera o vídeo anotado e o
resumo agregado (`TrackingSummary`), onde a bola aparece com `track_id = 0`; a ligação da
trilha dedicada de bola ao JSON contratual final (`entities` em `exporter.py`, em conjunto
com calibração e filtro de campo da TA-108) está integrada em
[Pipeline ponta a ponta (TA-63)](#pipeline-ponta-a-ponta-ta-63).

Pesos (fora do Git, já usados na TA-54): `football-ball-detection-v2.pt`, Google Drive ID
`1isw4wx-MK9h9LMr36VvIWlJD6ppUvw7V` (`roboflow/sports/examples/soccer/setup.sh`),
136.786.099 bytes, SHA-256
`678fbad05134f19c5094cb8d273812ec9c6691228180d46832551ecf99ed2912`, **licença AGPL-3.0**
nos metadados do checkpoint (uso acadêmico/interno ok; distribuição do pipeline ou serviço
em rede exige cumprir a AGPL-3.0 — detalhes e ressalvas em [`docs/inputs.md`](docs/inputs.md)).

### Medições (CPU, `teste_partida.mp4`, 1.248 quadros, 1920×1080)

**Taxa de emissão (detecção) e acerto são métricas distintas e reportadas separadamente.**
Taxa = quadros com bola emitida no tracking / quadros avaliados (não distingue bola real
de falso positivo).

#### 1. Taxa de detecção no clipe inteiro (comparação na mesma base de quadros)

Como a inferência em CPU com 8 ladrilhos leva ~10–11 s/quadro (ou ~19,8 s/quadro por
processo rodando 2 processos em paralelo, ~9,9 s/quadro efetivo), medimos ambos os
detectores sobre a **mesma amostra uniforme de 1 quadro a cada 4 em todo o clipe**
(quadros `1, 5, 9, ..., 1245`, `n = 312` de `1.248` quadros = 25,0% do clipe). O baseline
também foi executado no clipe completo (`298/1248 = 23,9%`, confirmando a taxa anterior).

| Etapa | Configuração | Mesma base uniforme (`n = 312`, todo o clipe) | IC 95% (Wilson) | Clipe inteiro (`n = 1.248`) |
|---|---|---|---|---|
| Antes | padrão da TA-55: `yolo26n.pt`, imgsz 1280, conf 0,15, BoT-SORT | 78/312 = **25,0%** | 20,5%–30,1% | 298/1248 = **23,9%** |
| Depois | modelo dedicado, ladrilhos 640, sobreposição 64 px, conf 0,4, caixa ≤ 17,3 px | 259/312 = **83,0%** | **78,5%–86,8%** | estimado: 79,4%–86,6% (IC 95% com correção de população finita) |

Na mesma base de 312 quadros, o ganho de emissão é de **+58,0 p.p.** (+181 quadros).
Por trecho do clipe na amostra uniforme:

- Quadros 1–812: antes `56/203` (27,6%) → depois `177/203` (**87,2%**)
- Quadros 813–1248: antes `22/109` (20,2%) → depois `82/109` (**75,2%**)
- Quartis (78 quadros cada): Q1 `91,0%`, Q2 `85,9%`, Q3 `75,6%`, Q4 `79,5%` (antes:
  `50,0%`, `20,5%`, `3,8%`, `25,6%`)

Em `94/312` quadros (30,1%) o detector retornou mais de um candidato distinto (máximo 5),
com distância mínima entre centros de 11,6 px em todo o conjunto — sem duplicatas de
ladrilho. Na amostra uniforme (passo 4), a bola ficou ausente em 17,0% (53/312), com
maior sequência ausente de 5 quadros amostrados (~0,6–0,7 s). Nenhuma posição é inventada:
o lado Java já trata a ausência como "ninguém com a posse".

#### 2. Acerto em amostras conferidas à mão (separado da taxa de emissão)

**Amostra independente estratificada no clipe inteiro (32 quadros, semente 765676, 1 por
estrato temporal em `1–1248`).** Rótulos visuais da revisão independente (tolerância de
15 px ao centro da bola da partida), reavaliados com a versão atual (`ball_tile_overlap = 64`):

| Configuração | Emissão na amostra (`/32`) | Acerto com bola visível (`/27`) | Falsos negativos visíveis | Falsos positivos observados |
|---|---|---|---|---|
| Antes (`yolo26n`, 1280, conf 0,15, BoT-SORT) | 8/32 (25,0%) | — | — | — |
| Dedicado sem sobreposição (`ball_tile_overlap = 0`) | 24/32 (75,0%) | 24/27 (88,9%) | 3 (quadros 77, 997, 1052) | 0/24 (0,0%) |
| **Dedicado com sobreposição (`ball_tile_overlap = 64`)** | **26/32 (81,2%)** | **26/27 (96,3%)** | **1 (quadro 997)** | **0/26 (0,0%)** |

Os dois quadros perdidos na emenda vertical `X=640` (**77** e **1052**) passaram a ser
detectados corretamente (confiança `0,849` em `[632,5; 791,1; 643,4; 801,7]` e `0,748` em
`[639,1; 461,6; 647,7; 470,1]`, ambos com 1 único candidato). Cinco quadros seguiram
inconclusivos visualmente (93, 483, 726, 848, 941). Contando os três quadros da cena
pausada final (1173, 1197, 1219) uma única vez: emissão `24/30` (80,0%) e acerto em
visíveis `24/25` (96,0%), com `0/24` falsos positivos.

**Inspeção visual de falsos positivos (24 emissões sorteadas da amostra uniforme de 312
quadros, semente 56).** Conferência em recortes ampliados: 21 bolas reais (incluindo 5
quadros da cena pausada final), 1 candidato fora da linha lateral junto à placa de
publicidade (quadro 745, conf `0,79`, caso tratado pelo filtro de campo da TA-108) e 2
falsos positivos dentro do campo (quadro 681 em jogador caído, conf `0,50`; quadro 917 na
marca do pênalti, conf `0,75`) — ~8%–13% de emissões que não são a bola em jogo, faixa
compatível com o observado antes da sobreposição (4–6/40 = 10%–15%).

**Estudo anterior de seleção de parâmetros (50 quadros espaçados: 1, 26, ..., 1226, sem
sobreposição).** Usado originalmente para escolher ladrilhos 640, limiar 0,4 e filtro de
tamanho (42 quadros com bola visível e 8 incertos; avaliação de um único avaliador sobre
os candidatos dos detectores, acerto = a 15 px da bola; ajustado a esta amostra):

| Configuração (conf) | acertos /42 | caixas erradas | s/quadro (mediana) |
|---|---|---|---|
| `yolo26n` 1280 (0,15) | 8 | 18 | 0,3 |
| detector de futebol, classe bola, 1280 (0,15) | 19 | 1 | 4,7 |
| bola dedicada, quadro inteiro 1280 (0,15) | 32 | 4 | 4,3 |
| bola dedicada, quadro inteiro 1920 (0,15) | 36 | 6 | 9,1 |
| bola dedicada, ladrilhos 640 (0,15) | 39 | 2 | 13,5 |
| **bola dedicada, ladrilhos 640, caixa ≤ 17 px (0,4)** | **39** | **1** | 13,5 |

**Taxa aceitável:** a meta de emissão (≥ 60%) foi atingida em todo o clipe na mesma base
comparada ao baseline (`83,0%`, IC 95% `78,5%–86,8%`, contra `25,0%` do baseline na mesma
amostra de 312 quadros e `23,9%` no censo completo). Ainda há ~8%–13% de emissões em
chuteiras, marca do pênalti ou bolas fora do campo; não se deve anunciar métricas de posse
sem o filtro de campo da TA-108 e a integração ponta a ponta da TA-63.

### Limitações

- Custo: ~10–11 s/quadro em CPU em processo único com 8 ladrilhos sobrepostos (contra
  ~0,2–0,3 s do `yolo26n`); o clipe inteiro leva horas sem GPU. O custo extra é só do
  modelo de bola; o dos jogadores é separado.
- A ligação do detector dedicado de bola ao filtro de campo da TA-108 já está
  conectada na CLI e na API de `track_video.py` via `--calibration` (gancho
  `ball_candidate_filter`, rodando antes da escolha); a integração da trilha
  dedicada ao JSON contratual final (`entities` em `exporter.py`) está em
  [Pipeline ponta a ponta (TA-63)](#pipeline-ponta-a-ponta-ta-63).
- Sem `--calibration` (TA-108) nem `ball_candidate_filter` externo, `track_video`
  escolhe o maior escore que passa na `FrameMask`, podendo selecionar uma bola
  reserva fora das linhas; com `--calibration`, o filtro de campo atua antes da
  escolha sobre todos os candidatos e omite a bola em quadros sem calibração.
  Chuteiras brancas, marca do pênalti e jogadores caídos com caixa ≤ 17 px
  continuam podendo gerar falsos positivos dentro do campo.
- Bola atrás de jogador ou muito borrada não é detectada; é exatamente o caso omitido.
- Tamanho máximo de caixa depende da distância da câmera; para outro enquadramento
  ajuste `ball_max_box_ratio`.
- Taxa não foi medida com o modelo de jogadores v9 em conjunto no clipe inteiro; o
  `track_video` roda os dois modelos em sequência por quadro.

## Calibração do campo (TA-58)

A calibração converte pixels da imagem para o sistema de coordenadas de
105 × 68 metros consumido pelo núcleo Java. A origem é o canto superior esquerdo
do campo visto pela câmera principal; x cresce para a direita e y para baixo.

Escolha de seis a oito referências visíveis e bem distribuídas pelo campo
(qualidade A sempre que possível) e execute:

```bash
python src/calibrate_click.py frame.jpg \
  --output output/calibration-keyframe-001.json \
  --frame-index 1
```

Sem `--points`, a ferramenta lista todas as referências disponíveis. Informe os
nomes escolhidos e clique em cada posição na ordem solicitada. Pressione `U`
para desfazer, `Esc` para cancelar ou `Enter` após capturar todos os pontos.

O JSON gerado registra o frame de origem, pontos clicados em pixels, posições
oficiais em metros, matriz de transformação, inliers do RANSAC e erro por ponto.
Uma imagem de sobreposição também é criada ao lado do JSON. Sempre a inspecione:
linhas laterais, meio-campo, áreas, círculo central e o marcador vermelho
`(0,0)` devem coincidir com o campo fotografado. Essa conferência detecta uma
calibração espelhada que testes baseados apenas em distância não detectam.

Refaça qualquer ponto cujo erro seja muito maior que os demais. O limite padrão
do RANSAC é 1,25 metro (`DEFAULT_RANSAC_THRESHOLD_METRES`). Quatro pontos são o mínimo matemático, mas o fluxo normal
exige de seis a oito; `--allow-four` é reservado para frames sem referências
adicionais confiáveis.

Nas detecções, transforme o centro inferior da caixa (os pés do jogador), nunca
o centro da caixa:

```python
from calibration import bbox_foot_to_metre, load_calibration

calibration = load_calibration("output/calibration-keyframe-001.json")
x_m, y_m = bbox_foot_to_metre(calibration.matrix, x1, y1, x2, y2)
```

### Extração de quadros-chave e calibração em lote (TA-121)

Para calibrar um clipe com câmera em movimento sem instalar PyTorch, use um ambiente virtual mínimo **fora do repositório**, apenas com NumPy e o `opencv-python` completo (com suporte a janelas — **não** use `opencv-python-headless`, que não abre janelas interativas).

#### 1. Criar o ambiente mínimo no Windows PowerShell

```powershell
$venv = "$env:USERPROFILE\.taticanalytics-venv-calib"
py -3.12 -m venv $venv
& "$venv\Scripts\python.exe" -m pip install --upgrade pip
& "$venv\Scripts\python.exe" -m pip install numpy==2.4.6 opencv-python==4.14.0.94
```

#### 2. Extrair os quadros-chave (fora do Git)

Abra o PowerShell na pasta `cv_pipeline` do repositório principal (após o merge e atualização da `main`) e extraia os quadros do clipe. Por padrão, o comando escolhe cerca de **12 quadros espaçados** do início ao fim e grava tudo em `C:\Users\<usuario>\.taticanalytics\calibration\<nome-do-clipe>\` (`frames/`, `mapa_pontos_campo.png` e `manifest.json`), sempre fora do Git:

```powershell
cd C:\Users\josee\Documents\MyProjects\TaticAnalytics\cv_pipeline
$python = "$env:USERPROFILE\.taticanalytics-venv-calib\Scripts\python.exe"
$clip = "$env:USERPROFILE\Downloads\teste_partida.mp4"
& $python src/keyframes.py extract --video $clip
```

Opções úteis de seleção (use apenas uma por vez):

- `--count 12`: quantidade de quadros espaçados (padrão).
- `--interval 100`: extrai 1 quadro a cada 100 quadros (a partir do quadro 1).
- `--frames 1,120,450,1248`: índices 1-based escolhidos manualmente.
- `--output "C:\caminho\personalizado"`: altera a pasta de saída padrão.
- `--force`: recria um manifesto já existente **após confirmação explícita (`sim`) e backup automático** do manifesto e das calibrações anteriores em `backups/` (por padrão, o comando recusa sobrescrever).

#### 3. Calibrar os quadros pendentes por cliques

A partir da pasta `cv_pipeline` do repositório principal (nunca dependa de um worktree temporário), inicie ou retome a sessão apontando para a pasta do clipe ou para o `manifest.json`:

```powershell
cd C:\Users\josee\Documents\MyProjects\TaticAnalytics\cv_pipeline
$python = "$env:USERPROFILE\.taticanalytics-venv-calib\Scripts\python.exe"
$pasta = "$env:USERPROFILE\.taticanalytics\calibration\teste_partida"
& $python src/keyframes.py calibrate $pasta
```

Como a sessão funciona em cada quadro:

1. **Escolha dos pontos com quadro e mapa abertos ao vivo**: ao iniciar o quadro, duas janelas DPI-aware abrem lado a lado — **o quadro atual** (com zoom pela roda do mouse ou `+`/`-`, arrastar com o botão direito e `0` para 100%) e **o mapa numerado dos 39 pontos** — e permanecem abertas enquanto você digita no terminal de **6 a 8 números** (recomendado: **`1, 5, 8, 9, 13, 14, 21, 22`**; quando `1` e `14` estiverem fora do quadro, como no frame 228, use **`5, 6, 8, 9, 13, 21, 22`**) ou nomes canônicos, separados por vírgula ou espaço.
   - `Enter` (em branco) **reaproveita a seleção do quadro anterior** — confira no quadro aberto se todos esses pontos ainda aparecem antes de apertar `Enter` (por exemplo, nos quadros finais em que o ponto `6` fica sob o ícone do gravador, não reaproveite uma seleção com `6`).
   - `l` mostra o desenho ASCII e a lista numerada completa em português; `m` reabre o mapa; `v` reabre o quadro; `p` pula o quadro; `s` sai salvando tudo.
   - Pontos alinhados ou concentrados demais no campo já são recusados antes mesmo de clicar.
2. **Cliques no quadro com zoom**: clique na ordem indicada no topo da janela (as coordenadas são convertidas para os pixels originais em 1080p mesmo com zoom ou redimensionamento).
   - **Zoom e enquadramento**: roda do mouse ou `+`/`-` dão zoom na posição do cursor; arraste com o botão direito (ou do meio) para mover a área ampliada; `0` volta para 100%.
   - **Atalhos**: `U` desfaz o último clique; `R` limpa os cliques do quadro atual; `C` volta para trocar os pontos escolhidos (se não vê o ponto no quadro, aperte `C`); `P` pede confirmação para pular o quadro; `Esc` pede confirmação se já houver cliques no quadro atual e sai sem perder quadros já salvos; `Enter` calcula a homografia quando todos os pontos estiverem marcados.
3. **Conferência da sobreposição, orientação e erro**: o terminal imprime o erro de cada ponto em metros (RMSE, máximo e inliers) e a janela de revisão (também com zoom) exibe as linhas amarelas projetadas sobre o campo, o marcador vermelho `(0,0)` e os rótulos (`#número nome`) de cada clique (pontos discrepantes aparecem destacados em laranja-avermelhado).
   - A ferramenta **bloqueia o aceite automaticamente** se a calibração falhar em qualquer critério: RMSE acima de `1,0 m`, menos de 4 inliers, **qualquer ponto discrepante** — marcado como `OUTLIER` pelo RANSAC (padrão `--ransac-threshold 1.25`, ajustado para 1,25 m por causa do erro maior em metros nos pontos distantes da câmera), com erro individual acima de `1,25 m` (`--max-point-error`), ou (com 7–8 pontos) com erro de exclusão um-por-vez (*leave-one-out*) acima de `3,0 m` (`--max-loo-error`) para capturar erros escondidos —, **orientação espelhada ou invertida** (topo/base, esquerda/direita ou 180° inconsistente com a origem `(0,0)` no canto superior esquerdo), ou **pontos quase alinhados/agrupados** (no campo ou na imagem). Quando há ponto discrepante, a mensagem indica o número e o nome do ponto, o erro medido e orienta refazer os cliques com `R` ou pular o quadro com `P` (também é possível marcar como rejeitado com `J` ou sair com `Esc`).
   - Se for aprovada nos critérios automáticos, confira visualmente as linhas amarelas, os rótulos dos cliques e o marcador `(0,0)` e pressione `Enter` para confirmar e salvar (`feito`), `R` para refazer ou `J` para rejeitar.

O manifesto e os JSONs de calibração são salvos de forma atômica após cada quadro (`Ctrl+C` ou `Esc` preservam todo o trabalho salvo). Ao usar `--frames` em quadros já marcados como `feito`, a ferramenta pede confirmação (`sim`), cria backup automático em `backups/` antes de sobrescrever ou rejeitar e preserva a calibração anterior se você apertar `P`. Para conferir o andamento ou revisar quadros específicos:

```powershell
cd C:\Users\josee\Documents\MyProjects\TaticAnalytics\cv_pipeline
$python = "$env:USERPROFILE\.taticanalytics-venv-calib\Scripts\python.exe"
$pasta = "$env:USERPROFILE\.taticanalytics\calibration\teste_partida"
& $python src/keyframes.py status $pasta
& $python src/keyframes.py calibrate $pasta --include-skipped --include-rejected
& $python src/keyframes.py calibrate $pasta --frames 1,114
```

#### 4. Dicas para escolher bons pontos

- **Prefira 8 pontos espalhados em linhas diferentes**: o conjunto recomendado para o clipe principal é **`1, 5, 8, 9, 13, 14, 21, 22`** (3 linhas distintas, maior redundância contra cliques errados e verificação *leave-one-out* ativa). Quando `1` e `14` saírem do quadro (ex.: frame 228), use **`5, 6, 8, 9, 13, 21, 22`**. Evite conjuntos de 6 pontos com 4 deles sobre a mesma reta e apenas 2 fora dela (como `5, 6, 13, 14, 21, 22`), pois um clique errado nos 2 pontos isolados pode distorcer o campo sem gerar resíduo alto.
- **Prefira qualidade A** (pontos em amarelo no `mapa_pontos_campo.png`): cantos de escanteio, quinas das áreas grande e pequena, encontro da linha do meio-campo com as laterais (`5`, `6`) e com o círculo central (`8`, `9`) e encontros da meia-lua com a grande área (`21`, `22`, `35`, `36`). Evite os pontos de qualidade C (`10`, `11`) sempre que houver alternativas.
- **Evite `--allow-four`**: com apenas 4 pontos o RMSE é matematicamente sempre `0` e não detecta cliques errados. Use sempre de **6 a 8 pontos** (ou pule o quadro com `P`).
- **Distribua os pontos em X e em Y**: combine pontos próximos à lateral superior e à lateral inferior, espalhados da esquerda para a direita da imagem. Nunca escolha pontos quase em linha reta (por exemplo, todos sobre a linha do meio-campo) nem agrupados apenas na pequena área.
- **Use zoom para clicar no centro exato da interseção no gramado**: para traves (`24`, `25`, `38`, `39`), clique na base do poste sobre a linha de gol, não no travessão.
- **Pule quadros ruins**: se o quadro estiver muito borrado por movimento rápido ou sem 6 referências nítidas, pressione `P` para marcar como `pulado` (retomável depois com `--include-skipped`).
- **Sempre valide o visual**: confira o alinhamento das linhas amarelas, os rótulos `#número nome` sobre cada ponto clicado e a posição do marcador `(0,0)` antes de pressionar `Enter`.

## Calibração com a câmera em movimento (TA-109)

`src/camera_motion.py` leva a calibração dos quadros-chave (TA-121) a todos os
quadros. Para cada quadro, casa o cenário fixo (ORB + RANSAC) com os
quadros-chave anterior e seguinte, compõe `M_ref · inv(H_rc)` e mistura as duas
estimativas linearmente no tempo. A distorção de lente (um termo radial `k1`) é
estimada pelas correspondências entre quadros-chave, sem usar cliques, e pode ser
fixada em `camera_motion.lens_k1`. Jogadores (blobs sobre o gramado), painéis de
LED dos quadros-chave e a interface do gravador ficam fora das correspondências.

```powershell
python src/camera_motion.py --video <clipe.mp4> `
  --calibration "$env:USERPROFILE\.taticanalytics\calibration\teste_partida" `
  --roi 100,58,1820,1022 --ignore 1510,955,1800,1035 --ignore 1795,860,1824,940
```

`--roi` e `--ignore` acima valem para a gravação `teste_partida.mp4`. A saída vai
para `~/.taticanalytics/camera_motion/<clipe>/` (fora do Git): `verification.mp4`
(linhas do campo e marcador `(0,0)`) e `camera_calibration.json` (matriz,
correspondências e motivo por quadro, resumo e deriva). As matrizes valem para
pixels **sem distorção**: leia com `load_camera_calibration(json, video)`, que
recusa outro vídeo (SHA-256) quando ele é informado, e use `entities_to_metre()`,
que devolve lista vazia nos quadros sem calibração. Os índices de quadro começam
em 1; um índice fora do clipe gera erro.

Um quadro fica sem calibração quando:

- nenhum quadro-chave tem correspondências suficientes;
- os dois discordam, nos pontos do campo visíveis no quadro, em mais de 2 m na
  mediana ou 4 m no pior ponto (em geral um canto), ou não se sobrepõem no campo;
- só um quadro-chave serve e ele está a mais de 150 quadros ou tem menos de 100
  inliers.

Quando um dos lados falha no meio de um trecho misturado, a correção da mistura
dos quadros vizinhos é desfeita aos poucos, em 25 quadros, sem salto. Os limites
ficam em `camera_motion` na configuração. Uma fonte única não tem segunda opinião:
um quadro-chave clicado errado, mas com boas correspondências, passa dentro
desses limites.

### Medição da sessão TA-109 em `teste_partida.mp4`

Comando usado (clipe canônico da TA-118, com os 12 quadros-chave calibrados em
`~/.taticanalytics/calibration/teste_partida` e as máscaras do gravador; adicione
`--no-video` se quiser gerar apenas o relatório JSON):

```powershell
python src/camera_motion.py --video "$env:USERPROFILE\Downloads\teste_partida.mp4" `
  --calibration "$env:USERPROFILE\.taticanalytics\calibration\teste_partida" `
  --roi 100,58,1820,1022 --ignore 1510,955,1800,1035 --ignore 1795,860,1824,940
```

O procedimento completo de sessão e aceite está em
[TA-109: sessão e aceite](docs/research/camera-motion-ta109.md). Nessa execução, a
lente automática estimou `k1 = −0,03` (`spatial_cross_validation`: 15 pares,
52/60 partições melhoradas, ganho de 0,834 pixel² / 21,8%).

Deriva em quadros calibrados à mão e retirados do conjunto (meta: mediana ≤ 1 m,
máximo ≤ 2 m), nos pontos clicados e em todos os pontos de referência visíveis.
O quadro retirado não entra na estimativa de `k1` nem usa a própria calibração
na detecção:

| Quadros retirados | Cliques: mediana / média / máx. | Visíveis: mediana / média / máx. |
|---|---|---|
| Um de cada vez | 0,185 / 0,197 / 0,544 m (91 pts) | 0,104 / 0,138 / 0,817 m (228 pts) |
| Alternados (posições pares) | 0,185 / 0,192 / 0,539 m (46 pts) | 0,106 / 0,137 / 1,047 m (116 pts) |
| Alternados (posições ímpares) | 0,219 / 0,218 / 0,703 m (45 pts) | 0,145 / 0,170 / 0,885 m (114 pts) |

Dos 1.248 quadros, **1.240** foram calibrados e **8** foram descartados pela
verificação temporal (`[26, 27, 124, 125, 139, 140, 1079, 1106]`; nenhum
quadro-chave foi descartado). O deslocamento aparente do gramado entre quadros
consecutivos (diagnóstico antes da rejeição) teve mediana `0,026 m`, p99
`0,139 m` e máximo `0,288 m` (quadros 1106–1107); nenhuma transição acima de
`max_continuity_metres` (0,20 m) sobrevive após a rejeição. A validação com
cliques independentes (`--validation`) ficou pendente nessa sessão. A seção TA-59
registra uma avaliação posterior com cliques humanos e identifica o arquivo de
calibração usado nela.

### Limitações

- Todos os cliques estão da linha do meio para a esquerda. O lado direito é
  extrapolação, sem medição de deriva reproduzível; confira-o no
  `verification.mp4`.
- O primeiro e o último quadro-chave são medidos por extrapolação de um lado só.
- A lateral inferior é a linha com maior folga (cerca de 0,4 m).
- Ruído pontual do estimador com a câmera parada (como o pico no quadro 1106,
  com salto de 0,288 m para 1107) criaria velocidades falsas para jogadores
  parados. A verificação temporal descarta apenas o trecho ruim quando dois
  trechos limpos corroborados concordam na ponte dentro de
  `max_continuity_metres` (0,20 m por padrão), como nos picos isolados dos
  quadros 1079 e 1106, e descarta de forma conservadora (ambas as pontas não
  manuais e ilhas curtas não corroboradas) em degraus reais, empates simétricos
  ou rajadas de saltos repetidos (como em 26–27, 124–125 e 139–140), sem
  preencher a lacuna e sem nunca anular um quadro-chave calibrado à mão. A
  suavização das trajetórias permanece na TA-64.
- Lente automática com apenas dois quadros-chave (um único par qualificado) é
  menos robusta do que com três ou mais quadros-chave: todas as quatro partições
  espaciais vêm do mesmo par de imagens. Embora exija melhoria em 4/4 partições
  e emita aviso no `stderr`, pares individuais de `teste_partida.mp4` variam
  entre `k1 = −0,04` e `−0,05` (`[341, 454]`, `[568, 681]`, `[795, 908]`) frente
  a `−0,03` com os 12 quadros-chave, enquanto pares com pouco movimento ou baixa
  sobreposição ficam inconclusivos (`k1 = 0`). Prefira ao menos três
  quadros-chave com movimento de câmera ou fixe `camera_motion.lens_k1`.
- Obstrução parcial pode passar: num teste forçado com as 450 linhas de cima
  pretas (quadro 625), o quadro foi aceito com desvio mediano de 0,42 m e máximo
  de 1,86 m em relação ao quadro íntegro.
- O comando ponta a ponta (`src/pipeline.py`, TA-63) consome este módulo para
  gerar o `tracking.json`; o `exporter.py` isolado continua recebendo coordenadas
  já convertidas em metros.

### Verificações e validação independente

A estimação automática da lente compara o erro reprojetado em pixels originais
em correspondências separadas das usadas para ajustar cada homografia. Uma
grade 4×4 define quatro partições espaciais determinísticas; em cada rodada,
três partições ajustam a homografia e a restante avalia o candidato. A divisão
é feita antes da busca e é igual para todos os valores de `k1`.

Exige pelo menos um par completo (quatro partições espaciais, permitindo
estimar também com dois quadros-chave), com deslocamento mediano de 1% da
diagonal, no mínimo 30 correspondências de ajuste e 10 de avaliação em cada
partição. Um par sem as quatro partições válidas é descartado. O erro agregado
é ponderado pela quantidade de pontos avaliados. O melhor candidato precisa
melhorar esse erro quadrático médio limitado em pelo menos **0,05 pixel² e 5%**
em relação a `k1=0`, com melhoria em pelo menos **75% das partições** (ou
**100% — 4/4 partições — quando há apenas um par qualificado**, caso em que o
módulo também emite aviso de menor robustez no `stderr`).
Um mínimo na extremidade da busca
(`−0,12` ou `+0,12`) é inconclusivo. Também são inconclusivos mínimos com
candidatos praticamente empatados: tolerância de `max(0,01 pixel², 1% do melhor
erro)` abrangendo uma faixa de `k1` maior que 0,04.

Quando esses critérios não são atendidos, o módulo usa **`k1=0` como hipótese**,
emite um aviso e registra motivo, candidato, erros, ganhos absoluto/relativo e
quantidade de partições que melhoraram em `lens_estimation`,
separado do objeto `lens` usado para recarregar as matrizes. Isso não comprova
ausência de distorção: o aceite continua dependendo de cliques independentes.
Um `camera_motion.lens_k1` explícito é respeitado, sem estimação automática.
`score_method=spatial_cross_validation` identifica as métricas novas; valores
explícitos não recebem esse método. Essa avaliação das correspondências não
utiliza cliques de validação e não mede a precisão em metros.

Antes de qualquer escrita, os destinos reais `verification.mp4` e
`camera_calibration.json` são comparados com o vídeo de entrada, com os
arquivos das pastas de calibração e validação, com `--config` e entre si.
Colisões por caminho equivalente, link simbólico ou hard link são rejeitadas.
`--no-video` verifica apenas o relatório, pois o vídeo de conferência não será
escrito. A função que abre o gravador também protege os arquivos em chamadas
diretas.

Correspondências precisam ser únicas no destino e ter pelo menos 25% de
inliers, com cobertura geométrica nos dois quadros. Depois da mistura e do
desvanecimento, a continuidade é medida compensando o movimento da câmera.
O resgate de vizinhos ocorre apenas em picos isolados flanqueados por trechos
limpos corroborados (ou ancorados em quadros-chave manuais) que concordam na
ponte dentro de `max_continuity_metres`; em degraus reais, empates simétricos
ou rajadas de saltos repetidos, ambas as pontas não manuais e ilhas curtas não
corroboradas ficam sem matriz. Quadros-chave calibrados à mão nunca são
anulados. Os testes usam as estimativas originais, sem propagar rejeições pelo
vídeo. Uma fonte única propagada precisa de ao menos uma comparação temporal
mensurável. A correção da mistura não atravessa lacunas sem calibração.
Platôs de calibração incorreta com 10 quadros ou mais, ou no início ou no fim
do clipe, ainda podem manter quadros com matrizes incorretas após a verificação
temporal.

O parâmetro `--validation <pasta-TA-121>` valida o manifesto, o hash do vídeo,
a ausência de sobreposição com os quadros-chave e a integridade dos arquivos
logo no início (antes do processamento do vídeo) e mede os cliques de quadros
separados contra as matrizes finais. Esses quadros não entram na estimativa da
lente nem nas referências. Um quadro de validação não pode também ser uma
referência; os dois manifestos precisam pertencer ao mesmo vídeo. Todos os
cliques são avaliados, incluindo os rejeitados pelo ajuste da própria imagem de
validação. Cliques pendentes ou quadros inválidos impedem
`meets_error_targets=true`.

`camera_calibration.json` mantém a interface anterior e acrescenta configuração,
máscaras, metadados, validação independente e intervalos inválidos para revisão.
Os erros de continuidade incluem transições rejeitadas e valores zero; `null`
significa ausência de medição. As métricas `drift.*.visible` são comparações
contra uma matriz ajustada aos cliques do quadro retirado, sem constituir novas
marcações independentes. O cumprimento das metas numéricas ainda precisa ser
complementado pela inspeção visual do vídeo.

## Filtragem de detecções fora do campo (TA-108)

`src/pitch_filter.py` descarta detecções fora das linhas do campo usando a
calibração por quadro gerada pela TA-109 (`camera_motion.load_camera_calibration`,
cujas matrizes valem para pixels **sem distorção** após `lens.undistort`) e a
margem configurável `pitch.margin_metres` (`src/config.py` e
`configs/pipeline.default.json`).

**Regras aplicadas:**

- **Âncora, limites da imagem e projeção:** pessoas (`person`, `player`,
  `goalkeeper`, `referee`) usam o ponto dos pés `((x1 + x2) / 2, y2)`; bolas
  (`ball`, `sports ball`) usam o centro da caixa `((x1 + x2) / 2, (y1 + y2) / 2)`.
  Qualquer âncora fora dos limites da imagem calibrada
  `[0, lens.width] × [0, lens.height]` é rejeitada inclusive em chamadas diretas
  à API e sob `ball_policy="keep_in_frame"`. Cada âncora válida passa por
  `calibration.lens.undistort` antes da homografia do quadro. Pontos sobre ou
  acima da linha do horizonte (profundidade projetiva com sinal oposto ao do
  plano do gramado) são descartados como fora do campo para impedir que
  torcedores na arquibancada projetem de volta para dentro de `[0, 105] × [0, 68]`.
- **Ordem no pipeline (pré-tracker e pré-seleção de bola):** em `track_video.py`
  e `team_classifier.py`, detectores Ultralytics recebem um gancho no início de
  `on_predict_postprocess_end` que remove detecções fora do campo e esvazia
  quadros sem calibração **antes** da associação do
  BoT-SORT/ByteTrack e antes do ajuste de cores/classificação de times. Quadros
  em que o gancho não dispara usam o fallback em `extract_tracks`. O resumo
  passa de `stage = "post_tracker"` para `stage = "pre_tracker"` no primeiro
  disparo, inclusive se o quadro tem zero detecções. O gancho depende do
  Ultralytics `8.4.163`, fixado em `requirements.txt`. Ao atualizar a versão,
  meça novamente o comportamento com zero detecções e com ReID ativado.
  Para a bola dedicada (TA-56), o filtro usa
  `ball_candidate_filter(frame_index, candidate)` na ordem:
  **detectar → filtrar todos os candidatos pelo campo → escolher o maior
  escore restante → registrar com id fixo `0`**.
- **Margem, limitação (*clamp*) e compatibilidade com a exportação:** o filtro
  aceita `-m ≤ x ≤ 105 + m` e `-m ≤ y ≤ 68 + m`, com padrão **`pitch.margin_metres
  = 1.0`** (mais estrito e ajustável via configuração ou `--pitch-margin`).
  Coordenadas dentro da margem mas fora de `[0, 105] × [0, 68]` são limitadas
  (*clamp*) aos limites do campo antes da exportação (`clamp_to_pitch` /
  `tracks_to_frame_observation`). O filtro decide apenas se a detecção pertence
  ao campo; não classifica jogador vs árbitro. Para não quebrar chamadores
  existentes de exportação (que aceitam árbitros assistentes até `2,0 m`, como no
  `MatchConstants.COORDINATE_MARGIN` do Java), `exporter.py` e `export_rules.py`
  mantêm `DEFAULT_CLAMP_TOLERANCE_METRES = 2.0` quando invocados sem sobrescrever
  a tolerância.
- **Quadros sem calibração:** quando `calibration.matrices[frame_index]` é
  `None`, todas as entidades do quadro — pessoas **e bola** — são omitidas e
  contadas em `omitted_uncalibrated` e `uncalibrated_frames`. Nenhuma matriz de
  quadro vizinho é reaproveitada, e quadros sem calibração não consomem a janela
  de ajuste do `TeamClassifier`.
- **Bola no ar (`ball_policy`):** uma bola alta próxima à lateral distante ou às
  linhas de fundo projeta pelo plano do solo *para longe da câmera* (podendo
  cair fora de `[-m, 105 + m] × [-m, 68 + m]`). A política padrão é
  `ground_margin` (aplica a mesma margem `m` à bola), porque (1) remove falsos
  positivos de bola em coletes de fiscais e placas de LED fora do campo e
  (2) evita posições incorretas na projeção pelo solo. Para rastreamento de bola
  alta em espaço de pixel, o módulo oferece `ball_policy="keep_in_frame"`
  (`--ball-policy keep_in_frame` na CLI), que preserva detecções de bola **dentro
  da imagem** em quadros calibrados sem gerar posição métrica limitada, mantendo
  a omissão total em quadros sem calibração e na exportação.

### Uso integrado ao tracking e à classificação de times

```powershell
python src/track_video.py `
  --video "$env:USERPROFILE\Downloads\teste_partida.mp4" `
  --model "$env:USERPROFILE\.taticanalytics\models\yolo26n.pt" `
  --ball-model "$env:USERPROFILE\.taticanalytics\models\football-ball-detection-v2.pt" `
  --config configs/pipeline.default.json `
  --calibration "$env:USERPROFILE\.taticanalytics\camera_motion\teste_partida\camera_calibration.json" `
  --output output/tracked-filtered.mp4 `
  --summary-json output/tracked-filtered-summary.json
```

O mesmo filtro pré-tracker também está disponível em `src/team_classifier.py`
com `--calibration`, `--pitch-margin` e `--ball-policy`:

```powershell
python src/team_classifier.py `
  --video "$env:USERPROFILE\Downloads\teste_partida.mp4" `
  --model "$env:USERPROFILE\.taticanalytics\models\yolo26n.pt" `
  --config configs/pipeline.default.json `
  --calibration "$env:USERPROFILE\.taticanalytics\camera_motion\teste_partida\camera_calibration.json" `
  --output output/teams-filtered.mp4 `
  --summary-json output/teams-filtered-summary.json
```

Use `--pitch-margin <metros>` para sobrescrever `pitch.margin_metres` (por
exemplo, `--pitch-margin 2.0` para priorizar cobertura de bandeirinhas) e
`--ball-policy keep_in_frame` para manter candidatos de bola dentro da imagem
fora da margem em quadros calibrados. O resumo final (texto e JSON em
`pitch_filter`) registra estágio (`pre_tracker` ou `post_tracker`), detecções
totais, mantidas, limitadas (*clamped*), descartadas fora do campo (por classe),
omitidas por falta de calibração, quadros sem calibração e a margem usada.

### Medição de margens e escolha do padrão em `teste_partida.mp4`

Medido em 09/12/2026 nos 1.248 quadros de `teste_partida.mp4` com a calibração
da TA-109 (`k1 = -0,03`, 1.240 quadros calibrados e 8 sem calibração:
`[26, 27, 124, 125, 139, 140, 1079, 1106]`) sobre todas as `25.277` observações
brutas do BoT-SORT com `yolo26n.pt` (`183` omitidas nos 8 quadros sem
calibração). Todas as `20` trilhas únicas de pessoa que apareceram na faixa
`(0, 2,0] m` foram inspecionadas visualmente para separar jogadores em linha,
árbitros assistentes e falsos positivos fora do campo (fiscais, equipe técnica,
banco):

| Margem | Mantidas | Descartadas fora | FP pessoa fora (`0 < d ≤ m`) | FP bola fora (`0 < d ≤ m`) | Jogadores cortados | Árb. assist. cortados | Árb. assist. mantidos |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `0,0 m` | 19.554 | 5.540 | 0 | 0 | 149 | 547 | 0 |
| `0,5 m` | 19.700 | 5.394 | 0 | 0 | 17 | 533 | 14 |
| **`1,0 m`** | **20.049** | **5.045** | **0** | **0** | **0** | **201** | **346** |
| `1,5 m` | 20.194 | 4.900 | 11 | 0 | 0 | 67 | 480 |
| `2,0 m` | 20.349 | 4.745 | 106 | 13 | 0 | 20 | 527 |

- **Padrão escolhido: `pitch.margin_metres = 1.0`** (em `src/config.py` e
  `configs/pipeline.default.json`; `exporter.py` preserva `2,0 m` como padrão
  isolado). Com `2,0 m`, `106` observações de equipe técnica/segurança fora da
  lateral próxima (`#776`, `#1409`, `#1526`) e `13` falsos positivos de bola em
  coletes amarelos (`B#951`, `B#1026`) vazam para o campo; na amostra uniforme de
  `312` quadros com o detector dedicado `football-ball-detection-v2.pt`, `2`
  falsos positivos estáticos junto à placa de LED (`quadro 721` a `y = -1,95 m` e
  `quadro 1113` a `y = -1,99 m`) também passavam com `2,0 m` e foram descartados
  com `1,0 m`. Com `0,5 m`, `17` observações de jogador legítimo sobre a linha
  lateral (`#1`, onde a folga da calibração na lateral inferior chega a
  ~`0,4 m`) eram descartadas. Com `1,0 m`, **nenhum jogador legítimo é cortado e
  os falsos positivos fora do campo caem a zero**, tornando desnecessário um
  filtro complementar por cor de gramado (HSV) neste estágio.
- **Efeito pré-tracker no `track_video.py` (`yolo26n.pt`, 1.248 quadros, `margin = 1,0 m`):**
  frente à linha de base sem filtro (`357` IDs únicos, `282` confirmados, mediana
  `21,0` e máx. `29` trilhas/quadro, `25.277` observações) e à versão anterior
  pós-tracker (`300` IDs únicos, `228` confirmados, `20.046` observações), a
  execução com filtro **pré-tracker** (`stage = "pre_tracker"`) avaliou `43.005`
  detecções brutas (`conf ≥ 0,10`) antes do BoT-SORT — mantendo `26.357` (`1.098`
  limitadas ao campo), descartando `16.356` fora do campo (`15.606` `person` e
  `750` `sports ball`) e omitindo `292` nos `8` quadros sem calibração — e gerou
  **`289` IDs únicos** (`288` `person`, `1` `sports ball` com id fixo `0`; `230`
  confirmados, `0` `mixed_class`, `0` `boxes.id None`), mediana **`17,0`** e
  máx. **`23`** trilhas/quadro, `19.865` observações (`396,75 s` em CPU,
  `317,9 ms/quadro`).
- **Efeito no `team_classifier.py` (`yolo26n.pt`, 300 quadros iniciais, `margin = 1,0 m`):**
  sem `--calibration`, o ajuste de 2-means usou `467` amostras em `30` quadros
  (`sep = 0,351`) e produziu `89` trilhas confirmadas de jogador (`T1 = 38`,
  `T2 = 51`); com `--calibration` (`stage = "pre_tracker"`), `3.894` caixas fora
  do campo (`3.534` `person`, `360` `sports ball`) e `220` em `6` quadros sem
  calibração foram removidas antes do tracker e do ajuste de cores, reduzindo o
  ajuste para `361` amostras internas em `30` quadros calibrados (`sep = 0,297`,
  eliminando `106` amostras externas = `22,7%`) e `78` trilhas confirmadas
  (`T1 = 29`, `T2 = 49`).
- **Bola dedicada TA-56 + filtro TA-108 (`football-ball-detection-v2.pt`, amostra
  uniforme 1 a cada 4 quadros: `1, 5, ..., 1245`, `n = 312`):**

  | Configuração | Quadros com bola (`/312`) | Candidatos mantidos (`/385`) | Descartados fora | Omitidos sem calib. | Recuperados via gancho pré-seleção |
  | --- | ---: | ---: | ---: | ---: | ---: |
  | Sem filtro (linha de base TA-56) | 259 (`83,0%`) | 385 | 0 | 0 | 0 |
  | `ground_margin`, `0,0 m` | 257 (`82,4%`) | 366 (0 clamped) | 18 | 1 | 5 |
  | `ground_margin`, `0,5 m` | 257 (`82,4%`) | 367 (1 clamped) | 17 | 1 | 4 |
  | **`ground_margin`, `1,0 m` (padrão)** | **257 (`82,4%`)** | **367 (1 clamped)** | **17** | **1** | **4** |
  | `ground_margin`, `1,5 m` | 257 (`82,4%`) | 367 (1 clamped) | 17 | 1 | 4 |
  | `ground_margin`, `2,0 m` | 257 (`82,4%`) | 369 (3 clamped) | 15 | 1 | 4 |
  | `keep_in_frame`, `1,0 m` | 258 (`82,7%`) | 384 (1 clamped) | 0 | 1 | 0 |

  Com `ground_margin` e `1,0 m`, nos **`4` quadros** `745`, `977`, `981` e `1109`
  o candidato de maior escore estava fora do campo (inclusive o falso positivo do
  quadro `745` a `y = -2,01 m`, `conf = 0,790`, apontado na TA-56) e foi rejeitado
  pelo gancho `ball_candidate_filter` antes da escolha, recuperando a bola real
  dentro do campo (`conf = 0,785`, `0,632`, `0,646` e `0,605`); no quadro `1121`
  o único candidato era externo (`y = -2,08 m`) e foi descartado. Com `0,0 m`, o
  candidato legítimo sobre a linha de fundo no quadro `861` (`x = -0,02 m`,
  `conf = 0,583`) era cortado; com `2,0 m`, `2` falsos positivos estáticos junto
  à placa de LED (`721` a `y = -1,95 m` e `1113` a `y = -1,99 m`) passavam no
  filtro. Na conferência explícita de todos os **`8` quadros sem calibração**
  (`[26, 27, 124, 125, 139, 140, 1079, 1106]`), `6/8` geraram candidatos brutos
  (`7` caixas) e **`0/8` emitiram bola** após o filtro (`7/7` omitidos como
  `uncalibrated_frame`).

### Limitações

- **Bola alta:** sob a política padrão `ground_margin`, bolas chutadas alto
  perto da lateral distante ou das linhas de fundo podem projetar além de `1,0 m`
  e ser descartadas naqueles quadros; isso não ocorreu na amostra uniforme de
  `312` quadros de `teste_partida.mp4`, mas pode ocorrer em lançamentos altos
  próximos às bordas (use `--ball-policy keep_in_frame` quando precisar manter
  o candidato em pixel).
- **Árbitros assistentes além de `1,0 m`:** `201` observações de bandeirinhas
  além de `1,0 m` (`181` em `(1,0; 2,0] m` e `20` acima de `2,0 m`) são
  descartadas pela margem padrão de `1,0 m`; ajuste `--pitch-margin` (ou
  `pitch.margin_metres`) para `1,5`–`2,0 m` quando priorizar cobertura de
  arbitragem ao custo dos falsos positivos medidos na tabela acima.
- **Dependência da qualidade da calibração:** a filtragem herda a precisão de
  cada quadro da TA-109 (folga ~`0,4 m` na lateral inferior e lado direito
  extrapolado em `teste_partida.mp4`).

## Validação da calibração por distâncias conhecidas (TA-59)

### Gravação Argentina–Argélia de 30 s: entrega complementar (09/12/2026)

A propagação opcional `ground_flow` usa fluxo óptico no gramado, referências
manuais nos dois sentidos e verificação temporal em pontos separados do ajuste.
Ative com `--config configs/camera.ground_flow.json`; `orb_keyframe` continua
sendo o padrão, inclusive para `teste_partida.mp4`.

O ensaio desta gravação atingiu **892/900 quadros válidos (99,11%)**, com 16
referências manuais. O aceite permanece **pendente**: 3 dos 6 quadros independentes
falharam nas metas por quadro, 1 das 9 distâncias excedeu 5% (5,594%) e há um pico
bruto de 41,52 km/h inconclusivo. As oito omissões continuam explícitas.
Isso não altera o resultado já documentado abaixo para o clipe canônico.

As tabelas de distância, deriva por quadro, procedência, limites e comandos estão
em [docs/research/ta59-ground-flow.md](docs/research/ta59-ground-flow.md). Os números consolidados
estão em [docs/research/ta59-ground-flow-results.json](docs/research/ta59-ground-flow-results.json).
`validate_calibration.py evaluate --annotations ... --require-session-pass`
salva os relatórios e retorna **2** quando os critérios da sessão falham; uma
mediana global boa não aprova quadros ou pares ruins. Sem essa opção, o
comportamento anterior de `evaluate` é preservado.


`src/validate_calibration.py` valida a calibração pixel → metro comparando distâncias
oficiais do campo (`105 × 68 m`, derivadas de `src/field_model.py`: raio do círculo
central `9,15 m` e diâmetro `18,30 m`, grande área `16,5 × 40,32 m`, pequena área
`5,5 × 18,32 m`, marca do pênalti a `11,0 m` do centro do gol, largura do gol `7,32 m`,
linha do meio `68,0 m`, laterais e linha de fundo) **exclusivamente em pontos que não
entraram no ajuste do quadro avaliado**. O script oferece dois subcomandos:

- `collect`: coletor interativo com zoom e mapa lado a lado (reaproveitando
  `calibrate_click.py`), sem exibir nenhuma projeção da calibração e aceitando qualquer
  quantidade de marcos visíveis (`>= 2`) por quadro, com salvamento atômico fora do Git.
  Exige `--calibration` para excluir pontos usados no ajuste e salva em pasta de validação.
- `evaluate`: avalia calibrações por quadro (`--calibration`), propagação no clipe
  (`--camera-calibration`), validação *leave-one-keyframe-out* (`--held-out-keyframes`),
  orientação contra espelhamento (Jacobiano + exportação opcional de sobreposições com
  `--overlay-dir`) e sanidade de velocidade de jogadores (`--tracks`). Pontos de
  tangência e suas distâncias têm métricas separadas e ficam fora do veredito.

```powershell
# 1. Coletar cliques independentes do usuário (fora do Git)
python src/validate_calibration.py collect `
  --video "$env:USERPROFILE\Downloads\teste_partida.mp4" `
  --calibration "$env:USERPROFILE\.taticanalytics\calibration\teste_partida" `
  --output "$env:USERPROFILE\.taticanalytics\validation\teste_partida" `
  --frames 57,284,568,738,1191

# 2. Avaliar distâncias conhecidas, deriva, espelhamento e velocidades
python src/validate_calibration.py evaluate `
  --calibration "$env:USERPROFILE\.taticanalytics\calibration\teste_partida" `
  --camera-calibration "$env:USERPROFILE\.taticanalytics\camera_motion\teste_partida\camera_calibration.json" `
  --validation "$env:USERPROFILE\.taticanalytics\validation\teste_partida" `
  --video "$env:USERPROFILE\Downloads\teste_partida.mp4" `
  --tracks "$env:USERPROFILE\.taticanalytics\outputs\ta108\raw_tracks_yolo26n.json" `
  --held-out-keyframes `
  --overlay-dir "$env:USERPROFILE\.taticanalytics\outputs\ta59\overlays" `
  --json-output "$env:USERPROFILE\.taticanalytics\outputs\ta59\report.json" `
  --markdown-output "$env:USERPROFILE\.taticanalytics\outputs\ta59\report.md"
```

### Resultados em `teste_partida.mp4` (meta de mediana ≤ 1,0 m e máximo ≤ 2,0 m)

O `evaluate` leu os 12 quadros-chave de `~/.taticanalytics/calibration/teste_partida` e
a versão local de `~/.taticanalytics/camera_motion/teste_partida/camera_calibration.json`
(schema 1, SHA-256 `fcd30f6f3e0a6ab08e924e840aff2d84f08d96a5fa22d6483dee95a1a6f556dc`).
Essa saída tem `k1 = −0,04`, matrizes para os **1.248/1.248 quadros** e nenhuma lacuna.

1. **Validação cruzada com os cliques dos 12 quadros-chave.** No
   *leave-one-keyframe-out*, cada quadro é retirado do ajuste e da estimação de
   `k1`. As 96 distâncias reutilizam os 91 cliques, que cobrem só nove tipos
   de ponto na metade esquerda e na linha do meio. O teste é conservador porque
   remove uma referência disponível na execução normal. Os quadros `1` e `1248`
   são extrapolados a partir de referências de um único lado no tempo.
   O *leave-one-out* e o *leave-pair-out* internos retiram, respectivamente,
   um ou dois cliques antes de reajustar a homografia bruta de cada quadro.
2. **Validação com 69 cliques humanos independentes** nos quadros
   `57, 284, 568, 738, 1191`, registrados em
   `~/.taticanalytics/validation/teste_partida/validation_points.json`.
   Os 14 cliques do quadro-chave `568` ficaram fora do ajuste desse quadro.
   As leituras anteriores por inspeção visual de recortes foram exploratórias.

| Avaliação | Distâncias (N / mediana / média / máx.) | Posições (N / mediana / média / máx.) |
| --- | ---: | ---: |
| Leave-one-keyframe-out | 96 / 0,219 / 0,224 / 0,688 m | 91 / 0,186 / 0,216 / 0,676 m |
| Validação cruzada interna (TA-58, homografia bruta) | 86 / 0,448 / 0,505 / 1,881 m | 91 / 0,387 / 0,398 / 1,107 m |
| Quadro `568`, homografia bruta | 10 / 0,290 / 0,357 / 1,087 m | 11 / 0,661 / 0,587 / 0,832 m |
| Quadro `568`, com correção de lente | 10 / 0,129 / 0,119 / 0,240 m | 11 / 0,109 / 0,142 / 0,442 m |
| Quadros `57, 284, 738, 1191`, com correção de lente | 63 / 0,202 / 0,268 / 1,424 m | 52 / 0,163 / 0,200 / 1,004 m |

Todos os agregados da tabela atingiram a meta. Com todos os cliques dos quatro
quadros intermediários, incluindo as tangências, as **68 distâncias** tiveram
mediana **0,190 m**, média **0,258 m** e máximo **1,424 m**. As **55 posições**
tiveram mediana **0,171 m**, média **0,206 m** e máximo **1,004 m**. No quadro
`568` com correção de lente, as **15 distâncias** tiveram mediana **0,055 m**,
média **0,091 m** e máximo **0,240 m**.

As tangências ficam fora do veredito porque o extremo aparente de uma curva em
pixels pode deslocar-se em relação ao ponto de referência no campo sob perspectiva.
Com correção de lente, o maior erro de posição dos seis cliques humanos de
tangência foi **1,10 m** (três no quadro `568`, três nos intermediários).
As distâncias com pelo menos uma tangência tiveram máximo de **0,095 m** no
quadro `568` e **0,262 m** nos intermediários (cinco medidas em cada recorte).

#### Erro por tipo de distância nos quadros intermediários

As tabelas usam os quatro quadros intermediários e excluem as tangências. O
`N` é pequeno por linha, algumas distâncias compartilham pontos e os números
descrevem apenas os recortes observados.

| Tipo de distância | N | Mediana | Média | Máximo | Erro relativo (med. / máx.) | Meta |
| --- | ---: | ---: | ---: | ---: | ---: | :---: |
| Círculo central | 12 | 0,355 m | 0,411 m | 1,100 m | 3,88% / 12,03% | Sim |
| Gol | 2 | 0,167 m | 0,167 m | 0,263 m | 2,28% / 3,59% | Sim |
| Grande área e meia-lua | 8 | 0,073 m | 0,130 m | 0,258 m | 0,47% / 2,01% | Sim |
| Pequena área | 9 | 0,061 m | 0,094 m | 0,211 m | 0,34% / 3,85% | Sim |
| Marca do pênalti | 2 | 0,043 m | 0,043 m | 0,070 m | 0,39% / 0,63% | Sim |
| Linha do meio-campo e segmentos | 17 | 0,324 m | 0,433 m | 1,424 m | 1,11% / 4,19% | Sim |
| Laterais, linha de fundo e referências cruzadas | 13 | 0,180 m | 0,177 m | 0,330 m | 0,55% / 1,62% | Sim |

#### Erro por região do campo e trecho do clipe nos quadros intermediários

| Recorte | Distâncias (N / mediana / média / máx.) | Posições (N / mediana / média / máx.) | Meta |
| --- | ---: | ---: | :---: |
| Longe da câmera (`y < 34 m`) | 32 / 0,219 / 0,278 / 1,024 m | 28 / 0,160 / 0,158 / 0,437 m | Sim |
| Faixa central (`y = 34 m`) | 2 / 0,043 / 0,043 / 0,070 m | 7 / 0,375 / 0,383 / 1,004 m | Sim |
| Perto da câmera (`y > 34 m`) | 12 / 0,414 / 0,520 / 1,424 m | 17 / 0,162 / 0,193 / 0,506 m | Sim |
| Transversal (cruza `y = 34 m`) | 17 / 0,065 / 0,100 / 0,400 m | — | Sim |
| Lado esquerdo (`x < 52,5 m`) | 32 / 0,074 / 0,126 / 0,325 m | 31 / 0,153 / 0,161 / 0,343 m | Sim |
| Linha do meio (`x = 52,5 m`) | 29 / 0,335 / 0,424 / 1,424 m | 19 / 0,171 / 0,252 / 1,004 m | Sim |
| Lado direito (`x > 52,5 m`, quadro `284`) | 2 / 0,294 / 0,294 / 0,330 m | 2 / 0,314 / 0,314 / 0,437 m | Sim |
| Início (`57, 284`) | 26 / 0,239 / 0,353 / 1,424 m | 21 / 0,164 / 0,219 / 1,004 m | Sim |
| Meio (`738`) | 20 / 0,212 / 0,232 / 0,704 m | 16 / 0,167 / 0,174 / 0,590 m | Sim |
| Fim (`1191`) | 17 / 0,130 / 0,181 / 0,538 m | 15 / 0,153 / 0,200 / 0,468 m | Sim |

Na direita, a amostra cobre somente a quina interna superior da grande área
e o encontro superior da meia-lua no quadro `284`. O restante dessa metade
permanece fora da cobertura empírica. Entre os quatro quadros intermediários,
os maiores erros ficaram no quadro `57`, da lateral inferior à marca central
(**1,424 m**) e no raio inferior do círculo central (**1,100 m**, ou **12,03%**).

#### Verificação de espelhamento e sanidade de velocidade

- A orientação pelo Jacobiano (`dx/du > 0`, `dy/dv > 0`, `det(J) > 0` e
  profundidade projetiva consistente) passou em **12/12** quadros-chave e
  **1.248/1.248** quadros do `camera_motion`. As sobreposições dos quadros
  `57, 568, 1191` mostraram a origem `(0,0)` no canto superior esquerdo do campo
  e as linhas amarelas na orientação esperada.
- Nas **129** trilhas de pessoas com pelo menos 30 quadros, a janela de **0,5 s**
  teve mediana **6,5 km/h**, p95 **17,5 km/h**, p99 **22,6 km/h** e máximo
  **36,5 km/h**. Dos **19.649** passos quadro a quadro, **384 (1,95%)** passaram
  de **40 km/h**. Cinco desses picos coincidiram com erro de continuidade da
  câmera de pelo menos **0,15 m**. Nos **1.247** pares consecutivos calibrados,
  a velocidade aparente do gramado teve mediana **2,63 km/h**, p99 **14,09 km/h**
  e máximo **35,26 km/h**.

## Testes

Os testes criam vídeos e dados sintéticos temporários; nenhum vídeo do projeto
é necessário:

```bash
python -m unittest discover -s tests -v
```

### Reproduzir o CI no Windows PowerShell

O job `python test (cv_pipeline)` roda nos PRs para `main` com a versão do
Python definida em `.python-version`. A partir de `cv_pipeline`, crie um ambiente
temporário com NumPy, OpenCV sem interface gráfica e Ruff. Essas dependências
bastam para rodar os testes sintéticos e as verificações do Ruff, sem instalar
PyTorch ou Ultralytics e sem baixar pesos.

```powershell
$version = (Get-Content .python-version).Trim()
$venv = Join-Path ([System.IO.Path]::GetTempPath()) ('cv-pipeline-ci-' + [guid]::NewGuid())
py "-$version" -m venv $venv
$python = Join-Path $venv 'Scripts\python.exe'
& $python -m pip install numpy==2.4.6 opencv-python-headless==4.14.0.94 ruff==0.16.9
& $python -m unittest discover -s tests -v
& $python -m ruff check src scripts tests
& $python -m ruff format --check src scripts tests
```

Antes de abrir um PR, execute sempre:

```bash
python scripts/check_environment.py
python -m unittest discover -s tests -v
ruff check src scripts tests
ruff format --check src scripts tests
python src/main.py --video "/caminho/para/trecho_mvp.mp4" --verify-frame-count
git status --short
```

O último comando não deve listar `.venv`, vídeos, pesos (`.pt`) nem arquivos de
`output/`. Apenas `output/.gitkeep` permanece no repositório para preservar a
pasta vazia.

## Exportação e validação do JSON (TA-61 e TA-62)

`src/exporter.py` is the contract boundary between the Python pipeline and the
Java core. It accepts one observation list for every decoded video frame and
generates the frame ids and timestamps itself. Call `add_frame` even when there
are no detections; pass `calibration_reliable=False` when that frame cannot be
converted safely to metres.

Save this two-frame example as `export_example.py` in `cv_pipeline/` and run
`python export_example.py` from that directory.

```python
from src.exporter import EntityObservation, TrackingJsonExporter

exporter = TrackingJsonExporter(
    video_name="example.mp4",
    frame_rate=30,
    resolution=(1920, 1080),
    expected_total_frames=2,
)

exporter.add_frame(
    [
        EntityObservation(0, "ball", None, 38.2, 30.5),
        EntityObservation(7, "player", 1, 30.2, 12.8),
        EntityObservation(3, "referee", None, 48.0, 40.1),
    ]
)
exporter.add_frame([])
summary = exporter.write("output/tracking.json")
print(summary.format())
```

The second frame has no detections. The validator accepts this file and warns
that one of the two frames is empty.

Input positions must already be calibrated in field metres. The exporter:

- creates consecutive frame ids from 1 and timestamps rounded to 3 decimals;
- optionally verifies the final count against `expected_total_frames`, catching
  accidental frame sampling before writing;
- emits `entities: []` for empty or unreliably calibrated frames;
- converts every ball id to `0` and referee tracker ids to `1_000_000 + tracker_id`
  (`EXPORT_REFEREE_ID_BASE`, TA-125);
- optionally converts zero-based team classes with `team_ids_zero_based=True`;
- rounds positions to 2 decimals, clamps deviations within the tolerance to the
  105 × 68 metre field, and discards entities farther outside it;
- rejects duplicate ids, multiple balls, invalid teams, unknown types and
  unexpected input fields;
- validates the complete payload before replacing the output atomically.

The CLI with `--config` uses `pitch.margin_metres` (1.0 m by default). The API
and the CLI without `--config` default to 2.0 m. With these defaults, a referee
more than 1.0 m and at most 2.0 m beyond a field boundary is discarded only by
the CLI with `--config`.

For a command-line integration, prepare an intermediate observation JSON with
exactly `video_name`, `frame_rate`, `resolution` and `frames`. Each frame accepts
`entities` and optional `calibration_reliable`; each observation has
`tracker_id`, `type`, `team_id`, `x` and `y`:

```bash
python src/exporter.py \
  --input observations.json \
  --output output/tracking.json \
  --team-ids-zero-based
```

The output filename is always supplied by the caller. The final summary reports
total and empty frames, clamped coordinates, discarded entities, unique ids and
file size.

### Validate before Java consumes the file

Run the independent contract validator on every generated file:

```bash
python src/validate_output.py output/tracking.json
```

It checks the exact schema, time sequence, ids (keeping v1 backwards compatibility
with referee ids `>= 1000` while rejecting any id used with more than one entity
type anywhere in the file), teams, field bounds, coordinate
precision, maximum player and ball counts, physically implausible movement
(above 40 km/h for players and referees, 100 km/h for the ball; for a file exported
with another `export.max_ball_speed_kmh`, pass the same value in
`--max-ball-speed-kmh`),
repeated positions and empty-frame percentage. Errors produce exit code `1`;
warnings are reported but keep exit code `0`, making the command suitable for
automation.

### Measured file size

A representative synthetic MVP export with 900 frames and 24 entities per
frame (22 players, one ball and one referee) produced **2,997,666 bytes**, about
**2.86 MiB**, using the readable indented JSON format. The exact size of a real
clip will vary with missed detections and numeric values, but remains in the
expected few-megabyte range. Full matches may require a future contract change;
do not change the v1 root shape or fields without coordinating with the Java
side.

## Regras de exportação (TA-122, TA-125)

`src/export_rules.py` roda depois da calibração e antes do `exporter`. Nada é
interpolado nem inventado; o contrato v1 permanece retrocompatível no validador
(que passa a garantir que um mesmo `id` nunca muda de `type` no arquivo inteiro).

```python
frames, report = apply_export_rules(frame_results, frame_rate=30, player_confidence={(1, 7): 0.91})
```

Na ordem em que são aplicadas:

- Cada id de pessoa tem um só tipo na sequência: a maioria entre `player` e
  `referee` (empate: `player`). O árbitro convertido em jogador recebe o time mais
  frequente da trilha.
- Posição fora do campo (além da tolerância) é omitida.
- Trilha de jogador com menos de `export.min_player_trail_frames` posições (padrão
  15) é omitida e não gasta id. Passe `config.export.min_player_trail_frames` em
  `min_player_trail_frames` para usar o valor do arquivo.
- Bola: o limite (`export.max_ball_speed_kmh`, padrão 100 km/h, TA-129) compara só
  com a bola detectada no quadro imediatamente anterior, exportada ou não. Passe o
  mesmo valor em `max_ball_speed_kmh` ao `exporter` e ao validador.
- Jogadores e árbitros: o limite de 40 km/h compara com a última posição exportada,
  considerando o tempo decorrido. Se a primeira observação for o erro, a
  referência começa na primeira confirmada por uma das duas seguintes.
- Com mais de 22 jogadores que passam nos limites acima, saem os de menor
  confiança; posições assim descartadas não viram referência nem confirmam início,
  e contam como `player_limit`. Árbitro convertido em jogador sem confiança vale 0.
- Jogadores são renumerados densamente a partir de `1` até `999_999` (TA-125); o
  id se mantém após lacunas e não é reciclado. Se forem necessários mais de
  `999_999`, a etapa **falha** com `PlayerIdRangeError`, sem omitir ninguém em
  silêncio.
- Árbitros são renumerados densamente a partir de `0` em `FrameResult` (também
  sem reciclar) e exportados pelo `exporter` a partir de `1_000_000`
  (`EXPORT_REFEREE_ID_BASE`).
- `report` conta as omissões por motivo e tipo (`retyped` conta as trocas de
  tipo) e registra `player_ids` (`1..999_999`) e `referee_ids` (`1_000_000+`);
  cada quadro lista as omissões em `discarded`.

Limitações: voos de bola acima do limite (100 km/h por padrão) não aparecem; um
falso positivo de bola custa também o quadro seguinte; trilhas fragmentadas abaixo do limiar somem; e,
embora a faixa ampliada pela TA-125 (`1..999_999` para jogadores, `1_000_000+`
para árbitros) comporte uma partida inteira de 90 minutos sem `PlayerIdRangeError`,
trilhas quebradas continuam separadas (sem união de trilhas nesta etapa). Use no
`exporter` a mesma tolerância passada em `clamp_tolerance_metres`. A etapa está
integrada ao comando ponta a ponta em `src/pipeline.py` (TA-63). Justificativa
do limiar e demais limitações em
[`docs/README.md`](../docs/README.md#producer-export-rules-ta-122-ta-125).

#### Filtro opcional de bola parada (TA-141)

O filtro é **experimental e desligado por padrão**. A opção
`export.stationary_ball_min_seconds` aceita `0` (desligado) ou um inteiro a
partir de `2`, pois uma observação isolada já ocupa um intervalo. Com o
valor experimental `6`, uma bola quase imóvel por cerca de 6 s em qualquer
ponto do clipe já pode preencher o limiar. O filtro considera
observações de bola válidas no campo em todo o clipe, incluindo as barradas
por velocidade, e conta em quantos intervalos distintos de um segundo há
uma posição a menos de 0,5 m do candidato. Os intervalos começam no primeiro
quadro e podem ser preenchidos por observações consecutivas ou separadas.
O raio tolera pequenas variações da projeção.

A omissão exige também pelo menos uma pessoa detectada no campo e nenhuma
até 3 m da bola no mesmo quadro. Durante uma cobrança, a bola de jogo pode
sumir enquanto o cobrador espera a mais de 3 m, mesmo quando ele está no
quadro. A marca do pênalti foi um dos cinco pontos da amostra e suas
observações podem completar a contagem para uma bola colocada ali.
Os dois clipes não continham cobrança real com bola parada. Os cinco objetos
fixos observados delimitam a evidência de zero falsos descartes. A próxima
avaliação deve combinar o estado de jogo parado (TA-134) com um clipe que
contenha cobrança real.

A regra atua depois da checagem de velocidade, mantém suas referências e
registra `stationary_ball` no relatório de omissões. O JSON de tracking v1
aceita esses quadros sem bola com o mesmo contrato de validação.

## Pipeline ponta a ponta (TA-63)

Um único comando conecta todas as etapas do vídeo + calibração até o
`tracking.json` validado no contrato v1:

- `python src/main.py --video ... --calibration ... --output ...` (mantém a
  inspeção de vídeo quando `--output` é omitido)
- `python scripts/run_pipeline.py --video ... --calibration ... --output ...`
  (mesma CLI, voltada a execução em lote e notebooks Kaggle)

`--calibration` aceita tanto a **pasta TA-121 de quadros-chave** (`manifest.json`,
disparando `camera_motion.py` automaticamente e reaproveitando o resultado em
cache com `--resume`) quanto um **`camera_calibration.json` já propagado**
(TA-109). O dispositivo padrão é `--device auto` (usa CUDA/MPS quando disponível
e CPU caso contrário). Com `--work-dir <pasta> --batch-size 100 --resume`, o
progresso é salvo em `progress.json` e cada lote concluído é gravado
atomicamente em `batches/`, permitindo retomar após interrupção sem repetir
inferência nos lotes anteriores.

Retomar reinicia o BoT-SORT. Os IDs das trilhas na fronteira podem diferir
de uma execução ininterrupta. Use uma nova pasta de trabalho se os
parâmetros mudarem ou se quiser começar do zero com os lotes antigos
preservados. Para conferir a quantidade de quadros decodificáveis, rode
`python src/main.py --video ... --verify-frame-count` em modo de inspeção.

O pipeline completo usa por padrão `football-player-detection-v9.pt` para
pessoas e `football-ball-detection-v2.pt` para bola (TA-54, alternativa C).
Guarde os pesos fora do Git. Passe os caminhos locais em `--model` e
`--ball-model`, ou configure `weights.person` e `weights.ball` no JSON. Use
`--model /caminho/yolo26n.pt --no-ball-model` para inferir só com o YOLO26n.
Os comandos avulsos, como `track_video.py`, usam por padrão `yolo26n.pt`
sem detector dedicado de bola.

Se o classificador não ajustar dois grupos de cores no clipe, a execução
termina com `Could not fit two team color clusters` antes de exportar. Com os
grupos ajustados, o pipeline omite trilhas de jogador sem recorte de camisa
válido. O resumo JSON conta as trilhas em `team_classification.omitted_tracks`
e suas observações omitidas em `export_rules.omitted.missing_team.player`
quando houver omissões. Árbitros (`id >= 1_000_000`) e bola (`id = 0`,
omitida sem detecção) recebem `team_id = null`. Quadros sem calibração saem
com `entities: []`.

### Execução rápida local (trecho curto em CPU)

Para a verificação local, use `yolo26n.pt` em CPU com `--max-frames 60`.
Rode os **1.248 quadros** das duas configurações no Kaggle com uma GPU
compatível com o PyTorch da sessão.
[`docs/guides/kaggle.md`](docs/guides/kaggle.md)

```powershell
# A partir de cv_pipeline/ (saídas fora do Git)
python scripts/run_pipeline.py `
  --video "$env:USERPROFILE\Downloads\teste_partida.mp4" `
  --calibration "$env:USERPROFILE\.taticanalytics\camera_motion\teste_partida\camera_calibration.json" `
  --model "$env:USERPROFILE\.taticanalytics\models\yolo26n.pt" --no-ball-model `
  --config configs/pipeline.default.json `
  --device cpu --conf 0.1 `
  --roi 100,58,1820,1022 `
  --ignore-rect 1510,955,1800,1035 --ignore-rect 1795,860,1824,940 `
  --max-frames 60 --batch-size 30 `
  --work-dir "$env:USERPROFILE\.taticanalytics\outputs\ta63\work-yolo60" `
  --output "$env:USERPROFILE\.taticanalytics\outputs\ta63\tracking_yolo26n_60f.json" `
  --summary-json "$env:USERPROFILE\.taticanalytics\outputs\ta63\summary_yolo26n_60f.json"
```

### Validação local em trechos curtos de `teste_partida.mp4` (09/12/2026)

Executado localmente em CPU com prioridade baixa (`BelowNormal`, 4 threads),
reutilizando `camera_calibration.json` (12 quadros-chave, `k1 = -0,04`), seguido
de `src/validate_output.py` e envio via `POST /api/v1/analytics/matches` ao Java
Core (JDK 17, `java_core-1.0-SNAPSHOT.jar` em `127.0.0.1`, além de
`VerifyCoreJar.java` + `CoreConsumer.java`):

| Trecho e modelos | Tempo CPU | `validate_output` | Entidades no JSON | Java Core (`CoordinateSanitizer` / endpoints) |
| --- | ---: | --- | --- | --- |
| 60 quadros (2,0 s), `yolo26n.pt` (sem bola dedicada) | 20,0 s | **VALID** (0 erros, 5 avisos) | 18 jogadores (T1/T2 ajustados, 0 fallback), 0 árbitros, 0 bolas; 2 quadros vazios iniciais | 754 leituras, 0 clamped, 0 descartadas; `P1`: `2,94 m`, máx. `21,18 km/h`, heatmap `1,9 s` (1 célula); posse `{}` (sem bola) |
| 20 quadros (0,67 s), `football-player-detection-v9.pt` + `football-ball-detection-v2.pt` | 385,6 s (~19,3 s/q.); `--resume` em cache: `0,61 s` | **VALID** (0 erros, 3 avisos) | 22 jogadores (T1/T2 ajustados, 0 fallback), 1 árbitro (`1_000_000`), 1 bola (`0`, 20/20 = 100%); 0 quadros vazios | 406 leituras, 0 clamped, 0 descartadas; `P1`: `0,28 m`, máx. `4,36 km/h`, heatmap `0,567 s`; posse jogador `#19`: `0,567 s`, time `1`: `0,567 s` (`<= 0,634 s`) |

Para a validação completa no Kaggle, gere o tracking dos **1.248 quadros
(41,6 s)** com os detectores da TA-54 e com `yolo26n.pt`. Compare os resumos das
duas execuções e confira as métricas físicas do clipe completo nos endpoints
do Java Core (distâncias em 41,6 s, distribuição de posse e células do heatmap).
Confira também a taxa de detecção de bola enquanto a câmera se move e o
comportamento de `camera_motion` em quadros sem calibração quando o pipeline
parte da pasta de 12 quadros-chave.

## Vídeo anotado a partir do resultado (TA-128)

Um comando gera o vídeo com marcador no pé de cada jogador (cor do time e id),
árbitros em cinza, rastro da bola na cor do time com a posse e placar de posse
que avança quadro a quadro. Nenhum modelo é carregado. Requer Java 17 e Maven no
`PATH`, além das dependências do pipeline.

```bash
# A partir de cv_pipeline/
python src/annotate_video.py \
  --video "$CLIP" \
  --run-dir "$RUN" \
  --calibration "$CALIB/camera_calibration.json" \
  --output "$SAIDA/anotado.mp4" \
  --start 10 --duration 8 --stills 313 415   # opcionais: trecho e quadros em .jpg
```

- `--run-dir` é a pasta da execução, com `tracking.json` e `work/`.
- `--calibration` é o `camera_calibration.json` usado na execução. Pode ser
  omitido quando o pipeline partiu dos quadros-chave (fica em
  `work/camera_motion/`). O hash do vídeo e o do checkpoint são conferidos.
- **Posse:** não há regra de posse em Python. `java/PossessionTimeline.java` roda
  o próprio Java Core (mesmo parser, raio, confirmação por tempo mínimo e
  tolerância sem bola). O placar de um quadro é o que o core devolve para os
  quadros até ele; o do último é igual ao de `/possession/teams`. O cálculo é uma
  única passada pelo arquivo inteiro. O percentual é arredondado como no painel
  desktop.
- "com a bola" mostra `--` em quadro sem bola, mesmo que o core ainda mantenha a
  posse durante a tolerância. A troca de time só aparece depois da confirmação:
  por instantes a bola pode estar junto de um jogador com a cor do outro time.
- `--output` precisa ser um arquivo de vídeo (`.mp4`, `.m4v`, `.mov`, `.avi` ou
  `.mkv`) e não pode ser nenhuma das entradas, nem por link.
- Quadro sem bola não ganha marcador de bola e o rastro não liga lacunas. Quadro
  sem calibração mostra só o placar e o aviso.

Limites: o `tracking.json` v1 guarda posições em metros, não caixas, então o
marcador é um círculo no gramado projetado de volta na imagem. Posições que a
exportação ajustou para dentro do campo aparecem na borda. O rastro supõe a bola
no chão e pode se deslocar em bolas aéreas quando a câmera se move. O vídeo sai
sem áudio.

## Solução de problemas

- **`Video not found`**: confira o caminho e mantenha aspas quando houver
  espaços.
- **`OpenCV could not open the video`**: o arquivo pode estar incompleto ou usar
  um codec ausente. Tente reproduzi-lo em outro programa e obtenha novamente o
  clipe se necessário.
- **Import ausente**: ative a `.venv` correta e repita
  `python -m pip install -r requirements.txt`.
- **Ambiente aponta para outro Python**: remova apenas a pasta local `.venv`,
  recrie-a seguindo esta documentação e rode o diagnóstico.
- **Instalação do PyTorch falha**: confira sistema, arquitetura e Python no
  seletor oficial do PyTorch. Não use uma versão diferente silenciosamente;
  registre a incompatibilidade antes de alterar o arquivo de dependências.

## Comparação supervisionada (TA-54)

**Estado: dez quadros conferidos; alternativa C escolhida pelo usuário em 01/12/2026 como base para otimização.**
O comando `src/compare_models.py` compara A: YOLO26n COCO; B: detector de futebol
Roboflow; C: mesmo detector de futebol com sua bola substituída pelo detector
dedicado Roboflow. Nenhuma alteração no contrato Java ou na TA-53.

Obter os pesos especializados pelos links do
[setup oficial](https://github.com/roboflow/sports/blob/master/examples/soccer/setup.sh):
`football-player-detection.pt` (Drive ID `17PXFNlx-jI7VjVo_vQnB1sONjRyvoB-q`)
e `football-ball-detection.pt` (Drive ID `1isw4wx-MK9h9LMr36VvIWlJD6ppUvw7V`).
Usar os pesos localmente; este caminho não exige chave de API nem baixar o dataset.
Não executar o setup inteiro, que também baixa vídeos alheios ao experimento.
YOLO26n: `https://github.com/ultralytics/assets/releases/download/v8.4.0/yolo26n.pt`.
Os pesos testados estão fora do Git; hashes, versões e parâmetros da execução
estão no [manifesto portátil](docs/research/ta54/manifest.json).

Com a venv ativa, a partir de `cv_pipeline`:

```bash
python src/compare_models.py \
  --video /caminho/TA-53-clipe-24s-1080p.mp4 \
  --coco /caminho/modelos/yolo26n.pt \
  --football /caminho/modelos/football-player-detection.pt \
  --ball /caminho/modelos/football-ball-detection.pt \
  --output output/ta54-pilot
```

O padrão executa somente o primeiro quadro. Após revisão humana, acrescentar
`--all-frames` com outra pasta de saída; pastas existentes não são sobrescritas.
Dez índices: `round(i * (N - 1) / 9)`, incluindo início e fim. Cada quadro é
decodificado uma vez e os mesmos pixels são usados pelas três alternativas.
CPU, `imgsz=1280`, confiança 0,25, IoU NMS 0,7, lote unitário, precisão padrão,
sem máscara espacial ou recortes de inferência. `max_det=3000` evita o teto padrão
de 300 sem restringir artificialmente a contagem a 23 pessoas.

Cada alternativa recebe aquecimento e três medições em ordem rotativa. Tempo
inclui pré-processamento, inferência e pós-processamento; exclui leitura,
serialização e gravação. C inclui ambos os modelos. O piloto não mede o desempenho
consolidado do vídeo.

Saídas: imagens integrais com caixas numeradas (IDs locais, não tracking), JSON
por alternativa, manifesto com hashes/versões/parâmetros, `results.json` e
`review.csv`. Recortes `*-detail.png` mostram a mesma região inferior esquerda,
onde está a bola do piloto; não seguem a bola nos demais quadros. Original e
resultados integrais sempre ficam disponíveis. Imagens e pesos ficam fora do Git.

A conferência humana registra acertos, omissões, classes incorretas, duplicações,
detecções fora do campo e falsos candidatos de bola. Para a bola: `correta`,
`falso candidato`, `omitida` ou `não visível/incerta`. Não preencher essas avaliações
com contagens automáticas. Consolidar a tabela no PR após os dez quadros e decidir
conjuntamente o equilíbrio entre qualidade e velocidade; então justificar a escolha
aqui. Não concluir a issue somente com o piloto.

Mapeamento: `player` e `goalkeeper` → `player`; `referee` → `referee`;
`ball`/`sports ball` → `ball`. Classes originais permanecem no relatório.
COCO `person` recebe `type: null` somente no relatório experimental: não confirma
jogador/árbitro e não é exportado para o contrato Java. Se COCO vencer, registrar
como uma etapa posterior resolverá o papel antes de exportar.


### Decisão após conferência dos dez quadros — 01/12/2026

Escolhida **C: detector de futebol + detector dedicado de bola**, aceitando maior
custo de processamento para melhorar a cobertura da bola. A escolha define a
base técnica; não comprova qualidade suficiente para posse de bola ou tracking.
O usuário priorizou melhorar C porque ainda há omissões importantes.

| Alternativa | Quadros com bola correta confirmada pelo usuário | Tempo mediano por quadro, CPU |
| --- | ---: | ---: |
| A — YOLO26n COCO | 0/10 | 139,8 ms |
| B — Futebol | 1/10 | 1824,9 ms |
| C — Futebol + bola dedicada | 3/10 | 3566,5 ms |

Tempos: mediana das 30 medições por alternativa na execução completa, após
 aquecimento. São dados deste clipe e desta máquina; não representam desempenho
 universal. A conferência do primeiro quadro foi feita no piloto separado com
 os mesmos pesos e parâmetros. Os números de bola não são recall: não houve
 anotação independente de visibilidade em todos os quadros.

| Quadro | Índice | A: bola correta | B: bola correta | C: bola correta |
| --- | ---: | --- | --- | --- |
| 1 | 0 | Não | Não | Não |
| 2 | 80 | Não | Sim | Sim |
| 3 | 160 | Não | Não | Não |
| 4 | 239 | Não | Não | Não |
| 5 | 319 | Não | Não | Não |
| 6 | 399 | Não | Não | Sim* |
| 7 | 479 | Não | Não | Não |
| 8 | 558 | Não | Não | Não |
| 9 | 638 | Não | Não | Sim |
| 10 | 718 | Não** | Não | Não |

* C gerou dois candidatos no quadro 6. O usuário confirmou a bola, mas não
 especificou qual candidato era correto nem avaliou o outro.
** Em A, quadro 10, o candidato de bola era um segurança fora do campo.

B e C têm a mesma saída de pessoas. A conferência encontrou omissões de jogadores,
caixas agrupando entidades e confusões entre jogador, árbitro e segurança.
No piloto, IDs 22 (árbitro) e 23 (jogador) ocupam a mesma caixa. No quadro 7,
dois jogadores foram agrupados e houve omissão de um argentino. No quadro 9,
um segurança foi classificado como árbitro e um argelino foi omitido.
Bandeirinhas são irrelevantes para a análise pretendida; sua detecção correta
não deve ser confundida com falso positivo de classe. A restrição ao campo
precisa ser validada por quadro, sem reutilizar a região estática da TA-53.

Próxima rodada: preservar esta linha de base e variar um fator por vez no detector
de bola (resolução, limiar de confiança, recortes sobrepostos), registrando acertos,
falsos candidatos e custo. Não escolher simplesmente a bola de maior confiança.
Conferência visual continua com o usuário. Para velocidade, avaliar aceleração
compatível com a máquina em comparação separada. Erros de pessoas e distinção de
papéis também permanecem abertos; a escolha de C não os resolve automaticamente.

As evidências textuais estão no [relatório da comparação](docs/research/ta54/REPORT.md),
com avaliações humanas, resultados, manifesto e hashes portáteis. Imagens, vídeos
e pesos permanecem fora do Git. A revisão do primeiro quadro tem origem no piloto
separado, indicada no relatório. Publicação do PR ainda pendente.

Os experimentos de otimização são uma entrega posterior e não alteram a
configuração C escolhida nesta comparação. Sua revisão permanece incompleta.

## Classificação de times por cor de uniforme (TA-57)

`src/team_classifier.py` atribui `team_id` (`1` ou `2`) a todo jogador rastreado
a partir da cor da camisa, mantendo `team_id = null` para árbitro (`referee`) e
bola (`ball` / `sports ball`). Os parâmetros padrão ficam na seção `team` de
`src/config.py` (`TeamConfig`) e `configs/pipeline.default.json`.

**Como funciona:**
- **Recorte da camisa (`extract_jersey_crop`):** recorta a faixa do tronco entre
  `20%` e `50%` da altura da caixa, descartando `20%` em cada borda lateral para
  reduzir pixels de grama, short e chuteira.
- **Cor representativa em HSV circular (`extract_color_feature`):** converte o
  recorte BGR para HSV e projeta cada pixel em
  `[s·cos(2πH/180), s·sin(2πH/180), value_weight·v]`, usando a mediana por
  componente. O seno/cosseno evita descontinuidade do matiz vermelho em
  `0°/360°`, a ponderação por saturação atenua ruído de matiz em uniformes
  brancos/pretos e `value_weight=0.6` preserva contraste claro/escuro reduzindo
  a sensibilidade a sombra.
- **Agrupamento 2-means robusto em NumPy (`fit_two_means`):** implementa 2-means
  determinístico (par mais distante + reinícios k-means++ com semente fixa)
  diretamente em NumPy, sem adicionar `scikit-learn` às dependências do projeto
  nem ao CI. Rejeita iterativamente grupos minúsculos de *outliers* de cor com
  fração abaixo de `min_cluster_fraction=0.2` (ex.: goleiro ou colete de cor
  viva detectado como `person` no `yolo26n.pt`), evitando que um único *outlier*
  roube um dos dois grupos e junte os dois times no mesmo `team_id`.
- **Validação de separação, mapeamento fixo e estabilidade por `tracker_id`
  (`TeamClassifier`):** coleta apenas trilhas `CONFIRMED` na janela inicial
  (`fit_frames=30`, `min_samples_to_fit=10`) e só congela os centróides quando
  os dois grupos têm fração mínima (`min_cluster_fraction=0.2`) e separação
  mínima em HSV circular (`min_centroid_distance=0.15`). Se a janela inicial
  contiver apenas um time (ex.: replay ou *close*), o modelo registra
  `fit_warning`, mantém uma janela deslizante e aguarda os dois times
  aparecerem; se o clipe terminar sem separação válida, falha o ajuste com aviso
  explícito (`fitted=false`, `fit_warning`, aviso em `stderr`) em vez de
  congelar uma divisão falsa. No modo online (`classify_track`/`classify_frame`),
  trilhas de jogador ainda não travadas (antes do ajuste, sem recorte válido ou
  provisórias) retornam `None` e ficam listadas em `pending_tracks` em vez de
  devolver `team_id = 1` provisório; o *fallback* para `1` só é atribuído em
  `resolve_track_teams()`, sempre marcado em `fallback_tracks`.

### Gerar vídeo anotado com cores por time

Com o ambiente de inferência ativo, a partir de `cv_pipeline`:

```bash
python src/team_classifier.py \
  --video "$HOME/Downloads/teste_partida.mp4" \
  --model "$HOME/.taticanalytics/models/yolo26n.pt" \
  --config configs/pipeline.default.json \
  --tracker botsort.yaml \
  --output output/ta57-teams-yolo26n.mp4 \
  --summary-json output/ta57-teams-yolo26n-summary.json
```

Use `--max-frames N` para inspeções rápidas com modelos mais lentos em CPU (por
exemplo, `football-player-detection-v9.pt`). Vídeos anotados e resumos ficam em
`output/` (fora do Git).

### Conferência visual em `teste_partida.mp4`

Executado em 08/12/2026 com `botsort.yaml`, `imgsz=1280` e `configs/pipeline.default.json`:
- **Clipe completo (1.248 quadros) com `yolo26n.pt`:** modelo ajustado em 30
  quadros com trilhas confirmadas (467 amostras, `trimmed_samples=0`,
  `centroid_distance=0.351`, `fit_warning=null`, `fallbacks=0`), gerando
  `output/ta57-teams-yolo26n.mp4` (116 trilhas confirmadas `T1`, 156 `T2`, 10
  bola; 293,2 s em CPU). Na inspeção visual por amostragem dos quadros 16, 301,
  601, 901 e 1.181, todos os jogadores de linha com caixa isolada em campo
  ficaram coerentes (`T1` = Argentina branco/azul-claro, `T2` = Argélia verde),
  sem inversão de times do início ao fim do vídeo. Ressalvas observadas nessa
  amostragem: no quadro 601, a caixa `#1284` (`T2`) mescla dois jogadores em
  uma única detecção (artefato de detecção/rastreamento); goleiros (`#3`,
  `#543`, `#879`), árbitros (`#13`, `#32`, `#1016`, `#1542`, `#2041`) e
  pessoas/coletes na linha lateral recebem `T1`/`T2` no `yolo26n.pt` (conforme
  limitações abaixo).
- **Amostra de 60 quadros com `football-player-detection-v9.pt`:** conferida
  anteriormente (modelo ajustado em 30 quadros, 647 amostras, `10 T1`, `13 T2`,
  `2 referee`, `1 ball`), com separação correta dos 20 jogadores de linha nos
  quadros 16 e 46 e bandeirinha rotulado como `referee` (`REF #21`) saindo com
  `team_id = null`.

### Integração com a exportação (ligada na TA-63)

A ligação do classificador de times com o orquestrador de exportação em produção
está integrada em `src/pipeline.py` ([Pipeline ponta a ponta (TA-63)](#pipeline-ponta-a-ponta-ta-63))
usando o caminho em lote abaixo. A compatibilidade com o contrato v1 também é
coberta por teste unitário (`test_excludes_goalkeeper_referee_and_ball_from_fit_and_enforces_contract`).

Ao integrar `TeamClassifier` na geração do `tracking.json`:
- **Caminho em lote (recomendado):** chamar `collect_fit_frame` e
  `observe_track` no passo de rastreamento, depois `finalize_fit()` e
  `locked = resolve_track_teams()`. Para cada observação (antes de aplicar
  regras de exportação), passar `team_id = locked.get(tid, 1)` quando
  `is_team_entity(class_name, entity_type)` for verdadeiro, e `team_id = None`
  para `referee` e `ball`.
- **Caminho online:** chamar `collect_fit_frame` seguido de `classify_frame` por
  quadro. Enquanto o modelo não ajusta ou a trilha ainda está provisória/sem
  recorte válido, `classify_frame` devolve `None` para esse jogador (e inclui o
  `tracker_id` em `pending_tracks`) em vez de emitir `1` provisório que mudaria
  para `2` depois; o chamador deve enfileirar esses quadros até `is_fitted` (e
  ao fim do vídeo chamar `finalize_fit()` + `resolve_track_teams()`, que garante
  `1` ou `2` no resultado final e registra qualquer *fallback* em
  `fallback_tracks`).
- **Não usar `summary.tracks[].team_id` para exportação quadro a quadro:** esse
  resumo usa a classe majoritária da trilha e devolve `None` em trilhas
  majoritariamente `referee` que tiveram quadros isolados classificados como
  `player`, o que violaria o contrato do exportador.

### Limitações conhecidas

- **Goleiro e *outliers* de cor:** goleiros e coletes usam cores distintas dos
  jogadores de linha. Quando o detector emite a classe `goalkeeper`, ela é
  excluída do ajuste; com `yolo26n.pt` (`person`), a rejeição iterativa apara
  grupos menores que `min_cluster_fraction=0.2` (até 40% de aparo acumulado).
  Essa proteção depende da **fração de amostras** na janela, não da contagem de
  pessoas: *outliers* da mesma cor com fração `>= 0.2` (por exemplo, coletes
  iguais na lateral ou cenas com poucos jogadores, como `4 + 4 + 2`) não são
  aparados e juntam os dois times em um único `team_id` **sem** emitir
  `fit_warning` (e um só time acompanhado de `>= 20%` de coletes iguais ajusta
  "time x colete" em vez de aguardar o segundo time). Além disso, cada goleiro
  exportado como `player` recebe `1` ou `2` pelo centróide mais próximo (pois o
  contrato exige `1` ou `2` para todo `player`); em `teste_partida.mp4`, o
  goleiro da Argentina de camisa amarela (`#543`, quadro 301) caiu em `T2`.
- **Janela inicial com um só time ou uniformes parecidos:** 2-means em HSV
  circular depende de contraste mínimo (`min_centroid_distance=0.15`) e fração
  mínima por grupo (`min_cluster_fraction=0.2`). Quando a janela inicial mostra
  apenas um time (ou um time minoritário abaixo de `20%` das amostras), o
  classificador evita congelar uma divisão espúria e aguarda; se o clipe inteiro
  permanecer assim, emite `fit_warning` e entra em *fallback* (`fitted=false`,
  todos em `team_id = 1`). Com o limiar `0.15`, pares de baixo contraste como
  **branco x cinza claro** e **preto x cinza escuro** (distância ~`0.118`) são
  rejeitados para *fallback* com aviso, enquanto um único time dividido entre
  **sol x sombra** pode ultrapassar o limiar (ex.: branco `0.188`, verde
  `0.259`) e ser aceito como divisão falsa sem aviso. Uniformes muito
  listrados/multicoloridos também podem confundir o agrupamento puramente
  cromático; uma evolução futura opcional (citada na TA-57) é usar embeddings
  visuais (ex.: SigLIP).
- **Ordem canônica entre clipes:** a ordenação dos centróides ao longo do eixo
  de maior separação torna `team_id = 1` vs `2` determinístico dentro do mesmo
  clipe (independente da ordem das amostras), mas não ancora qual clube é
  mandante/visitante. Dois clipes distintos da mesma partida (por exemplo, sob
  mudança de iluminação que altere o eixo dominante) podem inverter quem recebe
  `1` e quem recebe `2`.
- **Fallback (`team_id = 1`):** quando o modelo não consegue ajustar ou uma
  trilha de jogador nunca produz recorte válido, o jogador recebe `team_id = 1`
  para manter conformidade com o contrato v1, mas fica marcado explicitamente em
  `TeamClassifier.fallback_tracks` e `TrackTeamStats.team_fallback = true`.
- **Sombra e iluminação:** o espaço HSV reduz o efeito de iluminação em relação a
  RGB, mas sombras fortes de estádio, reflexos e *motion blur* em giros rápidos
  da câmera alteram luminosidade (`V`) e comprimem saturação (`S`), podendo
  afetar trilhas curtas observadas apenas na sombra.
- **Árbitro e pessoas fora do campo:** `referee` e `ball` sempre recebem
  `team_id = null`, mas o detector COCO (`yolo26n.pt`) emite toda pessoa como
  `person` — assim árbitros, bandeirinhas, comissão técnica e torcedores recebem
  `1` ou `2` até a filtragem de campo (TA-108) e a distinção dedicada de papéis.
  Mesmo com `football-player-detection-v9.pt`, o árbitro central no círculo
  (`#14`) foi rotulado como `player` pelo detector e entrou em `T2`.

## Resultados ponta a ponta e padrão de modelos (TA-63)

O pipeline ponta a ponta foi executado no Kaggle (GPU T4 x2) sobre o clipe oficial `teste_partida.mp4` (1.248 quadros, 30 fps, 41,6 s) em duas configurações, ambas aprovadas no `validate_output.py` e no Java Core com as regras da época (limite de velocidade de **40 km/h** também para a bola, posse com raio de 2,0 m, confirmação de 0,3 s e tolerância de ausência de 0,2 s):

> Os números abaixo foram medidos antes da regra de ausência e oclusão da TA-60 (#189) e não foram medidos de novo com o código atual.

| Configuração | Modelos | Cobertura de bola | Posse total (Java Core) | Validação |
| --- | --- | --- | --- | --- |
| **A (padrão confirmado)** | `football-player-detection-v9.pt` + `football-ball-detection-v2.pt` | **62,02%** (774 / 1.248 quadros) | **10,300 s** (Time 1: 2,232 s; Time 2: 8,068 s) | Aprovada (`validate_output.py` + Java Core) |
| **B (baseline)** | `yolo26n.pt` | 3,37% | 0,000 s | Aprovada (`validate_output.py` + Java Core) |

- **Padrão confirmado:** a configuração **A (`football v9` + `bola v2`)** é o padrão do pipeline de CV.
- **Limite de velocidade da bola:** passou de 40 para 100 km/h na TA-129 (abaixo).

### Limite de velocidade da bola: 100 km/h (TA-129)

Só a bola mudou; jogadores e árbitros continuam em 40 km/h. O valor fica em
`export.max_ball_speed_kmh`. A regra roda na exportação, sobre todos os quadros,
inclusive os lidos de lotes com `--resume`: retomar não mistura limites, e o valor
aplicado aparece em `export_rules.max_ball_speed_kmh` do resumo. O Java Core não
tem limite de velocidade e carrega a bola acima de 40 km/h como qualquer outra.

Reaplicação aos lotes de dois clipes (a 40 km/h o JSON reproduz o original):

| | `teste_partida` (1.248 quadros) | Noruega x França (1.767 quadros) |
| --- | --- | --- |
| Quadros com bola, 40 → 100 km/h | 774 (62,0%) → 908 (72,8%) | 1.115 (63,1%) → 1.288 (72,9%) |
| Posse atribuída (Java Core) | 10,17 s → 11,53 s | 13,07 s → 13,76 s |
| Parcela do time 1 | 60,7% → 58,9% | 61,8% → 63,5% |
| Trocas de time | 4 → 4 | 3 → 3 |
| Falsos nas posições mantidas a 40 (amostra) | 12/150 = 8,0% | 31/150 = 20,7% |
| Falsos entre 40 e 70 km/h | 2/105 | 0/144 |
| Falsos entre 70 e 100 km/h | 1/29 | 0/29 |
| Falsos entre 100 e 130 km/h (continuam fora) | 3/14 | 0/9 |

"Falso" é uma posição que não é a bola. A 70 km/h o ganho em bola verdadeira seria
menor que 90% do ganho a 130 km/h; a 100 km/h ele é de 10,4 e 9,8 pontos
percentuais de quadros.

Limites da auditoria:

- só dois clipes, cerca de 100 s no total;
- um único avaliador, por inspeção visual, sem segunda conferência, e a bola tem
  poucos pixels;
- no jogo 1 (`teste_partida`) o resultado não é de uma avaliação cega: a primeira
  passada errou chuteiras, e a revisão desses casos foi feita já sabendo o grupo de
  cada um.

O limite maior não remove os falsos que já passavam a 40 km/h: no clipe Noruega x
França, 218 posições exportadas são objetos parados (bola reserva e marcas no
gramado), tanto a 40 quanto a 100 km/h.

## Ausência e oclusão — TA-60

O tracking isolado (`track_video.py`) e o pipeline completo (`main.py --output`)
usam o mesmo controle de identidade. Uma pessoa detectada no quadro atual pode
manter sua trilha; uma pessoa ausente não gera uma posição no JSON. Não há
preenchimento por repetição ou interpolação. Coordenadas iguais em dois quadros
com detecções reais são permitidas: o jogador pode estar parado.

A configuração recomendada é:

```json
{"tracking": {"max_lost_seconds": 2.0, "min_confirmed_frames": 3}}
```

O limite é `N = ceil(max_lost_seconds × FPS)`: 50, 60 e 120 quadros a 25, 30 e
60 FPS. Até N quadros ausentes mantêm a identidade; no primeiro quadro ausente
que ultrapassar N, a trilha é encerrada. Zero encerra na primeira ausência.
O formato antigo `{"tracking": {"max_lost_frames": 30}}` mantém exatamente o
limite em quadros. Configurar os dois campos, fornecer `null`, valores negativos,
não finitos ou tipos inválidos gera erro. Sem um campo de limite, usam-se 2 s.

Se o tracker devolver novamente o ID de uma trilha encerrada, o pipeline aloca
outra identidade, reinicia a confirmação e separa as evidências de time. A regra
vale para jogadores e árbitros. A bola conserva o ID 0 e só aparece quando
observada. Não há reidentificação: o mesmo jogador físico pode aparecer em
várias trilhas, cada uma com estatísticas parciais.

Uma falha somente na calibração não encerra a identidade visual. As detecções de
pessoas continuam alimentando o tracker, mas o quadro sem calibração permanece
sem entidades no JSON métrico. Sem calibração também não é possível rejeitar
geometricamente uma pessoa fora do campo; o resumo de observações pode incluir
essas trilhas. Descartes posteriores por velocidade, tamanho da trilha ou limite
de jogadores não voltam ao controle de identidade.

O relatório `lifecycle` em `--summary-json` separa identidades observadas das
exportadas (estas disponíveis no pipeline completo), encerramentos por ausência,
retornos de IDs encerrados e quebras de retomada. Cada trilha informa primeiro e
último quadro, número de observações, tempo observado e duração entre extremos.
Mais de 22 identidades de jogadores ou uma de árbitro gera aviso, sem bloquear o
arquivo: trata-se do total acumulado, que pode crescer por saída do enquadramento.
A avaliação deve distinguir esse efeito de fragmentação excessiva do tracker.

Os checkpoints são versão 3 e guardam eventos compactos por quadro. Versões
anteriores exigem um novo `--work-dir`, assim como pastas criadas antes de
`detection.agnostic_nms` existir ou com outro valor dessa opção. Na retomada
parcial, o tracker reinicia e os novos IDs ficam acima de todas as identidades
anteriores. `restart_frames` e
`restart_open_tracks` identificam essa quebra; ela não conta como encerramento
por ausência. Retomar uma execução já completa reproduz o diagnóstico dos lotes.

Testes específicos: `python -m unittest discover -s tests -p test_track_lifecycle.py -v`.
O relato da execução real, seus insumos e limitações está em
[Validação da TA-60](docs/research/ta60-validation.md).
