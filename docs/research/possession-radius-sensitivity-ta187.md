# TA-187 — Sensibilidade da posse ao raio de controle e à mudança de trajetória da bola

Data: 2026-12-18. Tarefa de **medição** (sem alteração nos padrões de produção: raio de `2,0 m`, confirmação de `0,3 s` e tolerância de bola ausente de `0,2 s` em `MatchConstants.java`).

## Contexto

A regra atual (`PossessionStrategy`) credita posse quando o jogador mais próximo permanece a até `2,0 m` da bola por `0,3 s` contínuos em quadros `IN_PLAY`. Em [Vidal-Codina et al. (2022, arXiv:2202.00804, §2.3.3)](https://arxiv.org/abs/2202.00804), sobre rastreamento óptico a 25 Hz, usa-se raio de `0,5–1,0 m` e exige-se mudança de direção ou velocidade da bola para contar um ganho, descartando bolas que apenas passam perto de um jogador (ver [`video-data-trust-exploration.md`](video-data-trust-exploration.md)).

## Dados utilizados

| Clipe | Origem | Quadros | Duração `IN_PLAY` | Taxa | Observações |
| --- | --- | ---: | ---: | ---: | --- |
| `tracking_sample.json` | Amostra versionada no repositório | 30 | 0,97 s | 30 fps | Sintético; 2 times, bola a ~0,9 m do jogador |
| `metrica_10s.json` | Metrica Sports, Sample Game 1 (quadros 17–266) | 250 | 9,96 s | 25 fps | Mesmo recorte principal da [TA-162](open-tracking-validation-ta162.md); **aninhado** no início do recorte de 60 s |
| `metrica_60s.json` | Metrica Sports, Sample Game 1 (quadros 17–1516) | 1.500 | 59,96 s | 25 fps | Recorte estendido que inclui `metrica_10s.json` e captura mais transições de posse |

- **Termos da amostra aberta:** seguem os termos conferidos em [`open-tracking-validation-ta162.md`](open-tracking-validation-ta162.md) (Metrica Sports Sample Game 1, uso exploratório local com arquivos fora do checkout e crédito à Metrica Sports; SHA-256 conferidos de `Home.csv` e `Away.csv`).
- **Clipes locais reais:** não havia nenhum JSON de rastreamento real em `cv_pipeline/output/` (apenas `.gitkeep`) nem em outros diretórios documentados do checkout.
- **Verdade-terreno (amostra rotulada à mão):** **não existe** amostra de posse rotulada à mão no repositório. Nenhuma verdade-terreno foi inventada.

## Método e variante experimental

A medição usa a ferramenta em escopo de teste [`PossessionSensitivityAnalyzer.java`](../../java_core/src/test/java/com/taticanalytics/research/PossessionSensitivityAnalyzer.java), sem alterar `java_core/src/main/` e restrita a confirmações positivas (`confirmationSeconds > 0`):

- **Regra atual (`baseline`):** executa `PossessionStrategy.perTeam()` e `PossessionStrategy.perPlayer()` com `MetricParams.forPossession(r)` para `r ∈ {0,5; 1,0; 1,5; 2,0} m` e confirmação padrão de `0,3 s`.
- **Variante experimental (`traj-change`), adaptação de Vidal-Codina et al. (§2.3.3):** o artigo original compara direções de entrada/saída ao longo de uma sequência de controle do mesmo jogador, ou velocidades de entrada/saída localmente em qualquer quadro. Esta adaptação espelha a máquina de estados de confirmação positiva de `PossessionStrategy` usando um **episódio de candidato pendente** (*pending candidate episode*):
  - Enquanto o candidato permanece pendente dentro de `r`, o analisador trava (*latch*) um sinalizador de mudança de trajetória se qualquer par de velocidades adjacentes ou `(velocidade_entrada, velocidade_atual)` atingir mudança de direção `≥ 20°` (com ambas as velocidades `≥ 0,5 m/s`) ou variação de módulo de velocidade `≥ 1,5 m/s`.
  - O gatilho pode ocorrer após `0,3 s` (gatilho tardio); ao confirmar, credita retroativamente toda a duração acumulada do episódio pendente.
  - No modo por time, quadros consecutivos dentro de `r` podem acumular sob a mesma chave de time entre companheiros diferentes, espelhando `PossessionStrategy.perTeam()`.
- **Definições das métricas:**
  - **Cobertura:** `tempo creditado / denominador`, onde o denominador é o tempo decorrido positivo válido entre quadros `IN_PLAY` consecutivos (incluindo intervalos com bola ausente). Lacunas de bola ausente pausam o crédito de tempo enquanto preservam o estado até a tolerância de `0,2 s`, e reiniciam o estado acima dela.
  - **Ganhos (`G`):** entradas em uma chave de dono confirmado não nula (inclui a aquisição inicial a partir de bola livre, reaquisições após bola livre e trocas diretas a partir de outro dono).
  - **Perdas (`P`):** transições de um dono confirmado não nulo para `null` (bola livre ou lacuna acima da tolerância).
  - **Trocas diretas (`T`):** transições diretas de um dono confirmado não nulo para outro dono confirmado não nulo distinto (sem passar por `null`).
  - No modo por time, a chave observada é `teamId`: entregas diretas entre companheiros **não** contam como ganho ou troca de time; quando a bola sai do raio em um passe entre companheiros, ocorre uma perda (`P`) seguida de nova aquisição (`G`) do mesmo time.

## Resultados

### 1. `tracking_sample.json` (30 quadros, 0,97 s `IN_PLAY`)

| Raio (m) | Regra | Totais por time (s) | Cobertura time (%) | Time G / P / T | Cobertura jogador (%) | Jogador G / P / T | Jogadores ativos |
| ---: | --- | --- | ---: | ---: | ---: | ---: | ---: |
| 0,5 | baseline | — | 0,0% | 0 / 0 / 0 | 0,0% | 0 / 0 / 0 | 0 |
| 0,5 | traj-change | — | 0,0% | 0 / 0 / 0 | 0,0% | 0 / 0 / 0 | 0 |
| 1,0 | baseline | T1=0,33, T2=0,37 | 72,5% | 2 / 1 / 0 | 72,5% | 2 / 1 / 0 | 2 |
| 1,0 | traj-change | T1=0,33, T2=0,37 | 72,5% | 2 / 1 / 0 | 72,5% | 2 / 1 / 0 | 2 |
| 1,5 | baseline | T1=0,40, T2=0,40 | 82,7% | 2 / 1 / 0 | 82,7% | 2 / 1 / 0 | 2 |
| 1,5 | traj-change | T1=0,40, T2=0,40 | 82,7% | 2 / 1 / 0 | 82,7% | 2 / 1 / 0 | 2 |
| 2,0 | baseline | T1=0,47, T2=0,47 | 96,6% | 2 / 1 / 0 | 96,6% | 2 / 1 / 0 | 2 |
| 2,0 | traj-change | T1=0,47, T2=0,47 | 96,6% | 2 / 1 / 0 | 96,6% | 2 / 1 / 0 | 2 |

### 2. `metrica_10s.json` (250 quadros, 9,96 s `IN_PLAY`, aninhado em `metrica_60s.json`; crédito: Metrica Sports)

| Raio (m) | Regra | Totais por time (s) | Cobertura time (%) | Time G / P / T | Cobertura jogador (%) | Jogador G / P / T | Jogadores ativos |
| ---: | --- | --- | ---: | ---: | ---: | ---: | ---: |
| 0,5 | baseline | T2=7,72 | 77,5% | 4 / 3 / 0 | 77,5% | 4 / 3 / 0 | 4 |
| 0,5 | traj-change | T2=7,72 | 77,5% | 4 / 3 / 0 | 77,5% | 4 / 3 / 0 | 4 |
| 1,0 | baseline | T2=7,92 | 79,5% | 4 / 3 / 0 | 79,5% | 4 / 3 / 0 | 4 |
| 1,0 | traj-change | T2=7,92 | 79,5% | 4 / 3 / 0 | 79,5% | 4 / 3 / 0 | 4 |
| 1,5 | baseline | T2=8,16 | 81,9% | 4 / 3 / 0 | 81,9% | 4 / 3 / 0 | 4 |
| 1,5 | traj-change | T2=8,16 | 81,9% | 4 / 3 / 0 | 81,9% | 4 / 3 / 0 | 4 |
| 2,0 | baseline | T2=8,28 | 83,1% | 4 / 3 / 0 | 83,1% | 4 / 3 / 0 | 4 |
| 2,0 | traj-change | T2=8,28 | 83,1% | 4 / 3 / 0 | 83,1% | 4 / 3 / 0 | 4 |

### 3. `metrica_60s.json` (1.500 quadros, 59,96 s `IN_PLAY`; crédito: Metrica Sports)

| Raio (m) | Regra | Totais por time (s) | Cobertura time (%) | Time G / P / T | Cobertura jogador (%) | Jogador G / P / T | Jogadores ativos |
| ---: | --- | --- | ---: | ---: | ---: | ---: | ---: |
| 0,5 | baseline | T1=7,12, T2=25,32 | 54,1% | 12 / 12 / 0 | 54,1% | 12 / 12 / 0 | 9 |
| 0,5 | traj-change | T1=7,12, T2=25,32 | 54,1% | 12 / 12 / 0 | 54,1% | 12 / 12 / 0 | 9 |
| 1,0 | baseline | T1=7,76, T2=25,84 | 56,0% | 13 / 13 / 0 | 56,0% | 13 / 13 / 0 | 10 |
| 1,0 | traj-change | T1=7,76, T2=25,84 | 56,0% | 13 / 13 / 0 | 56,0% | 13 / 13 / 0 | 10 |
| 1,5 | baseline | T1=7,92, T2=27,36 | 58,8% | 14 / 13 / 1 | 58,8% | 15 / 13 / 2 | 10 |
| 1,5 | traj-change | T1=7,92, T2=27,00 | 58,2% | 13 / 12 / 1 | 58,2% | 14 / 12 / 2 | 10 |
| 2,0 | baseline | T1=8,92, T2=28,84 | 63,0% | 18 / 17 / 1 | 63,0% | 19 / 17 / 2 | 11 |
| 2,0 | traj-change | T1=8,56, T2=28,04 | 61,0% | 15 / 14 / 1 | 61,0% | 16 / 14 / 2 | 11 |

## Principais achados

1. **Sensibilidade ao raio em jogo real (`metrica_60s.json`):** aumentar o raio de `0,5 m` para `2,0 m` no `baseline` eleva a cobertura em **+8,9 pontos percentuais** (`54,1% → 63,0%`), os ganhos de time em **+50%** (`12 → 18`) e os ganhos de jogador em **+58%** (`12 → 19`). A fatia de `T2` no tempo creditado varia pouco (`78,1%` em `0,5 m` para `76,4%` em `2,0 m`), enquanto o número de ganhos e perdas cresce acima de `1,5 m`.
2. **Efeito da mudança de trajetória (`traj-change`):** em `0,5 m` e `1,0 m`, os agregados medidos coincidem exatamente com o `baseline` nos três clipes. Em `metrica_60s.json`, a regra produziu **1 ganho contado a menos** em `1,5 m` (`14 → 13` por time; `15 → 14` por jogador) e **3 ganhos contados a menos** em `2,0 m` (`18 → 15` por time; `19 → 16` por jogador; cobertura `63,0% → 61,0%`). Como um filtro de porta pode atrasar crédito, deslocar eventos ou alterar estado subsequente, o desfecho individual de cada evento e a acurácia permanecem desconhecidos sem verdade-terreno.
3. **Sensibilidade em dados sintéticos (`tracking_sample.json`):** `0,5 m` zera a posse porque a distância bola–jogador na amostra é ~0,9 m; isso ilustra o risco de um raio muito apertado quando há erro de projeção/calibração.

## Limites

- **Sem verdade-terreno:** sem rótulos manuais de posse, não é possível classificar a acurácia nem afirmar quais eventos diferiram entre `baseline` e `traj-change` em `1,5–2,0 m`.
- **Tipo de rastreamento:** o Metrica Sample Game 1 é rastreamento óptico a 25 Hz; espera-se ruído espacial menor do que no pipeline CV de câmera única/móvel do TaticAnalytics (comparação não medida neste trabalho). Um raio de `0,5–1,0 m` pode subestimar fortemente a posse em saída do `cv_pipeline`.
- **Assunção de `IN_PLAY` na importação:** o conversor `metrica_to_v1.py` não traz um sinal verificado de paralisações, portanto todos os quadros foram importados como `IN_PLAY`. Além disso, `metrica_10s.json` é um subconjunto de `metrica_60s.json`, e os limiares da variante experimental (`20°`, `1,5 m/s`) não foram calibrados por validação cruzada.

## Proposta para criar uma pequena amostra rotulada à mão

1. Escolher um trecho de **60 s** de vídeo já existente no fluxo local (`teste_partida.mp4`, após gerar o JSON v1 pelo `cv_pipeline`) ou um trecho de 60 s do Metrica acompanhado de visualização 2D. Em rótulos feitos apenas sobre 2D/óptico onde toque ou altura da bola não podem ser confirmados visualmente, marcar a primeira passada como **provisória**.
2. Anotar em CSV simples (`start_s,end_s,team_id,player_id,event_type`) intervalos de posse clara e marcar explicitamente casos de `pass_by` (bola passando a < 2 m sem toque).
3. Se houver dois anotadores, medir concordância antes de usar como referência (mesmo padrão da TA-166). Tratar **20–30 anotações** como um **piloto** inicial para comparar `1,0 m`, `1,5 m`, `2,0 m` e `traj-change` antes de escalar a amostra.

## Recomendação para decisão

- **Manter `2,0 m` como padrão de produção por enquanto**, aguardando evidência anotada sobre saída real do `cv_pipeline`. Reduzir o raio para `0,5–1,0 m` sem essa validação arrisca perder posses legítimas por ruído de calibração/detecção.
- **Próximo passo sugerido (caso o usuário aprove):** executar o piloto de 20–30 anotações sobre saída real do `cv_pipeline` e reexecutar `PossessionSensitivityAnalyzer` para decidir entre manter `2,0 m`, reduzir para `1,5 m`, ou promover o filtro de mudança de trajetória (`traj-change`) como opção em `MetricParams`.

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
