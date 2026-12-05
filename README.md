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

## Dados de entrada

O pipeline de visão computacional (CV) exporta as observações em JSON para o núcleo Java. O console e a API carregam a [amostra incluída no Java](java_core/src/main/resources/tracking_sample.json), também disponível na [raiz do repositório](tracking_sample.json). Em Java, use `JsonFrameParser.loadFromFile(Path)` para carregar um arquivo externo.

### Contrato JSON de tracking v1

O contrato v1 foi proposto em 24/09/2026 e consolidado na revisão de 26/09/2026. A versão é definida pelo formato do arquivo. A raiz contém exatamente `match_info` e `frames`, e cada objeto contém apenas os campos da tabela. Acrescentar ou alterar um campo, como `confidence` ou um campo de versão, exige acordo entre as frentes de CV e Java e uma nova versão do contrato. [Revisão do contrato (TA-50)](https://linear.app/taticanalytics/issue/TA-50/fechar-com-o-bruno-o-contrato-de-dados-cv-java-v1)

| Campo | Tipo JSON | Obrigatório | Unidade | Regra |
| --- | --- | --- | --- | --- |
| `match_info` | Objeto | Sim | — | Metadados do vídeo de origem para auditoria. Os cálculos Java usam os timestamps dos frames. |
| `match_info.video_name` | String | Sim | — | Nome do vídeo. Deve conter texto. |
| `match_info.frame_rate` | Número | Sim | Frames por segundo (fps) | Finito e maior que zero. |
| `match_info.resolution` | Objeto | Sim | — | Resolução do vídeo de origem. |
| `match_info.resolution.width`, `match_info.resolution.height` | Inteiro | Sim, ambos | Pixels | Largura e altura positivas. |
| `frames` | Array de objetos | Sim | — | Pelo menos um item, em ordem de decodificação. |
| `frames[].frame_id` | Inteiro | Sim | — | Começa em `1` e aumenta de um em um, sem lacunas. |
| `frames[].timestamp` | Número | Sim | Segundos | Finito e estritamente crescente. Use `frame_id / frame_rate` com arredondamento a três casas decimais. |
| `frames[].entities` | Array de objetos | Sim | — | Até 22 jogadores e uma bola por frame. O árbitro é opcional. Use `[]` quando o frame estiver vazio. |
| `entities[].id` | Inteiro | Sim | — | Único por frame entre todos os tipos. Bola `0`, jogador com ID do tracker a partir de `1` e árbitro a partir de `1000`. |
| `entities[].type` | String | Sim | — | `ball`, `player` ou `referee`, em minúsculas. Goleiros usam `player`. |
| `entities[].team_id` | Inteiro ou `null` | Sim, inclusive quando `null` | — | `1` ou `2` para jogadores. Bola e árbitro usam `null`. O pipeline converte classes `0` e `1` do classificador para `1` e `2`, respectivamente. |
| `entities[].x`, `entities[].y` | Número | Sim, ambos | Metros | Finitos e arredondados a duas casas decimais. `x` vai de `0` a `105` e `y` de `0` a `68`, com os limites inclusos. |

O pipeline converte pixels para metros em um campo de 105 × 68 m. A origem `(0, 0)` fica no canto superior esquerdo do campo visto pela câmera principal, posicionada na lateral. `x` cresce para a direita ao longo do comprimento e `y` cresce para baixo em direção à lateral mais próxima da câmera. A linha de fundo `x = 0` é uma referência geométrica, independente do time. Para jogadores, use o ponto dos pés, no centro inferior da caixa de detecção. A resolução do vídeo serve apenas como metadado. [Calibração do campo](cv_pipeline/README.md#calibração-do-campo-ta-58)

Processe todos os frames do trecho, sem amostragem. Se uma entidade estiver ausente, omita-a do frame e preserve apenas as observações disponíveis, sem repetir posições, estimar ou interpolar. Em frames sem detecções ou sem calibração confiável, mantenha `frame_id` e `timestamp` e escreva `"entities": []`. Distância, velocidade e heatmap acumulam apenas em pares de frames consecutivos nos quais o mesmo ID aparece. A ausência da bola encerra a posse em curso. [Regra de continuidade](docs/README.md#frame-continuity-rule)

Mantenha o mesmo ID enquanto o tracker acompanha o mesmo objeto. O exportador remapeia árbitros para `1000 + id do tracker`, e os jogadores mantêm o ID do tracker sem faixa superior reservada. Garanta a unicidade por frame, inclusive se o ID de um jogador atingir a faixa usada para árbitros. A reidentificação está fora do v1. Quando o tracker perde um jogador que sai do enquadramento, o jogador recebe um novo ID ao voltar. As métricas dos dois rastros aparecem separadas.

Com câmera móvel, a origem e os eixos permanecem fixos no campo. Giros e zoom exigem calibração assistida em quadros-chave e atualização da transformação entre eles. Jogadores fora do enquadramento ficam ausentes do JSON. As estatísticas cobrem os intervalos em que cada jogador foi observado, com cobertura parcial da partida. [Propagação da calibração (TA-109)](https://linear.app/taticanalytics/issue/TA-109/acompanhar-o-movimento-da-camera-propagar-a-calibracao-entre-frames)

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

#### Exportação, validação e leitura

- O exportador recebe observações já convertidas para metros. Por padrão, ajusta posições até 2 m fora do campo para a borda e descarta entidades com posições mais distantes. Recebe um item por frame decodificado e valida o JSON antes de gravar. [Instruções de exportação](cv_pipeline/README.md#exportação-e-validação-do-json-ta-61-e-ta-62)
- O validador do produtor exige os campos exatos e aceita uma diferença de até `0.002` s no `timestamp` em relação ao valor arredondado. Para o mesmo ID em dois frames consecutivos, ele rejeita mudanças de tipo e velocidades acima de 40 km/h, calculadas com `frame_rate`. Frames vazios, posições repetidas e coordenadas com mais de duas casas geram avisos. A checagem de `team_id` do jogador também aceita `1.0` e `2.0`, embora o contrato e o exportador exijam inteiros. [Validador Python](cv_pipeline/src/validate_output.py)
- O leitor Java rejeita campos desconhecidos na raiz, no frame e na entidade. Ele aceita `match_info` ausente ou com estrutura livre, `frames: []` e `entities` ausente ou `null`. Também aceita variações de maiúsculas em `type`, ignora tipos desconhecidos e desconsidera `team_id` de bola e árbitro. Ele ajusta posições até 2 m fora do campo e descarta entidades fora dessa margem, jogadores com time inválido, bolas excedentes ou IDs duplicados no frame. As checagens de sequência, faixas de IDs, limite de jogadores e velocidade ficam no validador Python. Para interoperabilidade, use IDs que caibam em inteiros de 32 bits, pois o leitor Java usa `Integer`. [Validação na leitura Java](docs/README.md#validation-on-load-ta-76)

Para validar o exemplo, salve o bloco acima como `tracking_example.json` e rode o comando na raiz do repositório. O exemplo é válido e gera um aviso pelo frame vazio. Para validar a amostra, use `tracking_sample.json` no mesmo comando. Código de saída `0` indica que o arquivo passou, inclusive quando há avisos, e `1` indica erros.

```bash
python cv_pipeline/src/validate_output.py tracking_example.json
```

## Roadmap

- [x] Validate analytics query parameters for possession and heatmaps. [TA-68](https://github.com/joseeduardomarinho28-creator/TaticAnalytics/issues/28)
- [ ] Set up the initial JavaFX desktop module. In progress. [TA-88](https://github.com/joseeduardomarinho28-creator/TaticAnalytics/issues/48)
- [ ] List players through the REST API. [Issue #34](https://github.com/joseeduardomarinho28-creator/TaticAnalytics/issues/34)
- [ ] Process real matches through the REST API. [Issue #41](https://github.com/joseeduardomarinho28-creator/TaticAnalytics/issues/41)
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
