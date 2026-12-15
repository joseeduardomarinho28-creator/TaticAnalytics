# Guia de Estudos do TaticAnalytics

**Idioma:** [English](study-guide.en.md) · Português (Brasil) · [Español](study-guide.es.md) · [Italiano](study-guide.it.md) · [Deutsch](study-guide.de.md) · [Français](study-guide.fr.md) · [العربية](study-guide.ar.md) · [Todos os idiomas](README.md)

[Índice da documentação](../README.md) · [README do projeto](../../README.md)

O TaticAnalytics transforma dados de rastreamento (tracking) de futebol em distância percorrida e velocidade máxima de cada jogador, posse de bola e heatmaps (mapas de calor, grades com o tempo acumulado em cada região do campo). Este guia usa o projeto como referência para aprender. Ele mostra onde estudar, como estudar e como começar a construir um projeto parecido.

## Sumário

- [Para quem é este guia](#para-quem-é-este-guia)
- [Parte 1: Onde estudar](#parte-1-onde-estudar)
  - [As três partes](#as-três-partes)
  - [Como os dados fluem](#como-os-dados-fluem)
  - [Mapa do núcleo Java](#mapa-do-núcleo-java)
  - [Mapa do frontend](#mapa-do-frontend)
  - [Mapa do pipeline de CV](#mapa-do-pipeline-de-cv)
  - [Onde cada tema está em docs/README.md](#onde-cada-tema-está-em-docsreadmemd)
- [Parte 2: Como estudar](#parte-2-como-estudar)
  - [Etapa 0: Execute o projeto](#etapa-0-execute-o-projeto)
  - [Etapa 1: O contrato do Tracking JSON v1](#etapa-1-o-contrato-do-tracking-json-v1)
  - [Etapa 2: O modelo de domínio e a imutabilidade](#etapa-2-o-modelo-de-domínio-e-a-imutabilidade)
  - [Etapa 3: Carga e validação da entrada](#etapa-3-carga-e-validação-da-entrada)
  - [Etapa 4: Uma primeira métrica e a regra de continuidade](#etapa-4-uma-primeira-métrica-e-a-regra-de-continuidade)
  - [Etapa 5: O padrão Strategy](#etapa-5-o-padrão-strategy)
  - [Etapa 6: O padrão Observer](#etapa-6-o-padrão-observer)
  - [Etapa 7: A API REST, a injeção de dependência e o tratamento de erros](#etapa-7-a-api-rest-a-injeção-de-dependência-e-o-tratamento-de-erros)
  - [Etapa 8: Envios, concorrência e partidas congeladas](#etapa-8-envios-concorrência-e-partidas-congeladas)
  - [Etapa 9: Testes e integração contínua](#etapa-9-testes-e-integração-contínua)
  - [Etapa 10: O núcleo como JAR](#etapa-10-o-núcleo-como-jar)
  - [Etapa 11: O pipeline de CV](#etapa-11-o-pipeline-de-cv)
  - [Etapa 12: O frontend JavaFX e seu cliente HTTP](#etapa-12-o-frontend-javafx-e-seu-cliente-http)
  - [Etapa 13: Envio com progresso e estados dos painéis](#etapa-13-envio-com-progresso-e-estados-dos-painéis)
- [Parte 3: Como começar a construir](#parte-3-como-começar-a-construir)
  - [Marcos](#marcos)
  - [Decisões que valem a pena copiar](#decisões-que-valem-a-pena-copiar)
  - [Armadilhas comuns](#armadilhas-comuns)
- [Glossário](#glossário)
- [Referências oficiais](#referências-oficiais)
- [O que o projeto ainda não faz](#o-que-o-projeto-ainda-não-faz)

## Para quem é este guia

Você quer aprender lendo e executando um projeto real, pequeno e com várias linguagens, e depois construir a sua própria versão.

**Você deve saber:**

- Java básico: classes, interfaces, generics, coleções e records. O Java 17 é a base do projeto.
- Python básico: funções, módulos e execução de um script.
- Git: clonar, criar branches e fazer commits.
- O que são HTTP e JSON: uma requisição, um código de status e um objeto JSON.

**Você não precisa saber:**

- Análise de futebol nem visão computacional. O núcleo Java e o frontend trabalham com números em metros, e o guia explica cada termo quando ele aparece.
- Spring ou JavaFX de antemão. O guia aponta as linhas relevantes e a documentação oficial.
- Aprendizado de máquina. O pipeline de CV é tratado como um produtor de JSON, e você pode estudar o restante sem executá-lo.

**Ferramentas:** JDK 17, Maven 3.9, Git e Python 3.12. O Python é usado na [Etapa 1](#etapa-1-o-contrato-do-tracking-json-v1), na [Etapa 4](#etapa-4-uma-primeira-métrica-e-a-regra-de-continuidade), na [Etapa 9](#etapa-9-testes-e-integração-contínua) e na [Etapa 11](#etapa-11-o-pipeline-de-cv), então instale-o antes de começar. As etapas que abrem janelas JavaFX exigem uma sessão gráfica.

**Como usar.** Faça a [Parte 1](#parte-1-onde-estudar) uma vez e depois siga as etapas da [Parte 2](#parte-2-como-estudar) em ordem. Todas as etapas têm o mesmo formato: um objetivo, o que ler, o que observar, um exercício e um ponto de verificação, que é um comando que você executa. A Parte 3 é para quando você quiser construir.

**Convenções para os comandos:**

- Execute todos os comandos a partir da raiz do repositório, a menos que o texto antes do bloco indique outro diretório. Os comandos Maven usam `-f` com o caminho de um arquivo `pom.xml`, então você não precisa mudar de diretório.
- Os exemplos usam a sintaxe do PowerShell e trazem o comando para macOS e Linux quando ele é diferente.
- Coloque entre aspas os argumentos `-D` do Maven, como a documentação do projeto faz, para que o PowerShell os repasse intactos.
- O comando do Python nos exemplos é `python`. No Windows, `py -3.12` inicia o Python 3.12 se `python` não estiver disponível. No macOS e no Linux, use `python3`.
- Algumas etapas usam dois terminais. O terminal A executa a API e fica aberto. O terminal B executa os demais comandos. Encerre a API com Ctrl+C quando uma etapa pedir.

O guia descreve o repositório como ele é. Ele cita a documentação do projeto em vez de copiá-la, então mantenha o [`docs/README.md`](../README.md) aberto enquanto lê. Os links para o `docs/README.md` e para o README da raiz levam a seções em inglês, e o texto do link mantém o título original. Termos técnicos de uso corrente na área, como Strategy, Observer, DTO, facade, heatmap, bean, CORS, CI, parser, controller, stub, thread e timeout, ficam em inglês, e o [Glossário](#glossário) explica os principais.

---

## Parte 1: Onde estudar

### As três partes

| Parte | Linguagem | Pasta | O que faz |
| --- | --- | --- | --- |
| Pipeline de CV | Python 3.12 | [`cv_pipeline/`](../../cv_pipeline/) | Inspeciona o vídeo, calibra o campo (pixels para metros), detecta objetos em um frame, exporta e valida o JSON de tracking. |
| Núcleo Java | Java 17, Spring Boot | [`java_core/`](../../java_core/) | Lê o JSON de tracking, calcula as métricas e as serve por uma API REST. Também tem um ponto de entrada de console. |
| Frontend | Java 17, JavaFX 21 | [`frontend/`](../../frontend/) | Cliente desktop da API REST: lista de jogadores, estatísticas, heatmap e envio de partidas. |

Cada parte é um projeto separado, com seu próprio build. A única coisa que elas compartilham é o contrato JSON e a API HTTP. O motivo está registrado na [decisão de arquitetura do frontend](../README.md#frontend-architecture-decision-ta-87).

### Como os dados fluem

```mermaid
flowchart LR
    V[Vídeo] --> CV["cv_pipeline (Python): calibração e detecção em um frame"]
    CV -. "observações preparadas manualmente, em metros" .-> OBS["Observações"]
    OBS --> EXP["exporter.py e validate_output.py"]
    EXP --> J["Tracking JSON v1"]
    J --> P["JsonFrameParser"]
    subgraph core ["java_core"]
        P --> F["Lista de FrameData"]
        F --> A["AnalyticsService + strategies"]
        A --> C["AnalyticsController (REST)"]
    end
    C -->|HTTP e JSON| UI["frontend (JavaFX)"]
    UI -->|"envio (multipart)"| C
```

Hoje, o caminho do vídeo até o JSON só é automatizado em parte, e a seta pontilhada do diagrama marca a etapa manual. O pipeline de CV consegue calibrar o campo e detectar objetos em um único frame. Ele exporta e valida o JSON, mas a partir de observações que você mesmo prepara. O rastreamento entre frames e a classificação de times ainda não foram construídos (veja [os limites](#o-que-o-projeto-ainda-não-faz)). O repositório traz uma [partida de exemplo](../../java_core/src/main/resources/tracking_sample.json), para que você estude tudo o que vem depois sem precisar de nenhum vídeo. O fluxo detalhado está em [Data Flow](../README.md#data-flow) e na seção [Architecture](../README.md#architecture).

### Mapa do núcleo Java

Os pacotes ficam em [`java_core/src/main/java/com/taticanalytics/`](../../java_core/src/main/java/com/taticanalytics/). Os papéis dos pacotes estão no [Class Guide](../README.md#class-guide).

| Pacote | Comece por | Por quê |
| --- | --- | --- |
| `model` | [`Entity`](../../java_core/src/main/java/com/taticanalytics/model/Entity.java), [`Player`](../../java_core/src/main/java/com/taticanalytics/model/Player.java), [`Ball`](../../java_core/src/main/java/com/taticanalytics/model/Ball.java), [`Referee`](../../java_core/src/main/java/com/taticanalytics/model/Referee.java), [`FrameData`](../../java_core/src/main/java/com/taticanalytics/model/FrameData.java), [`GameStatus`](../../java_core/src/main/java/com/taticanalytics/model/GameStatus.java) | O vocabulário do projeto inteiro. Também as saídas [`PlayerStats`](../../java_core/src/main/java/com/taticanalytics/model/PlayerStats.java), [`HeatmapGrid`](../../java_core/src/main/java/com/taticanalytics/model/HeatmapGrid.java) e [`TrackedEntitySummary`](../../java_core/src/main/java/com/taticanalytics/model/TrackedEntitySummary.java). |
| `io` e `io.dto` | [`JsonFrameParser`](../../java_core/src/main/java/com/taticanalytics/io/JsonFrameParser.java), [`TrackingFileDTO`](../../java_core/src/main/java/com/taticanalytics/io/dto/TrackingFileDTO.java), [`FrameDataDTO`](../../java_core/src/main/java/com/taticanalytics/io/dto/FrameDataDTO.java), [`EntityDTO`](../../java_core/src/main/java/com/taticanalytics/io/dto/EntityDTO.java), [`InvalidTrackingDataException`](../../java_core/src/main/java/com/taticanalytics/io/InvalidTrackingDataException.java) | O único leitor de JSON de tracking, usado pelo console e pela API. Também [`GameStatusClassifier`](../../java_core/src/main/java/com/taticanalytics/io/GameStatusClassifier.java) e [`ExportService`](../../java_core/src/main/java/com/taticanalytics/io/ExportService.java). |
| `validation` | [`CoordinateValidator`](../../java_core/src/main/java/com/taticanalytics/validation/CoordinateValidator.java), [`CoordinateSanitizer`](../../java_core/src/main/java/com/taticanalytics/validation/CoordinateSanitizer.java), [`FrameIntegrityChecker`](../../java_core/src/main/java/com/taticanalytics/validation/FrameIntegrityChecker.java), [`CoordinateStatus`](../../java_core/src/main/java/com/taticanalytics/validation/CoordinateStatus.java) | O que o núcleo faz com uma entrada ruim: manter, limitar (clamp) ou descartar. |
| `service` | [`AnalyticsService`](../../java_core/src/main/java/com/taticanalytics/service/AnalyticsService.java), [`MatchStore`](../../java_core/src/main/java/com/taticanalytics/service/MatchStore.java) | A facade que o console e a API chamam, e o armazenamento das partidas em memória. |
| `service.strategy` | [`MetricCalculationStrategy`](../../java_core/src/main/java/com/taticanalytics/service/strategy/MetricCalculationStrategy.java), [`MetricParams`](../../java_core/src/main/java/com/taticanalytics/service/strategy/MetricParams.java), [`DistanceSpeedStrategy`](../../java_core/src/main/java/com/taticanalytics/service/strategy/DistanceSpeedStrategy.java), [`PossessionStrategy`](../../java_core/src/main/java/com/taticanalytics/service/strategy/PossessionStrategy.java), [`HeatmapStrategy`](../../java_core/src/main/java/com/taticanalytics/service/strategy/HeatmapStrategy.java) | Os algoritmos das métricas. |
| `service.event` | [`PossessionObserver`](../../java_core/src/main/java/com/taticanalytics/service/event/PossessionObserver.java), [`PossessionChangeEvent`](../../java_core/src/main/java/com/taticanalytics/service/event/PossessionChangeEvent.java), [`PossessionTimelineObserver`](../../java_core/src/main/java/com/taticanalytics/service/event/PossessionTimelineObserver.java) | O padrão Observer. |
| `controller`, `config`, `exception` | [`AnalyticsController`](../../java_core/src/main/java/com/taticanalytics/controller/AnalyticsController.java), [`WebConfig`](../../java_core/src/main/java/com/taticanalytics/config/WebConfig.java), [`GlobalExceptionHandler`](../../java_core/src/main/java/com/taticanalytics/exception/GlobalExceptionHandler.java) | A superfície HTTP, o CORS e as respostas de erro. |
| `util` | [`MatchConstants`](../../java_core/src/main/java/com/taticanalytics/util/MatchConstants.java), [`LogSanitizer`](../../java_core/src/main/java/com/taticanalytics/util/LogSanitizer.java) | O tamanho do campo e os limites em um só lugar, e o registro seguro em log de textos não confiáveis. |
| raiz | [`Main`](../../java_core/src/main/java/com/taticanalytics/Main.java), [`Application`](../../java_core/src/main/java/com/taticanalytics/Application.java) | O ponto de entrada do console e o ponto de entrada do Spring Boot. |

Os testes espelham esses pacotes em [`java_core/src/test/java/com/taticanalytics/`](../../java_core/src/test/java/com/taticanalytics/).

### Mapa do frontend

Os pacotes ficam em [`frontend/src/main/java/com/taticanalytics/frontend/`](../../frontend/src/main/java/com/taticanalytics/frontend/). O [README do frontend](../../frontend/README.md) está em português e é mais detalhado; esta tabela só resume os pacotes.

| Pacote | Comece por | Por quê |
| --- | --- | --- |
| `app` | [`TaticAnalyticsApplication`](../../frontend/src/main/java/com/taticanalytics/frontend/app/TaticAnalyticsApplication.java), [`SceneManager`](../../frontend/src/main/java/com/taticanalytics/frontend/app/SceneManager.java) | O ponto de entrada do JavaFX, e o objeto que troca a tela FXML e é dono do cliente HTTP compartilhado. |
| `client` | [`AnalyticsApiClient`](../../frontend/src/main/java/com/taticanalytics/frontend/client/AnalyticsApiClient.java), [`AnalyticsApiConfig`](../../frontend/src/main/java/com/taticanalytics/frontend/client/AnalyticsApiConfig.java), [`ApiClientException`](../../frontend/src/main/java/com/taticanalytics/frontend/client/ApiClientException.java), [`ApiErrorTranslator`](../../frontend/src/main/java/com/taticanalytics/frontend/client/ApiErrorTranslator.java) | O cliente HTTP, sua configuração e como as falhas viram mensagens para o usuário. |
| `client` (envio) | [`MatchUploadBody`](../../frontend/src/main/java/com/taticanalytics/frontend/client/MatchUploadBody.java), [`TrackingFileValidator`](../../frontend/src/main/java/com/taticanalytics/frontend/client/TrackingFileValidator.java), [`UploadProgress`](../../frontend/src/main/java/com/taticanalytics/frontend/client/UploadProgress.java), [`UploadValidationException`](../../frontend/src/main/java/com/taticanalytics/frontend/client/UploadValidationException.java) | Enviar um arquivo em streaming com progresso, verificando-o localmente antes. |
| `concurrent` | [`ApiTasks`](../../frontend/src/main/java/com/taticanalytics/frontend/concurrent/ApiTasks.java) | Executa as chamadas HTTP bloqueantes fora da thread do JavaFX e entrega os resultados de volta a ela. |
| `controller` | [`HomeController`](../../frontend/src/main/java/com/taticanalytics/frontend/controller/HomeController.java), [`PlayerAnalysisController`](../../frontend/src/main/java/com/taticanalytics/frontend/controller/PlayerAnalysisController.java), [`PlayerStatsController`](../../frontend/src/main/java/com/taticanalytics/frontend/controller/PlayerStatsController.java), [`MatchUploadController`](../../frontend/src/main/java/com/taticanalytics/frontend/controller/MatchUploadController.java) | Um controller por tela ou painel. |
| `component` | [`DataStateView`](../../frontend/src/main/java/com/taticanalytics/frontend/component/DataStateView.java), [`FieldCanvas`](../../frontend/src/main/java/com/taticanalytics/frontend/component/FieldCanvas.java), [`FieldTransform`](../../frontend/src/main/java/com/taticanalytics/frontend/component/FieldTransform.java), [`PlayerHeatmapView`](../../frontend/src/main/java/com/taticanalytics/frontend/component/PlayerHeatmapView.java) | Os estados de carregamento, conteúdo, vazio e erro; o desenho do campo; e a conversão de metros para pixels. |
| `model` | [`PlayerStats`](../../frontend/src/main/java/com/taticanalytics/frontend/model/PlayerStats.java), [`HeatmapGrid`](../../frontend/src/main/java/com/taticanalytics/frontend/model/HeatmapGrid.java) | As cópias que o frontend mantém dos formatos de resposta da API. |
| `ranking` | [`DistanceRanking`](../../frontend/src/main/java/com/taticanalytics/frontend/ranking/DistanceRanking.java), [`RankingLoader`](../../frontend/src/main/java/com/taticanalytics/frontend/ranking/RankingLoader.java) | Um painel reutilizável que ainda não é alcançável pela navegação. |

As telas são arquivos FXML em [`frontend/src/main/resources/fxml/`](../../frontend/src/main/resources/fxml/), por exemplo [`home.fxml`](../../frontend/src/main/resources/fxml/home.fxml) e [`match-upload.fxml`](../../frontend/src/main/resources/fxml/match-upload.fxml). O texto exibido ao usuário está em português (Brasil).

### Mapa do pipeline de CV

Os arquivos-fonte ficam em [`cv_pipeline/src/`](../../cv_pipeline/src/). O [README do pipeline de CV](../../cv_pipeline/README.md) está em português.

| Arquivo | Papel |
| --- | --- |
| [`main.py`](../../cv_pipeline/src/main.py) | Inspeciona um vídeo e seus metadados. |
| [`field_model.py`](../../cv_pipeline/src/field_model.py), [`calibration.py`](../../cv_pipeline/src/calibration.py), [`calibrate_click.py`](../../cv_pipeline/src/calibrate_click.py) | O modelo do campo com pontos de referência nomeados, a transformação de pixels para metros e a ferramenta de cliques que a constrói. |
| [`detect_frame.py`](../../cv_pipeline/src/detect_frame.py), [`compare_models.py`](../../cv_pipeline/src/compare_models.py) | A detecção de objetos em um único frame e uma comparação entre modelos de detecção. |
| [`exporter.py`](../../cv_pipeline/src/exporter.py) | Escreve o JSON de tracking. Esta é a fronteira com o núcleo Java. |
| [`validate_output.py`](../../cv_pipeline/src/validate_output.py) | Confere um arquivo JSON com o lado do produtor do contrato. |

Os testes ficam em [`cv_pipeline/tests/`](../../cv_pipeline/tests/).

### Onde cada tema está em docs/README.md

| Tema | Seção |
| --- | --- |
| O formato do arquivo de entrada | [Tracking JSON v1 contract](../README.md#tracking-json-v1-contract) |
| Metros, nunca pixels | [Coordinate units](../README.md#coordinate-units-ta-43) |
| O que o carregador aceita, limita e descarta | [Validation on load](../README.md#validation-on-load-ta-76) |
| Quais pares de frames entram nos totais | [Frame continuity rule](../README.md#frame-continuity-rule) |
| Em jogo e jogo parado | [Game status inference](../README.md#game-status-inference-ta-84) |
| Strategy e Observer, com diagramas | [Strategy](../README.md#design-pattern-strategy-ta-77), [Observer](../README.md#observer-pattern-ta-78) |
| Outros padrões | [DTO](../README.md#data-transfer-object-dto), [informal factory](../README.md#entity-selection-informal-factory), [immutable objects](../README.md#immutable-objects), [dependency injection](../README.md#dependency-injection), [centralized error handling](../README.md#centralized-error-handling) |
| Classes de domínio | [Domain Model](../README.md#domain-model) e [`FrameData`](../README.md#framedata) |
| Endpoints, parâmetros e tabela de erros | [REST API](../README.md#rest-api) |
| Armazenamento dos envios e concorrência | [`MatchStore`](../README.md#matchstore-ta-81) e [Observing possession](../README.md#observing-possession-ta-83) |
| Comandos e testes | [Running the Project](../README.md#running-the-project) e [Tests](../README.md#tests) |
| Fórmulas das métricas | [Algorithms / Implementation Notes](../README.md#algorithms--implementation-notes) |
| Limites conhecidos | [Current Limitations](../README.md#current-limitations) |

---

## Parte 2: Como estudar

Faça as etapas em ordem. Não pule os pontos de verificação: são eles que mostram que você entendeu a etapa. Se um comando falhar, leia a falha antes de mudar qualquer coisa, porque vários testes imprimem a regra que foi quebrada.

### Etapa 0: Execute o projeto

**Objetivo:** ver o núcleo Java funcionando antes de lê-lo.

**Leia:** as seções Getting Started e Usage do [README do projeto](../../README.md) e [Running the Project](../README.md#running-the-project).

**Observe:** a saída do console lista os frames, as estatísticas por jogador, os totais de posse e uma linha do tempo da posse. A API serve o mesmo motor por HTTP.

**Exercício:** execute a aplicação de console, depois inicie a API e peça as estatísticas de um jogador. Console, a partir da raiz do repositório:

```powershell
mvn -f java_core/pom.xml test
mvn -f java_core/pom.xml compile exec:java "-Dexec.mainClass=com.taticanalytics.Main"
```

Depois inicie a API no terminal A e deixe-a em execução:

```powershell
mvn -f java_core/pom.xml spring-boot:run "-Dspring-boot.run.arguments=--server.address=127.0.0.1 --server.port=18081"
```

Abra o terminal B na raiz do repositório e consulte a API. No PowerShell, use `curl.exe`, porque `curl` sozinho é um alias de outro comando lá. No macOS e no Linux, use `curl`.

```powershell
curl.exe http://127.0.0.1:18081/api/v1/analytics/player/7/stats
```

Mantenha o terminal A aberto para as próximas etapas. Encerre-o com Ctrl+C no fim da [Etapa 8](#etapa-8-envios-concorrência-e-partidas-congeladas), ou antes, se uma etapa pedir que você o reinicie.

**Ponto de verificação:** `mvn test` termina com `BUILD SUCCESS`, e a requisição devolve um objeto JSON com `totalDistance` (metros), `maxSpeed` (m/s) e `maxSpeedKmh`, as propriedades de [`PlayerStats`](../../java_core/src/main/java/com/taticanalytics/model/PlayerStats.java). Para o jogador 7 do exemplo, `totalDistance` é cerca de `1.993929`.

### Etapa 1: O contrato do Tracking JSON v1

**Objetivo:** conhecer o formato de entrada bem o bastante para escrever um arquivo válido à mão.

**Leia:** o [Tracking JSON v1 contract](../README.md#tracking-json-v1-contract) em `docs/README.md`, o [format agreement and open gaps](../reference/tracking-json-v1.md#tracking-json-v1-contract), mais longo, no README da raiz, e o [`tracking_sample.json`](../../java_core/src/main/resources/tracking_sample.json) incluído no projeto.

**Observe:**

- As coordenadas estão em metros, em um campo de 105 por 68 m, com a origem no canto superior esquerdo e o `y` crescendo para baixo.
- `frame_id` começa em 1 e não tem lacunas, e `timestamp` é `round(frame_id / frame_rate, 3)`, em segundos.
- O ID da bola é 0, os IDs dos jogadores começam em 1, os IDs dos árbitros começam em 1000, e `team_id` é 1 ou 2 para jogadores e `null` para os demais.
- Regra do formato: uma entidade que não foi vista fica de fora do frame. O produtor não deve repetir nem interpolar a posição dela. O validador em Python emite um aviso, e não um erro, quando uma entidade repete a posição anterior em frames consecutivos.

**Exercício:** faça uma cópia do exemplo com um `x` em escala de pixels e execute o validador em Python nos dois arquivos. Primeiro, salve este script como `edit_sample.py` em uma pasta temporária fora do repositório. Ele também serve para a [Etapa 4](#etapa-4-uma-primeira-métrica-e-a-regra-de-continuidade).

```python
import json
import sys

mode, source, target = sys.argv[1], sys.argv[2], sys.argv[3]
with open(source, encoding="utf-8") as f:
    data = json.load(f)

if mode == "pixel":
    # Step 1: the first player of the first frame gets a pixel-scale x.
    for entity in data["frames"][0]["entities"]:
        if entity["type"] == "player":
            entity["x"] = 960.0
            break
elif mode == "gap":
    # Step 4: player 7 is missing from frame 14.
    for frame in data["frames"]:
        if frame["frame_id"] == 14:
            frame["entities"] = [e for e in frame["entities"] if e["id"] != 7]
else:
    sys.exit("mode must be pixel or gap")

with open(target, "w", encoding="utf-8") as f:
    json.dump(data, f)
```

O script grava em UTF-8 sem marca de ordem de bytes (BOM), que o validador exige. Depois, execute estes comandos a partir da raiz do repositório. PowerShell:

```powershell
$work = Join-Path ([System.IO.Path]::GetTempPath()) "tatic-study"
New-Item -ItemType Directory -Force $work | Out-Null
# Save edit_sample.py in $work, then:
python "$work/edit_sample.py" pixel java_core/src/main/resources/tracking_sample.json "$work/pixel.json"
python cv_pipeline/src/validate_output.py java_core/src/main/resources/tracking_sample.json
python cv_pipeline/src/validate_output.py "$work/pixel.json"
```

No macOS e no Linux, use `python3`:

```bash
work="${TMPDIR:-/tmp}/tatic-study"
mkdir -p "$work"
# Save edit_sample.py in "$work", then:
python3 "$work/edit_sample.py" pixel java_core/src/main/resources/tracking_sample.json "$work/pixel.json"
python3 cv_pipeline/src/validate_output.py java_core/src/main/resources/tracking_sample.json
python3 cv_pipeline/src/validate_output.py "$work/pixel.json"
```

**Ponto de verificação:** o exemplo imprime `Tracking JSON validation: VALID` (com um aviso `quality.repeated_position`) e termina com o código `0`. Sua cópia editada imprime `Tracking JSON validation: INVALID`, relata `entity.x_bounds` e termina com o código `1`. Leia o código de saída com `$LASTEXITCODE` no PowerShell ou `$?` no macOS e no Linux. Agora veja por que o lado Java se comporta de outro modo com o mesmo arquivo, na [Etapa 3](#etapa-3-carga-e-validação-da-entrada).

### Etapa 2: O modelo de domínio e a imutabilidade

**Objetivo:** entender as classes que todas as outras classes repassam entre si.

**Leia:** [Domain Model](../README.md#domain-model) e depois [`Entity`](../../java_core/src/main/java/com/taticanalytics/model/Entity.java), [`Player`](../../java_core/src/main/java/com/taticanalytics/model/Player.java), [`FrameData`](../../java_core/src/main/java/com/taticanalytics/model/FrameData.java) e [`HeatmapGrid`](../../java_core/src/main/java/com/taticanalytics/model/HeatmapGrid.java). Em seguida, leia [Immutable objects](../README.md#immutable-objects) e as [notas sobre `FrameData`](../README.md#framedata).

**Observe:**

- `Entity` é abstrata, e `Player`, `Ball` e `Referee` a estendem.
- Um `FrameData` é montado e depois congelado com `freeze()`. Depois disso, os setters de `FrameData`, `Entity` e `Player` lançam `UnsupportedOperationException`. Congelar não sincroniza threads: o frame também precisa ser publicado para as outras threads de forma segura, como o `MatchStore` faz na [Etapa 8](#etapa-8-envios-concorrência-e-partidas-congeladas).
- `getEntities()` devolve uma visão somente leitura, e `HeatmapGrid.getGrid()` devolve uma cópia profunda.
- A imutabilidade não é geral: o modelo tem setters enquanto um frame está sendo montado.

**Exercício:** escreva um teste temporário. Salve-o como `java_core/src/test/java/com/taticanalytics/Step2ExerciseTest.java`. Ele monta um `FrameData`, adiciona um `Player`, chama `freeze()` e confere que `setX` falha.

```java
package com.taticanalytics;

import static org.junit.jupiter.api.Assertions.assertThrows;

import org.junit.jupiter.api.Test;

import com.taticanalytics.model.FrameData;
import com.taticanalytics.model.Player;

class Step2ExerciseTest {

    @Test
    void setterFailsAfterFreeze() {
        FrameData frame = new FrameData(1, 0.04);
        Player player = new Player(7, 60.0, 48.0, 1);
        frame.addEntity(player);
        frame.freeze();

        assertThrows(UnsupportedOperationException.class, () -> player.setX(1.0));
    }
}
```

```powershell
mvn -f java_core/pom.xml "-Dtest=Step2ExerciseTest" test
```

O resultado esperado é um teste executado e `BUILD SUCCESS`. Apague o arquivo quando terminar, porque ele não faz parte do projeto. Depois, anote quais classes de `model` são imutáveis e quais não são.

**Ponto de verificação:**

```powershell
mvn -f java_core/pom.xml "-Dtest=FrameDataTest,HeatmapGridTest" test
```

As duas classes passam, e você sabe explicar por que `getGrid()` copia cada linha em vez de chamar `clone()` no array externo.

### Etapa 3: Carga e validação da entrada

**Objetivo:** ver como um JSON não confiável vira objetos de domínio confiáveis.

**Leia:** [`JsonFrameParser`](../../java_core/src/main/java/com/taticanalytics/io/JsonFrameParser.java) junto com os três records de [`io/dto`](../../java_core/src/main/java/com/taticanalytics/io/dto/) e depois [`CoordinateValidator`](../../java_core/src/main/java/com/taticanalytics/validation/CoordinateValidator.java), [`CoordinateSanitizer`](../../java_core/src/main/java/com/taticanalytics/validation/CoordinateSanitizer.java), [`FrameIntegrityChecker`](../../java_core/src/main/java/com/taticanalytics/validation/FrameIntegrityChecker.java) e [`MatchConstants`](../../java_core/src/main/java/com/taticanalytics/util/MatchConstants.java). A documentação está em [Validation on load](../README.md#validation-on-load-ta-76), [DTO](../README.md#data-transfer-object-dto) e [informal factory](../README.md#entity-selection-informal-factory).

**Observe:**

- Os DTOs usam tipos wrapper, como `Integer` e `Double`, para que um valor ausente seja `null` e não vire zero em silêncio.
- Uma posição tem três desfechos possíveis: mantê-la, limitá-la (até 2 m fora do campo) ou descartar a entidade (mais longe que isso). Uma propriedade ausente que o leitor Java exige rejeita o arquivo inteiro.
- O leitor Java exige menos que o contrato do produtor. Por exemplo, `match_info` e `entities` são obrigatórios pelo contrato e pelo validador em Python, mas o leitor Java aceita um arquivo em que eles faltam. É uma tolerância mantida para arquivos antigos, não uma regra a copiar.
- `CoordinateSanitizer` e `FrameIntegrityChecker` guardam contadores, então o parser cria novas instâncias a cada leitura. Eles não são beans do Spring.
- O leitor Java é mais tolerante que o validador em Python de propósito. A lista está em [Preserved legacy tolerances](../README.md#validation-on-load-ta-76).

**Exercício:** encontre o `switch` em `mapEntity`. Preveja o que acontece com uma entidade com `"type": "coach"` e depois confirme em [`JsonFrameParserTest`](../../java_core/src/test/java/com/taticanalytics/io/JsonFrameParserTest.java).

**Ponto de verificação:**

```powershell
mvn -f java_core/pom.xml "-Dtest=JsonFrameParserTest,CoordinateValidatorTest,CoordinateSanitizerTest,FrameIntegrityCheckerTest" test
```

### Etapa 4: Uma primeira métrica e a regra de continuidade

**Objetivo:** ler um algoritmo completo e aprender a regra que todas as métricas compartilham.

**Leia:** [`DistanceSpeedStrategy`](../../java_core/src/main/java/com/taticanalytics/service/strategy/DistanceSpeedStrategy.java) e depois a [Frame continuity rule](../README.md#frame-continuity-rule), [Distance](../README.md#distance) e [Speed](../README.md#speed). Para a parte de bola em jogo (`IN_PLAY`), leia [`GameStatusClassifier`](../../java_core/src/main/java/com/taticanalytics/io/GameStatusClassifier.java) e [Game status inference](../README.md#game-status-inference-ta-84). A inferência vem desligada por padrão.

**Observe:**

- A distância é a soma dos passos em linha reta entre frames consecutivos. Um passo só conta se os IDs dos frames forem consecutivos, os dois frames estiverem `IN_PLAY` e o jogador estiver nos dois. A distância é aproximada: antes de somar os passos, cada posição vira a média com as vizinhas até 0,1 s antes e depois, para reduzir o ruído do rastreamento. Essa suavização não atravessa lacunas nem paradas, e a velocidade não a usa.
- Para cada frame inicial, a janela de velocidade termina no primeiro frame que atinge 0,5 s, com tolerância de 1 ms para o arredondamento dos timestamps. O jogador precisa estar presente em todos os frames da janela, que devem ter IDs consecutivos e estar `IN_PLAY`. Divida o deslocamento em linha reta entre os extremos pelo tempo efetivamente decorrido. A velocidade máxima é o maior desses valores e fica `null` se nenhuma janela atender à regra.
- A correspondência usa `instanceof Player`, então um árbitro ou a bola com o mesmo ID nunca é contado como jogador ([entity matching](../README.md#entity-matching-ta-107)).

**Exercício:** remova o jogador 7 do frame 14 de uma cópia do exemplo e preveja a nova distância total antes de executar qualquer coisa. O frame continua no arquivo, só o jogador some. Os passos do frame 13 para o 14 e do 14 para o 15 deixam de contar, e o frame 13 não é ligado ao frame 15. Use o `edit_sample.py` da [Etapa 1](#etapa-1-o-contrato-do-tracking-json-v1) e a API da [Etapa 0](#etapa-0-execute-o-projeto) (terminal A). No terminal B, PowerShell:

```powershell
$work = Join-Path ([System.IO.Path]::GetTempPath()) "tatic-study"
$api = "http://127.0.0.1:18081/api/v1/analytics"
python "$work/edit_sample.py" gap java_core/src/main/resources/tracking_sample.json "$work/gap.json"
$gapMatch = (curl.exe --fail-with-body -sS -F "file=@$work/gap.json" "$api/matches" | ConvertFrom-Json).matchId
curl.exe "$api/player/7/stats?matchId=$gapMatch"
```

No macOS e no Linux:

```bash
work="${TMPDIR:-/tmp}/tatic-study"
api=http://127.0.0.1:18081/api/v1/analytics
python3 "$work/edit_sample.py" gap java_core/src/main/resources/tracking_sample.json "$work/gap.json"
match_id=$(curl --fail-with-body -sS -F "file=@$work/gap.json" "$api/matches" | sed -E 's/.*"matchId":"([^"]+)".*/\1/')
curl "$api/player/7/stats?matchId=$match_id"
```

O `totalDistance` esperado é cerca de `1.923502`, contra `1.993929` do exemplo completo. A diferença, cerca de `0.070427` m, vem dos dois passos removidos e da suavização, que agora para na lacuna. A lacuna interrompe as janelas de 0,5 s e reduz `maxSpeed` de cerca de 2,705 para 0,715 m/s. O caso de teste existente `shouldIgnoreDistanceCalculationWhenFrameGapIsGreaterThanOne`, em [`AnalyticsServiceTest`](../../java_core/src/test/java/com/taticanalytics/service/AnalyticsServiceTest.java), confere o outro lado da regra: um ID de frame ausente.

**Ponto de verificação:**

```powershell
mvn -f java_core/pom.xml "-Dtest=AnalyticsServiceTest,GameStatusClassifierTest" test
```

### Etapa 5: O padrão Strategy

**Objetivo:** entender por que os algoritmos são classes separadas atrás de uma única interface.

**Leia:** a [seção Strategy](../README.md#design-pattern-strategy-ta-77) e o diagrama dela. Depois, leia [`MetricCalculationStrategy`](../../java_core/src/main/java/com/taticanalytics/service/strategy/MetricCalculationStrategy.java), [`MetricParams`](../../java_core/src/main/java/com/taticanalytics/service/strategy/MetricParams.java), [`PossessionStrategy`](../../java_core/src/main/java/com/taticanalytics/service/strategy/PossessionStrategy.java) e os construtores de [`AnalyticsService`](../../java_core/src/main/java/com/taticanalytics/service/AnalyticsService.java).

**Observe:**

- Uma interface genérica devolve três tipos de resultado diferentes: `PlayerStats`, um mapa de segundos e um `HeatmapGrid`.
- `PossessionStrategy.perPlayer()` e `perTeam()` compartilham um único algoritmo e só diferem na função que escolhe a chave.
- `MetricParams` é um record com fábricas estáticas (`forPlayer`, `forPossession`, `forHeatmap`) para que quem chama não confunda argumentos posicionais.
- A documentação lista os custos: mais tipos para navegar, e `MetricParams` oferece todos os campos a todos os algoritmos.

**Exercício:** escreva uma nova strategy que conte os frames em que um jogador aparece. Não edite o `AnalyticsService`. Salve este teste temporário como `java_core/src/test/java/com/taticanalytics/Step5ExerciseTest.java`. Ele traz uma implementação possível. Escreva a sua primeiro e depois compare.

```java
package com.taticanalytics;

import static org.junit.jupiter.api.Assertions.assertEquals;

import java.io.IOException;
import java.util.List;

import org.junit.jupiter.api.Test;

import com.taticanalytics.io.JsonFrameParser;
import com.taticanalytics.model.Entity;
import com.taticanalytics.model.FrameData;
import com.taticanalytics.model.Player;
import com.taticanalytics.service.strategy.MetricCalculationStrategy;
import com.taticanalytics.service.strategy.MetricParams;

class Step5ExerciseTest {

    static class FramesWithPlayerStrategy implements MetricCalculationStrategy<Integer> {
        @Override
        public Integer calculate(List<FrameData> frames, MetricParams params) {
            int count = 0;
            for (FrameData frame : frames) {
                for (Entity entity : frame.getEntities()) {
                    if (entity instanceof Player && entity.getId() == params.entityId()) {
                        count++;
                        break;
                    }
                }
            }
            return count;
        }
    }

    @Test
    void player7AppearsInEveryFrameOfTheSample() throws IOException {
        List<FrameData> frames = new JsonFrameParser().loadSampleData();

        int count = new FramesWithPlayerStrategy().calculate(frames, MetricParams.forPlayer(7));

        assertEquals(30, count);
    }
}
```

```powershell
mvn -f java_core/pom.xml "-Dtest=Step5ExerciseTest" test
```

O resultado esperado é um teste executado e `BUILD SUCCESS`: o jogador 7 aparece nos 30 frames do exemplo. Apague o arquivo quando terminar. Depois, liste o que você mudaria para expor a strategy pelo serviço e conte quantos arquivos você alteraria.

**Ponto de verificação:**

```powershell
mvn -f java_core/pom.xml "-Dtest=AnalyticsServiceTest,AnalyticsServiceHeatmapTest" test
```

Esses testes existentes não carregam a sua strategy. Eles mostram que o serviço continua funcionando com as strategies que já tem.

### Etapa 6: O padrão Observer

**Objetivo:** ver como um cálculo pode publicar eventos sem mudar o tipo que devolve.

**Leia:** a [seção Observer](../README.md#observer-pattern-ta-78) e [Observing possession](../README.md#observing-possession-ta-83). Depois, leia [`PossessionObserver`](../../java_core/src/main/java/com/taticanalytics/service/event/PossessionObserver.java), [`PossessionChangeEvent`](../../java_core/src/main/java/com/taticanalytics/service/event/PossessionChangeEvent.java), [`PossessionTimelineObserver`](../../java_core/src/main/java/com/taticanalytics/service/event/PossessionTimelineObserver.java) e os pontos de `PossessionStrategy` que chamam os observers. Descubra como o [`Main`](../../java_core/src/main/java/com/taticanalytics/Main.java) usa uma linha do tempo.

**Observe:**

- Os eventos são entregues de forma síncrona, na thread que executa o cálculo. Um observer lento ou que falha atrasa ou interrompe o cálculo.
- Um observer passado a uma chamada só vê essa chamada. Um observer inscrito vê todos os cálculos por jogador feitos na strategy compartilhada, e uma linha do tempo reutilizada mistura cálculos.
- A observação não faz parte de `MetricCalculationStrategy`, então uma strategy personalizada de outra classe não consegue publicar pelo serviço. Esse é um limite real do projeto, e a documentação o diz.

**Exercício:** escreva um observer que conte quantas vezes a posse muda e passe-o a `calculatePossessionTimePerPlayer` para o exemplo. Use o raio padrão, `MatchConstants.BALL_CONTROL_RADIUS` (2 m), que é o raio que o `Main` usa. Com o tempo de confirmação padrão de 0,3 s, o exemplo gera três eventos: o jogador 1 ganha a posse no frame 10, a posse é liberada (nenhum jogador) no frame 15 e o jogador 5 a ganha no frame 25. A contagem inclui o primeiro ganho e a mudança para nenhum jogador. Outro raio pode dar outra contagem. Salve este teste temporário como `java_core/src/test/java/com/taticanalytics/Step6ExerciseTest.java`. Escreva o seu primeiro e depois compare.

```java
package com.taticanalytics;

import static org.junit.jupiter.api.Assertions.assertEquals;

import java.io.IOException;
import java.util.List;

import org.junit.jupiter.api.Test;

import com.taticanalytics.io.JsonFrameParser;
import com.taticanalytics.model.FrameData;
import com.taticanalytics.service.AnalyticsService;
import com.taticanalytics.util.MatchConstants;

class Step6ExerciseTest {

    @Test
    void countsThreePossessionEventsInTheSample() throws IOException {
        List<FrameData> frames = new JsonFrameParser().loadSampleData();
        int[] changes = {0};

        new AnalyticsService().calculatePossessionTimePerPlayer(
                frames, MatchConstants.BALL_CONTROL_RADIUS, event -> changes[0]++);

        assertEquals(3, changes[0]);
    }
}
```

```powershell
mvn -f java_core/pom.xml "-Dtest=Step6ExerciseTest" test
mvn -f java_core/pom.xml compile exec:java "-Dexec.mainClass=com.taticanalytics.Main"
```

O resultado esperado do teste é um teste executado e `BUILD SUCCESS`. Na saída do console, compare os três eventos da linha do tempo com a sua contagem. Apague o arquivo de teste quando terminar.

**Ponto de verificação:**

```powershell
mvn -f java_core/pom.xml "-Dtest=AnalyticsServicePossessionObserverTest,PossessionTimelineObserverTest" test
```

### Etapa 7: A API REST, a injeção de dependência e o tratamento de erros

**Objetivo:** ver o mesmo motor atrás de HTTP e aprender como o Spring conecta as classes.

**Leia:** [REST API](../README.md#rest-api) (endpoints, faixas de parâmetros e a tabela de erros) e depois [`AnalyticsController`](../../java_core/src/main/java/com/taticanalytics/controller/AnalyticsController.java), [`GlobalExceptionHandler`](../../java_core/src/main/java/com/taticanalytics/exception/GlobalExceptionHandler.java) e [`WebConfig`](../../java_core/src/main/java/com/taticanalytics/config/WebConfig.java). Os padrões estão em [Dependency injection](../README.md#dependency-injection) e [Centralized error handling](../README.md#centralized-error-handling).

**Observe:**

- O controller recebe `AnalyticsService` e `MatchStore` pelo construtor. Os testes podem passar as próprias instâncias ou trocar beans com `@MockBean`.
- Uma classe `@ControllerAdvice` define o formato JSON dos erros (`timestamp`, `status`, `error`, `message`) e das regras de log.
- A validação dos parâmetros de consulta (`radius`, `rows`, `cols`, `fieldWidth`, `fieldHeight`) devolve `400` com uma mensagem que nomeia o parâmetro. Algumas das mensagens de erro da API estão em português.
- Pedir um ID de jogador que não existe devolve `200` com zeros, e não `404` ([regra do ID do jogador](../README.md#rest-api)). O frontend precisa tratar esse caso.
- `GET /players` lista os jogadores, a bola e os árbitros de uma partida. O frontend fica só com as entradas cujo `type` é `player`.
- O CORS é restrito a origens explícitas, e a API não tem autenticação. Faça-a escutar apenas em `127.0.0.1` para uso local.

**Exercício:** com a API em execução (terminal A, da [Etapa 0](#etapa-0-execute-o-projeto)), execute estas requisições no terminal B e relacione cada resposta com a linha dela na [tabela de erros](../README.md#rest-api). A tabela tem dez condições. As quatro primeiras requisições cobrem quatro delas (três `400` e um `404`). As linhas de envio são cobertas na Etapa 8 e pelos testes. A quinta requisição não está na tabela: é a regra de validação do ID do jogador, descrita na seção REST API.

```powershell
curl.exe -i "http://127.0.0.1:18081/api/v1/analytics/possession/teams?radius=50"
curl.exe -i http://127.0.0.1:18081/api/v1/analytics/player/abc/stats
curl.exe -i "http://127.0.0.1:18081/api/v1/analytics/player/7/heatmap?rows=1.5"
curl.exe -i "http://127.0.0.1:18081/api/v1/analytics/players?matchId=unknown"
curl.exe -i http://127.0.0.1:18081/api/v1/analytics/player/9999/stats
```

As três primeiras devolvem `400`, a quarta devolve `404` e a quinta devolve `200` com zeros.

**Ponto de verificação:**

```powershell
mvn -f java_core/pom.xml "-Dtest=AnalyticsControllerTest,AnalyticsEntityListingTest,WebConfigTest" test
```

### Etapa 8: Envios, concorrência e partidas congeladas

**Objetivo:** entender como a API guarda várias partidas e as serve com segurança a leitores concorrentes.

**Leia:** o [`MatchStore`](../README.md#matchstore-ta-81) no class guide e em [`MatchStore.java`](../../java_core/src/main/java/com/taticanalytics/service/MatchStore.java), o método de envio do `AnalyticsController` e as [notas sobre congelamento em `FrameData`](../README.md#framedata).

**Observe:**

- O armazenamento guarda o exemplo incluído no projeto mais os 4 envios mais recentes. Um novo envio válido remove o mais antigo, e um envio rejeitado não remove nada.
- Os frames são congelados antes que qualquer leitor possa obtê-los, então as requisições concorrentes compartilham dados somente leitura e não precisam de locks nos frames.
- Os envios são serializados, e as leituras de partidas já carregadas continuam durante um envio lento.
- Um leitor que já tem em mãos uma partida removida consegue terminar o cálculo.
- Congelar é seguro aqui porque o parser cria objetos novos a cada carga e nada mais os retém. Nenhum outro código pode ser surpreendido por objetos somente leitura.

**Exercício:** reinicie a API no terminal A (Ctrl+C e depois o comando da [Etapa 0](#etapa-0-execute-o-projeto)), para que os envios das etapas anteriores não contem. No terminal B, envie o arquivo de teste e use o `matchId` devolvido. Depois, envie o mesmo arquivo mais quatro vezes (cinco envios no total) e consulte de novo o primeiro `matchId`. Ele devolve `404`, porque o quinto envio removeu o primeiro. PowerShell:

```powershell
$api = "http://127.0.0.1:18081/api/v1/analytics"
$upload = curl.exe --fail-with-body -sS -F "file=@java_core/src/test/resources/tracking_upload.json" "$api/matches"
$matchId = ($upload | ConvertFrom-Json).matchId
curl.exe "$api/player/81/stats?matchId=$matchId"
1..4 | ForEach-Object { curl.exe --fail-with-body -sS -F "file=@java_core/src/test/resources/tracking_upload.json" "$api/matches" }
curl.exe -i "$api/player/81/stats?matchId=$matchId"
```

No macOS e no Linux:

```bash
api=http://127.0.0.1:18081/api/v1/analytics
match_id=$(curl --fail-with-body -sS -F "file=@java_core/src/test/resources/tracking_upload.json" "$api/matches" | sed -E 's/.*"matchId":"([^"]+)".*/\1/')
curl "$api/player/81/stats?matchId=$match_id"
for i in 1 2 3 4; do curl --fail-with-body -sS -F "file=@java_core/src/test/resources/tracking_upload.json" "$api/matches"; echo; done
curl -i "$api/player/81/stats?matchId=$match_id"
```

A primeira consulta devolve `totalDistance` `1.5` para o jogador 81. A última requisição devolve `404`. Depois, encerre a API no terminal A com Ctrl+C.

**Ponto de verificação:**

```powershell
mvn -f java_core/pom.xml "-Dtest=MatchStoreConcurrencyTest,AnalyticsServiceConcurrencyTest,MatchUploadIntegrationTest" test
```

Os testes de concorrência pausam uma operação em um ponto conhecido em vez de depender de temporização. Leia como eles fazem isso, porque é a técnica que torna reproduzíveis os testes concorrentes.

### Etapa 9: Testes e integração contínua

**Objetivo:** saber como o projeto prova o próprio comportamento e executar tudo o que ele executa.

**Leia:** a seção [Tests](../README.md#tests) e o workflow [`.github/workflows/test.yml`](../../.github/workflows/test.yml).

**Observe:**

- Os testes unitários montam frames em código. Os testes da camada web usam `@WebMvcTest` e `MockMvc`. O `MatchUploadIntegrationTest` inicia o servidor embutido em uma porta livre.
- A CI roda em pull requests para `main`, em dois jobs independentes. O job do núcleo executa `mvn -B test` em `java_core`, depois empacota os JARs e executa as verificações do JAR do núcleo. O job do frontend executa `mvn -B test` em `frontend`. Nenhum job espera pelo outro. Os testes em Python não fazem parte desse workflow, então executá-los é uma verificação local adicional.
- Os testes do frontend com nome `*IT` abrem janelas JavaFX. Eles precisam de uma sessão gráfica, e o README do frontend manda executar cada um em sua própria invocação do Maven.
- Os testes em Python criam vídeos e dados sintéticos, então não precisam de nenhum vídeo real.

**Exercício:** encontre um teste para cada camada (modelo, parser, strategy, controller, integração) e escreva uma frase sobre o que cada um detectaria e os outros não detectariam.

**Ponto de verificação:** execute as suítes que não precisam de janela. A partir da raiz do repositório:

```powershell
mvn -f java_core/pom.xml -B test
mvn -f frontend/pom.xml -B test
python -m unittest discover -s cv_pipeline/tests -p "test_exporter.py"
python -m unittest discover -s cv_pipeline/tests -p "test_validate_output.py"
```

Os dois arquivos Python acima testam o exportador e o validador e precisam apenas da biblioteca padrão do Python. O restante da suíte Python precisa do ambiente da [Etapa 11](#etapa-11-o-pipeline-de-cv).

### Etapa 10: O núcleo como JAR

**Objetivo:** ver como um módulo Maven produz uma aplicação e também uma pequena biblioteca.

**Leia:** [Núcleo como biblioteca (TA-86)](../../java_core/README.md#núcleo-como-biblioteca-ta-86) no README do núcleo Java (em português), o bloco `maven-jar-plugin` do [`java_core/pom.xml`](../../java_core/pom.xml) e os dois exemplos [`VerifyCoreJar.java`](../../java_core/examples/core-consumer/VerifyCoreJar.java) e [`CoreConsumer.java`](../../java_core/examples/core-consumer/CoreConsumer.java).

**Observe:**

- `mvn package` produz `java_core-1.0-SNAPSHOT.jar` (a aplicação Spring Boot) e `java_core-1.0-SNAPSHOT-core.jar` (somente as classes de análise).
- A fronteira é uma lista de includes no POM. O compilador não a impõe, então a CI executa um verificador que inspeciona o JAR e usa o `jdeps`.
- O consumidor monta a própria lista de `FrameData`, então a validação do parser não roda nele.
- A divisão em módulos foi considerada e rejeitada por enquanto, e o README registra o motivo.

**Exercício:** gere os JARs e execute o consumidor independente apenas com o JAR do núcleo no classpath. A partir da raiz do repositório:

```powershell
mvn -f java_core/pom.xml clean package
java java_core/examples/core-consumer/VerifyCoreJar.java java_core/target/java_core-1.0-SNAPSHOT-core.jar java_core/target/java_core-1.0-SNAPSHOT.jar
java -cp java_core/target/java_core-1.0-SNAPSHOT-core.jar java_core/examples/core-consumer/CoreConsumer.java
```

**Ponto de verificação:** o consumidor termina com `Core JAR consumer: OK`. O compilador pode imprimir avisos sobre uma classe de anotação do Jackson ausente, porque o consumidor compila sem o Jackson. Eles não fazem a execução falhar.

### Etapa 11: O pipeline de CV

**Objetivo:** entender como os pixels viram metros e como o JSON é escrito, mesmo que você nunca execute um detector.

**Leia:** o [README do pipeline de CV](../../cv_pipeline/README.md) (em português), nas seções sobre instalação limpa, calibração do campo, testes e exportação e validação do JSON. Depois, leia [`calibration.py`](../../cv_pipeline/src/calibration.py), [`exporter.py`](../../cv_pipeline/src/exporter.py) e [`validate_output.py`](../../cv_pipeline/src/validate_output.py).

**Observe:**

- A calibração calcula uma transformação de pontos em pixels para pontos conhecidos do campo. Para um jogador, converte-se o ponto dos pés (o centro da base da caixa), nunca o centro da caixa.
- O exportador gera `frame_id` e `timestamp` por conta própria e se recusa a gravar um arquivo que não passe no próprio validador.
- O lado Python é mais rigoroso que o lado Java: por exemplo, uma velocidade entre frames acima de 40 km/h para jogador ou árbitro, ou acima de 100 km/h para a bola, é um erro. As [open gaps](../reference/tracking-json-v1.md#tracking-json-v1-contract) no README da raiz listam as consequências.
- O [filtro experimental de bola parada](../../cv_pipeline/README.md#filtro-opcional-de-bola-parada-ta-141) vem desligado por padrão. Quando ligado, pode remover a bola quase imóvel enquanto o cobrador espera a mais de 3 m.
- A conversão das classes de time `0` e `1` para os IDs de time `1` e `2` não é automática. Ela exige a opção explícita `--team-ids-zero-based`. O projeto não tem um classificador de times: a opção só converte IDs produzidos por um classificador que você fornece.

**Exercício:** primeiro, execute os testes do exportador e do validador, que não precisam de instalação. A partir da raiz do repositório:

```powershell
python -m unittest discover -s cv_pipeline/tests -p "test_exporter.py" -v
python -m unittest discover -s cv_pipeline/tests -p "test_validate_output.py" -v
```

Depois, monte o ambiente completo. Ele baixa pacotes grandes (PyTorch e Ultralytics, entre outros). Estes comandos começam na raiz do repositório, entram em `cv_pipeline` e voltam à raiz no fim. No Windows PowerShell:

```powershell
cd cv_pipeline
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python scripts/check_environment.py
python -m unittest discover -s tests -v
cd ..
```

Se o PowerShell bloquear o script de ativação, execute isto uma vez na sessão atual, como diz o README do pipeline de CV:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
```

No macOS e no Linux:

```bash
cd cv_pipeline
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python scripts/check_environment.py
python -m unittest discover -s tests -v
cd ..
```

Se `python3.12` não existir, instale primeiro o Python 3.12. Ative o ambiente virtual de novo em cada terminal novo.

**Ponto de verificação:** os dois arquivos de teste rápidos passam e, depois da configuração completa, a verificação do ambiente imprime `Environment is ready.` e a suíte inteira passa.

### Etapa 12: O frontend JavaFX e seu cliente HTTP

**Objetivo:** ver como um cliente desktop conversa com a API sem compartilhar nenhum código com ela.

**Leia:** o [README do frontend](../../frontend/README.md) (em português), [`SceneManager`](../../frontend/src/main/java/com/taticanalytics/frontend/app/SceneManager.java), [`HomeController`](../../frontend/src/main/java/com/taticanalytics/frontend/controller/HomeController.java) com [`home.fxml`](../../frontend/src/main/resources/fxml/home.fxml), [`AnalyticsApiClient`](../../frontend/src/main/java/com/taticanalytics/frontend/client/AnalyticsApiClient.java), [`AnalyticsApiConfig`](../../frontend/src/main/java/com/taticanalytics/frontend/client/AnalyticsApiConfig.java) e [`ApiTasks`](../../frontend/src/main/java/com/taticanalytics/frontend/concurrent/ApiTasks.java).

**Observe:**

- `AnalyticsApiClient` reutiliza um único `java.net.http.HttpClient`, define timeouts explícitos e lança `ApiClientException` com uma classificação (`HTTP_ERROR`, `TIMEOUT`, `CONNECTION_ERROR` e outras).
- As configurações são resolvidas nesta ordem: propriedade da JVM, variável de ambiente, `application.properties`, padrão embutido. Com `mvn javafx:run`, use variáveis de ambiente, porque o plugin não repassa as flags `-D` para a JVM da aplicação.
- As chamadas do cliente bloqueiam, então o `ApiTasks` as executa em um pequeno pool de threads daemon e entrega os resultados na thread do JavaFX. Os controllers se protegem contra resultados que chegam depois que a tela ou a requisição deixou de ser a atual.
- As telas são FXML, cada uma com uma classe controller, e o `SceneManager` troca a raiz de uma única `Scene`.
- O frontend copia os formatos de resposta para o próprio pacote `model` em vez de depender do núcleo.
- No `home.fxml`, o botão de nova tentativa começa oculto (`visible="false"`). O `HomeController` só o mostra quando a consulta da lista de jogadores falha e o oculta de novo quando uma nova consulta começa.

**Exercício:** inicie a API na porta 8080 (o padrão do cliente) no terminal A, a partir da raiz do repositório:

```powershell
mvn -f java_core/pom.xml spring-boot:run "-Dspring-boot.run.arguments=--server.address=127.0.0.1"
```

No terminal B, inicie a janela a partir do diretório `frontend`:

```powershell
cd frontend
mvn clean javafx:run
```

Depois, siga o caminho da falha, nesta ordem:

1. Espere a lista de jogadores carregar. Selecione um jogador e clique em **Analisar jogador**. A tela de análise abre.
2. Encerre a API no terminal A com Ctrl+C.
3. Clique em **Voltar** para retornar à tela principal. A tela inicia uma nova consulta. Ela falha, mostra uma mensagem de conexão que começa com "Não foi possível conectar ao servidor de análises" e mostra o botão **Tentar novamente**.
4. Inicie a API de novo no terminal A. Clique em **Tentar novamente**. A lista de jogadores carrega e o botão desaparece.

Os rótulos acima são os textos da própria tela, que já estão em português. Mude o endereço da API com a variável de ambiente `TATICANALYTICS_API_BASE_URL`. Quando terminar, feche a janela e encerre a API. Volte à raiz do repositório com `cd ..`.

**Ponto de verificação:** a partir da raiz do repositório:

```powershell
mvn -f frontend/pom.xml -B "-Dtest=AnalyticsApiClientTest,ApiErrorTranslatorTest,FieldTransformTest" test
```

### Etapa 13: Envio com progresso e estados dos painéis

**Objetivo:** estudar o código de cliente mais complexo do projeto: enviar um arquivo em streaming, informar o progresso e cancelar.

**Leia:** [`MatchUploadController`](../../frontend/src/main/java/com/taticanalytics/frontend/controller/MatchUploadController.java), `uploadMatch` em [`AnalyticsApiClient`](../../frontend/src/main/java/com/taticanalytics/frontend/client/AnalyticsApiClient.java), [`MatchUploadBody`](../../frontend/src/main/java/com/taticanalytics/frontend/client/MatchUploadBody.java), [`TrackingFileValidator`](../../frontend/src/main/java/com/taticanalytics/frontend/client/TrackingFileValidator.java) e [`DataStateView`](../../frontend/src/main/java/com/taticanalytics/frontend/component/DataStateView.java). O comportamento está descrito em "Upload de partida" e "Tela de envio de partida" no README do frontend.

```mermaid
sequenceDiagram
    participant U as MatchUploadController
    participant T as ApiTasks (thread em segundo plano)
    participant C as AnalyticsApiClient
    participant S as API do núcleo
    U->>T: submit(uploadMatch(file, progress))
    T->>C: uploadMatch
    C->>C: validar o arquivo localmente (extensão, tamanho, sintaxe JSON, estrutura de nível superior)
    C->>S: POST /matches (multipart, enviado em streaming por MatchUploadBody)
    C-->>U: callbacks de progresso (bytes entregues ao cliente)
    S->>S: interpretar e validar os dados v1
    S-->>C: 201 com matchId
    C-->>T: matchId
    T-->>U: sucesso na thread do JavaFX
    U->>U: abrir o dashboard da partida (matchId)
```

**Observe:**

- Antes de qualquer requisição, o `TrackingFileValidator` confere se o arquivo tem a extensão `.json`, é um arquivo comum e tem no máximo 640 MiB. Ele lê a sintaxe JSON e a estrutura de nível superior: um objeto que tem um array `frames`. Ele não confere os frames nem as entidades, porque isso é trabalho do servidor. Ele também compara o tamanho e a data de modificação antes e depois dessa verificação.
- Quando o cliente HTTP abre o stream, o `MatchUploadBody` confere de novo que o arquivo não mudou. Ele também confere o número de bytes lidos durante o envio.
- O progresso conta os bytes entregues ao cliente HTTP. Chegar a 100% não significa que o servidor recebeu ou processou o arquivo.
- Não há nova tentativa automática. Depois de um timeout ou de um cancelamento, o servidor ainda pode registrar a partida, e uma repetição pode criar uma duplicata e remover uma partida mais antiga.
- O `DataStateView` tem quatro estados (`LOADING`, `CONTENT`, `EMPTY`, `ERROR`) e uma ação de nova tentativa, e os painéis o usam para que todos mostrem as falhas do mesmo jeito.
- A verificação de tamanho existe porque o `HttpClient` do JDK 17 pode falhar com uma `IOException` antes de ler uma resposta `413` ([REST API](../README.md#rest-api)).

**Exercício:** leia os testes do cliente que usam um servidor stub local (`MatchUploadClientTest`, `MatchUploadFailureCasesTest`, `MatchUploadLocalFailureTest`) e liste os casos de falha. Depois, em uma sessão gráfica, execute o teste de janela da tela de envio.

**Ponto de verificação:**

```powershell
mvn -f frontend/pom.xml -B "-Dtest=MatchUploadBodyTest,TrackingFileValidatorTest,MatchUploadClientTest,MatchUploadFailureCasesTest,MatchUploadLocalFailureTest" test
mvn -f frontend/pom.xml "-Dtest=MatchUploadViewIT" test
```

O segundo comando abre uma janela contra um stub local. Execute-o sozinho, em uma sessão gráfica.

---

## Parte 3: Como começar a construir

Este roteiro reconstrói um projeto parecido em pequenos passos. Cada marco compila e termina com um teste que você escreve. Crie o seu próprio repositório vazio. Escreva primeiro a sua versão de cada marco e depois compare com os arquivos citados na última coluna. Use o repositório como solução de referência e não copie arquivos sem lê-los.

**Configuração do projeto.** Antes do marco 1, escolha você mesmo a configuração de build: um projeto Maven com `src/main/java` para o código e `src/test/java` para os testes, Java release 17, JUnit 5 e uma versão do plugin Maven Surefire que execute testes JUnit 5. O [`java_core/pom.xml`](../../java_core/pom.xml) mostra uma escolha que funciona. Mantenha a partida de exemplo como recurso de teste, para que todo marco consiga carregá-la. Execute `mvn test` ao fim de cada marco. Cada marco acrescenta pelo menos um teste que atravessa a nova fronteira (por exemplo, do texto JSON para frames, ou do HTTP para o serviço).

### Marcos

| # | Construa | Verifique com | Compare com |
| --- | --- | --- | --- |
| 1 | O projeto Maven da configuração acima. Um modelo com `Entity`, `Player`, `Ball` e `FrameData`. | Um teste que monta um frame à mão e o lê de volta. | [`FrameDataTest`](../../java_core/src/test/java/com/taticanalytics/model/FrameDataTest.java) |
| 2 | Um parser de uma string de JSON de tracking para uma lista de frames, por meio de records DTO. Comece pelo [exemplo válido](../reference/tracking-json-v1.md#valid-example) do contrato v1. | Um teste que interpreta o exemplo e confere a contagem de entidades. | [`JsonFrameParser`](../../java_core/src/main/java/com/taticanalytics/io/JsonFrameParser.java), [`JsonFrameParserTest`](../../java_core/src/test/java/com/taticanalytics/io/JsonFrameParserTest.java) |
| 3 | Validação da entrada: rejeitar uma propriedade obrigatória ausente, descartar uma entidade muito fora do campo e limitar (clamp) pequenos excessos. | Um teste por regra em [Validation on load](../README.md#validation-on-load-ta-76). | [`CoordinateSanitizerTest`](../../java_core/src/test/java/com/taticanalytics/validation/CoordinateSanitizerTest.java) |
| 4 | Uma primeira métrica: a distância total de um jogador, escrita diretamente em uma classe de serviço. Aplique a regra de continuidade desde o início. | Um teste com uma partida de dois frames e uma distância conhecida, e um segundo teste com uma lacuna nos IDs dos frames. | [`AnalyticsServiceTest`](../../java_core/src/test/java/com/taticanalytics/service/AnalyticsServiceTest.java) |
| 5 | Strategy. Extraia a métrica para trás de uma interface e depois acrescente a velocidade máxima, o heatmap e a posse como strategies. A posse por jogador e por time deve compartilhar uma única classe. | Os testes antigos continuam passando sem alterações, e os testes novos chamam cada strategy diretamente. | [`service.strategy`](../../java_core/src/main/java/com/taticanalytics/service/strategy/) |
| 6 | Observer. Publique as mudanças de posse sem mudar o tipo de retorno do cálculo. | Um teste com um observer que registra os eventos, em uma partida com uma mudança de posse conhecida. | [`AnalyticsServicePossessionObserverTest`](../../java_core/src/test/java/com/taticanalytics/service/AnalyticsServicePossessionObserverTest.java) |
| 7 | Uma API Spring Boot com endpoints `GET` para as métricas, parâmetros de consulta validados e um único tratador de erros. Inclua um endpoint de listagem como `GET /players`, que devolve os jogadores, a bola e os árbitros de uma partida. Assim, um cliente pode ficar só com as entradas cujo tipo é `player`. | Testes `@WebMvcTest` com `MockMvc`, incluindo um caso `400` e o endpoint de listagem. | [`AnalyticsControllerTest`](../../java_core/src/test/java/com/taticanalytics/controller/AnalyticsControllerTest.java), [`AnalyticsEntityListingTest`](../../java_core/src/test/java/com/taticanalytics/controller/AnalyticsEntityListingTest.java) |
| 8 | Envio: um endpoint multipart, um armazenamento em memória com capacidade fixa, frames congelados e um parâmetro `matchId`. | Um teste de integração em uma porta livre e um teste de concorrência que pausa um leitor em um ponto conhecido. | [`MatchUploadIntegrationTest`](../../java_core/src/test/java/com/taticanalytics/controller/MatchUploadIntegrationTest.java), [`MatchStoreConcurrencyTest`](../../java_core/src/test/java/com/taticanalytics/service/MatchStoreConcurrencyTest.java) |
| 9 | CI: um workflow que executa os testes em pull requests. Você pode acrescentá-lo depois do marco 1 e estendê-lo a cada módulo. O projeto usa jobs independentes para o núcleo e para o frontend. | Um pull request que falha quando um teste falha. | [`test.yml`](../../.github/workflows/test.yml) |
| 10 | Uma janela JavaFX mínima com um cliente HTTP: na inicialização, chame o endpoint de listagem do marco 7 fora da thread da interface e mostre as entradas cujo tipo é `player`. | Um teste do cliente contra um servidor stub que devolve uma lista com um jogador, a bola e um árbitro, e uma execução manual contra a sua API. | [`AnalyticsApiClientTest`](../../frontend/src/test/java/com/taticanalytics/frontend/client/AnalyticsApiClientTest.java), [`HomeController`](../../frontend/src/main/java/com/taticanalytics/frontend/controller/HomeController.java) |
| 11 | Um painel de estatísticas e um painel de heatmap que chamam os endpoints de estatísticas e de heatmap, com um desenho do campo e uma transformação de metros para pixels. | Um teste unitário da transformação, conferindo os cantos do campo, e testes do cliente contra um servidor stub que conferem o caminho e os parâmetros de consulta de cada chamada dos painéis. | [`FieldTransformTest`](../../frontend/src/test/java/com/taticanalytics/frontend/component/FieldTransformTest.java) |
| 12 | Envio a partir da janela, com verificações locais, progresso e cancelamento. | Testes para cada falha local (tipo de arquivo, tamanho, JSON inválido, arquivo alterado), para uma resposta HTTP de erro e para um envio cancelado. | [`TrackingFileValidatorTest`](../../frontend/src/test/java/com/taticanalytics/frontend/client/TrackingFileValidatorTest.java), [`MatchUploadBodyTest`](../../frontend/src/test/java/com/taticanalytics/frontend/client/MatchUploadBodyTest.java), [`MatchUploadClientTest`](../../frontend/src/test/java/com/taticanalytics/frontend/client/MatchUploadClientTest.java) |
| 13 | Estados dos painéis: carregando, conteúdo, vazio e erro com nova tentativa, em um único componente reutilizável. | Um teste de janela que percorre cada estado. | [`DataStateViewIT`](../../frontend/src/test/java/com/taticanalytics/frontend/component/DataStateViewIT.java) |
| 14 (opcional) | Um produtor em Python. Defina a calibração, exporte o JSON e valide-o com um script, depois alimente o seu núcleo com ele. | Testes unitários com dados sintéticos e uma execução do validador no arquivo exportado. | [`exporter.py`](../../cv_pipeline/src/exporter.py), [`validate_output.py`](../../cv_pipeline/src/validate_output.py) |
| 15 (opcional) | Empacote as classes de análise como um segundo JAR e confira a fronteira na CI. | Um consumidor que executa apenas com esse JAR no classpath. | [`CoreConsumer.java`](../../java_core/examples/core-consumer/CoreConsumer.java) |

Não construa o frontend antes de a API funcionar, e não construa a API antes de as métricas terem testes. Assim, cada camada é conferida contra a de baixo. Escreva o contrato (marco 2) antes de o lado de CV existir e use JSON escrito à mão até existir um produtor. Isso permite desenvolver as partes Java e Python de forma independente.

### Decisões que valem a pena copiar

Cada decisão tem a seção da documentação que registra os motivos e os custos dela.

- **Escreva primeiro o contrato de dados.** O acordo do JSON v1 foi o que permitiu às partes Python e Java avançarem de forma independente. Veja o [contrato](../README.md#tracking-json-v1-contract).
- **Interprete em DTOs e depois converta para o modelo.** Um valor JSON ausente não pode virar zero. Veja [DTO](../README.md#data-transfer-object-dto).
- **Descarte a entidade ruim, não o arquivo.** Uma leitura ruim não deve estragar uma partida, mas uma propriedade obrigatória ausente é um contrato quebrado e rejeita o arquivo. Veja [por que descartar](../README.md#validation-on-load-ta-76).
- **Uma facade, muitas strategies.** Acrescentar uma métrica é acrescentar uma classe. Veja [Strategy](../README.md#design-pattern-strategy-ta-77).
- **Credite a posse ao jogador que a tinha antes.** Isso evita dar tempo a um jogador que só ganhou a bola depois. Veja [Temporal state](../README.md#temporal-state-avoiding-retroactive-attribution).
- **Publique dados imutáveis para leitores concorrentes.** Monte, congele e depois compartilhe. Veja [`FrameData`](../README.md#framedata).
- **Mantenha as constantes em uma única classe.** O tamanho do campo, o raio de posse e as tolerâncias estão em `MatchConstants`.
- **Mantenha o cliente independente do código do servidor.** O frontend fala HTTP e mantém os próprios tipos de resposta, então o servidor pode mudar por dentro.
- **Registre a decisão por escrito.** O README do núcleo Java e a seção de arquitetura registram por que o módulo não foi dividido e quando revisar essa escolha.

### Armadilhas comuns

| Armadilha | O que aconteceu | Leia |
| --- | --- | --- |
| Pixels em vez de metros | Um exemplo antigo tinha coordenadas em pixels. O heatmap voltava vazio em silêncio e as distâncias saíam erradas sem nenhum erro. | [Coordinate units](../README.md#coordinate-units-ta-43) |
| Entidades ausentes | Um jogador que fica oculto ou sai da imagem não aparece no frame. Não repita nem interpole posições, e não trate uma lacuna como movimento zero. | [Contract](../README.md#tracking-json-v1-contract), [continuity](../README.md#frame-continuity-rule) |
| Frames que não são consecutivos | Os totais só acumulam entre IDs de frames consecutivos que estejam os dois em jogo. Uma lacuna reduz os totais. | [Continuity rule](../README.md#frame-continuity-rule) |
| IDs | A bola é 0, os jogadores começam em 1, os árbitros começam em 1000. Um ID de jogador que chegue a 1000 pode colidir com um árbitro, e o exportador aborta. Um ID reutilizado depois de uma lacuna junta duas trilhas em um só jogador. | [Open gaps](../reference/tracking-json-v1.md#open-gaps-in-the-v1-agreement-ta-50) |
| Sem reidentificação | O contrato não tem regra para unir trilhas. Se um produtor que rastreia objetos perde um deles, o objeto recebe um novo ID quando volta, e as métricas das duas trilhas ficam separadas. Este repositório ainda não rastreia objetos entre frames. | [Contract](../README.md#tracking-json-v1-contract) |
| Numeração errada dos times | Um classificador de times pode produzir 0 e 1, e o contrato exige 1 e 2. A conversão é explícita (`--team-ids-zero-based`). | [Format agreement](../reference/tracking-json-v1.md#format-agreement-ta-50) |
| Limites de velocidade só no Python | O validador em Python rejeita mais de 40 km/h para jogadores e árbitros e mais de 100 km/h para a bola (por padrão), então um chute muito forte bloqueia uma exportação direta. | [Open gaps](../reference/tracking-json-v1.md#open-gaps-in-the-v1-agreement-ta-50) |
| Bordas do heatmap | Uma posição exatamente na borda oposta era descartada, e um valor negativo pequeno caía na coluna 0 porque o cast para `int` trunca em direção a zero. | [`HeatmapGrid`](../README.md#heatmapgrid) |
| Valores padrão de tipos primitivos | Um número ausente lido em um tipo primitivo vira zero em silêncio. Use tipos wrapper na entrada. | [DTO](../README.md#data-transfer-object-dto) |
| Estado mutável compartilhado | Um observer inscrito em uma strategy compartilhada recebe os eventos de todos os cálculos, então a linha do tempo mistura cálculos. Passe um observer novo a uma única chamada. | [Observing possession](../README.md#observing-possession-ta-83) |
| Direção do eixo | O `y` do tracking cresce para baixo. O `y` cartesiano cresce para cima. Misturá-los espelha a imagem na vertical. | `FieldTransform` no [README do frontend](../../frontend/README.md) (seção "Componente do campo") |
| Envios grandes demais | O servidor pode fechar a conexão depois de escrever `413`, e o `HttpClient` do JDK 17 pode lançar uma `IOException` antes de ler a resposta. Confira o tamanho localmente. | [REST API](../README.md#rest-api) |
| Bloquear a thread da interface | As chamadas do cliente bloqueiam. Execute-as em tarefas em segundo plano e ignore resultados obsoletos. | [`ApiTasks`](../../frontend/src/main/java/com/taticanalytics/frontend/concurrent/ApiTasks.java) |
| Repetir um envio | Um timeout não prova que o servidor ignorou o arquivo, então uma nova tentativa automática poderia registrá-lo duas vezes. | README do frontend, "Upload de partida" |
| BOM no JSON | O validador rejeita UTF-8 com BOM, e o `Set-Content -Encoding utf8` do Windows PowerShell 5.1 grava um. | [How to validate the example](../reference/tracking-json-v1.md#how-to-validate-the-example) |

---

## Glossário

Este glossário também é a referência de termos para as traduções. A terceira coluna diz o que uma tradução faz com cada termo. **Manter** significa que o termo é um identificador, um nome de arquivo, um valor, um nome de produto ou um texto exibido pelo software. A tradução o mantém como está escrito. **Traduzir** significa que a tradução usa um equivalente fixo para o termo em todo o texto. **Manter e explicar** significa que o nome em inglês é corrente na área: a tradução o mantém e o explica uma única vez, no primeiro uso. A tradução não altera código, comandos, nomes de arquivos, chaves JSON, fórmulas, mensagens de teste nem os textos em português da interface.

| Termo | Significado aqui | Tradução |
| --- | --- | --- |
| Dados de rastreamento (tracking data) | Posições da bola, dos jogadores e dos árbitros, frame a frame. `Tracking JSON` e `JSON de tracking` mantêm o termo em inglês como nome do formato. | Traduzir |
| Frame | O estado do campo em um instante: um `frame_id`, um `timestamp` e as entidades vistas. | Traduzir |
| Entidade (entity) | Qualquer coisa com um ID e uma posição: um `Player`, `Referee` ou `Ball`. | Traduzir no texto corrido. Manter `Entity` como nome de classe. |
| ID | O número que identifica uma entidade ou um frame. Escrito `id` só dentro de código e JSON. | Traduzir |
| Campo (pitch) | O campo de jogo de futebol. O guia sempre diz "campo" no texto corrido e usa "field" só dentro de identificadores, como `FieldCanvas`. | Traduzir |
| Coordenadas do campo (pitch coordinates) | `x` ao longo do comprimento (0 a 105 m) e `y` ao longo da largura (0 a 68 m), com origem no canto superior esquerdo. | Traduzir |
| Calibração (calibration) | Uma transformação de pixels do vídeo para metros do campo, construída a partir de pontos de referência conhecidos. | Traduzir |
| Homografia (homography) | A matriz 3 por 3 que mapeia pontos entre duas vistas de um plano, como uma imagem e o campo. | Traduzir |
| Ponto dos pés (foot point) | O centro da base de uma caixa de detecção, usado como a posição de um jogador. | Traduzir |
| Detecção (detection) | Encontrar objetos em um frame do vídeo. | Traduzir |
| Trilha (track) | A sequência de posições de um objeto ao longo dos frames. | Traduzir |
| Reidentificação (re-identification) | Reconhecer que uma nova trilha é um objeto que já foi visto antes. | Traduzir |
| Observação (observation) | Um registro preparado de um objeto em um frame, em metros, entregue ao exportador. | Traduzir |
| Produtor (producer) | Um programa que grava JSON de tracking, como o pipeline de CV. | Traduzir |
| Posse (possession) | Crédito ao jogador mais próximo da bola, dentro de um raio, com o tempo creditado ao jogador que tinha a posse antes. | Traduzir |
| Heatmap (mapa de calor) | Uma grade com o tempo acumulado em cada célula do campo. | Manter e explicar |
| Regra de continuidade (continuity rule) | As métricas só somam entre frames consecutivos que estejam os dois em jogo. | Traduzir |
| Métrica (metric) | Um valor calculado a partir dos frames, como distância, velocidade, posse ou um heatmap. | Traduzir |
| `IN_PLAY`, `OUT_OF_PLAY`, `HALF_TIME` | Valores de `GameStatus` para um frame. | Manter |
| Strategy | Um padrão que coloca algoritmos intercambiáveis atrás de uma única interface. | Manter e explicar |
| Observer | Um padrão em que um sujeito notifica inscritos sobre eventos. | Manter e explicar |
| DTO | Um objeto simples que espelha o formato dos dados de entrada antes de virar um objeto de domínio. | Manter e explicar |
| Facade | Uma classe (`AnalyticsService`) que esconde um conjunto de colaboradores atrás de métodos simples. | Manter e explicar |
| Congelar (freeze) | Tornar um frame e suas entidades somente leitura antes de compartilhá-los entre threads. | Traduzir no texto corrido. Manter `freeze()`. |
| Envio (upload) | Enviar um arquivo de tracking para a API. | Traduzir |
| Remoção (eviction) | Remover a partida enviada mais antiga quando o armazenamento está cheio. | Traduzir |
| `matchId` | O UUID que a API devolve para uma partida enviada. | Manter |
| Multipart | O formato do corpo HTTP usado para enviar um arquivo. | Manter e explicar |
| FXML | Um formato XML para descrever telas do JavaFX. | Manter |
| Tela e painel (screen and panel) | Uma tela é a vista de uma janela inteira. Um painel é uma parte de uma tela. | Traduzir |
| Ponto de verificação (checkpoint) | O comando no fim de uma etapa que confere o seu entendimento. | Traduzir |
| Marco (milestone) | Um estágio do roteiro de construção da Parte 3. | Traduzir |
| Teste temporário (temporary test) | Um arquivo de teste que você cria para um exercício e apaga depois. | Traduzir |
| Servidor stub (stub server) | Um pequeno servidor local que responde com respostas fixas, usado em testes do cliente. | Manter e explicar |
| JavaFX Application Thread | A única thread que pode alterar a interface visível. | Manter |
| Bean | Um objeto criado e conectado pelo Spring. | Manter e explicar |
| CORS | A regra do navegador que limita quais páginas podem chamar uma API de outra origem. | Manter e explicar |
| CI | Integração contínua: os testes rodam automaticamente em cada pull request. | Manter e explicar |

## Referências oficiais

Apenas fontes oficiais. As páginas de projetos com muitas versões são indicadas como a página principal do projeto.

**Java e build**

- [Java SE 17 documentation](https://docs.oracle.com/en/java/javase/17/) e [dev.java](https://dev.java/)
- [Apache Maven](https://maven.apache.org/guides/)
- [JUnit 5.10.2 user guide](https://docs.junit.org/5.10.2/user-guide/), a versão usada pelo frontend
- [Jackson](https://github.com/FasterXML/jackson)

**Spring e web**

- [Spring Boot](https://spring.io/projects/spring-boot)
- [HTTP semantics (RFC 9110)](https://www.rfc-editor.org/rfc/rfc9110.html)
- [JSON (RFC 8259)](https://www.rfc-editor.org/rfc/rfc8259)

**JavaFX**

- [OpenJFX](https://openjfx.io/)
- [Scene Builder](https://gluonhq.com/products/scene-builder/)

**Python e visão computacional**

- [Python documentation](https://docs.python.org/3/), incluindo o [módulo `unittest`](https://docs.python.org/3/library/unittest.html)
- [OpenCV documentation](https://docs.opencv.org/)
- [Ultralytics documentation](https://docs.ultralytics.com/)

**Ferramentas**

- [Git documentation](https://git-scm.com/doc)
- [GitHub Actions documentation](https://docs.github.com/en/actions)
- [Mermaid](https://mermaid.js.org/)

**Futebol**

- [IFAB Laws of the Game, the field of play](https://www.theifab.com/laws/latest/the-field-of-play/), usado pelo frontend no desenho do campo.

## O que o projeto ainda não faz

Este guia não promete nada além desta lista. Consulte as seções [Current Limitations](../README.md#current-limitations) e [Roadmap](../README.md#roadmap) para ver atualizações.

- **Nada de vídeo até JSON de ponta a ponta.** O pipeline de CV ainda não rastreia entidades entre frames nem classifica times. A detecção funciona em um único frame, e o exportador recebe observações que você prepara. A qualidade da detecção em vídeos reais tem lacunas conhecidas, como jogadores não detectados e detecções fora do campo.
- **Câmera em movimento não é tratada.** A calibração é feita a partir de um frame-chave. Acompanhar o movimento da câmera está planejado.
- **Sem autenticação e sem persistência.** As partidas enviadas ficam na memória (4 por instância) e somem ao reiniciar. Execute a API em `127.0.0.1`.
- **Sem endpoint de download.** A exportação em CSV existe apenas na aplicação de console.
- **O intervalo não pode ser enviado.** O esquema v1 não tem como carregar `HALF_TIME`, e a inferência de jogo parado vem desligada por padrão e é aproximada.
- **Não é publicado como biblioteca.** O JAR do núcleo é um `1.0-SNAPSHOT`, sem promessa de compatibilidade e sem repositório remoto.
- **O frontend é parcial.** Os painéis de posse e o ranking de distância existem como componentes, mas não são alcançáveis pela navegação. As telas mostram texto em português, e os testes de janela precisam de uma sessão gráfica.
- **O contrato v1 tem lacunas abertas.** Exemplos são o limite de velocidade da bola, colisões de ID, jogadores com time desconhecido e a reutilização de um ID depois de uma lacuna.
- **Sem rastreamento e sem reidentificação.** Os objetos não são acompanhados entre frames. Se um produtor fornece trilhas e perde uma, o objeto volta com um novo ID.
- **Sem detecção de eventos da partida.** O projeto não detecta passes, finalizações nem outros eventos a partir do vídeo. O Observer informa as mudanças de posse que o núcleo calcula a partir das posições, e a inferência de jogo parado é opcional e aproximada.
- **As traduções acompanham o texto em inglês.** As versões em português (Brasil), espanhol, italiano, alemão, francês e árabe são traduções da versão em inglês. Se houver divergência, vale o texto em inglês.
