# TaticAnalytics — CV Pipeline

[README principal](../README.md) · [Documentação do projeto](../docs/README.md) · [Contrato JSON de tracking v1](../docs/README.md#tracking-json-v1-contract)

Pipeline Python responsável por transformar vídeo de futebol em dados de
tracking consumidos pelo núcleo Java. Atualmente, o projeto valida vídeos e
seus metadados, oferece calibração do campo de pixels para metros, detecção
de objetos em um quadro, tracking de vídeo com IDs persistentes, exportação e
validação do contrato JSON. Filtragem por campo e classificação de times serão
acrescentadas nas próximas issues.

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

`src/config.py` valida a configuração única (`PipelineConfig`, `load_config`).
O código define os padrões e `configs/pipeline.default.json` é uma referência
verificada pelos testes. Um arquivo só precisa trazer as chaves que altera.
Chaves duplicadas ou desconhecidas, tipos errados e valores não finitos ou fora
da faixa geram `ConfigError`.

`detect_frame.py --config caminho.json` aplica os pesos, as confianças e o limiar
de sobreposição. O padrão de confiança da bola é `0.15`. Os argumentos explícitos
`--model`, `--ball-model`, `--conf` e `--ball-conf` têm precedência.
`exporter.py --config caminho.json` aplica `pitch.margin_metres`, com precedência
para `--clamp-tolerance-metres`. Ao usar a API, passe essa margem como
`clamp_tolerance_metres` ao exportador. `track_video.py --config caminho.json`
aplica `tracking.max_lost_frames` (via `track_buffer` no YAML),
`tracking.min_confirmed_frames` (confirmação consecutiva e desenho no vídeo),
`detection.person_confidence` (`track_high_thresh`/`new_track_thresh` e admissão
de novas trilhas), `detection.ball_confidence` (piso mínimo e admissão de bola,
limitado pelo `new_track_thresh` único do tracker) e `weights.person`.
`export.min_player_trail_frames` é usado pelas
[regras de exportação](#regras-de-exportação-ta-122).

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
- Também ficam fora desta etapa a filtragem de pessoas fora do campo (TA-108),
  a renumeração de IDs (feita depois, nas regras da TA-122) e a exportação do JSON
  do contrato v1. A bola nunca é interpolada (TA-56).

A dependência `lap==0.5.14` exigida pelo módulo de associação do Ultralytics está
declarada em `requirements.in`, congelada em `requirements.txt` e verificada por
`scripts/check_environment.py`. Com o ambiente de inferência ativo, a partir de
`cv_pipeline`:

```bash
python src/track_video.py \
  --video "$HOME/Downloads/teste_partida.mp4" \
  --model "$HOME/.taticanalytics/models/yolo26n.pt" \
  --config configs/pipeline.default.json \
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
com calibração e filtro de campo da TA-108) faz parte da **TA-63** e permanece pendente.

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
- A integração da trilha dedicada ao JSON contratual final (`entities` em `exporter.py`)
  e a ligação ao filtro de campo da TA-108 são parte da **TA-63** e ainda não estão
  conectadas na CLI de `track_video.py`.
- Sem um `ball_candidate_filter` externo (TA-108), `track_video` ainda escolhe o maior
  escore que passa na `FrameMask`, podendo selecionar uma bola reserva fora das linhas;
  com a TA-108 conectada, o filtro de campo atua antes da escolha sobre todos os
  candidatos. Chuteiras brancas, marca do pênalti e jogadores caídos com caixa ≤ 17 px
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

### Medição atual em `teste_partida.mp4`

Comando usado (clipe canônico da TA-118, com os 12 quadros-chave calibrados em
`~/.taticanalytics/calibration/teste_partida` e as máscaras do gravador; adicione
`--no-video` se quiser gerar apenas o relatório JSON):

```powershell
python src/camera_motion.py --video "$env:USERPROFILE\Downloads\teste_partida.mp4" `
  --calibration "$env:USERPROFILE\.taticanalytics\calibration\teste_partida" `
  --roi 100,58,1820,1022 --ignore 1510,955,1800,1035 --ignore 1795,860,1824,940
```

O procedimento completo de sessão e aceite está em
[TA-109: sessão e aceite](../docs/camera-motion-ta109.md). Nessa execução, a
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
cliques independentes (`--validation`) ainda está pendente.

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
- A exportação do JSON ainda não consome este módulo.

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

## Validação da calibração por distâncias conhecidas (TA-59)

`src/validate_calibration.py` valida a calibração pixel → metro comparando distâncias
oficiais do campo (`105 × 68 m`, derivadas de `src/field_model.py`: raio do círculo
central `9,15 m` e diâmetro `18,30 m`, grande área `16,5 × 40,32 m`, pequena área
`5,5 × 18,32 m`, marca do pênalti a `11,0 m` do centro do gol, largura do gol `7,32 m`,
linha do meio `68,0 m`, laterais e linha de fundo) **exclusivamente em pontos que não
entraram no ajuste do quadro avaliado**. O script oferece dois subcomandos:

- `collect`: coletor interativo com zoom e mapa lado a lado (reaproveitando
  `calibrate_click.py`), sem exibir nenhuma projeção da calibração e aceitando qualquer
  quantidade de marcos visíveis (`>= 2`) por quadro, com salvamento atômico fora do Git.
- `evaluate`: avalia calibrações por quadro (`--calibration`), propagação no clipe
  (`--camera-calibration`), validação *leave-one-keyframe-out* (`--held-out-keyframes`),
  orientação contra espelhamento (Jacobiano + exportação opcional de sobreposições com
  `--overlay-dir`) e sanidade de velocidade de jogadores (`--tracks`).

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
  --camera-calibration "$env:USERPROFILE\.taticanalytics\outputs\ta59\camera_motion\camera_calibration.json" `
  --validation "$env:USERPROFILE\.taticanalytics\validation\teste_partida" `
  --video "$env:USERPROFILE\Downloads\teste_partida.mp4" `
  --held-out-keyframes `
  --overlay-dir "$env:USERPROFILE\.taticanalytics\outputs\ta59\overlays" `
  --json-output "$env:USERPROFILE\.taticanalytics\outputs\ta59\report.json" `
  --markdown-output "$env:USERPROFILE\.taticanalytics\outputs\ta59\report.md"
```

### Resultados em `teste_partida.mp4` (meta: mediana ≤ 1,0 m, máximo ≤ 2,0 m)

Avaliação executada com os 12 quadros-chave somente leitura de
`~/.taticanalytics/calibration/teste_partida` e a saída gerada por `src/camera_motion.py`
na `main` (`k1 = −0,03`, `1.240/1.248` quadros calibrados, 8 descartados pela verificação
temporal). Foram usadas duas camadas complementares (ambas fora do Git):

1. **Cliques manuais do usuário nos 12 quadros-chave (91 cliques reais):**
   - *Leave-one-keyframe-out* do `camera_motion` (cada quadro-chave retirado do ajuste e
     da estimação de `k1`, medindo distâncias sobre os cliques reais daquele quadro):
     **96 distâncias** — mediana **0,190 m**, média **0,220 m**, máximo **0,684 m**
     (erro relativo mediano **0,79%**, máximo **5,33%**); **91 pontos** — mediana
     **0,185 m**, média **0,197 m**, máximo **0,544 m**. Meta atingida.
   - Validação cruzada interna por quadro (*leave-pair-out* na homografia bruta TA-58,
     `k1 = 0`): **86 distâncias** — mediana **0,448 m**, média **0,505 m**, máximo
     **1,881 m** (`Lateral superior ao topo do círculo central` no quadro `114`, `7,57%`);
     **91 pontos** (*leave-one-out*) — mediana **0,387 m**, média **0,398 m**, máximo
     **1,107 m**. Meta atingida.
2. **Marcos físicos independentes em 5 quadros (`57, 284, 568, 738, 1191`, 68 pontos):**
   medidos diretamente sobre grade de pixels em recortes ampliados 4× dos quadros brutos
   1080p (sem usar nenhuma projeção da calibração) e conferidos visualmente em folha de
   mira, cobrindo apenas interseções de linhas, quinas, bases das traves e marcas pintadas
   (gol, pequena área, marca do pênalti, fundo da grande área, marca central e quinas
   visíveis da área direita no quadro `284`):
   - **Quadro-chave `568` (11 pontos estritamente fora do ajuste do quadro, 10 distâncias):**
     homografia bruta TA-58 (`k1 = 0`) obteve mediana **0,409 m**, média **0,399 m**,
     máximo **0,840 m** (erro relativo `2,08%–5,12%`; posição: mediana `0,509 m`, máximo
     `1,097 m`). Com a correção de lente do `camera_motion` (`k1 = −0,03`), o erro caiu
     para mediana **0,183 m**, média **0,229 m**, máximo **0,530 m** (posição: mediana
     `0,261 m`, máximo `0,569 m`).
   - **Ao longo do clipe (`camera_motion` nos 4 quadros fora dos quadros-chave: `57, 284, 738, 1191`):**
     **75 distâncias** — mediana **0,162 m**, média **0,268 m**, máximo **1,291 m** (erro
     relativo mediano **0,93%**, máximo **8,83%**); **57 pontos** (deriva independente) —
     mediana **0,244 m**, média **0,313 m**, máximo **1,020 m**.

#### Erro por tipo de distância (`camera_motion`, 4 quadros intermediários `57, 284, 738, 1191`)

| Tipo de distância | N | Mediana | Média | Máximo | Erro % (med / máx) | Meta (≤1 / ≤2 m) |
| --- | ---: | ---: | ---: | ---: | ---: | :---: |
| Círculo central (raio 9,15 m / diâmetro 18,30 m) | 12 | 0,101 m | 0,101 m | 0,244 m | 0,90% / 1,64% | Sim |
| Gol (7,32 m) | 2 | 0,308 m | 0,308 m | 0,310 m | 4,21% / 4,24% | Sim |
| Grande área (16,5 × 40,32 m e meia-lua) | 17 | 0,458 m | 0,477 m | 1,291 m | 1,59% / 8,83% | Sim |
| Pequena área (5,5 × 18,32 m) | 9 | 0,195 m | 0,225 m | 0,553 m | 1,76% / 4,33% | Sim |
| Marca do pênalti (11,0 m do gol / 9,15 m do arco) | 5 | 0,337 m | 0,304 m | 0,737 m | 3,69% / 8,05% | Sim |
| Linha do meio-campo (68,0 m e segmentos) | 17 | 0,123 m | 0,149 m | 0,365 m | 0,34% / 1,39% | Sim |
| Laterais, linha de fundo e referências cruzadas | 13 | 0,276 m | 0,314 m | 0,759 m | 0,53% / 6,12% | Sim |

#### Erro por região do campo e trecho do clipe (`camera_motion`, 4 quadros intermediários)

| Recorte | Distâncias: N / mediana / média / máx. | Posição (deriva): N / mediana / média / máx. | Meta |
| --- | ---: | ---: | :---: |
| Longe da câmera (`y < 34 m`) | 37 / 0,117 / 0,227 / 0,759 m | 31 / 0,322 / 0,377 / 1,020 m | Sim |
| Faixa central (`y = 34 m`) | 1 / 0,006 / 0,006 / 0,006 m | 6 / 0,133 / 0,154 / 0,279 m | Sim |
| Perto da câmera (`y > 34 m`) | 17 / 0,150 / 0,252 / 0,736 m | 20 / 0,234 / 0,262 / 0,550 m | Sim |
| Transversal (cruza `y = 34 m`) | 20 / 0,275 / 0,371 / 1,291 m | — | Sim |
| Lado esquerdo (`x < 52,5 m`) | 44 / 0,308 / 0,368 / 1,291 m | 36 / 0,325 / 0,368 / 1,020 m | Sim |
| Linha do meio (`x = 52,5 m`) | 29 / 0,104 / 0,129 / 0,365 m | 19 / 0,170 / 0,208 / 0,550 m | Sim |
| Lado direito (`x > 52,5 m`, só quadro `284`) | 2 / 0,077 / 0,077 / 0,079 m | 2 / 0,304 / 0,304 / 0,381 m | Parcial* |
| Início (`57`, `284`) / Meio (`738`) / Fim (`1191`) | med. 0,146 / 0,195 / 0,145 m (máx. 0,832 / 1,291 / 1,224 m) | máx. 0,613 / 1,020 / 0,751 m | Sim |

\* Lado direito tem apenas 2 marcos visíveis (`right_penalty_top_inner` e `right_arc_top` no
quadro `284`, erro de posição `0,381 m` e `0,228 m`); veja as limitações abaixo.

#### Piores casos medidos

- **Quadros intermediários (`camera_motion`, marcos físicos):**
  1. Quadro `738` — abertura da meia-lua esquerda (`14,620 m`): medido `13,329 m`, erro **1,291 m (8,83%)**;
  2. Quadro `1191` — abertura da meia-lua esquerda (`14,620 m`): medido `13,396 m`, erro **1,224 m (8,37%)**;
  3. Quadro `57` — abertura da meia-lua esquerda (`14,620 m`): medido `13,788 m`, erro **0,832 m (5,69%)**;
  4. Quadro `738` — escanteio superior à grande área na linha de fundo (`13,840 m`): medido `13,081 m`, erro **0,759 m (5,48%)**;
  5. Quadro `738` — marca do pênalti ao encontro superior da meia-lua (`9,148 m`): medido `8,411 m`, erro **0,737 m (8,05%)**.
- **Validação cruzada interna TA-58 (`k1 = 0`, 12 quadros-chave):** quadro `114` e `1` —
  lateral superior ao topo do círculo central (`24,850 m`): erros **1,881 m (7,57%)** e
  **1,772 m (7,13%)**, ambos na região longe da câmera sem correção de lente.
- **Leave-one-keyframe-out (`camera_motion`, cliques reais dos 12 quadros-chave):** quadro
  `114` e `454` — quina inferior da grande área esquerda à meia-lua (`12,850 m`): erros
  **0,684 m (5,33%)** e **0,660 m (5,14%)**.

#### Verificação de espelhamento e sanidade de velocidade

- **Espelhamento:** a checagem de orientação pelo Jacobiano (`dx/du > 0`, `dy/dv > 0`,
  `det(J) > 0` e profundidade projetiva consistente) passou em **12/12** quadros-chave e
  **1.240/1.240** quadros calibrados pelo `camera_motion`. A conferência visual das
  sobreposições no início (`57`), meio (`284`, `568`, `738`) e fim (`1191`) confirmou o
  marcador vermelho `(0,0)` no canto superior esquerdo e as linhas amarelas alinhadas ao
  gramado sem inversão.
- **Velocidade de jogadores e picos implausíveis:** projetando as trilhas de pessoas dentro
  do campo (margem de `1 m`) de `teste_partida.mp4` (`yolo26n` + BoT-SORT, `127` trilhas
  com `>= 30` quadros):
  - Em janela sustentada de `0,5 s` (`15` quadros): mediana **6,5 km/h**, p95 **17,5 km/h**,
    p99 **22,7 km/h** e *sprints* reais entre **25,7 e 30,7 km/h** (dentro da faixa
    plausível de `20–40 km/h`; o máximo de **36,5 km/h** na trilha `#624`, quadros
    `551–566`, inclui um salto isolado de `1,90 m` em `562→563`).
  - Passo quadro a quadro (`19.371` passos): mediana **7,7 km/h**, p95 **28,8 km/h**, p99
    **49,2 km/h**, com **389** picos `> 40 km/h` (`2,01%`, máximo `204,9 km/h`). Apenas
    **2/389** picos coincidem com erro de continuidade da câmera `>= 0,15 m`; em todos os
    10 maiores picos (`114–205 km/h`), a continuidade da câmera ficou entre `0,001` e
    `0,103 m` (`0,1–11,1 km/h`), e nos `1.234` pares consecutivos calibrados o salto
    aparente do gramado teve mediana **2,8 km/h** (`0,026 m`), p99 **11,8 km/h** e máximo
    **19,1 km/h** (`0,176 m`). Portanto, os picos `> 40 km/h` após a rejeição temporal da
    TA-109 vêm de oscilação de caixa e trocas de ID do rastreador, não de saltos da
    calibração (suavização permanece na TA-64 e filtro de velocidade na TA-122).

### Onde a meta não é atingida e limitações

- **Pontos de tangência em curvas sem interseção falham na meta de 2,0 m:** ao incluir os
  pontos `left_arc_center`, `right_arc_center`, `center_circle_left` e `center_circle_right`
  marcados no extremo horizontal da elipse/arco projetado, o erro de posição sobe até
  **2,185 m** (`right_arc_center`, quadro `284`) e o erro de distância até **2,638 m**
  (`left_arc_top` → `left_arc_center`, quadro `738`, `32,3%`), violando o limite de `2,0 m`.
  Sob vista oblíqua, o extremo horizontal em pixels de um círculo/arco **não** coincide com
  `y = 34,0 m` (~1,5–2,2 m de deslocamento sistemático em `y`, embora `x` fique a ~0,1–0,3 m).
  Esses pontos não devem ser usados para calibração ou validação métrica.
- **Lado direito do campo permanece majoritariamente sem validação empírica:** em
  `teste_partida.mp4`, a câmera só enquadra a área direita brevemente em torno do quadro
  `284` (`~97` quadros), mostrando apenas `right_penalty_top_inner` e `right_arc_top`.
  Pequena área direita, marca do pênalti direita, gol direito e linha de fundo direita
  nunca entram em cena — não é possível afirmar que a meta de `<= 1 m / <= 2 m` vale na
  extrapolação para toda a metade direita.
- **Divergência sistemática na abertura da meia-lua esquerda:** `left_arc_chord` (`14,62 m`
  oficiais) mede consistentemente `13,33–13,79 m` (`−0,83` a `−1,29 m`) enquanto a largura
  total da grande área (`40,32 m`) mede `39,81–40,68 m` (erro `<= 0,51 m`), indicando uma
  diferença de ~1 m entre a meia-lua desenhada no vídeo e o modelo FIFA (o que também explica
  por que `left_arc_bottom` concentra os maiores resíduos nos 12 quadros-chave).
- **Lacunas temporais:** 8 quadros descartados pelo `camera_motion`
  (`[26, 27, 124, 125, 139, 140, 1079, 1106]`) não possuem matriz e não puderam ser medidos.
- **Origem das marcações independentes:** os 68 marcos físicos nos 5 quadros foram lidos
  diretamente dos pixels brutos em recortes ampliados 4× (sem sobreposição da calibração)
  por inspeção visual assistida durante esta tarefa; para o aceite humano definitivo da
  TA-109, recomenda-se repetir a sessão com `validate_calibration.py collect` (e
  `camera_motion.py --validation`) com cliques manuais independentes do usuário.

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
- rounds positions to 2 decimals, clamps deviations up to 2 metres to the
  105 × 68 metre field, and discards entities farther outside it;
- rejects duplicate ids, multiple balls, invalid teams, unknown types and
  unexpected input fields;
- validates the complete payload before replacing the output atomically.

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
precision, maximum player and ball counts, physically implausible movement,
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
- Bola: o limite de 40 km/h compara só com a bola detectada no quadro
  imediatamente anterior, exportada ou não.
- Jogadores e árbitros: o limite compara com a última posição exportada,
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

Limitações: voos de bola acima de 40 km/h não aparecem; um falso positivo de bola
custa também o quadro seguinte; trilhas fragmentadas abaixo do limiar somem; e,
embora a faixa ampliada pela TA-125 (`1..999_999` para jogadores, `1_000_000+`
para árbitros) comporte uma partida inteira de 90 minutos sem `PlayerIdRangeError`,
trilhas quebradas continuam separadas (sem união de trilhas nesta etapa). Use no
`exporter` a mesma tolerância passada em `clamp_tolerance_metres`. A etapa ainda
não está ligada a um comando do pipeline. Justificativa do limiar e demais
limitações em [`docs/README.md`](../docs/README.md#producer-export-rules-ta-122-ta-125).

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
estão no [manifesto portátil](docs/ta54/manifest.json).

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

As evidências textuais estão no [relatório da comparação](docs/ta54/REPORT.md),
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

### Integração com a exportação (fora do escopo da TA-57)

A ligação do classificador de times com o orquestrador de exportação em produção
fica deliberadamente fora desta tarefa (será integrada após o merge da TA-122 /
regras de exportação). A compatibilidade com o contrato v1 é coberta por teste
unitário (`test_excludes_goalkeeper_referee_and_ball_from_fit_and_enforces_contract`).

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
