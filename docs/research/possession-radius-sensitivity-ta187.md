# TA-187 — Sensibilidade da posse ao raio de controle e à mudança de trajetória da bola

Data: 2026-12-18. Tarefa de **medição** (sem alteração nos padrões de produção: raio de `2,0 m`, confirmação de `0,3 s` e tolerância de bola ausente de `0,2 s` em `MatchConstants.java`).

## Contexto

A regra atual (`PossessionStrategy`) credita posse quando o jogador mais próximo permanece a até `2,0 m` da bola por `0,3 s` contínuos em quadros `IN_PLAY`. Em [Vidal-Codina et al. (2022, arXiv:2202.00804)](https://arxiv.org/abs/2202.00804), sobre rastreamento óptico a 25 Hz, usa-se raio de `0,5–1,0 m` e exige-se mudança de direção ou velocidade da bola para contar um ganho, descartando bolas que apenas passam perto de um jogador (ver [`video-data-trust-exploration.md`](video-data-trust-exploration.md)).

## Dados utilizados

| Clipe | Origem | Quadros | Duração `IN_PLAY` | Taxa | Observações |
| --- | --- | ---: | ---: | ---: | --- |
| `tracking_sample.json` | Amostra versionada no repositório | 30 | 0,97 s | 30 fps | Sintético; 2 times, bola a ~0,9 m do jogador |
| `metrica_10s.json` | Metrica Sports, Sample Game 1 (quadros 17–266) | 250 | 9,96 s | 25 fps | Mesmo recorte principal da [TA-162](open-tracking-validation-ta162.md) |
| `metrica_60s.json` | Metrica Sports, Sample Game 1 (quadros 17–1516) | 1.500 | 59,96 s | 25 fps | Recorte estendido para capturar mais trocas e passes |

- **Termos da amostra aberta:** seguem os termos conferidos em [`open-tracking-validation-ta162.md`](open-tracking-validation-ta162.md) (Metrica Sports Sample Game 1, uso exploratório local com arquivos fora do checkout e crédito à Metrica Sports; SHA-256 conferidos de `Home.csv` e `Away.csv`).
- **Clipes locais reais:** não havia nenhum JSON de rastreamento real em `cv_pipeline/output/` (apenas `.gitkeep`) nem em outros diretórios documentados do checkout.
- **Verdade-terreno (amostra rotulada à mão):** **não existe** amostra de posse rotulada à mão no repositório. Nenhuma verdade-terreno foi inventada.

## Método e variante experimental

A medição usa a ferramenta em escopo de teste [`PossessionSensitivityAnalyzer.java`](../../java_core/src/test/java/com/taticanalytics/research/PossessionSensitivityAnalyzer.java), sem alterar `java_core/src/main/`:

- **Regra atual (`baseline`):** executa `PossessionStrategy.perTeam()` e `PossessionStrategy.perPlayer()` com `MetricParams.forPossession(r)` para `r ∈ {0,5; 1,0; 1,5; 2,0} m` e confirmação padrão de `0,3 s`.
- **Variante experimental (`traj-change`):** mantém a mesma máquina de estados de confirmação, mas só confirma um ganho se a bola sofrer mudança de direção (`≥ 20°` quando ambas as velocidades forem `≥ 0,5 m/s`) ou variação de módulo de velocidade (`≥ 1,5 m/s`) durante a janela de controle do candidato.
- **Métricas reportadas:** totais por time (s), cobertura (`tempo creditado / tempo IN_PLAY`), número de ganhos (`gains`: transições para um possuidor não nulo), total de eventos de mudança (`events`, incluindo perdas para bola livre) e jogadores ativos com tempo > 0.

## Resultados

### 1. `tracking_sample.json` (30 quadros, 0,97 s `IN_PLAY`)

| Raio (m) | Regra | Totais por time (s) | Cobertura time (%) | Ganhos time (eventos) | Cobertura jogador (%) | Ganhos jogador (eventos) | Jogadores ativos |
| ---: | --- | --- | ---: | ---: | ---: | ---: | ---: |
| 0,5 | baseline | — | 0,0% | 0 (0) | 0,0% | 0 (0) | 0 |
| 0,5 | traj-change | — | 0,0% | 0 (0) | 0,0% | 0 (0) | 0 |
| 1,0 | baseline | T1=0,33, T2=0,37 | 72,5% | 2 (3) | 72,5% | 2 (3) | 2 |
| 1,0 | traj-change | T1=0,33, T2=0,37 | 72,5% | 2 (3) | 72,5% | 2 (3) | 2 |
| 1,5 | baseline | T1=0,40, T2=0,40 | 82,7% | 2 (3) | 82,7% | 2 (3) | 2 |
| 1,5 | traj-change | T1=0,40, T2=0,40 | 82,7% | 2 (3) | 82,7% | 2 (3) | 2 |
| 2,0 | baseline | T1=0,47, T2=0,47 | 96,6% | 2 (3) | 96,6% | 2 (3) | 2 |
| 2,0 | traj-change | T1=0,47, T2=0,47 | 96,6% | 2 (3) | 96,6% | 2 (3) | 2 |

### 2. `metrica_10s.json` (250 quadros, 9,96 s `IN_PLAY`, crédito: Metrica Sports)

| Raio (m) | Regra | Totais por time (s) | Cobertura time (%) | Ganhos time (eventos) | Cobertura jogador (%) | Ganhos jogador (eventos) | Jogadores ativos |
| ---: | --- | --- | ---: | ---: | ---: | ---: | ---: |
| 0,5 | baseline | T2=7,72 | 77,5% | 4 (7) | 77,5% | 4 (7) | 4 |
| 0,5 | traj-change | T2=7,72 | 77,5% | 4 (7) | 77,5% | 4 (7) | 4 |
| 1,0 | baseline | T2=7,92 | 79,5% | 4 (7) | 79,5% | 4 (7) | 4 |
| 1,0 | traj-change | T2=7,92 | 79,5% | 4 (7) | 79,5% | 4 (7) | 4 |
| 1,5 | baseline | T2=8,16 | 81,9% | 4 (7) | 81,9% | 4 (7) | 4 |
| 1,5 | traj-change | T2=8,16 | 81,9% | 4 (7) | 81,9% | 4 (7) | 4 |
| 2,0 | baseline | T2=8,28 | 83,1% | 4 (7) | 83,1% | 4 (7) | 4 |
| 2,0 | traj-change | T2=8,28 | 83,1% | 4 (7) | 83,1% | 4 (7) | 4 |

### 3. `metrica_60s.json` (1.500 quadros, 59,96 s `IN_PLAY`, crédito: Metrica Sports)

| Raio (m) | Regra | Totais por time (s) | Cobertura time (%) | Ganhos time (eventos) | Cobertura jogador (%) | Ganhos jogador (eventos) | Jogadores ativos |
| ---: | --- | --- | ---: | ---: | ---: | ---: | ---: |
| 0,5 | baseline | T1=7,12, T2=25,32 | 54,1% | 12 (24) | 54,1% | 12 (24) | 9 |
| 0,5 | traj-change | T1=7,12, T2=25,32 | 54,1% | 12 (24) | 54,1% | 12 (24) | 9 |
| 1,0 | baseline | T1=7,76, T2=25,84 | 56,0% | 13 (26) | 56,0% | 13 (26) | 10 |
| 1,0 | traj-change | T1=7,76, T2=25,84 | 56,0% | 13 (26) | 56,0% | 13 (26) | 10 |
| 1,5 | baseline | T1=7,92, T2=27,36 | 58,8% | 15 (28) | 58,8% | 15 (28) | 10 |
| 1,5 | traj-change | T1=7,92, T2=27,00 | 58,2% | 14 (26) | 58,2% | 14 (26) | 10 |
| 2,0 | baseline | T1=8,92, T2=28,84 | 63,0% | 19 (36) | 63,0% | 19 (36) | 11 |
| 2,0 | traj-change | T1=8,56, T2=28,04 | 61,0% | 16 (30) | 61,0% | 16 (30) | 11 |

## Principais achados

1. **Sensibilidade ao raio em jogo real (`metrica_60s.json`):** aumentar o raio de `0,5 m` para `2,0 m` eleva a cobertura em **+8,9 pontos percentuais** (`54,1% → 63,0%`) e os ganhos em **+58%** (`12 → 19`). A proporção entre os times muda pouco (`T2` vai de `78,0%` para `76,4%` do tempo creditado), mas o número de trocas cresce fortemente acima de `1,5 m`.
2. **Efeito da mudança de trajetória (`traj-change`):** em `0,5 m` e `1,0 m`, a variante coincide exatamente com o `baseline` nos três clipes. A diferença aparece justamente em `1,5 m` (−1 ganho em `metrica_60s.json`) e `2,0 m` (−3 ganhos, cobertura `63,0% → 61,0%`), confirmando que com `2,0 m` há passagens de bola próximas sem mudança de direção ou velocidade que a regra atual conta como posse.
3. **Sensibilidade em dados sintéticos (`tracking_sample.json`):** `0,5 m` zera a posse porque a distância bola–jogador na amostra é ~0,9 m; isso ilustra o risco de um raio muito apertado quando há erro de projeção/calibração.

## Limites

- **Sem verdade-terreno:** sem rótulos manuais de posse, não é possível afirmar quais dos 3 ganhos filtrados em `2,0 m` eram falsos positivos e se algum era domínio suave verdadeiro.
- **Tipo de rastreamento:** o Metrica Sample Game 1 é rastreamento óptico a 25 Hz (ruído espacial menor que o pipeline CV de câmera única/móvel do TaticAnalytics). Um raio de `0,5–1,0 m` pode subestimar fortemente a posse em saída do `cv_pipeline`.
- **Recorte curto e sem paralisações:** todos os quadros foram lidos como `IN_PLAY`, e os limiares da variante experimental (`20°`, `1,5 m/s`) não foram calibrados por validação cruzada.

## Proposta para criar uma pequena amostra rotulada à mão

1. Escolher um trecho de **60 s** de vídeo já existente no fluxo local (`teste_partida.mp4`, após gerar o JSON v1 pelo `cv_pipeline`, ou um trecho de 60 s do Metrica acompanhado de visualização 2D).
2. Anotar em CSV simples (`start_s,end_s,team_id,player_id,event_type`) apenas intervalos de posse clara e marcar explicitamente casos de `pass_by` (bola passando a < 2 m sem toque).
3. Se houver dois anotadores, medir concordância antes de usar como referência (mesmo padrão da TA-166). Com 20–30 trocas rotuladas já será possível comparar precisão/revocação entre `1,0 m`, `1,5 m`, `2,0 m` e `traj-change`.

## Recomendação para decisão

- **Manter `2,0 m` como padrão de produção por enquanto.** Sem medição em saída real do `cv_pipeline` com amostra rotulada à mão, reduzir o raio para `0,5–1,0 m` arrisca perder posses legítimas por ruído de calibração/detecção.
- **Próximo passo sugerido (caso o usuário aprove):** criar a amostra rotulada de 60 s sobre a saída real do `cv_pipeline` e reexecutar `PossessionSensitivityAnalyzer` para decidir entre manter `2,0 m`, reduzir para `1,5 m`, ou promover o filtro de mudança de trajetória (`traj-change`) como opção em `MetricParams`.

## Reprodução em PowerShell

```powershell
$d = Join-Path $env:TEMP ta187-tracking
New-Item -ItemType Directory -Force $d | Out-Null
$revision = 'e706dd506b360d69d9d123d5b8026e7294b13996'
$base = "https://raw.githubusercontent.com/metrica-sports/sample-data/$revision/data/Sample_Game_1"
foreach ($team in 'Home','Away') {
    curl.exe -fsSL "$base/Sample_Game_1_RawTrackingData_${team}_Team.csv" -o "$d/$team.csv"
}
python -m venv "$d/venv"
& "$d/venv/Scripts/python.exe" -m pip install kloppy==3.19.1
& "$d/venv/Scripts/python.exe" scripts/metrica_to_v1.py "$d/Home.csv" "$d/Away.csv" "$d/metrica_10s.json" --start 17 --count 250 --resolution 1920 1080
& "$d/venv/Scripts/python.exe" scripts/metrica_to_v1.py "$d/Home.csv" "$d/Away.csv" "$d/metrica_60s.json" --start 17 --count 1500 --resolution 1920 1080
mvn -q -f java_core/pom.xml test dependency:build-classpath "-Dmdep.outputFile=target/ta187-classpath.txt"
$cp = "java_core/target/test-classes;java_core/target/classes;$(Get-Content java_core/target/ta187-classpath.txt -Raw)"
java --class-path "$cp" com.taticanalytics.research.PossessionSensitivityAnalyzer tracking_sample.json "$d/metrica_10s.json" "$d/metrica_60s.json" --json "$d/results.json"
```
