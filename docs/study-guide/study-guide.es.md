# Guía de estudio de TaticAnalytics

**Idioma:** [English](study-guide.en.md) · [Português (Brasil)](study-guide.pt-BR.md) · Español · [Italiano](study-guide.it.md) · [Deutsch](study-guide.de.md) · [Français](study-guide.fr.md) · [العربية](study-guide.ar.md) · [Todos los idiomas](README.md)

[Índice de la documentación](../README.md) · [README del proyecto](../../README.md)

TaticAnalytics convierte datos de seguimiento (tracking) del fútbol en distancia recorrida y velocidad máxima de cada jugador, posesión del balón y heatmaps (mapas de calor: cuadrículas con el tiempo acumulado en cada zona del terreno de juego). Esta guía usa el proyecto como referencia para aprender. Te dice dónde estudiar, cómo estudiar y cómo empezar a construir un proyecto como este.

## Tabla de contenidos

- [A quién va dirigida esta guía](#a-quién-va-dirigida-esta-guía)
- [Parte 1: Dónde estudiar](#parte-1-dónde-estudiar)
  - [Las tres partes](#las-tres-partes)
  - [Cómo fluyen los datos](#cómo-fluyen-los-datos)
  - [Mapa del núcleo en Java](#mapa-del-núcleo-en-java)
  - [Mapa del frontend](#mapa-del-frontend)
  - [Mapa del pipeline de CV](#mapa-del-pipeline-de-cv)
  - [Dónde está cada tema en docs/README.md](#dónde-está-cada-tema-en-docsreadmemd)
- [Parte 2: Cómo estudiar](#parte-2-cómo-estudiar)
  - [Paso 0: Ejecútalo](#paso-0-ejecútalo)
  - [Paso 1: El contrato del tracking JSON v1](#paso-1-el-contrato-del-tracking-json-v1)
  - [Paso 2: El modelo de dominio y la inmutabilidad](#paso-2-el-modelo-de-dominio-y-la-inmutabilidad)
  - [Paso 3: Lectura y validación de la entrada](#paso-3-lectura-y-validación-de-la-entrada)
  - [Paso 4: Una primera métrica y la regla de continuidad](#paso-4-una-primera-métrica-y-la-regla-de-continuidad)
  - [Paso 5: El patrón Strategy](#paso-5-el-patrón-strategy)
  - [Paso 6: El patrón Observer](#paso-6-el-patrón-observer)
  - [Paso 7: La API REST, la inyección de dependencias y el manejo de errores](#paso-7-la-api-rest-la-inyección-de-dependencias-y-el-manejo-de-errores)
  - [Paso 8: Subidas, concurrencia y partidos congelados](#paso-8-subidas-concurrencia-y-partidos-congelados)
  - [Paso 9: Pruebas e integración continua](#paso-9-pruebas-e-integración-continua)
  - [Paso 10: El núcleo como JAR](#paso-10-el-núcleo-como-jar)
  - [Paso 11: El pipeline de CV](#paso-11-el-pipeline-de-cv)
  - [Paso 12: El frontend JavaFX y su cliente HTTP](#paso-12-el-frontend-javafx-y-su-cliente-http)
  - [Paso 13: Subida con progreso y estados de los paneles](#paso-13-subida-con-progreso-y-estados-de-los-paneles)
- [Parte 3: Cómo empezar a construir](#parte-3-cómo-empezar-a-construir)
  - [Hitos](#hitos)
  - [Decisiones que vale la pena copiar](#decisiones-que-vale-la-pena-copiar)
  - [Errores comunes](#errores-comunes)
- [Glosario](#glosario)
- [Referencias oficiales](#referencias-oficiales)
- [Lo que el proyecto aún no hace](#lo-que-el-proyecto-aún-no-hace)

## A quién va dirigida esta guía

Quieres aprender leyendo y ejecutando un proyecto real, pequeño y con varios lenguajes, y después construir tu propia versión.

**Debes saber:**

- Java básico: clases, interfaces, genéricos, colecciones y records. Java 17 es la versión base del proyecto.
- Python básico: funciones, módulos y cómo ejecutar un script.
- Git: clonar, crear una rama (branch) y hacer commits.
- Qué son HTTP y JSON: una solicitud, un código de estado y un objeto JSON.

**No necesitas saber:**

- Analítica de fútbol ni visión artificial. El núcleo en Java y el frontend trabajan con números en metros, y la guía explica cada término cuando aparece.
- Spring ni JavaFX de antemano. La guía señala las líneas relevantes y la documentación oficial.
- Aprendizaje automático. El pipeline de CV (CV es computer vision, visión artificial: la cadena que produce el JSON) se presenta como un productor de JSON, y puedes estudiar el resto sin ejecutarlo.

**Herramientas:** JDK 17, Maven 3.9, Git y Python 3.12. Python se usa en el [Paso 1](#paso-1-el-contrato-del-tracking-json-v1), el [Paso 4](#paso-4-una-primera-métrica-y-la-regla-de-continuidad), el [Paso 9](#paso-9-pruebas-e-integración-continua) y el [Paso 11](#paso-11-el-pipeline-de-cv), así que instálalo antes de empezar. Los pasos que abren ventanas de JavaFX necesitan una sesión gráfica.

**Cómo usarla.** Haz la [Parte 1](#parte-1-dónde-estudiar) una sola vez y después sigue los pasos de la [Parte 2](#parte-2-cómo-estudiar) en orden. Todos los pasos tienen la misma forma: un objetivo, qué leer, qué observar, un ejercicio y un punto de verificación, que es un comando que ejecutas. La Parte 3 es para cuando quieras construir.

**Convenciones para los comandos:**

- Ejecuta cada comando desde la raíz del repositorio, salvo que el texto previo al bloque indique otro directorio. Los comandos de Maven usan `-f` con la ruta de un archivo `pom.xml`, así que no necesitas cambiar de directorio.
- Los ejemplos usan la sintaxis de PowerShell y dan el comando de macOS y Linux donde es distinto.
- Pon entre comillas los argumentos `-D` de Maven, como hace la documentación del proyecto, para que PowerShell los pase intactos.
- El comando de Python es `python` en los ejemplos. En Windows, `py -3.12` inicia Python 3.12 si `python` no está disponible. En macOS y Linux, usa `python3`.
- Algunos pasos usan dos terminales. La terminal A ejecuta la API y se queda abierta. La terminal B ejecuta los demás comandos. Detén la API con Ctrl+C cuando un paso lo indique.

La guía describe el repositorio tal como es. Cita la documentación del proyecto en lugar de copiarla, así que mantén abierto el [`docs/README.md`](../README.md) mientras lees. Los enlaces a `docs/README.md` y al README de la raíz llevan a secciones en inglés, y el texto del enlace conserva el título original. Muchos términos técnicos se mantienen en inglés, como es habitual en el área: por ejemplo Strategy, Observer, DTO, facade, heatmap, multipart, bean, CORS, CI, parser, record, endpoint, workflow, job, pull request, streaming, plugin y classpath. El Glosario (al final de la guía) explica los que figuran como «Mantener y explicar».

---

## Parte 1: Dónde estudiar

### Las tres partes

| Parte | Lenguaje | Carpeta | Qué hace |
| --- | --- | --- | --- |
| Pipeline de CV | Python 3.12 | [`cv_pipeline/`](../../cv_pipeline/) | Inspecciona el video, calibra el terreno de juego (de píxeles a metros), detecta objetos en un fotograma y exporta y valida el tracking JSON. |
| Núcleo en Java | Java 17, Spring Boot | [`java_core/`](../../java_core/) | Lee el tracking JSON, calcula las métricas y las sirve mediante una API REST. También tiene un punto de entrada por consola. |
| Frontend | Java 17, JavaFX 21 | [`frontend/`](../../frontend/) | Cliente de escritorio de la API REST: lista de jugadores, estadísticas, heatmap y subida de partidos. |

Cada parte es un proyecto independiente con su propia compilación. Lo único que comparten es el contrato JSON y la API HTTP. El motivo está registrado en la [frontend architecture decision](../README.md#frontend-architecture-decision-ta-87).

### Cómo fluyen los datos

```mermaid
flowchart LR
    V[Video] --> CV["cv_pipeline (Python): calibración y detección en un fotograma"]
    CV -. "observaciones preparadas a mano, en metros" .-> OBS["Observaciones"]
    OBS --> EXP["exporter.py y validate_output.py"]
    EXP --> J["Tracking JSON v1"]
    J --> P["JsonFrameParser"]
    subgraph core ["java_core"]
        P --> F["Lista de FrameData"]
        F --> A["AnalyticsService + clases Strategy"]
        A --> C["AnalyticsController (REST)"]
    end
    C -->|HTTP y JSON| UI["frontend (JavaFX)"]
    UI -->|"subida (multipart)"| C
```

Hoy el camino del video al JSON solo está automatizado en parte, y la flecha punteada del diagrama marca el paso manual. El pipeline de CV puede calibrar el terreno de juego y detectar objetos en un solo fotograma. Puede exportar y validar JSON, pero a partir de observaciones que preparas tú mismo. El seguimiento entre fotogramas y la clasificación de equipos aún no están construidos (consulta [los límites](#lo-que-el-proyecto-aún-no-hace)). El repositorio incluye un [partido de ejemplo](../../java_core/src/main/resources/tracking_sample.json) para que puedas estudiar todo lo que viene después sin ningún video. El flujo detallado está en [Data Flow](../README.md#data-flow) y en la sección [Architecture](../README.md#architecture).

### Mapa del núcleo en Java

Los paquetes están en [`java_core/src/main/java/com/taticanalytics/`](../../java_core/src/main/java/com/taticanalytics/). Los roles de los paquetes están en la [Class Guide](../README.md#class-guide).

| Paquete | Empieza por | Por qué |
| --- | --- | --- |
| `model` | [`Entity`](../../java_core/src/main/java/com/taticanalytics/model/Entity.java), [`Player`](../../java_core/src/main/java/com/taticanalytics/model/Player.java), [`Ball`](../../java_core/src/main/java/com/taticanalytics/model/Ball.java), [`Referee`](../../java_core/src/main/java/com/taticanalytics/model/Referee.java), [`FrameData`](../../java_core/src/main/java/com/taticanalytics/model/FrameData.java), [`GameStatus`](../../java_core/src/main/java/com/taticanalytics/model/GameStatus.java) | El vocabulario de todo el proyecto. También los resultados [`PlayerStats`](../../java_core/src/main/java/com/taticanalytics/model/PlayerStats.java), [`HeatmapGrid`](../../java_core/src/main/java/com/taticanalytics/model/HeatmapGrid.java) y [`TrackedEntitySummary`](../../java_core/src/main/java/com/taticanalytics/model/TrackedEntitySummary.java). |
| `io` y `io.dto` | [`JsonFrameParser`](../../java_core/src/main/java/com/taticanalytics/io/JsonFrameParser.java), [`TrackingFileDTO`](../../java_core/src/main/java/com/taticanalytics/io/dto/TrackingFileDTO.java), [`FrameDataDTO`](../../java_core/src/main/java/com/taticanalytics/io/dto/FrameDataDTO.java), [`EntityDTO`](../../java_core/src/main/java/com/taticanalytics/io/dto/EntityDTO.java), [`InvalidTrackingDataException`](../../java_core/src/main/java/com/taticanalytics/io/InvalidTrackingDataException.java) | El único lector de tracking JSON, usado por la consola y por la API. También [`GameStatusClassifier`](../../java_core/src/main/java/com/taticanalytics/io/GameStatusClassifier.java) y [`ExportService`](../../java_core/src/main/java/com/taticanalytics/io/ExportService.java). |
| `validation` | [`CoordinateValidator`](../../java_core/src/main/java/com/taticanalytics/validation/CoordinateValidator.java), [`CoordinateSanitizer`](../../java_core/src/main/java/com/taticanalytics/validation/CoordinateSanitizer.java), [`FrameIntegrityChecker`](../../java_core/src/main/java/com/taticanalytics/validation/FrameIntegrityChecker.java), [`CoordinateStatus`](../../java_core/src/main/java/com/taticanalytics/validation/CoordinateStatus.java) | Lo que el núcleo hace con una entrada incorrecta: conservarla, ajustarla al límite o descartarla. |
| `service` | [`AnalyticsService`](../../java_core/src/main/java/com/taticanalytics/service/AnalyticsService.java), [`MatchStore`](../../java_core/src/main/java/com/taticanalytics/service/MatchStore.java) | La facade (una sola clase que oculta varias colaboradoras tras métodos simples) a la que llaman la consola y la API, y el almacén en memoria de partidos. |
| `service.strategy` | [`MetricCalculationStrategy`](../../java_core/src/main/java/com/taticanalytics/service/strategy/MetricCalculationStrategy.java), [`MetricParams`](../../java_core/src/main/java/com/taticanalytics/service/strategy/MetricParams.java), [`DistanceSpeedStrategy`](../../java_core/src/main/java/com/taticanalytics/service/strategy/DistanceSpeedStrategy.java), [`PossessionStrategy`](../../java_core/src/main/java/com/taticanalytics/service/strategy/PossessionStrategy.java), [`HeatmapStrategy`](../../java_core/src/main/java/com/taticanalytics/service/strategy/HeatmapStrategy.java) | Los algoritmos de las métricas. |
| `service.event` | [`PossessionObserver`](../../java_core/src/main/java/com/taticanalytics/service/event/PossessionObserver.java), [`PossessionChangeEvent`](../../java_core/src/main/java/com/taticanalytics/service/event/PossessionChangeEvent.java), [`PossessionTimelineObserver`](../../java_core/src/main/java/com/taticanalytics/service/event/PossessionTimelineObserver.java) | El patrón Observer. |
| `controller`, `config`, `exception` | [`AnalyticsController`](../../java_core/src/main/java/com/taticanalytics/controller/AnalyticsController.java), [`WebConfig`](../../java_core/src/main/java/com/taticanalytics/config/WebConfig.java), [`GlobalExceptionHandler`](../../java_core/src/main/java/com/taticanalytics/exception/GlobalExceptionHandler.java) | La superficie HTTP, CORS y las respuestas de error. |
| `util` | [`MatchConstants`](../../java_core/src/main/java/com/taticanalytics/util/MatchConstants.java), [`LogSanitizer`](../../java_core/src/main/java/com/taticanalytics/util/LogSanitizer.java) | Las dimensiones del terreno de juego y los umbrales en un solo lugar, y el logging (registro de eventos) seguro de texto no confiable. |
| raíz | [`Main`](../../java_core/src/main/java/com/taticanalytics/Main.java), [`Application`](../../java_core/src/main/java/com/taticanalytics/Application.java) | El punto de entrada de la consola y el punto de entrada de Spring Boot. |

Las pruebas reflejan estos paquetes en [`java_core/src/test/java/com/taticanalytics/`](../../java_core/src/test/java/com/taticanalytics/).

### Mapa del frontend

Los paquetes están en [`frontend/src/main/java/com/taticanalytics/frontend/`](../../frontend/src/main/java/com/taticanalytics/frontend/). El [README del frontend](../../frontend/README.md) está en portugués; esta tabla es el resumen en español.

| Paquete | Empieza por | Por qué |
| --- | --- | --- |
| `app` | [`TaticAnalyticsApplication`](../../frontend/src/main/java/com/taticanalytics/frontend/app/TaticAnalyticsApplication.java), [`SceneManager`](../../frontend/src/main/java/com/taticanalytics/frontend/app/SceneManager.java) | El punto de entrada de JavaFX, y el objeto que cambia la pantalla FXML y posee el cliente HTTP compartido. |
| `client` | [`AnalyticsApiClient`](../../frontend/src/main/java/com/taticanalytics/frontend/client/AnalyticsApiClient.java), [`AnalyticsApiConfig`](../../frontend/src/main/java/com/taticanalytics/frontend/client/AnalyticsApiConfig.java), [`ApiClientException`](../../frontend/src/main/java/com/taticanalytics/frontend/client/ApiClientException.java), [`ApiErrorTranslator`](../../frontend/src/main/java/com/taticanalytics/frontend/client/ApiErrorTranslator.java) | El cliente HTTP, su configuración y cómo los fallos se convierten en mensajes para el usuario. |
| `client` (subida) | [`MatchUploadBody`](../../frontend/src/main/java/com/taticanalytics/frontend/client/MatchUploadBody.java), [`TrackingFileValidator`](../../frontend/src/main/java/com/taticanalytics/frontend/client/TrackingFileValidator.java), [`UploadProgress`](../../frontend/src/main/java/com/taticanalytics/frontend/client/UploadProgress.java), [`UploadValidationException`](../../frontend/src/main/java/com/taticanalytics/frontend/client/UploadValidationException.java) | Enviar un archivo en streaming con progreso y comprobarlo antes de forma local. |
| `concurrent` | [`ApiTasks`](../../frontend/src/main/java/com/taticanalytics/frontend/concurrent/ApiTasks.java) | Ejecuta las llamadas HTTP bloqueantes fuera del hilo de JavaFX y entrega los resultados de vuelta en él. |
| `controller` | [`HomeController`](../../frontend/src/main/java/com/taticanalytics/frontend/controller/HomeController.java), [`PlayerAnalysisController`](../../frontend/src/main/java/com/taticanalytics/frontend/controller/PlayerAnalysisController.java), [`PlayerStatsController`](../../frontend/src/main/java/com/taticanalytics/frontend/controller/PlayerStatsController.java), [`MatchUploadController`](../../frontend/src/main/java/com/taticanalytics/frontend/controller/MatchUploadController.java) | Un controlador por pantalla o panel. |
| `component` | [`DataStateView`](../../frontend/src/main/java/com/taticanalytics/frontend/component/DataStateView.java), [`FieldCanvas`](../../frontend/src/main/java/com/taticanalytics/frontend/component/FieldCanvas.java), [`FieldTransform`](../../frontend/src/main/java/com/taticanalytics/frontend/component/FieldTransform.java), [`PlayerHeatmapView`](../../frontend/src/main/java/com/taticanalytics/frontend/component/PlayerHeatmapView.java) | Los estados de carga, contenido, vacío y error; el dibujo del terreno de juego; y la conversión de metros a píxeles. |
| `model` | [`PlayerStats`](../../frontend/src/main/java/com/taticanalytics/frontend/model/PlayerStats.java), [`HeatmapGrid`](../../frontend/src/main/java/com/taticanalytics/frontend/model/HeatmapGrid.java) | Las copias propias del frontend de las estructuras de respuesta de la API. |
| `ranking` | [`DistanceRanking`](../../frontend/src/main/java/com/taticanalytics/frontend/ranking/DistanceRanking.java), [`RankingLoader`](../../frontend/src/main/java/com/taticanalytics/frontend/ranking/RankingLoader.java) | Un panel reutilizable al que aún no se llega desde la navegación. |

Las pantallas son archivos FXML en [`frontend/src/main/resources/fxml/`](../../frontend/src/main/resources/fxml/), por ejemplo [`home.fxml`](../../frontend/src/main/resources/fxml/home.fxml) y [`match-upload.fxml`](../../frontend/src/main/resources/fxml/match-upload.fxml). El texto que ve el usuario está en portugués (Brasil).

### Mapa del pipeline de CV

Los archivos fuente están en [`cv_pipeline/src/`](../../cv_pipeline/src/). El [README del pipeline de CV](../../cv_pipeline/README.md) está en portugués.

| Archivo | Función |
| --- | --- |
| [`main.py`](../../cv_pipeline/src/main.py) | Inspecciona un video y sus metadatos. |
| [`field_model.py`](../../cv_pipeline/src/field_model.py), [`calibration.py`](../../cv_pipeline/src/calibration.py), [`calibrate_click.py`](../../cv_pipeline/src/calibrate_click.py) | El modelo del terreno de juego con puntos de referencia con nombre, la transformación de píxeles a metros y la herramienta de clics que la construye. |
| [`detect_frame.py`](../../cv_pipeline/src/detect_frame.py), [`compare_models.py`](../../cv_pipeline/src/compare_models.py) | Detección de objetos en un solo fotograma, y una comparación de modelos de detección. |
| [`exporter.py`](../../cv_pipeline/src/exporter.py) | Escribe el tracking JSON. Es la frontera con el núcleo en Java. |
| [`validate_output.py`](../../cv_pipeline/src/validate_output.py) | Comprueba un archivo JSON contra el lado del productor del contrato. |

Las pruebas están en [`cv_pipeline/tests/`](../../cv_pipeline/tests/).

### Dónde está cada tema en docs/README.md

| Tema | Sección |
| --- | --- |
| El formato del archivo de entrada | [Tracking JSON v1 contract](../README.md#tracking-json-v1-contract) |
| Metros, nunca píxeles | [Coordinate units](../README.md#coordinate-units-ta-43) |
| Lo que el lector acepta, ajusta al límite y descarta | [Validation on load](../README.md#validation-on-load-ta-76) |
| Qué pares de fotogramas cuentan en los totales | [Frame continuity rule](../README.md#frame-continuity-rule) |
| En juego y juego detenido | [Game status inference](../README.md#game-status-inference-ta-84) |
| Strategy y Observer, con diagramas | [Strategy](../README.md#design-pattern-strategy-ta-77), [Observer](../README.md#observer-pattern-ta-78) |
| Otros patrones | [DTO](../README.md#data-transfer-object-dto), [informal factory](../README.md#entity-selection-informal-factory), [immutable objects](../README.md#immutable-objects), [dependency injection](../README.md#dependency-injection), [centralized error handling](../README.md#centralized-error-handling) |
| Clases del dominio | [Domain Model](../README.md#domain-model) y [`FrameData`](../README.md#framedata) |
| Endpoints, parámetros y tabla de errores | [REST API](../README.md#rest-api) |
| Almacenamiento de las subidas y concurrencia | [`MatchStore`](../README.md#matchstore-ta-81) y [Observing possession](../README.md#observing-possession-ta-83) |
| Comandos y pruebas | [Running the Project](../README.md#running-the-project) y [Tests](../README.md#tests) |
| Fórmulas de las métricas | [Algorithms / Implementation Notes](../README.md#algorithms--implementation-notes) |
| Límites conocidos | [Current Limitations](../README.md#current-limitations) |

---

## Parte 2: Cómo estudiar

Haz los pasos en orden. No te saltes los puntos de verificación: son los que te muestran que entendiste el paso. Si un comando falla, lee el fallo antes de cambiar nada, porque varias pruebas imprimen la regla que se rompió.

### Paso 0: Ejecútalo

**Objetivo:** ver funcionar el núcleo en Java antes de leerlo.

**Lee:** las secciones Getting Started y Usage del [README del proyecto](../../README.md), y [Running the Project](../README.md#running-the-project).

**Observa:** la salida de la consola lista los fotogramas, las estadísticas por jugador, los totales de posesión y una línea de tiempo de la posesión. La API sirve el mismo motor mediante HTTP.

**Ejercicio:** ejecuta la aplicación de consola, luego inicia la API y pide las estadísticas de un jugador. Consola, desde la raíz del repositorio:

```powershell
mvn -f java_core/pom.xml test
mvn -f java_core/pom.xml compile exec:java "-Dexec.mainClass=com.taticanalytics.Main"
```

Después inicia la API en la terminal A y déjala en ejecución:

```powershell
mvn -f java_core/pom.xml spring-boot:run "-Dspring-boot.run.arguments=--server.address=127.0.0.1 --server.port=18081"
```

Abre la terminal B en la raíz del repositorio y consulta la API. Usa `curl.exe` en PowerShell, porque allí `curl` a secas es un alias de otro comando. En macOS y Linux, usa `curl`.

```powershell
curl.exe http://127.0.0.1:18081/api/v1/analytics/player/7/stats
```

Mantén abierta la terminal A para los pasos siguientes. Detenla con Ctrl+C al final del [Paso 8](#paso-8-subidas-concurrencia-y-partidos-congelados), o antes si un paso te indica reiniciarla.

**Punto de verificación:** `mvn test` termina con `BUILD SUCCESS`, y la solicitud devuelve un objeto JSON con `totalDistance` (metros), `maxSpeed` (m/s) y `maxSpeedKmh`, los campos de [`PlayerStats`](../../java_core/src/main/java/com/taticanalytics/model/PlayerStats.java). Para el jugador 7 del ejemplo, `totalDistance` es aproximadamente `1.993929`.

### Paso 1: El contrato del tracking JSON v1

**Objetivo:** conocer el formato de entrada lo bastante bien como para escribir a mano un archivo válido.

**Lee:** el [Tracking JSON v1 contract](../README.md#tracking-json-v1-contract) en `docs/README.md`, el [format agreement and open gaps](../reference/tracking-json-v1.md#tracking-json-v1-contract) más extenso del README de la raíz, y el [`tracking_sample.json`](../../java_core/src/main/resources/tracking_sample.json) incluido en el proyecto.

**Observa:**

- Las coordenadas están en metros sobre un terreno de juego de 105 por 68 m, con el origen en la esquina superior izquierda y `y` creciendo hacia abajo.
- `frame_id` empieza en 1 y no tiene huecos, y `timestamp` es `round(frame_id / frame_rate, 3)` en segundos.
- El ID del balón es 0, los ID de los jugadores empiezan en 1, los de los árbitros empiezan en 1000, y `team_id` es 1 o 2 para los jugadores y `null` para el resto.
- Regla del formato: una entidad que no se ve se deja fuera del fotograma. Un productor no debe repetir ni interpolar su posición. El validador de Python informa de una advertencia, no un error, cuando una entidad repite su posición anterior en fotogramas consecutivos.

**Ejercicio:** haz una copia del ejemplo con una `x` a escala de píxeles y ejecuta el validador de Python sobre ambos archivos. Primero guarda este script como `edit_sample.py` en una carpeta temporal fuera del repositorio. También sirve para el [Paso 4](#paso-4-una-primera-métrica-y-la-regla-de-continuidad).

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

El script escribe UTF-8 sin marca de orden de bytes (BOM), que es lo que exige el validador. Después ejecuta estos comandos desde la raíz del repositorio. PowerShell:

```powershell
$work = Join-Path ([System.IO.Path]::GetTempPath()) "tatic-study"
New-Item -ItemType Directory -Force $work | Out-Null
# Save edit_sample.py in $work, then:
python "$work/edit_sample.py" pixel java_core/src/main/resources/tracking_sample.json "$work/pixel.json"
python cv_pipeline/src/validate_output.py java_core/src/main/resources/tracking_sample.json
python cv_pipeline/src/validate_output.py "$work/pixel.json"
```

En macOS y Linux, usa `python3`:

```bash
work="${TMPDIR:-/tmp}/tatic-study"
mkdir -p "$work"
# Save edit_sample.py in "$work", then:
python3 "$work/edit_sample.py" pixel java_core/src/main/resources/tracking_sample.json "$work/pixel.json"
python3 cv_pipeline/src/validate_output.py java_core/src/main/resources/tracking_sample.json
python3 cv_pipeline/src/validate_output.py "$work/pixel.json"
```

**Punto de verificación:** el ejemplo imprime `Tracking JSON validation: VALID` (con una advertencia `quality.repeated_position`) y termina con el código `0`. Tu copia editada imprime `Tracking JSON validation: INVALID`, informa de `entity.x_bounds` y termina con el código `1`. Lee el código de salida con `$LASTEXITCODE` en PowerShell o con `$?` en macOS y Linux. Ahora lee por qué el lado Java se comporta de forma distinta con el mismo archivo en el [Paso 3](#paso-3-lectura-y-validación-de-la-entrada).

### Paso 2: El modelo de dominio y la inmutabilidad

**Objetivo:** entender las clases que todas las demás clases se pasan entre sí.

**Lee:** [Domain Model](../README.md#domain-model), y luego [`Entity`](../../java_core/src/main/java/com/taticanalytics/model/Entity.java), [`Player`](../../java_core/src/main/java/com/taticanalytics/model/Player.java), [`FrameData`](../../java_core/src/main/java/com/taticanalytics/model/FrameData.java) y [`HeatmapGrid`](../../java_core/src/main/java/com/taticanalytics/model/HeatmapGrid.java). Después lee [Immutable objects](../README.md#immutable-objects) y las [notas de `FrameData`](../README.md#framedata).

**Observa:**

- `Entity` es abstracta, y `Player`, `Ball` y `Referee` la extienden.
- Un `FrameData` se construye y luego se congela con `freeze()`. Después, los setters de `FrameData`, `Entity` y `Player` lanzan `UnsupportedOperationException`. Congelar no sincroniza hilos: el fotograma también debe publicarse a otros hilos de forma segura, como hace `MatchStore` en el [Paso 8](#paso-8-subidas-concurrencia-y-partidos-congelados).
- `getEntities()` devuelve una vista de solo lectura, y `HeatmapGrid.getGrid()` devuelve una copia profunda.
- La inmutabilidad no es general: el modelo tiene setters mientras se construye un fotograma.

**Ejercicio:** escribe una prueba temporal. Guárdala como `java_core/src/test/java/com/taticanalytics/Step2ExerciseTest.java`. Construye un `FrameData`, agrega un `Player`, llama a `freeze()` y comprueba que `setX` falla.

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

El resultado esperado es una prueba ejecutada y `BUILD SUCCESS`. Borra el archivo cuando termines, porque no forma parte del proyecto. Después anota qué clases de `model` son inmutables y cuáles no.

**Punto de verificación:**

```powershell
mvn -f java_core/pom.xml "-Dtest=FrameDataTest,HeatmapGridTest" test
```

Ambas clases pasan, y puedes explicar por qué `getGrid()` copia cada fila en lugar de llamar a `clone()` sobre el array exterior.

### Paso 3: Lectura y validación de la entrada

**Objetivo:** ver cómo un JSON no confiable se convierte en objetos de dominio confiables.

**Lee:** [`JsonFrameParser`](../../java_core/src/main/java/com/taticanalytics/io/JsonFrameParser.java) junto con los tres records de [`io/dto`](../../java_core/src/main/java/com/taticanalytics/io/dto/), y luego [`CoordinateValidator`](../../java_core/src/main/java/com/taticanalytics/validation/CoordinateValidator.java), [`CoordinateSanitizer`](../../java_core/src/main/java/com/taticanalytics/validation/CoordinateSanitizer.java), [`FrameIntegrityChecker`](../../java_core/src/main/java/com/taticanalytics/validation/FrameIntegrityChecker.java) y [`MatchConstants`](../../java_core/src/main/java/com/taticanalytics/util/MatchConstants.java). La documentación está en [Validation on load](../README.md#validation-on-load-ta-76), [DTO](../README.md#data-transfer-object-dto) e [informal factory](../README.md#entity-selection-informal-factory).

**Observa:**

- Los DTO (objetos simples que reflejan la estructura de los datos de entrada) usan tipos envoltorio como `Integer` y `Double`, de modo que un valor ausente es `null` y no puede convertirse en cero sin que nadie lo note.
- Hay tres resultados posibles para una posición: conservarla, ajustarla al límite (hasta 2 m fuera del terreno de juego) o descartar la entidad (si está más lejos). Si falta un campo que el lector de Java exige, se rechaza el archivo completo.
- El lector de Java exige menos que el contrato del productor. Por ejemplo, `match_info` y `entities` son obligatorios según el contrato y según el validador de Python, pero el lector de Java acepta un archivo donde faltan. Es una tolerancia que se mantiene por los archivos antiguos, no una regla que haya que copiar.
- `CoordinateSanitizer` y `FrameIntegrityChecker` guardan contadores, así que el parser crea instancias nuevas en cada lectura. No son beans de Spring.
- El lector de Java es más tolerante que el validador de Python a propósito. La lista está en [Preserved legacy tolerances](../README.md#validation-on-load-ta-76).

**Ejercicio:** busca el `switch` en `mapEntity`. Predice qué pasa con una entidad con `"type": "coach"` y confírmalo en [`JsonFrameParserTest`](../../java_core/src/test/java/com/taticanalytics/io/JsonFrameParserTest.java).

**Punto de verificación:**

```powershell
mvn -f java_core/pom.xml "-Dtest=JsonFrameParserTest,CoordinateValidatorTest,CoordinateSanitizerTest,FrameIntegrityCheckerTest" test
```

### Paso 4: Una primera métrica y la regla de continuidad

**Objetivo:** leer un algoritmo completo y aprender la regla que comparten todas las métricas.

**Lee:** [`DistanceSpeedStrategy`](../../java_core/src/main/java/com/taticanalytics/service/strategy/DistanceSpeedStrategy.java), y luego la [Frame continuity rule](../README.md#frame-continuity-rule), [Distance](../README.md#distance) y [Speed](../README.md#speed). Para la parte de juego en curso, lee [`GameStatusClassifier`](../../java_core/src/main/java/com/taticanalytics/io/GameStatusClassifier.java) y [Game status inference](../README.md#game-status-inference-ta-84). La inferencia está desactivada por defecto.

**Observa:**

- La distancia es la suma de tramos rectos entre fotogramas consecutivos. Un tramo cuenta solo si los ID de los fotogramas son consecutivos, ambos fotogramas están `IN_PLAY` y el jugador aparece en los dos. La distancia es aproximada: antes de sumar los tramos, cada posición se promedia con las vecinas hasta 0,1 s antes y después, para reducir el ruido del seguimiento. Este suavizado no cruza huecos ni interrupciones del juego, y la velocidad no lo usa.
- Para cada fotograma inicial, la ventana de velocidad termina en el primer fotograma que alcanza los 0,5 s, con una tolerancia de 1 ms por el redondeo de las marcas de tiempo. El jugador debe aparecer en todos los fotogramas de la ventana, que deben tener ID consecutivos y estar `IN_PLAY`. Divide el desplazamiento en línea recta entre los extremos por el tiempo que realmente ha transcurrido. La velocidad máxima es el mayor de estos valores y es `null` si ninguna ventana cumple la regla.
- La búsqueda de coincidencias usa `instanceof Player`, así que un árbitro o el balón con el mismo ID nunca se cuenta como jugador ([entity matching](../README.md#entity-matching-ta-107)).

**Ejercicio:** quita al jugador 7 del fotograma 14 de una copia del ejemplo y predice la nueva distancia total antes de ejecutar nada. El fotograma sigue en el archivo; solo falta el jugador. Los tramos del fotograma 13 al 14 y del 14 al 15 ya no cuentan, y el fotograma 13 no se une con el 15. Usa `edit_sample.py` del [Paso 1](#paso-1-el-contrato-del-tracking-json-v1) y la API del [Paso 0](#paso-0-ejecútalo) (terminal A). En la terminal B, PowerShell:

```powershell
$work = Join-Path ([System.IO.Path]::GetTempPath()) "tatic-study"
$api = "http://127.0.0.1:18081/api/v1/analytics"
python "$work/edit_sample.py" gap java_core/src/main/resources/tracking_sample.json "$work/gap.json"
$gapMatch = (curl.exe --fail-with-body -sS -F "file=@$work/gap.json" "$api/matches" | ConvertFrom-Json).matchId
curl.exe "$api/player/7/stats?matchId=$gapMatch"
```

En macOS y Linux:

```bash
work="${TMPDIR:-/tmp}/tatic-study"
api=http://127.0.0.1:18081/api/v1/analytics
python3 "$work/edit_sample.py" gap java_core/src/main/resources/tracking_sample.json "$work/gap.json"
match_id=$(curl --fail-with-body -sS -F "file=@$work/gap.json" "$api/matches" | sed -E 's/.*"matchId":"([^"]+)".*/\1/')
curl "$api/player/7/stats?matchId=$match_id"
```

El `totalDistance` esperado es aproximadamente `1.923502`, frente a `1.993929` del ejemplo completo. La diferencia, unos `0.070427` m, se debe a los dos tramos eliminados y al suavizado, que ahora se detiene en el hueco. El hueco interrumpe las ventanas de 0,5 s y reduce `maxSpeed` de unos 2,705 a 0,715 m/s. El caso de prueba existente `shouldIgnoreDistanceCalculationWhenFrameGapIsGreaterThanOne` de [`AnalyticsServiceTest`](../../java_core/src/test/java/com/taticanalytics/service/AnalyticsServiceTest.java) comprueba el otro lado de la regla: un ID de fotograma ausente.

**Punto de verificación:**

```powershell
mvn -f java_core/pom.xml "-Dtest=AnalyticsServiceTest,GameStatusClassifierTest" test
```

### Paso 5: El patrón Strategy

**Objetivo:** entender por qué los algoritmos son clases separadas detrás de una misma interfaz.

**Lee:** la [sección Strategy](../README.md#design-pattern-strategy-ta-77) y su diagrama. Después lee [`MetricCalculationStrategy`](../../java_core/src/main/java/com/taticanalytics/service/strategy/MetricCalculationStrategy.java), [`MetricParams`](../../java_core/src/main/java/com/taticanalytics/service/strategy/MetricParams.java), [`PossessionStrategy`](../../java_core/src/main/java/com/taticanalytics/service/strategy/PossessionStrategy.java) y los constructores de [`AnalyticsService`](../../java_core/src/main/java/com/taticanalytics/service/AnalyticsService.java).

**Observa:**

- Una interfaz genérica devuelve tres tipos de resultado distintos: `PlayerStats`, un mapa de segundos y un `HeatmapGrid`.
- `PossessionStrategy.perPlayer()` y `perTeam()` comparten un algoritmo y solo se diferencian en la función que elige la clave.
- `MetricParams` es un record con fábricas estáticas (`forPlayer`, `forPossession`, `forHeatmap`) para que quien llama no confunda los argumentos posicionales.
- La documentación enumera los costes: más tipos por los que navegar, y `MetricParams` ofrece todos los campos a todos los algoritmos.

**Ejercicio:** escribe una estrategia nueva que cuente los fotogramas en los que aparece un jugador. No edites `AnalyticsService`. Guarda esta prueba temporal como `java_core/src/test/java/com/taticanalytics/Step5ExerciseTest.java`. Contiene una implementación posible. Escribe primero la tuya y después compara.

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

El resultado esperado es una prueba ejecutada y `BUILD SUCCESS`: el jugador 7 aparece en los 30 fotogramas del ejemplo. Borra el archivo cuando termines. Después enumera qué cambiarías para exponer la estrategia a través del servicio y cuenta cuántos archivos tendrías que modificar.

**Punto de verificación:**

```powershell
mvn -f java_core/pom.xml "-Dtest=AnalyticsServiceTest,AnalyticsServiceHeatmapTest" test
```

Estas pruebas existentes no cargan tu estrategia. Muestran que el servicio sigue funcionando con las estrategias que ya tiene.

### Paso 6: El patrón Observer

**Objetivo:** ver cómo un cálculo puede publicar eventos sin cambiar su tipo de retorno.

**Lee:** la [sección Observer](../README.md#observer-pattern-ta-78) y [Observing possession](../README.md#observing-possession-ta-83). Después lee [`PossessionObserver`](../../java_core/src/main/java/com/taticanalytics/service/event/PossessionObserver.java), [`PossessionChangeEvent`](../../java_core/src/main/java/com/taticanalytics/service/event/PossessionChangeEvent.java), [`PossessionTimelineObserver`](../../java_core/src/main/java/com/taticanalytics/service/event/PossessionTimelineObserver.java) y los lugares de `PossessionStrategy` que llaman a los observadores. Averigua cómo usa [`Main`](../../java_core/src/main/java/com/taticanalytics/Main.java) una línea de tiempo.

**Observa:**

- Los eventos se entregan de forma síncrona, en el hilo que ejecuta el cálculo. Un observador lento o que falla ralentiza o aborta el cálculo.
- Un observador pasado a una sola llamada ve únicamente esa llamada. Un observador suscrito ve todos los cálculos por jugador de la estrategia compartida, y una línea de tiempo reutilizada mezcla cálculos.
- La observación no forma parte de `MetricCalculationStrategy`, así que una estrategia propia de otra clase no puede publicar a través del servicio. Es un límite real del diseño, y la documentación lo dice.

**Ejercicio:** escribe un observador que cuente cuántas veces cambia la posesión y pásalo a `calculatePossessionTimePerPlayer` con el ejemplo. Usa el radio por defecto, `MatchConstants.BALL_CONTROL_RADIUS` (2 m), que es el radio que usa `Main`. Con el tiempo de confirmación predeterminado de 0,3 s, el ejemplo produce tres eventos: el jugador 1 gana la posesión en el fotograma 10, la posesión queda libre (ningún jugador) en el fotograma 15 y el jugador 5 la gana en el fotograma 25. El conteo incluye la primera vez que un jugador gana la posesión y el cambio a ningún jugador. Otro radio puede dar otro conteo. Guarda esta prueba temporal como `java_core/src/test/java/com/taticanalytics/Step6ExerciseTest.java`. Escribe primero la tuya y después compara.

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

El resultado esperado de la prueba es una prueba ejecutada y `BUILD SUCCESS`. En la salida de la consola, compara los tres eventos de la línea de tiempo con tu conteo. Borra el archivo de la prueba cuando termines.

**Punto de verificación:**

```powershell
mvn -f java_core/pom.xml "-Dtest=AnalyticsServicePossessionObserverTest,PossessionTimelineObserverTest" test
```

### Paso 7: La API REST, la inyección de dependencias y el manejo de errores

**Objetivo:** ver el mismo motor detrás de HTTP y aprender cómo Spring conecta las clases.

**Lee:** [REST API](../README.md#rest-api) (endpoints, rangos de los parámetros y la tabla de errores), y luego [`AnalyticsController`](../../java_core/src/main/java/com/taticanalytics/controller/AnalyticsController.java), [`GlobalExceptionHandler`](../../java_core/src/main/java/com/taticanalytics/exception/GlobalExceptionHandler.java) y [`WebConfig`](../../java_core/src/main/java/com/taticanalytics/config/WebConfig.java). Los patrones están en [Dependency injection](../README.md#dependency-injection) y [Centralized error handling](../README.md#centralized-error-handling).

**Observa:**

- El controlador recibe `AnalyticsService` y `MatchStore` por su constructor. Las pruebas pueden pasar sus propias instancias o reemplazar beans (objetos que Spring crea y conecta) con `@MockBean`.
- Una clase `@ControllerAdvice` define el formato JSON de los errores (`timestamp`, `status`, `error`, `message`) y las reglas de logging.
- La validación de los parámetros de consulta (`radius`, `rows`, `cols`, `fieldWidth`, `fieldHeight`) devuelve `400` con un mensaje que nombra el parámetro. Algunos mensajes de error de la API están en portugués.
- Pedir un ID de jugador que no existe devuelve `200` con ceros, no `404` ([player ID rule](../README.md#rest-api)). El frontend tiene que manejar ese caso.
- `GET /players` lista los jugadores, el balón y los árbitros de un partido. El frontend conserva solo las entradas cuyo `type` es `player`.
- CORS (la regla del navegador que limita qué páginas pueden llamar a una API desde otro origen) está restringido a orígenes explícitos, y la API no tiene autenticación. Haz que escuche solo en `127.0.0.1` para el uso local.

**Ejercicio:** con la API en ejecución (terminal A del [Paso 0](#paso-0-ejecútalo)), ejecuta estas solicitudes en la terminal B y relaciona cada respuesta con su fila en la [tabla de errores](../README.md#rest-api). La tabla tiene diez condiciones. Las cuatro primeras solicitudes cubren cuatro de ellas (tres `400` y un `404`). Las filas de subida se cubren en el Paso 8 y en las pruebas. La quinta solicitud no está en la tabla: es la regla del ID de jugador que la sección REST API describe como la player ID rule.

```powershell
curl.exe -i "http://127.0.0.1:18081/api/v1/analytics/possession/teams?radius=50"
curl.exe -i http://127.0.0.1:18081/api/v1/analytics/player/abc/stats
curl.exe -i "http://127.0.0.1:18081/api/v1/analytics/player/7/heatmap?rows=1.5"
curl.exe -i "http://127.0.0.1:18081/api/v1/analytics/players?matchId=unknown"
curl.exe -i http://127.0.0.1:18081/api/v1/analytics/player/9999/stats
```

Las tres primeras devuelven `400`, la cuarta devuelve `404` y la quinta devuelve `200` con ceros.

**Punto de verificación:**

```powershell
mvn -f java_core/pom.xml "-Dtest=AnalyticsControllerTest,AnalyticsEntityListingTest,WebConfigTest" test
```

### Paso 8: Subidas, concurrencia y partidos congelados

**Objetivo:** entender cómo la API guarda varios partidos y los sirve de forma segura a lectores concurrentes.

**Lee:** [`MatchStore`](../README.md#matchstore-ta-81) en la guía de clases y en [`MatchStore.java`](../../java_core/src/main/java/com/taticanalytics/service/MatchStore.java), el método de subida de `AnalyticsController` y las [notas de congelación en `FrameData`](../README.md#framedata).

**Observa:**

- El almacén guarda el ejemplo incluido más las 4 subidas más recientes. Una subida válida nueva desaloja la más antigua, y una subida rechazada no desaloja nada.
- Los fotogramas se congelan antes de que cualquier lector pueda obtenerlos, así que las solicitudes concurrentes comparten datos de solo lectura y no necesitan bloqueos sobre los fotogramas.
- Las subidas se serializan, y las lecturas de partidos ya cargados continúan durante una subida lenta.
- Un lector que ya tiene en su poder un partido desalojado puede terminar su cálculo.
- Congelar es seguro aquí porque el parser crea objetos nuevos en cada lectura y nadie más los retiene. Ningún otro código puede llevarse una sorpresa con objetos de solo lectura.

**Ejercicio:** reinicia la API en la terminal A (Ctrl+C y luego el comando del [Paso 0](#paso-0-ejecútalo)), para que las subidas de los pasos anteriores no cuenten. En la terminal B, sube el archivo de prueba y usa el `matchId` devuelto. Después sube el mismo archivo cuatro veces más (cinco subidas en total) y vuelve a pedir el primer `matchId`. Devuelve `404`, porque la quinta subida desalojó la primera. PowerShell:

```powershell
$api = "http://127.0.0.1:18081/api/v1/analytics"
$upload = curl.exe --fail-with-body -sS -F "file=@java_core/src/test/resources/tracking_upload.json" "$api/matches"
$matchId = ($upload | ConvertFrom-Json).matchId
curl.exe "$api/player/81/stats?matchId=$matchId"
1..4 | ForEach-Object { curl.exe --fail-with-body -sS -F "file=@java_core/src/test/resources/tracking_upload.json" "$api/matches" }
curl.exe -i "$api/player/81/stats?matchId=$matchId"
```

En macOS y Linux:

```bash
api=http://127.0.0.1:18081/api/v1/analytics
match_id=$(curl --fail-with-body -sS -F "file=@java_core/src/test/resources/tracking_upload.json" "$api/matches" | sed -E 's/.*"matchId":"([^"]+)".*/\1/')
curl "$api/player/81/stats?matchId=$match_id"
for i in 1 2 3 4; do curl --fail-with-body -sS -F "file=@java_core/src/test/resources/tracking_upload.json" "$api/matches"; echo; done
curl -i "$api/player/81/stats?matchId=$match_id"
```

La primera consulta devuelve `totalDistance` `1.5` para el jugador 81. La última solicitud devuelve `404`. Después detén la API en la terminal A con Ctrl+C.

**Punto de verificación:**

```powershell
mvn -f java_core/pom.xml "-Dtest=MatchStoreConcurrencyTest,AnalyticsServiceConcurrencyTest,MatchUploadIntegrationTest" test
```

Las pruebas de concurrencia pausan una operación en un punto conocido en lugar de depender de la temporización. Lee cómo lo hacen, porque es la técnica que vuelve repetibles las pruebas concurrentes.

### Paso 9: Pruebas e integración continua

**Objetivo:** saber cómo el proyecto demuestra su comportamiento y ejecutar todo lo que él ejecuta.

**Lee:** la sección [Tests](../README.md#tests) y el workflow [`.github/workflows/test.yml`](../../.github/workflows/test.yml).

**Observa:**

- Las pruebas unitarias construyen fotogramas en código. Las pruebas de la capa web usan `@WebMvcTest` y `MockMvc`. `MatchUploadIntegrationTest` inicia el servidor embebido en un puerto libre.
- La CI se ejecuta en los pull requests (solicitudes de incorporación de cambios) hacia `main`, en dos jobs independientes. El job del núcleo ejecuta `mvn -B test` en `java_core`, y luego empaqueta los JAR y ejecuta las comprobaciones del JAR del núcleo. El job del frontend ejecuta `mvn -B test` en `frontend`. Ninguno espera al otro. Las pruebas de Python no forman parte de este workflow, así que ejecutarlas es una comprobación local adicional.
- Las pruebas del frontend con nombre `*IT` abren ventanas de JavaFX. Necesitan una sesión gráfica, y el README del frontend indica ejecutar cada una en su propia invocación de Maven.
- Las pruebas de Python crean videos y datos sintéticos, así que no necesitan ningún video real.

**Ejercicio:** encuentra una prueba de cada capa (modelo, parser, estrategia, controlador, integración) y escribe una frase sobre lo que cada una detectaría y las demás no.

**Punto de verificación:** ejecuta los conjuntos de pruebas que no necesitan ventana. Desde la raíz del repositorio:

```powershell
mvn -f java_core/pom.xml -B test
mvn -f frontend/pom.xml -B test
python -m unittest discover -s cv_pipeline/tests -p "test_exporter.py"
python -m unittest discover -s cv_pipeline/tests -p "test_validate_output.py"
```

Los dos archivos de Python de arriba prueban el exportador y el validador, y solo necesitan la biblioteca estándar de Python. El resto del conjunto de pruebas de Python necesita el entorno del [Paso 11](#paso-11-el-pipeline-de-cv).

### Paso 10: El núcleo como JAR

**Objetivo:** ver cómo un solo módulo de Maven produce una aplicación y una biblioteca pequeña.

**Lee:** [Núcleo como biblioteca (TA-86)](../../java_core/README.md#núcleo-como-biblioteca-ta-86) en el README del núcleo en Java (en portugués), el bloque `maven-jar-plugin` de [`java_core/pom.xml`](../../java_core/pom.xml) y los dos ejemplos [`VerifyCoreJar.java`](../../java_core/examples/core-consumer/VerifyCoreJar.java) y [`CoreConsumer.java`](../../java_core/examples/core-consumer/CoreConsumer.java).

**Observa:**

- `mvn package` produce `java_core-1.0-SNAPSHOT.jar` (la aplicación Spring Boot) y `java_core-1.0-SNAPSHOT-core.jar` (solo las clases de analítica).
- La frontera es una lista de inclusiones en el POM. El compilador no la impone, así que la CI ejecuta un verificador que inspecciona el JAR y usa `jdeps`.
- El consumidor construye su propia lista de `FrameData`, así que la validación del parser no se ejecuta en él.
- La división en módulos se consideró y se descartó por ahora, y el README registra el motivo.

**Ejercicio:** construye los JAR y ejecuta el consumidor independiente con solo el JAR del núcleo en el classpath. Desde la raíz del repositorio:

```powershell
mvn -f java_core/pom.xml clean package
java java_core/examples/core-consumer/VerifyCoreJar.java java_core/target/java_core-1.0-SNAPSHOT-core.jar java_core/target/java_core-1.0-SNAPSHOT.jar
java -cp java_core/target/java_core-1.0-SNAPSHOT-core.jar java_core/examples/core-consumer/CoreConsumer.java
```

**Punto de verificación:** el consumidor termina con `Core JAR consumer: OK`. El compilador puede imprimir advertencias sobre una clase de anotación de Jackson que no se encuentra, porque el consumidor se compila sin Jackson. Esas advertencias no hacen fallar la ejecución.

### Paso 11: El pipeline de CV

**Objetivo:** entender cómo los píxeles se convierten en metros y cómo se escribe el JSON, aunque nunca ejecutes un detector.

**Lee:** las secciones del [README del pipeline de CV](../../cv_pipeline/README.md) (en portugués) sobre instalación limpia, calibración del terreno de juego, pruebas, y exportación y validación del JSON. Después lee [`calibration.py`](../../cv_pipeline/src/calibration.py), [`exporter.py`](../../cv_pipeline/src/exporter.py) y [`validate_output.py`](../../cv_pipeline/src/validate_output.py).

**Observa:**

- La calibración calcula una transformación de puntos en píxeles a puntos conocidos del terreno de juego. Para un jugador se convierte el punto de los pies (el centro de la base de la caja), nunca el centro de la caja.
- El exportador genera `frame_id` y `timestamp` por sí mismo y se niega a escribir un archivo que no pase su propio validador.
- El lado de Python es más estricto que el de Java; por ejemplo, una velocidad entre fotogramas superior a 40 km/h para un jugador o árbitro, o superior a 100 km/h para el balón, es un error. Las [open gaps](../reference/tracking-json-v1.md#tracking-json-v1-contract) del README de la raíz enumeran las consecuencias.
- El [filtro experimental de balón inmóvil](../../cv_pipeline/README.md#filtro-opcional-de-bola-parada-ta-141) está desactivado por defecto. Al activarlo, el balón casi inmóvil puede desaparecer si quien va a reanudar el juego espera a más de 3 m.
- La conversión de las clases de equipo `0` y `1` a los ID de equipo `1` y `2` no es automática. Necesita la opción explícita `--team-ids-zero-based`. El proyecto no tiene un clasificador de equipos: la opción solo convierte los ID producidos por un clasificador que tú aportes.

**Ejercicio:** primero ejecuta las pruebas del exportador y del validador, que no necesitan instalación. Desde la raíz del repositorio:

```powershell
python -m unittest discover -s cv_pipeline/tests -p "test_exporter.py" -v
python -m unittest discover -s cv_pipeline/tests -p "test_validate_output.py" -v
```

Después prepara el entorno completo. Descarga paquetes grandes (entre ellos PyTorch y Ultralytics). Estos comandos parten de la raíz del repositorio, entran en `cv_pipeline` y vuelven a la raíz al final. En Windows PowerShell:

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

Si PowerShell bloquea el script de activación, ejecuta esto una vez en la sesión actual, como indica el README del pipeline de CV:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
```

En macOS y Linux:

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

Si `python3.12` no existe, instala primero Python 3.12. Vuelve a activar el entorno virtual en cada terminal nueva.

**Punto de verificación:** los dos archivos de pruebas rápidas pasan y, después de la preparación completa, la comprobación del entorno imprime `Environment is ready.` y todo el conjunto de pruebas pasa.

### Paso 12: El frontend JavaFX y su cliente HTTP

**Objetivo:** ver cómo un cliente de escritorio habla con la API sin compartir código con ella.

**Lee:** el [README del frontend](../../frontend/README.md) (en portugués), [`SceneManager`](../../frontend/src/main/java/com/taticanalytics/frontend/app/SceneManager.java), [`HomeController`](../../frontend/src/main/java/com/taticanalytics/frontend/controller/HomeController.java) con [`home.fxml`](../../frontend/src/main/resources/fxml/home.fxml), [`AnalyticsApiClient`](../../frontend/src/main/java/com/taticanalytics/frontend/client/AnalyticsApiClient.java), [`AnalyticsApiConfig`](../../frontend/src/main/java/com/taticanalytics/frontend/client/AnalyticsApiConfig.java) y [`ApiTasks`](../../frontend/src/main/java/com/taticanalytics/frontend/concurrent/ApiTasks.java).

**Observa:**

- `AnalyticsApiClient` reutiliza un solo `java.net.http.HttpClient`, define tiempos de espera explícitos y lanza `ApiClientException` con una clasificación (`HTTP_ERROR`, `TIMEOUT`, `CONNECTION_ERROR`, entre otras).
- Los ajustes se resuelven en este orden: propiedad de la JVM, variable de entorno, `application.properties`, valor por defecto incorporado. Con `mvn javafx:run`, usa variables de entorno, porque el plugin no reenvía las opciones `-D` a la JVM de la aplicación.
- Las llamadas del cliente son bloqueantes, así que `ApiTasks` las ejecuta en un pequeño grupo de hilos daemon y entrega los resultados en el hilo de JavaFX. Los controladores se protegen de los resultados que llegan cuando la pantalla o la solicitud ya no son las vigentes.
- Las pantallas son FXML con una clase controladora cada una, y `SceneManager` cambia la raíz de una sola `Scene`.
- El frontend copia las estructuras de las respuestas en su propio paquete `model` en lugar de depender del núcleo.
- En `home.fxml`, el botón de reintento empieza oculto (`visible="false"`). `HomeController` lo muestra solo cuando falla la consulta de la lista de jugadores, y lo vuelve a ocultar cuando empieza una consulta nueva.

**Ejercicio:** inicia la API en el puerto 8080 (el valor por defecto del cliente) en la terminal A, desde la raíz del repositorio:

```powershell
mvn -f java_core/pom.xml spring-boot:run "-Dspring-boot.run.arguments=--server.address=127.0.0.1"
```

En la terminal B, inicia la ventana desde el directorio `frontend`:

```powershell
cd frontend
mvn clean javafx:run
```

Después sigue el camino del fallo, en este orden:

1. Espera a que cargue la lista de jugadores. Selecciona un jugador y haz clic en **Analisar jogador**. Se abre la pantalla de análisis.
2. Detén la API en la terminal A con Ctrl+C.
3. Haz clic en **Voltar** para volver a la pantalla principal. La pantalla inicia una consulta nueva. Falla, muestra un mensaje de conexión que empieza con "Não foi possível conectar ao servidor de análises" y muestra el botón **Tentar novamente**.
4. Inicia la API de nuevo en la terminal A. Haz clic en **Tentar novamente**. La lista de jugadores se carga y el botón desaparece.

Las etiquetas anteriores son los textos en portugués de la pantalla. Cambia la dirección de la API con la variable de entorno `TATICANALYTICS_API_BASE_URL`. Cuando termines, cierra la ventana y detén la API. Vuelve a la raíz del repositorio con `cd ..`.

**Punto de verificación:** desde la raíz del repositorio:

```powershell
mvn -f frontend/pom.xml -B "-Dtest=AnalyticsApiClientTest,ApiErrorTranslatorTest,FieldTransformTest" test
```

### Paso 13: Subida con progreso y estados de los paneles

**Objetivo:** estudiar el código de cliente más complejo del proyecto: enviar un archivo en streaming, informar del progreso y cancelar.

**Lee:** [`MatchUploadController`](../../frontend/src/main/java/com/taticanalytics/frontend/controller/MatchUploadController.java), `uploadMatch` en [`AnalyticsApiClient`](../../frontend/src/main/java/com/taticanalytics/frontend/client/AnalyticsApiClient.java), [`MatchUploadBody`](../../frontend/src/main/java/com/taticanalytics/frontend/client/MatchUploadBody.java), [`TrackingFileValidator`](../../frontend/src/main/java/com/taticanalytics/frontend/client/TrackingFileValidator.java) y [`DataStateView`](../../frontend/src/main/java/com/taticanalytics/frontend/component/DataStateView.java). El comportamiento se describe en "Upload de partida" y "Tela de envio de partida" del README del frontend.

```mermaid
sequenceDiagram
    participant U as MatchUploadController
    participant T as ApiTasks (hilo en segundo plano)
    participant C as AnalyticsApiClient
    participant S as API del núcleo
    U->>T: submit(uploadMatch(file, progress))
    T->>C: uploadMatch
    C->>C: validar el archivo de forma local (extensión, tamaño, sintaxis JSON, estructura de nivel superior)
    C->>S: POST /matches (multipart, enviado en streaming por MatchUploadBody)
    C-->>U: callbacks de progreso (bytes entregados al cliente)
    S->>S: leer y validar los datos v1
    S-->>C: 201 con matchId
    C-->>T: matchId
    T-->>U: éxito en el hilo de JavaFX
    U->>U: abrir el dashboard de matchId
```

**Observa:**

- Antes de cualquier solicitud, `TrackingFileValidator` comprueba que el archivo tenga la extensión `.json`, sea un archivo regular y pese como máximo 640 MiB. Lee la sintaxis JSON y la estructura de nivel superior: un objeto que tiene un array `frames`. No revisa los fotogramas ni las entidades, porque eso lo hace el servidor. También compara el tamaño y la fecha de modificación antes y después de esta comprobación.
- Cuando el cliente HTTP abre el flujo, `MatchUploadBody` comprueba de nuevo que el archivo no haya cambiado. También comprueba la cantidad de bytes leídos durante el envío.
- El progreso cuenta los bytes entregados al cliente HTTP. Llegar al 100 % no significa que el servidor haya recibido ni procesado el archivo.
- No hay reintento automático. Tras un tiempo de espera agotado o una cancelación, el servidor aún puede registrar el partido, y repetir la subida puede crear un duplicado y desalojar un partido más antiguo.
- `DataStateView` tiene cuatro estados (`LOADING`, `CONTENT`, `EMPTY`, `ERROR`) y una acción de reintento, y los paneles lo usan para que todos muestren los fallos de la misma manera.
- La comprobación del tamaño existe porque el `HttpClient` de JDK 17 puede fallar con una `IOException` antes de leer una respuesta `413` ([REST API](../README.md#rest-api)).

**Ejercicio:** lee las pruebas del cliente que usan un servidor simulado local (`MatchUploadClientTest`, `MatchUploadFailureCasesTest`, `MatchUploadLocalFailureTest`) y enumera los casos de fallo. Después, en una sesión gráfica, ejecuta la prueba de ventana de la pantalla de subida.

**Punto de verificación:**

```powershell
mvn -f frontend/pom.xml -B "-Dtest=MatchUploadBodyTest,TrackingFileValidatorTest,MatchUploadClientTest,MatchUploadFailureCasesTest,MatchUploadLocalFailureTest" test
mvn -f frontend/pom.xml "-Dtest=MatchUploadViewIT" test
```

El segundo comando abre una ventana contra un servidor simulado local. Ejecútalo solo, en una sesión gráfica.

---

## Parte 3: Cómo empezar a construir

Esta hoja de ruta reconstruye un proyecto similar en pasos pequeños. Cada hito compila y termina con una prueba que escribes tú. Crea tu propio repositorio vacío. Escribe primero tu propia versión de cada hito y después compárala con los archivos nombrados en la última columna. Usa el repositorio como solución de referencia y no copies archivos sin leerlos.

**Preparación del proyecto.** Antes del hito 1, elige tú mismo la configuración de compilación: un proyecto Maven con `src/main/java` para el código y `src/test/java` para las pruebas, Java release 17, JUnit 5 y una versión del plugin Maven Surefire que ejecute pruebas de JUnit 5. [`java_core/pom.xml`](../../java_core/pom.xml) muestra una elección que funciona. Mantén el partido de ejemplo como recurso de prueba, para que todos los hitos puedan cargarlo. Ejecuta `mvn test` al final de cada hito. Cada hito agrega al menos una prueba que cruza la nueva frontera (por ejemplo, del texto JSON a los fotogramas, o de HTTP al servicio).

### Hitos

| # | Qué construir | Cómo verificar | Con qué comparar |
| --- | --- | --- | --- |
| 1 | El proyecto Maven de la preparación anterior. Un modelo con `Entity`, `Player`, `Ball` y `FrameData`. | Una prueba que construye un fotograma a mano y lo lee de vuelta. | [`FrameDataTest`](../../java_core/src/test/java/com/taticanalytics/model/FrameDataTest.java) |
| 2 | Un parser de una cadena de tracking JSON a una lista de fotogramas, mediante records DTO. Empieza con el [valid example](../reference/tracking-json-v1.md#valid-example) del contrato v1. | Una prueba que lee el ejemplo y comprueba la cantidad de entidades. | [`JsonFrameParser`](../../java_core/src/main/java/com/taticanalytics/io/JsonFrameParser.java), [`JsonFrameParserTest`](../../java_core/src/test/java/com/taticanalytics/io/JsonFrameParserTest.java) |
| 3 | Validación de la entrada: rechazar un campo obligatorio ausente, descartar una entidad muy fuera del terreno de juego y ajustar al límite los excesos pequeños. | Una prueba por cada regla de [Validation on load](../README.md#validation-on-load-ta-76). | [`CoordinateSanitizerTest`](../../java_core/src/test/java/com/taticanalytics/validation/CoordinateSanitizerTest.java) |
| 4 | Una primera métrica: la distancia total de un jugador, escrita directamente en una clase de servicio. Aplica la regla de continuidad desde el principio. | Una prueba con un partido de dos fotogramas y una distancia conocida, y una segunda prueba con un hueco en los ID de los fotogramas. | [`AnalyticsServiceTest`](../../java_core/src/test/java/com/taticanalytics/service/AnalyticsServiceTest.java) |
| 5 | Strategy. Extrae la métrica detrás de una interfaz y luego agrega la velocidad máxima, el heatmap y la posesión como estrategias. La posesión por jugador y por equipo debe compartir una sola clase. | Las pruebas antiguas siguen pasando sin cambios, y las pruebas nuevas llaman a cada estrategia directamente. | [`service.strategy`](../../java_core/src/main/java/com/taticanalytics/service/strategy/) |
| 6 | Observer. Publica los cambios de posesión sin cambiar el tipo de retorno del cálculo. | Una prueba con un observador que registra los eventos, sobre un partido con un cambio de posesión conocido. | [`AnalyticsServicePossessionObserverTest`](../../java_core/src/test/java/com/taticanalytics/service/AnalyticsServicePossessionObserverTest.java) |
| 7 | Una API Spring Boot con endpoints `GET` para las métricas, parámetros de consulta validados y un único manejador de errores. Incluye un endpoint de listado como `GET /players`, que devuelve los jugadores, el balón y los árbitros de un partido. Así, un cliente puede conservar solo las entradas cuyo tipo es `player`. | Pruebas `@WebMvcTest` con `MockMvc`, que incluyan un caso `400` y el endpoint de listado. | [`AnalyticsControllerTest`](../../java_core/src/test/java/com/taticanalytics/controller/AnalyticsControllerTest.java), [`AnalyticsEntityListingTest`](../../java_core/src/test/java/com/taticanalytics/controller/AnalyticsEntityListingTest.java) |
| 8 | Subida: un endpoint multipart, un almacén en memoria de capacidad fija, fotogramas congelados y un parámetro `matchId`. | Una prueba de integración en un puerto libre, y una prueba de concurrencia que pausa a un lector en un punto conocido. | [`MatchUploadIntegrationTest`](../../java_core/src/test/java/com/taticanalytics/controller/MatchUploadIntegrationTest.java), [`MatchStoreConcurrencyTest`](../../java_core/src/test/java/com/taticanalytics/service/MatchStoreConcurrencyTest.java) |
| 9 | CI: un workflow que ejecuta las pruebas en los pull requests. Puedes agregarlo después del hito 1 y ampliarlo con cada módulo. El proyecto usa jobs independientes para el núcleo y el frontend. | Un pull request que falla cuando falla una prueba. | [`test.yml`](../../.github/workflows/test.yml) |
| 10 | Una ventana mínima de JavaFX con un cliente HTTP: al iniciar, llama al endpoint de listado del hito 7 fuera del hilo de la interfaz y muestra las entradas cuyo tipo es `player`. | Una prueba del cliente contra un servidor simulado que devuelve una lista con un jugador, el balón y un árbitro, y una ejecución manual contra tu API. | [`AnalyticsApiClientTest`](../../frontend/src/test/java/com/taticanalytics/frontend/client/AnalyticsApiClientTest.java), [`HomeController`](../../frontend/src/main/java/com/taticanalytics/frontend/controller/HomeController.java) |
| 11 | Un panel de estadísticas y un panel de heatmap que llaman a los endpoints de estadísticas y de heatmap, con un dibujo del terreno de juego y una transformación de metros a píxeles. | Una prueba unitaria de la transformación, que compruebe las esquinas del terreno de juego, y pruebas del cliente contra un servidor simulado que comprueben la ruta y los parámetros de consulta de cada llamada de los paneles. | [`FieldTransformTest`](../../frontend/src/test/java/com/taticanalytics/frontend/component/FieldTransformTest.java) |
| 12 | Subida desde la ventana, con comprobaciones locales, progreso y cancelación. | Pruebas para cada fallo local (tipo de archivo, tamaño, JSON inválido, archivo modificado), para una respuesta de error HTTP y para una subida cancelada. | [`TrackingFileValidatorTest`](../../frontend/src/test/java/com/taticanalytics/frontend/client/TrackingFileValidatorTest.java), [`MatchUploadBodyTest`](../../frontend/src/test/java/com/taticanalytics/frontend/client/MatchUploadBodyTest.java), [`MatchUploadClientTest`](../../frontend/src/test/java/com/taticanalytics/frontend/client/MatchUploadClientTest.java) |
| 13 | Estados de los paneles: carga, contenido, vacío y error con reintento, en un único componente reutilizable. | Una prueba de ventana que recorre cada estado. | [`DataStateViewIT`](../../frontend/src/test/java/com/taticanalytics/frontend/component/DataStateViewIT.java) |
| 14 (opcional) | Un productor en Python. Define la calibración, exporta el JSON y valídalo con un script; después pásaselo a tu núcleo. | Pruebas unitarias con datos sintéticos, y una ejecución del validador sobre el archivo exportado. | [`exporter.py`](../../cv_pipeline/src/exporter.py), [`validate_output.py`](../../cv_pipeline/src/validate_output.py) |
| 15 (opcional) | Empaqueta las clases de analítica como un segundo JAR y comprueba la frontera en la CI. | Un consumidor que se ejecuta con solo ese JAR en el classpath. | [`CoreConsumer.java`](../../java_core/examples/core-consumer/CoreConsumer.java) |

No construyas el frontend antes de que la API funcione, y no construyas la API antes de que las métricas tengan pruebas. Así cada capa se comprueba contra la que tiene debajo. Escribe el contrato (hito 2) antes de que exista el lado de CV, y usa JSON escrito a mano hasta que exista un productor. Esto permite desarrollar de forma independiente las partes en Java y en Python.

### Decisiones que vale la pena copiar

Cada decisión indica la sección de la documentación que registra sus razones y sus costes.

- **Escribe primero el contrato de datos.** El acuerdo JSON v1 es lo que permitió que las partes en Python y en Java avanzaran de forma independiente. Consulta el [contrato](../README.md#tracking-json-v1-contract).
- **Lee a través de DTO y luego pasa al modelo.** Un valor JSON ausente no debe convertirse en cero. Consulta [DTO](../README.md#data-transfer-object-dto).
- **Descarta la entidad inválida, no el archivo.** Una sola medición inválida no debe arruinar un partido, pero un campo obligatorio ausente es un contrato roto y rechaza el archivo. Consulta [why discard](../README.md#validation-on-load-ta-76).
- **Una facade, muchas estrategias.** Agregar una métrica significa agregar una clase. Consulta [Strategy](../README.md#design-pattern-strategy-ta-77).
- **Acredita la posesión al poseedor anterior.** Así se evita dar tiempo a un jugador que solo ganó el balón después. Consulta [Temporal state](../README.md#temporal-state-avoiding-retroactive-attribution).
- **Publica datos inmutables a lectores concurrentes.** Construye, congela y luego comparte. Consulta [`FrameData`](../README.md#framedata).
- **Mantén las constantes en una sola clase.** Las dimensiones del terreno de juego, el radio de posesión y las tolerancias están en `MatchConstants`.
- **Mantén el cliente independiente del código del servidor.** El frontend habla HTTP y tiene sus propios tipos de respuesta, de modo que el servidor puede cambiar por dentro.
- **Deja la decisión por escrito.** El README del núcleo en Java y la sección de arquitectura registran por qué no se dividió el módulo y cuándo conviene volver a considerarlo.

### Errores comunes

| Error | Qué pasó | Lee |
| --- | --- | --- |
| Píxeles en lugar de metros | Un ejemplo temprano tenía coordenadas en píxeles. El heatmap salía vacío sin avisar y las distancias eran incorrectas sin ningún error. | [Coordinate units](../README.md#coordinate-units-ta-43) |
| Entidades ausentes | Un jugador ocluido o que sale de la vista falta en el fotograma. No repitas ni interpoles posiciones, y no trates un hueco como movimiento cero. | [Contract](../README.md#tracking-json-v1-contract), [continuity](../README.md#frame-continuity-rule) |
| Fotogramas no consecutivos | Los totales se acumulan solo entre ID de fotogramas consecutivos que están ambos en juego. Un hueco reduce los totales. | [Continuity rule](../README.md#frame-continuity-rule) |
| ID | El balón es 0, los jugadores empiezan en 1 y los árbitros empiezan en 1000. Un ID de jugador que llega a 1000 puede chocar con el de un árbitro, y el exportador aborta. Un ID reutilizado tras un hueco une dos trayectorias en un solo jugador. | [Open gaps](../reference/tracking-json-v1.md#open-gaps-in-the-v1-agreement-ta-50) |
| Sin reidentificación | El contrato no tiene ninguna regla para unir trayectorias. Si un productor que sigue objetos pierde uno, el objeto recibe un ID nuevo al volver, y las métricas de las dos trayectorias quedan separadas. Este repositorio aún no sigue objetos entre fotogramas. | [Contract](../README.md#tracking-json-v1-contract) |
| Numeración de equipos incorrecta | Un clasificador de equipos puede producir 0 y 1, y el contrato exige 1 y 2. La conversión es explícita (`--team-ids-zero-based`). | [Format agreement](../reference/tracking-json-v1.md#format-agreement-ta-50) |
| Límites de velocidad solo en Python | El validador de Python rechaza más de 40 km/h para jugadores y árbitros y más de 100 km/h para el balón (por defecto), así que un disparo muy fuerte bloquea una exportación directa. | [Open gaps](../reference/tracking-json-v1.md#open-gaps-in-the-v1-agreement-ta-50) |
| Bordes del heatmap | Una posición justo en el borde lejano se descartaba, y un valor negativo pequeño caía en la columna 0 porque la conversión a `int` trunca hacia cero. | [`HeatmapGrid`](../README.md#heatmapgrid) |
| Valores por defecto de los tipos primitivos | Un número ausente leído en un tipo primitivo se convierte en cero sin avisar. Usa tipos envoltorio para la entrada. | [DTO](../README.md#data-transfer-object-dto) |
| Estado mutable compartido | Un observador suscrito a una estrategia compartida recibe los eventos de todos los cálculos, así que la línea de tiempo mezcla cálculos. En su lugar, pasa un observador nuevo a una sola llamada. | [Observing possession](../README.md#observing-possession-ta-83) |
| Dirección de los ejes | La `y` del tracking crece hacia abajo. La `y` cartesiana crece hacia arriba. Mezclarlas refleja la imagen en vertical. | `FieldTransform` en el [README del frontend](../../frontend/README.md) (sección "Componente do campo") |
| Subidas demasiado grandes | El servidor puede cerrar la conexión después de escribir `413`, y el `HttpClient` de JDK 17 puede lanzar una `IOException` antes de leerlo. Comprueba el tamaño de forma local. | [REST API](../README.md#rest-api) |
| Bloquear el hilo de la interfaz | Las llamadas del cliente son bloqueantes. Ejecútalas en tareas en segundo plano e ignora los resultados obsoletos. | [`ApiTasks`](../../frontend/src/main/java/com/taticanalytics/frontend/concurrent/ApiTasks.java) |
| Reintentar una subida | Un tiempo de espera agotado no prueba que el servidor haya ignorado el archivo, así que un reintento automático podría registrarlo dos veces. | README del frontend, "Upload de partida" |
| BOM en el JSON | El validador rechaza UTF-8 con BOM, y `Set-Content -Encoding utf8` de Windows PowerShell 5.1 escribe uno. | [How to validate the example](../reference/tracking-json-v1.md#how-to-validate-the-example) |

---

## Glosario

Este glosario es también la referencia de términos para las traducciones. La tercera columna dice qué hace una traducción con cada término. **Mantener** significa que el término es un identificador, un nombre de archivo, un valor, un nombre de producto o un texto que muestra el software. La traducción lo conserva tal como está escrito. **Traducir** significa que la traducción usa un equivalente fijo para el término en todo el texto. **Mantener y explicar** significa que el nombre en inglés es habitual en el área: la traducción lo conserva y lo explica una sola vez, en su primer uso. La traducción no cambia el código, los comandos, los nombres de archivo, las claves JSON, las fórmulas, los mensajes de las pruebas ni los textos en portugués de la interfaz.

| Término | Significado aquí | Traducción |
| --- | --- | --- |
| Datos de seguimiento (tracking data) | Posiciones del balón, los jugadores y los árbitros, fotograma a fotograma. | Traducir |
| Fotograma (frame) | El estado del terreno de juego en un instante: un `frame_id`, un `timestamp` y las entidades vistas. | Traducir |
| Entidad (entity) | Cualquier cosa con un ID y una posición: un `Player`, `Referee` o `Ball`. | Traducir en la prosa. Mantener `Entity` como nombre de clase. |
| ID | El número que identifica una entidad o un fotograma. Se escribe `id` solo dentro del código y del JSON. | Traducir |
| Terreno de juego (pitch) | El terreno donde se juega el fútbol. En la prosa la guía siempre dice "terreno de juego", y "campo" solo se usa para un campo de datos (por ejemplo, un campo JSON); "field" aparece únicamente dentro de identificadores como `FieldCanvas`. | Traducir |
| Coordenadas del terreno de juego (pitch coordinates) | `x` a lo largo del largo (0 a 105 m) y `y` a lo largo del ancho (0 a 68 m), con el origen en la esquina superior izquierda. | Traducir |
| Calibración (calibration) | Una transformación de píxeles del video a metros del terreno de juego, construida a partir de puntos de referencia conocidos. | Traducir |
| Homografía (homography) | La matriz de 3 por 3 que relaciona puntos entre dos vistas de un plano, como una imagen y el terreno de juego. | Traducir |
| Punto de los pies (foot point) | El centro de la base de una caja de detección, usado como posición de un jugador. | Traducir |
| Detección (detection) | Encontrar objetos en un fotograma de video. | Traducir |
| Trayectoria (track) | La secuencia de posiciones de un objeto a lo largo de los fotogramas. | Traducir |
| Reidentificación (re-identification) | Reconocer que una trayectoria nueva es un objeto que ya se había visto. | Traducir |
| Observación (observation) | Un registro preparado de un objeto en un fotograma, en metros, que se entrega al exportador. | Traducir |
| Productor (producer) | Un programa que escribe tracking JSON, como el pipeline de CV. | Traducir |
| Posesión (possession) | Se acredita al jugador más cercano al balón, dentro de un radio, y el tiempo se acredita al poseedor anterior. | Traducir |
| Heatmap (mapa de calor) | Una cuadrícula con el tiempo acumulado en cada celda del terreno de juego. | Mantener y explicar |
| Regla de continuidad (continuity rule) | Las métricas solo se suman entre fotogramas consecutivos que están ambos en juego. | Traducir |
| Métrica (metric) | Un valor calculado a partir de los fotogramas, como la distancia, la velocidad, la posesión o un heatmap. | Traducir |
| `IN_PLAY`, `OUT_OF_PLAY`, `HALF_TIME` | Valores de `GameStatus` para un fotograma. En la prosa: en juego, juego detenido y descanso. | Mantener |
| Strategy | Un patrón que pone algoritmos intercambiables detrás de una misma interfaz. | Mantener y explicar |
| Observer | Un patrón en el que un sujeto notifica eventos a sus suscriptores. | Mantener y explicar |
| DTO | Un objeto simple que refleja la estructura de los datos de entrada antes de que se conviertan en un objeto de dominio. | Mantener y explicar |
| Facade | Una clase (`AnalyticsService`) que oculta un conjunto de colaboradoras tras métodos simples. | Mantener y explicar |
| Congelar (freeze) | Dejar un fotograma y sus entidades en solo lectura antes de compartirlos entre hilos. | Traducir en la prosa. Mantener `freeze()`. |
| Subida (upload) | Enviar un archivo de tracking a la API. | Traducir |
| Desalojo (eviction) | Quitar el partido subido más antiguo cuando el almacén está lleno. | Traducir |
| `matchId` | El UUID que la API devuelve para un partido subido. | Mantener |
| Multipart | El formato del cuerpo HTTP que se usa para subir un archivo. | Mantener y explicar |
| FXML | Un formato XML para describir pantallas de JavaFX. | Mantener |
| Pantalla y panel (screen and panel) | Una pantalla es una vista de ventana completa. Un panel es una parte de una pantalla. | Traducir |
| Punto de verificación (checkpoint) | El comando al final de un paso que comprueba que lo entendiste. | Traducir |
| Hito (milestone) | Una etapa de la hoja de ruta de construcción de la Parte 3. | Traducir |
| Prueba temporal (temporary test) | Un archivo de prueba que creas para un ejercicio y borras después. | Traducir |
| Servidor simulado (stub server) | Un pequeño servidor local que responde con respuestas fijas, usado en las pruebas del cliente. | Traducir |
| JavaFX Application Thread | El único hilo que puede cambiar la interfaz visible. En la prosa: el hilo de JavaFX. | Mantener |
| Bean | Un objeto que Spring crea y conecta. | Mantener y explicar |
| CORS | La regla del navegador que limita qué páginas pueden llamar a una API desde otro origen. | Mantener y explicar |
| CI | Integración continua: las pruebas se ejecutan automáticamente en cada pull request. | Mantener y explicar |

## Referencias oficiales

Solo fuentes oficiales. Las páginas de proyectos con muchas versiones se dan como la página principal del proyecto.

**Java y compilación**

- [Documentación de Java SE 17](https://docs.oracle.com/en/java/javase/17/) y [dev.java](https://dev.java/)
- [Apache Maven](https://maven.apache.org/guides/)
- [Guía del usuario de JUnit 5.10.2](https://docs.junit.org/5.10.2/user-guide/), la versión que usa el frontend
- [Jackson](https://github.com/FasterXML/jackson)

**Spring y web**

- [Spring Boot](https://spring.io/projects/spring-boot)
- [Semántica de HTTP (RFC 9110)](https://www.rfc-editor.org/rfc/rfc9110.html)
- [JSON (RFC 8259)](https://www.rfc-editor.org/rfc/rfc8259)

**JavaFX**

- [OpenJFX](https://openjfx.io/)
- [Scene Builder](https://gluonhq.com/products/scene-builder/)

**Python y visión artificial**

- [Documentación de Python](https://docs.python.org/3/), incluido el [módulo `unittest`](https://docs.python.org/3/library/unittest.html)
- [Documentación de OpenCV](https://docs.opencv.org/)
- [Documentación de Ultralytics](https://docs.ultralytics.com/)

**Herramientas**

- [Documentación de Git](https://git-scm.com/doc)
- [Documentación de GitHub Actions](https://docs.github.com/en/actions)
- [Mermaid](https://mermaid.js.org/)

**Fútbol**

- [IFAB Laws of the Game, the field of play](https://www.theifab.com/laws/latest/the-field-of-play/) (en inglés), que el frontend usa para el dibujo del terreno de juego.

## Lo que el proyecto aún no hace

Esta guía no promete nada más allá de esta lista. Consulta las secciones [Current Limitations](../README.md#current-limitations) y [Roadmap](../README.md#roadmap) para ver las novedades.

- **No hay conversión de extremo a extremo del video al JSON.** El pipeline de CV todavía no sigue entidades entre fotogramas ni clasifica equipos. La detección funciona en un solo fotograma, y el exportador recibe observaciones que preparas tú. La calidad de la detección en grabaciones reales tiene carencias conocidas, como jugadores no detectados y detecciones fuera del terreno de juego.
- **No se maneja una cámara en movimiento.** La calibración se hace a partir de un fotograma clave. Seguir el movimiento de la cámara está planeado.
- **Sin autenticación ni persistencia.** Los partidos subidos viven en memoria (4 por instancia) y desaparecen al reiniciar. Ejecuta la API en `127.0.0.1`.
- **No hay endpoint de descarga.** La exportación a CSV existe solo en la aplicación de consola.
- **El descanso no se puede subir.** El esquema v1 no tiene forma de transportar `HALF_TIME`, y la inferencia de juego detenido está desactivada por defecto y es aproximada.
- **No está publicado como biblioteca.** El JAR del núcleo es un `1.0-SNAPSHOT` sin promesa de compatibilidad y sin repositorio remoto.
- **El frontend es parcial.** Los paneles de posesión y el ranking de distancia existen como componentes, pero no se llega a ellos desde la navegación. Las pantallas muestran texto en portugués, y las pruebas de ventana necesitan una sesión gráfica.
- **El contrato v1 tiene carencias abiertas.** Algunos ejemplos son el límite de velocidad del balón, las colisiones de ID, los jugadores con equipo desconocido y la reutilización de un ID tras un hueco.
- **Sin seguimiento ni reidentificación.** Los objetos no se siguen entre fotogramas. Si un productor aporta trayectorias y pierde una, el objeto vuelve con un ID nuevo.
- **No se detectan eventos del partido.** El proyecto no detecta pases, tiros ni otros eventos a partir del video. El Observer informa de los cambios de posesión que el núcleo calcula a partir de las posiciones, y la inferencia de juego detenido es opcional y aproximada.
- **Las traducciones siguen el texto en inglés.** Las versiones en portugués (Brasil), español, italiano, alemán, francés y árabe son traducciones de la versión en inglés. Si hay diferencias, prevalece el texto en inglés.
