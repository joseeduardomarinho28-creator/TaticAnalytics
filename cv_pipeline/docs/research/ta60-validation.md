# TA-60 — Validação de ausências e oclusões

Execução local em 09/12/2026 sobre a base `80f2cb4` da TA-59.
**Resultado funcional:** os 900 quadros foram processados e o JSON passou no
validador do contrato. Todas as posições de pessoas exportadas têm observação no
mesmo quadro; todos os quadros sem calibração ficaram vazios. Os encerramentos
ocorreram no 61º quadro ausente, com limite de 60 quadros.

Isso não aprova a precisão métrica do vídeo. O aceite da calibração desta gravação
continua pendente na [TA-59](ta59-ground-flow.md). Esta execução também não é uma
validação de acurácia do detector de bola.

## Insumos e reprodução

Foi usada a mesma gravação de 30 segundos e a mesma calibração final da TA-59,
`trecho_mvp.mp4`, 1920×1080, 30 FPS. Ela difere do clipe canônico
`teste_partida.mp4`, que não estava disponível neste ambiente.

O peso local `football-player-detection.pt` possui as classes `ball`, `goalkeeper`,
`player` e `referee`. Seu nome difere do padrão atual `football-player-detection-v9.pt`;
não se presume equivalência entre os pesos. A bola usou o modelo principal
(`--no-ball-model`) para concentrar este ensaio no ciclo de vida das pessoas.
A busca dedicada da bola em ladrilhos não foi repetida no ensaio completo.
O detector foi executado com `imgsz=1280`, BoT-SORT e dispositivo MPS.
Os hashes constam no [resultado estruturado](ta60-results.json).

Com o ambiente e os insumos externos preparados, a partir de `cv_pipeline`:

```sh
TA60_DATA="$HOME/.taticanalytics/ta60"
python src/main.py \
  --video "$HOME/.taticanalytics/ta109/trecho_mvp.mp4" \
  --calibration "$HOME/.taticanalytics/ta59/delivery-final/camera_calibration.json" \
  --model "$HOME/Movies/TaticAnalytics/models/football-player-detection.pt" \
  --no-ball-model --device mps --imgsz 1280 \
  --roi 0,0,1920,1050 \
  --ignore 1520,970,1920,1050 --ignore 943,650,980,695 \
  --output "$TA60_DATA/tracking.json" \
  --summary-json "$TA60_DATA/summary.json" \
  --work-dir "$TA60_DATA/work-people" --progress-every 50
```

Use um diretório de trabalho novo para uma nova execução; `--resume` reaproveita
lotes de uma execução compatível. Vídeo, pesos e lotes permanecem fora do Git.

## Resultados

| Medida | Resultado |
| --- | ---: |
| Quadros / FPS / duração | 900 / 30 / 30 s |
| Limite de ausência | 2 s / 60 quadros |
| Quadros calibrados / sem calibração | 892 / 8 |
| Identidades observadas: jogadores / árbitros | 57 / 33 |
| Identidades exportadas: jogadores / árbitros | 33 / 23 |
| Encerramentos por ausência | 63 |
| Retornos de um ID bruto já encerrado | 0 |
| Quebras por retomada | 0 |
| Observações por trilha: mediana / máximo | 16.0 / 900 |
| Trilhas observadas com menos de 15 quadros | 44 |
| Erros / avisos do validador | 0 / 34 |
| Tempo total | 376.92 s |

Os 34 avisos se dividem em `{'quality.empty_frames': 1, 'quality.repeated_position': 33}`. Posições repetidas são sinais para
revisão, mas não provam preenchimento artificial: a auditoria confirmou uma
observação atual correspondente a cada pessoa exportada.

O total de identidades excede muito a referência de 22 jogadores e um árbitro.
Há fragmentação relevante; o total acumulado não representa pessoas simultâneas.
O filtro final mantém o limite de jogadores por quadro, mas isso não reconstitui
trajetórias quebradas. Este resultado exige cautela ao interpretar distâncias e
posse por jogador físico. Ajustar detector, associação e compensação de câmera é
um trabalho posterior; a TA-60 explicita a perda, sem unir trilhas por suposição.
O encerramento também não deve ser interpretado automaticamente como saída física
do campo: pode resultar de falha de detecção ou associação.

## Revisão e verificações

- O ID interno 48 aparece no quadro 65, fica sem observação nos quadros 66–101 e
  volta no 102: lacuna de 36 quadros, inferior ao limite, mantendo a identidade.
  A revisão dos quadros 65, 80 e 102 conferiu as posições projetadas e a ausência
  de preenchimento no quadro intermediário. A montagem local está em
  `~/.taticanalytics/ta60/short-gap-review.jpg`. Essa amostra não é uma revisão
  manual contínua do vídeo nem prova reidentificação física.
- A auditoria cruzou cada pessoa do JSON com as observações dos lotes no mesmo
  quadro, usando os mapas de IDs das regras de exportação. Não encontrou posição
  inventada durante ausência.
- Todos os encerramentos registrados ocorreram exatamente após 61 quadros sem
  observação; trilhas abertas ao final não foram contadas como encerramentos.
- A auditoria confirmou que todos os quadros sem calibração têm `entities: []`.
- Os testes automatizados cobrem reutilização do ID bruto após encerramento,
  confirmação reiniciada, colisões de IDs, diferentes FPS, configuração antiga e
  nova, conflitos, lacunas de calibração, retomada e rejeição de checkpoints antigos.

Os testes sintéticos exercitam também o retorno de IDs encerrados quando esse caso
não ocorre no clipe real. O relatório distingue observações visuais de entidades
exportadas e os descartes de velocidade, trilha curta e excesso de jogadores.


## Verificação automatizada

`python -m unittest discover -s tests -q`: **368 testes, OK, 1 ignorado**.
`python -m ruff check src tests` e `git diff --check`: passaram.


### Correção do ambiente leve do CI

O padrão de 2 s exige 60 quadros a 30 FPS. O fallback anterior sem Ultralytics
só podia preservar corretamente a configuração padrão de 30 quadros, causando
falhas nos testes com detectores simulados. A resolução do YAML agora tem uma
função privada compartilhada. Os testes substituem apenas essa busca por YAMLs
temporários mínimos de BoT-SORT e ByteTrack; a leitura, aplicação de thresholds,
proteção dos arquivos e passagem do YAML preparado ao detector continuam reais.
Os templates de testes não são usados na execução com modelos reais.

A produção continua falhando explicitamente se não conseguir resolver e aplicar
uma configuração diferente dos padrões do tracker. Não há retorno silencioso de
um YAML de 30 quadros para uma configuração que exige 60.

Validação local, com os mesmos comandos do workflow:

| Ambiente | Dependências | Resultado |
| --- | --- | --- |
| Python 3.12.14 isolado | NumPy 2.4.6, OpenCV headless 4.14.0.94, Ruff 0.16.9; sem Ultralytics/PyTorch | 368 testes, OK, 1 ignorado |
| Python 3.14.6 completo | Ambiente de desenvolvimento com Ultralytics/PyTorch | 368 testes, OK, 1 ignorado |

`ruff check src scripts tests`, `ruff format --check src scripts tests` e
`git diff --check` passaram. As novas verificações cobrem os limites de 50/60/120
quadros, configuração antiga em frames, thresholds personalizados, preservação
dos templates, lookup compartilhado e erros sem dependência ou com caminho inválido.
A auditoria do clipe permanece a mesma: esta correção não altera a inferência nem
a política de identidades e não exigiu nova execução do vídeo.
