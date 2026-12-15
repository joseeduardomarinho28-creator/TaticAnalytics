# Guide d’étude de TaticAnalytics

**Langue :** [English](study-guide.en.md) · [Português (Brasil)](study-guide.pt-BR.md) · [Español](study-guide.es.md) · [Italiano](study-guide.it.md) · [Deutsch](study-guide.de.md) · Français · [العربية](study-guide.ar.md) · [Toutes les langues](README.md)

[Index de la documentation](../README.md) · [README du projet](../../README.md)

TaticAnalytics exploite les données de suivi des matchs de football pour calculer la distance parcourue et la vitesse maximale des joueurs, la possession du ballon et les heatmaps, des grilles qui indiquent le temps cumulé dans chaque cellule du terrain de jeu. Ce guide s’appuie sur TaticAnalytics comme projet de référence pour ton apprentissage. Il t’indique où étudier, comment étudier et comment commencer à construire un projet similaire.

## Sommaire

- [À qui s’adresse ce guide](#à-qui-sadresse-ce-guide)
- [Partie 1 : Où étudier](#partie-1-où-étudier)
  - [Les trois parties](#les-trois-parties)
  - [Circulation des données](#circulation-des-données)
  - [Structure du noyau Java](#structure-du-noyau-java)
  - [Structure du frontend](#structure-du-frontend)
  - [Structure du pipeline de vision par ordinateur](#structure-du-pipeline-de-vision-par-ordinateur)
  - [Où trouver chaque sujet dans docs/README.md](#où-trouver-chaque-sujet-dans-docsreadmemd)
- [Partie 2 : Comment étudier](#partie-2-comment-étudier)
  - [Étape 0 : Exécuter le projet](#étape-0-exécuter-le-projet)
  - [Étape 1 : Le contrat JSON de suivi v1](#étape-1-le-contrat-json-de-suivi-v1)
  - [Étape 2 : Le modèle du domaine et l’immuabilité](#étape-2-le-modèle-du-domaine-et-limmuabilité)
  - [Étape 3 : Chargement et validation des entrées](#étape-3-chargement-et-validation-des-entrées)
  - [Étape 4 : Une première métrique et la règle de continuité](#étape-4-une-première-métrique-et-la-règle-de-continuité)
  - [Étape 5 : Le patron Strategy](#étape-5-le-patron-strategy)
  - [Étape 6 : Le patron Observer](#étape-6-le-patron-observer)
  - [Étape 7 : L’API REST, l’injection de dépendances et la gestion des erreurs](#étape-7-lapi-rest-linjection-de-dépendances-et-la-gestion-des-erreurs)
  - [Étape 8 : Envois, concurrence et matchs figés](#étape-8-envois-concurrence-et-matchs-figés)
  - [Étape 9 : Tests et intégration continue](#étape-9-tests-et-intégration-continue)
  - [Étape 10 : Le noyau sous forme de JAR](#étape-10-le-noyau-sous-forme-de-jar)
  - [Étape 11 : Le pipeline de vision par ordinateur](#étape-11-le-pipeline-de-vision-par-ordinateur)
  - [Étape 12 : Le frontend JavaFX et son client HTTP](#étape-12-le-frontend-javafx-et-son-client-http)
  - [Étape 13 : Envoi avec suivi de la progression et états des panneaux](#étape-13-envoi-avec-suivi-de-la-progression-et-états-des-panneaux)
- [Partie 3 : Comment commencer à construire](#partie-3-comment-commencer-à-construire)
  - [Jalons](#jalons)
  - [Décisions à reprendre](#décisions-à-reprendre)
  - [Pièges courants](#pièges-courants)
- [Glossaire](#glossaire)
- [Références officielles](#références-officielles)
- [Limites actuelles du projet](#limites-actuelles-du-projet)

## À qui s’adresse ce guide

Tu veux apprendre en lisant et en exécutant un petit projet réel écrit dans plusieurs langages, puis construire ta propre version.

**Ce que tu dois connaître :**

- Les bases de Java : classes, interfaces, génériques, collections et records. Le projet repose sur Java 17.
- Les bases de Python : fonctions, modules et exécution d’un script.
- Git : cloner un dépôt, créer une branche et faire un commit.
- Les notions de base de HTTP et de JSON : une requête, un code de statut et un objet JSON.

**Ce que tu n’as pas besoin de connaître :**

- L’analyse du football ou la vision par ordinateur. Le noyau Java et le frontend, l’interface utilisateur du projet, manipulent des valeurs en mètres, et le guide explique chaque terme à mesure qu’il apparaît.
- Spring ou JavaFX à l’avance. Le guide te renvoie aux lignes pertinentes et à la documentation officielle.
- L’apprentissage automatique. Le guide présente le pipeline de vision par ordinateur, la chaîne de traitement qui produit le JSON, et tu peux étudier le reste sans l’exécuter.

**Outils :** JDK 17, Maven 3.9, Git et Python 3.12. Tu utiliseras Python aux étapes [1](#étape-1-le-contrat-json-de-suivi-v1), [4](#étape-4-une-première-métrique-et-la-règle-de-continuité), [9](#étape-9-tests-et-intégration-continue) et [11](#étape-11-le-pipeline-de-vision-par-ordinateur). Installe-le avant de commencer. Les étapes qui ouvrent des fenêtres JavaFX nécessitent une session graphique.

**Comment utiliser le guide.** Parcours une fois la [partie 1](#partie-1-où-étudier), puis suis dans l’ordre les étapes de la [partie 2](#partie-2-comment-étudier). Chaque étape suit la même structure : un objectif, des lectures, des observations, un exercice et un point de vérification, qui consiste à exécuter une commande. La partie 3 te sert quand tu veux construire ton propre projet.

**Conventions pour les commandes :**

- Exécute chaque commande depuis la racine du dépôt, sauf si le texte qui précède le bloc indique un autre dossier. Les commandes Maven utilisent `-f` avec le chemin d’un fichier `pom.xml`, ce qui t’évite de changer de dossier.
- Les exemples utilisent la syntaxe PowerShell et donnent la commande pour macOS et Linux quand elle diffère.
- Mets les arguments Maven `-D` entre guillemets, comme dans la documentation du projet, pour que PowerShell les transmette tels quels.
- Dans les exemples, la commande Python est `python`. Sous Windows, `py -3.12` lance Python 3.12 si `python` n’est pas disponible. Sous macOS et Linux, utilise `python3`.
- Certaines étapes utilisent deux terminaux. Le terminal A exécute l’API et reste ouvert. Le terminal B exécute les autres commandes. Arrête l’API avec Ctrl+C quand une étape le demande.

Le guide décrit le dépôt dans son état actuel. Il renvoie à la documentation du projet sans la reproduire. Garde donc [`docs/README.md`](../README.md) ouvert pendant ta lecture.

---

## Partie 1 : Où étudier

### Les trois parties

| Partie | Langage | Dossier | Rôle |
| --- | --- | --- | --- |
| Pipeline de vision par ordinateur | Python 3.12 | [`cv_pipeline/`](../../cv_pipeline/) | Examine la vidéo, calibre le terrain de jeu (des pixels aux mètres), détecte des objets dans une image, puis exporte et valide le JSON de suivi. |
| Noyau Java | Java 17, Spring Boot | [`java_core/`](../../java_core/) | Lit le JSON de suivi, calcule les métriques et les expose via une API REST. Il possède aussi un point d’entrée en mode console. |
| Frontend | Java 17, JavaFX 21 | [`frontend/`](../../frontend/) | Client de bureau de l’API REST : liste des joueurs, statistiques, heatmap et envoi de matchs. |

Chaque partie est un projet distinct, avec sa propre configuration de build. Seuls le contrat JSON et l’API HTTP sont communs. La raison figure dans la [décision d’architecture du frontend](../README.md#frontend-architecture-decision-ta-87) (en anglais).

### Circulation des données

```mermaid
flowchart LR
    V[Vidéo] --> CV["cv_pipeline (Python) : calibrage et détection sur une image"]
    CV -. "observations préparées à la main, en mètres" .-> OBS["Observations"]
    OBS --> EXP["exporter.py et validate_output.py"]
    EXP --> J["JSON de suivi v1"]
    J --> P["JsonFrameParser"]
    subgraph core ["java_core"]
        P --> F["Liste de FrameData"]
        F --> A["AnalyticsService + stratégies"]
        A --> C["AnalyticsController (REST)"]
    end
    C -->|HTTP et JSON| UI["frontend (JavaFX)"]
    UI -->|"envoi (multipart)"| C
```

Le passage de la vidéo au JSON n’est aujourd’hui que partiellement automatisé. La flèche en pointillés du diagramme indique l’étape manuelle. Le pipeline de vision par ordinateur peut calibrer le terrain de jeu et détecter des objets dans une seule image. Il peut exporter et valider le JSON, mais à partir d’observations que tu prépares toi-même. Le suivi d’une image à l’autre et la classification par équipe restent à implémenter (voir [les limites](#limites-actuelles-du-projet)). Le dépôt fournit un [match d’exemple](../../java_core/src/main/resources/tracking_sample.json) pour que tu puisses étudier tout ce qui se trouve en aval sans vidéo. Le détail figure dans les sections [Circulation des données](../README.md#data-flow) et [Architecture](../README.md#architecture) (en anglais).

### Structure du noyau Java

Les packages se trouvent dans [`java_core/src/main/java/com/taticanalytics/`](../../java_core/src/main/java/com/taticanalytics/). Le [guide des classes](../README.md#class-guide) (en anglais) indique leurs rôles.

| Package | Par où commencer | Pourquoi |
| --- | --- | --- |
| `model` | [`Entity`](../../java_core/src/main/java/com/taticanalytics/model/Entity.java), [`Player`](../../java_core/src/main/java/com/taticanalytics/model/Player.java), [`Ball`](../../java_core/src/main/java/com/taticanalytics/model/Ball.java), [`Referee`](../../java_core/src/main/java/com/taticanalytics/model/Referee.java), [`FrameData`](../../java_core/src/main/java/com/taticanalytics/model/FrameData.java), [`GameStatus`](../../java_core/src/main/java/com/taticanalytics/model/GameStatus.java) | Le vocabulaire de tout le projet. Tu y trouveras aussi les classes de résultats [`PlayerStats`](../../java_core/src/main/java/com/taticanalytics/model/PlayerStats.java), [`HeatmapGrid`](../../java_core/src/main/java/com/taticanalytics/model/HeatmapGrid.java) et [`TrackedEntitySummary`](../../java_core/src/main/java/com/taticanalytics/model/TrackedEntitySummary.java). |
| `io` et `io.dto` | [`JsonFrameParser`](../../java_core/src/main/java/com/taticanalytics/io/JsonFrameParser.java), [`TrackingFileDTO`](../../java_core/src/main/java/com/taticanalytics/io/dto/TrackingFileDTO.java), [`FrameDataDTO`](../../java_core/src/main/java/com/taticanalytics/io/dto/FrameDataDTO.java), [`EntityDTO`](../../java_core/src/main/java/com/taticanalytics/io/dto/EntityDTO.java), [`InvalidTrackingDataException`](../../java_core/src/main/java/com/taticanalytics/io/InvalidTrackingDataException.java) | Le seul lecteur du JSON de suivi, utilisé par l’application console et par l’API. Tu y trouveras aussi [`GameStatusClassifier`](../../java_core/src/main/java/com/taticanalytics/io/GameStatusClassifier.java) et [`ExportService`](../../java_core/src/main/java/com/taticanalytics/io/ExportService.java). |
| `validation` | [`CoordinateValidator`](../../java_core/src/main/java/com/taticanalytics/validation/CoordinateValidator.java), [`CoordinateSanitizer`](../../java_core/src/main/java/com/taticanalytics/validation/CoordinateSanitizer.java), [`FrameIntegrityChecker`](../../java_core/src/main/java/com/taticanalytics/validation/FrameIntegrityChecker.java), [`CoordinateStatus`](../../java_core/src/main/java/com/taticanalytics/validation/CoordinateStatus.java) | Le traitement des entrées invalides par le noyau : conserver, ramener dans les limites ou écarter. |
| `service` | [`AnalyticsService`](../../java_core/src/main/java/com/taticanalytics/service/AnalyticsService.java), [`MatchStore`](../../java_core/src/main/java/com/taticanalytics/service/MatchStore.java) | Le patron Facade (« façade »), qui masque les autres composants derrière les méthodes simples qu’appellent la console et l’API, et le stockage des matchs en mémoire. |
| `service.strategy` | [`MetricCalculationStrategy`](../../java_core/src/main/java/com/taticanalytics/service/strategy/MetricCalculationStrategy.java), [`MetricParams`](../../java_core/src/main/java/com/taticanalytics/service/strategy/MetricParams.java), [`DistanceSpeedStrategy`](../../java_core/src/main/java/com/taticanalytics/service/strategy/DistanceSpeedStrategy.java), [`PossessionStrategy`](../../java_core/src/main/java/com/taticanalytics/service/strategy/PossessionStrategy.java), [`HeatmapStrategy`](../../java_core/src/main/java/com/taticanalytics/service/strategy/HeatmapStrategy.java) | Les algorithmes de calcul des métriques. |
| `service.event` | [`PossessionObserver`](../../java_core/src/main/java/com/taticanalytics/service/event/PossessionObserver.java), [`PossessionChangeEvent`](../../java_core/src/main/java/com/taticanalytics/service/event/PossessionChangeEvent.java), [`PossessionTimelineObserver`](../../java_core/src/main/java/com/taticanalytics/service/event/PossessionTimelineObserver.java) | Le patron Observer, où un sujet notifie ses abonnés quand un événement se produit. |
| `controller`, `config`, `exception` | [`AnalyticsController`](../../java_core/src/main/java/com/taticanalytics/controller/AnalyticsController.java), [`WebConfig`](../../java_core/src/main/java/com/taticanalytics/config/WebConfig.java), [`GlobalExceptionHandler`](../../java_core/src/main/java/com/taticanalytics/exception/GlobalExceptionHandler.java) | L’interface HTTP, CORS (la règle du navigateur qui limite les appels entre différentes origines) et les réponses d’erreur. |
| `util` | [`MatchConstants`](../../java_core/src/main/java/com/taticanalytics/util/MatchConstants.java), [`LogSanitizer`](../../java_core/src/main/java/com/taticanalytics/util/LogSanitizer.java) | Les dimensions du terrain de jeu et les seuils sont centralisés, et les textes provenant de sources non fiables sont journalisés de façon sûre. |
| Racine | [`Main`](../../java_core/src/main/java/com/taticanalytics/Main.java), [`Application`](../../java_core/src/main/java/com/taticanalytics/Application.java) | Le point d’entrée en mode console et le point d’entrée Spring Boot. |

Les tests reproduisent la structure de ces packages sous [`java_core/src/test/java/com/taticanalytics/`](../../java_core/src/test/java/com/taticanalytics/).

### Structure du frontend

Les packages se trouvent dans [`frontend/src/main/java/com/taticanalytics/frontend/`](../../frontend/src/main/java/com/taticanalytics/frontend/). Le [README du frontend](../../frontend/README.md) est en portugais ; ce tableau en donne un résumé en français.

| Package | Par où commencer | Pourquoi |
| --- | --- | --- |
| `app` | [`TaticAnalyticsApplication`](../../frontend/src/main/java/com/taticanalytics/frontend/app/TaticAnalyticsApplication.java), [`SceneManager`](../../frontend/src/main/java/com/taticanalytics/frontend/app/SceneManager.java) | Le point d’entrée JavaFX et l’objet qui change l’écran FXML et gère le client HTTP partagé. |
| `client` | [`AnalyticsApiClient`](../../frontend/src/main/java/com/taticanalytics/frontend/client/AnalyticsApiClient.java), [`AnalyticsApiConfig`](../../frontend/src/main/java/com/taticanalytics/frontend/client/AnalyticsApiConfig.java), [`ApiClientException`](../../frontend/src/main/java/com/taticanalytics/frontend/client/ApiClientException.java), [`ApiErrorTranslator`](../../frontend/src/main/java/com/taticanalytics/frontend/client/ApiErrorTranslator.java) | Le client HTTP, sa configuration et la manière dont les échecs deviennent des messages affichés à l’utilisateur. |
| `client` (envoi) | [`MatchUploadBody`](../../frontend/src/main/java/com/taticanalytics/frontend/client/MatchUploadBody.java), [`TrackingFileValidator`](../../frontend/src/main/java/com/taticanalytics/frontend/client/TrackingFileValidator.java), [`UploadProgress`](../../frontend/src/main/java/com/taticanalytics/frontend/client/UploadProgress.java), [`UploadValidationException`](../../frontend/src/main/java/com/taticanalytics/frontend/client/UploadValidationException.java) | La vérification locale préalable, puis l’envoi du fichier en flux avec suivi de la progression. |
| `concurrent` | [`ApiTasks`](../../frontend/src/main/java/com/taticanalytics/frontend/concurrent/ApiTasks.java) | Exécute les appels HTTP bloquants en dehors du JavaFX Application Thread, puis lui transmet les résultats. |
| `controller` | [`HomeController`](../../frontend/src/main/java/com/taticanalytics/frontend/controller/HomeController.java), [`PlayerAnalysisController`](../../frontend/src/main/java/com/taticanalytics/frontend/controller/PlayerAnalysisController.java), [`PlayerStatsController`](../../frontend/src/main/java/com/taticanalytics/frontend/controller/PlayerStatsController.java), [`MatchUploadController`](../../frontend/src/main/java/com/taticanalytics/frontend/controller/MatchUploadController.java) | Un contrôleur par écran ou panneau. |
| `component` | [`DataStateView`](../../frontend/src/main/java/com/taticanalytics/frontend/component/DataStateView.java), [`FieldCanvas`](../../frontend/src/main/java/com/taticanalytics/frontend/component/FieldCanvas.java), [`FieldTransform`](../../frontend/src/main/java/com/taticanalytics/frontend/component/FieldTransform.java), [`PlayerHeatmapView`](../../frontend/src/main/java/com/taticanalytics/frontend/component/PlayerHeatmapView.java) | Les états de chargement, d’affichage du contenu, d’absence de données et d’erreur, le dessin du terrain de jeu et la conversion des mètres en pixels. |
| `model` | [`PlayerStats`](../../frontend/src/main/java/com/taticanalytics/frontend/model/PlayerStats.java), [`HeatmapGrid`](../../frontend/src/main/java/com/taticanalytics/frontend/model/HeatmapGrid.java) | Les copies, propres au frontend, des structures de réponse de l’API. |
| `ranking` | [`DistanceRanking`](../../frontend/src/main/java/com/taticanalytics/frontend/ranking/DistanceRanking.java), [`RankingLoader`](../../frontend/src/main/java/com/taticanalytics/frontend/ranking/RankingLoader.java) | Un panneau réutilisable qui n’est pas encore accessible depuis la navigation. |

Les écrans sont des fichiers FXML dans [`frontend/src/main/resources/fxml/`](../../frontend/src/main/resources/fxml/), par exemple [`home.fxml`](../../frontend/src/main/resources/fxml/home.fxml) et [`match-upload.fxml`](../../frontend/src/main/resources/fxml/match-upload.fxml). Les textes affichés à l’utilisateur sont en portugais (Brésil).

### Structure du pipeline de vision par ordinateur

Les fichiers sources sont dans [`cv_pipeline/src/`](../../cv_pipeline/src/). Le [README du pipeline de vision par ordinateur](../../cv_pipeline/README.md) est en portugais.

| Fichier | Rôle |
| --- | --- |
| [`main.py`](../../cv_pipeline/src/main.py) | Examine une vidéo et ses métadonnées. |
| [`field_model.py`](../../cv_pipeline/src/field_model.py), [`calibration.py`](../../cv_pipeline/src/calibration.py), [`calibrate_click.py`](../../cv_pipeline/src/calibrate_click.py) | Le modèle du terrain de jeu avec ses points de référence nommés, la transformation des pixels en mètres et l’outil qui la construit à partir de clics. |
| [`detect_frame.py`](../../cv_pipeline/src/detect_frame.py), [`compare_models.py`](../../cv_pipeline/src/compare_models.py) | La détection d’objets dans une seule image et la comparaison des modèles de détection. |
| [`exporter.py`](../../cv_pipeline/src/exporter.py) | Écrit le JSON de suivi. C’est la frontière avec le noyau Java. |
| [`validate_output.py`](../../cv_pipeline/src/validate_output.py) | Vérifie qu’un fichier JSON respecte les exigences du contrat du côté du producteur. |

Les tests se trouvent dans [`cv_pipeline/tests/`](../../cv_pipeline/tests/).

### Où trouver chaque sujet dans docs/README.md

| Sujet | Section en anglais |
| --- | --- |
| Le format du fichier d’entrée | [Contrat JSON de suivi v1](../README.md#tracking-json-v1-contract) |
| Des mètres, jamais des pixels | [Unités des coordonnées](../README.md#coordinate-units-ta-43) |
| Ce que le chargement accepte, ramène dans les limites ou écarte | [Validation au chargement](../README.md#validation-on-load-ta-76) |
| Les paires d’images comptabilisées dans les totaux | [Règle de continuité des images](../README.md#frame-continuity-rule) |
| Ballon en jeu et ballon hors du jeu | [Inférence de l’état du jeu](../README.md#game-status-inference-ta-84) |
| Strategy (patron qui permet d’interchanger des algorithmes derrière une même interface) et Observer, avec des diagrammes | [Strategy](../README.md#design-pattern-strategy-ta-77), [Observer](../README.md#observer-pattern-ta-78) |
| Autres patrons | [DTO, objets de transfert de données](../README.md#data-transfer-object-dto), [fabrique informelle](../README.md#entity-selection-informal-factory), [objets immuables](../README.md#immutable-objects), [injection de dépendances](../README.md#dependency-injection), [gestion centralisée des erreurs](../README.md#centralized-error-handling) |
| Classes du domaine | [Modèle du domaine](../README.md#domain-model) et [`FrameData`](../README.md#framedata) |
| Endpoints (points d’accès de l’API), paramètres et tableau des erreurs | [API REST](../README.md#rest-api) |
| Stockage des envois et concurrence | [`MatchStore`](../README.md#matchstore-ta-81) et [Observation de la possession](../README.md#observing-possession-ta-83) |
| Commandes et tests | [Exécution du projet](../README.md#running-the-project) et [Tests](../README.md#tests) |
| Formules des métriques | [Algorithmes et notes d’implémentation](../README.md#algorithms--implementation-notes) |
| Limites connues | [Limites actuelles](../README.md#current-limitations) |

---

## Partie 2 : Comment étudier

Suis les étapes dans l’ordre. Fais tous les points de vérification : ils te permettent de voir si tu as compris l’étape. Si une commande échoue, lis le message d’échec avant de modifier quoi que ce soit. Plusieurs tests indiquent la règle qui n’a pas été respectée.

### Étape 0 : Exécuter le projet

**Objectif :** voir le noyau Java en action avant de lire son code.

**À lire :** les sections « Getting Started » et « Usage » du [README du projet](../../README.md), ainsi que [Exécution du projet](../README.md#running-the-project) (en anglais).

**À observer :** la sortie de la console liste les images, les statistiques par joueur, les totaux de possession et la chronologie de la possession. L’API expose le même moteur via HTTP.

**Exercice :** lance l’application console, puis démarre l’API et demande les statistiques d’un joueur. Pour la console, pars de la racine du dépôt :

```powershell
mvn -f java_core/pom.xml test
mvn -f java_core/pom.xml compile exec:java "-Dexec.mainClass=com.taticanalytics.Main"
```

Lance ensuite l’API dans le terminal A et laisse-la tourner :

```powershell
mvn -f java_core/pom.xml spring-boot:run "-Dspring-boot.run.arguments=--server.address=127.0.0.1 --server.port=18081"
```

Ouvre le terminal B à la racine du dépôt et interroge l’API. Utilise `curl.exe` dans PowerShell, où `curl` seul est l’alias d’une autre commande. Sur macOS et Linux, utilise `curl`.

```powershell
curl.exe http://127.0.0.1:18081/api/v1/analytics/player/7/stats
```

Garde le terminal A ouvert pour les étapes suivantes. Arrête l’API avec Ctrl+C à la fin de l’[étape 8](#étape-8-envois-concurrence-et-matchs-figés), ou plus tôt si une étape te demande de la redémarrer.

**Point de vérification :** `mvn test` se termine par `BUILD SUCCESS` et la requête renvoie un objet JSON avec `totalDistance` (mètres), `maxSpeed` (m/s) et `maxSpeedKmh`, les champs de [`PlayerStats`](../../java_core/src/main/java/com/taticanalytics/model/PlayerStats.java). Pour le joueur 7 de l’exemple, `totalDistance` vaut environ `1.993929`.

### Étape 1 : Le contrat JSON de suivi v1

**Objectif :** connaître suffisamment le format d’entrée pour écrire un fichier valide à la main.

**À lire :** le [contrat JSON de suivi v1](../README.md#tracking-json-v1-contract) dans `docs/README.md`, la section plus détaillée sur [l’accord de format et les lacunes restantes](../reference/tracking-json-v1.md#tracking-json-v1-contract) dans le README racine, ainsi que [`tracking_sample.json`](../../java_core/src/main/resources/tracking_sample.json), fourni avec le projet.

**À observer :**

- Les coordonnées sont en mètres sur un terrain de jeu de 105 m sur 68 m. L’origine est dans le coin supérieur gauche et `y` croît vers le bas.
- `frame_id` commence à 1 et ne comporte aucun saut. `timestamp` est donné par `round(frame_id / frame_rate, 3)` en secondes.
- L’identifiant du ballon vaut 0, ceux des joueurs commencent à 1 et ceux des arbitres à 1000. `team_id` vaut 1 ou 2 pour les joueurs et `null` sinon.
- Règle de format : une entité qui n’est pas visible ne figure pas dans l’image. Le producteur ne doit ni répéter ni interpoler sa position. Si une entité a la même position dans deux images consécutives, le validateur Python émet un avertissement sans signaler d’erreur.

**Exercice :** crée une copie de l’exemple avec une valeur de `x` à l’échelle des pixels, puis exécute le validateur Python sur les deux fichiers. Enregistre d’abord ce script sous le nom `edit_sample.py` dans un dossier temporaire hors du dépôt. Il servira aussi à l’[étape 4](#étape-4-une-première-métrique-et-la-règle-de-continuité).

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

Le script écrit en UTF-8 sans marque d’ordre des octets, comme l’exige le validateur. Exécute ensuite les commandes suivantes depuis la racine du dépôt. Sous PowerShell :

```powershell
$work = Join-Path ([System.IO.Path]::GetTempPath()) "tatic-study"
New-Item -ItemType Directory -Force $work | Out-Null
# Save edit_sample.py in $work, then:
python "$work/edit_sample.py" pixel java_core/src/main/resources/tracking_sample.json "$work/pixel.json"
python cv_pipeline/src/validate_output.py java_core/src/main/resources/tracking_sample.json
python cv_pipeline/src/validate_output.py "$work/pixel.json"
```

Sur macOS et Linux, utilise `python3` :

```bash
work="${TMPDIR:-/tmp}/tatic-study"
mkdir -p "$work"
# Save edit_sample.py in "$work", then:
python3 "$work/edit_sample.py" pixel java_core/src/main/resources/tracking_sample.json "$work/pixel.json"
python3 cv_pipeline/src/validate_output.py java_core/src/main/resources/tracking_sample.json
python3 cv_pipeline/src/validate_output.py "$work/pixel.json"
```

**Point de vérification :** l’exemple affiche `Tracking JSON validation: VALID` (avec un avertissement `quality.repeated_position`) et se termine avec le code `0`. Ta copie modifiée affiche `Tracking JSON validation: INVALID`, signale `entity.x_bounds` et se termine avec le code `1`. Lis le code de retour avec `$LASTEXITCODE` dans PowerShell ou `$?` sur macOS et Linux. Lis ensuite l’[étape 3](#étape-3-chargement-et-validation-des-entrées) pour comprendre pourquoi Java traite différemment le même fichier.

### Étape 2 : Le modèle du domaine et l’immuabilité

**Objectif :** comprendre les classes que toutes les autres classes s’échangent.

**À lire :** le [modèle du domaine](../README.md#domain-model), puis [`Entity`](../../java_core/src/main/java/com/taticanalytics/model/Entity.java), [`Player`](../../java_core/src/main/java/com/taticanalytics/model/Player.java), [`FrameData`](../../java_core/src/main/java/com/taticanalytics/model/FrameData.java) et [`HeatmapGrid`](../../java_core/src/main/java/com/taticanalytics/model/HeatmapGrid.java). Lis ensuite la section [Objets immuables](../README.md#immutable-objects) et les [notes sur `FrameData`](../README.md#framedata).

**À observer :**

- `Entity` est abstraite. `Player`, `Ball` et `Referee` en héritent.
- Une instance de `FrameData` est construite puis figée avec `freeze()`. Ensuite, les mutateurs de `FrameData`, `Entity` et `Player` lèvent `UnsupportedOperationException`. Figer une image ne synchronise pas les threads : il faut également la publier de manière sûre pour les autres threads, comme le fait `MatchStore` à l’[étape 8](#étape-8-envois-concurrence-et-matchs-figés).
- `getEntities()` renvoie une vue en lecture seule et `HeatmapGrid.getGrid()` renvoie une copie profonde.
- L’immuabilité ne s’applique pas partout : le modèle dispose de mutateurs pendant la construction d’une image.

**Exercice :** écris un test temporaire. Enregistre-le sous `java_core/src/test/java/com/taticanalytics/Step2ExerciseTest.java`. Il construit une instance de `FrameData`, ajoute une instance de `Player`, appelle `freeze()` et vérifie que `setX` échoue.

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

Le résultat attendu est un test exécuté et `BUILD SUCCESS`. Supprime le fichier quand tu as terminé, puisqu’il ne fait pas partie du projet. Note ensuite quelles classes de `model` sont immuables et lesquelles sont modifiables.

**Point de vérification :**

```powershell
mvn -f java_core/pom.xml "-Dtest=FrameDataTest,HeatmapGridTest" test
```

Les deux classes de test passent, et tu peux expliquer pourquoi `getGrid()` copie chaque ligne au lieu d’appeler `clone()` sur le tableau externe.

### Étape 3 : Chargement et validation des entrées

**Objectif :** comprendre comment un JSON non fiable devient un ensemble d’objets du domaine fiables.

**À lire :** [`JsonFrameParser`](../../java_core/src/main/java/com/taticanalytics/io/JsonFrameParser.java) avec les trois records de [`io/dto`](../../java_core/src/main/java/com/taticanalytics/io/dto/), puis [`CoordinateValidator`](../../java_core/src/main/java/com/taticanalytics/validation/CoordinateValidator.java), [`CoordinateSanitizer`](../../java_core/src/main/java/com/taticanalytics/validation/CoordinateSanitizer.java), [`FrameIntegrityChecker`](../../java_core/src/main/java/com/taticanalytics/validation/FrameIntegrityChecker.java) et [`MatchConstants`](../../java_core/src/main/java/com/taticanalytics/util/MatchConstants.java). La documentation figure dans les sections [Validation au chargement](../README.md#validation-on-load-ta-76), [DTO](../README.md#data-transfer-object-dto) et [Fabrique informelle](../README.md#entity-selection-informal-factory).

**À observer :**

- Les DTO utilisent des types enveloppes comme `Integer` et `Double`. Une valeur absente vaut donc `null` et ne peut pas devenir zéro silencieusement.
- Une position peut être conservée ou ramenée dans les limites du terrain de jeu (jusqu’à 2 m à l’extérieur). Au-delà, l’entité est écartée. Si un champ que le lecteur Java exige est absent, le fichier entier est rejeté.
- Les exigences du lecteur Java sont moins strictes que celles du contrat côté producteur. Par exemple, le contrat et le validateur Python exigent `match_info` et `entities`, mais le lecteur Java accepte un fichier où ces champs sont absents. Cette tolérance sert à lire les fichiers anciens et ne doit pas être reproduite.
- `CoordinateSanitizer` et `FrameIntegrityChecker` gèrent des compteurs. Le parser, ou analyseur syntaxique, crée donc de nouvelles instances à chaque analyse. Ces instances ne sont pas des beans Spring, des objets créés et reliés par Spring.
- Le lecteur Java est volontairement plus tolérant que le validateur Python. La liste figure dans la section [Tolérances historiques conservées](../README.md#validation-on-load-ta-76).

**Exercice :** repère le `switch` dans `mapEntity`. Prévois ce qui arrive à une entité avec `"type": "coach"`, puis vérifie ta réponse dans [`JsonFrameParserTest`](../../java_core/src/test/java/com/taticanalytics/io/JsonFrameParserTest.java).

**Point de vérification :**

```powershell
mvn -f java_core/pom.xml "-Dtest=JsonFrameParserTest,CoordinateValidatorTest,CoordinateSanitizerTest,FrameIntegrityCheckerTest" test
```

### Étape 4 : Une première métrique et la règle de continuité

**Objectif :** lire un algorithme complet et apprendre la règle commune à toutes les métriques.

**À lire :** [`DistanceSpeedStrategy`](../../java_core/src/main/java/com/taticanalytics/service/strategy/DistanceSpeedStrategy.java), puis [Règle de continuité des images](../README.md#frame-continuity-rule), [Distance](../README.md#distance) et [Vitesse](../README.md#speed). Pour la condition de ballon en jeu, lis [`GameStatusClassifier`](../../java_core/src/main/java/com/taticanalytics/io/GameStatusClassifier.java) et [Inférence de l’état du jeu](../README.md#game-status-inference-ta-84). L’inférence est désactivée par défaut.

**À observer :**

- La distance est la somme des déplacements en ligne droite entre des images consécutives. Un déplacement compte seulement si les identifiants des images se suivent, si les deux images sont `IN_PLAY` et si le joueur est présent dans les deux. La distance est approximative : avant d’additionner les déplacements, chaque position est moyennée avec ses voisines jusqu’à 0,1 s avant et après, afin de réduire le bruit du suivi. Ce lissage ne franchit ni une lacune ni un arrêt de jeu, et la vitesse ne l’utilise pas.
- Pour chaque image de départ, la fenêtre de vitesse se termine à la première image qui atteint 0,5 s, avec une tolérance de 1 ms pour l’arrondi des horodatages. Le joueur doit être présent dans toutes les images de la fenêtre, dont les identifiants doivent se suivre et dont le statut doit être `IN_PLAY`. Divise le déplacement en ligne droite entre les extrémités par le temps réellement écoulé. La vitesse maximale est la plus grande de ces valeurs et vaut `null` si aucune fenêtre ne remplit les conditions.
- La mise en correspondance utilise `instanceof Player`. Un arbitre ou le ballon qui porte le même identifiant n’est donc jamais compté comme joueur ([mise en correspondance des entités](../README.md#entity-matching-ta-107)).

**Exercice :** retire le joueur 7 de l’image 14 dans une copie de l’exemple et prévois la nouvelle distance totale avant d’exécuter quoi que ce soit. L’image reste dans le fichier, seul le joueur est absent. Les déplacements de l’image 13 à la 14 et de la 14 à la 15 ne comptent plus, et l’image 13 n’est pas reliée à la 15. Utilise `edit_sample.py` de l’[étape 1](#étape-1-le-contrat-json-de-suivi-v1) et l’API de l’[étape 0](#étape-0-exécuter-le-projet) (terminal A). Dans le terminal B, sous PowerShell :

```powershell
$work = Join-Path ([System.IO.Path]::GetTempPath()) "tatic-study"
$api = "http://127.0.0.1:18081/api/v1/analytics"
python "$work/edit_sample.py" gap java_core/src/main/resources/tracking_sample.json "$work/gap.json"
$gapMatch = (curl.exe --fail-with-body -sS -F "file=@$work/gap.json" "$api/matches" | ConvertFrom-Json).matchId
curl.exe "$api/player/7/stats?matchId=$gapMatch"
```

Sous macOS et Linux :

```bash
work="${TMPDIR:-/tmp}/tatic-study"
api=http://127.0.0.1:18081/api/v1/analytics
python3 "$work/edit_sample.py" gap java_core/src/main/resources/tracking_sample.json "$work/gap.json"
match_id=$(curl --fail-with-body -sS -F "file=@$work/gap.json" "$api/matches" | sed -E 's/.*"matchId":"([^"]+)".*/\1/')
curl "$api/player/7/stats?matchId=$match_id"
```

La valeur attendue de `totalDistance` est d’environ `1.923502`, contre `1.993929` pour l’exemple complet. L’écart, d’environ `0.070427` m, vient des deux déplacements retirés et du lissage, qui s’arrête désormais à la lacune. La lacune interrompt les fenêtres de 0,5 s et fait passer `maxSpeed` d’environ 2,705 à 0,715 m/s. Le cas de test existant `shouldIgnoreDistanceCalculationWhenFrameGapIsGreaterThanOne` dans [`AnalyticsServiceTest`](../../java_core/src/test/java/com/taticanalytics/service/AnalyticsServiceTest.java) vérifie l’autre cas prévu par la règle : un identifiant d’image manquant.

**Point de vérification :**

```powershell
mvn -f java_core/pom.xml "-Dtest=AnalyticsServiceTest,GameStatusClassifierTest" test
```

### Étape 5 : Le patron Strategy

**Objectif :** comprendre pourquoi les algorithmes sont des classes distinctes derrière une même interface.

**À lire :** la [section Strategy](../README.md#design-pattern-strategy-ta-77) et son diagramme. Lis ensuite [`MetricCalculationStrategy`](../../java_core/src/main/java/com/taticanalytics/service/strategy/MetricCalculationStrategy.java), [`MetricParams`](../../java_core/src/main/java/com/taticanalytics/service/strategy/MetricParams.java), [`PossessionStrategy`](../../java_core/src/main/java/com/taticanalytics/service/strategy/PossessionStrategy.java) et les constructeurs de [`AnalyticsService`](../../java_core/src/main/java/com/taticanalytics/service/AnalyticsService.java).

**À observer :**

- Une même interface générique renvoie trois types de résultats différents : `PlayerStats`, une table associative de durées en secondes et une instance de `HeatmapGrid`.
- `PossessionStrategy.perPlayer()` et `perTeam()` partagent un même algorithme et diffèrent seulement par la fonction qui choisit la clé.
- `MetricParams` est un record avec des méthodes de fabrique statiques (`forPlayer`, `forPossession`, `forHeatmap`) pour éviter de confondre les arguments positionnels au moment de l’appel.
- La documentation indique les coûts : davantage de types à parcourir, et un `MetricParams` qui expose tous les champs à tous les algorithmes.

**Exercice :** écris une nouvelle stratégie qui compte les images où apparaît un joueur. Ne modifie pas `AnalyticsService`. Enregistre ce test temporaire sous `java_core/src/test/java/com/taticanalytics/Step5ExerciseTest.java`. Il contient une implémentation possible. Écris d’abord la tienne, puis compare.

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

Le résultat attendu est un test exécuté et `BUILD SUCCESS` : le joueur 7 apparaît dans les 30 images de l’exemple. Supprime le fichier quand tu as terminé. Puis liste les modifications nécessaires pour exposer la stratégie via le service et compte les fichiers que tu modifierais.

**Point de vérification :**

```powershell
mvn -f java_core/pom.xml "-Dtest=AnalyticsServiceTest,AnalyticsServiceHeatmapTest" test
```

Ces tests existants ne chargent pas ta stratégie. Ils montrent que le service fonctionne toujours avec ses stratégies actuelles.

### Étape 6 : Le patron Observer

**Objectif :** voir comment un calcul peut publier des événements sans changer son type de retour.

**À lire :** la [section Observer](../README.md#observer-pattern-ta-78) et [Observation de la possession](../README.md#observing-possession-ta-83). Lis ensuite [`PossessionObserver`](../../java_core/src/main/java/com/taticanalytics/service/event/PossessionObserver.java), [`PossessionChangeEvent`](../../java_core/src/main/java/com/taticanalytics/service/event/PossessionChangeEvent.java), [`PossessionTimelineObserver`](../../java_core/src/main/java/com/taticanalytics/service/event/PossessionTimelineObserver.java) et les passages de `PossessionStrategy` qui appellent les observateurs. Repère comment [`Main`](../../java_core/src/main/java/com/taticanalytics/Main.java) utilise une chronologie.

**À observer :**

- Les événements sont transmis de façon synchrone, sur le thread qui exécute le calcul. Un observateur lent ralentit le calcul et un observateur qui échoue l’interrompt.
- Un observateur passé à un appel ne voit que cet appel. Un observateur abonné voit tous les calculs par joueur de la stratégie partagée. Réutiliser une chronologie mélange les calculs.
- L’observation ne fait pas partie de `MetricCalculationStrategy`. Une stratégie personnalisée d’une autre classe ne peut donc pas publier d’événements via le service. C’est une limite réelle de la conception, signalée dans la documentation.

**Exercice :** écris un observateur qui compte les changements de possession, puis passe-le à `calculatePossessionTimePerPlayer` pour le match d’exemple. Utilise le rayon par défaut `MatchConstants.BALL_CONTROL_RADIUS` (2 m), celui qu’utilise `Main`. Avec le délai de confirmation par défaut de 0,3 s, l’exemple produit trois événements : le joueur 1 prend possession du ballon à l’image 10, plus aucun joueur ne le possède à l’image 15 et le joueur 5 en prend possession à l’image 25. Le total inclut la première prise de possession et le passage à l’absence de possesseur. Un autre rayon peut donner un total différent. Enregistre ce test temporaire sous `java_core/src/test/java/com/taticanalytics/Step6ExerciseTest.java`. Écris d’abord le tien, puis compare.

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

Le résultat attendu est un test exécuté et `BUILD SUCCESS`. Dans la sortie de la console, compare les trois événements de la chronologie avec ton total. Supprime le fichier de test quand tu as terminé.

**Point de vérification :**

```powershell
mvn -f java_core/pom.xml "-Dtest=AnalyticsServicePossessionObserverTest,PossessionTimelineObserverTest" test
```

### Étape 7 : L’API REST, l’injection de dépendances et la gestion des erreurs

**Objectif :** retrouver le même moteur derrière HTTP et apprendre comment Spring relie les classes.

**À lire :** [API REST](../README.md#rest-api) (endpoints, plages de valeurs des paramètres et tableau des erreurs), puis [`AnalyticsController`](../../java_core/src/main/java/com/taticanalytics/controller/AnalyticsController.java), [`GlobalExceptionHandler`](../../java_core/src/main/java/com/taticanalytics/exception/GlobalExceptionHandler.java) et [`WebConfig`](../../java_core/src/main/java/com/taticanalytics/config/WebConfig.java). Les patrons sont présentés dans [Injection de dépendances](../README.md#dependency-injection) et [Gestion centralisée des erreurs](../README.md#centralized-error-handling).

**À observer :**

- Le contrôleur reçoit `AnalyticsService` et `MatchStore` via son constructeur. Les tests peuvent fournir leurs propres instances ou remplacer les beans avec `@MockBean`.
- Une seule classe annotée `@ControllerAdvice` définit la structure JSON des erreurs (`timestamp`, `status`, `error`, `message`) et les règles de journalisation.
- Si un paramètre de requête (`radius`, `rows`, `cols`, `fieldWidth`, `fieldHeight`) échoue à la validation, l’API renvoie `400` avec un message qui nomme le paramètre. Certains messages d’erreur de l’API sont en portugais.
- Une requête avec un identifiant de joueur inexistant renvoie `200` avec des zéros, et non `404` ([règle sur les identifiants de joueur](../README.md#rest-api)). Le frontend doit gérer ce cas.
- `GET /players` liste les joueurs, le ballon et les arbitres d’un match. Le frontend conserve uniquement les entrées dont le champ `type` vaut `player`.
- CORS autorise uniquement les origines déclarées explicitement et l’API n’a pas d’authentification. Fais-la écouter sur `127.0.0.1` pour un usage local.

**Exercice :** avec l’API en cours d’exécution (terminal A de l’[étape 0](#étape-0-exécuter-le-projet)), exécute ces requêtes dans le terminal B et associe chaque réponse à sa ligne du [tableau des erreurs](../README.md#rest-api). Le tableau présente dix cas. Les quatre premières requêtes en couvrent quatre (trois `400` et un `404`). L’étape 8 et les tests couvrent les lignes sur les envois. La cinquième requête ne figure pas dans le tableau : elle correspond à la règle sur les identifiants de joueur décrite dans la section sur l’API REST.

```powershell
curl.exe -i "http://127.0.0.1:18081/api/v1/analytics/possession/teams?radius=50"
curl.exe -i http://127.0.0.1:18081/api/v1/analytics/player/abc/stats
curl.exe -i "http://127.0.0.1:18081/api/v1/analytics/player/7/heatmap?rows=1.5"
curl.exe -i "http://127.0.0.1:18081/api/v1/analytics/players?matchId=unknown"
curl.exe -i http://127.0.0.1:18081/api/v1/analytics/player/9999/stats
```

Les trois premières renvoient `400`, la quatrième renvoie `404` et la cinquième renvoie `200` avec des zéros.

**Point de vérification :**

```powershell
mvn -f java_core/pom.xml "-Dtest=AnalyticsControllerTest,AnalyticsEntityListingTest,WebConfigTest" test
```

### Étape 8 : Envois, concurrence et matchs figés

**Objectif :** comprendre comment l’API conserve plusieurs matchs et les met à disposition de lecteurs concurrents en toute sécurité.

**À lire :** [`MatchStore`](../README.md#matchstore-ta-81) dans le guide des classes et dans [`MatchStore.java`](../../java_core/src/main/java/com/taticanalytics/service/MatchStore.java), la méthode d’envoi de `AnalyticsController` et les [notes de `FrameData` sur le figeage](../README.md#framedata).

**À observer :**

- Le stockage conserve l’exemple fourni et les quatre envois les plus récents. Un nouvel envoi valide évince le plus ancien. Un envoi rejeté ne provoque aucune éviction.
- Les images sont figées avant d’être accessibles à un lecteur. Les requêtes concurrentes partagent donc des données en lecture seule et n’ont pas besoin de verrous sur les images.
- Les envois sont traités l’un après l’autre. La lecture des matchs déjà chargés continue pendant un envoi lent.
- Un lecteur qui détient déjà un match évincé peut terminer son calcul.
- Figer les objets est sans risque ici : le parser crée de nouveaux objets à chaque chargement et aucun autre code ne les détient. Aucun autre composant ne peut se retrouver avec des objets figés à son insu.

**Exercice :** redémarre l’API dans le terminal A (Ctrl+C, puis la commande de l’[étape 0](#étape-0-exécuter-le-projet)) pour repartir sans les envois précédents. Dans le terminal B, envoie le fichier de test et utilise le `matchId` renvoyé. Envoie ensuite le même fichier quatre fois de plus (cinq envois au total) et réinterroge l’API avec le premier `matchId`. Elle renvoie `404`, car le cinquième envoi a évincé le premier. Sous PowerShell :

```powershell
$api = "http://127.0.0.1:18081/api/v1/analytics"
$upload = curl.exe --fail-with-body -sS -F "file=@java_core/src/test/resources/tracking_upload.json" "$api/matches"
$matchId = ($upload | ConvertFrom-Json).matchId
curl.exe "$api/player/81/stats?matchId=$matchId"
1..4 | ForEach-Object { curl.exe --fail-with-body -sS -F "file=@java_core/src/test/resources/tracking_upload.json" "$api/matches" }
curl.exe -i "$api/player/81/stats?matchId=$matchId"
```

Sous macOS et Linux :

```bash
api=http://127.0.0.1:18081/api/v1/analytics
match_id=$(curl --fail-with-body -sS -F "file=@java_core/src/test/resources/tracking_upload.json" "$api/matches" | sed -E 's/.*"matchId":"([^"]+)".*/\1/')
curl "$api/player/81/stats?matchId=$match_id"
for i in 1 2 3 4; do curl --fail-with-body -sS -F "file=@java_core/src/test/resources/tracking_upload.json" "$api/matches"; echo; done
curl -i "$api/player/81/stats?matchId=$match_id"
```

La première requête renvoie `totalDistance` `1.5` pour le joueur 81. La dernière requête renvoie `404`. Arrête ensuite l’API dans le terminal A avec Ctrl+C.

**Point de vérification :**

```powershell
mvn -f java_core/pom.xml "-Dtest=MatchStoreConcurrencyTest,AnalyticsServiceConcurrencyTest,MatchUploadIntegrationTest" test
```

Les tests de concurrence mettent une opération en pause à un point connu au lieu de compter sur le minutage. Lis comment ils procèdent : cette technique rend les tests concurrents reproductibles.

### Étape 9 : Tests et intégration continue

**Objectif :** comprendre comment le projet vérifie son comportement et exécuter les mêmes vérifications.

**À lire :** la section [Tests](../README.md#tests) et le workflow [`.github/workflows/test.yml`](../../.github/workflows/test.yml), la procédure automatisée qui exécute les vérifications.

**À observer :**

- Les tests unitaires construisent les images dans le code. Les tests de la couche web utilisent `@WebMvcTest` et `MockMvc`. `MatchUploadIntegrationTest` démarre le serveur embarqué sur un port libre.
- La CI (intégration continue) s’exécute pour les pull requests (demandes de fusion) vers `main`, dans deux jobs (tâches) indépendants. Le job du noyau exécute `mvn -B test` dans `java_core`, puis assemble les JAR et lance les vérifications du JAR du noyau. Le job du frontend exécute `mvn -B test` dans `frontend`. Aucun job n’attend l’autre. Les tests Python ne font pas partie de ce workflow, donc les exécuter constitue une vérification locale supplémentaire.
- Les tests du frontend nommés `*IT` ouvrent des fenêtres JavaFX. Ils nécessitent une session graphique et le README du frontend te demande de lancer chacun dans sa propre invocation Maven.
- Les tests Python créent des vidéos et des données synthétiques, et n’ont donc pas besoin de vidéo réelle.

**Exercice :** trouve un test pour chaque couche (modèle, parser, stratégie, contrôleur, intégration) et écris une phrase sur ce que chacun détecterait et que les autres ne détecteraient pas.

**Point de vérification :** exécute les suites qui ne nécessitent pas de fenêtre. Depuis la racine du dépôt :

```powershell
mvn -f java_core/pom.xml -B test
mvn -f frontend/pom.xml -B test
python -m unittest discover -s cv_pipeline/tests -p "test_exporter.py"
python -m unittest discover -s cv_pipeline/tests -p "test_validate_output.py"
```

Les deux fichiers Python ci-dessus testent l’exportateur et le validateur et n’utilisent que la bibliothèque standard de Python. Le reste de la suite Python nécessite l’environnement de l’[étape 11](#étape-11-le-pipeline-de-vision-par-ordinateur).

### Étape 10 : Le noyau sous forme de JAR

**Objectif :** voir comment un seul module Maven produit à la fois une application et une petite bibliothèque.

**À lire :** la section [Núcleo como biblioteca (TA-86)](../../java_core/README.md#núcleo-como-biblioteca-ta-86) du README du noyau Java (en portugais), le bloc `maven-jar-plugin` de [`java_core/pom.xml`](../../java_core/pom.xml) et les deux exemples [`VerifyCoreJar.java`](../../java_core/examples/core-consumer/VerifyCoreJar.java) et [`CoreConsumer.java`](../../java_core/examples/core-consumer/CoreConsumer.java).

**À observer :**

- `mvn package` produit `java_core-1.0-SNAPSHOT.jar` (l’application Spring Boot) et `java_core-1.0-SNAPSHOT-core.jar` (seulement les classes d’analyse).
- La frontière est définie par une liste d’éléments à inclure dans le POM. Le compilateur ne la contrôle pas. La CI lance donc un vérificateur qui inspecte le JAR et utilise `jdeps`.
- Le programme consommateur construit sa propre liste de `FrameData`. La validation du parser ne s’y exécute donc pas.
- La séparation en plusieurs modules a été envisagée puis écartée pour le moment. Le README en explique la raison.

**Exercice :** construis les JAR et exécute le programme consommateur indépendant avec le seul JAR du noyau dans le classpath. Depuis la racine du dépôt :

```powershell
mvn -f java_core/pom.xml clean package
java java_core/examples/core-consumer/VerifyCoreJar.java java_core/target/java_core-1.0-SNAPSHOT-core.jar java_core/target/java_core-1.0-SNAPSHOT.jar
java -cp java_core/target/java_core-1.0-SNAPSHOT-core.jar java_core/examples/core-consumer/CoreConsumer.java
```

**Point de vérification :** le programme consommateur se termine par `Core JAR consumer: OK`. Le compilateur peut afficher des avertissements sur l’absence d’une classe d’annotation de Jackson, car le consommateur est compilé sans Jackson. Ces avertissements ne font pas échouer l’exécution.

### Étape 11 : Le pipeline de vision par ordinateur

**Objectif :** comprendre comment les pixels deviennent des mètres et comment le JSON est écrit, même si tu n’exécutes jamais de détecteur.

**À lire :** les sections du [README du pipeline de vision par ordinateur](../../cv_pipeline/README.md) (en portugais) sur l’installation à partir de zéro, le calibrage du terrain de jeu, les tests, puis l’exportation et la validation du JSON. Lis ensuite [`calibration.py`](../../cv_pipeline/src/calibration.py), [`exporter.py`](../../cv_pipeline/src/exporter.py) et [`validate_output.py`](../../cv_pipeline/src/validate_output.py).

**À observer :**

- Le calibrage calcule une transformation des points en pixels vers des points connus du terrain de jeu. Pour un joueur, la transformation porte sur le point d’appui au sol (le milieu du bord inférieur de la boîte de détection), jamais sur le centre de la boîte.
- L’exportateur génère lui-même `frame_id` et `timestamp` et refuse d’écrire un fichier qui échoue à sa propre validation.
- La partie Python est plus stricte que la partie Java. Par exemple, une vitesse entre deux images supérieure à 40 km/h pour un joueur ou un arbitre, ou à 100 km/h pour le ballon, est une erreur. La section sur [les lacunes restantes](../reference/tracking-json-v1.md#tracking-json-v1-contract) du README racine en liste les conséquences.
- Le [filtre expérimental des ballons immobiles](../../cv_pipeline/README.md#filtro-opcional-de-bola-parada-ta-141) est désactivé par défaut. Une fois activé, il peut supprimer le ballon presque immobile si la personne chargée de la remise en jeu attend à plus de 3 m.
- La conversion des classes d’équipe `0` et `1` en identifiants d’équipe `1` et `2` n’est pas automatique : elle nécessite l’option explicite `--team-ids-zero-based`. Le projet ne fournit aucun classificateur d’équipes : l’option convertit seulement les identifiants produits par un classificateur que tu fournis.

**Exercice :** exécute d’abord les tests de l’exportateur et du validateur. Ils ne nécessitent aucune installation. Depuis la racine du dépôt :

```powershell
python -m unittest discover -s cv_pipeline/tests -p "test_exporter.py" -v
python -m unittest discover -s cv_pipeline/tests -p "test_validate_output.py" -v
```

Configure ensuite l’environnement complet. Cette configuration télécharge des paquets volumineux, dont PyTorch et Ultralytics. Ces commandes partent de la racine du dépôt, entrent dans `cv_pipeline` et reviennent à la racine à la fin. Dans Windows PowerShell :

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

Si PowerShell bloque le script d’activation, exécute cette commande une fois dans la session en cours, comme l’indique le README du pipeline de vision par ordinateur :

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
```

Sous macOS et Linux :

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

Si `python3.12` n’existe pas, installe d’abord Python 3.12. Réactive l’environnement virtuel dans chaque nouveau terminal.

**Point de vérification :** les deux fichiers de test rapides passent. Après la configuration complète, la vérification de l’environnement affiche `Environment is ready.` et toute la suite passe.

### Étape 12 : Le frontend JavaFX et son client HTTP

**Objectif :** voir comment un client de bureau communique avec l’API sans partager de code avec elle.

**À lire :** le [README du frontend](../../frontend/README.md) (en portugais), [`SceneManager`](../../frontend/src/main/java/com/taticanalytics/frontend/app/SceneManager.java), [`HomeController`](../../frontend/src/main/java/com/taticanalytics/frontend/controller/HomeController.java) avec [`home.fxml`](../../frontend/src/main/resources/fxml/home.fxml), [`AnalyticsApiClient`](../../frontend/src/main/java/com/taticanalytics/frontend/client/AnalyticsApiClient.java), [`AnalyticsApiConfig`](../../frontend/src/main/java/com/taticanalytics/frontend/client/AnalyticsApiConfig.java) et [`ApiTasks`](../../frontend/src/main/java/com/taticanalytics/frontend/concurrent/ApiTasks.java).

**À observer :**

- `AnalyticsApiClient` réutilise une seule instance de `java.net.http.HttpClient`, fixe des délais d’attente explicites et lève `ApiClientException` avec une catégorie (`HTTP_ERROR`, `TIMEOUT`, `CONNECTION_ERROR` et d’autres).
- Les paramètres sont recherchés dans cet ordre : propriété de la JVM, variable d’environnement, `application.properties`, valeur par défaut intégrée. Avec `mvn javafx:run`, utilise les variables d’environnement, car le plugin ne transmet pas les options `-D` à la JVM de l’application.
- Les appels du client sont bloquants. `ApiTasks` les exécute donc sur un petit pool de threads démons et transmet les résultats sur le JavaFX Application Thread. Les contrôleurs ignorent les résultats qui arrivent alors que l’écran ou la requête n’est plus d’actualité.
- Les écrans sont décrits en FXML et ont chacun une classe de contrôleur. `SceneManager` remplace la racine d’une même `Scene`.
- Le frontend reproduit la structure des réponses dans son propre package `model` et évite ainsi de dépendre du noyau.
- Dans `home.fxml`, le bouton de nouvelle tentative est masqué au départ (`visible="false"`). `HomeController` ne l’affiche que si la requête de la liste des joueurs échoue et le masque de nouveau au lancement d’une nouvelle requête.

**Exercice :** démarre l’API sur le port 8080 (celui que le client utilise par défaut) dans le terminal A, depuis la racine du dépôt :

```powershell
mvn -f java_core/pom.xml spring-boot:run "-Dspring-boot.run.arguments=--server.address=127.0.0.1"
```

Dans le terminal B, lance la fenêtre depuis le dossier `frontend` :

```powershell
cd frontend
mvn clean javafx:run
```

Reproduis ensuite le scénario d’échec dans cet ordre :

1. Attends que la liste des joueurs se charge. Sélectionne un joueur et clique sur **Analisar jogador**. L’écran d’analyse s’ouvre.
2. Arrête l’API dans le terminal A avec Ctrl+C.
3. Clique sur **Voltar** pour revenir à l’écran principal. L’écran lance une nouvelle requête. Elle échoue, un message de connexion qui commence par « Não foi possível conectar ao servidor de análises » s’affiche et le bouton **Tentar novamente** apparaît.
4. Redémarre l’API dans le terminal A. Clique sur **Tentar novamente**. La liste des joueurs se charge et le bouton disparaît.

Les libellés ci-dessus sont les textes en portugais affichés à l’écran. Modifie l’adresse de l’API avec la variable d’environnement `TATICANALYTICS_API_BASE_URL`. Quand tu as terminé, ferme la fenêtre et arrête l’API. Reviens à la racine du dépôt avec `cd ..`.

**Point de vérification :** depuis la racine du dépôt :

```powershell
mvn -f frontend/pom.xml -B "-Dtest=AnalyticsApiClientTest,ApiErrorTranslatorTest,FieldTransformTest" test
```

### Étape 13 : Envoi avec suivi de la progression et états des panneaux

**Objectif :** étudier le code client le plus complexe du projet : l’envoi d’un fichier en flux, le suivi de la progression et l’annulation.

**À lire :** [`MatchUploadController`](../../frontend/src/main/java/com/taticanalytics/frontend/controller/MatchUploadController.java), `uploadMatch` dans [`AnalyticsApiClient`](../../frontend/src/main/java/com/taticanalytics/frontend/client/AnalyticsApiClient.java), [`MatchUploadBody`](../../frontend/src/main/java/com/taticanalytics/frontend/client/MatchUploadBody.java), [`TrackingFileValidator`](../../frontend/src/main/java/com/taticanalytics/frontend/client/TrackingFileValidator.java) et [`DataStateView`](../../frontend/src/main/java/com/taticanalytics/frontend/component/DataStateView.java). Le comportement est décrit dans les sections « Upload de partida » et « Tela de envio de partida » du README du frontend.

```mermaid
sequenceDiagram
    participant U as MatchUploadController
    participant T as ApiTasks (thread d’arrière-plan)
    participant C as AnalyticsApiClient
    participant S as API du noyau
    U->>T: submit(uploadMatch(file, progress))
    T->>C: uploadMatch
    C->>C: valider le fichier localement (extension, taille, syntaxe JSON, structure de premier niveau)
    C->>S: POST /matches (multipart, envoyé en flux par MatchUploadBody)
    C-->>U: rappels de progression (octets transmis au client)
    S->>S: analyser et valider les données v1
    S-->>C: 201 avec matchId
    C-->>T: matchId
    T-->>U: succès sur le JavaFX Application Thread
    U->>U: ouvrir le tableau de bord du match (matchId)
```

**À observer :**

- Avant toute requête, `TrackingFileValidator` vérifie que le fichier porte l’extension `.json`, qu’il s’agit d’un fichier ordinaire et qu’il fait au plus 640 MiB. Il vérifie la syntaxe du JSON et sa structure au premier niveau : un objet contenant un tableau `frames`. Le serveur se charge de vérifier les images et les entités. Le validateur compare également la taille et l’heure de modification avant et après cette vérification.
- Quand le client HTTP ouvre le flux, `MatchUploadBody` vérifie de nouveau que le fichier n’a pas changé. Il vérifie également le nombre d’octets lus pendant l’envoi.
- La progression compte les octets transmis au client HTTP. Atteindre 100 % ne garantit ni la réception ni le traitement du fichier par le serveur.
- Il n’y a pas de nouvelle tentative automatique. Après l’expiration d’un délai d’attente ou une annulation, le serveur peut quand même enregistrer le match. Un nouvel envoi peut créer un doublon et évincer un match plus ancien.
- `DataStateView` a quatre états (`LOADING`, `CONTENT`, `EMPTY`, `ERROR`) et une action pour réessayer. Les panneaux l’utilisent pour afficher tous leurs échecs de la même façon.
- La vérification de la taille est nécessaire, car le `HttpClient` du JDK 17 peut échouer avec une `IOException` avant de lire une réponse `413` ([API REST](../README.md#rest-api)).

**Exercice :** lis les tests du client qui utilisent un serveur local simulé (`MatchUploadClientTest`, `MatchUploadFailureCasesTest`, `MatchUploadLocalFailureTest`) et liste les cas d’échec. Ensuite, dans une session graphique, exécute le test de fenêtre de l’écran d’envoi.

**Point de vérification :**

```powershell
mvn -f frontend/pom.xml -B "-Dtest=MatchUploadBodyTest,TrackingFileValidatorTest,MatchUploadClientTest,MatchUploadFailureCasesTest,MatchUploadLocalFailureTest" test
mvn -f frontend/pom.xml "-Dtest=MatchUploadViewIT" test
```

La deuxième commande ouvre une fenêtre qui communique avec un serveur simulé local. Exécute-la seule, dans une session graphique.

---

## Partie 3 : Comment commencer à construire

Cette feuille de route te fait reconstruire un projet similaire par petits incréments. À chaque jalon, le projet compile et tu termines par un test que tu écris. Crée ton propre dépôt vide. Écris d’abord ta version de chaque jalon, puis compare-la aux fichiers de la dernière colonne. Utilise le dépôt comme solution de référence et lis les fichiers avant de les copier.

**Configuration du projet.** Avant le jalon 1, choisis toi-même la configuration de build : un projet Maven avec `src/main/java` pour le code et `src/test/java` pour les tests, la version 17 de Java, JUnit 5 et une version du plugin Maven Surefire qui exécute les tests JUnit 5. [`java_core/pom.xml`](../../java_core/pom.xml) montre une configuration qui fonctionne. Garde le match d’exemple comme ressource de test pour pouvoir le charger à chaque jalon. Exécute `mvn test` à la fin de chaque jalon. Chaque jalon ajoute au moins un test qui franchit la nouvelle frontière (par exemple, du texte JSON aux images ou de HTTP au service).

### Jalons

| # | À construire | À vérifier avec | À comparer avec |
| --- | --- | --- | --- |
| 1 | Le projet Maven de la configuration ci-dessus. Un modèle avec `Entity`, `Player`, `Ball` et `FrameData`. | Un test qui construit une image à la main puis en relit les données. | [`FrameDataTest`](../../java_core/src/test/java/com/taticanalytics/model/FrameDataTest.java) |
| 2 | Un parser qui convertit une chaîne JSON de suivi en liste d’images en passant par des records DTO. Commence par [l’exemple valide](../reference/tracking-json-v1.md#valid-example) du contrat v1. | Un test qui analyse l’exemple et vérifie le nombre d’entités. | [`JsonFrameParser`](../../java_core/src/main/java/com/taticanalytics/io/JsonFrameParser.java), [`JsonFrameParserTest`](../../java_core/src/test/java/com/taticanalytics/io/JsonFrameParserTest.java) |
| 3 | Validation des entrées : rejette un fichier s’il manque un champ obligatoire, écarte une entité loin du terrain de jeu et ramène les petits dépassements dans les limites. | Un test par règle dans [Validation au chargement](../README.md#validation-on-load-ta-76). | [`CoordinateSanitizerTest`](../../java_core/src/test/java/com/taticanalytics/validation/CoordinateSanitizerTest.java) |
| 4 | Une première métrique : la distance totale d’un joueur, calculée directement dans une classe de service. Applique la règle de continuité dès le début. | Un test avec un match de deux images et une distance connue, puis un deuxième test avec un saut dans les identifiants d’image. | [`AnalyticsServiceTest`](../../java_core/src/test/java/com/taticanalytics/service/AnalyticsServiceTest.java) |
| 5 | Strategy. Extrais le calcul de la métrique derrière une interface, puis ajoute la vitesse maximale, la heatmap et la possession sous forme de stratégies. La possession par joueur et par équipe doit partager la même classe. | Les anciens tests passent sans modification et les nouveaux appellent directement chaque stratégie. | [`service.strategy`](../../java_core/src/main/java/com/taticanalytics/service/strategy/) |
| 6 | Observer. Publie les changements de possession sans changer le type de retour du calcul. | Un test avec un observateur qui enregistre les événements d’un match où tu connais d’avance un changement de possession. | [`AnalyticsServicePossessionObserverTest`](../../java_core/src/test/java/com/taticanalytics/service/AnalyticsServicePossessionObserverTest.java) |
| 7 | Une API Spring Boot avec des endpoints `GET` pour les métriques, une validation des paramètres de requête et un gestionnaire d’erreurs unique. Ajoute un endpoint de liste comme `GET /players`, qui renvoie les joueurs, le ballon et les arbitres d’un match. Un client peut alors conserver uniquement les entrées de type `player`. | Des tests `@WebMvcTest` avec `MockMvc`, comprenant un cas `400` et un test de l’endpoint de liste. | [`AnalyticsControllerTest`](../../java_core/src/test/java/com/taticanalytics/controller/AnalyticsControllerTest.java), [`AnalyticsEntityListingTest`](../../java_core/src/test/java/com/taticanalytics/controller/AnalyticsEntityListingTest.java) |
| 8 | Envoi : un endpoint multipart (le format de corps HTTP utilisé pour envoyer un fichier), un stockage en mémoire de capacité fixe, des images figées et un paramètre `matchId`. | Un test d’intégration sur un port libre et un test de concurrence qui met un lecteur en pause à un point connu. | [`MatchUploadIntegrationTest`](../../java_core/src/test/java/com/taticanalytics/controller/MatchUploadIntegrationTest.java), [`MatchStoreConcurrencyTest`](../../java_core/src/test/java/com/taticanalytics/service/MatchStoreConcurrencyTest.java) |
| 9 | CI : un workflow qui exécute les tests sur les pull requests. Tu peux l’ajouter après le jalon 1 et l’étendre à chaque module. Le projet utilise des jobs indépendants pour le noyau et le frontend. | Une pull request dont la vérification échoue si un test échoue. | [`test.yml`](../../.github/workflows/test.yml) |
| 10 | Une fenêtre JavaFX minimale avec un client HTTP. Au démarrage, appelle l’endpoint de liste du jalon 7 en dehors du thread de l’interface et affiche les entrées de type `player`. | Un test du client avec un serveur simulé qui renvoie une liste contenant un joueur, le ballon et un arbitre, puis un essai manuel avec ton API. | [`AnalyticsApiClientTest`](../../frontend/src/test/java/com/taticanalytics/frontend/client/AnalyticsApiClientTest.java), [`HomeController`](../../frontend/src/main/java/com/taticanalytics/frontend/controller/HomeController.java) |
| 11 | Un panneau de statistiques et un panneau de heatmap qui appellent les endpoints correspondants, avec un dessin du terrain de jeu et une transformation des mètres en pixels. | Un test unitaire de la transformation qui vérifie les coins du terrain de jeu, et des tests du client qui vérifient, à l’aide d’un serveur simulé, le chemin et les paramètres de requête de l’appel de chaque panneau. | [`FieldTransformTest`](../../frontend/src/test/java/com/taticanalytics/frontend/component/FieldTransformTest.java) |
| 12 | L’envoi depuis la fenêtre, avec vérifications locales, suivi de la progression et annulation. | Des tests pour chaque échec local (type de fichier, taille, JSON invalide, fichier modifié), pour une réponse d’erreur HTTP et pour un envoi annulé. | [`TrackingFileValidatorTest`](../../frontend/src/test/java/com/taticanalytics/frontend/client/TrackingFileValidatorTest.java), [`MatchUploadBodyTest`](../../frontend/src/test/java/com/taticanalytics/frontend/client/MatchUploadBodyTest.java), [`MatchUploadClientTest`](../../frontend/src/test/java/com/taticanalytics/frontend/client/MatchUploadClientTest.java) |
| 13 | États des panneaux : chargement, contenu, absence de données et erreur avec possibilité de réessayer, dans un composant réutilisable. | Un test de fenêtre qui déclenche chaque état. | [`DataStateViewIT`](../../frontend/src/test/java/com/taticanalytics/frontend/component/DataStateViewIT.java) |
| 14 (facultatif) | Un producteur Python. Définis le calibrage, exporte le JSON et valide-le avec un script, puis fournis-le à ton noyau. | Des tests unitaires avec des données synthétiques et une exécution du validateur sur le fichier exporté. | [`exporter.py`](../../cv_pipeline/src/exporter.py), [`validate_output.py`](../../cv_pipeline/src/validate_output.py) |
| 15 (facultatif) | Assemble les classes d’analyse dans un deuxième JAR et vérifie la frontière en CI. | Un programme consommateur qui s’exécute avec ce seul JAR dans le classpath. | [`CoreConsumer.java`](../../java_core/examples/core-consumer/CoreConsumer.java) |

Attends que l’API fonctionne pour construire le frontend, et que les métriques aient des tests pour construire l’API. Chaque couche est ainsi vérifiée par rapport à celle du dessous. Écris le contrat (jalon 2) avant de créer la partie vision par ordinateur et utilise du JSON écrit à la main jusqu’à ce qu’un producteur existe. Les parties Java et Python peuvent ainsi être développées indépendamment.

### Décisions à reprendre

Pour chaque décision, une section de la documentation en explique les raisons et les coûts.

- **Écris d’abord le contrat de données.** L’accord sur le JSON v1 a permis aux parties Python et Java d’avancer indépendamment. Voir le [contrat](../README.md#tracking-json-v1-contract).
- **Analyse le JSON dans des DTO, puis convertis-les en objets du modèle.** Une valeur JSON absente ne doit pas devenir zéro. Voir [DTO](../README.md#data-transfer-object-dto).
- **Écarte l’entité invalide sans rejeter le fichier.** Une mesure isolée invalide ne doit pas gâcher un match. L’absence d’un champ obligatoire viole cependant le contrat et entraîne le rejet du fichier. Voir [pourquoi écarter une entité](../README.md#validation-on-load-ta-76).
- **Une seule Facade, de nombreuses stratégies.** Pour ajouter une métrique, ajoute une classe. Voir [Strategy](../README.md#design-pattern-strategy-ta-77).
- **Attribue le temps de possession au possesseur précédent.** Tu évites ainsi de créditer du temps à un joueur qui n’a récupéré le ballon qu’ensuite. Voir [État temporel](../README.md#temporal-state-avoiding-retroactive-attribution).
- **Publie des données immuables pour les lecteurs concurrents.** Construis les données, fige-les, puis partage-les. Voir [`FrameData`](../README.md#framedata).
- **Regroupe les constantes dans une seule classe.** Les dimensions du terrain de jeu, le rayon de possession et les tolérances se trouvent dans `MatchConstants`.
- **Garde le client indépendant du code du serveur.** Le frontend communique via HTTP et conserve ses propres types de réponse, ce qui permet au serveur de changer en interne.
- **Consigne la décision.** Le README du noyau Java et la section sur l’architecture expliquent pourquoi le module n’a pas été scindé et quand revoir cette décision.

### Pièges courants

| Piège | Ce qui s’est passé | À lire |
| --- | --- | --- |
| Pixels au lieu de mètres | Un des premiers exemples utilisait des coordonnées en pixels. La heatmap était vide et les distances étaient erronées sans qu’aucune erreur soit signalée. | [Unités des coordonnées](../README.md#coordinate-units-ta-43) |
| Entités absentes | Un joueur masqué ou sorti du champ de la caméra est absent de l’image. Ne répète ni n’interpole les positions et n’assimile pas une interruption à un déplacement nul. | [Contrat](../README.md#tracking-json-v1-contract), [continuité](../README.md#frame-continuity-rule) |
| Images non consécutives | Les totaux s’accumulent seulement entre deux images aux identifiants consécutifs, toutes deux avec le ballon en jeu. Un saut réduit les totaux. | [Règle de continuité](../README.md#frame-continuity-rule) |
| Identifiants | L’identifiant du ballon vaut 0, ceux des joueurs commencent à 1 et ceux des arbitres à 1000. Un identifiant de joueur qui atteint 1000 peut entrer en collision avec celui d’un arbitre et l’exportateur interrompt alors l’exportation. Un identifiant réutilisé après une interruption cumule deux trajectoires pour un seul joueur. | [Lacunes restantes](../reference/tracking-json-v1.md#open-gaps-in-the-v1-agreement-ta-50) |
| Absence de réidentification | Le contrat ne définit aucune règle pour relier des trajectoires. Si un producteur qui suit les objets en perd un, l’objet reçoit un nouvel identifiant à sa réapparition et les métriques des deux trajectoires restent séparées. Ce dépôt ne suit pas encore les objets d’une image à l’autre. | [Contrat](../README.md#tracking-json-v1-contract) |
| Mauvaise numérotation des équipes | Un classificateur d’équipes peut produire 0 et 1, alors que le contrat exige 1 et 2. La conversion est explicite (`--team-ids-zero-based`). | [Accord sur le format](../reference/tracking-json-v1.md#format-agreement-ta-50) |
| Limites de vitesse uniquement en Python | Le validateur Python rejette une vitesse supérieure à 40 km/h pour les joueurs et les arbitres et à 100 km/h pour le ballon (par défaut), si bien qu’une frappe très puissante bloque une exportation directe. | [Lacunes restantes](../reference/tracking-json-v1.md#open-gaps-in-the-v1-agreement-ta-50) |
| Bords de la heatmap | Une position exactement sur le bord opposé était écartée et une petite valeur négative tombait dans la colonne 0, car la conversion en `int` tronque vers zéro. | [`HeatmapGrid`](../README.md#heatmapgrid) |
| Valeurs par défaut des types primitifs | Un nombre absent lu dans un type primitif devient silencieusement zéro. Utilise des types enveloppes pour les entrées. | [DTO](../README.md#data-transfer-object-dto) |
| État mutable partagé | Un observateur abonné à une stratégie partagée reçoit les événements de chaque calcul, ce qui mélange les calculs dans la chronologie. Passe plutôt un nouvel observateur à un seul appel. | [Observation de la possession](../README.md#observing-possession-ta-83) |
| Sens de l’axe | Le `y` du suivi croît vers le bas. Un `y` cartésien croît vers le haut. Les confondre inverse le dessin verticalement. | `FieldTransform` dans le [README du frontend](../../frontend/README.md) (section « Componente do campo ») |
| Fichiers trop volumineux à l’envoi | Le serveur peut fermer la connexion après avoir écrit `413`, et le `HttpClient` du JDK 17 peut lever une `IOException` avant de lire cette réponse. Vérifie la taille localement. | [API REST](../README.md#rest-api) |
| Blocage du thread de l’interface | Les appels du client sont bloquants. Exécute-les en arrière-plan et ignore les résultats qui ne sont plus d’actualité. | [`ApiTasks`](../../frontend/src/main/java/com/taticanalytics/frontend/concurrent/ApiTasks.java) |
| Nouvelle tentative d’envoi | L’expiration du délai d’attente ne prouve pas que le serveur a ignoré le fichier. Une nouvelle tentative automatique pourrait donc l’enregistrer deux fois. | README du frontend, « Upload de partida » |
| BOM dans le JSON | Le validateur rejette l’UTF-8 avec une BOM (marque d’ordre des octets), et `Set-Content -Encoding utf8` de Windows PowerShell 5.1 en écrit une. | [Comment valider l’exemple](../reference/tracking-json-v1.md#how-to-validate-the-example) |

---

## Glossaire

Ce glossaire sert aussi de référence terminologique pour les traductions. La troisième colonne indique comment chaque terme doit être traité. **Conserver** signifie que le terme est un identifiant, un nom de fichier, une valeur, un nom de produit ou un texte affiché par le logiciel. La traduction le garde tel quel. **Traduire** signifie que la traduction emploie partout un équivalent unique. **Conserver et expliquer** signifie que le nom anglais est courant dans le domaine : la traduction le garde et l’explique une fois, à sa première occurrence. Les traductions ne modifient ni le code, ni les commandes, ni les noms de fichiers, ni les clés JSON, ni les formules, ni les messages des tests, ni les textes de l’interface en portugais.

| Terme | Sens dans ce guide | Traduction |
| --- | --- | --- |
| Données de suivi | Positions du ballon, des joueurs et des arbitres, image par image. | Traduire |
| Image | État du terrain de jeu à un instant donné : `frame_id`, `timestamp` et les entités visibles. | Traduire |
| Entité | Tout objet doté d’un identifiant et d’une position : `Player`, `Referee` ou `Ball`. | Traduire dans le texte. Conserver `Entity` comme nom de classe. |
| Identifiant | Numéro qui identifie une entité ou une image. S’écrit `id` uniquement dans le code et le JSON. | Traduire |
| Terrain de jeu | Surface sur laquelle se déroule un match de football. Le guide dit toujours « terrain de jeu » dans le texte et réserve « field » aux identifiants tels que `FieldCanvas`. | Traduire |
| Coordonnées du terrain de jeu | `x` dans la longueur (de 0 à 105 m) et `y` dans la largeur (de 0 à 68 m), avec l’origine dans le coin supérieur gauche. | Traduire |
| Calibrage | Transformation des pixels de la vidéo en mètres sur le terrain de jeu, construite à partir de points de référence connus. | Traduire |
| Homographie | Matrice 3 × 3 qui met en correspondance les points de deux vues d’un même plan, par exemple une image et le terrain de jeu. | Traduire |
| Point d’appui au sol | Milieu du bord inférieur d’une boîte de détection, utilisé comme position d’un joueur. | Traduire |
| Détection | Repérage d’objets dans une image vidéo. | Traduire |
| Trajectoire | Suite des positions d’un objet d’une image à l’autre. | Traduire |
| Réidentification | Fait de reconnaître qu’une nouvelle trajectoire correspond à un objet déjà vu. | Traduire |
| Observation | Enregistrement préparé pour un objet dans une image, en mètres, et fourni à l’exportateur. | Traduire |
| Producteur | Programme qui écrit le JSON de suivi, comme le pipeline de vision par ordinateur. | Traduire |
| Possession | Attribution de la possession au joueur le plus proche du ballon dans un rayon donné et du temps de possession au possesseur précédent. | Traduire |
| Heatmap | Grille du temps cumulé passé dans chaque cellule du terrain de jeu. | Conserver et expliquer |
| Règle de continuité | Les métriques s’accumulent uniquement entre deux images aux identifiants consécutifs, toutes deux avec le ballon en jeu. | Traduire |
| Métrique | Valeur calculée à partir des images, comme la distance, la vitesse, la possession ou une heatmap. | Traduire |
| `IN_PLAY`, `OUT_OF_PLAY`, `HALF_TIME` | Valeurs de `GameStatus` pour une image. | Conserver |
| Strategy | Patron qui permet d’interchanger des algorithmes derrière une même interface. | Conserver et expliquer |
| Observer | Patron dans lequel un sujet notifie ses abonnés quand un événement se produit. | Conserver et expliquer |
| DTO | Objet simple qui reproduit la structure des données d’entrée avant leur conversion en objet du domaine. | Conserver et expliquer |
| Facade | Classe unique (`AnalyticsService`) qui masque plusieurs composants derrière des méthodes simples. | Conserver et expliquer |
| Figer | Passer une image et ses entités en lecture seule avant de les partager entre threads. | Traduire dans le texte. Conserver `freeze()`. |
| Envoi | Transmission d’un fichier de suivi à l’API. | Traduire |
| Éviction | Suppression du plus ancien match envoyé lorsque le stockage est plein. | Traduire |
| `matchId` | UUID que l’API renvoie pour un match envoyé. | Conserver |
| Multipart | Format du corps HTTP utilisé pour envoyer un fichier. | Conserver et expliquer |
| FXML | Format XML qui décrit les écrans JavaFX. | Conserver |
| Écran et panneau | Un écran occupe toute la fenêtre. Un panneau est une partie d’un écran. | Traduire |
| Point de vérification | Commande de fin d’étape qui vérifie ta compréhension. | Traduire |
| Jalon | Phase de la feuille de route de construction de la partie 3. | Traduire |
| Test temporaire | Fichier de test que tu crées pour un exercice et que tu supprimes ensuite. | Traduire |
| Serveur simulé | Petit serveur local qui renvoie des réponses prédéfinies lors des tests du client. | Traduire |
| JavaFX Application Thread | Seul thread autorisé à modifier l’interface visible. | Conserver |
| Bean | Objet créé et relié par Spring. | Conserver et expliquer |
| CORS | Règle du navigateur qui limite les pages pouvant appeler une API d’une autre origine. | Conserver et expliquer |
| CI | Intégration continue : les tests s’exécutent automatiquement pour chaque pull request. | Conserver et expliquer |

## Références officielles

Seules des sources officielles sont indiquées. Pour les projets qui ont de nombreuses versions, le lien renvoie à la page principale du projet.

**Java et build**

- [Documentation Java SE 17](https://docs.oracle.com/en/java/javase/17/) et [dev.java](https://dev.java/)
- [Apache Maven](https://maven.apache.org/guides/)
- [Guide d’utilisation de JUnit 5.10.2](https://docs.junit.org/5.10.2/user-guide/), la version utilisée par le frontend
- [Jackson](https://github.com/FasterXML/jackson)

**Spring et web**

- [Spring Boot](https://spring.io/projects/spring-boot)
- [Sémantique de HTTP (RFC 9110)](https://www.rfc-editor.org/rfc/rfc9110.html)
- [JSON (RFC 8259)](https://www.rfc-editor.org/rfc/rfc8259)

**JavaFX**

- [OpenJFX](https://openjfx.io/)
- [Scene Builder](https://gluonhq.com/products/scene-builder/)

**Python et vision par ordinateur**

- [Documentation Python](https://docs.python.org/3/), dont le [module `unittest`](https://docs.python.org/3/library/unittest.html)
- [Documentation OpenCV](https://docs.opencv.org/)
- [Documentation Ultralytics](https://docs.ultralytics.com/)

**Outils**

- [Documentation Git](https://git-scm.com/doc)
- [Documentation GitHub Actions](https://docs.github.com/en/actions)
- [Mermaid](https://mermaid.js.org/)

**Football**

- [Lois du Jeu de l’IFAB, le terrain](https://www.theifab.com/laws/latest/the-field-of-play/), utilisées par le frontend pour dessiner le terrain de jeu.

## Limites actuelles du projet

Ce guide ne promet rien au-delà de cette liste. Consulte les sections [Limites actuelles](../README.md#current-limitations) et [Feuille de route](../README.md#roadmap) (en anglais) pour les mises à jour.

- **Pas de chaîne complète de la vidéo au JSON.** Le pipeline de vision par ordinateur ne suit pas encore les entités d’une image à l’autre et ne classe pas encore les équipes. La détection fonctionne sur une seule image et l’exportateur utilise les observations que tu prépares. Les limites de la détection sur des vidéos réelles sont connues, notamment les joueurs manqués et les détections en dehors du terrain de jeu.
- **Les mouvements de caméra restent à gérer.** Le calibrage se fait à partir d’une image clé. Le suivi du mouvement de la caméra est prévu.
- **Ni authentification ni persistance.** Les matchs envoyés restent en mémoire (4 par instance) et disparaissent au redémarrage. Exécute l’API sur `127.0.0.1`.
- **Aucun endpoint de téléchargement.** L’exportation en CSV existe uniquement dans l’application console.
- **Impossible d’envoyer l’état de mi-temps.** Le schéma v1 ne permet pas de transmettre `HALF_TIME`. L’inférence de l’état « ballon hors du jeu » est désactivée par défaut et reste approximative.
- **Le noyau n’est pas publié comme bibliothèque.** Le JAR du noyau porte la version `1.0-SNAPSHOT`, sans garantie de compatibilité ni dépôt distant.
- **Le frontend est partiel.** Les panneaux de possession et le classement par distance existent sous forme de composants, mais ils sont inaccessibles depuis la navigation. Les écrans affichent du texte en portugais et les tests de fenêtre nécessitent une session graphique.
- **Le contrat v1 présente encore des lacunes.** Par exemple, la limite de vitesse appliquée au ballon, les collisions d’identifiants, les joueurs dont l’équipe est inconnue et la réutilisation d’un identifiant après une interruption.
- **Ni suivi ni réidentification à ce stade.** Le projet ne suit pas les objets d’une image à l’autre. Si un producteur fournit des trajectoires et perd un objet, celui-ci réapparaît avec un nouvel identifiant.
- **Aucune détection des événements du match.** Le projet ne détecte ni les passes, ni les tirs, ni d’autres événements à partir d’une vidéo. Le patron Observer signale les changements de possession que le noyau calcule à partir des positions. L’inférence de l’état « ballon hors du jeu » est facultative et approximative.
- **Les traductions suivent le texte anglais.** Les versions en portugais (Brésil), espagnol, italien, allemand, français et arabe sont des traductions de cette version anglaise. En cas de divergence, le texte anglais fait foi.
