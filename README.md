# TaticAnalytics

TaticAnalytics turns football tracking data into player distance and top speed, ball possession by player and team, and player heatmaps. The Java core runs these calculations from the console or as a REST API. The Python computer-vision tools inspect video, calibrate the pitch, detect objects in a single frame, and export and validate tracking JSON from prepared observations.

**[Explore the documentation](docs/README.md)** · [Report a bug or request a feature](https://github.com/joseeduardomarinho28-creator/TaticAnalytics/issues)

## Table of Contents

- [About the Project](#about-the-project)
  - [Built With](#built-with)
- [Getting Started](#getting-started)
  - [Prerequisites](#prerequisites)
  - [Installation](#installation)
- [Usage](#usage)
- [Design Patterns](#design-patterns)
- [Dados de entrada](#dados-de-entrada)
  - [Contrato JSON de tracking v1](#contrato-json-de-tracking-v1)
- [Roadmap](#roadmap)
- [Contributing](#contributing)
- [License](#license)
- [Contact](#contact)
- [Acknowledgments](#acknowledgments)

## About the Project

The [Java core](java_core/) ships with a sample match dataset. Its console app can export player stats to CSV, and its REST endpoints serve metrics for the bundled sample. The [CV pipeline](cv_pipeline/) provides tools for preparing and validating data against the [v1 tracking JSON contract](#contrato-json-de-tracking-v1).

The desktop frontend is in development. The confirmed architecture uses JavaFX 21, FXML, and Scene Builder, with the desktop client calling the TaticAnalytics REST API over HTTP. [Frontend architecture decision (TA-87)](docs/README.md#frontend-architecture-decision-ta-87)

### Built With

- **Java 17, Maven, Spring Boot, Jackson, and JUnit 5** for the analytics engine, REST API, and Java tests. [Maven configuration](java_core/pom.xml)
- **Python 3.12, OpenCV, and Ultralytics YOLO** for video inspection, pitch calibration, and single-frame detection. [Python dependencies](cv_pipeline/requirements.in)

## Getting Started

### Prerequisites

- Git, JDK 17 or newer, and Maven for the Java core.
- Python 3.12 recommended for the optional computer-vision tools.

### Installation

Clone the repository and run the Java tests and API from `java_core`.

```bash
git clone https://github.com/joseeduardomarinho28-creator/TaticAnalytics.git
cd TaticAnalytics/java_core
mvn test
mvn spring-boot:run
```

The API listens on port `8080`. To use the computer-vision tools, follow the [Python 3.12 setup guide](cv_pipeline/README.md#instalação-limpa).

## Usage

With the server running, open this URL or run the command in a second terminal. It returns distance in meters and top speed in m/s and km/h for player 7 in the sample.

```bash
curl http://localhost:8080/api/v1/analytics/player/7/stats
```

On Windows PowerShell, use `curl.exe`. See [Running the Project](docs/README.md#running-the-project) for console and CSV usage and the [REST API reference](docs/README.md#rest-api) for possession, heatmaps, and query parameters.

## Design Patterns

The Java core applies seven patterns. The [Design Patterns guide](docs/README.md#design-patterns) holds the full notes, trade-offs, and canonical Mermaid diagrams for Strategy and Observer.

- **[Strategy](docs/README.md#design-pattern-strategy-ta-77)** — `MetricCalculationStrategy<T>`, `MetricParams`, `DistanceSpeedStrategy`, `PossessionStrategy`, and `HeatmapStrategy` (`com.taticanalytics.service.strategy`), delegated by `AnalyticsService` (`com.taticanalytics.service`): isolates each metric algorithm behind one contract and avoids duplicating possession logic between player and team views.
- **[Observer](docs/README.md#observer-pattern-ta-78)** — `PossessionObserver`, `PossessionTimelineObserver`, and `PossessionChangeEvent` (`com.taticanalytics.service.event`) with `PossessionStrategy` (`com.taticanalytics.service.strategy`), exposed for per-player possession through `AnalyticsService`: builds a possession timeline during the same calculation pass without changing the `Map<Integer, Double>` return contract or rescanning frames.
- **[Data Transfer Object (DTO)](docs/README.md#data-transfer-object-dto)** — `TrackingFileDTO`, `FrameDataDTO`, and `EntityDTO` (`com.taticanalytics.io.dto`), mapped by `JsonFrameParser` (`com.taticanalytics.io`): isolates Jackson deserialization and nullable wrapper fields from the domain model so missing JSON values are detected instead of silently defaulting to zero.
- **[Informal factory](docs/README.md#entity-selection-informal-factory)** — `JsonFrameParser.mapEntity` (`com.taticanalytics.io`): centralizes required-field checks, coordinate sanitization, and `type`-based instantiation of `Player`, `Ball`, or `Referee` in one `switch` before frame integrity checks, avoiding a factory hierarchy for three subtypes.
- **[Immutable objects](docs/README.md#immutable-objects)** — `PossessionChangeEvent` (`com.taticanalytics.service.event`), `MetricParams` (`com.taticanalytics.service.strategy`), `PlayerStats`, and `TrackedEntitySummary` (`com.taticanalytics.model`): prevents observers, callers, or serialization code from mutating published events, calculation inputs, or computed results after construction.
- **[Dependency injection](docs/README.md#dependency-injection)** — `AnalyticsController` (`com.taticanalytics.controller`) receiving `AnalyticsService` and `MatchStore` (`com.taticanalytics.service`), and `MatchStore` receiving `JsonFrameParser` (`com.taticanalytics.io`): declares Spring collaborators explicitly via `final` constructor parameters, simplifying unit tests and `@MockBean` substitution.
- **[Centralized error handling](docs/README.md#centralized-error-handling)** — `GlobalExceptionHandler` (`com.taticanalytics.exception`): maps API exceptions to consistent JSON error payloads and server-side logging rules in one `@ControllerAdvice` instead of repeating `try`/`catch` blocks across endpoints.

## Dados de entrada

O pipeline de visão computacional (CV) exporta as observações em JSON para o núcleo Java. O console e a API carregam a [amostra incluída no Java](java_core/src/main/resources/tracking_sample.json), também disponível na [raiz do repositório](tracking_sample.json). Em Java, use `JsonFrameParser.loadFromFile(Path)` para carregar um arquivo externo.

### Contrato JSON de tracking v1

O acordo v1 foi proposto em 24/09/2026 e consolidado na revisão de 26/09/2026. O arquivo deve ser gravado em **UTF-8 sem BOM** e não possui campo de versão explícito no JSON: a versão v1 é implícita na estrutura fixa abaixo. A raiz contém exatamente `match_info` e `frames`, e cada objeto contém apenas os campos da tabela. Acrescentar ou alterar campos (como `confidence` ou um campo de versão) exige novo acordo entre as frentes de CV e Java e uma nova versão do contrato. [Revisão do contrato (TA-50)](https://linear.app/taticanalytics/issue/TA-50/fechar-com-o-bruno-o-contrato-de-dados-cv-java-v1)

#### Acordo do formato (TA-50)

| Campo | Tipo JSON | Obrigatório | Unidade | Regra |
| --- | --- | --- | --- | --- |
| `match_info` | Objeto | Sim | — | Metadados do vídeo de origem para auditoria. Os cálculos Java usam os timestamps dos frames. |
| `match_info.video_name` | String | Sim | — | Nome do vídeo. Deve conter texto não vazio. |
| `match_info.frame_rate` | Número | Sim | Frames por segundo (fps) | Finito e maior que zero. |
| `match_info.resolution` | Objeto | Sim | — | Resolução do vídeo de origem. |
| `match_info.resolution.width`, `match_info.resolution.height` | Inteiro | Sim, ambos | Pixels | Largura e altura positivas. |
| `frames` | Array de objetos | Sim | — | Pelo menos um item, em ordem de decodificação. |
| `frames[].frame_id` | Inteiro | Sim | — | Começa em `1` e aumenta de um em um, sem lacunas. |
| `frames[].timestamp` | Número | Sim | Segundos | Finito e estritamente crescente, contado desde o início do arquivo/trecho exportado (relativo ao frame `1`, mesmo em recortes de um vídeo maior). Use `frame_id / frame_rate` arredondado a três casas decimais. |
| `frames[].entities` | Array de objetos | Sim | — | Até 22 jogadores e no máximo uma bola por frame. Árbitros são opcionais e sem limite máximo definido no acordo. Use `[]` quando o frame estiver vazio. |
| `entities[].id` | Inteiro | Sim | — | Único por frame entre todos os tipos. Bola `0`, jogador com ID do tracker a partir de `1` (sem teto superior reservado no acordo) e árbitro a partir de `1000`. Para interoperabilidade com o Java (`Integer`), deve caber em inteiro de 32 bits com sinal (até `2147483647`). |
| `entities[].type` | String | Sim | — | `ball`, `player` ou `referee`, em minúsculas. Goleiros usam `player`. |
| `entities[].team_id` | Inteiro ou `null` | Sim, inclusive quando `null` | — | Para jogadores, inteiro `1` ou `2` — nunca `0` nem `null`. Bola e árbitro usam `null`. Se o classificador usar classes `0`/`1`, a conversão para `1`/`2` precisa ser feita antes de emitir o JSON (no exportador Python, ativando explicitamente a opção zero-based). |
| `entities[].x`, `entities[].y` | Número | Sim, ambos | Metros | Finitos e arredondados a duas casas decimais. `x` vai de `0` a `105` e `y` de `0` a `68`, com os limites inclusos. |

**Coordenadas e referência:** o pipeline converte pixels para metros em um campo de 105 × 68 m. A origem `(0, 0)` fica no canto superior esquerdo do campo visto pela câmera principal, posicionada na lateral. `x` cresce para a direita ao longo do comprimento e `y` cresce para baixo em direção à lateral mais próxima da câmera. A linha de fundo `x = 0` é uma referência geométrica, independente do time. Para jogadores, usa-se o ponto dos pés, no centro inferior da caixa de detecção. A resolução do vídeo serve apenas como metadado. [Calibração do campo](cv_pipeline/README.md#calibração-do-campo-ta-58)

**Frames, ausências e continuidade:** processe todos os frames do trecho, sem amostragem. Se uma entidade estiver ausente (por oclusão, falha de detecção ou saída do enquadramento), omita-a do frame e preserve apenas as observações disponíveis, sem repetir posições, estimar ou interpolar. Em frames sem detecções ou sem calibração confiável, mantenha `frame_id` e `timestamp` e escreva `"entities": []`. Distância, velocidade e heatmap acumulam apenas em pares de frames consecutivos nos quais o mesmo ID aparece. A ausência da bola encerra a posse em curso. [Regra de continuidade](docs/README.md#frame-continuity-rule)

**Estabilidade de IDs:** pela invariante acordada na TA-50, o mesmo `id` em frames consecutivos representa o mesmo objeto físico. Em oclusões temporárias, omita a entidade nos frames ausentes; mantenha o `id` apenas se o tracker preservar o rastro ao reaparecer. A reidentificação está fora do v1: quando o tracker perde o objeto (por oclusão prolongada ou saída do enquadramento), o objeto recebe um novo `id` ao voltar e as métricas dos dois rastros ficam separadas.

**Câmera móvel:** a origem e os eixos permanecem fixos no campo. Giros e zoom exigem calibração assistida em quadros-chave e atualização da transformação entre eles. Jogadores fora do enquadramento ficam ausentes do JSON, e as estatísticas cobrem os intervalos em que cada jogador foi observado, com cobertura parcial da partida. [Propagação da calibração (TA-109)](https://linear.app/taticanalytics/issue/TA-109/acompanhar-o-movimento-da-camera-propagar-a-calibracao-entre-frames)

#### Lacunas em aberto no acordo v1 (TA-50)

Os pontos abaixo **não têm regra fechada na TA-50**. Esta documentação registra apenas o estado atual sem prescrever mudança de contrato; qualquer definição ou ajuste de comportamento exige alinhamento próprio entre as frentes:

- **Limite de 40 km/h (bola, jogadores e árbitros):** o acordo TA-50 não estabelece teto de velocidade. Porém, o validador Python atual rejeita qualquer deslocamento acima de 40 km/h entre frames consecutivos **para todos os tipos de entidade — incluindo bola e árbitro** — e o exportador Python bloqueia a gravação do arquivo inteiro quando isso ocorre. Um passe ou chute comum (por exemplo, a bola percorrendo `0,67 m` em um frame a 30 fps = `72,36 km/h`) impede a exportação hoje. Omitir ou alterar posições para passar no validador não tem respaldo no acordo v1.
- **Colisão de IDs entre jogador e árbitro:** o acordo exige unicidade por frame e define `>= 1` (sem teto) para jogadores e `>= 1000` para árbitros, mas não define quem renumera nem qual política aplicar se o ID do tracker de um jogador alcançar a faixa `>= 1000`. No estado atual, o exportador remapeia árbitros para `1000 + tracker_id` sem renumerar colisões e aborta a exportação inteira se houver duplicidade no mesmo frame.
- **Jogador com time indeterminado:** o acordo exige `team_id` `1` ou `2` para todo `player`, mas não define o que o produtor deve fazer quando o classificador não consegue decidir o time de um jogador detectado. Hoje, enviar `null` ou omitir o campo faz o exportador e o validador falharem e leva o leitor Java a rejeitar o arquivo inteiro.
- **Reciclagem de ID aposentado após intervalo:** o acordo define a invariante de identidade em frames consecutivos, mas não especifica validação de unicidade global para um ID já encerrado que volte a aparecer após uma lacuna de frames. Hoje, nem o validador Python nem o leitor Java bloqueiam a reutilização de um ID após um frame de intervalo (mesmo em outro time ou posição), mas as métricas Java agregam cada jogador pelo `id` no arquivo inteiro — somando rastros de objetos distintos se o ID for reciclado.
- **Ponto de referência de bola e árbitro:** o acordo define o ponto dos pés (centro inferior da caixa) apenas para jogadores; não há definição formal na TA-50 para bola e árbitro.

#### Exemplo válido

O primeiro frame contém a bola, dois jogadores e um árbitro. O segundo preserva o instante do vídeo mesmo sem detecções.

```json
{
  "match_info": {
    "video_name": "trecho_mvp.mp4",
    "frame_rate": 30,
    "resolution": { "width": 1920, "height": 1080 }
  },
  "frames": [
    {
      "frame_id": 1,
      "timestamp": 0.033,
      "entities": [
        { "id": 0, "type": "ball", "team_id": null, "x": 38.2, "y": 30.5 },
        { "id": 7, "type": "player", "team_id": 1, "x": 30.2, "y": 12.8 },
        { "id": 12, "type": "player", "team_id": 2, "x": 41.7, "y": 25.3 },
        { "id": 1003, "type": "referee", "team_id": null, "x": 48.0, "y": 40.1 }
      ]
    },
    { "frame_id": 2, "timestamp": 0.067, "entities": [] }
  ]
}
```

#### Comportamento observado: exportação, validação e leitura

O comportamento implementado hoje nos componentes difere em alguns pontos do acordo acima (seja por restrições extras do produtor, seja por tolerâncias do consumidor Java que **não** são regras de produção):

- **Exportador Python ([`exporter.py`](cv_pipeline/src/exporter.py)):** recebe observações já convertidas para metros, um item por frame decodificado, e grava em UTF-8 sem BOM. Por padrão, limita coordenadas até `2,0 m` fora do campo para a borda e descarta entidades acima dessa margem (`> 2,0 m`). Remapeia bola para `0` e árbitros para `1000 + tracker_id`, mantendo o `tracker_id` dos jogadores sem renumerar colisões: se um jogador (ex.: `1003`) colidir com um árbitro remapeado (ex.: tracker `3` -> `1003`) no mesmo frame, lança `ExportContractError` e aborta o arquivo. A conversão de `team_id` `0`/`1` para `1`/`2` **não é automática**: exige `team_ids_zero_based=True` na API ou `--team-ids-zero-based` na CLI; por padrão, `0`, `null` ou valor fora de `{1, 2}` em jogador aborta a exportação. Antes de gravar, executa o validador interno sobre o documento inteiro e recusa gravar (`ExportContractError`) diante de qualquer erro — inclusive velocidade acima de `40 km/h` na bola ou no árbitro. [Instruções de exportação](cv_pipeline/README.md#exportação-e-validação-do-json-ta-61-e-ta-62)
- **Validador Python ([`validate_output.py`](cv_pipeline/src/validate_output.py)):** lê o arquivo em **UTF-8 sem BOM** (UTF-8 com BOM falha com erro de sintaxe `Unexpected UTF-8 BOM`). Exige chaves exatas em todos os níveis, sequência contínua de `frame_id` desde `1`, no máximo 22 jogadores e 1 bola por frame (aceita múltiplos árbitros) e `timestamp` dentro de `0,002 s` de `round(frame_id / frame_rate, 3)` — rejeitando timestamps absolutos de um recorte (ex.: `150.033` no frame `1`). Para o mesmo `id` em dois frames consecutivos, rejeita mudança de tipo (`entity.type_changed`, inclusive em colisão jogador/árbitro entre frames adjacentes) e velocidades acima de `40 km/h` (`physical.speed`), calculadas com `frame_rate`, **para qualquer tipo (jogador, bola ou árbitro)**. Não verifica o limite de 32 bits em `id` nem reutilização de um `id` após uma lacuna entre frames. Em `team_id` de jogador, aceita `1.0` e `2.0`, embora o acordo e o exportador exijam inteiros. Frames vazios, posições repetidas em frames consecutivos e coordenadas com mais de duas casas decimais geram avisos (mantendo código de saída `0`).
- **Leitor e motor Java (`JsonFrameParser` e estratégias):**
  - **Rejeita o arquivo inteiro (`IOException`):** campos desconhecidos na raiz, no frame ou na entidade; JSON malformado; inteiros que excedam 32 bits (`Integer`, como `id` ou `frame_id` acima de `2147483647`); ausência ou valor `null` em `frames`, em item de frame, em `frame_id`, em `timestamp` (ou valor não finito), em item de entidade, em `type`, `id`, `x`, `y` ou em `team_id` de um `player`.
  - **Descarta apenas a entidade (mantendo o frame, com `WARN`):** coordenadas além da margem de `2,0 m` fora do campo (ou não finitas; até `2,0 m` são limitadas à borda), jogador com `team_id` inteiro presente fora de `{1, 2}` (ex.: `0` ou `3`), bola excedente no mesmo frame (a primeira vence) ou `id` duplicado no mesmo frame (a primeira entidade vence).
  - **Tolerâncias do consumidor (não use na produção):** aceita UTF-8 com BOM, `match_info` ausente ou com estrutura livre, `frames: []`, `entities` ausente ou `null`, variações de maiúsculas em `type`, tipos desconhecidos (ignorados com `WARN`), `team_id` não nulo em bola ou árbitro (desconsiderado), múltiplos árbitros, timestamps com deslocamento absoluto (ex.: `150.033`) e coerções padrão do Jackson — como strings numéricas (`id: "7"`) e truncamento decimal para inteiro (`team_id: 1.7` vira `1`), além de `"NaN"`/`"Infinity"` nas coordenadas (descartados por entidade). Não aplica checagens de sequência de `frame_id`, faixas de IDs, limite de 22 jogadores ou teto de 40 km/h.
  - **Agregação nas métricas:** distância, velocidade, heatmap e posse por jogador filtram pelo `id` de `Player` no arquivo inteiro (acumulando apenas entre frames consecutivos); se o mesmo `id` for reutilizado após uma lacuna para outro jogador, os dois rastros se somam no mesmo resultado. [Validação na leitura Java](docs/README.md#validation-on-load-ta-76)

#### Como validar o exemplo

Salve o bloco JSON acima como `tracking_example.json` em **UTF-8 sem BOM** na raiz do repositório e rode o validador. O exemplo é válido e gera um aviso pelo frame vazio. Para validar a amostra incluída no repositório, substitua por `tracking_sample.json`. Código de saída `0` indica que o arquivo passou (inclusive com avisos) e `1` indica erros.

No Windows PowerShell (inclusive PowerShell 5.1, em que `Set-Content -Encoding utf8` grava BOM e faz o validador falhar com `Unexpected UTF-8 BOM`), extraia o bloco em UTF-8 sem BOM e valide a partir da raiz do repositório:

```powershell
$md = Get-Content -Raw -Encoding UTF8 .\README.md
$json = [regex]::Match($md, '(?s)```json\r?\n(.*?)```').Groups[1].Value
[System.IO.File]::WriteAllText((Join-Path (Get-Location).ProviderPath 'tracking_example.json'), $json, (New-Object System.Text.UTF8Encoding $false))
python cv_pipeline/src/validate_output.py tracking_example.json
```

Em macOS/Linux (ou depois de salvar `tracking_example.json` manualmente em UTF-8 sem BOM):

```bash
python cv_pipeline/src/validate_output.py tracking_example.json
```

## Roadmap

- [x] Validate analytics query parameters for possession and heatmaps. [TA-68](https://github.com/joseeduardomarinho28-creator/TaticAnalytics/issues/28)
- [ ] Set up the initial JavaFX desktop module. In progress. [TA-88](https://github.com/joseeduardomarinho28-creator/TaticAnalytics/issues/48)
- [ ] List players through the REST API. [Issue #34](https://github.com/joseeduardomarinho28-creator/TaticAnalytics/issues/34)
- [x] Process real matches through the REST API. [Issue #41](https://github.com/joseeduardomarinho28-creator/TaticAnalytics/issues/41)
- [ ] Package the core as a reusable Java library. [Issue #46](https://github.com/joseeduardomarinho28-creator/TaticAnalytics/issues/46)

## Contributing

Open or pick up an issue, create a branch, and open a pull request describing the change and how you verified it. Run `mvn test` from `java_core` for Java changes, or follow the [CV test instructions](cv_pipeline/README.md#testes) for Python changes.

Update the [technical documentation](docs/README.md#maintaining-the-documentation) in the same pull request whenever behavior, APIs, data formats, or commands change.

## License

TaticAnalytics is available under the [MIT License](LICENSE).

## Contact

Use the project's official [GitHub issue tracker](https://github.com/joseeduardomarinho28-creator/TaticAnalytics/issues) for questions, bug reports, and feature requests.

## Acknowledgments

This README is adapted from [Best-README-Template](https://github.com/othneildrew/Best-README-Template/blob/main/BLANK_README.md).
